"""A closed main window is freed.

MComix builds one main window per process, so a window that outlived
being closed cost a reader nothing; the test suite builds one per test,
and every one of them stayed alive with everything it showed, which made
each test in a process slower than the one before.  GTK 4 does not
dispose a destroyed window's widgets, and the handlers Python connected
to them, held in C, keep the window from Python's collector.
"""

import gc
import weakref
from unittest import mock

from gi.repository import Gtk

from . import (MComixTest, NORMAL_ZIP, close_a_main_window, collect_garbage,
               pump, wait_for)
from .test_dialog_freed import _holders

from mcomix import constants
from mcomix import edit_panel
from mcomix import main
from mcomix.library import view as library_view


class MainWindowFreedTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.prepare_main_window()

    def assertFreedOnClose(self, open_path=None, then=None):
        """Build a main window on <open_path>, do <then> with it, close it
        as the tests and a quit do, and check that nothing holds it
        afterwards.

        The window is only ever held here, so that the test itself is
        not what keeps it alive.
        """
        window = main.MainWindow(open_path=open_path)
        main.set_main_window(window)
        if open_path is not None:
            pages = window.imagehandler
            self.assertTrue(wait_for(
                lambda: pages.get_number_of_pages() > 0, seconds=20))
            del pages
        if then is not None:
            then(window)
        pump()
        ref = weakref.ref(window)
        window.terminate_program()
        window.destroy()
        main.set_main_window(None)
        del window
        pump()
        collect_garbage()
        if ref() is not None:
            self.fail('the closed main window is still alive, held by %s'
                      % sorted(set(_holders(ref()))))

    def test_an_empty_window(self):
        self.assertFreedOnClose()

    def test_a_window_with_a_book(self):
        self.assertFreedOnClose(NORMAL_ZIP)

    def test_a_window_whose_archive_editor_was_opened(self):
        """The editor is no window of its own: it is a panel the window
        keeps once made, and goes with the window, whether it was closed
        or still open, its actions and lists with it."""
        def edited(window):
            edit_panel.open_editor(None, window)
            pump()
            window.built_panel(edit_panel.EditPanel).load_original_files()
            window.hide_editor()
            edit_panel.open_editor(None, window)
            pump()
        self.assertFreedOnClose(NORMAL_ZIP, edited)

    def test_a_window_whose_enhance_card_was_shown(self):
        """Enhance image is a panel the window keeps once made, as the
        editor is, following the pages while it is shown."""
        def enhanced(window):
            window.actiongroup.get_action('enhance_image').activate()
            pump()
        self.assertFreedOnClose(NORMAL_ZIP, enhanced)

    def test_a_window_whose_library_was_shown_over_a_book(self):
        """The library is a panel the window keeps once made, with a
        worker thread that draws its covers, which the window stops as
        it closes."""
        def shown(window):
            window.actiongroup.get_action('library').activate()
            pump()
            library = window.panel_shown(library_view.LibraryView)
            library.add_books([NORMAL_ZIP])
            library.book_area.display_covers(constants.COLLECTION_ALL)
            covers = library.book_area._covers
            self.assertTrue(wait_for(lambda: any(covers.each_item())),
                            'the book never showed')
        self.assertFreedOnClose(NORMAL_ZIP, shown)

    def test_the_title_bar_is_left_to_the_window(self):
        # On Windows GTK draws the title bar itself, in a header bar it
        # makes a child of the window and takes off again only when it
        # disposes of the window.  Taken off and freed before that, it
        # was unparented a second time, freed, and the test workers on
        # Windows died of access violations in the collector.  A title
        # bar set from here stands in for it: GTK keeps it the same way.
        # Set before the window is shown, as GTK sets its own.
        finalized = []
        shown = main.MainWindow.present

        def present(window):
            bar = Gtk.HeaderBar()
            bar.weak_ref(finalized.append, 'title bar')
            window.set_titlebar(bar)
            shown(window)

        with mock.patch.object(main.MainWindow, 'present', present):
            window = main.MainWindow()
        main.set_main_window(window)
        pump()
        close_a_main_window(window)
        self.assertEqual(finalized, [], 'the title bar went before its window')
        del window
        gc.collect()
        pump()
        self.assertEqual(finalized, ['title bar'])
