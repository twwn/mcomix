"""comment_dialog.py - The comment files an archive carries.

One window, which follows whichever book is open: the files in the
archive whose extensions matched the comment extensions preference,
each on a page of a notebook, in a text view of its own.  A comment
still being extracted has its page added when the file turns up.
"""

import os
from gi.repository import Gtk, Pango

from mcomix.dialog import Dialog
from mcomix import i18n
from mcomix import widgets
from mcomix.i18n import _
from mcomix.dialog import Response

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


class _CommentsDialog(Dialog):

    def __init__(self, window: "main.MainWindow") -> None:
        super().__init__(title=_('Comments'), transient_for=window)
        self.add_buttons(_('_Close'), Response.CLOSE)

        self.set_default_response(Response.CLOSE)
        self.set_default_size(600, 550)
        widgets.set_border(self, 4)

        tag = Gtk.TextTag()
        tag.set_property('editable', False)
        tag.set_property('editable-set', True)
        tag.set_property('family', 'Monospace')
        tag.set_property('family-set', True)
        tag.set_property('scale', 0.9)
        tag.set_property('scale-set', True)
        tag_table = Gtk.TextTagTable()
        tag_table.add(tag)

        self._tag = tag
        self._tag_table = tag_table
        self._window = window
        #: The comment each extracted file holds, by path.
        self._comments: dict[str, int] = {}

        # One notebook for the life of the dialog, emptied and filled in
        # again whenever the book changes: taking it off the dialog and
        # packing another in its place said the same thing at more cost.
        self._notebook = Gtk.Notebook()
        self._notebook.set_scrollable(True)
        widgets.set_border(self._notebook, 6)
        widgets.pack(self.get_content_area(), self._notebook, True, True, 0)
        # In the notebook's place while the book has no comment file to
        # show, or no book is open: the window was left blank.
        self._none = Gtk.Label(label=_('No comment files'))
        self._none.add_css_class('dim-label')
        self._none.set_vexpand(True)
        widgets.set_border(self._none, 24)
        widgets.pack(self.get_content_area(), self._none, True, True, 0)

        self._window.filehandler.file_available += self._on_file_available
        self._window.filehandler.file_opened += self._update_comments
        self._window.filehandler.file_closed += self._update_comments
        # 'unrealize' rather than 'destroy', which GTK4 emits only when
        # the last reference to the window goes - whenever Python's
        # collector gets round to it, not when the window is closed.
        self.connect('unrealize', self._stop_following)
        self._update_comments()
        self.set_visible(True)

    def _stop_following(self, *args: object) -> None:
        """Stop hearing about the book, which a closed dialog shows nothing of.

        The callbacks hold the dialog only weakly, but a destroyed dialog
        is not collected, and one left listening would go on reading the
        comments of every book opened, once for each time it had been
        opened.
        """
        self._window.filehandler.file_available -= self._on_file_available
        self._window.filehandler.file_opened -= self._update_comments
        self._window.filehandler.file_closed -= self._update_comments

    def _on_file_available(self, path_list: Sequence[str]) -> None:
        for path in path_list:
            if path in self._comments and path not in self._shown:
                self._add_comment(path, self._comments[path])
        self._show_notebook()

    def _update_comments(self) -> None:

        # Out with the comments of the book before this one.
        while self._notebook.get_n_pages():
            self._notebook.remove_page(-1)
        self._comments = {}
        #: The comments that have a tab.  The extractor announces a file
        #: from the idle queue, so one that came out while the book was
        #: being listed here is shown here and announced after as well.
        self._shown: set[str] = set()

        for num in range(1, self._window.filehandler.get_number_of_comments() + 1):
            path = self._window.filehandler.get_comment_name(num)
            if self._window.filehandler.file_is_available(path):
                self._add_comment(path, num)
            else:
                # In case it's not ready yet, bump it's
                # extraction in front of the queue.
                self._window.filehandler.ask_for_files([path])
            self._comments[path] = num

        self._show_notebook()

    def _show_notebook(self) -> None:
        """Show the notebook if it has a comment to show, and say there
        is none where the book has none.

        An empty one says nothing, and a scrollable one without a page
        has GTK warn that its tab strip "reported min height -3" each
        time it is laid out.
        """
        shown = self._notebook.get_n_pages() > 0
        self._notebook.set_visible(shown)
        # A comment file still being extracted comes in a moment.
        self._none.set_visible(not shown and not self._comments)

    def _add_comment(self, path: str, num: int) -> None:

        self._shown.add(path)
        name = os.path.basename(path)

        page = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
        widgets.set_border(page, 8)

        scrolled = Gtk.ScrolledWindow()
        widgets.pack(page, scrolled, True, True, 0)

        text = self._window.filehandler.get_comment_text(num)
        if text is None:
            text = _('Could not read %s') % name

        text_buffer = Gtk.TextBuffer(tag_table=self._tag_table)
        text_buffer.set_text(text)
        text_buffer.apply_tag(self._tag, *text_buffer.get_bounds())
        text_view = Gtk.TextView(buffer=text_buffer)
        widgets.set_border(text_view, 6)
        scrolled.set_child(text_view)

        tab_label = Gtk.Label(label=i18n.to_unicode(name))
        # A long file name would widen the window past the screen:
        # shortened in the middle, which keeps the extension, and
        # whole in the tooltip.
        tab_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        tab_label.set_max_width_chars(30)
        tab_label.set_tooltip_text(tab_label.get_text())
        self._notebook.insert_page(page, tab_label, -1)


# vim: expandtab:sw=4:ts=4
