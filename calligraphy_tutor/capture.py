"""Own camera I/O on a worker and publish only the most recent frame."""
import json
import subprocess
import sys
import threading
import time
from queue import Empty, Full, Queue

import cv2
import numpy as np

from .camera_controls import apply_control, read_controls, set_zoom_step
from .writing_tracker import find_paper

from .paths import PROJECT_ROOT
from .platform_support import CAMERA_BACKENDS
CAMERA_START_TIMEOUT = 25
AUTO = '自动（最高可用）'
NATIVE = '设备默认（快速连接）'
RESOLUTIONS = {
    AUTO: None,
    NATIVE: None,
    '4K · 3840 × 2160': (3840, 2160),
    '8MP · 3264 × 2448': (3264, 2448),
    '8MP · 3280 × 2464': (3280, 2464),
    '5MP · 2592 × 1944': (2592, 1944),
    '2K · 2560 × 1440': (2560, 1440),
    '3MP · 2048 × 1536': (2048, 1536),
    '1080P · 1920 × 1080': (1920, 1080),
    '1280 × 1024': (1280, 1024),
    '1280 × 960': (1280, 960),
    '720P · 1280 × 720': (1280, 720),
    '1024 × 768': (1024, 768),
    '800 × 600': (800, 600),
    '640 × 480': (640, 480),
}


MJPG = cv2.VideoWriter_fourcc(*'MJPG')
YUY2 = cv2.VideoWriter_fourcc(*'YUY2')
MIN_TRACKING_FPS = 10
TARGET_FPS = 30
DEFAULT_STREAM_SIZE = (1920, 1080)
SYSTEM_PICTURE_CONTROLS = ('brightness', 'contrast', 'sharpness', 'saturation')
HIGH_HIGHLIGHT_FRACTION = .13
TARGET_HIGHLIGHT_FRACTION = .11


def _meter_samples(frame, region=None):
    """Sample native luminance, omitting edges of the selected working area."""
    h, w = frame.shape[:2]
    if region is not None:
        x, y, width, height = region
        if 0 <= x < x+width <= w and 0 <= y < y+height <= h:
            frame = frame[y:y+height, x:x+width]
            h, w = frame.shape[:2]
    step = max(1, min(h, w)//65)
    sample = frame[h//8:7*h//8:step, w//8:7*w//8:step]
    return cv2.cvtColor(sample, cv2.COLOR_BGR2GRAY) if sample.size else np.empty((0,0), np.uint8)


def highlight_clip(frame, region=None):
    levels = _meter_samples(frame, region)
    if not levels.size:
        return 0., 0.
    # Use the brighter part of the writing area. Sleeves and the desk
    # can dominate the median even when the paper has lost its detail.
    return float(np.mean(levels >= 245)), float(np.percentile(levels, 85))


def _correct_startup_exposure(device, frame, stopped, *, region=None, min_paper_tone=165):
    """Try shorter Windows exposure settings and keep a measured improvement."""
    if highlight_clip(frame, region)[0] < HIGH_HIGHLIGHT_FRACTION:
        return True, frame, None
    fresh, _ = _stable_frame(device, stopped)
    if fresh is None:
        return False, None, None
    clipped, middle = highlight_clip(fresh, region)
    value, automatic = read_controls(device)['exposure']
    # Negative integral readings are the Windows log2 exposure scale.
    # Some drivers expose the exposure value without an auto-mode readback.
    if (clipped < HIGH_HIGHLIGHT_FRACTION or middle < 205 or value is None
            or not -11 <= value <= -1 or value != round(value)):
        return True, fresh, None
    best = None
    modified = False
    for setting in range(int(value) - 1, max(-13, int(value) - 4), -1):
        if stopped.is_set() or not apply_control(device, 'exposure', 'set', setting)[0]:
            break
        modified = True
        corrected, _ = _stable_frame(device, stopped)
        if corrected is None:
            break
        new_clip, new_middle = highlight_clip(corrected, region)
        if new_middle < min_paper_tone:
            break
        if new_clip < (best[0] if best else .80 * clipped):
            best = new_clip, setting, corrected
        if best and new_clip <= TARGET_HIGHLIGHT_FRACTION:
            # Another whole exposure stop could make the page needlessly dark.
            return True, corrected, setting
    if best:
        _, setting, _ = best
        if apply_control(device, 'exposure', 'set', setting)[0]:
            restored, _ = _stable_frame(device, stopped)
            if restored is not None:
                return True, restored, setting
    if not modified:
        return True, fresh, None
    if automatic is not True or not apply_control(device, 'exposure', 'auto')[0]:
        apply_control(device, 'exposure', 'set', value)
    restored, _ = _stable_frame(device, stopped)
    return restored is not None, restored, None


def _guard_system_exposure(device, frame, stopped):
    """Keep Windows picture sliders and intervene only on strongly clipped paper."""
    height,width = frame.shape[:2]
    scale = min(1.,352/max(height,width))
    mini = cv2.resize(frame,(round(width*scale),round(height*scale)),interpolation=cv2.INTER_AREA)
    paper = find_paper(mini)
    if paper is None:
        return True,None
    x,y,w,h = paper
    sx,sy = width/mini.shape[1],height/mini.shape[0]
    left,top = round(x*sx),round(y*sy)
    region = left,top,round((x+w)*sx)-left,round((y+h)*sy)-top
    levels = _meter_samples(frame,region)
    if not levels.size or np.mean(levels >= 250) < .32:
        return True,None
    _, automatic = read_controls(device)['exposure']
    enabled = automatic is not True and apply_control(device,'exposure','auto')[0]
    if enabled:
        frame, _ = _stable_frame(device,stopped)
        if frame is None:
            return False,None
    ready, _, actual = _correct_startup_exposure(device,frame,stopped,region=region,min_paper_tone=185)
    if actual is not None:
        return ready,f'沿用 Windows 画质，已缩短曝光（{actual:g}）以保留纸面亮部。'
    return ready,'已恢复摄像头自动曝光。' if enabled else None


def _try_contrast(device, frame, stopped, region):
    """Lower device contrast only when a fresh capture reveals more detail."""
    original = _meter_samples(frame, region)
    if not original.size:
        return True, frame, None, ''
    bright = original >= 245
    dark_fraction = float(np.mean(original <= 20))
    if bright.mean() < HIGH_HIGHLIGHT_FRACTION or dark_fraction < .15:
        return True, frame, None, ''
    value, _ = read_controls(device)['contrast']
    if value is None or value <= 0 or stopped.is_set():
        return True, frame, None, ''
    target = int(value * .8)
    if not apply_control(device, 'contrast', 'set', target)[0]:
        return True, frame, None, ''

    adjusted, _ = _stable_frame(device, stopped)
    if adjusted is not None and adjusted.shape == frame.shape:
        levels = _meter_samples(adjusted, region)
        # Measure local detail inside formerly bright patches. Merely
        # mapping a flat white patch to a flat grey patch adds no detail.
        interior = cv2.erode(bright.astype(np.uint8), np.ones((3,3), np.uint8)) != 0
        texture = cv2.Laplacian(levels, cv2.CV_32F)
        baseline = cv2.Laplacian(original, cv2.CV_32F)
        clipped, tone = highlight_clip(adjusted, region)
        newly_visible = (np.abs(texture) >= 4) & (np.abs(baseline) < 4) & interior
        if (clipped <= .8*bright.mean() and tone >= 165
                and np.mean(levels <= 20) <= dark_fraction + .02
                and newly_visible.sum() >= max(5, .03*interior.sum())):
            return True, adjusted, 'contrast', f'已降低对比度（{target}），亮部细节有所恢复。'
    apply_control(device, 'contrast', 'set', value)
    restored, _ = _stable_frame(device, stopped)
    return restored is not None, restored, None, ''


def _reduce_paper_highlights(device, frame, stopped, *, windows, region=None):
    """Measure the effect on incoming frames before keeping a hardware change."""
    if windows:
        ok, frame, exposure = _correct_startup_exposure(device, frame, stopped, region=region)
        if not ok or exposure is not None:
            message = f'已缩短曝光（{exposure:g}）。' if exposure is not None else ''
            return ok, frame, 'exposure', message
    clipped, paper = highlight_clip(frame, region)
    if clipped < HIGH_HIGHLIGHT_FRACTION or paper < 205:
        return True, frame, None, ''
    gain, _ = read_controls(device)['gain']
    if gain is None or gain <= 0:
        return _try_contrast(device, frame, stopped, region)
    modified = False
    for target in dict.fromkeys((int(gain * .75), int(gain * .50))):
        if stopped.is_set():
            break
        if not apply_control(device, 'gain', 'set', target)[0]:
            continue
        modified = True
        adjusted, _ = _stable_frame(device, stopped)
        if adjusted is None:
            break
        bright, tone = highlight_clip(adjusted, region)
        if tone >= 165 and bright <= .8 * clipped:
            return True, adjusted, 'gain', f'已降低增益（{target}）。'
        if tone < 165:
            break
    if modified:
        apply_control(device, 'gain', 'set', gain)
        frame, _ = _stable_frame(device, stopped)
        if frame is None:
            return False, None, None, ''
    return _try_contrast(device, frame, stopped, region)


def _zoomed_sheet(frame, region):
    """Check that the same sheet got larger and all four edges are visible."""
    h, w = frame.shape[:2]
    x, y, pw, ph = region
    small = cv2.resize(frame, (320, max(1, round(320*h/w))), interpolation=cv2.INTER_AREA)
    sheet = find_paper(small)
    if not sheet:
        return False
    ax, ay, aw, ah = sheet
    sh, sw = small.shape[:2]
    width_scale, height_scale = aw*w/(sw*pw), ah*h/(sh*ph)
    return (ax >= .02*sw and ay >= .02*sh and ax+aw <= .98*sw and ay+ah <= .98*sh
            and min(width_scale, height_scale) >= 1.025
            and abs(width_scale-height_scale) <= .20
            and abs((ax+aw/2)/sw - (x+pw/2)/w) < .12
            and abs((ay+ah/2)/sh - (y+ph/2)/h) < .12)


def _remap_writing_area(before, after, region, *, zooming_in_only=True):
    """Locate the user's writing mat in a full frame after device zoom."""
    height, width = before.shape[:2]
    small_width = min(480, width)
    small_height = max(1, round(height*small_width/width))
    sx, sy = small_width/width, small_height/height
    sift = cv2.SIFT_create(nfeatures=600)

    def features(frame):
        small = cv2.resize(frame, (small_width,small_height), interpolation=cv2.INTER_AREA)
        return sift.detectAndCompute(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), None)

    source, first = features(before)
    dest, second = features(after)
    if first is None or second is None or len(second) < 2:
        return None
    matches = [pair[0] for pair in cv2.BFMatcher().knnMatch(first, second, k=2)
               if len(pair) == 2 and pair[0].distance < .72*pair[1].distance]
    if len(matches) < 12:
        return None
    points = np.float32([source[m.queryIdx].pt for m in matches])
    moved = np.float32([dest[m.trainIdx].pt for m in matches])
    transform, valid = cv2.estimateAffinePartial2D(points,moved,method=cv2.RANSAC,
                                                  ransacReprojThreshold=1.8)
    if transform is None or valid is None or valid.sum() < 12 or valid.mean() < .45:
        return None
    spread = np.ptp(points[valid.ravel() != 0], axis=0)
    x,y,w,h = region
    if spread[0] < .25*w*sx or spread[1] < .25*h*sy:
        return None
    minimum = 1.025 if zooming_in_only else .35
    maximum = 2.0 if zooming_in_only else 3.0
    if not minimum <= transform[0,0] <= maximum or abs(transform[0,1]) > .05:
        return None
    corners = np.float32([[x*sx,y*sy],[(x+w)*sx,y*sy],
                          [(x+w)*sx,(y+h)*sy],[x*sx,(y+h)*sy]])
    corners = cv2.transform(corners[None,:,:], transform)[0]
    left, top = corners.min(axis=0)
    right, bottom = corners.max(axis=0)
    if (left < .015*small_width or right > .985*small_width
            or top < .015*small_height or bottom > .985*small_height):
        return None
    left, top = int(np.floor(left/sx)), int(np.floor(top/sy))
    right, bottom = int(np.ceil(right/sx)), int(np.ceil(bottom/sy))
    return left, top, right-left, bottom-top


def _manual_zoom_step(device, current, target):
    """Try the requested value and nearby device steps without scanning the range."""
    direction = 1 if target > current else -1
    increments = (.01, .05, .1) if 0 < current < 1 else (1, 5, 10, 20)
    positions = (target, (target+current)/2, (target+3*current)/4)
    candidates = dict.fromkeys([target] + [round(round(position/step)*step, 2)
                                           for position in positions for step in increments])
    for value in candidates:
        if value < 0 or (value-current)*direction <= 0:
            continue
        actual = set_zoom_step(device, value)
        if actual is not None and (actual-current)*direction > 0:
            return actual
        if actual is not None and actual != current:
            return set_zoom_step(device, current)
    return current


def _zoom_to_paper(device, frame, stopped, region, *, writing_mat=False):
    """Try actual device zoom steps while keeping the full frame and sheet."""
    h, w = frame.shape[:2]
    if region is None:
        return True, frame, None, 'waiting', None
    x, y, pw, ph = region
    if pw <= 0 or ph <= 0 or x < 0 or y < 0 or x+pw > w or y+ph > h:
        return True, frame, None, 'waiting', None
    dx = max(abs(x-w/2), abs(x+pw-w/2), 1)
    dy = max(abs(y-h/2), abs(y+ph-h/2), 1)
    scale = min(.475*w/dx, .475*h/dy, 1.45)
    if scale < 1.045:
        return True, frame, None, 'edge', None
    value, _ = read_controls(device)['zoom']
    if value is None or value < 0:
        return True, frame, None, 'unsupported', None

    step = max(1, int(max(10, value) * (scale-1)))
    attempted = set()
    reason = 'unsupported'
    for delta in dict.fromkeys((step, max(1, step//2), 1)):
        if stopped.is_set():
            break
        actual = set_zoom_step(device, value+delta)
        if actual is None or actual == value:
            continue
        if actual > value and actual not in attempted:
            attempted.add(actual)
            # The motor or a driver buffer may still be settling after the write.
            for _ in range(2):
                adjusted, _ = _stable_frame(device, stopped)
                if adjusted is None:
                    break
                if adjusted.shape != frame.shape:
                    break
                if writing_mat:
                    remapped = _remap_writing_area(frame, adjusted, region)
                    if remapped is not None:
                        return True, adjusted, actual, 'applied', remapped
                elif _zoomed_sheet(adjusted, region):
                    return True, adjusted, actual, 'applied', None
        reason = 'unverified'
        if set_zoom_step(device, value) != value:
            return False, None, None, 'restore_failed', None
        restored, _ = _stable_frame(device, stopped)
        if restored is None:
            return False, None, None, 'restore_failed', None
        frame = restored
    return True, frame, None, reason, None


PAPER_ZOOM_MESSAGES = {
    'waiting': '等待检测到稳定的整张纸。',
    'edge': '书写区已靠近取景边缘，继续变焦可能切边。重新居中后会再尝试。',
    'unsupported': '当前设备或采集后端未提供可用的变焦档位，保持完整画面。',
    'unverified': '变焦后未能确认完整书写区，已恢复原取景。',
    'manual': '正在使用手动变焦设置。',
}


def _property(device, prop):
    try:
        value = float(device.get(prop))
        return value if 0 < value < 2**32 else None
    except (AttributeError, cv2.error, KeyError, TypeError, ValueError):
        return None


def stream_format(device):
    code = _property(device, cv2.CAP_PROP_FOURCC)
    if code:
        name = int(code).to_bytes(4, 'little')
        if all(32 <= c < 127 for c in name):
            return name.decode('ascii')
    return None


def _stable_frame(device, stopped):
    """Check the received dimensions and time two intervals after a mode change."""
    previous = None
    for _ in range(4):
        if stopped.is_set():
            break
        ok, frame = device.read()
        if not ok or frame is None:
            break
        now = time.monotonic()
        if previous != frame.shape[:2]:
            previous = frame.shape[:2]
            first, count = now, 1
            continue
        count += 1
        if count == 3:
            # Buffered frames alone cannot establish throughput.
            elapsed = now - first
            fps = 2 / elapsed if elapsed > .015 else _property(device, cv2.CAP_PROP_FPS)
            return frame, fps
    return None, None


def _configure(device, size, transport, fps):
    if transport and _property(device, cv2.CAP_PROP_FOURCC) != transport:
        device.set(cv2.CAP_PROP_FOURCC, transport)
    device.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
    device.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
    # Some Windows drivers reset compression when the frame size changes.
    if transport and _property(device, cv2.CAP_PROP_FOURCC) != transport:
        device.set(cv2.CAP_PROP_FOURCC, transport)
    if fps:
        try:
            device.set(cv2.CAP_PROP_FPS, fps)
        except (cv2.error, KeyError, TypeError, ValueError):
            pass


def first_camera_frame(device, stopped, resolution=AUTO, *, preview=None, probe_seconds=20):
    """Prefer the largest usable live feed. An explicit size takes priority over speed."""
    requested = RESOLUTIONS[resolution]
    ok, frame = device.read()
    if stopped.is_set():
        return False, None
    if resolution == NATIVE:
        return ok, frame
    original = frame.shape[1::-1] if ok and frame is not None else None
    if original and preview is not None:
        preview(frame)
    codec = _property(device, cv2.CAP_PROP_FOURCC)
    original_fps = _property(device, cv2.CAP_PROP_FPS)
    original_area = original[0]*original[1] if original else 0
    sizes = {size for size in RESOLUTIONS.values() if size}
    if requested:
        sizes = {size for size in sizes if size[0] <= requested[0] and size[1] <= requested[1]}
    elif original and original_area >= max(w*h for w,h in sizes) and (
            not original_fps or original_fps >= MIN_TRACKING_FPS):
        return True, frame
    if original and (not requested or (original[0] <= requested[0] and original[1] <= requested[1])):
        sizes.add(original)

    # On USB 2.0 the very same sensor can expose 30 fps MJPG and 4 fps YUY2.
    # Probe compressed modes before accepting the first high-resolution frame.
    codecs = (MJPG, codec) if codec != MJPG else (MJPG, YUY2)
    best = None
    deadline = time.monotonic() + probe_seconds
    for size in sorted(sizes, key=lambda s: (s == requested, s[0]*s[1]), reverse=True):
        if best and best[0][1] and best[0][2] > size[0]*size[1]:
            break
        rates = (TARGET_FPS, 15, 10) if size[0] * size[1] >= 7_000_000 else (TARGET_FPS,)
        for transport, fps in ((codec, rate) for codec in codecs for rate in rates):
            if stopped.is_set():
                return False, None
            if time.monotonic() >= deadline:
                break
            try:
                _configure(device, size, transport, fps)
                candidate, rate = _stable_frame(device, stopped)
            except (AttributeError, cv2.error, KeyError, TypeError, ValueError):
                continue
            if candidate is None:
                continue
            actual = candidate.shape[1::-1]
            if requested and (actual[0] > requested[0] or actual[1] > requested[1]):
                continue
            fast = rate is None or rate >= MIN_TRACKING_FPS
            rank = (actual == requested, fast, actual[0] * actual[1])
            if actual == size and fast:
                return True, candidate
            if best is None or rank > best[0]:
                best = rank, actual, size, transport, fps
        if requested == size and best and best[1] == requested:
            break

    # A driver may silently substitute a different size. Reopen only a mode
    # that actually delivered frames, and verify it again before publishing.
    if stopped.is_set():
        return False, None
    if best:
        _, actual, size, transport, fps = best
        try:
            _configure(device, size, transport, fps)
            frame, _ = _stable_frame(device, stopped)
            if frame is not None and frame.shape[1::-1] == actual:
                return True, frame
        except (AttributeError, cv2.error, KeyError, TypeError, ValueError):
            pass
    if stopped.is_set() or original is None:
        return False, None
    try:
        _configure(device, original, codec, original_fps)
        frame, _ = _stable_frame(device, stopped)
        if frame is not None:
            return True, frame
    except (AttributeError, cv2.error, KeyError, TypeError, ValueError):
        pass
    return False, None


def _read_exact_mode(device, stopped, backend, size, *, fast_mjpg=False):
    transport_options = (MJPG,) if fast_mjpg else (MJPG, _property(device, cv2.CAP_PROP_FOURCC), YUY2)
    rates = (None, 30, 15, 10) if size[0]*size[1] >= 7_000_000 else (None, 30)
    fallback = None
    for transport in dict.fromkeys(transport_options):
        for rate in rates:
            if stopped.is_set():
                return None
            _configure(device, size, transport, rate)
            frame, measured = _stable_frame(device, stopped)
            if frame is not None and frame.shape[1::-1] == size:
                codec = _property(device, cv2.CAP_PROP_FOURCC)
                if fast_mjpg and (codec != MJPG or measured is None or measured < MIN_TRACKING_FPS):
                    continue
                mode = dict(backend=backend, width=size[0], height=size[1], fourcc=codec,
                            fps=rate or _property(device, cv2.CAP_PROP_FPS))
                if codec == MJPG:
                    return mode
                fallback = fallback or mode
    return fallback


def _probe_windows_mode(stopped, index, backends, size, *, fast_mjpg=False):
    """Bound a Windows camera driver's native calls with a disposable process."""
    fallback = None
    for backend in backends:
        if stopped.is_set():
            return None
        command = [sys.executable, '-B', '-m', 'calligraphy_tutor.capture',
                   str(index), str(backend), str(size[0]), str(size[1])]
        if fast_mjpg:
            command.append('--fast-mjpg')
        deadline = time.monotonic() + (3 if fast_mjpg else 5)
        with subprocess.Popen(command, cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as probe:
            try:
                while not stopped.is_set() and time.monotonic() < deadline:
                    try:
                        output, _ = probe.communicate(timeout=.10)
                    except subprocess.TimeoutExpired:
                        continue
                    if probe.returncode == 0:
                        mode = json.loads(output)
                        if mode is not None and (mode.get('fourcc') == MJPG or fast_mjpg):
                            return mode
                        fallback = fallback or mode
                    break
            finally:
                if probe.poll() is None:
                    probe.kill()
                    probe.communicate()
    return fallback


class LowerResolution(Exception):
    def __init__(self, dimensions):
        self.dimensions = dimensions


class Camera:
    def __init__(self, index, backend, factory=cv2.VideoCapture, *, fallback_backend=None,
                 resolution=AUTO, initial_controls=None, automatic_controls=False, cached_mode=None,
                 fallback_mode=None, probe_resolution=True, use_system_picture=False):
        self._stop = threading.Event()
        self._started = time.monotonic()
        self._latest = (None, None, None)
        self.startup_preview = None
        self.active_backend = None
        self.index = index
        self.resolution = resolution
        self._commands = Queue(maxsize=1)
        self.overrides = {}
        self._initial_controls = dict(initial_controls or {})
        self._automatic_controls = automatic_controls
        self.controls = {}
        self.control_result = None
        self.fps = None
        self.format_name = None
        self.highlight_fraction = 0.
        self.stream_mode = None
        self.using_cached_mode = bool(cached_mode)
        self.quick_fallback = False
        self.paper_zoom_result = None
        self.zoom_region_update = None
        self.zoom_view_result = None
        self.paper_zoom_message = PAPER_ZOOM_MESSAGES['waiting']
        self._cached_mode = cached_mode
        self._fallback_mode = fallback_mode
        self._probe_resolution = probe_resolution
        self._use_system_picture = use_system_picture
        self.probing_resolution = probe_resolution and not cached_mode and resolution != NATIVE
        backends = (backend,) if fallback_backend is None else (backend, fallback_backend)
        self._worker = threading.Thread(
            target=self._read, args=(index, backends, factory), daemon=True
        )
        self._worker.start()

    def _read(self, index, backends, factory):
        errors = []
        labels = {backend: name for name, backend in CAMERA_BACKENDS.items()}
        lower_modes = []
        requested = RESOLUTIONS[self.resolution]
        if not self._probe_resolution and not self._cached_mode:
            if self._fallback_mode or self.resolution == NATIVE:
                self._start_fallback(index, backends, factory, errors)
                return
            width, height = DEFAULT_STREAM_SIZE
            self._cached_mode = dict(backend=backends[0], width=width, height=height, fourcc=MJPG, fps=None)
        if (self._probe_resolution and requested and not self._cached_mode and sys.platform == 'win32'
                and factory is cv2.VideoCapture):
            try:
                self._cached_mode = _probe_windows_mode(self._stop, index, backends, requested)
            except (OSError, ValueError):
                pass
            if self._stop.is_set():
                return
            if not self._cached_mode:
                self._start_fallback(index, backends, factory, errors)
                return
        if self._cached_mode and self._cached_mode.get('backend') in backends:
            backend = self._cached_mode['backend']
            if self._try_faster_cached_backend(index, backends, factory):
                return
            self.using_cached_mode = True
            try:
                self._read_device(index, backend, factory, cached=self._cached_mode)
                return
            except Exception as error:
                if self.active_backend is not None:
                    self._latest = (None, None, f'{labels.get(backend, backend)} {index}：{error}')
                    return
            self._start_fallback(index, backends, factory, errors)
            return
        for position, backend in enumerate(backends):
            if self._stop.is_set():
                return
            try:
                other = position + 1 < len(backends)
                minimum = lower_modes[0][0] if lower_modes else None
                self._read_device(index, backend, factory,
                                  try_other=other, minimum=minimum,
                                  probe_seconds=8 if len(backends) > 1 else 20)
                return
            except LowerResolution as fallback:
                w, h = fallback.dimensions
                lower_modes.append((w*h, backend))
            except Exception as error:
                errors.append(f'{labels.get(backend, backend)} {index}：{error}')
                if self.active_backend is not None:
                    break
        if lower_modes and not self._stop.is_set() and self.active_backend is None:
            _, backend = max(lower_modes, key=lambda mode: mode[0])
            try:
                self._read_device(index, backend, factory, probe_seconds=5)
                return
            except Exception as error:
                errors.append(f'{labels.get(backend, backend)} {index}：{error}')
        self._latest = (None, None, '；'.join(errors))

    def _try_faster_cached_backend(self, index, backends, factory):
        cached = self._cached_mode
        if (sys.platform != 'win32' or factory is not cv2.VideoCapture or len(backends) < 2
                or cached.get('fourcc') != YUY2 or not cached.get('mjpg_checked')
                or cached.get('alternate_mjpg_checked')):
            return False
        other = tuple(backend for backend in backends if backend != cached['backend'])
        size = cached['width'],cached['height']
        self._cached_mode = dict(cached, alternate_mjpg_checked=True)
        try:
            better = _probe_windows_mode(self._stop,index,other,size,fast_mjpg=True)
            if better and not self._stop.is_set():
                self._read_device(index,better['backend'],factory,cached=dict(better,require_mjpg=True))
                return True
        except Exception as error:
            if self.active_backend is not None:
                self._latest = (None,None,f'备用摄像头采集：{error}')
                return True
        return self._stop.is_set()

    def _start_fallback(self, index, backends, factory, errors):
        self.probing_resolution = False
        labels = {code: name for name, code in CAMERA_BACKENDS.items()}
        known = self._fallback_mode if self.resolution != NATIVE else None
        if known and known['backend'] in backends and not self._stop.is_set():
            backend = known['backend']
            try:
                self._read_device(index, backend, factory, cached=known, quick_fallback=True)
                return
            except Exception as error:
                errors.append(f'{labels.get(backend, backend)} {index}：{error}')
        if self.active_backend is None:
            for backend in backends:
                if self._stop.is_set():
                    return
                try:
                    self._read_device(index, backend, factory, quick_fallback=True)
                    return
                except Exception as error:
                    errors.append(f'{labels.get(backend, backend)} {index}：{error}')
                    if self.active_backend is not None:
                        break
        self._latest = (None, None, '；'.join(errors) or '摄像头未给出稳定画面。')

    def _read_device(self, index, backend, factory, *, try_other=False, minimum=None,
                     probe_seconds=20, cached=None, quick_fallback=False):
        self.overrides = {}
        self.control_result = None
        device = None
        try:
            device = factory(index, backend)
            if not device.isOpened():
                if backend == cv2.CAP_V4L2:
                    raise RuntimeError(f'无法打开 /dev/video{index}，请检查设备编号、访问权限或是否被占用')
                raise RuntimeError('打开失败')
            defaults = self._initial_controls.get(backend, {})
            system_picture = self._use_system_picture and backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF)
            baseline = read_controls(device) if system_picture else {}
            use_auto = self._automatic_controls or (not defaults and not system_picture)
            if use_auto and not cached and not quick_fallback:
                self._set_auto_controls(device)
            had_initial_frame = False

            def initial_frame(frame):
                nonlocal had_initial_frame
                had_initial_frame = True
                self.startup_preview = frame

            checked_mjpg = False
            if cached:
                size = (cached['width'], cached['height'])
                frame = None
                checked_mjpg = cached.get('mjpg_checked') is True
                if cached.get('fourcc') == YUY2 and size[0] >= 1280 and not checked_mjpg:
                    # Replace old slow YUY2 caches at the same resolution once.
                    try:
                        _configure(device, size, MJPG, TARGET_FPS)
                        candidate, rate = _stable_frame(device, self._stop)
                    except cv2.error:
                        candidate, rate = None, None
                    checked_mjpg = True
                    if (candidate is not None and candidate.shape[1::-1] == size
                            and _property(device, cv2.CAP_PROP_FOURCC) == MJPG
                            and (rate is None or rate >= MIN_TRACKING_FPS)):
                        frame = candidate
                # Let the driver use this mode's native interval first.
                # Reapplying a rounded reported FPS can renegotiate the stream.
                if frame is None and not self._stop.is_set():
                    _configure(device, size, cached.get('fourcc'), None)
                    frame, _ = _stable_frame(device, self._stop)
                if (frame is None or frame.shape[1::-1] != size) and cached.get('fps'):
                    _configure(device, size, cached.get('fourcc'), cached['fps'])
                    frame, _ = _stable_frame(device, self._stop)
                if frame is None or frame.shape[1::-1] != size:
                    raise RuntimeError('已保存的画幅无法连接')
                if cached.get('require_mjpg') and _property(device,cv2.CAP_PROP_FOURCC) != MJPG:
                    raise RuntimeError('备用采集后端未保持 MJPG 格式')
                ok = True
            else:
                resolution = NATIVE if quick_fallback else self.resolution
                ok, frame = first_camera_frame(device, self._stop, resolution,
                                               preview=initial_frame, probe_seconds=probe_seconds)
            if not self._stop.is_set() and (not ok or frame is None) and had_initial_frame:
                # Some drivers cannot restore a stream after rejecting a mode change.
                old_device, device = device, None
                old_device.release()
                device = factory(index, backend)
                if device.isOpened() and not self._stop.is_set():
                    ok, frame = device.read()
            if not ok or frame is None or self._stop.is_set():
                raise RuntimeError("摄像头读取失败，请重新开启设备")
            actual = frame.shape[1::-1]
            area = actual[0]*actual[1]
            target = RESOLUTIONS[self.resolution]
            if (try_other and ((target and actual != target)
                               or (self.resolution == AUTO and area <= 640*480))
                    or minimum is not None and area < minimum):
                raise LowerResolution(actual)
            self.format_name = stream_format(device)
            rate = _property(device, cv2.CAP_PROP_FPS)
            self.stream_mode = None if quick_fallback and not RESOLUTIONS[self.resolution] else {
                'backend': backend, 'width': actual[0], 'height': actual[1],
                'fourcc': _property(device, cv2.CAP_PROP_FOURCC),
                'fps': round(rate, 3) if rate is not None else None,
            }
            if checked_mjpg and self.stream_mode is not None and self.stream_mode['fourcc'] == YUY2:
                self.stream_mode['mjpg_checked'] = True
                if cached and cached.get('alternate_mjpg_checked'):
                    self.stream_mode['alternate_mjpg_checked'] = True
            self.quick_fallback = quick_fallback
            failures = []
            if system_picture:
                live_values = read_controls(device)
                for key in SYSTEM_PICTURE_CONTROLS:
                    if key in defaults:
                        continue
                    value, _ = baseline[key]
                    current, _ = live_values[key]
                    if value is not None and value != -1 and current is not None and current != value:
                        applied, message = apply_control(device, key, 'set', value)
                        if not applied:
                            failures.append(message)
                self.control_result = (None, not failures,
                                       '；'.join(failures) or '沿用 Windows 摄像头画质设置。')
            if use_auto:
                enabled = self._set_auto_controls(device)
                message = ('自动控制已启用 · ' + '、'.join(enabled) if enabled
                           else '设备未确认自动镜头控制，请查看读数。')
                self.control_result = (None, True, message)
                windows = backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF)
                ok, frame, _, correction = _reduce_paper_highlights(device, frame, self._stop, windows=windows)
                if correction:
                    self.control_result = (None, True, correction)
            for key, value in defaults.items():
                self._apply(device, key, 'set', value)
                if not self.control_result[1]:
                    failures.append(self.control_result[2])
            self.controls = read_controls(device)
            if defaults:
                self.control_result = (None, not failures, '；'.join(failures) or '已应用当前设备的默认参数。')
            # Discard first/buffered images while the device and its controls settle.
            settle_frames = 6 if self.resolution == NATIVE else int(bool(defaults))
            for _ in range(settle_frames):
                if self._stop.is_set():
                    break
                ok, frame = device.read()
                if not ok or frame is None:
                    break
            start = time.monotonic()
            metering_controls = {'exposure','gain','brightness'}
            guard_system = system_picture and not metering_controls & defaults.keys()
            exposure_recheck = start + 1.2 if use_auto or guard_system else None
            count = 0
            while not self._stop.is_set():
                if not ok or frame is None:
                    raise RuntimeError("摄像头读取失败，请重新开启设备")
                self.active_backend = backend
                stamp = time.monotonic()
                if count == 0 or stamp - start >= 1:
                    self.highlight_fraction = highlight_clip(frame)[0]
                self._latest = (stamp, frame, None)
                self.startup_preview = None
                if stamp - start >= 1:
                    self.fps = count / (stamp - start)
                    start, count = stamp, 0
                try:
                    command = self._commands.get_nowait()
                except Empty:
                    command = None
                if exposure_recheck is not None and stamp >= exposure_recheck:
                    exposure_recheck = None
                    if command is None and guard_system and not use_auto and not metering_controls & self.overrides.keys():
                        ready, message = _guard_system_exposure(device,frame,self._stop)
                        if not ready:
                            raise RuntimeError('校准纸面曝光时摄像头停止输出')
                        if message:
                            self.controls = read_controls(device)
                            self.control_result = ('exposure',True,message)
                    elif use_auto and command is None and not self.overrides and highlight_clip(frame)[0] >= HIGH_HIGHLIGHT_FRACTION:
                        windows = backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF)
                        ready, _, key, message = _reduce_paper_highlights(device, frame, self._stop, windows=windows)
                        if not ready:
                            raise RuntimeError('复测曝光时摄像头停止输出')
                        if message:
                            self.controls = read_controls(device)
                            self.control_result = (key, True, message)
                if command is not None and command[1] == 'paper_zoom':
                    self.paper_zoom_result = 'pending'
                    self.paper_zoom_message = '正在检查变焦后的书写区。'
                    if 'zoom' in self.overrides:
                        self.paper_zoom_result = 'manual'
                        self.paper_zoom_message = PAPER_ZOOM_MESSAGES['manual']
                    else:
                        region, writing_mat = command[2]
                        ok, _, zoom, result, remapped = _zoom_to_paper(
                            device, frame, self._stop, region, writing_mat=writing_mat)
                        if not ok:
                            raise RuntimeError('摄像头未能恢复变焦前的取景，请重连设备。')
                        if zoom is not None and 'focus' not in self.overrides:
                            # Let the lens settle at the new framing without changing a user focus lock.
                            apply_control(device, 'focus', 'auto')
                        self.controls = read_controls(device)
                        if zoom is not None:
                            self.zoom_region_update = (region, remapped, time.monotonic()) if remapped else None
                            subject = '书写区' if writing_mat else '整张纸'
                            self.paper_zoom_message = f'已使用设备变焦（{zoom:g}），{subject}仍在画面内。'
                            self.control_result = ('zoom', True, self.paper_zoom_message)
                        else:
                            self.paper_zoom_message = PAPER_ZOOM_MESSAGES[result]
                        self.paper_zoom_result = result
                elif command is not None and command[1] == 'zoom_view':
                    self._zoom_view(device, frame, *command[2])
                elif command is not None and command[1] == 'meter':
                    windows = backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF)
                    region = command[2]
                    before = highlight_clip(frame, region)[0]
                    ok, measured, key, message = _reduce_paper_highlights(
                        device, frame, self._stop, windows=windows, region=region)
                    if not ok:
                        raise RuntimeError('纸面校准时摄像头停止输出')
                    after = highlight_clip(measured, region)[0]
                    self.highlight_fraction = after
                    self.controls = read_controls(device)
                    if key is not None:
                        self.overrides = {**self.overrides, key: self.controls[key][0]}
                    outcome = message or ('当前设置未能减轻纸面高光。'
                                          if after >= HIGH_HIGHLIGHT_FRACTION else '选区高光在可用范围内。')
                    self.control_result = (key, bool(message) or after < HIGH_HIGHLIGHT_FRACTION,
                                           f'{outcome} 高光占比 {before:.0%} → {after:.0%}')
                elif command is not None:
                    self._apply(device, *command)
                ok, frame = device.read()
                count += 1
        finally:
            self.startup_preview = None
            if device is not None:
                device.release()

    @staticmethod
    def _set_auto_controls(device):
        return [label for key, label in (('exposure', '曝光'), ('focus', '对焦'), ('white_balance', '白平衡'))
                if apply_control(device, key, 'auto')[0]]

    def request_control(self, key=None, action='read', value=None):
        if self._stop.is_set() or self.active_backend is None:
            return False
        try:
            self._commands.put_nowait((key, action, value))
            return True
        except Full:
            return False

    def _zoom_view(self, device, frame, target, region):
        current, _ = self.controls.get('zoom', (None, None))
        if current is None or current < 0:
            result = ('zoom', False, '当前摄像头未提供可用的变焦读数。')
        elif target == current:
            result = ('zoom', False, '')
        else:
            _manual_zoom_step(device, current, target)
            self.controls = read_controls(device)
            actual, _ = self.controls['zoom']
            if actual is None or actual == current:
                result = ('zoom', False, '设备未改变变焦。可能已到边界，或当前后端不支持变焦。')
            else:
                adjusted, _ = _stable_frame(device, self._stop)
                if adjusted is None:
                    raise RuntimeError('变焦后摄像头停止输出，请重新连接。')
                remapped = None
                if region is not None and adjusted.shape == frame.shape:
                    remapped = _remap_writing_area(frame, adjusted, region, zooming_in_only=False)
                self.zoom_region_update = (region, remapped, time.monotonic())
                self.overrides = {**self.overrides, 'zoom': actual}
                self.paper_zoom_result = 'manual'
                self.paper_zoom_message = PAPER_ZOOM_MESSAGES['manual']
                message = f'变焦已设为 {actual:g}。'
                if region is not None and remapped is None:
                    message += '请按新画面重新框选书写区。'
                result = ('zoom', True, message)
        self.control_result = result
        self.zoom_view_result = result

    def _apply(self, device, key, action, value):
        if action == 'read':
            ok, message = True, '已刷新设备读数'
        else:
            ok, message = apply_control(device, key, action, value)
        self.controls = read_controls(device)
        if ok and key:
            if key == 'zoom':
                self.zoom_region_update = None
            overrides = self.overrides.copy()
            if action == 'auto':
                overrides.pop(key, None)
            else:
                overrides[key] = self.controls[key][0]
            self.overrides = overrides
        self.control_result = (key, ok, message)

    def latest(self):
        latest = self._latest
        if latest[0] is None and latest[2] is None and time.monotonic() - self._started >= CAMERA_START_TIMEOUT:
            return None, None, '摄像头连接或分辨率检测超时，可改用设备默认档位或切换采集后端'
        return latest

    def close(self, timeout=0):
        self._stop.set()
        self._worker.join(timeout)
        return not self._worker.is_alive()


if __name__ == '__main__':
    index, backend, width, height = map(int, sys.argv[1:5])
    camera = cv2.VideoCapture(index, backend)
    try:
        actual = (_read_exact_mode(camera, threading.Event(), backend, (width,height),
                                   fast_mjpg='--fast-mjpg' in sys.argv[5:])
                  if camera.isOpened() else None)
    finally:
        camera.release()
    print(json.dumps(actual))
