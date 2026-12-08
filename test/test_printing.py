"""File > Print: the page on screen on a sheet of its own."""

import os
import unittest.mock

import cairo
from gi.repository import GLib, Gtk

from . import (MComixTest, label_texts, pump, prompts_over, solid_pixbuf,
               wait_for)

from mcomix import printing


class _Sheet:
    """A print context drawing into an image of <width> by <height>."""

    def __init__(self, width, height):
        self.surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
        self._cr = cairo.Context(self.surface)
        self._cr.set_source_rgb(0, 0, 1)
        self._cr.paint()

    def get_width(self):
        return self.surface.get_width()

    def get_height(self):
        return self.surface.get_height()

    def get_cairo_context(self):
        return self._cr

    def colour(self, x, y):
        """The red, green and blue of the pixel at <x>, <y>."""
        self.surface.flush()
        offset = y * self.surface.get_stride() + x * 4
        blue, green, red = self.surface.get_data()[offset:offset + 3]
        return red, green, blue


class DrawTest(MComixTest):

    def test_the_picture_fills_the_sheet_one_way_and_is_centred_the_other(self):
        sheet = _Sheet(200, 100)
        printing.Printer._draw_page(None, sheet, 0,
                                    solid_pixbuf(10, 10, 0xff0000ff))
        # Ten times as large: 100 by 100, from 50 to 150 across, its
        # edges as sharp as the paper's.
        self.assertEqual((255, 0, 0), sheet.colour(100, 50))
        self.assertEqual((255, 0, 0), sheet.colour(50, 0))
        self.assertEqual((255, 0, 0), sheet.colour(149, 99))
        self.assertEqual((0, 0, 255), sheet.colour(49, 50))
        self.assertEqual((0, 0, 255), sheet.colour(150, 50))

    def test_transparency_prints_as_paper(self):
        sheet = _Sheet(20, 20)
        printing.Printer._draw_page(
            None, sheet, 0, solid_pixbuf(4, 4, 0x00ff0000, has_alpha=True))
        self.assertEqual((255, 255, 255), sheet.colour(10, 10))


class PrintTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.open_main_window_on_a_book()
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_number_of_pages() > 1,
            seconds=20))
        pump()
        self.printer = self.window.printer

    def tearDown(self):
        self.close_main_window()
        super().tearDown()

    def test_the_sheet_is_turned_the_way_the_picture_is(self):
        for size, orientation in (((30, 20), Gtk.PageOrientation.LANDSCAPE),
                                  ((20, 30), Gtk.PageOrientation.PORTRAIT)):
            with self.subTest(size=size):
                operation = self.printer.operation(solid_pixbuf(*size, 0))
                self.assertEqual(
                    orientation,
                    operation.get_default_page_setup().get_orientation())

    def test_a_page_named_in_another_encoding_still_prints(self):
        """A name that is not UTF-8, read with surrogate escapes, made
        the print job's name raise, and Print did nothing."""
        with unittest.mock.patch.object(
                self.window.imagehandler, 'get_path_to_page',
                return_value=os.path.join(self.tmp_dir, 'B\udcfcr.png')):
            operation = self.printer.operation(solid_pixbuf(20, 30, 0))
        self.assertEqual('B\ufffdr.png', operation.get_property('job-name'))

    def test_the_page_prints_into_a_pdf_and_what_was_chosen_is_kept(self):
        target = os.path.join(self.tmp_dir, 'page.pdf')
        operation = self.printer.operation(solid_pixbuf(20, 30, 0xff0000ff))
        operation.set_export_filename(target)
        self.assertEqual(
            Gtk.PrintOperationResult.APPLY,
            operation.run(Gtk.PrintOperationAction.EXPORT, self.window))
        pump()
        with open(target, 'rb') as pdf:
            self.assertEqual(b'%PDF', pdf.read(4))
        kept = operation.get_print_settings()
        self.assertIs(kept, self.printer.operation(
            solid_pixbuf(20, 30, 0)).get_print_settings())

    def test_print_asks_over_the_window_for_the_page_on_screen(self):
        with unittest.mock.patch.object(self.printer, 'operation') as made:
            self.window.actiongroup.get_action('print_page').activate()
        pixbuf = made.call_args.args[0]
        shown = self.window.clipboard.page_image()
        self.assertEqual((shown.get_width(), shown.get_height()),
                         (pixbuf.get_width(), pixbuf.get_height()))
        made.return_value.run.assert_called_once_with(
            Gtk.PrintOperationAction.PRINT_DIALOG, self.window)

    def test_nothing_is_printed_without_a_book(self):
        self.window.filehandler.close_file()
        pump()
        with unittest.mock.patch.object(self.printer, 'operation') as made:
            self.printer.print_page()
        made.assert_not_called()

    def test_a_failed_print_says_why(self):
        operation = unittest.mock.Mock()
        operation.get_error.side_effect = GLib.Error('The printer is gone')
        self.printer._done(operation, Gtk.PrintOperationResult.ERROR)
        pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(1, len(dialogs))
        texts = label_texts(dialogs[0])
        dialogs[0].destroy()
        pump()
        self.assertIn('The page could not be printed.', texts)
        self.assertIn('The printer is gone', texts)
