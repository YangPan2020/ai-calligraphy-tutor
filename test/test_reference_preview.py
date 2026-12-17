import tkinter as tk
import unittest
from unittest.mock import patch

import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.comparison import compare, ink_mask
from calligraphy_tutor.engine import geometry
from calligraphy_tutor.study_scoring import study_overlay
from calligraphy_tutor.numbered_reference import center_original
from calligraphy_tutor.qinli_crop import QINLI_CROP_METHOD, isolate_rubbing
from scripts.import_dpm_glyph_cells import isolate


class ReferencePreviewTests(unittest.TestCase):
    def test_rubbing_preview_protects_original_strokes_and_removes_neighbor(self):
        row, column = np.indices((100, 125))
        stone = np.repeat((95 + (row + column) % 13)[..., None], 3, axis=2).astype(np.uint8)
        stone[22:78, 47:56] = 222
        stone[36:45, 22:90] = 227
        stone[50:75, 91:99] = 209
        original, scoring = isolate_rubbing(stone, [(51, 56)], 176)
        _, (x, y, w, h) = ink_mask(scoring, include_bbox=True, character='十')

        self.assertEqual(original.shape, scoring.shape)
        self.assertEqual((x, y), (4, 4))
        self.assertEqual((w, h), (68, 56))
        np.testing.assert_array_equal(original[y:y+h, x+25:x+34], stone[22:78, 47:56])
        self.assertLess(original[-12, -2].max(), 155)
        self.assertGreater(len(np.unique(original[0, :, 0])), 6)

    def test_imported_glyph_centers_visible_ink_and_cleans_isolated_margin_marks(self):
        paper = np.full((120, 110, 3), (185, 201, 216), dtype=np.uint8)
        ink_color = (37, 47, 56)
        paper[22:76, 32:44] = ink_color
        paper[37:50, 43:77] = ink_color
        paper[108:114, 3:10] = ink_color
        original, scoring = isolate(paper, rubbing=False)

        self.assertEqual(original.shape, scoring.shape)
        self.assertEqual(original.shape[0], original.shape[1])
        _, (x, y, w, h) = ink_mask(scoring, include_bbox=True)
        self.assertLessEqual(abs(2 * x + w - original.shape[1]), 1)
        self.assertLessEqual(abs(2 * y + h - original.shape[0]), 1)
        np.testing.assert_array_equal(original[-4:, -4:],
                                      np.broadcast_to(paper[0, 0], (4, 4, 3)))
        self.assertTrue(np.any(np.all(original == ink_color, axis=2)))
        self.assertIs(center_original(original, scoring), original)

    def test_imported_glyph_rejects_a_stroke_cut_by_the_cell_edge(self):
        crop = np.full((130, 100, 3), 225, dtype=np.uint8)
        crop[:70, 41:59] = 33
        crop[37:49, 25:78] = 33
        self.assertIsNone(isolate(crop, rubbing=False))

    def test_reviewed_thin_horizontal_stroke_can_be_compared_at_native_size(self):
        paper = np.full((96, 145, 3), (185, 201, 216), dtype=np.uint8)
        paper[42:53, 30:111] = (37, 47, 56)
        self.assertIsNone(isolate(paper, rubbing=False))
        original, clean = isolate(paper, rubbing=False, character='一')
        self.assertEqual(original.shape, clean.shape)
        with self.assertRaises(ValueError):
            ink_mask(clean, character='十')
        self.assertFalse(geometry(clean, character='一')['警告'])
        self.assertEqual(compare(clean, clean, character='一')[0]['归一化轮廓交并比'], 1)
        self.assertEqual(study_overlay(clean, clean, character='一').shape, (320, 320, 3))
        self.assertIs(center_original(original, clean, character='一'), original)

    def test_thin_stroke_exception_does_not_approve_disconnected_marks(self):
        paper = np.full((96, 145, 3), 220, dtype=np.uint8)
        paper[42:53, 30:64] = 44
        paper[42:53, 78:114] = 44
        self.assertIsNone(isolate(paper, rubbing=False, character='一'))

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

    def test_qinli_recrop_matches_existing_reference_preview_size(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        with patch.object(App, 'tick'):
            ui = App(root)
        root.geometry('1450x1000+32000+32000')
        root.update()
        entry = dict(number=1479, character='十', work='颜勤礼碑', page=51, position='第2列第4行')
        image = np.full((116, 116, 3), 255, dtype=np.uint8)
        image[8:-8, 52:64] = 0
        image[52:64, 8:-8] = 0
        ui.use_numbered_glyph(entry, image, image, '测试')
        legacy_size = (ui.refview.image.width(), ui.refview.image.height())
        self.assertGreater(legacy_size[0], 116)
        entry['crop_method'] = QINLI_CROP_METHOD
        ui.use_numbered_glyph(entry, image, image, '测试')
        self.assertEqual((ui.refview.image.width(), ui.refview.image.height()), legacy_size)
        self.assertEqual(ui.numbered_original.shape, (116, 116, 3))

    def test_native_source_preview_displays_the_same_pixels_with_or_without_scoring(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        with patch.object(App, 'tick'):
            ui = App(root)
        root.geometry('1450x1000+32000+32000')
        root.update()
        original = np.full((72, 112, 3), 90, dtype=np.uint8)
        reference = np.full((72, 112, 3), 255, dtype=np.uint8)
        reference[11:61, 40:65] = 0
        reference[30:41, 20:90] = 0
        entry = dict(work='集王圣教序', page=6, number=53, position='第2列第2字',
                     character='以', native_source_preview=True)
        for scoring in (None, reference):
            ui.use_numbered_glyph(entry, scoring, original, '测试')
            root.update()
            self.assertEqual((ui.refview.image.width(), ui.refview.image.height()), (112, 72))
            np.testing.assert_array_equal(np.asarray(ui.refview._source), original)
