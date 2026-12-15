"""The extractor that gets an archive's pages onto disk.

Nothing covered this module directly, although it is where a page turn
meets three threads and a condition variable: the tests it had were the
ones that opened a whole window and read a page out of the other end.
These drive the Extractor on its own, which is what makes the states
that only a page turn arriving at the wrong moment would otherwise
reach - a file landing after the list it was on had been narrowed -
something a test can set up.
"""

import errno
import os
import threading
import unittest.mock

from . import MComixTest, NORMAL_ZIP, get_testfile_path, pump, wait_for

from mcomix import archive_extractor
from mcomix import archive_tools
from mcomix import log
from mcomix import tools
from mcomix.preferences import prefs


class _ExtractorTest(MComixTest):

    """One extractor over the ZIP fixture, set up and listed."""

    #: What 01-ZIP-Normal.zip holds, less the directory entry.
    #: As MComix lists them: with the system's separator.
    MEMBERS = tuple(os.path.join('images', name) for name in (
        '01-JPG-Indexed.jpg', '02-JPG-RGB.jpg', '03-PNG-RGB.png',
        '04-PNG-Indexed.png', 'Comment.txt'))

    def setUp(self):
        super().setUp()
        self.destination = os.path.join(self.tmp_dir, 'extracted')
        os.makedirs(self.destination)
        self.extractor = archive_extractor.Extractor()
        self.condition = self.extractor.setup(NORMAL_ZIP, self.destination)
        self.assertTrue(wait_for(lambda: self.extractor.get_files() is not None,
                                 seconds=20),
                        'the archive was never listed')

    def tearDown(self):
        self.extractor.close()
        super().tearDown()

    def _extract(self, names):
        """Extract <names> and wait until each is marked ready."""
        self.extractor.set_files(names)
        self.extractor.extract()
        self.assertTrue(
            wait_for(lambda: all(self.extractor.is_ready(name)
                                 for name in names), seconds=20),
            'never marked: %s' % [name for name in names
                                  if not self.extractor.is_ready(name)])


class ExtractorSetupTest(_ExtractorTest):

    def test_the_listing_holds_every_member_of_the_archive(self):
        self.assertEqual(sorted(self.MEMBERS),
                         sorted(name for name in self.extractor.get_files()
                                if not name.endswith('/')))

    def test_the_directory_is_the_one_it_was_set_up_with(self):
        self.assertEqual(self.destination, self.extractor.get_directory())

    def test_an_unsupported_format_raises_rather_than_answering(self):
        """setup() promised a None it has never returned."""
        not_an_archive = os.path.join(self.tmp_dir, 'not-an-archive.txt')
        with open(not_an_archive, 'w') as fp:
            fp.write('nothing an archive handler reads')
        with self.assertRaises(archive_extractor.ArchiveException):
            archive_extractor.Extractor().setup(not_an_archive,
                                                self.destination)

    def test_an_archive_with_no_handler_names_what_it_needs(self):
        """The reader is told what to install, not only that the format
        is not supported."""
        with unittest.mock.patch.object(archive_tools, '_get_handler',
                                        return_value=None):
            with self.assertRaises(archive_extractor.ArchiveException) \
                    as raised:
                archive_extractor.Extractor().setup(
                    get_testfile_path('archives', '04-7Z-Normal.7z'),
                    self.destination)
        self.assertEqual('Could not open 04-7Z-Normal.7z: it needs 7z.',
                         str(raised.exception))

    def test_a_listing_that_fails_names_the_archive(self):
        """The worker thread's message named the method and the error,
        and a reader had no way to tell which file would not open."""
        path = NORMAL_ZIP
        extractor = archive_extractor.Extractor()
        errors = []
        with unittest.mock.patch(
                'mcomix.archive.zip.ZipArchive.iter_contents',
                side_effect=UnicodeEncodeError('charmap', 'x', 0, 1, 'test')), \
                unittest.mock.patch.object(
                    log, 'error',
                    side_effect=lambda message, *args: errors.append(
                        message % (args[0] if len(args) == 1 else args))):
            extractor.setup(path, self.destination)
            try:
                self.assertTrue(wait_for(lambda: errors, seconds=20))
            finally:
                extractor.close()
        self.assertIn(path, errors[0])

    def test_nothing_is_ready_before_anything_is_extracted(self):
        for name in self.MEMBERS:
            with self.subTest(name=name):
                self.assertFalse(self.extractor.is_ready(name))


class ExtractionTest(_ExtractorTest):

    def test_every_file_asked_for_lands_on_disk(self):
        self._extract(list(self.MEMBERS))
        for name in self.MEMBERS:
            with self.subTest(name=name):
                self.assertTrue(
                    os.path.isfile(os.path.join(self.destination, name)))

    def test_a_narrowed_list_leaves_the_rest_alone(self):
        wanted = self.MEMBERS[:2]
        self._extract(list(wanted))
        for name in self.MEMBERS[2:]:
            with self.subTest(name=name):
                self.assertFalse(self.extractor.is_ready(name))

    def test_setting_the_files_again_drops_what_already_landed(self):
        self._extract([self.MEMBERS[0]])
        self.extractor.set_files(self.MEMBERS)
        self.assertNotIn(self.MEMBERS[0], self.extractor.get_files())

    def test_a_file_that_could_not_be_unpacked_is_not_among_the_unpacked(
            self):
        """It is done with, so that nobody waits for it, and a book
        gone back to unpacks it again."""
        archive = self.extractor._opened_archive
        real = archive.extract

        def extract(name, destination):
            if name == self.MEMBERS[1]:
                # As a full disk leaves it: created, and empty.
                os.makedirs(os.path.dirname(
                    os.path.join(destination, name)), exist_ok=True)
                open(os.path.join(destination, name), 'wb').close()
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            real(name, destination)

        with unittest.mock.patch.object(archive, 'extract', extract), \
                unittest.mock.patch.object(
                    self.extractor, 'unpacking_failed'):
            self._extract(list(self.MEMBERS))
        self.assertEqual(frozenset(self.MEMBERS) - {self.MEMBERS[1]},
                         self.extractor.unpacked())


class AlreadyUnpackedTest(_ExtractorTest):

    """An extractor set up over a directory that holds some of the
    archive's files from the last time it was open."""

    def setUp(self):
        super().setUp()
        self.extractor.close()
        self.extractor = archive_extractor.Extractor()
        self.condition = self.extractor.setup(
            NORMAL_ZIP,
            self.destination,
            unpacked=list(self.MEMBERS[:2]) + ['images/gone.jpg'])
        self.assertTrue(wait_for(lambda: self.extractor.get_files() is not None,
                                 seconds=20))

    def test_what_was_unpacked_is_ready_and_the_rest_is_not(self):
        for name in self.MEMBERS:
            with self.subTest(name=name):
                self.assertEqual(name in self.MEMBERS[:2],
                                 self.extractor.is_ready(name))

    def test_a_file_the_archive_no_longer_lists_is_not_ready(self):
        self.assertFalse(self.extractor.is_ready('images/gone.jpg'))
        self.assertEqual(frozenset(self.MEMBERS[:2]),
                         self.extractor.unpacked())

    def test_only_the_rest_is_unpacked(self):
        self.extractor.set_files(self.MEMBERS)
        self.assertEqual(list(self.MEMBERS[2:]), self.extractor.get_files())
        self.extractor.extract()
        self.assertTrue(wait_for(
            lambda: self.extractor.unpacked() == frozenset(self.MEMBERS),
            seconds=20))
        # Nothing wrote the two that were said to be there.
        self.assertEqual(sorted(os.path.basename(name)
                                for name in self.MEMBERS[2:]),
                         sorted(os.listdir(
                             os.path.join(self.destination, 'images'))))


class ThreadCountTest(_ExtractorTest):

    """The archive says what each of its extraction threads costs."""

    def _counted(self):
        with unittest.mock.patch.object(
                archive_extractor.tools, 'thread_count',
                wraps=tools.thread_count) as counted:
            self.extractor.set_files([self.MEMBERS[0]])
            self.extractor.extract()
        return counted

    def test_a_thread_of_the_zip_reader_costs_nothing_more(self):
        self._counted().assert_called_once_with(
            prefs['max extract threads'], 0)

    def test_a_thread_with_a_process_of_its_own_is_counted_with_it(self):
        with unittest.mock.patch.object(
                self.extractor._opened_archive, 'extraction_thread_memory',
                130 * 2**20):
            counted = self._counted()
        counted.assert_called_once_with(
            prefs['max extract threads'], 130 * 2**20)


class LateExtractionTest(_ExtractorTest):

    """A file landing after the list it was on has moved on.

    set_files() exists to be handed a filtered list, and the file
    handler narrows one at every page turn. A file being unpacked at
    that moment is not on the new list, and _extraction_finished() used
    to take it out of the pending list with a bare list.remove(): the
    ValueError that raised was caught and logged by the worker thread,
    which meant the notify_all() on the line after it never ran and
    every thread waiting on that page waited for the rest of the
    session.
    """

    def test_a_file_no_longer_on_the_list_still_counts_as_extracted(self):
        landing = self.MEMBERS[0]
        self.extractor.set_files([name for name in self.MEMBERS
                                  if name != landing])
        self.extractor._extraction_finished(landing)
        self.assertTrue(self.extractor.is_ready(landing))

    def test_it_is_announced_like_any_other(self):
        landing = self.MEMBERS[0]
        announced = []
        self.extractor.file_extracted += \
            lambda extractor, name: announced.append(name)
        self.extractor.set_files([name for name in self.MEMBERS
                                  if name != landing])
        self.extractor._extraction_finished(landing)
        self.assertEqual([landing], announced)

    def test_a_thread_waiting_for_it_is_woken(self):
        """The harm the bare remove() did: not the exception, which was
        logged and swallowed, but the wake-up that never came."""
        landing = self.MEMBERS[0]
        self.extractor.set_files([name for name in self.MEMBERS
                                  if name != landing])
        woken = threading.Event()

        def wait_for_the_page():
            with self.condition:
                while not self.extractor.is_ready(landing):
                    self.condition.wait()
            woken.set()

        waiter = threading.Thread(target=wait_for_the_page, daemon=True)
        waiter.start()
        # Parked on the condition, which is where the page turn leaves
        # the caching thread; without that the notify could be missed
        # for a reason this test is not about.
        self.assertTrue(wait_for(lambda: not woken.is_set() and waiter.is_alive(),
                                 seconds=20))
        self.extractor._extraction_finished(landing)
        self.assertTrue(woken.wait(timeout=20),
                        'the thread waiting for the page was never woken')
        waiter.join(timeout=20)


class FailedBatchTest(_ExtractorTest):

    """A solid archive whose one pass stops part way through.

    A solid archive is unpacked in one pass, and a pass that raises - a
    damaged member, a destination that cannot be written - stops there.
    _extract_file() marks a file it could not unpack as done all the
    same, so that the window shows a missing page.  The pass marked
    nothing after the file it stopped at, and a thread waiting for one
    of those waited for the rest of the session: the main thread, when
    it turned to such a page or saved the archive.
    """

    class _StopsAfterOne:

        """The fixture's archive as a solid one, whose pass raises after
        its first file."""

        def __init__(self, archive):
            self._archive = archive

        def __getattr__(self, name):
            return getattr(self._archive, name)

        def is_solid(self):
            return True

        def iter_extract(self, entries, destination_dir):
            first = sorted(entries)[0]
            self._archive.extract(first, destination_dir)
            yield first
            raise OSError('the next member is damaged')

    def setUp(self):
        super().setUp()
        self.extractor._archive = self._StopsAfterOne(self.extractor._archive)

    def test_the_files_after_the_one_it_stopped_at_are_not_waited_for(self):
        names = sorted(self.MEMBERS)
        with unittest.mock.patch.object(log, 'error') as error:
            self._extract(names)
        error.assert_called()
        self.assertTrue(os.path.isfile(os.path.join(self.destination, names[0])))
        self.assertFalse(os.path.exists(os.path.join(self.destination, names[1])))


class NoRoomTest(_ExtractorTest):

    """A folder to unpack into that is full.

    Every page was logged and drawn as missing, and nothing said why:
    unpacking_failed() is there for the window to say it, once."""

    class _Refuses:

        """The fixture's archive, whose writes fail with <code>."""

        def __init__(self, archive, code, solid):
            self._archive = archive
            self._code = code
            self._solid = solid

        def __getattr__(self, name):
            return getattr(self._archive, name)

        def is_solid(self):
            return self._solid

        def extract(self, filename, destination_dir):
            raise OSError(self._code, os.strerror(self._code),
                          os.path.join(destination_dir, filename))

        def iter_extract(self, entries, destination_dir):
            for name in sorted(entries):
                self.extract(name, destination_dir)
                yield name

    def _unpack(self, code, solid):
        told = []

        def heard(extractor, path, folder):
            told.append((path, folder))

        self.extractor.unpacking_failed += heard
        self.extractor._archive = self._Refuses(
            self.extractor._archive, code, solid)
        names = sorted(self.MEMBERS)
        with unittest.mock.patch.object(log, 'error'):
            self._extract(names)
            # The answer comes back through the idle queue, put there
            # before the page it is about was marked done.
            pump()
        return told

    def _assert_said_once(self, told):
        self.assertEqual([(NORMAL_ZIP, self.destination)], told)

    def test_a_full_folder_is_said_once(self):
        self._assert_said_once(self._unpack(errno.ENOSPC, False))

    def test_a_full_folder_met_in_one_pass_is_said_once(self):
        self._assert_said_once(self._unpack(errno.ENOSPC, True))

    def test_another_error_is_not_said_to_be_a_full_folder(self):
        self.assertEqual([], self._unpack(errno.EIO, False))

    def test_the_next_book_in_the_full_folder_is_said_too(self):
        """The extractor is the window's, set up again for each book:
        only the first book to meet the full folder was said to."""
        self._unpack(errno.ENOSPC, False)
        self.extractor.close()
        self.extractor.setup(NORMAL_ZIP, self.destination)
        self.assertTrue(wait_for(
            lambda: self.extractor.get_files() is not None, seconds=20))
        self._assert_said_once(self._unpack(errno.ENOSPC, False))


class PageTurnTest(_ExtractorTest):

    """A page asked for while others are being unpacked comes next.

    The reader who jumps to the last page of a big archive would
    otherwise wait for every page queued before it."""

    def _second_out(self, asked):
        """The name unpacked second when <asked> is the list given once
        the first file is being unpacked, one thread at a time."""
        prefs['max extract threads'] = 1
        names = sorted(self.MEMBERS)
        order = []
        holding = threading.Event()
        go_on = threading.Event()
        self.addCleanup(go_on.set)
        extract_file = archive_extractor.Extractor._extract_file

        def held(extractor, name):
            order.append(name)
            if len(order) == 1:
                holding.set()
                go_on.wait(10)
            extract_file(extractor, name)

        with unittest.mock.patch.object(archive_extractor.Extractor,
                                        '_extract_file', held):
            self.extractor.set_files(names)
            self.extractor.extract()
            self.assertTrue(holding.wait(10), 'nothing was unpacked')
            self.extractor.set_files(asked)
            go_on.set()
            self.assertTrue(wait_for(
                lambda: self.extractor.is_ready(asked[0]), seconds=20))
        return order[1]

    def test_the_page_turned_to_is_unpacked_next(self):
        names = sorted(self.MEMBERS)
        last = names[-1]
        self.assertEqual(last, self._second_out([last] + names[:-1]))

    def test_a_page_turned_to_alone_is_unpacked_next(self):
        last = sorted(self.MEMBERS)[-1]
        self.assertEqual(last, self._second_out([last]))


class ShortBatchTest(_ExtractorTest):

    """A solid archive whose one pass ends without handing over every
    file it was asked for, and without raising: what the external
    handlers did with an empty member (b28479f3, f1a9de5d)."""

    class _LeavesOneOut:

        def __init__(self, archive):
            self._archive = archive

        def __getattr__(self, name):
            return getattr(self._archive, name)

        def is_solid(self):
            return True

        def iter_extract(self, entries, destination_dir):
            for name in sorted(entries)[1:]:
                self._archive.extract(name, destination_dir)
                yield name

    def setUp(self):
        super().setUp()
        self.extractor._archive = self._LeavesOneOut(self.extractor._archive)

    def test_a_file_the_pass_left_out_is_not_waited_for(self):
        names = sorted(self.MEMBERS)
        with unittest.mock.patch.object(log, 'warning') as warning:
            self._extract(names)
        warning.assert_called_once()
        self.assertIn(names[0], warning.call_args.args[1])

# vim: expandtab:sw=4:ts=4
