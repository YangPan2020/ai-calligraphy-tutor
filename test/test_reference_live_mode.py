from collections import deque
from threading import Event
import unittest
from unittest.mock import Mock, patch

from calligraphy_tutor.app import App


class ReferenceLiveModeTests(unittest.TestCase):
    def test_adjacent_glyphs_skip_pending_and_missing_numbers(self):
        ui = App.__new__(App)
        ui.numbered_entries = {
            1: {'number': 1, 'ref_id': 'first'},
            4: {'number': 4, 'ref_id': 'middle'},
            6: {'number': 6, 'ref_id': None},
            8: {'number': 8, 'ref_id': 'last'},
        }
        for entry in ui.numbered_entries.values():
            entry['work'] = '颜勤礼碑'
        ui.numbered_entry = ui.numbered_entries[4]
        self.assertEqual(ui.adjacent_reference(1)['number'], 8)
        self.assertEqual(ui.adjacent_reference(-1)['number'], 1)
        ui.numbered_entry = ui.numbered_entries[8]
        self.assertIsNone(ui.adjacent_reference(1))

    def test_ink_edition_does_not_skip_unscored_position(self):
        ui = App.__new__(App)
        work = '智永真书千字文墨迹版'
        ui.numbered_entries = {
            n: {'number': n, 'work': work, 'ref_id': ref_id}
            for n, ref_id in ((9, 'prior'), (10, None), (11, 'next'))
        }
        ui.numbered_entry = ui.numbered_entries[9]
        self.assertEqual(ui.adjacent_reference(1)['number'], 10)
        ui.numbered_entry = ui.numbered_entries[11]
        self.assertEqual(ui.adjacent_reference(-1)['number'], 10)

    def test_select_defaults_off_and_steps_preserve_live_mode(self):
        ui = App.__new__(App)
        for name in ('root', 'library', 'live_tracker', 'live_button', 'work', 'char', 'source',
                     'show_study_image', 'refview', 'reference_caption', 'auto_list', 'finalview',
                     'overlayview', 'output', 'status', 'previous_reference_button',
                     'next_reference_button', 'next_button', 'reset_reference_timer', 'overlay_heading', 'practice_status'):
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
        for action, expected, was_live, stays_live in (
                (lambda: ui.use_numbered_glyph(ui.numbered_entries[2], reference, original, '测试'), 2, True, False),
                (lambda: ui.step_reference(1), 3, True, True),
                (lambda: ui.step_reference(-1), 2, True, True),
                (lambda: ui.step_reference(1), 3, False, False),
                (lambda: ui.step_reference(-1), 2, False, False)):
            with self.subTest(expected=expected, was_live=was_live):
                ui.live_enabled = was_live
                ui.auto_enabled = False
                ui.auto_cancel = Event()
                if was_live:
                    ui.live_pending.append(object())
                with patch('calligraphy_tutor.app.load_glyph', return_value=(reference, original, '测试')):
                    action()
                self.assertEqual(ui.numbered_entry['number'], expected)
                self.assertEqual(ui.live_enabled, stays_live)
                self.assertFalse(ui.live_pending)
                ui.live_button.configure.assert_called_with(
                    text='停止实时临写' if stays_live else '开启实时临写')
                self.assertIs(ui.cap, preview_camera)
                preview_camera.close.assert_not_called()
        ui.toggle_live()
        self.assertTrue(ui.live_enabled)
        ui.live_button.configure.assert_called_with(text='停止实时临写')
