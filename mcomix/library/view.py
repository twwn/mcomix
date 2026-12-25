"""The library, as a view of the main window.

The library's covers take the place of the pages: while no book is
open, where the preference 'show library without book' asks for them,
and over a book being read when Library (CTRL+L) asks for them, until
Escape, CTRL+L again or a book opened gives the pages their place back
(MainWindow.update_library()).  Beside the covers the list of
collections shows while F9 or the covers' menu asks for it; over them
CTRL+F opens the search field, with the reading state to narrow them to
beside it.  What the library tells of the books selected, and of what it
is doing, is said in the main window's status bar.
"""

import functools
import os
import sqlite3
import weakref
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING

from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from mcomix import bookmark_backend
from mcomix import column_list
from mcomix import constants
from mcomix import file_actions
from mcomix import file_chooser_library_dialog
from mcomix import i18n
from mcomix import keybindings
from mcomix import log
from mcomix import page_marks
from mcomix import page_panel
from mcomix import page_rotations
from mcomix import reading_directions
from mcomix import status
from mcomix import theme
from mcomix import webp_dialog
from mcomix import widgets
from mcomix.i18n import _, pgettext
from mcomix.preferences import prefs
from mcomix.library import add_progress_dialog as library_add_progress_dialog
from mcomix.library import backend as library_backend
from mcomix.library import backend_types
from mcomix.library import book_area as library_book_area
from mcomix.library import collection_area as library_collection_area
from mcomix.library import folder_watcher
from mcomix.library import watchlist

if TYPE_CHECKING:
    from mcomix import main
    from mcomix import thumbnail_list

_CSS_CLASS = 'mcomix-library'
#: The class of the message over the covers.
_MESSAGE_CLASS = 'mcomix-library-message'

#: How long typing has to pause before the books shown follow it: a
#: query per keystroke would run on every letter of a word, over a
#: library of tens of thousands of books.  Enter still searches at once.
SEARCH_DELAY_MS = 300
#: How long a message over the covers stays, in seconds; an error stays
#: until it is closed.
MESSAGE_SECONDS = 5

#: The window's actions greyed while the library has the place of a
#: book's pages: what acts on the page out of sight, as under the
#: archive editor (page_panel.COVERED_GREYS), and what acts on the book
#: out of sight - its Properties and comments, Rename archive, Open
#: with, Open containing folder and Free up space - whose like the
#: covers' menu has for the books selected.  The File menu leaves Free
#: up space out while it is disabled (MainUI._HIDDEN_WHILE_DISABLED),
#: as for a book none of its commands applies to: its entries leave
#: themselves out the same way, and greyed it would open empty.
_MID_READ_GREYS = page_panel.COVERED_GREYS | frozenset((
    'properties', 'comments', 'rename_book', 'menu_open_with',
    'menu_open_with_popup', 'open_containing_folder',
    'open_containing_folder_popup', 'make_smaller'))
#: The key actions that do nothing then: the greyed entries', and the
#: keys that turn and scroll the page on screen.
_MID_READ_WAITS = (page_panel.COVERED_WAITS
                   | page_panel.keys_of(_MID_READ_GREYS))
#: The window's actions greyed while no book is open under the library:
#: the thumbnails', whose key F9 shows and hides the list of collections
#: there (take_action()), as the covers' "Collection list" says.
_NO_BOOK_GREYS = frozenset(('thumbnails',))
#: The window's zoom actions, which over the library step the covers'
#: size (take_action()), and their steps.
_ZOOM_STEPS = {'zoom_in': 1, 'zoom_out': -1, 'zoom_original': 0}


@functools.cache
def _paint_ground(display: Gdk.Display) -> None:
    """Give <display> the rules that paint the view as the covers'
    ground, in the colour scheme's colours of a view, and the search
    field and the message as lying on the covers - a solid ground,
    rounded, with a shadow, and room inside its revealer for that shadow
    - once: the provider stays with the display."""
    provider = Gtk.CssProvider()
    provider.load_from_string(
        '.%s { background-color: @view_bg_color; color: @view_fg_color; }'
        '.%s searchbar > revealer > box { margin: 0 8px 8px 8px;'
        ' border-radius: 0 0 8px 8px;'
        ' box-shadow: 0 2px 6px alpha(black, 0.35); }'
        '.%s .%s { margin: 8px 8px 16px 8px; padding: 4px 4px 4px 14px;'
        ' border-radius: 8px; background-color: @window_bg_color;'
        ' box-shadow: 0 2px 6px alpha(black, 0.35); }'
        % (_CSS_CLASS, _CSS_CLASS, _CSS_CLASS, _MESSAGE_CLASS))
    Gtk.StyleContext.add_provider_for_display(
        display, provider, theme.VIEW_COLOUR_PRIORITY)


class _ScanReport:

    """What the scans running have found, for the one message the
    status bar shows once the last of them is over."""

    def __init__(self) -> None:
        #: One sentence for each folder books were added from.
        self.added: list[str] = []
        #: The books that could not be added, from every folder.
        self.not_added: list[str] = []
        #: How many books were removed, gone from their folders.
        self.removed = 0
        #: Every folder walked, and those that could not be listed.
        self.folders: list[str] = []
        self.unread: list[str] = []
        #: Why the library could not be changed, where it could not.
        self.failed: str | None = None

    def message(self) -> str:
        """The message, empty where no scan walked anything."""
        if self.failed is not None:
            return self.failed
        parts = list(self.added)
        if self.not_added:
            parts.append(library_add_progress_dialog.not_added_message(
                self.not_added))
        if not parts and len(self.folders) == 1:
            parts.append(_("No new books found in folder '%s'.")
                         % self.folders[0])
        elif not parts and self.folders:
            parts.append(_('No new books found in the watched folders.'))
        if self.removed:
            parts.append(i18n.get_translation().ngettext(
                'Removed %d book from the library.',
                'Removed %d books from the library.',
                self.removed) % self.removed)
        parts.extend(_("Could not read folder '%s'.") % directory
                     for directory in self.unread)
        return ' '.join(parts)


class LibraryView(page_panel.PagePanel):

    """The library in the place of the pages: a panel over them
    (page_panel.PagePanel), which the window shows while no book is open
    and over a book on demand (MainWindow.update_library()).

    It owns the backend the areas in it read through: LibraryBackend()
    hands out the one connection there is.
    """

    toggled_by = 'library'

    def __init__(self, window: 'main.MainWindow') -> None:
        super().__init__(window)
        self.backend = library_backend.LibraryBackend()
        #: What the books shown hold in their name or path, as the
        #: search field says; None shows them all.
        self.filter_string: str | None = None
        #: The reading state the covers are narrowed to, beside the search.
        self.read_state = backend_types.ReadState.ANY
        #: The window's actions greyed and the key actions that wait
        #: while the view is shown: those of a book's pages while one is
        #: open under it, none otherwise (follow_book()).
        self.greys: frozenset[str] = frozenset()
        self.waits: frozenset[str] = frozenset()
        self._closed = False
        #: The status bar's line on the books selected or on show, and
        #: the hint a drag over the collections shows in its place.
        self._info = ''
        self._hint = ''
        #: The message over the covers (tell()), kept until the library
        #: is shown if it is not; whether it is an error, which stays
        #: until it is closed; and the timer that ends any other.
        self._message: str | None = None
        self._message_error = False
        self._message_timer = widgets.Timer(self._end_message)
        #: Whether the pointer is over the message, and whether the
        #: keyboard is in it: either holds it on the covers.
        self._message_hovered = False
        self._message_focused = False
        #: Whether the window shows the library, from opened() to
        #: closed(): it is still hidden as opened() runs.
        self._showing = False
        #: Whether the watched folders have been scanned and are
        #: watched: from the first showing of the library on.
        self._started = False
        #: Set while a search looks among every book because it was
        #: typed over "Recent", which it goes back to once it is over.
        self._searched_recent = False
        #: The name of the collection whose covers are drawn, for the
        #: window's title.
        self.shown_collection_name = ''

        # Whatever colour the pages' ground has, and whatever the theme
        # writes in.
        self.add_css_class(_CSS_CLASS)
        _paint_ground(self.get_display())

        self.book_area = library_book_area._BookArea(self)
        self.book_area.set_vexpand(True)
        self.book_area.set_hexpand(True)
        self.collection_area = library_collection_area._CollectionArea(self)

        # No line above the covers says which collection they are: the
        # list beside them does, where it is shown, the window's title,
        # and the covers' menu.
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                          vexpand=True, hexpand=True)
        content.append(self.book_area)
        self._empty = self._empty_library()
        content.append(self._empty)
        # The search field lies on the covers and moves none of them.
        # It is as wide as what it holds and centred over them: it hides
        # only the tops of two or three covers, whose titles stay in
        # sight, and sits on the axis of the view, half its width nearer
        # the first results than its end is.
        overlay = Gtk.Overlay(child=content, vexpand=True, hexpand=True)
        overlay.add_overlay(self._search_bar())
        # What the library did, and what it could not do, lies on the
        # covers too, centred at their bottom: where the pages' own
        # messages are, away from the search field, and seen in
        # fullscreen, where the status bar is hidden.  It moves nothing.
        overlay.add_overlay(self._message_bar())
        # What stands in the place of covers when the collection or the
        # search shows none, while the library holds books.
        overlay.add_overlay(self._no_covers_page())
        self.book_area.covers_store().connect(
            'items-changed', _covers_changed, weakref.ref(self))

        # Neither side is made narrower than it needs.  GtkOverlay places
        # the library over the pages at its minimum width first, and a
        # covers' side that may shrink counted for nothing in it: it was
        # measured at a width of 0, and GTK warned of it at each layout
        # ("Trying to measure GtkOverlay ... for width of 0").
        # The library's bar goes above the covers once its menus are
        # built (_library_bar()).
        self._side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._side.append(overlay)
        self._paned = Gtk.Paned(start_child=self.collection_area,
                                end_child=self._side,
                                resize_start_child=False,
                                shrink_start_child=False,
                                shrink_end_child=False)
        self._paned.set_position(prefs['library sidebar width'])
        self._paned.connect('notify::position', self._sidebar_resized)
        self.collection_area.set_visible(prefs['show library sidebar'])
        self.append(self._paned)

        # Which collection is on show, picked from the bar's menu, as
        # from the list beside them.
        self._pick = Gio.SimpleAction.new_stateful(
            'collection', GLib.VariantType.new('i'),
            GLib.Variant('i', constants.COLLECTION_ALL))
        self._pick.connect('change-state', self._collection_picked)
        self._sidebar = Gio.SimpleAction.new_stateful(
            'sidebar', None,
            GLib.Variant('b', prefs['show library sidebar']))
        self._sidebar.connect('change-state', self._sidebar_toggled)
        # The reading state, which the field over the covers holds while
        # it is open, is in the bar's menu too: it stays when the field
        # closes, and the menu shows it.
        self._read_state_action = Gio.SimpleAction.new_stateful(
            'read-state', GLib.VariantType.new('s'),
            GLib.Variant('s', self.read_state.value))
        self._read_state_action.connect('change-state',
                                        self._read_state_picked)
        # Escape's and CTRL+L's work over a book, for the mouse: in
        # fullscreen there is no menu bar or toolbar to give it.
        back = Gio.SimpleAction.new('back', None)
        back.connect('activate',
                     lambda _action, _param: self.main_window.leave_library())
        actions = Gio.SimpleActionGroup()
        for action in (self._pick, self._sidebar, self._read_state_action,
                       back):
            actions.add_action(action)
        self.insert_action_group('library', actions)
        self._collections = Gio.Menu()
        states = Gio.Menu()
        for label, state in self._read_states():
            states.append_item(widgets.menu_item(
                label, 'library.read-state',
                target=GLib.Variant('s', state.value)))
        self.book_area.run_before_popup(self._before_covers_menu)
        #: Whether Hide all has the window's bars put away, the library's
        #: with them (bars_hidden()).
        self._bars_hidden = False
        self._bar = self._library_bar(states)
        self._side.prepend(self._bar)

        self.backend.watchlist.files_found += self._follow_moved
        self.backend.watchlist.new_files_found += self._new_files_found
        self.backend.watchlist.scan_finished += self._scan_finished
        self.backend.book_added += self._book_came
        self.backend.books_removed += self._show_empty_or_covers
        #: The files of the scan reporting that _follow_moved() took for
        #: books moved there, which are not new.
        self._followed: set[str] = set()
        #: The files scans found that have the name and size of a book
        #: gone from its place, whether or not it could be told which
        #: book is where: moved, and nothing to make smaller as new.
        self._moved_here: set[str] = set()
        #: How many scans are walking the watch list right now.  The
        #: watch list dialog can start one while the one the library
        #: started with is still running, and the pointer goes back to
        #: normal when the last of them is over, not the first.
        self._scans_running = 0
        #: What the scans running have found so far, told in one message
        #: once the last of them is over.
        self._scan_report = _ScanReport()
        #: The windows of the batches being added, which close with the
        #: library.
        self._adding: set[
            library_add_progress_dialog._AddLibraryProgressDialog] = set()
        #: How many folders' books are being added, which can go on after
        #: the finish of the scan.
        self._scan_adding = 0
        #: The books added that are still to be made smaller
        #: ('added books smaller').
        self._to_make_smaller: list[str] = []
        #: Whether books of the library are being written again, by it or
        #: by a command of "Free up space" (hold_scans()).
        self._writing_books = False
        #: Whether a scan was asked for meanwhile, to run after it, and
        #: whether one was running as it began, which tells nothing.
        self._scan_wanted = False
        self._scan_stale = False
        #: Watches the watched folders, once the library has been shown.
        self._watcher = folder_watcher.FolderWatcher(self.scan_for_new_files)

    @property
    def main_window(self) -> 'main.MainWindow':
        """The window the library is shown in (held weakly, see
        PagePanel._window)."""
        return self._window

    @property
    def window(self) -> Gtk.Window:
        """The window the library's questions are asked over."""
        return self._window

    def _library_bar(self, states: Gio.Menu) -> Gtk.Widget:
        """The row above the covers with what acts on the library and on
        how its covers are shown, rather than on the books selected,
        which the covers' right-click menu holds: the list of
        collections' toggle, Add… and Watched folders… at its start, as
        a header bar starts with its add and open buttons; the search
        and a menu of how the covers are picked, sorted and drawn at its
        end, as a file manager keeps its search and view options in its
        toolbar.  The search field slides down from under it."""
        bar = Gtk.Box(spacing=6, margin_start=6, margin_end=6,
                      margin_top=4, margin_bottom=4)
        # Their actions are the covers' menu's, "books".
        bar.insert_action_group('books', self.book_area.actions)
        self._sidebar_toggle = Gtk.ToggleButton(
            label=_('Collection list'), action_name='library.sidebar',
            has_tooltip=True)
        self._sidebar_toggle.connect('query-tooltip', _key_tooltip,
                                     None, 'thumbnails')
        bar.append(self._sidebar_toggle)
        for label, action in ((_('_Add…'), 'books.add'),
                              (_('_Watched folders…'), 'books.watch-list')):
            button = Gtk.Button.new_with_mnemonic(label)
            button.set_action_name(action)
            bar.append(button)

        self._search_toggle = Gtk.ToggleButton(
            icon_name='system-search-symbolic', has_tooltip=True,
            halign=Gtk.Align.END, hexpand=True)
        widgets.name_for_screen_reader(self._search_toggle,
                                       _('Search the library'))
        self._search_toggle.connect('query-tooltip', _key_tooltip,
                                    _('Search the library'), 'search_library')
        self._search_toggle.connect('toggled', self._search_toggled)
        bar.append(self._search_toggle)

        menu = Gio.Menu()
        picks = Gio.Menu()
        picks.append_submenu(_('Collection'), self._collections)
        picks.append_submenu(_('Reading state'), states)
        menu.append_section(None, picks)
        menu.append_section(None, self.book_area.view_menu)
        # Its submenus open beside it, as every MComix menu's do
        # (widgets.context_menu()), but under the button, as a menu
        # button's popover does, and lined up with the button's end:
        # at the end of the bar, the start went past the window's edge.
        popover = Gtk.PopoverMenu.new_from_model_full(
            menu, Gtk.PopoverMenuFlags.NESTED)
        popover.set_halign(Gtk.Align.END)
        view = Gtk.MenuButton(icon_name='view-more-symbolic',
                              tooltip_text=_('View options'),
                              popover=popover)
        widgets.name_for_screen_reader(view, _('View options'))
        view.set_create_popup_func(_view_menu_asked, weakref.ref(self))
        bar.append(view)
        self._view_button = view
        return bar

    def bars_hidden(self, hidden: bool) -> None:
        """Hide all has put the window's bars away, or brought them
        back: the library's bar goes and comes with them."""
        self._bars_hidden = hidden
        self._show_bar()

    def _show_bar(self) -> None:
        """Show the library's bar while the library holds books, which
        the empty library's page offers Add… and Watched folders… in
        place of, and Hide all has not put the bars away."""
        self._bar.set_visible(self.backend.has_books()
                              and not self._bars_hidden)

    def _search_toggled(self, button: Gtk.ToggleButton) -> None:
        """The bar's search button: open the field with the keyboard in
        it, or close it, as Escape does."""
        if button.get_active() != self._search_box.get_search_mode():
            if button.get_active():
                self.search()
            else:
                self._search_box.set_search_mode(False)

    def _empty_library(self) -> Gtk.Widget:
        """What stands in the covers' place while the library holds no
        book, which is also what MComix shows first on its first start:
        a page in the form of GNOME's empty states, the program's icon, a
        title and where books come from, then Open, suggested, since the
        first wish is mostly to read a book, and the two ways books come
        into the library.  Files dropped on it are added, as on the
        covers."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER,
                      vexpand=True, hexpand=True, margin_start=12,
                      margin_end=12, margin_top=12, margin_bottom=12)
        box.append(Gtk.Image(icon_name='mcomix', pixel_size=96,
                             margin_bottom=12))
        box.append(Gtk.Label(label=_('The library is empty'), wrap=True,
                             justify=Gtk.Justification.CENTER,
                             css_classes=['title-1']))
        # Read books come in by themselves only while their last pages
        # are stored (_show_empty_or_covers()).
        self._read_books_come_in = Gtk.Label(
            label=_('Books you read are filed here, under Recent.'),
            wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=40)
        box.append(self._read_books_come_in)
        box.append(Gtk.Label(
            label=_('Add books and folders, or drop them here.'),
            wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=40))
        # The buttons go onto more lines where the place is narrower than
        # their row, rather than hold the page at the row's width, which
        # cut the lines above them at the window's edge.
        buttons = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, halign=Gtk.Align.CENTER,
            max_children_per_line=3, column_spacing=12, row_spacing=12,
            margin_top=12, homogeneous=False)
        # A context of its own: its access key has to be free beside Add
        # and Watched folders, which the File menu's Open is not in every
        # language.
        open_ = Gtk.Button.new_with_mnemonic(
            pgettext('library, empty', '_Open…'))
        open_.set_action_name('win.open')
        open_.add_css_class('suggested-action')
        buttons.append(open_)
        add = Gtk.Button.new_with_mnemonic(_('_Add…'))
        add.connect('clicked', lambda *args: file_chooser_library_dialog
                    .open_library_filechooser_dialog(self))
        buttons.append(add)
        watch = Gtk.Button.new_with_mnemonic(_('_Watched folders…'))
        watch.connect('clicked',
                      lambda *args: watchlist.WatchListDialog(self))
        buttons.append(watch)
        # The buttons take the keyboard, not the places the box holds
        # them in.
        child = buttons.get_first_child()
        while child is not None:
            child.set_focusable(False)
            child = child.get_next_sibling()
        box.append(buttons)
        # The whole place of the covers takes a drop, not the page alone,
        # and scrolls where the window is lower than the page, as
        # Adw.StatusPage does, rather than draw it over the status bar;
        # and sideways where the window is narrower than its widest
        # button, rather than hold the library wider than the window,
        # since the covers' side of the library is never made narrower
        # than it needs.
        face = Gtk.ScrolledWindow(
            child=box, vexpand=True, hexpand=True)
        files = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        files.connect('drop', self._files_dropped_on_the_empty_library)
        face.add_controller(files)
        # A right click offers the ways out the covers' menu starts with:
        # the page has no covers' menu, and is where a first start, or a
        # library opened over a book, lands.
        self._ways_out_menu = Gio.Menu()
        self._ways_out_popover = widgets.context_menu(self._ways_out_menu)
        click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click.connect('pressed', _ways_out_asked, weakref.ref(self))
        face.add_controller(click)
        return face

    def _no_covers_page(self) -> Gtk.Widget:
        """The page over the covers' place while they show none: an empty
        collection was a blank area, and so was a search that found
        nothing, with nothing to say whether the library had failed.
        Centred and as large as it is, so that a drop beside it reaches
        the covers; one on it adds the files as they would."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER,
                      margin_start=12, margin_end=12, visible=False)
        self._no_covers_title = Gtk.Label(
            wrap=True, justify=Gtk.Justification.CENTER,
            css_classes=['title-2'])
        box.append(self._no_covers_title)
        self._no_covers_line = Gtk.Label(
            label=_('Drag covers onto its name in the list, or drop files'
                    ' here.'),
            # One line where the place allows: at forty characters its
            # last word stood alone on a second.
            wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=60)
        box.append(self._no_covers_line)
        self._show_all_button = Gtk.Button.new_with_mnemonic(
            _('_Show all books'))
        self._show_all_button.set_halign(Gtk.Align.CENTER)
        self._show_all_button.connect('clicked', self._show_all_books)
        box.append(self._show_all_button)
        files = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        files.connect('drop', self._files_dropped_on_the_empty_library)
        box.add_controller(files)
        # A right click on it opens the covers' menu, as one beside it
        # does: it lies over their place.
        click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click.connect('pressed', _covers_menu_asked, weakref.ref(self))
        box.add_controller(click)
        self._no_covers = box
        return box

    def show_no_covers_page(self) -> None:
        """Show the page saying why no cover is shown, while the library
        holds books and the covers show none: what the search lets
        through, or else the collection; hide it otherwise."""
        empty = (self.backend.has_books()
                 and self.book_area.covers_store().get_n_items() == 0)
        self._no_covers.set_visible(empty)
        if not empty:
            return
        searching = (self.filter_string is not None
                     or self.read_state != backend_types.ReadState.ANY)
        self._no_covers_title.set_text(
            _('No books match') if searching
            else _('No books in this collection'))
        self._show_all_button.set_visible(searching)
        # The collections MComix keeps fill by themselves, and covers
        # dropped on them in the list go nowhere.
        self._no_covers_line.set_visible(
            not searching
            and not constants.is_built_in(
                self.collection_area.get_current_collection()))

    def _show_all_books(self, button: Gtk.Button) -> None:
        """Empty the search and pick every reading state."""
        self._search.set_text('')
        self._read_state_chooser.set_value(backend_types.ReadState.ANY)

    def _files_dropped_on_the_empty_library(
            self, target: Gtk.DropTarget, value: Gdk.FileList,
            x: float, y: float) -> bool:
        """Add the files dropped from a file manager, as a drop on the
        covers adds them: on the empty library, or on the page over a
        collection or a search that shows no cover."""
        return self.book_area._files_dropped(target, value, x, y)

    @staticmethod
    def _read_states() -> list[tuple[str, backend_types.ReadState]]:
        """The reading states the covers can be narrowed to, under the
        names the choice beside the search field and the covers' menu
        give them."""
        # Not "All books", which is the name of a collection.
        return [(pgettext('reading state', 'All'),
                 backend_types.ReadState.ANY),
                (_('Unread'), backend_types.ReadState.UNREAD),
                (_('Started'), backend_types.ReadState.STARTED),
                (_('Finished'), backend_types.ReadState.FINISHED)]

    def _message_bar(self) -> Gtk.Revealer:
        """The message over the covers (tell()): its text, as wide as it
        is up to sixty characters and wrapped beyond, and a button that
        closes it.  The text can be selected and copied - it names the
        books and folders that could not be added - and the message
        stays while the pointer is over it or the keyboard in it, as a
        libadwaita toast does, so that it does not go mid-selection."""
        self._message_label = Gtk.Label(
            wrap=True, max_width_chars=60, xalign=0,
            wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True)
        close = Gtk.Button.new_from_icon_name('window-close-symbolic')
        close.add_css_class('flat')
        close.add_css_class('circular')
        close.set_valign(Gtk.Align.CENTER)
        close.set_tooltip_text(_('Close'))
        widgets.name_for_screen_reader(close, _('Close'))
        close.connect('clicked', lambda _button: self._end_message())
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.add_css_class(_MESSAGE_CLASS)
        box.append(self._message_label)
        box.append(close)
        hover = Gtk.EventControllerMotion()
        hover.connect('enter', self._message_hover, True)
        hover.connect('leave', self._message_hover, False)
        box.add_controller(hover)
        focus = Gtk.EventControllerFocus()
        focus.connect('enter', self._message_focus, True)
        focus.connect('leave', self._message_focus, False)
        box.add_controller(focus)
        self._message_revealer = Gtk.Revealer(
            child=box, halign=Gtk.Align.CENTER, valign=Gtk.Align.END,
            transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        # Hidden while closed, so that it takes no click meant for the
        # covers under it.
        self._message_revealer.set_visible(False)
        self._message_revealer.connect(
            'notify::child-revealed', self._message_slid)
        return self._message_revealer

    def _search_bar(self) -> Gtk.SearchBar:
        """The search field, the reading state and a close button, centred
        over the top of the covers: shown by CTRL+F, or by typing over the covers, which
        starts the search with what is typed; gone with Escape.  Keys
        with Ctrl or Alt, the function keys, Escape, Enter and the arrows
        keep their meaning over the covers."""
        self._search = Gtk.SearchEntry(
            search_delay=SEARCH_DELAY_MS,
            placeholder_text=_('Search the library'))
        # What backend_types.py's filter does: every word, anywhere in
        # the name or the path.  "The specified text string" read as one
        # string matched whole.
        self._search.set_tooltip_text(
            _('Shows the books whose name or path contains every word '
              'typed, whatever the case.'))
        self._search.connect('search-changed', self._search_changed)
        self._search.connect('activate', self._search_changed)
        #: Which books the covers show by how far they were read; it
        #: holds together with the search and across collections.
        self._read_state_chooser = widgets.Chooser(
            self._read_states(), backend_types.ReadState.ANY)
        self._read_state_chooser.connect_changed(self._read_state_chosen)
        # The bar's own close button sits in the end of a centre box
        # whose start is kept as wide to centre the field: across the
        # view that centred it, but a bar as wide as what it holds was
        # left with an empty patch before the field.  This one sits in
        # the row, which has the same room on either side.
        close = Gtk.Button(icon_name='window-close-symbolic',
                           tooltip_text=_('Close'), valign=Gtk.Align.CENTER,
                           css_classes=['flat', 'circular'])
        widgets.name_for_screen_reader(close, _('Close'))
        close.connect('clicked',
                      lambda _button: self._search_box.set_search_mode(False))
        box = Gtk.Box(spacing=6)
        box.append(self._search)
        box.append(self._read_state_chooser)
        box.append(close)
        self._search_box = Gtk.SearchBar(child=box, show_close_button=False,
                                         halign=Gtk.Align.CENTER,
                                         valign=Gtk.Align.START,
                                         key_capture_widget=self.book_area)
        self._search_box.connect_entry(self._search)
        self._search_box.connect('notify::search-mode-enabled',
                                 self._search_mode_changed)
        return self._search_box

    def collection_drawn(self, name: str) -> None:
        """The covers of the collection <name> are drawn: the window's
        title names it while the library is shown."""
        self.shown_collection_name = name
        # Add adds to the collection picked; the picks look among its books.
        self.book_area.update_view_actions()
        if self._showing:
            self.main_window.update_title()

    # The view as a panel of the window.

    def opened(self) -> None:
        """The window is about to show the library: the collection
        picked, as the library holds it now.  The first showing scans
        the watched folders, where the preference asks for it, and
        watches them from then on."""
        self._showing = True
        self.follow_book()
        self._show_empty_or_covers()
        self.collection_area.display_collections()
        self._say(self._info)
        self._show_message()
        if not self._started:
            self._started = True
            self.watch_folders()
            if prefs['scan for new books on library startup']:
                self.scan_for_new_files()

    def covers_changed(self) -> None:
        """A preference or an enhancement the covers are drawn with has
        changed: draw them anew, at once if the library is shown, or
        else when it next is - the Enhance card's sliders, moved over
        the pages, would draw every cover anew at each step."""
        if self._showing:
            self.book_area.load_covers()
        else:
            self.book_area.forget_covers()

    def closed(self) -> None:
        """The pages have their place back, and the status bar tells of
        them again.  A message on show, an error too, has been seen, and
        goes."""
        self._showing = False
        if self._message_revealer.get_visible():
            self._end_message()
        self._hint = ''
        self.main_window.statusbar.let_go_message()

    def keyboard_back(self) -> None:
        """Give the covers the keyboard back, the selection as it is."""
        if self.book_area.get_visible():
            self.book_area.focus_covers()
        else:
            self.take_keyboard()

    def take_keyboard(self) -> None:
        """Select the book just closed, not the first, and give the
        keyboard to the covers once they are laid out, if the library
        still shows them then and no text field has it.

        Shown at start or once a book closes, the covers had no focus,
        and the keys that move among them were the window's, which
        turned pages there were not.  Given it before they are laid
        out, they are made three times as slowly: see
        ThumbnailGridView.when_laid_out().
        """
        if not self.book_area.get_visible():
            # No covers to lay out: the buttons of the empty library.
            self._empty.child_focus(Gtk.DirectionType.TAB_FORWARD)
            return
        self.book_area.select_open_book()
        self.book_area.when_laid_out(self._take_keyboard)

    def _take_keyboard(self) -> None:
        if (self.get_visible() and self.book_area.get_visible()
                and not isinstance(self.main_window.get_focus(), Gtk.Text)):
            self.book_area.take_keyboard()

    def follow_book(self) -> None:
        """Grey the window's actions on the pages and let their keys
        wait while a book lies under the library, and neither while none
        does: Back and Forward then open the books gone through.  The
        thumbnails' item is greyed either way."""
        loaded = self.main_window.filehandler.file_loaded
        self.greys = _MID_READ_GREYS if loaded else _NO_BOOK_GREYS
        self.waits = _MID_READ_WAITS if loaded else frozenset()

    def take_action(self, action: str | None) -> bool:
        """F9, the window's key for the sidebar of thumbnails, which the
        library hides, shows and hides the list of collections instead.
        The zoom keys, and View > Zoom, size the covers rather than the
        pages out of sight.
        Close, CTRL+W, over a book gives the pages their place back as
        Escape does, rather than close the book out of sight under the
        covers."""
        if action == 'thumbnails':
            self._sidebar.change_state(
                GLib.Variant('b', not self.collection_area.get_visible()))
            return True
        if action == 'close' and self.main_window.filehandler.file_loaded:
            self.main_window.leave_library()
            return True
        if action in _ZOOM_STEPS:
            self.book_area.zoom_covers(_ZOOM_STEPS[action])
            return True
        return False

    def _key_left(self, controller: Gtk.EventControllerKey, keyval: int,
                  keycode: int, state: Gdk.ModifierType) -> bool:
        """Escape, over a book, gives the pages their place back."""
        if (keyval == Gdk.KEY_Escape
                and not state & Gtk.accelerator_get_default_mod_mask()
                and self.main_window.filehandler.file_loaded):
            self.main_window.leave_library()
            return Gdk.EVENT_STOP
        return super()._key_left(controller, keyval, keycode, state)

    # Collections.

    def _sidebar_toggled(self, action: Gio.SimpleAction,
                         value: GLib.Variant) -> None:
        shown = value.get_boolean()
        action.set_state(value)
        prefs['show library sidebar'] = shown
        self.collection_area.set_visible(shown)

    def _sidebar_resized(self, paned: Gtk.Paned, _param: object) -> None:
        if self.collection_area.get_visible() and paned.get_position() > 0:
            prefs['library sidebar width'] = paned.get_position()

    def _key_over_covers(self, name: str) -> str | None:
        """The first key of the binding <name> that works over the
        covers, where a plain letter is search text: F11 for fullscreen
        and CTRL+M for Hide all, where F and I come first."""
        manager = keybindings.keybinding_manager(self.main_window)
        modifiers = (Gtk.accelerator_get_default_mod_mask()
                     & ~Gdk.ModifierType.SHIFT_MASK)
        for keyval, held in manager.get_bindings_for_action(name):
            if held & modifiers or not Gdk.keyval_to_unicode(keyval):
                return Gtk.accelerator_name(keyval, held)
        return None

    def _ways_out(self) -> list[Gio.MenuItem]:
        """The way back to the book under the library, out of fullscreen
        and out of Hide all, while each applies.  Over the covers a letter
        is search text, so the F and I keys do neither, and in fullscreen
        with the bars put away the mouse had no other way.  Each shows a
        key that works there (_key_over_covers()).  Hide all is the
        window's toggle, ticked, without the letter of its menu item,
        which Open in a new window has here, nor one of its own: the
        covers' menu has more items than letters to give them."""
        window = self.main_window
        actions = window.uimanager.actions
        items = []
        if window.filehandler.file_loaded:
            items.append(widgets.menu_item(
                pgettext('Library covers menu', '_Back to the book'),
                'library.back', 'Escape'))
        if window.is_fullscreen():
            items.append(widgets.menu_item(
                pgettext('Library covers menu', 'Leave _fullscreen'),
                actions.detailed('leave_fullscreen')[0],
                self._key_over_covers('fullscreen')))
        if window.actiongroup.get_action('hide_all').get_active():
            items.append(widgets.menu_item(
                _('Hide all'), actions.detailed('hide_all')[0],
                self._key_over_covers('hide_all')))
        return items

    def _before_covers_menu(self) -> None:
        """Offer first in the covers' menu the ways out the page menu
        has, while each applies (_ways_out())."""
        self.book_area.offer_first(self._ways_out())

    def _list_collections(self) -> None:
        """Offer in the bar's menu every collection the library has now,
        the one shown ticked."""
        self._collections.remove_all()
        entries = list(library_collection_area.built_in_collections())
        for collection in self.backend.get_all_collections():
            if constants.is_built_in(collection):
                # "Recent" is a collection of the database's too.
                continue
            name = self.backend.get_collection_name(collection)
            if name is not None:
                entries.append((name, collection))
        for label, collection in entries:
            # A menu reads an underscore as the mark of an access key;
            # one in a collection's name is doubled to stay itself.
            item = Gio.MenuItem.new(label.replace('_', '__'), None)
            item.set_action_and_target_value(
                'library.collection', GLib.Variant('i', collection))
            self._collections.append_item(item)
        current = self.collection_area.get_current_collection()
        if current is not None:
            self._pick.set_state(GLib.Variant('i', current))

    def _collection_picked(self, action: Gio.SimpleAction,
                           value: GLib.Variant) -> None:
        action.set_state(value)
        # Picked by the reader, it is no longer the search's to leave.
        self._searched_recent = False
        self.show_collection(value.get_int32())

    def show_collection(self, collection: int) -> None:
        """Select <collection> in the list and show its covers."""
        prefs['last library collection'] = collection
        self.collection_area.display_collections()

    # Searching.

    def search(self) -> None:
        """Open the search field, or go back to it, with the keyboard."""
        self._search_box.set_search_mode(True)
        self._search.grab_focus()

    def search_has_focus(self) -> bool:
        """Whether the keyboard is on the search field."""
        focus = self.main_window.get_focus()
        return focus is not None and (focus is self._search
                                      or focus.is_ancestor(self._search))

    def _search_changed(self, entry: Gtk.SearchEntry) -> None:
        if self._closed:
            # Typed as the window closed, the search came after it.
            return
        text = entry.get_text() or None
        if text != self.filter_string:
            self.filter_string = text
            self._filter_books()

    def _read_state_chosen(
            self, chooser: 'widgets.Chooser[backend_types.ReadState]') -> None:
        """Show only the books in the reading state picked, among those
        the search lets through."""
        if chooser.get_value() == self.read_state:
            return
        self.read_state = chooser.get_value()
        self._read_state_action.set_state(
            GLib.Variant('s', self.read_state.value))
        self._filter_books()

    def _read_state_picked(self, action: Gio.SimpleAction,
                           value: GLib.Variant) -> None:
        """A reading state picked in the covers' menu: the choice beside
        the search field takes it, and the covers follow."""
        self._read_state_chooser.set_value(
            backend_types.ReadState(value.get_string()))

    def _filter_books(self) -> None:
        """Show the books of the collection whose name or path holds the
        search's text, in the reading state picked.  Typed over "Recent",
        the search looks among every book, which it shows until it is
        over: those last read are a few."""
        current = self.collection_area.get_current_collection()
        searching = (self.filter_string is not None
                     or self.read_state != backend_types.ReadState.ANY)
        if searching and current == constants.COLLECTION_RECENT:
            self._searched_recent = True
            self.show_collection(constants.COLLECTION_ALL)
            return
        if not searching and self._searched_recent:
            self._searched_recent = False
            if current == constants.COLLECTION_ALL:
                self.show_collection(constants.COLLECTION_RECENT)
                return
        GLib.idle_add(self.book_area.display_covers, current)

    def _search_mode_changed(self, bar: Gtk.SearchBar,
                             _param: object) -> None:
        """Closed - by Escape or its button - the search lets go of its
        text, and the covers have the keyboard again.  The reading state
        stays, in every collection, as the covers' menu shows it: a
        reader who wants the unread books alone wants them after a
        search too."""
        self._search_toggle.set_active(bar.get_search_mode())
        if bar.get_search_mode():
            return
        # The field's text, or its close button, held the keyboard.
        focus = self.main_window.get_focus()
        refocus = focus is None or focus.is_ancestor(bar)
        # The text is gone already: the bar empties the field connected
        # to it before it says the search mode changed, and the field
        # emptied says so at once (_search_changed()), so the covers
        # are drawn anew only where the text held any back.
        if refocus and self.book_area.get_visible():
            self.book_area.focus_covers()
        elif refocus:
            self._empty.child_focus(Gtk.DirectionType.TAB_FORWARD)

    # What the status bar says.

    def update_info(self, selected: Sequence[int]) -> None:
        """Say what the books <selected> in the covers are, or, with none
        selected, what has been read of the books on show, unless a drag
        shows its hint there."""
        self._info = ' · '.join(
            part for part in self._describe(selected) if part)
        if not self._hint:
            self._say(self._info)

    def _describe(self, selected: Sequence[int]) -> list[str]:
        ngettext = i18n.get_translation().ngettext
        if not selected:
            # Upstream feature request 46.
            stats = self.backend.reading_statistics(
                self.book_area.shown_ids())
            return [ngettext('%d book', '%d books', stats.books) % stats.books,
                    stats.started_and_finished(),
                    stats.pages_and_last_read()]
        ids = [book_id for book_id in map(self.book_area.get_book_at_path,
                                          selected) if book_id is not None]
        books = self.backend.get_books_by_ids(ids)
        if len(selected) > 1:
            return [ngettext('%d book', '%d books', len(books)) % len(books),
                    ', '.join(backend_types.pages_and_size(books)),
                    self.backend.reading_statistics(ids)
                    .started_and_finished()]
        if not books:
            return []
        book, = books
        pages, last_page = book.pages, book.get_last_read_page()
        last_date = book.get_last_read_date()
        details = []
        if last_page is not None and pages is not None and last_page != pages:
            details.append(status.page_of_total([last_page], pages))
        elif pages is not None:
            details.append(ngettext('%d page', '%d pages', pages) % pages)
        if book.size is not None:
            details.append(GLib.format_size(book.size))
        if (pages is not None and last_page == pages
                and last_date is not None):
            details.append(_('Finished reading on %(date)s, %(time)s') % {
                'date': last_date.strftime('%x'),
                'time': last_date.strftime('%X')})
        return [i18n.to_unicode(book.name), ', '.join(details),
                i18n.to_unicode(os.path.dirname(book.path))]

    def set_status_message(self, hint: str) -> None:
        """Show <hint>, what a drag over the collections would do, in the
        status bar in place of the line on the books; an empty one gives
        the line back."""
        self._hint = i18n.to_unicode(hint)
        self._say(self._hint or self._info)

    def tell(self, message: str, error: bool = False) -> None:
        """Say <message>, what the library did, over the covers, in place
        of the message before: for MESSAGE_SECONDS, or, for an <error>,
        what it could not do, until it is closed or the library is left.
        Said while the pages have their place, by a watched folder's
        scan, say, it waits for the library to be shown."""
        self._message = i18n.to_unicode(message)
        self._message_error = error
        self._show_message()

    def tell_error(self, message: str) -> None:
        """Say <message>, what the library could not do, over the covers
        until it is closed (tell())."""
        self.tell(message, error=True)

    def write(self, change: Callable[[], object]) -> bool:
        """Run <change>, which writes to the library, as one
        transaction, and say whether SQLite took it; where it did not,
        the reader has been told (write_failed())."""
        try:
            with self.backend.transaction():
                change()
        except sqlite3.Error as error:
            self.write_failed(error)
            return False
        return True

    def write_failed(self, error: sqlite3.Error) -> None:
        """Say that the library could not be changed.

        A library SQLite may only read - a read-only file, or one on a
        read-only share - refuses every write, and the error raised in
        a menu's or a drop's handler showed nowhere but in the log.
        """
        log.error('Could not change the library: %s', error)
        self.tell_error(library_backend.write_failure(error))

    def _show_message(self) -> None:
        if not self._showing or self._message is None:
            return
        self._message_label.set_text(self._message)
        self._message_revealer.set_visible(True)
        self._message_revealer.set_reveal_child(True)
        self._time_message()

    def _time_message(self) -> None:
        """Take the message away MESSAGE_SECONDS from now, unless it says
        what could not be done, or the pointer or the keyboard is in it,
        which hold it until they leave."""
        self._message_timer.stop()
        if self._message is not None and not self._message_error \
                and not self._message_hovered and not self._message_focused:
            self._message_timer.start(MESSAGE_SECONDS * 1000)

    def _message_hover(self, controller: Gtk.EventControllerMotion,
                       *args: object) -> None:
        """The pointer came over the message or left it, the last
        argument says which."""
        self._message_hovered = bool(args[-1])
        self._time_message()

    def _message_focus(self, controller: Gtk.EventControllerFocus,
                       entered: bool) -> None:
        """The keyboard came into the message or left it."""
        self._message_focused = entered
        self._time_message()

    def _end_message(self) -> None:
        """Take the message off the covers: it slides away."""
        self._message_timer.stop()
        self._message = None
        self._message_revealer.set_reveal_child(False)
        if not self._showing:
            self._message_revealer.set_visible(False)

    def _message_slid(self, revealer: Gtk.Revealer,
                      _pspec: GObject.ParamSpec) -> None:
        """Hide the message once it has slid away, so that it takes no
        click meant for the covers under it."""
        if not revealer.get_child_revealed() \
                and not revealer.get_reveal_child():
            revealer.set_visible(False)

    def _say(self, text: str) -> None:
        if self._showing:
            self.main_window.statusbar.hold_message(text)

    def set_busy(self, busy: bool) -> None:
        """Show the wait pointer over the library, or stop."""
        self.set_cursor(Gdk.Cursor.new_from_name('wait', None)
                        if busy else None)

    # Books in and out.

    def _book_came(self, book: backend_types._Book) -> None:
        """Bound to the backend's book_added: the first book in, from
        wherever it came, has the covers take the place of the line
        saying the library holds none."""
        if not self.book_area.get_visible():
            self._show_empty_or_covers()

    def _show_empty_or_covers(self) -> None:
        """Show the covers while the library holds books, and the line
        saying it holds none otherwise; bound to the backend's
        books_removed too, for the last book gone."""
        books = self.backend.has_books()
        self.book_area.set_visible(books)
        self._empty.set_visible(not books)
        self._show_bar()
        self._read_books_come_in.set_visible(
            bool(prefs['store recent file info']))

    def open_book(self, books: Sequence[int],
                  among_shown: bool = True) -> None:
        """Open the books whose ids are in <books>: one among the books
        shown, which Next and Previous book then walk, or among its
        folder's unless <among_shown>; several as one book of their
        pages, in the order given."""
        # get_book_path() answers None for a book that is no longer in
        # the library, which is nothing to hand the file handler.
        paths = [path for path in map(self.backend.get_book_path, books)
                 if path is not None]
        handler = self.main_window.filehandler
        if len(paths) > 1:
            handler.open_file(paths)
        elif paths:
            handler.open_file(
                paths[0],
                listed=self.book_area.shown_paths() if among_shown else None)

    def add_books(self, paths: Sequence[str],
                  collection: int | None = None,
                  done: Callable[[int, list[str]], object] | None = None
                  ) -> None:
        """Start adding the books at <paths> to the library, and filing
        them in <collection>.  Once that is over, <done> is called with
        how many were added, and which of <paths> could not be.

        None files them in no collection, and so do the collections a
        book is not filed in by hand: "All books", which holds every
        book anyway, "Recent", which holds the books that have been
        read, "Bookmarks", which holds those a bookmark is in, and the
        Folders section's folders, which hold the books inside them.
        """
        if constants.is_built_in(collection):
            collection = None

        def over(added: int, not_added: list[str]) -> None:
            self._adding.discard(dialog)
            if prefs['added books smaller']:
                self._to_make_smaller.extend(
                    filter(self._is_to_be_made_smaller, dialog.newly_held))
            if done is not None:
                done(added, not_added)
            self._make_added_smaller()

        dialog = library_add_progress_dialog._AddLibraryProgressDialog(
            self, paths, collection, over)
        self._adding.add(dialog)

    def _is_to_be_made_smaller(self, path: str) -> bool:
        """Whether the book at <path>, just added, is an archive the
        steps ticked in Preferences can write, and not one the library
        held already whose file moved here: one of its name and size
        whose file is missing, or was before the scan took it out."""
        if path in self._moved_here:
            self._moved_here.discard(path)
            return False
        book = self.backend.get_book_by_path(path)
        return book is not None \
            and webp_dialog.steps_for_added_books().take(book.format) \
            and not self.backend.books_missing_named(book.name, book.size)

    def _make_added_smaller(self) -> None:
        """Make the books added smaller, once no scan is running and
        nothing is being added: a scan of several folders ends in one
        run, not one for each."""
        if self._writing_books or self._scans_running or self._adding \
                or not self._to_make_smaller:
            return
        books, self._to_make_smaller = self._to_make_smaller, []
        self.hold_scans()
        self.book_area.make_added_smaller(books, self.release_scans)

    def hold_scans(self) -> None:
        """Books of the library are about to be written again: scan for
        nothing until release_scans().  A scan meanwhile would find a
        .cbz the library does not know yet, take the .cbr it was made
        from for deleted, and part the book from its collections and
        bookmarks.  One that is running already is run again after."""
        self._writing_books = True
        if self._scans_running:
            self._scan_stale = self._scan_wanted = True

    def release_scans(self) -> None:
        """The books have been written, or Stop was pressed: go on with
        what waited for it."""
        self._writing_books = False
        if self._closed:
            return
        self._scan_again()
        self._make_added_smaller()

    def _scan_again(self) -> None:
        """Run the scan that had to wait, once nothing holds it."""
        if self._scan_wanted and not (self._writing_books
                                      or self._scan_stale):
            self._scan_wanted = False
            self.scan_for_new_files()

    def clean_collection(self, collection: int | None) -> None:
        """Take the books of <collection> whose files have gone out of
        the library, every such book where it is None."""
        self.collection_area.clean_collection(collection)

    def relocate_books(self, old_folder: str, new_folder: str) -> int:
        """Follow the books of <old_folder>, which was moved or renamed
        outside MComix, to <new_folder>, and say how many of the
        library's that was, here and in the status bar.

        Everything that names a book by its path follows: the library,
        with the folders it watches and the covers it keeps, the
        bookmarks, the marks and turns given to pages, and the
        direction a book was set to read in.  The last four need not be
        of a book the library holds, and follow where the library itself
        cannot be written.
        """
        moved = 0
        try:
            moved = self.backend.relocate(old_folder, new_folder)
        except sqlite3.Error as error:
            self.write_failed(error)
        else:
            self.tell(_('Books relocated: %d') % moved)
        bookmark_backend.BookmarksStore.relocate(old_folder, new_folder)
        page_marks.relocate(old_folder, new_folder)
        page_rotations.relocate(old_folder, new_folder)
        reading_directions.relocate(old_folder, new_folder)
        if moved:
            GLib.idle_add(self.book_area.display_covers,
                          self.collection_area.get_current_collection())
        return moved

    # The watched folders.

    def scan_for_new_files(self) -> None:
        """Start scanning for new files from the watch list; later,
        where books are being written again (hold_scans())."""
        if self._writing_books:
            self._scan_wanted = True
            return
        if self.backend.watchlist.get_watchlist():
            self.tell(_("Scanning for new books…"))
            self._scans_running += 1
            self.set_busy(True)
            self.backend.watchlist.scan_for_new_files()

    def watch_folders(self) -> None:
        """Watch the folders of the watch list for books arriving, as
        it now stands, where the scan at the library's start is on;
        watch nothing where it is off.  A book copied in while the
        library is watching is then added as the scan at its start
        would have added it."""
        if prefs['scan for new books on library startup']:
            watchlist = self.backend.watchlist
            self._watcher.start([(entry.directory, entry.recursive)
                                 for entry in watchlist.get_watchlist()],
                                watchlist.get_left_out())
        else:
            self._watcher.stop()

    def _scan_finished(self, unread: Sequence[str] = ()) -> None:
        """Bound to the watch list's scan_finished: a walk is over, and
        could not list the folders <unread>.

        The pointer has been saying the library is working since the scan
        started, and may not stop while a second scan is still going.
        Once the last is over, the status bar says what they found, in
        one message: each folder reported in turn replaced the one before,
        so after books were added from one folder the next said it held
        nothing new.
        """
        if not self._scan_stale:
            self._scan_report.unread.extend(unread)
        self._scans_running = max(0, self._scans_running - 1)
        if not self._scans_running:
            self.set_busy(False)
            self._scan_stale = False
            self._scan_again()
        self._report_scan()
        self._make_added_smaller()

    def _report_scan(self) -> None:
        """Say what the scans found, once the last of them is over and
        no book they found is still being added."""
        if self._scans_running or self._scan_adding:
            return
        report, self._scan_report = self._scan_report, _ScanReport()
        message = report.message()
        if message:
            # One that names what could not be added or read stays until
            # it is closed, to be read in full.
            self.tell(message, error=bool(report.failed or report.not_added
                                          or report.unread))

    def _new_files_found(self, filelist: Sequence[str],
                         watchentry: "backend_types._WatchListEntry") -> None:
        """Called when the scan has walked <watchentry>'s folder, with
        the books found there that the library lacks.  Brings the
        library up to the folder as it stands: what moved within it is
        followed, what was deleted from it removed, what is new added;
        the status bar says what came of it once the scans are over.
        """
        if self._scan_stale:
            return
        report = self._scan_report
        report.folders.append(watchentry.directory)
        try:
            filelist, removed = self._follow_and_remove(filelist,
                                                        watchentry)
        except sqlite3.Error as error:
            # A library SQLite may only read (a read-only file or share):
            # what a scan would add could not be added either.
            log.error('Could not change the library: %s', error)
            report.failed = library_backend.write_failure(error)
            filelist, removed = [], 0
        report.removed += removed
        if not filelist:
            self._report_scan()
            return
        # A watch list entry that has been removed keeps its directory but
        # no longer names a collection, and one that files its books in
        # none names the default collection, whose id is None.
        collection = watchentry.collection
        self._scan_adding += 1
        self.add_books(
            filelist, None if collection is None else collection.id,
            functools.partial(self._found_added, filelist, watchentry))

    def _found_added(self, filelist: Sequence[str],
                     watchentry: "backend_types._WatchListEntry",
                     added: int, not_added: list[str]) -> None:
        """The books of <filelist>, which a scan found in <watchentry>'s
        folder, have been added, <added> of them and not <not_added>: say
        so in the scans' report."""
        self.backend.watchlist.refused(not_added)
        report = self._scan_report
        if added:
            # A book that could not be added is new again at the next
            # scan, and was reported as added at every one of them.
            refused = frozenset(not_added)
            filelist = [path for path in filelist if path not in refused]
            if added == 1:
                message = _("Added new book '%(bookname)s' "
                            "from folder '%(directory)s'.")
            else:
                # Only ever two or more, but that is not one form in
                # every language: Polish says "2 nowe książki" and
                # "5 nowych książek".
                message = i18n.get_translation().ngettext(
                    "Added %(count)d new book from folder '%(directory)s'.",
                    "Added %(count)d new books from folder '%(directory)s'.",
                    added)
            report.added.append(message % {
                'directory': watchentry.directory, 'count': added,
                'bookname': os.path.basename(filelist[0])})
        report.not_added.extend(not_added)
        self._scan_adding -= 1
        self._report_scan()

    def _follow_moved(self, filelist: Sequence[str]) -> None:
        """Follow the books moved to <filelist>, the files a scan found
        new in every watched folder, from wherever the library had them.

        A book whose file is missing, and whose name and size one file
        found has and no other missing book or found file has, was
        moved: from one watched folder to another, or from a drive to
        another.  Taken out of its folder and added again where it went,
        it lost its collections, bookmarks and the page it was left at;
        and while its old folder was empty, the library kept it as on a
        drive not connected, beside the book added anew.
        """
        if self._scan_stale:
            return
        self._followed = set()
        found = _by_name_and_size(filelist)
        # One transaction for the lot, as in _follow_and_remove().
        with self.backend.transaction():
            for (name, size), targets in found.items():
                if len(targets) == 1 \
                        and self.backend.get_book_by_path(targets[0]):
                    continue
                books = self.backend.books_missing_named(name, size)
                if books:
                    self._moved_here.update(map(os.path.abspath, targets))
                if len(books) == 1 and len(targets) == 1:
                    file_actions.follow_book(books[0][1], targets[0])
                    self._followed.add(targets[0])

    def _follow_and_remove(
            self, filelist: Sequence[str],
            watchentry: "backend_types._WatchListEntry"
    ) -> tuple[list[str], int]:
        """Take out of the library the books gone from <watchentry>'s
        folder, and say which of <filelist>, the books found there that
        the library lacks, are still new, and how many were removed.

        A book missing whose name and size one found has, and no other
        missing or found book has, was moved or renamed within the
        folder: it follows, and keeps its collections, cover, bookmarks
        and the page it was left at.  Of the others, those that may be
        on a drive not connected are kept (books_missing_from()).
        """
        # Taken already for a book moved there from elsewhere.
        filelist = [path for path in filelist if path not in self._followed]
        missing = self.backend.books_missing_from(watchentry.directory,
                                                  watchentry.recursive)
        if not missing:
            return list(filelist), 0
        found = _by_name_and_size(filelist)
        alike: dict[tuple[str, int], list[tuple[int, str, bool]]] = {}
        for book, path, size, gone in missing:
            alike.setdefault((os.path.basename(path), size), []).append(
                (book, path, gone))
        followed: set[str] = set()
        removing: list[int] = []
        # One transaction for the lot.  The connection commits every
        # statement by itself otherwise, and a folder of books moved
        # within the watched one follows a book at a time: 2,000 books
        # took 16.9 s, nearly all of it in fsync, against 52 ms this way.
        with self.backend.transaction():
            for key, books in alike.items():
                targets = found.get(key, [])
                if len(books) == 1 and len(targets) == 1:
                    file_actions.follow_book(books[0][1], targets[0])
                    followed.add(targets[0])
                else:
                    removing.extend(book for book, path, gone in books
                                    if gone)
            self.backend.remove_books(removing)
        if removing:
            GLib.idle_add(self.book_area.display_covers,
                          self.collection_area.get_current_collection())
        return ([path for path in filelist if path not in followed],
                len(removing))

    def close(self) -> None:
        """Stop the library's work, before the window goes."""
        if self._closed:
            return
        self._closed = True
        self._message_timer.stop()
        self._watcher.stop()
        for dialog in self._adding:
            dialog.destroy()
        self._adding.clear()
        self.backend.watchlist.files_found -= self._follow_moved
        self.backend.watchlist.new_files_found -= self._new_files_found
        self.backend.watchlist.scan_finished -= self._scan_finished
        self.backend.book_added -= self._book_came
        self.backend.books_removed -= self._show_empty_or_covers
        self.insert_action_group('library', None)
        self._bar.insert_action_group('books', None)
        self.book_area.close()
        self.book_area.release()
        self.collection_area.release()
        file_chooser_library_dialog.close_library_filechooser_dialog()


def _covers_changed(store: "Gio.ListStore[thumbnail_list.ThumbnailItem]",
                    position: int, removed: int,
                    added: int, view: "weakref.ref[LibraryView]") -> None:
    """Bound to the covers' items-changed: the first cover in, or the
    last gone, shows or hides the page over their place."""
    alive = view()
    if alive is not None:
        alive.show_no_covers_page()


def _key_tooltip(widget: Gtk.Widget, _x: int, _y: int, _keyboard: bool,
                 tooltip: Gtk.Tooltip, name: str | None,
                 action: str) -> bool:
    """A bar button's tooltip: its <name>, where its label does not say
    it, over the key <action> has now; nothing where neither is."""
    view = widget.get_ancestor(LibraryView)
    key = ''
    if isinstance(view, LibraryView):
        key = column_list.accelerator_label(
            view.main_window.uimanager.accelerator(action) or '')
    text = '\n'.join(part for part in (name, key) if part)
    if not text:
        return False
    tooltip.set_text(text)
    return True


def _view_menu_asked(button: Gtk.MenuButton,
                     view: "weakref.ref[LibraryView]") -> None:
    """Bound to the bar's view options as their menu opens: list the
    collections there are now, and grey the picks that would find no
    book."""
    alive = view()
    if alive is not None:
        alive._list_collections()
        alive.book_area.update_view_actions()


def _ways_out_asked(gesture: Gtk.GestureClick, n_press: int, x: float,
                    y: float, view: "weakref.ref[LibraryView]") -> None:
    """Bound to a right click on the empty library's page: the ways out
    of the library, fullscreen and Hide all that apply, where it was
    clicked; nothing where none does."""
    alive = view()
    page = gesture.get_widget()
    if alive is None or page is None:
        return
    items = alive._ways_out()
    if not items:
        return
    gesture.set_state(Gtk.EventSequenceState.CLAIMED)
    alive._ways_out_menu.remove_all()
    for item in items:
        alive._ways_out_menu.append_item(item)
    widgets.popup_at(alive._ways_out_popover, page, x, y)


def _covers_menu_asked(gesture: Gtk.GestureClick, n_press: int, x: float,
                       y: float, view: "weakref.ref[LibraryView]") -> None:
    """Bound to a right click on the page saying why no cover is shown:
    the covers' menu, where it was clicked."""
    alive = view()
    page = gesture.get_widget()
    if alive is not None and page is not None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        alive.book_area.popup_book_menu(page, x, y)


def toggle(action: object, window: 'main.MainWindow') -> None:
    """Library, CTRL+L: show the library in the place of the pages, or
    give the pages their place back."""
    window.toggle_library()


def _by_name_and_size(paths: Iterable[str]
                      ) -> dict[tuple[str, int], list[str]]:
    """<paths> by the name and size of the file each names, which is how
    a book that moved is told from the others; a file that cannot be
    read is left out."""
    found: dict[tuple[str, int], list[str]] = {}
    for path in paths:
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        found.setdefault((os.path.basename(path), size), []).append(path)
    return found

# vim: expandtab:sw=4:ts=4
