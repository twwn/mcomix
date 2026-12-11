""" Tests for the parts of the image handler that decide how a page is
shown, which every page stepped over is asked about. """

import os
import shutil
import threading
import unittest.mock

from . import MComixTest, get_testfile_path

from mcomix import callback
from mcomix import constants
from mcomix import image_handler
from mcomix import image_tools
from mcomix.preferences import prefs


class _StubFileHandler:

    archive_type = None
    file_loaded = False

    @callback.Callback
    def file_available(self, filepaths):
        pass


class _StubWindow:

    #: A page at a time or two, never a strip.
    is_continuous = False

    def __init__(self):
        self.filehandler = _StubFileHandler()

    def displayed_double(self):
        return False

    @property
    def is_double_page(self):
        return bool(prefs['default double page'])


class _HandlerTest(MComixTest):

    """An ImageHandler of a stand-in window as self.handler, cleaned up
    after the test.  It reads no preference when it is built, so a
    set-up may change them afterwards."""

    def setUp(self):
        super().setUp()
        self.handler = image_handler.ImageHandler(_StubWindow())

    def tearDown(self):
        self.handler.cleanup()
        super().tearDown()


class VirtualDoublePageTest(_HandlerTest):

    def setUp(self):
        super().setUp()
        prefs['max pages to cache'] = 4
        prefs['default double page'] = True
        prefs['virtual double page for fitting images'] = constants.SHOW_DOUBLE_AS_ONE_WIDE

    def _make_book(self, *names):
        """Make a book out of the named test images, with none of them
        extracted yet, and return its list of paths."""
        paths = []
        for number, name in enumerate(names, 1):
            path = os.path.join(self.tmp_dir, '%02d-%s' % (number, name))
            shutil.copyfile(get_testfile_path('images', name), path)
            paths.append(path)
        self.handler.set_image_files(paths)
        return paths

    def _open(self, *names):
        """Make a book out of the named test images, and go to its first page."""
        paths = self._make_book(*names)
        for page in range(1, len(paths) + 1):
            self.handler.page_available(page)
        self.handler.set_page(1)
        return paths

    def _open_a_broken_page(self):
        """Open a book of one page, and make that page's file anything
        but an image."""
        self._open('portrait-no-exif.png')
        with open(self.handler.get_path_to_page(1), 'wb') as damaged:
            damaged.write(b'not an image')

    def test_a_wide_page_is_shown_on_its_own(self):
        self._open('portrait-no-exif.png', 'landscape-no-exif.png',
                   'portrait-no-exif.png')
        self.assertTrue(self.handler.get_virtual_double_page(2))

    def test_a_tall_page_is_shown_beside_its_neighbour(self):
        self._open('portrait-no-exif.png', 'portrait-no-exif.png',
                   'portrait-no-exif.png')
        self.assertFalse(self.handler.get_virtual_double_page(2))

    def test_the_last_page_is_shown_on_its_own(self):
        self._open('portrait-no-exif.png', 'portrait-no-exif.png')
        self.assertFalse(self.handler.get_virtual_double_page(2))

    def test_a_page_that_is_not_extracted_yet_is_not_waited_for(self):
        self._open('portrait-no-exif.png', 'landscape-no-exif.png')
        self.handler._available_images.clear()
        self.assertFalse(self.handler.get_virtual_double_page(1))

    def test_a_wide_page_is_looked_for_in_the_pair_and_not_beyond(self):
        tall, wide = 'portrait-no-exif.png', 'landscape-no-exif.png'
        self._open(tall, wide, tall, tall)
        self.assertTrue(self.handler.get_virtual_double_page(1))
        self.assertFalse(self.handler.get_virtual_double_page(3))

    def test_a_square_page_is_not_wide(self):
        self._open('red.png', 'blue.png', 'red.png')
        self.assertFalse(self.handler.get_virtual_double_page(1))

    def test_a_wide_page_is_paired_where_the_preference_says_so(self):
        self._open('portrait-no-exif.png', 'landscape-no-exif.png',
                   'portrait-no-exif.png')
        prefs['virtual double page for fitting images'] = \
            constants.SHOW_DOUBLE_AS_ONE_TITLE
        self.assertFalse(self.handler.get_virtual_double_page(2))

    def test_the_title_page_is_shown_on_its_own(self):
        self._open('portrait-no-exif.png', 'portrait-no-exif.png',
                   'portrait-no-exif.png')
        prefs['virtual double page for fitting images'] = \
            constants.SHOW_DOUBLE_AS_ONE_TITLE
        self.handler._window.filehandler.archive_type = constants.ZIP
        self.assertTrue(self.handler.get_virtual_double_page(1))
        self.assertFalse(self.handler.get_virtual_double_page(2))
        self.handler.set_page(1)
        self.assertTrue(self.handler.get_virtual_double_page())
        prefs['virtual double page for fitting images'] = \
            constants.SHOW_DOUBLE_AS_ONE_WIDE
        self.assertFalse(self.handler.get_virtual_double_page(1))

    def test_the_title_page_of_a_folder_of_images_is_shown_on_its_own(self):
        self._open('portrait-no-exif.png', 'portrait-no-exif.png',
                   'portrait-no-exif.png')
        self.handler._window.filehandler.archive_type = None
        prefs['virtual double page for fitting images'] = \
            constants.SHOW_DOUBLE_AS_ONE_TITLE
        self.assertTrue(self.handler.get_virtual_double_page(1))
        self.assertFalse(self.handler.get_virtual_double_page(2))

    def _four_tall_pages(self):
        tall = 'portrait-no-exif.png'
        self._open(tall, tall, tall, tall)

    def _with(self, method, page):
        """Have <page>, and only it, answer True to the handler's
        <method>."""
        return unittest.mock.patch.object(
            self.handler, method, side_effect=lambda asked: asked == page)

    def _alone(self):
        return [self.handler.get_virtual_double_page(page)
                for page in (1, 2, 3, 4)]

    def test_a_page_that_would_not_load_is_shown_on_its_own(self):
        self._four_tall_pages()
        self.enterContext(self._with('is_broken', 3))
        prefs['skip broken pages'] = True
        self.assertEqual([False, True, True, False], self._alone())
        prefs['skip broken pages'] = False
        self.assertEqual([False] * 4, self._alone())
        prefs['skip broken pages'] = True
        prefs['default double page'] = False
        self.assertEqual([False] * 4, self._alone())

    def test_the_last_page_has_nothing_beside_it_to_part_from(self):
        self._four_tall_pages()
        prefs['skip broken pages'] = True
        for method in ('is_broken', 'is_skipped'):
            with self.subTest(method=method), self._with(method, 4):
                self.assertEqual([False, False, True, False], self._alone())

    def test_a_page_marked_is_shown_on_its_own(self):
        self._four_tall_pages()
        for method in ('is_skipped', 'stands_alone'):
            with self.subTest(method=method), self._with(method, 3):
                self.assertEqual([False, True, True, False], self._alone())
                prefs['default double page'] = False
                self.assertEqual([False] * 4, self._alone())
                prefs['default double page'] = True

    def test_the_page_beside_has_to_be_extracted_too(self):
        tall, wide = 'portrait-no-exif.png', 'landscape-no-exif.png'
        self._open(tall, tall, wide, tall)
        self.handler._available_images.discard(2)
        self.assertFalse(self.handler.get_virtual_double_page(2))

    def test_a_page_is_measured_once_for_each_way_of_turning_it(self):
        tall, wide = 'portrait-no-exif.png', 'landscape-no-exif.png'
        self._open(tall, wide, tall)
        measure = self.enterContext(unittest.mock.patch.object(
            self.handler, 'get_displayed_size',
            wraps=self.handler.get_displayed_size))
        for _ in range(2):
            self.assertFalse(self.handler._is_wide(1))
            self.assertTrue(self.handler._is_wide(2))
        self.assertEqual([1, 2], [call.args[0]
                                  for call in measure.call_args_list])
        prefs['auto rotate from exif'] = not prefs['auto rotate from exif']
        self.assertTrue(self.handler._is_wide(2))
        self.assertEqual(3, measure.call_count)

    def test_a_page_the_book_does_not_have_is_measured_each_time(self):
        self._open('portrait-no-exif.png')
        measure = self.enterContext(unittest.mock.patch.object(
            self.handler, 'get_displayed_size', return_value=(20, 10)))
        self.assertTrue(self.handler._is_wide(5))
        self.assertTrue(self.handler._is_wide(5))
        self.assertEqual(2, measure.call_count)
        self.assertEqual({}, {key: wide for key, wide
                              in self.handler._wide.items() if not key[0]})

    def test_exif_rotation_decides_which_way_round_a_page_is(self):
        # Stored 210x297, but its Exif data says to turn it a quarter
        # turn, so it is shown 297x210: a page to show on its own.
        self._open('portrait-no-exif.jpg', 'landscape-exif-270-rotation.jpg',
                   'portrait-no-exif.jpg')
        prefs['auto rotate from exif'] = True
        self.assertTrue(self.handler.get_virtual_double_page(2))
        prefs['auto rotate from exif'] = False
        self.assertFalse(self.handler.get_virtual_double_page(2))

    def test_the_pages_it_looks_at_are_not_decoded(self):
        # Deciding this used to load every page it was asked about, which
        # is what made holding a page key down step through a book one
        # slow decode at a time.
        self._open(*(('portrait-no-exif.png',) * 6))
        self.handler._raw_pixbufs.clear()
        for page in range(1, 6):
            self.handler.get_virtual_double_page(page)
        self.assertEqual(self.handler._raw_pixbufs, {})

    def test_a_page_that_will_not_load_answers_with_the_missing_icon(self):
        """A book holds whatever files it was pointed at, and one of them
        may be truncated, or not an image at all.  Nothing above this
        expects an exception, so the page shows the missing-image icon."""
        self._open_a_broken_page()
        self.handler._raw_pixbufs.clear()
        self.assertIs(self.handler._get_pixbuf(0),
                      image_tools.missing_page())

    def test_a_page_is_broken_once_it_has_been_read_and_would_not_load(self):
        self._open('red.png', 'blue.png', 'red.png')
        with open(self.handler.get_path_to_page(2), 'wb') as damaged:
            damaged.write(b'not an image')
        for index in range(3):
            self.handler._get_pixbuf(index)
        self.assertEqual([False, True, False],
                         [self.handler.is_broken(page) for page in (1, 2, 3)])

    def test_a_page_that_would_not_load_is_not_read_again(self):
        """Its answer is cached like any other, so a page turn back and
        forth over a broken page does not retry the decode each time."""
        self._open_a_broken_page()
        self.handler._raw_pixbufs.clear()
        self.handler._get_pixbuf(0)
        self.assertEqual(list(self.handler._raw_pixbufs), [0])

        reads = []
        real_load = image_tools.load_pixbuf
        image_tools.load_pixbuf = lambda path: reads.append(path) or real_load(path)
        try:
            self.handler._get_pixbuf(0)
        finally:
            image_tools.load_pixbuf = real_load
        self.assertEqual(reads, [], 'the broken page was read a second time')

    def test_a_page_read_by_both_threads_is_one_pixbuf(self):
        """The caching thread and the main one may read the same page at
        once; the one that files it second answered with its own copy,
        and replaced the first one's in the cache, so the page was two
        pixbufs, and a continuous strip scaled it a second time."""
        self._open('portrait-no-exif.png')
        self.handler._raw_pixbufs.clear()
        real_load = image_tools.load_pixbuf
        first = []

        def read_by_the_other_thread_meanwhile(path):
            # The other thread files its read while this one decodes.
            first.append(real_load(path))
            self.handler._raw_pixbufs[0] = first[0]
            return real_load(path)

        with unittest.mock.patch.object(image_tools, 'load_pixbuf',
                                        read_by_the_other_thread_meanwhile):
            answered = self.handler._get_pixbuf(0)
        self.assertIs(first[0], answered)
        self.assertIs(first[0], self.handler._raw_pixbufs[0])

    def test_the_thumbnail_of_a_page_that_will_not_load_is_the_missing_icon(self):
        """The thumbnail bar and the page selector draw what this
        answers, and both take None for a page not extracted yet, to be
        asked for again once it has been."""
        self._open_a_broken_page()
        self.assertIs(self.handler.get_thumbnail(1, 64, 64),
                      image_tools.missing_image_icon(64, 64))

    def test_a_page_that_loads_is_the_pixbuf_the_cache_keeps(self):
        self._open('portrait-no-exif.png')
        self.handler._raw_pixbufs.clear()
        pixbuf = self.handler._get_pixbuf(0)
        self.assertIsNot(pixbuf, image_tools.missing_page())
        self.assertIs(self.handler._raw_pixbufs[0], pixbuf)
        self.assertIs(self.handler._get_pixbuf(0), pixbuf)

    def test_a_page_dropped_from_the_cache_mid_read_is_still_read(self):
        """_get_pixbuf() runs on the caching thread as well as on the
        main one, and WorkerThread._run() calls it outside its lock, so
        do_cacheing() can delete the entry the caching thread is in the
        middle of reading.  The page it is looking at is a good one; it
        has to come back, not come back as the missing-image icon."""
        self._open('portrait-no-exif.png')

        class _VanishingCache(dict):
            """The entry is gone by the time it is read for.

            What a concurrent do_cacheing() does, made to happen every
            time rather than once in a long while.
            """

            def __contains__(self, key):
                return True

            def __getitem__(self, key):
                raise KeyError(key)

            def get(self, key, default=None):
                return default

        self.handler._raw_pixbufs = _VanishingCache()
        pixbuf = self.handler._get_pixbuf(0)
        self.assertIsNot(pixbuf, image_tools.missing_page(),
                         'a good page came back as the missing-image icon')
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()),
                         (210, 297))

    def test_a_page_that_moved_does_not_show_what_was_read_for_its_old_number(self):
        """A pixbuf is held by position in the list of image files, so
        the moment that list is rewritten it would otherwise stand
        against whatever page now sits at that number."""
        listing = self._open('portrait-no-exif.png', 'landscape-no-exif.png')
        self.handler._get_pixbuf(0)
        self.assertEqual(list(self.handler._raw_pixbufs), [0])

        self.handler.replace_pages(list(reversed(listing)))
        self.assertEqual(self.handler._image_files, list(reversed(listing)))
        # What page 1 shows is the file that is page 1 now.
        self.assertEqual(
            (self.handler._get_pixbuf(0).get_width(),
             self.handler._get_pixbuf(0).get_height()),
            (297, 210))

    def test_a_page_that_moved_keeps_the_pixbuf_that_was_read_for_it(self):
        """The pixbuf belongs to the file, not to the number, so the
        page that changed places is not decoded a second time."""
        listing = self._open('portrait-no-exif.png', 'landscape-no-exif.png')
        portrait = self.handler._get_pixbuf(0)

        self.handler.replace_pages(list(reversed(listing)))
        self.assertIs(self.handler._raw_pixbufs.get(1), portrait)

    def test_replacing_the_pages_with_the_same_listing_changes_nothing(self):
        """do_cacheing() reads the set of extracted pages to know which
        ones it may fetch ahead: emptying it would stop the reading-ahead
        for the rest of the session."""
        self._open('portrait-no-exif.png', 'landscape-no-exif.png')
        available = set(self.handler._available_images)
        self.assertTrue(available)
        self.handler.replace_pages(list(self.handler._image_files))
        self.assertEqual(self.handler._available_images, available)

    def test_reordering_the_pages_carries_over_what_has_been_extracted(self):
        """An archive is still being unpacked while the editor is open,
        so which pages are out of it is a partial answer that has to
        follow its files to their new numbers."""
        listing = self._make_book('portrait-no-exif.png', 'landscape-no-exif.png')
        self.handler.page_available(1)

        self.handler.replace_pages(list(reversed(listing)))
        self.assertFalse(self.handler.page_is_available(1),
                         'a page nothing had extracted was called available')
        self.assertTrue(self.handler.page_is_available(2),
                        'a page that had been extracted was called missing')

    def test_dropping_a_page_drops_what_had_been_extracted_of_it(self):
        """Availability left behind by a deleted page names a number the
        book no longer has, and marks its successor ready to read."""
        listing = self._make_book('portrait-no-exif.png', 'landscape-no-exif.png')
        self.handler.page_available(1)

        self.handler.replace_pages(listing[1:])
        self.assertEqual(self.handler._available_images, set())

    def test_a_number_the_book_no_longer_has_is_dropped(self):
        """The caching thread reads a page while the main one removes it.

        _get_pixbuf() stores what it read - the missing-page icon, where
        the file has gone with the page - under the number it was asked
        for, and page_available() records that number as extracted.
        Either can land after the listing has been shortened, and
        rewriting the pages then looked the stale number up in a listing
        that is now too short for it.
        """
        listing = self._open('portrait-no-exif.png', 'landscape-no-exif.png')
        self.handler.replace_pages(listing[:1])
        # As the caching thread leaves them behind.
        self.handler._raw_pixbufs[1] = image_tools.missing_page()
        self.handler._available_images.add(1)

        self.handler.replace_pages(listing[:1])

        self.assertEqual(self.handler._image_files, listing[:1])
        self.assertEqual(set(self.handler._raw_pixbufs), set())
        self.assertEqual(self.handler._available_images, {0})

    def test_a_number_the_book_no_longer_has_is_not_a_page_that_failed(self):
        """The caching thread takes an order and then waits for the page;
        deleting a page meanwhile leaves it asking for a number past the
        end of the book.  That was logged as an error, "Could not load
        pixbuf for page 2: IndexError", for a page nobody had asked to
        see, after every deletion in the main window's tests."""
        listing = self._open('portrait-no-exif.png', 'landscape-no-exif.png')
        self.handler._raw_pixbufs.clear()
        self.handler.replace_pages(listing[:1])
        # As page_available() leaves it when it lands after the change.
        self.handler._available_images.add(1)

        with self.assertNoLogs('mcomix', level='ERROR'):
            pixbuf = self.handler._get_pixbuf(1)

        self.assertIs(pixbuf, image_tools.missing_page())
        self.assertNotIn(1, self.handler._raw_pixbufs)

    def test_a_page_read_while_the_pages_are_rewritten_keeps_to_its_file(self):
        """The caching thread reads a page while the editor deletes one
        in front of it.

        _get_pixbuf() filed what it read under the number it had been
        asked for, in whichever cache the handler held by the time the
        read finished.  After a deletion that number belongs to the page
        behind, which then showed the page it had replaced.
        """
        listing = self._open('portrait-no-exif.png', 'landscape-no-exif.png',
                             'portrait-no-exif.png')
        load_pixbuf = image_tools.load_pixbuf
        reading = threading.Event()
        rewritten = threading.Event()

        def slow_load(path):
            reading.set()
            rewritten.wait(10)
            return load_pixbuf(path)

        with unittest.mock.patch.object(image_tools, 'load_pixbuf', slow_load):
            reader = threading.Thread(target=self.handler._get_pixbuf,
                                      args=(1,))
            reader.start()
            self.assertTrue(reading.wait(10))
            self.handler.replace_pages(listing[1:])
            rewritten.set()
            reader.join(10)
        self.assertFalse(reader.is_alive())
        # Page 2 is the third file now, which is a portrait.
        pixbuf = self.handler._get_pixbuf(1)
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()),
                         (210, 297))

    def test_a_thumbnail_is_turned_as_its_page_is_shown(self):
        """The page is shown turned by its Exif orientation, and its
        thumbnail stood the other way round beside it."""
        self._open('landscape-exif-270-rotation.jpg')
        thumbnail = self.handler.get_thumbnail(1, 64, 64)
        self.assertGreater(thumbnail.get_width(), thumbnail.get_height())

    def test_a_thumbnail_is_left_as_stored_when_pages_are_not_turned(self):
        prefs['auto rotate from exif'] = False
        self._open('landscape-exif-270-rotation.jpg')
        thumbnail = self.handler.get_thumbnail(1, 64, 64)
        self.assertLess(thumbnail.get_width(), thumbnail.get_height())

    def test_a_cached_page_is_measured_from_the_pixbuf(self):
        self._open('portrait-no-exif.png', 'landscape-no-exif.png')
        # Whichever way round the answer is arrived at, it is the same.
        uncached = self.handler.get_displayed_size(2)
        self.handler._get_pixbuf(1)
        self.assertEqual(self.handler.get_displayed_size(2), uncached)


class PageNameAndSizeTest(_HandlerTest):

    """What the status bar is told of the pages on screen: a name and a
    size for one page, or for each of two."""

    def setUp(self):
        super().setUp()
        prefs['max pages to cache'] = 4
        prefs['default double page'] = True

    _make_book = VirtualDoublePageTest._make_book
    _open = VirtualDoublePageTest._open

    def test_two_pages_answer_with_a_name_and_a_size_each(self):
        paths = self._open('red.png', 'blue.png', 'red.png')
        self.assertEqual(('01-red.png', '02-blue.png'),
                         self.handler.get_page_filename(double=True))
        self.assertEqual(
            tuple(image_handler.tools.format_byte_size(os.path.getsize(path))
                  for path in paths[:2]),
            self.handler.get_page_filesize(double=True))

    def test_a_page_whose_file_went_has_no_size(self):
        paths = self._open('red.png', 'blue.png', 'red.png')
        os.remove(paths[1])
        first, second = self.handler.get_page_filesize(double=True)
        self.assertEqual(image_handler.tools.format_byte_size(
            os.path.getsize(paths[0])), first)
        self.assertEqual('', second)
        os.remove(paths[0])
        self.assertEqual(('', ''), self.handler.get_page_filesize(double=True))

    def test_one_page_is_answered_for_unless_two_are_asked_for(self):
        paths = self._open('red.png', 'blue.png', 'red.png')
        self.assertEqual('01-red.png', self.handler.get_page_filename())
        self.assertEqual('02-blue.png', self.handler.get_page_filename(2))
        self.assertEqual(image_handler.tools.format_byte_size(
            os.path.getsize(paths[0])), self.handler.get_page_filesize())
        os.remove(paths[0])
        self.assertEqual('', self.handler.get_page_filesize())

    def test_a_page_not_extracted_has_no_size_yet(self):
        self._open('red.png', 'blue.png', 'red.png')
        self.handler._available_images.clear()
        self.assertEqual('', self.handler.get_page_filesize())
        self.assertEqual(('', ''), self.handler.get_page_filesize(double=True))

    def test_the_size_of_a_page_asked_for_by_number(self):
        paths = self._open('red.png', 'checkerboard.png', 'red.png')
        self.assertEqual(image_handler.tools.format_byte_size(
            os.path.getsize(paths[1])), self.handler.get_page_filesize(2))
        self.assertEqual('', self.handler.get_page_filesize(4))

    def test_the_pages_on_screen_are_both_decoded(self):
        self._open('red.png', 'blue.png', 'red.png')
        self.handler.set_page(2)
        first, second = self.handler.get_pixbufs(2)
        self.assertEqual(self.handler._raw_pixbufs[1], first)
        self.assertEqual(self.handler._raw_pixbufs[2], second)
        self.assertEqual([first], self.handler.get_pixbufs(1))

    def test_the_last_page_has_no_second_to_answer_for(self):
        self._open('red.png', 'blue.png', 'red.png')
        self.handler.set_page(3)
        self.assertIsNone(self.handler.get_page_filename(double=True))
        self.assertEqual(('', ''), self.handler.get_page_filesize(double=True))


class PageMarksTest(_HandlerTest):

    """What the handler asks page_marks of a page."""

    def setUp(self):
        super().setUp()
        filehandler = self.handler._window.filehandler
        filehandler.page_identity = lambda page: (
            ('/books/one.cbz', '%02d.png' % page) if page != 9 else None)
        self.asked = []

        def marked(book, member, mark):
            self.asked.append((book, member, mark))
            return member == '03.png'
        self.enterContext(unittest.mock.patch.object(
            image_handler.page_marks, 'marked', side_effect=marked))

    def test_nothing_is_marked_while_no_book_is_open(self):
        self.assertFalse(self.handler.is_skipped(3))
        self.assertFalse(self.handler.stands_alone(3))
        self.assertEqual([], self.asked)

    def test_a_page_is_asked_about_by_its_book_and_its_file(self):
        self.handler._window.filehandler.file_loaded = True
        self.assertTrue(self.handler.is_skipped(3))
        self.assertTrue(self.handler.stands_alone(3))
        self.assertFalse(self.handler.is_skipped(4))
        self.assertEqual(
            [('/books/one.cbz', '03.png', image_handler.page_marks.SKIP),
             ('/books/one.cbz', '03.png', image_handler.page_marks.ALONE),
             ('/books/one.cbz', '04.png', image_handler.page_marks.SKIP)],
            self.asked)

    def test_a_page_without_a_file_carries_no_mark(self):
        self.handler._window.filehandler.file_loaded = True
        self.assertFalse(self.handler.is_skipped(9))
        self.assertFalse(self.handler.stands_alone(9))
        self.assertEqual([], self.asked)


class PageAvailableTest(_HandlerTest):

    """Whether the page or pages on screen are extracted."""

    def setUp(self):
        super().setUp()
        self.handler.set_image_files(['01.png', '02.png', '03.png'])
        self.double = False
        self.handler._window.displayed_double = lambda: self.double

    def test_no_page_is_available_before_one_is_chosen(self):
        self.handler.page_available(1)
        self.assertFalse(self.handler.page_is_available())
        self.assertTrue(self.handler.page_is_available(1))

    def test_the_current_page_is_what_is_asked_about(self):
        self.handler.page_available(2)
        self.handler.set_page(2)
        self.assertTrue(self.handler.page_is_available())
        self.handler.set_page(1)
        self.assertFalse(self.handler.page_is_available())

    def test_two_pages_on_screen_have_both_to_be_there(self):
        self.handler.page_available(2)
        self.handler.set_page(2)
        self.double = True
        self.assertFalse(self.handler.page_is_available())
        self.handler.page_available(3)
        self.assertTrue(self.handler.page_is_available())

    def test_the_last_page_has_no_second_to_wait_for(self):
        self.handler.page_available(3)
        self.handler.set_page(3)
        self.double = True
        self.assertTrue(self.handler.page_is_available())
        self.double = False
        self.handler.page_available(1)
        self.handler.set_page(1)
        self.assertTrue(self.handler.page_is_available())


class CacheWindowTest(_HandlerTest):

    """The set of pages _ask_for_pages() picks must always contain the page
    that is on screen: it doubles as the list of pixbufs worth keeping, so a
    window that misses the current page throws it away as soon as it is
    shown."""

    def setUp(self):
        super().setUp()
        self.handler.set_image_files(['%02d.png' % n for n in range(1, 11)])
        for page in range(1, 11):
            self.handler.page_available(page)

    def _wanted(self, cache_pages, double_page, page):
        prefs['default double page'] = double_page
        prefs['max pages to cache'] = cache_pages
        return self.handler._ask_for_pages(page)

    def test_the_budget_follows_the_preference_while_a_book_is_open(self):
        """The preferences dialog writes the new value and asks the
        handler to cache again in the same breath, so the handler has to
        read the preference then rather than when it was built."""
        prefs['default double page'] = False
        prefs['max pages to cache'] = 0
        self.assertEqual(self.handler._ask_for_pages(5), [4])
        prefs['max pages to cache'] = 7
        self.assertEqual(self.handler._ask_for_pages(5),
                         [4, 5, 3, 6, 7, 8, 9])

    def test_no_cacheing_asks_for_the_current_page(self):
        self.assertEqual(self._wanted(0, False, 5), [4])

    def test_no_cacheing_asks_for_both_pages_of_a_spread(self):
        self.assertEqual(sorted(self._wanted(0, True, 5)), [4, 5])

    def test_a_budget_too_small_to_look_back_spends_it_on_the_current_page(self):
        for cache_pages in (1, 2, 3):
            self.assertIn(4, self._wanted(cache_pages, False, 5))
        for cache_pages in (1, 2, 3, 4):
            self.assertIn(4, self._wanted(cache_pages, True, 5))
            self.assertIn(5, self._wanted(cache_pages, True, 5))

    def test_the_default_budget_still_spans_the_page_before_and_after(self):
        self.assertEqual(self._wanted(7, False, 5), [4, 5, 3, 6, 7, 8, 9])

    def test_a_book_shorter_than_a_spread_still_asks_for_its_one_page(self):
        self.handler.set_image_files(['01.png'])
        self.assertEqual(self._wanted(-1, True, 1), [0])

    def test_a_strip_keeps_as_many_pages_as_it_shows(self):
        self.handler._window.is_continuous = True
        self.handler._window.displayed_page_count = lambda: 3
        prefs['max pages to cache'] = 0
        self.assertEqual([4, 5, 6], self.handler._ask_for_pages(5))
        self.handler._window.displayed_page_count = lambda: 0
        self.assertEqual([4], self.handler._ask_for_pages(5))

    def test_the_automatic_budget_is_ten_pages(self):
        self.handler.set_image_files(['%02d.png' % n for n in range(1, 21)])
        for page in range(11, 21):
            self.handler.page_available(page)
        self.assertEqual([9, 10, 8, 11, 12, 13, 14, 15, 16, 17],
                         self._wanted(-1, False, 10))

    def test_before_a_page_is_chosen_the_first_is_nearest(self):
        prefs['max pages to cache'] = -1
        handler = image_handler.ImageHandler(_StubWindow())
        self.addCleanup(handler.cleanup)
        handler.set_image_files(['%02d.png' % n for n in range(1, 11)])
        self.assertEqual(list(range(10)),
                         sorted(range(10), key=handler._background_priority))

    def test_the_window_is_clipped_to_the_book(self):
        self.assertEqual(self._wanted(7, False, 1), [0, 1, 2, 3, 4, 5])
        self.assertEqual(self._wanted(7, False, 10), [9, 8])


class CacheEverythingTest(_HandlerTest):

    """"Maximum number of pages to store in the cache" at -1, which the
    preferences dialog offers as caching the whole book."""

    def setUp(self):
        super().setUp()
        self.handler.set_image_files(['%02d.png' % n for n in range(1, 4)])
        self.ordered = []
        patcher = unittest.mock.patch.object(
            self.handler._thread, 'append_order', self.ordered.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_page_that_lands_is_cached_after_the_wanted_ones(self):
        """At a priority below every wanted page, which is numbered by
        its place in the wanted list."""
        prefs['max pages to cache'] = -1
        self.handler.page_available(2)
        [(priority, index)] = self.ordered
        self.assertEqual(1, index)
        self.assertGreaterEqual(priority, 3)

    def test_the_pages_that_land_are_cached_nearest_first(self):
        """From the page shown, the page ahead before the page behind:
        a book opened at its end was otherwise decoded from its front."""
        prefs['max pages to cache'] = -1
        self.handler.set_image_files(['%02d.png' % n for n in range(1, 10)])
        self.handler.set_page(5)
        for page in (1, 9, 4, 6, 3):
            self.handler.page_available(page)
        self.assertEqual([6, 4, 3, 9, 1],
                         [index + 1 for _priority, index
                          in sorted(self.ordered)])

    def test_a_page_turn_queues_again_what_is_left_to_cache(self):
        """A turn clears the queue to put the pages around the new page
        first; the pages already unpacked and not yet decoded were
        dropped with it, and nothing queued them again."""
        prefs['max pages to cache'] = -1
        pages = 20
        self.handler.set_image_files(['%02d.png' % n
                                      for n in range(1, pages + 1)])
        window = self.handler._window
        window.filehandler.file_loaded = True
        window.filehandler.ask_for_files = lambda files: None
        for page in range(1, pages + 1):
            self.handler.page_available(page)
        extended = []
        with unittest.mock.patch.object(self.handler._thread, 'extend_orders',
                                        extended.extend):
            self.handler.set_page(pages)
        self.assertEqual(list(range(pages, 0, -1)),
                         [index + 1 for _priority, index in sorted(extended)])

    def test_otherwise_a_page_nobody_wants_is_left_alone(self):
        prefs['max pages to cache'] = 4
        self.handler.page_available(2)
        self.assertEqual([], self.ordered)


class NoPageYetTest(_HandlerTest):

    """What the handler answers before a page has been set.

    Nothing asks it that early on the way through the program, so this
    is about the answers being answers rather than exceptions.
    """

    def test_there_are_no_pages_to_show(self):
        self.assertEqual(self.handler.get_pixbufs(1), [])
        self.assertEqual(self.handler.get_pixbufs(2), [])


class BeforeAPageIsChosenTest(_HandlerTest):

    """What the handler answers between being given a book and being
    told which page of it is showing.

    set_image_files() and set_page() are two separate calls, so there is
    a moment where the handler knows the files but not the page.
    """

    def setUp(self):
        super().setUp()
        self.handler.set_image_files(['/nowhere/one.jpg', '/nowhere/two.jpg'])

    def test_there_is_no_path_to_a_page_that_was_never_chosen(self):
        """The index of the current page is None until set_page() runs,
        and it was compared against the length of the file list, which
        raised rather than answering that there is no page."""
        self.assertIsNone(self.handler.get_path_to_page())

    def test_the_page_asked_for_by_number_is_still_answered(self):
        self.assertEqual(self.handler.get_path_to_page(1), '/nowhere/one.jpg')
        self.assertEqual(self.handler.get_path_to_page(2), '/nowhere/two.jpg')
        self.assertIsNone(self.handler.get_path_to_page(3))

    def test_the_book_still_knows_how_long_it_is(self):
        self.assertEqual(self.handler.get_number_of_pages(), 2)
        self.assertEqual(self.handler.get_current_page(), 0)

    def test_nothing_is_waited_on_for_a_page_that_was_never_chosen(self):
        self.assertFalse(self.handler._wait_on_page(None, check_only=True))


class ExtractionOrderTest(MComixTest):

    """The order the pages not unpacked yet are asked for in, which
    follows the reader about the book: Home, End, or a page picked in
    the middle."""

    def setUp(self):
        super().setUp()
        prefs['max pages to cache'] = 0
        prefs['default double page'] = False
        window = _StubWindow()
        self.asked = []
        window.filehandler.ask_for_files = self.asked.append
        self.handler = image_handler.ImageHandler(window)
        self.handler.set_image_files(['%02d.png' % n for n in range(1, 10)])

    def tearDown(self):
        self.handler.cleanup()
        super().tearDown()

    def _order(self, page):
        self.handler._ask_for_pages(page)
        return [int(name[:2]) for name in self.asked[-1]]

    def test_from_the_last_page_back_to_the_first(self):
        self.assertEqual([9, 8, 7, 6, 5, 4, 3, 2, 1], self._order(9))

    def test_from_the_first_page_on_to_the_last(self):
        self.assertEqual([1, 2, 3, 4, 5, 6, 7, 8, 9], self._order(1))

    def test_from_the_middle_outwards_ahead_first(self):
        self.assertEqual([4, 5, 3, 6, 2, 7, 1, 8, 9], self._order(4))

    def test_pages_already_unpacked_are_not_asked_for(self):
        for page in (3, 5):
            self.handler.page_available(page)
        self.assertEqual([4, 6, 2, 7, 1, 8, 9], self._order(4))

    def test_a_page_offered_to_resume_at_follows_the_current_one(self):
        self.handler.set_resume_page(7)
        self.assertEqual([1, 7, 2, 3, 4, 5, 6, 8, 9], self._order(1))
        self.handler.set_image_files(['%02d.png' % n for n in range(1, 10)])
        self.assertEqual([1, 2, 3, 4, 5, 6, 7, 8, 9], self._order(1))

# vim: expandtab:sw=4:ts=4
