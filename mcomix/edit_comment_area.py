"""edit_comment_area.py - The area in the editing window that displays comments."""

import os
import weakref
from collections.abc import Sequence
from gi.repository import GLib, Gdk, Gio, Gtk
from mcomix import column_list
from mcomix import rename_dialog
from mcomix import widgets
from mcomix.dialog import Response
from mcomix.i18n import _

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import edit_panel as edit_panel_module
    from mcomix import main


class _CommentArea(Gtk.Box, widgets.Releasable):

    """The area used for displaying and handling non-image files."""

    def __init__(self, panel: "edit_panel_module.EditPanel",
                 window: "main.MainWindow") -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._editor = weakref.ref(panel)
        self._window = window

        scrolled = Gtk.ScrolledWindow()
        widgets.pack(self, scrolled, True, True, 0)

        info = Gtk.Label(label=_('Please note that the only files that are automatically added to this list are those files in archives that MComix recognizes as comments.'))
        info.set_wrap(True)
        widgets.pack(self, info, False, False, 10)

        # A row carries the basename, the size as it is written out,
        # and the full path the archive is built from.  Several files can
        # be picked out at once, and Remove takes all of them.
        self._list = column_list.ColumnListView(multiple=True)
        self._list.add_text_column(_('Name'), 'name', expand=True)
        self._list.add_text_column(_('Size'), 'size')
        clicks = Gtk.GestureClick()
        clicks.set_button(3)
        clicks.connect('pressed', self._button_press)
        self._list.add_controller(clicks)

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_press)
        self._list.add_controller(keys)
        scrolled.set_child(self._list)

        self._popup_menu = self._create_popup_menu()

        # A comment file listed before it is out of the archive has its
        # size filled in when the extractor announces it.  'unrealize'
        # rather than 'destroy', which GTK4 emits only when the last
        # reference goes.
        self._window.filehandler.file_available += self._on_file_available
        self.connect('unrealize', self._stop_following)

    def _stop_following(self, *args: object) -> None:
        """Stop hearing about extracted files once the editor is gone."""
        self._window.filehandler.file_available -= self._on_file_available

    def _on_file_available(self, paths: Sequence[str]) -> None:
        """Give the rows of the files in <paths> their sizes."""
        arrived = set(paths)
        for row in self._list.each_row():
            if row.path in arrived and not row.size:
                row.size = self._size_of(row.path)
                row.changed()

    def release(self) -> None:
        """Take the comment area actions out, once the window is closed.

        GTK holds an inserted action group, and each action holds a
        handler that is a method of this area: a cycle through C that
        Python's collector cannot see, which kept the area - and its
        list - alive after the window had gone.
        """
        self.insert_action_group('commentarea', None)

    @property
    def _panel(self) -> "edit_panel_module.EditPanel":
        """The editor this area is part of.

        Held weakly: GTK holds the area for as long as the editor's
        widgets stand, which is for good once the editor is closed, and
        a plain reference would then keep the editor, and every page it
        shows, alive with it.
        """
        editor = self._editor()
        assert editor is not None, 'the editor is gone'
        return editor

    def _create_popup_menu(self) -> Gtk.PopoverMenu:
        """Build the right-click menu for the comment list.

        Undo and redo are the dialog's own Ctrl+Z and Ctrl+Y, and this
        menu is one of the two places the editor has to name them.
        """
        actions = Gio.SimpleActionGroup()
        for name, activated in (('rename', self._rename_file),
                                ('remove', self._remove_file),
                                ('undo', self._undo),
                                ('undo-all', self._undo_all),
                                ('redo', self._redo)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', activated)
            actions.add_action(action)
        self._actions = actions
        self.insert_action_group('commentarea', actions)

        model = Gio.Menu()
        removal = Gio.Menu()
        removal.append(_('Re_name file…'), 'commentarea.rename')
        removal.append(_('Remove from archive'), 'commentarea.remove')
        model.append_section(None, removal)
        history = Gio.Menu()
        history.append(_('_Undo'), 'commentarea.undo')
        history.append(_('Undo a_ll'), 'commentarea.undo-all')
        history.append(_('_Redo'), 'commentarea.redo')
        model.append_section(None, history)
        return widgets.context_menu(model)

    def _undo(self, *args: object) -> None:
        self._panel.undo()

    def _undo_all(self, *args: object) -> None:
        self._panel.undo_all()

    def _redo(self, *args: object) -> None:
        self._panel.redo()

    def fetch_comments(self) -> None:
        """Show the comment files the book holds, in its order, each under
        the name it is written with.

        The list is a view of the book's comment files
        (FileActions.comment_pairs()): what is there is replaced, not
        added to, so a second fetch does not list every comment twice.
        """
        self._list.set_rows([
            self._row_for(path, name)
            for path, name in self._window.file_actions.comment_pairs()])

    def _changed(self) -> None:
        """A change to the comment files was made here: the book has
        changed, and so does what the editor shows of it."""
        self._panel.book_changed()

    @staticmethod
    def _size_of(path: str) -> str:
        """How large the file at <path> is, or nothing while it is not
        there yet."""
        try:
            return GLib.format_size(os.stat(path).st_size)
        except FileNotFoundError:
            return ''

    @classmethod
    def _row_for(cls, path: str, name: str) -> column_list.Row:
        """The row for the file at <path>, called <name>: how large it is
        written out, and the file itself.

        The editor lists the comments as soon as the book is open, and
        the extractor may not have reached one yet: its size comes when
        it does (_on_file_available).  Reading it here raised
        FileNotFoundError, and the editor opened with no comments listed
        and without the pages picked out in the window.
        """
        return column_list.Row(name=name, size=cls._size_of(path), path=path)

    def get_file_listing(self) -> list[str]:
        """The full paths of the files the list shows, in order."""
        return [row.path for row in self._list.each_row()]

    def _numbers(self, rows: Sequence[column_list.Row]) -> list[int]:
        """The numbers of <rows> in the list, counted from 1 as the book
        counts its comment files."""
        picked = {id(row) for row in rows}
        return [number for number, row
                in enumerate(self._list.each_row(), 1) if id(row) in picked]

    def _rename_file(self, *args: object) -> None:
        """Ask what to call the file that is selected.

        The same dialog the pages are renamed through, and the same
        rules: the name replaces the whole of the old one, an extension
        left off is kept, and a name that something else in the archive
        holds is warned about rather than taken.  Only one file can be
        named at a time, so with several picked out nothing is asked.
        """
        rows = self._list.get_selected_rows()
        if len(rows) != 1:
            return
        row = rows[0]

        def clash(typed: str) -> "rename_dialog.Clash | None":
            """What holds the name that has been typed, if anything.

            A file of this list can be swapped with or written over,
            both being rows here.  A page cannot: it belongs to the
            list in the other tab, which this one does not touch, so
            the name is warned about and nothing is offered.
            """
            name = rename_dialog.read(row.name, typed)
            if name is None:
                return None
            if self._row_called(name, row) is not None:
                return rename_dialog.Clash(
                    _('Another file in the archive is called "%s" already.')
                    % name, True)
            page = self._window.file_actions.page_called(name, 0)
            if page is not None:
                return rename_dialog.Clash(
                    _('A page of the book is called "%s" already.') % name,
                    False)
            return None

        rename_dialog.ask(
            self._panel.editor_window(), title=_('Rename file?'),
            prompt=_('Please enter a new name for this file.'),
            name=row.name, clash=clash,
            answered=lambda response, typed: self._rename_answered(
                row, response, typed))

    def _row_called(self, name: str,
                    other_than: column_list.Row) -> "column_list.Row | None":
        """The row called <name>, if one other than <other_than> is."""
        for row in self._list.each_row():
            if row is not other_than and row.name == name:
                return row
        return None

    def _rename_answered(self, row: column_list.Row, response: int,
                         typed: str) -> None:
        """Do what was answered with the name that was typed.

        Each answer is one change to the book, so one undo takes it back:
        a rename of one file, or a swap or replacement, which changes two
        files or takes one away.
        """
        name = rename_dialog.read(row.name, typed)
        if name is None:
            return
        files = self._window.file_actions
        other = self._row_called(name, row)
        if response == Response.OK and other is None:
            files.rename_comment(self._numbers([row])[0], typed)
        elif response == rename_dialog.SWAP and other is not None:
            names = dict(files.comment_pairs())
            names[row.path], names[other.path] = \
                names[other.path], names[row.path]
            files.change_comments(list(names.items()))
        elif response == rename_dialog.REPLACE and other is not None:
            files.change_comments(
                [(path, name if path == row.path else called)
                 for path, called in files.comment_pairs()
                 if path != other.path])
        else:
            return
        self._changed()

    def _remove_file(self, *args: object) -> None:
        """Take every selected file out of the book, as one change: one
        undo puts them all back."""
        rows = self._list.get_selected_rows()
        if rows and self._window.file_actions.remove_comments(
                self._numbers(rows)):
            self._changed()

    def _button_press(self, gesture: Gtk.GestureClick, n_press: int,
                      x: float, y: float) -> None:
        """Handle mouse button presses on the area."""
        row = self._list.row_at(x, y)
        if row is None:
            return

        if row not in self._list.get_selected_rows():
            # Rename and Remove act on the selected rows, so a row the
            # menu is opened over is selected first, alone and with the
            # focus, as in the list of pages beside this one.  One that
            # is already picked out keeps the others picked out with it.
            self._list.select_row(row, focus=True)

        self._popup(x, y)

    def _popup(self, x: float = 0, y: float = 0) -> None:
        """Open the menu at (<x>, <y>) in the list. Remove is offered where
        a file is selected; Rename only where exactly one is, since one
        name cannot go to several files. The keys open it with none, and
        both then did nothing."""
        picked = len(self._list.get_selected_rows())
        widgets.simple_action(self._actions, 'rename').set_enabled(picked == 1)
        widgets.simple_action(self._actions, 'remove').set_enabled(picked > 0)
        widgets.popup_at(self._popup_menu, self._list, x, y)

    def _key_press(self, controller: Gtk.EventControllerKey, keyval: int,
                   keycode: int, state: Gdk.ModifierType) -> bool:
        """Handle key presses on the area: the keys of the list of
        pages beside it."""
        if widgets.list_key(
                keyval, state, self._remove_file, self._rename_file,
                self._popup):
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

# vim: expandtab:sw=4:ts=4
