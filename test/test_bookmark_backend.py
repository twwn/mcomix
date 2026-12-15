"""Tests for the bookmark store, which several MComix instances share.

The store keeps its bookmarks in one pickle under the data directory, so
a second instance can write it between two writes of the first.  Every
write therefore re-reads the file and merges what it finds.
"""

import datetime
import os
import pickle
from unittest import mock

from gi.repository import Gtk

from . import MComixTest, fresh_bookmarks_store

from mcomix import bookmark_backend
from mcomix import bookmark_menu_item
from mcomix import constants
from mcomix import log
from mcomix import message_dialog


class _StoreTest(MComixTest):

    """A test of the bookmarks store, which MComixTest.setUp() has
    already read afresh from a directory of the test's own; that
    directory is made here, for the store to write its file in."""

    def setUp(self):
        super().setUp()
        os.makedirs(constants.DATA_DIR, exist_ok=True)
        self.store = bookmark_backend.BookmarksStore


class MergeTest(_StoreTest):

    def _bookmark(self, page):
        """A bookmark on <page> of a book of its own."""
        return bookmark_menu_item._Bookmark(
            None, None, 'book %d' % page, '/books/%d.cbz' % page, page, 20,
            None, datetime.datetime(2026, 1, 1))

    def _write_pickle(self, bookmarks):
        """Write <bookmarks> to the store's file, as another instance would."""
        with open(constants.BOOKMARK_PICKLE_PATH, 'wb') as fd:
            pickle.dump(constants.VERSION, fd, pickle.HIGHEST_PROTOCOL)
            pickle.dump([bookmark.pack() for bookmark in bookmarks], fd,
                        pickle.HIGHEST_PROTOCOL)

    def _store_six_and_write_four(self):
        """Six bookmarks in the store, pages 1 to 6, and in its file
        what another instance wrote: the first three and page 7."""
        ours = [self._bookmark(page) for page in range(1, 7)]
        self.store._bookmarks = list(ours)
        self._write_pickle(ours[:3] + [self._bookmark(7)])

    def test_a_merge_keeps_the_order_the_reader_sees(self):
        """The bookmarks menu lists the store in its own order, so a
        merge that reshuffles it rearranges the menu behind the reader's
        back - and writes the new arrangement out, so it sticks."""
        self._store_six_and_write_four()

        self.store.write_bookmarks_file()

        self.assertEqual([bookmark._page for bookmark in self.store._bookmarks],
                         [1, 2, 3, 4, 5, 6, 7],
                         'the merge reordered the bookmarks')

    def test_a_merge_takes_the_other_instance_s_bookmarks_once(self):
        """They are identified by the page of the file they mark, so the
        three the two instances have in common are not duplicated."""
        self._store_six_and_write_four()

        self.store.write_bookmarks_file()

        self.assertEqual(len(self.store._bookmarks), 7)

    def test_a_file_that_is_not_there_has_not_been_modified(self):
        """get_bookmarks() re-reads the file whenever it says yes, so a
        yes here emptied the list over bookmarks nothing had written out
        yet - and the next bookmark added wrote that empty list back."""
        self.store._bookmarks = [self._bookmark(1)]
        self.assertFalse(os.path.exists(constants.BOOKMARK_PICKLE_PATH))

        self.assertFalse(self.store.file_was_modified())
        self.assertEqual([bookmark._page
                          for bookmark in self.store.get_bookmarks()], [1])

    def test_the_bookmarks_another_instance_wrote_are_the_ones_listed(self):
        """The menu and the dialog ask get_bookmarks() for what to list,
        and a file written since this instance read it is read again:
        the bookmark another window added is listed here too."""
        self.store._bookmarks = [self._bookmark(1)]
        self.store.write_bookmarks_file()
        self._write_pickle([self._bookmark(1), self._bookmark(2)])
        later = self.store._bookmarks_mtime + 10**9
        os.utime(constants.BOOKMARK_PICKLE_PATH, ns=(later, later))

        self.assertEqual([1, 2], [bookmark._page
                                  for bookmark in self.store.get_bookmarks()])
        self.assertFalse(self.store.file_was_modified())

    def test_a_write_by_another_instance_in_the_same_second_is_merged(self):
        """The file's time was compared in whole seconds, and a later
        one wanted: another instance writing within the second of this
        one's own write went unseen, and this one's next write put the
        file back without the other's bookmark."""
        self.store._bookmarks = [self._bookmark(1)]
        self.store.write_bookmarks_file()
        ours = os.stat(constants.BOOKMARK_PICKLE_PATH).st_mtime_ns
        self._write_pickle([self._bookmark(1), self._bookmark(2)])
        # The other write, a moment later within the same second.
        second = ours // 10**9 * 10**9
        theirs = second + (ours - second + 10**9 // 2) % 10**9
        if theirs == ours:
            theirs += 1
        os.utime(constants.BOOKMARK_PICKLE_PATH, ns=(theirs, theirs))

        self.store._bookmarks.append(self._bookmark(3))
        self.store.write_bookmarks_file()

        self.assertEqual([1, 3, 2], [bookmark._page
                                     for bookmark in self.store._bookmarks])

    def test_a_file_that_will_not_unpickle_costs_the_bookmarks_only(self):
        with open(constants.BOOKMARK_PICKLE_PATH, 'wb') as damaged:
            damaged.write(b'not a pickle')
        with mock.patch.object(log, 'error') as error:
            bookmarks, mtime = self.store.load_bookmarks()
        self.assertEqual([], bookmarks)
        error.assert_called()
        self.assertTrue(os.path.isfile(
            constants.BOOKMARK_PICKLE_PATH + '.broken'))

    def test_a_damaged_tail_keeps_the_bookmarks_before_it_and_the_file(self):
        """Garbage after the bookmarks' record cost every bookmark, and
        the next bookmark added wrote the file anew with that one alone:
        the five were gone for good."""
        self._write_pickle([self._bookmark(page) for page in range(1, 6)])
        with open(constants.BOOKMARK_PICKLE_PATH, 'ab') as fd:
            fd.write(b'\x80\x05\x95garbage')
        damaged = open(constants.BOOKMARK_PICKLE_PATH, 'rb').read()
        with mock.patch.object(bookmark_backend.log, 'error'):
            bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual([1, 2, 3, 4, 5],
                         [bookmark._page for bookmark in bookmarks])
        with open(constants.BOOKMARK_PICKLE_PATH + '.broken', 'rb') as fd:
            self.assertEqual(damaged, fd.read())

    def test_a_file_cut_off_inside_the_bookmarks_is_kept(self):
        self._write_pickle([self._bookmark(page) for page in range(1, 6)])
        whole = open(constants.BOOKMARK_PICKLE_PATH, 'rb').read()
        with open(constants.BOOKMARK_PICKLE_PATH, 'wb') as fd:
            fd.write(whole[:-20])
        with mock.patch.object(bookmark_backend.log, 'error'):
            bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual([], bookmarks)
        self.assertTrue(os.path.isfile(
            constants.BOOKMARK_PICKLE_PATH + '.broken'))

    def test_a_file_an_older_mcomix_wrote_is_whole(self):
        """It ends after the bookmarks, with no member or note record."""
        self._write_pickle([self._bookmark(page) for page in range(1, 3)])
        with mock.patch.object(bookmark_backend.log, 'error') as error:
            bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual([1, 2], [bookmark._page for bookmark in bookmarks])
        error.assert_not_called()
        self.assertFalse(os.path.exists(
            constants.BOOKMARK_PICKLE_PATH + '.broken'))

    def _refusing_write(self):
        """atomic_write() as on a full disk."""
        def refused(path, binary=False):
            raise OSError(28, 'No space left on device', path)
        return mock.patch.object(bookmark_backend.tools, 'atomic_write',
                                 refused)

    def test_a_bookmark_the_disk_will_not_take_is_still_announced(self):
        """The write's OSError left add_bookmark() before its listeners,
        the menu and the dialog, were told: the bookmark was in memory
        and nowhere on screen, and nothing said why."""
        heard = []

        def listener(bookmark):
            heard.append(bookmark)

        self.store.add_bookmark += listener
        self.addCleanup(self.store.add_bookmark.__isub__, listener)
        bookmark = self._bookmark(1)
        with self._refusing_write(), \
                self.assertLogs('mcomix', 'ERROR') as logs:
            self.store.add_bookmark(bookmark)
        self.assertEqual([bookmark], heard)
        self.assertEqual([bookmark], self.store._bookmarks)
        self.assertIn('No space left on device', logs.output[0])

    def test_a_write_that_fails_is_said_on_screen(self):
        window = Gtk.Window()
        self.addCleanup(window.destroy)
        self.store._window = window
        self.addCleanup(setattr, self.store, '_window', None)
        with self._refusing_write(), \
                mock.patch.object(message_dialog.MessageDialog,
                                  'run_async') as shown, \
                self.assertLogs('mcomix', 'ERROR'):
            self.store.add_bookmark(self._bookmark(1))
        shown.assert_called_once()
        for toplevel in Gtk.Window.list_toplevels():
            if isinstance(toplevel, message_dialog.MessageDialog):
                toplevel.destroy()

    def test_quitting_still_hears_the_error(self):
        """main.write_config_files() catches it and logs it, with the
        window gone: no dialog there."""
        with self._refusing_write(), self.assertRaises(OSError):
            self.store.write_bookmarks_file()

    def test_clearing_writes_the_store_once(self):
        """Removing them one at a time re-pickled and fsynced the whole
        store for every bookmark."""
        self.store._bookmarks = [self._bookmark(page) for page in range(1, 6)]
        writes = []
        real_write = bookmark_backend.tools.atomic_write

        def counted(path, binary=False):
            writes.append(path)
            return real_write(path, binary=binary)

        bookmark_backend.tools.atomic_write = counted
        try:
            self.store.clear_bookmarks()
        finally:
            bookmark_backend.tools.atomic_write = real_write

        self.assertEqual(len(writes), 1,
                         'the store was written %d times' % len(writes))
        self.assertEqual(self.store._bookmarks, [])

    def test_clearing_removes_the_other_instance_s_bookmarks_too(self):
        """"All stored bookmarks will be removed" is what the reader was
        asked, so this one write does not merge the file back in."""
        ours = [self._bookmark(1)]
        self.store._bookmarks = list(ours)
        self._write_pickle(ours + [self._bookmark(2)])

        self.store.clear_bookmarks()

        self.assertEqual(self.store._bookmarks, [])
        written, _mtime = self.store.load_bookmarks()
        self.assertEqual(written, [], 'the file kept a bookmark')

    def test_the_merged_order_is_what_reaches_the_file(self):
        self._store_six_and_write_four()

        self.store.write_bookmarks_file()
        written, _mtime = self.store.load_bookmarks()

        self.assertEqual([bookmark._page for bookmark in written],
                         [1, 2, 3, 4, 5, 6, 7])


class MemberRecordTest(_StoreTest):

    """The name within its archive of each bookmark's page is stored in
    a record after the bookmarks, which an older MComix reading the file
    stops short of."""

    _bookmark = MergeTest._bookmark
    _write_pickle = MergeTest._write_pickle

    def _with_member(self, page, member):
        return bookmark_menu_item._Bookmark(
            None, None, 'book', '/books/b.cbz', page, 20, 1,
            datetime.datetime(2026, 1, 1), member=member)

    def test_the_names_come_back_with_their_bookmarks(self):
        self.store._bookmarks = [self._with_member(2, 'pages/02.jpg'),
                                 self._with_member(3, None)]
        self.store.write_bookmarks_file(merge=False)
        bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual(['pages/02.jpg', None],
                         [bookmark.get_member() for bookmark in bookmarks])

    def test_a_file_an_older_mcomix_wrote_has_no_names(self):
        self._write_pickle([self._bookmark(2), self._bookmark(3)])
        bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual([None, None],
                         [bookmark.get_member() for bookmark in bookmarks])

    def test_an_older_mcomix_reads_the_file_as_it_always_did(self):
        """What it reads: the version record, then one tuple of six
        fields per bookmark, each of which it builds a bookmark from."""
        self.store._bookmarks = [self._with_member(2, 'pages/02.jpg')]
        self.store.write_bookmarks_file(merge=False)
        with open(constants.BOOKMARK_PICKLE_PATH, 'rb') as fd:
            pickle.load(fd)
            packs = pickle.load(fd)
        self.assertEqual([6], [len(pack) for pack in packs])
        bookmark_menu_item._Bookmark(None, None, *packs[0])


class NoteRecordTest(_StoreTest):

    """The reader's note on each bookmark is stored in a record after
    the names, which an older MComix reading the file stops short of
    (upstream feature request 138)."""

    _bookmark = MergeTest._bookmark
    _write_pickle = MergeTest._write_pickle

    def _noted(self, page, note, path='/books/b.cbz'):
        return bookmark_menu_item._Bookmark(
            None, None, 'book', path, page, 20, 1,
            datetime.datetime(2026, 1, 1), member='p%02d.jpg' % page,
            note=note)

    def test_the_notes_come_back_with_their_bookmarks(self):
        self.store._bookmarks = [self._noted(2, 'the fight starts'),
                                 self._noted(3, '')]
        self.store.write_bookmarks_file(merge=False)
        bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual(['the fight starts', ''],
                         [bookmark.get_note() for bookmark in bookmarks])
        self.assertEqual(['p02.jpg', 'p03.jpg'],
                         [bookmark.get_member() for bookmark in bookmarks])

    def test_a_note_is_written_when_it_is_given(self):
        self.store._bookmarks = [self._noted(2, '')]
        self.store.set_note(self.store._bookmarks[0], '  the fight starts ')
        bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual(['the fight starts'],
                         [bookmark.get_note() for bookmark in bookmarks])

    def test_a_file_without_notes_has_none(self):
        """One an older MComix wrote, with or without the names."""
        self._write_pickle([self._bookmark(2), self._bookmark(3)])
        bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual(['', ''],
                         [bookmark.get_note() for bookmark in bookmarks])
        with open(constants.BOOKMARK_PICKLE_PATH, 'ab') as fd:
            pickle.dump(['a.jpg', 'b.jpg'], fd)
        bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual(['', ''],
                         [bookmark.get_note() for bookmark in bookmarks])
        self.assertEqual(['a.jpg', 'b.jpg'],
                         [bookmark.get_member() for bookmark in bookmarks])

    def test_notes_that_are_not_a_note_each_are_dropped(self):
        self.store._bookmarks = [self._noted(2, 'kept'), self._noted(3, '')]
        self.store.write_bookmarks_file(merge=False)
        with open(constants.BOOKMARK_PICKLE_PATH, 'rb') as fd:
            records = [pickle.load(fd) for _ in range(3)]
        for notes, read in ((['only one'], ['', '']),
                            ([3, 'second'], ['', 'second']),
                            ('ab', ['', ''])):
            with open(constants.BOOKMARK_PICKLE_PATH, 'wb') as fd:
                for record in records + [notes]:
                    pickle.dump(record, fd)
            bookmarks, _mtime = self.store.load_bookmarks()
            self.assertEqual(read,
                             [bookmark.get_note() for bookmark in bookmarks])

    def test_the_note_follows_a_book_that_is_moved(self):
        self.store._bookmarks = [self._noted(2, 'the fight starts')]
        self.store.update_path('/books/b.cbz', '/shelf/b.cbz')
        self.assertEqual(
            [('/shelf/b.cbz', 'the fight starts')],
            [(bookmark._path, bookmark.get_note())
             for bookmark in self.store._bookmarks])

    def test_bookmarks_follow_a_folder_of_books_that_is_moved(self):
        """A bookmark of a book moved from outside could not be put
        right (upstream feature request 102)."""
        old = os.path.abspath(os.path.join(os.sep, 'books'))
        new = os.path.abspath(os.path.join(os.sep, 'shelf'))
        elsewhere = os.path.abspath(os.path.join(os.sep, 'books-old', 'c.cbz'))
        self.store._bookmarks = [
            self._noted(2, 'kept', os.path.join(old, 'a.cbz')),
            self._noted(3, '', os.path.join(old, 'sub', 'b.cbz')),
            self._noted(4, '', elsewhere)]
        with mock.patch.object(
                self.store, 'write_bookmarks_file',
                wraps=self.store.write_bookmarks_file) as written:
            self.assertEqual(2, self.store.relocate(old, new))
        self.assertEqual(1, written.call_count)
        bookmarks, _mtime = self.store.load_bookmarks()
        self.assertEqual(
            [(os.path.join(new, 'a.cbz'), 2, 'kept', 'p02.jpg'),
             (os.path.join(new, 'sub', 'b.cbz'), 3, '', 'p03.jpg'),
             (elsewhere, 4, '', 'p04.jpg')],
            [(bookmark._path, bookmark._page, bookmark.get_note(),
              bookmark.get_member()) for bookmark in bookmarks])
        with mock.patch.object(self.store, 'write_bookmarks_file') as written:
            self.assertEqual(0, self.store.relocate(old, new))
        written.assert_not_called()

    def test_the_menu_shows_the_note_after_the_page(self):
        self.assertEqual('book, (2 / 20): the fight starts',
                         self._noted(2, 'the fight starts').get_label())
        self.assertEqual('shelf/book, (2 / 20): the fight starts',
                         self._noted(2, 'the fight starts').get_label('shelf'))
        self.assertEqual('book, (2 / 20)', self._noted(2, '').get_label())


class MovedBookTest(_StoreTest):

    """A bookmark holds the path of the file it marks, so a book moved
    out from under it was bookmarked where it no longer is."""

    def _bookmark(self, path, page=3):
        return bookmark_menu_item._Bookmark(
            None, None, os.path.basename(path), path, page, 20, None,
            datetime.datetime(2026, 1, 1))

    def test_a_bookmark_of_the_moved_book_holds_its_new_path(self):
        self.store._bookmarks = [self._bookmark('/books/one.cbz'),
                                 self._bookmark('/books/two.cbz')]

        self.store.update_path('/books/one.cbz', '/elsewhere/one.cbz')

        self.assertEqual([bookmark._path
                          for bookmark in self.store._bookmarks],
                         ['/elsewhere/one.cbz', '/books/two.cbz'],
                         'the bookmark did not follow the book, or moved '
                         'out of its place in the list')

    def test_what_the_bookmark_says_about_the_page_is_kept(self):
        self.store._bookmarks = [self._bookmark('/books/one.cbz', page=7)]

        self.store.update_path('/books/one.cbz', '/elsewhere/one.cbz')

        moved = self.store._bookmarks[0]
        self.assertEqual(moved.pack()[2:],
                         (7, 20, None, datetime.datetime(2026, 1, 1)))
        self.assertEqual(moved.pack()[0], 'one.cbz')

    def test_a_renamed_book_gives_its_bookmarks_its_new_name(self):
        """The name is what the menu and Edit Bookmarks show: left as
        it was, it named a file that is not there."""
        self.store._bookmarks = [self._bookmark('/books/one.cbz')]
        self.store.update_path('/books/one.cbz', '/books/One (2009).cbz')
        self.assertEqual(('One (2009).cbz', '/books/One (2009).cbz'),
                         self.store._bookmarks[0].pack()[:2])

    def test_a_renamed_folder_gives_its_name_to_the_picture_named(self):
        folder = self._bookmark('/books/strip')
        folder._name = os.path.join('strip', '01.png')
        other = self._bookmark('/books/strip')
        other._name = 'strip, chapter one'
        self.store._bookmarks = [folder, other]
        self.store.update_path('/books/strip', '/books/the strip')
        self.assertEqual([os.path.join('the strip', '01.png'),
                          'strip, chapter one'],
                         [bookmark.get_name()
                          for bookmark in self.store._bookmarks])

    def test_every_bookmark_of_the_same_book_follows_it(self):
        self.store._bookmarks = [self._bookmark('/books/one.cbz', page=2),
                                 self._bookmark('/books/one.cbz', page=9)]

        self.store.update_path('/books/one.cbz', '/elsewhere/one.cbz')

        self.assertEqual([bookmark._path
                          for bookmark in self.store._bookmarks],
                         ['/elsewhere/one.cbz'] * 2)

    def test_a_book_that_is_bookmarked_nowhere_writes_nothing(self):
        self.store._bookmarks = [self._bookmark('/books/two.cbz')]
        written = []
        self.store.write_bookmarks_file = lambda *args: written.append(args)
        try:
            self.store.update_path('/books/one.cbz', '/elsewhere/one.cbz')
        finally:
            del self.store.write_bookmarks_file
        self.assertEqual(written, [])


class OpenBookTest(_StoreTest):

    """The store's bookmarks of the archive open in its window: found
    there by their page's name within it, followed when the archive is
    written again, moved or its pages removed."""

    BOOK = os.path.abspath('/books/a.cbz')

    def setUp(self):
        super().setUp()
        self.window = mock.Mock()
        handler = self.window.filehandler
        handler.archive_type = constants.ZIP
        self.base = self.BOOK
        handler.get_path_to_base.side_effect = lambda: self.base
        self.members = {'01.png': 1, '02.png': 2, '05.png': 5}
        handler.page_of_member.side_effect = self.members.get
        self.store.initialize(self.window)
        self.addCleanup(self.store.forget, self.window)
        self.written = 0
        save = self.store._save

        def counted():
            self.written += 1
            save()
        self.enterContext(mock.patch.object(self.store, '_save', counted))

    def _add(self, page, member=None, path=BOOK, note=''):
        self.store.add_bookmark_by_values(
            os.path.basename(path), path, page, 20, constants.ZIP,
            datetime.datetime(2026, 1, 1), member=member, note=note)
        return self.store._bookmarks[-1]

    def test_a_bookmark_added_by_its_values_keeps_every_one(self):
        bookmark = self._add(3, member='05.png', note='a note')
        self.assertEqual(('a.cbz', self.BOOK, 3, 20, constants.ZIP,
                          datetime.datetime(2026, 1, 1)), bookmark.pack())
        self.assertEqual('05.png', bookmark.get_member())
        self.assertEqual('a note', bookmark.get_note())
        # Found in the book open in the store's window, by its name.
        self.assertEqual(5, bookmark.page_in_open_book())
        self.assertEqual('', self._add(4).get_note())

    def test_a_moved_book_s_bookmarks_keep_their_page_s_name(self):
        self._add(3, member='05.png', note='a note')
        moved = os.path.abspath('/elsewhere/a.cbz')
        self.store.update_path(self.BOOK, moved)
        bookmark, = self.store._bookmarks
        self.assertEqual((moved, constants.ZIP),
                         (bookmark.pack()[1], bookmark.pack()[4]))
        self.assertEqual('05.png', bookmark.get_member())
        self.base = moved
        self.assertEqual(5, bookmark.page_in_open_book())

    def test_a_book_written_again_takes_its_pages_new_names(self):
        renamed = self._add(1, member='01.png', note='kept')
        same = self._add(2, member='02.png')
        gone = self._add(4, member='04.png')
        numbered = self._add(6)
        other = self._add(1, member='01.png',
                          path=os.path.abspath('/books/b.cbz'))
        self.written = 0
        self.store.rename_members(self.BOOK, {
            '01.png': '05.png', '02.png': '02.png'})
        self.assertEqual(1, self.written)
        follows, kept, lost, by_number, untouched = self.store._bookmarks
        self.assertEqual(('05.png', 'kept'),
                         (follows.get_member(), follows.get_note()))
        self.assertEqual(renamed.pack(), follows.pack())
        self.assertEqual(5, follows.page_in_open_book())
        self.assertIs(same, kept)
        # Its page is not in the archive any more: it goes by its number.
        self.assertIsNone(lost.get_member())
        self.assertEqual(gone.pack(), lost.pack())
        self.assertEqual(4, lost.page_in_open_book())
        self.assertIs(numbered, by_number)
        self.assertIs(other, untouched)

    def test_a_book_written_again_with_no_page_renamed_writes_nothing(self):
        self._add(2, member='02.png')
        self._add(3)
        self.written = 0
        self.store.rename_members(self.BOOK, {'02.png': '02.png'})
        self.assertEqual(0, self.written)

    def test_the_pages_marked_are_those_of_the_book_open(self):
        self._add(1, member='05.png')
        self._add(2)
        self._add(2, member='02.png')
        other = self._add(3, path=os.path.abspath('/books/b.cbz'))
        self.assertEqual({2, 5}, self.store.pages_marked())
        self.store.remove_for_page(2)
        self.assertEqual({5}, self.store.pages_marked())
        self.assertEqual(2, len(self.store._bookmarks))
        self.store.remove_for_path(self.BOOK)
        self.assertEqual([other], self.store._bookmarks)
        self.assertFalse(self.store.is_empty())
        self.store.remove_for_path(other.pack()[1])
        self.assertTrue(self.store.is_empty())

    def test_the_store_stays_with_the_window_that_took_it(self):
        self.store.initialize(mock.Mock())
        self.assertIs(self.window, self.store._window)
        self.assertIs(self.window.filehandler, self.store._file_handler)
        self.assertIs(self.window.imagehandler, self.store._image_handler)

    def test_a_bookmark_added_with_no_window_is_in_no_open_book(self):
        self.store.forget(self.window)
        self.assertIsNone(self._add(1, member='01.png').page_in_open_book())


class WindowAfterWindowTest(_StoreTest):

    """The store is one for the process, and outlives the window that
    closes: its bookmarks open in the window opened next."""

    def test_a_bookmark_opens_in_the_next_window(self):
        first, second = mock.Mock(), mock.Mock()
        self.store.initialize(first)
        self.store.add_bookmark_by_values(
            'a.cbz', os.path.abspath('/books/a.cbz'), 2, 4, None,
            datetime.datetime(2026, 1, 1))
        self.store.forget(first)
        self.store.initialize(second)
        bookmark, = self.store.get_bookmarks()
        with mock.patch.object(bookmark, 'page_in_open_book',
                               return_value=None):
            bookmark.load()
        first.filehandler.open_file.assert_not_called()
        second.filehandler.open_file.assert_called_once_with(
            os.path.abspath('/books/a.cbz'), 2, start_member=None)


class StoreBetweenTestsTest(MComixTest):

    """The store is one for the process: what a test left in it, and
    the window it left it on, were there for every later test on the
    worker.  With the suite on eight workers 301 of 4015 tests ended
    with bookmarks in it, most of them another test's."""

    def test_a_test_starts_with_no_bookmarks_and_no_window(self):
        os.makedirs(constants.DATA_DIR, exist_ok=True)
        store = bookmark_backend.BookmarksStore
        window = mock.Mock()
        store.initialize(window)
        store.add_bookmark(bookmark_menu_item._Bookmark(
            window, window.filehandler, 'a.cbz',
            os.path.abspath('/books/a.cbz'), 2, 4, None,
            datetime.datetime(2026, 1, 1)))
        # The next test has a directory of its own, with no file in it.
        os.remove(constants.BOOKMARK_PICKLE_PATH)

        fresh_bookmarks_store()

        self.assertEqual([], store.get_bookmarks())
        self.assertIsNone(store._window)
        self.assertFalse(store._initialized)
