"""Recover whole glyph crops from an original page and approximate OCR boxes."""

import cv2
import numpy as np

from .capture_lighting import clipped_edges


def page_ink_mask(page):
    gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    span = max(17, min(101, round(min(gray.shape)*.075) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (span, span))
    background = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
    background = cv2.blur(background, (9, 9))
    ink = ((gray < background*.76) & (background >= 80)).astype(np.uint8)

    # Dark strips of desk beside the paper can run through several cells.
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    x, y, w, h, _ = stats.T
    horizontal = ((y == 0) | (y+h == height)) & (w > .13*width) & (h < .08*height) & (w >= 6*h)
    vertical = ((x == 0) | (x+w == width)) & (h > .20*height) & (w < .10*width) & (h >= 6*w)
    border = horizontal | vertical
    border[0] = False
    ink[border[labels]] = 0
    return ink


def _gutter(ink, box, neighbour, axis):
    if axis == 1:
        ink = ink.T
        box = (box[1], box[0], box[3], box[2])
        neighbour = (neighbour[1], neighbour[0], neighbour[3], neighbour[2])
    x0, y0, x1, y1 = box
    left, top, right, bottom = neighbour
    middle = (x0+x1+left+right)/4
    radius = max(4, min(x1-x0, right-left)*.22)
    first = max(1, round(middle-radius))
    last = min(ink.shape[1]-2, round(middle+radius))
    values = ink[max(y0,top):min(y1,bottom), first-1:last+2].mean(axis=0)
    projection = np.convolve(values, np.ones(3)/3, 'valid')
    positions = np.arange(first, last+1)
    return int(positions[np.argmin(projection + .035*np.abs(positions-middle)/radius)])


def expand_glyph_box(ink, box, neighbours):
    """Recover detached marks and cut strokes within neighbouring paper gutters."""
    x, y, right, bottom = box
    w, h = right-x, bottom-y
    height, width = ink.shape
    center = ((x+right)/2, (y+bottom)/2)
    limits = [max(0, round(x-w*.31)), max(0, round(y-h*.31)),
              min(width, round(right+w*.31)), min(height, round(bottom+h*.31))]
    nearest = {}
    for other in neighbours:
        if other == box:
            continue
        for axis in (0, 1):
            cross = 1-axis
            overlap = min(box[cross+2],other[cross+2])-max(box[cross],other[cross])
            cross_span = min(box[cross+2]-box[cross], other[cross+2]-other[cross])
            distance = (other[axis]+other[axis+2])/2-center[axis]
            span = min(box[axis+2]-box[axis], other[axis+2]-other[axis])
            if overlap < .4*cross_span or abs(distance) < .45*span:
                continue
            side = axis+2 if distance > 0 else axis
            if side not in nearest or abs(distance) < nearest[side][0]:
                nearest[side] = abs(distance), other
    for side, (_, other) in nearest.items():
        border = _gutter(ink, box, other, side%2)
        limits[side] = min(limits[side], border) if side >= 2 else max(limits[side], border)

    lx, ty, rx, by = limits
    if min(rx-lx, by-ty) < 12:
        return box
    _, labels, stats, centers = cv2.connectedComponentsWithStats(ink[ty:by, lx:rx])
    chosen = np.zeros(len(stats), dtype=bool)
    trim = []
    largest = max(stats[1:, cv2.CC_STAT_AREA], default=0)
    for label, (px, py, pw, ph, area) in enumerate(stats[1:], 1):
        if area < max(9,w*h*.00065):
            continue
        cx, cy = centers[label]+(lx,ty)
        if ((abs(cx-center[0])/(w*.75))**2+(abs(cy-center[1])/(h*.75))**2 > 1.2
                or (pw>1.18*w and ph<.07*h) or (ph>1.18*h and pw<.07*w)):
            continue
        # A neighbour or the desk can leave a small tail across a cell edge.
        if area < .14*largest and ((px == 0 and cx < x) or (py == 0 and cy < y)
                or (lx+px+pw == rx and cx >= right) or (ty+py+ph == by and cy >= bottom)):
            trim.append((px, py, pw, ph))
            continue
        chosen[label] = True
    px, py, pw, ph = cv2.boundingRect(chosen[labels].astype(np.uint8))
    if not pw or not ph:
        return box
    pad = max(4, round(min(w,h)*.055))
    left, top, right, bottom = max(0,px-pad), max(0,py-pad), min(rx-lx,px+pw+pad), min(by-ty,py+ph+pad)
    for a,b,tw,th in trim:
        if b < bottom and b+th > top:
            if a+tw <= px:
                left = max(left,a+tw)
            elif a >= px+pw:
                right = min(right,a)
        if a < right and a+tw > left:
            if b+th <= py:
                top = max(top,b+th)
            elif b >= py+ph:
                bottom = min(bottom,b)
    return int(lx+left), int(ty+top), int(lx+right), int(ty+bottom)


def glyph_clipped_edges(ink, box):
    """Check physical frame edges and strokes continuing across a crop edge."""
    x, y, right, bottom = box
    height, width = ink.shape
    edges = ink[y:bottom,x:right].copy()
    if y:
        edges[0] &= ink[y-1,x:right]
    if bottom < height:
        edges[-1] &= ink[bottom,x:right]
    if x:
        edges[:,0] &= ink[y:bottom,x-1]
    if right < width:
        edges[:,-1] &= ink[y:bottom,right]
    return clipped_edges(edges)
