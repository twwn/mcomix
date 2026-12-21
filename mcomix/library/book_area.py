"""book_area.py - The grid of book covers in the library view.

A Gtk.GridView of thumbnails, one per book in the collection that is
selected, filled by display_covers() and sorted by whichever of the
book's columns the sort preferences name.  The covers themselves are
drawn by a thumbnailing thread and arrive one at a time; the grid also
carries the popup menu that acts on a selection, and the drag source
that hands books to the collection tree.
"""

import functools
import os
import sqlite3
import sys
import threading
import weakref
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk
import PIL.Image as Image
import PIL.ImageDraw as ImageDraw

from mcomix.library import LibraryPart
from mcomix.preferences import prefs
from mcomix import thumbnail_list
from mcomix import archive_tools
from mcomix import file_chooser_library_dialog
from mcomix import image_tools
from mcomix import constants
from mcomix import preview
from mcomix import process
from mcomix import icons
from mcomix import theme
from mcomix import widgets
from mcomix import bookmark_backend
from mcomix import i18n
from mcomix import log
from mcomix import message_dialog
from mcomix import move_menu
from mcomix import openwith
from mcomix import openwith_menu
from mcomix import tools
from mcomix import file_actions
from mcomix import archive_packer
from mcomix import shrink_dialog
from mcomix import sorting
from mcomix import thumbnail_tools
from mcomix import webp_books
from mcomix import webp_dialog
from mcomix.library import backend as library_backend
from mcomix.library import backend_types
from mcomix.library import book_properties
from mcomix.library import book_check_dialog
from mcomix.library import cover_size_dialog
from mcomix.library import duplicates_dialog
from mcomix.library import watchlist
from mcomix.library.pixbuf_cache import get_pixbuf_cache
from mcomix.i18n import _, pgettext
from mcomix.dialog import Response

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from mcomix.library import view


def _faded(pixbuf: GdkPixbuf.Pixbuf) -> GdkPixbuf.Pixbuf:
    """<pixbuf> in grey, at two fifths of its strength over whatever is
    behind it: the cover of a book whose file is not there."""
    grey = pixbuf.copy()
    assert grey is not None, 'the cover could not be copied'
    pixbuf.saturate_and_pixelate(grey, 0.0, False)
    width, height = grey.get_width(), grey.get_height()
    faded = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8,
                                 width, height)
    assert faded is not None, 'no room for the faded cover'
    faded.fill(0x00000000)
    grey.composite(faded, 0, 0, width, height, 0, 0, 1.0, 1.0,
                   GdkPixbuf.InterpType.NEAREST, 102)
    return faded


@functools.cache
def _paint_ground(display: Gdk.Display, css_class: str) -> None:
    """Give <display> the rule that paints <css_class>, the covers, in
    the colours of a view in the colour scheme in force, once.

    The provider stays with the display for as long as the display
    lasts, and every main window's library made after the first finds
    it there; one per library would pile up, closed windows' and all.

    The covers' frame and the mark of a selected one are drawn by the
    covers themselves (thumbnail_list._CoverPicture), in the colour of
    the view's writing, which shows on its ground.  The theme's own
    mark, the cell's ground in a tint of the accent colour, is taken
    away: it fills the room round a cover narrower or lower than its
    cell, and on black was rgb(13, 33, 57), 1.3 to 1 against it.  So is
    the writing's colour plain GTK gives a selected cell, white, which
    would draw the mark white on the light scheme's white.  A
    theme without these colours, such as plain GTK4's, is given its own
    under their names (theme.define_fallback_colours()).

    The ground keeps 6 pixels round the covers, as the archive editor's
    frame does round its own: the first row's mark met the tool bar, and
    the first column's the collection list.
    """
    theme.define_fallback_colours(display)
    provider = Gtk.CssProvider()
    provider.load_from_string(
        '.%(name)s { background-color: @view_bg_color;'
        ' color: @view_fg_color; padding: 6px; }'
        '.%(name)s > child:selected { background-color: transparent;'
        ' color: inherit; }'
        % {'name': css_class})
    Gtk.StyleContext.add_provider_for_display(
        display, provider, theme.VIEW_COLOUR_PRIORITY)


def _frame_width(scale: float) -> int:
    """The width of the frame round a cover, in pixels of a screen with
    <scale> of them to each of the window's: the thumbnails' frame."""
    return round(prefs['thumbnail border width'] * scale)


def _cover_text(key: int, item: '_BookItem') -> str:
    """What the covers are put in order by, as text GTK compares: the
    value <key> names, one of the SORT_ constants - the name of the
    file, its size, the date the book was added, when its file was last
    changed, how many pages it has, when it was last read, the place it
    was given by hand - and then the whole path.  A book with no place
    by hand comes after those that have one.

    Covers the key cannot tell apart - books added in one go, each
    series' "Volume 1" - are put in order by their paths, rather than
    left in whatever order the view held them in.
    """
    if key == constants.SORT_NAME:
        # sorting.sort_text((name key, path key)), both texts kept.
        return item.name_text + item.path_text + '\x01'
    value: sorting.SortKey = 0
    if key == constants.SORT_SIZE:
        value = item.size
    elif key == constants.SORT_LAST_MODIFIED:
        value = item.added
    elif key == constants.SORT_FILE_MODIFIED:
        # In microseconds, and none before 1970: the text is made of
        # numbers that are never negative.
        value = max(0, int((item.modified or 0) * 1_000_000))
    elif key == constants.SORT_PAGES:
        value = item.pages
    elif key == constants.SORT_LAST_READ:
        value = item.read or ''
    elif key == constants.SORT_HAND:
        value = (int(item.position is None), item.position or 0)
    # sorting.sort_text((value, path key)), the path's text kept.
    return sorting.sort_text(value) + item.path_text + '\x01'


def _cover_sorter(key: int, descending: bool) -> Gtk.Sorter:
    """The sorter that puts the covers in order by <key> (see
    _cover_text()), <descending> or not.  It makes the text of each
    cover once and leaves comparing them to GTK: comparing the pairs in
    Python took 58409 calls for 10000 covers in the database's order.

    Books never read come last when sorted by when they were read, and
    books whose file is gone when sorted by when it changed, whichever
    way the order runs: they have no time to sort by.
    """
    # Over neither the area nor the window: GTK keeps the expression
    # where Python's collector cannot see it, and a closure over the
    # area would keep it alive once the library is closed.
    def text(item: _BookItem) -> str:
        unknown = (key == constants.SORT_LAST_READ and item.read is None
                   or key == constants.SORT_FILE_MODIFIED
                   and item.modified is None)
        made = _cover_text(key, item)
        return ('1' if unknown else '0') + (
            sorting.backwards_text(made) if descending else made)
    return Gtk.StringSorter(
        expression=Gtk.ClosureExpression.new(str, text, None),
        ignore_case=False, collation=Gtk.Collation.NONE)


class _BookItem(thumbnail_list.ThumbnailItem):

    """One cover in the view, and what the sorters compare."""

    __gtype_name__ = 'MComixLibraryBookItem'

    def __init__(self, book: 'backend_types._Book',
                 texts: dict[str, str] | None = None) -> None:
        super().__init__(book.id)
        self.path = book.path
        #: The texts the sorter compares made so far, by the name or
        #: path each is made of: the area's, shared by every entry it
        #: makes, or one of this entry's own.
        self._texts = {} if texts is None else texts
        #: When the book was last read, an ISO timestamp, or None if it
        #: never was.
        self.read: str | None = None
        self.renew(book)

    @property
    def path(self) -> str:
        """The book's file.  The cover's tooltip is its name: the covers
        carry no label, and the status bar names only the book selected."""
        return self._path

    @path.setter
    def path(self, path: str) -> None:
        self._path = path
        self.tooltip = os.path.basename(path)

    @property
    def name_text(self) -> str:
        """What the sort by name puts the cover in order by: the natural
        order of the file's name, lower-cased, as text GTK compares."""
        return self._text(os.path.basename(self.path).lower())

    @property
    def path_text(self) -> str:
        """What covers every other sort leaves tied are put in order by:
        the natural order of the whole path, as text GTK compares."""
        return self._text(self.path)

    def _text(self, text: str) -> str:
        """The text the natural-order key of <text> sorts as, from the
        ones made so far.

        Entries are made anew for every book a search had hidden, and
        tools.natural_key() keeps only the 8192 it made last: in a
        library of 10000 books, each display made all of them again.
        """
        made = self._texts.get(text)
        if made is None:
            made = self._texts[text] = sorting.sort_text(
                tools.natural_key(text))
        return made

    def renew(self, book: 'backend_types._Book') -> None:
        """Take what the library now says of <book>, this entry's book,
        for the entry to be shown again."""
        self.size = book.size
        self.pages = book.pages
        self.added = book.added
        #: The archive format the library read the book as, one of
        #: constants' archive types.
        self.format = book.format
        #: The place the book was given by hand in the collection on
        #: show, or None if it has none there.
        self.position: int | None = None
        #: When the file was last changed, read from the disk the first
        #: time a sort asks; False until then.
        self._modified: float | None | Literal[False] = False

    @property
    def modified(self) -> float | None:
        """When the book's file was last changed, as a timestamp, or
        None if the file cannot be read.  Read once, and only when the
        covers are sorted by it: the library does not keep it."""
        if self._modified is False:
            try:
                self._modified = os.stat(self.path).st_mtime
            except OSError:
                self._modified = None
        return self._modified


def _presence_changed(area: "weakref.ref[_BookArea]",
                      items: list[_BookItem], announce: bool) -> bool:
    """Hand <area> the <items> whose files came or went, if it is still
    there."""
    shown = area()
    if shown is not None:
        shown._presence_changed(items, announce)
    return GLib.SOURCE_REMOVE


class _BookArea(Gtk.ScrolledWindow, widgets.Releasable, LibraryPart):

    """The _BookArea is the central area in the library where the book
    covers are displayed.
    """

    #: The class the covers' ground is written against.
    _COVERS_CSS_CLASS = 'mcomix-library-covers'

    def __init__(self, library: 'view.LibraryView') -> None:
        super().__init__()

        self._library_ref = weakref.ref(library)
        #: Set by close(): an idle that asks for the covers afterwards
        #: finds nothing to draw them in.
        self._closed = False
        #: The idle that sorts the covers again once books have moved
        #: (_book_moved()), while one is due.
        self._sort_due: int | None = None
        self._cache = get_pixbuf_cache()
        #: The paths of the books whose covers a worker is reading, and
        #: what the others wait on for one to be done.
        self._being_read: set[str] = set()
        #: The books whose files a worker last found not there: their
        #: covers are drawn faded (_dressed()).  Only a worker looks,
        #: never the main thread, where a share that does not answer
        #: would stop the window.
        self._absent: set[str] = set()
        self._reading = threading.Condition()
        #: Whether display_covers() may show again the entries on show,
        #: with their covers, rather than new ones: not once the covers
        #: are to be drawn anew (load_covers()).
        self._entries_reusable = True
        #: The texts the sorter makes of the books' paths and names
        #: while the window is open, for the entries made for them again.
        self._texts: dict[str, str] = {}
        #: The book open in the main window, as book_identity() names
        #: it, whose cover is selected wherever covers are shown until
        #: the reader selects others: see select_open_book().
        self._open_book: str | None = None
        #: Set while the selection is changed here rather than by the
        #: reader, which leaves _open_book as it is.
        self._selecting = False
        #: Set while this area removes books from the library itself,
        #: which then drops them from its own covers: the notice of the
        #: removal, sent to the other views, must not draw these again
        #: before that.
        self._removing = False

        self._library.backend.book_added += self._new_book_in_library
        self._library.backend.book_added_to_collection += self._new_book_added
        bookmarks = bookmark_backend.BookmarksStore
        bookmarks.add_bookmark += self._bookmarks_changed
        bookmarks.remove_bookmark += self._bookmarks_changed
        bookmarks.clear_bookmarks += self._bookmarks_changed
        self._library.backend.book_cover_changed += self._cover_changed
        self._library.backend.book_moved += self._book_path_changed
        self._library.backend.books_removed += self._books_removed
        self._library.backend.book_files_changed += self._book_files_changed

        # A cover's uid is the book id, which is what _get_pixbuf()
        # takes; the rest of what the sorters compare rides along on the
        # item.
        self._covers = thumbnail_list.ThumbnailGridView()
        self._covers.covers_marked = True
        self._covers.generate_thumbnail = self._get_pixbuf
        self._covers.thumbnail_at_hand = self._cover_at_hand
        #: The finished-book tick at each scale it was asked for.
        self._finished_marks: dict[float, GdkPixbuf.Pixbuf | None] = {}
        self.set_thumbnail_size()
        self.connect('realize', self._realized)
        self.set_sort_order()
        self._covers.connect('activate', self._book_activated)
        self._covers.selection.connect('selection-changed',
                                       self._selection_changed)
        #: The covers by the paths of their books, for following a book
        #: that moves (_book_path_changed()) without walking every
        #: cover: 1,500 books moved among 8,000 on show took 7 s that
        #: way.  None until it is asked for, and again once covers come
        #: or go (_covers_changed()).
        self._by_path: dict[str, list[_BookItem]] | None = None
        #: The ids of the books on show, for telling whether a book just
        #: added is shown already without walking every cover: 4.8 ms a
        #: book at 8,000 covers, for each book a scan adds.  None until
        #: it is asked for, and again once covers go; covers that come
        #: are added to it (_covers_changed()).
        self._shown_ids: set[int] | None = None
        self._covers.store.connect('items-changed', self._covers_changed)
        clicks = Gtk.GestureClick()
        clicks.set_button(3)
        clicks.connect('pressed', self._button_press)
        self._covers.add_controller(clicks)

        middle_clicks = Gtk.GestureClick()
        middle_clicks.set_button(Gdk.BUTTON_MIDDLE)
        middle_clicks.connect('pressed', self._middle_click)
        self._covers.add_controller(middle_clicks)

        # Ahead of the covers' own clicks, which open a book on the
        # second press of a double click whatever keys are held.
        control_clicks = Gtk.GestureClick()
        control_clicks.set_button(Gdk.BUTTON_PRIMARY)
        control_clicks.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        control_clicks.connect('pressed', self._control_double_click)
        self._covers.add_controller(control_clicks)

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_press)
        self._covers.add_controller(keys)
        # Covers are shown on a view's ground, and draw their frame and
        # the mark of a selected one themselves.  A style provider
        # belongs to a display rather than to a widget, so the view
        # carries a class for the rule to single it out.
        self._covers.add_css_class(self._COVERS_CSS_CLASS)
        _paint_ground(self._covers.get_display(), self._COVERS_CSS_CLASS)
        self._let_books_be_dragged()
        self._take_drops()
        self.set_child(self._covers)

        self._popup_actions = Gio.SimpleActionGroup()
        self._move_to = move_menu.BooksMoveToMenu(
            self, self._selected_paths, self._move_selected_to,
            self._recent_paths)
        self._book_menu = self._create_popup_menu()

    def _let_books_be_dragged(self) -> None:
        """Let books be dragged out: to another main window, which opens
        them, to a collection, and beside another cover."""
        drag = Gtk.DragSource()
        # CTRL while dragging copies the books into a collection rather
        # than moving them there; GTK narrows the actions to COPY then.
        # Opening a book is a copy always.
        drag.set_actions(Gdk.DragAction.MOVE | Gdk.DragAction.COPY)
        drag.connect('prepare', self._drag_prepare)
        drag.connect('drag-begin', self._drag_begin)
        drag.connect('drag-end', self._drag_end)
        self._covers.add_controller(drag)
        #: The drag of these covers in the air, or None.
        self.drag: Gdk.Drag | None = None

    def _take_drops(self) -> None:
        """Let the books dragged out come back: dropped on another
        cover, they are placed beside it in the order kept by hand.
        Files from a file manager are books to add, to the library and
        the collection shown; over the pages they open instead."""
        place = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        place.connect('accept', self._accepts_books)
        place.connect('drop', self._books_dropped)
        self._covers.add_controller(place)
        files = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        files.connect('accept', self._accepts_files)
        files.connect('drop', self._files_dropped)
        self._covers.add_controller(files)

    @staticmethod
    def _accepts_files(target: Gtk.DropTarget, drop: Gdk.Drop) -> bool:
        """Whether <drop> is files from outside MComix: the books dragged
        out of these covers carry their files too, for a file manager,
        and come back by the drop that places them."""
        return (drop.get_drag() is None
                and drop.get_formats().contain_gtype(Gdk.FileList))

    def _files_dropped(self, target: Gtk.DropTarget | None,
                       value: Gdk.FileList, x: float, y: float) -> bool:
        """Add the files dropped from a file manager to the library, filed
        in the collection shown where it is one of the reader's own:
        add_books() files them in none for a built-in one."""
        paths = widgets.local_paths(value)
        if not paths:
            return False
        self._library.add_books(
            paths, self._library.collection_area.get_current_collection())
        return True

    def release(self) -> None:
        """Take the book popup actions out, once the window is closed.

        GTK holds an inserted action group, and each action holds a
        handler that is a method of this area: a cycle through C that
        Python's collector cannot see, which kept the area - and the
        covers it shows - alive after the window had gone.
        """
        self.insert_action_group('books', None)
        self.insert_action_group(move_menu.BooksMoveToMenu.ACTION_PREFIX,
                                 None)
        self._move_to.release()
        # And the cover grid: it holds a method of this area in turn, which
        # makes another such cycle for as long as the area is its parent.
        self.set_child(None)
        widgets.empty_action_group(self._popup_actions)

    #: The keys _key_press() answers for a popup entry, shown beside it.
    _MENU_KEYS = {'open': 'Return',
                  'open-by-hand': '<Control>Return',
                  'remove-from-collection': 'Delete',
                  'delete-permanently': '<Shift>Delete',
                  'copy-to-clipboard': '<Control>c',
                  'rename': 'F2',
                  'properties': '<Alt>Return'}

    def _menu_groups(self) -> "dict[str, tuple[tuple[tuple[str, str, Callable[..., None]], ...], ...]]":  # type: ignore[explicit-any]  # the menu items differ in what their handlers take
        """The popup's plain entries, (action name, label, handler) each,
        in the sections of the menu they are shown in: those of the menu
        itself (''), of its "Remove" and "Free up space" submenus, and of
        its section after them ('about'), where "Open with" joins them
        while commands are set up.  The empty group of the menu itself
        stands for its two collection submenus."""
        return {'': ((
            ('open', _('_Open'), self.open_selected_book),
            ('open-by-hand', _("Open among its fol_der's books"),
             self.open_selected_book_by_hand),
            ('open-new-window', _('Open in a new w_indow'),
             self.open_selected_book_in_new_window),
        ), (
            ('mark-read', _('_Mark as read'), self._mark_read),
            ('mark-unread', _('Mark as u_nread'), self._mark_unread),
        ), (), (
            ('copy-to-clipboard', _('_Copy'), self._copy_selected),
            # Not the collections' "Re_name…": N is "Mark as u_nread"'s
            # here.  The ellipsis: it asks for the name.
            ('rename', _('R_ename…'), self.rename_selected),
        )),
        # As the page menu has them, after "Open with": what is about
        # the book's file rather than done to it, Properties last.
        'about': ((
            ('open-containing-folder', _('Open containing folder'),
             self._show_selected_in_folder),
            # Not the File menu's "Proper_ties": its letter is taken here
            # in several languages.
            ('properties', _('_Properties'), self.show_properties),
        ),),
        # Deleting for good and cleaning up stand apart from the three
        # that keep the file or the trash keeps.
        'remove': ((
            ('remove-from-collection', _('Remove _from this collection'),
             self._remove_books_from_collection),
            ('remove-from-library', _('Remove from the _library'),
             self._remove_books_from_library),
            ('completely-remove', _('_Remove and move to the trash'),
             self._completely_remove_book),
        ), (
            # The main window's, as SHIFT+Delete is a file manager's.
            ('delete-permanently', _('Delete permanently'),
             self.delete_permanently),
        ), (
            ('cleanup', _('Clean _up'), self._clean_up),
        )),
        # The three that write each book selected again, and the search
        # that finds books to remove.
        'smaller': ((
            ('store-webp', _('Make pages smaller _without loss…'),
             self.store_pages_as_webp),
            ('shrink-pages', _('Shrin_k oversized pages…'),
             self.shrink_pages),
            ('repack-zip', _('Repack as _ZIP…'), self.repack_as_zip),
        ), (
            # Of the books on show, not those selected: what it finds
            # is selected afterwards.  No ellipsis: it asks nothing
            # before it starts.
            ('find-duplicates', _('Find _duplicates'),
             self.find_duplicates),
        ))}

    def _create_popup_menu(self) -> Gtk.PopoverMenu:
        """Build the right-click menu for the book list."""
        self._command_actions: list[str] = []
        groups = self._menu_groups()
        for name, _label, handler in (entry for menu in groups.values()
                                      for group in menu for entry in group):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', handler)
            self._popup_actions.add_action(action)


        # Each of the three radio groups is one stateful action, whose
        # state is the value picked in it.
        for name, state, handler in (
                ('sort-key', prefs['lib sort key'], self._sort_key_changed),
                ('sort-order', prefs['lib sort order'], self._sort_order_changed),
                ('cover-size', self._current_cover_size(), self._book_size_changed)):
            action = Gio.SimpleAction.new_stateful(
                name, GLib.VariantType.new('i'), GLib.Variant('i', state))
            action.connect('change-state', handler)
            self._popup_actions.add_action(action)
        # Add… and Watched folders… are the library's bar's buttons (and
        # the empty library's page's), which act on the library rather
        # than on the books selected.
        for name, handler in (('add', lambda *args: file_chooser_library_dialog
                               .open_library_filechooser_dialog(self._library)),
                              ('watch-list', self._open_watch_list),
                              ('select-all', self._select_all),
                              ('select-no-pages', self._select_no_pages),
                              ('select-absent', self._select_absent),
                              ('select-unreadable', self.check_books),
                              ('add-to-new-collection',
                               lambda *args: self._file_anew(move=False)),
                              ('move-to-new-collection',
                               lambda *args: self._file_anew(move=True))):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', handler)
            self._popup_actions.add_action(action)
        # Each collection the books can go to is a target of one action.
        for name, move in (('add-to-collection', False),
                           ('move-to-collection', True)):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new('i'))
            action.connect('activate', lambda _action, target, move=move:
                           self._file(target.get_int32(), move))
            self._popup_actions.add_action(action)
        self.insert_action_group('books', self._popup_actions)

        def radio(menu: Gio.Menu, entries: "tuple[tuple[str, int], ...]",
                  action_name: str) -> None:
            for label, value in entries:
                item = widgets.menu_item(label, 'books.' + action_name,
                                         target=GLib.Variant('i', value))
                menu.append_item(item)

        # The heading is the label of the books' section, which a GTK 4
        # popover draws as a title over it.
        model = Gio.Menu()
        self._add_to_collection = Gio.Menu()
        self._move_to_collection = Gio.Menu()

        def sections(menu: Gio.Menu, key: str,
                     heading: str | None = None) -> None:
            for group in groups[key]:
                section = Gio.Menu()
                if not group:
                    # Filled each time the menu opens, from the
                    # collections there are then.  Without a letter: in
                    # Catalan, Spanish, Indonesian and Italian the menu
                    # had none left for them.
                    section.append_submenu(_('Add to collection'),
                                           self._add_to_collection)
                    section.append_submenu(_('Move to collection'),
                                           self._move_to_collection)
                for name, label, _handler in group:
                    item = widgets.menu_item(label, 'books.' + name,
                                             self._MENU_KEYS.get(name))
                    if name in ('mark-read', 'mark-unread'):
                        # Only the one that would change a book selected,
                        # as GNOME Files offers Star or Unstar: the menu
                        # did not fit a screen 600 pixels tall.
                        item.set_attribute_value(
                            'hidden-when',
                            GLib.Variant('s', 'action-disabled'))
                    section.append_item(item)
                    if name == 'copy-to-clipboard':
                        # The main window's, for the books selected, before
                        # Rename as the page menu has it; not its
                        # "Mo_ve to", whose letter is taken here in many
                        # languages.
                        section.append_submenu(_('Move _to'),
                                               self._move_to.model)
                menu.append_section(heading, section)
                heading = None

        # What the library offers first for itself: the ways back to a
        # book under it, out of fullscreen and out of Hide all, while
        # each applies (offer_first()).
        self._first_section = Gio.Menu()
        model.append_section(None, self._first_section)
        sections(model, '', _('Library books'))
        # Five ways to take books out, and four commands that go through
        # many books to make them smaller, each in a submenu: listed
        # among the rest, they made the menu twenty-one items long.
        remove = Gio.Menu()
        sections(remove, 'remove')
        smaller = Gio.Menu()
        sections(smaller, 'smaller')
        commands = Gio.Menu()
        commands.append_submenu(pgettext('Library covers menu', '_Remove'), remove)
        commands.append_submenu(pgettext('Library covers menu', 'Free _up space'), smaller)
        model.append_section(None, commands)

        # "Open with" is put first in it each time the menu opens: the
        # commands are edited in the main window, and which can run
        # depends on the books selected.
        self._open_with_section = Gio.Menu()
        for name, label, _handler in groups['about'][0]:
            self._open_with_section.append_item(widgets.menu_item(
                label, 'books.' + name, self._MENU_KEYS.get(name)))
        #: Whether the section starts with "Open with" now.
        self._open_with_shown = False
        model.append_section(None, self._open_with_section)

        sort_menu = Gio.Menu()
        by = Gio.Menu()
        radio(by, ((_('Book name'), constants.SORT_NAME),
                   (_('Full path'), constants.SORT_PATH),
                   (_('File size'), constants.SORT_SIZE),
                   (_('Pages'), constants.SORT_PAGES),
                   (_('Date added'), constants.SORT_LAST_MODIFIED),
                   (_('Date modified'), constants.SORT_FILE_MODIFIED),
                   (_('Last read'), constants.SORT_LAST_READ),
                   (_('By hand'), constants.SORT_HAND)), 'sort-key')
        sort_menu.append_section(None, by)
        order = Gio.Menu()
        radio(order, ((_('Ascending'), constants.SORT_ASCENDING),
                      (_('Descending'), constants.SORT_DESCENDING)), 'sort-order')
        sort_menu.append_section(None, order)

        size_menu = Gio.Menu()
        sizes = Gio.Menu()
        radio(sizes, ((_('Huge') + '  (%dpx)' % constants.SIZE_HUGE, constants.SIZE_HUGE),
                      (_('Large') + '  (%dpx)' % constants.SIZE_LARGE, constants.SIZE_LARGE),
                      (_('Normal') + '  (%dpx)' % constants.SIZE_NORMAL, constants.SIZE_NORMAL),
                      (_('Small') + '  (%dpx)' % constants.SIZE_SMALL, constants.SIZE_SMALL),
                      (_('Tiny') + '  (%dpx)' % constants.SIZE_TINY, constants.SIZE_TINY)),
              'cover-size')
        size_menu.append_section(None, sizes)
        custom = Gio.Menu()
        radio(custom, ((_('Custom…'), 0),), 'cover-size')
        size_menu.append_section(None, custom)

        # Picks the books on show that need the same thing done to
        # them, to be moved, removed or written again together.
        select_menu = Gio.Menu()
        # Not "All books", which is a collection in the same menu.
        select_menu.append_item(widgets.menu_item(_('Every book on show'),
                                                  'books.select-all',
                                                  '<Control>a'))
        select_menu.append_item(widgets.menu_item(_('Books with no pages'),
                                                  'books.select-no-pages'))
        select_menu.append_item(widgets.menu_item(
            _('Books whose file is not there'), 'books.select-absent'))
        select_menu.append_item(widgets.menu_item(
            _('Books that cannot be read in full'),
            'books.select-unreadable'))

        # How the covers are picked, sorted and drawn: not in the
        # right-click menu, which is about the books selected, but in the
        # menu of the library's bar (the view's), as a file manager keeps
        # its sort and zoom in its toolbar's view options.  In the
        # right-click menu they made it twenty-seven items long, and on a
        # screen 600 pixels tall the last thirteen could only be scrolled
        # to.
        #: Select books, Sort and Cover size, for the bar's menu.
        self.view_menu = Gio.Menu()
        self.view_menu.append_submenu(
            pgettext('Library covers menu', 'Select boo_ks'), select_menu)
        self.view_menu.append_submenu(_('_Sort'), sort_menu)
        self.view_menu.append_submenu(_('Cover si_ze'), size_menu)
        self._before_popup: Callable[[], None] | None = None

        return widgets.context_menu(model)

    @property
    def actions(self) -> Gio.SimpleActionGroup:
        """The actions of the right-click menu, "books", which the
        library's bar names too."""
        return self._popup_actions

    def run_before_popup(self, before_popup: Callable[[], None]) -> None:
        """Run <before_popup> each time the right-click menu opens, to
        bring what it offers first up to date."""
        self._before_popup = before_popup

    def offer_first(self, items: Sequence[Gio.MenuItem]) -> None:
        """Offer <items> at the top of the right-click menu, over the
        books' commands, in place of those offered there before."""
        self._first_section.remove_all()
        for item in items:
            self._first_section.append_item(item)

    #: The sizes the Cover size menu offers, smallest first.
    _COVER_SIZES = (constants.SIZE_TINY, constants.SIZE_SMALL,
                    constants.SIZE_NORMAL, constants.SIZE_LARGE,
                    constants.SIZE_HUGE)

    def zoom_covers(self, step: int) -> None:
        """Draw the covers at the next size the Cover size menu offers
        above the size they have (<step> 1), below it (-1), or at Normal
        (0), as the window's zoom keys and View > Zoom do over the
        library; a custom size steps to the next offered."""
        size = prefs['library cover size']
        if step > 0:
            size = next((offered for offered in self._COVER_SIZES
                         if offered > size), size)
        elif step < 0:
            size = next((offered for offered in reversed(self._COVER_SIZES)
                         if offered < size), size)
        else:
            size = constants.SIZE_NORMAL
        if size != prefs['library cover size']:
            self._popup_actions.change_action_state(
                'cover-size', GLib.Variant('i', size))

    @staticmethod
    def _current_cover_size() -> int:
        """The cover size as the menu states it: 0 stands for "custom"."""
        size = prefs['library cover size']
        return size if size in _BookArea._COVER_SIZES else 0

    def close(self) -> None:
        """Run clean-up tasks for the _BookArea prior to closing."""

        self._closed = True

        # Not waited for: a cover deep in a solid archive takes seconds,
        # and the window would hang that long on its way out. The read
        # needs only the backend and the cover cache, which outlive the
        # window, and keeps what it made there for the next one.
        self._covers.retire()
        # The backend outlives the library view, and holds the area
        # only weakly - but a closed area is not collected, and one left
        # listening would put a cover in its grid for every book filed
        # from then on.
        self._library.backend.book_added -= self._new_book_in_library
        self._library.backend.book_added_to_collection -= self._new_book_added
        bookmarks = bookmark_backend.BookmarksStore
        bookmarks.add_bookmark -= self._bookmarks_changed
        bookmarks.remove_bookmark -= self._bookmarks_changed
        bookmarks.clear_bookmarks -= self._bookmarks_changed
        self._library.backend.book_moved -= self._book_path_changed
        self._library.backend.book_cover_changed -= self._cover_changed
        self._library.backend.books_removed -= self._books_removed
        self._library.backend.book_files_changed -= self._book_files_changed

        # Unselect first, or closing with several books selected sends a
        # selection-changed for each one that goes.
        self._covers.unselect_all()
        self._covers.clear()
        self._texts.clear()

    def display_covers(self, collection_id: int | None) -> None:
        """Display the books that make up <collection_id>, the whole
        library where it is None."""

        if self._closed or self._library_ref() is None:
            # Asked for from an idle (a search, a collection picked,
            # books removed) that a busy main loop ran only after the
            # library had closed, or had been destroyed without close().
            return

        adjustment = self.get_vadjustment()
        if adjustment:
            adjustment.set_value(0)

        collection = self._library.backend.get_collection_by_id(collection_id)
        if collection is None:
            # The collection went between being asked for and being
            # drawn, which the idle this runs from leaves room for.
            self._covers.set_items(())
            return
        self._library.collection_drawn(collection.name)
        books = collection.get_books(self._library.filter_string,
                                     self._library.read_state)
        # A book on show already keeps its entry, and the entry its cell
        # and its cover: GTK builds a cell anew for every new entry,
        # which cost a collection switched back to 12 of its 44 ms, and
        # binding them, with each cover dressed again, 24 more.
        shown: dict[int, _BookItem] = {}
        if self._entries_reusable:
            shown = {item.uid: item for item in self._each_item()}
        self._entries_reusable = True
        read = self._library.backend.last_read_times()
        items = []
        redraw = []
        for book in books:
            item = shown.get(book.id)
            if item is None or item.path != book.path:
                item = _BookItem(book, self._texts)
            else:
                item.renew(book)
                if item.read != read.get(item.uid):
                    # Read since, maybe to the end: the tick for it is
                    # drawn on the cover.
                    redraw.append(item)
            item.read = read.get(item.uid)
            items.append(item)
        self._place(items, collection_id)
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        had_focus = focus is not None and focus.is_ancestor(self._covers)
        self._selecting = True
        try:
            # An entry shown again would stay selected.
            self._covers.unselect_all()
            self._covers.set_items(items)
        finally:
            self._selecting = False
        if items:
            # GTK keeps the place of the entry it was scrolled to, kept
            # as well, and a search that left it further down showed the
            # covers from there: the adjustment set above is not enough.
            self._covers.scroll_to(0, Gtk.ListScrollFlags.NONE, None)
            self._select_open_book()
            if had_focus:
                self._focus_again()
        for item in redraw:
            self._covers.redraw_item(item)
        self._look_for_files(items)
        # Nothing is selected in a collection just shown, and the
        # library's line in the status bar speaks for the books on show.
        self._library.update_info(
            self._covers.get_selected_positions())
        # The page over an empty place says why, by the collection and
        # the search shown, which changed with no cover in or out.
        self._library.show_no_covers_page()

    def _focus_again(self) -> None:
        """Give the covers, drawn anew while they had the focus, a cover
        to have it on: the open book's, where it is selected, else the
        first, which they are shown from.  The focus stayed on a cell
        gone from the window, and the keys did nothing (Clean up, which
        draws the covers anew, while they had the focus).  Nothing is
        selected that was not: what is shown again is shown afresh."""
        selected = self._covers.get_selected_positions()
        self._covers.grab_focus()
        self._covers.focus_on(selected[0] if selected else 0)

    def _look_for_files(self, items: Sequence[_BookItem],
                        announce: bool = True) -> None:
        """Look, on a thread of its own, whether the files of <items>
        are there, and draw again the covers of those that came or went
        since a worker last looked.  Where some did, the other library
        views are told (book_files_changed()), unless <announce> is
        False: a view asked by another to look again does not tell it
        back.

        A cover in memory is drawn as its cell is bound, on the main
        thread, by what was last found: a drive taken away while its
        covers were in memory left them drawn as before.
        """
        paths = [(item, item.path) for item in items]
        absent = self._absent
        # The thread holds the area by a weak reference alone: holding
        # it, the thread was where an area closed meanwhile was freed,
        # and GTK frees no widget safely off the main thread.
        area = weakref.ref(self)

        def look() -> None:
            changed = [item for item, path in paths
                       if os.path.isfile(path) == (path in absent)]
            if changed:
                GLib.idle_add(_presence_changed, area, changed, announce)

        thread = threading.Thread(target=look, daemon=True)
        thread.name += '-look_for_books'
        thread.start()

    def _presence_changed(self, items: list[_BookItem],
                          announce: bool = True) -> None:
        """Draw the covers of <items> again, whose files came or went: a
        worker looks again as it draws each.  Then the other views are
        told, where <announce> says so."""
        if not self._closed:
            for item in items:
                self._covers.redraw_item(item)
            if announce:
                self._library.backend.book_files_changed()

    def _books_removed(self) -> None:
        """Draw the books on show again, where some left the library in
        another view (the duplicates window, say), and keep the place
        they were scrolled to."""
        if self._closed or not self.get_mapped() \
                or self._library_ref() is None or self._removing:
            return
        adjustment = self.get_vadjustment()
        place = adjustment.get_value() if adjustment else 0.0
        self.display_covers(
            self._library.collection_area.get_current_collection())
        if adjustment:
            adjustment.set_value(place)

    def _book_files_changed(self) -> None:
        """Look at the files of the books on show again, where another
        view found that one came or went: its cover is drawn as the
        file is now, in this view too."""
        if self._closed or not self.get_mapped():
            return
        self._look_for_files(list(self._each_item()), announce=False)

    def _place(self, items: Iterable[_BookItem],
               collection: int | None) -> None:
        """Give each of <items> the place its book has in the order
        <collection> was put in by hand."""
        positions = self._library.backend.get_book_positions(collection)
        for item in items:
            item.position = positions.get(item.uid)

    def covers_store(self) -> "Gio.ListStore[thumbnail_list.ThumbnailItem]":
        """The model of the covers on show."""
        return self._covers.store

    def stop_update(self) -> None:
        """Signal that the updating of book covers should stop."""
        self._covers.stop_update()

    def add_books(self, books: Iterable['backend_types._Book']) -> None:
        """ Adds a cover to the grid for each of <books>. """
        for book in books:
            self._covers.append_item(_BookItem(book, self._texts))

    def _cover_changed(self, path: str) -> None:
        """Bound to the backend's book_cover_changed: draws the cover of
        the book at <path> again where it is on show, the reader having
        chosen another page for it."""
        for item in self._each_item():
            if item.path == path:
                self._covers.redraw_item(item)

    def _new_book_in_library(self, book: 'backend_types._Book') -> None:
        """Bound to the backend's book_added: draws the cover of <book>,
        which the library did not have before, where "All books" is on
        show.

        A book filed in no collection is announced only here, and is in
        "All books" all the same; one filed in a collection is announced
        again for that, and is not drawn twice.
        """
        self._new_book_added(book, None)

    def _bookmarks_changed(self, *args: object) -> None:
        """Draw "Bookmarks" anew, where it is the collection on show."""
        if (self._library_ref() is not None
                and self._library.collection_area.get_current_collection()
                == constants.COLLECTION_BOOKMARKS):
            GLib.idle_add(self.display_covers,
                          constants.COLLECTION_BOOKMARKS)

    def _new_book_added(self, book: 'backend_types._Book',
                        collection: int | None) -> None:
        """ Bound to the backend's book_added_to_collection: draws
        the cover of <book> when <collection> is the one on show or one
        under it, or when all books are, and the filter does not hide it.  A book
        filed in no collection counts as being in "All books". """
        if collection is None:
            collection = constants.COLLECTION_ALL

        # The covers of a collection include the books of every
        # collection under it, as display_covers() draws them.
        if self._library.backend.collection_is_within(
                collection,
                self._library.collection_area.get_current_collection()):
            # Make sure not to show a book twice when COLLECTION_ALL is selected
            # and the book is added to another collection, triggering this event.
            if self.is_book_displayed(book):
                return

            # Under a filter, only a book it lets through, by the test
            # the covers drawn from the database are chosen by.  A book
            # just added has not been read, so it is neither started
            # nor finished.
            if (self._library.read_state in (backend_types.ReadState.ANY,
                                             backend_types.ReadState.UNREAD)
                    and backend_types.matches(
                        self._library.filter_string or '',
                        book.name, book.path)):
                self.add_books([book])

    def is_book_displayed(self, book: 'backend_types._Book | None') -> bool:
        """ Returns True when <book> is one of the covers on show.
        None, which is what a lookup that found no book gives back,
        never is. """
        if not book:
            return False
        if self._shown_ids is None:
            self._shown_ids = {item.uid for item in self._each_item()}
        return book.id in self._shown_ids

    def _item_at(self, position: int) -> _BookItem | None:
        """The cover shown at <position>, or None if none is.

        Everything this view holds is a _BookItem; the view itself only
        promises the ThumbnailItem every view has.
        """
        return cast('_BookItem | None', self._covers.get_item(position))

    def _each_item(self) -> Iterable[_BookItem]:
        """Every cover, in the order they are shown."""
        return cast('Iterable[_BookItem]', self._covers.each_item())

    def _selected_items(self) -> list[_BookItem]:
        """Every selected cover, in the order they are shown."""
        return cast('list[_BookItem]', self._covers.get_selected_items())

    def get_book_at_path(self, position: int) -> int | None:
        """Return the book ID of the cover shown at <position>."""
        item = self._item_at(position)
        return None if item is None else item.uid

    def _book_under(self, x: float, y: float) -> int | None:
        """The book ID of the cover under (<x>, <y>), or None if no
        cover is there."""
        return self.get_book_at_path(self._covers.position_at(x, y))

    def shown_ids(self) -> list[int]:
        """The id of every book shown, in the order shown."""
        return [item.uid for item in self._each_item()]

    def shown_paths(self) -> list[str]:
        """The path of every book shown, in the order shown."""
        return [item.path for item in self._each_item()]

    def select_open_book(self) -> None:
        """Select the cover of the book open in the main window, alone,
        scroll to it and give it the keyboard focus, as the library
        opens or is shown again: the reader finds the book being read
        among the others, and the keys go on from there.  With no book
        open, the book closed last is the one: the covers the main
        window shows once a book closes went back to the first.

        So it stays while the covers are shown again - the window's
        first covers are shown from the idle queue, and again once the
        screen's scale is known - until the reader selects others.  A
        book not among the covers on show, or none read yet, changes
        nothing.
        """
        handler = self._library.main_window.filehandler
        identity = handler.book_identity() or handler.book_left
        if identity is not None:
            # Opened through a link, or another name of its file, it is
            # the book the library holds under the path stored first.
            book = self._library.backend.get_book_of_file(identity)
            if book is not None:
                identity = os.path.abspath(book.path)
        self._open_book = identity
        self._select_open_book()

    def _select_open_book(self) -> None:
        """Select the cover of the book select_open_book() was asked to,
        where it is on show."""
        if self._open_book is None:
            return
        for position, item in enumerate(self._each_item()):
            if os.path.abspath(item.path) == self._open_book:
                self._selecting = True
                try:
                    self._covers.select_and_focus(position)
                finally:
                    self._selecting = False
                return

    def focus_covers(self) -> None:
        """Give the keyboard to the covers."""
        self._covers.grab_focus()

    def when_laid_out(self, callback: Callable[[], None]) -> None:
        """Call <callback> once the covers have been laid out, as
        ThumbnailGridView.when_laid_out() does, unless the area has
        been closed by then."""
        def call() -> None:
            if not self._closed:
                callback()
        self._covers.when_laid_out(call)

    def take_keyboard(self) -> None:
        """Give the keyboard to the covers, the first picked out where
        none is, so that the keys moving among them start from it."""
        self._covers.grab_focus()
        if (self._covers.selection.get_selection().is_empty()
                and next(iter(self._each_item()), None) is not None):
            self._covers.select_and_focus(0)

    def remove_books(self, book_ids: Iterable[int]) -> None:
        """Remove the books with <book_ids> from the _BookArea."""
        wanted = set(book_ids)
        items = [item for item in self._each_item()
                 if item.uid in wanted]
        self._covers.remove_items(items)
        for item in items:
            self._cache.invalidate(item.path)

    def _open_books(self, among_shown: bool = True) -> None:
        books = [item.uid for item in self._selected_items()]
        if not books:
            return
        self._library.open_book(books, among_shown=among_shown)

    def _open_watch_list(self, *args: object) -> None:
        """Open the dialog of the folders the library watches."""
        watchlist.WatchListDialog(self._library)

    def open_selected_book(self, *args: object) -> None:
        """Open the currently selected book."""
        self._open_books()

    def open_selected_book_by_hand(self, *args: object) -> None:
        """Open the selected book as one opened by hand is opened:
        Next and Previous book walk its folder, not the covers shown."""
        self._open_books(among_shown=False)

    def open_selected_book_in_new_window(self, *args: object) -> None:
        """Open the one book selected in an MComix of its own, as a
        middle click on its cover does: the entry is where a reader who
        does not know the middle button finds it."""
        selected = self._selected_items()
        if len(selected) != 1:
            return
        path = self._library.backend.get_book_path(selected[0].uid)
        if path is not None:
            process.launch_mcomix(path)

    def _mark_read(self, *args: object) -> None:
        """Store the last page as where the selected books were left,
        which is what puts the tick on a cover."""
        self._mark_books(True)

    def _mark_unread(self, *args: object) -> None:
        """Forget where the selected books were left, tick and all."""
        self._mark_books(False)

    def _mark_books(self, read: bool) -> None:
        """Mark the selected books read to the end, or not read at all
        (upstream feature request 59).  A book whose pages were never
        counted has no last page to store, and is left as it is."""
        selected = self._selected_items()
        backend = self._library.backend
        with backend.transaction():
            for item in selected:
                book = backend.get_book_by_id(item.uid)
                if book is None:
                    continue
                if not read:
                    book.set_last_read_page(None)
                elif book.pages > 0:
                    book.set_last_read_page(book.pages)
        for item in selected:
            self._covers.redraw_item(item)

    def set_sort_order(self) -> None:
        """ Orders the covers by the "lib sort key" and "lib sort
        order" preferences. """
        self._covers.set_sorter(_cover_sorter(
            prefs['lib sort key'],
            prefs['lib sort order'] != constants.SORT_ASCENDING))

    def _sort_key_changed(self, action: Gio.SimpleAction,
                          value: GLib.Variant) -> None:
        """ Called when the field the library sorts on changes. """
        action.set_state(value)
        prefs['lib sort key'] = value.get_int32()
        self.set_sort_order()

    def _sort_order_changed(self, action: Gio.SimpleAction,
                            value: GLib.Variant) -> None:
        """ Called when the direction the library sorts in changes. """
        action.set_state(value)
        prefs['lib sort order'] = value.get_int32()
        self.set_sort_order()

    def set_thumbnail_size(self) -> None:
        """Draw the covers at the size the preference asks for, made
        with the pixels of the screen the library is on."""
        self._covers.set_thumbnail_size(*self._pixbuf_size())
        self._covers.device_scale = self._device_scale()

    def _device_scale(self) -> float:
        """How many of the screen's pixels there are to each of the
        main window's, 1 until it has a surface to ask."""
        native = self.get_native()
        surface = native.get_surface() if native is not None else None
        return 1.0 if surface is None else max(1.0, surface.get_scale())

    def _realized(self, *args: object) -> None:
        """Make the covers again with the screen's pixels once there is
        a screen to ask, and whenever its scale changes."""
        native = self.get_native()
        surface = native.get_surface() if native is not None else None
        if surface is not None:
            held = weakref.ref(self)

            def rescaled(*args: object) -> None:
                area = held()
                if area is not None:
                    area.load_covers()

            surface.connect('notify::scale', rescaled)
        if self._covers.device_scale != self._device_scale():
            self.load_covers()

    def load_covers(self) -> None:
        """Draw every cover anew."""
        self.forget_covers()
        collection = self._library.collection_area.get_current_collection()
        GLib.idle_add(self.display_covers, collection)

    def forget_covers(self) -> None:
        """Draw every cover anew the next time the covers are shown."""
        self._cache.invalidate_all()
        self._entries_reusable = False
        self.set_thumbnail_size()

    def _book_size_changed(self, action: Gio.SimpleAction,
                           value: GLib.Variant) -> None:
        """ Called when library cover size changes.

        The state carries the size in pixels, with 0 standing for the
        custom size the dialog below asks for. """
        action.set_state(value)
        old_size = prefs['library cover size']
        chosen = value.get_int32()
        if chosen:
            prefs['library cover size'] = chosen
        else:
            def size_chosen(size: int | None) -> None:
                if size is not None:
                    prefs['library cover size'] = size
                # "Custom..." was ticked when it was picked, before this
                # was answered; the menu says what the size came to.
                action.set_state(GLib.Variant('i', self._current_cover_size()))
                if prefs['library cover size'] != old_size:
                    self.load_covers()

            cover_size_dialog.ask(self._library.window,
                                  prefs['library cover size'], size_chosen)
            return

        if prefs['library cover size'] != old_size:
            self.load_covers()

    def _pixbuf_size(self, scale: float = 1,
                     framed: bool = True) -> tuple[int, int]:
        """The size of a cover in the window's pixels, or with <scale>
        of the screen's to each of them; with its frame, if <framed>."""
        # The ratio (0.67) is just above the normal aspect ratio for books.
        size = preview.scaled(prefs['library cover size'], self) * scale
        frame = 2 * _frame_width(scale) if framed else 0
        return int(0.67 * size) + frame, int(size) + frame

    def _finished_mark_at(self, scale: float) -> GdkPixbuf.Pixbuf | None:
        """The tick drawn on the cover of a book read to the end, for a
        cover made with <scale> of the screen's pixels to each of the
        window's: as many times larger.

        A symbolic icon is a shape in whatever colour the icon theme
        drew it, which GTK recolours for the widget it stands in; loaded
        as a pixbuf it keeps that colour, and Adwaita's dark grey all
        but vanished on a dark cover.  So only the icon's shape is used,
        in dark grey on a light disc, which shows on any cover under
        any theme.

        Made once for each scale: the icon is an SVG file, and loading
        it cost about 5 ms, fifty times what the rest of a cached cover
        costs, for every finished book each time the covers were drawn.
        It is only read from then on, so the worker threads can share
        it; two of them may both make it the first time, which does no
        harm.
        """
        if scale not in self._finished_marks:
            self._finished_marks[scale] = self._draw_finished_mark(scale)
        return self._finished_marks[scale]

    @staticmethod
    def _draw_finished_mark(scale: float) -> GdkPixbuf.Pixbuf | None:
        """The tick, 24 pixels across times <scale>."""
        tick = icons.load_pixbuf('object-select-symbolic',
                                 max(1, round(16 * scale)))
        if tick is None:
            return None
        side = max(1, round(24 * scale))
        # Drawn four times over and scaled down, which smooths the edge
        # that ImageDraw leaves jagged.
        mark = Image.new('RGBA', (4 * side, 4 * side), (0, 0, 0, 0))
        ImageDraw.Draw(mark).ellipse((0, 0, 4 * side - 1, 4 * side - 1),
                                     fill=(255, 255, 255, 230))
        mark = mark.resize((side, side), Image.Resampling.LANCZOS)
        shape = image_tools.pixbuf_to_pil(tick).convert('RGBA')
        inset = (side - shape.width) // 2
        mark.paste((46, 52, 54, 255), (inset, inset),
                   mask=shape.getchannel('A'))
        return image_tools.pil_to_pixbuf(mark)

    def _cover_of(self, book: 'backend_types._Book',
                  scale: float) -> GdkPixbuf.Pixbuf:
        """The cover of <book> at the size the covers are, from the cache
        or read from the book.

        One read of a book at a time.  Showing other books does not wait
        for a cover being read, so a book can be asked for again while
        its cover still is, once for every letter typed in the search
        box: eight letters started eight reads of a 400 MB solid archive
        at once, of five seconds each.  The later ones wait for the
        first, and find what it left in the cache.
        """
        with self._reading:
            while book.path in self._being_read:
                self._reading.wait()
            begun_at = self._cache.generation()
            # One lookup rather than exists() plus get(): another worker
            # thread may evict the entry in between, and get() would then
            # return None.
            pixbuf = self._cache.get(book.path)
            if pixbuf is not None:
                return pixbuf
            self._being_read.add(book.path)
        try:
            width, height = self._pixbuf_size(scale=scale, framed=False)
            backend = self._library.backend
            # The size, and the preferences the turning and the scaling
            # below read: a cover kept on disk as it was drawn is one
            # drawn under these.
            made_for = (width, height, int(prefs['scaling quality']),
                        int(prefs['auto rotate from exif']),
                        int(prefs['checkered bg for transparent images']))
            try:
                kept = backend.get_sized_book_cover(book.path, made_for)
            except Exception:
                kept = None
            if kept is not None:
                self._cache.add(book.path, kept, begun_at)
                return kept
            try:
                # As large as the largest cover this screen draws, in
                # its own pixels: a cover stored 500 high was drawn at
                # twice that on a screen of twice the scale.
                thumbnail = backend.get_book_thumbnail(
                    book.path, round(preview.scaled(
                        constants.MAX_LIBRARY_COVER_SIZE, self) * scale))
            except Exception:
                thumbnail = None
            if thumbnail is None:
                # Drawn at this size already, and not composited, so
                # that the library shows through its rounded corners.
                pixbuf = image_tools.missing_image_icon(width, height)
            else:
                # Turned as the cover is shown when the book is read.
                pixbuf = image_tools.fit_in_rectangle(
                    image_tools.turned_as_shown(thumbnail, book.path),
                    width, height, scale_up=True)
                try:
                    backend.keep_sized_book_cover(book.path, pixbuf,
                                                  made_for, thumbnail)
                except Exception:
                    # A cover that cannot be kept is a cover all the same.
                    pass
            self._cache.add(book.path, pixbuf, begun_at)
            return pixbuf
        finally:
            with self._reading:
                self._being_read.discard(book.path)
                self._reading.notify_all()

    def _get_pixbuf(self, uid: int) -> GdkPixbuf.Pixbuf:
        """ Get or create the thumbnail for the selected book <uid>. """
        assert isinstance(uid, int)
        book = self._library.backend.get_book_by_id(uid)
        if book is None:
            # The book went while its cover was being drawn.
            return image_tools.missing_image_icon(*self._pixbuf_size(
                scale=self._covers.device_scale, framed=False))
        # The view's scale, which it records on the cover it is made for.
        scale = self._covers.device_scale
        if os.path.isfile(book.path):
            self._absent.discard(book.path)
        else:
            self._absent.add(book.path)
        return self._dressed(book, self._cover_of(book, scale), scale)

    def _cover_at_hand(self, item: thumbnail_list.ThumbnailItem
                       ) -> GdkPixbuf.Pixbuf | None:
        """The cover of <item> if the memory cache holds it, dressed as
        _get_pixbuf() dresses it, or None: the view's thumbnail_at_hand,
        run on the main thread as a cell is bound.

        What a collection switched back to or a search cleared shows is
        mostly what was on show a moment ago; a worker found it in the
        cache in 0.02 ms, and the round trip to it and back left every
        cell blank for a frame or more.
        """
        book_item = cast(_BookItem, item)
        pixbuf = self._cache.get(book_item.path)
        if pixbuf is None:
            return None
        book = self._library.backend.get_book_by_id(book_item.uid)
        if book is None:
            return None
        return self._dressed(book, pixbuf, self._covers.device_scale)

    def _dressed(self, book: 'backend_types._Book',
                 pixbuf: GdkPixbuf.Pixbuf, scale: float) -> GdkPixbuf.Pixbuf:
        """<book>'s cover <pixbuf> as the view draws it at <scale>:
        enhanced, framed, ticked if the book was read to the end
        (_framed()), and faded where a worker last found its file not
        there, as on a drive not connected: such a book looked like any
        other until it was opened."""
        pixbuf = self._framed(book, pixbuf, scale)
        if book.path in self._absent:
            pixbuf = _faded(pixbuf)
        return pixbuf

    def _framed(self, book: 'backend_types._Book',
                pixbuf: GdkPixbuf.Pixbuf, scale: float) -> GdkPixbuf.Pixbuf:
        """<book>'s cover <pixbuf> enhanced, with room round it for a
        frame as wide as the thumbnails' frame, and ticked if the book
        was read to the end.

        The room is left clear: the view draws the frame over it, in a
        colour that shows on the ground of the colour scheme in force
        (thumbnail_list._CoverPicture), so that a change of scheme
        draws no cover again.  The frame can be none.
        """
        pixbuf = self._library.main_window.enhancer.enhance(pixbuf)
        frame = _frame_width(scale)
        if frame:
            pixbuf = image_tools.add_border(pixbuf, frame, 0x00000000)

        # Display indicator of having finished reading the book.
        # This information isn't cached in the pixbuf cache, as it changes frequently.

        # Anything smaller than 50px means that the status icon will not fit
        if prefs['library cover size'] < 50:
            return pixbuf

        last_read_page = book.get_last_read_page()
        if last_read_page is None or last_read_page != book.pages:
            return pixbuf

        # Composite icon on the lower right corner of the book cover pixbuf.
        book_pixbuf = self._finished_mark_at(scale)
        if book_pixbuf is None:
            return pixbuf
        # The tick is drawn on a copy: without a frame, what the enhancer
        # hands back may be the cover the cache holds.
        copied = pixbuf.copy()
        assert copied is not None, 'the cover could not be copied'
        pixbuf = copied
        translation_x = pixbuf.get_width() - book_pixbuf.get_width() - 1
        translation_y = pixbuf.get_height() - book_pixbuf.get_height() - 1
        book_pixbuf.composite(pixbuf, translation_x, translation_y,
                              book_pixbuf.get_width(), book_pixbuf.get_height(),
                              translation_x, translation_y,
                              1.0, 1.0, GdkPixbuf.InterpType.NEAREST, 0xFF)

        return pixbuf

    def _book_activated(self, covers: thumbnail_list.ThumbnailGridView,
                        position: int) -> None:
        """Open the book whose cover is shown at <position>: Enter or a
        double click.  A cover among several picked out opens them all,
        as "Open" in the menu does and Enter in a file manager; a double
        click picks out its cover alone first, so it opens that one."""
        selected = self._covers.get_selected_positions()
        if position in selected and len(selected) > 1:
            self._open_books(False)
            return
        book = self.get_book_at_path(position)
        if book is None:
            return
        self._library.open_book([book])

    def _selection_changed(self, selection: Gtk.MultiSelection,
                           position: int, count: int) -> None:
        """Have the library's status line say what is selected now
        (LibraryView.update_info()).  One the reader selects ends
        select_open_book()'s.
        """
        if not self._selecting:
            self._open_book = None
        self._library.update_info(
            self._covers.get_selected_positions())

    def _remove_books_from_collection(self, *args: object) -> None:
        """Remove the currently selected books from the current collection,
        and thus also from the _BookArea.
        """
        collection = self._library.collection_area.get_current_collection()
        if collection is None or constants.is_listed(collection):
            # There is no one collection to take the books out of.
            return
        selected = self._selected_items()
        # The connection stays in transactional mode until it is told
        # otherwise, so a failure anywhere in here would leave every
        # later write waiting for a commit that never comes; the context
        # manager commits on the way out either way.
        try:
            with self._library.backend.transaction():
                for item in selected:
                    self._library.backend.remove_book_from_collection(
                        item.uid, collection)
                # The covers are those of every collection under this one
                # as well, so a book that is also filed in one of those is
                # still among them and keeps its cover.
                shown = self._library.backend.get_collection_by_id(collection)
                still_here = ({book.id for book in shown.get_books()}
                              if shown is not None else set())
                gone = [item for item in selected
                        if item.uid not in still_here]
                self._covers.remove_items(gone)
                for item in gone:
                    self._cache.invalidate(item.path)
        except sqlite3.Error as error:
            self._write_failed(error)
            return

        coll_name = self._library.backend.get_collection_name(collection)
        message = i18n.get_translation().ngettext(
                "Removed %(num)d book from '%(collection)s'.",
                "Removed %(num)d books from '%(collection)s'.",
                len(selected))
        self._library.tell(
            message % {'num': len(selected), 'collection': coll_name})

    def _remove_books_from_library(self, *args: object) -> None:
        """Remove the currently selected books from the library, and thus
        also from the _BookArea.
        """

        self.remove_from_library([item.uid for item in self._selected_items()])

    def remove_from_library(self, book_ids: Sequence[int]) -> None:
        """Remove the books with <book_ids> from the library, and those
        shown from the _BookArea, saying so over the covers."""
        wanted = set(book_ids)
        # As above: the mode has to be put back whatever happens, or the
        # library stops committing anything for the rest of the session.
        try:
            with self._library.backend.transaction():
                self._removing = True
                try:
                    for book in book_ids:
                        self._library.backend.remove_book(book)
                finally:
                    self._removing = False
                self.drop_books(wanted)
        except sqlite3.Error as error:
            self._write_failed(error)
            return

        msg = i18n.get_translation().ngettext(
            'Removed %d book from the library.',
            'Removed %d books from the library.',
            len(book_ids))
        self._library.tell(msg % len(book_ids))

    def _write_failed(self, error: sqlite3.Error) -> None:
        """Say that the library could not be changed.

        A library SQLite may only read - a read-only file, or one on a
        read-only share - refuses every write, and the error raised in
        a menu's or a drop's handler showed nowhere but in the log.
        """
        log.error('Could not change the library: %s', error)
        self._library.tell_error(library_backend.write_failure(error))

    def drop_books(self, book_ids: Collection[int]) -> None:
        """Take the covers of the books with <book_ids>, gone from the
        library, out of those shown."""
        gone = [item for item in self._each_item() if item.uid in book_ids]
        self._covers.remove_items(gone)
        for item in gone:
            self._cache.invalidate(item.path)

    def _selected_books(self) -> dict[int, str]:
        """The books selected, id to path, in the order they are shown."""
        return {item.uid: item.path for item in self._selected_items()}

    def _completely_remove_book(self, *args: object) -> None:
        """Remove the currently selected books from the library and the
        hard drive, once the reader has said yes: see trash_books()."""
        self.trash_books(self._selected_books())

    def trash_books(self, books: Mapping[int, str],
                    parent: Gtk.Window | None = None,
                    removed: Callable[[], None] | None = None) -> None:
        """Remove <books> (id to path) from the library and move their
        files to the trash, once the reader has said yes over <parent>,
        the main window unless one is given; <removed> is called once
        they have left the library.  The covers' menu asks it for the
        books selected, the duplicates window for those ticked.

        Where the trash will not take one of them, as GLib's will not
        from a folder bind-mounted from another partition without the
        mount option x-gvfs-trash, the question
        says so before anything is done, and asks to delete for good:
        the answer to that is never remembered.
        """
        if not books:
            return
        books = dict(books)
        if parent is None:
            parent = self._library.window
        permanently = any(tools.trash_refuses(path)
                          for path in books.values())
        if permanently:
            choice_dialog = message_dialog.MessageDialog(
                parent, buttons=Gtk.ButtonsType.NONE)
            self._library.main_window.file_actions \
                .add_delete_permanently_buttons(choice_dialog)
            choice_dialog.set_text(
                _('Remove books from the library?'),
                _('The selected books will be removed from the library. '
                  'Any in a folder with no trash is deleted permanently '
                  'and cannot be restored.'))
            choice_dialog.run_async(lambda response: self._remove_answered(
                Response.YES if response == Response.OK else Response.NO,
                permanently=True, books=books, parent=parent,
                removed=removed))
            return
        choice_dialog = message_dialog.MessageDialog(parent)
        choice_dialog.ask(message_dialog.Question.BOOKS_TO_TRASH)
        # These books are deleted from the disk, so Enter must not be
        # what does it.  They go to the trash, from where they can be
        # restored, so the button that does it is the suggested action
        # rather than the destructive red of deleting for good.
        choice_dialog.set_default_response(Response.NO)
        deletes = choice_dialog.get_widget_for_response(Response.YES)
        if deletes is not None:
            deletes.add_css_class('suggested-action')
        choice_dialog.set_should_remember_choice(
            message_dialog.RememberedDialog.LIBRARY_REMOVE_BOOK_FROM_DISK)
        choice_dialog.set_text(
            _('Remove books from the library?'),
            _('The selected books will be removed from the library and '
              'moved to the trash.')
        )
        choice_dialog.run_async(lambda response: self._remove_answered(
            response, books=books, parent=parent, removed=removed))

    def delete_permanently(self, *args: object) -> None:
        """Remove the selected books from the library and delete their
        files for good, once the reader has said yes: see delete_books().

        SHIFT+Delete, as in a file manager and the main window.
        """
        self.delete_books(self._selected_books())

    def delete_books(self, books: Mapping[int, str],
                     parent: Gtk.Window | None = None,
                     removed: Callable[[], None] | None = None) -> None:
        """Remove <books> (id to path) from the library and delete their
        files for good, once the reader has said yes over <parent>, the
        main window unless one is given; <removed> is called once
        they have left the library.

        The question is the main window's: Cancel is the default, and the
        answer is never remembered.
        """
        if not books:
            return
        books = dict(books)
        if parent is None:
            parent = self._library.window
        choice_dialog = message_dialog.MessageDialog(
            parent, buttons=Gtk.ButtonsType.NONE)
        self._library.main_window.file_actions \
            .add_delete_permanently_buttons(choice_dialog)
        paths = list(books.values())
        if len(paths) == 1:
            title = _('Delete "%s" permanently?') % os.path.basename(
                paths[0])
        else:
            title = i18n.get_translation().ngettext(
                'Delete %d book permanently?',
                'Delete %d books permanently?',
                len(paths)) % len(paths)
        choice_dialog.set_text(
            title, _('It does not go to the trash and cannot be restored.'))
        choice_dialog.run_async(lambda response: self._remove_answered(
            Response.YES if response == Response.OK else Response.NO,
            permanently=True, everything=True, books=books, parent=parent,
            removed=removed))

    def _remove_answered(self, response: int, permanently: bool = False,
                         everything: bool = False,
                         books: Mapping[int, str] | None = None,
                         parent: Gtk.Window | None = None,
                         removed: Callable[[], None] | None = None) -> None:
        """Delete the books asked about once the confirmation has come
        back: <books> (id to path), the selected ones unless given.

        <permanently> says the reader was asked to delete for good the
        books the trash will not take, and those are not offered to the
        trash first; with <everything>, every book is deleted for good.
        What else is asked is asked over <parent>, the main window
        unless one is given, and <removed> is called once the books have
        left the library.
        """
        # the user has told us they definitely want to delete the book
        if response == Response.YES:
            if books is None:
                books = self._selected_books()
            if parent is None:
                parent = self._library.window

            # The paths have to be read before the books go: removing
            # them from the library takes their rows with them.
            paths = list(books.values())
            # A RAR set goes with its first volume, the book listed:
            # the later ones are listed nowhere.
            volumes = {path: archive_tools.volume_set(path)
                       for path in paths}

            # Remove books from library
            self.remove_from_library(list(books))
            if removed is not None:
                removed()

            main_window = self._library.main_window
            open_book = main_window.filehandler.get_path_to_base()
            if sys.platform == 'win32' and open_book is not None \
                    and any(tools.same_path(open_book, path)
                            for path in paths):
                # Windows neither trashes nor deletes a file that is
                # open, and the extractor holds the open book's archive
                # open until every member is out, as the window's own
                # delete knows.
                main_window.filehandler.release_archive()
            file_actions = main_window.file_actions
            kept: list[str] = []
            if permanently:
                for_good = [path for path in paths
                            if everything or tools.trash_refuses(path)]
                deleted = file_actions.delete_files_permanently(
                    [volume for path in for_good for volume in volumes[path]],
                    parent=parent)
                kept = [path for path in for_good if path not in deleted]
                trashed = [path for path in paths if path not in for_good]
            else:
                trashed = paths

            # Into the trash.  A file that will not go - one on a file
            # system with no trash, inside a directory that cannot be
            # written to - was logged and nothing more, and the book had
            # left the library by then, so the reader was told the file
            # was gone while it was still there.  It is offered to be
            # deleted permanently instead, as the window's delete does.
            refused: dict[str, str] = {}
            for volume in [volume for path in trashed
                           for volume in volumes[path]]:
                try:
                    tools.move_to_trash(volume)
                except GLib.Error as error:
                    refused[volume] = error.message
                    log.error(_('! Could not remove %(file)s: %(error)s'),
                              {'file': volume, 'error': error.message})
            if not refused:
                self._books_deleted([path for path in paths
                                     if path not in kept], parent)
                return

            def answered(deleted: list[str]) -> None:
                # Counted by the books still there, which are their
                # first volumes.
                not_trashed = [path for path in trashed
                               if path in refused and path not in deleted]
                if not_trashed:
                    message = i18n.get_translation().ngettext(
                        '%d book could not be moved to the trash.',
                        '%d books could not be moved to the trash.',
                        len(not_trashed))
                    self._library.tell(message % len(not_trashed),
                                       error=True)
                self._books_deleted([path for path in paths
                                     if path not in kept + not_trashed],
                                    parent)

            file_actions.offer_to_delete_permanently(
                refused, answered, parent=parent)

    def _books_deleted(self, gone: "Sequence[str]",
                       parent: Gtk.Window) -> None:
        """Forget the books at <gone>, whose files have been deleted."""
        # A file that has been deleted can never be opened again, so
        # the recent files forget it, as they do after the window's
        # own delete.
        main_window = self._library.main_window
        for path in gone:
            main_window.uimanager.recent.remove_path(path)
            # And the thumbnails other programs share are taken out of
            # their store, as the window's delete takes them.
            thumbnail_tools.forget_shared(path)
        # The book on screen may be one of them, and whatever was
        # waiting to be written into it went with its file: closing
        # it is not to offer to write the archive back where it was
        # just deleted from.  The window's own delete forgets the
        # changes the same way.
        open_book = main_window.filehandler.get_path_to_base()
        if open_book is not None and any(
                tools.same_path(open_book, path) for path in gone):
            main_window.file_actions.forget_changes()
        self._offer_to_remove_bookmarks(gone, parent)

    def _offer_to_remove_bookmarks(self, paths: "Sequence[str]",
                                   parent: Gtk.Window) -> None:
        """Ask whether the bookmarks in the deleted books should go too.

        Asked rather than done, as the window's own delete asks: a
        bookmark is a page the reader marked, not a record MComix keeps
        of a file, and it is the same remembered prompt, so a reader who
        has answered it once is not asked again here.
        """
        store = bookmark_backend.BookmarksStore
        marked = [path for path in paths if store.bookmarks_for_path(path)]
        if not marked:
            return
        dialog = message_dialog.MessageDialog(parent)
        dialog.ask(message_dialog.Question.DELETED_BOOK_BOOKMARKS)
        dialog.set_should_remember_choice(
            message_dialog.RememberedDialog.REMOVE_BOOKMARKS_OF_DELETED_FILE)
        # Named rather than positional, so that a language whose
        # singular form covers 21 and 31 as well can carry the number
        # in it: a mapping leaves a format string that does not use the
        # key alone, where a bare %d would raise.
        message = i18n.get_translation().ngettext(
            'Remove the bookmarks in the deleted book?',
            'Remove the bookmarks in the %(count)d deleted books?',
            len(marked))
        dialog.set_text(message % {'count': len(marked)})
        dialog.set_default_response(Response.NO)

        def answered(response: int) -> None:
            if response == Response.YES:
                for path in marked:
                    store.remove_for_path(path)

        dialog.run_async(answered)

    def _copy_selected(self, *args: object) -> None:
        """Put the books selected on the clipboard, as files a file
        manager pastes and as their paths, and one book's cover with
        them."""
        selected = self._selected_items()
        if not selected:
            return
        # The cover as a pixbuf, which is what the clipboard takes; the
        # cell holds it as a texture.  _get_pixbuf() answers from the
        # cache, so this costs nothing that was not already paid.  Of
        # several books no one cover stands for all.
        pixbuf = (self._get_pixbuf(selected[0].uid) if len(selected) == 1
                  else None)
        self._library.main_window.clipboard.copy_files(
            [item.path for item in selected], pixbuf)

    def _show_selected_in_folder(self, *args: object) -> None:
        """Show the one book selected in the file manager, as the main
        window's "Open containing folder" shows the book being read."""
        selected = self._selected_items()
        if len(selected) == 1:
            self._library.main_window.file_actions.show_in_folder(
                selected[0].path, self._library.window)

    def rename_selected(self, *args: object) -> None:
        """Ask what to call the one book selected, and rename its file.

        The main window renames it, so that the book being read is
        reopened under its new name and what is recorded under the old
        one follows it, whether it is open or not.
        """
        selected = self._selected_items()
        if len(selected) != 1:
            return
        item = selected[0]
        self._library.main_window.file_actions.ask_to_rename_book(
            item.path, self._library.window)

    def _selected_paths(self) -> list[str]:
        """The paths of the books selected."""
        return [item.path for item in self._selected_items()]

    def _recent_paths(self) -> "Sequence[str]":
        """The paths of the files recently opened, for "Move to"."""
        return self._library.main_window.uimanager.recent.paths()

    def _move_selected_to(self, directory: str) -> None:
        """Move the books selected into <directory>, as the main
        window's "Move to" moves the book being read."""
        self._library.main_window.file_actions.move_books(
            self._selected_paths(), directory, self._library.window)

    def _book_path_changed(self, old_path: str, new_path: str) -> None:
        """Bound to the backend's book_moved: show the book that was at
        <old_path> at <new_path>, where its name now puts it, whichever
        window moved or renamed it."""
        if self._by_path is None:
            self._by_path = {}
            for item in self._each_item():
                self._by_path.setdefault(item.path, []).append(item)
        for item in self._by_path.get(old_path, []).copy():
            self._book_moved(item, new_path)

    def _covers_changed(self,
                        store: "Gio.ListStore[thumbnail_list.ThumbnailItem]",
                        position: int, removed: int, added: int) -> None:
        """Bound to the covers' items-changed: forget the covers by
        path once covers come or go.  One cover changed for itself
        (refresh_item()) leaves them, unless it is another cover in
        the place of the one there.  The ids of the books on show take
        the covers that come, and are forgotten when covers go."""
        if self._shown_ids is not None:
            if removed:
                self._shown_ids = None
            else:
                self._shown_ids.update(
                    cast(_BookItem, store.get_item(position + offset)).uid
                    for offset in range(added))
        if self._by_path is None:
            return
        if removed == added == 1:
            item = cast(_BookItem, store.get_item(position))
            if any(held is item for held in self._by_path.get(item.path, [])):
                return
        self._by_path = None

    def _book_moved(self, item: _BookItem, target: str) -> None:
        """Show <item>'s book, renamed or moved to <target>."""
        # The library moved its cover to the new name.
        self._cache.invalidate(item.path)
        if self._by_path is not None:
            held = self._by_path[item.path]
            held.remove(item)
            if not held:
                del self._by_path[item.path]
            self._by_path.setdefault(target, []).append(item)
        item.path = target
        self._covers.refresh_item(item)
        # Sorted by name, it may belong elsewhere now.  Once for all the
        # books of a move: sorted again for each, 1,500 books moved among
        # 8,000 on show took half a minute.
        if self._sort_due is None:
            self._sort_due = GLib.idle_add(self._sort_after_moves)

    def _sort_after_moves(self) -> bool:
        """Sort the covers again, and say again what is selected, once
        the books being moved are where they went (_book_moved())."""
        self._sort_due = None
        if not self._closed:
            self.set_sort_order()
            self._library.update_info(
                self._covers.get_selected_positions())
        return GLib.SOURCE_REMOVE

    def _middle_click(self, gesture: Gtk.GestureClick, n_press: int,
                      x: float, y: float) -> None:
        """Open the book under the pointer in an MComix of its own.

        The middle button means here what it means in the recent and
        bookmark menus: what it opens goes into a program of its own,
        leaving both the book being read and the library as they are.
        It acts on the cover under the pointer rather than on the
        selection, and leaves the selection alone, so a reader can send
        off one book without losing the several they had picked.
        """
        book = self._book_under(x, y)
        if book is None:
            return
        path = self._library.backend.get_book_path(book)
        if path is None:
            return
        process.launch_mcomix(path)

    def _control_double_click(self, gesture: Gtk.GestureClick,
                              n_press: int, x: float, y: float) -> None:
        """Open the book under the pointer as CTRL+Enter opens one:
        among its folder's books rather than among the covers shown.

        The press is claimed, so the covers do not open the book again
        among the covers shown.
        """
        if n_press != 2:
            return
        state = gesture.get_current_event_state() & (
            Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
            | Gdk.ModifierType.ALT_MASK)
        if state != Gdk.ModifierType.CONTROL_MASK:
            return
        book = self._book_under(x, y)
        if book is None:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._library.open_book([book],
                                among_shown=False)

    def _button_press(self, gesture: Gtk.GestureClick, n_press: int,
                      x: float, y: float) -> None:
        """Handle mouse button presses on the _BookArea."""
        position = self._covers.position_at(x, y)

        if position >= 0 \
                and position not in self._covers.get_selected_positions():
            # With the focus, which a right click leaves where it was:
            # Enter after the menu opened the book clicked before.
            self._covers.select_and_focus(position)

        self.popup_book_menu(gesture.get_widget() or self._covers, x, y)

    def popup_book_menu(self, over: "Gtk.Widget | None" = None,
                         x: float = 0, y: float = 0) -> None:
        """ Shows the book panel popup menu, pointing at (<x>, <y>) in
        <over>: where a click was made, or the corner of the panel for the
        menu key, which has no position. """

        selected = self._selected_items()
        books_selected = bool(selected)
        collection = self._library.collection_area.get_current_collection()
        is_listed = constants.is_listed(collection)

        for action in ('open', 'open-by-hand', 'remove-from-library',
                       'completely-remove', 'delete-permanently',
                       'properties'):
            self._set_sensitive(action, books_selected)
        # One statement for every book selected, all of them after CTRL+A.
        stats = self._library.backend.reading_statistics(
            item.uid for item in selected)
        self._set_sensitive('mark-read', stats.finished < stats.books)
        self._set_sensitive('mark-unread',
                            stats.started + stats.finished > 0)
        self.update_view_actions()
        # It looks among the books on show, whatever is selected.
        self._set_sensitive('find-duplicates',
                            any(True for _item in self._each_item()))
        # Only where a book selected could be written back: a PDF, a
        # RAR without rar, would only be counted as left alone.  Whether
        # it has PNG pages is found only by reading it.
        writable = any(archive_packer.can_write(archive_type)
                       for archive_type in {item.format for item in selected})
        self._set_sensitive('store-webp', writable)
        self._set_sensitive('shrink-pages', writable)
        self._set_sensitive('repack-zip', any(
            webp_books.can_repack(archive_type)
            for archive_type in {item.format for item in selected}))

        self._set_sensitive('cleanup', collection is not None)
        self._set_sensitive('remove-from-collection',
                            books_selected and not is_listed)
        self._set_sensitive('copy-to-clipboard', books_selected)
        self._set_sensitive('open-new-window', len(selected) == 1)
        self._set_sensitive('open-containing-folder', len(selected) == 1)
        self._set_sensitive('rename', len(selected) == 1)
        moves = (books_selected and collection is not None
                 and not is_listed)
        for action, enabled in (('add-to-collection', books_selected),
                                ('add-to-new-collection', books_selected),
                                ('move-to-collection', moves),
                                ('move-to-new-collection', moves)):
            self._set_sensitive(action, enabled)
        self._offer_collections(collection)
        self._move_to.update()
        self._offer_commands(selected[0].path if selected else None)
        if self._before_popup is not None:
            self._before_popup()

        widgets.popup_at(self._book_menu, over or self, x, y)

    def update_view_actions(self) -> None:
        """Grey what the library's bar offers where it cannot act now:
        Add while no collection is picked to add to, and the picks among
        the books on show that would find none."""
        collection = self._library.collection_area.get_current_collection()
        self._set_sensitive('add', collection is not None)
        shown = any(True for _item in self._each_item())
        self._set_sensitive('select-unreadable', shown)
        self._set_sensitive('select-no-pages', any(
            item.pages == 0 for item in self._each_item()))

    def _offer_collections(self, shown: int | None) -> None:
        """List in the two collection submenus every collection the books
        selected can go to: all but <shown> and "Recent", which reading
        fills and whose emptying would take a book filed there by hand
        out of the library.  In the sidebar's order, each under the names
        of those it sits in, and then a new one."""
        tree = self._library.backend.get_collection_tree()
        names: list[tuple[int, str]] = []

        def walk(under: int | None, path: tuple[str, ...]) -> None:
            for collection, name in tree.get(under, ()):
                if collection != constants.COLLECTION_RECENT:
                    if collection != shown:
                        names.append((collection,
                                      ' / '.join(path + (name,))))
                    walk(collection, path + (name,))

        walk(None, ())
        for menu, action in ((self._add_to_collection, 'add-to-collection'),
                             (self._move_to_collection,
                              'move-to-collection')):
            menu.remove_all()
            listed = Gio.Menu()
            for collection, label in names:
                listed.append_item(widgets.menu_item(
                    widgets.menu_label(label), 'books.' + action,
                    target=GLib.Variant('i', collection)))
            menu.append_section(None, listed)
            new = Gio.Menu()
            new.append_item(widgets.menu_item(
                _('New collection…'), 'books.%s' % action.replace(
                    '-to-', '-to-new-')))
            menu.append_section(None, new)

    def file_books(self, books: Sequence[int], collection: int,
                   move: bool) -> None:
        """Put <books> into <collection>; with <move>, take them out of
        the collection on show as well.

        Books taken from "All books" or "Bookmarks" are filed rather
        than moved, and so are books with no collection shown.
        """
        backend = self._library.backend
        shown_collection = \
            self._library.collection_area.get_current_collection()
        move_from = (shown_collection if move and shown_collection is not None
                     and not constants.is_listed(shown_collection)
                     else None)
        # Two writes a book: as transactions of their own, a few hundred
        # books held the window up for seconds.
        try:
            with backend.transaction():
                for book in books:
                    backend.add_book_to_collection(book, collection)
                    if move_from is not None:
                        backend.remove_book_from_collection(book, move_from)
        except sqlite3.Error as error:
            self._write_failed(error)
            return
        # The covers on show are those of every collection under this
        # one as well: books moved into one of those are still among
        # them, and so is a book that is also filed in one - the move
        # takes it out of this collection alone.
        if move_from is not None and not \
                backend.collection_is_within(collection, move_from):
            shown = backend.get_collection_by_id(move_from)
            still_here = ({book.id for book in shown.get_books()}
                          if shown is not None else set())
            self.remove_books(
                [book for book in books if book not in still_here])

    def _file(self, collection: int, move: bool) -> None:
        """Put the books selected into <collection>; with <move>, take
        them out of the collection on show, as dragging them there does."""
        self.file_books([item.uid for item in self._selected_items()],
                        collection, move)

    def _file_anew(self, move: bool) -> None:
        """Ask for a new collection and put the books selected into it,
        as _file() does: the books selected when the command is given."""
        books = [item.uid for item in self._selected_items()]
        area = self._library.collection_area

        def added(collection: int) -> None:
            self.file_books(books, collection, move)
            area.display_collections_kept()

        area.ask_new_collection(added)

    def _offer_commands(self, book: str | None) -> None:
        """Put the external commands in the menu, those that can run on
        <book> enabled.  Whether one can depends on which variables it
        uses, not on the book, so one of the books selected answers for
        them all."""
        for name in self._command_actions:
            self._popup_actions.remove_action(name)
        self._command_actions = []
        section = self._open_with_section
        if self._open_with_shown:
            section.remove(0)
            self._open_with_shown = False

        commands = openwith.OpenWithManager().get_commands()
        if all(command.is_separator() for command in commands):
            return

        def address(entry: Gio.MenuItem, position: int) -> None:
            command = commands[position]
            name = 'open-with-%d' % position
            action = Gio.SimpleAction.new(name, None)
            action.set_enabled(
                book is not None and command.can_run_on_book(book))
            action.connect('activate', self._run_command, command)
            self._popup_actions.add_action(action)
            self._command_actions.append(name)
            entry.set_action_and_target_value('books.' + name, None)

        submenu = Gio.Menu()
        openwith_menu.append_commands(submenu, commands, address)
        section.insert_submenu(0, _('Open with'), submenu)
        self._open_with_shown = True

    def _run_command(self, action: Gio.SimpleAction, parameter: None,
                     command: openwith.OpenWithCommand) -> None:
        """Run <command> once for each book selected."""
        for item in self._selected_items():
            command.execute_on_book(item.path, self._library.tell_error)

    def store_pages_as_webp(self, *args: object) -> None:
        """Offer to store the PNG pages of the selected books as WebP:
        see mcomix.webp_dialog.  The book the main window reads is left
        alone."""
        webp_dialog.offer(
            self._library.window,
            [item.path for item in self._selected_items()],
            self._stored_as_webp,
            open_book=self._library.main_window.filehandler.get_path_to_base,
            select=self._collect_faulty, chain=True)

    def repack_as_zip(self, *args: object) -> None:
        """Offer to write the selected books again as ZIP: see
        mcomix.webp_dialog.  The book the main window reads is left
        alone."""
        webp_dialog.offer(
            self._library.window,
            [item.path for item in self._selected_items()],
            self._stored_as_webp,
            open_book=self._library.main_window.filehandler.get_path_to_base,
            select=self._collect_faulty, repack=True, chain=True)

    def shrink_pages(self, *args: object) -> None:
        """Offer to shrink the pages of the selected books that are over
        a limit: see mcomix.shrink_dialog.  The book the main window
        reads is left alone."""
        books = [item.path for item in self._selected_items()]
        if not books:
            return
        shrink_dialog.ShrinkDialog(
            self._library.window, books, self._stored_as_webp,
            open_book=self._library.main_window.filehandler.get_path_to_base,
            select=self._collect_faulty)

    def find_duplicates(self, *args: object) -> None:
        """Look for copies among the books on show: see
        mcomix.library.duplicates_dialog."""
        books = {item.uid: item.path for item in self._each_item()}
        if not books:
            return
        duplicates_dialog.DuplicatesDialog(
            self._library.window, self._library.backend, books,
            open_book=lambda book: self._library.open_book([book]),
            select=self._select_paths, remove=self.remove_from_library,
            trash=self.trash_books, delete=self.delete_books,
            collected=lambda collection:
                self._library.collection_area.display_collections())

    def check_books(self, *args: object) -> None:
        """Read every file of each book on show, and list those that
        cannot be read in full: see the book_check_dialog module."""
        books = {item.uid: item.path for item in self._each_item()}
        if not books:
            return
        book_check_dialog.BookCheckDialog(self._library.window, books,
                                          select=self._select_paths)

    def _stored_as_webp(self, path: str,
                        converted: webp_books.Converted) -> None:
        """Bring what is kept by a page's name along to the pages of the
        book at <path>, renamed as <converted> says, and what is kept by
        the book's own path along to where it is now, where it was
        renamed."""
        if converted.moved_to is not None:
            file_actions.follow_book(path, converted.moved_to)
            path = converted.moved_to
        file_actions.follow_pages(path, converted.renamed)

    def show_properties(self, *args: object) -> None:
        """Describe the selected books, in a window of their own.

        A single book is shown with the cover the library has drawn for
        it, read again where the cache has let it go: the cache holds
        500 covers, and a full-width library at a small cover size asks
        for more than that, so the cover of the book picked out could be
        gone already, and the Properties showed none.
        """
        backend = self._library.backend
        books = [book for book in (backend.get_book_by_id(item.uid)
                                   for item in self._selected_items())
                 if book is not None]
        if not books:
            return
        cover = (self._cover_of(books[0], self._covers.device_scale)
                 if len(books) == 1 else None)
        root = self.get_root()
        book_properties.BookPropertiesDialog(
            root if isinstance(root, Gtk.Window) else None, backend, books,
            cover, self.get_scale_factor())

    def _clean_up(self, *args: object) -> None:
        """Take the books of the collection on show whose files have
        gone out of the library, as the collection's own menu does."""
        collection = self._library.collection_area.get_current_collection()
        if collection is None:
            return
        self._library.collection_area.clean_collection(
            None if collection == constants.COLLECTION_ALL else collection)

    def _select_all(self, *args: object) -> None:
        """Select every book on show."""
        self._covers.select_all()

    def _select_no_pages(self, *args: object) -> None:
        """Select the books on show the library found no picture in,
        such as an archive of videos added before such a book was
        refused, and nothing else."""
        self._covers.select_positions(
            position for position, item in enumerate(self._each_item())
            if item.pages == 0)

    def _select_paths(self, paths: list[str]) -> None:
        """Select the books on show at <paths>, and nothing else, and
        scroll to the first: among thousands of covers, the books
        selected were otherwise out of sight.  The library is shown
        first: the window could have given the pages their place back
        while a list of books stood open, and the covers selected out of
        sight came back unselected."""
        self._library.main_window.show_library()
        wanted = {os.path.abspath(path) for path in paths}
        positions = [position for position, item
                     in enumerate(self._each_item())
                     if os.path.abspath(item.path) in wanted]
        self._covers.select_positions(positions)
        if positions:
            self._covers.scroll_to(positions[0], Gtk.ListScrollFlags.FOCUS,
                                   None)

    def _collect_faulty(self, paths: list[str]) -> None:
        """Put the books at <paths> into the collection "Books with
        errors", made where there is none, show it, and select them
        there: a run over a large library leaves a few books to see to
        among thousands, which a selection alone kept only until the
        next click.  A book already in it stays there once."""
        backend = self._library.backend
        name = _('Books with errors')
        held = backend.get_collection_by_name(name)
        collection = held.id if held is not None \
            else backend.add_collection(name)
        if collection is None:
            # A library SQLite may only read, most likely.
            self._library.tell(
                _("Could not add a new collection called '%s'.") % name,
                error=True)
            return
        try:
            with backend.transaction():
                for path in paths:
                    book = backend.get_book_by_path(path)
                    if book is not None:
                        backend.add_book_to_collection(book.id, collection)
        except sqlite3.Error as error:
            self._write_failed(error)
            return
        self._library.show_collection(collection)
        self._select_paths(paths)

    def _select_absent(self, *args: object) -> None:
        """Select the books on show whose file is not where the library
        has it - deleted or moved outside MComix, or on a drive not
        connected - and nothing else.

        Each is looked for now, on the main thread, as Clean up looks:
        the faded covers are only those a worker has drawn so far.
        """
        self._covers.select_positions(
            position for position, item in enumerate(self._each_item())
            if not os.path.exists(item.path))

    def _set_sensitive(self, action: str, sensitive: bool) -> None:
        """ Enables the popup menu action <action> based on <sensitive>. """

        widgets.simple_action(self._popup_actions, action).set_enabled(sensitive)

    def _key_press(self, controller: Gtk.EventControllerKey,
                   keyval: int, keycode: int,
                   state: Gdk.ModifierType) -> bool:
        """Handle key presses on the _BookArea."""
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            if state & Gdk.ModifierType.SHIFT_MASK:
                self.delete_permanently()
            else:
                self._remove_books_from_collection()
            return Gdk.EVENT_STOP
        if state & Gdk.ModifierType.CONTROL_MASK \
                and Gdk.keyval_to_lower(keyval) == Gdk.KEY_c:
            self._copy_selected()
            return Gdk.EVENT_STOP
        # As a page is renamed in the main window, and with SHIFT as
        # the book is there: a cover has no pages to tell apart from it.
        if keyval == Gdk.KEY_F2 and not state & (
                Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            self.rename_selected()
            return Gdk.EVENT_STOP
        # CTRL+Enter opens the book as one opened by hand: Next and
        # Previous book walk its folder, not the covers shown.  CTRL and
        # a double click do the same, and a middle click does in an
        # MComix of its own.
        if state & Gdk.ModifierType.CONTROL_MASK \
                and not state & (Gdk.ModifierType.ALT_MASK
                                 | Gdk.ModifierType.SHIFT_MASK) \
                and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter,
                               Gdk.KEY_ISO_Enter):
            self._open_books(among_shown=False)
            return Gdk.EVENT_STOP
        # As the main window's Properties are reached.
        if state & Gdk.ModifierType.ALT_MASK \
                and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter,
                               Gdk.KEY_ISO_Enter):
            self.show_properties()
            return Gdk.EVENT_STOP
        # A GTK4 widget has no popup-menu signal, so the keys that
        # asked for a menu through it are heard here.
        if widgets.menu_key(keyval, state):
            self.popup_book_menu()
            return Gdk.EVENT_STOP
        # The keypad's arrows move a cover as the others do, as they
        # turn the page in the reader.
        arrow = {Gdk.KEY_KP_Left: Gdk.KEY_Left,
                 Gdk.KEY_KP_Right: Gdk.KEY_Right}.get(keyval, keyval)
        if state & Gdk.ModifierType.ALT_MASK \
                and arrow in (Gdk.KEY_Left, Gdk.KEY_Right):
            # Towards the start of the row is earlier, whichever side a
            # row starts on.
            earlier = Gdk.KEY_Right \
                if self.get_direction() == Gtk.TextDirection.RTL \
                else Gdk.KEY_Left
            if self._move_selected(-1 if arrow == earlier else 1):
                return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE


    def _move_selected(self, step: int) -> bool:
        """Move the selected books one place earlier (<step> -1) or
        later (1) in the order kept by hand: past the cover shown before
        the first of them, or after the last.  Says whether they moved."""
        selected = [item.uid for item in self._selected_items()]
        if not selected:
            return False
        shown = self.shown_ids()
        beside = shown.index(selected[0]) - 1 if step < 0 \
            else shown.index(selected[-1]) + 1
        if not 0 <= beside < len(shown):
            return False
        return self._place_books(selected, shown[beside])

    def _accepts_books(self, target: Gtk.DropTarget, drop: Gdk.Drop) -> bool:
        """Whether <drop> can be books of this library: only a drag
        that began in this MComix is.

        A file manager offers its files as text too, and a target that
        took that text would take the drop from the one above that adds
        the files to the library.
        """
        return drop.get_drag() is not None

    def _books_dropped(self, target: Gtk.DropTarget, value: str,
                       x: float, y: float) -> bool:
        """Place the books dragged from this area beside the cover they
        were dropped on, or last where they were dropped on none."""
        return self._place_books(self.dragged_books(value),
                                 self._book_under(x, y))

    def dragged_books(self, value: object) -> list[int]:
        """The books a drag of covers from this area names in <value>,
        by where they are shown, in that order; none where <value> is
        not such a drag.

        Each is looked up before any is moved or removed: taking one out
        moves every cover after it.
        """
        prefix = constants.LIBRARY_DRAG_BOOKS + ':'
        if not isinstance(value, str) or not value.startswith(prefix):
            return []
        try:
            positions = [int(position)
                         for position in value[len(prefix):].split(',')]
        except ValueError:
            return []
        return [book for book in map(self.get_book_at_path, positions)
                if book is not None]

    def _place_books(self, books: "Sequence[int]", beside: int | None) -> bool:
        """Put <books>, which are ids, beside the book <beside> in the
        order the collection on show is kept in by hand, and say whether
        anything moved.

        They go after <beside> when they come from before it and before
        it when they come from after, as a dragged entry takes the place
        of the one it is dropped on; with no <beside>, or one the
        collection does not itself hold, they go last.  Several keep the
        order they were shown in.  Nothing moves unless the covers are
        sorted by hand, and "All books" and "Recent" have no order to
        keep: only a collection does, for the books filed in it itself.
        """
        collection = self._library.collection_area.get_current_collection()
        if prefs['lib sort key'] != constants.SORT_HAND or collection is None:
            return False
        backend = self._library.backend
        # The whole collection, not the covers on show, which a filter
        # may have narrowed; turned round where the covers are, so that
        # "before" and "after" mean what the reader sees.
        descending = prefs['lib sort order'] == constants.SORT_DESCENDING
        order = backend.get_collection_order(collection)
        if descending:
            order.reverse()
        wanted = set(books)
        moved = [book for book in order if book in wanted]
        if not moved or beside in wanted:
            return False
        rest = [book for book in order if book not in wanted]
        if beside is None or beside not in rest:
            placed = rest + moved
        else:
            after = order.index(moved[0]) < order.index(beside)
            at = rest.index(beside) + (1 if after else 0)
            placed = rest[:at] + moved + rest[at:]
        if placed == order:
            return False
        if descending:
            placed.reverse()
        backend.set_collection_order(collection, placed)

        self._place(self._each_item(), collection)
        self.set_sort_order()
        # The selection is of positions, which now hold other covers.
        self._covers.select_positions(
            position for position, item in enumerate(self._each_item())
            if item.uid in wanted)
        return True

    def _drag_prepare(self, source: Gtk.DragSource, x: float,
                      y: float) -> "Gdk.ContentProvider | None":
        """Offer the books being dragged, as their files for a main
        window to open and, where there are collections to drag them to,
        as the positions of their covers.

        A drag that begins on a cover outside the selection is of that
        cover, which it selects, as a right click on it does: GTK
        selects a cover when the button is let go, so the cover a drag
        began on was left behind and the covers selected before it went
        in its place - or nothing, where none was.
        """
        under = self._covers.position_at(x, y)
        if under >= 0 and under not in self._covers.get_selected_positions():
            self._covers.select_only(under)
        positions = self._covers.get_selected_positions()
        if not positions:
            return None
        uris = '\n'.join(Gio.File.new_for_path(path).get_uri()
                         for path in self._selected_paths())
        files = Gdk.ContentProvider.new_for_bytes(
            constants.BOOKS_MIME_TYPE, GLib.Bytes.new(uris.encode('ascii')))
        return Gdk.ContentProvider.new_union([
            Gdk.ContentProvider.new_for_value(
                '%s:%s' % (constants.LIBRARY_DRAG_BOOKS,
                           ','.join(str(position) for position in positions))),
            files])

    def _drag_begin(self, source: Gtk.DragSource, drag: Gdk.Drag) -> None:
        """Create a cursor image for drag-n-drop from the library.

        This method relies on implementation details regarding PIL's
        drawing functions and default font to produce good looking results.
        If those are changed in a future release of PIL, this method might
        produce bad looking output (e.g. non-centered text).

        """
        self.drag = drag
        selected = self._selected_items()
        if not selected:
            return
        num_books = len(selected)
        book = selected[0].uid

        cover = self._library.backend.get_book_cover(book) \
            or image_tools.missing_image_icon(constants.MAX_LIBRARY_COVER_SIZE,
                                              constants.MAX_LIBRARY_COVER_SIZE)

        # At least a pixel each way: the cover of a page a pixel wide or
        # high halves to nothing, which cannot be scaled to.
        halved = cover.scale_simple(max(1, cover.get_width() // 2),
                                    max(1, cover.get_height() // 2),
                                    image_tools.scaling_quality_preference())
        assert halved is not None, 'the drag cursor could not be scaled'
        cover = image_tools.add_border(halved, 1, 0xFFFFFFFF)
        cover = image_tools.add_border(cover, 1)

        if num_books > 1:
            cover_width = cover.get_width()
            cover_height = cover.get_height()
            pointer = GdkPixbuf.Pixbuf.new(colorspace=GdkPixbuf.Colorspace.RGB,
                                           has_alpha=True, bits_per_sample=8,
                                           width=max(30, cover_width + 15),
                                           height=max(30, cover_height + 10))
            assert pointer is not None, 'the drag cursor could not be allocated'
            pointer.fill(0x00000000)
            cover.composite(pointer, 0, 0, cover_width, cover_height, 0, 0,
                            1, 1, image_tools.scaling_quality_preference(), 255)
            im = Image.new('RGBA', (30, 30), 0x00000000)
            draw = ImageDraw.Draw(im)
            draw.polygon(
                (8, 0, 20, 0, 28, 8, 28, 20, 20, 28, 8, 28, 0, 20, 0, 8),
                fill=(0, 0, 0), outline=(0, 0, 0))
            draw.polygon(
                (8, 1, 20, 1, 27, 8, 27, 20, 20, 27, 8, 27, 1, 20, 1, 8),
                fill=(128, 0, 0), outline=(255, 255, 255))
            text = str(num_books)
            draw.text((15 - (6 * len(text) // 2), 9), text,
                      fill=(255, 255, 255))
            circle = image_tools.pil_to_pixbuf(im)
            circle.composite(pointer, max(0, cover_width - 15),
                             max(0, cover_height - 20), 30, 30, max(0, cover_width - 15),
                             max(0, cover_height - 20), 1, 1,
                             image_tools.scaling_quality_preference(), 255)
        else:
            pointer = cover

        source.set_icon(image_tools.pixbuf_to_texture(pointer), -5, -5)

    def _drag_end(self, source: Gtk.DragSource, drag: Gdk.Drag,
                  delete_data: bool) -> None:
        self.drag = None



# vim: expandtab:sw=4:ts=4
