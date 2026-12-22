"""The library as a view of the main window: shown while no book is
open and over one, its covers, keys and search."""

import datetime
import os
import shutil
import unittest.mock
import weakref

from gi.repository import Gdk, Gio, GLib, Gtk

from . import (MainWindowLaterTest, collect_garbage, descendants,
               get_testfile_path, hold_open, key_typed, keys_typing, menu_keys, pump, visible_prompts,
               wait_for,
               wait_frames)
from . import test_messages
from .test_key_press import _Controller, bindings_recorded

from mcomix import bookmark_backend
from mcomix import column_list
from mcomix import constants
from mcomix import keybindings
from mcomix import ui
from mcomix.i18n import pgettext
from mcomix.library import add_progress_dialog
from mcomix.library import backend
from mcomix.library import backend_types
from mcomix.library import book_area
from mcomix.library import view as library_view
from mcomix.preferences import prefs


def press(window, keyval, state=Gdk.ModifierType(0)):
    """Press the key that types <keyval> unshifted, with <state> held,
    in <window>."""
    keycode, typed = key_typed(window, keyval, state)
    return window.event_handler.key_press_event(
        _Controller(), typed, keycode, state)


def press_over_library(window, keyval, state=Gdk.ModifierType(0)):
    """Press the key that types <keyval> as GTK hands it over with the
    keyboard in the library <window> shows: to the window first; where
    the window lets it go by, to the covers, if they have it; and what
    they leave, to the library, which hands it to the window's shortcuts
    after all."""
    keycode, typed = key_typed(window, keyval, state)
    found = window.panel_shown(library_view.LibraryView)
    answer = press(window, keyval, state)
    if answer == Gdk.EVENT_PROPAGATE and window.panel_has_keyboard():
        focus = window.get_focus()
        on_covers = focus is not None and focus.is_ancestor(found.book_area)
        if (not on_covers
                or found.book_area._key_press(_Controller(), typed, keycode,
                                              state) == Gdk.EVENT_PROPAGATE):
            found._key_left(_Controller(), typed, keycode, state)
    return answer


class _ViewWindowTest(MainWindowLaterTest):

    """A main window of its own, with two books to show."""

    def setUp(self):
        super().setUp()
        #: Two books of the reader's own, away from the test files.
        self.books = []
        for name in ('01-ZIP-Normal.zip', '02-TAR-Normal.tar'):
            path = os.path.join(self.tmp_dir, name)
            shutil.copy(get_testfile_path('archives', name), path)
            self.books.append(path)

    def _window(self, open_path=None):
        self.open_main_window(open_path=open_path)
        pump()
        return self.window

    def _shown(self):
        """The library view, if the window shows one."""
        found = self.window.built_panel(library_view.LibraryView)
        return found if found is not None and found.get_visible() else None

    def _has_pages(self):
        return self.window.imagehandler.get_number_of_pages() > 0

    def _key(self, keyval, state=Gdk.ModifierType(0)):
        """The keycode of the key that types <keyval> unshifted, and what
        it types with <state> held."""
        return key_typed(self.window, keyval, state)

    def _press(self, keyval, state=Gdk.ModifierType(0)):
        """Press the key that types <keyval> unshifted, with <state> held."""
        return press(self.window, keyval, state)

    def _press_over_covers(self, keyval, state=Gdk.ModifierType(0)):
        return press_over_library(self.window, keyval, state)


class LibraryViewTest(_ViewWindowTest):

    def test_a_window_without_a_book_shows_every_book(self):
        for path in self.books:
            backend.LibraryBackend().add_book(path)
        self._window()
        found = self._shown()
        self.assertIsInstance(found, library_view.LibraryView)
        self.assertEqual(constants.COLLECTION_ALL, found.collection_area.get_current_collection())
        self.assertTrue(found.book_area.get_visible())
        self.assertFalse(found._empty.get_visible())
        self.assertCountEqual(self.books, found.book_area.shown_paths())

    def test_the_books_last_read_come_before_every_book(self):
        library = backend.LibraryBackend()
        for path in self.books:
            library.add_book(path)
        library.add_book_to_collection(
            library.get_book_by_path(self.books[1]).id,
            constants.COLLECTION_RECENT)
        self._window()
        found = self._shown()
        self.assertEqual(constants.COLLECTION_RECENT, found.collection_area.get_current_collection())
        self.assertEqual([self.books[1]], found.book_area.shown_paths())

    def test_the_menu_offers_the_bookmarked_books(self):
        for path in self.books:
            backend.LibraryBackend().add_book(path)
        self._window()
        found = self._shown()
        self.assertIn(('Bookmarks', constants.COLLECTION_BOOKMARKS),
                      self._menu_collections(found))
        found.activate_action(
            'library.collection',
            GLib.Variant('i', constants.COLLECTION_BOOKMARKS))
        self.assertEqual([], found.book_area.shown_paths())
        # A bookmark made meanwhile is seen at once.
        bookmark_backend.BookmarksStore.add_bookmark_by_values(
            'x', self.books[0], 1, 4, None, datetime.datetime(2026, 1, 1))
        self.assertTrue(wait_for(lambda: found.book_area.shown_paths()
                                 == [self.books[0]]))
        area = found.book_area
        area._covers.select_only(0)
        with unittest.mock.patch('mcomix.widgets.popup_at'):
            area.popup_book_menu()
        for action, offered in (('remove-from-collection', False),
                                ('move-to-collection', False),
                                ('add-to-collection', True)):
            self.assertEqual(
                offered,
                area._popup_actions.lookup_action(action).get_enabled(),
                action)

    def test_books_with_errors_are_collected_and_shown(self):
        """The space-saving commands and the check of the books offer to
        collect the books they could not read in a collection, which the
        library then shows.  Over the main window's covers, which had no
        list of collections then, the collecting stopped with an
        AttributeError."""
        for path in self.books:
            backend.LibraryBackend().add_book(path)
        self._window()
        found = self._shown()
        found.book_area._collect_faulty(self.books[:1])
        pump()
        collection = backend.LibraryBackend().get_collection_by_name(
            'Books with errors')
        self.assertIsNotNone(collection)
        self.assertEqual(collection.id, found.collection_area.get_current_collection())
        self.assertEqual(collection.id, prefs['last library collection'])
        self.assertEqual(self.books[:1], found.book_area.shown_paths())
        self.assertEqual(self.books[:1], [
            item.path for item in found.book_area._selected_items()])

    def test_duplicates_collected_from_the_covers_are_no_stop(self):
        """The duplicate search's window tells the library it filed the
        books it found, for its list of collections.  Over the main
        window's covers, which had no such list then, that ended in an
        AttributeError."""
        for path in self.books:
            backend.LibraryBackend().add_book(path)
        self._window()
        found = self._shown()
        with unittest.mock.patch.object(
                book_area.duplicates_dialog, 'DuplicatesDialog') as made:
            found.book_area.find_duplicates()
        collection = backend.LibraryBackend().add_collection('Duplicates')
        made.call_args.kwargs['collected'](collection)
        pump()
        self.assertCountEqual(self.books, found.book_area.shown_paths())

    def _menu_collections(self, found):
        """The labels and targets the Collection submenu of the library
        bar's menu offers, as it is listed when the menu opens."""
        found._view_button.popup()
        found._view_button.popdown()
        model = found._collections
        return [(model.get_item_attribute_value(
                     index, 'label', None).get_string(),
                 model.get_item_attribute_value(
                     index, 'target', None).get_int32())
                for index in range(model.get_n_items())]

    def test_the_menu_picks_the_collection_shown_and_it_is_kept(self):
        """The list of collections beside the covers is hidden at
        first; the library bar's menu picks another too."""
        library = backend.LibraryBackend()
        for path in self.books:
            library.add_book(path)
        library.add_collection('Wes_tern')
        western = library.get_collection_by_name('Wes_tern').id
        library.add_book_to_collection(
            library.get_book_by_path(self.books[0]).id, western)
        library.add_book_to_collection(
            library.get_book_by_path(self.books[1]).id,
            constants.COLLECTION_RECENT)
        self._window()
        found = self._shown()
        self.assertEqual(constants.COLLECTION_RECENT, found.collection_area.get_current_collection())
        offered = self._menu_collections(found)
        # Each once: the database holds a collection of its own for
        # "Recent", which was offered again after the built-in ones.
        self.assertEqual([('All books', constants.COLLECTION_ALL),
                          ('Recent', constants.COLLECTION_RECENT),
                          ('Bookmarks', constants.COLLECTION_BOOKMARKS),
                          ('Wes__tern', western)], offered)
        found.activate_action('library.collection',
                              GLib.Variant('i', western))
        self.assertEqual([self.books[0]], found.book_area.shown_paths())
        self.assertEqual(western, prefs['last library collection'])
        self.assertEqual(western, found._pick.get_state().get_int32())
        found.activate_action('library.collection',
                              GLib.Variant('i', constants.COLLECTION_ALL))
        self.assertCountEqual(self.books, found.book_area.shown_paths())
        # Shown again when no book is open, as picked.
        prefs['last library collection'] = western
        found.collection_area.display_collections()
        self.assertEqual([self.books[0]], found.book_area.shown_paths())
        # Gone from the library, it is the books last read again.
        library.remove_collection(western)
        found.collection_area.display_collections()
        self.assertEqual(constants.COLLECTION_RECENT, found.collection_area.get_current_collection())
        self.assertIn(('Recent', constants.COLLECTION_RECENT),
                      self._menu_collections(found))
        self.assertEqual(constants.COLLECTION_RECENT,
                         found._pick.get_state().get_int32())

    def test_the_first_showing_draws_the_covers_once(self):
        """The list of collections drew the covers as it was built, and
        the showing drew them again: two bindings of every cover and
        two threads reading them for the first CTRL+L."""
        backend.LibraryBackend().add_book(self.books[0])
        drawn = []
        display = book_area._BookArea.display_covers

        def record(area, collection):
            drawn.append(collection)
            return display(area, collection)

        with unittest.mock.patch.object(book_area._BookArea,
                                        'display_covers', record):
            self._window()
            pump()
        self.assertIsNotNone(self._shown())
        self.assertEqual(1, len(drawn), drawn)

    def test_an_empty_library_says_where_books_come_from(self):
        self._window()
        found = self._shown()
        self.assertIsNotNone(found)
        self.assertTrue(found._empty.get_visible())
        self.assertFalse(found.book_area.get_visible())

    def _face(self):
        """The labels the empty library shows, and its buttons by label."""
        found = self._shown()
        shown = [widget for widget in descendants(found._empty)
                 if widget.get_visible()]
        return ([widget.get_text() for widget in shown
                 if isinstance(widget, Gtk.Label)
                 and not isinstance(widget.get_parent(), Gtk.Button)],
                {widget.get_label(): widget for widget in shown
                 if isinstance(widget, Gtk.Button)})

    def test_the_empty_library_offers_to_open_a_book_first(self):
        """It was what MComix showed first on its first start, and said
        only that the library held no books, with Add and Watch list: no
        way to the book the reader came to read, and nothing on the
        books read coming in by themselves, or on a drop."""
        self._window()
        labels, buttons = self._face()
        self.assertEqual(['The library is empty',
                          'Books you read are filed here, under Recent.',
                          'Add books and folders, or drop them here.'],
                         labels)
        self.assertEqual(['_Open…', '_Add…', '_Watched folders…'],
                         list(buttons))
        opening = buttons['_Open…']
        self.assertEqual('win.open', opening.get_action_name())
        self.assertTrue(opening.has_css_class('suggested-action'))

    def test_the_empty_library_s_buttons_go_onto_more_lines(self):
        """The three buttons stood in one row, which held the page at its
        width: in a narrow window the lines above it were laid out as
        wide and cut at the window's edge, mid-word.  They go onto more
        lines, so the page is narrower than their row, and the keyboard
        still goes from button to button."""
        self._window()
        _labels, buttons = self._face()
        page = self._shown()._empty.get_child()

        def width(widget, which):
            return widget.measure(Gtk.Orientation.HORIZONTAL, -1)[which]
        row = sum(width(button, 1) for button in buttons.values())
        self.assertLess(width(page, 0), row)
        for button in buttons.values():
            self.assertTrue(button.get_focusable())
            self.assertFalse(button.get_parent().get_focusable())

    def _right_click(self, page):
        """Right-click <page>, by its own gesture."""
        click, = [controller for controller in page.observe_controllers()
                  if isinstance(controller, Gtk.GestureClick)
                  and controller.get_button() == Gdk.BUTTON_SECONDARY]
        click.emit('pressed', 1, 20.0, 20.0)
        pump()

    def test_a_right_click_on_the_empty_library_offers_the_ways_out(self):
        """The covers' menu starts with the ways back to the book, out
        of fullscreen and out of Hide all; the empty library's page,
        where a first start lands, took no right click, and with the
        bars put away only keys brought them back."""
        self._window()
        view = self._shown()
        menu = view._ways_out_popover
        hold_open(menu)
        self._right_click(view._empty)
        self.assertFalse(menu.get_visible(), 'a menu of nothing')
        self.window.actiongroup.get_action('hide_all').activate()
        pump()
        self._right_click(view._empty)
        self.assertTrue(wait_for(menu.get_visible))
        model = menu.get_menu_model()
        self.assertEqual(['win.hide-all'], [
            model.get_item_attribute_value(index, 'action', None).get_string()
            for index in range(model.get_n_items())])
        menu.popdown()
        pump()

    def test_without_last_pages_stored_read_books_are_not_promised(self):
        prefs['store recent file info'] = False
        self._window()
        labels, _buttons = self._face()
        self.assertNotIn('Books you read are filed here, under Recent.',
                         labels)

    def _no_covers(self):
        """The page over the covers' place, if shown: its title, whether
        its line on drops and its Show all books button show."""
        view = self._shown()
        if not view._no_covers.get_visible():
            return None
        return (view._no_covers_title.get_text(),
                view._no_covers_line.get_visible(),
                view._show_all_button.get_visible())

    def test_an_empty_collection_says_so_and_how_books_come_in(self):
        """An empty collection was a blank area, as was a search with no
        result, with nothing to tell either from a library that failed."""
        library = backend.LibraryBackend()
        library.add_book(self.books[0])
        shelf = library.add_collection('Shelf')
        self._window()
        self.assertIsNone(self._no_covers())
        view = self._shown()
        view.show_collection(shelf)
        self.assertTrue(wait_for(lambda: self._no_covers() is not None))
        self.assertEqual(('No books in this collection', True, False),
                         self._no_covers())
        # The collections MComix fills itself take no covers dropped.
        view.show_collection(constants.COLLECTION_RECENT)
        self.assertTrue(wait_for(
            lambda: self._no_covers() == ('No books in this collection',
                                          False, False)), self._no_covers())
        # A book filed in it takes the page away.
        view.show_collection(shelf)
        self.assertTrue(wait_for(lambda: self._no_covers() is not None))
        library.add_book_to_collection(
            library.get_book_by_path(self.books[0]).id, shelf)
        view.show_collection(shelf)
        self.assertTrue(wait_for(lambda: self._no_covers() is None))

    def test_a_right_click_on_the_page_without_covers_opens_their_menu(self):
        """The page saying why no cover is shown lies over the covers'
        place, where a right click opens their menu, and took none."""
        library = backend.LibraryBackend()
        library.add_book(self.books[0])
        shelf = library.add_collection('Shelf')
        self._window()
        view = self._shown()
        view.show_collection(shelf)
        self.assertTrue(wait_for(lambda: self._no_covers() is not None))
        with unittest.mock.patch.object(view.book_area,
                                        'popup_book_menu') as opened:
            self._right_click(view._no_covers)
        opened.assert_called_once_with(view._no_covers, 20.0, 20.0)

    def test_a_search_with_no_result_offers_every_book_again(self):
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        view = self._shown()
        view.search()
        view._search.set_text('no such book')
        view._search.emit('activate')
        self.assertTrue(wait_for(lambda: self._no_covers() is not None))
        self.assertEqual(('No books match', False, True), self._no_covers())
        view._read_state_chooser.set_value(backend_types.ReadState.FINISHED)
        view._show_all_button.emit('clicked')
        self.assertEqual('', view._search.get_text())
        self.assertEqual(backend_types.ReadState.ANY, view.read_state)
        self.assertTrue(wait_for(lambda: self._no_covers() is None))
        self.assertEqual([self.books[0]], view.book_area.shown_paths())

    def test_the_covers_side_is_never_measured_narrower_than_it_needs(self):
        """GtkOverlay places the library over the pages at its minimum
        width first.  The covers' side of its split could shrink, and so
        counted for nothing in that width: it was measured at a width of
        0, and GTK warned of it at each layout ("Trying to measure
        GtkOverlay ... for width of 0, but it needs at least 46")."""
        prefs['show library sidebar'] = True
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        view = self._shown()
        self.assertTrue(wait_for(lambda: view.collection_area.get_width() > 0))

        def least(widget):
            return widget.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        covers = view._paned.get_end_child()
        self.assertGreaterEqual(
            least(view), least(view.collection_area) + least(covers))
        # The empty library's page scrolls sideways rather than hold the
        # library as wide as its row of buttons.
        self.assertLess(least(view._empty), least(view._empty.get_child()))

    def test_files_dropped_on_the_empty_library_are_added(self):
        self._window()
        found = self._shown()
        targets = [controller for controller
                   in found._empty.observe_controllers()
                   if isinstance(controller, Gtk.DropTarget)
                   and Gdk.FileList.__gtype__ in controller.get_gtypes()]
        self.assertEqual(1, len(targets))
        dropped = Gdk.FileList.new_from_list(
            [Gio.File.new_for_path(self.books[0])])
        self.assertTrue(targets[0].emit('drop', dropped, 10.0, 10.0))
        self.assertTrue(wait_for(lambda: found.backend.has_books()))
        self.assertTrue(found.book_area.get_visible())

    def test_the_first_book_in_puts_the_covers_in_its_place(self):
        """The line saying the library is empty gives way to the covers
        as the first book comes in, from wherever it came, and comes
        back with the last book gone."""
        self._window()
        found = self._shown()
        found.backend.add_book(self.books[0])
        self.assertTrue(found.book_area.get_visible())
        self.assertFalse(found._empty.get_visible())
        found.backend.remove_book(
            found.backend.get_book_by_path(self.books[0]).id)
        self.assertTrue(found._empty.get_visible())
        self.assertFalse(found.book_area.get_visible())

    def test_the_window_s_keys_work_from_the_empty_library_s_buttons(self):
        """Its buttons have the keyboard: what they leave, as CTRL+O,
        is the window's."""
        self._window()
        found = self._shown()
        self.assertTrue(wait_for(self.window.panel_has_keyboard))
        self.assertTrue(self.window.get_focus().is_ancestor(found._empty))
        executed = bindings_recorded(self, self.window)
        press_over_library(self.window, Gdk.KEY_o,
                           Gdk.ModifierType.CONTROL_MASK)
        self.assertEqual([(Gdk.KEY_o, Gdk.ModifierType.CONTROL_MASK)],
                         executed)

    def _shown_without_its_sidebar(self):
        """Show the library, holding a book, with its list of
        collections hidden; answer it."""
        prefs['show library sidebar'] = False
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        return self._shown()

    def test_the_list_of_collections_shows_until_it_is_hidden(self):
        """It was hidden until F9 asked for it, and with it the
        collections, New, Clean up and the drop that adds files: a
        reader who never pressed F9 found none of them."""
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        self.assertTrue(self._shown().collection_area.get_visible())

    def test_f9_shows_and_hides_the_collections_and_not_the_thumbnails(self):
        """F9 is the window's key for its thumbnails, which the library
        hides: over it, the key is the list of collections'."""
        found = self._shown_without_its_sidebar()
        thumbnails = prefs['show thumbnails']
        press_over_library(self.window, Gdk.KEY_F9)
        self.assertTrue(found.collection_area.get_visible())
        self.assertTrue(prefs['show library sidebar'])
        press_over_library(self.window, Gdk.KEY_F9)
        self.assertFalse(found.collection_area.get_visible())
        self.assertFalse(prefs['show library sidebar'])
        self.assertEqual(thumbnails, prefs['show thumbnails'])

    def test_the_list_keeps_the_width_it_was_given(self):
        """Not one it is moved to while hidden, nor none at all: shown
        again with none, it would be out of sight."""
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        found = self._shown()
        found._paned.set_position(260)
        pump()
        self.assertEqual(260, prefs['library sidebar width'])
        press_over_library(self.window, Gdk.KEY_F9)
        self.assertFalse(found.collection_area.get_visible())
        wait_frames(found)
        found._paned.set_position(150)
        pump()
        self.assertEqual(260, prefs['library sidebar width'])
        press_over_library(self.window, Gdk.KEY_F9)
        found._paned.set_position(0)
        # Read before the main loop turns: the next layout gives the list
        # its minimum width, which counts as a width it was given.
        self.assertEqual(260, prefs['library sidebar width'])

    def test_the_thumbnails_item_is_greyed_over_it(self):
        """View > Bars > Thumbnails named the thumbnails, which the
        library hides, kept their tick, and toggled the collections: F9
        is the covers' "Collection list" there, and the item is greyed,
        with no book under the library or with one."""
        found = self._shown_without_its_sidebar()
        thumbnails = self.window.actiongroup.get_action('thumbnails')
        self.assertFalse(thumbnails.get_sensitive())
        self.window.activate_action('win.thumbnails', None)
        self.assertFalse(found.collection_area.get_visible())
        self.window.filehandler.open_file(self.books[0])
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        self.window.show_library()
        pump()
        self.assertTrue(self._shown())
        self.assertFalse(thumbnails.get_sensitive())
        press_over_library(self.window, Gdk.KEY_F9)
        self.assertTrue(found.collection_area.get_visible())
        self.window.leave_library()
        pump()
        self.assertTrue(thumbnails.get_sensitive())

    def test_free_up_space_is_left_out_over_it(self):
        """docs/library.md called "Free up space" greyed over the
        library with the rest of what acts on the book out of sight;
        the File menu leaves it out while it is disabled, as for a book
        none of its commands applies to, since its entries leave
        themselves out the same way and it would open empty."""
        self._window()
        free_space = self.window.actiongroup.get_action('menu_free_space')
        self.window.filehandler.open_file(self.books[0])
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        self.assertTrue(free_space.get_sensitive())
        self.window.show_library()
        pump()
        self.assertTrue(self._shown())
        self.assertFalse(free_space.get_sensitive())
        for name in ('menu_free_space', 'store_webp', 'shrink_pages',
                     'repack_book'):
            self.assertIn(name, ui.MainUI._HIDDEN_WHILE_DISABLED)
        self.window.leave_library()
        pump()
        self.assertTrue(free_space.get_sensitive())

    def test_the_collection_list_button_shows_the_key_that_toggles_it(self):
        self._window()
        found = self._shown()
        tooltip = unittest.mock.Mock()
        self.assertTrue(library_view._key_tooltip(
            found._sidebar_toggle, 0, 0, False, tooltip, None, 'thumbnails'))
        tooltip.set_text.assert_called_once_with('F9')
        # The search button names itself over its key.
        tooltip = unittest.mock.Mock()
        self.assertTrue(library_view._key_tooltip(
            found._search_toggle, 0, 0, False, tooltip, 'Search the library',
            'search_library'))
        tooltip.set_text.assert_called_once_with(
            'Search the library\n'
            + column_list.accelerator_label('<Control>f'))

    def test_the_preference_turned_off_shows_nothing(self):
        prefs['show library without book'] = False
        self._window()
        self.assertIsNone(self.window.built_panel(library_view.LibraryView))

    def test_the_preference_is_followed_at_once(self):
        self._window()
        prefs['show library without book'] = False
        self.window.update_library()
        self.assertIsNone(self._shown())
        prefs['show library without book'] = True
        self.window.update_library()
        self.assertIsNotNone(self._shown())

    def test_a_window_opened_on_a_book_shows_the_book(self):
        self._window(open_path=self.books[0])
        self.assertTrue(wait_for(self._has_pages, seconds=20))
        pump()
        self.assertIsNone(self._shown())

    def test_a_cover_opens_its_book_and_the_covers_go(self):
        for path in self.books:
            backend.LibraryBackend().add_book(path)
        self._window()
        found = self._shown()
        paths = found.book_area.shown_paths()
        found.book_area._book_activated(found.book_area._covers, 1)
        self.assertTrue(wait_for(self._has_pages, seconds=20))
        pump()
        self.assertEqual(paths[1], self.window.filehandler.get_path_to_base())
        self.assertIsNone(self._shown())

    def test_the_covers_come_back_when_the_book_is_closed(self):
        self._window(open_path=self.books[0])
        self.assertTrue(wait_for(self._has_pages, seconds=20))
        pump()
        self.window.filehandler.close_file()
        self.assertTrue(wait_for(
            lambda: self._shown() is not None, seconds=10))

    def test_the_book_closed_is_selected_when_the_covers_come_back(self):
        """Drawn again once the book closed, the covers had the first
        selected, scrolled to the top: the book just read had to be
        looked for again."""
        library = backend.LibraryBackend()
        for index in range(12):
            path = os.path.join(self.tmp_dir, 'b-%02d.zip' % index)
            shutil.copy(self.books[0], path)
            library.add_book(path)
        prefs['library cover size'] = constants.SIZE_HUGE
        prefs['last library collection'] = constants.COLLECTION_ALL
        self._window()
        self.assertTrue(wait_for(self.window.panel_has_keyboard))
        area = self._shown().book_area
        read = area.shown_paths()[-1]
        area._book_activated(area._covers, len(area.shown_paths()) - 1)
        self.assertTrue(wait_for(self._has_pages, seconds=20))
        pump()
        self.window.filehandler.close_file()
        self.assertTrue(wait_for(self.window.panel_has_keyboard, seconds=10))
        selected = area._covers.get_selected_positions()
        self.assertEqual([read], [area.shown_paths()[position]
                                  for position in selected])
        # Scrolled to, with the keyboard on it.
        adjustment = area.get_vadjustment()
        self.assertTrue(wait_for(lambda: adjustment.get_value() > 0),
                        adjustment.get_value())
        focus = self.window.get_focus()
        self.assertEqual([read], [
            cell.list_item.get_item().path
            for cell in area._covers._each_cell()
            if focus is not None and focus.is_ancestor(cell)
            or cell.is_ancestor(focus) or cell is focus])

    def test_moving_to_the_next_book_shows_no_covers_between(self):
        """The book going is closed before the next is listed, and the
        covers came up for that moment: drawn, and taken away again
        once the next book was there."""
        backend.LibraryBackend().add_book(self.books[0])
        self._window(self.books[0])
        self.assertTrue(wait_for(self._has_pages, seconds=10))
        with unittest.mock.patch.object(library_view.LibraryView,
                                        'opened') as shown:
            self.assertTrue(self.window.filehandler.open_next_archive())
            self.assertTrue(wait_for(
                lambda: self.window.filehandler.file_loaded
                and self._has_pages(), seconds=10))
            pump()
        self.assertEqual(self.books[1],
                         self.window.filehandler.get_path_to_base())
        shown.assert_not_called()
        self.assertIsNone(self._shown())

    def test_a_book_that_fails_to_open_over_another_shows_the_covers(self):
        backend.LibraryBackend().add_book(self.books[1])
        self._window(self.books[0])
        self.assertTrue(wait_for(self._has_pages, seconds=10))
        self.window.filehandler.open_file(
            os.path.join(self.tmp_dir, 'gone.zip'))
        self.assertTrue(wait_for(lambda: self._shown() is not None,
                                 seconds=10))
        self.assertEqual([self.books[1]], self._shown().book_area.shown_paths())

    def test_covers_on_show_are_not_drawn_again(self):
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        found = self._shown()
        self.assertIsNotNone(found)
        with unittest.mock.patch.object(
                found.book_area, 'display_covers',
                return_value=False) as again:
            self.window.update_library()
            pump()
        again.assert_not_called()

    def test_books_are_dragged_out_and_moved_among_the_covers(self):
        """Dragged, they open where they are dropped, or move within a
        collection kept in an order by hand; files dropped on them from
        a file manager are added to the library."""
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        area = self._shown().book_area
        controllers = list(area._covers.observe_controllers())
        self.assertCountEqual(
            [Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
             Gdk.DragAction.MOVE, Gdk.DragAction.COPY],
            [controller.get_actions() for controller in controllers
             if isinstance(controller, (Gtk.DragSource,
                                        Gtk.DropTargetAsync,
                                        Gtk.DropTarget))])
        area._covers.get_model().select_item(0, True)
        area.popup_book_menu()
        pump()
        actions = area._popup_actions
        self.assertTrue(actions.lookup_action('add').get_enabled())
        self.assertTrue(actions.lookup_action('open').get_enabled())
        self.assertIsNone(actions.lookup_action('open-keep-library'))

    def test_books_are_filed_from_here_in_a_new_collection(self):
        """With no collection made yet, "New collection..." was all the
        two submenus held, and it was never enabled over these covers:
        filing was left to the library's own window, gone since."""
        library = backend.LibraryBackend()
        library.add_book(self.books[0])
        self._window()
        area = self._shown().book_area
        area._covers.get_model().select_item(0, True)
        with unittest.mock.patch('mcomix.widgets.popup_at'):
            area.popup_book_menu()
        actions = area._popup_actions
        self.assertTrue(
            actions.lookup_action('add-to-new-collection').get_enabled())
        actions.activate_action('add-to-new-collection', None)
        pump()
        prompt, = visible_prompts()
        self.assertIs(self.window, prompt.get_transient_for())
        entry, = [widget for widget in descendants(prompt)
                  if isinstance(widget, Gtk.Entry)]
        entry.set_text('Crate')
        prompt.response(Gtk.ResponseType.OK)
        pump()
        crate = library.get_collection_by_name('Crate')
        self.assertEqual([self.books[0]],
                         [book.path for book in crate.get_books()])
        # Filed again under a name taken: said over the covers.
        actions.activate_action('add-to-new-collection', None)
        pump()
        prompt, = visible_prompts()
        entry, = [widget for widget in descendants(prompt)
                  if isinstance(widget, Gtk.Entry)]
        entry.set_text('Crate')
        prompt.response(Gtk.ResponseType.OK)
        pump()
        self.assertEqual([], visible_prompts())
        self.assertIn('already exists',
                      self._shown()._message_label.get_text())

    def test_books_are_filed_from_here_in_a_collection_there_is(self):
        library = backend.LibraryBackend()
        library.add_book(self.books[0])
        shelf_id = library.add_collection('Shelf')
        self._window()
        area = self._shown().book_area
        area._covers.get_model().select_item(0, True)
        with unittest.mock.patch('mcomix.widgets.popup_at'):
            area.popup_book_menu()
        area._popup_actions.activate_action('add-to-collection',
                                            GLib.Variant('i', shelf_id))
        self.assertEqual([self.books[0]], [
            book.path for book in
            library.get_collection_by_id(shelf_id).get_books()])

    def test_files_dropped_on_the_covers_are_added_not_opened(self):
        """Files dropped on the covers opened for reading, by the
        window's target, which holds the covers too: the covers' own
        target, nearer the pointer, adds them to the library."""
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        covers = self._shown().book_area._covers
        targets = []
        widget = covers
        while widget is not None:
            targets += [
                controller for controller in widget.observe_controllers()
                if isinstance(controller, Gtk.DropTarget)
                and Gdk.FileList.__gtype__ in controller.get_gtypes()]
            widget = widget.get_parent()
        # The covers' own, then the window's, which a page drop meets.
        self.assertEqual(2, len(targets))
        self.assertIn(targets[0], list(covers.observe_controllers()))
        dropped = Gdk.FileList.new_from_array(
            [Gio.File.new_for_path(self.books[1])])
        with unittest.mock.patch.object(
                self.window.filehandler, 'open_file') as opened, \
                unittest.mock.patch.object(self._shown(),
                                           'add_books') as added:
            self.assertTrue(targets[0].emit('drop', dropped, 0, 0))
        opened.assert_not_called()
        self.assertEqual([self.books[1]], added.call_args.args[0])

    def test_the_window_is_freed_with_its_covers(self):
        backend.LibraryBackend().add_book(self.books[0])
        window = self._window()
        self.assertIsNotNone(self._shown())
        held = weakref.ref(window)
        del window
        self.close_main_window()
        self.window = None
        collect_garbage()
        self.assertIsNone(held())


class CoverKeysTest(_ViewWindowTest):

    """Up and Down did nothing on the covers the window shows while no
    book is open, nor did Enter, Space, Home, End or the page keys:
    the window takes every key before anything in it, for its own
    shortcuts, and kept these from the thumbnail bar. The covers in
    the library's own window, gone since, had them."""

    def setUp(self):
        super().setUp()
        for path in self.books:
            backend.LibraryBackend().add_book(path)
        self._window()
        self.covers = self._shown().book_area._covers
        self.executed = bindings_recorded(self, self.window)

    def test_the_covers_have_the_keys_that_move_among_them(self):
        self.covers.grab_focus()
        self.assertTrue(wait_for(
            lambda: self.window.get_focus() is not None))
        for keyval in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Left,
                       Gdk.KEY_Right, Gdk.KEY_Home, Gdk.KEY_End,
                       Gdk.KEY_Page_Up, Gdk.KEY_Page_Down, Gdk.KEY_Return,
                       Gdk.KEY_KP_Enter, Gdk.KEY_space, Gdk.KEY_KP_Down):
            with self.subTest(key=Gdk.keyval_name(keyval)):
                if not keys_typing(self.window, keyval):
                    # Windows' keymap has the keypad's 2 type "2", and
                    # its Enter type Return, never these keys.
                    self.skipTest('the keymap has no key for %s'
                                  % Gdk.keyval_name(keyval))
                self.assertEqual(Gdk.EVENT_PROPAGATE, self._press(keyval))
                self.assertEqual(
                    Gdk.EVENT_PROPAGATE,
                    self._press(keyval, Gdk.ModifierType.SHIFT_MASK))
        self.assertEqual([], self.executed)

    def test_the_covers_have_the_keyboard_from_the_start(self):
        """Page Down did nothing on the covers shown at start: nothing
        had the keyboard, so the window took the key for a page."""
        self.assertTrue(wait_for(self.window.panel_has_keyboard))
        selection = self.covers.selection
        self.assertEqual([0], [i for i in range(selection.get_n_items())
                               if selection.is_selected(i)])
        self.assertEqual(Gdk.EVENT_PROPAGATE, self._press(Gdk.KEY_Page_Down))
        self.assertEqual([], self.executed)

    def test_the_covers_own_keys_are_theirs_alone(self):
        """Delete, F2, CTRL+C, ALT+Enter and the menu key act on the
        covers selected.  The window binds them to the page there is not,
        and ran those first."""
        self.covers.grab_focus()
        self.assertTrue(wait_for(self.window.panel_has_keyboard))
        for keyval, state in ((Gdk.KEY_Delete, 0), (Gdk.KEY_F2, 0),
                              (Gdk.KEY_c, Gdk.ModifierType.CONTROL_MASK),
                              (Gdk.KEY_Return, Gdk.ModifierType.ALT_MASK),
                              (Gdk.KEY_Menu, 0)):
            with self.subTest(key=Gdk.keyval_name(keyval)):
                self.assertEqual(Gdk.EVENT_PROPAGATE,
                                 self._press(keyval, Gdk.ModifierType(state)))
        self.assertEqual([], self.executed)

    def test_the_window_s_shortcuts_still_work_there(self):
        self.covers.grab_focus()
        self._press_over_covers(Gdk.KEY_o, Gdk.ModifierType.CONTROL_MASK)
        self._press_over_covers(Gdk.KEY_Left, Gdk.ModifierType.ALT_MASK)
        self.assertEqual(2, len(self.executed))

    def test_away_from_the_covers_the_keys_are_the_window_s(self):
        self.window.set_focus(None)
        self.assertEqual(Gdk.EVENT_STOP, self._press(Gdk.KEY_Down))
        self.assertEqual(1, len(self.executed))


def _menu_items(model, level='top'):
    """(level, label, item) for each item of the menu <model> and of its
    sections and submenus."""
    for index in range(model.get_n_items()):
        section = model.get_item_link(index, Gio.MENU_LINK_SECTION)
        if section is not None:
            yield from _menu_items(section, level)
            continue
        item = Gio.MenuItem.new_from_model(model, index)
        label = model.get_item_attribute_value(index, 'label', None)
        label = label.get_string() if label is not None else None
        yield level, label, item
        submenu = model.get_item_link(index, Gio.MENU_LINK_SUBMENU)
        if submenu is not None:
            yield from _menu_items(submenu, label)


def menu_levels(model, name, found=None):
    """{level: [label, ...]} for the menu <model> and its submenus, the
    top level called <name>: a section's items are on the level of the
    menu it is in, a submenu's on a level of its own."""
    found = {} if found is None else found
    here = found.setdefault(name, [])
    for index in range(model.get_n_items()):
        section = model.get_item_link(index, 'section')
        if section is not None:
            # Its label is the section's heading, not an item.
            menu_levels(section, name, found)
            continue
        label = model.get_item_attribute_value(
            index, 'label', None).get_string()
        here.append(label)
        submenu = model.get_item_link(index, 'submenu')
        if submenu is not None:
            menu_levels(submenu, '%s > %s' % (name, label), found)
    return found


class CoversMenuLettersTest(_ViewWindowTest):

    """The covers' menu had twelve items on its top level without an
    access key, and the tests of the keys read only the window's menus:
    its levels are built here at run time, so they are read from the
    menu built, over a book in fullscreen with the bars put away, where
    it has the most items, and with an external command set up, for
    Open with; and the library bar's menu with them.  Five go without a
    letter: Hide all shows a key that works over the covers, Open
    containing folder goes without one in the window's right-click menu
    too, and the submenus of commands and collections were left for
    last, which Catalan, Spanish, Indonesian and Italian left no letter
    for while the menu held the view's items too.  It showed no key for
    Open, Select all, Leave fullscreen and Hide all either, though each
    has one there."""

    WITHOUT_KEY = {'Hide all', 'Open containing folder', 'Open with',
                   'Add to collection', 'Move to collection'}

    def setUp(self):
        super().setUp()
        # What each label was translated from, as it is built, so that
        # the levels can be read in every catalogue's words.
        self.msgids = {}
        for module in (book_area, library_view):
            for name in ('_', 'pgettext'):
                translate = getattr(module, name)

                def recorded(*args, translate=translate):
                    label = translate(*args)
                    # The menu's own labels have a context; the same
                    # words without one are another place's.
                    if len(args) == 2 or label not in self.msgids:
                        self.msgids[label] = (args if len(args) == 2
                                              else (None, args[0]))
                    return label
                patcher = unittest.mock.patch.object(module, name, recorded)
                patcher.start()
                self.addCleanup(patcher.stop)
        prefs['openwith commands'] = [('Viewer', 'viewer %F', '', False)]
        backend.LibraryBackend().add_book(self.books[1])
        self._window(open_path=self.books[0])
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        self.window.actiongroup.get_action('hide_all').activate()
        self.window.show_library()
        pump()
        area = self._shown().book_area
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True), \
                unittest.mock.patch('mcomix.widgets.popup_at'):
            area.popup_book_menu()
        self.model = area._book_menu.get_menu_model()
        self.levels = menu_levels(self.model, 'covers')
        self.bar_model = self._shown()._view_button.get_popover().get_menu_model()
        menu_levels(self.bar_model, 'bar', self.levels)

    def test_each_item_on_its_top_level_has_a_letter_but_five(self):
        self.assertEqual(self.WITHOUT_KEY, {
            label for label in self.levels['covers'] if '_' not in label})
        self.assertIn(pgettext('Library covers menu', '_Back to the book'),
                      self.levels['covers'])

    def test_no_level_has_two_items_on_one_letter(self):
        mnemonic = test_messages.MnemonicTest._mnemonic
        for language in ['en'] + test_messages.languages():
            catalogue = (None if language == 'en'
                         else test_messages.load_catalogue(language))
            for level, labels in self.levels.items():
                with self.subTest(language=language, level=level):
                    taken = {}
                    for label in labels:
                        if catalogue is not None:
                            if label not in self.msgids:
                                # A name: a collection's, a folder's.
                                continue
                            context, msgid = self.msgids[label]
                            label = (catalogue.pgettext(context, msgid)
                                     if context else catalogue.gettext(msgid))
                        key = mnemonic(label)
                        if key is None:
                            continue
                        self.assertNotIn(key, taken, '%r and %r both answer '
                                         'to Alt+%s' % (taken.get(key),
                                                        label, key))
                        taken[key] = label

    def test_it_shows_the_keys_that_work_over_the_covers(self):
        keys = menu_keys(self.model)
        self.assertEqual('Return', keys['books.open'])
        self.assertEqual('<Control>a',
                         menu_keys(self.bar_model)['books.select-all'])
        actions = self.window.uimanager.actions
        self.assertEqual('F11',
                         keys[actions.detailed('leave_fullscreen')[0]])
        self.assertEqual('<Control>m', keys[actions.detailed('hide_all')[0]])


class ViewStartTest(_ViewWindowTest):

    def test_the_covers_take_the_keyboard_once_laid_out(self):
        """Given it before, while GTK made their cells for the columns
        that fit, they were made three times as slowly, and the start
        waited 55 ms more for its first cover in a library of 2000."""
        for path in self.books:
            backend.LibraryBackend().add_book(path)
        columns = []
        real = book_area._BookArea.take_keyboard

        def take_keyboard(area):
            columns.append(area._covers.get_max_columns())
            real(area)

        with unittest.mock.patch.object(book_area._BookArea,
                                        'take_keyboard', take_keyboard):
            self._window()
            self.assertTrue(wait_for(self.window.panel_has_keyboard))
        self.assertEqual(1, len(columns))
        self.assertGreater(columns[0], 1)


class CoversDrawnAgainTest(_ViewWindowTest):

    """A collection drawn again showed every cover in an entry and a
    cell built anew, 44 ms for 400 covers against 3 once the entries
    on show are kept.  What a kept entry shows has to be what a new
    one would."""

    def setUp(self):
        super().setUp()
        library = backend.LibraryBackend()
        for path in self.books:
            library.add_book(path)
        self._window()
        self.area = self._shown().book_area
        self.assertTrue(wait_for(lambda: len(self._entries()) == 2))
        self.assertTrue(wait_for(lambda: all(
            item.thumbnail is not None for item in self._entries())))

    def _entries(self):
        return list(self.area._each_item())

    def _again(self):
        self.area.display_covers(constants.COLLECTION_ALL)
        return self._entries()

    def _cells(self):
        """Each book's cell, by book id."""
        return {cell.list_item.get_item().uid: cell
                for cell in self.area._covers._each_cell()
                if cell.list_item.get_item() is not None}

    def test_a_cover_is_named_by_its_tooltip_and_to_a_screen_reader(self):
        """The covers carry no label, and their tooltip was empty: only
        the book selected was named, in the status bar."""
        names = {}
        for item in self._entries():
            names[item.uid] = os.path.basename(item.path)
        cells = self._cells()
        self.assertEqual(sorted(os.path.basename(path)
                                for path in self.books),
                         sorted(names.values()))
        for uid, cell in cells.items():
            self.assertEqual(names[uid], cell.get_tooltip_text())
            self.assertTrue(Gtk.test_accessible_has_property(
                cell, Gtk.AccessibleProperty.LABEL))

    def test_the_entries_on_show_are_kept_with_their_cells(self):
        before, cells = self._entries(), self._cells()
        self.assertEqual(2, len(cells))
        after = self._again()
        pump()
        self.assertEqual([id(item) for item in before],
                         [id(item) for item in after])
        self.assertEqual(cells, self._cells())

    def test_none_is_kept_once_the_covers_are_drawn_anew(self):
        before = {id(item) for item in self._entries()}
        self.area.load_covers()
        self.assertTrue(wait_for(lambda: len(self._entries()) == 2
                                 and not before & {id(item) for item in self._entries()}))

    def test_a_book_moved_meanwhile_has_an_entry_of_its_own(self):
        moved = self._entries()[0]
        moved.path += '.old'
        self.assertNotIn(moved, self._again())

    def test_what_is_shown_again_is_shown_from_the_top(self):
        """GTK keeps the place of the first entry: a search cleared,
        which brought back books before it, showed the covers from
        that one on."""
        library = backend.LibraryBackend()
        # The search looks at the path too.  A word the temporary
        # folder's name could hold - 'b0' did, one run in 200 - found
        # the two books of setUp() as well: mkdtemp() names it with
        # letters, digits and underscores, never a dash.
        for index in range(8):
            path = os.path.join(self.tmp_dir, 'b-%02d.zip' % index)
            shutil.copy(self.books[0], path)
            library.add_book(path)
        prefs['library cover size'] = constants.SIZE_HUGE
        view = self._shown()
        # Closing the search bar clears the filter and shows every book
        # (the view's _search_mode_changed), so the closings are recorded
        # and named in the message.
        closings = []
        view._search_box.connect(
            'notify::search-mode-enabled',
            lambda bar, _param: closings.append(bar.get_search_mode()))
        # The field is given the text as well: GTK's search entry says
        # "search-changed" again of its own accord, its text unchanged,
        # and the view then takes the filter from it.  With a filter set
        # behind the field's back, that put the empty field's None back
        # and showed all ten covers: on the CI once, under Wine in seven
        # runs of eight.
        view._search.set_text('b-0')
        view.filter_string = 'b-0'
        self.area.load_covers()
        adjustment = self.area.get_vadjustment()
        # Two waits, so that a failure says which of them timed out
        # and what it saw (one in a full suite under eight workers).
        self.assertTrue(wait_for(lambda: len(self._entries()) == 8),
                        (len(self._entries()), view.filter_string, closings))
        self.assertTrue(wait_for(lambda: adjustment.get_upper()
                                 > 2 * adjustment.get_page_size()),
                        (adjustment.get_upper(), adjustment.get_page_size()))
        first = self._entries()[0]
        view.filter_string = None
        view._search.set_text('')
        self._again()
        # GTK scrolls to the entry it keeps its place by at the layout.
        self.assertTrue(wait_frames(self.window))
        self.assertEqual(10, len(self._entries()))
        # Kept, and no longer first.
        self.assertIn(first, self._entries()[1:])
        self.assertEqual(0, adjustment.get_value())

    def test_a_clean_up_that_removes_nothing_does_not_draw_them_again(self):
        """Drawn again, they were shown from the top: the clean-up
        answers how many books it removed and how many it kept, and
        the pair read as true even when both were 0."""
        with unittest.mock.patch.object(self.area, 'display_covers',
                                        return_value=False) as shown:
            self.area._clean_up()
            pump()
        shown.assert_not_called()

    def test_a_clean_up_takes_out_a_book_whose_file_is_gone(self):
        os.remove(self.books[0])
        self.area._clean_up()
        self.assertTrue(wait_for(lambda: len(self._entries()) == 1))

    def test_nothing_stays_selected(self):
        self.area._covers.select_all()
        self._again()
        self.assertEqual([], self.area._covers.get_selected_positions())

    def test_a_book_read_since_has_its_cover_drawn_again(self):
        """The cover of a book read to the end carries a tick."""
        library = backend.LibraryBackend()
        book = library.get_book_by_path(self.books[0])
        book.set_last_read_page(book.pages)
        drawn = []
        with unittest.mock.patch.object(
                self.area._covers, 'redraw_item', side_effect=drawn.append):
            after = self._again()
        self.assertEqual([book.id], [item.uid for item in drawn])
        self.assertEqual(library.last_read_times()[book.id],
                         next(item.read for item in after
                              if item.uid == book.id))


class LibraryBarTest(_ViewWindowTest):

    """The covers' right-click menu held what acts on the library and on
    how the covers are shown as well as what acts on the books selected:
    twenty-seven items, the last thirteen out of reach without scrolling
    on a screen 600 pixels tall.  The library's bar above the covers
    holds the first kind."""

    def _bar_labels(self, view):
        return [child.get_label() for child in descendants(view._bar)
                if isinstance(child, Gtk.Button) and child.get_label()]

    def test_the_bar_acts_on_the_library_and_the_menu_on_the_books(self):
        backend.LibraryBackend().add_book(self.books[0])
        self._window()
        view = self._shown()
        self.assertTrue(view._bar.get_visible())
        self.assertEqual(['Collection list', '_Add…', '_Watched folders…'],
                         self._bar_labels(view))
        with unittest.mock.patch('mcomix.widgets.popup_at'):
            view.book_area.popup_book_menu()
        levels = menu_levels(view.book_area._book_menu.get_menu_model(),
                             'covers')
        bar_menu = menu_levels(view._view_button.get_popover()
                               .get_menu_model(), 'bar')['bar']
        self.assertEqual(['Collection', 'Reading state', 'Select boo_ks',
                          '_Sort', 'Cover si_ze'], bar_menu)
        for label in bar_menu + ['_Add…', '_Watched folders…', 'Search…',
                                 'Collection list']:
            self.assertNotIn(label, levels['covers'])
        # The buttons run the covers' menu's actions.
        with unittest.mock.patch.object(book_area.watchlist,
                                        'WatchListDialog') as dialog:
            button, = [child for child in descendants(view._bar)
                       if isinstance(child, Gtk.Button)
                       and child.get_label() == '_Watched folders…']
            button.emit('clicked')
        dialog.assert_called_once_with(view)

    def test_the_menu_offers_only_the_mark_that_changes_a_book(self):
        """Both Mark as read and Mark as unread were offered whatever
        the books selected were; the one that would change none is left
        out, as GNOME Files offers Star or Unstar."""
        library = backend.LibraryBackend()
        library.add_book(self.books[0])
        self._window()
        view = self._shown()
        self.assertTrue(wait_for(lambda: view.book_area.get_visible()))
        area = view.book_area
        area._covers.select_all()
        model = area._book_menu.get_menu_model()
        hidden = {}
        for _level, label, item in _menu_items(model):
            hidden[label] = item.get_attribute_value('hidden-when', None)

        def offered():
            with unittest.mock.patch('mcomix.widgets.popup_at'):
                area.popup_book_menu()
            return {name for name in ('mark-read', 'mark-unread')
                    if area.actions.lookup_action(name).get_enabled()}

        self.assertEqual({'mark-read'}, offered())
        for label in ('_Mark as read', 'Mark as u_nread'):
            self.assertEqual('action-disabled', hidden[label].get_string())
        book = library.get_book_by_path(self.books[0])
        book.set_last_read_page(1)
        self.assertEqual({'mark-read', 'mark-unread'}, offered())
        book.set_last_read_page(book.pages)
        self.assertEqual({'mark-unread'}, offered())

    def test_no_bar_over_the_empty_library(self):
        """Its page offers Add… and Watched folders… itself, and there
        is nothing to search, sort or pick."""
        self._window()
        view = self._shown()
        self.assertTrue(view._empty.get_visible())
        self.assertFalse(view._bar.get_visible())
        view.add_books([self.books[0]])
        self.assertTrue(wait_for(lambda: view.book_area.get_visible()))
        self.assertTrue(view._bar.get_visible())

    def test_quitting_ends_the_adding_of_books(self):
        """The batch went on into the database, closed by then."""
        self._window()
        view = self._shown()
        with unittest.mock.patch.multiple(add_progress_dialog,
                                          _STRETCH=0, _PAUSE=1), \
                unittest.mock.patch.object(view.backend, 'add_book',
                                           return_value=True) as add_book:
            view.add_books(['/comics/%d.cbz' % n for n in range(1000)])
            self.assertTrue(wait_for(lambda: add_book.called))
            with self.assertNoLogs('mcomix', 'ERROR'):
                self.close_main_window()
                added = add_book.call_count
                self.assertLess(added, 1000)
                wait_for(lambda: add_book.call_count > added, seconds=0.2)
            self.assertEqual(added, add_book.call_count)

    def test_hide_all_puts_the_bar_away_in_fullscreen_too(self):
        backend.LibraryBackend().add_book(self.books[0])
        prefs['hide all in fullscreen'] = True
        self._window()
        view = self._shown()
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True):
            self.window.follow_hiding()
            self.window.draw_image()
            pump()
            self.assertFalse(view._bar.get_visible())
        self.window.follow_hiding()
        self.window.draw_image()
        pump()
        self.assertTrue(view._bar.get_visible())


class BarsPutAwayTest(_ViewWindowTest):

    def test_the_keyboard_stays_with_the_covers_when_the_menubar_goes(self):
        """View > Fullscreen chosen with the mouse left the keyboard on
        the menubar, which "Hide all in fullscreen" then put away: GTK
        gave it to the first thing it found, the list of collections,
        and the arrow keys moved among collections, not covers.  F11,
        which never reached the menubar, kept it on the covers."""
        backend.LibraryBackend().add_book(self.books[0])
        prefs['hide all in fullscreen'] = True
        self._window()
        view = self._shown()
        self.assertTrue(wait_for(lambda: view.book_area.get_visible()))
        first = self.window.menubar.get_first_child()
        while first is not None and not first.get_focusable():
            first = first.get_first_child()
        self.assertIsNotNone(first)
        first.grab_focus()
        self.assertIs(first, self.window.get_focus())
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True):
            self.window.follow_hiding()
            self.window.draw_image()
            pump()
            self.assertFalse(self.window.menubar.get_visible())
            focus = self.window.get_focus()
            self.assertTrue(focus is not None
                            and focus.is_ancestor(view.book_area), focus)


class ViewSearchTest(_ViewWindowTest):

    """There was no way to find a book on the covers the window shows
    while no book is open by its name: the library's own window, gone
    since, searched.  CTRL+F, or typing over the covers, opens a search
    bar above them, which looks among every book."""

    def setUp(self):
        super().setUp()
        library = backend.LibraryBackend()
        for path in self.books:
            library.add_book(path)
        # The zip was read: the library shows "Recent", which holds it
        # alone.
        library.add_book_to_collection(
            library.get_book_by_path(self.books[0]).id,
            constants.COLLECTION_RECENT)
        self._window()
        self.view = self._shown()
        self.assertEqual([self.books[0]], self.view.book_area.shown_paths())
        # The field slides in over a quarter of a second, which the
        # tests that look at it laid out waited out; shown at once, it
        # is where it is when animations are off, as on the Windows
        # runner.
        self.view._search_box.get_first_child().set_transition_duration(0)

    def _search_for(self, text):
        self.view._search.set_text(text)
        # At once, rather than once the typing pauses.
        self.view._search.emit('activate')

    def _field_has_focus(self):
        return wait_for(self.view.search_has_focus)

    def test_ctrl_f_opens_the_search_field_with_the_keyboard(self):
        self.assertFalse(self.view._search_box.get_search_mode())
        self._press_over_covers(Gdk.KEY_f, Gdk.ModifierType.CONTROL_MASK)
        self.assertTrue(self.view._search_box.get_search_mode())
        self.assertTrue(self._field_has_focus())

    def test_ctrl_m_puts_the_bars_away_and_back_over_the_covers(self):
        """CTRL+M showed the menubar alone: it brought the bars back from
        Hide all but could not put them away again, and over the covers
        the I key is search text.  It is Hide all's, both ways, and
        leaves each bar's own setting as it was."""
        self.window.activate_action('win.menubar', None)
        pump()
        self.assertFalse(prefs['show menubar'])
        self.assertTrue(prefs['show toolbar'])
        hide_all = self.window.actiongroup.get_action('hide_all')
        for hidden in (True, False):
            self._press_over_covers(Gdk.KEY_m, Gdk.ModifierType.CONTROL_MASK)
            pump()
            self.assertEqual(hidden, hide_all.get_active())
            self.assertEqual(not hidden, self.window.toolbar.get_visible())
            self.assertFalse(self.window.menubar.get_visible())
        self.assertFalse(prefs['show menubar'])
        self.assertTrue(prefs['show toolbar'])
        self.assertFalse(self.view._search_box.get_search_mode())

    def test_ctrl_m_brings_the_bars_back_where_each_is_turned_off(self):
        """With the menubar, toolbar and statusbar each turned off, Hide
        all put away and brought back only the scrollbars, and over the
        covers there was no menu left to bring the bars back with: the
        press that would change nothing turns the three on."""
        for preference in ('show menubar', 'show toolbar', 'show statusbar'):
            prefs[preference] = False
        hide_all = self.window.actiongroup.get_action('hide_all')
        for hiding in (False, True):
            with self.subTest(hiding=hiding):
                prefs['hide all'] = hiding
                hide_all.show_active(hiding)
                self.window.draw_image()
                pump()
                self.assertFalse(self.window.toolbar.get_visible())
                self._press_over_covers(
                    Gdk.KEY_m, Gdk.ModifierType.CONTROL_MASK)
                pump()
                self.assertFalse(prefs['hide all'])
                self.assertFalse(hide_all.get_active())
                for bar in (self.window.menubar, self.window.toolbar,
                            self.window.statusbar):
                    self.assertTrue(bar.get_visible())
                self.assertTrue(prefs['show toolbar'])
                for preference in ('show menubar', 'show toolbar',
                                   'show statusbar'):
                    prefs[preference] = False

    def test_in_fullscreen_it_brings_them_back_until_fullscreen_ends(self):
        """There the press ends the hiding fullscreen asked for, and
        leaves the window's own Hide all as it was."""
        for preference in ('show menubar', 'show toolbar', 'show statusbar'):
            prefs[preference] = False
        prefs['hide all'] = False
        prefs['hide all in fullscreen'] = True
        hide_all = self.window.actiongroup.get_action('hide_all')
        with unittest.mock.patch.object(type(self.window), 'is_fullscreen',
                                        return_value=True):
            self.window.event_handler.window_state_event(self.window, None)
            pump()
            self.assertTrue(hide_all.get_active())
            self._press_over_covers(Gdk.KEY_m, Gdk.ModifierType.CONTROL_MASK)
            pump()
            self.assertFalse(hide_all.get_active())
            for bar in (self.window.menubar, self.window.toolbar,
                        self.window.statusbar):
                self.assertTrue(bar.get_visible())
        self.assertFalse(prefs['hide all'])
        self.assertTrue(prefs['hide all in fullscreen'])
        for preference in ('show menubar', 'show toolbar', 'show statusbar'):
            self.assertTrue(prefs[preference], preference)

    def _reveal_the_field(self):
        """Open the search field and wait until it is laid out.  Where
        animations are off, as on the Windows runner, the revealer says
        its child is revealed before the child has a size."""
        self.view.search()
        revealer = self.view._search_box.get_first_child()
        self.assertTrue(wait_for(revealer.get_child_revealed))
        self.assertTrue(wait_for(lambda: self.view._search.get_width() > 0))

    def test_the_field_lies_centred_on_the_covers_and_moves_none(self):
        """A bar across the whole view pushed every cover down as it
        opened and up as it closed.  The field lies on the covers as
        wide as what it holds, centred, and moves none; its row has as
        much room before the field as after the close button, where
        the bar's own close button left an empty patch before it."""
        def covers():
            return self.view.book_area.compute_bounds(self.window)[1]
        self.assertTrue(wait_for(lambda: self.view.book_area.get_height() > 0))
        before = covers().get_y()
        self._reveal_the_field()
        self.assertTrue(wait_frames(self.window))
        self.assertEqual(before, covers().get_y())
        bar = self.view._search_box.compute_bounds(self.window)[1]
        area = covers()
        self.assertLess(bar.get_width(), area.get_width() / 2)
        self.assertLess(abs((bar.get_x() + bar.get_width() / 2)
                            - (area.get_x() + area.get_width() / 2)), 2)
        self.assertLess(abs(bar.get_y() - area.get_y()), 2)
        # The bar's own close button kept an empty slot as wide as
        # itself before the field, to centre it: the row has its own.
        self.assertFalse(self.view._search_box.get_show_close_button())
        row = self.view._search.get_parent()
        close = row.get_last_child()
        self.assertEqual('window-close-symbolic', close.get_icon_name())
        ground = row.get_parent().compute_bounds(self.window)[1]
        field = self.view._search.compute_bounds(self.window)[1]
        end = close.compute_bounds(self.window)[1]
        self.assertLess(abs((field.get_x() - ground.get_x())
                            - (ground.get_x() + ground.get_width()
                               - end.get_x() - end.get_width())), 2)
        close.emit('clicked')
        self.assertFalse(self.view._search_box.get_search_mode())

    def test_typing_over_the_covers_starts_the_search(self):
        """A letter typed over the covers opened nothing: CTRL+F was the
        one way to the field.  GTK's search bar takes what is typed over
        the covers, keys with Ctrl or Alt, the arrows, Enter and Escape
        aside, and starts the search with it."""
        self.assertIs(self.view.book_area,
                      self.view._search_box.get_key_capture_widget())
        self.assertTrue(self.view._search.get_placeholder_text())

    def test_the_covers_start_under_the_bar(self):
        """A heading line, "Recent" or "All books", was a bar across the
        top of the window whenever no book was open: the covers start
        right under the library's bar, and at the top while Hide all has
        the bars put away."""
        self.assertTrue(wait_for(lambda: self.view.book_area.get_height() > 0))
        bar = self.view._bar.compute_bounds(self.window)[1]
        self.assertEqual(self.view.compute_bounds(self.window)[1].get_y(),
                         bar.get_y() - self.view._bar.get_margin_top())
        self.assertEqual(
            bar.get_y() + bar.get_height() + self.view._bar.get_margin_bottom(),
            self.view.book_area.compute_bounds(self.window)[1].get_y())
        self.window.actiongroup.get_action('hide_all').activate()
        pump()
        self.assertFalse(self.view._bar.get_visible())
        self.assertTrue(wait_for(lambda: self.view.compute_bounds(
            self.window)[1].get_y() == self.view.book_area.compute_bounds(
                self.window)[1].get_y()))
        self.window.actiongroup.get_action('hide_all').activate()
        pump()
        self.assertTrue(self.view._bar.get_visible())

    def test_the_bar_searches_and_picks_the_reading_state(self):
        """The search and the choice beside it were reached by CTRL+F
        alone, and no menu named either: the library's bar has a search
        button, in step with the field, and its menu the reading states,
        kept in step with the choice beside the field."""
        menu = self.view._view_button.get_popover().get_menu_model().get_item_link(
            0, Gio.MENU_LINK_SECTION)
        labels = [menu.get_item_attribute_value(index, 'label', None)
                  .get_string() for index in range(menu.get_n_items())]
        self.assertEqual(['Collection', 'Reading state'], labels)
        self.view._search_toggle.set_active(True)
        self.assertTrue(self.view._search_box.get_search_mode())
        self.assertTrue(self._field_has_focus())
        # Escape, or the field's close button, lets the button go.
        self.view._search_box.set_search_mode(False)
        self.assertFalse(self.view._search_toggle.get_active())
        self._press_over_covers(Gdk.KEY_f, Gdk.ModifierType.CONTROL_MASK)
        self.assertTrue(self.view._search_toggle.get_active())
        self.view._search_toggle.set_active(False)
        self.assertFalse(self.view._search_box.get_search_mode())

        states = menu.get_item_link(1, Gio.MENU_LINK_SUBMENU)
        self.assertEqual(4, states.get_n_items())
        self.view.activate_action('library.read-state',
                                  GLib.Variant('s', 'unread'))
        self.assertEqual(backend_types.ReadState.UNREAD,
                         self.view._read_state_chooser.get_value())
        self.assertEqual(backend_types.ReadState.UNREAD, self.view.read_state)
        self.view._read_state_chooser.set_value(
            backend_types.ReadState.FINISHED)
        self.assertEqual('finished',
                         self.view._read_state_action.get_state().get_string())

    def test_the_title_names_the_collection_on_show(self):
        """While the library was shown the window's title named the book
        hidden under it, or nothing, and with the list of collections
        hidden (the default) nothing on screen said which collection the
        covers were."""
        self.assertEqual('Recent – Library', self.window.get_title())
        self.view.search()
        self._search_for('tar')
        self.assertEqual('All books – Library', self.window.get_title())
        self.window.hide_panel(library_view.LibraryView)
        self.assertEqual(constants.APPNAME, self.window.get_title())

    def test_the_search_says_it_wants_every_word_typed(self):
        """Its tooltip spoke of "the specified text string in their full
        path", though the words typed are looked for one by one."""
        self.assertEqual(
            'Shows the books whose name or path contains every word typed, '
            'whatever the case.', self.view._search.get_tooltip_text())

    def test_a_search_looks_among_every_book(self):
        self.view.search()
        self._search_for('tar')
        self.assertEqual([self.books[1]], self.view.book_area.shown_paths())
        self.assertEqual(constants.COLLECTION_ALL, self.view.collection_area.get_current_collection())
        self._search_for('')
        self.assertEqual([self.books[0]], self.view.book_area.shown_paths())
        self.assertEqual(constants.COLLECTION_RECENT, self.view.collection_area.get_current_collection())

    def test_escape_closes_it_and_shows_the_covers_as_they_were(self):
        self.view.search()
        self.assertTrue(self._field_has_focus())
        self._search_for('tar')
        # What Escape does in a search field.
        self.view._search.emit('stop-search')
        self.assertFalse(self.view._search_box.get_search_mode())
        self.assertEqual('', self.view._search.get_text())
        self.assertEqual([self.books[0]], self.view.book_area.shown_paths())
        self.assertTrue(wait_for(self.window.panel_has_keyboard))
        self.assertFalse(self.view.search_has_focus())

    def test_closing_the_search_keeps_the_reading_state(self):
        """Closing the search set the reading state back to all books, so
        "Unread" could not stay on past a search: it stays, and the
        covers' menu goes on showing it."""
        self.view.activate_action('library.read-state',
                                  GLib.Variant('s', 'unread'))
        self.view.search()
        self._search_for('tar')
        self.view._search.emit('stop-search')
        self.assertEqual('', self.view._search.get_text())
        self.assertEqual(backend_types.ReadState.UNREAD, self.view.read_state)
        self.assertEqual(backend_types.ReadState.UNREAD,
                         self.view._read_state_chooser.get_value())
        self.assertEqual('unread',
                         self.view._read_state_action.get_state().get_string())

    def _drawings(self):
        """The list each drawing of the covers from now on adds its
        collection to."""
        drawn = []
        display = self.view.book_area.display_covers

        def record(collection):
            drawn.append(collection)
            return display(collection)

        patcher = unittest.mock.patch.object(
            self.view.book_area, 'display_covers', record)
        patcher.start()
        self.addCleanup(patcher.stop)
        return drawn

    def test_closed_without_a_search_it_leaves_the_covers_as_they_are(self):
        """Closing the field drew every cover anew, which scrolled them
        to the top and let go of the selection, with nothing searched
        for; a search, closed, drew them twice."""
        self.view.search()
        drawn = self._drawings()
        self.view._search.emit('stop-search')
        pump()
        self.assertEqual([], drawn)
        self.view.search()
        self._search_for('tar')
        pump()
        del drawn[:]
        self.view._search.emit('stop-search')
        pump()
        self.assertEqual([constants.COLLECTION_RECENT], drawn)

    def test_its_close_button_shows_every_cover_again_drawn_once(self):
        """Escape empties the field before the bar closes; the button
        closes it with the text still in, and the covers it held back
        come back."""
        self.view.search()
        self._search_for('tar')
        self.assertEqual([self.books[1]], self.view.book_area.shown_paths())
        drawn = self._drawings()
        close, = [widget for widget in descendants(self.view._search_box)
                  if isinstance(widget, Gtk.Button)
                  and widget.get_tooltip_text() == 'Close']
        close.emit('clicked')
        pump()
        self.assertFalse(self.view._search_box.get_search_mode())
        self.assertEqual('', self.view._search.get_text())
        self.assertIsNone(self.view.filter_string)
        self.assertEqual([self.books[0]], self.view.book_area.shown_paths())
        self.assertEqual([constants.COLLECTION_RECENT], drawn)

    def test_a_collection_picked_in_a_search_is_not_left_for_recent(self):
        """A search over "Recent" looks among every book and goes back
        to "Recent" once it is over.  Another collection picked in the
        meantime kept that in mind, and the next search over every book
        went to "Recent" at its end."""
        self.view.search()
        self._search_for('tar')
        pump()
        self.assertEqual(constants.COLLECTION_ALL,
                         self.view.collection_area.get_current_collection())
        self.view.activate_action(
            'library.collection',
            GLib.Variant('i', constants.COLLECTION_BOOKMARKS))
        self.view._search.emit('stop-search')
        pump()
        self.view.activate_action(
            'library.collection', GLib.Variant('i', constants.COLLECTION_ALL))
        pump()
        self.view.search()
        self._search_for('tar')
        pump()
        self.view._search.emit('stop-search')
        pump()
        self.assertEqual(constants.COLLECTION_ALL,
                         self.view.collection_area.get_current_collection())

    def test_letters_typed_into_it_are_not_shortcuts(self):
        executed = []
        manager = keybindings.keybinding_manager(self.window)
        with unittest.mock.patch.object(manager, 'execute',
                                        side_effect=executed.append):
            self.view.search()
            self.assertTrue(self._field_has_focus())
            for keyval in (Gdk.KEY_f, Gdk.KEY_space, Gdk.KEY_Escape):
                with self.subTest(key=Gdk.keyval_name(keyval)):
                    self.assertEqual(Gdk.EVENT_PROPAGATE,
                                     self._press(keyval))
            self.assertEqual([], executed)
            # Over the covers, f is the window's again.
            self.view.book_area.focus_covers()
            self.assertTrue(wait_for(
                lambda: not self.view.search_has_focus()))
            self._press_over_covers(Gdk.KEY_f)
            self.assertEqual(1, len(executed))

    def test_what_the_field_leaves_is_the_window_s(self):
        """F11 or CTRL+O, which a text field has no use for, come back
        up from it to the Shelf."""
        executed = []
        manager = keybindings.keybinding_manager(self.window)
        with unittest.mock.patch.object(manager, 'execute',
                                        side_effect=executed.append):
            self.view.search()
            self.assertTrue(self._field_has_focus())
            self.view._key_left(
                _Controller(), Gdk.KEY_F11,
                self.window.get_display().map_keyval(Gdk.KEY_F11)[1][0].keycode,
                Gdk.ModifierType(0))
            self.assertEqual(1, len(executed))


# vim: expandtab:sw=4:ts=4
