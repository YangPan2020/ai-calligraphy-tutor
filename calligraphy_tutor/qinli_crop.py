"""Extract a rubbing glyph from approved components of its original crop."""

import cv2
import numpy as np

QINLI_CROP_METHOD = 'qinli-original-components-1'
TEXTURED_RUBBING_METHOD = 'dpm-rubbing-texture-1'


def isolate_rubbing(crop, seeds, cutoff):
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    mask = cv2.GaussianBlur(gray, (3, 3), .48) >= cutoff
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    height, width = gray.shape
    selected = {int(labels[y, x]) for x, y in seeds if 0 <= x < width and 0 <= y < height}
    if not selected or 0 in selected or any(
            not (0 <= x < width and 0 <= y < height) for x, y in seeds):
        raise ValueError('选定笔画落点不在原图墨迹区')
    ink = np.isin(labels, list(selected)).astype(np.uint8)
    foreign = stats[:, cv2.CC_STAT_AREA] >= 10
    foreign[0] = False
    foreign[list(selected)] = False
    return frame_rubbing(crop, ink, foreign[labels])


def frame_rubbing(crop, ink, foreign):
    height, width = crop.shape[:2]
    x, y, w, h = cv2.boundingRect(ink)
    margin = min(max(3, round(max(w, h) * .055)), x, y, width - x - w, height - y - h)
    if margin < 3:
        raise ValueError('所选笔画贴近裁框边缘')
    region = np.s_[y-margin:y+h+margin, x-margin:x+w+margin]
    preview = crop[region].copy()
    scoring = cv2.cvtColor(255 - 255 * ink[region], cv2.COLOR_GRAY2BGR)

    # Keep the source stone texture around the glyph. Replace only disconnected
    # bright components left inside the preview by neighboring strokes or rules.
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    protect = cv2.dilate(ink, kernel)
    unwanted = cv2.dilate(foreign.astype(np.uint8), kernel) & (1 - protect)
    unwanted = unwanted[region]
    if np.any(unwanted):
        preview = cv2.inpaint(preview, unwanted, 3, cv2.INPAINT_TELEA)
    return preview, scoring
