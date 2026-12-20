"""Exercise the actual native layout function with synthetic driver margins.

LayoutOnly never constructs a PrintDocument or opens a physical printer.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.name=='nt','Windows layout helper')
class NativePrintLayoutTests(unittest.TestCase):
    def layout(self,_mode='-LayoutOnly',**changes):
        job=dict(width_mm=93,height_mm=141,paper_width_mm=100,paper_height_mm=148,
            test_paper_width_mm=100.076,test_paper_height_mm=148.082,
            test_printable_x_mm=3,test_printable_y_mm=3,
            test_printable_width_mm=94,test_printable_height_mm=142,test_landscape=False)
        job.update(changes)
        with tempfile.TemporaryDirectory(prefix='iowo-print-layout-') as directory:
            request=Path(directory)/'request.json';request.write_text(json.dumps(job),encoding='utf-8')
            result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',
                str(Path(__file__).resolve().parents[1]/'windows_print.ps1'),'-RequestPath',str(request),_mode],
                capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=20,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode,0,result.stderr)
            return json.loads(result.stdout.strip().lstrip('\ufeff'))

    def test_complete_id_is_centered_with_safe_equal_borders_despite_driver_rounding(self):
        result=self.layout();self.assertTrue(result['ok'],result)
        bounds=result['layout']
        self.assertEqual((bounds['x_mm'],bounds['y_mm'],bounds['width_mm'],bounds['height_mm']),(3.5,3.5,93,141))
        self.assertEqual(100-bounds['x_mm']-bounds['width_mm'],3.5)
        self.assertEqual(148-bounds['y_mm']-bounds['height_mm'],3.5)

    def test_original_id_sized_page_regression_would_crop_and_is_rejected(self):
        result=self.layout(height_mm=143,paper_width_mm=93,paper_height_mm=143,
            test_paper_width_mm=93.218,test_paper_height_mm=143.002,
            test_printable_width_mm=87,test_printable_height_mm=137)
        self.assertFalse(result['ok']);self.assertIn('crop',result['error'])

    def test_small_left_and_up_adjustment_preserves_size_and_clears_right_and_bottom(self):
        result=self.layout(offset_x_mm=-.5,offset_y_mm=-.5)
        self.assertTrue(result['ok'],result)
        bounds=result['layout']
        self.assertEqual((bounds['x_mm'],bounds['y_mm'],bounds['width_mm'],bounds['height_mm']),(3,3,93,141))
        self.assertEqual(100-bounds['x_mm']-bounds['width_mm'],4)
        self.assertEqual(148-bounds['y_mm']-bounds['height_mm'],4)

    def test_adjustments_that_cross_hardware_margins_are_rejected(self):
        for changes in [dict(offset_x_mm=-1),dict(offset_y_mm=-1),
                        dict(offset_x_mm=1),dict(offset_y_mm=1)]:
            with self.subTest(changes=changes):
                result=self.layout(**changes)
                self.assertFalse(result['ok']);self.assertIn('crop',result['error'])

    def test_invalid_adjustment_is_rejected(self):
        for value in ['NaN','Infinity',1001]:
            with self.subTest(offset=value):
                result=self.layout(offset_x_mm=value)
                self.assertFalse(result['ok']);self.assertIn('adjustment',result['error'])





    def test_143mm_id_cannot_fit_with_3mm_margins_on_148mm_sheet(self):
        result=self.layout(height_mm=143)
        self.assertFalse(result['ok']);self.assertIn('crop',result['error'])

    def test_wrong_paper_and_landscape_are_rejected_before_printing(self):
        for width,height in [(100,150),(101.6,152.4),(210,297)]:
            with self.subTest(paper=(width,height)):
                result=self.layout(test_paper_width_mm=width,test_paper_height_mm=height)
                self.assertFalse(result['ok']);self.assertIn('Select 100 x 148',result['error'])
        result=self.layout(test_landscape=True)
        self.assertFalse(result['ok']);self.assertIn('Portrait',result['error'])

    def test_larger_or_asymmetric_hardware_margins_do_not_silently_clip_or_shrink(self):
        result=self.layout(test_printable_height_mm=139)
        self.assertFalse(result['ok']);self.assertIn('crop',result['error'])

    def test_missing_or_invalid_page_geometry_is_rejected(self):
        for changes in [dict(paper_width_mm=0),dict(test_paper_height_mm=0),dict(test_printable_width_mm=0)]:
            with self.subTest(changes=changes):self.assertFalse(self.layout(**changes)['ok'])

    def test_device_pixels_provide_precise_margins_for_drawing(self):
        caps=dict(dpi_x=360,dpi_y=360,paper_width=1418,paper_height=2098,
            offset_x=42,offset_y=42,printable_width=1334,printable_height=2014)
        result=self.layout(test_device_caps=caps)
        self.assertTrue(result['ok'],result)
        self.assertAlmostEqual(result['layout']['origin_x_mm'],42*25.4/360)
        self.assertAlmostEqual(result['layout']['origin_y_mm'],42*25.4/360)
        self.assertEqual(result['layout']['y_mm'],3.5)

    def test_actual_a4_device_is_rejected_even_when_managed_paper_says_100_by_148(self):
        # Captured read-only Epson L1300 DC geometry. The custom managed
        # PaperSize can claim 100 x 148 while the driver keeps its A4 default.
        caps=dict(dpi_x=360,dpi_y=360,paper_width=2976,paper_height=4209,
            offset_x=42,offset_y=42,printable_width=2892,printable_height=4125)
        result=self.layout(test_device_caps=caps)
        self.assertFalse(result['ok']);self.assertIn('209.97 x 296.97',result['error'])

    def test_device_resolution_must_be_valid(self):
        result=self.layout(test_device_caps=dict(dpi_x=0,dpi_y=360))
        self.assertFalse(result['ok']);self.assertIn('resolution',result['error'])

    def test_page_specific_measurement_with_windows_pdf_driver_never_submits_a_job(self):
        # Integration regression: the Framework's two-argument overload reads
        # A4 defaults even when the selected page is custom. Measure only; never
        # call Print(), display a dialog, or create a PDF/spool job.
        result=self.layout(_mode='-DriverCheckOnly',printer='Microsoft Print to PDF',
            title='Temporary geometry test',images=[])
        if not result['ok'] and 'selected printer is unavailable' in result.get('error',''):
            self.skipTest('Windows PDF driver is not installed')
        self.assertTrue(result['ok'],result)
        self.assertEqual((result['layout']['width_mm'],result['layout']['height_mm']),(93,141))

    def test_epson_stock_paper_form_is_accepted_without_printing(self):
        result=self.layout(_mode='-DriverCheckOnly',printer='EPSON L1300 Series',
            title='Read-only Epson paper test',images=[],offset_x_mm=-.5,offset_y_mm=-.5)
        if not result['ok'] and 'selected printer is unavailable' in result.get('error',''):
            self.skipTest('Epson driver is not installed')
        self.assertTrue(result['ok'],result)
        self.assertEqual((result['layout']['paper_width_mm'],result['layout']['paper_height_mm']),(100,148))
