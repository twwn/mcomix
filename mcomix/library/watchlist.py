"""watchlist.py - The dialog for the directories the library watches.

A list of the watched directories, one row each, with the collection
what turns up there is filed in and whether subdirectories are walked
as well.  Both of those are edited in place and write straight to the
watchlist table, and the Remove button follows the selection.  Below
it, the folders inside the watched ones that the scans pass over, with
Exclude and Include.  The checkbox below them is the "scan on startup" preference, and Scan now
starts by hand the same search that preference runs when the library
opens, without closing the dialog - as does closing it after a change.
It is offered only while there is a directory to scan.
"""

import os
from gi.repository import Gdk, Gio, Gtk, GLib, Pango

from mcomix.library import backend_types
from mcomix.dialog import Dialog
from mcomix import column_list
from mcomix import constants
from mcomix import widgets
from mcomix.preferences import prefs
from mcomix.i18n import _
from mcomix.dialog import Response

from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from mcomix.library import view


class WatchListDialog(Dialog):
    """ Dialog for managing watched directories. """

    RESPONSE_SCANNOW = 1000

    def __init__(self, library: "view.LibraryView") -> None:
        super().__init__(
            title=_("Watched folders"), transient_for=library.window,
            destroy_with_parent=True, modal=True)
        self.add_buttons(_('_Scan now'), WatchListDialog.RESPONSE_SCANNOW,
                         _('_Close'), Response.CLOSE)

        #: Stores a reference to the library
        self.library = library
        #: True if changes were made to the watchlist. Not 100% accurate.
        self._changed = False

        self.set_default_response(Response.CLOSE)

        # Initialize the list control showing existing watch directories
        self._list = column_list.ColumnListView()
        # Cut in the middle, as the excluded folders below are: cut at
        # the end, every row read "/home/…" beside the two columns after
        # it, which hid the folder's own name.
        self._list.add_text_column(_("Folder"), 'directory', expand=True,
                                   ellipsize=Pango.EllipsizeMode.MIDDLE)
        self._list.add_choice_column(_("Collection"), 'collection_id',
                                     self._collection_names,
                                     self._collection_chosen,
                                     shown=self._collection_name_of)
        self._list.add_toggle_column(_("With subfolders"), 'recursive',
                                     self._recursive_changed_cb)
        self.connect_while_open(self._list.selection, 'selection-changed',
                                self._item_selected_cb)
        # Delete takes the selected folder off the list, as Remove does
        # and as Delete does in the bookmarks and the library.
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_pressed)
        self._list.add_controller(keys)

        add_button = Gtk.Button.new_with_mnemonic(_('_Add'))
        add_button.connect('clicked', self._add_cb)
        self._remove_button = remove_button = Gtk.Button.new_with_mnemonic(_('_Remove'))
        remove_button.set_sensitive(False)
        remove_button.connect('clicked', self._remove_cb)

        button_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
        widgets.pack(button_box, add_button, False, False, 0)
        widgets.pack(button_box, remove_button, False, False, 2)

        main_box = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
        scroll_window = Gtk.ScrolledWindow()
        scroll_window.set_child(self._list)
        widgets.pack(main_box, scroll_window, True, True, 2)
        widgets.pack(main_box, button_box, False, False, 0)
        widgets.pack(self.get_content_area(), main_box, True, True, 0)

        # The folders inside the watched ones that the scans pass over,
        # laid out as the watched ones are.
        heading = Gtk.Label(label=_('Excluded folders'), xalign=0,
                            margin_top=8, margin_start=2)
        heading.add_css_class('heading')
        widgets.pack(self.get_content_area(), heading, False, False, 2)
        self._excluded = column_list.ColumnListView()
        # Cut in the middle: the last folders tell one from the other.
        self._excluded.add_text_column(
            _("Folder"), 'directory', expand=True,
            ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.connect_while_open(self._excluded.selection, 'selection-changed',
                                self._excluded_selected)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._excluded_key_pressed)
        self._excluded.add_controller(keys)
        exclude_button = Gtk.Button.new_with_mnemonic(_('_Exclude…'))
        exclude_button.connect('clicked', self._exclude_cb)
        self._include_button = Gtk.Button.new_with_mnemonic(_('_Include'))
        self._include_button.set_sensitive(False)
        self._include_button.connect('clicked', self._include_cb)
        excluded_buttons = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
        widgets.pack(excluded_buttons, exclude_button, False, False, 0)
        widgets.pack(excluded_buttons, self._include_button, False, False, 2)
        # Both lists end at one edge.
        buttons = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        buttons.add_widget(button_box)
        buttons.add_widget(excluded_buttons)
        excluded_box = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
        excluded_scroll = Gtk.ScrolledWindow()
        excluded_scroll.set_child(self._excluded)
        widgets.pack(excluded_box, excluded_scroll, True, True, 2)
        widgets.pack(excluded_box, excluded_buttons, False, False, 0)
        widgets.pack(self.get_content_area(), excluded_box, True, True, 0)
        self._fill_excluded()

        auto_checkbox = Gtk.CheckButton(
            # The scan runs the first time the library is shown after a
            # start (view.py); the library is shown, not opened, since it
            # left its window of its own.
            label=_('_Look for new books when the library is first shown'),
            use_underline=True)
        auto_checkbox.set_active(prefs['scan for new books on library startup'])
        auto_checkbox.connect('toggled', self._auto_scan_toggled_cb)
        widgets.pack(self.get_content_area(), auto_checkbox, False, False, 5)

        # After the Remove button, which the selection turns on and off
        # as soon as there are rows to select, and after the Scan now
        # button that _fill_model() turns on and off with the list.
        self._fill_model()

        self.set_default_size(600, 480)
        self.connect('response', self._response_cb)
        self.set_visible(True)

    def get_selected_watchlist_entry(
            self) -> "backend_types._WatchListEntry | None":
        """ Returns the selected watchlist entry, or None if no row is
        selected. """
        row = self._list.get_selected_row()
        if row is None:
            return None
        return self.library.backend.watchlist.get_watchlist_entry(
            row.directory)

    def _fill_model(self) -> None:
        """ Empties the list and updates it from the database. """
        self._list.set_rows(
            column_list.Row(directory=entry.directory,
                            collection_id=(-1
                                           if entry.collection is None
                                           or entry.collection.id is None
                                           else entry.collection.id),
                            recursive=entry.recursive)
            for entry in self.library.backend.watchlist.get_watchlist())
        self._update_scan_button()

    def _update_scan_button(self) -> None:
        """Offer Scan now only while there is a directory to scan.

        A scan of an empty watch list walks nothing and reports nothing,
        so the button pressed over an empty list looks broken; a
        disabled one says there is nothing to scan for.
        """
        self.set_response_sensitive(WatchListDialog.RESPONSE_SCANNOW,
                                    self._list.store.get_n_items() > 0)

    def _collections(self) -> list[int]:
        """The id of every collection a directory can be watched into,
        besides the default one.

        Not "Recent", which holds the books that have been read and is
        not filed in: the library adds what a scan finds there to no
        collection at all.
        """
        return [id for id in self.library.backend.get_all_collections()
                if id != constants.COLLECTION_RECENT]

    def _collection_names(self) -> list[str]:
        """ The name of every collection a directory can be watched into. """
        names = [backend_types.DefaultCollection.name]
        for id in self._collections():
            name = self.library.backend.get_collection_name(id)
            if name is not None:
                names.append(name)
        return names

    def _collection_id_for(self, name: str) -> int:
        """ The id of the collection called <name>, -1 for the default. """
        # First, because a reader's own collection can have the default
        # one's name, and the list offers the default first.
        if name == backend_types.DefaultCollection.name:
            return -1
        for id in self._collections():
            if self.library.backend.get_collection_name(id) == name:
                return id
        return -1

    def _collection_name_of(self, row: column_list.Row) -> str:
        """ The name of the collection <row> is watched into. """
        # A directory watched into "Recent", which the list once
        # offered, has its books added to no collection.
        if row.collection_id in (-1, constants.COLLECTION_RECENT):
            return backend_types.DefaultCollection.name
        name = self.library.backend.get_collection_name(row.collection_id)
        # A directory whose collection has gone is watched into the default
        # one, which is what the next refill of the list says as well.
        return name if name is not None else backend_types.DefaultCollection.name

    def _collection_chosen(self, row: column_list.Row, name: str) -> None:
        """ A new collection was set for a watched directory. """
        new_id = self._collection_id_for(name)
        if new_id == row.collection_id:
            return
        collection = self.library.backend.get_collection_by_id(new_id)
        if collection is None:
            # The collection was removed since the list was filled in.
            return
        entry = self.library.backend.watchlist.get_watchlist_entry(
            row.directory)
        if not self.library.write(lambda: entry.set_collection(collection)):
            self._fill_model()
            return
        row.collection_id = new_id

        self._changed = True

    def _recursive_changed_cb(self, row: column_list.Row,
                              status: bool) -> None:
        """ Recursive reading was enabled or disabled. """
        entry = self.library.backend.watchlist.get_watchlist_entry(
            row.directory)
        if not self.library.write(lambda: entry.set_recursive(status)):
            self._fill_model()
            return
        row.recursive = status

        self._changed = True

    def _add_cb(self, button: Gtk.Button, *args: object) -> None:
        """ Called when a new watch list entry should be added. """
        # Gtk.FileChooserDialog is deprecated as of GTK 4.10; a
        # Gtk.FileDialog answers in a callback with the folders that were
        # picked, or raises when the user dismissed it.  Several folders
        # selected together are all added: one at a time, a tree of
        # series took a round of the dialog each.
        chooser = Gtk.FileDialog(modal=True)
        chooser.select_multiple_folders(self, None, self._directories_chosen)

    def _directories_chosen(self, chooser: Gtk.FileDialog,
                            result: Gio.AsyncResult) -> None:
        """ Add the directories the file chooser came back with. """
        try:
            chosen = chooser.select_multiple_folders_finish(result)
        except GLib.Error:
            # The only thing it fails with is the user closing it.
            return
        directories = [] if chosen is None else [
            cast(Gio.File, folder).get_path() or "" for folder in chosen]
        directories = [path for path in directories if os.path.isdir(path)]

        def add() -> None:
            for directory in directories:
                self.library.backend.watchlist.add_directory(directory)

        if directories and self.library.write(add):
            self._fill_model()
            self._changed = True
            self.library.collection_area.follow_folders()

    def _remove_cb(self, button: Gtk.Button, *args: object) -> None:
        """ Called when a watch list entry should be removed. """
        row = self._list.get_selected_row()
        if row is None:
            return
        entry = self.library.backend.watchlist.get_watchlist_entry(
            row.directory)
        if not self.library.write(entry.remove):
            return
        self._list.remove_row(row)
        self._update_scan_button()
        self.library.collection_area.follow_folders()

    def _fill_excluded(self) -> None:
        """List the folders the scans pass over, from the database."""
        self._excluded.set_rows(
            column_list.Row(directory=path)
            for path in self.library.backend.watchlist.get_left_out())

    def _exclude_cb(self, button: Gtk.Button, *args: object) -> None:
        """Ask for folders for the scans to pass over, starting in the
        selected watched folder, or else the first: what is excluded
        lies inside one."""
        chooser = Gtk.FileDialog(modal=True)
        row = self._list.get_selected_row() or self._list.get_row(0)
        if row is not None and os.path.isdir(row.directory):
            chooser.set_initial_folder(Gio.File.new_for_path(row.directory))
        chooser.select_multiple_folders(self, None, self._exclusions_chosen)

    def _exclusions_chosen(self, chooser: Gtk.FileDialog,
                           result: Gio.AsyncResult) -> None:
        """Exclude the folders the file chooser came back with."""
        try:
            chosen = chooser.select_multiple_folders_finish(result)
        except GLib.Error:
            return
        folders = [] if chosen is None else [
            cast(Gio.File, folder).get_path() or "" for folder in chosen]
        folders = [path for path in folders if os.path.isdir(path)]

        def leave_out() -> None:
            for folder in folders:
                self.library.backend.watchlist.leave_out(folder)

        if folders and self.library.write(leave_out):
            self._fill_excluded()
            # The folders watched for books arriving change too.
            self._changed = True

    def _include_cb(self, button: Gtk.Button, *args: object) -> None:
        """Have the scans look in the selected excluded folder again."""
        row = self._excluded.get_selected_row()
        if row is None:
            return
        if not self.library.write(
                lambda: self.library.backend.watchlist.put_back(
                    row.directory)):
            return
        self._excluded.remove_row(row)
        # Its books are found by the scan the dialog's closing starts.
        self._changed = True

    def _excluded_key_pressed(self, controller: Gtk.EventControllerKey,
                              keyval: int, keycode: int,
                              state: Gdk.ModifierType) -> bool:
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            self._include_cb(self._include_button)
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def _excluded_selected(self, selection: Gtk.SelectionModel,
                           *args: object) -> None:
        """Offer Include while an excluded folder is selected."""
        self._include_button.set_sensitive(
            bool(self._excluded.get_selected_positions()))

    def _key_pressed(self, controller: Gtk.EventControllerKey,
                     keyval: int, keycode: int,
                     state: Gdk.ModifierType) -> bool:
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            self._remove_cb(self._remove_button)
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def _item_selected_cb(self, selection: Gtk.SelectionModel,
                          *args: object) -> None:
        """ Called when an item is selected. Enables or disables the "Remove"
        button. """
        self._remove_button.set_sensitive(
            bool(self._list.get_selected_positions()))

    def _auto_scan_toggled_cb(self, checkbox: Gtk.CheckButton,
                              *args: object) -> None:
        """ Toggles automatic library book scanning. """
        prefs['scan for new books on library startup'] = checkbox.get_active()
        # The folders are watched while the library is open under the
        # same setting.
        self.library.watch_folders()

    def _response_cb(self, dialog: Dialog, response: int,
                     *args: object) -> None:
        """Scan now scans and stays open; anything else closes.

        Scan now leaves the list on screen for a reader who pressed it
        to see what the directory they had just added holds.  The scan
        it starts covers every edit made so far, so the dialog does not
        owe one when it closes.

        Closing counts whichever way it was done: the edits are written
        to the database as they are made, so escape and the window's own
        close button leave exactly as much to scan for as Close does.
        """
        if response == WatchListDialog.RESPONSE_SCANNOW:
            if self._changed:
                self.library.watch_folders()
            self._changed = False
            self.library.scan_for_new_files()
            return
        self.destroy()
        if self._changed:
            self.library.watch_folders()
            self.library.scan_for_new_files()


# vim: expandtab:sw=4:ts=4
