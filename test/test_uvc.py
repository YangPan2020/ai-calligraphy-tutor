"""Simulated UVC negotiation and wide-angle capture. No hardware is opened."""
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import cv2
import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.capture import AUTO, MJPG, NATIVE, RESOLUTIONS, first_camera_frame, stream_format
from calligraphy_tutor.history import read_json_object, write_json_atomic
from calligraphy_tutor.writing_tracker import WritingTracker

YUY2 = cv2.VideoWriter_fourcc(*'YUY2')
SHEET = (2592, 1944)
VGA = (640, 480)


def label(size):
    return next(name for name, dimensions in RESOLUTIONS.items() if size == dimensions)


class SimulatedUVC:
    """Unavailable modes return VGA, even though the setter reports success."""
    def __init__(self, modes, default=VGA):
        self.modes = modes
        self.width, self.height = default
        self.codec = YUY2
        self.changes = []
        self.rate = 30

    def get(self, key):
        return {cv2.CAP_PROP_FOURCC:self.codec, cv2.CAP_PROP_FPS:self.rate}.get(key, 0)

    def set(self, key, value):
        self.changes.append((key, value))
        if key == cv2.CAP_PROP_FRAME_WIDTH:
            self.width = value
        elif key == cv2.CAP_PROP_FRAME_HEIGHT:
            self.height = value
        elif key == cv2.CAP_PROP_FOURCC:
            self.codec = value
        return True

    def read(self):
        size = self.width, self.height
        if (self.codec, size) not in self.modes:
            size = VGA
        self.rate = self.modes.get((self.codec, size), 30)
        return True, np.broadcast_to(np.uint8(235), (size[1], size[0], 3))


class UVCTests(unittest.TestCase):
    def negotiate(self, camera, mode=AUTO):
        ok, frame = first_camera_frame(camera, threading.Event(), mode)
        self.assertTrue(ok)
        return frame.shape[1::-1]

    def test_table_prefers_30_fps_mjpeg_even_if_default_already_matches_size(self):
        for mode in (AUTO, label(SHEET)):
            camera = SimulatedUVC({(YUY2, SHEET):4, (MJPG, SHEET):30}, default=SHEET)
            self.assertEqual(self.negotiate(camera, mode), SHEET)
            self.assertEqual(stream_format(camera), 'MJPG')
            self.assertIn((cv2.CAP_PROP_FPS, 30), camera.changes)

    def test_full_8mp_and_4k_are_independent_modes(self):
        for maximum in ((3264,2448), (3840,2160)):
            camera = SimulatedUVC({(MJPG,maximum):30, (MJPG,SHEET):30})
            self.assertEqual(self.negotiate(camera), maximum)
            self.assertEqual(self.negotiate(camera, label(SHEET)), SHEET)

    def test_slow_uncompressed_mode_is_available_manually(self):
        camera = SimulatedUVC({(YUY2,SHEET):4, (MJPG,(2048,1536)):30})
        self.assertEqual(self.negotiate(camera), (2048,1536))
        self.assertEqual(self.negotiate(camera,label(SHEET)), SHEET)
        self.assertEqual(stream_format(camera), 'YUY2')

    def test_actual_low_fps_beats_incorrect_driver_claim(self):
        now = [0.]
        class Slow(SimulatedUVC):
            def read(self):
                ok, frame = super().read()
                now[0] += .25 if frame.shape[1::-1] == SHEET else 1/30
                return ok, frame
        camera = Slow({(MJPG,SHEET):30, (MJPG,(1920,1080)):30})
        with patch('calligraphy_tutor.capture.time.monotonic', side_effect=lambda:now[0]):
            self.assertEqual(self.negotiate(camera), (1920,1080))

    def test_device_preferences_keep_legacy_quick_connect_separate(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'camera-settings.json'
            controls = {'0':{'DSHOW':{'contrast':52}}}
            write_json_atomic(path, {'resolution':NATIVE, 'controls':controls})
            app = App.__new__(App)
            app.writer = app.cap = None
            app.cam = Mock()
            app.cam.get.return_value = '1'
            app.backend = Mock()
            app.backend.get.return_value = '自动'
            app.preview = Mock()
            app.camera_panel = Mock()
            app.clear_camera_tracking = Mock()
            with patch('calligraphy_tutor.app.DATA',root/'sessions'), patch('calligraphy_tutor.app.Camera') as factory:
                self.assertEqual(app.preferred_resolution(1), AUTO)
                self.assertTrue(app.open_cam(resolution=label(SHEET)))
                self.assertEqual(factory.call_args.kwargs['resolution'], label(SHEET))
                self.assertEqual(app.preferred_resolution(0), NATIVE)
                self.assertEqual(app.preferred_resolution(1), label(SHEET))
                self.assertEqual(read_json_object(path)['controls'], controls)

    def test_wide_angle_paper_uses_entire_tracking_grid_and_original_pixels(self):
        roi = (1090, 824, 704, 528)
        blank = np.full((1944,2592,3), 48, np.uint8)
        blank[824:1352,1090:1794] = 238
        written = blank.copy()
        cv2.putText(written,'H',(1380,1120),0,3,(17,17,17),11)
        written[1100,1392:1395] = (57,79,92)
        tracker = WritingTracker()
        hits = [u for i, f in enumerate([blank]*7 + [written]*14)
                if (u := tracker.update(f, i/10, roi, expected_aspect=.8)).completed]
        self.assertEqual(len(hits),1)
        hit = hits[0]
        self.assertEqual(hit.paper,roi)
        x,y,w,h = hit.glyph
        self.assertEqual(hit.ink_mask.shape, (h,w))
        np.testing.assert_array_equal(hit.capture, written[y:y+h,x:x+w])
        self.assertTrue(np.any(np.all(hit.capture == (57,79,92),axis=2)))
        self.assertTrue(hit.ink_mask[1100-y,1393-x])
