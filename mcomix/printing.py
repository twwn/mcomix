"""printing.py - Printing the page on screen."""

import os

import cairo
from gi.repository import GdkPixbuf, GLib, Gtk
from PIL import Image

from mcomix import i18n
from mcomix import image_tools
from mcomix import message_dialog
from mcomix.i18n import _

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


class Printer:

    """File > Print: the page as Edit > Copy takes it, on a sheet of its
    own, as large as the sheet's printable area lets it be and centred
    on it (upstream feature request 77)."""

    def __init__(self, window: "main.MainWindow") -> None:
        self._window = window
        #: The printer and the paper the reader chose last, offered
        #: again by the next print for as long as MComix runs.
        self._settings: Gtk.PrintSettings | None = None
        self._page_setup: Gtk.PageSetup | None = None

    def print_page(self, *args: object) -> None:
        """Ask the reader where and how, and print the open page."""
        pixbuf = self._window.clipboard.page_image()
        if pixbuf is None:
            return
        self.operation(pixbuf).run(Gtk.PrintOperationAction.PRINT_DIALOG,
                                   self._window)

    def operation(self, pixbuf: GdkPixbuf.Pixbuf) -> Gtk.PrintOperation:
        """A print of <pixbuf>, on one sheet.

        The sheet is turned the way the picture is, landscape for a
        picture wider than it is tall, which the reader can still change
        in the dialog.
        """
        operation = Gtk.PrintOperation()
        operation.set_n_pages(1)
        operation.set_embed_page_setup(True)
        operation.set_allow_async(True)
        path = self._window.imagehandler.get_path_to_page()
        if path:
            operation.set_job_name(
                i18n.to_display_string(os.path.basename(path)))
        if self._settings is not None:
            operation.set_print_settings(self._settings)
        setup = (self._page_setup.copy() if self._page_setup is not None
                 else Gtk.PageSetup())
        setup.set_orientation(
            Gtk.PageOrientation.LANDSCAPE
            if pixbuf.get_width() > pixbuf.get_height()
            else Gtk.PageOrientation.PORTRAIT)
        operation.set_default_page_setup(setup)
        operation.connect('draw-page', self._draw_page, pixbuf)
        operation.connect('done', self._done)
        return operation

    @staticmethod
    def _draw_page(operation: Gtk.PrintOperation,
                   context: Gtk.PrintContext, page_number: int,
                   pixbuf: GdkPixbuf.Pixbuf) -> None:
        """Draw <pixbuf> on the sheet, scaled to fit and centred."""
        width, height = context.get_width(), context.get_height()
        scale = min(width / pixbuf.get_width(), height / pixbuf.get_height())
        cr = context.get_cairo_context()
        cr.translate((width - pixbuf.get_width() * scale) / 2,
                     (height - pixbuf.get_height() * scale) / 2)
        cr.scale(scale, scale)
        pattern = cairo.SurfacePattern(_surface(pixbuf))
        pattern.set_filter(cairo.FILTER_GOOD)
        # Padded and filled to the picture's own edges: the filter would
        # otherwise blend its edge into the paper around it.
        pattern.set_extend(cairo.EXTEND_PAD)
        cr.set_source(pattern)
        cr.rectangle(0, 0, pixbuf.get_width(), pixbuf.get_height())
        cr.fill()

    def _done(self, operation: Gtk.PrintOperation,
              result: Gtk.PrintOperationResult) -> None:
        """Keep what the reader chose, or say why nothing was printed."""
        if result == Gtk.PrintOperationResult.APPLY:
            self._settings = operation.get_print_settings()
            self._page_setup = operation.get_default_page_setup()
        elif result == Gtk.PrintOperationResult.ERROR:
            try:
                operation.get_error()
                reason = None
            except GLib.Error as error:
                reason = error.message
            dialog = message_dialog.MessageDialog(
                self._window, buttons=Gtk.ButtonsType.CLOSE)
            dialog.set_text(_('The page could not be printed.'), reason)
            dialog.run_async(lambda response: None)


def _surface(pixbuf: GdkPixbuf.Pixbuf) -> cairo.ImageSurface:
    """<pixbuf> as a surface Cairo draws, transparency laid on white
    as on paper."""
    image = image_tools.pixbuf_to_pil(pixbuf)
    if image.mode != 'RGB':
        image = image.convert('RGBA')
        white = Image.new('RGBA', image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(white, image).convert('RGB')
    data = bytearray(image.tobytes('raw', 'BGRX'))
    return cairo.ImageSurface.create_for_data(
        data, cairo.FORMAT_RGB24, image.width, image.height,
        image.width * 4)


# vim: expandtab:sw=4:ts=4
