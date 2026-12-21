"""edit_image_area.py - The archive editor's page list."""

import os
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

from mcomix import edit_menus
from mcomix import log
from mcomix import widgets
from mcomix.preferences import prefs
from mcomix import image_tools
from mcomix import preview
from mcomix import i18n
from mcomix import thumbnail_list
from mcomix import thumbnail_tools
from mcomix.i18n import _

from collections.abc import Iterable
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from mcomix import edit_panel as edit_panel_module
    from mcomix import main


#: The name a picture pasted into the editor is given; the page is
#: named after the book when the archive is written.
_PASTED_NAME = 'pasted.png'

#: The keys with which a click is a pick, a swap or a range of pages, not
#: a double click on one page.
_CLICK_KEYS = (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
               | Gdk.ModifierType.ALT_MASK)

#: What a thumbnail was made from: the file's time of change and size,
#: the size the thumbnail was made at, and whether pages were turned by
#: their Exif orientation.
_Stamp = tuple[int, int, int, bool]


def _stamp(path: str, size: int) -> "_Stamp | None":
    """The stamp of a thumbnail of <path> made at <size> now, or None
    where there is no file to make one from."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size, size,
            bool(prefs['auto rotate from exif']))


class _ImageArea(Gtk.ScrolledWindow, widgets.Releasable):

    """The area used for displaying and handling image files."""

    def __init__(self, panel: "edit_panel_module.EditPanel",
                 window: "main.MainWindow") -> None:
        super().__init__()

        self._window = window
        self._panel = panel

        # An entry's uid is the full path to its image, which is what
        # the thumbnailer takes; its label and tooltip are the name its
        # page has in the book (_name_entries).
        self._grid = thumbnail_list.ThumbnailGridView()
        self._grid.generate_thumbnail = self._generate_thumbnail
        # The name under each thumbnail, cut to the thumbnail's width.
        self._grid.set_labels_visible(True, fit=True)
        self._grid.set_labels_numbered(True)
        self._grid.set_reorderable(True)
        self._grid.reordered = self._reordered
        # Pages dragged to another MComix's editor, or a file manager,
        # are copied there, or moved with SHIFT held; pages and pictures
        # dropped from them are added.
        self._grid.files_to_drag = self._files_to_drag
        self._grid.files_drag_ended = self._files_drag_ended
        #: The entries the drag under way carries, and the copies of
        #: their files it offers.
        self._dragged: list[thumbnail_list.ThumbnailItem] = []
        self._drag_copies: list[str] = []
        #: The entry made for each page's file, by path: what a page
        #: brings back when an undo puts it in the book again, and what
        #: the editor opened again shows at once instead of reading every
        #: page again.  Kept until the book closes (forget_book()).
        self._made: dict[str, thumbnail_list.ThumbnailItem] = {}
        #: What each page's thumbnail was made from, by path: written by
        #: the worker threads, and read as the editor opens again, since
        #: a turn written into a folder's picture changes the file under
        #: the same path.
        self._stamps: dict[str, _Stamp] = {}
        self._grid.accept_dropped_files(self._files_dropped)
        clicks = Gtk.GestureClick()
        clicks.set_button(3)
        clicks.connect('pressed', self._button_press)
        self._grid.add_controller(clicks)
        # A double click with the left button shows its page in the window:
        # see _double_click().  The grid takes the second press of a double
        # click for its own activation of the page, so no gesture on the grid
        # gets that press's release.  The presses are counted by a gesture in
        # the capture phase that claims nothing, and the releases come from
        # the raw events, which nothing cancels.
        self._pressed_at: tuple[float, float] = (0.0, 0.0)
        self._double: tuple[float, float] | None = None
        self._counts = Gtk.GestureClick()
        self._counts.set_button(1)
        self._counts.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._counts.connect('pressed', self._pressed_on_page)
        self._grid.add_controller(self._counts)
        self._raw = Gtk.EventControllerLegacy()
        self._raw.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._raw.connect('event', self._raw_event)
        self._grid.add_controller(self._raw)

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_press)
        self._grid.add_controller(keys)
        # In the capture phase, so the moves go before the grid's own keys,
        # which move the focus among the pages with the same keys.
        moves = Gtk.EventControllerKey()
        moves.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        moves.connect('key-pressed', self._move_key)
        self._grid.add_controller(moves)
        # Enter, also in the capture phase: the grid would otherwise
        # activate the focused page, which a double click does as well.
        enter = Gtk.EventControllerKey()
        enter.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        enter.connect('key-pressed', self._enter_key)
        self._grid.add_controller(enter)
        self.set_child(self._grid)

        self._thumbnail_size = self._made_size = 0
        self._fit_screen()

        self._popup_menu = self._create_popup_menu()

    def _fit_screen(self) -> None:
        """Make the thumbnails as large as this screen wants them, as
        every other preview in MComix, with the screen's pixels, and draw
        them at the window's size.  Again at each opening: the window may
        have moved to another screen since the last."""
        size = preview.scaled(128, self)
        scale = self._window.device_scale()
        made = round(size * scale)
        if (size, made) == (self._thumbnail_size, self._made_size):
            return
        self._thumbnail_size, self._made_size = size, made
        self._grid.set_thumbnail_size(size)
        self._grid.device_scale = scale
        self._thumbnailer = thumbnail_tools.Thumbnailer(
            store_on_disk=False, size=(made, made))

    def release(self) -> None:
        """Take the image area actions out, once the window is closed.

        GTK holds an inserted action group, and each action holds a
        handler that is a method of this area: a cycle through C that
        Python's collector cannot see, which kept the area - and the
        thumbnails it shows - alive after the window had gone.
        """
        self.insert_action_group('imagearea', None)
        widgets.empty_action_group(self._actions)
        # And the grid: it holds a method of this area in turn, which
        # makes another such cycle for as long as the area is its parent.
        self.set_child(None)

    def _create_popup_menu(self) -> Gtk.PopoverMenu:
        """Build the right-click menu for the page list.

        Selecting every page, undoing and redoing were the keyboard's
        alone - Ctrl+A is Gtk.GridView's own binding and Ctrl+Z and
        Ctrl+Y the window's - and this menu is the only place the editor
        has to name them, so nothing said they were there.  Import and
        the history are the editor's own actions (EditPanel).
        """
        actions = Gio.SimpleActionGroup()
        for name, activated in (('rename', self._rename_page),
                                ('save', self._save_page),
                                ('copy', self._copy_pages),
                                ('paste', self._paste),
                                ('remove', self._remove_pages),
                                ('select-all', self._select_all)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', activated)
            actions.add_action(action)
        self._actions = actions
        self.insert_action_group('imagearea', actions)

        return widgets.context_menu(self._menu_model())

    def _menu_model(self) -> Gio.Menu:
        """The page list's menu, with the keys its entries have now:
        built again each time it opens, after a key may have been given
        another command in the preferences."""
        window = self._window
        pages = Gio.Menu()
        for label, action, key_of, key in (
                (_('Re_name page…'), 'imagearea.rename', 'rename_page', None),
                (_('Save page _as…'), 'imagearea.save', 'extract_page', None),
                (_('_Copy pages'), 'imagearea.copy', 'copy_page', None),
                (_('_Paste'), 'imagearea.paste', None, edit_menus.PASTE_KEY),
                # What the Import button does, as a dialog's entry: its
                # mnemonic would have to be free beside Paste's in every
                # language, and none is.
                (_('Import…'), 'editor.import', None, None),
                # Named for what it takes out, as Copy pages is: a folder
                # book is no archive, and the item had no access key.
                (_('Re_move pages'), 'imagearea.remove', 'delete', None),
                (_('_Select all'), 'imagearea.select-all', None,
                 edit_menus.SELECT_ALL_KEY)):
            pages.append_item(edit_menus.item(window, label, action, key_of,
                                              key))
        model = Gio.Menu()
        model.append_section(None, pages)
        model.append_section(None, edit_menus.history(window))
        return model

    def _save_page(self, *args: object) -> None:
        """Ask where to save a copy of the page that is selected, as
        Save page as does in the main window: one page, as for a rename,
        the one the menu was opened over.  A page imported from disk is
        saved from where it lies."""
        items = self._grid.get_selected_items()
        if len(items) != 1:
            return
        path = items[0].uid
        assert isinstance(path, str)
        self._window.file_actions.save_page_as(path, self._window)

    def _rename_page(self, *args: object) -> None:
        """Ask what to call the page that is selected.

        One page: a name belongs to one file, and a menu opened over a
        page selects it, so the one under the pointer is the one meant.
        The window's own rename is what does it, since the name it
        gives is the name this editor writes the page under as well.
        The grid's positions are the book's pages, counted from 0.
        """
        positions = self._grid.get_selected_positions()
        if len(positions) == 1:
            self._window.file_actions.rename_page_dialog(positions[0] + 1,
                                                         self._window)

    def _select_all(self, *args: object) -> None:
        self._grid.select_all()

    def fetch_images(self) -> None:
        """Show the book's pages in the order the window holds them.

        The grid is a view of the book: when the book has changed, what
        it shows is what it holds now.  An entry already made for a page
        is kept, with the thumbnail it has, so a page that has only moved,
        or comes back by an undo, is not made again.  The pages picked
        out here stay picked out, by their files; pages added, by an
        import, a paste, a drop or an undo, are picked out instead and
        scrolled to; and where those picked out are gone, the page now in
        the place of the first of them is picked out, for the next Delete.
        """
        pages = self._window.imagehandler.get_image_files()
        names = self._window.file_actions.page_names()
        shown = list(self._grid.each_item())
        if [item.uid for item in shown] == pages:
            self._name_entries(shown, names)
            return
        # Every entry made is remembered, so a page taken out and put back
        # by an undo gets the entry it had; forget_book() lets them go.
        spare: dict[str, list[thumbnail_list.ThumbnailItem]] = {}
        for item in shown:
            spare.setdefault(item.uid, []).append(item)
        picked = self.selected_paths()
        items: list[thumbnail_list.ThumbnailItem] = []
        used: set[int] = set()
        for path in pages:
            kept = spare.get(path)
            if kept:
                item = kept.pop(0)
            elif path in self._made and id(self._made[path]) not in used:
                item = self._made[path]
            else:
                item = thumbnail_list.ThumbnailItem(path)
                self._made.setdefault(path, item)
            used.add(id(item))
            items.append(item)
        # Named before the grid has them: a cell takes the name as it is
        # bound, so only the entries it already shows are drawn again.
        self._name_entries(items, names, {id(item) for item in shown})
        self._grid.set_items(items)
        self.select_paths(picked)
        # A grid that showed nothing is being filled, not changed.
        if not shown:
            return
        before = {item.uid for item in shown}
        added = [position for position, item in enumerate(items)
                 if item.uid not in before]
        if added:
            self._grid.select_positions(added)
            self._grid.scroll_to(added[0], Gtk.ListScrollFlags.NONE, None)
        elif picked and items and not self._grid.get_selected_positions():
            gone = set(picked)
            first = min(position for position, item in enumerate(shown)
                        if item.uid in gone)
            self._grid.select_positions([min(first, len(items) - 1)])

    def _name_entries(self, items: list[thumbnail_list.ThumbnailItem],
                      names: dict[str, str],
                      shown: "set[int] | None" = None) -> None:
        """Give each entry the name its page has in the book now, from
        <names>, the names given by path, or else its file's: a page
        renamed, or renamed back by an undo, shows it.  The whole name is
        in the tooltip, since the label is cut short.  Only the entries
        whose ids are in <shown> (all, where it is None) are on the grid
        to be drawn again."""
        for item in items:
            name = i18n.to_unicode(
                names.get(item.uid, os.path.basename(item.uid)))
            if item.label != name or item.tooltip != name:
                item.label = name
                item.tooltip = name
                if shown is None or id(item) in shown:
                    self._grid.refresh_item(item)

    def _reordered(self) -> None:
        """The grid was reordered: the book takes the order it has now."""
        self._window.file_actions.apply_listing(
            [item.uid for item in self._grid.each_item()])

    def _generate_thumbnail(self, uid: str) -> "GdkPixbuf.Pixbuf | None":
        assert isinstance(uid, str)
        path = uid
        try:
            if not self._window.filehandler.file_is_available(path):
                return None
        except KeyError:
            # Not a page from the current archive, ignore.
            pass
        # Before the file is read: one changed meanwhile is made again.
        stamp = _stamp(path, self._made_size)
        pixbuf = self._thumbnailer.thumbnail(path)
        if pixbuf is not None:
            pixbuf = image_tools.turned_as_shown(pixbuf, path)
            if stamp is not None:
                self._stamps[path] = stamp
        if pixbuf is None:
            pixbuf = image_tools.missing_image_icon(self._made_size,
                                                    self._made_size)
        return pixbuf

    def _files_to_drag(self, position: int) -> list[str]:
        """The files a drag from the page at <position> offers another
        program: every page selected, where it is one of them, or that
        page alone.  A page not unpacked yet is left out: there is no
        file to copy until there is.

        Each is a link to the page's file, or a copy of it, that the
        book keeps until it closes: a file manager that moves the file
        it is given takes that, and leaves the page's own file to the
        book, which the editor may still have to write or put back.
        """
        if self._grid.selection.is_selected(position):
            items = self._grid.get_selected_items()
        else:
            item = self._grid.get_item(position)
            items = [item] if item is not None else []
        self._dragged, self._drag_copies = self._copies_of(items)
        return self._drag_copies

    def _copies_of(self, items: list[thumbnail_list.ThumbnailItem]
                   ) -> tuple[list[thumbnail_list.ThumbnailItem], list[str]]:
        """The entries of <items> whose files are there, and a link to
        each file or a copy of it (FileHandler.keep_copy())."""
        paths: list[str] = []
        dragged = []
        for item in items:
            path = item.uid
            assert isinstance(path, str)
            try:
                ready = self._window.filehandler.file_is_available(path)
            except KeyError:
                # Imported: a file of its own, there or not.
                ready = os.path.isfile(path)
            if not ready:
                continue
            try:
                paths.append(self._window.filehandler.keep_copy(
                    path, link=True))
            except OSError as error:
                log.warning(_('! Could not read %s'), path)
                log.debug('%s', error)
                continue
            dragged.append(item)
        return dragged, paths

    def _copy_pages(self, *args: object) -> None:
        """Put the pages selected on the clipboard, as files for another
        MComix's editor or a file manager to paste: links to them, or
        copies, as a drag offers."""
        _items, paths = self._copies_of(self._grid.get_selected_items())
        if not paths:
            return
        widgets.display().get_clipboard().set_content(
            Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(
                [Gio.File.new_for_path(path) for path in paths])))

    def insertion_point(self) -> int:
        """Where pages pasted or imported go: after the last page
        selected, or at the end where none is."""
        selected = self._grid.get_selected_positions()
        return max(selected) + 1 if selected \
            else self._grid.model.get_n_items()

    def _paste(self, *args: object) -> None:
        """Add the files on the clipboard, or the picture, after the
        last page selected, or at the end where none is."""
        position = self.insertion_point()
        clipboard = widgets.display().get_clipboard()
        formats = clipboard.get_formats()
        if formats.contain_gtype(Gdk.FileList):
            clipboard.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT,
                                       None, self._files_pasted, position)
        elif formats.contain_gtype(Gdk.Texture):
            clipboard.read_texture_async(None, self._picture_pasted, position)

    def _files_pasted(self, clipboard: Gdk.Clipboard,
                      result: Gio.AsyncResult, position: int) -> None:
        try:
            files = clipboard.read_value_finish(result)
        except GLib.Error as error:
            log.debug('Nothing pasted: %s', error.message)
            return
        if not self._window.editor_shown() \
                or not isinstance(files, Gdk.FileList):
            return
        paths = widgets.local_paths(files)
        if paths:
            self._panel.import_dropped(paths, position)

    def _picture_pasted(self, clipboard: Gdk.Clipboard,
                        result: Gio.AsyncResult, position: int) -> None:
        """A picture copied as one, such as a page MComix's own Copy page
        put there, goes in as a PNG of its own."""
        try:
            texture = clipboard.read_texture_finish(result)
        except GLib.Error as error:
            log.debug('Nothing pasted: %s', error.message)
            return
        if not self._window.editor_shown() or texture is None:
            return
        try:
            path = self._window.filehandler.kept_path(_PASTED_NAME)
        except OSError as error:
            log.warning('%s', error)
            return
        if texture.save_to_png(path):
            self._panel.import_files([path], position)

    def _files_drag_ended(self, moved: bool, reordered: bool) -> None:
        """Take the pages out that another program moved away, with an
        undo; and after a reordering, drop the copies of their files
        that nothing was given.  Any other drag leaves its copies to the
        book, for a program that copies a file after its drop."""
        dragged, copies = self._dragged, self._drag_copies
        self._dragged, self._drag_copies = [], []
        if reordered:
            self._window.filehandler.forget_copies(copies)
        if not moved or not dragged:
            return
        positions = [position for position, item
                     in enumerate(self._grid.each_item())
                     if any(item is gone for gone in dragged)]
        if positions:
            self._window.file_actions.remove_pages(p + 1 for p in positions)

    def _files_dropped(self, paths: list[str], position: int) -> bool:
        return self._panel.import_dropped(paths, position)

    def get_file_listing(self) -> list[str]:
        """The full paths of the pages the grid shows, in order."""
        return [item.uid for item in self._grid.each_item()]

    def selected_paths(self) -> list[str]:
        """The file of every page picked out here, in the order shown."""
        return [item.uid for item in self._grid.get_selected_items()]

    def show_from(self, page: int) -> None:
        """Scroll to the first page picked out, or else to the page at
        position <page>, and put the keyboard focus on it, for the arrow
        keys to go on from there.  A page not picked out stays so: a
        Delete is not to take the page the reader was on."""
        selected = self._grid.get_selected_positions()
        self._grid.scroll_and_focus(selected[0] if selected else page)

    def select_paths(self, paths: "Iterable[str]") -> None:
        """Pick out the pages whose files are <paths>, and no others."""
        wanted = set(paths)
        self._grid.select_positions(
            position for position, item in enumerate(self._grid.each_item())
            if item.uid in wanted)

    def _remove_pages(self, *args: object) -> None:
        """Remove the currently selected pages from the book."""
        positions = self._grid.get_selected_positions()
        if positions:
            self._window.file_actions.remove_pages(p + 1 for p in positions)

    def _button_press(self, gesture: Gtk.GestureClick, n_press: int,
                      x: float, y: float) -> None:
        """Handle mouse button presses on the thumbnail area."""
        position = self._grid.position_at(x, y)
        if position < 0:
            return

        if position not in self._grid.get_selected_positions():
            # With the focus, which a right click leaves where it was:
            # the arrow keys after the menu went on from the page
            # clicked before.
            self._grid.select_and_focus(position)

        self._popup(x, y)

    def _pressed_on_page(self, gesture: Gtk.GestureClick, n_press: int,
                         x: float, y: float) -> None:
        """Count a press of the left button for _double_click().  The gesture
        is denied the press at once, so that it claims nothing: a claim would
        cancel the grid's handling of the press and of its release.

        The point is the grid's own, as position_at() takes it.
        """
        gesture.set_state(Gtk.EventSequenceState.DENIED)
        if n_press == 2 and not (gesture.get_current_event_state()
                                 & _CLICK_KEYS):
            self._double = (x, y)
        else:
            self._double = None

    def _raw_event(self, controller: Gtk.EventControllerLegacy,
                   _event: object) -> bool:
        """Read where the left button went down and came up, from the raw
        events.  The controller claims nothing, so the grid still gets them
        all.  The positions are the window's, and only how far the pointer
        moved between the two is measured, so their origin does not matter.
        """
        event = controller.get_current_event()
        if event is None:
            return False
        kind = event.get_event_type()
        if kind not in (Gdk.EventType.BUTTON_PRESS,
                        Gdk.EventType.BUTTON_RELEASE):
            return False
        if Gdk.ButtonEvent.get_button(cast(Gdk.ButtonEvent, event)) != 1:
            return False
        ok, x, y = event.get_position()
        if not ok:
            return False
        if kind == Gdk.EventType.BUTTON_PRESS:
            self._pressed_at = (x, y)
        else:
            self._double_click(x, y)
        return False

    def _double_click(self, x: float, y: float) -> None:
        """A double click with the left button on a page shows that page in
        the window, and the editor leaves, as Close does, without a question.

        It is acted on at the second release, and not when the pointer has
        moved from where it went down beyond the drag threshold: that is a
        drag, which leaves the editor as it was.  With CTRL, SHIFT or ALT
        held the click keeps its meaning among the pages instead.
        """
        double, self._double = self._double, None
        if double is None:
            return
        start_x, start_y = self._pressed_at
        if self._grid.drag_check_threshold(int(start_x), int(start_y),
                                           int(x), int(y)):
            return
        self._show_page_leaving(self._grid.position_at(*double))

    def _enter_key(self, controller: Gtk.EventControllerKey, keyval: int,
                   keycode: int, state: Gdk.ModifierType) -> bool:
        """Enter on the page with the keyboard focus shows it in the window,
        as a double click on it does.  CTRL, SHIFT and ALT keep their
        meaning among the pages, so with one of them held Enter is left
        alone."""
        if keyval not in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) or state & (
                Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
                | Gdk.ModifierType.ALT_MASK):
            return Gdk.EVENT_PROPAGATE
        position = self._grid.focused_position()
        if position < 0:
            return Gdk.EVENT_PROPAGATE
        self._show_page_leaving(position)
        return Gdk.EVENT_STOP

    def _show_page_leaving(self, position: int) -> None:
        """Show the page at <position> in the window, and leave the editor
        as Close does, without a question: nothing is written, and the
        changes stay with the book.  A position of -1 is no page."""
        if position < 0:
            return
        self._panel.close()
        # The grid's positions are the book's pages, counted from 0, as
        # remove_pages() counts them.
        self._window.set_page(position + 1)

    def _popup(self, x: float = 0, y: float = 0) -> None:
        """Open the menu at (<x>, <y>) in the grid, offering what can be
        done with the pages selected.

        Rename and Save page as take one page, Copy and Remove at least
        one.  Each did nothing where that was not so.
        """
        items = self._grid.get_selected_items()
        one = len(items) == 1
        for name, enabled in (
                ('rename', one),
                ('save', one),
                ('copy', bool(items)),
                ('remove', bool(items))):
            widgets.simple_action(self._actions, name).set_enabled(enabled)
        self._popup_menu.set_menu_model(self._menu_model())
        widgets.popup_at(self._popup_menu, self._grid, x, y)

    def _key_press(self, controller: Gtk.EventControllerKey, keyval: int,
                   keycode: int, state: Gdk.ModifierType) -> bool:
        """Handle key presses on the thumbnail area.

        The menu names what the keyboard can do with the pages, and was
        reachable with the pointer alone; from the keyboard it opens at
        the corner of the view, which has no position of its own to open
        at.  CTRL+V pastes pages, as the menu's Paste does: the window
        has no Paste whose key it could follow.  Renaming, removing,
        copying and saving pages are the window's keys (answer_key()).
        """
        if state & Gdk.ModifierType.CONTROL_MASK and not state & (
                Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.ALT_MASK) \
                and Gdk.keyval_to_lower(keyval) == Gdk.KEY_v:
            self._paste()
            return Gdk.EVENT_STOP
        if widgets.menu_key(keyval, state):
            self._popup()
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def answer_key(self, action: str | None) -> bool:
        """Do to the pages selected what the window's key action <action>
        does to the page on screen, if it is one this list has: Rename
        page, Delete, Copy page and Save page as, by whatever keys the
        preferences give them; whether it was."""
        command = {'rename_page': self._rename_page,
                   'delete': self._remove_pages,
                   'copy_page': self._copy_pages,
                   'extract_page': self._save_page}.get(action or '')
        if command is None:
            return False
        command()
        return True

    def _move_key(self, controller: Gtk.EventControllerKey | None,
                  keyval: int, keycode: int,
                  state: Gdk.ModifierType) -> bool:
        """Move the selected pages with Alt, as covers move in the
        library: Left and Right one place along the book, Up and Down one
        row of the grid, Home to the first place and End to the last.  The
        same moves as a drag, and the book takes them.  Ctrl with the
        arrows is the grid's own: it moves the focus and leaves the
        selection, for Ctrl+Space to add the focused page to it."""
        if not state & Gdk.ModifierType.ALT_MASK or state & (
                Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK):
            return Gdk.EVENT_PROPAGATE
        # The keypad's keys move pages as the others do.
        key = {Gdk.KEY_KP_Left: Gdk.KEY_Left, Gdk.KEY_KP_Right: Gdk.KEY_Right,
               Gdk.KEY_KP_Up: Gdk.KEY_Up, Gdk.KEY_KP_Down: Gdk.KEY_Down,
               Gdk.KEY_KP_Home: Gdk.KEY_Home,
               Gdk.KEY_KP_End: Gdk.KEY_End}.get(keyval, keyval)
        if key in (Gdk.KEY_Home, Gdk.KEY_End):
            pages = self._grid.store.get_n_items()
            self._move_by(-pages if key == Gdk.KEY_Home else pages)
        elif key in (Gdk.KEY_Left, Gdk.KEY_Right):
            # Towards the start of the row is earlier, whichever side a
            # row starts on.
            earlier = Gdk.KEY_Right \
                if self._grid.get_direction() == Gtk.TextDirection.RTL \
                else Gdk.KEY_Left
            self._move_by(-1 if key == earlier else 1)
        elif key in (Gdk.KEY_Up, Gdk.KEY_Down):
            row = self._row_length()
            self._move_by(-row if key == Gdk.KEY_Up else row)
        else:
            return Gdk.EVENT_PROPAGATE
        return Gdk.EVENT_STOP

    def _row_length(self) -> int:
        """How many pages a row of the grid holds at the grid's width: as
        many cells as its width has room for, at least one, at most the
        grid's own maximum and the pages there are."""
        first = self._grid.get_first_child()
        if first is None:
            return 1
        cell = first.get_width()
        if cell <= 0:
            return 1
        columns = max(1, self._grid.get_width() // cell)
        return max(1, min(columns, self._grid.get_max_columns(),
                          self._grid.store.get_n_items()))

    def _move_by(self, step: int) -> None:
        """Move the selected pages <step> places along the book, back when
        it is negative.  They stop at the first place or the last, and
        do not move at all when they are there already."""
        selected = self._grid.get_selected_positions()
        last = self._grid.store.get_n_items() - 1
        if not selected:
            return
        if step < 0:
            if selected[0] > 0:
                self._grid.move_items(selected, max(0, selected[0] + step),
                                      False, selected[0])
        elif selected[-1] < last:
            self._grid.move_items(selected, min(last, selected[-1] + step),
                                  True, selected[0])

    # The pages are reordered by dragging. Gtk.IconView did that for
    # itself; a Gtk.GridView does not, so every cell carries a drag
    # source and a drop target of its own. See ThumbnailGridView.

    def take_keyboard(self) -> None:
        """Give the focus to the grid of pages."""
        self._grid.grab_focus()

    def opened(self) -> None:
        """The editor is shown: follow the pages let out of the archive,
        and drop the entries whose thumbnails no longer hold, for
        fetch_images() to make again: a page whose file has changed
        since, or every page where the screen wants another size."""
        self._fit_screen()
        size = self._made_size
        self._made = {path: item for path, item in self._made.items()
                      if self._stamps.get(path) == _stamp(path, size)}
        self._stamps = {path: stamp for path, stamp in self._stamps.items()
                        if path in self._made}
        self.get_vadjustment().set_value(0)
        self._window.imagehandler.page_available += self._on_page_available

    def closed(self) -> None:
        """The editor is hidden: stop making thumbnails and stop listening
        for pages, and empty the grid, which fetch_images() fills again
        from the entries kept.

        A page extracted after the editor has closed would otherwise
        reach _on_page_available(), whose refresh clears the flag
        stop_update() sets and puts the worker thread back to work for
        a grid nobody sees; a refresh still to come is dropped by the
        grid's stop_update() itself.
        """
        self._window.imagehandler.page_available -= self._on_page_available
        self._popup_menu.popdown()
        self._double = None
        self._grid.clear()

    def forget_book(self) -> None:
        """The book has closed: its pages' entries, and their thumbnails,
        mean nothing to the next one."""
        self._grid.clear()
        self._made.clear()
        self._stamps.clear()

    def _on_page_available(self, page: int) -> None:
        """ Called whenever a new page is ready for display. """
        self._grid.refresh_soon()

# vim: expandtab:sw=4:ts=4
