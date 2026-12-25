""""Make books smaller..." in the library (mcomix.smaller_dialog), from
the steps asked for to the books written smaller."""

import errno
import os
import threading
import time
import types
import unittest.mock
import zipfile

from gi.repository import GLib, Gtk
from PIL import Image

from . import (MComixTest, children, drawn_page, encoded, pump,
               visible_prompts, wait_for)
from .test_library import _LibraryWindowTest
from mcomix import archive_packer
from mcomix import constants
from mcomix import preferences
from mcomix import smaller_dialog
from mcomix import tools
from mcomix import webp_books
from mcomix import webp_dialog
from mcomix.dialog import Response
from mcomix.preferences import prefs


class ShrinkPagesTest(_LibraryWindowTest):

    """Three books: two with a page over the limit, one without."""

    def setUp(self):
        super().setUp()
        self.library = self._open_all()
        self.large = self._book('large.cbz', (1000, 1500))
        self.larger = self._book('larger.cbz', (2000, 3000))
        self.small = self._book('small.cbz', (400, 600))
        self.enterContext(unittest.mock.patch.dict(
            prefs, {'shrink page height': 600, 'shrink page quality': 70,
                    'shrink least share': 25, 'smaller without loss': False}))

    def _book(self, name, size):
        path = os.path.join(self.tmp_dir, name)
        with zipfile.ZipFile(path, 'w') as book:
            book.writestr('01.jpg', encoded(drawn_page(len(name), size),
                                            'JPEG', quality=95))
            book.writestr('02.png', encoded(drawn_page(1, (400, 600)), 'PNG'))
        return path

    def _asked(self, *paths, shrink=True):
        """Hold <paths> in the library, select every cover and give the
        command; answer with its window, the shrink ticked where
        <shrink>."""
        self._held(self.library, *paths)
        self.library.book_area._covers.select_all()
        self.library.book_area.make_smaller()
        asked, = [window for window in Gtk.Window.list_toplevels()
                  if isinstance(window, smaller_dialog.SmallerDialog)]
        self.addCleanup(asked.destroy)
        self.assertFalse(asked._shrink.get_active(), 'shrunk unasked')
        asked._shrink.set_active(shrink)
        return asked

    def _found(self, *paths, lossless=False, repack=False):
        """What the reading of <paths> found, with the steps ticked."""
        asked = self._asked(*paths)
        asked._lossless.set_active(lossless)
        asked._repack.set_active(repack)
        asked.response(smaller_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        pump()
        return asked

    def test_the_limit_and_quality_are_those_set_last(self):
        asked = self._asked(self.large)
        self.assertEqual((600, 70),
                         (asked.shrink.limit, asked.shrink.quality))
        asked._limit.set_value(800)
        asked.response(smaller_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        self.assertEqual(800, prefs['shrink page height'])

    def test_a_number_typed_and_not_yet_taken_is_the_one_used(self):
        """Typed text is taken in on leaving the field or on Enter;
        Find Books reached by its access key, Alt+F, does neither."""
        asked = self._asked(self.large)
        asked._limit.set_text('800')
        asked._quality.set_text('55')
        asked._least.set_text('7')
        asked.response(smaller_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        self.assertEqual((800, 55, 7), (prefs['shrink page height'],
                                        prefs['shrink page quality'],
                                        prefs['shrink least share']))

    def test_the_books_over_the_limit_are_listed_ticked(self):
        asked = self._found(self.large, self.larger, self.small)
        self.assertEqual(sorted([self.large, self.larger]),
                         sorted(asked.ticked()))
        self.assertEqual(sorted([self.large, self.larger]),
                         sorted(path for path, _found in asked.found))
        status = asked._status.get_text()
        self.assertIn('2 books have pages over the limit', status)
        self.assertIn('1 book left as it was: no page over the limit',
                      status)
        shrink = asked.get_widget_for_response(Response.OK)
        self.assertTrue(shrink.get_sensitive())
        for tick in asked.ticks.values():
            tick.set_active(False)
        self.assertFalse(shrink.get_sensitive())

    def test_only_the_books_left_ticked_are_shrunk_and_trashed(self):
        asked = self._found(self.large, self.larger, self.small)
        asked.ticks[self.larger].set_active(False)
        before = {path: os.path.getsize(path)
                  for path in (self.large, self.larger, self.small)}
        progress = self._written(asked)
        with zipfile.ZipFile(self.large) as book:
            self.assertEqual(['01.webp', '02.png'], sorted(book.namelist()))
            with book.open('01.webp') as member, Image.open(member) as page:
                self.assertEqual((400, 600), page.size)
        for path in (self.larger, self.small):
            self.assertEqual(before[path], os.path.getsize(path))
        self.assertEqual(1, len(os.listdir(self.trash_dir)))
        self.assertTrue(progress._status.get_text().startswith(
            '1 book written again, '))

    def test_the_ticks_are_those_of_the_last_time_but_for_the_shrink(self):
        """A shrink loses detail, so it is asked for each time; what was
        ticked and cancelled is not kept."""
        def ticks(asked):
            return [tick.get_active() for tick in
                    (asked._lossless, asked._repack, asked._without_damaged,
                     asked._shrink)]
        self.enterContext(unittest.mock.patch.object(webp_dialog, 'write'))
        asked = self._asked(self.large, shrink=False)
        self.assertEqual([False] * 4, ticks(asked))
        for response, kept in ((Response.CANCEL, False), (Response.OK, True)):
            with self.subTest(response=response):
                asked._repack.set_active(True)
                asked._without_damaged.set_active(True)
                asked.response(response)
                pump()
                asked = self._asked(shrink=False)
                self.assertEqual([False, kept, kept, False], ticks(asked))

    def test_lossless_is_ticked_the_first_time(self):
        self.assertTrue(preferences._DEFAULTS['smaller without loss'])

    def test_what_a_shrink_asks_shows_only_while_it_is_ticked(self):
        asked = self._asked(self.large, shrink=False)
        find, write = (asked.get_widget_for_response(response) for response
                       in (smaller_dialog._FIND, Response.OK))
        for ticked in (False, True, False):
            with self.subTest(ticked=ticked):
                asked._shrink.set_active(ticked)
                self.assertEqual(
                    (ticked, ticked, not ticked),
                    (asked._shrinking.get_visible(), find.get_visible(),
                     write.get_visible()))
                # Enter may read the books, not write over them.
                self.assertIs(find if ticked else
                              asked.get_widget_for_response(Response.CANCEL),
                              asked.get_default_widget())

    def test_nothing_ticked_offers_nothing_to_do(self):
        asked = self._asked(self.large, shrink=False)
        write = asked.get_widget_for_response(Response.OK)
        self.assertFalse(write.get_sensitive())
        self.assertFalse(asked._stay.get_visible())
        asked._repack.set_active(True)
        self.assertTrue(write.get_sensitive())

    def test_books_no_step_can_write_are_counted(self):
        """A RAR without rar takes only the repack, and a PDF nothing."""
        with unittest.mock.patch.object(archive_packer, 'rar_executable',
                                        return_value=None):
            asked = smaller_dialog.SmallerDialog(
                self.window, ['a.cbr', 'b.pdf', self.large],
                [constants.RAR, constants.PDF, constants.ZIP],
                lambda path, converted: None)
            self.addCleanup(asked.destroy)
            write = asked.get_widget_for_response(Response.OK)
            asked._lossless.set_active(True)
            self.assertTrue(asked._stay.get_text().startswith('2 books '))
            asked._repack.set_active(True)
            self.assertTrue(asked._stay.get_text().startswith('1 book '))
            self.assertTrue(write.get_sensitive())
            only = smaller_dialog.SmallerDialog(
                self.window, ['b.pdf'], [constants.PDF],
                lambda path, converted: None)
            self.addCleanup(only.destroy)
            only._repack.set_active(True)
            self.assertFalse(
                only.get_widget_for_response(Response.OK).get_sensitive())

    def test_the_other_books_get_the_other_steps(self):
        """Those not ticked and those under the limit: made smaller
        without loss, every page of them as large as it was."""
        asked = self._found(self.large, self.larger, self.small,
                            lossless=True)
        asked.ticks[self.larger].set_active(False)
        self.assertIn('2 other books are written without shrinking',
                      asked._status.get_text())
        self._written(asked)
        for path, size in ((self.large, (400, 600)),
                           (self.larger, (2000, 3000)),
                           (self.small, (400, 600))):
            with self.subTest(path=path), zipfile.ZipFile(path) as book:
                self.assertIn('02.webp', book.namelist())
                page, = [name for name in book.namelist()
                         if name.startswith('01.')]
                with book.open(page) as member, Image.open(member) as image:
                    self.assertEqual(size, image.size)
        self.assertEqual(1, len(os.listdir(self.trash_dir)))

    def test_with_no_book_ticked_the_other_steps_are_still_offered(self):
        asked = self._found(self.small, repack=True)
        self.assertEqual([], asked.ticked())
        write = asked.get_widget_for_response(Response.OK)
        self.assertTrue(write.get_visible() and write.get_sensitive())

    def test_the_reading_knows_whether_the_books_become_zips(self):
        """A RAR is read without the rar program only then."""
        for repack in (False, True):
            with self.subTest(repack=repack), \
                    unittest.mock.patch.object(
                        smaller_dialog.webp_books, 'survey',
                        return_value=webp_books.Surveyed(1, 10, 5)) as survey:
                self._found(self.large, repack=repack).destroy()
                self.assertEqual(repack, survey.call_args.args[3])

    def test_the_steps_ticked_are_done_in_the_same_pass(self):
        """The page under the limit made smaller without loss, and the
        book repacked as a ZIP: still a ZIP here, of the same name."""
        asked = self._found(self.large, lossless=True, repack=True)
        progress = self._written(asked)
        with zipfile.ZipFile(self.large) as book:
            self.assertEqual(['01.webp', '02.webp'], sorted(book.namelist()))
        self.assertEqual(1, len(os.listdir(self.trash_dir)))
        self.assertTrue(progress._status.get_text().startswith(
            '1 book written again, '))

    def test_a_full_disk_stops_the_books_left(self):
        """Every book after the one with no room would be unpacked only
        to fail; the summary says why, and where the room went."""
        third = self._book('largest.cbz', (1500, 2200))
        asked = self._found(self.large, self.larger, third)
        real = webp_dialog.webp_books.convert
        calls = []

        def convert(path, *args, **kwargs):
            calls.append(path)
            if len(calls) == 1:
                return real(path, *args, **kwargs)
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)

        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert), \
                self.assertLogs('mcomix', level='WARNING'):
            progress = self._written(asked)
        self.assertEqual(2, len(calls), 'the third book was still tried')
        text = progress._status.get_text()
        self.assertIn('not yet looked at', text)
        self.assertIn('in the trash', text)
        self.assertIn('The disk is full', progress.log_text())

    def _refused_asked(self, *paths, made='/mnt/.Trash-1'):
        """The command given where the trash takes nothing from the
        folder of <paths>, and <made> is the one MComix could make."""
        self.enterContext(unittest.mock.patch.object(
            tools, 'trash_refuses', return_value=True))
        self.enterContext(unittest.mock.patch.object(
            tools, 'made_trash', return_value=made))
        return self._asked(*paths)

    def _find(self, asked):
        asked.response(smaller_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        pump()

    def test_nothing_is_asked_where_the_trash_takes_every_book(self):
        asked = self._asked(self.large)
        self.assertEqual({}, asked.choices)
        self.assertEqual('', asked._originals.get_text())

    def test_no_trash_is_said_before_any_book_is_read(self):
        """It was found only once a book had been unpacked and shrunk."""
        asked = self._refused_asked(self.large, self.small)
        self.assertIn('There is no trash for 2 of these books.',
                      asked._originals.get_text())
        self.assertIs(webp_books.Refused.KEEP, asked.choice)
        keep = asked.choices[webp_books.Refused.KEEP]
        self.assertEqual('/mnt/.Trash-1', keep.get_tooltip_text())

    def test_books_without_a_trash_can_be_left_out_unread(self):
        asked = self._refused_asked(self.large)
        asked.choices[webp_books.Refused.LEAVE].set_active(True)
        with unittest.mock.patch.object(smaller_dialog.webp_books,
                                        'survey') as survey:
            self._find(asked)
        survey.assert_not_called()
        self.assertIn('there is no trash for it',
                      asked._status.get_text())

    def test_originals_without_a_trash_can_be_deleted(self):
        asked = self._refused_asked(self.large)
        asked.choices[webp_books.Refused.DELETE].set_active(True)
        self._find(asked)
        self.assertIn('1 original will be deleted permanently',
                      asked._status.get_text())
        # They take no room beside the book shrunk.
        full = types.SimpleNamespace(
            disk_usage=lambda folder: types.SimpleNamespace(free=1))
        with unittest.mock.patch.object(smaller_dialog, 'shutil', full):
            progress = self._written(asked)
        self.assertTrue(progress._status.get_text().startswith(
            '1 book written again, '))
        self.assertFalse(os.path.exists(self.trash_dir), 'trashed')

    def test_originals_can_go_to_a_trash_mcomix_makes(self):
        asked = self._refused_asked(self.large)
        self._find(asked)
        with unittest.mock.patch.object(
                tools, 'move_to_made_trash',
                side_effect=lambda path: os.remove(path) or '/mnt/.Trash-1'):
            progress = self._written(asked)
        line = '1 original moved to /mnt/.Trash-1'
        self.assertIn(line, progress._status.get_text())
        self.assertIn(line + '\n  ' + self.large, progress.log_text())

    def test_no_trash_to_make_is_not_offered(self):
        asked = self._refused_asked(self.large, made=None)
        self.assertNotIn(webp_books.Refused.KEEP, asked.choices)
        self.assertIs(webp_books.Refused.LEAVE, asked.choice)

    def _short_of_room(self):
        """Found and asked to shrink with no room on the disk; answer
        with the window that found them and the question."""
        asked = self._found(self.large, self.larger)
        room = types.SimpleNamespace(free=1)
        with unittest.mock.patch.object(smaller_dialog.shutil, 'disk_usage',
                                        return_value=room):
            asked.response(Response.OK)
        pump()
        prompt, = visible_prompts()
        self.addCleanup(prompt.destroy)
        self.assertIs(prompt.get_default_widget(),
                      prompt.get_widget_for_response(Response.CANCEL))
        return asked, prompt

    def test_short_of_room_asks_before_writing_and_cancel_writes_nothing(
            self):
        before = {path: os.path.getsize(path)
                  for path in (self.large, self.larger)}
        _asked, prompt = self._short_of_room()
        prompt.response(Response.CANCEL)
        pump()
        self.assertEqual([], [window for window in Gtk.Window.list_toplevels()
                              if isinstance(window,
                                            webp_dialog._ProgressDialog)])
        self.assertEqual(before, {path: os.path.getsize(path)
                                  for path in before})

    def test_short_of_room_the_originals_can_be_deleted_instead(self):
        asked, prompt = self._short_of_room()
        progress = self._written(prompt)
        self.assertTrue(progress._status.get_text().startswith(
            '2 books written again, '))
        self.assertFalse(os.path.exists(self.trash_dir), 'trashed')
        with zipfile.ZipFile(self.larger) as book:
            self.assertIn('01.webp', book.namelist())

    def test_a_fault_in_one_book_does_not_stop_the_window(self):
        """An exception that is no OSError ended the thread, and the
        window never showed its summary."""
        asked = self._found(self.large, self.larger)
        real = webp_dialog.webp_books.convert

        def convert(path, *args, **kwargs):
            if path == self.large:
                raise TypeError('a fault')
            return real(path, *args, **kwargs)

        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert), \
                self.assertLogs('mcomix', level='ERROR'):
            progress = self._written(asked)
        self.assertEqual([(self.large, 'a fault')], progress._failed)
        self.assertTrue(progress._status.get_text().startswith(
            '1 book written again, '))

    def test_nothing_over_the_limit_offers_only_to_close(self):
        asked = self._found(self.small)
        self.assertEqual([], asked.ticked())
        self.assertFalse(
            asked.get_widget_for_response(Response.OK).get_visible())
        asked.response(Response.CANCEL)
        pump()
        self.assertFalse(asked.get_visible())

    def test_books_read_at_once_are_listed_in_the_order_given(self):
        """The books are read several at once, and listed in the order
        they were given, whichever is read first."""
        second_read = threading.Event()
        waited = []

        def survey(path, *args):
            if path == self.large:
                # Read one after another, the second book would never
                # be begun while the first waits.
                waited.append(second_read.wait(5))
            else:
                second_read.set()
            return webp_books.Surveyed(1, 10, 5)
        with unittest.mock.patch.object(
                smaller_dialog.webp_books, 'survey', survey), \
                unittest.mock.patch.object(
                    smaller_dialog.webp_books, 'survey_threads',
                    lambda count: 2):
            asked = self._found(self.large, self.larger)
        self.assertEqual([True], waited)
        self.assertEqual([self.large, self.larger],
                         [path for path, _surveyed in asked.found])

    def test_the_books_saving_the_largest_share_are_listed_first(self):
        """Ticked books came mixed among the rest, in the order given."""
        saved = {self.large: 1, self.larger: 6}

        def survey(path, *args):
            return webp_books.Surveyed(1, 10, saved[path])
        with unittest.mock.patch.object(
                smaller_dialog.webp_books, 'survey', survey):
            asked = self._found(self.large, self.larger)
        listed = [row.get_child() for row in children(asked._list)]
        self.assertEqual([asked.ticks[self.larger], asked.ticks[self.large]],
                         listed)
        # What is written keeps the order the books were given.
        asked.ticks[self.large].set_active(True)
        self.assertEqual([self.large, self.larger], asked.ticked())

    def _reading_held(self, repack=False):
        """The window reading the large and the larger book, one at a
        time, with the first held until the event answered is set."""
        started = threading.Event()
        go = threading.Event()

        def survey(path, *args):
            started.set()
            go.wait(10)
            return webp_books.Surveyed(1, 10, 5)
        self.enterContext(unittest.mock.patch.object(
            smaller_dialog.webp_books, 'survey', survey))
        self.enterContext(unittest.mock.patch.object(
            smaller_dialog.webp_books, 'survey_threads', lambda count: 1))
        asked = self._asked(self.large, self.larger)
        asked._repack.set_active(repack)
        asked.response(smaller_dialog._FIND)
        self.assertTrue(started.wait(10))
        return asked, go

    def test_stop_ends_the_reading(self):
        asked, go = self._reading_held()
        asked.response(Response.CANCEL)
        self.assertTrue(asked._stop.is_set())
        self.assertTrue(asked.get_visible(), 'Stop closed the window')
        self.assertFalse(asked.get_widget_for_response(
            Response.CANCEL).get_sensitive(), 'Stop can be pressed again')
        go.set()
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        self.assertIsNone(GLib.MainContext.default().find_source_by_id(
            asked._tick), 'the progress is still kept up')

    def test_what_a_stop_left_unread_gets_no_step(self):
        asked, go = self._reading_held(repack=True)
        asked.response(Response.CANCEL)
        go.set()
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        pump()
        self.assertEqual([self.large], asked.ticked())
        self.assertEqual([], asked._others())
        self.assertIn('Stopped with 1 book not yet looked at',
                      asked._status.get_text())

    def test_the_window_destroyed_stops_the_reading(self):
        """As it is with the library, which takes it along as it goes."""
        asked, go = self._reading_held()
        asked.destroy()
        self.assertTrue(asked._stop.is_set())
        go.set()
        asked._thread.join(10)
        self.assertFalse(asked._thread.is_alive())

    def test_a_book_that_would_save_little_is_listed_unticked(self):
        """Every book with a page over the limit was ticked, one that
        would save 5 MiB of 40 as well: an eighth is not worth pages
        that lose detail for good."""
        mib = 1024 * 1024
        saving = {self.large: webp_books.Surveyed(3, 40 * mib, 5 * mib),
                  self.larger: webp_books.Surveyed(9, 40 * mib, 30 * mib)}
        with unittest.mock.patch.object(
                smaller_dialog.webp_books, 'survey',
                lambda path, *args: saving[path]):
            asked = self._found(self.large, self.larger)
        self.assertEqual([self.larger], asked.ticked())
        little = asked.ticks[self.large]
        self.assertIn('(12%) smaller', little.get_child().get_text())
        self.assertIn('(75%) smaller',
                      asked.ticks[self.larger].get_child().get_text())
        self.assertIn('smaller share', little.get_tooltip_text())
        self.assertIsNone(asked.ticks[self.larger].get_tooltip_text())
        status = asked._status.get_text
        self.assertIn('about %s to save' % GLib.format_size(30 * mib),
                      status(), 'only the books ticked count')
        little.set_active(True)
        self.assertIn('about %s to save' % GLib.format_size(35 * mib),
                      status())
        shrink = asked.get_widget_for_response(Response.OK)
        for tick in asked.ticks.values():
            tick.set_active(False)
        self.assertFalse(shrink.get_sensitive())

    def test_the_least_share_is_the_one_set_last(self):
        """10 MiB of 40 is a quarter: ticked at 25 %, not at 26 %."""
        mib = 1024 * 1024
        for least, ticked in ((25, True), (26, False)):
            with self.subTest(least=least), unittest.mock.patch.object(
                    smaller_dialog.webp_books, 'survey',
                    lambda path, *args: webp_books.Surveyed(
                        1, 40 * mib, 10 * mib)):
                asked = self._asked(self.large)
                asked._least.set_value(least)
                asked.response(smaller_dialog._FIND)
                self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
                pump()
                self.assertEqual(least, prefs['shrink least share'])
                self.assertEqual([self.large] if ticked else [],
                                 asked.ticked())
                asked.destroy()
                pump()

    def test_shrink_is_not_offered_ticked_where_no_book_saves_anything(self):
        with unittest.mock.patch.object(
                smaller_dialog.webp_books, 'survey',
                lambda path, *args: webp_books.Surveyed(1, 40 * 1024, 0)):
            asked = self._found(self.large)
        self.assertEqual([], asked.ticked())
        self.assertFalse(
            asked.get_widget_for_response(Response.OK).get_sensitive())

# vim: expandtab:sw=4:ts=4


class BooksAtOnceTest(MComixTest):

    """How many books the progress window writes at once, the order it
    lists them in whichever is done first, and the time it says is
    left."""

    def setUp(self):
        super().setUp()
        self.books = []
        for number in range(3):
            path = os.path.join(self.tmp_dir, '%d.cbr' % number)
            with open(path, 'wb') as book:
                book.write(b'x' * 100)
            self.books.append(path)
        self.parent = Gtk.Window()
        self.addCleanup(self.parent.destroy)
        self.enterContext(unittest.mock.patch.object(
            webp_dialog.tools, 'thread_count', lambda *args: 4))

    def _waits(self, seconds, **kwargs):
        """Write the books with <kwargs>, the first waiting up to
        <seconds> for the third to be begun; answer whether it was, once
        every book is listed in the order given."""
        third = threading.Event()
        waited = []

        def convert(path, *args):
            if path == self.books[0]:
                waited.append(third.wait(seconds))
            elif path == self.books[2]:
                third.set()
            raise webp_books.Skipped('looked at')
        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert):
            progress = webp_dialog._ProgressDialog(
                self.parent, list(self.books),
                webp_dialog.Steps(**kwargs), lambda path, converted: None)
            self.addCleanup(progress.destroy)
            self.assertTrue(wait_for(lambda: progress.finished, seconds=10))
        self.assertEqual(self.books, progress._left['looked at'])
        return waited == [True]

    def test_the_time_left_is_guessed_once_the_work_has_gone_on_a_while(self):
        """From the share of the work done in the time taken so far: a
        quarter of it in half a minute leaves about two, rounded up.  Not
        in the first ten seconds, when the guess would change at every
        turn."""
        release = threading.Event()

        def convert(path, stop, progress, *args):
            progress(0.25)
            release.wait(10)
            raise webp_books.Skipped('looked at')
        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert):
            progress = webp_dialog._ProgressDialog(
                self.parent, list(self.books),
                webp_dialog.Steps(repack=True),
                lambda path, converted: None)
            self.addCleanup(progress.destroy)
            try:
                self.assertTrue(wait_for(
                    lambda: sum(progress._fractions) == 0.75, seconds=10))
                for elapsed, left in ((30, 'About 2 minutes left'),
                                      (9, None)):
                    with self.subTest(elapsed=elapsed):
                        progress._started = time.monotonic() - elapsed
                        progress._show_progress()
                        last = progress._status.get_text().split('\n')[-1]
                        if left is None:
                            self.assertNotIn('left', last)
                        else:
                            self.assertEqual(left, last)
            finally:
                release.set()
            self.assertTrue(wait_for(lambda: progress.finished, seconds=10))

    def test_a_repack_alone_writes_a_book_for_each_processor(self):
        self.assertTrue(self._waits(5, repack=True))

    def test_a_book_waited_on_does_not_hold_the_next_one_back(self):
        """Two at once, the third is begun when the second is done, not
        once the first is."""
        self.assertTrue(self._waits(5, repack=True, lossless=True))

    def test_a_book_done_is_handed_over_while_one_before_it_goes_on(self):
        """Kept back, a book repacked had its new name on the disk and
        its old one in the library for as long as the one before it took,
        and a scan of its folder took it for deleted."""
        release = threading.Event()
        self.addCleanup(release.set)
        handed = []

        def convert(path, *args):
            if path == self.books[0]:
                release.wait(10)
            return webp_books.Converted({}, 100, 50, path + '.cbz')
        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert):
            progress = webp_dialog._ProgressDialog(
                self.parent, list(self.books),
                webp_dialog.Steps(repack=True),
                lambda path, converted: handed.append(path))
            self.addCleanup(progress.destroy)
            self.assertTrue(wait_for(lambda: len(handed) == 2, seconds=5))
            self.assertEqual(self.books[1:], sorted(handed))
            progress._show_progress()
            self.assertEqual('1 / 3 · 0.cbr', progress._book.get_text())
            self.assertAlmostEqual(2 / 3, progress._bar.get_fraction())
            release.set()
            self.assertTrue(wait_for(lambda: progress.finished, seconds=10))
        self.assertEqual(self.books,
                         [path for path, _converted in progress._stored])

    def test_books_are_begun_only_while_they_fit_in_the_unpack_folder(self):
        with unittest.mock.patch.object(
                webp_dialog._ProgressDialog, '_unpack_room',
                staticmethod(lambda: 150)):
            self.assertFalse(self._waits(0.5, repack=True))
