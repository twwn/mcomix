"""File > Print: the view on screen, or pages of the book, on paper."""

import os
import re
import unittest.mock
import zlib

import cairo
from gi.repository import GLib, Gtk

from . import (MComixTest, get_testfile_path, label_texts, pump,
               prompts_over, solid_pixbuf, wait_for)

from mcomix import constants
from mcomix import image_tools
from mcomix import printing
from mcomix.preferences import prefs
from mcomix.dialog import Response
from mcomix.printing import Choice, Fit, PerSheet, What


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

    @staticmethod
    def _paint(sheet, pixbuf, fit=Fit.WHOLE):
        printing.paint(sheet.get_cairo_context(), sheet.get_width(),
                       sheet.get_height(), printing.surface(pixbuf), fit)

    def test_the_picture_fills_the_sheet_one_way_and_is_centred_the_other(self):
        sheet = _Sheet(200, 100)
        self._paint(sheet, solid_pixbuf(10, 10, 0xff0000ff))
        # Ten times as large: 100 by 100, from 50 to 150 across, its
        # edges as sharp as the paper's.
        self.assertEqual((255, 0, 0), sheet.colour(100, 50))
        self.assertEqual((255, 0, 0), sheet.colour(50, 0))
        self.assertEqual((255, 0, 0), sheet.colour(149, 99))
        self.assertEqual((0, 0, 255), sheet.colour(49, 50))
        self.assertEqual((0, 0, 255), sheet.colour(150, 50))

    def test_transparency_prints_as_paper(self):
        sheet = _Sheet(20, 20)
        self._paint(sheet, solid_pixbuf(4, 4, 0x00ff0000, has_alpha=True))
        self.assertEqual((255, 255, 255), sheet.colour(10, 10))

    def test_filling_the_width_runs_off_the_bottom(self):
        sheet = _Sheet(100, 100)
        self._paint(sheet, solid_pixbuf(10, 20, 0xff0000ff), Fit.WIDTH)
        # 100 by 200, from the top.
        self.assertEqual((255, 0, 0), sheet.colour(0, 0))
        self.assertEqual((255, 0, 0), sheet.colour(99, 99))

    def test_actual_size_is_the_size_at_100_percent_on_a_96_dpi_screen(self):
        sheet = _Sheet(100, 100)
        self._paint(sheet, solid_pixbuf(40, 40, 0xff0000ff), Fit.ACTUAL)
        # 30 by 30 points, centred: from 35 to 65.
        self.assertEqual((255, 0, 0), sheet.colour(36, 50))
        self.assertEqual((255, 0, 0), sheet.colour(64, 50))
        self.assertEqual((0, 0, 255), sheet.colour(33, 50))
        self.assertEqual((0, 0, 255), sheet.colour(67, 50))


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
        # Only the current page's name, which is what Print asks for:
        # the threads still loading the book's pages ask for theirs by
        # number, and a log line of theirs naming this one killed the
        # pytest-xdist worker, which cannot send a lone surrogate.
        handler = self.window.imagehandler
        page_path = handler.get_path_to_page

        def path_to_page(page=None):
            if page is None:
                return os.path.join(self.tmp_dir, 'B\udcfcr.png')
            return page_path(page)

        with unittest.mock.patch.object(handler, 'get_path_to_page',
                                        side_effect=path_to_page):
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

    def _print_windows(self):
        return [window for window in Gtk.Window.list_toplevels()
                if isinstance(window, printing.PrintDialog)
                and window.get_transient_for() is self.window]

    def _print_window(self):
        """The Print window, over the main window."""
        self.window.actiongroup.get_action('print_page').activate()
        pump()
        windows = self._print_windows()
        self.assertEqual(1, len(windows))
        return windows[0]

    def test_print_asks_what_and_then_where_for_the_page_on_screen(self):
        """The desktop's print dialog comes second: shown by the portal,
        as GTK shows it wherever one runs, it leaves a tab of MComix'
        own out."""
        with unittest.mock.patch.object(self.printer, 'operation') as made:
            dialog = self._print_window()
            self.assertTrue(dialog.get_modal())
            made.assert_not_called()
            dialog.get_widget_for_response(Response.OK).emit('clicked')
            pump()
        self.assertFalse(self._print_windows())
        pixbuf = made.call_args.args[0]
        shown = self.window.clipboard.page_image()
        self.assertEqual((shown.get_width(), shown.get_height()),
                         (pixbuf.get_width(), pixbuf.get_height()))
        made.return_value.run.assert_called_once_with(
            Gtk.PrintOperationAction.PRINT_DIALOG, self.window)

    def test_cancel_prints_nothing_and_keeps_nothing(self):
        with unittest.mock.patch.object(self.printer, 'operation') as made:
            dialog = self._print_window()
            dialog.options._what[What.PAGE].set_active(True)
            dialog.response(Response.CANCEL)
            pump()
        self.assertFalse(self._print_windows())
        made.assert_not_called()
        self.assertEqual(What.VIEW, self.printer.choice.what)

    def test_a_range_of_tall_pages_is_printed_upright(self):
        """The sheet is turned the way its first picture is, not the
        way the view was when Print was chosen."""
        self.printer.choice = Choice(What.RANGE, 1, 1)
        with unittest.mock.patch.object(
                self.printer, '_page', return_value=solid_pixbuf(20, 30, 0)):
            operation = self.printer.operation(solid_pixbuf(60, 30, 0))
        self.assertEqual(Gtk.PageOrientation.PORTRAIT,
                         operation.get_default_page_setup().get_orientation())

    def test_nothing_is_printed_without_a_book(self):
        self.window.filehandler.close_file()
        pump()
        with unittest.mock.patch.object(self.printer, 'operation') as made:
            self.printer.print_page()
        made.assert_not_called()

    def _sheets(self, what=What.RANGE, first=1, last=4,
                per_sheet=PerSheet.ONE):
        return self.printer.sheets(Choice(what, first, last, per_sheet))

    def test_the_view_and_the_current_page_are_one_sheet(self):
        self.window.set_page(2)
        pump()
        self.assertEqual([()], self._sheets(What.VIEW))
        self.assertEqual([(2,)], self._sheets(What.PAGE))

    def test_a_range_is_a_page_or_two_facing_pages_to_a_sheet(self):
        self.assertEqual([(2,), (3,), (4,)], self._sheets(first=2))
        self.assertEqual([(1, 2), (3, 4)],
                         self._sheets(per_sheet=PerSheet.FACING))
        self.assertEqual([(2, 3), (4,)],
                         self._sheets(first=2, per_sheet=PerSheet.FACING))

    def test_a_range_given_backwards_or_past_the_end_is_the_book(self):
        self.assertEqual([(1,), (2,), (3,), (4,)],
                         self._sheets(first=9, last=0))

    def test_spreads_are_paired_as_double_page_mode_pairs_them(self):
        prefs['virtual double page for fitting images'] = \
            constants.SHOW_DOUBLE_AS_ONE_TITLE
        prefs['default double page'] = True
        self.assertEqual([(1,), (2, 3), (4,)],
                         self._sheets(per_sheet=PerSheet.SPREAD))
        prefs['default double page'] = False
        self.assertEqual([(1,), (2,), (3,), (4,)],
                         self._sheets(per_sheet=PerSheet.SPREAD))

    def test_two_pages_read_left_to_right_or_in_manga_mode_right_to_left(self):
        red, blue = (solid_pixbuf(10, 10, colour)
                     for colour in (0xff0000ff, 0x0000ffff))
        with unittest.mock.patch.object(
                self.printer, '_page', side_effect=lambda page, _job=None:
                red if page == 1 else blue):
            for manga, left in ((False, (255, 0, 0)), (True, (0, 0, 255))):
                with self.subTest(manga=manga):
                    self.window.is_manga_mode = manga
                    pixbuf = self.printer.sheet_pixbuf((1, 2), None)
                    self.assertEqual(20, pixbuf.get_width())
                    self.assertEqual(left, tuple(pixbuf.get_pixels()[:3]))

    def test_a_range_prints_a_sheet_each(self):
        target = os.path.join(self.tmp_dir, 'pages.pdf')
        self.printer.choice = Choice(What.RANGE, 2, 4)
        operation = self.printer.operation(solid_pixbuf(20, 30, 0))
        operation.set_export_filename(target)
        operation.run(Gtk.PrintOperationAction.EXPORT, self.window)
        pump()
        self.assertEqual(3, operation.get_property('n-pages'))
        with open(target, 'rb') as pdf:
            self.assertEqual(b'%PDF', pdf.read(4))

    def test_a_sheet_shaped_unlike_the_first_is_turned_the_other_way(self):
        """A wide spread among tall pages is printed across the sheet,
        not small on one turned for the tall ones."""
        target = os.path.join(self.tmp_dir, 'pages.pdf')
        self.printer.choice = Choice(What.RANGE, 1, 3)
        sizes = {1: (20, 30), 2: (60, 30), 3: (20, 30)}
        with unittest.mock.patch.object(
                self.printer, '_page',
                side_effect=lambda page, _job=None: solid_pixbuf(
                    *sizes[page], 0)):
            operation = self.printer.operation(solid_pixbuf(20, 30, 0))
            operation.set_export_filename(target)
            operation.run(Gtk.PrintOperationAction.EXPORT, self.window)
            pump()
        # Cairo keeps the pages' dictionaries in compressed streams.
        with open(target, 'rb') as pdf:
            streams = re.findall(rb'stream\r?\n(.*?)endstream', pdf.read(),
                                 re.DOTALL)
        boxes = [box for stream in streams
                 for box in re.findall(rb'/MediaBox *\[ *0 0 ([\d.]+) ([\d.]+)',
                                       zlib.decompress(stream))]
        across = sorted(float(width) > float(height)
                        for width, height in boxes)
        # Two tall pages upright, the wide one across.
        self.assertEqual([False, False, True], across)

    def _options(self):
        return printing._Options(self.printer, printing._Job(
            self.window.clipboard.page_image(), self.printer.choice))

    def test_the_options_offer_pages_and_sheets_and_say_what_was_chosen(self):
        with unittest.mock.patch.object(self.printer, 'operation'):
            dialog = self._print_window()
            tab = dialog.options
            self.assertEqual(Choice(What.VIEW, 1, 4), tab.choice())
        # One or two pages to a sheet are for a range alone.
            self.assertFalse(
                tab._per_sheet[PerSheet.FACING].get_sensitive())
            tab._what[What.RANGE].set_active(True)
            self.assertTrue(tab._per_sheet[PerSheet.FACING].get_sensitive())
            tab._first.set_value(3)
            tab._per_sheet[PerSheet.FACING].set_active(True)
            tab._fit[Fit.WIDTH].set_active(True)
            dialog.response(Response.OK)
            pump()
            chosen = Choice(What.RANGE, 3, 4, PerSheet.FACING, Fit.WIDTH)
            self.assertEqual(chosen, self.printer.choice)
            # And the next print offers it again.
            dialog = self._print_window()
            self.assertEqual(chosen, dialog.options.choice())
            dialog.destroy()
            pump()

    def test_the_preview_says_how_many_sheets_are_printed(self):
        tab = self._options()
        self.assertEqual('1 sheet', tab.count.get_label())
        tab._what[What.RANGE].set_active(True)
        self.assertEqual('4 sheets', tab.count.get_label())
        tab._per_sheet[PerSheet.FACING].set_active(True)
        self.assertEqual('2 sheets', tab.count.get_label())
        tab._first.set_value(2)
        self.assertEqual('2 sheets', tab.count.get_label())
        tab._first.set_value(4)
        self.assertEqual('1 sheet', tab.count.get_label())

    def test_the_preview_stands_halfway_down_the_options(self):
        """Landscape paper is drawn less tall than the options: the
        preview and its count stood at their top."""
        with unittest.mock.patch.object(self.printer, 'operation'):
            dialog = self._print_window()
            self.addCleanup(dialog.destroy)
            tab = dialog.options
            preview = tab.count.get_parent()
            self.assertTrue(wait_for(lambda: tab.thumbnail.get_width() > 0))
            for what in (What.VIEW, What.RANGE):
                with self.subTest(what=what):
                    tab._what[what].set_active(True)
                    pump()
                    ok, bounds = preview.compute_bounds(tab)
                    self.assertTrue(ok)
                    self.assertLess(bounds.get_height(),
                                    tab.get_height() - 20)
                    top = bounds.get_y()
                    below = tab.get_height() - top - bounds.get_height()
                    self.assertLessEqual(abs(top - below), 1, (top, below))

    def test_the_range_is_set_on_its_own_row_and_never_runs_backwards(self):
        tab = self._options()
        # Beside "These pages:", not across from another option.
        row = tab._first.get_parent()
        self.assertIs(row, tab._what[What.RANGE].get_parent())
        self.assertIsNot(row, tab._what[What.PAGE].get_parent())
        tab._last.set_value(2)
        tab._first.set_value(3)
        self.assertEqual((3, 3), (tab._first.get_value_as_int(),
                                  tab._last.get_value_as_int()))
        tab._last.set_value(1)
        self.assertEqual(3, tab._last.get_value_as_int())
        # A number typed and not yet taken, as Print reached by its
        # access key leaves it, is what is printed.
        tab._what[What.RANGE].set_active(True)
        tab._last.set_text('4')
        self.assertEqual(4, tab.choice().last)
        # Enter in either prints.
        self.assertTrue(tab._first.get_activates_default())
        self.assertTrue(tab._last.get_activates_default())

    @staticmethod
    def _drawn(tab, width=220, height=220):
        """The colours of the first sheet as <tab> draws it, by row."""
        image = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
        tab._draw_thumbnail(tab.thumbnail, cairo.Context(image),
                            width, height)
        image.flush()
        data, stride = bytes(image.get_data()), image.get_stride()
        return [[data[row * stride + 4 * x:row * stride + 4 * x + 3]
                 for x in range(width)] for row in range(height)]

    def test_the_options_show_the_first_sheet_on_the_paper(self):
        rows = self._drawn(self._options())
        pixels = {pixel for row in rows for pixel in row}
        # The background, the paper's white and the page drawn on it.
        self.assertIn(b'\xff\xff\xff', pixels)
        self.assertGreater(len(pixels), 3)

    def test_the_first_sheet_is_shown_once_its_page_is_extracted(self):
        handler = self.window.imagehandler
        page = handler.get_current_page()
        # As it was before the page was extracted.
        handler._available_images.discard(page - 1)
        self.printer.choice = Choice(What.PAGE)
        with unittest.mock.patch.object(self.printer, 'operation'):
            dialog = self._print_window()
            self.addCleanup(dialog.destroy)
            tab = dialog.options
            self.assertTrue(wait_for(lambda: tab.thumbnail.get_width() > 0))
            pump()
            self.assertIsNone(tab._shown)
            handler.page_available(page)
            self.assertTrue(wait_for(lambda: tab._shown is not None))

    def test_the_sheet_shown_is_turned_the_way_it_will_print(self):
        """A wide picture is shown on landscape paper.  The tab of
        before turned the paper's size, which GTK had turned already, so
        landscape paper was drawn upright."""
        tab = self._options()
        for size, wide in (((60, 30), True), ((20, 30), False)):
            with self.subTest(size=size), unittest.mock.patch.object(
                    tab, '_first_sheet', return_value=printing.surface(
                        solid_pixbuf(*size, 0))):
                white = [[x for x, pixel in enumerate(row)
                          if pixel == b'\xff\xff\xff']
                         for row in self._drawn(tab)]
                papered = [row for row in white if row]
                across = max(row[-1] - row[0] for row in papered)
                self.assertEqual(wide, across > len(papered), (across,
                                                               len(papered)))

    def test_a_page_that_cannot_be_read_prints_as_a_missing_page(self):
        """A page whose file will not load, or that has no file, is
        printed as the picture the window shows for it, not left out
        with the sheets after it."""
        missing = image_tools.missing_page()
        size = (missing.get_width(), missing.get_height())
        handler = self.window.imagehandler
        with self.subTest('unreadable'), unittest.mock.patch.object(
                image_tools, 'load_pixbuf', side_effect=OSError(5, 'EIO')):
            page = self.printer._page(1)
            self.assertEqual(size, (page.get_width(), page.get_height()))
        with self.subTest('no file'), unittest.mock.patch.object(
                handler, 'get_path_to_page', return_value=None):
            page = self.printer._page(1)
            self.assertEqual(size, (page.get_width(), page.get_height()))

    def test_spreads_of_a_range_wait_for_every_page_of_it(self):
        """Which pages make a spread depends on their sizes, so a range
        printed in spreads waits for each of its pages to be extracted,
        the last one too; one printed a page to a sheet waits only for
        what it draws."""
        handler = self.window.imagehandler
        last = handler.get_path_to_page(4)
        self.assertIsNotNone(last)
        for per_sheet, waits in ((PerSheet.SPREAD, True),
                                 (PerSheet.ONE, False)):
            with self.subTest(per_sheet), unittest.mock.patch.object(
                    self.window.filehandler, 'wait_on_file') as wait:
                job = printing._Job(solid_pixbuf(20, 30, 0), Choice(
                    What.RANGE, 2, 4, per_sheet))
                job.book = self.window.filehandler.get_path_to_base()
                job.pages = handler.get_image_files()
                self.printer._begin_print(unittest.mock.Mock(), None, job)
                waited = [call.args[0] for call in wait.call_args_list]
                self.assertEqual(waits, last in waited, waited)

    def _printed_while(self, meanwhile):
        """Print the four pages of the book, <meanwhile> run between the
        first sheet and the second; the files printed, and whether the
        print says it failed."""
        self.printer.choice = Choice(What.RANGE, 1, 4)
        operation = self.printer.operation(solid_pixbuf(20, 30, 0))
        operation.set_export_filename(os.path.join(self.tmp_dir, 'book.pdf'))
        printed = []

        def load_pixbuf(path):
            pixbuf = image_tools.load_pixbuf(path)
            printed.append(path)
            return pixbuf

        def drawn(_operation, _context, number):
            # Not from an idle callback: closing a book runs the main
            # loop, and the sheets left would be drawn before it ends.
            if number == 0:
                meanwhile()
        operation.connect('draw-page', drawn)
        # In printing alone: the window's threads read pages as well.
        with unittest.mock.patch.object(
                printing, 'image_tools',
                unittest.mock.Mock(wraps=image_tools,
                                   load_pixbuf=load_pixbuf)):
            operation.run(Gtk.PrintOperationAction.EXPORT, self.window)
        pump()
        failed = prompts_over(self.window)
        for dialog in failed:
            self.assertEqual('The page could not be printed.',
                             dialog._primary.get_text())
            dialog.destroy()
        return printed, bool(failed)

    def test_another_book_opened_between_two_sheets_is_not_printed(self):
        """The pages were looked up by number in the book open when each
        sheet was drawn: the sheets left were the other book's, or
        missing pages."""
        pages = self.window.imagehandler.get_image_files()
        printed, failed = self._printed_while(
            lambda: self.window.filehandler.open_file(
                get_testfile_path('archives', '02-TAR-Normal.tar')))
        self.assertEqual(pages[:len(printed)], printed)
        self.assertEqual(len(printed) < len(pages), failed)

    def test_a_print_whose_pages_are_gone_ends_and_says_so(self):
        pages = self.window.imagehandler.get_image_files()

        def closed():
            self.window.filehandler.close_file()
            for page in pages:
                os.remove(page)
        printed, failed = self._printed_while(closed)
        self.assertEqual(1, len(printed))
        self.assertTrue(failed)

    def test_a_page_taken_out_between_two_sheets_is_printed(self):
        pages = self.window.imagehandler.get_image_files()
        printed, failed = self._printed_while(
            lambda: self.window.pages_replaced(pages[:1] + pages[2:], 1))
        self.assertEqual(pages, printed)
        self.assertFalse(failed)

    def test_a_failed_print_without_a_reason_says_so_alone(self):
        """GTK can end a print in error without one to give."""
        operation = unittest.mock.Mock()
        operation.get_error.return_value = None
        self.printer._done(operation, Gtk.PrintOperationResult.ERROR,
                           printing._Job(solid_pixbuf(20, 30, 0), Choice()))
        pump()
        dialog, = prompts_over(self.window)
        self.addCleanup(dialog.destroy)
        self.assertEqual('The page could not be printed.',
                         dialog._primary.get_text())
        self.assertFalse(dialog._secondary.get_visible())

    def test_a_failed_print_says_why(self):
        operation = unittest.mock.Mock()
        operation.get_error.side_effect = GLib.Error('The printer is gone')
        self.printer._done(operation, Gtk.PrintOperationResult.ERROR,
                           printing._Job(solid_pixbuf(20, 30, 0), Choice()))
        pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(1, len(dialogs))
        texts = label_texts(dialogs[0])
        dialogs[0].destroy()
        pump()
        self.assertIn('The page could not be printed.', texts)
        self.assertIn('The printer is gone', texts)
