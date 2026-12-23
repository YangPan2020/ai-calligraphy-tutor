import threading
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from PIL import Image

from calligraphy_tutor.capture import CAMERA_START_TIMEOUT, NATIVE, RESOLUTIONS, Camera, first_camera_frame
from calligraphy_tutor.camera_controls import apply_control, read_controls
from calligraphy_tutor.ui_theme import ImageView, resize_practice
from calligraphy_tutor.capture_lighting import choose_clear_capture, glare_in_ink, ink_density
from calligraphy_tutor.comparison import ink_mask
from calligraphy_tutor.study_scoring import glyph_coverage
from calligraphy_tutor.writing_tracker import WritingTracker, isolate_new_ink


class CaptureLightingTests(unittest.TestCase):
    def test_unavailable_exposure_is_not_locked_but_valid_negative_reading_is_preserved(self):
        class Device:
            def __init__(self):
                self.values = {}

            def get(self, prop):
                return self.values.get(prop, -1)

            def set(self, prop, value):
                self.values[prop] = value
                return True

        device = Device()
        self.assertEqual(read_controls(device)['exposure'], (None, None))
        self.assertFalse(apply_control(device, 'exposure', 'lock')[0])
        self.assertFalse(device.values)
        device.values[cv2.CAP_PROP_AUTO_EXPOSURE] = 1
        self.assertEqual(read_controls(device)['exposure'], (-1, True))
        self.assertTrue(apply_control(device, 'exposure', 'lock')[0])
        self.assertEqual(read_controls(device)['exposure'], (-1, False))

    def test_backend_fallback_does_not_inherit_the_rejected_streams_defaults(self):
        frame = np.broadcast_to(np.uint8(0), (2160, 3840, 3))
        streamed = threading.Event()

        class Device:
            def __init__(self, fails):
                self.fails = fails
                self.values = {}
                self.read_count = 0

            def isOpened(self):
                return True

            def get(self, prop):
                return self.values.get(prop, 0)

            def set(self, prop, value):
                self.values[prop] = value
                return True

            def read(self):
                self.read_count += 1
                if self.fails and self.read_count == 2:
                    return False, None
                if self.read_count == 3:
                    streamed.set()
                return True, frame

            def release(self):
                pass

        devices = {1: Device(fails=True), 2: Device(fails=False)}
        camera = Camera(0, 1, factory=lambda _, backend: devices[backend], fallback_backend=2,
                        initial_controls={1: {'brightness': 24}, 2: {'contrast': 52}})
        try:
            self.assertTrue(streamed.wait(2))
            self.assertEqual(camera.active_backend, 2)
            self.assertEqual(camera.overrides, {'contrast': 52})
            self.assertEqual(devices[2].values, {cv2.CAP_PROP_CONTRAST: 52})
        finally:
            self.assertTrue(camera.close(1))

    def test_numbered_tracking_across_paper_and_ink_colours(self):
        for paper, ink, manual in [
            ((235,235,235), (15,15,15), False),
            ((85,156,235), (18,21,25), False),
            ((235,235,235), (165,165,165), False),
            ((235,235,235), (45,42,214), False),
            ((105,112,119), (25,25,25), True),
            ((42,38,32), (225,225,225), True),
            ((235,192,167), (128,45,12), False),
            ((244,244,244), (40,70,130), False),
            ((200,200,200), (70,70,70), False),
        ]:
            with self.subTest(paper=paper, ink=ink):
                base = np.full((264,352,3), paper, np.uint8)
                written = base.copy()
                cv2.putText(written, 'H', (156,146), 0, 1.5, ink, 6)
                tracker = WritingTracker()
                roi = (1,1,350,262) if manual else None
                hits = [u for i,f in enumerate([base]*7+[written]*14)
                        if (u := tracker.update(f, i/10, roi, expected_aspect=1.)).completed]
                self.assertEqual(len(hits), 1)
                x,y,w,h = hits[0].glyph
                np.testing.assert_array_equal(hits[0].capture, written[y:y+h,x:x+w])
                isolated = isolate_new_ink(hits[0].capture, hits[0].ink_mask)
                self.assertEqual(ink_mask(isolated).shape, (38,28))

    def test_sloping_light_keeps_paper_clear_and_thin_lines_visible(self):
        gray = np.tile(np.linspace(125,250,160).astype(np.uint8), (100,1))
        gray[40:47,10:150] //= 3
        gray[43,10:150] *= 3
        gray[50,10:150] = gray[50,10:150] * .73
        img = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        density = ink_density(img)
        self.assertGreater(density[42,15:145].min(), .55)
        self.assertGreater(density[50,15:145].min(), .20)
        self.assertLess(density[43,15:145].max(), .04)
        self.assertLess(density[12,15:145].max(), .04)

    def test_overlay_uses_real_brush_texture_outside_and_inside_contour(self):
        anchor = np.full((88,88,3), 255, np.uint8)
        anchor[14:74,20:68] = 20
        raw = anchor.copy()
        raw[30:57,19] = 180
        raw[30:57,36] = 255
        raw[30:57,44] = 135
        original = raw.copy()
        # Scale 1, offset (18,12) in image coordinates.
        alpha = glyph_coverage(raw, anchor, 84, camera=True)[:,:,0]
        self.assertGreater(alpha[40,17], .12)
        self.assertLess(alpha[40,34], .03)
        self.assertGreater(alpha[40,42], alpha[40,17])
        self.assertLess(alpha[40,42], alpha[40,46])
        np.testing.assert_array_equal(raw, original)

    def test_focus_dip_prefers_sharper_photo_only_if_strokes_are_unchanged(self):
        sharp = np.full((96,96,3), 230, np.uint8)
        sharp[39:48,20:78] = 30
        support = sharp[:,:,0] < 128
        soft = cv2.GaussianBlur(sharp, (3,3), .58)
        self.assertIs(choose_clear_capture(soft, [sharp, sharp], support), sharp)
        self.assertIs(choose_clear_capture(sharp, [soft, soft], support), sharp)
        soft[20:24,30:34] = 30
        self.assertIs(choose_clear_capture(soft, [sharp, sharp], support), soft)

    def test_transient_glare_uses_one_real_frame_and_rejects_motion_or_late_dots(self):
        clear = np.full((96,96,3), 240, np.uint8)
        clear[39:48,20:78] = 20
        glare = clear.copy()
        glare[41:46,42:47] = 255
        support = clear[:,:,0] < 128
        self.assertTrue(glare_in_ink(glare, support))
        self.assertFalse(glare_in_ink(clear, support))
        self.assertIs(choose_clear_capture(glare, [clear, clear], support), clear)
        self.assertIs(choose_clear_capture(glare, [glare, glare], support), glare)
        self.assertIs(choose_clear_capture(glare, [glare, clear], support), glare)
        shifted = np.roll(clear, 4, axis=0)
        self.assertIs(choose_clear_capture(glare, [shifted, shifted], support), glare)
        glare[53:58,20:25] = 12
        self.assertIs(choose_clear_capture(glare, [clear, clear], support), glare)

    def test_detail_view_steepens_edges_without_overshoot_or_altering_source(self):
        pixels = np.full((40,40,3), (214,222,226), np.uint8)
        pixels[:,10:30] = (22,27,33)
        pixels[:,18] = (190,198,213)
        source = Image.fromarray(pixels)
        old = np.asarray(source.resize((120,120), Image.Resampling.BILINEAR))
        new = np.asarray(resize_practice(source, (120,120)))
        np.testing.assert_array_equal(source, pixels)
        self.assertTrue((new >= pixels.min(axis=(0,1))).all())
        self.assertTrue((new <= pixels.max(axis=(0,1))).all())
        self.assertTrue((new[:,55] == pixels[:,18][0]).all())
        self.assertGreater(np.abs(np.diff(new[50,20:40,0].astype(int))).max(),
                           np.abs(np.diff(old[50,20:40,0].astype(int))).max())
        self.assertIs(resize_practice(source, source.size), source)

    def test_small_practice_crop_displays_at_comparable_size_with_or_without_detail(self):
        practice = Image.new('RGB', (100, 95), 'white')
        with patch.object(ImageView, 'winfo_width', return_value=470), \
             patch.object(ImageView, 'winfo_height', return_value=280), \
             patch('calligraphy_tutor.ui_theme.ttk.Label.configure'), \
             patch('calligraphy_tutor.ui_theme.ImageTk.PhotoImage', side_effect=lambda image, **_: image):
            view = ImageView.__new__(ImageView)
            view.detail = False
            view.display(Image.new('RGB', (320, 320), 'white'), 300)
            overlay_size = view.image.size
            view.display(practice, 260)
            normal_size = view.image.size
            self.assertGreaterEqual(normal_size[1], .9 * overlay_size[1])
            self.assertAlmostEqual(normal_size[0] / normal_size[1], 100 / 95, places=2)
            view.set_detail(True)
            self.assertEqual(view.image.size, normal_size)
            self.assertEqual(practice.size, (100, 95))

    def test_driver_claims_hd_while_delivering_vga_until_mode_changes(self):
        class Device:
            def __init__(self, needs_mjpeg):
                self.needs_mjpeg = needs_mjpeg
                self.settings = {cv2.CAP_PROP_FRAME_WIDTH:640, cv2.CAP_PROP_FRAME_HEIGHT:480,
                                 cv2.CAP_PROP_FOURCC:cv2.VideoWriter_fourcc(*'YUY2')}

            def get(self, key):
                return self.settings[key]

            def set(self, key, value):
                self.settings[key] = value
                return True

            def read(self):
                mjpeg = self.get(cv2.CAP_PROP_FOURCC) == cv2.VideoWriter_fourcc(*'MJPG')
                if self.get(cv2.CAP_PROP_FRAME_HEIGHT) != 720 or mjpeg != self.needs_mjpeg:
                    return True, np.zeros((480,640,3), np.uint8)
                return True, np.zeros((720,1280,3), np.uint8)

        for needs_mjpeg in (False, True):
            ok, frame = first_camera_frame(Device(needs_mjpeg), threading.Event())
            self.assertTrue(ok)
            self.assertEqual(frame.shape, (720,1280,3))

    def test_camera_can_recover_when_high_resolution_read_fails(self):
        preview = np.zeros((480,640,3), np.uint8)
        final_read = threading.Event()
        blocked_probe = threading.Event()
        resume_probe = threading.Event()
        class Device:
            def __init__(self, reopened=False):
                self.reopened = reopened
                self.poisoned = self.released = False

            def isOpened(self):
                return True

            def get(self, key):
                return 0

            def set(self, key, value):
                if key == cv2.CAP_PROP_FRAME_WIDTH and value >= 1280:
                    self.poisoned = True
                    blocked_probe.set()
                    resume_probe.wait(2)
                return True

            def read(self):
                if self.reopened:
                    final_read.set()
                return (False, None) if self.poisoned else (True, preview)

            def release(self):
                self.released = True

        device = Device()
        reopened = Device(reopened=True)
        devices = iter((device, reopened))
        camera = Camera(0, 1, factory=lambda *_: next(devices))
        try:
            self.assertTrue(blocked_probe.wait(2))
            self.assertIs(camera.startup_preview, preview)
            self.assertEqual(camera.latest(), (None, None, None))
            with patch('calligraphy_tutor.capture.time.monotonic',
                       return_value=camera._started + CAMERA_START_TIMEOUT):
                self.assertIn('超时', camera.latest()[2])
            resume_probe.set()
            self.assertTrue(final_read.wait(2))
            self.assertTrue(device.released)
        finally:
            resume_probe.set()
            camera.close(1)
        self.assertTrue(reopened.released)

    def test_quick_connection_skips_mode_probes_and_only_publishes_settled_frames(self):
        warming = np.full((480, 640, 3), (140, 180, 240), np.uint8)
        settled = np.full((480, 640, 3), 230, np.uint8)
        blocked = threading.Event()
        resume = threading.Event()
        streaming = threading.Event()

        class Device:
            reads = 0
            settings = {}

            def isOpened(self):
                return True

            def get(self, prop):
                return self.settings.get(prop, 0)

            def set(self, prop, value):
                self.settings[prop] = value
                return True

            def read(self):
                self.reads += 1
                if self.reads == 2:
                    blocked.set()
                    resume.wait(2)
                if self.reads == 8:
                    streaming.set()
                return True, warming if self.reads < 7 else settled

            def release(self):
                pass

        device = Device()
        camera = Camera(0, 1, factory=lambda *_: device, resolution=NATIVE,
                        initial_controls={1: {'brightness': 24, 'contrast': 52}})
        try:
            self.assertTrue(blocked.wait(2))
            self.assertIsNone(camera.startup_preview)
            self.assertEqual(camera.latest(), (None, None, None))
            self.assertEqual(device.settings, {
                cv2.CAP_PROP_BRIGHTNESS: 24, cv2.CAP_PROP_CONTRAST: 52,
            })
            resume.set()
            self.assertTrue(streaming.wait(2))
            self.assertIs(camera.latest()[1], settled)
        finally:
            resume.set()
            self.assertTrue(camera.close(1))

    def test_auto_picks_largest_real_mode_but_manual_choice_caps_probing(self):
        sizes = {(640, 480), (1280, 720), (2560, 1440)}
        frames = {size: np.zeros((size[1], size[0], 3), np.uint8) for size in sizes}

        class Device:
            def __init__(self):
                self.width, self.height = 640, 480

            def get(self, key):
                return 0

            def set(self, key, value):
                if key == cv2.CAP_PROP_FRAME_WIDTH:
                    self.width = value
                elif key == cv2.CAP_PROP_FRAME_HEIGHT:
                    self.height = value
                return True

            def read(self):
                return True, frames.get((self.width, self.height), frames[640, 480])

        ok, frame = first_camera_frame(Device(), threading.Event())
        self.assertTrue(ok)
        self.assertIs(frame, frames[2560, 1440])
        manual = next(label for label, size in RESOLUTIONS.items() if size == (1920, 1080))
        ok, frame = first_camera_frame(Device(), threading.Event(), manual)
        self.assertTrue(ok)
        self.assertIs(frame, frames[1280, 720])

    def test_tracker_crops_original_4k_pixels_after_downsampling(self):
        scale = 11
        blank = np.full((2160, 3840, 3), 235, np.uint8)
        written = blank.copy()
        cv2.putText(written, 'H', (156*scale, 146*scale), 0, 1.5*scale, (15, 15, 15), 6*scale)
        written[1570:1573, 1743:1746] = 87
        tracker = WritingTracker()
        completed = []
        for i in range(21):
            update = tracker.update(blank if i < 7 else written, i/10, expected_aspect=1.)
            if update.completed:
                completed.append(update)
        self.assertEqual(len(completed), 1)
        result = completed[0]
        x, y, w, h = result.glyph
        self.assertGreater(min(w, h), 200)
        np.testing.assert_array_equal(result.capture, written[y:y+h, x:x+w])
        self.assertTrue(np.any(result.capture == 87))
