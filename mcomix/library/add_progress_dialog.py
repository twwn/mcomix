"""add_progress_dialog.py - What the library shows while it adds books.

A modal dialog with a progress bar and running counts, opened by
LibraryView.add_books() for the whole of a batch.  A timer of the main
loop adds the books, a few at a time, rather than a thread: the windows
answer in between, and the Stop button is what interrupts it.
"""

import os
import sqlite3
import time

from gi.repository import GLib, Gtk
from gi.repository import Pango

from mcomix.dialog import Dialog
from mcomix import archive_tools
from mcomix import i18n
from mcomix import labels
from mcomix import log
from mcomix import widgets
from mcomix.i18n import _
from mcomix.dialog import Response
from mcomix.library import backend as library_backend

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix.library import view

#: How many of the books not added the message names.
_NAMES_SHOWN = 3

#: How long books are added at a stretch, in seconds: no longer than a
#: press of Stop may go unanswered, and long against the commit that ends
#: each stretch, 11 ms on a disk.
_STRETCH = 0.1

#: The pause between two stretches, in milliseconds.  Not an idle
#: callback, which is always due: closing a book runs the main loop until
#: nothing is, and would stay for the whole batch.
_PAUSE = 5


def not_added_message(paths: Sequence[str]) -> str:
    """What the library says about the books at <paths>, which were
    not added: the reader is told, not only the log, and by name, since
    the book itself is what they have to look at."""
    names = ', '.join(i18n.to_display_string(os.path.basename(path))
                      for path in paths[:_NAMES_SHOWN])
    if len(paths) > _NAMES_SHOWN:
        names += ', …'
    return i18n.get_translation().ngettext(
        'Could not add %(count)d book to the library: %(names)s',
        'Could not add %(count)d books to the library: %(names)s',
        len(paths)) % {'count': len(paths), 'names': names}


class _AddLibraryProgressDialog(Dialog):

    """Dialog with a ProgressBar that adds books to the library."""

    def __init__(self, library: "view.LibraryView",
                 paths: Sequence[str], collection: int | None,
                 done: Callable[[int, list[str]], object]) -> None:
        """Adds the books at <paths> to the library, and also to the
        <collection>, unless it is None.  Once they are in, or Stop was
        pressed, <done> is called with how many were added and which
        could not be; not where the library closed first.
        """
        super().__init__(
            title=_('Adding books'), transient_for=library.window, modal=True)
        self.add_buttons(_('_Stop'), Response.CLOSE)

        self._library = library
        self._paths = paths
        self._collection = collection
        self._done: Callable[[int, list[str]], object] | None = done
        #: How many of the books have been gone through.
        self._gone_through = 0
        self._added = 0
        self._not_added: list[str] = []
        #: The books added that the library did not hold before, or only
        #: for having been read, by their absolute paths.
        self.newly_held: list[str] = []
        self._timer = 0
        self.set_size_request(400, -1)
        self.set_resizable(False)
        widgets.set_border(self, 4)
        self.connect('response', lambda dialog, _response: dialog._end())
        # On unrealize, not destroy, for the reason dialog.WorkDialog gives.
        self.connect('unrealize', lambda dialog: dialog._window_going())
        self.set_default_response(Response.CLOSE)

        main_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 5)
        widgets.set_border(main_box, 6)
        widgets.pack(self.get_content_area(), main_box, False, False, 0)
        hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 10)
        widgets.pack(main_box, hbox, False, False, 5)
        left_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 5)
        left_box.set_homogeneous(True)
        right_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 5)
        right_box.set_homogeneous(True)
        widgets.pack(hbox, left_box, False, False, 0)
        widgets.pack(hbox, right_box, False, False, 0)

        label = labels.BoldLabel(_('Added books:'))
        label.set_xalign(1.0)
        label.set_yalign(1.0)
        widgets.pack(left_box, label, True, True, 0)
        self._number_label = Gtk.Label(label='0')
        self._number_label.set_xalign(0)
        self._number_label.set_yalign(1.0)
        widgets.pack(right_box, self._number_label, True, True, 0)

        self._bar = Gtk.ProgressBar()
        widgets.pack(main_box, self._bar, False, False, 0)

        self._path_label = labels.ItalicLabel()
        self._path_label.set_xalign(0)
        self._path_label.set_width_chars(64)
        self._path_label.set_max_width_chars(64)
        self._path_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        widgets.pack(main_box, self._path_label, False, False, 0)
        self._show_progress()
        self.set_visible(True)
        self._timer = self._start_timer()

    def _start_timer(self) -> int:
        """Have the next books added after a pause, in which the windows
        answer and are drawn: both come before an idle priority."""
        return GLib.timeout_add(_PAUSE, self._add_some,
                                priority=GLib.PRIORITY_DEFAULT_IDLE)

    def _window_going(self) -> None:
        """The window goes: nothing more is added, nor said."""
        self._done = None
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _add_some(self) -> bool:
        """Add books for one stretch, and go on after a pause or end."""
        self._timer = 0
        until = time.monotonic() + _STRETCH
        backend = self._library.backend
        try:
            # The connection commits every statement by itself otherwise,
            # and add_book() makes three writes per book: 2,000 books
            # took 32.8 s, nearly all of it in fsync.  Not one for the
            # whole batch, which kept the database locked while the
            # windows answered.
            with backend.transaction():
                while self._gone_through < len(self._paths):
                    path = self._paths[self._gone_through]
                    self._gone_through += 1
                    # Asked inside the transaction, so that of two
                    # MComix adding one book only one finds it new.
                    held = os.path.abspath(path)
                    collected = backend.is_collected(held)
                    if backend.add_book(path, self._collection):
                        self._added += 1
                        # Still not held under this path where it leads
                        # to a book held under another.
                        if not collected and backend.is_collected(held):
                            self.newly_held.append(held)
                    elif not archive_tools.is_later_volume(path):
                        # A later volume is left out on purpose: its set
                        # is read through the first, so nothing is
                        # missing.
                        self._not_added.append(path)
                    if time.monotonic() >= until:
                        break
        except sqlite3.Error as error:
            log.error('Could not change the library: %s', error)
            self._end()
            self._library.tell(library_backend.write_failure(error),
                               error=True)
            return GLib.SOURCE_REMOVE
        if self._gone_through < len(self._paths):
            self._show_progress()
            self._timer = self._start_timer()
        else:
            self._end()
        return GLib.SOURCE_REMOVE

    def _show_progress(self) -> None:
        """Show how far the batch is, and the book that comes next."""
        total = len(self._paths)
        if self._gone_through < total:
            self._path_label.set_text(
                _("Adding '%s'…") % self._paths[self._gone_through])
            # How far through the batch, not how much of it went in: a
            # book that could not be added, or a later volume left out on
            # purpose, is still gone through.
            self._bar.set_fraction(self._gone_through / total)
        self._number_label.set_text('%d / %d' % (self._added, total))

    def _end(self) -> None:
        """Close the window and say what came of the batch, once."""
        done = self._done
        if done is None:
            return
        if self._not_added:
            self._library.tell(not_added_message(self._not_added), error=True)
        self.destroy()
        done(self._added, self._not_added)

# vim: expandtab:sw=4:ts=4
