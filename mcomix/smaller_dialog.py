"""smaller_dialog.py - "Make books smaller...", in the library and the main
window's File menu.

One window asks what is to be done to the books: their pages made
smaller without loss, the oversized ones shrunk, each book repacked as a
ZIP, in any combination, and whether books with damaged files are
written too.  Every book is written once, with the progress, Stop and
summary of webp_dialog.write().

A shrink loses detail, so it is never ticked to begin with, and writes
nothing the reader has not seen first.  Ticked, it shows the height
limit and the WebP quality, and the window's button finds the books
instead: it reads them (webp_books.survey()) and lists those with pages
over the limit, with about how much room each would save.  Only the
books left ticked are shrunk; the others get the other steps, if any.
A book shrunk goes to the trash as it was.  Where the trash would refuse
some of the books, which is found before any is read, the window asks
what becomes of those (webp_books.Refused).

The books are read several at once, on threads of their own, and listed
in the order given.  Stop, or closing the window, ends the reading; what
was found so far is listed.
"""

import concurrent.futures
import os
import shutil

from gi.repository import GLib, Gtk, Pango

from mcomix import archive_packer
from mcomix import i18n
from mcomix import log
from mcomix import message_dialog
from mcomix import page_shrink
from mcomix import tools
from mcomix import webp_books
from mcomix import webp_dialog
from mcomix import widgets
from mcomix.dialog import Dialog, Response, WorkDialog
from mcomix.i18n import _
from mcomix.preferences import prefs

from collections.abc import Callable, Sequence
from dataclasses import replace

#: What answers "Find Books".
_FIND = Response.APPLY

#: The least the height limit can be set to, and the most: a WebP is
#: at most 16383 pixels high.
LEAST_LIMIT = 600
MOST_LIMIT = 16383

#: How wide the window is, in pixels, and how many characters its text
#: asks for at most, as webp_dialog's.
_WIDTH = 480
_CHARACTERS = 40

#: How far what belongs to a tick is set in below it, in pixels: as far
#: as the tick's own label.
_INDENT = 24

#: How high the list of books grows before it scrolls, in pixels.
_LIST_HEIGHT = 320


class SmallerDialog(WorkDialog):

    """What is to be done; with a shrink, how far the reading is, with
    Stop, then the books found, each ticked."""

    stays_until_destroyed = True

    def __init__(self, parent: Gtk.Window, books: Sequence[str],
                 formats: "Sequence[int | None]",
                 written: "Callable[[str, webp_books.Converted], None]",
                 open_book: Callable[[], "str | None"] = lambda: None,
                 select: "Callable[[list[str]], None] | None" = None,
                 start: "Callable[[Callable[[], None]], None]"
                 = lambda run: run(),
                 finished: Callable[[], None] = lambda: None) -> None:
        """<formats> are the archive types of <books>, in their order.
        <written>, <open_book>, <select> and <finished> are as
        webp_dialog.write() takes them.  Once the reader has said what
        to do, <start> is given what writes the books, to call when they
        are ready to be read, or never."""
        super().__init__(title=i18n.get_translation().ngettext(
                             'Make %d book smaller?',
                             'Make %d books smaller?',
                             len(books)) % len(books),
                         transient_for=parent, modal=True,
                         destroy_with_parent=True)
        self._parent = parent
        self._books = list(books)
        self._formats = list(formats)
        self._written = written
        self._open_book = open_book
        self._select = select
        self._start = start
        self._finished = finished
        # The book the thread waits for, written by it and read by the
        # tick; a read between two writes is a moment out of date.
        self._index = 0
        #: Whether the books are to be repacked, for the threads.
        self._repacking = False
        #: The books not read, the trash refusing them.
        self._left_out: frozenset[str] = frozenset()
        #: The books with pages over the limit, as the reading found
        #: each, in the order they were given.
        self.found: list[tuple[str, webp_books.Surveyed]] = []
        #: The books left out of the list, by why.
        self._left: dict[str, list[str]] = {}
        #: The books the trash would refuse as they were, found once a
        #: shrink is ticked.
        self.refused: frozenset[str] = frozenset()
        #: The tick of each book listed, by its path.
        self.ticks: dict[str, Gtk.CheckButton] = {}
        #: Whether the reading is over and what it found listed.
        self.surveyed = False

        self.set_size_request(_WIDTH, -1)
        self.set_resizable(False)
        widgets.set_border(self, 12)
        self.connect('response', self._response)

        # Said by each step what it does to the books and what is lost.
        self._lossless = Gtk.CheckButton(
            label=_('Make pages smaller without loss'),
            active=prefs['smaller without loss'])
        self._shrink = Gtk.CheckButton(label=_('Shrink oversized pages'))
        self._repack = Gtk.CheckButton(label=_('Repack as ZIP'),
                                       active=prefs['smaller as zip'])
        # Left alone by default: the archive written over, or removed for
        # its ZIP, would take with it what can still be got out of the file.
        self._without_damaged = Gtk.CheckButton(
            label=_('Also write books that have damaged files, leaving those '
                    'files out'),
            active=prefs['write without damaged files'])
        self._grid = Gtk.Grid(row_spacing=6, column_spacing=12)
        self._limit = Gtk.SpinButton.new_with_range(LEAST_LIMIT, MOST_LIMIT,
                                                    100)
        self._limit.set_value(prefs['shrink page height'])
        self._quality = Gtk.SpinButton.new_with_range(1, 100, 1)
        self._quality.set_value(prefs['shrink page quality'])
        # A book whose pages would lose detail to save a small share of
        # it is listed but not ticked.
        self._least = Gtk.SpinButton.new_with_range(0, 99, 1)
        self._least.set_value(prefs['shrink least share'])
        for row, (text, spin) in enumerate((
                (_('Page _height limit, in pixels:'), self._limit),
                (_('WebP _quality:'), self._quality),
                (_('_Least saving to shrink a book, in percent:'),
                 self._least))):
            label = Gtk.Label.new_with_mnemonic(text)
            label.set_xalign(0)
            label.set_mnemonic_widget(spin)
            self._grid.attach(label, 0, row, 1, 1)
            self._grid.attach(spin, 1, row, 1, 1)
        self._originals = self._text()
        #: What becomes of the originals the trash would refuse, by the
        #: button that picks it; never kept for the next time.
        self.choices: dict[webp_books.Refused, Gtk.CheckButton] = {}
        #: What a shrink asks besides, shown only while it is ticked.
        self._shrinking = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                  spacing=6, margin_start=_INDENT,
                                  visible=False)
        self._shrinking.append(self._grid)
        self._asked_the_trash = False
        #: How many of the books none of the steps ticked can write.
        self._stay = self._text()
        self._question = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                 spacing=6)
        for tick, caption in (
                (self._lossless,
                 _('PNG and GIF pages become WebP, JPEG pages are optimized. '
                   'Some other comic readers cannot show WebP.')),
                (self._shrink,
                 _('Pages over a height limit lose detail. The original '
                   'books go to the trash.')),
                (self._repack,
                 _('Every book becomes a ZIP: a CBR, CB7 or CBT is replaced '
                   'by a CBZ.'))):
            said = self._text()
            said.set_text(caption)
            said.add_css_class('dim-label')
            said.set_margin_start(_INDENT)
            tick.update_property([Gtk.AccessibleProperty.DESCRIPTION],
                                 [caption])
            self._question.append(tick)
            self._question.append(said)
            if tick is self._shrink:
                self._question.append(self._shrinking)
            tick.connect('toggled', lambda _tick: self._steps_changed())
        self._question.append(Gtk.Separator(margin_top=6, margin_bottom=6))
        self._question.append(self._without_damaged)
        self._question.append(self._stay)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._book = Gtk.Label(xalign=0, max_width_chars=_CHARACTERS,
                               visible=False)
        self._book.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self._bar = Gtk.ProgressBar(show_text=True, visible=False)
        self._status = self._text()
        self._status.set_visible(False)
        self._list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self._scrolled = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True, max_content_height=_LIST_HEIGHT,
            visible=False)
        self._scrolled.set_child(self._list)
        for widget in (self._question, self._book, self._bar,
                       self._status, self._scrolled):
            box.append(widget)
        widgets.pack(self.get_content_area(), box, True, True, 0)

        self.add_buttons(_('_Cancel'), Response.CANCEL,
                         _('_Find books'), _FIND)
        self.add_button(_('_Make smaller'), Response.OK).add_css_class(
            'destructive-action')
        self._steps_changed()
        self.set_visible(True)

    @staticmethod
    def _text() -> Gtk.Label:
        return Gtk.Label(xalign=0, wrap=True,
                         wrap_mode=Pango.WrapMode.WORD_CHAR,
                         max_width_chars=_CHARACTERS)

    def _show(self, response: int, visible: bool) -> None:
        button = self.get_widget_for_response(response)
        if button is not None:
            button.set_visible(visible)

    def _steps_changed(self) -> None:
        """Show what a shrink asks while it is ticked, and offer to go
        on only while a step ticked can write one of the books."""
        shrink = self._shrink.get_active()
        if shrink and not self._asked_the_trash:
            self._asked_the_trash = True
            self.refused = _refused_by_the_trash(self._books)
            if self.refused:
                self._offer_choices()
        self._shrinking.set_visible(shrink)
        self._show(_FIND, shrink)
        self._show(Response.OK, not shrink)
        steps = self.steps
        stay = sum(not steps.take(archive_type)
                   for archive_type in self._formats) if steps.any else 0
        self._stay.set_visible(stay > 0)
        self._stay.set_text(i18n.get_translation().ngettext(
            '%d book cannot be written in its format, and stays as it is.',
            '%d books cannot be written in their format, and stay as they '
            'are.', stay) % stay)
        able = steps.any and stay < len(self._books)
        for response in (_FIND, Response.OK):
            self.set_response_sensitive(response, able)
        # Enter reads the books, but writes over none.
        self.set_default_response(_FIND if shrink else Response.CANCEL)

    def _offer_choices(self) -> None:
        """Say that the trash would refuse some of the books, and offer
        what to do with those as they were: for this run only, beginning
        with what can be put back."""
        count = len(self.refused)
        self._originals.set_text(i18n.get_translation().ngettext(
            'There is no trash for %d of these books.',
            'There is no trash for %d of these books.', count) % count)
        trashes = dict.fromkeys(
            trash for trash in map(tools.made_trash,
                                   map(tools.replaced_path, self.refused))
            if trash is not None)
        offered = [(webp_books.Refused.KEEP,
                    _('Move the originals to a trash folder MComix makes'))] \
            if trashes else []
        offered += [(webp_books.Refused.LEAVE,
                     _('Do not shrink these books')),
                    (webp_books.Refused.DELETE,
                     _('Delete the originals permanently'))]
        first = None
        for choice, label in offered:
            button = Gtk.CheckButton(label=label, active=first is None)
            button.set_group(first)
            first = first or button
            self.choices[choice] = button
        if trashes:
            self.choices[webp_books.Refused.KEEP].set_tooltip_text(
                '\n'.join(map(i18n.to_display_string, trashes)))
        for widget in (self._originals, *self.choices.values()):
            self._shrinking.append(widget)

    @property
    def choice(self) -> webp_books.Refused:
        """What becomes of the originals the trash would refuse."""
        for choice, button in self.choices.items():
            if button.get_active():
                return choice
        return webp_books.Refused.LEAVE

    @property
    def shrink(self) -> page_shrink.Shrink:
        """The limit and the quality, as set."""
        return page_shrink.Shrink(self._limit.get_value_as_int(),
                                  self._quality.get_value_as_int())

    @property
    def steps(self) -> webp_dialog.Steps:
        """What is ticked, for every book alike."""
        return webp_dialog.Steps(
            lossless=self._lossless.get_active(),
            repack=self._repack.get_active(),
            without_damaged=self._without_damaged.get_active(),
            shrink=self.shrink if self._shrink.get_active() else None)

    def _keep_the_ticks(self) -> None:
        """Have the next question begin with the ticks of this one, but
        for the shrink's: what loses detail is asked for each time."""
        steps = self.steps
        prefs['smaller without loss'] = steps.lossless
        prefs['smaller as zip'] = steps.repack
        prefs['write without damaged files'] = steps.without_damaged

    def _response(self, dialog: Dialog, response: int) -> None:
        if response == _FIND and self._thread is None:
            self._survey()
        elif response == Response.OK and self.surveyed:
            self._write()
        elif response == Response.OK and self._thread is None:
            self._keep_the_ticks()
            self._write_books(self._books, self.steps)
        else:
            self._stop_or_close()

    def _survey(self) -> None:
        """Start reading the books, with what is set."""
        # A number typed in is taken only when its field loses the focus
        # or Enter is pressed: Alt+F reaches Find Books with the number
        # still typed, and the old one was read.
        for spin in (self._limit, self._quality, self._least):
            spin.update()
        self._keep_the_ticks()
        shrink = self.shrink
        prefs['shrink page height'] = shrink.limit
        prefs['shrink page quality'] = shrink.quality
        prefs['shrink least share'] = self._least.get_value_as_int()
        self._left_out = frozenset(
            self.refused if self.choice is webp_books.Refused.LEAVE else ())
        self._question.set_visible(False)
        self._show(_FIND, False)
        self._relabel(Response.CANCEL, _('_Stop'))
        self.set_default_response(Response.CANCEL)
        for widget in (self._book, self._bar):
            widget.set_visible(True)
        self._repacking = self._repack.get_active()
        self._start_work(lambda: self._run(shrink), 'shrink-survey')

    def _relabel(self, response: int, label: str) -> None:
        button = self.get_widget_for_response(response)
        if button is not None:
            button.set_label(label)
            button.set_use_underline(True)

    def _run(self, shrink: page_shrink.Shrink) -> None:
        """Read the books, several at once (webp_books.survey_threads()),
        and hand each over in the order given; on the thread."""
        with concurrent.futures.ThreadPoolExecutor(
                webp_books.survey_threads(len(self._books)),
                thread_name_prefix='shrink-survey') as pool:
            futures = [pool.submit(self._read, path, shrink)
                       for path in self._books]
            for index, (path, future) in enumerate(zip(self._books,
                                                       futures)):
                self._index = index
                outcome = future.result()
                if outcome is None:
                    pool.shutdown(cancel_futures=True)
                    break
                GLib.idle_add(self._book_read, path, outcome)
        GLib.idle_add(self._read_all)

    def _read(self, path: str, shrink: page_shrink.Shrink
              ) -> "webp_books.Surveyed | str | None":
        """What webp_books.survey() finds in the book at <path>, why it
        is left out of the list, or None once stopped; on a thread of
        the pool."""
        if self._stop.is_set():
            return None
        try:
            if path in self._left_out:
                raise webp_books.Skipped(webp_books.no_trash())
            webp_books.skip_if_open(path, self._open_book())
            return webp_books.survey(path, shrink, self._stop,
                                     self._repacking)
        except archive_packer.Cancelled:
            return None
        except webp_books.Skipped as reason:
            return str(reason)
        except OSError as failure:
            log.warning('Could not read "%s": %s',
                        i18n.to_display_string(path), failure)
            return str(failure)

    def _book_read(self, path: str,
                   outcome: "webp_books.Surveyed | str") -> bool:
        if isinstance(outcome, webp_books.Surveyed):
            self.found.append((path, outcome))
        else:
            self._left.setdefault(outcome, []).append(path)
        return GLib.SOURCE_REMOVE

    def _show_progress(self) -> bool:
        count = len(self._books)
        index = min(self._index, count - 1)
        self._book.set_text('%d / %d · %s' % (
            index + 1, count, i18n.to_display_string(
                os.path.basename(self._books[index]))))
        self._bar.set_fraction(self._index / count)
        return GLib.SOURCE_CONTINUE

    def _read_all(self) -> bool:
        """List what the reading found, once the thread is done."""
        self._ended()
        self.surveyed = True
        ngettext = i18n.get_translation().ngettext
        least = self._least.get_value_as_int()

        # The books worth shrinking first: those that save the largest
        # share of themselves, which are the ones ticked, and among
        # them those that gain the most for the detail they lose.  A
        # list of hundreds in the order given mixed them with the rest.
        for path, surveyed in sorted(self.found, reverse=True,
                                     key=lambda found: found[1].share):
            worth = surveyed.worth(least)
            tick = Gtk.CheckButton(active=worth)
            label = self._text()
            label.set_text(ngettext(
                '%(book)s: %(pages)d page over the limit, about %(size)s '
                '(%(share)d%%) smaller',
                '%(book)s: %(pages)d pages over the limit, about %(size)s '
                '(%(share)d%%) smaller', surveyed.pages) % {
                    'book': i18n.to_display_string(os.path.basename(path)),
                    'pages': surveyed.pages,
                    'size': GLib.format_size(surveyed.saved),
                    'share': round(100 * surveyed.share)})
            tick.set_child(label)
            if not worth:
                tick.set_tooltip_text(_(
                    'Shrinking it saves a smaller share of the book than the '
                    'least set for a book to be ticked.'))
            tick.connect('toggled', lambda _tick: self._ticks_changed())
            self.ticks[path] = tick
            self._list.append(tick)
        self._ticks_changed()
        for widget in (self._book, self._bar):
            widget.set_visible(False)
        self._status.set_visible(True)
        self._scrolled.set_visible(bool(self.found))
        more = bool(self.found or self._others())
        self._relabel(Response.CANCEL, _('_Cancel') if more else _('_Close'))
        self.set_response_sensitive(Response.CANCEL, True)
        self._show(Response.OK, more)
        return GLib.SOURCE_REMOVE

    def _ticks_changed(self) -> None:
        """Say how much shrinking the books left ticked would save and
        what becomes of the others, and offer to go on only while there
        is a book to write."""
        ngettext = i18n.get_translation().ngettext
        saved = sum(surveyed.saved for path, surveyed in self.found
                    if self.ticks[path].get_active())
        lines = [ngettext(
            '%(count)d book has pages over the limit, about %(size)s to save',
            '%(count)d books have pages over the limit, about %(size)s to '
            'save', len(self.found)) % {
                'count': len(self.found), 'size': GLib.format_size(saved)}]
        others = len(self._others())
        if others:
            lines.append(ngettext(
                '%d other book is written without shrinking its pages',
                '%d other books are written without shrinking their pages',
                others) % others)
        else:
            for reason, paths in sorted(self._left.items(),
                                        key=lambda item: -len(item[1])):
                lines.append(webp_dialog.left_line(reason, len(paths)))
        read = len(self.found) + sum(map(len, self._left.values()))
        if read < len(self._books):
            lines.append(webp_dialog.stopped_line(len(self._books) - read))
        deleted = len(self.deleted())
        if deleted:
            lines.append(ngettext(
                '%d original will be deleted permanently',
                '%d originals will be deleted permanently',
                deleted) % deleted)
        self._status.set_text('\n'.join(lines))
        self.set_response_sensitive(Response.OK,
                                    bool(self.ticked() or others))

    def ticked(self) -> list[str]:
        """The books listed and left ticked, in the order given."""
        return [path for path, _surveyed in self.found
                if self.ticks[path].get_active()]

    def _others(self) -> list[str]:
        """The books read and not to be shrunk, where they get another
        step: those over the limit but not ticked, and those left out of
        the list.  What a stop left unread is left alone."""
        if not (self._lossless.get_active() or self._repack.get_active()):
            return []
        read = {path for path, _surveyed in self.found}
        read.update(path for paths in self._left.values() for path in paths)
        return [path for path in self._books
                if path in read.difference(self.ticked())]

    def deleted(self) -> list[str]:
        """Those of the books ticked whose originals are deleted for good,
        the trash refusing them."""
        if self.choice is not webp_books.Refused.DELETE:
            return []
        return [path for path in self.ticked() if path in self.refused]

    def _write(self) -> None:
        """Write the books, those left ticked shrunk, in a window of
        their own; first asking, where the disk has no room to keep the
        books as they were in the trash, whether to delete them
        instead."""
        books = self.ticked()
        if not (books or self._others()):
            return
        # What is deleted takes no room beside the book shrunk.
        deleted = frozenset(self.deleted())
        short = self._short_of_room(
            [path for path in books if path not in deleted])
        if short is None:
            self._write_found(books, trash=True)
            return
        needed, free = short
        dialog = message_dialog.MessageDialog(self, modal=True)
        dialog.set_text(
            _('Not enough room to keep the books as they were'),
            _('The books shrunk take about %(needed)s on the disk, which '
              'has %(free)s free: the books as they were stay in the trash, '
              'and keep their room until it is emptied. Deleting them '
              'permanently instead frees their room as each book is '
              'written.') % {'needed': GLib.format_size(needed),
                             'free': GLib.format_size(free)})
        dialog.add_confirmation_buttons(
            _('_Cancel'), Response.CANCEL,
            _('_Delete originals permanently'), Response.OK)

        def answered(response: int) -> None:
            if response == Response.OK:
                self._write_found(books, trash=False)
        dialog.run_async(answered)

    def _short_of_room(self, books: list[str]) -> "tuple[int, int] | None":
        """Where the disk of any of <books> has less room free than the
        books shrunk will take beside the books as they were, kept in
        the trash, which is on the same disk: how much they take there,
        and how much is free.  None where every disk has room."""
        surveyed = dict(self.found)
        disks: dict[int, tuple[str, int]] = {}
        for path in books:
            folder = os.path.dirname(os.path.abspath(path))
            try:
                disk = os.stat(folder).st_dev
            except OSError:
                continue
            taken = surveyed[path].size - surveyed[path].saved
            disks[disk] = (folder, disks.get(disk, (folder, 0))[1] + taken)
        for folder, needed in disks.values():
            try:
                free = shutil.disk_usage(folder).free
            except OSError:
                continue
            if needed > free:
                return needed, free
        return None

    def _write_found(self, shrunk: list[str], trash: bool) -> None:
        """Write the books read, <shrunk> among them shrunk."""
        books = {*shrunk, *self._others()}
        self._write_books(
            [path for path in self._books if path in books],
            replace(self.steps, shrunk=frozenset(shrunk), trash=trash,
                    refused=self.choice))

    def _write_books(self, books: list[str], steps: webp_dialog.Steps
                     ) -> None:
        self.destroy()
        self._start(lambda: webp_dialog.write(
            self._parent, books, steps, self._written, self._open_book,
            self._finished, self._select))


def _refused_by_the_trash(books: Sequence[str]) -> frozenset[str]:
    """Those of <books> the trash would refuse, asked once for each
    folder they are in."""
    answers: dict[str, bool] = {}
    refused = set()
    for path in books:
        book = tools.replaced_path(path)
        folder = os.path.dirname(book)
        if folder not in answers:
            answers[folder] = tools.trash_refuses(book)
        if answers[folder]:
            refused.add(path)
    return frozenset(refused)

# vim: expandtab:sw=4:ts=4
