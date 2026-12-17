import unittest,tempfile
import numpy as np
import cv2
from calligraphy_tutor.comparison import compare
from calligraphy_tutor.library import Library
class TestComparison(unittest.TestCase):
    def setUp(self):
        self.img=np.full((160,160,3),255,np.uint8)
        cv2.line(self.img,(40,40),(120,120),(0,0,0),9)
    def test_identity(self):
        m,o=compare(self.img,self.img)
        self.assertEqual(m['归一化轮廓交并比'],1)
        self.assertEqual(o.shape,(320,320,3))
    def test_different(self):
        m,_=compare(self.img,cv2.flip(self.img,1))
        self.assertLess(m['归一化轮廓交并比'],.5)
    def test_blank(self):
        with self.assertRaises(ValueError):compare(self.img,np.full_like(self.img,255))
    def test_library(self):
        with tempfile.TemporaryDirectory() as d:
            lib=Library(d);rid=lib.add('颜勤礼碑','永','测试来源 p1',self.img)
            self.assertEqual(lib.find('颜勤礼碑','永')[0][0],rid)
            self.assertEqual(lib.find('颜勤礼碑','大'),[])
            self.assertEqual(lib.load(rid)[1],'测试来源 p1')
    def test_alignment_records_pixel_layout(self):
        details = {}
        _, overlay = compare(self.img, cv2.flip(self.img, 1), transforms=details)
        self.assertEqual(details['canvas'], [320, 320])
        self.assertEqual(set(details['regions']), {'左上','右上','左下','右下'})
        self.assertEqual(
            sum(region['practice_only_pixels'] for region in details['regions'].values()),
            int(np.count_nonzero(np.all(overlay == (30, 30, 220), axis=2))),
        )
