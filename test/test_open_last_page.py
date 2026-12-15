from . import NORMAL_ZIP, get_testfile_path
from .test_library_backend import OpenLibraryTest

from mcomix import last_read_page
from mcomix.library import backend


class OpenLastPageBasicTest(OpenLibraryTest):
    def setUp(self):
        super().setUp()

        # Dummy archive (files are checked for existance)
        self.archive1 = NORMAL_ZIP
        self.archive2 = get_testfile_path('archives', '02-TAR-Normal.tar')

        self.lastread = last_read_page.LastReadPage(self.library)
        self.lastread.set_enabled(True)

    def test_init(self):
        self.assertEqual(0, self.lastread.count())

    def test_count(self):
        self.lastread.set_page(self.archive1, 1)
        self.assertEqual(1, self.lastread.count())
        self.lastread.set_page(self.archive2, 1)
        self.assertEqual(2, self.lastread.count())

    def test_set_last_page(self):
        self.lastread.set_page(self.archive1, 1)
        self.assertEqual(1, self.lastread.get_page(self.archive1))

    def test_multiple_archives(self):
        self.lastread.set_page(self.archive1, 1)
        self.lastread.set_page(self.archive2, 2)

        self.assertEqual(1, self.lastread.get_page(self.archive1))
        self.assertEqual(2, self.lastread.get_page(self.archive2))

    def test_clear_page(self):
        self.lastread.set_page(self.archive1, 1)
        self.lastread.clear_page(self.archive1)
        self.assertIsNone(self.lastread.get_page(self.archive1))

    def test_clear_all(self):
        self.lastread.set_page(self.archive1, 1)
        self.lastread.clear_all()
        self.assertEqual(0, self.lastread.count())

    def test_overwrite(self):
        self.lastread.set_page(self.archive1, 1)
        self.assertEqual(1, self.lastread.get_page(self.archive1))
        self.lastread.set_page(self.archive1, 2)
        self.assertEqual(2, self.lastread.get_page(self.archive1))

    def test_enabled(self):
        """With the recent history off, a book read is neither stored
        nor taken into the library: get_page() alone would answer None
        whatever set_page() had done."""
        self.lastread.set_enabled(False)
        self.lastread.set_page(self.archive1, 1)
        self.assertIsNone(self.lastread.get_page(self.archive1))
        self.assertIsNone(self.library.get_book_of_file(self.archive1))

    def test_a_book_the_library_holds_already_joins_recent_when_read(self):
        self.library.add_book(self.archive1, None)
        self.lastread.set_page(self.archive1, 2)
        book = self.library.get_book_of_file(self.archive1)
        recent = self.library.get_recent_collection().id
        self.assertIn(book.id, self.library.get_books_in_collection(recent))
        self.assertEqual(2, self.lastread.get_page(self.archive1))

    def test_a_page_stored_before_disabling_is_neither_read_nor_cleared(self):
        self.lastread.set_page(self.archive1, 1)
        self.lastread.set_enabled(False)
        self.assertIsNone(self.lastread.get_page(self.archive1))
        self.assertIsNone(self.lastread.get_member(self.archive1))
        self.assertIsNone(self.lastread.get_date(self.archive1))
        self.lastread.clear_page(self.archive1)
        self.lastread.set_enabled(True)
        self.assertEqual(1, self.lastread.get_page(self.archive1))

    def test_a_book_read_to_its_last_page_starts_over(self):
        self.lastread.set_page(self.archive1, 1)
        pages = self.library.get_book_by_path(self.archive1).pages
        self.assertGreater(pages, 1)
        self.lastread.set_page(self.archive1, pages - 1)
        self.assertEqual(pages - 1, self.lastread.get_page(self.archive1))
        self.lastread.set_page(self.archive1, pages)
        self.assertIsNone(self.lastread.get_page(self.archive1))
        self.assertIsNotNone(self.lastread.get_date(self.archive1))

    def test_nonexistant_file(self):
        self.assertRaises(ValueError, self.lastread.set_page,
                          '/root/mcomix/file-that-should-not-exist-hopefully', 1)

    def test_invalid_page(self):
        self.assertRaises(ValueError, self.lastread.set_page,
                          self.archive1, 0)
        self.assertRaises(ValueError, self.lastread.set_page,
                          self.archive1, -1)

    def test_date(self):
        self.lastread.set_page(self.archive1, 1)
        self.assertIsNotNone(self.lastread.get_date(self.archive1))

    def test_reopen(self):
        self.lastread.set_page(self.archive1, 1)
        self.lastread.set_page(self.archive2, 2)
        self.assertEqual(1, self.lastread.get_page(self.archive1))
        self.assertEqual(2, self.lastread.get_page(self.archive2))

        self.library.close()
        self.library = backend.LibraryBackend()
        self.lastread = last_read_page.LastReadPage(self.library)
        self.lastread.set_enabled(True)

        self.assertEqual(1, self.lastread.get_page(self.archive1),
                         'Page should be remembered after shutdown')
        self.assertEqual(2, self.lastread.get_page(self.archive2),
                         'Page should be remembered after shutdown')

# vim: expandtab:sw=4:ts=4
