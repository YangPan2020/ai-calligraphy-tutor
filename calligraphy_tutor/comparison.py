"""Image comparison, preserving aspect ratio; no aesthetic scoring."""
import cv2
import numpy as np

def horizontal_stroke(mask):
    height, width = mask.shape
    if width < 44 or height < 8 or width < 2.6 * height:
        return False
    binary = (mask != 0).astype(np.uint8)
    return cv2.connectedComponents(binary)[0] == 2 and np.mean(binary) >= .22


def _exclude_page_rule(mask, labels, stats, bounds):
    # A thin rule beside a short glyph can extend through the full page
    # crop. Require clear space between the line and the remaining strokes.
    x,y,w,h = bounds
    if len(stats) < 4:
        return
    for i,(left,_,width,height,_) in enumerate(stats[1:],1):
        if height < .95*h or width > .045*w or left not in (x, x+w-width):
            continue
        rest = mask.copy()
        rest[labels == i] = 0
        rx,_,rw,rh = cv2.boundingRect(rest)
        gap = rx-left-width if left == x else left-rx-rw
        if gap >= .08*w and rw >= .55*w and .35*h <= rh < .8*h:
            mask[labels == i] = 0
            return


def ink_mask(img, *, include_bbox=False, character=None, reference=False):
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    _,m=cv2.threshold(gray,0,255,cv2.THRESH_BINARY_INV|cv2.THRESH_OTSU)
    border=np.concatenate([m[0],m[-1],m[:,0],m[:,-1]])
    if np.mean(border>0)>.5: m=255-m
    n,l,s,_=cv2.connectedComponentsWithStats(m)
    out=np.zeros_like(m)
    for i in range(1,n):
        if s[i,cv2.CC_STAT_AREA]>=max(4,m.size*.0002):out[l==i]=255
    pts=cv2.findNonZero(out)
    if pts is None:raise ValueError('无有效墨迹')
    x,y,w,h=cv2.boundingRect(pts)
    if reference:
        _exclude_page_rule(out,l,s,(x,y,w,h))
        x,y,w,h=cv2.boundingRect(out)
    cropped = out[y:y+h,x:x+w]
    single_stroke = character == '一' and horizontal_stroke(cropped)
    if not .003 <= np.mean(out>0)<=.65 or (min(w,h)<20 and not single_stroke):
        raise ValueError('墨迹面积或尺寸异常')
    if x==0 or y==0 or x+w==m.shape[1] or y+h==m.shape[0]:raise ValueError('墨迹触边，请重新裁剪')
    return (cropped, (x,y,w,h)) if include_bbox else cropped

def centered_layout(shape, size):
    h,w = shape
    scale = (size-24)/max(h,w)
    w,h = max(1,round(w*scale)),max(1,round(h*scale))
    return (size-w)//2,(size-h)//2,w,h


def normalized(m,size=320, *, include_layout=False):
    x,y,w,h = centered_layout(m.shape,size)
    m=cv2.resize(m,(w,h),interpolation=cv2.INTER_NEAREST)>0
    out=np.zeros((size,size),bool);out[y:y+h,x:x+w]=m
    return (out, (x,y,w,h)) if include_layout else out

def compare(a,b, *, transforms=None, character=None):
    ink_a, bbox_a = ink_mask(a, include_bbox=True, character=character)
    ink_b, bbox_b = ink_mask(b, include_bbox=True, character=character, reference=True)
    a, layout_a = normalized(ink_a, include_layout=True)
    b, layout_b = normalized(ink_b, include_layout=True)
    if transforms is not None:
        transforms.update({
            'canvas': [a.shape[1], a.shape[0]],
            'practice': {'source_bbox_xywh': bbox_a, 'canvas_bbox_xywh': layout_a},
            'reference': {'source_bbox_xywh': bbox_b, 'canvas_bbox_xywh': layout_b},
            'coordinates': 'x, y, width, height in pixels; origin: top left',
            'regions': {},
        })
    both=a&b; union=a|b
    overlay=np.full((*a.shape,3),255,np.uint8)
    overlay[a&~b]=(30,30,220);overlay[b&~a]=(220,100,30);overlay[both]=(40,40,40)
    metrics = {
        '归一化轮廓交并比': round(float(both.sum() / union.sum()), 4),
        '仅习作区域比例': round(float((a & ~b).sum() / union.sum()), 4),
        '仅参考区域比例': round(float((b & ~a).sum() / union.sum()), 4),
        '说明': '等比缩放并居中。红色为仅习作，蓝色为仅参考，深灰为重合。百分比基于归一化图，不能作审美评分。',
    }
    for axis, name in ((0, '横向'), (1, '纵向')):
        projection_a = a.sum(axis=axis) / a.sum()
        projection_b = b.sum(axis=axis) / b.sum()
        metrics[name + '投影总变差'] = round(float(abs(projection_a - projection_b).sum() / 2), 4)
    midpoint = a.shape[0] // 2
    for y, y_name in ((0, '上'), (midpoint, '下')):
        for x, x_name in ((0, '左'), (midpoint, '右')):
            region = (slice(y, y + midpoint), slice(x, x + midpoint))
            name = y_name + x_name
            metrics[name + '象限墨密度差'] = round(float(a[region].mean() - b[region].mean()), 4)
            if transforms is not None:
                transforms['regions'][x_name + y_name] = {
                    'bbox_xywh': [x, y, midpoint, midpoint],
                    'practice_only_pixels': int((a[region] & ~b[region]).sum()),
                    'reference_only_pixels': int((b[region] & ~a[region]).sum()),
                }

    kernel = np.ones((3, 3), dtype=np.uint8)
    contours = []
    for mask in (a, b):
        eroded = cv2.erode(mask.astype(np.uint8), kernel).astype(bool)
        contours.append(mask & ~eroded)
    for src, dst, name in (
        (contours[0], contours[1], '习作至参考'),
        (contours[1], contours[0], '参考至习作'),
    ):
        distances = cv2.distanceTransform((~dst).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        metrics[name + '平均轮廓距离（归一化像素）'] = round(float(distances[src].mean()), 3)
    return metrics, overlay
