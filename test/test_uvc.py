"""Simulated UVC negotiation and wide-angle capture. No hardware is opened."""
import subprocess
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import cv2
import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.capture import (AUTO, MJPG, NATIVE, RESOLUTIONS, Camera,
                                      _correct_startup_exposure, _guard_system_exposure, _reduce_paper_highlights, _zoom_to_paper,
                                      _probe_windows_mode, _read_exact_mode,
                                      first_camera_frame, highlight_clip, stream_format)
from calligraphy_tutor.camera_controls import apply_control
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
    def test_system_exposure_guard_keeps_good_paper_and_recovers_clipped_paper(self):
        frame = np.full((480,640,3),38,np.uint8)
        frame[55:445,65:587] = 253
        corrected = frame.copy()
        corrected[55:445,65:587] = 208
        device = Mock()
        stopped = threading.Event()
        with patch('calligraphy_tutor.capture.apply_control',return_value=(True,'auto')) as control, \
                patch('calligraphy_tutor.capture.read_controls',return_value={'exposure':(-8,False)}), \
                patch('calligraphy_tutor.capture._stable_frame',return_value=(corrected,30)):
            self.assertEqual(_guard_system_exposure(device,corrected,stopped),(True,None))
            control.assert_not_called()
            self.assertEqual(_guard_system_exposure(device,frame,stopped),(True,'已恢复摄像头自动曝光。'))
            control.assert_called_once_with(device,'exposure','auto')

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

    def test_8mp_can_require_a_lower_requested_fps(self):
        full = (3264, 2448)

        class Limited(SimulatedUVC):
            requested_fps = 30

            def set(self, key, value):
                if key == cv2.CAP_PROP_FPS:
                    self.requested_fps = value
                return super().set(key, value)

            def read(self):
                if (self.width, self.height) == full and self.requested_fps != 15:
                    return True, np.broadcast_to(np.uint8(235), (480, 640, 3))
                return super().read()

        camera = Limited({(MJPG, full): 15})
        self.assertEqual(self.negotiate(camera, label(full)), full)
        self.assertEqual(camera.requested_fps, 15)

    def test_backend_fallback_compares_received_dimensions(self):
        full = (3264, 2448)

        class Device(SimulatedUVC):
            def isOpened(self):
                return True

            def release(self):
                pass

        for second_size, expected_backend, expected in ((full, 2, full), (VGA, 1, SHEET)):
            with self.subTest(second_size=second_size):
                modes = {1: {(MJPG, SHEET):30}, 2: {(MJPG, second_size):30}}
                cam = Camera(0, 1, factory=lambda _, backend: Device(modes[backend]),
                             fallback_backend=2, resolution=label(full))
                try:
                    deadline = time.monotonic() + 2
                    while cam.latest()[1] is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertEqual(cam.active_backend, expected_backend)
                    self.assertEqual(cam.latest()[1].shape[1::-1], expected)
                finally:
                    self.assertTrue(cam.close(1))

    def test_cached_mode_connects_directly_and_invalid_cache_uses_native(self):
        hd = (1920, 1080)

        class Device(SimulatedUVC):
            def isOpened(self):
                return True

            def release(self):
                pass

        for size, calls in ((hd, 1), (SHEET, 2)):
            devices = []

            def factory(*_):
                device = Device({(MJPG, hd):30})
                devices.append(device)
                return device

            mode = dict(backend=1, width=size[0], height=size[1], fourcc=MJPG, fps=30)
            cam = Camera(0, 1, factory=factory, cached_mode=mode)
            try:
                deadline = time.monotonic() + 2
                while cam.latest()[1] is None and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(cam.latest()[1].shape[1::-1], hd if calls == 1 else VGA)
                self.assertEqual(len(devices), calls)
                if calls == 2:
                    format_properties = {cv2.CAP_PROP_FOURCC, cv2.CAP_PROP_FPS,
                                         cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT}
                    self.assertFalse(any(prop in format_properties for prop, _ in devices[-1].changes))
                    self.assertIsNone(cam.stream_mode)
                if calls == 1:
                    widths = [v for prop, v in devices[0].changes if prop == cv2.CAP_PROP_FRAME_WIDTH]
                    self.assertEqual(widths, [1920])
            finally:
                self.assertTrue(cam.close(1))

    def test_overexposure_correction_keeps_only_a_useful_exposure(self):
        for paper in (205, 100):
            auto = cv2.CAP_PROP_AUTO_EXPOSURE
            exposure = cv2.CAP_PROP_EXPOSURE
            properties = {auto:1., exposure:-5.}
            device = Mock()
            device.get.side_effect = properties.get

            def set_control(prop, value):
                properties[prop] = value
                return True

            device.set.side_effect = set_control
            bright = np.full((240,320,3), 255, np.uint8)
            corrected = np.full_like(bright, paper)
            device.read.side_effect = lambda: (True, bright if properties[auto] else corrected)
            ok, frame, changed = _correct_startup_exposure(device, bright, threading.Event())
            self.assertTrue(ok)
            self.assertIs(frame, corrected if paper == 205 else bright)
            self.assertEqual(changed, -6 if paper == 205 else None)

    def test_persistent_clipping_can_need_two_steps_without_auto_readback(self):
        value = [-5.]
        bright = np.full((240,320,3), 255, np.uint8)
        part = bright.copy()
        part[:, :140] = 215
        corrected = np.full_like(bright, 210)
        device = Mock()
        prop = cv2.CAP_PROP_EXPOSURE
        device.get.side_effect = lambda key: value[0] if key == prop else -1

        def set_control(key, setting):
            if key != prop:
                return False
            value[0] = setting
            return True

        device.set.side_effect = set_control
        device.read.side_effect = lambda: (True, {-5:bright, -6:part, -7:corrected}[value[0]])
        ok, frame, changed = _correct_startup_exposure(device, bright, threading.Event())
        self.assertTrue(ok)
        self.assertIs(frame, corrected)
        self.assertEqual(changed, -7)

    def test_paper_metering_ignores_dark_sleeves_and_can_reduce_gain(self):
        frame = np.full((240,320,3), 25, np.uint8)
        frame[70:170,120:205] = (240,253,254)
        clipped, paper = highlight_clip(frame)
        self.assertGreater(clipped, .16)
        self.assertGreater(paper, 245)
        toned = frame.copy()
        toned[70:170,120:205] = (195,215,217)
        gain = cv2.CAP_PROP_GAIN
        properties = {gain:40}
        device = Mock()
        device.get.side_effect = properties.get

        def set_control(prop, value):
            properties[prop] = value
            return True

        device.set.side_effect = set_control
        device.read.side_effect = lambda: (True, frame if properties[gain] == 40 else toned)
        ok, result, key, _ = _reduce_paper_highlights(device, frame, threading.Event(), windows=True)
        self.assertTrue(ok)
        self.assertIs(result, toned)
        self.assertEqual(key, 'gain')
        self.assertEqual(properties[gain], 30)

    def test_contrast_fallback_keeps_only_a_capture_with_more_highlight_detail(self):
        dark = np.full((240,320,3), 14, np.uint8)
        bright = dark.copy()
        bright[:,:180] = 255
        contrast = cv2.CAP_PROP_CONTRAST
        for detail in (True, False):
            with self.subTest(detail=detail):
                settings = {contrast: 50}
                balanced = np.full_like(bright, 35)
                balanced[:,:180] = 220
                if detail:
                    y, x = np.indices((240,180))
                    balanced[:,:180] = (215 + 12*((x//3+y//3)%2))[...,None]
                camera = Mock()
                camera.get.side_effect = settings.get

                def set_control(key, value):
                    settings[key] = value
                    return True

                camera.set.side_effect = set_control
                camera.read.side_effect = lambda: (True, bright if settings[contrast] == 50 else balanced)
                ok, shown, key, _ = _reduce_paper_highlights(camera, bright, threading.Event(), windows=True)
                self.assertTrue(ok)
                self.assertIs(shown, balanced if detail else bright)
                self.assertEqual(settings[contrast], 40 if detail else 50)
                self.assertEqual(key, 'contrast' if detail else None)

    def test_paper_metering_uses_off_center_region(self):
        frame = np.full((300,600,3), 30, np.uint8)
        frame[60:250, 495:585] = 252
        self.assertLess(highlight_clip(frame)[0], .16)
        fraction, tone = highlight_clip(frame, (495,60,90,190))
        self.assertEqual((fraction,tone), (1.,252.))

    def test_view_zoom_accepts_a_device_step_and_remaps_the_writing_area(self):
        prop = cv2.CAP_PROP_ZOOM
        values = {prop: 140}
        device = Mock()
        device.get.side_effect = values.get

        def set_control(key, value):
            if key != prop or not 100 <= value <= 180 or value % 10:
                return False
            values[key] = value
            return True

        device.set.side_effect = set_control
        frame = np.zeros((360,640,3), np.uint8)
        device.read.return_value = True, frame
        camera = Camera.__new__(Camera)
        camera._stop = threading.Event()
        camera.controls = {'zoom': (140, None)}
        camera.overrides = {'focus': 30}
        region = (80,50,480,260)
        confirmed = (107,80,428,208)
        with patch('calligraphy_tutor.capture._remap_writing_area', return_value=confirmed) as remap:
            camera._zoom_view(device, frame, 117, region)
        self.assertEqual(values[prop], 120)
        self.assertEqual(camera.overrides, {'focus': 30, 'zoom': 120})
        self.assertEqual(camera.zoom_region_update[:2], (region, confirmed))
        self.assertTrue(camera.zoom_view_result[1])
        self.assertEqual(camera.paper_zoom_result, 'manual')
        remap.assert_called_once_with(frame, frame, region, zooming_in_only=False)

    def test_view_zoom_reports_a_driver_that_does_not_move(self):
        device = Mock()
        device.get.return_value = 0
        device.set.return_value = True
        camera = Camera.__new__(Camera)
        camera.controls = {'zoom': (0, None)}
        camera.overrides = {}
        camera._zoom_view(device, None, 30, None)
        self.assertFalse(camera.zoom_view_result[1])
        self.assertIn('设备未改变变焦', camera.zoom_view_result[2])
        self.assertEqual(camera.overrides, {})
        device.read.assert_not_called()

    def test_hardware_zoom_keeps_only_frames_with_all_paper_edges(self):
        for edge in (110, 0):
            with self.subTest(edge=edge):
                frame = np.full((480,640,3), 28, np.uint8)
                frame[110:370,155:485] = 240
                enlarged = np.full_like(frame, 28)
                enlarged[80:400,edge:edge+420] = 240
                zoom = cv2.CAP_PROP_ZOOM
                values = {zoom:100}
                device = Mock()
                device.get.side_effect = values.get

                def set_control(prop, value):
                    values[prop] = value
                    return True

                device.set.side_effect = set_control
                device.read.side_effect = lambda: (True, frame if values[zoom] == 100 else enlarged)
                ok, result, value, reason, _ = _zoom_to_paper(
                    device, frame, threading.Event(), (155,110,330,260))
                self.assertTrue(ok)
                self.assertIs(result, enlarged if edge else frame)
                self.assertEqual(value is not None, bool(edge))
                self.assertEqual(values[zoom] > 100, bool(edge))
                self.assertEqual(reason, 'applied' if edge else 'unverified')

    def test_hardware_zoom_allows_a_verified_driver_step(self):
        frame = np.full((480,640,3), 28, np.uint8)
        frame[100:380,150:490] = 240
        expanded = np.full_like(frame, 28)
        expanded[78:402,125:515] = 240
        clipped = np.full_like(frame, 28)
        clipped[50:430,:470] = 240
        zoom = cv2.CAP_PROP_ZOOM
        values = {zoom:100}
        device = Mock()
        device.get.side_effect = values.get

        def set_control(prop, value):
            values[prop] = round(value/20)*20
            return True

        device.set.side_effect = set_control
        device.read.side_effect = lambda: (True, {100: frame, 120: expanded, 140: clipped}[values[zoom]])
        ok, shaded, actual, reason, _ = _zoom_to_paper(device, frame, threading.Event(), (150,100,340,280))
        self.assertTrue(ok)
        self.assertIs(shaded, expanded)
        self.assertEqual((actual, reason), (120, 'applied'))

    def test_hardware_zoom_can_keep_a_textured_gray_mat_without_white_paper(self):
        source = np.full((480,640,3), 47, np.uint8)
        x,y,w,h = 140,105,320,245
        source[y:y+h,x:x+w] = 118
        rng = np.random.default_rng(483)
        for _ in range(160):
            px = int(rng.integers(x+6,x+w-6))
            py = int(rng.integers(y+6,y+h-6))
            tone = int(rng.integers(62,158))
            cv2.circle(source,(px,py),int(rng.integers(2,7)),(tone,tone,tone),-1)
        zoom_id = cv2.CAP_PROP_ZOOM
        for offset in (0, -160):
            with self.subTest(offset=offset):
                transform = cv2.getRotationMatrix2D((320,240),0,1.30)
                transform[1,2] += offset
                changed = cv2.warpAffine(source,transform,(640,480))
                settings = {zoom_id:100}
                device = Mock()
                device.get.side_effect = settings.get

                def set_control(prop, value):
                    settings[prop] = value
                    return True

                device.set.side_effect = set_control
                device.read.side_effect = lambda: (True, source if settings[zoom_id] == 100 else changed)
                ok, shown, zoom, reason, region = _zoom_to_paper(
                    device, source, threading.Event(), (x,y,w,h), writing_mat=True)
                self.assertTrue(ok)
                if offset:
                    self.assertIs(shown, source)
                    self.assertIsNone(region)
                    self.assertEqual((zoom, reason), (None,'unverified'))
                else:
                    self.assertIs(shown, changed)
                    self.assertGreater(zoom, 100)
                    self.assertEqual(reason, 'applied')
                    np.testing.assert_allclose(region, (86,64,416,319), atol=4)
                self.assertEqual(shown.shape, source.shape)

    def test_paper_near_edge_is_neither_zoomed_nor_cropped(self):
        frame = np.full((480,640,3), 28, np.uint8)
        device = Mock()
        ok, shown, value, reason, _ = _zoom_to_paper(device, frame, threading.Event(), (8,29,545,382))
        self.assertTrue(ok)
        self.assertIs(shown, frame)
        self.assertEqual((value, reason), (None, 'edge'))
        device.set.assert_not_called()

    def test_manual_focus_can_work_when_auto_mode_is_not_exposed(self):
        device = Mock()
        controls = {cv2.CAP_PROP_AUTOFOCUS: -1, cv2.CAP_PROP_FOCUS: 30}
        device.get.side_effect = controls.get

        def set_control(prop, value):
            controls[prop] = value
            return True

        device.set.side_effect = set_control
        ok, message = apply_control(device, 'focus', 'set', 40)
        self.assertTrue(ok)
        self.assertIn('设为 40', message)
        device.set.assert_called_once_with(cv2.CAP_PROP_FOCUS, 40)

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

    def test_windows_manual_probe_stops_a_blocked_backend_and_tries_the_next(self):
        blocked, working = Mock(), Mock()
        for child in (blocked, working):
            child.__enter__ = Mock(return_value=child)
            child.__exit__ = Mock(return_value=False)
        blocked.poll.return_value = None
        blocked.communicate.side_effect = [
            subprocess.TimeoutExpired('probe', .1), (b'', b''),
        ]
        working.poll.return_value = 0
        working.returncode = 0
        working.communicate.return_value = (b'{"backend": 1400, "width": 3280, "height": 2464}', b'')
        with patch('calligraphy_tutor.capture.subprocess.Popen', side_effect=[blocked, working]), \
                patch('calligraphy_tutor.capture.time.monotonic', side_effect=[0., 1., 6., 6., 7.]):
            mode = _probe_windows_mode(threading.Event(), 0, (700,1400), (3280,2464))
        blocked.kill.assert_called_once()
        working.kill.assert_not_called()
        self.assertEqual(mode['backend'], 1400)

    def test_manual_probe_accepts_only_the_selected_capture_dimensions(self):
        tall = (3280,2464)
        cam = SimulatedUVC({(MJPG,tall): 15})
        self.assertIsNone(_read_exact_mode(cam, threading.Event(), 700, (3264,2448)))
        mode = _read_exact_mode(cam, threading.Event(), 700, tall)
        self.assertEqual((mode['width'],mode['height']), tall)
        self.assertEqual(mode['fps'],15)

    def test_normal_connection_preserves_windows_picture_values_without_auto_probe(self):
        hd = (1920,1080)
        prop = cv2.CAP_PROP_CONTRAST

        class Device(SimulatedUVC):
            def __init__(self):
                super().__init__({(MJPG,hd):30})
                self.contrast = 8

            def isOpened(self):
                return True

            def release(self):
                pass

            def get(self, key):
                return self.contrast if key == prop else super().get(key)

            def set(self, key, value):
                if key == cv2.CAP_PROP_FRAME_HEIGHT:
                    self.contrast = 50
                elif key == prop:
                    self.contrast = value
                return super().set(key, value)

        device = Device()
        with patch('calligraphy_tutor.capture.first_camera_frame') as scan:
            camera = Camera(0, cv2.CAP_DSHOW, factory=lambda *_: device,
                            probe_resolution=False, use_system_picture=True)
            try:
                deadline = time.monotonic() + 2
                while camera.latest()[1] is None and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(camera.latest()[1].shape[1::-1], hd)
                self.assertEqual(device.contrast, 8)
                self.assertFalse(any(key == cv2.CAP_PROP_AUTO_EXPOSURE for key,_ in device.changes))
                scan.assert_not_called()
            finally:
                self.assertTrue(camera.close(1))

    def test_native_connection_ignores_cached_hd_fallback(self):
        cached = dict(backend=cv2.CAP_DSHOW, width=1920, height=1080, fourcc=MJPG, fps=30)
        with patch.object(Camera, '_read_device') as read_device:
            camera = Camera(0, cv2.CAP_DSHOW, resolution=NATIVE, fallback_mode=cached,
                            probe_resolution=False)
            camera._worker.join(1)
            self.assertFalse(camera._worker.is_alive())
            read_device.assert_called_once_with(0, cv2.CAP_DSHOW, cv2.VideoCapture,
                                                quick_fallback=True)

    def test_cached_hd_yuy2_upgrades_at_same_size_or_records_unsupported_mjpg(self):
        hd = (1920,1080)
        cached = dict(backend=cv2.CAP_DSHOW, width=hd[0], height=hd[1], fourcc=YUY2, fps=None)

        class Device(SimulatedUVC):
            def isOpened(self):
                return True

            def release(self):
                pass

        for supported in (True, False):
            with self.subTest(supported=supported):
                modes = {(YUY2,hd):5.6}
                if supported:
                    modes[(MJPG,hd)] = 30
                device = Device(modes)
                camera = Camera(0,cv2.CAP_DSHOW,factory=lambda *_:device,cached_mode=cached,
                                probe_resolution=False,use_system_picture=True)
                try:
                    deadline = time.monotonic()+2
                    while camera.latest()[1] is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertEqual(camera.latest()[1].shape[1::-1],hd)
                    self.assertEqual(camera.stream_mode['fourcc'], MJPG if supported else YUY2)
                    self.assertEqual(camera.stream_mode.get('mjpg_checked',False), not supported)
                    self.assertTrue(all(value == hd[0] for key,value in device.changes
                                        if key == cv2.CAP_PROP_FRAME_WIDTH))
                finally:
                    self.assertTrue(camera.close(1))

    def test_slow_cached_format_tries_the_other_backend_once_at_the_same_size(self):
        camera = Camera.__new__(Camera)
        camera._stop = threading.Event()
        camera.active_backend = None
        old = dict(backend=700,width=1920,height=1080,fourcc=YUY2,mjpg_checked=True)
        fast = dict(backend=1400,width=1920,height=1080,fourcc=MJPG,fps=30)
        for result in (None,fast):
            with self.subTest(alternate_found=result is not None), \
                    patch('calligraphy_tutor.capture.sys.platform','win32'), \
                    patch('calligraphy_tutor.capture._probe_windows_mode',return_value=result) as probe, \
                    patch.object(camera,'_read_device') as read:
                camera._cached_mode = old.copy()
                self.assertEqual(camera._try_faster_cached_backend(0,(700,1400),cv2.VideoCapture), bool(result))
                probe.assert_called_once_with(camera._stop,0,(1400,),(1920,1080),fast_mjpg=True)
                self.assertTrue(camera._cached_mode['alternate_mjpg_checked'])
                self.assertFalse(camera._try_faster_cached_backend(0,(700,1400),cv2.VideoCapture))
                if result:
                    read.assert_called_once_with(0,1400,cv2.VideoCapture,cached=dict(fast,require_mjpg=True))
                else:
                    read.assert_not_called()

    def test_fast_mode_requires_real_mjpg_and_sufficient_frame_rate(self):
        size = (1920,1080)
        for codec,rate,accepted in ((YUY2,30,False),(MJPG,7,False),(MJPG,30,True)):
            with self.subTest(codec=codec,rate=rate):
                device = SimulatedUVC({(codec,size):rate},default=size)
                device.set = Mock(return_value=True)
                device.codec = codec
                mode = _read_exact_mode(device,threading.Event(),700,size,fast_mjpg=True)
                self.assertEqual(mode is not None,accepted)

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
                self.assertEqual(app.preferred_resolution(1), AUTO)
                app.cap.stream_mode = dict(backend=cv2.CAP_DSHOW, width=SHEET[0], height=SHEET[1],
                                           fourcc=MJPG, fps=30)
                app.remember_camera_mode(SHEET)
                self.assertEqual(app.preferred_resolution(1), label(SHEET))
                self.assertEqual(read_json_object(path)['controls'], controls)

    def test_unsupported_startup_preference_recovers_known_hd_and_saves_actual_mode(self):
        hd = (1920,1080)
        full = (3280,2464)
        good = dict(backend=cv2.CAP_DSHOW, width=hd[0], height=hd[1], fourcc=MJPG, fps=30)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            write_json_atomic(root/'camera-settings.json', {
                'resolution': label(full), 'stream_modes': {f'0/自动/{AUTO}':good},
            })
            app = App.__new__(App)
            app.writer = app.cap = None
            app.cam = Mock()
            app.cam.get.return_value = '0'
            app.backend = Mock()
            app.backend.get.return_value = '自动'
            app.preview = app.camera_panel = app.status = Mock()
            app.clear_camera_tracking = Mock()
            with patch('calligraphy_tutor.app.DATA',root/'sessions'), \
                    patch('calligraphy_tutor.app.CAMERA_BACKENDS', {'DSHOW':cv2.CAP_DSHOW,'MSMF':cv2.CAP_MSMF}), \
                    patch('calligraphy_tutor.app.Camera') as factory:
                self.assertTrue(app.open_cam())
                options = factory.call_args.kwargs
                self.assertEqual(options['fallback_mode'], good)
                self.assertTrue(options['use_system_picture'])
                self.assertFalse(options['probe_resolution'])
                app.cap.stream_mode = good
                app.remember_camera_mode(hd)
                self.assertEqual(app.preferred_resolution(0), label(hd))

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
