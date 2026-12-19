"""Saving a book that takes a while: the dialog, Cancel, and what has to
wait for the save.

The book is a copy of the four-page test archive.  The packer is slowed
down to a file every so often, so that the save outlasts the moment
save_progress waits before it shows anything - which the tests shorten
as well.
"""

import os
import shutil
import threading
import unittest.mock

from gi.repository import GLib, Gtk

from . import (MComixTest, NORMAL_ZIP, fresh_bookmarks_store, pump,
               visible_prompts, wait_for, WaitGaveUp)

from mcomix import archive_packer
from mcomix import save_progress
from mcomix import edit_panel
from mcomix import file_mover
from mcomix.dialog import Response


def _progress_dialogs():
    return [window for window in Gtk.Window.list_toplevels()
            if isinstance(window, save_progress._SaveProgressDialog)
            and window.get_visible()]


def _once_the_dialog_is_up(step):
    """Run <step> from the main loop once the progress dialog is up."""
    def look():
        if not _progress_dialogs():
            return GLib.SOURCE_CONTINUE
        step(_progress_dialogs()[0])
        return GLib.SOURCE_REMOVE
    GLib.timeout_add(20, look)


class _Work:

    """The work a save waits on, done when the test says so."""

    def __init__(self):
        self.done = False
        self.written = (0, 10)
        self.asked = 0
        self.stopped = False

    def finished(self, timeout=0):
        return self.done

    def progress(self):
        self.asked += 1
        return self.written

    def stop(self):
        self.stopped = True
        self.done = True


class WaitingTest(MComixTest):

    """What waiting() shows while the work lasts, and what it leaves."""

    def setUp(self):
        super().setUp()
        self.parent = self.window_holding(Gtk.Label())
        self.work = _Work()

    def _wait(self, step):
        """Wait on the work as a save does, running <step> with the
        dialog once it is up; the work ends after <step> unless it says
        otherwise."""
        def then(dialog):
            # An exception in a callback of the main loop is only
            # printed, so the work ends whatever <step> does.
            try:
                step(dialog)
            finally:
                self.work.done = True
        quiet = unittest.mock.patch.object(save_progress, 'QUIET_SECONDS', 0)
        with quiet:
            _once_the_dialog_is_up(then)
            save_progress.waiting(self.parent, '/books/book.cbz')(self.work)

    def test_work_done_within_the_quiet_time_shows_nothing(self):
        self.work.done = True
        with unittest.mock.patch.object(save_progress,
                                        '_SaveProgressDialog') as made:
            save_progress.waiting(self.parent, '/books/book.cbz')(self.work)
        made.assert_not_called()
        self.assertTrue(self.parent.get_sensitive())

    def test_the_bar_follows_the_work(self):
        seen = []

        def halfway(dialog):
            self.work.written = (5, 10)
            wait_for(lambda: dialog._bar.get_fraction() == 0.5)
            seen.append((dialog._bar.get_fraction(),
                         dialog._bar.get_show_text()))
        self._wait(halfway)
        self.assertEqual([(0.5, True)], seen)

    def test_the_bar_is_left_alone_once_the_work_is_done(self):
        self._wait(lambda dialog: None)
        asked = self.work.asked
        # A tick of the bar is due every 100 ms while it lasts.
        with self.assertWarns(WaitGaveUp):
            wait_for(lambda: self.work.asked != asked, seconds=0.3)

    def test_cancel_stops_the_work_and_cannot_be_pressed_again(self):
        seen = {}

        def cancel(dialog):
            cancel_button = dialog.get_widget_for_response(Response.CANCEL)
            seen['default'] = dialog.get_default_widget() is cancel_button
            seen['modal'] = dialog.get_modal()
            seen['resizable'] = dialog.get_resizable()
            dialog.response(Response.CANCEL)
            seen['pressable'] = cancel_button.get_sensitive()
        self._wait(cancel)
        self.assertTrue(self.work.stopped)
        self.assertEqual({'default': True, 'modal': True, 'resizable': False,
                          'pressable': False}, seen)

    def test_a_window_not_taking_input_before_still_takes_none(self):
        other = Gtk.Window()
        self.addCleanup(other.destroy)
        other.set_sensitive(False)
        with unittest.mock.patch.object(save_progress, 'QUIET_SECONDS', 0):
            _once_the_dialog_is_up(
                lambda dialog: setattr(self.work, 'done', True))
            save_progress.waiting(self.parent, '/books/book.cbz',
                                  also=[other])(self.work)
        self.assertFalse(other.get_sensitive())
        self.assertTrue(self.parent.get_sensitive())

    def test_what_waited_for_a_save_runs_once(self):
        ran = []
        self._wait(lambda dialog: save_progress.after_saving(
            lambda: ran.append('after')))
        pump()
        self.assertEqual(['after'], ran)
        self.work = _Work()
        self._wait(lambda dialog: None)
        pump()
        self.assertEqual(['after'], ran)


class LongSaveTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        fresh_bookmarks_store()
        self.shelf = os.path.join(self.tmp_dir, 'shelf')
        os.makedirs(self.shelf)
        self.book = os.path.join(self.shelf, 'book.zip')
        shutil.copyfile(NORMAL_ZIP, self.book)
        self.open_main_window(open_path=self.book)
        images = self.window.imagehandler
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.file_loaded
            and images.get_number_of_pages() == 4
            and all(images.page_is_available(page) for page in range(1, 5)),
            seconds=20))
        with open(self.book, 'rb') as fp:
            self.before = fp.read()
        quiet = unittest.mock.patch.object(save_progress, 'QUIET_SECONDS', 0)
        quiet.start()
        self.addCleanup(quiet.stop)
        # Each file waits for the test to let it in.
        self.go_on = threading.Event()
        self.addCleanup(self.go_on.set)
        add = archive_packer._ZipWriter.add

        def held_add(writer, path, name):
            self.go_on.wait(10)
            add(writer, path, name)

        slow = unittest.mock.patch.object(archive_packer._ZipWriter, 'add',
                                          held_add)
        slow.start()
        self.addCleanup(slow.stop)
        with unittest.mock.patch.object(self.window.file_actions,
                                        'offer_to_save'):
            self.assertTrue(self.window.file_actions.remove_pages({1}))
        pump()

    def tearDown(self):
        self.go_on.set()
        self.close_main_window()
        fresh_bookmarks_store()
        super().tearDown()

    def test_a_long_save_shows_its_progress_and_keeps_the_window_drawn(self):
        seen = {}

        def step(dialog):
            seen['window sensitive'] = self.window.get_sensitive()
            seen['transient for'] = dialog.get_transient_for()
            seen['saving'] = save_progress.saving()
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.assertTrue(self.window.file_actions.save_archive())
        self.assertEqual({'window sensitive': False,
                          'transient for': self.window,
                          'saving': True}, seen,
                         'the main loop did not run during the save')
        self.assertFalse(save_progress.saving())
        self.assertTrue(self.window.get_sensitive())
        self.assertEqual([], _progress_dialogs())
        with open(self.book, 'rb') as fp:
            self.assertNotEqual(self.before, fp.read())

    def test_cancel_keeps_the_archive_and_says_nothing_went_wrong(self):
        def step(dialog):
            dialog.response(Response.CANCEL)
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.assertFalse(self.window.file_actions.save_archive())
        pump()
        with open(self.book, 'rb') as fp:
            self.assertEqual(self.before, fp.read(),
                             'the archive was written over')
        self.assertEqual(['book.zip'], os.listdir(self.shelf))
        self.assertEqual([], visible_prompts(),
                         'a stopped save was reported as failed')
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'the changes went with the save')
        self.assertTrue(self.window.get_sensitive())

    def test_closing_the_dialog_stops_the_save_and_waits_for_it(self):
        seen = []

        def step(dialog):
            dialog.close()
            seen.append(dialog.get_visible())
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.assertFalse(self.window.file_actions.save_archive())
        self.assertEqual([True], seen,
                         'the dialog went before the save had stopped')
        with open(self.book, 'rb') as fp:
            self.assertEqual(self.before, fp.read())

    def test_a_close_asked_for_during_the_save_waits_for_it(self):
        """The pages being packed are the files the book was extracted
        to, and closing it removes them."""
        seen = []

        def step(dialog):
            self.window.filehandler.close_file()
            seen.append(self.window.filehandler.file_loaded)
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.assertTrue(self.window.file_actions.save_archive())
        self.assertEqual([True], seen, 'the book closed under the save')
        self.assertTrue(wait_for(
            lambda: not self.window.filehandler.file_loaded))

    def test_a_book_handed_over_during_the_save_opens_after_it(self):
        other = os.path.join(self.tmp_dir, 'other.zip')
        shutil.copyfile(NORMAL_ZIP, other)
        seen = []

        def step(dialog):
            self.window.open_from_outside([other])
            seen.append(self.window.filehandler.get_path_to_base())
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.assertTrue(self.window.file_actions.save_archive())
        self.assertEqual([self.book], seen, 'the book closed under the save')
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == other,
            seconds=10))

    def test_a_save_on_closing_that_is_stopped_keeps_the_book_open(self):
        closed = []

        def step(dialog):
            dialog.response(Response.CANCEL)
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.window.file_actions._closing_answered(
            Response.YES, lambda: closed.append(True))
        self.assertEqual([], closed, 'the book closed after Cancel')
        self.assertTrue(self.window.filehandler.file_loaded)
        with open(self.book, 'rb') as fp:
            self.assertEqual(self.before, fp.read())

    def test_save_as_from_the_editor_can_be_cancelled_as_well(self):
        self.window.file_actions.forget_changes()
        edit_panel.open_editor(None, self.window)
        editor = self.window.built_panel(edit_panel.EditPanel)
        self.assertIsNotNone(editor)
        self.addCleanup(self.window.hide_editor)
        target = os.path.join(self.shelf, 'copy.cbz')
        seen = []

        def step(dialog):
            seen.append((self.window.get_sensitive(), editor.is_sensitive(),
                         dialog.get_transient_for() is self.window))
            dialog.response(Response.CANCEL)
            self.go_on.set()

        _once_the_dialog_is_up(step)
        editor._pack_archive(target)
        pump()
        self.assertEqual([(False, False, True)], seen)
        self.assertFalse(os.path.exists(target))
        self.assertEqual(['book.zip'], os.listdir(self.shelf))
        self.assertTrue(self.window.editor_shown(),
                        'the editor closed after Cancel')
        self.assertTrue(editor.is_sensitive())
        self.assertTrue(self.window.get_sensitive())
        self.assertEqual([], visible_prompts())



class LongMoveTest(MComixTest):

    """A book moved to another disk is copied there, which for a large
    book on a slow disk takes minutes: the window froze, with nothing to
    say how far the copy was and no way to stop it."""

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        fresh_bookmarks_store()
        self.shelf = os.path.join(self.tmp_dir, 'shelf')
        self.elsewhere = os.path.join(self.tmp_dir, 'elsewhere')
        os.makedirs(self.shelf)
        os.makedirs(self.elsewhere)
        self.book = os.path.join(self.shelf, 'book.zip')
        shutil.copyfile(NORMAL_ZIP, self.book)
        for patch in (
                unittest.mock.patch.object(save_progress, 'QUIET_SECONDS', 0),
                unittest.mock.patch.object(file_mover, 'same_file_system',
                                           return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        # The copy waits for the test to let it start.
        self.go_on = threading.Event()
        self.addCleanup(self.go_on.set)
        copy_file = file_mover._copy_file

        def held(source, destination, copy):
            self.go_on.wait(10)
            copy_file(source, destination, copy)

        held_copy = unittest.mock.patch.object(file_mover, '_copy_file', held)
        held_copy.start()
        self.addCleanup(held_copy.stop)

    def tearDown(self):
        self.go_on.set()
        self.close_main_window()
        fresh_bookmarks_store()
        super().tearDown()

    def _open_book(self):
        self.open_main_window(open_path=self.book)
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded,
                                 seconds=20))

    def test_a_long_move_shows_its_progress_and_keeps_the_window_drawn(self):
        self._open_book()
        seen = {}

        def step(dialog):
            seen['window sensitive'] = self.window.get_sensitive()
            seen['progress'] = dialog._packer.progress()
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.window.file_actions._move_now(self.elsewhere)
        self.assertEqual({'window sensitive': False,
                          'progress': (0, os.path.getsize(NORMAL_ZIP))},
                         seen, 'the main loop did not run during the move')
        self.assertEqual([], _progress_dialogs())
        self.assertTrue(self.window.get_sensitive())
        self.assertEqual([], os.listdir(self.shelf))
        self.assertEqual(['book.zip'], os.listdir(self.elsewhere))
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base()
            == os.path.join(self.elsewhere, 'book.zip'), seconds=10))

    def test_cancel_leaves_the_book_where_it_was_and_says_nothing(self):
        self._open_book()

        def step(dialog):
            dialog.response(Response.CANCEL)
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.window.file_actions._move_now(self.elsewhere)
        pump()
        self.assertEqual(['book.zip'], os.listdir(self.shelf))
        self.assertEqual([], os.listdir(self.elsewhere),
                         'the half copy was left behind')
        self.assertEqual([], visible_prompts(),
                         'a stopped move was reported as failed')
        self.assertEqual(self.book, self.window.filehandler.get_path_to_base())

    def test_cancel_in_a_move_of_several_books_keeps_the_rest_too(self):
        self.open_main_window()
        other = os.path.join(self.shelf, 'other.zip')
        shutil.copyfile(NORMAL_ZIP, other)

        def step(dialog):
            dialog.response(Response.CANCEL)
            self.go_on.set()

        _once_the_dialog_is_up(step)
        self.window.file_actions.move_books([self.book, other],
                                            self.elsewhere, self.window)
        pump()
        self.assertEqual(['book.zip', 'other.zip'],
                         sorted(os.listdir(self.shelf)))
        self.assertEqual([], os.listdir(self.elsewhere))
        self.assertEqual([], visible_prompts())


# vim: expandtab:sw=4:ts=4
