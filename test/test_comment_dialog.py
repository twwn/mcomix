"""The Comments dialog, which shows the text files an archive carries.

One notebook stands for the life of the dialog and is emptied and
filled in again whenever the book changes; it used to be taken off the
dialog and replaced by another.
"""

import os
import zipfile
from unittest import mock

from gi.repository import Gtk

from . import (MainWindowLaterTest, NORMAL_ZIP, get_testfile_path,
               notebook_tabs, pump, wait_for)

from mcomix import comment_dialog


class CommentsDialogTest(MainWindowLaterTest):

    def setUp(self):
        super().setUp()
        self.dialog = None

    def tearDown(self):
        if self.dialog is not None:
            self.dialog.destroy()
        super().tearDown()

    def _archive_with_comments(self, name, *comments):
        """An archive of one page carrying <comments>, as (name, text)."""
        path = os.path.join(self.tmp_dir, name)
        image = get_testfile_path('images', 'blue.png')
        with zipfile.ZipFile(path, 'w') as archive:
            archive.write(image, '001.png')
            for comment_name, text in comments:
                archive.writestr(comment_name, text)
        return path

    def _open(self, path):
        if self.window is None:
            self.open_main_window(open_path=path)
        else:
            self.window.filehandler.open_file(path)
        self.wait_for_pages()
        # The comments are known from the same listing as the pages.

    def test_every_comment_gets_a_tab_of_its_own(self):
        self._open(self._archive_with_comments(
            'commented.zip', ('one.txt', 'first'), ('two.txt', 'second')))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 2, seconds=20)
        self.assertEqual(sorted(notebook_tabs(self.dialog._notebook)), ['one.txt', 'two.txt'])

    def test_a_long_file_name_does_not_widen_the_window(self):
        """A tab named for a 150-character file made the window 1385
        pixels wide, past a 1280-pixel screen."""
        name = 'n' * 150 + '.txt'
        self._open(self._archive_with_comments(
            'commented.zip', (name, 'first')))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        self.assertTrue(wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 1,
                                 seconds=20))
        self.dialog.present()
        notebook = self.dialog._notebook
        tab = notebook.get_tab_label(notebook.get_nth_page(0))
        self.assertTrue(wait_for(lambda: self.dialog.get_width() > 0))
        # 600 is the width it opens at; the screen is 1280 wide.
        self.assertLessEqual(self.dialog.get_width(), 800)
        self.assertEqual(name, tab.get_tooltip_text())

    def _shown_text(self, index):
        """The text the tab at <index> shows."""
        widget = self.dialog._notebook.get_nth_page(index)
        while not isinstance(widget, Gtk.TextView):
            widget = widget.get_first_child()
        buffer = widget.get_buffer()
        return buffer.get_text(*buffer.get_bounds(), False)

    def test_a_comment_that_cannot_be_read_says_so_in_its_tab(self):
        self._open(self._archive_with_comments(
            'commented.zip', ('one.txt', 'first')))
        handler = self.window.filehandler
        self.assertTrue(wait_for(
            lambda: handler.get_number_of_comments() == 1 and
            handler.file_is_available(handler.get_comment_name(1)),
            seconds=20))
        os.remove(handler.get_comment_name(1))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        self.assertTrue(wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 1, seconds=20))
        self.assertEqual('Could not read one.txt', self._shown_text(0))

    def test_a_comment_announced_after_it_was_shown_is_not_shown_twice(self):
        """The extractor announces a file from the idle queue, and one
        that finished while the dialog was being built was both shown
        by it and announced to it after: a second tab of the same
        comment, seen once in a loaded run of the suite."""
        self._open(self._archive_with_comments(
            'commented.zip', ('one.txt', 'first'), ('two.txt', 'second')))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 2, seconds=20)
        self.dialog._on_file_available(list(self.dialog._comments))
        self.assertEqual(sorted(notebook_tabs(self.dialog._notebook)), ['one.txt', 'two.txt'])

    def test_the_comments_of_the_book_before_are_taken_off_the_dialog(self):
        self._open(self._archive_with_comments(
            'commented.zip', ('one.txt', 'first')))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        self.assertTrue(wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 1, seconds=20))
        self._open(NORMAL_ZIP)
        wait_for(lambda: not notebook_tabs(self.dialog._notebook), seconds=20)
        self.assertEqual(notebook_tabs(self.dialog._notebook), [])
        # An empty notebook is hidden rather than shown with a tab strip
        # that has nothing in it, which GTK warns about.
        self.assertFalse(self.dialog._notebook.get_visible())

    def test_a_book_without_comment_files_is_said_to_have_none(self):
        """The window was left blank, with the item that opened it
        reading as a dialog that asks first ("Co_mments…")."""
        self._open(self._archive_with_comments(
            'commented.zip', ('one.txt', 'first')))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        self.assertTrue(wait_for(
            lambda: len(notebook_tabs(self.dialog._notebook)) == 1,
            seconds=20))
        self.assertFalse(self.dialog._none.get_visible())
        # The item greys for a book without comments, but a window open
        # stays as the next book opens.
        self._open(self._archive_with_comments('plain.zip'))
        wait_for(lambda: not notebook_tabs(self.dialog._notebook), seconds=20)
        self.assertTrue(self.dialog._none.get_visible())
        self.assertEqual('Co_mments',
                         self.window.actiongroup.label('comments'))

    def test_a_comment_that_was_extracted_late_is_shown(self):
        """The dialog is told when a file comes out of the archive, and
        adds the tab it could not add while the file was not there."""
        self._open(self._archive_with_comments(
            'commented.zip', ('late.txt', 'read me')))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 1, seconds=20)
        self.assertEqual(notebook_tabs(self.dialog._notebook), ['late.txt'])
        self.assertTrue(self.dialog._notebook.get_visible())


    def _text_of(self, index):
        """What the text view on page <index> of the notebook holds."""
        page = self.dialog._notebook.get_nth_page(index)
        buffer = page.get_first_child().get_child().get_buffer()
        return buffer.get_text(*buffer.get_bounds(), False)

    def test_a_comment_is_shown_whatever_encoding_it_is_written_in(self):
        """Nothing says what encoding a text file in an archive is in.

        It was read as text, which decodes it in whatever encoding the
        machine's locale names: a comment written in another one raised
        UnicodeDecodeError, and the dialog showed "Could not read" in
        place of every line of it.
        """
        # A comment of a length a real one has: fifteen letters are too
        # few to tell a code page by, and chardet 7 reads "café à la
        # carte" as Windows-1251 however they are encoded.
        text = ('Ce volume réunit les épisodes parus dans le magazine '
                'entre 1998 et 2001. Traduction française et lettrage: '
                "l'équipe. Merci à tous les lecteurs, à bientôt!")
        self._open(self._archive_with_comments(
            'latin.zip', ('note.txt', text.encode('latin-1'))))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        self.assertTrue(wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 1, seconds=20))
        self.assertEqual(text, self._text_of(0))

    def test_a_comment_in_utf_8_is_shown_as_it_was_written(self):
        self._open(self._archive_with_comments(
            'utf8.zip', ('note.txt', 'caf\xe9 \u3042'.encode('utf-8'))))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        self.assertTrue(wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 1, seconds=20))
        self.assertEqual('caf\xe9 \u3042', self._text_of(0))

    def test_a_closed_dialog_does_not_read_the_comments_of_the_next_book(self):
        """A destroyed dialog stayed listening, and put a tab together for
        every comment of every book opened after it."""
        self._open(self._archive_with_comments(
            'first.zip', ('one.txt', 'first')))
        self.dialog = comment_dialog._CommentsDialog(self.window)
        wait_for(lambda: len(notebook_tabs(self.dialog._notebook)) == 1, seconds=20)
        self.dialog.destroy()
        self.dialog = None
        pump()

        with mock.patch.object(comment_dialog._CommentsDialog,
                               '_add_comment') as added:
            self._open(self._archive_with_comments(
                'second.zip', ('two.txt', 'second')))
            handler = self.window.filehandler
            self.assertTrue(wait_for(
                lambda: handler.get_number_of_comments() == 1 and
                handler.file_is_available(handler.get_comment_name(1)),
                seconds=20))
            pump()
        added.assert_not_called()

    def test_comments_are_offered_only_for_a_book_that_has_some(self):
        """The Comments entry is offered for a book that carries a text
        file, and not for one without any or once the book is closed."""
        def offered():
            return self.window.actiongroup.get_action(
                'comments').get_sensitive()

        self._open(self._archive_with_comments('plain.zip'))
        self.assertFalse(offered())
        self._open(self._archive_with_comments(
            'commented.zip', ('one.txt', 'first')))
        self.assertTrue(wait_for(offered, seconds=20))
        self.window.filehandler.close_file()
        pump()
        self.assertFalse(offered())

# vim: expandtab:sw=4:ts=4
