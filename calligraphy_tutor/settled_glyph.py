"""Find newly written, uncovered characters in camera coordinates."""
import cv2
import numpy as np

from .capture_lighting import paper_contrast


def _remove_border_ink(novel, ink):
    """Exclude long paper/desk edges before the glyph grouping halo can join them."""
    height, width = ink.shape
    margin = max(3, round(min(ink.shape)*.06))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    x, y, w, h, _ = stats.T
    longest_glyph = min(ink.shape)*.47
    horizontal = ((y < margin) | (y+h > height-margin)) & (w > longest_glyph) & (w >= 4*h)
    vertical = ((x < margin) | (x+w > width-margin)) & (h > longest_glyph) & (h >= 4*w)
    border = horizontal | vertical
    border[0] = False
    if border.any():
        novel[border[labels]] = 0


def held_tip(gray, channels, skin, change):
    """Trace a warm wooden shaft beside the grip to its dark distal end."""
    blue, green, red = channels
    shaft = ((green-blue > 9) & (red-green > 8) & (red < 216) & (gray > 26)).astype(np.uint8)
    shaft = cv2.morphologyEx(shaft, cv2.MORPH_CLOSE, np.ones((3,3),np.uint8))
    contours,_ = cv2.findContours(shaft,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for contour in contours:
        area = cv2.contourArea(contour)
        if not 12 <= area <= 1600:
            continue
        center, sides, _ = cv2.minAreaRect(contour)
        length, thickness = max(sides), min(sides)
        if length < 10 or length < thickness*2.4 or thickness > 13:
            continue
        x,y,w,h = cv2.boundingRect(contour)
        region = np.s_[max(0,y-10):y+h+10,max(0,x-10):x+w+10]
        if skin[region].sum() < 15 or np.count_nonzero(skin[region] & change[region]) < 4:
            continue
        corners = cv2.boxPoints(cv2.minAreaRect(contour))
        axis = corners[1]-corners[0]
        if np.linalg.norm(axis) < length*.9:
            axis = corners[2]-corners[1]
        axis /= max(np.linalg.norm(axis),1)
        if axis[0]+axis[1] > 0:
            axis = -axis
        end = np.array(center)+axis*length*.5
        tip = None
        for distance in range(1,19):
            px,py = np.rint(end+axis*distance).astype(int)
            if not (0<=px<gray.shape[1] and 0<=py<gray.shape[0]) or gray[py,px]>112:
                break
            tip = int(px),int(py)
        if tip is not None and (best is None or length>best[0]):
            best = length,tip
    return best[1] if best else None


class SettledGlyphDetector:
    def __init__(self):
        self.previous = None
        self.blank = None
        self.activity = None
        self.ink_seen = None
        self.paper_exposure = None
        self.frame_number = 0
        self.sample_times = []
        self.last_submitted_ink = 0
        self.pending = {}
        self.tip = None
        self.clear_tip_path = []
        self.preview = None
        self.waiting_for_side = False
        self.partial_capture = None
        self.edge_capture = None
        self.waiting_for_edge = False
        self.submitted = {}
        self.had_hand = False
        self.cell_sizes = []

    def _start_sheet(self, gray, ink, skin, paper):
        self.blank = np.zeros_like(paper)
        self.prior_ink = ink.copy()
        # At a page change a sleeve, a book or the brush can cover blank
        # space. Only relax the initial mask in these large/occluded areas,
        # and only after a long, uninterrupted view of the exposed paper.
        foreground = cv2.dilate((gray < 140).astype(np.uint8), np.ones((5,5),np.uint8))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(foreground)
        large = np.flatnonzero(stats[:,cv2.CC_STAT_AREA] > gray.size*.045)
        self.covered_start = np.isin(labels,large[large != 0]) | (
            cv2.dilate(skin,np.ones((21,21),np.uint8)) != 0)
        self.paper_exposure = paper.astype(np.uint8)
        self.clear_tip_path.clear()
        self.activity = np.zeros_like(gray)
        self.ink_seen = np.zeros(gray.shape,np.int32)
        self.last_submitted_ink = 0
        self.pending.clear()
        self.submitted.clear()
        self.partial_capture = None
        self.edge_capture = None
        self.cell_sizes.clear()

    def next_target(self):
        if self.previous is None:
            return
        # The paper is continuous across timer ticks. A hand on the first
        # frame of the next target cannot redefine the whole background.
        for (x,y,w,h), (_,mark) in self.submitted.items():
            self._remember_ink(np.s_[y:y+h,x:x+w], mark)
        for capture in (self.partial_capture,self.edge_capture):
            if capture is not None:
                (x,y,w,h), mark = capture
                self._remember_ink(np.s_[y:y+h,x:x+w], mark)
        self.partial_capture = self.edge_capture = None
        self.submitted.clear()
        self.pending.clear()
        self.clear_tip_path.clear()
        self.tip = self.preview = None
        self.waiting_for_side = False
        self.waiting_for_edge = False
        self.last_submitted_ink = self.frame_number
        self.had_hand = False

    def _remember_ink(self, region, mark):
        taken = cv2.dilate(mark.astype(np.uint8),np.ones((5,5),np.uint8)) != 0
        self.blank[region][taken] = False
        self.prior_ink[region][taken] = 1
        self.covered_start[region][taken] = False

    def _sheet_shift(self,gray,skin):
        # A moving hand alone leaves features on the rest of the sheet fixed.
        points = cv2.goodFeaturesToTrack(self.last_gray,90,.025,7)
        if points is None:
            return None
        moved,valid,_ = cv2.calcOpticalFlowPyrLK(self.last_gray,gray,points,None)
        if moved is None:
            return None
        ok = valid.ravel().astype(bool)
        if ok.sum()<12:
            return None
        origin = points.reshape(-1,2)[ok]
        destination = moved.reshape(-1,2)[ok]
        h,w = gray.shape
        xy = np.rint(destination).astype(int)
        inside = (xy[:,0]>=0) & (xy[:,0]<w) & (xy[:,1]>=0) & (xy[:,1]<h)
        origin,destination,xy = origin[inside],destination[inside],xy[inside]
        clear = skin[xy[:,1],xy[:,0]] == 0
        origin,destination = origin[clear],destination[clear]
        if len(origin) < 12:
            return None
        delta = destination-origin
        median = np.median(delta,axis=0)
        agree = np.linalg.norm(delta-median,axis=1)<2.2
        if np.linalg.norm(median)>1.2 and agree.sum()>=12 and min(np.ptp(origin[agree],axis=0))>32:
            return median
        return None

    def _align_sheet(self, dx, dy):
        """Carry the earlier sheet forward without learning new writing as background."""
        height,width = self.previous.shape

        def shift(array):
            moved = np.roll(array,(dy,dx),axis=(0,1))
            if dy > 0:
                moved[:dy] = 0
            elif dy < 0:
                moved[dy:] = 0
            if dx > 0:
                moved[:,:dx] = 0
            elif dx < 0:
                moved[:,dx:] = 0
            return moved

        def translated(box):
            x,y,w,h = box
            return x+dx,y+dy,w,h

        def fits(box):
            x,y,w,h = box
            return x>=0 and y>=0 and x+w<=width and y+h<=height

        self.blank = shift(self.blank)
        self.prior_ink = shift(self.prior_ink)
        self.covered_start = shift(self.covered_start)
        self.paper_exposure = shift(self.paper_exposure)
        self.activity = shift(self.activity)
        self.ink_seen = shift(self.ink_seen)
        self.last_gray = shift(self.last_gray)
        self.submitted = {new:item for box,item in self.submitted.items() if fits(new := translated(box))}
        for attr in ('partial_capture','edge_capture'):
            capture = getattr(self,attr)
            if capture is not None:
                box,mark = capture
                new = translated(box)
                setattr(self,attr,(new,mark) if fits(new) else None)
        self.pending.clear()
        self.clear_tip_path.clear()
        self.tip = None

    def _overlapping_capture(self, box):
        x,y,w,h = box
        for old in self.submitted:
            bx,by,bw,bh = old
            if (min(x+w,bx+bw)-max(x,bx) > .48*min(w,bw) and
                    min(y+h,by+bh)-max(y,by) > .48*min(h,bh)):
                return old
        return None

    def _include_detached_ink(self, box, index, labels, stats, novel):
        """Keep stable new dots inside the glyph, without drawing connecting lines."""
        x,y,w,h = box
        region = np.s_[y:y+h,x:x+w]
        groups = labels[region]
        fresh = novel[region] != 0
        mark = fresh & (groups == index)
        other = fresh & (groups != index)
        if not other.any():
            return mark
        # Stats include a three-pixel dilation for grouping. The actual ink
        # must fit inside this crop with a margin, even if its halo crosses it.
        minimum = max(5, mark.sum()*.01)
        for label in np.unique(groups[other]):
            bx,by,bw,bh,_ = stats[label]
            if (bx+3 <= x or by+3 <= y or bx+bw-3 >= x+w or by+bh-3 >= y+h
                    or max(bw-6,bh-6) > .55*max(w,h)):
                continue
            part = other & (groups == label)
            area = part.sum()
            if area < minimum or np.count_nonzero(self.activity[region][part]) < .5*area:
                continue
            # An old mark under a moving hand or one frame of sensor noise
            # cannot supply a stable, newly written stroke.
            seen = self.ink_seen[region][part]
            if np.count_nonzero((seen > 0) & (seen <= self.frame_number-2)) >= .8*area:
                mark |= part
        return mark

    def _new_strokes(self, previous, box, mark):
        # Compare actual ink, not bounding-box growth. A final stroke can
        # fit entirely inside the first crop. Allow one pixel of camera jitter.
        bx,by,bw,bh = previous
        x,y,w,h = box
        _, old = self.submitted[previous]
        aligned = np.zeros_like(mark, dtype=np.uint8)
        left,top = max(bx,x),max(by,y)
        right,bottom = min(bx+bw,x+w),min(by+bh,y+h)
        aligned[top-y:bottom-y,left-x:right-x] = old[top-by:bottom-by,left-bx:right-bx]
        kernel = np.ones((3,3),np.uint8)
        retained = np.count_nonzero(cv2.dilate(mark.astype(np.uint8),kernel) & aligned)
        if retained < old.sum()*.80:
            return False
        extra = mark & (cv2.dilate(aligned,kernel) == 0)
        if extra.sum() >= max(14,old.sum()*.065):
            return True
        # A late dot can be smaller than the normal growth threshold. Only
        # accept a compact addition separated from the old stroke edges.
        distant = extra & (cv2.dilate(aligned,np.ones((7,7),np.uint8)) == 0)
        if distant.sum() < max(8,old.sum()*.02):
            return False
        _, _, parts, _ = cv2.connectedComponentsWithStats(distant.astype(np.uint8))
        return any(min(w,h) >= 3 and n >= max(8,old.sum()*.02) for _,_,w,h,n in parts[1:])

    def _separate_neighbours(self, novel, stats):
        # Keep late strokes within the active cell. When a second full
        # cell touches it, remove only the archived pixels from this frame.
        split = False
        for (bx,by,bw,bh), (_,old) in self.submitted.items():
            for x,y,w,h,_ in stats[1:]:
                if (x <= bx+bw*.2 and y <= by+bh*.2 and x+w >= bx+bw*.8 and y+h >= by+bh*.8
                        and (w >= 1.72*bw or h >= 1.72*bh)):
                    prior = cv2.dilate(old.astype(np.uint8),np.ones((5,5),np.uint8))
                    novel[by:by+bh,bx:bx+bw][prior != 0] = 0
                    split = True
                    break
        return split

    @staticmethod
    def _join_over_base(grouped, labels, stats, aspect):
        # A long, detached bottom stroke can carry several separate upper
        # marks. Link their labels only, never the ink used for comparison.
        changed = False
        for index, (x,y,w,h,_) in enumerate(stats[1:],1):
            if w < 26 or w < 1.75*h or w > min(grouped.shape)*.47:
                continue
            for other, (xx,yy,ww,hh,area) in enumerate(stats[1:],1):
                gap = y-yy-hh
                if (area < 55 or xx < x-2 or xx+ww > x+w+2 or ww > w*.9
                        or not -4 <= gap <= max(4,w*.16)
                        or not .72*aspect <= w/(y+h-yy) <= 1.45*aspect):
                    continue
                # Use the closest actual column to avoid crossing a neighbour.
                pairs = []
                for col in range(max(x,xx),min(x+w,xx+ww)):
                    top = np.flatnonzero(labels[yy:yy+hh,col] == other)
                    base = np.flatnonzero(labels[y:y+h,col] == index)
                    if top.size and base.size:
                        pairs.append((y+base[0]-yy-top[-1], col, yy+top[-1], y+base[0]))
                if pairs:
                    distance,col,start,end = min(pairs)
                    if 0 < distance <= w*.26:
                        grouped[start:end+1,col] = 1
                        changed = True
        return changed

    @staticmethod
    def has_separate_sides(mask, *, observed=False):
        """Look for two substantial side-by-side groups in a tight ink mask."""
        h,w = mask.shape
        _,_,parts,centers = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        total = np.count_nonzero(mask)
        min_area, min_height, min_width, coverage, vertical_overlap = (
            (.045,.17,.13,.52,.22) if observed else (.07,.34,.17,.78,.39))
        left, right = [], []
        for (x,y,width,height,area),(cx,_) in zip(parts[1:],centers[1:]):
            if area < min_area*total or height < min_height*h or width < min_width*w:
                continue
            if cx <= .39*w and x+width <= .66*w:
                left.append((y,y+height,area))
            elif cx >= .61*w and x >= (.23 if observed else .28)*w:
                right.append((y,y+height,area))
        left_ink = sum(part[2] for part in left)
        right_ink = sum(part[2] for part in right)
        if not left or not right or min(left_ink,right_ink) < .15*total or left_ink+right_ink < coverage*total:
            return False
        overlap = (min(max(part[1] for part in left),max(part[1] for part in right))
                   - max(min(part[0] for part in left),min(part[0] for part in right)))
        return overlap >= vertical_overlap*h

    @classmethod
    def possible_half(cls, mask, expected_aspect):
        x,y,w,h = cv2.boundingRect(mask.astype(np.uint8))
        if not h or w >= .92*expected_aspect*h:
            return False
        return not cls.has_separate_sides(mask[y:y+h,x:x+w],observed=True)

    @staticmethod
    def side_marks(mask):
        h,w = mask.shape
        _,_,parts,centers = cv2.connectedComponentsWithStats(mask)
        total = np.count_nonzero(mask)
        return tuple((cx/w,cy/h) for (_,_,width,height,area),(cx,cy) in zip(parts[1:],centers[1:])
                     if abs(cx/w-.5) > .18 and .03*total <= area <= .27*total
                     and .06*w <= width <= .36*w and .06*h <= height <= .55*h)

    def _group_side_marks(self, labels, stats, novel, aspect, marks):
        # The main ink box can end before a detached dot. Expand the box only
        # for persistent new ink near a location supported by the reference.
        for index,(x,y,w,h,_) in enumerate(stats[1:],1):
            if h < 24 or h > novel.shape[0]*.47 or w < 10:
                continue
            for other,(xx,yy,ww,hh,_) in enumerate(stats[1:],1):
                if (other == index or not 8 <= ww <= .45*h+6 or not 8 <= hh <= .55*h+6
                        or yy < y-3 or yy+hh > y+h+3):
                    continue
                left,right = min(x,xx),max(x+w,xx+ww)
                if right-left > min(1.45*aspect,1.65)*h or right-left-w > .55*h:
                    continue
                dx = (xx+ww/2-left-3)/(right-left-6)
                dy = (yy+hh/2-y-3)/(h-6)
                if not any(abs(dx-a) < .16 and abs(dy-b) < .18 for a,b in marks):
                    continue
                region = np.s_[yy:yy+hh,xx:xx+ww]
                group = labels[region] == other
                part = group & (novel[region] != 0)
                seen = self.ink_seen[region][part]
                if (seen.size < 8 or np.count_nonzero(self.activity[region][part]) < .5*seen.size
                        or np.count_nonzero((seen > 0) & (seen <= self.frame_number-2)) < .8*seen.size):
                    continue
                # Merge labels only. No pixels are painted into the blank gap.
                labels[region][group] = index
                stats[other] = 0
                x,w = left,right-left
                stats[index,0] = x
                stats[index,2] = w

    @staticmethod
    def base_span(mark):
        x,y,w,h = cv2.boundingRect(mark.astype(np.uint8))
        if w == 0:
            return 0
        bottom = mark[y+int(.65*h):y+h,x:x+w].astype(np.uint8)
        widths = cv2.connectedComponentsWithStats(bottom)[2][1:,cv2.CC_STAT_WIDTH]
        return max(widths,default=0)/w

    def update(self, view, skin, expected_aspect=None, expected_base=0, *, now=None, expected_marks=(), expected_sides=False):
        # Three observations at a slower camera rate can cover the same
        # clear interval as four at 10 Hz. A stalled camera is never evidence.
        if now is not None:
            if self.sample_times and not 0 < now-self.sample_times[-1] <= .45:
                self.pending.clear()
                self.sample_times.clear()
            self.sample_times = self.sample_times[-2:] + [now]
        else:
            self.sample_times.clear()
        self.preview = None
        self.waiting_for_side = False
        self.waiting_for_edge = False
        self.frame_number += 1
        gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
        # Area downsampling turns fine, dark strokes grey. Use the exposed
        # paper tone for contrast while keeping mid-tone shadows out.
        threshold = int(np.clip(np.percentile(gray[::4,::4], 80)*.40, 55, 98))
        ink = (gray < threshold).astype(np.uint8)
        blue, green, red = cv2.split(view.astype(np.int16))
        skin = ((skin != 0) & (red-green > 25) & (red-blue > 35) & (gray > 58)).astype(np.uint8)
        skin = cv2.morphologyEx(skin,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
        contrast = paper_contrast(view)
        # Local contrast can also supply the grey interior of a stroke with
        # a darker rim. Keep measured pixels, not a dilation of that rim.
        candidate = ((contrast >= .29) & (skin == 0)).astype(np.uint8)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(candidate)
        keep = (stats[:, cv2.CC_STAT_AREA] >= 4) & (stats[:, cv2.CC_STAT_AREA] < gray.size*.04)
        keep[0] = False
        ink |= keep[labels].astype(np.uint8)
        paper = (gray > 148) & (skin == 0) & (ink == 0)
        if self.previous is None or self.previous.shape != gray.shape:
            self.previous = gray
            self._start_sheet(gray, ink, skin, paper)
            return None
        change = cv2.absdiff(gray, self.previous) > 24
        self.last_gray = self.previous
        self.previous = gray
        self.had_hand |= np.count_nonzero(skin & change) > 15
        # Brief changes in exposure or a hand covering old ink must not re-arm it.
        for box, (empty_frames, old) in list(self.submitted.items()):
            x,y,w,h = box
            clean = paper[y:y+h,x:x+w].mean() > .92 and ink[y:y+h,x:x+w].mean() < .025
            if clean and empty_frames >= 3:
                del self.submitted[box]
            else:
                self.submitted[box] = (empty_frames+1 if clean else 0, old)
        self.tip = held_tip(gray,(blue,green,red),skin,change)
        if self.tip is not None and (not self.clear_tip_path or self.clear_tip_path[-1] != self.tip):
            self.clear_tip_path.append(self.tip)
            self.clear_tip_path = self.clear_tip_path[-100:]
        # A fast sheet shift invalidates screen coordinates, including earlier ink.
        moved_area = np.count_nonzero(change & (skin == 0))
        # Even a modest paper adjustment can shift an old glyph onto pixels
        # which were empty. Check for coherent movement before accepting ink.
        if moved_area > max(120,gray.size*.009):
            shift = self._sheet_shift(gray,skin)
            if shift is not None:
                if np.linalg.norm(shift) > min(gray.shape)*.055:
                    self._start_sheet(gray, ink, skin, paper)
                    return None
                dx,dy = np.rint(shift).astype(int)
                self._align_sheet(dx,dy)
                change = cv2.absdiff(gray,self.last_gray) > 24
        # Remember where moving fingers or a moving tip reached an exposed sheet.
        reach = cv2.dilate(skin, np.ones((43,43),np.uint8))
        motion = cv2.dilate((change & ((reach > 0) | (ink != 0))).astype(np.uint8), np.ones((13,13),np.uint8))
        self.activity[motion > 0] = 1
        # A single pale frame is not proof that the sheet was unwritten here.
        # In particular, skin glare or a lifted sheet can briefly hide old ink.
        np.minimum(self.paper_exposure+1,16,out=self.paper_exposure)
        self.paper_exposure[~paper] = 0
        # Ink visible before this tracking run stays old even if glare or a
        # hand briefly makes the same spot look like blank paper.
        self.prior_ink[self.covered_start & (self.paper_exposure >= 16)] = 0
        self.blank |= (self.paper_exposure >= 4) & (self.prior_ink == 0)
        novel = ink & self.blank.astype(np.uint8)
        _remove_border_ink(novel, ink)
        self.ink_seen[(novel != 0) & (self.ink_seen == 0)] = self.frame_number
        self.ink_seen[paper] = 0
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))
        grouped = cv2.dilate(novel,kernel)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
        if expected_aspect and self._separate_neighbours(novel,stats):
            grouped = cv2.dilate(novel,kernel)
            _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
        if expected_aspect and expected_base >= .78 and self._join_over_base(grouped,labels,stats,expected_aspect):
            _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
        # A detached lower component can arrive after an apparent pause.
        # Join only within the horizontal footprint of the previous capture.
        if expected_aspect and self.submitted:
            for bx,by,bw,bh in self.submitted:
                for xx,yy,ww,hh,_ in stats[1:]:
                    if (by+bh <= yy <= by+bh+max(3,bw*.15) and 10 <= ww <= bw
                            and bx-2 <= xx and xx+ww <= bx+bw+2
                            and (bh < .85*bw/expected_aspect or ww >= .48*bw)
                            and yy+hh-by <= max(bh*1.5,bw/expected_aspect*1.25)):
                        grouped[by+bh-1:yy+1,xx:xx+ww] = 1
            _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
        # Left and right radicals can be farther apart than two adjacent strokes.
        # Bridge only tall, aligned pieces that together fit one character cell.
        pieces = [(i,b) for i,b in enumerate(stats[1:],1) if 12 <= b[3] <= gray.shape[0]*.45 and b[2] >= 5]
        bridged = False
        for left_id,(x,y,w,h,_) in pieces:
            if w > h*.83:
                continue
            for right_id,(xx,yy,ww,hh,_) in pieces:
                gap = xx-x-w
                overlap = min(y+h,yy+hh)-max(y,yy)
                height = max(h,hh)
                width = xx+ww-x
                standard = gap <= height*.25 and overlap > height*.52 and width <= height*1.28
                side_pair = (expected_sides and expected_aspect
                             and min(h,hh) >= .49*height and overlap >= .45*height
                             and .84*expected_aspect*height <= width <= 1.3*expected_aspect*height
                             and gap <= .32*height
                             and w < .80*width and ww < .80*width)
                if xx > x and gap >= -min(w,ww)*.35 and (standard or side_pair):
                    top,bottom = max(y,yy),min(y+h,yy+hh)
                    mid = (top+bottom)//2
                    for cy in sorted(range(top,bottom),key=lambda row:abs(row-mid)):
                        ends = np.flatnonzero(labels[cy,x:x+w] == left_id)
                        starts = np.flatnonzero(labels[cy,xx:xx+ww] == right_id)
                        if ends.size and starts.size:
                            grouped[cy,x+ends[-1]:xx+starts[0]+1] = 1
                            bridged = True
                            break
        if bridged:
            _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
        if expected_marks and expected_aspect:
            self._group_side_marks(labels, stats, novel, expected_aspect, expected_marks)
        typical_size = np.median(self.cell_sizes) if self.cell_sizes else 0
        if self.tip:
            tx,ty = self.tip
            radius = int(typical_size*.85) if typical_size else 43
            x0,y0 = max(0,tx-radius), max(0,ty-radius)
            x1,y1 = min(gray.shape[1],tx+radius),min(gray.shape[0],ty+radius)
            local = np.s_[y0:y1,x0:x1]
            # Display only exposed ink which survives between camera samples.
            # Mask fingers, the shaft/brush itself and broad dark sleeve interiors.
            clear = novel[local] & (self.last_gray[local]<85) & (skin[local]==0)
            near_paper = cv2.dilate(paper[local].astype(np.uint8),np.ones((9,9),np.uint8))
            clear = (clear & near_paper).astype(np.uint8)
            cv2.circle(clear,(tx-x0,ty-y0),4,0,-1)
            grouped_clear = cv2.dilate(clear,np.ones((5,5),np.uint8))
            _,parts,boxes,_ = cv2.connectedComponentsWithStats(grouped_clear)
            best = None
            for i,(x,y,w,h,_) in enumerate(boxes[1:],1):
                if max(w,h)>radius*1.45 or x==0 or y==0 or x+w==x1-x0 or y+h==y1-y0:
                    continue
                dx = max(x+x0-tx,tx-x0-x-w,0)
                dy = max(y+y0-ty,ty-y0-y-h,0)
                distance = dx*dx+dy*dy
                mask = clear[y:y+h,x:x+w] & (parts[y:y+h,x:x+w]==i)
                if distance <= (radius*.42)**2 and mask.sum()>=6 and (best is None or distance<best):
                    self.preview = ((x0+x,y0+y,w,h),mask)
                    best = distance
        next_pending = {}
        newest = None
        preview_ink = 0
        interval = ((self.sample_times[-1]-self.sample_times[0])/(len(self.sample_times)-1)
                    if len(self.sample_times) > 1 else .085)
        ink_age = min(20, max(8, round(1.7/interval)))
        for index,box in enumerate(stats[1:],1):
            x,y,w,h,_ = box
            if min(w,h)<15 or max(w,h)>min(gray.shape)*.47:
                continue
            # A grouping halo may reach the frame edge although the ink fits.
            # Actual ink on the boundary remains unsafe to score.
            touches_edge = ((x == 0 and np.any(novel[y:y+h,0] & (labels[y:y+h,0] == index)))
                    or (y == 0 and np.any(novel[0,x:x+w] & (labels[0,x:x+w] == index)))
                    or (x+w == gray.shape[1] and np.any(novel[y:y+h,-1] & (labels[y:y+h,-1] == index)))
                    or (y+h == gray.shape[0] and np.any(novel[-1,x:x+w] & (labels[-1,x:x+w] == index))))
            # A wider camera view should not raise the cutoff for isolated dots.
            if expected_marks and max(w,h) < 22:
                continue
            if max(w,h) < .47*typical_size:
                continue
            previous = self._overlapping_capture((x,y,w,h))
            if previous and not expected_aspect:
                continue
            if not .36 <= w/h <= 2.5:
                continue
            region = np.s_[y:y+h,x:x+w]
            mark = self._include_detached_ink((x,y,w,h), index, labels, stats, novel)
            if previous and not self._new_strokes(previous, (x,y,w,h), mark):
                continue
            mx,my,mw,mh = cv2.boundingRect(mark.astype(np.uint8))
            if expected_aspect:
                # Timer and handwriting can be out of step. Established
                # cell size is better evidence for a crop than the target's
                # proportions. Identity is checked separately before scoring.
                normal_size = typical_size and .8*typical_size <= max(w,h) <= 1.35*typical_size
                lo,hi = (.46,2.1) if normal_size else (.63,1.65)
                # A narrow radical can still be shown while waiting. Only
                # the separate-side check below may promote it to a capture.
                minimum = min(.32, lo*expected_aspect) if expected_sides else lo*expected_aspect
                if mh == 0 or not minimum <= mw/mh <= hi*expected_aspect:
                    continue
            # For a reference with a continuous broad base, two isolated
            # marks at opposite ends do not establish a finished lower stroke.
            if (expected_base >= .78 and max(w,h) < min(gray.shape)*.19
                    and (not typical_size or max(w,h) < .84*typical_size)
                    and self.base_span(mark) < expected_base*.78):
                continue
            n = mark.sum()
            if n < w*h*.12 or n < 65 or n > w*h*.65 or n < .62*ink[region].sum():
                continue
            rim = cv2.dilate(mark.astype(np.uint8),np.ones((3,3),np.uint8)).astype(bool) & ~mark
            if np.count_nonzero(ink[region][rim]) > n*.045:
                continue
            # Only isolated glyphs with pale paper around them can be submitted.
            if (mark & (self.activity[region]>0)).sum() < n*.12:
                continue
            # Skin at the brush-holding side, moving shadows, or a cropped paper
            # edge can make a stroke fragment look like a settled character.
            left,top = max(0,x-3),max(0,y-3)
            right,bottom = min(gray.shape[1],x+w+18),min(gray.shape[0],y+h+12)
            if w < h*.65:
                ahead = skin[top:bottom,x:min(gray.shape[1],x+w+h)]
                if ahead.sum() > max(25,n*.12):
                    continue
            if self.tip and x-2 <= self.tip[0] <= x+w+2 and y-2 <= self.tip[1] <= y+h+2:
                continue
            if np.count_nonzero(skin[y:y+h,x:x+w])>max(45,n*.30):
                continue
            footprint = np.s_[y+my:y+my+mh,x+mx:x+mx+mw]
            inside_change = change[footprint].sum()
            if inside_change > max(6,n*.08) or paper[region].mean()<.41:
                continue
            # Hands and paperweights can move next to a finished character.
            # Use a short clear interval only if the ink itself is stationary,
            # has accumulated over time and no finger covers the crop.
            outside_moving = change[top:bottom,left:right].sum() > max(12,n*.10)
            # The upper half or one radical may pause while the writer
            # changes direction. Require a full cell for the short path.
            full_cell = (min(w,h) >= .68*typical_size and max(w,h) >= .78*typical_size
                         if typical_size else min(w,h) >= min(gray.shape)*.14)
            stable_ink = (full_cell and n >= 160
                          and skin[footprint].sum() < 5 and change[region][mark].sum() <= n*.02
                          and np.count_nonzero(self.ink_seen[region][mark] <= self.frame_number-ink_age) >= n*.45)
            nearby_tip = self.tip and left-10 <= self.tip[0] <= right and top-10 <= self.tip[1] <= bottom
            if (outside_moving and not stable_ink) or (nearby_tip and not (stable_ink and self.had_hand)):
                continue
            key = (x,y,w,h)
            repeats, since = max((v for k,v in self.pending.items() if max(abs(a-b) for a,b in zip(k,key)) <= 2),
                                 key=lambda v:v[0], default=(0,now))
            repeats += 1
            next_pending[key] = repeats,since
            # The tip supplies live feedback when visible. Away from it,
            # show the exposed, repeatedly observed ink while it settles.
            if self.tip is None and not self.waiting_for_side and repeats >= 2 and n > preview_ink:
                self.preview = key, mark.astype(np.uint8)
                preview_ink = n
            # A revision already passed the added-stroke test, including
            # compact late dots that occupy less than ten percent of the glyph.
            short_interval = stable_ink and (outside_moving or self.had_hand)
            required = 4 if short_interval or not expected_aspect else 8
            if short_interval and len(self.sample_times) == 3 and self.sample_times[-1]-self.sample_times[0] >= .25:
                required = 3
            elapsed = now-since if now is not None and since is not None else 0
            if repeats >= required or (repeats >= 4 and elapsed >= .65):
                if touches_edge:
                    # Preserve visible old ink on target change, even though this
                    # capture cannot be scored. Otherwise it can join the next glyph.
                    if not self.waiting_for_edge:
                        self.edge_capture = key,mark.astype(np.uint8)
                    self.waiting_for_edge = True
                    continue
                if expected_sides and expected_aspect and self.possible_half(mark,expected_aspect):
                    if not self.waiting_for_side:
                        self.partial_capture = key,mark.astype(np.uint8)
                        self.preview = self.partial_capture
                    self.waiting_for_side = True
                    continue
                seen = self.ink_seen[region][mark]
                percentile = len(seen)*9//10
                recent = int(seen.max() if previous else np.partition(seen, percentile)[percentile])
                if recent > self.last_submitted_ink and (newest is None or recent > newest[0]):
                    newest = recent,key,mark
        self.pending = next_pending
        if newest is None:
            return None
        self.last_submitted_ink,key,mark = newest
        if self.partial_capture is not None:
            # A submitted glyph replaces any held fragment within its crop.
            px,py,pw,ph = self.partial_capture[0]
            nx,ny,nw,nh = key
            if nx <= px+2 and ny <= py+2 and nx+nw >= px+pw-2 and ny+nh >= py+ph-2:
                self.partial_capture = None
        x,y,w,h = key
        region = np.s_[y:y+h,x:x+w]
        previous = self._overlapping_capture(key)
        if previous:
            del self.submitted[previous]
        if not expected_aspect:
            # Keep a small registration tolerance around already archived
            # strokes. A slight paper vibration must not attach them to a neighbour.
            self._remember_ink(region, mark)
            self.activity[region] = 0
        if not previous:
            self.cell_sizes.append(max(w,h))
            self.cell_sizes = self.cell_sizes[-8:]
        self.submitted[key] = (0, mark.copy())
        if len(self.submitted)>64:
            del self.submitted[next(iter(self.submitted))]
        return key,mark.astype(np.uint8)
