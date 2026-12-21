"""The slideshow, which turns or scrolls the page on a timer."""

import unittest.mock

from gi.repository import GLib, Gtk

from . import MComixTest, NORMAL_ZIP, pump, wait_for

from mcomix import message_dialog
from mcomix import page_panel
from mcomix.preferences import prefs


class _Covering(page_panel.PagePanel):

    """A panel in the pages' place."""


class _Floating(page_panel.PagePanel):

    """A panel that leaves the pages in view."""

    covers_pages = False


class SlideshowTest(MComixTest):

    def setUp(self):
        super().setUp()
        # A long delay, so that no tick comes of its own accord.
        prefs['slideshow delay'] = 60000
        self.open_main_window_on_a_book()
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_number_of_pages() > 1,
            seconds=20))
        pump()
        self.slideshow = self.window.slideshow
        self.action = self.window.actiongroup.get_action('slideshow')

    def tearDown(self):
        self.action.set_active(False)
        self.close_main_window()
        super().tearDown()

    def _button(self):
        """The button's icon, and what its tooltip says it does, without
        the key the tooltip ends with."""
        button = self.window.uimanager.slideshow_button
        return (button.get_child().get_icon_name(),
                button.get_tooltip_text().split(' (')[0])

    def test_the_screen_is_kept_on_for_as_long_as_it_runs(self):
        """Nobody touches a key during a slideshow, so the desktop
        dimmed and locked the screen in the middle of it."""
        screen = self.slideshow._screen
        self.assertFalse(screen.is_held())
        self.action.set_active(True)
        self.assertTrue(screen.is_held())
        self.slideshow.update_delay()
        self.assertTrue(screen.is_held())
        self.action.set_active(False)
        self.assertFalse(screen.is_held())

    def test_closing_the_book_lets_the_screen_go(self):
        self.action.set_active(True)
        self.window.filehandler.close_file()
        pump()
        self.assertFalse(self.slideshow._screen.is_held())

    def test_closing_the_book_ends_it(self):
        """It went on with no book, its toggle out of reach, and turned
        the pages of whichever book was opened next."""
        self.action.set_active(True)
        self.window.filehandler.close_file()
        pump()
        self.assertFalse(self.slideshow.is_running())
        self.assertFalse(self.action.get_active())
        self.assertEqual('media-playback-start-symbolic', self._button()[0])
        self.window.filehandler.open_file(NORMAL_ZIP)
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        self.assertFalse(self.slideshow.is_running())
        self.assertNotIn('Slideshow', self.window.get_title())

    def test_a_panel_in_the_pages_place_ends_it(self):
        """It went on turning the pages under the library or the
        archive editor, whose toggle and key were held back there, so
        nothing could stop it; walking on into the next book under the
        editor closed the book being edited."""
        self.action.set_active(True)
        self.window.show_panel(_Covering)
        self.assertFalse(self.slideshow.is_running())
        self.assertFalse(self.action.get_active())
        self.assertFalse(self.slideshow._screen.is_held())

    def test_a_panel_beside_the_pages_leaves_it_going(self):
        self.action.set_active(True)
        self.window.show_panel(_Floating)
        self.assertTrue(self.slideshow.is_running())

    def test_a_book_opened_over_the_last_keeps_it_going(self):
        """Which is how it goes on to the next book."""
        self.action.set_active(True)
        self.window.filehandler.open_file(NORMAL_ZIP)
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        self.assertTrue(self.slideshow.is_running())
        self.assertTrue(self.action.get_active())

    def test_starting_and_stopping_says_so_on_the_button_and_in_the_title(self):
        self.assertEqual(('media-playback-start-symbolic', 'Start slideshow'),
                         self._button())
        self.action.set_active(True)
        self.assertTrue(self.slideshow.is_running())
        self.assertEqual(('media-playback-stop-symbolic', 'Stop slideshow'),
                         self._button())
        # The book's name first, which a task bar keeps when it cuts the
        # title short.
        book = self.window.imagehandler.get_pretty_current_filename()
        self.assertTrue(book)
        self.assertEqual('%s – %s – Slideshow' % (
            book, self.window.statusbar.get_page_number()),
            self.window.get_title())
        self.action.set_active(False)
        self.assertFalse(self.slideshow.is_running())
        self.assertEqual(('media-playback-start-symbolic', 'Start slideshow'),
                         self._button())
        self.assertEqual('%s – %s' % (
            book, self.window.statusbar.get_page_number()),
            self.window.get_title())

    def test_a_tick_turns_the_page_and_keeps_going(self):
        prefs['number of pixels to scroll per slideshow event'] = 0
        page = self.window.imagehandler.get_current_page()
        self.assertTrue(self.slideshow._next())
        self.assertEqual(page + 1, self.window.imagehandler.get_current_page())

    def test_turns_that_go_somewhere_keep_it_going(self):
        prefs['number of pixels to scroll per slideshow event'] = 0
        self.action.set_active(True)
        page = self.window.imagehandler.get_current_page()
        self.assertTrue(self.slideshow._next())
        self.assertTrue(self.slideshow._next())
        self.assertEqual(page + 2, self.window.imagehandler.get_current_page())
        self.assertTrue(self.slideshow.is_running())

    def test_it_ends_where_a_turn_leads_nowhere(self):
        """At the last page of the last book it ticked on for good,
        holding the screen on and saying SLIDESHOW in the title."""
        prefs['number of pixels to scroll per slideshow event'] = 0
        prefs['slideshow can go to next archive'] = False
        prefs['auto open next archive'] = False
        prefs['auto open next directory'] = False
        last = self.window.imagehandler.get_number_of_pages()
        self.window.set_page(last)
        pump()
        with unittest.mock.patch.object(
                self.slideshow._screen, 'release') as released:
            self.action.set_active(True)
            # The turn is tried first: the next book may yet open.
            self.assertTrue(self.slideshow._next())
            self.assertTrue(self.slideshow.is_running())
            self.assertFalse(self.slideshow._next())
            self.assertFalse(self.slideshow.is_running())
            released.assert_called_once_with()
        self.assertEqual(last, self.window.imagehandler.get_current_page())
        self.assertEqual(('media-playback-start-symbolic', 'Start slideshow'),
                         self._button())

    def test_a_tick_waits_while_a_question_is_up(self):
        """With "Delete a.zip?" up, the show went on into the next book
        behind it, and the question named a book no longer shown."""
        prefs['number of pixels to scroll per slideshow event'] = 0
        page = self.window.imagehandler.get_current_page()
        question = message_dialog.MessageDialog(self.window, modal=True)
        question.set_text('Delete?')
        question.present()
        self.addCleanup(question.destroy)
        pump()
        self.assertTrue(self.slideshow._next())
        self.assertEqual(page, self.window.imagehandler.get_current_page())
        question.destroy()
        pump()
        self.assertTrue(self.slideshow._next())
        self.assertEqual(page + 1, self.window.imagehandler.get_current_page())

    def test_a_tick_goes_on_under_a_window_that_asks_nothing(self):
        """Only a modal window shown over the main window holds the
        show: not one that is not modal, one put away, or one that is
        another window's question."""
        prefs['number of pixels to scroll per slideshow event'] = 0
        loose = Gtk.Window(transient_for=self.window, modal=False)
        hidden = Gtk.Window(transient_for=self.window, modal=True)
        other = Gtk.Window()
        others_question = Gtk.Window(transient_for=other, modal=True)
        for window in (loose, hidden, other, others_question):
            self.addCleanup(window.destroy)
            window.present()
        pump()
        hidden.set_visible(False)
        pump()
        page = self.window.imagehandler.get_current_page()
        self.assertTrue(self.slideshow._next())
        self.assertEqual(page + 1, self.window.imagehandler.get_current_page())

    def test_a_tick_scrolls_where_the_preferences_say_so(self):
        prefs['number of pixels to scroll per slideshow event'] = 40
        page = self.window.imagehandler.get_current_page()
        with unittest.mock.patch.object(
                self.window, 'scroll', return_value=True) as scrolled:
            self.assertTrue(self.slideshow._next())
        scrolled.assert_called_once_with(0, 40)
        self.assertEqual(page, self.window.imagehandler.get_current_page())

    def test_a_tick_turns_where_the_page_ends_whatever_the_wheel_does(self):
        """With "flip with wheel" off the show stayed on its first page
        for good, and with it on each page's end stood for as many
        ticks as key presses are counted before a turn."""
        prefs['number of pixels to scroll per slideshow event'] = 40
        prefs['number of key presses before page turn'] = 3
        for flip in (False, True):
            with self.subTest(flip_with_wheel=flip):
                prefs['flip with wheel'] = flip
                page = self.window.imagehandler.get_current_page()
                with unittest.mock.patch.object(
                        self.window, 'scroll', return_value=False):
                    self.assertTrue(self.slideshow._next())
                self.assertEqual(
                    page + 1, self.window.imagehandler.get_current_page())

    def test_a_step_back_turns_back_where_the_page_begins(self):
        prefs['number of pixels to scroll per slideshow event'] = -40
        self.window.set_page(2)
        pump()
        with unittest.mock.patch.object(
                self.window, 'scroll', return_value=False) as scrolled:
            self.assertTrue(self.slideshow._next())
        scrolled.assert_called_once_with(0, -40)
        self.assertEqual(1, self.window.imagehandler.get_current_page())

    def test_a_new_delay_restarts_a_running_slideshow_on_it(self):
        self.action.set_active(True)
        before = self.slideshow._id
        prefs['slideshow delay'] = 50000
        self.slideshow.update_delay()
        self.assertTrue(self.slideshow.is_running())
        self.assertNotEqual(before, self.slideshow._id)
        # The timer it replaced is gone.
        self.assertIsNone(
            GLib.MainContext.default().find_source_by_id(before))

    def test_a_new_delay_leaves_a_stopped_slideshow_stopped(self):
        self.slideshow.update_delay()
        self.assertFalse(self.slideshow.is_running())
