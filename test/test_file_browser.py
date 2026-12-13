"""Tests for the file browser that takes the place of GTK's file chooser."""

import contextlib
import errno
import os
import sys
import threading
import types
import unittest
import weakref
from unittest import mock

from gi.repository import Gdk, Gio, GLib, Graphene, Gtk

from mcomix import chooser_settings, constants, file_browser, i18n, tools
from mcomix import widgets
from mcomix.preferences import prefs

from . import MComixTest, pump, wait_for

#: The place at the top of every other: the root, or on Windows the
#: first drive.
_TOP = os.listdrives()[0] if sys.platform == 'win32' else os.sep


def _copied(widget, copy, read):
    """Run <copy>, then <read> what it put on <widget>'s clipboard.

    The test workers share one display, and so one clipboard: a test in
    another worker that copied something in between took it away, and
    the read failed with the format not supported, or would have
    answered with what that test copied.  So <copy> runs again until
    the clipboard is still this process's to read from, as GTK then
    reads it without asking the display.
    """
    clipboard = widget.get_clipboard()
    for _ in range(20):
        copy()
        if clipboard.is_local():
            return read(clipboard)
    raise AssertionError('the clipboard was taken after each copy')


def _read_text(clipboard):
    copied = []
    clipboard.read_text_async(
        None, lambda clipboard, result:
        copied.append(clipboard.read_text_finish(result)))
    assert wait_for(lambda: copied)
    return copied[0]


def _clipboard_text(widget, copy):
    """What <copy> puts on <widget>'s clipboard, as text."""
    return _copied(widget, copy, _read_text)


def _read_uris(clipboard):
    read = []
    clipboard.read_async(
        ['text/uri-list'], GLib.PRIORITY_DEFAULT, None,
        lambda clipboard, result: read.append(
            clipboard.read_finish(result)[0]))
    assert wait_for(lambda: read)
    data = read[0].read_bytes(65536, None).get_data().decode()
    return [line for line in data.splitlines() if line]


def _clipboard_uris(widget, copy):
    """The URIs <copy> puts on <widget>'s clipboard for another program,
    as a file manager reads them to paste the files."""
    return _copied(widget, copy, _read_uris)


@contextlib.contextmanager
def _taken_up_away():
    """Each thread but the main one that took up a weak reference the
    browser handed it: the last reference to a closed window could
    then be dropped there, away from the main thread."""
    threads = []

    class Recording(weakref.ref):
        def __call__(self):
            if threading.current_thread() is not threading.main_thread():
                threads.append(threading.current_thread())
            return super().__call__()
    with mock.patch.object(file_browser, 'weakref',
                           types.SimpleNamespace(ref=Recording)):
        yield threads


class _BrowserCase(MComixTest):

    """A browser on screen, and a folder of the test's own to show."""

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.tmp_dir, 'shelf')
        os.mkdir(self.folder)
        self.browser = file_browser.FileBrowser()
        self.addCleanup(self.browser.release)
        self.window_holding(self.browser, (500, 400))

    def _make(self, *names, size=0):
        """Files under the test's folder; a name ending in / is a folder."""
        for name in names:
            path = os.path.join(self.folder, name)
            if name.endswith('/'):
                os.mkdir(path)
            else:
                with open(path, 'wb') as stream:
                    stream.write(b'x' * size)

    def _show(self, folder=None):
        """Show <folder>, the test's by default, once it has loaded."""
        self.browser.set_current_folder(folder or self.folder)
        self.assertTrue(wait_for(lambda: not self.browser.is_loading()))

    def _type_into_list(self, text, focus=True):
        """Hand <text> to the list, given the focus first by default, as
        its input method does once a key, or several, make it."""
        view = self.browser.files
        if focus:
            view.grab_focus()
        for controller in view.observe_controllers():
            if isinstance(controller, Gtk.EventControllerKey) and \
                    controller.get_im_context():
                controller.get_im_context().emit('commit', text)
                return
        self.fail('nothing takes what is typed into the list')

    def _shortcut(self, accelerator):
        """Do what pressing <accelerator> in the browser does."""
        for controller in self.browser.observe_controllers():
            if not isinstance(controller, Gtk.ShortcutController):
                continue
            for index in range(controller.get_n_items()):
                shortcut = controller.get_item(index)
                # One of the alternatives a trigger may hold.
                if accelerator in shortcut.get_trigger().to_string().split('|'):
                    shortcut.get_action().activate(
                        Gtk.ShortcutActionFlags(0), self.browser, None)
                    return
        self.fail('%s is not bound' % accelerator)


class FileBrowserTest(_BrowserCase):

    def test_folders_come_first_and_names_in_natural_order(self):
        self._make('p10.jpg', 'p2.jpg', 'P1.jpg', 'zeta/', 'Alpha/')
        self._show()
        self.assertEqual(['Alpha', 'zeta', 'P1.jpg', 'p2.jpg', 'p10.jpg'],
                         self.browser.shown_names())

    def test_files_are_listed_in_the_order_a_book_gives_its_pages(self):
        """By name as the reader has pages put in order: naturally, or as
        GLib orders file names, as GTK's chooser does, where chosen.
        GLib's key's bytes on Windows are no UTF-8, which once left the
        list in no order at all there."""
        names = ['Page 10.jpg', 'page 9.jpg', 'Page 1a.jpg', 'page_2.jpg',
                 'Page-3.jpg', 'page 03.jpg', 'm\u00b2.jpg', '[x].jpg',
                 '\u00c4rger.jpg', 'Zorro.jpg', 'apple.jpg']
        self._make(*names)
        natural = sorted(names, key=tools.natural_key)
        glib = sorted(names, key=tools.glib_order_key)
        # What the test tells apart, in whatever locale it runs.
        self.assertNotEqual(natural, glib)
        for sort_by, order in ((constants.SORT_NAME, natural),
                               (constants.SORT_NAME_GLIB, glib)):
            with self.subTest(sort_by=sort_by), \
                    mock.patch.dict(prefs, {'sort by': sort_by}):
                self.browser.set_current_folder(self.tmp_dir)
                self._show()
                self.assertEqual(order, self.browser.shown_names())

    def test_files_alike_in_the_column_sorted_by_come_by_name(self):
        """Not in the order the disk lists them."""
        for name in ('c', 'a', 'b'):
            self._make(name)
            os.utime(os.path.join(self.folder, name), (10 ** 9, 10 ** 9))
        self._show()
        for column in (1, 3):
            for order in (Gtk.SortType.ASCENDING, Gtk.SortType.DESCENDING):
                with self.subTest(column=column, order=order):
                    self.browser.listing.sort_by_column(
                        self.browser.listing.get_columns().get_item(column),
                        order)
                    self.assertEqual(['a', 'b', 'c'],
                                     self.browser.shown_names())

    def test_folders_stay_first_whatever_the_column(self):
        self._make('small', 'large', 'sub/')
        with open(os.path.join(self.folder, 'large'), 'wb') as stream:
            stream.write(b'x' * 4096)
        self._show()
        size = self.browser.listing.get_columns().get_item(1)
        for order, files in ((Gtk.SortType.ASCENDING, ['small', 'large']),
                             (Gtk.SortType.DESCENDING, ['large', 'small'])):
            with self.subTest(order=order):
                self.browser.listing.sort_by_column(size, order)
                self.assertEqual(['sub'] + files, self.browser.shown_names())

    def test_the_list_sorts_as_python_sorts_the_keys(self):
        """Each column sorts by text made of its key and compared in C:
        the order is the one Python puts the keys in, either way, with
        the folders first or among the files, and files alike by name."""
        self._make('alpha/', 'Zed/', 'b10.cbz', 'B2.cbz', 'a.cbz',
                   'm\u00b2.jpg', 'notes.txt', 'b2.cbz')
        for number, name in enumerate(sorted(os.listdir(self.folder))):
            path = os.path.join(self.folder, name)
            if not os.path.isdir(path):
                with open(path, 'wb') as stream:
                    stream.write(b'x' * (number % 3 * 100))
            os.utime(path, (10 ** 9 + number % 4, 10 ** 9 + number % 4))
        self._show()
        browser = self.browser
        infos = [browser._sorted.get_item(position)
                 for position in range(browser._sorted.get_n_items())]
        columns = browser.listing.get_columns()
        for first in (True, False):
            browser.set_sort_folders_first(first)
            for index in range(columns.get_n_items()):
                column = columns.get_item(index)
                for descending in (False, True):
                    with self.subTest(first=first, column=index,
                                      descending=descending):
                        browser.listing.sort_by_column(
                            column, Gtk.SortType.DESCENDING if descending
                            else Gtk.SortType.ASCENDING)
                        # Python's sort keeps the order of what it finds
                        # alike: the last key sorted by counts first.
                        expected = sorted(infos,
                                          key=browser._tiebreak_key)
                        expected.sort(key=browser._sort_by[column].key,
                                      reverse=descending)
                        if first:
                            expected.sort(key=file_browser._folder_key)
                        self.assertEqual(
                            [info.get_name() for info in expected],
                            browser.shown_names())

    def test_a_filter_never_hides_a_folder(self):
        self._make('notes.txt', 'page.jpg', 'docs/')
        self._show()
        jpeg = Gtk.FileFilter()
        jpeg.add_pattern('*.jpg')
        self.browser.set_filter(jpeg)
        self.assertEqual(['docs', 'page.jpg'], self.browser.shown_names())
        self.browser.set_filter(None)
        self.assertEqual(['docs', 'notes.txt', 'page.jpg'],
                         self.browser.shown_names())

    def test_hidden_files_and_backups_stay_out_until_asked_for(self):
        # A leading dot hides nothing on Windows, where a file is hidden
        # by its attribute; GLib marks no backup there either, and the
        # browser goes by the name.
        hidden = ['old~'] if sys.platform == 'win32' else ['.secret', 'old~']
        self._make('page.jpg', *hidden)
        self._show()
        self.assertEqual(['page.jpg'], self.browser.shown_names())
        self._shortcut('<Control>h')
        self.assertTrue(self.browser.get_show_hidden())
        self.assertEqual(sorted(hidden + ['page.jpg']),
                         sorted(self.browser.shown_names()))
        self._shortcut('<Control>h')
        self.assertEqual(['page.jpg'], self.browser.shown_names())

    def test_a_named_file_is_selected_once_its_folder_has_loaded(self):
        self._make('a.jpg', 'b.jpg', 'c.jpg')
        target = os.path.join(self.folder, 'b.jpg')
        self.browser.set_file(target)
        self.assertEqual([], self.browser.get_selected_paths())
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths() == [target]))

    def test_going_up_selects_the_folder_just_left(self):
        self._make('inner/')
        inner = os.path.join(self.folder, 'inner')
        self._show(inner)
        self._shortcut('<Alt>Up')
        self.assertEqual(self.folder, self.browser.get_current_folder())
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths() == [inner]))

    def test_back_and_forward_go_through_the_places_shown(self):
        self._make('a/', 'b/', 'c/')
        a, b, c = (os.path.join(self.folder, name) for name in 'abc')
        for folder in (a, b):
            self._show(folder)
        self._shortcut('<Alt>Left')
        self.assertEqual(a, self.browser.get_current_folder())
        self._shortcut('<Alt>Left')
        self.assertEqual(a, self.browser.get_current_folder())
        self._shortcut('<Alt>Right')
        self.assertEqual(b, self.browser.get_current_folder())
        self._shortcut('<Alt>Right')
        self.assertEqual(b, self.browser.get_current_folder())
        # Going somewhere new ends the way forward.
        self._shortcut('<Alt>Left')
        self._show(c)
        self._shortcut('<Alt>Right')
        self.assertEqual(c, self.browser.get_current_folder())
        self._shortcut('<Alt>Left')
        self.assertEqual(a, self.browser.get_current_folder())

    def test_back_into_the_folder_above_selects_the_folder_left(self):
        self._make('inner/')
        inner = os.path.join(self.folder, 'inner')
        self._show()
        self._show(inner)
        self._shortcut('<Alt>Left')
        self.assertEqual(self.folder, self.browser.get_current_folder())
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths() == [inner]))

    def test_back_goes_to_the_recent_files_too(self):
        with mock.patch.object(file_browser, 'recent_files_enabled',
                               return_value=True):
            self.browser.recent_manager = Gtk.RecentManager(
                filename=os.path.join(self.tmp_dir, 'recent.xbel'))
            self.browser.show_recent()
            self._show()
            self._shortcut('<Alt>Left')
            self.assertTrue(self.browser.is_recent())
            self._shortcut('<Alt>Right')
            self.assertEqual(self.folder, self.browser.get_current_folder())

    def test_the_mouse_s_back_and_forward_buttons_go_back_and_forward(self):
        self._make('a/')
        a = os.path.join(self.folder, 'a')
        self._show()
        self._show(a)
        clicks = {controller.get_button(): controller
                  for controller in self.browser.observe_controllers()
                  if isinstance(controller, Gtk.GestureClick)}
        clicks[8].emit('pressed', 1, 0.0, 0.0)
        self.assertEqual(self.folder, self.browser.get_current_folder())
        clicks[9].emit('pressed', 1, 0.0, 0.0)
        self.assertEqual(a, self.browser.get_current_folder())

    def test_the_keys_of_gtks_chooser_go_where_it_goes(self):
        self._make('inner/', 'inner/deeper/')
        deeper = os.path.join(self.folder, 'inner', 'deeper')
        self._show(deeper)
        self._shortcut('<Alt>KP_Up')
        self._shortcut('<Alt>Up')
        self.assertEqual(self.folder, self.browser.get_current_folder())
        # Back down the way going up kept, one folder at a time.
        self._shortcut('<Alt>Down')
        self.assertEqual(os.path.dirname(deeper),
                         self.browser.get_current_folder())
        self._shortcut('<Alt>KP_Down')
        self.assertEqual(deeper, self.browser.get_current_folder())
        self._shortcut('<Alt>Down')
        self.assertEqual(deeper, self.browser.get_current_folder())
        self._shortcut('<Alt>Home')
        self.assertEqual(GLib.get_home_dir(),
                         self.browser.get_current_folder())
        self._shortcut('<Alt>r')
        self.assertIsNone(self.browser.get_current_folder())
        # Nothing to go down to from the recent files.
        self._shortcut('<Alt>Down')
        self.assertIsNone(self.browser.get_current_folder())
        for key in ('<Alt>s', 'Find'):
            with self.subTest(key=key):
                self.browser.stop_search()
                self._shortcut(key)
                self.assertTrue(self.browser.search_button.get_active())

    def test_more_keys_of_gtks_chooser(self):
        """ALT+D, ALT+P, ALT and a digit, CTRL+V and "." as GTK's chooser
        binds them, and CTRL+L and CTRL+F toggling back; none was
        bound, and CTRL+L and CTRL+F only began."""
        self._make('one/', 'two/')
        self._show()
        one, two = (os.path.join(self.folder, name) for name in ('one', 'two'))
        with mock.patch.object(file_browser.GLib, 'get_user_special_dir',
                               return_value=two):
            self._shortcut('<Alt>d')
        self.assertEqual(two, self.browser.get_current_folder())
        # A desktop folder that is the home folder is none, as
        # xdg-user-dirs turns one off.
        with mock.patch.object(file_browser.GLib, 'get_user_special_dir',
                               return_value=one + os.sep), \
                mock.patch.object(file_browser.GLib, 'get_home_dir',
                                  return_value=one):
            self._shortcut('<Alt>d')
        self.assertEqual(two, self.browser.get_current_folder())
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        with open(bookmarks, 'w', encoding='utf-8') as written:
            written.write(''.join(Gio.File.new_for_path(path).get_uri() + '\n'
                                  for path in (two, one)))
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks):
            places.fill()
            self._shortcut('<Alt>2')
            self.assertEqual(one, self.browser.get_current_folder())
            self._shortcut('<Alt>1')
            self.assertEqual(two, self.browser.get_current_folder())
            self._shortcut('<Alt>0')
            self.assertEqual(two, self.browser.get_current_folder())
        self._shortcut('<Alt>p')
        self.assertTrue(file_browser._focus_in(places.listing))
        entry = self.browser.location_entry
        self._shortcut('<Control>l')
        self.assertIs(entry, self.browser._where.get_visible_child())
        self.assertTrue(file_browser._focus_in(entry))
        self._shortcut('<Control>l')
        self.assertIs(self.browser.path_bar,
                      self.browser._where.get_visible_child())
        self._shortcut('<Control>f')
        self.assertTrue(self.browser.search_button.get_active())
        self._shortcut('<Control>f')
        self.assertFalse(self.browser.search_button.get_active())
        # Anywhere in the browser, as GTK binds them; "/" and "~" were
        # taken in the list alone.
        for key, text in (('period', '.'), ('slash', '/'), ('KP_Divide', '/'),
                          ('asciitilde', '~')):
            with self.subTest(key=key):
                self._shortcut(key)
                self.assertEqual(text, entry.get_text())
                self.browser.hide_location()
        self._type_into_list('.')
        self.assertEqual('.', entry.get_text())
        self.browser.hide_location()
        self.browser.get_clipboard().set(one + '\n' + two)
        self._shortcut('<Control>v')
        self.assertTrue(wait_for(lambda: entry.get_text() == one))
        self.assertIs(entry, self.browser._where.get_visible_child())

    def test_the_line_beside_the_places_cuts_off_nothing(self):
        """Dragged right, the list keeps the width that the filter and
        the dialog's buttons under it need.  GTK gives a child no less
        than its minimum, and cuts off what goes past the paned
        instead."""
        paned = self.browser._paned
        files = paned.get_end_child()

        def bounds():
            found, rectangle = files.compute_bounds(paned)
            assert found
            return rectangle.get_x(), rectangle.get_x() + rectangle.get_width()
        self.assertTrue(wait_for(lambda: files.get_width() > 0))
        start = bounds()[0]
        paned.set_position(self.browser.get_width())
        self.assertTrue(wait_for(lambda: bounds()[0] > start))
        self.assertLessEqual(bounds()[1], paned.get_width())

    def test_tab_leaves_the_list(self):
        for view in (self.browser.listing, self.browser.grid):
            self.assertEqual(Gtk.ListTabBehavior.ITEM,
                             view.get_tab_behavior())

    def test_the_root_has_nothing_above_it(self):
        root = os.path.abspath(os.sep)
        self.browser.set_current_folder(root)
        self.browser.go_up()
        self.assertEqual(root, self.browser.get_current_folder())

    def test_several_files_are_selected_by_click_or_band(self):
        self._make('a.jpg', 'b.jpg', 'c.jpg')
        self._show()
        selection = self.browser.listing.selection
        selection.select_item(0, False)
        selection.select_item(2, False)
        self.assertEqual([os.path.join(self.folder, name)
                          for name in ('a.jpg', 'c.jpg')],
                         self.browser.get_selected_paths())
        # A band dragged out selects too, in both views.
        self.assertTrue(self.browser.listing.get_enable_rubberband())
        self.assertTrue(self.browser.grid.get_enable_rubberband())

    def test_it_says_when_the_selection_changes(self):
        self._make('a.jpg', 'b.jpg')
        self._show()
        heard = []
        self.browser.connect('selection-changed',
                             lambda browser: heard.append(
                                 browser.get_selected_paths()))
        self.browser.listing.unselect_all()
        del heard[:]
        self.browser.listing.select_only(1)
        self.assertEqual([[os.path.join(self.folder, 'b.jpg')]], heard)

    def test_activating_a_folder_goes_into_it_and_a_file_is_announced(self):
        self._make('inner/', 'page.jpg')
        self._show()
        opened = []
        self.browser.connect('file-activated',
                             lambda browser, path: opened.append(path))
        self.browser.listing.emit('activate', 1)
        self.assertEqual([os.path.join(self.folder, 'page.jpg')], opened)
        self.browser.listing.emit('activate', 0)
        self.assertEqual(os.path.join(self.folder, 'inner'),
                         self.browser.get_current_folder())
        self.assertEqual(1, len(opened))

    def test_it_keeps_up_with_the_folder(self):
        self._make('a.jpg')
        self._show()
        self._make('b.jpg')
        self.assertTrue(wait_for(
            lambda: self.browser.shown_names() == ['a.jpg', 'b.jpg']),
            self.browser.shown_names())

    def test_sizes_and_dates_are_shown_for_files_only(self):
        self._make('sub/')
        self._make('page.jpg', size=2000)
        self._show()
        texts = {}
        self.assertTrue(wait_for(lambda: self._cell_texts(texts) >= 2))
        self.assertEqual(['', ''], texts['sub'][:2])
        self.assertEqual(GLib.format_size(2000), texts['page.jpg'][0])
        self.assertTrue(texts['page.jpg'][2])

    def _cell_texts(self, texts):
        """Fill <texts> with each listed name's size and date as the
        cells show them; how many names were found."""
        for label in _labels(self.browser.listing):
            row = label.get_parent()
            if isinstance(row, Gtk.Box) and label.get_text():
                cells = _row_cells(row)
                if cells is not None:
                    texts[label.get_text()] = cells
        return len(texts)

    def test_release_stops_watching_the_folder(self):
        self._show()
        self.browser.release()
        self.assertIsNone(self.browser.get_current_folder())


class GridTest(_BrowserCase):

    def test_the_button_shows_a_grid_of_the_same_files_and_selection(self):
        self._make('a.cbz', 'b.cbz', 'inner/')
        self._show()
        browser = self.browser
        self.assertFalse(browser.is_grid())
        self.assertEqual('view-grid-symbolic',
                         browser.view_button.get_icon_name())
        browser.listing.select_only(1)
        browser.listing.selection.select_item(2, False)
        browser.view_button.emit('clicked')
        self.assertTrue(browser.is_grid())
        self.assertIs(browser.grid, browser.files)
        self.assertEqual('view-list-symbolic',
                         browser.view_button.get_icon_name())
        # Each cell under its file's name.
        self.assertTrue(wait_for(lambda: self._grid_names()))
        self.assertEqual(['inner', 'a.cbz', 'b.cbz'], self._grid_names())
        # All of the selection, not its first alone.
        self.assertEqual([1, 2], browser.grid.get_selected_positions())
        self.assertEqual([os.path.join(self.folder, name)
                          for name in ('a.cbz', 'b.cbz')],
                         browser.get_selected_paths())
        opened = []
        browser.connect('file-activated', lambda _b, path: opened.append(path))
        browser.grid.emit('activate', 1)
        self.assertEqual([os.path.join(self.folder, 'a.cbz')], opened)
        browser.grid.emit('activate', 0)
        self.assertEqual(os.path.join(self.folder, 'inner'),
                         browser.get_current_folder())
        # The hidden view has no files to build cells for; it built a
        # cell for each as they came, went and were filtered.
        self.assertIsNone(browser.listing.get_model())
        browser.view_button.emit('clicked')
        self.assertIs(browser.listing, browser.files)
        self.assertIsNone(browser.grid.get_model())
        self.assertIs(browser.listing.selection, browser.listing.get_model())

    def _grid_names(self):
        return [widget.get_text()
                for widget in widgets.descendants(self.browser.grid)
                if isinstance(widget, Gtk.Label)]

    def test_the_next_browser_shows_what_the_last_one_was_left_at(self):
        self.browser.show_grid(True)
        self.browser.set_show_hidden(True)
        self.browser.set_sort_folders_first(False)
        self.browser.listing.sort_by_column(self.browser.size_column,
                                            Gtk.SortType.DESCENDING)
        self.assertEqual('grid', chooser_settings.store().get('view-type'))
        other = file_browser.FileBrowser()
        self.addCleanup(other.release)
        self.assertTrue(other.is_grid())
        self.assertTrue(other.get_show_hidden())
        self.assertFalse(other.get_sort_folders_first())
        sorter = other.listing.get_sorter()
        self.assertIs(other.size_column, sorter.get_primary_sort_column())
        self.assertEqual(Gtk.SortType.DESCENDING,
                         sorter.get_primary_sort_order())

    def test_folders_go_among_the_files_when_so_chosen(self):
        self._make('a.cbz', 'b/', 'c.cbz')
        self._show()
        self.assertEqual(['b', 'a.cbz', 'c.cbz'], self.browser.shown_names())
        self.browser.set_sort_folders_first(False)
        self.assertEqual(['a.cbz', 'b', 'c.cbz'], self.browser.shown_names())

    def test_the_size_and_type_columns_shown_as_kept(self):
        self.assertTrue(self.browser.size_column.get_visible())
        self.assertTrue(self.browser.type_column.get_visible())
        chooser_settings.store().set('show-size-column', False)
        chooser_settings.store().set('show-type-column', False)
        other = file_browser.FileBrowser()
        self.addCleanup(other.release)
        self.assertFalse(other.size_column.get_visible())
        self.assertFalse(other.type_column.get_visible())

    def test_what_an_input_method_makes_in_the_list_or_grid_is_searched(self):
        # A dead key and the letter after it make one letter, which only
        # an input method composes: the key's own value is the bare
        # letter.
        self._make('apple.cbz')
        self._show()
        for grid in (False, True):
            with self.subTest(grid=grid):
                self.browser.show_grid(grid)
                self._type_into_list('é')
                self.assertEqual('é', self.browser.search_entry.get_text())
                self.assertTrue(self.browser.search_button.get_active())
                # What it hands over once the focus has left is not
                # added.
                self._type_into_list('´', focus=False)
                self.assertEqual('é', self.browser.search_entry.get_text())
                self.browser.search_entry.emit('stop-search')

    def test_the_list_composes_without_the_desktop_s_input_method(self):
        """A list or grid that took the desktop's input method had every
        key sent through it on Wayland, and under sway with Fcitx 5 a
        held arrow or Page key moved the selection once and no
        further.  GTK's own composing is all the list needs."""
        for grid in (False, True):
            with self.subTest(grid=grid):
                self.browser.show_grid(grid)
                composers = [
                    controller.get_im_context()
                    for controller in self.browser.files.observe_controllers()
                    if isinstance(controller, Gtk.EventControllerKey)
                    and controller.get_im_context()]
                self.assertEqual(1, len(composers))
                self.assertIsInstance(composers[0], Gtk.IMContextSimple)


class PathBarTest(_BrowserCase):

    def _buttons(self):
        bar = self.browser.path_bar
        return [button for button in _children(bar.get_child().get_child())]

    def test_one_button_for_each_folder_on_the_way_the_shown_one_marked(self):
        self._make('inner/')
        inner = os.path.join(self.folder, 'inner')
        self._show(inner)
        buttons = self._buttons()
        on_the_way = []
        step = inner
        while True:
            on_the_way.insert(0, step)
            if os.path.dirname(step) == step:
                break
            step = os.path.dirname(step)
        self.assertEqual(on_the_way, [b.get_tooltip_text() for b in buttons])
        self.assertEqual([False] * (len(buttons) - 1) + [True],
                         [b.get_active() for b in buttons])

    def test_the_marked_folder_is_scrolled_into_view(self):
        """Where the bar is too narrow for every button, the one marked
        is scrolled into view, going down and going back up."""
        deep = self.folder
        for level in range(8):
            deep = os.path.join(deep, '%d' % level + 'x' * 12)
        os.makedirs(deep)
        bar = self.browser.path_bar
        adjustment = bar.get_hadjustment()

        def in_view(path):
            button = next(button for button in self._buttons()
                          if button.get_tooltip_text() == path)
            # Where the viewport shows it, scrolled as it is.
            found, bounds = button.compute_bounds(bar.get_child())
            return (found and bar.get_width() > 0
                    and bounds.get_x() >= -1
                    and bounds.get_x() + bounds.get_width()
                    <= bar.get_width() + 1)

        self._show(deep)
        self.assertTrue(wait_for(lambda: in_view(deep)))
        self.assertGreater(adjustment.get_value(), 0)
        self._show(self.folder)
        self.assertTrue(wait_for(lambda: in_view(self.folder)))
        self.assertEqual(len(self._buttons()) - 9, [
            button.get_tooltip_text() for button in self._buttons()
        ].index(self.folder), 'the buttons below were not kept')

    def test_a_folder_clicked_above_selects_the_one_left(self):
        """A click on a folder above in the path bar selected nothing,
        where Alt+Up selects the folder left, as GTK's bar does; a
        hidden one is shown, hidden files with it."""
        # Windows hides no name for its dot, but a backup's.
        name = 'hid~' if sys.platform == 'win32' else '.hid'
        self._make('inner/', 'inner/deep/', name + '/', name + '/below/')
        inner = os.path.join(self.folder, 'inner')
        self._show(os.path.join(inner, 'deep'))
        self._buttons()[-3].emit('clicked')
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths() == [inner]))
        self._buttons()[-1].emit('clicked')
        self.assertTrue(wait_for(lambda: self.browser.get_current_folder()
                                 == os.path.join(inner, 'deep')))
        self.assertEqual([], self.browser.get_selected_paths())
        self.browser.set_show_hidden(False)
        hidden = os.path.join(self.folder, name)
        self._show(os.path.join(hidden, 'below'))
        self._buttons()[-3].emit('clicked')
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths() == [hidden]))
        self.assertTrue(self.browser._show_hidden)

    def test_going_up_keeps_the_way_back_down(self):
        self._make('inner/')
        inner = os.path.join(self.folder, 'inner')
        self._show(inner)
        count = len(self._buttons())
        self.browser.go_up()
        buttons = self._buttons()
        self.assertEqual(count, len(buttons))
        self.assertTrue(buttons[-2].get_active())
        buttons[-1].emit('clicked')
        self.assertEqual(inner, self.browser.get_current_folder())
        self.assertTrue(self._buttons()[-1].get_active())

    def test_a_folder_in_home_starts_at_home_as_in_gtks_chooser(self):
        home = os.path.expanduser('~')
        # GLib keeps the home folder of the first test that asked.
        patcher = mock.patch.object(file_browser.GLib, 'get_home_dir',
                                    return_value=home)
        patcher.start()
        self.addCleanup(patcher.stop)
        downloads = os.path.join(home, 'Downloads')
        os.mkdir(downloads)
        self._show(downloads)
        buttons = self._buttons()
        self.assertEqual([home, downloads],
                         [b.get_tooltip_text() for b in buttons])
        self.assertEqual('user-home-symbolic',
                         buttons[0].get_child().get_first_child()
                         .get_icon_name())
        # Above home, the way goes from the top, and still back down.
        self._show(os.path.dirname(home))
        tips = [b.get_tooltip_text() for b in self._buttons()]
        self.assertEqual([os.path.dirname(home), home, downloads], tips[-3:])
        self.assertEqual(os.path.dirname(tips[0]), tips[0])
        self.assertTrue(self._buttons()[-3].get_active())

    def test_a_drive_or_share_mounted_starts_at_its_root_by_its_name(self):
        # A share's FUSE path climbs through GVfs' own folders, named
        # smb-share:server=nas,share=comics; Windows allows no colon.
        share = os.path.join(self.folder, 'smb-share,server=nas,share=comics')
        inner = os.path.join(share, 'Batman')
        os.makedirs(inner)
        mount = mock.Mock(spec=Gio.Mount)
        mount.get_root.return_value = Gio.File.new_for_path(share)
        mount.get_name.return_value = 'comics on nas'
        mount.get_symbolic_icon.return_value = Gio.ThemedIcon.new(
            'folder-remote-symbolic')
        monitor = mock.Mock(spec=Gio.VolumeMonitor)
        monitor.get_mounts.return_value = [mount]
        with mock.patch.object(file_browser.Gio.VolumeMonitor, 'get',
                               return_value=monitor):
            self._show(inner)
        buttons = self._buttons()
        self.assertEqual([share, inner],
                         [b.get_tooltip_text() for b in buttons])
        icon, label = _children(buttons[0].get_child())
        self.assertEqual('comics on nas', label.get_label())
        self.assertIs(mount.get_symbolic_icon.return_value, icon.get_gicon())
        # Above it, the way goes from the top, and still back down.
        self._show(self.folder)
        tips = [b.get_tooltip_text() for b in self._buttons()]
        self.assertEqual([self.folder, share, inner], tips[-3:])

    def test_a_click_on_the_folder_shown_keeps_it_marked(self):
        self._show()
        last = self._buttons()[-1]
        self.assertTrue(last.get_active())
        # A click toggles the button off before the handler runs.
        last.emit('clicked')
        self.assertTrue(self._buttons()[-1].get_active())

    def test_jumping_up_past_the_first_button_leaves_no_gap(self):
        home = os.path.expanduser('~')
        inner = os.path.join(home, 'inner')
        os.mkdir(inner)
        self._show(inner)
        top = os.path.abspath(os.sep)
        self._show(top)
        tips = [b.get_tooltip_text() for b in self._buttons()]
        self.assertEqual(top, tips[0])
        self.assertEqual(inner, tips[-1])
        for parent, child in zip(tips, tips[1:]):
            self.assertEqual(parent, os.path.dirname(child))
        self.assertTrue(self._buttons()[0].get_active())


class LocationTest(_BrowserCase):

    def _key(self, keyval):
        return self.browser._location_key(None, keyval, 0,
                                          Gdk.ModifierType(0))

    def _typed(self, text):
        self.browser.show_location(text)
        self.browser.location_entry.emit('activate')

    def test_ctrl_l_offers_the_folder_shown_to_type_from(self):
        self._show()
        self._shortcut('<Control>l')
        entry = self.browser.location_entry
        self.assertIs(entry, self.browser._where.get_visible_child())
        self.assertEqual(os.path.join(self.folder, ''), entry.get_text())
        self.assertEqual(len(entry.get_text()), entry.get_position())
        self.assertFalse(entry.get_selection_bounds(),
                         'the next key would replace the path')

    def test_a_slash_or_tilde_typed_into_the_list_starts_a_path(self):
        self._show()
        for text in ('/', '~'):
            with self.subTest(text=text):
                self._type_into_list(text)
                self.assertEqual(text, self.browser.location_entry.get_text())
                self._key(Gdk.KEY_Escape)
                self.assertIs(self.browser.path_bar,
                              self.browser._where.get_visible_child())

    def test_a_typed_folder_is_shown(self):
        self._make('inner/')
        self._show()
        self._typed('inner')
        self.assertEqual(os.path.join(self.folder, 'inner'),
                         self.browser.get_current_folder())
        self.assertIs(self.browser.path_bar,
                      self.browser._where.get_visible_child())

    def test_a_location_being_typed_gives_way_to_another_folder(self):
        """Ctrl+L, then a place or a folder gone into: the path typed for
        the folder before stayed, and Open went back to it."""
        self._make('inner/')
        self._show()
        self.browser.show_location()
        self.browser.set_current_folder(os.path.join(self.folder, 'inner'))
        self.assertIs(self.browser.path_bar,
                      self.browser._where.get_visible_child())
        self.assertIsNone(self.browser.typed_path())
        self.browser.show_location(os.path.join(self.folder, 'x'))
        self.browser.show_recent()
        self.assertIsNone(self.browser.typed_path())

    def test_a_file_picked_in_the_list_is_named_in_the_location(self):
        """As in GTK's chooser, while the location is shown and not being
        typed into; not for a folder, nor for several."""
        self._make('a.cbz', 'b.cbz', 'inner/')
        self._show()
        entry = self.browser.location_entry
        listing = self.browser.listing
        names = self.browser.shown_names()
        self.browser.show_location()
        typed = entry.get_text()
        listing.select_only(names.index('b.cbz'))
        self.assertEqual(typed, entry.get_text(), 'replaced while typed into')
        listing.grab_focus()
        listing.select_only(names.index('a.cbz'))
        self.assertEqual('a.cbz', entry.get_text())
        self.assertEqual(os.path.join(self.folder, 'a.cbz'),
                         self.browser.typed_path())
        # The name given goes again where several are picked, or a
        # folder: Open then opened the one file named.
        for picked in ([names.index('inner')],
                       [names.index('a.cbz'), names.index('b.cbz')]):
            with self.subTest(picked=picked):
                listing.select_only(names.index('b.cbz'))
                listing.select_only(picked[0])
                for position in picked[1:]:
                    listing.selection.select_item(position, False)
                self.assertEqual('', entry.get_text())
                self.assertIsNone(self.browser.typed_path())
        entry.set_text('typed.cbz')
        listing.select_only(names.index('inner'))
        self.assertEqual('typed.cbz', entry.get_text(), 'a name typed went')
        self.browser.hide_location()
        listing.select_only(names.index('b.cbz'))
        self.assertEqual('typed.cbz', entry.get_text())

    def test_a_location_copied_as_a_uri_is_taken(self):
        """As a file manager copies it: escaped, from file://."""
        self._make('a book/', 'a book/page 1.jpg')
        self._show(self.tmp_dir)
        opened = []
        self.browser.connect('file-activated',
                             lambda browser, path: opened.append(path))
        target = os.path.join(self.folder, 'a book', 'page 1.jpg')
        self._typed(GLib.filename_to_uri(target, None))
        self.assertEqual([target], opened)
        # One with no file behind it here is not found.
        self._typed('sftp://example.invalid/page.jpg')
        self.assertTrue(self.browser.location_entry.has_css_class('error'))
        self.assertEqual([target], opened)

    def test_dropped_files_are_gone_to(self):
        """As in GTK's chooser: a folder dropped alone is shown, and
        otherwise the first file is selected in its folder."""
        self._make('inner/', 'inner/a.jpg', 'inner/b.jpg')
        self._show(self.tmp_dir)
        inner = os.path.join(self.folder, 'inner')
        self.assertTrue(any(
            isinstance(controller, Gtk.DropTarget) for controller
            in self.browser._views.get_parent().observe_controllers()))

        def drop(*paths):
            files = Gdk.FileList.new_from_list(
                [Gio.File.new_for_path(path) for path in paths])
            self.assertTrue(self.browser._dropped(None, files, 0, 0))
            # The answer comes later.
            self.assertEqual(self.tmp_dir, self.browser.get_current_folder())
        drop(inner)
        self.assertTrue(wait_for(
            lambda: self.browser.get_current_folder() == inner))
        # The others in the first one's folder are selected too, as in
        # GTK's chooser; the first alone was.  A drop that comes later
        # cancels an earlier one still asking, which could otherwise
        # land after it.
        self.browser.set_current_folder(self.tmp_dir)
        drop(self.folder)
        asking = self.browser._drop_query
        drop(os.path.join(inner, 'b.jpg'), os.path.join(inner, 'a.jpg'),
             os.path.join(self.folder, 'elsewhere.jpg'))
        self.assertTrue(asking.is_cancelled())
        self.assertTrue(wait_for(lambda: self.browser.get_selected_paths()
                                 == [os.path.join(inner, 'a.jpg'),
                                     os.path.join(inner, 'b.jpg')]))
        self.browser.set_current_folder(self.tmp_dir)
        drop(self.folder, inner)
        self.assertTrue(wait_for(lambda: self.browser.get_selected_paths()
                                 == [self.folder]))
        # The first one filtered out (or hidden, which a dot does not
        # make on Windows): none of the others was selected.
        self._make('inner/notes.txt')
        pictures = Gtk.FileFilter()
        pictures.add_pattern('*.jpg')
        self.browser.set_filter(pictures)
        self.browser.set_current_folder(self.tmp_dir)
        drop(os.path.join(inner, 'notes.txt'), os.path.join(inner, 'b.jpg'))
        self.assertTrue(wait_for(lambda: self.browser.get_selected_paths()
                                 == [os.path.join(inner, 'b.jpg')]))

    def test_a_typed_file_is_selected_and_opened(self):
        self._make('page.jpg')
        self._show(self.tmp_dir)
        opened = []
        self.browser.connect('file-activated',
                             lambda browser, path: opened.append(path))
        target = os.path.join(self.folder, 'page.jpg')
        self._typed(target)
        self.assertEqual([target], opened)
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths() == [target]))

    def test_a_path_that_is_not_there_is_kept_and_marked(self):
        self._show()
        self._typed('no-such-file')
        entry = self.browser.location_entry
        self.assertEqual('no-such-file', entry.get_text())
        self.assertTrue(entry.has_css_class('error'))
        entry.set_text('no-such')
        self.assertFalse(entry.has_css_class('error'))

    def test_tab_completes_as_far_as_the_names_agree(self):
        self._make('chapter-01.cbz', 'chapter-02.cbz', 'covers/', '.cache/')
        self._show()
        entry = self.browser.location_entry
        for typed, completed in (('cha', 'chapter-0'), ('cov', 'covers' + os.sep),
                                 ('.c', '.cache' + os.sep)):
            with self.subTest(typed=typed):
                self.browser.show_location(typed)
                self.assertTrue(self._key(Gdk.KEY_Tab))
                self.assertEqual(completed, entry.get_text())
        self.browser.show_location('cha')
        self.assertFalse(self.browser._location_key(
            None, Gdk.KEY_Tab, 0, Gdk.ModifierType.CONTROL_MASK),
            'Ctrl+Tab completed rather than moving the focus on')
        self.assertEqual('cha', entry.get_text())
        self.browser.show_location('')
        self.assertTrue(self._key(Gdk.KEY_Tab), 'hidden names counted')
        self.assertEqual('c', entry.get_text())
        for typed in ('chapter-0', 'x', 'c'):
            with self.subTest(typed=typed):
                self.browser.show_location(typed)
                self.assertFalse(self.browser._complete())
                self.assertEqual(typed, entry.get_text())

    def test_a_folder_that_cannot_be_read_says_so(self):
        self._show(os.path.join(self.folder, 'gone'))
        self.assertTrue(self.browser.problem.get_visible())
        self.assertIn(self.browser._directory.get_error().message,
                      self.browser.problem.get_text())
        self._show()
        self.assertFalse(self.browser.problem.get_visible())


class SearchTest(_BrowserCase):

    def _search(self, words):
        self.browser.set_search(words)
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))

    def test_the_walk_never_holds_the_browser(self):
        self._make('a/', 'a/x1.cbz', 'x2.cbz')
        self._show()
        with _taken_up_away() as threads:
            self._search('x')
        # The one below; the one shown is filtered in place.
        self.assertEqual(1, self.browser._found.get_n_items())
        self.assertEqual([], threads)

    def _found(self):
        return sorted(os.path.relpath(path, self.folder)
                      for path in self._all_paths())

    def _all_paths(self):
        return [file_browser.file_of(info).get_path()
                for info in self.browser._sorted]

    def test_the_folder_at_once_then_below_it(self):
        self._make('Chapter 1.cbz', 'cover.jpg', 'Vol 2/', 'Vol 2/chapter 2.cbz',
                   'Vol 2/deep/', 'Vol 2/deep/CHAPTER 3.cbz', 'Vol 2/notes.txt')
        self._show()
        self.browser.set_search('chapter')
        self.assertEqual(['Chapter 1.cbz'], self.browser.shown_names()[:1])
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))
        self.assertEqual(['Chapter 1.cbz', os.path.join('Vol 2', 'chapter 2.cbz'),
                          os.path.join('Vol 2', 'deep', 'CHAPTER 3.cbz')],
                         self._found())
        self._search('')
        self.assertEqual(['Vol 2', 'Chapter 1.cbz', 'cover.jpg'],
                         self.browser.shown_names())

    def test_each_word_is_looked_for_and_accents_are_passed_over(self):
        """As in GTK's chooser.  A name out of macOS writes an accented
        letter as the letter and a mark."""
        self._make('Batman - 01.cbz', 'Batman 02.cbz', '\u00c4rger.cbz',
                   'A\u0308rger 2.cbz', 'Cafe.cbz', 'sub/', 'sub/01 batman.cbz')
        self._show()
        for words, found in (
                ('batman 01', ['Batman - 01.cbz',
                               os.path.join('sub', '01 batman.cbz')]),
                ('  01   BATMAN ', ['Batman - 01.cbz',
                                    os.path.join('sub', '01 batman.cbz')]),
                ('arger', ['A\u0308rger 2.cbz', '\u00c4rger.cbz']),
                ('\u00e4rger 2', ['A\u0308rger 2.cbz']),
                ('caf\u00e9', ['Cafe.cbz'])):
            with self.subTest(words=words):
                self._search(words)
                self.assertEqual(found, self._found())
        # Spaces alone search for nothing, and show the folder again.
        self._search('   ')
        self.assertFalse(self.browser.folder_column.get_visible())
        self.assertEqual(sorted(os.listdir(self.folder)),
                         sorted(self.browser.shown_names()))

    def test_the_spinner_turns_while_the_walk_goes_on_then_none_found(self):
        self._make('a.cbz', 'sub/', 'sub/b.cbz')
        self._show()
        self.browser.set_search('b')
        # Not before the walk has gone on a while, as GTK's chooser
        # waits, so that a quick one does not flash it; it turned at
        # once.
        self.assertFalse(self.browser.search_spinner.get_visible())
        self.assertTrue(self.browser._spinner_source)
        # The wait over, before the walk's first answer.
        GLib.source_remove(self.browser._spinner_source)
        self.browser._spin()
        self.assertTrue(self.browser.search_spinner.get_visible())
        self.assertTrue(self.browser.search_spinner.get_spinning())
        self.assertEqual('progress', self.browser.get_cursor().get_name())
        self.assertFalse(self.browser.no_results.get_visible())
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))
        self.assertFalse(self.browser.search_spinner.get_visible())
        self.assertIsNone(self.browser.get_cursor())
        self.assertFalse(self.browser._spinner_source)
        # A walk over before the wait shows no spinner at all.
        self.browser.set_search('a')
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))
        self.assertFalse(self.browser._spinner_source)
        self.assertFalse(self.browser.search_spinner.get_visible())
        self.assertFalse(self.browser.no_results.get_visible())
        self._search('nothing')
        self.assertTrue(self.browser.no_results.get_visible())
        self._search('')
        self.assertFalse(self.browser.no_results.get_visible())

    def test_none_found_follows_what_a_filter_lets_through(self):
        """"No Results Found" stayed over a file another filter then let
        through, and did not come for one that hid the last file."""
        self._make('a.txt')
        self._show()
        archives = Gtk.FileFilter()
        archives.add_pattern('*.cbz')
        self.browser.set_filter(archives)
        self._search('a')
        self.assertTrue(self.browser.no_results.get_visible())
        self.browser.set_filter(None)
        self.assertEqual(['a.txt'], self.browser.shown_names())
        self.assertFalse(self.browser.no_results.get_visible())
        self.browser.set_filter(archives)
        self.assertTrue(self.browser.no_results.get_visible())

    def test_while_searching_each_result_shows_its_folder(self):
        self._make('x.cbz', 'a/', 'a/b/', 'a/b/x.cbz')
        self._show()
        self.assertFalse(self.browser.folder_column.get_visible())
        self._search('x')
        self.assertTrue(self.browser.folder_column.get_visible())
        self.assertEqual({'': 'x.cbz', os.path.join('a', 'b'): 'x.cbz'},
                         {self.browser.folder_of(info): info.get_name()
                          for info in self.browser._sorted})
        self.assertTrue(wait_for(lambda: os.path.join('a', 'b') in [
            label.get_text() for label in _labels(self.browser.listing)]))
        self.browser.listing.sort_by_column(self.browser.folder_column,
                                            Gtk.SortType.DESCENDING)
        self.assertEqual([os.path.join('a', 'b'), ''],
                         [self.browser.folder_of(info)
                          for info in self.browser._sorted])
        self._search('')
        self.assertFalse(self.browser.folder_column.get_visible())

    def test_hidden_folders_stay_unwalked_and_the_walk_is_bounded(self):
        self._make('.hidden/', '.hidden/match.cbz', 'a/', 'a/b/', 'a/b/match.cbz',
                   'a/match 1.cbz', 'a/match 2.cbz')
        self._show()
        # One level below the folder shown, not the folder alone.
        with mock.patch.object(file_browser, 'SEARCH_DEPTH', 1):
            self._search('match')
        self.assertEqual([os.path.join('a', 'match 1.cbz'),
                          os.path.join('a', 'match 2.cbz')], self._found())
        self._search('')
        with mock.patch.object(file_browser, 'SEARCH_RESULTS', 1):
            self._search('match')
        self.assertEqual(1, len(self._found()))

    def test_the_walk_passes_over_what_the_list_hides_until_shown(self):
        """Not only names with a dot: those a folder's .hidden file
        names, backups, and on Windows folders marked hidden."""
        self._make('a/', 'a/match.cbz', 'secret/', 'secret/match.cbz',
                   'old~/', 'old~/match.cbz', '.dot/', '.dot/match.cbz',
                   '.Trash-1000/', '.Trash-1000/match.cbz')
        with open(os.path.join(self.folder, '.hidden'), 'w') as hidden:
            hidden.write('secret\n')
        self._show()
        self._search('match')
        self.assertEqual([os.path.join('a', 'match.cbz')], self._found())
        # Shown, the search walks again, into them too, but for a
        # trash: a book thrown away was found again.
        self.browser.set_show_hidden(True)
        self.assertTrue(self.browser.is_searching())
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))
        self.assertEqual(sorted(os.path.join(folder, 'match.cbz') for folder
                                in ('a', 'secret', 'old~', '.dot')),
                         self._found())
        marked = mock.Mock(stat=mock.Mock(return_value=mock.Mock(
            st_file_attributes=file_browser.stat.FILE_ATTRIBUTE_HIDDEN)))
        marked.name = 'AppData'
        with mock.patch.object(file_browser.sys, 'platform', 'win32'):
            self.assertTrue(file_browser._hidden(marked, frozenset()))
        with mock.patch.object(file_browser.sys, 'platform', 'linux'):
            self.assertFalse(file_browser._hidden(marked, frozenset()))

    def test_the_walk_keeps_to_the_folders_own_file_system(self):
        """From / it went into /proc, /sys and every share mounted, and
        round a Windows junction's loop down to its last level."""
        def entry(folder=True, junction=False, device=1):
            return mock.Mock(
                path=os.path.join(self.folder, 'below'),
                is_dir=mock.Mock(return_value=folder),
                is_junction=mock.Mock(return_value=junction),
                stat=mock.Mock(return_value=mock.Mock(st_dev=device)))
        walked = file_browser._walked_into
        self.assertTrue(walked(entry(), 1))
        self.assertTrue(walked(entry(), None))
        self.assertFalse(walked(entry(folder=False), 1))
        self.assertFalse(walked(entry(junction=True), 1))
        with mock.patch.object(file_browser.sys, 'platform', 'linux'):
            self.assertFalse(walked(entry(device=2), 1))
        broken = entry()
        broken.is_dir.side_effect = OSError
        self.assertFalse(walked(broken, 1))

    def test_leaving_the_folder_ends_the_search(self):
        self._make('inner/', 'inner/x.cbz', 'other/')
        self._show()
        self.browser.search_entry.set_text('x')
        self._search('x')
        self.assertEqual([os.path.join('inner', 'x.cbz')], self._found())
        self.browser.set_current_folder(os.path.join(self.folder, 'other'))
        self.assertEqual('', self.browser.search_entry.get_text())
        self.assertEqual(0, self.browser._found.get_n_items())

    def test_going_to_the_folder_searched_from_ends_the_search(self):
        """Its place clicked during a search left the search on."""
        self._make('inner/', 'inner/x.cbz')
        self._show()
        self.browser.search_entry.set_text('x')
        self._search('x')
        self.browser.set_current_folder(self.folder)
        self.assertEqual('', self.browser.search_entry.get_text())
        self.assertEqual(0, self.browser._found.get_n_items())
        self.assertIs(self.browser.path_bar,
                      self.browser._where.get_visible_child())

    def test_a_walk_no_longer_wanted_adds_nothing(self):
        self._make('a/', 'a/x.cbz')
        self._show()
        generation = self.browser._search_generation.value
        self.browser._add_found(generation - 1, [
            self.browser._info_of(os.path.join(self.folder, 'a', 'x.cbz'))])
        self.assertEqual(0, self.browser._found.get_n_items())

    def test_down_goes_into_the_results_escape_ends_the_search(self):
        self._make('x1.cbz', 'x2.cbz', 'y.cbz')
        self._show()
        self._search('x')
        self.assertTrue(self.browser._search_key(None, Gdk.KEY_Down, 0,
                                                 Gdk.ModifierType(0)))
        self.assertEqual([os.path.join(self.folder, 'x1.cbz')],
                         self.browser.get_selected_paths())
        self.assertFalse(self.browser._search_key(None, Gdk.KEY_a, 0,
                                                  Gdk.ModifierType(0)))
        self.browser.search_entry.set_text('x')
        self.browser.search_entry.emit('stop-search')
        self.assertEqual('', self.browser.search_entry.get_text())
        self.assertEqual(3, len(self.browser.shown_names()))

    def test_a_letter_typed_into_the_list_starts_a_search(self):
        self._make('apple.cbz', 'banana.cbz')
        self._show()
        for text in ('b', 'a'):
            self._type_into_list(text)
        entry = self.browser.search_entry
        self.assertEqual('ba', entry.get_text())
        self.assertEqual(2, entry.get_position())
        self._type_into_list(' ')
        self.assertEqual('ba', entry.get_text())

    def test_the_search_takes_the_path_bars_place_while_it_is_on(self):
        self._make('apple.cbz', 'banana.cbz')
        self._show()
        browser = self.browser
        where = browser._where
        self.assertIs(browser.path_bar, where.get_visible_child())
        self.assertFalse(browser.search_button.get_active())
        self._type_into_list('b')
        self.assertIs(browser.search_entry, where.get_visible_child())
        self.assertTrue(browser.search_button.get_active())
        # Escape ends it.
        browser.search_entry.emit('stop-search')
        self.assertIs(browser.path_bar, where.get_visible_child())
        self.assertFalse(browser.search_button.get_active())
        self.assertEqual(2, len(browser.shown_names()))
        # So does the button, which also starts one.
        browser.search_button.set_active(True)
        self.assertIs(browser.search_entry, where.get_visible_child())
        browser.search_entry.set_text('apple')
        self._search('apple')
        browser.search_button.set_active(False)
        self.assertIs(browser.path_bar, where.get_visible_child())
        self.assertEqual('', browser.search_entry.get_text())
        self.assertEqual(2, len(browser.shown_names()))
        # And going to another folder.
        browser.start_search()
        self._make('inner/')
        self._show(os.path.join(self.folder, 'inner'))
        self.assertIs(browser.path_bar, where.get_visible_child())
        self.assertFalse(browser.search_button.get_active())

    def test_a_sort_by_the_folder_goes_with_its_column(self):
        self._make('b/', 'b/x2.cbz', 'a/', 'a/x1.cbz', 'x3.cbz')
        self._show()
        self.browser.listing.sort_by_column(self.browser._sort_columns['name'],
                                            Gtk.SortType.DESCENDING)
        self._search('x')
        self.browser.listing.sort_by_column(self.browser.folder_column,
                                            Gtk.SortType.ASCENDING)
        self._search('')
        sorter = self.browser._column_sorter
        self.assertIs(self.browser._sort_columns['name'],
                      sorter.get_primary_sort_column())
        self.assertEqual(Gtk.SortType.DESCENDING,
                         sorter.get_primary_sort_order())
        self.assertEqual(['b', 'a', 'x3.cbz'], self.browser.shown_names())

    def test_up_off_the_top_row_goes_back_to_the_search(self):
        """Off the row with the focus, whatever is selected: with nothing
        selected, or the first four rows, Up from the fourth went to
        the search."""
        self._make('x1.cbz', 'x2.cbz', 'x3.cbz', 'x4.cbz')
        self._show()
        for view in (self.browser.listing, self.browser.grid):
            self.browser.show_grid(view is self.browser.grid)
            self.browser.search_entry.set_text('')
            self._search('')
            view.grab_focus()
            view.select_and_focus(0)
            self.assertTrue(wait_for(
                lambda: file_browser._focused_position(view) == 0))
            self.assertFalse(_press(view, Gdk.KEY_Up),
                             'no search to go back to')
            self.browser.search_entry.set_text('x')
            self._search('x')
            view.select_and_focus(3)
            self.assertTrue(wait_for(
                lambda: file_browser._focused_position(view) == 3))
            view.selection.select_all()
            self.assertFalse(_press(view, Gdk.KEY_Up))
            view.unselect_all()
            self.assertFalse(_press(view, Gdk.KEY_Up))
            view.select_and_focus(0)
            self.assertTrue(wait_for(
                lambda: file_browser._focused_position(view) == 0))
            view.selection.select_range(0, 4, True)
            self.assertTrue(_press(view, Gdk.KEY_Up))
            self.assertEqual(1, self.browser.search_entry.get_position())

    def test_ctrl_f_goes_to_the_search(self):
        self._show()
        self._shortcut('<Control>f')
        self.assertTrue(self.browser.search_entry.get_focus_child()
                        or self.browser.search_entry.has_focus())


def _holds(frame, value):
    """Whether <value> is a local of <frame> or of what called it."""
    while frame is not None:
        if any(each is value for each in frame.f_locals.values()):
            return True
        frame = frame.f_back
    return False


def _running(frame, function):
    """Whether <function> is running in <frame> or what called it."""
    while frame is not None:
        if frame.f_code is function.__code__:
            return True
        frame = frame.f_back
    return False


def _press(widget, keyval, state=Gdk.ModifierType(0)):
    """Press <keyval> on <widget>, as its key controllers hear it: whether
    one took it."""
    return any(controller.emit('key-pressed', keyval, 0, state)
               for controller in widget.observe_controllers()
               if isinstance(controller, Gtk.EventControllerKey))


class MenuTest(_BrowserCase):

    def test_copy_path_copies_the_selection_or_else_the_folder(self):
        self._make('a.cbz', 'b.cbz')
        self._show()
        self.assertEqual([self.folder], self.browser.copied_paths())
        self.browser.listing.select_only(0)
        self.browser.listing.selection.select_item(1, False)
        paths = [os.path.join(self.folder, name)
                 for name in ('a.cbz', 'b.cbz')]
        self.assertEqual(paths, self.browser.copied_paths())
        def copy():
            self.browser.activate_action('browser.copy-path', None)
        self.assertEqual('\n'.join(paths),
                         _clipboard_text(self.browser, copy))
        # The files themselves too, which a file manager pastes, as GTK's
        # chooser copies them; it copied the text alone.
        self.assertEqual([Gio.File.new_for_path(path).get_uri()
                          for path in paths],
                         _clipboard_uris(self.browser, copy))

    def test_show_hidden_files_is_ticked_as_it_is_set(self):
        self._make('.hidden.cbz', 'shown.cbz')
        self._show()
        self.browser.activate_action('browser.show-hidden', None)
        self.assertTrue(self.browser.get_show_hidden())
        self.assertTrue(self.browser._hidden_action.get_state().get_boolean())
        self.assertEqual(['.hidden.cbz', 'shown.cbz'],
                         self.browser.shown_names())
        self._shortcut('<Control>h')
        self.assertFalse(self.browser._hidden_action.get_state().get_boolean())

    def test_every_cell_shows_the_full_path_as_its_tooltip(self):
        # As GTK's chooser shows it; the list showed none, the grid the
        # name alone.
        self._make('a.cbz')
        self._show()
        path = os.path.join(self.folder, 'a.cbz')
        for view in (self.browser.listing, self.browser.grid):
            self.browser.show_grid(view is self.browser.grid)

            def cells(view=view):
                return [widget for widget in file_browser.widgets.descendants(view)
                        if isinstance(widget, file_browser._Cell)]
            self.assertTrue(wait_for(cells))
            self.assertEqual({path}, {cell.get_tooltip_text()
                                      for cell in cells()})

    def test_a_file_dragged_out_carries_the_selection_it_is_in(self):
        """No cell could be dragged out, to a file manager or the
        places, as GTK's chooser's can."""
        self._make('a.cbz', 'b.cbz', 'c.cbz')
        self._show()
        paths = [os.path.join(self.folder, name)
                 for name in ('a.cbz', 'b.cbz', 'c.cbz')]
        self.browser.listing.selection.select_item(0, True)
        self.browser.listing.selection.select_item(1, False)
        for view in (self.browser.listing, self.browser.grid):
            self.browser.show_grid(view is self.browser.grid)

            def cells(view=view):
                return {cell.position: cell for cell
                        in file_browser.widgets.descendants(view)
                        if isinstance(cell, file_browser._Cell)
                        and any(isinstance(each, Gtk.DragSource) for each
                                in cell.observe_controllers())}
            self.assertTrue(wait_for(lambda: len(cells()) == 3))
            for position, carried in ((1, paths[:2]), (2, paths[2:])):
                with self.subTest(grid=view is self.browser.grid,
                                  position=position):
                    source = next(
                        each for each
                        in cells()[position].observe_controllers()
                        if isinstance(each, Gtk.DragSource))
                    self.assertEqual(Gdk.DragAction.COPY,
                                     source.get_actions())
                    with mock.patch.object(widgets, 'paths_content',
                                           side_effect=lambda paths: paths):
                        self.assertEqual(
                            carried,
                            file_browser._drag_prepare(source, 0, 0))

    def test_a_right_click_on_a_row_selects_it_beside_them_none(self):
        """On its padding too, round a cell, which one gesture on each
        cell missed: the click went to the view's, beside the rows."""
        self._make('a.cbz', 'b.cbz')
        self._show()
        listing = self.browser.listing

        def cell():
            return next((widget for widget
                         in file_browser.widgets.descendants(listing)
                         if isinstance(widget, file_browser._Cell)
                         and widget.position == 1), None)
        self.assertTrue(wait_for(lambda: cell() is not None
                                 and cell().get_height() > 0))
        clicks = mock.Mock(get_widget=mock.Mock(return_value=listing))
        found, inside = cell().compute_bounds(listing)
        self.assertTrue(found)
        _found, padded = cell().get_parent().compute_bounds(listing)
        padding = (padded.get_x() + 1, padded.get_y() + 1)
        self.assertNotIsInstance(listing.pick(*padding, Gtk.PickFlags.DEFAULT),
                                 file_browser._Cell)
        with mock.patch.object(file_browser.widgets, 'popup_at') as popup:
            for x, y in ((inside.get_x() + inside.get_width() / 2,
                          inside.get_y() + inside.get_height() / 2),
                         padding):
                listing.unselect_all()
                self.browser._menu_pressed(clicks, 1, x, y, None)
                self.assertEqual([os.path.join(self.folder, 'b.cbz')],
                                 self.browser.get_selected_paths())
            # Below the last row.
            self.browser._menu_pressed(clicks, 1, 5, listing.get_height() - 5,
                                       None)
            self.assertEqual([], self.browser.get_selected_paths())
        self.assertEqual(3, popup.call_count)

    def test_the_menu_key_opens_the_menu_for_the_selection(self):
        self._make('a.cbz', 'b.cbz')
        self._show()
        self.browser.listing.select_only(1)
        with mock.patch.object(file_browser.widgets, 'popup_at') as popup:
            self.assertTrue(_press(self.browser.listing, Gdk.KEY_Menu))
            self.assertTrue(_press(self.browser.grid, Gdk.KEY_F10,
                                   Gdk.ModifierType.SHIFT_MASK))
            self.assertFalse(_press(self.browser.listing, Gdk.KEY_F10))
        self.assertEqual(2, popup.call_count)
        self.assertIs(self.browser._menu, popup.call_args[0][0])
        # The selection stays as it was, and the menu is for it.
        self.assertEqual([os.path.join(self.folder, 'b.cbz')],
                         self.browser.get_selected_paths())
        self.assertTrue(self.browser._actions.lookup_action(
            'rename').get_enabled())

    def _enabled(self, name):
        self.browser._menu_enable()
        return self.browser._actions.lookup_action(name).get_enabled()

    def test_rename_asks_for_a_new_name_and_gives_it(self):
        self._make('a.cbz', 'b.cbz')
        self._show()
        self.browser.listing.select_only(0)
        self.assertTrue(self._enabled('rename'))
        with mock.patch.object(file_browser.widgets, 'popup_at'):
            self.browser.activate_action('browser.rename', None)
        widgets = list(file_browser.widgets.descendants(self.browser._renaming))
        entry = next(w for w in widgets if isinstance(w, Gtk.Entry))
        button = next(w for w in widgets if isinstance(w, Gtk.Button))
        self.assertEqual('a.cbz', entry.get_text())
        self.assertFalse(button.get_sensitive())
        for name, sensitive in (('', False), ('x/y.cbz', False),
                                ('.', False), ('..', False),
                                ('..c.cbz', True), ('c.cbz', True)):
            entry.set_text(name)
            self.assertEqual(sensitive, button.get_sensitive(), name)
        # Enter gives no name Rename would not.
        entry.set_text('')
        with mock.patch.object(self.browser, '_report') as report:
            entry.emit('activate')
        report.assert_not_called()
        entry.set_text('c.cbz')
        entry.emit('activate')
        self.assertEqual(['b.cbz', 'c.cbz'],
                         sorted(os.listdir(self.folder)))
        # Listed anew under its new name, and selected again.
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths()
            == [os.path.join(self.folder, 'c.cbz')]))
        self.browser.listing.selection.unselect_all()
        self.assertFalse(self._enabled('rename'))

    def test_a_name_taken_is_not_given_but_reported(self):
        self._make('a.cbz', 'b.cbz')
        self._show()
        self.browser.listing.select_only(0)
        with mock.patch.object(file_browser.widgets, 'popup_at'):
            self.browser.activate_action('browser.rename', None)
        entry = next(w for w in file_browser.widgets.descendants(self.browser._renaming)
                     if isinstance(w, Gtk.Entry))
        entry.set_text('b.cbz')
        with mock.patch.object(self.browser, '_report') as report:
            entry.emit('activate')
        self.assertEqual(['a.cbz', 'b.cbz'], sorted(os.listdir(self.folder)))
        report.assert_called_once()

    def _answer(self, *answers):
        """Have each question asked be answered in turn with <answers>."""
        answers = list(answers)

        def run_async(dialog, answered):
            dialog.destroy()
            answered(answers.pop(0))

        return mock.patch.object(file_browser.message_dialog.MessageDialog,
                                 'run_async', autospec=True,
                                 side_effect=run_async)

    def test_delete_asks_for_each_file_where_none_can_be_trashed(self):
        self._make('a.cbz', 'b.cbz', 'c.cbz')
        self._show()
        self.browser.listing.select_only(0)
        self.browser.listing.selection.select_item(1, False)
        for info in self.browser.selected_infos():
            info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_TRASH,
                                       False)
            info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_DELETE,
                                       True)
        self.assertFalse(self._enabled('trash'))
        self.assertTrue(self._enabled('delete'))
        with self._answer(file_browser.Response.ACCEPT,
                          file_browser.Response.CANCEL) as asked:
            self.browser.activate_action('browser.delete', None)
        self.assertEqual(2, asked.call_count)
        self.assertEqual(['b.cbz', 'c.cbz'], sorted(os.listdir(self.folder)))

    def test_enter_in_the_delete_question_keeps_the_file(self):
        """A delete cannot be undone, so Enter answers Cancel, and the
        button that deletes is drawn as destructive."""
        self._make('a.cbz')
        self._show()
        self.browser.listing.select_only(0)
        info, = self.browser.selected_infos()
        info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_TRASH, False)
        info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_DELETE, True)
        buttons = []

        def run_async(dialog, answered):
            buttons.append((
                dialog.get_default_widget(),
                dialog.get_widget_for_response(file_browser.Response.CANCEL),
                dialog.get_widget_for_response(file_browser.Response.ACCEPT)))
            dialog.destroy()
            answered(file_browser.Response.CANCEL)

        with mock.patch.object(file_browser.message_dialog.MessageDialog,
                               'run_async', autospec=True,
                               side_effect=run_async):
            self.browser.activate_action('browser.delete', None)
        (default, cancel, delete), = buttons
        self.assertIs(cancel, default)
        self.assertTrue(delete.has_css_class('destructive-action'))
        self.assertEqual(['a.cbz'], os.listdir(self.folder))

    def test_files_found_go_or_change_with_what_is_done_to_them(self):
        """Only the folder shown is watched: a file found below it, then
        deleted or renamed from the menu, kept its row."""
        self._make('sub/', 'sub/x.cbz', 'sub/xy.cbz')
        self._show()
        self.browser.set_search('x')
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))

        def select(name):
            names = [file_browser.file_of(info).get_basename()
                     for info in self.browser._sorted]
            self.browser.listing.select_only(names.index(name))
            info, = self.browser.selected_infos()
            return info

        info = select('x.cbz')
        info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_TRASH, False)
        info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_DELETE, True)
        with self._answer(file_browser.Response.ACCEPT):
            self.browser.activate_action('browser.delete', None)
        self.assertEqual(['xy.cbz'], self.browser.shown_names())
        select('xy.cbz')
        with mock.patch.object(file_browser.widgets, 'popup_at'):
            self.browser.activate_action('browser.rename', None)
        entry = next(w for w in file_browser.widgets.descendants(self.browser._renaming)
                     if isinstance(w, Gtk.Entry))
        entry.set_text('xz.cbz')
        entry.emit('activate')
        self.assertEqual(['xz.cbz'], self.browser.shown_names())
        self.assertTrue(wait_for(
            lambda: self.browser.get_selected_paths()
            == [os.path.join(self.folder, 'sub', 'xz.cbz')]))
        self.assertEqual(os.path.join(self.folder, 'sub', 'xz.cbz'),
                         file_browser.file_of(
                             self.browser._sorted.get_item(0)).get_path())

    def test_move_to_trash_takes_the_place_of_delete_where_it_can(self):
        self._make('a.cbz', 'b.cbz')
        self._show()
        self.browser.listing.select_only(0)
        self.browser.listing.selection.select_item(1, False)
        for info in self.browser.selected_infos():
            info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_TRASH,
                                       True)
        self.assertTrue(self._enabled('trash'))
        self.assertFalse(self._enabled('delete'))
        with mock.patch.object(Gio.File, 'trash_async') as trash:
            self.browser.activate_action('browser.trash', None)
        self.assertEqual(2, trash.call_count)
        failed = mock.Mock()
        failed.trash_finish.side_effect = GLib.Error('no trash')
        with mock.patch.object(self.browser, '_report') as report:
            self.browser._trashed(failed, None, None)
        report.assert_called_once()

    def test_visit_file_goes_to_where_a_found_file_is(self):
        self._make('Vol 2/', 'Vol 2/chapter 2.cbz', 'other.cbz')
        self._show()
        self.browser.listing.select_only(0)
        self.assertFalse(self._enabled('visit'))
        self.browser.set_search('chapter')
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))
        found = os.path.join(self.folder, 'Vol 2', 'chapter 2.cbz')
        self.browser.listing.select_only(0)
        self.assertEqual([found], self.browser.get_selected_paths())
        self.assertTrue(self._enabled('visit'))
        self.browser.activate_action('browser.visit', None)
        self.assertTrue(wait_for(lambda: not self.browser.is_loading()))
        pump()
        self.assertEqual(os.path.dirname(found),
                         self.browser.get_current_folder())
        self.assertEqual([found], self.browser.get_selected_paths())
        self.assertFalse(self.browser.search_button.get_active())

    def test_open_with_file_manager_shows_the_file_in_its_folder(self):
        self._make('a.cbz')
        self._show()
        self.assertTrue(self._enabled('open-folder'))
        with mock.patch.object(file_browser.Gtk, 'FileLauncher') as launcher:
            self.browser.activate_action('browser.open-folder', None)
            self.browser.listing.select_only(0)
            self.browser.activate_action('browser.open-folder', None)
        self.assertEqual(
            [self.folder, os.path.join(self.folder, 'a.cbz')],
            [call.args[0].get_path() for call in launcher.new.call_args_list])
        # The folder shown, with nothing selected, is opened, not shown
        # in its parent.
        self.assertEqual(1, launcher.new.return_value.launch.call_count)
        self.assertEqual(
            1, launcher.new.return_value.open_containing_folder.call_count)

    def test_add_to_bookmarks_takes_a_files_folder(self):
        self._make('a.cbz', 'b.cbz', 'inner/')
        self._show()
        self.assertEqual([self.folder], self.browser.bookmark_targets())
        self.browser.listing.select_only(0)
        self.browser.listing.selection.select_item(1, False)
        self.browser.listing.selection.select_item(2, False)
        self.assertEqual([os.path.join(self.folder, 'inner'), self.folder],
                         self.browser.bookmark_targets())
        bookmarks = os.path.join(self.tmp_dir, 'gtk-3.0', 'bookmarks')
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks):
            self.browser.activate_action('browser.add-bookmark', None)
            self.assertIn(self.folder, [row.path for row in places.rows()])
        with open(bookmarks, encoding='utf-8') as added:
            self.assertEqual(
                [Gio.File.new_for_path(path).get_uri()
                 for path in self.browser.bookmark_targets()],
                added.read().splitlines())

    def test_sort_folders_before_files_is_ticked_as_it_is_set(self):
        self.browser.activate_action('browser.folders-first', None)
        self.assertFalse(self.browser.get_sort_folders_first())
        self.assertFalse(
            self.browser._folders_action.get_state().get_boolean())
        self.browser.set_sort_folders_first(True)
        self.assertTrue(
            self.browser._folders_action.get_state().get_boolean())


class HeadingMenuTest(_BrowserCase):

    def test_each_heading_offers_size_type_and_time(self):
        for column in self.browser.listing.get_columns():
            menu = column.get_header_menu()
            self.assertEqual(
                ['browser.show-size', 'browser.show-type',
                 'browser.show-time'],
                [menu.get_item_attribute_value(
                    index, 'action', GLib.VariantType('s')).get_string()
                 for index in range(menu.get_n_items())])

    def test_the_ticks_show_and_hide_and_are_kept(self):
        settings = chooser_settings.store()
        self.browser.activate_action('browser.show-size', None)
        self.browser.activate_action('browser.show-type', None)
        self.browser.activate_action('browser.show-time', None)
        self.assertFalse(self.browser.size_column.get_visible())
        self.assertFalse(self.browser.type_column.get_visible())
        self.assertEqual(
            (False, False, 'with-time'),
            (settings.get('show-size-column'),
             settings.get('show-type-column'), settings.get('date-format')))
        self.assertFalse(self.browser._size_action.get_state().get_boolean())
        other = file_browser.FileBrowser()
        self.addCleanup(other.release)
        self.assertTrue(other._time_action.get_state().get_boolean())
        self.assertFalse(other._type_action.get_state().get_boolean())

    def test_the_time_shows_in_the_rows_at_once(self):
        self._make('a.cbz')
        os.utime(os.path.join(self.folder, 'a.cbz'), (0, 86400 * 400))
        self._show()
        pump()
        dated = {label.get_text() for label in _labels(self.browser.listing)}
        self.browser.show_time(True)
        pump()
        self.assertTrue({label.get_text() for label in _labels(
            self.browser.listing)} - dated)


@unittest.skipIf(sys.platform == 'win32',
                 'a Windows name is UTF-16, never undecodable bytes')
class UndecodableNameTest(_BrowserCase):

    """A name that is not UTF-8 reaches Python with surrogate escapes,
    which no GTK string takes: it is shown with what it cannot say
    replaced, and the path itself is what the browser hands on."""

    def setUp(self):
        super().setUp()
        self.odd = os.path.join(self.folder, os.fsdecode(b'caf\xe9'))
        os.mkdir(self.odd)
        self.book = os.path.join(self.odd, os.fsdecode(b'n\xfc.cbz'))
        open(self.book, 'wb').close()

    def test_the_folder_is_shown_and_its_file_opened(self):
        self._show(self.odd)
        self.assertEqual(self.odd, self.browser.get_current_folder())
        buttons = [child for child in file_browser.widgets.descendants(
            self.browser.path_bar) if isinstance(child, Gtk.ToggleButton)]
        self.assertEqual(i18n.to_display_string(self.odd),
                         buttons[-1].get_tooltip_text())
        self.assertTrue(buttons[-1].get_active())
        opened = []
        self.browser.connect('file-activated',
                             lambda _browser, path: opened.append(path))
        self.browser.listing.select_only(0)
        self.browser._activated(self.browser.listing, 0)
        self.assertEqual([self.book], opened)
        self.assertEqual(
            i18n.to_display_string(self.book), _clipboard_text(
                self.browser, lambda: self.browser.activate_action(
                    'browser.copy-path', None)))

    def test_a_bookmark_of_it_is_listed(self):
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        file_browser.add_bookmarks(bookmarks, [self.odd])
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks):
            places.fill()
        row = next(row for row in places.rows() if row.path == self.odd)
        self.assertEqual(i18n.to_display_string(self.odd),
                         row.get_tooltip_text())

    def test_the_search_names_its_folder(self):
        self._show()
        self.browser.set_search('cbz')
        self.assertTrue(wait_for(lambda: not self.browser.is_searching()))
        self.assertIn(i18n.to_display_string(os.path.basename(self.odd)),
                      [label.get_text()
                       for label in _labels(self.browser.listing)])


class PlacesMenuTest(_BrowserCase):

    def setUp(self):
        super().setUp()
        self.bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        self.places = self.browser.places
        patcher = mock.patch.object(self.places, 'bookmarks_file',
                                    self.bookmarks)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _row(self, path):
        return next(row for row in self.places.rows() if row.path == path)

    def _click(self, path):
        """Right-click the place at <path>, and say what the menu
        offers."""
        row = self._row(path)
        self.assertTrue(wait_for(lambda: row.get_height() > 0))
        y = row.compute_point(self.places.listing,
                              Graphene.Point().init(0, 2))[1].y
        with mock.patch.object(file_browser.widgets, 'popup_at'):
            self.places._menu_pressed(
                mock.Mock(), 1, 4, y)
        return {name for name in self.places._actions.list_actions()
                if self.places._actions.get_action_enabled(name)}

    def _bookmark(self, folder, name=''):
        with open(self.bookmarks, 'a', encoding='utf-8') as out:
            out.write(Gio.File.new_for_path(folder).get_uri()
                      + (' ' + name if name else '') + '\n')
        self.places.fill()
        pump()

    def test_a_bookmark_another_program_adds_is_listed(self):
        """As GTK's chooser watches the bookmarks file; a bookmark added
        in Files while the chooser was open was not listed."""
        self._bookmark(self.folder, 'Comics')
        rows = self.places.rows()
        # MComix' own change, listed already, leaves the rows alone.
        pump()
        self.assertEqual(rows, self.places.rows())
        other = os.path.join(self.tmp_dir, 'other')
        os.mkdir(other)
        # Replaced, as GLib writes it.
        with open(self.bookmarks + '.new', 'w', encoding='utf-8') as out:
            out.write(Gio.File.new_for_path(other).get_uri() + '\n')
        os.replace(self.bookmarks + '.new', self.bookmarks)
        self.assertTrue(wait_for(
            lambda: other in [row.path for row in self.places.rows()]))
        self.assertNotIn(self.folder, [row.path for row in self.places.rows()])

    def test_a_bookmark_listed_as_another_place_is_not_renamed_there(self):
        """Home bookmarked is listed as Home: its menu offered Rename and
        Remove for a bookmark not shown, and the row stayed as it was."""
        home = GLib.get_home_dir()
        self._bookmark(home, 'Mine')
        self.assertEqual(['copy', 'open'], sorted(self._click(home)))

    def test_the_menu_key_opens_the_menu_for_the_place_with_the_focus(self):
        self._bookmark(self.folder, 'Comics')
        row = self._row(self.folder)
        self.assertTrue(wait_for(lambda: row.get_height() > 0))
        with mock.patch.object(file_browser.widgets, 'popup_at') as popup:
            row.grab_focus()
            self.assertTrue(_press(self.places.listing, Gdk.KEY_Menu))
        popup.assert_called_once()
        self.assertEqual(self.folder, self.places._clicked_path())
        self.assertTrue(self.places._actions.get_action_enabled('rename'))

    def test_a_bookmark_is_renamed_and_removed(self):
        self._bookmark(self.folder, 'Comics')
        self.assertEqual({'open', 'copy', 'rename', 'remove'},
                         self._click(self.folder))
        self.places._rename()
        popover = self._row(self.folder).get_last_child()
        self.assertIsInstance(popover, Gtk.Popover)
        entry = next(widget for widget in file_browser.widgets.descendants(popover)
                     if isinstance(widget, Gtk.Entry))
        self.assertEqual('Comics', entry.get_text())
        # Headed, which names the entry, as the file's rename is.
        self.assertIs(entry, next(
            widget for widget in file_browser.widgets.descendants(popover)
            if isinstance(widget, Gtk.Label)).get_mnemonic_widget())
        entry.set_text('Manga')
        # Enter gives the name, as the Rename button does.
        entry.emit('activate')
        pump()
        self.assertEqual([(self.folder, 'Manga')],
                         file_browser.bookmarked(self.bookmarks))
        self._click(self.folder)
        self.places.activate_action('places.remove', None)
        self.assertEqual([], file_browser.bookmarked(self.bookmarks))
        self.assertNotIn(self.folder, [row.path
                                       for row in self.places.rows()])

    def test_a_folder_dropped_on_the_places_is_bookmarked(self):
        self._bookmark(self.folder, 'Comics')
        file = os.path.join(self.tmp_dir, 'a.cbz')
        with open(file, 'wb'):
            pass
        self.assertTrue(any(
            isinstance(controller, Gtk.DropTarget) for controller
            in self.places.listing.observe_controllers()))

        def drop(*paths):
            return self.places._dropped(None, Gdk.FileList.new_from_list(
                [Gio.File.new_for_path(path) for path in paths]), 0, 0)
        # A file is not, nor taken in.
        self.assertFalse(drop(file))
        self.assertTrue(drop(file, _TOP, self.folder))
        self.assertEqual([_TOP, self.folder],
                         [folder for folder, _name in
                          file_browser.bookmarked(self.bookmarks)])
        self.assertIn(_TOP, [row.path for row in self.places.rows()])

    def test_a_bookmarks_file_that_cannot_be_written_is_said(self):
        """Add, Rename and Remove did nothing where GTK's bookmarks
        file could not be written, and said nothing."""
        self._bookmark(self.folder, 'Comics')
        refused = OSError(errno.EACCES, 'Permission denied')
        for action, change in (('places.add-bookmark', 'add_bookmarks'),
                               ('places.remove', 'edit_bookmark')):
            self._click(_TOP if action == 'places.add-bookmark'
                        else self.folder)
            with mock.patch.object(file_browser, change,
                                   side_effect=refused), \
                    mock.patch.object(file_browser.message_dialog,
                                      'MessageDialog') as dialog:
                self.places.activate_action(action, None)
            with self.subTest(action):
                dialog.return_value.set_text.assert_called_once_with(
                    i18n._('Could not be written: %s') % self.bookmarks,
                    'Permission denied')
        self.assertEqual([(self.folder, 'Comics')],
                         file_browser.bookmarked(self.bookmarks))

    def test_a_folder_not_bookmarked_is_bookmarked(self):
        self.assertEqual({'open', 'copy', 'add-bookmark'},
                         self._click(_TOP))
        self.places.activate_action('places.add-bookmark', None)
        self.assertEqual([_TOP], [folder for folder, _name in
                                  file_browser.bookmarked(self.bookmarks)])
        self.assertEqual({'open'}, self._click(None))

    def test_a_drive_is_unmounted_or_ejected(self):
        mount = mock.Mock()
        mount.get_root.return_value = Gio.File.new_for_path(self.folder)
        mount.get_name.return_value = 'Stick'
        mount.get_symbolic_icon.return_value = Gio.ThemedIcon.new(
            'drive-removable-media-symbolic')
        mount.can_unmount.return_value = True
        mount.can_eject.return_value = False
        with mock.patch.object(self.places._monitor, 'get_mounts',
                               return_value=[mount]):
            self.places.fill()
        self.assertEqual({'open', 'copy', 'add-bookmark', 'unmount'},
                         self._click(self.folder))
        self.places.activate_action('places.unmount', None)
        mount.unmount_with_operation.assert_called_once()
        mount.can_eject.return_value = True
        self.assertIn('eject', self._click(self.folder))
        self.places.activate_action('places.eject', None)
        mount.eject_with_operation.assert_called_once()

    def test_nothing_is_made_to_ask_about_a_drive_on_windows(self):
        """Making a Gtk.MountOperation there asks the session bus for
        GTK's handler first, which the Windows tests waited on until
        they were cancelled; and there is nothing to ask there."""
        with mock.patch.object(file_browser.sys, 'platform', 'win32'):
            self.assertIsNone(self.places._mount_operation())
        if sys.platform != 'win32':
            self.assertIsInstance(self.places._mount_operation(),
                                  Gtk.MountOperation)

    def test_a_drive_not_mounted_is_listed_and_mounted_when_chosen(self):
        volume = mock.Mock()
        volume.get_mount.return_value = None
        volume.can_mount.return_value = True
        volume.get_name.return_value = 'Stick'
        volume.get_symbolic_icon.return_value = Gio.ThemedIcon.new(
            'drive-removable-media-symbolic')
        with mock.patch.object(self.places._monitor, 'get_volumes',
                               return_value=[volume]):
            self.places.fill()
        row = next(row for row in self.places.rows()
                   if row.volume is volume)
        # Among the drives, which on Windows end the places, and
        # elsewhere before the whole computer; offering to be opened
        # alone.
        self.assertGreater(row.group, 0)
        if sys.platform != 'win32':
            self.assertEqual(os.sep, self.places.rows()[-1].path)
        self.places._clicked = row
        self.places._menu_for(row, 0, 0)
        self.assertEqual({'open'}, {
            name for name in self.places._actions.list_actions()
            if self.places._actions.get_action_enabled(name)})
        # Nothing selects it as the recent files.
        self.places.mark(Gio.File.new_for_path(self.folder))
        self.assertIsNot(row, self.places.listing.get_selected_row())
        with mock.patch.object(self.places, '_go') as go:
            self.places._activated(self.places.listing, row)
            volume.mount.assert_called_once()
            callback = volume.mount.call_args.args[3]
            mount = mock.Mock()
            mount.get_root.return_value = Gio.File.new_for_path(self.folder)
            volume.get_mount.return_value = mount
            callback(volume, mock.Mock(), None)
            go.assert_called_once_with(self.folder)
        # One that could not be mounted says why.
        volume.mount_finish.side_effect = GLib.Error.new_literal(
            Gio.io_error_quark(), 'No medium', Gio.IOErrorEnum.FAILED)
        with mock.patch.object(file_browser.message_dialog,
                               'MessageDialog') as dialog:
            callback(volume, mock.Mock(), None)
        dialog.return_value.set_text.assert_called_once_with(
            file_browser._gtk('Unable to access “%s”') % 'Stick', 'No medium')

    def test_a_drive_not_let_go_of_says_why(self):
        """Unmount and Eject failed with nothing said; a busy drive's
        own question, answered already, is not followed by another."""
        mount = mock.Mock()
        mount.get_root.return_value = Gio.File.new_for_path(self.folder)
        mount.get_name.return_value = 'Stick'
        mount.get_symbolic_icon.return_value = Gio.ThemedIcon.new(
            'drive-removable-media-symbolic')
        with mock.patch.object(self.places._monitor, 'get_mounts',
                               return_value=[mount]):
            self.places.fill()
        self._click(self.folder)
        busy = GLib.Error.new_literal(Gio.io_error_quark(), 'Device busy',
                                      Gio.IOErrorEnum.BUSY)
        handled = GLib.Error.new_literal(Gio.io_error_quark(), 'Handled',
                                         Gio.IOErrorEnum.FAILED_HANDLED)
        for action, title in (
                ('unmount', file_browser._gtk('Unable to unmount “%s”')),
                ('eject', file_browser._gtk('Unable to eject “%s”'))):
            self.places.activate_action('places.' + action, None)
            start = getattr(mount, action + '_with_operation')
            callback = start.call_args.args[3]
            finish = action + '_with_operation_finish'
            with mock.patch.object(file_browser.message_dialog,
                                   'MessageDialog') as dialog:
                getattr(mount, finish).side_effect = handled
                callback(mount, mock.Mock(), None)
                dialog.assert_not_called()
                getattr(mount, finish).side_effect = busy
                callback(mount, mock.Mock(), None)
            dialog.return_value.set_text.assert_called_once_with(
                title % 'Stick', 'Device busy')
            dialog.return_value.run_async.assert_called_once()

    def test_the_place_is_opened_and_its_path_copied(self):
        self._click(_TOP)
        self.places.activate_action('places.open', None)
        self.assertEqual(_TOP, self.browser.get_current_folder())
        self.assertEqual(_TOP, _clipboard_text(
            self.places,
            lambda: self.places.activate_action('places.copy', None)))


class EditBookmarkTest(MComixTest):

    def test_only_that_bookmark_changes_and_other_bytes_stay(self):
        path = os.path.join(self.tmp_dir, 'bookmarks')
        one, two = (Gio.File.new_for_path(os.path.join(self.tmp_dir, name))
                    .get_uri().encode() for name in ('one', 'two'))
        with open(path, 'wb') as out:
            out.write(one + b' \xff\n' + two + b' Two\nsftp://host/x\n')
        file_browser.edit_bookmark(path, os.path.join(self.tmp_dir, 'two'),
                                   '')
        with open(path, 'rb') as got:
            self.assertEqual(one + b' \xff\n' + two + b'\nsftp://host/x\n',
                             got.read())
        file_browser.edit_bookmark(path, os.path.join(self.tmp_dir, 'one'),
                                   None)
        with open(path, 'rb') as got:
            self.assertEqual(two + b'\nsftp://host/x\n', got.read())


    def test_a_bookmark_written_another_way_is_renamed_and_removed(self):
        """bookmarked() lists a line with a trailing slash, as another
        program may write it; Rename and Remove left it as it was."""
        path = os.path.join(self.tmp_dir, 'bookmarks')
        shelf = os.path.join(self.tmp_dir, 'shelf')
        uri = Gio.File.new_for_path(shelf).get_uri().encode() + b'/'
        with open(path, 'wb') as out:
            out.write(uri + b' Shelf\n')
        file_browser.edit_bookmark(path, shelf, 'Books')
        with open(path, 'rb') as got:
            self.assertEqual(uri[:-1] + b' Books\n', got.read())
        file_browser.edit_bookmark(path, shelf, None)
        with open(path, 'rb') as got:
            self.assertEqual(b'', got.read())


class SidebarWidthTest(_BrowserCase):

    def test_the_line_beside_the_places_is_where_it_was_left(self):
        self.assertEqual(self.browser.places.natural_width,
                         self.browser._paned.get_position())
        self.assertTrue(wait_for(lambda: self.browser._paned.get_width()))
        self.browser._paned.set_position(103)
        self.browser.release()
        self.assertEqual(103, chooser_settings.store().get('sidebar-width'))
        other = file_browser.FileBrowser()
        self.addCleanup(other.release)
        self.assertEqual(103, other._paned.get_position())

    def test_the_places_are_measured_where_the_theme_reaches_them(self):
        """A theme's rule for the chooser's places was missed: they were
        measured before they were in it."""
        css = Gtk.CssProvider()
        css.load_from_string(
            'filechooser .sidebar-label { margin-left: 120px; }')
        display = file_browser.widgets.display()
        Gtk.StyleContext.add_provider_for_display(display, css, 900)
        self.addCleanup(Gtk.StyleContext.remove_provider_for_display,
                        display, css)
        browser = file_browser.FileBrowser()
        self.addCleanup(browser.release)
        self.window_holding(browser, (800, 600))
        # Wider than the names alone, 148 px at least, measured before;
        # how much wider depends on the fonts.
        self.assertGreater(browser.places.natural_width, 148)
        self.assertEqual(browser.places.natural_width,
                         browser._paned.get_position())

    def test_the_places_narrow_down_to_their_icons(self):
        self.assertLess(self.browser.places.get_size_request()[0],
                        self.browser.places.natural_width)


class AddBookmarksTest(MComixTest):

    def test_new_folders_go_on_top_and_the_rest_stays_as_it_was(self):
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        old = Gio.File.new_for_path(self.tmp_dir).get_uri().encode()
        with open(bookmarks, 'wb') as out:
            out.write(old + b' Name \xff\nsftp://host/x\n')
        folder = os.path.join(self.tmp_dir, 'new')
        file_browser.add_bookmarks(bookmarks, [self.tmp_dir, folder])
        file_browser.add_bookmarks(bookmarks, [folder])
        with open(bookmarks, 'rb') as written:
            self.assertEqual(
                [Gio.File.new_for_path(folder).get_uri().encode(),
                 old + b' Name \xff', b'sftp://host/x'],
                written.read().splitlines())


class AccessibleNameTest(_BrowserCase):

    def test_what_shows_no_words_of_its_own_is_named(self):
        self._show()
        label = Gtk.AccessibleProperty.LABEL
        # What the check reads: a plain entry has no name.
        self.assertFalse(Gtk.test_accessible_has_property(Gtk.Entry(), label))
        root = next(_children(
            self.browser.path_bar.get_child().get_child()))
        for widget in (self.browser.location_entry, self.browser.search_entry,
                       self.browser.filter_choice, root, self.browser.listing,
                       self.browser.grid):
            with self.subTest(widget=type(widget).__name__):
                self.assertTrue(Gtk.test_accessible_has_property(widget, label))
        self.assertTrue(self.browser.filter_choice.get_tooltip_text())


class FilterChoiceTest(_BrowserCase):

    def _filter(self, name, pattern):
        file_filter = Gtk.FileFilter(name=name)
        file_filter.add_pattern(pattern)
        return file_filter

    def test_hidden_until_a_filter_is_offered_the_first_then_in_use(self):
        choice = self.browser.filter_choice
        self.assertFalse(choice.get_visible())
        books, pages = self._filter('Books', '*.cbz'), self._filter('Pages', '*.jpg')
        self.browser.add_filter(books)
        self.browser.add_filter(pages)
        self.assertTrue(choice.get_visible())
        self.assertIs(books, self.browser.get_filter())
        self.assertEqual([books, pages], self.browser.list_filters())
        self.assertEqual(['Books', 'Pages'],
                         [choice.get_model().get_string(i) for i in range(2)])

    def test_choosing_in_the_drop_down_filters_and_setting_one_shows_it(self):
        self._make('a.cbz', 'b.jpg', 'inner/')
        books, pages = self._filter('Books', '*.cbz'), self._filter('Pages', '*.jpg')
        self.browser.add_filter(books)
        self.browser.add_filter(pages)
        self._show()
        self.assertEqual(['inner', 'a.cbz'], self.browser.shown_names())
        self.browser.filter_choice.set_selected(1)
        self.assertIs(pages, self.browser.get_filter())
        self.assertEqual(['inner', 'b.jpg'], self.browser.shown_names())
        self.browser.set_filter(books)
        self.assertEqual(0, self.browser.filter_choice.get_selected())
        self.assertEqual(['inner', 'a.cbz'], self.browser.shown_names())


class PlacesTest(_BrowserCase):

    def _paths(self):
        return [row.path for row in self.browser.places.rows()]

    def test_home_and_the_top_are_there_each_place_once(self):
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        with open(bookmarks, 'w', encoding='utf-8') as out:
            out.write('%s Home again\n' % Gio.File.new_for_path(
                GLib.get_home_dir()).get_uri())
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks):
            places.fill()
        recent, *paths = self._paths()
        self.assertIsNone(recent)
        self.assertEqual(GLib.get_home_dir(), paths[0])
        self.assertIn(_TOP, paths)
        self.assertEqual(len(paths), len(set(paths)))

    def test_a_line_sets_off_each_group_of_places_as_in_gtks_chooser(self):
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        with open(bookmarks, 'w', encoding='utf-8') as out:
            out.write('%s\n' % Gio.File.new_for_path(self.folder).get_uri())
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks):
            places.fill()
        pump()
        lined = [row.path for row in places.rows()
                 if isinstance(row.get_header(), Gtk.Separator)]
        # The bookmarks, and the top, after the recent files, home and
        # its folders.
        self.assertEqual(self.folder, lined[0])
        self.assertEqual(_TOP, lined[-1])
        self.assertIsNone(places.rows()[0].get_header())

    def test_themes_style_the_browser_as_gtks_chooser(self):
        # They style GTK's chooser by these names: the places' background
        # and the padding of the cells and of the path bar's buttons.
        self.assertEqual('filechooser', self.browser.get_css_name())
        self.assertEqual('placessidebar', self.browser.places.get_css_name())
        self.assertEqual('pathbar',
                         self.browser.path_bar.get_child().get_child()
                         .get_css_name())
        self._make('a.cbz')
        self._show()
        self.assertTrue(wait_for(lambda: any(
            label.get_text() == 'a.cbz'
            for label in _labels(self.browser.listing))))
        label = next(label for label in _labels(self.browser.listing)
                     if label.get_text() == 'a.cbz')
        self.assertEqual('filelistcell',
                         label.get_parent().get_parent().get_css_name())

    def test_bookmarks_are_read_as_gtk_writes_them(self):
        os.makedirs(os.path.join(self.folder, 'named'))
        os.makedirs(os.path.join(self.folder, 'plain one'))
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        with open(bookmarks, 'w', encoding='utf-8') as out:
            out.write('%s Named place\n' % Gio.File.new_for_path(
                os.path.join(self.folder, 'named')).get_uri())
            out.write('%s\n' % Gio.File.new_for_path(
                os.path.join(self.folder, 'plain one')).get_uri())
            out.write('sftp://host/folder Remote\n')
            out.write('file:///no/such/folder Gone\n')
        self.assertEqual(
            [(os.path.join(self.folder, 'named'), 'Named place'),
             (os.path.join(self.folder, 'plain one'), 'plain one')],
            file_browser.bookmarked(bookmarks))
        self.assertEqual([], file_browser.bookmarked(
            os.path.join(self.folder, 'no-bookmarks')))
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks):
            places.fill()
        self.assertIn(os.path.join(self.folder, 'named'), self._paths())

    def test_the_place_shown_is_marked_and_a_click_goes_there(self):
        places = self.browser.places
        self._show(GLib.get_home_dir())
        self.assertEqual(GLib.get_home_dir(),
                         places.listing.get_selected_row().path)
        self._show()
        self.assertIsNone(places.listing.get_selected_row())
        top = next(row for row in places.rows() if row.path == _TOP)
        top.emit('activate')
        self.assertEqual(_TOP, self.browser.get_current_folder())
        self.assertIs(top, places.listing.get_selected_row())

    def test_recent_files_shown_in_place_of_a_folder(self):
        self._make('used.cbz', 'gone.cbz', 'other.cbz')
        manager = Gtk.RecentManager(
            filename=os.path.join(self.tmp_dir, 'recently-used.xbel'))
        for name in ('used.cbz', 'gone.cbz'):
            self.assertTrue(manager.add_item(Gio.File.new_for_path(
                os.path.join(self.folder, name)).get_uri()))
        os.remove(os.path.join(self.folder, 'gone.cbz'))
        self.browser.recent_manager = manager
        self._show()
        places = self.browser.places
        recent = places.rows()[0]
        self.assertIsNone(recent.path)
        recent.emit('activate')
        self.assertTrue(self.browser.is_recent())
        self.assertTrue(wait_for(lambda: not self.browser.is_loading()))
        self.assertIsNone(self.browser.get_current_folder())
        self.assertIs(recent, places.listing.get_selected_row())
        # No folder stays marked in the path bar, as if shown: a lone
        # button stands for the recent files.
        bar = self.browser.path_bar
        self.assertEqual([], bar.folders)
        self.assertIsNone(bar.below())
        lone = bar._box.get_first_child()
        self.assertIsNone(lone.get_next_sibling())
        self.assertTrue(lone.get_active())
        lone.emit('clicked')
        self.assertTrue(lone.get_active())
        self.assertTrue(self.browser.is_recent())
        self.browser.show_location('page.cbz')
        self.assertEqual(os.path.join(GLib.get_home_dir(), 'page.cbz'),
                         self.browser._typed_path())
        self.browser.hide_location()
        self.assertEqual(['used.cbz'], self.browser.shown_names())
        self.assertTrue(self.browser.folder_column.get_visible())
        with mock.patch.object(file_browser.GLib, 'get_home_dir',
                               return_value=self.tmp_dir):
            self.assertEqual(['shelf'], [self.browser.folder_of(info)
                                         for info in self.browser._sorted])
        self.browser.set_search('nothing')
        self.assertEqual([], self.browser.shown_names())
        self.assertTrue(self.browser.folder_column.get_visible())
        self.browser.set_search('')
        self.assertEqual(['used.cbz'], self.browser.shown_names())
        self.assertTrue(self.browser.folder_column.get_visible())
        self._show()
        self.assertFalse(self.browser.is_recent())
        self.assertFalse(self.browser.folder_column.get_visible())
        self.assertIn(self.folder, [each.get_path() for each in bar.folders])
        self.assertEqual(['other.cbz', 'used.cbz'], self.browser.shown_names())
        self.browser.show_recent()
        self.assertIs(recent, places.listing.get_selected_row())

    def test_no_recent_files_where_the_desktop_keeps_none(self):
        """The desktop's privacy settings can turn recent files off; the
        browser still listed them, as GTK's chooser does not."""
        self._show()
        off = mock.Mock(props=mock.Mock(gtk_recent_files_enabled=False))
        with mock.patch.object(Gtk.Settings, 'get_default',
                               return_value=off):
            self.browser.places.fill()
            # A volume not mounted has no path either.
            self.assertNotIn(None, [row.path
                                    for row in self.browser.places.rows()
                                    if row.volume is None])
            self.browser.show_recent()
        self.assertFalse(self.browser.is_recent())
        self.assertEqual(self.folder, self.browser.get_current_folder())

    def test_recent_files_come_newest_first(self):
        self._make('a.cbz', 'b.cbz', 'c.cbz')

        def used(name, when):
            uri = Gio.File.new_for_path(os.path.join(self.folder, name)).get_uri()
            return mock.Mock(get_uri=lambda: uri, get_modified=lambda:
                             GLib.DateTime.new_from_unix_utc(when))
        self.browser.recent_manager = mock.Mock(get_items=lambda: [
            used('a.cbz', 1), used('c.cbz', 3), used('b.cbz', 2)])
        # Changed in the order opposite to the one they were used in.
        for name, when in (('a.cbz', 30), ('b.cbz', 20), ('c.cbz', 10)):
            os.utime(os.path.join(self.folder, name), (when, when))
        self.browser.show_recent()
        self.assertTrue(wait_for(lambda: not self.browser.is_loading()))
        self.assertEqual(['c.cbz', 'b.cbz', 'a.cbz'],
                         self.browser.shown_names())
        # As in GTK's chooser, Modified says when each was used, and
        # sorts by it; it said when each was changed, against the order
        # they came in.
        self.assertEqual([3, 2, 1], [file_browser._modified_key(info)
                                     for info in self.browser._sorted])
        self.browser.listing.sort_by_column(self.browser._modified_column,
                                            Gtk.SortType.ASCENDING)
        self.assertEqual(['a.cbz', 'b.cbz', 'c.cbz'],
                         self.browser.shown_names())
        # And Folder where each is from the home folder, as GTK's
        # Location says it; it said the whole path.
        info = self.browser._sorted.get_item(0)
        for home, folder in ((self.folder, 'Home'),
                             (self.tmp_dir, 'shelf'),
                             (os.path.join(self.tmp_dir, 'elsewhere'),
                              self.folder)):
            with mock.patch.object(file_browser.GLib, 'get_home_dir',
                                   return_value=home):
                self.assertEqual(folder, self.browser.folder_of(info))
        self.browser.listing.sort_by_column(
            self.browser._sort_columns['name'], Gtk.SortType.ASCENDING)
        self._show()
        self.assertEqual(['a.cbz', 'b.cbz', 'c.cbz'],
                         self.browser.shown_names())

    def test_recent_files_are_looked_up_away_from_the_main_loop(self):
        """One on a mount that no longer answers hung the window."""
        self._make(*('%d.cbz' % number for number in range(30)))
        threads = []
        look_up = file_browser.FileBrowser._info_of

        def info_of(path):
            threads.append(threading.current_thread())
            return look_up(path)
        uris = [Gio.File.new_for_path(os.path.join(self.folder, name))
                .get_uri() for name in sorted(os.listdir(self.folder))]
        self.browser.recent_manager = mock.Mock(get_items=lambda: [
            mock.Mock(get_uri=lambda uri=uri: uri, get_modified=lambda:
                      GLib.DateTime.new_from_unix_utc(0)) for uri in uris])
        with mock.patch.object(file_browser.FileBrowser, '_info_of',
                               staticmethod(info_of)), \
                _taken_up_away() as held:
            self.browser.show_recent()
            self.assertTrue(self.browser.is_loading())
            self.assertTrue(wait_for(lambda: not self.browser.is_loading()))
        # Nor does the look hold the browser, which only the main
        # thread takes up.
        self.assertEqual([], held)
        self.assertEqual(30, len(threads))
        self.assertNotIn(threading.main_thread(), threads)
        self.assertEqual(30, len(self.browser.shown_names()))
        # Another folder shown meanwhile is not filled with them.
        with mock.patch.object(file_browser.FileBrowser, '_info_of',
                               staticmethod(info_of)):
            self.browser.show_recent()
            self._show()
        pump()
        self.assertFalse(self.browser.is_recent())
        self.assertEqual(30, len(self.browser.shown_names()))
        self.assertEqual(0, self.browser._recent.get_n_items())

    def test_bookmarks_are_looked_for_away_from_the_main_loop(self):
        """One on a mount that no longer answers hung the window; one
        found missing is left out, as before."""
        there = os.path.join(self.folder, 'there')
        os.mkdir(there)
        gone = os.path.join(self.folder, 'gone')
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        with open(bookmarks, 'w', encoding='utf-8') as out:
            for folder in (there, gone):
                out.write('%s\n' % Gio.File.new_for_path(folder).get_uri())
        threads = []
        isdir = os.path.isdir

        def looked_for(path):
            if path in (there, gone):
                threads.append(threading.current_thread())
            return isdir(path)
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks), \
                mock.patch('os.path.isdir', looked_for):
            places.fill()
            self.assertTrue(wait_for(lambda: len(threads) == 2))
            self.assertTrue(wait_for(lambda: gone not in self._paths()))
        self.assertNotIn(threading.main_thread(), threads)
        self.assertIn(there, self._paths())
        # What a look started before the last one found is stale.
        places._bookmarks_checked(places._check_generation - 1, {there})
        self.assertIn(there, self._paths())

    def test_one_look_for_the_bookmarks_at_a_time(self):
        """Each listing started a look of its own beside one still
        waiting on a mount, and they piled up."""
        gone = os.path.join(self.tmp_dir, 'gone')
        bookmarks = os.path.join(self.tmp_dir, 'bookmarks')
        with open(bookmarks, 'w', encoding='utf-8') as out:
            out.write('%s\n' % Gio.File.new_for_path(gone).get_uri())
        held = threading.Event()
        self.addCleanup(held.set)
        looks = []
        isdir = os.path.isdir

        def looked_for(path):
            if path == gone:
                looks.append(path)
                held.wait(10)
            return isdir(path)
        places = self.browser.places
        with mock.patch.object(places, 'bookmarks_file', bookmarks), \
                mock.patch('os.path.isdir', looked_for):
            for _ in range(3):
                places.fill()
            self.assertTrue(wait_for(lambda: looks))
            pump()
            self.assertEqual(1, len(looks))
            # Nor does the look hold the places, whose last reference it
            # could otherwise drop away from the main thread.
            look = next(frame for frame in sys._current_frames().values()
                        if _running(frame, looked_for))
            self.assertFalse(_holds(look, places))
            held.set()
            # One more, for the listings made while it waited.
            self.assertTrue(wait_for(lambda: len(looks) == 2))
            self.assertTrue(wait_for(lambda: gone not in self._paths()))
            pump()
        self.assertEqual(2, len(looks))

    def test_a_mount_coming_or_going_lists_them_anew(self):
        places = self.browser.places
        with mock.patch.object(places, 'fill') as fill:
            places._monitor.emit('mount-added', None)
        fill.assert_called_once()
        places.release()
        with mock.patch.object(places, 'fill') as fill:
            places._monitor.emit('mount-removed', None)
        fill.assert_not_called()


def _children(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        child = child.get_next_sibling()


def _labels(widget):
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, Gtk.Label):
            yield child
        yield from _labels(child)
        child = child.get_next_sibling()


def _row_cells(name_box):
    """The size, type and date the row holding the name cell <name_box>
    shows."""
    shown = name_box.get_parent()
    cell = None if shown is None else shown.get_parent()
    if cell is None or cell.get_parent() is None:
        return None
    figures = []
    sibling = cell.get_next_sibling()
    while sibling is not None:
        shown = sibling.get_first_child()
        label = None if shown is None else shown.get_first_child()
        if isinstance(label, Gtk.Label):
            figures.append(label.get_text())
        sibling = sibling.get_next_sibling()
    return figures if len(figures) == 3 else None


class IconTest(MComixTest):

    def test_a_thumbnail_up_to_date_or_else_the_icon_of_the_type(self):
        info = Gio.FileInfo()
        info.set_icon(Gio.ThemedIcon.new('image-png'))
        self.assertIsNone(file_browser.thumbnail_of(info))
        self.assertEqual('image-png',
                         file_browser.type_icon(info).get_names()[0])
        info.set_attribute_byte_string(Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH,
                                       '/thumbnails/a.png')
        self.assertEqual('/thumbnails/a.png', file_browser.thumbnail_of(info))
        info.set_attribute_boolean(Gio.FILE_ATTRIBUTE_THUMBNAIL_IS_VALID,
                                   False)
        self.assertIsNone(file_browser.thumbnail_of(info))
        self.assertEqual('text-x-generic', file_browser.type_icon(
            Gio.FileInfo()).get_names()[0])

    def test_a_thumbnail_keeps_its_shape(self):
        """An image draws a GIcon square, which stretched a cover in the
        grid to 96 pixels by 96; a texture keeps its shape."""
        from gi.repository import GdkPixbuf
        path = os.path.join(self.tmp_dir, 'cover.png')
        pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8,
                                      50, 100)
        pixbuf.fill(0xff0000ff)
        pixbuf.savev(path, 'png', [], [])
        info = Gio.FileInfo()
        info.set_icon(Gio.ThemedIcon.new('image-png'))
        info.set_attribute_byte_string(Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH,
                                       path)
        image = Gtk.Image(pixel_size=96)
        file_browser.show_icon(image, info)
        # The icon of the type until the thumbnail has been read.
        self.assertEqual(Gtk.ImageType.GICON, image.get_storage_type())
        self.assertTrue(wait_for(lambda: image.get_storage_type()
                                 == Gtk.ImageType.PAINTABLE))
        paintable = image.get_paintable()
        self.assertEqual(0.5, paintable.get_intrinsic_aspect_ratio())

    def test_a_thumbnail_read_late_leaves_the_next_file_alone(self):
        path = os.path.join(self.tmp_dir, 'cover.png')
        from gi.repository import GdkPixbuf
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 4, 8) \
            .savev(path, 'png', [], [])
        first = Gio.FileInfo()
        first.set_attribute_byte_string(Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH,
                                        path)
        image = Gtk.Image()
        file_browser.show_icon(image, first)
        second = Gio.FileInfo()
        second.set_icon(Gio.ThemedIcon.new('folder'))
        file_browser.show_icon(image, second)
        # Long enough for the first file's thumbnail to have been read.
        self.assertFalse(wait_for(lambda: image.get_storage_type()
                                  == Gtk.ImageType.PAINTABLE, seconds=0.5))
        self.assertEqual('folder', image.get_gicon().get_names()[0])

    def test_the_list_shows_the_icons_in_colour_as_gtks_chooser(self):
        self.assertIn(Gio.FILE_ATTRIBUTE_STANDARD_ICON,
                      file_browser._ATTRIBUTES.split(','))
        place = Gio.File.new_for_path(self.tmp_dir)
        info = place.query_info(file_browser._ATTRIBUTES,
                                Gio.FileQueryInfoFlags.NONE, None)
        names = file_browser.type_icon(info).get_names()
        self.assertIn('folder', names)
        # Newer GLib adds the symbolic names, after the others.
        self.assertFalse(names[0].endswith('-symbolic'), names)


class TypeTextTest(MComixTest):

    def _info(self, mime_type, folder=False):
        info = Gio.FileInfo()
        # On Windows a content type is an extension.
        info.set_content_type(Gio.content_type_from_mime_type(mime_type)
                              or mime_type)
        info.set_file_type(Gio.FileType.DIRECTORY if folder
                           else Gio.FileType.REGULAR)
        return info

    @unittest.skipIf(sys.platform == 'win32',
                     "Windows' content types have no generic icons")
    def test_a_file_is_named_by_its_kind_as_in_gtks_chooser(self):
        # Both caches: a kind looked up by a test before kept the name
        # it had then.
        for cache in (file_browser._categories, file_browser._content_text):
            cache.cache_clear()
            self.addCleanup(cache.cache_clear)
        with mock.patch.object(file_browser, '_gtk',
                               lambda text: 'gtk:' + text):
            self.assertEqual('gtk:Image', file_browser.type_text(
                self._info('image/png')))
            self.assertEqual('gtk:Archive', file_browser.type_text(
                self._info('application/zip')))

    def test_a_folder_has_no_type_and_another_file_its_description(self):
        self.assertEqual('', file_browser.type_text(
            self._info('inode/directory', folder=True)))
        # A kind GTK has no name for is described.
        unknown = self._info('application/x-no-such-kind')
        self.assertEqual(
            Gio.content_type_get_description(unknown.get_content_type()),
            file_browser.type_text(unknown))


class ModifiedTextTest(MComixTest):

    def _info(self, when):
        info = Gio.FileInfo()
        info.set_modification_date_time(when)
        return info

    def test_dates_read_as_in_gtks_chooser(self):
        """The time today, then "Yesterday", the day of the week within
        a week, the day and month within the year, and the year too
        before it, in GTK's words: "3. Dez" and "Do" in German."""
        now = GLib.DateTime.new_local(2026, 12, 9, 15, 30, 0)

        def text(*when):
            return file_browser.modified_text(
                self._info(GLib.DateTime.new_local(*when)), now)

        with mock.patch.object(file_browser, '_gtk', lambda text: text):
            self.assertEqual('08:05', text(2026, 12, 9, 8, 5, 0))
            self.assertEqual('00:00', text(2026, 12, 9, 0, 0, 0))
            self.assertEqual('Yesterday', text(2026, 12, 8, 23, 59, 0))
            self.assertEqual(GLib.DateTime.new_local(2026, 12, 3, 8, 0, 0)
                             .format('%a'), text(2026, 12, 3, 8, 0, 0))
            month = GLib.DateTime.new_local(2026, 12, 2, 8, 0, 0).format('%b')
            self.assertEqual('2 ' + month, text(2026, 12, 2, 8, 0, 0))
            month = GLib.DateTime.new_local(2025, 1, 20, 8, 0, 0).format('%b')
            self.assertEqual('20 %s 2025' % month, text(2025, 1, 20, 8, 0, 0))
        self.assertEqual('', file_browser.modified_text(Gio.FileInfo(), now))

    def test_the_time_beside_the_date_and_on_a_12_hour_clock(self):
        now = GLib.DateTime.new_local(2026, 12, 9, 15, 30, 0)

        def text(*when, twelve=False):
            return file_browser.modified_text(
                self._info(GLib.DateTime.new_local(*when)), now,
                with_time=True, twelve_hour=twelve)

        with mock.patch.object(file_browser, '_gtk', lambda text: text):
            self.assertEqual('08:05', text(2026, 12, 9, 8, 5, 0))
            self.assertEqual('Yesterday 23:59', text(2026, 12, 8, 23, 59, 0))
            month = GLib.DateTime.new_local(2025, 1, 20, 8, 0, 0).format('%b')
            self.assertEqual('20 %s 2025 08:00' % month,
                             text(2025, 1, 20, 8, 0, 0))
            morning = GLib.DateTime.new_local(2026, 12, 9, 8, 5, 0)
            self.assertEqual(morning.format('8:05 %p'),
                             text(2026, 12, 9, 8, 5, 0, twelve=True))

    def test_the_words_are_gtks_own(self):
        with mock.patch.object(file_browser.GLib, 'dgettext',
                               lambda domain, text: domain + ':' + text):
            self.assertEqual('gtk40:Yesterday', file_browser._gtk('Yesterday'))
