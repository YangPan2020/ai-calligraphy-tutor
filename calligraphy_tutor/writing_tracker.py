"""Lightweight temporal paper and persistent-ink tracking in camera coordinates."""
from dataclasses import dataclass, replace
from .capture_lighting import (choose_clear_capture, clipped_edges, fixed_shadow_reference,
                               ink_density, paper_balance, recognition_tones)
from .settled_glyph import SettledGlyphDetector

import cv2
import numpy as np


@dataclass(frozen=True)
class WritingUpdate:
    paper: tuple | None = None
    motion: tuple | None = None
    stroke: tuple | None = None
    tip: tuple | None = None
    brush_tip: tuple | None = None
    finish_event: str | None = None
    trajectory: tuple = ()
    stroke_tracks: tuple = ()
    glyph: tuple | None = None
    count: int = 0
    completed: bool = False
    status: str = '寻找光照均匀的纸面…'
    ink_mask: np.ndarray | None = None
    capture: np.ndarray | None = None
    shadow_compensated: bool = False
    clipped_sides: tuple = ()


def find_paper(image):
    level = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    chroma = image.max(axis=2)-image.min(axis=2)
    white = ((level >= 178) & (chroma < 55)).astype('uint8')
    white = cv2.morphologyEx(white,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
    white = cv2.morphologyEx(white,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    contours,_ = cv2.findContours(white,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    height,width = level.shape
    for contour in sorted(contours,key=cv2.contourArea,reverse=True):
        if cv2.contourArea(contour) < .13*height*width:
            break
        x,y,w,h = cv2.boundingRect(contour)
        if w >= width*.24 and h >= height*.24 and cv2.contourArea(contour) > .54*w*h:
            return x,y,w,h
    return None


def find_preview_paper(image):
    """Estimate the visible sheet even if ink, hands or a keyboard split it."""
    paper = find_paper(image)
    if paper:
        return paper
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    mask = (gray >= 185) & (np.ptp(image, axis=2) < 65)
    rows = np.flatnonzero(mask[:, w//5:4*w//5].mean(axis=1) >= .28)
    if rows.size < .28*h:
        return None
    top, bottom = np.rint(np.percentile(rows, [2, 98])).astype(int)
    columns = np.flatnonzero(mask[top:bottom+1].mean(axis=0) >= .30)
    if columns.size < .28*w or bottom-top < .27*h:
        return None
    left, right = np.rint(np.percentile(columns, [2, 98])).astype(int)
    if (right-left)*(bottom-top) < .15*w*h:
        return None
    return int(left), int(top), int(right-left+1), int(bottom-top+1)


def hand_color(image):
    """Reject warm foreground colors conservatively, including their antialiased edges."""
    blue,green,red = cv2.split(image.astype(np.int16))
    # A pink cast on white paper can raise red slightly without looking like a hand.
    # Saturated red/brown pigments can meet all three warm skin thresholds.
    pigment = (red * 5 > green * 9) & (red * 2 > blue * 5)
    warm = ((red-blue >= 23) & (red-green >= 20) & (red >= 78) & ~pigment).astype('uint8')
    # Ink edges may have a warm outline from the camera. A hand has a broader colored surface.
    interior = cv2.morphologyEx(warm,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(5,5)))
    return cv2.dilate(interior,np.ones((5,5),np.uint8))


def isolate_new_ink(crop, support):
    if support is None or crop.shape[:2] != support.shape:
        return crop.copy()
    density = ink_density(crop)
    accept = (support != 0) & ((hand_color(crop) == 0) | (density >= .33))
    return recognition_tones(crop, accept, density=density)


def _linked_ink(ink, support, region=np.s_[:,:]):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    seeds = np.bincount(labels[region][support != 0], minlength=len(stats))
    allowed = seeds >= np.maximum(8, stats[:,cv2.CC_STAT_AREA]*.2)
    allowed[0] = False
    return allowed[labels].astype(np.uint8)


def _recover_capture_edges(frame, box, support):
    """Extend a crop only along real strokes connected to its supported ink."""
    x,y,w,h = box
    native = frame[y:y+h,x:x+w]
    native_ink = (ink_density(native) > .29).astype(np.uint8)
    if not clipped_edges(native_ink):
        return box, support, ()
    # A fragment of an adjacent handwritten character can touch a margin
    # without cutting into the character supported by live tracking.
    cut = clipped_edges(_linked_ink(native_ink, support))
    if not cut:
        return box, support, ()
    radius = max(18,round(min(w,h)*.23))
    left,top = max(0,x-radius),max(0,y-radius)
    right,bottom = min(frame.shape[1],x+w+radius),min(frame.shape[0],y+h+radius)
    larger = frame[top:bottom,left:right]
    ink = (ink_density(larger) > .28).astype(np.uint8)
    oy,ox = y-top,x-left
    region = np.s_[oy:oy+h,ox:ox+w]
    selected = _linked_ink(ink, support, region)
    bx,by,bw,bh = cv2.boundingRect(selected)
    if not bw or not (bx < ox or by < oy or bx+bw > ox+w or by+bh > oy+h):
        return box, support, tuple(cut)
    extra = selected.copy()
    extra[region] = 0
    if (clipped_edges(extra) or np.any(extra & hand_color(larger))
            or extra.sum() > .4*max(1,np.count_nonzero(support))):
        return box, support, tuple(cut)
    selected[region] |= support
    margin = max(4,round(min(w,h)*.025))
    x0,y0 = max(0,min(ox,bx-margin)),max(0,min(oy,by-margin))
    x1,y1 = min(larger.shape[1],max(ox+w,bx+bw+margin)),min(larger.shape[0],max(oy+h,by+bh+margin))
    recovered = selected[y0:y1,x0:x1]
    sides = tuple(clipped_edges(recovered))
    return (left+x0,top+y0,x1-x0,y1-y0), recovered, sides


def estimate_paper_motion(previous, current, background_ink, foreground):
    """Estimate only coherent motion supported by existing ink across the sheet."""
    feature_mask = cv2.dilate(background_ink,np.ones((7,7),np.uint8))
    points = cv2.goodFeaturesToTrack(previous,64,.022,6,mask=feature_mask*255)
    if points is None or len(points) < 8:
        return None
    moved,valid,_ = cv2.calcOpticalFlowPyrLK(previous,current,points,None,winSize=(19,19),maxLevel=2)
    if moved is None:
        return None
    selected = valid.ravel().astype(bool)
    origin,destination = points.reshape(-1,2)[selected],moved.reshape(-1,2)[selected]
    h,w = current.shape
    coords = np.rint(destination).astype(int)
    inside = (coords[:,0]>=0) & (coords[:,0]<w) & (coords[:,1]>=0) & (coords[:,1]<h)
    origin,destination,coords = origin[inside],destination[inside],coords[inside]
    clear = foreground[coords[:,1],coords[:,0]] == 0
    origin,destination = origin[clear],destination[clear]
    if len(origin) < 8:
        return None
    transform,inliers = cv2.estimateAffinePartial2D(origin,destination,method=cv2.RANSAC,
                                                     ransacReprojThreshold=1.4,maxIters=120)
    if transform is None:
        return None
    agree = inliers.ravel().astype(bool)
    if np.count_nonzero(agree)<8 or agree.mean()<.65:
        return None
    spread = np.ptp(origin[agree],axis=0)
    distances = np.linalg.norm(destination[agree]-origin[agree],axis=1)
    scale = np.linalg.norm(transform[0,:2])
    if min(spread) < min(w,h)*.28 or not 0.90 <= scale <= 1.10:
        return None
    if not 1.2 <= np.median(distances) <= min(w,h)*.38:
        return None
    return transform


def sleeve_mask(gray, skin, size):
    """Find broad dark material next to a hand, or entering from the image edge."""
    dark = (gray < 116).astype('uint8')
    _,labels,stats,_ = cv2.connectedComponentsWithStats(dark)
    border = max(3,round(size*.15))
    near_skin = cv2.dilate(skin,np.ones((2*border+1,2*border+1),np.uint8))
    h,w = gray.shape
    sleeve = np.zeros_like(dark)
    for i,(x,y,cw,ch,area) in enumerate(stats[1:],1):
        if area < size*size*.07 or min(cw,ch)<size*.14:
            continue
        region = labels[y:y+ch,x:x+cw]==i
        joins_skin = np.count_nonzero(region & near_skin[y:y+ch,x:x+cw]) >= size*.24
        reaches_edge = x<3 or y<3 or x+cw>w-3 or y+ch>h-3
        if joins_skin or reaches_edge and max(cw,ch) >= size:
            sleeve[y:y+ch,x:x+cw] |= region.astype('uint8')
    return cv2.dilate(sleeve,np.ones((5,5),np.uint8))


def find_moving_brush(gray,previous,moving,foreground,last_tip,size,sleeve=None):
    """Start from the moving hand and look beyond its fingers, away from the sleeve."""
    sleeve = sleeve if sleeve is not None else sleeve_mask(gray,foreground,size)
    movement = cv2.dilate(moving,np.ones((5,5),np.uint8))
    _,hand_labels,hand_stats,hand_centers = cv2.connectedComponentsWithStats(foreground)
    hands = []
    for i,(x,y,w,h,area) in enumerate(hand_stats[1:],1):
        if area < 30:
            continue
        part = hand_labels[y:y+h,x:x+w]==i
        changed = np.count_nonzero(part & movement[y:y+h,x:x+w])
        if changed >= max(10,area*.045):
            hands.append((hand_centers[i][0],i))
    hand = None
    outward = None
    if hands:
        _,index = max(hands)
        hand = hand_centers[index]
        margin = max(6,round(size*.2))
        vicinity = cv2.dilate((hand_labels==index).astype('uint8'),np.ones((2*margin+1,2*margin+1),np.uint8))
        wrist_y,wrist_x = np.nonzero(sleeve & vicinity)
        if len(wrist_x) >= 8:
            wrist = np.array([wrist_x.mean(),wrist_y.mean()])
            direction = hand-wrist
            if np.linalg.norm(direction) >= 4:
                outward = direction/np.linalg.norm(direction)
    elif last_tip is None:
        return None
    fresh_dark = ((gray < 98) & (previous.astype(np.int16)-gray > 14) &
                  (foreground==0) & (sleeve==0)).astype('uint8')
    _,_,stats,centers = cv2.connectedComponentsWithStats(fresh_dark)
    candidates = []
    for i in range(1,len(stats)):
        _,_,w,h,area = stats[i]
        if not 3 <= area <= max(22,size*size*.075) or max(w,h)>size*.50:
            continue
        x,y = centers[i]
        hand_distance = np.hypot(x-hand[0],y-hand[1]) if hand is not None else size
        trail_distance = np.hypot(x-last_tip[0],y-last_tip[1]) if last_tip else 0
        if outward is not None and np.dot(np.array([x,y])-hand,outward) < 3:
            continue
        if hand_distance <= size*1.55 and trail_distance <= size*.8:
            candidates.append((2*trail_distance+hand_distance-.15*area,round(x),round(y)))
    return min(candidates)[1:] if candidates else None


def ink_box(mask):
    points = cv2.findNonZero(mask)
    return cv2.boundingRect(points) if points is not None else None


class WritingTracker:
    """Track settled ink additions, excluding anything visible at the start."""
    def __init__(self):
        self.reset()

    def reset(self, *, keep_sheet=False):
        if keep_sheet:
            self.settled.next_target()
        else:
            self.settled = SettledGlyphDetector()
            self.manual = None
            self.balance = None
            self.fixed_shadow = None
            self.calibrated = False
        self.recent_frames = []
        self.paper = None
        self.last_scan = None
        self.baseline = self.previous = self.pending = self.ink = self.surface = None
        self.quiet_frames = self.pending_frames = self.finish_frames = 0
        self.finish_candidate = None
        self.prime_gray = self.prime_surface = None
        self.prime_count = self.paper_change_count = 0
        self.count = 0
        self.stroke = None
        self.brush_tip = None
        self.brush_misses = 0
        self.stroke_path = []
        self.stroke_tracks = []
        self.hand_was_near = False
        self.was_occluded = False
        self.pen_worked_here = False

    @property
    def writing(self):
        return self.count > 0 or self.pending is not None

    def update(self, frame, now, manual=None, *, expected_aspect=None, expected_base=0, expected_marks=(), expected_sides=False):
        if manual != self.manual:
            self.reset()
            self.manual = manual
        if manual:
            # Wide-angle cameras often see much more desk than paper. Give
            # the selected paper the entire tracking grid before reducing it.
            x, y, w, h = manual
            if x < 0 or y < 0 or min(w,h) < 20 or y+h > frame.shape[0] or x+w > frame.shape[1]:
                return WritingUpdate(status='请重新框选纸面。')
            frame = frame[y:y+h, x:x+w]
        result = self._update_area(frame, now, expected_aspect, expected_base, expected_marks, expected_sides)
        if not manual:
            return result

        def shift(box):
            return (box[0]+x, box[1]+y, *box[2:]) if box is not None else None

        def shift_path(points):
            return tuple((px+x, py+y) for px, py in points)

        return replace(result, paper=manual, motion=shift(result.motion), stroke=shift(result.stroke),
                       tip=shift(result.tip), brush_tip=shift(result.brush_tip), glyph=shift(result.glyph),
                       trajectory=shift_path(result.trajectory),
                       stroke_tracks=tuple(shift_path(path) for path in result.stroke_tracks))

    def _update_area(self, frame, now, expected_aspect, expected_base, expected_marks, expected_sides):
        height,width = frame.shape[:2]
        scale = min(1, 352/max(height,width))
        # An integer first pass keeps HD downsampling fast. All boxes are
        # mapped directly to the original dimensions, never to this buffer.
        sample = frame
        if width >= 1280 and not (height % 2 or width % 2):
            sample = cv2.resize(frame, (width//2, height//2), interpolation=cv2.INTER_AREA)
        view = cv2.resize(sample,(max(1,round(width*scale)),max(1,round(height*scale))),interpolation=cv2.INTER_AREA)
        sx,sy = view.shape[1]/width,view.shape[0]/height
        if not self.calibrated:
            self.balance = paper_balance(view, self.manual is not None)
        if self.balance is not None:
            view = cv2.LUT(view, self.balance)
        if not self.calibrated:
            paper = (0, 0, view.shape[1], view.shape[0]) if self.manual else find_preview_paper(view)
            self.fixed_shadow = fixed_shadow_reference(view, paper, hand_color(view))
            self.calibrated = True
        shadow_gain = self.fixed_shadow.aligned_gain(view) if self.fixed_shadow is not None else None
        if shadow_gain is not None:
            skin = hand_color(view)
            gain = np.where(skin != 0, 1, shadow_gain)
            view = np.clip(view * gain[:, :, None], 0, 255).astype(np.uint8)
        bounds = (0, 0, width, height) if self.manual else None
        update = self._track_ink(frame, now, bounds, view)
        if min(view.shape[:2]) < 20:
            return update
        found = self.settled.update(view,hand_color(view),expected_aspect,expected_base,
                                    now=now,expected_marks=expected_marks,expected_sides=expected_sides)
        # Retain two native frames only while a stable candidate is pending.
        earlier = self.recent_frames
        self.recent_frames = (earlier[-1:] + [(now, frame)]) if self.settled.pending else []
        if not self.settled.had_hand and expected_aspect is None:
            if shadow_gain is not None and update.completed and update.glyph is not None:
                x, y, w, h = update.glyph
                area = shadow_gain[round(y*sy):round((y+h)*sy), round(x*sx):round((x+w)*sx)]
                update = replace(update, shadow_compensated=bool(np.any(area > 1)))
            return update
        tip = self.settled.tip
        if tip is not None:
            update = replace(update,brush_tip=(round(tip[0]/sx),round(tip[1]/sy),2,2))
        preview = self.settled.preview if found is None else None
        edge_status = '字的笔画触到取景边缘，请将纸稍向画面内移。' if self.settled.waiting_for_edge else None
        if found is None and preview is None:
            if edge_status:
                return replace(update,completed=False,finish_event=None,status=edge_status)
            if update.completed:
                return replace(update,completed=False,finish_event=None,status='正在核对纸面留下的单字…')
            return update
        (x,y,w,h),mark = found or preview
        x0,y0 = round(x/sx),round(y/sy)
        x1,y1 = round((x+w)/sx),round((y+h)/sy)
        mask = cv2.dilate(mark,np.ones((3,3),np.uint8))
        shadow = None
        if shadow_gain is not None:
            # The dark original under a shadow must not refill the ink margin.
            shadow = shadow_gain[y:y+h,x:x+w] > 1
            mask[shadow] = mark[shadow]
        mask = cv2.resize(mask,(x1-x0,y1-y0),interpolation=cv2.INTER_NEAREST)
        if found is not None and scale < 1:
            # Recover a one-pixel edge lost when the tracking grid was reduced.
            # Only existing dark pixels adjacent to supported ink can return.
            gray = cv2.cvtColor(frame[y0:y1,x0:x1],cv2.COLOR_BGR2GRAY)
            dark = (gray < 128).astype(np.uint8)
            if shadow is not None:
                dark[cv2.resize(shadow.astype(np.uint8), (x1-x0,y1-y0), interpolation=cv2.INTER_NEAREST) != 0] = 0
            mask |= dark & cv2.dilate(mask & dark,np.ones((3,3),np.uint8))
        if found is None:
            status = edge_status or ('还在等待另一侧笔画…' if self.settled.waiting_for_side
                                     else '正在跟踪纸面露出的新墨迹…')
            return replace(update,glyph=(x0,y0,x1-x0,y1-y0),ink_mask=mask,
                           completed=False,finish_event=None,status=status)
        def inside(path):
            return tuple((px,py) for px,py in path if x0<=px<x1 and y0<=py<y1)
        tracks = tuple(points for path in update.stroke_tracks if (points := inside(path)))
        path = inside(tuple((round(px/sx),round(py/sy))
                            for px,py in self.settled.clear_tip_path))
        self.settled.clear_tip_path.clear()
        recent = [f[y0:y1, x0:x1] for t, f in earlier if 0 < now-t <= .45 and f.shape == frame.shape]
        current = frame[y0:y1, x0:x1]
        capture = choose_clear_capture(current, recent, mask)
        if capture is not current:
            # A temporary highlight can leave a hole in the tracking mask.
            # Only bring back actual pixels inside the existing strokes.
            dark = cv2.cvtColor(capture, cv2.COLOR_BGR2GRAY) < 140
            bright = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY) >= 225
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
            mask |= cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel) & dark & bright
        box = (x0,y0,x1-x0,y1-y0)
        compensated = shadow is not None and bool(shadow.any())
        if compensated:
            sides = tuple(clipped_edges(mask))
        else:
            repaired,mask,sides = _recover_capture_edges(frame,box,mask)
            if repaired != box:
                x,y,w,h = repaired
                capture = frame[y:y+h,x:x+w]
                box = repaired
        return replace(update,glyph=box,ink_mask=mask,completed=True,
                       capture=capture.copy(),
                       shadow_compensated=compensated,clipped_sides=sides,
                       finish_event='settled_glyph',status=('笔画触边，等待完整截取。' if sides else '纸面已露出，已截取单字。'),
                       trajectory=path or inside(update.trajectory),stroke_tracks=tracks)

    def _track_ink(self,frame,now,manual,view):
        height,width = frame.shape[:2]
        sx,sy = view.shape[1]/width,view.shape[0]/height
        if manual is not None and self.paper is None:
            x,y,w,h = manual
            left,top = round(x*sx),round(y*sy)
            self.paper = left,top,round((x+w)*sx)-left,round((y+h)*sy)-top
        if manual is None and (self.last_scan is None or now-self.last_scan >= .65):
            self.last_scan = now
            found = find_paper(view)
            if self.paper is None:
                self.paper = found
            elif found is not None and not self.writing and self.baseline is not None:
                x,y,w,h = self.paper
                fx,fy,fw,fh = found
                common = max(0,min(x+w,fx+fw)-max(x,fx))*max(0,min(y+h,fy+fh)-max(y,fy))
                self.paper_change_count = self.paper_change_count+1 if common < .55*min(w*h,fw*fh) else 0
                if self.paper_change_count >= 3:
                    self.reset()
                    self.paper = found
                    self.last_scan = now
        if self.paper is None:
            return WritingUpdate()
        x,y,w,h = self.paper
        paper = manual or (round(x/sx),round(y/sy),round(w/sx),round(h/sy))
        if min(w,h) < 20:
            return WritingUpdate(paper=paper,status='书写区太小，请扩大框选。')
        patch = view[y:y+h,x:x+w]
        gray = cv2.cvtColor(patch,cv2.COLOR_BGR2GRAY)
        foreground = hand_color(patch)
        if self.baseline is None and np.percentile(gray,78) < 140:
            self.previous = None
            self.quiet_frames = self.finish_frames = 0
            self.pending = None
            return WritingUpdate(paper=paper,count=self.count,status='纸面遮挡或过暗，等待重新露出。')
        if self.baseline is None:
            chroma = patch.max(axis=2)-patch.min(axis=2)
            pale = ((gray >= 147) & (chroma < 60) & (foreground==0)).astype('uint8')
            if self.prime_gray is None:
                self.prime_gray = gray.copy()
                self.prime_surface = pale.copy()
            else:
                np.maximum(self.prime_gray,gray,out=self.prime_gray)
                self.prime_surface |= pale
            self.prime_count += 1
            self.previous = gray
            if self.prime_count >= 4:
                threshold = min(145,float(np.percentile(self.prime_gray,78))*.65)
                self.baseline = (self.prime_gray < threshold).astype('uint8')
                self.baseline[:3,:] = self.baseline[-3:,:] = self.baseline[:,:3] = self.baseline[:,-3:] = 0
                self.surface = cv2.morphologyEx(self.prime_surface,cv2.MORPH_CLOSE,np.ones((9,9),np.uint8))
                self.ink = np.zeros_like(self.baseline)
                self.quiet_frames = 0
                self.prime_gray = self.prime_surface = None
                return WritingUpdate(paper=paper,status='已准备，可以书写。')
            return WritingUpdate(paper=paper,status='正在建立写前基准…')

        # Exclude faint shadows and ignore the outside four pixels of the paper.
        threshold = min(145,float(np.percentile(gray,78))*.65)
        dark = (gray < threshold).astype('uint8')
        dark[:3,:] = dark[-3:,:] = dark[:,:3] = dark[:,-3:] = 0
        if self.previous is None:
            self.previous = gray
            self.quiet_frames = self.finish_frames = 0
            return WritingUpdate(paper=paper,count=self.count,status='重新定位纸面。')
        previous = self.previous
        delta = cv2.absdiff(gray,previous)
        if np.count_nonzero(delta > 21) > delta.size*.019:
            transform = estimate_paper_motion(previous,gray,self.baseline,foreground)
            if transform is not None:
                self._align_paper(transform,(w,h))
                previous = cv2.warpAffine(previous,transform,(w,h),borderMode=cv2.BORDER_REPLICATE)
                delta = cv2.absdiff(gray,previous)
                self.quiet_frames = self.finish_frames = 0
                self.brush_tip = None
                self.stroke_path = []
        self.previous = gray
        moving = (delta > 21).astype('uint8')
        movement = int(moving.sum())
        motion = None
        if movement >= 16:
            _,_,stats,_ = cv2.connectedComponentsWithStats(moving)
            if len(stats)>1:
                mx,my,mw,mh,area = stats[1+np.argmax(stats[1:,cv2.CC_STAT_AREA])]
                if area >= 10:
                    motion = (mx,my,mw,mh)
        writing_size = max(24,round(min(w,h)*(.85 if manual else .54)))
        sleeve = sleeve_mask(gray,foreground,writing_size)
        blocked = foreground | sleeve
        existing = cv2.dilate(self.baseline,np.ones((3,3),np.uint8))
        added = dark & (1-existing) & self.surface & (1-blocked)
        added[:4,:] = added[-4:,:] = added[:,:4] = added[:,-4:] = 0
        recent_tip = self.brush_tip if self.brush_misses < 4 else None
        brush = find_moving_brush(gray,previous,moving,foreground,recent_tip,writing_size,sleeve)
        if brush is not None:
            self.brush_tip = brush
            self.brush_misses = 0
        else:
            self.brush_misses += 1
        lost = self.baseline & (1-cv2.dilate(dark,np.ones((3,3),np.uint8)))
        # A settled exposure change may leave old ink lighter indefinitely.
        # Only loss that is changing in this frame is evidence of obstruction.
        if not self.writing and (int(added.sum()) > added.size*.18 or
                                 np.count_nonzero(lost & moving) > max(48,self.baseline.sum()*.54) or
                                 movement > added.size*.32):
            self.quiet_frames = self.finish_frames = 0
            self.was_occluded = True
            return WritingUpdate(paper=paper,motion=self._frame_box(motion,sx,sy),
                                 status='等待纸面重新露出。')
        added = self._local_ink(added,moving,writing_size)
        area = int(added.sum())
        active = self.ink | added
        neighborhood = cv2.dilate(active,np.ones((11,11),np.uint8))
        local_movement = int((moving & neighborhood).sum())
        brush_nearby = False
        anchor = ink_box(active) if brush is not None else None
        if anchor is not None:
            bx,by = brush
            ax,ay,aw,ah = anchor
            margin = writing_size*.28
            brush_nearby = ax-margin <= bx < ax+aw+margin and ay-margin <= by < ay+ah+margin
            if brush_nearby:
                self.pen_worked_here = True
                point = (round((x+bx)/sx),round((y+by)/sy))
                if not self.stroke_path or point != self.stroke_path[-1]:
                    self.stroke_path.append(point)
                    self.stroke_path = self.stroke_path[-80:]
        writing_motion = brush_nearby or local_movement >= max(9,int(neighborhood.sum()*.025))
        self.quiet_frames = 0 if writing_motion else self.quiet_frames+1
        if self.count and self.quiet_frames >= 3 and not np.any(blocked & self.ink):
            gone = self.ink & lost
            if np.any(gone):
                self.ink &= 1-gone
                self.baseline &= 1-gone
                if np.count_nonzero(self.ink) < 6:
                    self.baseline &= 1-self.ink
                    self.ink.fill(0)
                    self.count = 0
                    self.stroke = None
                    self.stroke_tracks.clear()
                    self.hand_was_near = self.pen_worked_here = False
        affected = int((lost & active).sum())
        covered = int((blocked & active).sum())
        if affected > max(14,int(active.sum()*.30)) or covered > max(6,int(active.sum()*.12)):
            self.pending = None
            self.was_occluded = True
            self.pending_frames = self.quiet_frames = self.finish_frames = 0
            return WritingUpdate(paper=paper,motion=self._frame_box(motion,sx,sy),count=self.count,
                                 status='当前字附近被遮挡，移开写字的手后继续。')

        added_box = ink_box(added) if area >= 6 else None
        completed = False
        tip = None
        if added_box is not None:
            if self.pending is None or np.count_nonzero(added ^ self.pending) > max(4,area*.23):
                growth = added if self.pending is None else added & (1-self.pending)
                tip = self._frame_box(ink_box(growth),sx,sy) if motion is not None else None
                self.pending = added.copy()
                self.pending_frames = 1
            else:
                self.pending_frames += 1
            if self.quiet_frames >= 3 and self.pending_frames >= 3:
                self.ink |= added
                self.baseline |= added
                self.count += 1
                self.stroke = added_box
                self.pending = None
                if self.stroke_path:
                    self.stroke_tracks.append(tuple(self.stroke_path))
                    self.stroke_tracks = self.stroke_tracks[-48:]
                    self.stroke_path.clear()
        else:
            self.pending = None
            self.pending_frames = 0
        current = ink_box(self.ink) if self.count else None
        holder_near = self._holder_near(foreground,current,writing_size) if current is not None else False
        self.hand_was_near |= holder_near
        finish_event = None
        if current is not None and not writing_motion:
            size_ok = max(current[2:]) >= max(15,round(writing_size*.20))
            narrow_mark = min(current[2:]) < max(current[2:])*.31
            physical_cue = self.hand_was_near or self.pen_worked_here or self.was_occluded
            future_ink = int(self.pending.sum()) if self.pending is not None else 0
            if size_ok and (not narrow_mark or physical_cue) and future_ink <= max(8,int(self.ink.sum()*.08)):
                if not holder_near:
                    finish_event = 'brush_withdrawn' if physical_cue else 'ink_stationary'
                elif brush is not None and not brush_nearby and self.pen_worked_here:
                    finish_event = 'brush_away'
        if finish_event is None:
            self.finish_frames = 0
        elif finish_event == self.finish_candidate:
            self.finish_frames += 1
        else:
            self.finish_frames = 1
        self.finish_candidate = finish_event
        completed = finish_event is not None and self.finish_frames >= 3
        if current is not None and not holder_near and max(current[2:]) < max(15,round(writing_size*.20)) and self.quiet_frames >= 12:
            self.ink.fill(0)
            self.count = 0
            self.stroke = None
            self.stroke_path.clear()
            self.stroke_tracks.clear()

        visible = self.ink | self.pending if self.pending is not None and not completed else self.ink
        glyph = ink_box(visible)
        glyph_bounds = self._frame_box(glyph,sx,sy,pad=True)
        support = None
        if glyph_bounds is not None:
            footprint = np.zeros(view.shape[:2],np.uint8)
            footprint[y:y+h,x:x+w] = cv2.dilate(visible,np.ones((5,5),np.uint8))
            # Project only the glyph region onto the native frame. A full 4K
            # mask is unnecessary for tracking or for the saved photograph.
            gx,gy,gw,gh = glyph_bounds
            cols = np.arange(gx, gx+gw) * view.shape[1] // width
            rows = np.arange(gy, gy+gh) * view.shape[0] // height
            support = footprint[np.ix_(rows, cols)]
        result = WritingUpdate(paper=paper,motion=self._frame_box(motion,sx,sy),
                               stroke=self._frame_box(self.stroke,sx,sy),tip=tip,
                               finish_event=finish_event if completed else None,
                               trajectory=tuple(self.stroke_path[-22:]),stroke_tracks=tuple(self.stroke_tracks),
                               brush_tip=self._frame_box((*brush,1,1),sx,sy) if brush is not None else None,
                               glyph=glyph_bounds,count=self.count,
                               completed=completed,ink_mask=support,
                               status='检测到收笔，已截取单字' if completed else
                                      ('正在跟踪笔尖与新墨迹…' if self.writing else '已准备，等待新笔迹。'))
        if completed:
            self.ink.fill(0)
            self.count = 0
            self.stroke = None
            self.pending = None
            self.stroke_path.clear()
            self.stroke_tracks.clear()
            self.finish_candidate = None
            self.finish_frames = 0
            self.hand_was_near = self.was_occluded = self.pen_worked_here = False
        return result

    @staticmethod
    def _holder_near(foreground,box,size):
        x,y,w,h = box
        margin = max(10,round(size*.42))
        left,top = max(0,x-round(size*.65)),max(0,y-margin)
        area = foreground[top:y+h+margin,left:x+w+margin]
        _,_,stats,centers = cv2.connectedComponentsWithStats(area.copy())
        # At a pause between strokes the writing hand may be below the visible mark.
        # The paper-holding hand typically extends in from the opposite edge.
        hand_offset = x+w*.5+max(10,size*.13)
        for (hx,hy,hw,hh,pixels), (cx,cy) in zip(stats[1:],centers[1:]):
            if pixels < max(35,size):
                continue
            reaches_ink_height = top+hy < y+h and left+cx > x+w*.62
            reaches_from_lower_right = left+cx > hand_offset and top+hy < y+h+margin*.67
            if reaches_ink_height or reaches_from_lower_right:
                return True
        return False

    def _align_paper(self,transform,dimensions):
        for name in ('baseline','surface','ink','pending'):
            raster = getattr(self,name)
            if raster is not None:
                setattr(self,name,cv2.warpAffine(raster,transform,dimensions,flags=cv2.INTER_NEAREST))
        self.stroke = ink_box(self.ink)

    def _local_ink(self, added, motion, size):
        # Join nearby stroke fragments, but never grow the current letter across the sheet.
        radius = max(3, round(size*.16))
        grouped = cv2.dilate(added,np.ones((radius,radius),np.uint8))
        count,labels,stats,_ = cv2.connectedComponentsWithStats(grouped)
        anchor = ink_box(self.ink) if np.count_nonzero(self.ink)>=6 else None
        if anchor is None and self.pending is not None:
            anchor = ink_box(self.pending)
        candidates = []
        for index in range(1,count):
            x,y,w,h,_ = stats[index]
            if max(w,h) > size+radius:
                continue
            mask = added[y:y+h,x:x+w] & (labels[y:y+h,x:x+w]==index)
            bounds = ink_box(mask)
            if bounds is None:
                continue
            bx,by,bw,bh = bounds
            box = (bx+x,by+y,bw,bh)
            area = int(mask.sum())
            if area < 6 or (min(bw,bh) > 10 and area > .72*bw*bh):
                continue
            if anchor and not self._can_join(anchor,box,size):
                continue
            local_motion = int((motion[y:y+h,x:x+w] & mask).sum())
            candidates.append((area+min(area,local_motion)*.35,index,box))
        isolated = np.zeros_like(added)
        for _,index,box in sorted(candidates,reverse=True):
            previous = ink_box(isolated)
            if previous is None or self._can_join(previous,box,size):
                isolated |= added & (labels==index)
        return isolated

    @staticmethod
    def _can_join(old,box,size):
        x,y,w,h = box
        ox,oy,ow,oh = old
        distance = max(ox-x-w,x-ox-ow,oy-y-h,y-oy-oh,0)
        union_w = max(ox+ow,x+w)-min(ox,x)
        union_h = max(oy+oh,y+h)-min(oy,y)
        return distance <= size*.30 and max(union_w,union_h) <= size

    def _frame_box(self, box, sx, sy, *, pad=False):
        if box is None:
            return None
        px,py,pw,ph = self.paper
        x,y,w,h = box
        extra = max(6,round(max(w,h)*.12)) if pad else 0
        x0,y0 = round((px+max(0,x-extra))/sx),round((py+max(0,y-extra))/sy)
        x1,y1 = round((px+min(pw,x+w+extra))/sx),round((py+min(ph,y+h+extra))/sy)
        return x0,y0,x1-x0,y1-y0
