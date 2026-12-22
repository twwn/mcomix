""""Select books > Books that cannot be read in full..." in the library
(mcomix.library.book_check_dialog), from the command to the books it
selects."""

import errno
import os
import shutil
import threading
import unittest.mock
import zipfile

from gi.repository import Gtk

from . import (children, damage_member, get_testfile_path, label_texts,
               line_art_png, pump, refuse_passwords, stop_on_the_second,
               wait_for)
from .test_library import _LibraryWindowTest
from mcomix.dialog import Response
from mcomix.library import book_check
from mcomix.library import book_check_dialog
from mcomix.preferences import prefs


class BookCheckDialogTest(_LibraryWindowTest):

    """A sound book, a damaged one and an encrypted one."""

    def setUp(self):
        super().setUp()
        self.library = self._open_all()
        self.asked = refuse_passwords(self)
        self.sound = self._book('sound.cbz')
        self.damaged = self._book('damaged.cbz')
        damage_member(self.damaged, '02.png')
        self.encrypted = os.path.join(self.tmp_dir, 'encrypted.zip')
        shutil.copy(get_testfile_path('archives', 'Encrypted.zip'),
                    self.encrypted)

    def _book(self, name):
        path = os.path.join(self.tmp_dir, name)
        with zipfile.ZipFile(path, 'w') as book:
            for number in (1, 2, 3):
                book.writestr('%02d.png' % number, line_art_png())
        return path

    def _started(self, *paths):
        """Hold <paths> in the library, give the command and answer with
        its window."""
        self._held(self.library, *paths)
        self.library.book_area.check_books()
        found, = [window for window in Gtk.Window.list_toplevels()
                  if isinstance(window, book_check_dialog.BookCheckDialog)]
        self.addCleanup(found.destroy)
        return found

    def _checked(self, *paths):
        found = self._started(*paths)
        self.assertTrue(wait_for(lambda: found.finished, seconds=20))
        pump()
        return found

    def test_the_books_that_cannot_be_read_are_listed(self):
        found = self._checked(self.sound, self.damaged, self.encrypted)
        self.assertEqual({self.damaged: book_check.Fault.DAMAGED,
                          self.encrypted: book_check.Fault.ENCRYPTED},
                         {path: checked.fault
                          for path, checked in found.found.items()})
        self.assertEqual([], self.asked)
        # The window's content alone: on Windows a cover's tooltip,
        # "sound.cbz", turned up among the window's labels.
        texts = '\n'.join(label_texts(found.get_content_area()))
        self.assertIn('2 books cannot be read in full.', texts)
        self.assertIn('damaged - 1 file cannot be read', texts)
        self.assertNotIn('sound.cbz', texts)

    def test_they_are_selected_in_the_library(self):
        found = self._checked(self.sound, self.damaged, self.encrypted)
        # Before Close, which stays the last button.
        self.assertEqual(
            [found.get_widget_for_response(book_check_dialog._SELECT),
             found.get_widget_for_response(Response.CANCEL)],
            list(children(found._button_row)))
        found.response(book_check_dialog._SELECT)
        pump()
        self.assertEqual(
            sorted([self.damaged, self.encrypted]),
            sorted(item.path for item in
                   self.library.book_area._selected_items()))

    def test_they_are_selected_in_the_library_shown_again(self):
        """The pages can be given their place back while the list is
        up.  "Select in Library" then selected covers out of sight, and
        the library showed them unselected when it came back."""
        found = self._checked(self.sound, self.damaged, self.encrypted)
        self.window.leave_library()
        pump()
        self.assertIsNone(self._shown())
        found.response(book_check_dialog._SELECT)
        pump()
        self.assertIs(self.library, self._shown())
        self.assertEqual(
            sorted([self.damaged, self.encrypted]),
            sorted(item.path for item in
                   self.library.book_area._selected_items()))

    def test_every_book_sound(self):
        found = self._checked(self.sound)
        self.assertEqual({}, found.found)
        self.assertIn('Every book can be read in full.',
                      found._status.get_text())
        self.assertIsNone(found.get_widget_for_response(
            book_check_dialog._SELECT))

    def test_a_book_not_there_is_left_to_its_own_entry(self):
        """"Books whose file is not there" selects those."""
        self._held(self.library, self.damaged)
        os.remove(self.damaged)
        found = self._checked()
        self.assertEqual({}, found.found)

    def test_a_disk_that_fails_is_not_the_book(self):
        def full(path, stop):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        self.enterContext(unittest.mock.patch.object(book_check, 'check',
                                                     full))
        found = self._checked(self.damaged)
        self.assertEqual({}, found.found)
        self.assertEqual([self.damaged], list(found.unchecked))
        self.assertIn('1 book could not be checked: see the log.',
                      found._status.get_text())

    def test_stop_lists_what_was_found(self):
        """One book at a time, and the second held until Stop."""
        self.enterContext(unittest.mock.patch.dict(prefs,
                                                   {'max threads': 1}))
        go = threading.Event()
        checked = book_check.check
        reads = []

        def check(path, stop):
            reads.append(path)
            if len(reads) == 2:
                go.wait(10)
            return checked(path, stop)
        self.enterContext(unittest.mock.patch.object(book_check, 'check',
                                                     check))
        found = self._started(self.damaged, self.sound, self.encrypted)
        self.assertFalse(stop_on_the_second(found, reads, go),
                         'Stop can be pressed again')
        self.assertEqual([self.damaged], list(found.found))
        self.assertIn('Stopped with 2 books not yet read.',
                      found._status.get_text())

    def test_the_window_destroyed_stops_the_check(self):
        """As it is with the library, which takes it along as it goes."""
        started = threading.Event()
        go = threading.Event()
        checked = book_check.check

        def check(path, stop):
            started.set()
            go.wait(10)
            return checked(path, stop)
        self.enterContext(unittest.mock.patch.object(book_check, 'check',
                                                     check))
        found = self._started(self.damaged, self.sound)
        self.assertTrue(started.wait(10))
        found.destroy()
        self.assertTrue(found._stop.is_set())
        go.set()
        found._thread.join(10)
        self.assertFalse(found._thread.is_alive())


    def test_quitting_stops_the_check_rather_than_waiting_for_it(self):
        """Quitting waited for the thread before the window went, so
        every book was read to the end with nothing on screen."""
        self.enterContext(unittest.mock.patch.dict(prefs,
                                                   {'max threads': 1}))
        reads = []
        told = []

        def check(path, stop):
            reads.append(path)
            told.append(stop.wait(2))
            raise book_check.Stopped()
        self.enterContext(unittest.mock.patch.object(book_check, 'check',
                                                     check))
        self._started(self.damaged, self.sound, self.encrypted)
        self.assertTrue(wait_for(lambda: reads))
        self.window.terminate_program()
        self.assertEqual([self.damaged], reads)
        self.assertEqual([True], told)
