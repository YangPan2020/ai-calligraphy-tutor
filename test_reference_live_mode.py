from collections import deque
from threading import Event
import unittest
from unittest.mock import Mock, patch

from app import App


class ReferenceLiveModeTests(unittest.TestCase):
    def test_select_previous_next_stop_live_tracking_without_closing_camera(self):
        ui = App.__new__(App)
        for name in ('root', 'library', 'live_tracker', 'live_button', 'work', 'char', 'source',
                     'show_study_image', 'refview', 'reference_caption', 'auto_list', 'finalview',
                     'overlayview', 'output', 'status', 'previous_reference_button',
                     'next_reference_button', 'next_button', 'reset_reference_timer', 'overlay_heading'):
            setattr(ui, name, Mock())
        ui.root.grab_current.return_value = None
        ui.writer = None
        ui.busy = False
        preview_camera = ui.cap = Mock()
        ui.live_pending = deque()
        ui.numbered_entries = {i: {'number': i, 'ref_id': str(i), 'work': '颜勤礼碑',
                                  'character': char, 'page': 1, 'position': '测试'}
                               for i, char in enumerate('一二三', 1)}
        reference, original = object(), object()
        for action, expected, was_live in (
                (lambda: ui.use_numbered_glyph(ui.numbered_entries[2], reference, original, '测试'), 2, False),
                (lambda: ui.step_reference(1), 3, True),
                (lambda: ui.step_reference(-1), 2, True)):
            with self.subTest(expected=expected, was_live=was_live):
                ui.live_enabled = was_live
                ui.auto_enabled = False
                ui.auto_cancel = Event()
                if was_live:
                    ui.live_pending.append(object())
                with patch('app.load_glyph', return_value=(reference, original, '测试')):
                    action()
                self.assertEqual(ui.numbered_entry['number'], expected)
                self.assertFalse(ui.live_enabled)
                self.assertFalse(ui.live_pending)
                ui.live_button.configure.assert_called_with(text='开启实时临写')
                self.assertIs(ui.cap, preview_camera)
                preview_camera.close.assert_not_called()
        ui.toggle_live()
        self.assertTrue(ui.live_enabled)
        ui.live_button.configure.assert_called_with(text='停止实时临写')
