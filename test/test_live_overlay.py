import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.writing_tracker import WritingUpdate


class LiveOverlayTests(unittest.TestCase):
    def test_keep_capturing_until_fifteen_seconds_after_overlay_display(self):
        app = Mock()
        app.active_numbered_entry.return_value = None
        app.review_is_for_previous_reference.return_value = False
        app.frame = np.full((40,40,3),255,np.uint8)
        app.roi_window = app.pending_page = app.writer = None
        app.page_batch_active = False
        app.live_enabled = app.busy = True
        app.manual_live_review = False
        app.manual_preview_box = None
        app.live_pending = deque()
        app.live_preview_count = app.live_result = app.held_overlay = None
        app.overlay_hold_until = app.live_sample_time = app.live_visual_time = 0
        app.live_tracker.update.return_value = WritingUpdate(
            glyph=(0,0,40,40),ink_mask=np.ones((40,40),np.uint8),completed=True)
        with tempfile.TemporaryDirectory() as tmp, patch('calligraphy_tutor.app.time.monotonic') as clock, patch('calligraphy_tutor.app.read_image'):
            clock.return_value = 10
            App.update_writing(app,10)
            app.show_study_image.assert_not_called()
            self.assertEqual(len(app.live_pending),1)
            folder = Path(tmp)
            (folder/'comparison.jpg').touch()
            item = dict(folder=folder,char='正',report={'status':'PENDING'})
            clock.return_value = 20
            App.render_auto_item(app,item)
            self.assertIs(app.show_study_image.call_args.args[0],app.overlayview)
            self.assertEqual(app.overlay_hold_until,35)
            app.frame.fill(120)
            app.live_tracker.update.return_value = WritingUpdate(
                glyph=(4,0,36,40),ink_mask=np.ones((40,36),np.uint8),completed=True)
            clock.return_value = 26
            App.update_writing(app,26)
            self.assertEqual(len(app.live_pending),2)
            clock.return_value = 27
            App.render_auto_item(app,item)
            self.assertEqual(app.overlay_hold_until,35)
            app.busy = False
            app.live_tracker.update.return_value = WritingUpdate()
            clock.return_value = 34.99
            App.update_writing(app,34.99)
            app.submit_auto.assert_not_called()
            clock.return_value = 35.1
            App.update_writing(app,35.1)
            app.submit_auto.assert_called_once()
            self.assertTrue(np.all(app.submit_auto.call_args.kwargs['capture_source'] == 255))
            self.assertEqual(len(app.live_pending),1)
            clock.return_value = 35.3
            App.update_writing(app,35.3)
            self.assertEqual(app.submit_auto.call_count,2)
            np.testing.assert_array_equal(app.submit_auto.call_args.kwargs['capture_source'], app.frame[:,4:])
            self.assertFalse(app.live_pending)
