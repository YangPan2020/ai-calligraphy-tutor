import unittest
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.platform_support import camera_backends
from calligraphy_tutor.history import read_json_object, write_json_atomic
from calligraphy_tutor.vision_adapter import DEFAULT_MODEL


class AutomaticModelRoutingTests(unittest.TestCase):
    def setUp(self):
        self.app = App.__new__(App)
        self.app.model = Mock()
        self.app.model.get.return_value = 'qwen4:35b-a3b'
        self.app.status = Mock()
        self.app.writer = None
        self.app.busy = False
        self.app.live_enabled = False
        self.app.cap = Mock()

    def test_qwen4_runtime_failure_offers_manual_recovery_without_relabeling(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        app = self.app
        app.output = Mock()
        app.overlayview = Mock()
        app.overlay_heading = Mock()
        report = {'status': 'MODEL_FAILED', 'model': 'qwen4:35b-a3b', 'error': '本地模型 HTTP 500'}
        from os import environ
        with TemporaryDirectory(dir=environ.get('TMPDIR')) as folder:
            app.folder = app.attempt = Path(folder)
            app.done(report)
        self.assertIn(DEFAULT_MODEL, app.status.set.call_args.args[0])
        self.assertIs(app.current_report, report)
        self.assertEqual(app.model.get(), 'qwen4:35b-a3b')

    def test_camera_preview_opens_while_qwen4_review_is_busy(self):
        app = self.app
        app.busy = True
        old_camera = app.cap
        app.roi = (1, 2, 30, 40)
        app.live_tracker = Mock()
        app.live_pending = [object()]
        app.auto_cancel = Event()
        app.cam = Mock()
        app.cam.get.return_value = '0'
        app.backend = Mock()
        app.backend.get.return_value = '自动'
        app.preview = Mock()
        app.camera_panel = Mock()
        with patch('calligraphy_tutor.app.Camera') as camera:
            app.open_cam()
        camera.assert_called_once()
        self.assertIs(app.cap, camera.return_value)
        old_camera.close.assert_called_once()
        self.assertIsNone(app.roi)
        self.assertFalse(app.live_pending)
        app.live_tracker.reset.assert_called_once()
        self.assertFalse(app.auto_cancel.is_set())
        self.assertTrue(app.busy)

    def test_initial_camera_preview_does_not_feed_writing_or_recording(self):
        app = self.app
        app.cap.latest.return_value = (None, None, None)
        app.cap.startup_preview = np.zeros((480, 640, 3), np.uint8)
        app.frame = app.frame_time = None
        app.rotate_preview = True
        app.speech_results = app.results = app.recording_results = Queue()
        for name in ('update_reference_timer', 'update_auto', 'start_pending_page',
                     'camera_panel', 'root', 'preview', 'show', 'update_writing'):
            setattr(app, name, Mock())
        app.preview.winfo_width.return_value = 576
        app.preview.winfo_height.return_value = 376
        app.tick()
        app.show.assert_called_once()
        self.assertEqual(app.show.call_args.args[1].shape[:2], (360, 480))
        app.update_writing.assert_not_called()
        self.assertIsNone(app.frame)
        self.assertIsNone(app.frame_time)
        app.root.after.assert_called_once_with(40, app.tick)

    def test_rotated_writing_area_moves_with_first_zoomed_frame(self):
        app = self.app
        frame = np.zeros((480, 640, 3), np.uint8)
        app.frame, app.frame_time = frame, 9.
        app.preview_time = 20.
        app.rotate_preview = True
        app.auto_enabled = False
        app.roi = (110,140,380,240)
        app.live_pending = []
        app.live_tracker = Mock()
        app.cap.control_result = ('zoom', True, '已确认变焦')
        app.cap.zoom_region_update = ((150,100,380,240), (95,55,460,310), 11.)
        app.cap.latest.side_effect = [(10.,frame,None), (12.,frame,None)]
        app.speech_results = app.results = app.recording_results = Queue()
        for name in ('update_reference_timer','update_auto','start_pending_page',
                     'update_paper_zoom','root','update_writing'):
            setattr(app, name, Mock())

        app.tick()
        self.assertEqual(app.roi, (110,140,380,240))
        app.live_tracker.reset.assert_not_called()
        app.tick()
        self.assertEqual(app.roi, (85,115,460,310))
        app.live_tracker.reset.assert_called_once()

    @patch('calligraphy_tutor.app.CAMERA_BACKENDS', camera_backends('win32'))
    def test_saving_defaults_preserves_resolution_and_isolates_devices_and_backends(self):
        CAMERA_BACKENDS = camera_backends('win32')
        app = self.app
        app.frame = np.zeros((480, 640, 3), np.uint8)
        app.cap.index = 0
        app.cap.active_backend = CAMERA_BACKENDS['DSHOW']
        app.cap.overrides = {'brightness': 24, 'contrast': 52}
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'camera-settings.json'
            write_json_atomic(path, {
                'resolution': 'saved choice',
                'controls': {'0': {'MSMF': {'gain': 10, 'contrast': 45}},
                             '1': {'DSHOW': {'brightness': 30}}},
            })
            with patch('calligraphy_tutor.app.DATA', path.parent / 'sessions'):
                app.save_camera_defaults()
                self.assertEqual(app.camera_defaults(0), {
                    CAMERA_BACKENDS['DSHOW']: {'brightness': 24, 'contrast': 52},
                    CAMERA_BACKENDS['MSMF']: {'gain': 10, 'contrast': 45},
                })
                self.assertEqual(app.camera_defaults(1), {CAMERA_BACKENDS['DSHOW']: {'brightness': 30}})
            self.assertEqual(read_json_object(path)['resolution'], 'saved choice')

    def test_qwen4_selection_still_allows_live_tracking(self):
        self.app.arm_live = Mock()
        self.app.toggle_live()
        self.app.arm_live.assert_called_once()

    def test_automatic_work_uses_selected_model(self):
        for model, whole_page in ((DEFAULT_MODEL, False), (DEFAULT_MODEL, True),
                                  ('qwen4:35b-a3b', False), ('qwen4:35b-a3b', True)):
            with self.subTest(model=model, whole_page=whole_page):
                app = self.app
                app.model.get.return_value = model
                app.active_numbered_entry = Mock(return_value=None)
                app.selected_numbered_entry = Mock(return_value=None)
                app.stop_auto = Mock()
                app.auto_cancel = Event()
                app.advance_character = Event()
                app.auto_events = Queue()
                app.library = Mock()
                app.work = Mock()
                for name in ('auto_list', 'next_button', 'show_study_image', 'finalview',
                             'reference_caption', 'refview', 'overlayview', 'output'):
                    setattr(app, name, Mock())
                with patch('calligraphy_tutor.app.assess_page', return_value=[]) as assess, patch('calligraphy_tutor.app.threading.Thread') as thread:
                    thread.side_effect = lambda *, target, daemon: Mock(start=target)
                    app.submit_auto(Mock(), whole_page=whole_page)
                assess.assert_called_once()
                self.assertEqual(assess.call_args.args[4], model)
                self.assertEqual(app.model.get(), model)
                self.assertIn(model, app.status.set.call_args.args[0])
                app.stop_auto.assert_not_called()
