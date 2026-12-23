"""Deterministic shape score and a study overlay. Neither rates artistic quality."""
import cv2
import numpy as np

from .comparison import ink_mask
from .capture_lighting import ink_density


def glyph_coverage(image, anchor, size, *, character=None, reference=False, camera=False):
    """Use the measured glyph for alignment and the photo for ink detail."""
    mask, (x, y, width, height) = ink_mask(anchor, include_bbox=True, character=character, reference=reference)
    scale = (size-24)/max(width,height)
    offset_x = (size-width*scale)/2
    offset_y = (size-height*scale)/2
    mask_transform = np.array([[scale,0,offset_x],[0,scale,offset_y]])
    support = cv2.warpAffine(mask,mask_transform,(size,size),flags=cv2.INTER_LINEAR)
    inset = cv2.erode(support,np.ones((5,5),np.uint8)) > 200

    if image.shape[:2] != anchor.shape[:2]:
        camera = False
        h,w = image.shape[:2]
        # The edition importers add a border to the scoring image.
        if anchor.shape[:2] == (h+24,w+24):
            x,y = x-12,y-12
        elif anchor.shape[:2] == (2*(h+12),2*(w+12)):
            x,y,scale = x/2-6,y/2-6,scale*2
        else:
            # An unrelated crop cannot provide trustworthy pixel coordinates.
            image = anchor

    transform = np.array([[scale,0,offset_x-x*scale],[0,scale,offset_y-y*scale]])
    if camera and image.shape[:2] == anchor.shape[:2]:
        # Use the mask only for registration and to suppress unrelated marks.
        # Interpolate actual camera density, including pale bristles outside
        # the scoring contour. Never close or fill holes in the photograph.
        density = ink_density(image)
        alpha = cv2.warpAffine(density, transform, (size, size), flags=cv2.INTER_LINEAR)
        radius = max(3, min(14, round(2.5 * scale)))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
        band = cv2.dilate(support, kernel).astype(np.float32) / 255
        band = cv2.GaussianBlur(band, (0, 0), max(1., radius/3))
        return (band * np.clip((alpha - .02) / .98, 0, 1))[..., None]
    gray = cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    # Use an inverted intensity range for light characters on dark rubbings.
    tone = cv2.warpAffine(gray,transform,(size,size),flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    expanded = cv2.dilate(support,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(15,15)))
    near_edge = (expanded > 0) & (support == 0)
    core = tone[inset] if inset.any() else tone[support > 180]
    background = tone[near_edge]
    if core.size and background.size and np.median(core) > np.median(background):
        tone,core,background = 255-tone,255-core,255-background

    # The narrow support band suppresses paper texture and neighboring glyphs.
    # Within it, opacity comes from the original intensity, including faded ink.
    band = cv2.dilate(support,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7)))
    band = cv2.GaussianBlur(band,(5,5),0.9).astype(np.float32)/255
    if not core.size or not background.size:
        return (support.astype(np.float32)/255)[...,None]
    paper_level = np.percentile(background,65)
    ink_level = np.percentile(core,12)
    contrast = paper_level-ink_level
    if contrast < 16:
        return (support.astype(np.float32)/255)[...,None]
    alpha = np.clip((paper_level-tone-.15*contrast)/(.80*contrast),0,1)
    return (alpha*band)[...,None]


def study_overlay(practice, reference, *, original_practice=None, original_reference=None, character=None):
    size = 320
    ref_alpha = glyph_coverage(
        reference if original_reference is None else original_reference,reference,size,character=character,reference=True)
    practice_alpha = .76 * glyph_coverage(
        practice if original_practice is None else original_practice, practice, size,
        character=character, camera=original_practice is not None)
    base = 255 - 224*ref_alpha
    blue = np.array([225,145,68],np.float32)
    blend = base*(1-practice_alpha)+blue*practice_alpha
    return np.rint(blend).astype(np.uint8)


def match_score(metrics, source):
    if any(word in source for word in ('断裂', '缺损', '残损')):
        return {"value": None, "reason": "原拓标有缺损，保留对照，暂不计分"}
    pair = metrics.get('同字对比', {})
    if '归一化轮廓交并比' not in pair:
        return None
    iou = pair['归一化轮廓交并比']
    first, second = (metrics[name]['宽高比'] for name in ('习作', '参考'))
    components = {
        "墨迹重合": 2*iou/(1+iou),
        "宽高比例": min(first,second)/max(first,second),
        "横纵布白": 1-(pair['横向投影总变差']+pair['纵向投影总变差'])/2,
    }
    return {"version": "shape-v1", "value": round(100*sum(
        components[name]*weight for name,weight in zip(components,(.60,.20,.20))
    )), "components": {name: round(value*100) for name,value in components.items()}}
