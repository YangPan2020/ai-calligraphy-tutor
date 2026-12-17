import unittest
from collections import deque
from queue import Queue
from threading import Event
from unittest.mock import Mock, patch

import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.numbered_reference import REFERENCE_INTERVALS, ReferenceTimer
from calligraphy_tutor.writing_tracker import WritingTracker, WritingUpdate


class ReferenceControlsTests(unittest.TestCase):
    def test_reference_controls_fit_on_one_row_at_minimum_width(self):
        import tkinter as tk

        root = tk.Tk()
        self.addCleanup(root.destroy)
        ui = App(root)
        width, height = root.minsize()
        root.geometry(f'{width}x{height}')
        root.update()
        ui.reference_countdown.set('剩余 120 秒')
        root.update_idletasks()

        row = ui.previous_reference_button.master
        controls = [w for w in row.winfo_children() if w.winfo_ismapped()]
        self.assertIn(ui.reference_duration, controls)
        self.assertIn(ui.next_reference_button, controls)
        self.assertEqual(len(controls), 5, (row.winfo_width(), [(w.winfo_ismapped(), w.winfo_width(), w.winfo_reqwidth()) for w in row.winfo_children()]))
        ordered = sorted(controls, key=lambda w: w.winfo_x())
        self.assertEqual(ordered[0].cget('text'), '自动换字')
        self.assertEqual(ordered[1:4], [ui.reference_duration, ui.previous_reference_button,
                                         ui.next_reference_button])
        self.assertEqual(str(ordered[4].cget('textvariable')), str(ui.reference_countdown))
        self.assertLessEqual(max(w.winfo_y() + w.winfo_height() / 2 for w in controls)
                             - min(w.winfo_y() + w.winfo_height() / 2 for w in controls), 2)
        self.assertTrue(all(w.winfo_width() >= w.winfo_reqwidth() for w in controls))

    def test_running_timer_stays_safe_with_duration_menu_open(self):
        import tkinter as tk
        from tkinter import ttk

        root = tk.Tk()
        self.addCleanup(root.destroy)
        ui = App(root)
        ui.active_numbered_entry = Mock(return_value={'number': 11})
        ui.step_reference = Mock()
        root.update()

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        duration = next(w for w in descendants(root) if isinstance(w, ttk.Combobox)
                        and str(w.cget('textvariable')) == str(ui.reference_interval))
        toggle = next((w for w in descendants(root) if isinstance(w, ttk.Checkbutton)
                       and w.cget('text') == '自动换字'), None)
        self.assertIsNotNone(toggle, 'Automatic advance needs an independent on/off control')
        with patch('calligraphy_tutor.app.time.monotonic') as clock:
            clock.return_value = 100
            toggle.invoke()
            self.assertEqual(ui.reference_countdown.get(), '剩余 30 秒')
            clock.return_value = 128
            root.tk.call('ttk::combobox::Post', str(duration))
            self.addCleanup(root.tk.call, 'ttk::combobox::Unpost', str(duration))
            root.update()
            self.assertTrue(duration.instate(['pressed']))
            clock.return_value = 130
            ui.update_reference_timer()
            self.assertEqual(ui.reference_countdown.get(), '剩余 0 秒')
            ui.step_reference.assert_not_called()
            # Select 45s through the same listbox handler as a mouse selection.
            listbox = root.tk.call('ttk::combobox::PopdownWindow', str(duration)) + '.f.l'
            root.tk.call(listbox, 'selection', 'clear', 0, 'end')
            root.tk.call(listbox, 'selection', 'set', 1)
            root.tk.call('ttk::combobox::LBSelected', listbox)
            root.update()
            self.assertEqual(duration.get(), '45 秒')
            self.assertEqual(ui.reference_countdown.get(), '剩余 45 秒')
            clock.return_value = 140
            ui.busy = True
            toggle.invoke()
            self.assertEqual(ui.reference_countdown.get(), '')
            self.assertFalse(toggle.instate(['selected']))
            clock.return_value = 180
            ui.busy = False
            ui.update_reference_timer()
            ui.step_reference.assert_not_called()
            toggle.invoke()
            self.assertEqual(ui.reference_countdown.get(), '剩余 45 秒')
            clock.return_value = 225
            ui.writer = object()
            ui.update_reference_timer()
            self.assertEqual(ui.reference_countdown.get(), '剩余 0 秒')
            toggle.invoke()
            ui.writer = None
            ui.update_reference_timer()
            self.assertEqual(ui.reference_countdown.get(), '')
            ui.step_reference.assert_not_called()


class ReferenceCountdownTests(unittest.TestCase):
    def make_app(self):
        ui = App.__new__(App)
        for name in ('root', 'reference_interval', 'reference_countdown', 'practice_status',
                     'active_numbered_entry', 'step_reference', 'live_tracker', 'status'):
            setattr(ui, name, Mock())
        ui.root.grab_current.return_value = None
        ui.reference_auto_enabled = Mock()
        ui.reference_auto_enabled.get.return_value = True
        ui.reference_duration = Mock()
        ui.reference_duration.instate.return_value = False
        ui.reference_interval.get.return_value = '30 秒'
        ui.reference_timer = ReferenceTimer()
        ui.reference_timer.reset(30, 0)
        ui.live_enabled = True
        ui.live_pending = deque()
        ui.live_tracker.writing = False
        ui.live_tracker.settled.pending = {}
        ui.overlay_hold_until = 0
        ui.writer = ui.roi_window = ui.pending_page = None
        ui.busy = ui.page_batch_active = ui.auto_enabled = ui.live_review_active = False
        ui.live_review_entry = None
        return ui

    def test_thirty_seconds_is_available(self):
        self.assertIn(30, REFERENCE_INTERVALS)

    def test_writing_counts_down_to_zero_without_switching_mid_stroke(self):
        ui = self.make_app()
        ui.live_tracker.writing = True
        with patch('calligraphy_tutor.app.time.monotonic') as clock:
            clock.return_value = 10
            ui.update_reference_timer()
            ui.reference_countdown.set.assert_called_with('剩余 20 秒')
            clock.return_value = 31
            ui.update_reference_timer()
            ui.reference_countdown.set.assert_called_with('剩余 0 秒')
            ui.step_reference.assert_not_called()
            ui.live_tracker.writing = False
            ui.update_reference_timer()
            ui.step_reference.assert_called_once_with(1, timed=True)

    def test_live_review_does_not_delay_timed_switch(self):
        ui = self.make_app()
        ui.busy = ui.live_review_active = True
        with patch('calligraphy_tutor.app.time.monotonic') as clock:
            clock.return_value = 12
            ui.update_reference_timer()
            ui.reference_countdown.set.assert_called_with('剩余 18 秒')
            clock.return_value = 30
            ui.update_reference_timer()
            ui.step_reference.assert_called_once_with(1, timed=True)

    def test_settling_glyph_defers_switch_until_captured(self):
        ui = self.make_app()
        ui.live_tracker = WritingTracker()
        ui.live_tracker.settled.pending[(10, 10, 20, 20)] = 3
        with patch('calligraphy_tutor.app.time.monotonic', return_value=31):
            ui.update_reference_timer()
            ui.reference_countdown.set.assert_called_with('剩余 0 秒')
            ui.step_reference.assert_not_called()
            ui.live_tracker.settled.pending.clear()
            ui.update_reference_timer()
            ui.step_reference.assert_called_once_with(1, timed=True)

    def test_queued_page_is_submitted_before_a_deferred_switch(self):
        ui = self.make_app()
        page = ui.pending_page = object()
        ui.submit_auto = Mock()
        with patch('calligraphy_tutor.app.time.monotonic', return_value=31):
            ui.update_reference_timer()
            ui.reference_countdown.set.assert_called_with('剩余 0 秒')
            ui.step_reference.assert_not_called()
            ui.start_pending_page()
            ui.submit_auto.assert_called_once_with(page, whole_page=True)
            self.assertIsNone(ui.pending_page)

    def test_overlay_display_alone_does_not_pause_switch(self):
        ui = self.make_app()
        ui.overlay_hold_until = 45
        with patch('calligraphy_tutor.app.time.monotonic', return_value=30):
            ui.update_reference_timer()
        ui.step_reference.assert_called_once_with(1, timed=True)

    def test_recording_defers_switch_but_does_not_stop_clock(self):
        ui = self.make_app()
        ui.writer = object()
        with patch('calligraphy_tutor.app.time.monotonic', return_value=31):
            ui.update_reference_timer()
            ui.step_reference.assert_not_called()
            ui.reference_countdown.set.assert_called_with('剩余 0 秒')
            ui.writer = None
            ui.update_reference_timer()
            ui.step_reference.assert_called_once_with(1, timed=True)

    def test_previous_target_review_does_not_repaint_current_target(self):
        ui = self.make_app()
        ui.work = Mock()
        ui.auto_events = Queue()
        ui.active_numbered_entry.return_value = {'number': 12}
        ui.busy = ui.live_review_active = True
        ui.live_review_entry = {'number': 11}
        ui.auto_items = []
        ui.auto_cancel = Event()
        ui.next_button = ui.auto_list = ui.render_auto_item = Mock()
        ui.auto_events.put(('evidence', {'report': {}, 'char': '元', 'index': 1, 'total': 1}))
        ui.auto_events.put(('report', {'report': {}, 'char': '元', 'confirmed': True,
                                       'has_reference': True, 'index': 1, 'total': 1}))
        ui.auto_events.put(('complete', None))
        ui.update_auto()
        ui.render_auto_item.assert_not_called()
        ui.auto_list.insert.assert_not_called()
        self.assertFalse(ui.busy)
        self.assertFalse(ui.auto_cancel.is_set())

    def test_live_tracking_status_goes_to_practice_panel_only(self):
        ui = self.make_app()
        ui.live_result = ui.roi = ui.live_preview_count = None
        ui.live_sample_time = 0
        ui.frame = np.zeros((48, 48, 3), dtype=np.uint8)
        ui.active_numbered_entry.return_value = None
        ui.live_tracker.update.return_value = WritingUpdate(status='当前字附近被遮挡，请移开手。')
        ui.update_writing(1)
        self.assertIn('遮挡', ui.practice_status.set.call_args.args[0])
        ui.status.set.assert_not_called()
        ui.reference_countdown.set.assert_not_called()
