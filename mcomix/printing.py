"""printing.py - Printing the view on screen, or pages of the book."""

import dataclasses
import enum
import os
from typing import TypeVar

import cairo
from gi.repository import GdkPixbuf, GLib, Gtk
from PIL import Image

from mcomix import i18n
from mcomix import image_tools
from mcomix import labels
from mcomix import message_dialog
from mcomix import widgets
from mcomix.dialog import Dialog, Response
from mcomix.i18n import _

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


class What(enum.Enum):
    """What is printed."""
    #: The page or pages on screen, as Edit > Copy takes them.
    VIEW = enum.auto()
    #: The current page alone.
    PAGE = enum.auto()
    #: A range of the book's pages.
    RANGE = enum.auto()


class PerSheet(enum.Enum):
    """How many of a range's pages go on one sheet."""
    ONE = enum.auto()
    #: Two pages side by side, in the reading direction.
    FACING = enum.auto()
    #: The pages double page mode would show together.
    SPREAD = enum.auto()


class Fit(enum.Enum):
    """How large a picture is printed."""
    #: As large as the printable area lets the whole of it be.
    WHOLE = enum.auto()
    #: As wide as the printable area; a taller one is cut at the bottom.
    WIDTH = enum.auto()
    #: As large as at 100 % zoom on a screen of 96 dots to the inch.
    ACTUAL = enum.auto()


#: A picture's pixel at actual size, in points (1/72 inch).
POINTS_PER_PIXEL = 72 / 96

#: The pages on one sheet, left to right as they read; none stands for
#: the view as shown.
Sheet = tuple[int, ...]

_Option = TypeVar('_Option', bound=enum.Enum)


@dataclasses.dataclass
class Choice:
    """What the reader chose in the Print window."""
    what: What = What.VIEW
    #: The first and last page of a range, counted from 1.
    first: int = 1
    last: int = 1
    per_sheet: PerSheet = PerSheet.ONE
    fit: Fit = Fit.WHOLE


class _Job:
    """One print: the view on screen when it started, what is printed
    of the book, and the sheets that makes."""

    def __init__(self, view: GdkPixbuf.Pixbuf, choice: Choice) -> None:
        self.view = view
        self.choice = choice
        self.sheets: list[Sheet] = [()]
        #: Whether the first sheet's picture is wider than it is tall.
        self.wide = False
        #: The sheet last turned and its picture, which its drawing
        #: comes for next.
        self.picture: tuple[int, GdkPixbuf.Pixbuf] | None = None
        #: The book printed and its pages, as they were when the print
        #: was asked for: the window stays in use between two sheets.
        self.book: str | None = None
        self.pages: list[str] = []
        #: Whether that book was closed since, or opened anew.
        self.closed = False
        #: Whether a page went with the book before it was printed.
        self.lost = False

    def book_closed(self) -> None:
        self.closed = True


class Printer:

    """File > Print: by default the page as Edit > Copy takes it, on a
    sheet of its own, as large as the sheet's printable area lets it be
    and centred on it (upstream feature request 77).  The Print window
    before the desktop's print dialog prints the current page or a
    range of pages instead, one or two to a sheet, at another size."""

    def __init__(self, window: "main.MainWindow") -> None:
        self._window = window
        #: The printer and the paper the reader chose last, offered
        #: again by the next print for as long as MComix runs.
        self._settings: Gtk.PrintSettings | None = None
        self._page_setup: Gtk.PageSetup | None = None
        #: What the reader chose last in the Print window, kept the
        #: same way; a range is set anew from the book open.
        self.choice = Choice()

    def print_page(self, *args: object) -> None:
        """Ask the reader what to print, then where, and print."""
        pixbuf = self._window.clipboard.page_image()
        if pixbuf is None:
            return
        dialog = PrintDialog(self, pixbuf)
        dialog.connect('response', self._answered, pixbuf)
        dialog.present()

    def _answered(self, dialog: "PrintDialog", response: int,
                  pixbuf: GdkPixbuf.Pixbuf) -> None:
        """Hand what the Print window chose on to the desktop's print
        dialog, which chooses the printer, the paper and the copies."""
        printing = response == Response.OK
        if printing:
            self.choice = dialog.options.choice()
        dialog.destroy()
        if printing:
            self.operation(pixbuf).run(
                Gtk.PrintOperationAction.PRINT_DIALOG, self._window)

    def page_setup(self, picture: GdkPixbuf.Pixbuf | cairo.ImageSurface
                   ) -> Gtk.PageSetup:
        """The paper chosen last, or the default one, turned the way
        <picture> is: landscape for one wider than it is tall."""
        setup = (self._page_setup.copy() if self._page_setup is not None
                 else Gtk.PageSetup())
        setup.set_orientation(Gtk.PageOrientation.LANDSCAPE
                              if _wide(picture)
                              else Gtk.PageOrientation.PORTRAIT)
        return setup

    def operation(self, pixbuf: GdkPixbuf.Pixbuf) -> Gtk.PrintOperation:
        """A print of the view <pixbuf>, or of what the Print window
        chose.

        The sheet is turned the way the first sheet's picture is, as the
        Print window showed it, which the reader can still change in the
        desktop's dialog.
        """
        operation = Gtk.PrintOperation()
        operation.set_n_pages(1)
        operation.set_unit(Gtk.Unit.POINTS)
        operation.set_embed_page_setup(True)
        operation.set_allow_async(True)
        path = self._window.imagehandler.get_path_to_page()
        if path:
            operation.set_job_name(
                i18n.to_display_string(os.path.basename(path)))
        if self._settings is not None:
            operation.set_print_settings(self._settings)
        job = _Job(pixbuf, self._fitted(self.choice))
        job.book = self._window.filehandler.get_path_to_base()
        job.pages = self._window.imagehandler.get_image_files()
        job.sheets = self.sheets(job.choice)
        self._window.filehandler.file_closed += job.book_closed
        operation.set_default_page_setup(self.page_setup(
            self.sheet_pixbuf(job.sheets[0], pixbuf)))
        operation.connect('begin-print', self._begin_print, job)
        operation.connect('request-page-setup', self._turn_sheet, job)
        operation.connect('draw-page', self._draw_page, job)
        operation.connect('done', self._done, job)
        return operation

    def _fitted(self, choice: Choice) -> Choice:
        """<choice> with its range inside the book open."""
        count = max(1, self._window.imagehandler.get_number_of_pages())
        first, last = sorted((min(max(choice.first, 1), count),
                              min(max(choice.last, 1), count)))
        return dataclasses.replace(choice, first=first, last=last)

    def sheets(self, choice: Choice) -> list[Sheet]:
        """The sheets <choice> prints, each the pages on it.

        A spread is the pages double page mode shows together, which for
        a wide page depends on its size: a page not extracted yet is
        paired, so the caller waits for the range first.
        """
        handler = self._window.imagehandler
        if choice.what == What.VIEW:
            return [()]
        if choice.what == What.PAGE:
            return [(handler.get_current_page(),)]
        choice = self._fitted(choice)
        pages = range(choice.first, choice.last + 1)
        if choice.per_sheet == PerSheet.ONE:
            return [(page,) for page in pages]
        sheets: list[Sheet] = []
        page = choice.first
        while page <= choice.last:
            if page == choice.last or (
                    choice.per_sheet == PerSheet.SPREAD
                    and self._shown_alone(page)):
                sheets.append((page,))
                page += 1
            else:
                sheets.append((page, page + 1))
                page += 2
        return sheets

    def _shown_alone(self, page: int) -> bool:
        """Whether the view shows <page> without the one after it."""
        return (not self._window.is_double_page
                or self._window.imagehandler.get_virtual_double_page(page))

    def sheet_pixbuf(self, sheet: Sheet, view: GdkPixbuf.Pixbuf,
                     job: _Job | None = None) -> GdkPixbuf.Pixbuf:
        """The picture printed on <sheet>: <view>, one page, or two
        side by side, the first on the right in manga mode; the pages
        those of <job>'s book, where one is given."""
        if not sheet:
            return view
        pixbufs = [self._page(page, job) for page in sheet]
        if len(pixbufs) == 1:
            return pixbufs[0]
        left, right = pixbufs
        if self._window.is_manga_mode:
            left, right = right, left
        return image_tools.combine_pixbufs(left, right)

    def _still_open(self, job: _Job) -> bool:
        """Whether the book <job> prints is the one open."""
        return not job.closed \
            and self._window.filehandler.get_path_to_base() == job.book

    def _page(self, page: int, job: _Job | None = None) -> GdkPixbuf.Pixbuf:
        """The picture of <page>, read once it has been extracted.

        With a <job> it is a page of the book that one prints, which is
        not always the one open by now.  An archive's pages may still be
        on the disk after it was closed; where they are not, <job> is
        lost.
        """
        path = (self._window.imagehandler.get_path_to_page(page)
                if job is None else job.pages[page - 1])
        if job is None or self._still_open(job):
            self._window.filehandler.wait_on_file(path)
        if path is None:
            return image_tools.missing_page()
        try:
            return image_tools.load_pixbuf(path)
        except Exception:
            if job is not None and not self._still_open(job):
                job.lost = True
            return image_tools.missing_page()

    def _begin_print(self, operation: Gtk.PrintOperation,
                     context: Gtk.PrintContext, job: _Job) -> None:
        """Count the sheets of what the Print window chose."""
        choice = job.choice
        if choice.what == What.RANGE and choice.per_sheet == PerSheet.SPREAD \
                and self._window.imagehandler.get_image_files() == job.pages:
            for page in range(choice.first, choice.last + 1):
                self._window.filehandler.wait_on_file(job.pages[page - 1])
            job.sheets = self.sheets(choice)
        operation.set_n_pages(len(job.sheets))
        job.wide = _wide(self._picture(job, 0))

    def _picture(self, job: _Job, page_number: int) -> GdkPixbuf.Pixbuf:
        """The picture of sheet <page_number> of <job>."""
        if job.picture is None or job.picture[0] != page_number:
            job.picture = (page_number, self.sheet_pixbuf(
                job.sheets[page_number], job.view, job))
        return job.picture[1]

    def _turn_sheet(self, operation: Gtk.PrintOperation,
                    context: Gtk.PrintContext, page_number: int,
                    setup: Gtk.PageSetup, job: _Job) -> None:
        """Turn a sheet whose picture is shaped the other way from the
        first's the other way from the first sheet: a wide spread among
        tall pages is printed across, as large as the tall ones.  The
        first sheet is turned as the desktop's dialog left it, so a
        choice made there still holds for the sheets shaped like it."""
        if _wide(self._picture(job, page_number)) != job.wide:
            setup.set_orientation(_TURNED[setup.get_orientation()])

    def _draw_page(self, operation: Gtk.PrintOperation,
                   context: Gtk.PrintContext, page_number: int,
                   job: _Job) -> None:
        pixbuf = self._picture(job, page_number)
        if job.lost:
            operation.cancel()
            return
        paint(context.get_cairo_context(), context.get_width(),
              context.get_height(), surface(pixbuf), job.choice.fit)

    def _done(self, operation: Gtk.PrintOperation,
              result: Gtk.PrintOperationResult, job: _Job) -> None:
        """Keep what the reader chose, or say why nothing was printed,
        or not all."""
        self._window.filehandler.file_closed -= job.book_closed
        if job.lost:
            self._not_printed(None)
        elif result == Gtk.PrintOperationResult.APPLY:
            self._settings = operation.get_print_settings()
            self._page_setup = operation.get_default_page_setup()
        elif result == Gtk.PrintOperationResult.ERROR:
            try:
                operation.get_error()
                reason = None
            except GLib.Error as error:
                reason = error.message
            self._not_printed(reason)

    def _not_printed(self, reason: str | None) -> None:
        dialog = message_dialog.MessageDialog(
            self._window, buttons=Gtk.ButtonsType.CLOSE)
        dialog.set_text(_('The page could not be printed.'), reason)
        dialog.run_async(lambda response: None)


class PrintDialog(Dialog):

    """File > Print: what to print, how many pages to a sheet and how
    large, with the first sheet as it will come out.  Its Print button
    hands that on to the desktop's print dialog.

    A window of MComix' own rather than a tab in GTK's print dialog: the
    print dialog of the desktop's portal, which GTK 4 shows wherever one
    runs and always in a Flatpak, leaves an application's tabs out.
    """

    def __init__(self, printer: Printer, pixbuf: GdkPixbuf.Pixbuf) -> None:
        super().__init__(title=_('Print'), transient_for=printer._window,
                         modal=True, resizable=False)
        self.options = _Options(
            printer, _Job(pixbuf, printer._fitted(printer.choice)))
        self.get_content_area().append(self.options)
        widgets.set_border(self, 12)
        self.add_button(_('_Cancel'), Response.CANCEL)
        self.add_button(_('_Print…'), Response.OK).add_css_class(
            'suggested-action')
        self.set_default_response(Response.OK)


class _Options(Gtk.Box):

    """The Print window's options: what to print, how many pages to a
    sheet, how large, and the first sheet as it will come out."""

    #: The largest side of the picture of the first sheet.
    THUMBNAIL = 220

    def __init__(self, printer: Printer, job: _Job) -> None:
        super().__init__(spacing=18, margin_bottom=12)
        self._printer = printer
        self._job = job
        #: The first sheet and the surface drawn of it, kept while the
        #: choice leaves it the same.
        self._shown: tuple[Sheet, cairo.ImageSurface] | None = None
        count = max(1, printer._window.imagehandler.get_number_of_pages())
        choice = job.choice
        if choice.what != What.RANGE:
            choice = dataclasses.replace(choice, first=1, last=count)

        # A section to each question, its options under its heading, as
        # in GNOME's dialogs.
        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.append(options)
        self._first, self._last = (
            Gtk.SpinButton.new_with_range(1, count, 1) for _ in range(2))
        self._first.set_value(choice.first)
        self._last.set_range(choice.first, count)
        self._last.set_value(choice.last)
        dash = Gtk.Label(label='–')
        for spin, name in ((self._first, _('First page')),
                           (self._last, _('Last page'))):
            spin.set_activates_default(True)
            # Two numbers say nothing to a screen reader.
            spin.update_property([Gtk.AccessibleProperty.LABEL], [name])
            spin.connect('value-changed', self._changed)
        # The range never runs backwards.
        self._first.connect('value-changed', lambda first: (
            self._last.set_range(first.get_value(), count)))
        beside: dict[enum.Enum, tuple[Gtk.Widget, ...]] = {
            What.RANGE: (self._first, dash, self._last)}

        def section(heading: str, names: list[tuple[str, _Option]],
                    chosen: _Option) -> dict[_Option, Gtk.CheckButton]:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            label = labels.BoldLabel(heading)
            label.set_xalign(0)
            box.append(label)
            buttons: dict[_Option, Gtk.CheckButton] = {}
            group = None
            for name, value in names:
                button = Gtk.CheckButton(label=name, group=group,
                                         use_underline=True)
                button.set_active(value == chosen)
                group = group or button
                buttons[value] = button
                row = Gtk.Box(spacing=6, margin_start=12)
                row.append(button)
                for widget in beside.get(value, ()):
                    row.append(widget)
                box.append(row)
            options.append(box)
            return buttons

        self._what = section(_('What to print'),
                             [(_('The _view as shown'), What.VIEW),
                              (_('The current pa_ge'), What.PAGE),
                              (_('_These pages:'), What.RANGE)],
                             choice.what)
        self._per_sheet = section(_('On each sheet'),
                                  [(_('_One page'), PerSheet.ONE),
                                   (_('T_wo facing pages'), PerSheet.FACING),
                                   (_('The _spread as shown'), PerSheet.SPREAD)],
                                  choice.per_sheet)
        self._fit = section(_('Size on the sheet'),
                            [(_('The w_hole page'), Fit.WHOLE),
                             (_('_Fill the width'), Fit.WIDTH),
                             (_('_Actual size'), Fit.ACTUAL)],
                            choice.fit)
        # Heard once every option is there to be read.
        for buttons in (self._what, self._per_sheet, self._fit):
            for button in buttons.values():
                button.connect('toggled', self._toggled)

        self.thumbnail = Gtk.DrawingArea(content_width=self.THUMBNAIL,
                                         content_height=self.THUMBNAIL,
                                         valign=Gtk.Align.START)
        self.thumbnail.set_draw_func(self._draw_thumbnail)
        #: How many sheets the choice prints, of which the preview shows
        #: the first.
        self.count = Gtk.Label(css_classes=['dim-label'])
        # Halfway down the options, whatever shape the sheet is drawn.
        preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                          valign=Gtk.Align.CENTER)
        preview.append(self.thumbnail)
        preview.append(self.count)
        self.append(preview)
        self._changed()
        # A page on the first sheet that is not extracted yet is drawn
        # once it is.
        printer._window.imagehandler.page_available += self._page_available
        self.connect('unrealize', self._stop_following)

    def _page_available(self, page: int) -> None:
        # A wide page extracted can change how many sheets a range of
        # spreads takes.
        self._changed()

    def _stop_following(self, *args: object) -> None:
        """Stop hearing about pages, which a closed window shows none
        of."""
        self._printer._window.imagehandler.page_available -= \
            self._page_available

    def choice(self) -> Choice:
        """What the options say to print."""
        # A number typed is taken only when its field loses the focus or
        # Enter is pressed: Print reached by its access key, Alt+P, does
        # neither, and printed the range as it was before the typing.
        self._first.update()
        self._last.update()
        return Choice(what=_chosen(self._what),
                      first=self._first.get_value_as_int(),
                      last=self._last.get_value_as_int(),
                      per_sheet=_chosen(self._per_sheet),
                      fit=_chosen(self._fit))

    def _toggled(self, button: Gtk.CheckButton) -> None:
        # The option left goes off before the one chosen goes on: only
        # then do the options say what to print.
        if button.get_active():
            self._changed()

    def _changed(self, *args: object) -> None:
        ranged = self._what[What.RANGE].get_active()
        for widget in (self._first, self._last,
                       *self._per_sheet.values()):
            widget.set_sensitive(ranged)
        sheets = len(self._printer.sheets(self.choice()))
        self.count.set_label(i18n.get_translation().ngettext(
            '%d sheet', '%d sheets', sheets) % sheets)
        # As tall as the sheet is drawn, so the count stands under it.
        width, height = self._paper()[2]
        self.thumbnail.set_content_height(
            min(self.THUMBNAIL, round(self.THUMBNAIL * height / width)))
        self.thumbnail.queue_draw()

    def _first_sheet(self) -> cairo.ImageSurface | None:
        """The picture of the first sheet, small, or None while a page
        on it has not been extracted yet."""
        sheet = self._printer.sheets(self.choice())[0]
        if self._shown is not None and self._shown[0] == sheet:
            return self._shown[1]
        handler = self._printer._window.imagehandler
        if not all(handler.page_is_available(page) for page in sheet):
            return None
        pixbuf = self._printer.sheet_pixbuf(sheet, self._job.view)
        scale = min(1, 2 * self.THUMBNAIL
                    / max(pixbuf.get_width(), pixbuf.get_height()))
        small = image_tools.fit_in_rectangle(
            pixbuf, max(1, round(pixbuf.get_width() * scale)),
            max(1, round(pixbuf.get_height() * scale)))
        picture = surface(small)
        # Drawn at the size of the picture it stands for.
        picture.set_device_scale(small.get_width() / pixbuf.get_width(),
                                 small.get_height() / pixbuf.get_height())
        self._shown = (sheet, picture)
        return picture

    def _paper(self) -> tuple[cairo.ImageSurface | None, Gtk.PageSetup,
                              tuple[float, float]]:
        """The picture of the first sheet, small, its page setup and the
        size of its paper in points, turned the way the setup is."""
        points = Gtk.Unit.POINTS
        picture = self._first_sheet()
        setup = self._printer.page_setup(
            self._job.view if picture is None else picture)
        return picture, setup, (setup.get_paper_width(points),
                                setup.get_paper_height(points))

    def _draw_thumbnail(self, area: Gtk.DrawingArea, cr: "cairo.Context[cairo.Surface]",
                        width: int, height: int) -> None:
        """The sheet in the paper's shape, turned as it will be printed,
        its margins left blank."""
        points = Gtk.Unit.POINTS
        picture, setup, paper = self._paper()
        scale = min((width - 2) / paper[0], (height - 2) / paper[1])
        cr.translate((width - paper[0] * scale) / 2, 1)
        cr.scale(scale, scale)
        cr.rectangle(0, 0, *paper)
        cr.set_source_rgb(1, 1, 1)
        cr.fill_preserve()
        cr.set_source_rgb(0.5, 0.5, 0.5)
        cr.set_line_width(1 / scale)
        cr.stroke()
        if picture is None:
            return
        cr.translate(setup.get_left_margin(points),
                     setup.get_top_margin(points))
        paint(cr, setup.get_page_width(points),
              setup.get_page_height(points), picture, self.choice().fit)


#: Each orientation of a sheet, and the other way round from it.
_TURNED = {
    Gtk.PageOrientation.PORTRAIT: Gtk.PageOrientation.LANDSCAPE,
    Gtk.PageOrientation.LANDSCAPE: Gtk.PageOrientation.PORTRAIT,
    Gtk.PageOrientation.REVERSE_PORTRAIT:
        Gtk.PageOrientation.REVERSE_LANDSCAPE,
    Gtk.PageOrientation.REVERSE_LANDSCAPE:
        Gtk.PageOrientation.REVERSE_PORTRAIT,
}


def _wide(picture: GdkPixbuf.Pixbuf | cairo.ImageSurface) -> bool:
    """Whether <picture> is wider than it is tall."""
    return picture.get_width() > picture.get_height()


def _chosen(buttons: dict[_Option, Gtk.CheckButton]) -> _Option:
    """The option whose button is on."""
    return next(value for value, button in buttons.items()
                if button.get_active())


def paint(cr: "cairo.Context[cairo.Surface]", width: float, height: float,
          picture: cairo.ImageSurface, fit: Fit) -> None:
    """Draw <picture> into the area of <width> by <height> at the origin
    of <cr>, as large as <fit> says, centred where it is smaller than
    the area and from its top left where it is larger."""
    scale_x, scale_y = picture.get_device_scale()
    picture_width = picture.get_width() / scale_x
    picture_height = picture.get_height() / scale_y
    if fit == Fit.WHOLE:
        scale = min(width / picture_width, height / picture_height)
    elif fit == Fit.WIDTH:
        scale = width / picture_width
    else:
        scale = POINTS_PER_PIXEL
    cr.save()
    cr.rectangle(0, 0, width, height)
    cr.clip()
    cr.translate(max(0, (width - picture_width * scale) / 2),
                 max(0, (height - picture_height * scale) / 2))
    cr.scale(scale, scale)
    pattern = cairo.SurfacePattern(picture)
    pattern.set_filter(cairo.FILTER_GOOD)
    # Padded and filled to the picture's own edges: the filter would
    # otherwise blend its edge into the paper around it.
    pattern.set_extend(cairo.EXTEND_PAD)
    cr.set_source(pattern)
    cr.rectangle(0, 0, picture_width, picture_height)
    cr.fill()
    cr.restore()


def surface(pixbuf: GdkPixbuf.Pixbuf) -> cairo.ImageSurface:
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
