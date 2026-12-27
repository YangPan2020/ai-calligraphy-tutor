"""Contrast measurements for camera images of ink on paper."""
from dataclasses import dataclass

import cv2
import numpy as np


def paper_balance(patch, manual):
    """Estimate a fixed tracking LUT when starting a new writing area."""
    sample = patch[::4, ::4].reshape(-1, 3)
    if not sample.size:
        return None
    paper = np.percentile(sample, 75, axis=0)
    if paper.min() >= 165 and np.ptp(paper) < 45:
        return None
    if not manual and (paper.max() < 110 or paper.min() < 45):
        return None
    # For dark stock, an explicitly selected area disambiguates it from a desk.
    reverse = manual and paper.max() < 115
    if reverse:
        paper = 255 - paper
    values = np.arange(256, dtype=np.float32)[:, None]
    if reverse:
        values = 255 - values
    table = values * (235 / np.maximum(paper, 65))
    return np.clip(table, 0, 255).astype(np.uint8).reshape(256, 1, 3)


SHADOW_DRIFT = 3


@dataclass(frozen=True)
class FixedShadow:
    gain: np.ndarray
    template: np.ndarray
    x: int
    y: int

    def aligned_gain(self, view):
        if self.gain.shape != view.shape[:2]:
            return None
        margin = SHADOW_DRIFT
        h, w = self.template.shape
        window = view[self.y-margin:self.y+h+margin, self.x-margin:self.x+w+margin]
        gray = cv2.cvtColor(window, cv2.COLOR_BGR2GRAY)
        match = cv2.matchTemplate(gray, self.template, cv2.TM_CCOEFF_NORMED)
        _, confidence, _, (dx, dy) = cv2.minMaxLoc(match)
        if confidence < .7 or (dx == margin and dy == margin):
            return self.gain
        transform = np.float32([[1, 0, dx-margin], [0, 1, dy-margin]])
        return cv2.warpAffine(self.gain, transform, view.shape[1::-1], flags=cv2.INTER_NEAREST, borderValue=1)


def fixed_shadow_reference(view, bounds, skin):
    """Calibrate broad, mid-tone cast shadows against the surrounding paper."""
    if bounds is None:
        return None
    x, y, w, h = bounds
    if min(w, h) < 40:
        return None
    gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    region = np.s_[y+3:y+h-3, x+3:x+w-3]
    patch = gray[region]
    paper = np.percentile(patch[::3, ::3], 75)
    if paper < 172:
        return None
    # A bracket can run across several character cells and has a broad body.
    # A line of ink or a small existing glyph must not set the light reference.
    core_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    clear = skin[region] == 0
    for level in (.78, .72, .64):
        # Use a stronger cutoff if broad grey paper and the shadow merge.
        dim = ((patch < level*paper) & clear).astype(np.uint8)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(dim)
        core = cv2.erode(dim, core_kernel) != 0
        areas = np.bincount(labels[core], minlength=len(stats))
        _, _, widths, heights, pixels = stats.T
        shade = ((np.maximum(widths, heights) > .49*min(view.shape[:2])) &
                 (areas >= 16) & (pixels <= .18*patch.size))
        shade[0] = False
        if shade.any():
            break
    else:
        return None
    silhouette = np.zeros_like(gray)
    silhouette[region] = shade[labels]
    # Include the soft transition, using each pixel's own reference brightness.
    support = cv2.dilate(silhouette, np.ones((5, 5), np.uint8)) != 0
    baseline = np.where(support, gray, 255).astype(np.float32)
    gain = np.maximum(1, min(235, paper)/np.maximum(baseline, 52))
    sx, sy, sw, sh = cv2.boundingRect(silhouette)
    left, top = max(SHADOW_DRIFT, sx-6), max(SHADOW_DRIFT, sy-6)
    right = min(gray.shape[1]-SHADOW_DRIFT, sx+sw+6)
    bottom = min(gray.shape[0]-SHADOW_DRIFT, sy+sh+6)
    return FixedShadow(gain, gray[top:bottom,left:right].copy(), left, top)


def light_on_dark(image):
    """Use the paper margin of a single crop to determine ink polarity."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    margin = np.concatenate((gray[0], gray[-1], gray[:, 0], gray[:, -1]))
    paper = np.median(margin)
    return paper < 125 and np.percentile(gray, 98) - paper > max(42, paper - np.percentile(gray, 2))


def paper_contrast(image):
    """Estimate the paper per channel, without smoothing the measured strokes."""
    size = max(17, min(41, (min(image.shape[:2]) // 4) | 1))
    background = cv2.morphologyEx(image, cv2.MORPH_CLOSE, np.ones((size, size), np.uint8))
    paper = cv2.blur(background, (7, 7)).astype(np.float32)
    # Downweight noisy channels with very little signal on tinted paper.
    contrast = np.max((paper - image) / np.maximum(paper, 90), axis=2)
    return np.clip(contrast, 0, 1)


def ink_density(crop):
    """Continuous optical contrast, including light washes and dry brush gaps."""
    source = 255 - crop if light_on_dark(crop) else crop
    contrast = paper_contrast(source)
    # A broad ink pool can be wider than the local window. A conservative
    # floor from the paper margin keeps the centre of such strokes intact.
    gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
    border = np.concatenate((gray[0], gray[-1], gray[:, 0], gray[:, -1]))
    low, middle = np.percentile(border, (10, 50))
    floor = max(1., float(low - (middle - low) * .5))
    return np.maximum(contrast, 1 - gray.astype(np.float32) / floor)


def clipped_edges(ink):
    """Ignore isolated edge specks and tapered tips, flag continuous cuts."""
    minimum = max(4, round(min(ink.shape) * .03))
    edges = (('上', ink[0]), ('下', ink[-1]), ('左', ink[:, 0]), ('右', ink[:, -1]))
    clipped = []
    for name, line in edges:
        # Pad with paper to count corner runs. The gap includes one endpoint.
        gaps = np.flatnonzero(~np.pad(line.astype(bool), 1))
        if np.any(np.diff(gaps) > minimum):
            clipped.append(name)
    return clipped


def recognition_tones(crop, support, *, density=None):
    """Prepare an independent OCR copy. Never use it to display the artwork."""
    if density is None:
        density = ink_density(crop)
    visible = density[support & (density > .12)]
    # Lift only weak-contrast writing. Preserve tone differences in dense ink.
    peak = float(np.percentile(visible, 90)) if visible.size else 1.
    gain = np.clip(.79 / max(.1, peak), 1., 2.5)
    tones = np.rint(255 * (1 - np.clip((density - .035) * gain, 0, 1))).astype(np.uint8)
    if gain == 1 and not light_on_dark(crop):
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        dense = (gray < 145) & (density > .43)
        tones[dense] = np.minimum(tones[dense], gray[dense])
    return cv2.cvtColor(np.where(support, tones, np.uint8(255)), cv2.COLOR_GRAY2BGR)


def glare_in_ink(image, support):
    """A hint only. Bright gaps can also be genuine dry brush texture."""
    if image is None or support is None or image.shape[:2] != support.shape or light_on_dark(image):
        return False
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    ink = ((support != 0) & (gray < 125)).astype(np.uint8)
    size = max(5, min(11, (min(gray.shape) // 11) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    enclosed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, kernel) != 0
    count = np.count_nonzero((gray >= 218) & enclosed)
    return count >= max(15, .03 * np.count_nonzero(ink))


def _edge_strength(gray, local):
    # Stroke gradients within the measured character, excluding desk edges.
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    return float(np.percentile(cv2.magnitude(dx, dy)[local], 90))


def choose_clear_capture(current, earlier, support):
    """Select one intact frame. Never synthesize ink or average brush texture."""
    if len(earlier) != 2 or support is None or support.shape != current.shape[:2]:
        return current
    if any(frame.shape != current.shape for frame in earlier):
        return current
    gray = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    local = cv2.dilate((support > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) != 0
    if not local.any():
        return current
    old, recent = (cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) for frame in earlier)
    if np.mean(cv2.absdiff(old, recent) > 28) > .01:
        return current
    delta = cv2.absdiff(recent, gray)
    # Mild defocus affects transitions without moving the stroke. Prefer
    # an earlier, sharper exposure only when the footprint is unchanged.
    if (delta.max() < 75 and delta.mean() < 6 and
            np.count_nonzero((gray < 135) != (recent < 135)) <= max(2, .005*local.sum())):
        strength = _edge_strength(gray, local)
        if strength > 50 and _edge_strength(recent, local) > strength * 1.10:
            return earlier[-1]
        return current
    # A departing tip or a new detached mark must not change the frame.
    size = max(7, min(21, (min(gray.shape) // 8) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    ink = ((gray < 145) & local).astype(np.uint8)
    enclosed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, kernel) != 0
    bright = (gray >= 225) & enclosed
    if not bright.any() or light_on_dark(current):
        return current
    changed = delta > 28
    if changed.mean() > .025 or np.count_nonzero((recent.astype(np.int16) - gray) > 45) > 2:
        return current
    recovered = bright & (recent < 140) & (old < 140)
    if recovered.sum() < max(6, changed.sum() * .40):
        return current
    if np.count_nonzero(changed & ~local) > 3:
        return current
    return earlier[-1]
