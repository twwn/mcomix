"""The archive editor's panel in the window, in place of the pages.

While the panel has the pages' place, the sidebar of thumbnails is
hidden, the pages cannot be turned or transformed, the window's undo
waits for the editor's own, and the book can still be closed, which
takes the panel away.
"""

import os
import shutil
import unittest.mock

from gi.repository import Gio

from . import (NORMAL_ZIP, MComixTest, closing_offers, closing_prompts,
               get_testfile_path, pump, skip_unless_rar_reads, wait_for)

from mcomix.dialog import Response
from mcomix.preferences import prefs


class _Click:
    """What a Gtk.GestureClick tells a handler: the button, no modifiers."""

    def __init__(self, button):
        self._button = button

    def get_current_button(self):
        return self._button

    def get_current_event_state(self):
        return 0


class _Scroll:
    """What a Gtk.EventControllerScroll tells a handler: no modifiers."""

    def get_current_event_state(self):
        return 0

    def get_current_event_time(self):
        return 0


class _EditorBookTest(MComixTest):
    """What the editor tests share: the editor is hidden and its questions
    answered when a test ends, and a page is taken out in the panel."""

    def tearDown(self):
        self.window.hide_editor()
        for prompt in closing_prompts() + closing_offers():
            prompt.destroy()
        pump()
        self.close_main_window()
        super().tearDown()

    def _take_out_a_page(self):
        """Take a page out in the panel, which nothing else knows of."""
        self.panel._image_area._grid.select_only(0)
        self.panel._image_area._remove_pages()
        pump()

    def _another_book_waits(self, open_another, path):
        """<open_another>, a way to the book at <path>, asks about the
        changes to the open one, which cannot be written back: Go on
        editing keeps the book with them, and Close the book opens the
        other."""
        pages = self.window.imagehandler.get_image_files()
        book = self.window.imagehandler.get_real_path()
        for answer in (Response.NO, Response.YES):
            open_another()
            pump()
            self.assertEqual([], closing_offers(), 'there is no write offer')
            prompts = closing_prompts()
            self.assertEqual(1, len(prompts), 'the changes went unasked')
            self.assertEqual(book, self.window.imagehandler.get_real_path())
            self.assertEqual(pages, self.window.imagehandler.get_image_files())
            self.assertTrue(self.window.file_actions.edits_pending())
            prompts[0].emit('response', answer)
            pump()
        self.wait_for_pages()
        self.assertEqual(path, self.window.imagehandler.get_real_path())
        self.assertEqual([], closing_prompts())


class NotWrittenBackTest(_EditorBookTest):

    """A RAR is not written back unless the reader has asked for its
    format to be kept: its changes are asked about as a folder's are,
    whichever way the next book is come to."""

    def setUp(self):
        super().setUp()
        skip_unless_rar_reads(self)
        self.books = []
        for name in ('a.rar', 'b.rar', 'c.rar'):
            self.books.append(shutil.copy(
                get_testfile_path('archives', '03-RAR-Normal.rar'),
                os.path.join(self.tmp_dir, name)))
        self.open_main_window(open_path=self.books[1])
        self.wait_for_pages()
        self.panel = self.window.show_editor()
        self.panel.fetch()
        pump()
        self._take_out_a_page()
        self.assertTrue(self.window.file_actions.edits_pending(),
                        'the RAR can be written back: nothing to prove')

    def test_the_next_archive_waits_for_the_answer(self):
        self._another_book_waits(self.window.filehandler.next_archive,
                                 self.books[2])

    def test_the_previous_archive_waits_for_the_answer(self):
        self._another_book_waits(self.window.filehandler.previous_archive,
                                 self.books[0])

    def test_a_recent_file_waits_for_the_answer(self):
        uri = Gio.File.new_for_path(self.books[0]).get_uri()
        self._another_book_waits(
            lambda: self.window.uimanager.recent._load(uri), self.books[0])


class EditorModeTest(_EditorBookTest):

    def setUp(self):
        super().setUp()
        self.open_main_window_on_a_book()

    def test_closing_the_book_asks_about_its_changes_and_waits(self):
        """The panel's changes are the book's, so the window's question
        about changes the archive does not hold is the one asked: the
        close waits for the answer, and Close without saving closes."""
        self.panel = self.window.show_editor()
        self.panel.fetch()
        pump()
        self._take_out_a_page()
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'nothing was changed, so this proves nothing')

        self.window.filehandler.close_file()
        pump()
        offers = closing_offers()
        self.assertEqual(1, len(offers))
        self.assertTrue(self.window.filehandler.file_loaded,
                        'the book closed before the question was answered')
        offers[0].emit('response', Response.NO)
        pump()
        self.assertFalse(self.window.filehandler.file_loaded,
                         'the book was kept although the reader let it go')
        self.assertFalse(self.window.editor_shown())

    def test_escape_on_the_closing_question_keeps_the_book_and_its_changes(self):
        """Escape and the window's close button mean "take me back": the
        book stays open with its changes, a third button says so, and the
        next close asks again."""
        self.panel = self.window.show_editor()
        self.panel.fetch()
        pump()
        self._take_out_a_page()
        self.window.filehandler.close_file()
        pump()
        offers = closing_offers()
        self.assertEqual(1, len(offers))
        self.assertIsNotNone(offers[0].get_widget_for_response(Response.CANCEL),
                             'the question offers no way to go on editing')
        offers[0].emit('response', Response.DELETE_EVENT)
        pump()
        self.assertTrue(self.window.filehandler.file_loaded,
                        'Escape closed the book and dropped its changes')
        self.assertTrue(self.window.file_actions.has_unsaved_changes())

        self.window.filehandler.close_file()
        pump()
        self.assertEqual(1, len(closing_offers()),
                         'the next close did not ask again')
        closing_offers()[0].emit('response', Response.NO)
        pump()
        self.assertFalse(self.window.filehandler.file_loaded)

    def test_closing_the_book_with_no_change_asks_nothing(self):
        self.panel = self.window.show_editor()
        self.panel.fetch()
        pump()
        self.window.filehandler.close_file()
        pump()
        self.assertEqual([], closing_prompts())
        self.assertFalse(self.window.filehandler.file_loaded)

    def _sensitive(self, name):
        return self.window.uimanager.actions.get_action(name).get_sensitive()

    def test_the_panel_takes_the_pages_place_and_the_sidebar_goes(self):
        self.panel = self.window.show_editor()
        pump()
        self.assertTrue(self.window.editor_shown())
        self.assertTrue(self.panel.get_visible())
        self.assertFalse(self.window.thumbnailsidebar.get_visible())

        self.window.hide_editor()
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertFalse(self.panel.get_visible(),
                         'a hidden panel is still shown')
        self.assertEqual(self.window._should_toggle_be_visible('show thumbnails'),
                         self.window.thumbnailsidebar.get_visible(),
                         'the sidebar does not follow its preference again')

    def test_the_pages_wait_while_the_panel_has_their_place(self):
        waiting = ('next_page', 'previous_page', 'rotate_90', 'flip_horiz')
        self.assertEqual([True] * len(waiting),
                         [self._sensitive(name) for name in waiting],
                         'the book is open, so nothing waits yet')

        self.panel = self.window.show_editor()
        self.assertEqual([False] * len(waiting),
                         [self._sensitive(name) for name in waiting])
        self.assertTrue(self._sensitive('close'),
                        'the book must still be closable from the editor')
        # The editor's changes are the book's, on the one undo stack: the
        # editor greys none of the three (the stack greys them while it
        # has nothing to take back or make again).
        self.assertFalse({'undo', 'undo_all', 'redo'}
                         & self.window.panels_grey())

        self.window.hide_editor()
        self.assertEqual([True] * len(waiting),
                         [self._sensitive(name) for name in waiting])

    def test_f9_waits_under_the_panel(self):
        """F9 and View > Bars > Thumbnails changed the sidebar of
        thumbnails the editor hides, to show only once it had gone."""
        shown = prefs['show thumbnails']
        self.panel = self.window.show_editor()
        pump()
        self.assertFalse(self._sensitive('thumbnails'))
        self.assertIn('thumbnails', self.window.panels_wait())
        self.window.activate_action('win.thumbnails', None)
        self.assertEqual(shown, prefs['show thumbnails'])
        self.window.hide_editor()
        self.assertTrue(self._sensitive('thumbnails'))

    def test_the_wheel_does_not_turn_the_pages_under_the_panel(self):
        """The page area's wheel turns the book.  The panel covers the page
        area, but a turn must not come from the wheel while the panel has
        the pages' place; once the editor is hidden the same turns move the
        book, which is the check that they can."""
        handler = self.window.event_handler
        imagehandler = self.window.imagehandler
        self.assertGreater(imagehandler.get_number_of_pages(), 1,
                           'the fixture has too few pages to turn')
        self.panel = self.window.show_editor()
        pump()
        start = imagehandler.get_current_page()
        for _ in range(8):
            handler.scroll_wheel_event(_Scroll(), 0, 1)
            pump()
        self.assertEqual(start, imagehandler.get_current_page(),
                         'the wheel turned the book under the editor')

        self.window.hide_editor()
        pump()
        # A tall page is scrolled before it turns, so the wheel is turned
        # until the book moves, within a limit.
        for _ in range(60):
            if imagehandler.get_current_page() != start:
                break
            handler.scroll_wheel_event(_Scroll(), 0, 1)
            pump()
        self.assertNotEqual(start, imagehandler.get_current_page(),
                            'the wheel does not turn the book at all')

    def test_a_click_on_the_page_area_does_not_turn_the_pages_under_the_panel(self):
        """A click turns the page where the preference says a click turns
        it; under the panel it must not, and without the panel it does."""
        handler = self.window.event_handler
        imagehandler = self.window.imagehandler
        with unittest.mock.patch.dict(prefs, {'flip with click': True}):
            self.panel = self.window.show_editor()
            pump()
            start = imagehandler.get_current_page()
            # The right half of the page area turns forward, whatever its width.
            right = self.window.page_area.get_width() * 3 // 4
            for _ in range(3):
                self.window.was_out_of_focus = False
                handler.mouse_press_event(_Click(1), 1, right, 300)
                handler.mouse_release_event(_Click(1), 1, right, 300)
                pump()
            self.assertEqual(start, imagehandler.get_current_page(),
                             'a click turned the book under the editor')

            self.window.hide_editor()
            pump()
            # A press while the window is out of focus only raises it, and
            # the focus that clears the flag may never come here, so each
            # click is made as one from a window with the focus.
            for _ in range(10):
                if imagehandler.get_current_page() != start:
                    break
                self.window.was_out_of_focus = False
                handler.mouse_press_event(_Click(1), 1, right, 300)
                handler.mouse_release_event(_Click(1), 1, right, 300)
                pump()
            self.assertNotEqual(start, imagehandler.get_current_page(),
                                'a click does not turn the book at all')

    def test_closing_the_book_takes_the_panel_away(self):
        self.panel = self.window.show_editor()
        self.window.filehandler.close_file()
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertFalse(self.panel.get_visible())

    def test_the_keyboard_on_the_panel_is_the_editors(self):
        self.panel = self.window.show_editor()
        pump()
        self.panel._image_area._grid.grab_focus()
        pump()
        self.assertTrue(self.window.panel_has_keyboard())

        self.window.hide_editor()
        self.assertFalse(self.window.panel_has_keyboard())


class EditorFolderBookTest(_EditorBookTest):
    """A book read from a folder has no archive to be written over, so
    the editor's changes are asked about on the way out by the folder
    question, which waits for its answer and has no write offer."""

    def setUp(self):
        super().setUp()
        folder = os.path.join(self.tmp_dir, 'Pages')
        os.mkdir(folder)
        sources = sorted(os.listdir(get_testfile_path('images')))[:3]
        for name in sources:
            shutil.copy(get_testfile_path('images', name),
                        os.path.join(folder, name))
        self.open_main_window(open_path=os.path.join(folder, sources[0]))
        handler = self.window.imagehandler
        self.assertTrue(wait_for(
            lambda: handler.get_number_of_pages() == len(sources), seconds=20))

    def _editing_a_folder(self, change=True):
        """Show the editor over the folder book, and take a page out of
        it unless told not to."""
        self.panel = self.window.show_editor()
        self.panel.fetch()
        pump()
        if change:
            self._take_out_a_page()
            self.assertTrue(self.window.file_actions.edits_pending(),
                            'a folder book holds the change: nothing to prove')

    def _moved_and_back(self):
        """Move the first page last and back, checking that the move is
        a pending change, then close the book (_closes_unasked())."""
        pages = self.window.imagehandler.get_image_files()
        self.window.file_actions.apply_listing(pages[1:] + pages[:1])
        self.assertTrue(self.window.file_actions.edits_pending(),
                        'the move was no pending change')
        self.window.file_actions.apply_listing(pages)
        pump()
        self._closes_unasked()

    def _closes_unasked(self):
        """Nothing is pending, and the book closes without a question."""
        self.assertFalse(self.window.file_actions.edits_pending())
        self.window.filehandler.close_file()
        pump()
        self.assertEqual([], closing_prompts())
        self.assertFalse(self.window.filehandler.file_loaded)

    def test_closing_a_folder_book_with_changes_waits_for_the_answer(self):
        self._editing_a_folder()

        self.window.filehandler.close_file()
        pump()
        self.assertEqual([], closing_offers(), 'a folder has no write offer')
        prompts = closing_prompts()
        self.assertEqual(1, len(prompts))
        self.assertTrue(self.window.filehandler.file_loaded,
                        'the book closed before the question was answered')
        prompts[0].emit('response', Response.NO)
        pump()
        self.assertTrue(self.window.filehandler.file_loaded,
                        'Go on editing closed the book')
        self.assertTrue(self.window.editor_shown())

        self.window.filehandler.close_file()
        pump()
        prompts = closing_prompts()
        self.assertEqual(1, len(prompts), 'the next close asks again')
        prompts[0].emit('response', Response.YES)
        pump()
        self.assertFalse(self.window.filehandler.file_loaded,
                         'Close the book kept the book open')
        self.assertFalse(self.window.editor_shown())

    def test_opening_another_book_over_a_folder_with_changes_asks(self):
        """Only a book that could be written back was asked about when
        another was opened over it: a folder's changes went without a
        word."""
        self._editing_a_folder()
        self._another_book_waits(
            lambda: self.window.filehandler.open_file(NORMAL_ZIP), NORMAL_ZIP)

    def test_reading_a_folder_with_changes_anew_asks(self):
        self._editing_a_folder()
        self._another_book_waits(
            self.window.filehandler.refresh_file,
            self.window.imagehandler.get_real_path())

    def test_a_folder_book_put_back_by_hand_asks_nothing(self):
        """Pages moved and moved back are the book as it was opened: no
        change is lost when it closes."""
        self._editing_a_folder(change=False)
        self._moved_and_back()

    def test_a_folder_book_saved_as_an_archive_holds_no_change(self):
        """The editor's Save As puts the changes in an archive: closing
        the folder loses none of them, until the next change."""
        self._editing_a_folder()
        target = os.path.join(self.tmp_dir, 'Saved.cbz')
        with unittest.mock.patch.object(self.window.osd, 'show') as shown:
            self.panel._pack_archive(target)
            pump()
        # It used to give no sign that it had saved anything: the
        # editor closed on the book it was showing.
        shown.assert_called_once_with('Saved as %s' % target)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp_dir,
                                                    'Saved.cbz')))
        self.assertFalse(self.window.file_actions.edits_pending())
        self._moved_and_back()

    def test_closing_a_folder_book_with_no_change_asks_nothing(self):
        self._editing_a_folder(change=False)
        self._closes_unasked()
