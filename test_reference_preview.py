import tkinter as tk
import unittest
from unittest.mock import patch

import numpy as np

from app import App


class ReferencePreviewTests(unittest.TestCase):
    def test_numbered_reference_keeps_preview_size_cap(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        with patch.object(App, 'tick'):
            ui = App(root)
        view = ui.refview
        entry = dict(number=1, character='永', work=ui.work.get(), page=1, position='测试')
        # The crop keeps its proportions without growing beyond the original preview cap.
        original = np.full((60, 90, 3), 190, dtype=np.uint8)
        original[8:-8, 24:-24] = 45
        reference = original[3:-3, 5:-5].copy()
        root.geometry('1250x900')
        root.update()
        ui.use_numbered_glyph(entry, reference, original, '测试')
        for geometry in ('1250x900', '1450x1050', '960x710'):
            with self.subTest(geometry=geometry):
                root.geometry(geometry)
                root.update()
                w, h = view.image.width(), view.image.height()
                self.assertAlmostEqual(w / h, 1.5, places=2)
                self.assertLessEqual(w, view.winfo_width() - 12)
                self.assertLessEqual(h, view.winfo_height() - 12)
                self.assertLessEqual(max(w, h), 245)
        self.assertIs(ui.numbered_reference, reference)
        self.assertIs(ui.numbered_original, original)
        view.configure(image='', text='等待原帖')
        root.geometry('1200x880')
        root.update()
        self.assertIsNone(view.image)
        self.assertEqual(view.cget('text'), '等待原帖')
