import unittest
from queue import Queue
from threading import Event
from unittest.mock import Mock, patch

from calligraphy_tutor.app import App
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
