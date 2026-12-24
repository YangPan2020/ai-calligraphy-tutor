from contextlib import ExitStack
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.history import practice_history, write_json_atomic


class PracticeResumeTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.data = Path(stack.enter_context(tempfile.TemporaryDirectory())) / 'sessions'
        stack.enter_context(patch('calligraphy_tutor.app.DATA', self.data))
        stack.enter_context(patch.object(App, 'tick'))
        self.entry = dict(work='集王圣教序', character='永', number=42,
                          ref_id='test', page=2, position='测试')
        from calligraphy_tutor.app import WORKS
        self.entry['work'] = next(work for work in WORKS if work != '颜勤礼碑')
        self.image = np.full((90,90,3),255,np.uint8)
        cv2.rectangle(self.image,(20,20),(68,63),(0,0,0),5)

    def start_app(self):
        root = tk.Tk()
        root.withdraw()
        def destroy():
            try:
                root.destroy()
            except tk.TclError:
                pass
        self.addCleanup(destroy)
        ui = App(root)
        root.update_idletasks()
        return ui

    def test_close_and_start_restore_the_exact_position(self):
        first = self.start_app()
        self.assertEqual(first.work.get(), '颜勤礼碑')
        self.assertIsNone(first.active_numbered_entry())
        first.use_numbered_glyph(self.entry,self.image,self.image,'测试')
        first.close()
        with patch('calligraphy_tutor.app.read_numbered_entries',return_value=[self.entry]), \
                patch('calligraphy_tutor.app.load_position',return_value=(self.image,self.image,'测试')):
            reopened = self.start_app()
        self.assertEqual(reopened.work.get(),self.entry['work'])
        self.assertEqual(reopened.char.get(),'永')
        self.assertEqual(reopened.active_numbered_entry()['number'],42)
        self.assertIsNotNone(reopened.refview._source)
        self.assertFalse(reopened.live_enabled)

    def test_missing_position_still_restores_book_without_loading_another_glyph(self):
        write_json_atomic(self.data.parent / 'practice-position.json',
                          dict(work=self.entry['work'], number=42, character='永'))
        with patch('calligraphy_tutor.app.read_numbered_entries',return_value=[]):
            ui = self.start_app()
        self.assertEqual(ui.work.get(),self.entry['work'])
        self.assertIsNone(ui.active_numbered_entry())

    def test_page_keys_after_restart_follow_focus_in_main_window_only(self):
        first = self.start_app()
        first.use_numbered_glyph(self.entry,self.image,self.image,'测试')
        first.root.update_idletasks()
        first.close()
        next_entry = dict(self.entry, number=43, character='書')
        with patch('calligraphy_tutor.app.read_numbered_entries', return_value=[self.entry,next_entry]), \
                patch('calligraphy_tutor.app.load_position', return_value=(self.image,self.image,'测试')):
            ui = self.start_app()
        ui.root.deiconify()
        ui.root.update()

        # A main-window widget mapped after startup can take keyboard focus.
        text = tk.Text(ui.root, height=1)
        text.place(x=20, y=20)
        ui.root.update()
        text.focus_force()
        ui.root.update()
        with patch('calligraphy_tutor.app.load_glyph', return_value=(self.image,self.image,'测试')):
            text.event_generate('<KeyPress-Next>')
            self.assertEqual(ui.active_numbered_entry()['number'],43)
            dialog = tk.Toplevel(ui.root)
            field = tk.Entry(dialog)
            field.pack()
            ui.root.update()
            field.focus_force()
            ui.root.update()
            field.event_generate('<KeyPress-Prior>')
            self.assertEqual(ui.active_numbered_entry()['number'],43)
            dialog.destroy()
            text.focus_force()
            ui.root.update()
            text.event_generate('<KeyPress-Prior>')
            self.assertEqual(ui.active_numbered_entry()['number'],42)

    def test_capture_survives_close_before_ocr_and_final_report_takes_its_place(self):
        ui = self.start_app()
        ui.use_numbered_glyph(self.entry,self.image,self.image,'测试')
        ui.cap = Mock()
        ui.toggle_live()
        from threading import Event
        ui.auto_cancel = Event()
        with patch('calligraphy_tutor.app.threading.Thread') as worker:
            ui.submit_auto(self.image,tracking={'finish_event':'settled_glyph'},
                           capture_source=self.image)
        worker.return_value.start.assert_called_once()
        rows = practice_history(self.data)
        self.assertEqual(len(rows),1)
        _, folder, report = rows[0]
        self.assertEqual(report['status'],'CAPTURED')
        self.assertEqual(report['reference_number'],42)
        self.assertTrue((folder/'final.jpg').is_file())
        self.assertTrue((folder/'target-preview.jpg').is_file())
        token = ui.auto_cancel
        ui.close()
        self.assertTrue(token.is_set())
        self.assertEqual(len(practice_history(self.data)),1)
        write_json_atomic(folder/'report.json', {'status':'PENDING'})
        self.assertEqual(practice_history(self.data)[0][2]['status'],'CAPTURED')
        write_json_atomic(folder/'report.json', {
            'status':'MODEL_REPORT_VALIDATED', 'character':'永', 'work':self.entry['work'],
            'structured':{'target_check':'测试点评', 'next_exercise':{'focus':'测试复练'}}})
        rows = practice_history(self.data)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][2]['structured']['target_check'],'测试点评')
        self.assertEqual(rows[0][2]['reference_number'],42)
        self.assertEqual(practice_history(self.data,'颜勤礼碑'),[])
