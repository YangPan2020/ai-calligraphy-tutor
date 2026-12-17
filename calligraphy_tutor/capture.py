"""Own camera I/O on a worker and publish only the most recent frame."""
import threading
import time

import cv2

CAMERA_BACKENDS = {'DSHOW': cv2.CAP_DSHOW, 'MSMF': cv2.CAP_MSMF}


class Camera:
    def __init__(self, index, backend, factory=cv2.VideoCapture, *, fallback_backend=None):
        self._stop = threading.Event()
        self._latest = (None, None, None)
        self.active_backend = None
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
        device = None
        try:
            device = factory(index, backend)
            if not device.isOpened():
                raise RuntimeError('打开失败')
            while not self._stop.is_set():
                ok, frame = device.read()
                if not ok or frame is None:
                    raise RuntimeError("摄像头读取失败，请重新开启设备")
                self.active_backend = backend
                self._latest = (time.monotonic(), frame, None)
        finally:
            if device is not None:
                device.release()

    def latest(self):
        return self._latest

    def close(self, timeout=0):
        self._stop.set()
        self._worker.join(timeout)
        return not self._worker.is_alive()
