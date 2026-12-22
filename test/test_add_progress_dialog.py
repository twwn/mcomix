"""Adding a batch of books to the library, a few at a time.

The connection commits every statement by itself, so without a
transaction each of add_book()'s three writes is a journal write and an
fsync of its own; with one for the whole batch the database was locked
while the windows answered.
"""

import os
import shutil
import sqlite3
import unittest.mock

from gi.repository import GLib, Gtk

from . import (MComixTest, NORMAL_ZIP, copy_rar_set, descendants,
               get_testfile_path, pump, skip_unless_rar_reads, wait_for)

from mcomix import constants
from mcomix.dialog import Response
from mcomix.library import add_progress_dialog
from mcomix.library import backend as backend_module


class _StubLibrary(Gtk.Window):

    """Enough of the library view for the progress dialog to sit on."""

    def __init__(self, library_backend):
        super().__init__()
        #: The window questions are asked over: the library view's
        #: is the main window, this stub stands in for both.
        self.window = self
        self.backend = library_backend
        self.messages = []

    def tell(self, message, error=False):
        self.messages.append(message)


class AddProgressDialogTest(MComixTest):

    def setUp(self):
        super().setUp()
        os.makedirs(constants.DATA_DIR, exist_ok=True)
        self.backend = backend_module.LibraryBackend()
        self.collection = self.backend.add_collection('Shelf')
        self.library = _StubLibrary(self.backend)
        # add_book() reads the archive to learn its format, pages and
        # size; what is under test is the writing that follows.
        self.isolation_levels = []
        real_add_book = self.backend.add_book

        def add_book(path, collection=None):
            self.isolation_levels.append(self.backend._con.isolation_level)
            return real_add_book(path, collection)

        self.backend.add_book = add_book
        self.paths = [os.path.join(self.tmp_dir, '%d.cbz' % n)
                      for n in range(4)]

    def tearDown(self):
        for window in Gtk.Window.list_toplevels():
            if window.get_visible():
                window.destroy()
        pump()
        self.backend.close()
        backend_module._backend = None
        super().tearDown()

    def _start(self, paths):
        """Start adding the books at <paths>; what the dialog says of
        them once it is done goes into self.answers."""
        self.answers = []
        return add_progress_dialog._AddLibraryProgressDialog(
            self.library, paths, self.collection,
            lambda *answer: self.answers.append(answer))

    def _add(self, paths):
        self._start(paths)
        self.assertTrue(wait_for(lambda: self.answers))

    def _one_at_a_time(self):
        """Have each stretch add one book."""
        self.enterContext(unittest.mock.patch.multiple(
            add_progress_dialog, _STRETCH=0, _PAUSE=1))

    def _start_with_the_first(self, paths):
        """Start adding the books at <paths>, and return in the pause
        after the first, which outlasts the test."""
        self._one_at_a_time()
        self._start(paths)
        add_progress_dialog._PAUSE = 60000
        self.assertTrue(wait_for(lambda: self.isolation_levels))

    def _good(self, name):
        path = os.path.join(self.tmp_dir, name)
        shutil.copy(NORMAL_ZIP, path)
        return path

    def test_the_books_of_a_stretch_are_one_transaction(self):
        self.enterContext(unittest.mock.patch.object(
            add_progress_dialog, '_STRETCH', 60))
        statements = []
        self.backend._con.set_trace_callback(statements.append)
        self._add([self._good('one.cbz'), self._good('two.cbz')])
        self.assertEqual(1, sum(statement.startswith('BEGIN')
                                for statement in statements))

    def test_every_book_is_added_in_a_transaction(self):
        self._add(self.paths)

        self.assertEqual(['IMMEDIATE'] * len(self.paths),
                         self.isolation_levels,
                         'the books were added one commit at a time')

    def test_the_connection_is_left_in_auto_commit_mode(self):
        self._add(self.paths)

        self.assertIsNone(self.backend._con.isolation_level,
                          'the library would wait for a commit that never '
                          'comes for the rest of the session')

    def test_the_books_are_committed(self):
        # The transaction has to be closed rather than left open or
        # rolled back, so the books are looked for afterwards.
        archives = [self._good('one.cbz'), self._good('two.cbz')]

        self._add(archives)

        self.assertFalse(self.backend._con.in_transaction)
        self.assertEqual(
            archives,
            sorted(book.path for book in
                   [self.backend.get_book_by_path(p) for p in archives]),
            'the books the dialog added are not in the library')

    def test_a_damaged_book_does_not_stop_the_rest(self):
        """A tar archive broken off halfway raised out of add_book(), and
        so out of the loop: the books after it were never added, and the
        progress dialog stayed on screen."""
        with open(get_testfile_path('archives', '02-TAR-Normal.tar'),
                  'rb') as whole:
            data = whole.read()
        damaged = os.path.join(self.tmp_dir, 'damaged.tar')
        with open(damaged, 'wb') as book:
            book.write(data[:len(data) // 2])
        after = self._good('after.cbz')

        self._add([damaged, after])

        self.assertIsNone(self.backend.get_book_by_path(damaged))
        self.assertIsNotNone(self.backend.get_book_by_path(after),
                             'the book after the damaged one was not added')
        self.assertFalse(
            [window for window in Gtk.Window.list_toplevels()
             if isinstance(window, add_progress_dialog._AddLibraryProgressDialog)
             and window.get_visible()],
            'the progress dialog stayed up')

    def test_the_bar_follows_the_books_gone_through(self):
        """It followed the books added, so one that could not be added
        held it back: a folder of damaged books, or of a RAR set's later
        volumes, filled it a part of the way and no further."""
        self._one_at_a_time()
        good = self._good('good.cbz')
        paths = [self._damaged('bad.cbz'), self._damaged('worse.cbz'), good,
                 self._damaged('worst.cbz')]
        real = self.backend.add_book
        fractions = []

        def add_book(path, collection=None):
            dialog, = [window for window in Gtk.Window.list_toplevels()
                       if isinstance(
                           window,
                           add_progress_dialog._AddLibraryProgressDialog)]
            bar, = [widget for widget in descendants(dialog)
                    if isinstance(widget, Gtk.ProgressBar)]
            fractions.append(bar.get_fraction())
            return real(path, collection)

        self.backend.add_book = add_book

        self._add(paths)

        self.assertEqual([0.0, 0.25, 0.5, 0.75], fractions)

    def _damaged(self, name):
        path = os.path.join(self.tmp_dir, name)
        with open(path, 'wb') as book:
            book.write(b'not a book')
        return path

    def test_the_reader_is_told_which_books_were_not_added(self):
        self._add([self._damaged('bad.cbz'), self._good('good.cbz')])

        self.assertEqual(
            ['Could not add 1 book to the library: bad.cbz'],
            self.library.messages)

    def test_a_long_list_is_not_named_in_full(self):
        self._add([self._damaged('%d.cbz' % n) for n in range(5)])

        self.assertEqual(
            ['Could not add 5 books to the library: 0.cbz, 1.cbz, 2.cbz, …'],
            self.library.messages)

    def test_books_all_added_leave_the_status_bar_alone(self):
        self._add([self._good('good.cbz')])

        self.assertEqual([], self.library.messages)

    def test_the_later_volumes_of_a_set_are_not_missed(self):
        """They are left out on purpose, and the set is there through
        its first volume."""
        skip_unless_rar_reads(self)
        paths = copy_rar_set(self.tmp_dir, 'Multivolume')

        self._add(paths)

        self.assertEqual([], self.library.messages)

    def test_stopping_still_says_what_was_not_added(self):
        self._one_at_a_time()
        damaged, after = self._damaged('bad.cbz'), self._damaged('after.cbz')
        dialog = self._start([damaged, after])
        self.assertTrue(wait_for(lambda: self.isolation_levels))

        dialog.response(Response.CLOSE)
        wait_for(lambda: len(self.isolation_levels) > 1, seconds=0.2)

        self.assertEqual(1, len(self.isolation_levels))
        self.assertEqual(
            ['Could not add 1 book to the library: bad.cbz'],
            self.library.messages)
        self.assertEqual([(0, [damaged])], self.answers)

    def test_the_database_is_free_between_two_stretches(self):
        """The whole batch was one transaction, with the main loop run
        in the middle of it: another MComix waited for the lock."""
        first = self._good('one.cbz')
        self._start_with_the_first([first, self._good('two.cbz')])
        self.assertFalse(self.backend._con.in_transaction)
        self.assertIsNone(self.backend._con.isolation_level)
        self.assertIsNotNone(self.backend.get_book_by_path(first))

    def test_closing_a_book_does_not_wait_for_the_batch(self):
        """FileHandler.close_file() runs the main loop until nothing is
        due, which is never so while an idle callback is left."""
        self._start_with_the_first(self.paths)
        turns = 0
        context = GLib.MainContext.default()
        while context.pending() and turns < 4000:
            context.iteration(False)
            turns += 1
        self.assertEqual(1, len(self.isolation_levels))

    def test_a_name_that_is_not_utf8_is_shown_as_far_as_it_reads(self):
        bad = os.path.join(self.tmp_dir, 'b\udce4d.cbz')
        dialog = self._start([bad, self._good('good.cbz')])
        self.assertIn('b\ufffdd.cbz', dialog._path_label.get_text())
        self.assertTrue(wait_for(lambda: self.answers))
        self.assertEqual([(1, [bad])], self.answers)

    def test_a_library_that_cannot_be_written_says_so_and_ends(self):
        error = sqlite3.OperationalError('database or disk is full')
        error.sqlite_errorcode = sqlite3.SQLITE_FULL
        with unittest.mock.patch.object(self.backend, 'end_transaction',
                                        side_effect=error), \
                self.assertLogs('mcomix', 'ERROR'):
            self._add(self.paths[:1])
        self.backend.end_transaction()
        self.assertEqual('Could not change the library: the disk it is on '
                         'is full.', self.library.messages[-1])
