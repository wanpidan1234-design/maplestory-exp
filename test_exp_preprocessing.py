"""EXP preprocessing must retain geometry and same-frame confidence checks."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from experience_ocr import ExperienceOCR


class AbsolutePreprocessingTests(unittest.TestCase):
    def setUp(self):
        self.ocr=ExperienceOCR.__new__(ExperienceOCR)
        self.ocr.last_diagnostics={'candidates':[]}
        self.frame=np.zeros((25,110,3),dtype=np.uint8)
        for x in range(8,85,11):
            self.frame[5:18,x:x+8]=255

    def test_wide_variants_keep_color_and_complete_foreground(self):
        variants=self.ocr._absolute_variants(self.frame)
        self.assertIs(variants[0],self.frame)
        for variant,factor,inverted in zip(variants[1:],(3,4),(True,False)):
            mask=255-variant if inverted else variant
            reduced=mask[::factor,::factor]
            x,y,w,h=cv2.boundingRect(cv2.findNonZero(reduced))
            self.assertGreater(x,0)
            self.assertGreater(y,0)
            np.testing.assert_array_equal(reduced[y:y+h,x:x+w],self.frame[5:18,8:82,0])

    def test_short_foreground_retains_calibrated_variants(self):
        small=self.frame[:,:32]
        expected=self.ocr.variants(small)
        for actual,wanted in zip(self.ocr._absolute_variants(small),expected):
            np.testing.assert_array_equal(actual,wanted)

    def test_million_boundary_keeps_same_vote_rules(self):
        for value in (999999,1000000,1000001,1234567,99999999999999):
            with self.subTest(value=value):
                with patch.object(self.ocr,'recognize_exp',return_value=(str(value),.85)):
                    self.assertEqual(self.ocr._absolute(self.frame,[]),(value,None))

    def test_strong_conflict_is_not_outvoted_by_preprocessed_views(self):
        for answers in ([('900905',.85),('800905',.80),('900905',.85)],
                        [('1000000',.85),('1000001',.85),('1000001',.85)]):
            with patch.object(self.ocr,'recognize_exp',side_effect=answers) as infer:
                self.assertEqual(self.ocr._absolute(self.frame,[]),(None,'absolute_conflict'))
                self.assertEqual(infer.call_count,3)

    def test_weak_spaced_vote_requires_two_new_qualified_views(self):
        for score,expected in ((.74,None),(.75,901449)):
            answers=[('901 449',.73),('901449',score),('901449',score)]
            with patch.object(self.ocr,'recognize_exp',side_effect=answers):
                self.assertEqual(self.ocr._absolute(self.frame,[])[0],expected)


class PercentPointGeometryTests(unittest.TestCase):
    @staticmethod
    def crop(integer_digits=2):
        # Synthetic complete glyphs with an observed low decimal tail on the
        # final integer glyph; this tests geometry, not OCR font accuracy.
        image=np.zeros((23,integer_digits*13+40,3),dtype=np.uint8)
        starts=[5+i*13 for i in range(integer_digits)]
        starts.extend((starts[-1]+17,starts[-1]+30))
        for x in starts:
            image[5:18,x:x+8]=255
            image[7:16,x+2:x+6]=0
        tail=starts[integer_digits-1]+8
        image[15:18,tail:tail+2]=255
        return image,tail

    def test_decimal_tail_separates_after_last_integer_without_new_pixels(self):
        for count in (1,2,3):
            with self.subTest(integer_digits=count):
                crop,_=self.crop(count)
                separated=ExperienceOCR._separate_percent_point(crop)
                self.assertIsNotNone(separated)
                self.assertEqual(np.count_nonzero(separated),np.count_nonzero(crop[:,:,0]))

    def test_missing_dot_and_partial_leading_glyph_are_not_repaired(self):
        crop,tail=self.crop()
        crop[15:18,tail:tail+2]=0
        self.assertIsNone(ExperienceOCR._separate_percent_point(crop))
        crop,_=self.crop()
        crop[5:12,5:13]=0
        self.assertIsNone(ExperienceOCR._separate_percent_point(crop))

    def test_two_digit_percent_requires_literal_dot_consensus(self):
        ocr=ExperienceOCR.__new__(ExperienceOCR)
        crop,_=self.crop()
        for raw,expected in (('12.34',12.34),('1234',None),('12 34',None),
                             ('12,34',None),('12.3',None),('1.234',None),('101.34',None)):
            with self.subTest(raw=raw):
                ocr.last_diagnostics={}
                answers=[('1234',.99)]*3+[(raw,.99)]*3+[('',0)]*6
                with patch.object(ocr,'recognize',side_effect=answers):
                    self.assertEqual(ocr.read_percent(crop,[]),expected)


if __name__=='__main__':
    unittest.main()
