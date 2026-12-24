"""Own camera I/O on a worker and publish only the most recent frame."""
import threading
import time
from queue import Empty, Full, Queue

import cv2

from .camera_controls import apply_control, read_controls

from .platform_support import CAMERA_BACKENDS
CAMERA_START_TIMEOUT = 25
AUTO = '自动（最高可用）'
NATIVE = '设备默认（快速连接）'
RESOLUTIONS = {
    AUTO: None,
    NATIVE: None,
    '4K · 3840 × 2160': (3840, 2160),
    '8MP · 3264 × 2448': (3264, 2448),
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


def first_camera_frame(device, stopped, resolution=AUTO, *, preview=None):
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
    deadline = time.monotonic() + CAMERA_START_TIMEOUT - 5
    for size in sorted(sizes, key=lambda s: s[0]*s[1], reverse=True):
        if best and best[0][1] and best[0][2] > size[0]*size[1]:
            break
        for transport in codecs:
            if stopped.is_set():
                return False, None
            if time.monotonic() >= deadline:
                break
            try:
                _configure(device, size, transport, TARGET_FPS)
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
                best = rank, actual, size, transport
        if requested == size and best and best[1] == requested:
            break

    # A driver may silently substitute a different size. Reopen only a mode
    # that actually delivered frames, and verify it again before publishing.
    if stopped.is_set():
        return False, None
    if best:
        _, actual, size, transport = best
        try:
            _configure(device, size, transport, TARGET_FPS)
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


class Camera:
    def __init__(self, index, backend, factory=cv2.VideoCapture, *, fallback_backend=None,
                 resolution=AUTO, initial_controls=None):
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
        self.controls = {}
        self.control_result = None
        self.fps = None
        self.format_name = None
        backends = (backend,) if fallback_backend is None else (backend, fallback_backend)
        self._worker = threading.Thread(
            target=self._read, args=(index, backends, factory), daemon=True
        )
        self._worker.start()

    def _read(self, index, backends, factory):
        errors = []
        labels = {backend: name for name, backend in CAMERA_BACKENDS.items()}
        for backend in backends:
            if self._stop.is_set():
                return
            try:
                self._read_device(index, backend, factory)
                return
            except Exception as error:
                errors.append(f'{labels.get(backend, backend)} {index}：{error}')
                if self.active_backend is not None:
                    break
        self._latest = (None, None, '；'.join(errors))

    def _read_device(self, index, backend, factory):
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
            had_initial_frame = False

            def initial_frame(frame):
                nonlocal had_initial_frame
                had_initial_frame = True
                if not defaults:
                    self.startup_preview = frame

            ok, frame = first_camera_frame(device, self._stop, self.resolution,
                                           preview=initial_frame)
            if not self._stop.is_set() and (not ok or frame is None) and had_initial_frame:
                # Some drivers cannot restore a stream after rejecting a mode change.
                old_device, device = device, None
                old_device.release()
                device = factory(index, backend)
                if device.isOpened() and not self._stop.is_set():
                    ok, frame = device.read()
            if not ok or frame is None or self._stop.is_set():
                raise RuntimeError("摄像头读取失败，请重新开启设备")
            self.format_name = stream_format(device)
            failures = []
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
            count = 0
            while not self._stop.is_set():
                if not ok or frame is None:
                    raise RuntimeError("摄像头读取失败，请重新开启设备")
                self.active_backend = backend
                stamp = time.monotonic()
                self._latest = (stamp, frame, None)
                self.startup_preview = None
                if stamp - start >= 1:
                    self.fps = count / (stamp - start)
                    start, count = stamp, 0
                try:
                    command = self._commands.get_nowait()
                except Empty:
                    command = None
                if command is not None:
                    self._apply(device, *command)
                ok, frame = device.read()
                count += 1
        finally:
            self.startup_preview = None
            if device is not None:
                device.release()

    def request_control(self, key=None, action='read', value=None):
        if self._stop.is_set() or self.active_backend is None:
            return False
        try:
            self._commands.put_nowait((key, action, value))
            return True
        except Full:
            return False

    def _apply(self, device, key, action, value):
        if action == 'read':
            ok, message = True, '已刷新设备读数'
        else:
            ok, message = apply_control(device, key, action, value)
        self.controls = read_controls(device)
        if ok and key:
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
