"""The archive editor, and the Save As chooser it opens.

The note under the file list was a Gtk.FileChooser extra widget, which
GTK4 does not have: setting it raised AttributeError and took the whole
Save As branch with it.
"""

import errno
import gc
import os
import shutil
import sys
import tarfile
import threading
import unittest.mock
import weakref
import zipfile

from gi.repository import Gdk, Gio, GObject, Gtk

from . import (MComixTest, MainWindowLaterTest, children, closing_offers,
               descendants, label_texts, get_testfile_path, hold_open, prompts_over, pump,
               file_dialog_standing, key_typed, take_activation_from,
               drawn_page, menu_keys, wait_for, windows_refusal)
from .test_key_press import _Controller, bindings_recorded

from mcomix import archive_packer
from mcomix import archive_tools
from mcomix import constants
from mcomix import edit_comment_area
from mcomix import edit_image_area
from mcomix import edit_panel
from mcomix import keybindings
from mcomix import page_marks
from mcomix import rename_dialog
from mcomix import thumbnail_list
from mcomix import thumbnail_tools
from mcomix import widgets
from mcomix import message_dialog
from mcomix.dialog import Response
from mcomix.library import backend
from mcomix.preferences import prefs


class _PanelKeys:

    """What a key handler asks of its controller: the keyboard group, and
    the widget it is on, the archive editor's panel."""

    def __init__(self, panel):
        self._panel = panel

    def get_group(self):
        return 0

    def get_widget(self):
        return self._panel


class EditArchiveTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.open_main_window_on_a_book()
        # Edit archive, as the menu opens it: the editor takes the pages'
        # place in the window and lists the book's pages once they are read.
        edit_panel.open_editor(None, self.window)
        pump()
        self.panel = self.window.built_panel(edit_panel.EditPanel)

    def tearDown(self):
        self.window.hide_editor()
        self.close_main_window()
        super().tearDown()

    def test_the_buttons_share_the_tab_row(self):
        """The buttons sit in the tab row, not in a row of their own: Import,
        which closes nothing, at its start, and Close, Save As and Save at
        its end.
        There is no Apply: the book takes the editor's changes as they are
        made."""
        notebook = self.panel._notebook
        self.assertIs(notebook, self.panel.get_first_child())
        self.assertIs(self.panel._import_button,
                      notebook.get_action_widget(Gtk.PackType.START))
        ends = notebook.get_action_widget(Gtk.PackType.END)
        labels = [child.get_label() for child in children(ends)
                  if isinstance(child, Gtk.Button)]
        self.assertEqual(['_Close', 'Save _as…', '_Save'], labels)
        self.assertFalse(hasattr(self.panel, '_apply_button'))

    def test_a_popup_menu_closes_with_the_editor(self):
        """A menu open over a list goes with the editor, rather than
        standing over the pages that come back."""
        self._load()
        menus = [self.panel._image_area._popup_menu,
                 self.panel._comment_area._popup_menu]
        widgets.popup_at(menus[0], self.panel._image_area._grid, 0, 0)
        widgets.popup_at(menus[1], self.panel._comment_area._list, 0, 0)
        pump()
        self.assertTrue(all(menu.get_parent() is not None for menu in menus),
                        'neither menu was parented, so this proves nothing')

        self.window.hide_editor()
        pump()

        self.assertEqual([menu for menu in menus if menu.get_visible()], [],
                         'a menu stood open over the hidden editor')

    # -- The editor and the book it belongs to ----------------------------

    def test_the_editor_closes_with_the_book_it_edits(self):
        """Its lists are one book's pages and comment files, out of a
        temporary directory that goes when the book does: a save then
        fails on files that have been cleaned up, and Apply would hand
        the window a listing of them."""
        self.assertTrue(self.window.editor_shown(), 'no editor was open')
        self.window.filehandler.close_file()
        pump()
        self.assertFalse(self.window.editor_shown(),
                         'the editor stood over a book that had gone')

    def test_edit_archive_asked_for_again_toggles_the_editor(self):
        """Edit archive, CTRL+E, toggles the editor: asked for while it is
        shown, it closes as Close does, keeping the book's changes, and asked
        for again it opens once more."""
        self._edited()
        edit_panel.open_editor(None, self.window)
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'toggling lost the change')
        edit_panel.open_editor(None, self.window)
        pump()
        self.assertTrue(self.window.editor_shown())
        self.assertTrue(self.window.panel_has_keyboard())

    def test_the_keyboard_is_on_the_editor_as_it_opens(self):
        """The editor's keys, Escape among them, reach its panel only
        while the focus is inside it: it has the focus as it opens, so
        Escape closes it without a click on a page first."""
        self.assertTrue(self.window.panel_has_keyboard(),
                        'nothing in the editor had the keyboard')

    def _key(self, keyval, state=Gdk.ModifierType(0)):
        """Press the key that types <keyval> with the keyboard where it is,
        as GTK hands it over: to the window first, and, where the window
        lets it go by into the editor and nothing there takes it, to the
        panel.  Returns what the window answered first."""
        keycode, typed = key_typed(self.window, keyval, state)
        controller = _PanelKeys(self.panel)
        answer = self.window.event_handler.key_press_event(
            controller, typed, keycode, state)
        if answer == Gdk.EVENT_PROPAGATE and self.window.panel_has_keyboard():
            self.panel._key_left(controller, typed, keycode, state)
        pump()
        return answer

    def _editing_from_page_3(self):
        """Reopen the editor over page 3, reached by a jump, so that Back
        has a page to go to."""
        self.window.hide_editor()
        self.window.jump_to_page(3)
        pump()
        self.assertTrue(self.window.actiongroup.get_action('go_back')
                        .get_sensitive(), 'Back had no page to go to')
        edit_panel.open_editor(None, self.window)
        pump()
        self.panel = self.window.built_panel(edit_panel.EditPanel)
        self.assertTrue(self.window.panel_has_keyboard())

    def test_the_window_s_page_keys_wait_under_the_editor(self):
        """A key whose menu entry the editor greys does nothing while it has
        the pages' place: BackSpace turned the page under the panel, and on
        page 1 opened the previous book; R rotated the page; Tab laid the
        page's details over it, and Menu opened its menu.  The rest of the
        window's keys are its still, from inside the panel too."""
        self._editing_from_page_3()
        executed = bindings_recorded(self, self.window)
        for keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Page_Down, Gdk.KEY_r,
                       Gdk.KEY_Tab, Gdk.KEY_Menu):
            self.assertEqual(Gdk.EVENT_PROPAGATE, self._key(keyval),
                             'the window took a key from the editor')
        self.assertEqual([], executed)
        self._key(Gdk.KEY_f)
        self.assertEqual([(Gdk.KEY_f, 0)], executed,
                         'the window lost its own keys to the editor')
        # Nor with the keyboard elsewhere, while the panel is there.
        self.window.set_focus(None)
        self._key(Gdk.KEY_BackSpace)
        self.assertEqual([(Gdk.KEY_f, 0)], executed)

    def test_a_page_key_under_the_editor_turns_nothing(self):
        """What the test above lists, carried out: the page stays, and Back
        waits with the page turns."""
        self._editing_from_page_3()
        for keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Page_Down, Gdk.KEY_Home):
            self._key(keyval)
        self.window.set_focus(None)
        self._key(Gdk.KEY_BackSpace)
        self.assertEqual(3, self.window.imagehandler.get_current_page())
        self.assertFalse(self.window.actiongroup.get_action('go_back')
                         .get_sensitive(), 'Back is offered under the editor')

    def test_what_acts_on_the_page_out_of_sight_greys_under_the_editor(self):
        """Edit > Copy and File > Delete showed CTRL+C and Delete, the
        editor's keys for its pages, and copied or deleted the page out of
        sight; Save page as, Print, the lens, zoom and Invert stayed on it
        too, Move to moved it, and Rename archive and Free up space
        renamed or rewrote the archive under the editor's unsaved
        changes.  What is about the book being edited stays offered, and
        the rest comes back as the editor closes."""
        self._editing_from_page_3()
        action = self.window.actiongroup.get_action
        moves = self.window.uimanager.move_to._actions
        greyed = ('copy_page', 'extract_page', 'print_page', 'delete',
                  'delete_permanently', 'lens', 'invert_color', 'zoom_in',
                  'zoom_out', 'zoom_original', 'rename_book')
        for name in greyed:
            self.assertFalse(action(name).get_sensitive(), name)
        self.assertFalse(widgets.simple_action(moves, 'move').get_enabled())
        for name in ('properties', 'open_containing_folder', 'close'):
            self.assertTrue(action(name).get_sensitive(), name)
        self.window.hide_editor()
        pump()
        for name in greyed:
            self.assertTrue(action(name).get_sensitive(), name)
        self.assertTrue(widgets.simple_action(moves, 'move').get_enabled())

    def test_every_greyed_entry_s_key_waits_under_the_editor(self):
        """The keys that wait are the greyed entries' and keys the window
        knows: a name of either list that the other lacks is one that
        drifted."""
        bindings = set(keybindings.BINDING_INFO)
        self.assertLessEqual(edit_panel.EditPanel.waits, bindings)
        self.assertLessEqual(edit_panel.EditPanel.greys & bindings,
                             edit_panel.EditPanel.waits)

    def _thumbnails_shown(self):
        """Wait until every page in the editor has its thumbnail, and
        return the pages."""
        self._load()
        grid = self.panel._image_area._grid
        wait_for(lambda: all(item.thumbnail is not None
                             for item in grid.each_item()))
        items = list(grid.each_item())
        self.assertTrue(items and all(item.thumbnail is not None
                                      for item in items),
                        'the thumbnails were never made')
        return items

    def _made_on_opening_again(self):
        """Close the editor, open it again, and return the pages whose
        thumbnails it made, once each has its thumbnail.  Only the
        editor's own: the window's sidebar comes back as the editor
        closes, and makes thumbnails of its own."""
        self.window.hide_editor()
        made = []
        real = thumbnail_tools.Thumbnailer.thumbnail

        def thumbnail(thumbnailer, path, *args, **kwargs):
            made.append((thumbnailer, path))
            return real(thumbnailer, path, *args, **kwargs)
        with unittest.mock.patch.object(thumbnail_tools.Thumbnailer,
                                        'thumbnail', thumbnail):
            edit_panel.open_editor(None, self.window)
            pump()
            self.panel = self.window.built_panel(edit_panel.EditPanel)
            self._thumbnails_shown()
        editors = self.panel._image_area._thumbnailer
        return [path for thumbnailer, path in made if thumbnailer is editors]

    def test_the_editor_opened_again_makes_no_thumbnail_again(self):
        """The thumbnails made the first time the editor opened on a book
        are shown again the next time, without reading a page again."""
        self._thumbnails_shown()
        self.assertEqual(self._made_on_opening_again(), [])

    def test_a_page_written_since_has_its_thumbnail_made_again(self):
        """A page whose file has changed since its thumbnail was made, as
        a turn written into a folder's picture changes it, is made again
        when the editor next opens; the others are not."""
        first = self._thumbnails_shown()[0].uid
        stat = os.stat(first)
        os.utime(first, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
        self.assertEqual(self._made_on_opening_again(), [first])

    def test_the_kept_thumbnails_go_with_the_book(self):
        """The thumbnails kept for the editor's next opening are of one
        book's pages, and nothing holds them once that book has closed."""
        self._thumbnails_shown()
        self.window.hide_editor()
        kept = self.panel._image_area._made
        self.assertTrue(kept, 'nothing was kept, so this proves nothing')
        self.window.filehandler.close_file()
        pump()
        self.assertEqual(kept, {})

    def test_the_editor_opened_again_is_the_one_there_was(self):
        """The window keeps one editor and shows it again: each opening
        built a new one, and left the lists of the last one alive, held
        by their actions."""
        def lists():
            gc.collect()
            return sum(isinstance(held, (edit_image_area._ImageArea,
                                         edit_comment_area._CommentArea))
                       for held in gc.get_objects())
        before = lists()
        for _ in range(3):
            self.window.hide_editor()
            pump()
            edit_panel.open_editor(None, self.window)
            pump()
        self.assertEqual(before, lists())
        self.assertIs(self.panel, self.window.built_panel(edit_panel.EditPanel))

    def test_a_paste_that_comes_after_close_adds_nothing(self):
        """The clipboard answers when it can: a paste that comes once the
        editor has closed is not added to the book behind it."""
        self._load()
        pages = self._pages()
        clipboard = unittest.mock.Mock()
        clipboard.read_value_finish.return_value = Gdk.FileList.new_from_list(
            [Gio.File.new_for_path(pages[0])])
        self.window.hide_editor()
        self.panel._image_area._files_pasted(clipboard, None, 0)
        pump()
        self.assertEqual(len(pages),
                         self.window.imagehandler.get_number_of_pages())

    def _apply(self, listing=None):
        """Reorder the editor's pages into <listing>, as a drag does, and
        let the grid's reordering reach the book."""
        if listing is not None:
            grid = self.panel._image_area._grid
            items = {item.uid: item for item in grid.each_item()}
            grid.set_items([items[path] for path in listing])
            self.panel._image_area._reordered()
        pump()

    def _edited(self):
        """Take a page out in the editor, which nothing else knows of."""
        self._load()
        self.assertGreater(self.panel._image_area._grid.model.get_n_items(), 1,
                           'the fixture has too few pages')
        self.panel._image_area._grid.select_only(0)
        self.panel._image_area._remove_pages()

    def test_the_editors_work_is_asked_about_before_the_book_closes(self):
        """The changes the editor made are the book's, which an archive
        does not hold: the one question on the way out is asked before
        the close, and the close waits for it."""
        self._edited()
        try:
            self.window.filehandler.close_file()
            pump()
            self.assertEqual(len(closing_offers()), 1,
                             'the book was closed without a word')
            self.assertTrue(self.window.filehandler.file_loaded,
                            'the book closed before the question was answered')
            closing_offers()[0].emit('response', Response.NO)
            pump()
            self.assertFalse(self.window.filehandler.file_loaded)
        finally:
            for offer in closing_offers():
                offer.destroy()
            pump()

    def test_closing_the_book_without_saving_closes_it(self):
        self._edited()
        try:
            self.window.filehandler.close_file()
            pump()
            offers = closing_offers()
            self.assertEqual(len(offers), 1)
            self.assertTrue(self.window.filehandler.file_loaded,
                            'the book closed before the question was answered')
            offers[0].emit('response', Response.NO)
            pump()
            self.assertFalse(self.window.filehandler.file_loaded,
                             'the book was kept although the reader let it go')
        finally:
            for offer in closing_offers():
                offer.destroy()
            pump()

    def test_closing_keeps_the_changes_in_the_book(self):
        """Close, Escape and the window's close all leave the editor
        without a question: its changes are the book's, and the book
        keeps them until it is written or closed."""
        self._edited()
        self.panel.close()
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'closing lost the change')

    def test_closing_an_editor_holding_nothing_unapplied_asks_nothing(self):
        self._load()
        try:
            self.panel.close()
            pump()
            self.assertEqual([], prompts_over(self.window))
            self.assertFalse(self.window.editor_shown())
        finally:
            pump()

    def test_an_editor_with_no_change_is_not_asked_about_on_close(self):
        self._load()
        try:
            self.window.filehandler.close_file()
            pump()
            self.assertEqual(closing_offers(), [],
                             'it asked about a book with nothing changed')
            self.assertFalse(self.window.filehandler.file_loaded)
        finally:
            pump()

    def test_a_reordering_in_the_editor_is_a_change_of_the_book(self):
        self._load()
        listing = self.panel._image_area.get_file_listing()
        self._apply(list(reversed(listing)))
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'the reordering is not held by the book')
        self.assertTrue(self.window.file_actions.undo())
        self.assertEqual(listing, self.panel._image_area.get_file_listing())

    def test_a_removal_in_the_editor_is_a_change_of_the_book(self):
        self._load()
        count = self.window.imagehandler.get_number_of_pages()
        self.panel._image_area._grid.select_only(0)
        self.panel._image_area._remove_pages()
        self.assertEqual(count - 1, self.window.imagehandler.get_number_of_pages())
        self.assertTrue(self.window.file_actions.has_unsaved_changes())
        self.assertTrue(self.window.file_actions.undo())
        self.assertEqual(count, self.window.imagehandler.get_number_of_pages())

    def test_a_comment_renamed_in_the_editor_is_a_change_of_the_book(self):
        self._load()
        rows = list(self.panel._comment_area._list.each_row())
        self.assertTrue(rows, 'the fixture holds no comment file')
        self.panel._comment_area._rename_answered(rows[0], Response.OK, 'Notes.txt')
        self.assertEqual('Notes.txt', self.window.file_actions.comment_pairs()[0][1])
        self.assertTrue(self.window.file_actions.has_unsaved_changes())

    def test_quitting_asks_once_and_not_again_from_the_quit_itself(self):
        """close_program() asks, and terminate_program() closes the
        book under it: a question raised from there would stand with
        the main loop already gone."""
        self._edited()
        try:
            with unittest.mock.patch.object(self.window,
                                            'terminate_program') as quit_now:
                self.window.close_program()
                pump()
                offers = closing_offers()
                self.assertEqual(len(offers), 1, 'MComix quit without a word')
                offers[0].emit('response', Response.NO)
                pump()
            quit_now.assert_called_once_with()

            self.window.terminate_program()
            pump()
            self.assertEqual(closing_offers(), [],
                             'the quit itself asked a second time')
            self.assertFalse(self.window.editor_shown(),
                              'the editor outlived the program')
        finally:
            for offer in closing_offers():
                offer.destroy()
            pump()

    def test_a_page_arriving_after_the_editor_closed_leaves_it_closed(self):
        """Closing stops the thumbnailing thread, and the page_available
        listener's refresh() starts it again: a page extracted afterwards
        put the hidden editor back to work."""
        area = self.panel._image_area
        self.window.hide_editor()
        pump()
        self.assertTrue(area._grid._updates_stopped,
                        'closing left the thumbnailer running')

        handler = self.window.imagehandler
        # page_available() refuses a page it has already announced.
        handler._available_images.discard(0)
        handler.page_available(1)
        pump()

        # A refresh waits REFRESH_DELAY before it starts the thread.
        self.assertFalse(area._grid._refresh_source.running,
                         'a refresh was queued for the closed editor')
        self.assertTrue(area._grid._updates_stopped,
                        'a closed editor was put back to work')

    def test_a_closed_editor_follows_nothing(self):
        """Neither list follows the book while the editor is hidden: the
        comment list stopped at 'unrealize', which its tab gets only once
        it has been shown, and went on hearing about every file after."""
        def listeners():
            return [ref() for signal in (
                        self.window.imagehandler.page_available,
                        self.window.filehandler.file_available)
                    for ref, _function in signal._CallbackList__callbacks
                    if ref is not None]
        areas = [self.panel._image_area, self.panel._comment_area]
        self.assertEqual(areas, [area for area in areas
                                 if area in listeners()])
        self.window.hide_editor()
        self.assertEqual([], [area for area in areas
                              if area in listeners()])

    def test_pages_let_out_together_ask_the_editor_once(self):
        """The sidebar's cost again: one refresh of every empty cell per
        page let out, while the editor was open on a book still being
        unpacked."""
        area = self.panel._image_area
        pump()
        with unittest.mock.patch.object(area._grid, 'refresh') as refresh:
            for page in range(1, self.window.imagehandler.get_number_of_pages() + 1):
                area._on_page_available(page)
            self.assertEqual(refresh.call_count, 0)
            self.assertTrue(wait_for(lambda: refresh.call_count > 0))
            self.assertFalse(area._grid._refresh_source.running)
        self.assertEqual(refresh.call_count, 1)

    def test_a_refresh_pending_when_the_editor_closes_is_dropped(self):
        """Run after the close, it would clear the flag stop_update()
        set, as a page arriving afterwards did."""
        area = self.panel._image_area
        area._on_page_available(1)
        timer = area._grid._refresh_source
        self.assertTrue(timer.running)
        self.window.hide_editor()
        pump()
        self.assertFalse(timer.running)
        self.assertTrue(area._grid._updates_stopped)

    def test_a_save_that_will_not_fit_is_refused_before_it_starts(self):
        """The packer unwinds from a disk that fills up under it, but
        only after writing until it does.  All of the new archive has to
        fit beside the old one, which does not give its room up until it
        has been replaced."""
        target = os.path.join(self.tmp_dir, 'saved.cbz')
        standing = len(prompts_over(self.window))
        real = shutil.disk_usage

        def nearly_full(path):
            usage = real(path)
            return usage.__class__(usage.total, usage.used, 1)

        with unittest.mock.patch('shutil.disk_usage', nearly_full):
            self.panel._pack_archive(target)
        pump()

        try:
            self.assertEqual(len(prompts_over(self.window)), standing + 1,
                             'the failure was not reported')
            self.assertFalse(os.path.exists(target))
            self.assertEqual([name for name in os.listdir(self.tmp_dir)
                              if archive_tools.is_working_file(name)], [],
                             'a temporary archive was written anyway')
        finally:
            for dialog in prompts_over(self.window):
                dialog.destroy()
            pump()

    def test_a_save_that_fits_is_not_refused(self):
        target = os.path.join(self.tmp_dir, 'saved.cbz')
        self._load()
        self.panel._pack_archive(target)
        pump()
        self.assertTrue(os.path.exists(target), 'the archive was not written')

    def test_a_save_that_fails_partway_says_so_and_lets_go(self):
        """Only the temporary file was guarded.  A failure at the rename
        over the old archive, or at the permissions on the new one,
        escaped into the signal handler that asked for the save and left
        the dialog insensitive under a wait cursor."""
        target = os.path.join(self.tmp_dir, 'saved.cbz')
        standing = len(prompts_over(self.window))

        def refuse(*args, **kwargs):
            raise OSError(13, 'Permission denied')

        with unittest.mock.patch('os.rename', refuse), \
                unittest.mock.patch('os.replace', refuse):
            self.panel._pack_archive(target)
        pump()

        try:
            self.assertEqual(len(prompts_over(self.window)), standing + 1,
                             'the failure was not reported')
            self.assertFalse(os.path.exists(target),
                             'a broken archive was left under the real name')
            self.assertEqual([name for name in os.listdir(self.tmp_dir)
                              if archive_tools.is_working_file(name)], [],
                             'the temporary archive was left behind')
        finally:
            # A dialog left standing is answered by whichever test goes
            # looking for one next.
            for dialog in prompts_over(self.window):
                dialog.destroy()
            pump()

    # -- Applying the edited listing --------------------------------------

    def test_a_reordered_book_is_not_drawn_from_the_pixbufs_read_before(
            self):
        """The pixbufs the handler is holding stand against the page
        numbers of the listing that was there before, so a book whose
        pages have been reordered must not be drawn from them.  The
        window stays on the picture it showed, at its new place."""
        self._load()
        listing = list(self.panel._image_area.get_file_listing())
        self.assertGreater(len(listing), 1, 'the fixture has too few pages')
        handler = self.window.imagehandler
        # Every page of this archive is the same one-pixel picture, so
        # the pixbuf read for the old page 1 can only be told from a
        # fresh one by identity - which is the whole question here.
        stale = handler._get_pixbuf(0)

        reordered = list(reversed(listing))
        self._apply(reordered)

        self.assertEqual(handler._image_files, reordered)
        self.assertEqual(handler.get_current_page(), len(listing))
        self.assertIsNot(handler._get_pixbuf(0), stale,
                         'page 1 was drawn from the pixbuf read for the '
                         'page that used to be first')

    def test_a_reorder_keeps_the_page_the_window_showed_on_screen(self):
        """A move in the editor sent the window back to page 1 whatever it
        showed, so a reader who opened the editor at page 3 to move one
        page lost their place.  The window keeps its picture, at the
        number the move gave it."""
        self._editing_from_page_3()
        listing = self._three_pages_or_more()
        handler = self.window.imagehandler
        self.assertEqual(3, handler.get_current_page())
        moved = [listing[2]] + listing[:2] + listing[3:]
        self._apply(moved)
        self.assertEqual(handler.get_image_files(), moved)
        self.assertEqual(1, handler.get_current_page(),
                         'the window left the picture it showed')
        others = [moved[1], moved[0]] + moved[2:]
        self._apply(others)
        self.assertEqual(2, handler.get_current_page(),
                         'a move of other pages that shifts the shown one '
                         'did not follow it')

    def test_a_removal_in_the_editor_redraws_the_book_it_shortened(self):
        """Removing went through set_page(1), which returns early when
        it is asked for the page that is current already - page 1, as
        often as not - so nothing was drawn or counted again and the
        window went on describing the book that had just been replaced.
        """
        listing = self._three_pages_or_more()
        handler = self.window.imagehandler
        self.assertEqual(handler.get_current_page(), 1,
                         'the book does not start where this test needs it')

        grid = self.panel._image_area._grid
        grid.select_positions([len(listing) - 1])
        self.panel._image_area._remove_pages()
        kept = len(listing) - 1

        self.assertEqual(handler.get_number_of_pages(), kept)
        self.assertTrue(self.window.get_title().endswith(' / %d' % kept),
                        'the title still counts the pages that were removed')
        # The reader stays on the page shown, the first, which the
        # removal of the last did not touch.
        self.assertEqual(self.window.statusbar.get_page_number(),
                         '1 / %d' % kept)

    def test_a_removal_keeps_the_page_on_screen_or_the_one_after_it(self):
        """A removal in the editor sent the window to the place of the
        first page taken out, wherever the reader was.  It stays on the
        picture it showed; where that went, on the page after it."""
        self._editing_from_page_3()
        listing = self._three_pages_or_more()
        self.assertGreater(len(listing), 3, 'the fixture has too few pages')
        handler = self.window.imagehandler
        area = self.panel._image_area
        area._grid.select_positions([0])
        area._remove_pages()
        self.assertEqual(2, handler.get_current_page(),
                         'the window left the picture it showed')
        self.assertEqual(listing[2], handler.get_image_files()[1])
        area._grid.select_positions([1])
        area._remove_pages()
        self.assertEqual(listing[3], handler.get_image_files()[
            handler.get_current_page() - 1],
            'the shown page went, and the window is not on the one after')

    def test_an_applied_change_is_written_when_the_book_is_left(self):
        """Apply hands the window the editor's listing, and the window
        held it against nothing: leaving the book, even with "Write
        again before closing" answered Save for good, wrote nothing."""
        self._load()
        listing = self.window.imagehandler.get_image_files()
        self.assertFalse(self.window.file_actions.has_unsaved_changes())
        self._apply(listing[1:])
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'the applied listing is not held as a change')
        self.assertTrue(self.window.file_actions.undo())
        self.assertEqual(self.window.imagehandler.get_image_files(), listing)

    def test_applying_the_book_as_it_is_is_no_change(self):
        self._load()
        self._apply(self.window.imagehandler.get_image_files())
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

    def test_an_editor_grid_left_with_no_pages_leaves_the_book_alone(self):
        """There is no page to move to, and an order with no pages is no
        change to make to the book."""
        self._load()
        count = self.window.imagehandler.get_number_of_pages()
        self._apply([])
        self.assertEqual(self.window.imagehandler.get_number_of_pages(), count)
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

    # -- Taking a change back ---------------------------------------------

    def _press(self, accelerator):
        """Press <accelerator> in the editor, as the panel hands the
        window a key nothing in it took: the editor's keys for its pages
        and its changes are the window's."""
        _parsed, keyval, state = Gtk.accelerator_parse(accelerator)
        keycode, typed = key_typed(self.window, keyval, state)
        self.window.event_handler.shortcut_key_press(
            _Controller(), typed, keycode, state)

    def _save_as_chooser(self):
        """Answer the editor with Save as; the chooser that opens."""
        self.panel.save_as()
        pump()
        return file_dialog_standing()

    def _pages(self):
        return list(self.panel._image_area.get_file_listing())

    def _load(self):
        """Load the book's pages into the editor, as opening it does."""
        self.panel.load_original_files()
        pump()

    def _first_page_removed(self):
        """Load the pages and remove the first; return them as they were
        before."""
        self._load()
        before = self._pages()
        self.panel._image_area._grid.select_only(0)
        self.panel._image_area._remove_pages()
        return before

    def _three_pages_or_more(self):
        """Load the pages and return them, once sure there are enough to
        pick some out and leave some."""
        self._load()
        listing = self._pages()
        self.assertGreater(len(listing), 2, 'the fixture has too few pages')
        return listing

    def test_control_z_takes_a_removal_back(self):
        self._load()
        before = self._pages()
        self.assertGreater(len(before), 1, 'the fixture has too few pages')
        grid = self.panel._image_area._grid
        grid.select_only(0)
        self.panel._image_area._remove_pages()
        self.assertEqual(self._pages(), before[1:])

        self._press('<Control>z')
        self.assertEqual(self._pages(), before)

    def test_the_editor_shows_an_undo_menu_that_takes_back_and_makes_again(self):
        """Undo all was named only in the page list's and the comment
        list's menus, which the editor's tab row did not show: the row has
        an Undo split button, whose face undoes at one click and whose
        arrow holds Undo all and Redo, which do what Ctrl+Z, Ctrl+Y and
        the page menu's entries do."""
        self._load()
        before = self._pages()
        self.assertEqual('editor.undo',
                         self.panel._undo_button.get_action_name())
        self.assertIs(self.panel._undo_button.get_parent(),
                      self.panel._history_button.get_parent())
        self.assertEqual(['editor.undo-all', 'editor.redo'],
                         self._popup_actions(
                             self.panel._history_button.get_menu_model()))
        grid = self.panel._image_area._grid
        for _ in range(2):
            grid.select_only(0)
            self.panel._image_area._remove_pages()
        self.assertEqual(self._pages(), before[2:])

        self.panel.activate_action('editor.undo-all', None)
        self.assertEqual(self._pages(), before)

        self.panel.activate_action('editor.redo', None)
        self.assertEqual(self._pages(), before[1:])

        self.panel._undo_button.emit('clicked')
        self.assertEqual(self._pages(), before)

    def test_undo_and_redo_are_greyed_while_they_would_do_nothing(self):
        """Undo, Undo all and Redo were never greyed, in the editor's
        row and menus or in the window's Edit menu: each offered to take
        back or make again what was not there."""
        self._load()
        window_action = self.window.uimanager.actions.get_action

        def live():
            return {name: (self.panel._actions.lookup_action(name)
                           .get_enabled(),
                           window_action(name.replace('-', '_'))
                           .get_sensitive())
                    for name in ('undo', 'undo-all', 'redo')}
        self.assertEqual({'undo': (False, False), 'undo-all': (False, False),
                          'redo': (False, False)}, live())
        grid = self.panel._image_area._grid
        grid.select_only(0)
        self.panel._image_area._remove_pages()
        self.assertEqual({'undo': (True, True), 'undo-all': (True, True),
                          'redo': (False, False)}, live())
        self._press('<Control>z')
        self.assertEqual({'undo': (False, False), 'undo-all': (False, False),
                          'redo': (True, True)}, live())

    def test_control_y_makes_an_undone_removal_again(self):
        before = self._first_page_removed()
        self._press('<Control>z')

        self._press('<Control>y')
        self.assertEqual(self._pages(), before[1:])

    def test_control_shift_z_redoes_as_control_y_does(self):
        before = self._first_page_removed()
        self._press('<Control>z')

        self._press('<Control><Shift>z')
        self.assertEqual(self._pages(), before[1:])

    def test_the_tab_row_s_buttons_keep_clear_of_its_lines(self):
        """The buttons filled the tab row's height, 1 px from the
        frame's line above them and the tabs' below, against 7 px from
        the frame's side."""
        panel = self.panel
        self.assertTrue(wait_for(lambda: panel._write_button.get_height() > 0))
        notebook = panel._notebook
        # The tabs' line is the top of the page under them.
        ok, page = notebook.get_nth_page(0).compute_bounds(notebook)
        self.assertTrue(ok)
        for button in (panel._import_button, panel._write_button):
            ok, bounds = button.compute_bounds(notebook)
            self.assertTrue(ok)
            self.assertGreaterEqual(bounds.get_y(), 4)
            self.assertGreaterEqual(
                page.get_y() - (bounds.get_y() + bounds.get_height()), 4)

    def test_a_narrow_window_folds_the_tab_row_into_the_undo_arrow(self):
        """The tab row was laid out at its own width, 722 px in English,
        however narrow the window: past the window's edge its end went
        first, Save, then Save As and Close.  Below the row's width the
        buttons fold into the Undo arrow's menu, Import first, then Save
        As, then Close; Undo and Save stay."""
        panel = self.panel
        folding = (panel._import_button, panel._save_button,
                   panel._close_button)
        notebook = panel._notebook

        def folded_at(width):
            with unittest.mock.patch.object(self.window.page_area,
                                            'get_width',
                                            return_value=width):
                panel._fit_tab_row()
            pump()
            self.assertTrue(panel._write_button.get_visible())
            self.assertTrue(panel._undo_button.get_visible())
            if any(button.get_visible() for button in folding):
                self.assertLessEqual(
                    notebook.measure(Gtk.Orientation.HORIZONTAL, -1)[0],
                    width)
            hold_open(panel._history_button.get_popover())
            panel._history_button.popup()
            pump()
            try:
                shown = self._popup_actions(
                    panel._history_button.get_popover().get_menu_model())
            finally:
                panel._history_button.popdown()
                pump()
            return ([button.get_action_name() for button in folding
                     if not button.get_visible()],
                    shown[2:])

        self.assertEqual(([], []), folded_at(10000))
        wide = notebook.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        self.assertEqual(([], []), folded_at(wide))
        import_width = panel._import_button.measure(
            Gtk.Orientation.HORIZONTAL, -1)[1]
        self.assertEqual((['editor.import'], ['editor.import']),
                         folded_at(wide - import_width))
        self.assertEqual(
            (['editor.import', 'editor.save-as', 'editor.close'],
             ['editor.import', 'editor.save-as', 'editor.close']),
            folded_at(200))
        self.assertEqual(([], []), folded_at(wide))

    def _popup_actions(self, model):
        """Every action the popup <model> addresses, in order."""
        actions = []
        for index in range(model.get_n_items()):
            action = model.get_item_attribute_value(index, 'action', None)
            if action is not None:
                actions.append(action.get_string())
            section = model.get_item_link(index, 'section')
            if section is not None:
                actions.extend(self._popup_actions(section))
        return actions

    def test_the_page_menu_names_what_the_keyboard_could_already_do(self):
        """Selecting every page, undoing and redoing were reachable only
        by Ctrl+A, Ctrl+Z and Ctrl+Y, and the editor has no menu bar to
        name them on: nothing said they were there at all."""
        self.assertEqual(
            self._popup_actions(
                self.panel._image_area._popup_menu.get_menu_model()),
            ['imagearea.rename', 'imagearea.save', 'imagearea.copy',
             'imagearea.paste', 'editor.import', 'imagearea.remove',
             'imagearea.select-all', 'editor.undo', 'editor.redo',
             'editor.undo-all'])

    def _move_by_key(self, keyval, state=Gdk.ModifierType.ALT_MASK):
        """Press <keyval> with <state> on the page grid, as its keyboard
        would, and return the order of the pages after it."""
        area = self.panel._image_area
        area._move_key(None, keyval, 0, state)
        pump()
        return [item.uid for item in area._grid.each_item()]

    def test_alt_left_and_right_move_the_selected_page_one_place(self):
        self._load()
        grid = self.panel._image_area._grid
        before = [item.uid for item in grid.each_item()]
        self.assertGreater(len(before), 2, 'the fixture has too few pages')
        grid.select_only(1)
        self.assertEqual(
            self._move_by_key(Gdk.KEY_Right),
            [before[0], before[2], before[1]] + before[3:])
        self.assertEqual(
            self._move_by_key(Gdk.KEY_Left),
            before,
            'Alt+Left does not put the page back where it was')
        self.assertEqual(
            self.window.imagehandler.get_image_files(), before,
            'the book does not take the order the grid has')

    def test_alt_down_and_up_move_the_selected_page_one_row(self):
        """A row of the grid holds as many pages as its width has room
        for: Down moves the page that many places along the book, Up back
        that many, and neither goes past the first or the last place."""
        self._load()
        area = self.panel._image_area
        grid = area._grid
        before = [item.uid for item in grid.each_item()]
        columns = 2
        self.assertGreater(len(before), columns + 1,
                           'the fixture has too few pages for two rows')
        grid.select_only(0)
        with unittest.mock.patch.object(area, '_row_length',
                                        return_value=columns):
            down = self._move_by_key(Gdk.KEY_Down)
            self.assertEqual(down.index(before[0]), columns)
            self.assertEqual(
                self._move_by_key(Gdk.KEY_Up), before,
                'Alt+Up does not put the page back where it was')
            grid.select_only(len(before) - 1)
            self.assertEqual(self._move_by_key(Gdk.KEY_Down), before,
                             'a move past the last page changes nothing')
            up = self._move_by_key(Gdk.KEY_Up)
            self.assertEqual(
                up.index(before[-1]), len(before) - 1 - columns,
                'Up from the last place moves it one row back')
            self.assertEqual(
                self.window.imagehandler.get_image_files(), up,
                'the book does not take the order the grid has')

    def test_alt_up_from_the_first_place_changes_nothing(self):
        self._load()
        area = self.panel._image_area
        before = [item.uid for item in area._grid.each_item()]
        area._grid.select_only(0)
        with unittest.mock.patch.object(area, '_row_length',
                                        return_value=2):
            self.assertEqual(self._move_by_key(Gdk.KEY_Up), before)

    def test_alt_home_and_end_move_the_selected_page_to_the_ends(self):
        self._load()
        grid = self.panel._image_area._grid
        before = [item.uid for item in grid.each_item()]
        grid.select_only(1)
        self.assertEqual(self._move_by_key(Gdk.KEY_End),
                         [before[0]] + before[2:] + [before[1]])
        self.assertEqual(self._move_by_key(Gdk.KEY_Home),
                         [before[1], before[0]] + before[2:])

    def test_ctrl_with_the_arrows_is_left_to_the_grid(self):
        """Ctrl with the arrows moved the selected pages, which took from
        the grid its own use of them: moving the focus without changing
        the selection, so that Ctrl+Space can gather pages far apart.
        Alt moves pages, as it moves covers in the library."""
        self._load()
        area = self.panel._image_area
        area._grid.select_only(1)
        before = [item.uid for item in area._grid.each_item()]
        for keyval in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up,
                       Gdk.KEY_Down, Gdk.KEY_Home, Gdk.KEY_End):
            with self.subTest(key=Gdk.keyval_name(keyval)):
                self.assertFalse(area._move_key(
                    None, keyval, 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertEqual(before, [item.uid for item in area._grid.each_item()])

    def test_alt_left_moves_later_where_rows_start_on_the_right(self):
        """In a language written from right to left the grid's rows
        start on the right, and Alt+Left goes towards their end, as it
        does among the library's covers."""
        self._load()
        grid = self.panel._image_area._grid
        before = [item.uid for item in grid.each_item()]
        grid.select_only(1)
        grid.set_direction(Gtk.TextDirection.RTL)
        try:
            self.assertEqual(
                self._move_by_key(Gdk.KEY_KP_Left),
                [before[0], before[2], before[1]] + before[3:])
        finally:
            grid.set_direction(Gtk.TextDirection.NONE)

    def test_a_move_past_an_end_changes_nothing(self):
        self._load()
        grid = self.panel._image_area._grid
        before = [item.uid for item in grid.each_item()]
        grid.select_only(0)
        self.assertEqual(self._move_by_key(Gdk.KEY_Up), before)
        self.assertEqual(self._move_by_key(Gdk.KEY_Home), before)
        grid.select_only(len(before) - 1)
        self.assertEqual(self._move_by_key(Gdk.KEY_Down), before)
        self.assertEqual(self._move_by_key(Gdk.KEY_End), before)

    def test_the_page_menu_imports_as_the_button_does(self):
        """Import is on the page grid's menu as well as on its button:
        both are the editor's one action, which asks for the files over
        the window."""
        self.assertEqual('editor.import',
                         self.panel._import_button.get_action_name())
        with unittest.mock.patch.object(edit_panel.file_dialogs,
                                        'ask') as ask:
            self.panel._image_area.activate_action('editor.import', None)
        ask.assert_called_once()
        self.assertIs(self.window, ask.call_args.args[0])

    def test_the_comment_menu_names_undo_and_redo_too(self):
        self.assertEqual(
            self._popup_actions(
                self.panel._comment_area._popup_menu.get_menu_model()),
            ['commentarea.rename', 'commentarea.remove',
             'editor.undo', 'editor.redo', 'editor.undo-all'])

    def test_the_keyboard_opens_the_page_menu(self):
        """The editor has no menu bar, and its popup was reachable with
        the pointer alone.  A GTK4 widget has no popup-menu signal, so
        the two keys that asked for one through it are heard by the
        area itself, as the library's areas hear them."""
        area = self.panel._image_area
        hold_open(area._popup_menu)
        for keyval, state in ((Gdk.KEY_Menu, Gdk.ModifierType(0)),
                              (Gdk.KEY_F10, Gdk.ModifierType.SHIFT_MASK)):
            self.assertFalse(area._popup_menu.get_visible())
            self.assertEqual(Gdk.EVENT_STOP,
                             area._key_press(None, keyval, 0, state))
            pump()
            self.assertTrue(area._popup_menu.get_visible(),
                            'the menu did not open for %s'
                            % Gdk.keyval_name(keyval))
            area._popup_menu.popdown()
            pump()

    def _page_point(self, position):
        """A point in the middle of the page at <position> of the grid, in
        the grid's own coordinates, at which the grid shows that page.  A
        slow system lays the grid out later, so the main loop is run until
        it does."""
        grid = self.panel._image_area._grid

        def middle():
            stack = [grid]
            while stack:
                widget = stack.pop()
                if (isinstance(widget, thumbnail_list._ThumbnailCell)
                        and widget.position == position):
                    ok, bounds = widget.compute_bounds(grid)
                    if not ok:
                        return None
                    return (bounds.get_x() + bounds.get_width() / 2,
                            bounds.get_y() + bounds.get_height() / 2)
                stack.extend(children(widget))
            return None

        found = []

        def shown():
            point = middle()
            if point is not None and grid.position_at(*point) == position:
                found[:] = [point]
                return True
            return False
        self.assertTrue(wait_for(shown), 'the grid does not show the page '
                        'at position %d' % position)
        return found[0]

    def _press_on_page(self, n_press, point, held=0):
        """The press of the left button at <point>, counted by the grid's
        gesture as <n_press>, with <held> keys down.  It returns the
        gesture, a mock, so that a test can ask what was done to it."""
        area = self.panel._image_area
        gesture = unittest.mock.Mock()
        gesture.get_current_event_state.return_value = held
        area._pressed_at = point
        area._pressed_on_page(gesture, n_press, *point)
        return gesture

    def _double_click_from(self, press, release, held=0):
        """The second press of a double click at <press>, and its release
        at <release>, as the raw events deliver them."""
        self._press_on_page(2, press, held)
        self.panel._image_area._double_click(*release)

    def test_the_raw_events_give_the_left_button_s_press_and_release(self):
        """Where the left button went down is kept, and where it came
        up is measured against it; any other button, any other event,
        and an event without a position leave both alone.  None of them
        is claimed, so the grid still gets them all."""
        area = self.panel._image_area

        def raw(kind, button=1, at=(5.0, 7.0), placed=True, event=True):
            happened = unittest.mock.Mock()
            happened.get_event_type.return_value = kind
            happened.button = button
            happened.get_position.return_value = (placed, *at)
            controller = unittest.mock.Mock()
            controller.get_current_event.return_value = (
                happened if event else None)
            with unittest.mock.patch.object(
                    Gdk.ButtonEvent, 'get_button',
                    lambda event: event.button), \
                    unittest.mock.patch.object(area,
                                               '_double_click') as up:
                self.assertFalse(area._raw_event(controller, None))
            return up

        press, release = (Gdk.EventType.BUTTON_PRESS,
                          Gdk.EventType.BUTTON_RELEASE)
        area._pressed_at = None
        up = raw(press, at=(5.0, 7.0))
        self.assertEqual((5.0, 7.0), area._pressed_at)
        up.assert_not_called()
        raw(release, at=(9.0, 3.0)).assert_called_once_with(9.0, 3.0)
        for name, ignored in (
                ('right button', lambda: raw(press, button=3, at=(1, 1))),
                ('right release', lambda: raw(release, button=3)),
                ('motion', lambda: raw(Gdk.EventType.MOTION_NOTIFY)),
                ('no position', lambda: raw(press, at=(1, 1),
                                            placed=False)),
                ('no event', lambda: raw(press, at=(1, 1), event=False))):
            with self.subTest(name):
                ignored().assert_not_called()
                self.assertEqual((5.0, 7.0), area._pressed_at)

    def test_a_double_click_on_a_page_shows_it_in_the_window(self):
        """A double click with the left button on a page leaves the editor
        without a question, and the window shows that page: the one the
        grid numbers as <position>, counted from 0."""
        self._load()
        x, y = self._page_point(2)
        self._double_click_from((x, y), (x, y))
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertEqual(3, self.window.imagehandler.get_current_page())

    def test_a_double_click_with_changes_keeps_them_and_asks_nothing(self):
        self._edited()
        x, y = self._page_point(0)
        self._double_click_from((x, y), (x, y))
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'the double click lost the change')
        self.assertEqual([], prompts_over(self.window))

    def test_the_focus_stays_among_the_pages_after_a_removal(self):
        """The page removed held the keyboard focus, which stayed on a
        list item no longer shown: the next Delete or arrow key went to
        the window rather than the editor."""
        self._load()
        area = self.panel._image_area
        area._grid.select_and_focus(1)
        pump()
        self.assertEqual(1, area._grid.focused_position())
        area._remove_pages()
        self.assertTrue(wait_for(lambda: area._grid.focused_position() == 1))
        self.assertTrue(self.window.panel_has_keyboard())
        self.assertEqual([1], area._grid.get_selected_positions())

    def _enter_on(self, position):
        """Focus the page at <position> and press Enter on it, as the
        grid's key controller answers it; returns what it answered."""
        area = self.panel._image_area
        area._grid.select_and_focus(position)
        # The cell that takes the focus is bound when the view is next
        # laid out, which on a slow runner comes after a pump.
        self.assertTrue(wait_for(
            lambda: area._grid.focused_position() == position))
        return area._enter_key(None, Gdk.KEY_Return, 0,
                               Gdk.ModifierType(0))

    def test_enter_on_the_focused_page_shows_it_as_a_double_click_does(self):
        """Enter on the focused page leaves the editor without a question,
        and the window shows that page: the one a double click on it
        would show."""
        self._load()
        self.assertEqual(Gdk.EVENT_STOP, self._enter_on(2))
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertEqual(3, self.window.imagehandler.get_current_page())

    def test_enter_with_changes_keeps_them_and_asks_nothing(self):
        self._edited()
        self.assertEqual(Gdk.EVENT_STOP, self._enter_on(0))
        pump()
        self.assertFalse(self.window.editor_shown())
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'Enter lost the change')
        self.assertEqual([], prompts_over(self.window))

    def test_enter_with_control_held_leaves_the_editor_open(self):
        """With CTRL, SHIFT or ALT held Enter is not the editor's: it passes
        on, and the editor stays where it is."""
        self._load()
        area = self.panel._image_area
        area._grid.select_and_focus(1)
        pump()
        self.assertEqual(Gdk.EVENT_PROPAGATE, area._enter_key(
            None, Gdk.KEY_Return, 0, Gdk.ModifierType.CONTROL_MASK))
        pump()
        self.assertTrue(self.window.editor_shown())

    def test_a_double_click_with_control_held_leaves_the_editor_open(self):
        """CTRL, SHIFT and ALT keep their meaning among the pages: a click
        with one of them is a pick, a swap or a range, not a way out."""
        self._load()
        x, y = self._page_point(1)
        self._double_click_from((x, y), (x, y),
                                held=Gdk.ModifierType.CONTROL_MASK)
        pump()
        self.assertTrue(self.window.editor_shown())

    def test_a_drag_from_a_page_does_not_leave_the_editor(self):
        """A double click whose pointer moved beyond the drag threshold
        between the press and the release is a drag, which leaves the
        editor as it was."""
        self._load()
        x, y = self._page_point(1)
        self._double_click_from((x, y), (x + 60, y + 60))
        pump()
        self.assertTrue(self.window.editor_shown())

    def test_the_second_press_alone_leaves_the_editor_open(self):
        """The editor leaves at the second release, not at the press, so a
        drag that starts with the second press still finds the editor. The
        gesture that counts the press is denied it: it claims nothing."""
        self._load()
        gesture = self._press_on_page(2, self._page_point(1))
        pump()
        self.assertTrue(self.window.editor_shown())
        gesture.set_state.assert_called_once_with(
            Gtk.EventSequenceState.DENIED)

    def test_a_single_click_on_a_page_leaves_the_editor_open(self):
        self._load()
        point = self._page_point(1)
        self._press_on_page(1, point)
        self.panel._image_area._double_click(*point)
        pump()
        self.assertTrue(self.window.editor_shown())

    def _offered(self, *positions):
        """The page actions the menu offers, opened from the keyboard
        with the pages at <positions> selected."""
        area = self.panel._image_area
        area._grid.select_positions(list(positions))
        hold_open(area._popup_menu)
        area._key_press(None, Gdk.KEY_Menu, 0, Gdk.ModifierType(0))
        pump()
        area._popup_menu.popdown()
        pump()
        return [name for name in ('rename', 'save', 'copy', 'remove')
                if area._actions.lookup_action(name).get_enabled()]

    def test_the_page_menu_offers_only_what_the_selection_allows(self):
        """Rename and Save page as did nothing over several pages, and
        Copy and Remove nothing over none."""
        self._load()
        self.assertEqual(['rename', 'save', 'copy', 'remove'],
                         self._offered(1))
        self.assertEqual(['copy', 'remove'], self._offered(0, 2))
        self.assertEqual([], self._offered())

    def test_a_page_pasted_in_is_a_page_of_the_book_and_offered_a_rename(self):
        """A picture brought in is a page of the book from the moment it
        is in, so the window's rename is offered for it as for any."""
        self._load()
        self._paste_after_the_first()
        self.assertEqual(['rename', 'save', 'copy', 'remove'], self._offered(1))

    def test_the_keyboard_opens_the_comment_menu(self):
        area = self.panel._comment_area
        hold_open(area._popup_menu)
        self.assertEqual(Gdk.EVENT_STOP,
                         area._key_press(None, Gdk.KEY_F10, 0,
                                         Gdk.ModifierType.SHIFT_MASK))
        pump()
        self.assertTrue(area._popup_menu.get_visible())
        area._popup_menu.popdown()
        pump()

    def test_the_comment_menu_offers_rename_and_remove_over_a_file(self):
        """Opened from the keyboard with no file selected, both did
        nothing."""
        self._load()
        area = self.panel._comment_area
        hold_open(area._popup_menu)
        for selected in (False, True):
            if selected:
                area._list.select_row(next(area._list.each_row()))
            area._key_press(None, Gdk.KEY_Menu, 0, Gdk.ModifierType(0))
            pump()
            area._popup_menu.popdown()
            pump()
            self.assertEqual(
                [selected] * 2,
                [area._actions.lookup_action(name).get_enabled()
                 for name in ('rename', 'remove')])

    def test_f10_on_its_own_is_left_to_gtk_in_the_editor(self):
        area = self.panel._image_area
        self.assertEqual(Gdk.EVENT_PROPAGATE,
                         area._key_press(None, Gdk.KEY_F10, 0,
                                         Gdk.ModifierType(0)))
        self.assertFalse(area._popup_menu.get_visible())

    def test_the_page_menu_offers_to_rename_a_page(self):
        self.assertIn(
            'imagearea.rename',
            self._popup_actions(
                self.panel._image_area._popup_menu.get_menu_model()))

    def _renamed_in_the_editor(self, name, response=Response.OK):
        """Load the pages, ask the editor to rename the first, and answer
        its dialog with <name> and <response>; return the grid."""
        self._load()
        grid = self.panel._image_area._grid
        self.assertTrue(grid.model.get_n_items() > 1,
                        'the fixture has too few pages')
        grid.select_only(0)

        # The offer to write the archive again is another dialog, and
        # what it asks about is not this test's business.
        with unittest.mock.patch.object(self.window.file_actions,
                                        'offer_to_save'):
            self.panel._image_area._rename_page()
            pump()

        dialogs = [window for window in Gtk.Window.list_toplevels()
                   if isinstance(window, message_dialog.MessageDialog)]
        self.assertEqual(len(dialogs), 1, 'nothing asked for a name')
        entries = [child for child in children(dialogs[0].get_content_area())
                   if isinstance(child, Gtk.Entry)]
        self.assertEqual(len(entries), 1)
        entries[0].set_text(name)
        with unittest.mock.patch.object(self.window.file_actions,
                                        'offer_to_save'):
            dialogs[0].emit('response', response)
            pump()
        return grid

    def test_a_swap_in_the_editor_shows_both_names(self):
        """Swapping a name with the page that held it renames two pages,
        and both thumbnails show the name their page has now."""
        files = self.window.file_actions
        first, second = files.page_name(1), files.page_name(2)
        grid = self._renamed_in_the_editor(second, rename_dialog.SWAP)
        self.assertEqual((second, first),
                         (files.page_name(1), files.page_name(2)))
        self.assertEqual((second, first),
                         (grid.get_item(0).tooltip, grid.get_item(1).tooltip),
                         'a thumbnail shows the name its page had')

    def test_a_replace_in_the_editor_shows_the_name_taken(self):
        """Taking the name of a page that goes: the thumbnail left shows
        the name, and the page that held it is gone from the grid."""
        files = self.window.file_actions
        pages = len(self.window.imagehandler.get_image_files())
        second = files.page_name(2)
        grid = self._renamed_in_the_editor(second, rename_dialog.REPLACE)
        self.assertEqual(pages - 1, grid.model.get_n_items())
        self.assertEqual(second, grid.get_item(0).tooltip,
                         'the thumbnail shows the name its page had')

    def test_renaming_from_the_editor_names_the_page_the_window_holds(self):
        """The editor and the window are the same book: a name given
        here is the name the page is written under either way."""
        grid = self._renamed_in_the_editor('Cover.png')
        self.assertEqual(self.window.file_actions.page_name(1), 'Cover.png')
        self.assertEqual(grid.get_item(0).tooltip, 'Cover.png',
                         'the thumbnail still shows the old name')

    def test_each_page_shows_its_file_name_under_its_thumbnail(self):
        """The name under a thumbnail is the page's file name as the book
        has it, and the tooltip holds the same whole name."""
        self._load()
        grid = self.panel._image_area._grid
        pages = self.window.imagehandler.get_image_files()
        for page, item in enumerate(grid.each_item(), 1):
            name = os.path.basename(pages[page - 1])
            self.assertEqual(item.label, name)
            self.assertEqual(item.tooltip, name)
        for _ in range(10):
            pump()
        cells = list(grid._each_cell())
        self.assertTrue(cells, 'no thumbnail is on screen to show its name')
        for cell in cells:
            self.assertTrue(cell.label.get_visible(),
                            'the name under a thumbnail is hidden')

    def test_a_long_name_is_cut_to_the_width_of_its_thumbnail(self):
        """A name longer than the thumbnail is cut where the thumbnail
        ends, not where the cell does: the whole name is in the tooltip."""
        self._load()
        image_area = self.panel._image_area
        grid = image_area._grid
        long_name = 'a-page-name-far-too-long-for-any-thumbnail-0001.png'
        self.window.file_actions.rename_page(1, long_name)
        for _ in range(10):
            pump()
        renamed = grid.get_item(0)
        cells = [cell for cell in grid._each_cell()
                 if cell.list_item is not None
                 and cell.list_item.get_item() is renamed]
        self.assertEqual(len(cells), 1, 'the renamed page is not on screen')
        shown = cells[0].label.get_text()
        number, _space, name = shown.partition('\u2002')
        self.assertEqual('1', number, 'the page has no number: ' + repr(shown))
        # Cut in the middle: pages named alike but for a number at the
        # end all read the same where the end was cut.
        start, ellipsis, end = name.partition('…')
        self.assertEqual('…', ellipsis,
                         'a name too long for its thumbnail is not cut: '
                         + repr(shown))
        self.assertTrue(start and long_name.startswith(start), repr(shown))
        self.assertTrue(end and long_name.endswith(end), repr(shown))
        self.assertIn('0001.png', end, 'the end of the name was cut')
        self.assertLessEqual(cells[0].label.get_width(),
                             image_area._thumbnail_size,
                             'the name runs past its thumbnail')
        self.assertEqual(renamed.tooltip, long_name)
        self.assertEqual('1\u2002' + long_name,
                         cells[0].get_tooltip_text())

    def test_the_page_numbers_follow_a_move(self):
        """Each page's label starts with its number in the book, which
        changes as pages before it are moved: the cells that stay on
        screen are not bound again."""
        self._load()
        grid = self.panel._image_area._grid
        for _ in range(10):
            pump()

        def numbers():
            shown = {}
            for cell in grid._each_cell():
                if cell.list_item is not None and cell.position >= 0:
                    item = cell.list_item.get_item()
                    shown[item.label] = cell.label.get_text().partition(
                        '\u2002')[0]
            return shown

        names = [item.label for item in grid.each_item()]
        self.assertEqual({name: str(number)
                          for number, name in enumerate(names, 1)},
                         numbers())
        grid.select_only(0)
        self.assertTrue(grid.move_items([0], len(names) - 1, after=True,
                                        focused=-1))
        pump()
        moved = names[1:] + names[:1]
        self.assertEqual({name: str(number)
                          for number, name in enumerate(moved, 1)},
                         numbers())

    def test_a_page_is_saved_from_the_page_menu(self):
        """The editor's menu had no Save page as, which the main
        window's has: its chooser stands over the editor, and the page
        selected is what is copied."""
        self._load()
        grid = self.panel._image_area._grid
        grid.select_only(1)
        page = grid.get_item(1).uid
        target = os.path.join(self.tmp_dir, 'saved.png')
        asked = []

        self.panel._image_area._save_page()
        pump()
        chooser = file_dialog_standing()
        asked.append(chooser.get_transient_for())
        chooser.files_chosen([target])
        pump()
        self.assertEqual([self.window], asked,
                         'the chooser is not a child of the window it is in')
        with open(page, 'rb') as original, open(target, 'rb') as saved:
            self.assertEqual(original.read(), saved.read())

    def test_a_page_not_out_of_the_archive_yet_is_saved_once_it_is(self):
        """The editor lists every page of the book, and the one selected
        may not have been extracted yet: the copy waited for nothing,
        found no file, and put up an error instead of saving it."""
        self._load()
        grid = self.panel._image_area._grid
        grid.select_only(1)
        page = grid.get_item(1).uid
        handler = self.window.filehandler
        name = handler._name_table[page]
        extractor = handler._extractor
        self.assertTrue(wait_for(lambda: extractor.is_ready(name)))
        aside = os.path.join(self.tmp_dir, 'aside')
        target = os.path.join(self.tmp_dir, 'saved.png')
        with open(page, 'rb') as original:
            expected = original.read()
        condition = handler._archive_condition

        def moved_aside():
            # Windows refuses while a thumbnail is still being read.
            try:
                os.replace(page, aside)
            except PermissionError:
                return False
            return True

        self.assertTrue(wait_for(moved_aside))
        with condition:
            extractor._extracted.discard(name)

        def extracted():
            with condition:
                os.replace(aside, page)
                extractor._extracted.add(name)
                condition.notify_all()

        landing = threading.Timer(0.2, extracted)
        landing.start()
        try:
            self.panel._image_area._save_page()
            pump()
            file_dialog_standing().files_chosen([target])
            pump()
        finally:
            landing.join()
        with open(target, 'rb') as saved:
            self.assertEqual(expected, saved.read())

    def test_a_page_imported_into_the_book_is_saved(self):
        """A picture imported into the book is no member of the
        archive, so there is nothing to fetch out of it first."""
        self._load()
        other = os.path.join(self.tmp_dir, 'other')
        os.makedirs(other)
        source = os.path.join(other, 'imported.png')
        shutil.copyfile(self._pages()[0], source)
        self.assertTrue(self.panel._image_area._files_dropped([source], 1))
        grid = self.panel._image_area._grid
        grid.select_only(1)
        page = grid.get_item(1).uid
        self.assertNotIn(page, self.window.filehandler._name_table)
        target = os.path.join(self.tmp_dir, 'saved.png')
        self.panel._image_area._save_page()
        pump()
        file_dialog_standing().files_chosen([target])
        pump()
        with open(source, 'rb') as original, open(target, 'rb') as saved:
            self.assertEqual(original.read(), saved.read())

    def test_pages_dropped_from_another_program_go_in_where_dropped(self):
        """A page dragged from another MComix's editor is a file that
        one deletes when its book closes: what is added is a copy, and
        one undo takes the whole drop back."""
        self._load()
        before = self._pages()
        other = os.path.join(self.tmp_dir, 'other')
        os.makedirs(os.path.join(other, 'a'))
        sources = [os.path.join(other, os.path.basename(before[0])),
                   os.path.join(other, 'a', os.path.basename(before[0]))]
        for source in sources:
            shutil.copyfile(before[0], source)
        junk = os.path.join(other, 'notes.bin')
        with open(junk, 'wb') as handle:
            handle.write(b'not a picture')

        self.assertTrue(self.panel._image_area._files_dropped(
            sources + [junk], 1))
        pages = self._pages()
        self.assertEqual(len(before) + 2, len(pages))
        self.assertEqual(before[:1] + before[1:], pages[:1] + pages[3:])
        copies = pages[1:3]
        self.assertEqual(2, len(set(copies)), 'one copy over the other')
        for copy in copies:
            self.assertFalse(copy.startswith(other))
        shutil.rmtree(other)
        for copy in copies:
            with open(copy, 'rb') as page, open(before[0], 'rb') as original:
                self.assertEqual(original.read(), page.read())

        self.assertTrue(self.panel.undo())
        self.assertEqual(before, self._pages())

    def test_a_dropped_picture_that_cannot_be_copied_is_left_out(self):
        """The others go in, and the one left out is named in the
        log."""
        self._load()
        before = self._pages()
        other = os.path.join(self.tmp_dir, 'other')
        os.makedirs(other)
        sources = [os.path.join(other, name) for name in ('a.png', 'b.png')]
        for source in sources:
            shutil.copyfile(before[0], source)
        keep_copy = self.window.filehandler.keep_copy

        def unreadable(path, *args, **kwargs):
            if path == sources[0]:
                raise PermissionError(errno.EACCES, 'Permission denied', path)
            return keep_copy(path, *args, **kwargs)

        with unittest.mock.patch.object(self.window.filehandler,
                                        'keep_copy', unreadable), \
                self.assertLogs('mcomix', level='WARNING') as logs:
            self.assertTrue(self.panel._image_area._files_dropped(
                sources, 1))
        pages = self._pages()
        self.assertEqual(len(before) + 1, len(pages))
        with open(pages[1], 'rb') as page, \
                open(before[0], 'rb') as original:
            self.assertEqual(original.read(), page.read())
        self.assertEqual(before, pages[:1] + pages[2:])
        self.assertTrue(any(sources[0] in line for line in logs.output),
                        logs.output)

    def test_a_drop_of_nothing_to_import_changes_nothing(self):
        self._load()
        before = self._pages()
        junk = os.path.join(self.tmp_dir, 'notes.bin')
        with open(junk, 'wb') as handle:
            handle.write(b'not a picture')
        self.assertFalse(self.panel._image_area._files_dropped([junk], 0))
        self.assertEqual(before, self._pages())
        self.assertFalse(self.panel.undo(), 'an empty change to undo')

    def test_the_copies_dropped_in_go_when_the_book_closes(self):
        source = os.path.join(self.tmp_dir, 'x.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), source)
        copy = self.window.filehandler.keep_copy(source)
        self.assertTrue(os.path.isfile(copy))
        self.window.filehandler.close_file()
        self.assertTrue(wait_for(lambda: not os.path.exists(copy)),
                        'the copy outlived its book')

    def test_a_drag_offers_the_pages_selected_or_the_one_dragged(self):
        self._load()
        pages = self._pages()
        self.assertGreater(len(pages), 2, 'the fixture has too few pages')
        handler = self.window.filehandler
        self.assertTrue(wait_for(
            lambda: all(handler.file_is_available(page) for page in pages)))
        area = self.panel._image_area
        area._grid.select_positions([0, 2])
        offered = area._files_to_drag(2)
        self.assertEqual([os.path.basename(pages[0]),
                          os.path.basename(pages[2])],
                         [os.path.basename(path) for path in offered])
        # Not the pages' own files, which a program moving them would
        # take from the book; their pictures all the same.
        for page, path in zip((pages[0], pages[2]), offered):
            self.assertNotEqual(page, path)
            with open(page, 'rb') as one, open(path, 'rb') as other:
                self.assertEqual(one.read(), other.read())
        self.assertEqual([os.path.basename(pages[1])],
                         [os.path.basename(path)
                          for path in area._files_to_drag(1)])
        # Not unpacked yet, a page has no file to copy.
        with unittest.mock.patch.object(handler, 'file_is_available',
                                        return_value=False):
            self.assertEqual([], area._files_to_drag(1))

    def _dragged_out(self, positions, moved, reordered):
        """Drag the pages at <positions> out, and end the drag as
        <moved> and <reordered> say; the files offered."""
        handler = self.window.filehandler
        pages = self._pages()
        self.assertTrue(wait_for(
            lambda: all(handler.file_is_available(page) for page in pages)))
        area = self.panel._image_area
        area._grid.select_positions(positions)
        offered = area._files_to_drag(positions[0])
        self.assertEqual(len(positions), len(offered))
        area._files_drag_ended(moved, reordered)
        return offered

    def test_pages_moved_away_leave_the_book_with_an_undo(self):
        self._load()
        before = self._pages()
        self.assertGreater(len(before), 2, 'the fixture has too few pages')
        self._dragged_out([0, 2], True, False)
        self.assertEqual([before[1]] + before[3:], self._pages())
        for page in before:
            self.assertTrue(os.path.isfile(page),
                            'a page\'s own file went with the move')
        self.assertTrue(self.panel.undo())
        self.assertEqual(before, self._pages())

    def test_a_drag_copied_from_leaves_its_copies_and_pages(self):
        """A file manager may copy a file after the drop has ended."""
        self._load()
        before = self._pages()
        offered = self._dragged_out([1], False, False)
        self.assertEqual(before, self._pages())
        for path in offered:
            self.assertTrue(os.path.isfile(path))
        self.assertFalse(self.panel.undo(), 'a change to undo')

    def test_a_reordering_drops_the_copies_it_made(self):
        self._load()
        offered = self._dragged_out([0, 1], False, True)
        for path in offered:
            self.assertFalse(os.path.exists(path))

    def _clipboard(self, value=None, gtype=None):
        """A clipboard of the test's own holding <value> as a <gtype>,
        in place of the display's: every xdist worker shares one X
        clipboard."""
        test = self

        class Clipboard:
            content = None

            def set_content(self, provider):
                self.content = provider

            def get_formats(self):
                return Gdk.ContentFormats.new_for_gtype(
                    gtype or GObject.TYPE_NONE)

            def read_value_async(self, read, priority, cancellable,
                                 callback, *data):
                test.assertEqual(Gdk.FileList, read)
                callback(self, None, *data)

            def read_texture_async(self, cancellable, callback, *data):
                callback(self, None, *data)

            def read_value_finish(self, result):
                return value

            read_texture_finish = read_value_finish

        clipboard = Clipboard()
        return clipboard, unittest.mock.patch.object(
            widgets, 'display', return_value=unittest.mock.Mock(
                get_clipboard=lambda: clipboard))

    def _copy_selected(self):
        """CTRL+C over the pages selected; the paths it put on the
        clipboard."""
        clipboard, patched = self._clipboard()
        listed = []
        made = Gdk.FileList.new_from_list

        def new_from_list(files):
            listed.append([copy.get_path() for copy in files])
            return made(files)

        # PyGObject cannot read a value back out of a provider.
        with patched, unittest.mock.patch.object(
                Gdk.FileList, 'new_from_list', new_from_list):
            self._press('<Control>c')
        self.assertTrue(clipboard.content.ref_formats().contain_gtype(
            Gdk.FileList))
        copied, = listed
        return copied

    def test_pages_copied_go_on_the_clipboard_as_files(self):
        self._load()
        pages = self._pages()
        handler = self.window.filehandler
        self.assertTrue(wait_for(
            lambda: all(handler.file_is_available(page) for page in pages)))
        self.panel._image_area._grid.select_positions([0, 2])
        copied = self._copy_selected()
        self.assertEqual([os.path.basename(pages[0]),
                          os.path.basename(pages[2])],
                         [os.path.basename(path) for path in copied])
        self.assertNotIn(pages[0], copied, 'the page\'s own file')
        self.assertEqual(pages, self._pages())

    def _paste_after_the_first(self):
        """CTRL+V with the first page selected and x.png, a file of the
        test's folder, on the clipboard; that file."""
        source = os.path.join(self.tmp_dir, 'x.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), source)
        files = Gdk.FileList.new_from_list([Gio.File.new_for_path(source)])
        area = self.panel._image_area
        area._grid.select_only(0)
        clipboard, patched = self._clipboard(files, Gdk.FileList)
        with patched:
            self.assertEqual(Gdk.EVENT_STOP, area._key_press(
                None, Gdk.KEY_v, 0, Gdk.ModifierType.CONTROL_MASK))
        return source

    def test_files_pasted_go_in_after_the_page_selected(self):
        self._load()
        before = self._pages()
        source = self._paste_after_the_first()
        pages = self._pages()
        self.assertEqual(len(before) + 1, len(pages))
        self.assertEqual(before[:1] + before[1:], pages[:1] + pages[2:])
        self.assertEqual('x.png', os.path.basename(pages[1]))
        self.assertNotEqual(source, pages[1], 'not a copy of its own')
        self.assertTrue(self.panel.undo())
        self.assertEqual(before, self._pages())

    def test_a_page_pasted_in_can_be_copied_out_again(self):
        """A page brought into the editor is a file of its own, which the
        book's handler does not list."""
        self._load()
        source = self._paste_after_the_first()
        self.panel._image_area._grid.select_only(1)
        copied, = self._copy_selected()
        self.assertEqual('x.png', os.path.basename(copied))
        with open(source, 'rb') as one, open(copied, 'rb') as other:
            self.assertEqual(one.read(), other.read())

    def test_a_picture_pasted_goes_in_at_the_end_as_a_png(self):
        """Such as a page Copy page put on the clipboard."""
        self._load()
        before = self._pages()
        texture = Gdk.Texture.new_from_filename(
            get_testfile_path('images', 'blue.png'))
        area = self.panel._image_area
        area._grid.selection.unselect_all()
        clipboard, patched = self._clipboard(texture, Gdk.Texture)
        with patched:
            area._paste()
        pages = self._pages()
        self.assertEqual(before, pages[:-1])
        with open(pages[-1], 'rb') as pasted:
            self.assertEqual(b'\x89PNG', pasted.read(4))
        self.assertEqual(texture.get_width(),
                         Gdk.Texture.new_from_filename(pages[-1]).get_width())

    def test_nothing_to_paste_changes_nothing(self):
        self._load()
        before = self._pages()
        clipboard, patched = self._clipboard('text', str)
        with patched:
            self.panel._image_area._paste()
        self.assertEqual(before, self._pages())
        self.assertFalse(self.panel.undo(), 'a change to undo')

    def test_a_copy_kept_to_offer_is_a_link_where_the_disk_allows(self):
        source = os.path.join(self.tmp_dir, 'x.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), source)
        handler = self.window.filehandler
        copy = handler.keep_copy(source, link=True)
        with open(source, 'rb') as one, open(copy, 'rb') as other:
            self.assertEqual(one.read(), other.read())
        if os.stat(source).st_dev == os.stat(os.path.dirname(copy)).st_dev:
            self.assertTrue(os.path.samefile(source, copy))
        with unittest.mock.patch('os.link', side_effect=OSError):
            copy = handler.keep_copy(source, link=True)
        self.assertFalse(os.path.samefile(source, copy))
        handler.forget_copies([copy, source])
        self.assertFalse(os.path.exists(copy))
        self.assertTrue(os.path.isfile(source), 'not a copy of its own')

    def test_a_read_only_copy_kept_to_offer_is_forgotten_on_windows(self):
        """libunrar leaves a RAR's pages read-only, and so is a link to
        one; Windows removes no read-only file, and the copy stayed in
        the temporary folder."""
        source = os.path.join(self.tmp_dir, 'x.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), source)
        os.chmod(source, 0o444)
        handler = self.window.filehandler
        copy = handler.keep_copy(source, link=True)
        with windows_refusal('unlink'), windows_refusal('remove'), \
                unittest.mock.patch('sys.platform', 'win32'):
            handler.forget_copies([copy])
        self.assertFalse(os.path.exists(os.path.dirname(copy)))

    def test_f2_asks_for_a_name_for_the_page_selected(self):
        """The key a file manager renames with, on the list that shows
        the pages: the menu's rename was the only way to reach it."""
        self._load()
        area = self.panel._image_area
        area._grid.select_only(0)
        with unittest.mock.patch.object(area, '_rename_page') as asked:
            self._press('F2')
        asked.assert_called_once_with()

    def test_a_right_click_on_a_page_picks_it_and_opens_the_menu(self):
        self._load()
        area = self.panel._image_area
        area._grid.select_only(0)
        hold_open(area._popup_menu)
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=1):
            area._button_press(None, 1, 10.0, 10.0)
        pump()
        try:
            self.assertEqual([1], area._grid.get_selected_positions())
            self.assertTrue(area._popup_menu.get_visible())
        finally:
            area._popup_menu.popdown()
            pump()

    def test_a_right_click_on_a_page_gives_it_the_keyboard_focus(self):
        """The arrow keys go on from the page with the focus, which a
        right click left on the page clicked before."""
        self._right_click_on_the_second_page()

    def test_so_it_does_in_a_window_not_active(self):
        """GTK moves the focus by itself only in the active window."""
        self._right_click_on_the_second_page(take_activation=True)

    def _right_click_on_the_second_page(self, take_activation=False):
        self.panel.load_original_files()
        self.window.present()
        pump()
        area = self.panel._image_area
        area._grid.grab_focus()
        area._grid.select_only(0)
        for _each in range(10):
            pump()
        if take_activation:
            self.assertTrue(take_activation_from(self, self.window))
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=1), \
                unittest.mock.patch.object(widgets, 'popup_at'):
            area._button_press(None, 1, 10.0, 10.0)
        for _each in range(10):
            pump()
        self.assertEqual(1, self._focused_page(area._grid))
        # GTK 4.22 reports a critical, gtk_root_get_focus on no root,
        # when a window is destroyed with the focus in a grid view's
        # cell; it does so without the right click too.
        self.window.set_focus(None)

    def _focused_page(self, grid):
        """The position of the page whose cell holds the focus."""
        cell = self.window.get_focus()
        while cell is not None and cell.get_parent() is not grid:
            cell = cell.get_parent()
        if cell is None:
            return None
        for widget in (cell, *descendants(cell)):
            if isinstance(widget, thumbnail_list._ThumbnailCell):
                return widget.position
        return None

    def test_a_right_click_on_a_page_already_picked_keeps_the_others(self):
        self._load()
        area = self.panel._image_area
        area._grid.select_all()
        hold_open(area._popup_menu)
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=1):
            area._button_press(None, 1, 10.0, 10.0)
        pump()
        try:
            self.assertEqual(list(range(area._grid.model.get_n_items())),
                             area._grid.get_selected_positions())
        finally:
            area._popup_menu.popdown()
            pump()

    def test_a_right_click_between_pages_does_nothing(self):
        self._load()
        area = self.panel._image_area
        area._grid.select_only(0)
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=-1):
            area._button_press(None, 1, 10.0, 10.0)
        pump()
        self.assertEqual([0], area._grid.get_selected_positions())
        self.assertFalse(area._popup_menu.get_visible())

    def _assert_the_key_removes_the_first_page(self, key):
        """<key> on the page list, the first page selected, takes that
        page out, and the book stays open."""
        self._load()
        before = self._pages()
        area = self.panel._image_area
        area._grid.select_only(0)
        book = self.window.filehandler.get_path_to_base()
        self._press(key)
        pump()
        self.assertEqual(before[1:], self._pages())
        self.assertEqual(book, self.window.filehandler.get_path_to_base())
        self.assertTrue(os.path.exists(book), 'the book was deleted')

    def test_the_delete_key_takes_the_selected_pages_out(self):
        self._assert_the_key_removes_the_first_page('Delete')

    @unittest.skipIf(sys.platform == 'win32',
                     'GDK on Windows gives the keypad\'s Delete as Delete')
    def test_the_keypad_delete_removes_the_page_too(self):
        self._assert_the_key_removes_the_first_page('KP_Delete')

    def test_the_editor_s_keys_follow_the_preferences(self):
        """The editor's keys for its pages and changes were its own:
        a key given Undo, Rename page or Delete in the preferences did
        nothing there, and the old one went on working.  They are the
        window's keys for the same commands now."""
        self._load()
        before = self._pages()
        manager = keybindings.keybinding_manager(self.window)
        manager.edit_accel('delete', 'r', 'Delete')
        manager.edit_accel('undo', '<Control>u', '<Control>z')
        manager.edit_accel('rename_page', 'F6', 'F2')
        area = self.panel._image_area
        area._grid.select_only(0)
        self._press('Delete')
        self.assertEqual(before, self._pages(), 'the old Delete removed')
        self._press('r')
        self.assertEqual(before[1:], self._pages())
        self._press('<Control>z')
        self.assertEqual(before[1:], self._pages(), 'the old undo undid')
        self._press('<Control>u')
        self.assertEqual(before, self._pages())
        area._grid.select_only(0)
        with unittest.mock.patch.object(area, '_rename_page') as asked:
            self._press('F2')
            asked.assert_not_called()
            self._press('F6')
        asked.assert_called_once_with()

    def _rebind(self, name, new, old):
        """Give the window's <name> the key <new> in place of <old>, and
        tell the menus, as Preferences > Keyboard shortcuts does."""
        manager = keybindings.keybinding_manager(self.window)
        manager.edit_accel(name, new, old)
        first = manager.get_bindings_for_action(name)[0]
        manager.announce_accelerator(name, Gtk.accelerator_name(*first))
        pump()

    def _menu_keys_shown(self):
        """The keys the page list's, the comment list's and the Undo
        arrow's menus show as they open, by action."""
        area = self.panel._image_area
        comments = self.panel._comment_area
        shown = {}
        for menu, opened in (
                (area._popup_menu,
                 lambda: area._button_press(None, 1, 10.0, 10.0)),
                # As the menu key opens it, the book having no comment
                # file to click on.
                (comments._popup_menu, comments._popup),
                (self.panel._history_button.get_popover(),
                 self.panel._history_button.popup)):
            if menu is not None:
                hold_open(menu)
            with unittest.mock.patch.object(area._grid, 'position_at',
                                            return_value=0):
                opened()
            pump()
            menu = (menu or self.panel._history_button.get_popover())
            try:
                for action, key in menu_keys(menu.get_menu_model()).items():
                    shown.setdefault(action, set()).add(key)
            finally:
                menu.popdown()
                pump()
        return shown

    def test_the_editor_s_menus_show_the_keys_it_answers(self):
        """The editor's menus showed no key for its commands but
        Ctrl+Z's, Ctrl+Y's and F2's in the documentation, and then
        neither the keys the preferences gave them.  They show the keys
        the window's commands have, as they open."""
        self._load()
        shown = self._menu_keys_shown()
        self.assertEqual({'imagearea.rename': {'F2'},
                          'imagearea.save': {'<Shift><Control>s'},
                          'imagearea.copy': {'<Control>c'},
                          'imagearea.paste': {'<Control>v'},
                          'imagearea.remove': {'Delete'},
                          'imagearea.select-all': {'<Control>a'},
                          'commentarea.rename': {'F2'},
                          'commentarea.remove': {'Delete'},
                          'editor.undo': {'<Control>z'},
                          'editor.redo': {'<Control>y'}},
                         {action: {Gtk.accelerator_name(
                             *Gtk.accelerator_parse(key)[1:])
                             for key in keys}
                          for action, keys in shown.items()})
        self._rebind('delete', 'r', 'Delete')
        self._rebind('redo', '<Control>u', '<Control>y')
        self._rebind('undo_all', '<Control><Alt>z', '')
        shown = self._menu_keys_shown()
        self.assertEqual({'r'}, shown['imagearea.remove'])
        self.assertEqual({'r'}, shown['commentarea.remove'])
        self.assertEqual({'<Control>u'}, shown['editor.redo'])
        self.assertEqual({'<Control><Alt>z'}, shown['editor.undo-all'])

    def test_the_undo_button_s_tooltip_names_the_undo_key(self):
        # PyGObject makes no Gtk.Tooltip to hand the signal: the handler
        # is asked as the signal would ask it.
        tooltip = unittest.mock.Mock()
        button = self.panel._undo_button
        self.assertTrue(button.get_has_tooltip())

        def asked():
            return edit_panel._undo_key_tooltip(
                button, 1, 1, False, tooltip, weakref.ref(self.window))
        self.assertTrue(asked())
        tooltip.set_text.assert_called_once_with(
            Gtk.accelerator_get_label(Gdk.KEY_z, Gdk.ModifierType.CONTROL_MASK))
        self._rebind('undo', '<Control>u', '<Control>z')
        tooltip.reset_mock()
        asked()
        tooltip.set_text.assert_called_once_with(
            Gtk.accelerator_get_label(Gdk.KEY_u, Gdk.ModifierType.CONTROL_MASK))

    def test_with_nothing_or_two_selected_there_is_nothing_to_act_on(self):
        """Removing needs a page picked out, and renaming exactly one."""
        self._load()
        before = self._pages()
        area = self.panel._image_area
        # A removal of nothing is no change: the redo of what was undone
        # before it is still there to be had.
        area._grid.select_only(0)
        area._remove_pages()
        area.activate_action('editor.undo', None)
        area._grid.unselect_all()
        area._remove_pages()
        self.assertEqual(before, self._pages())
        area.activate_action('editor.redo', None)
        self.assertEqual(before[1:], self._pages())
        area.activate_action('editor.undo', None)
        area._grid.select_all()
        with unittest.mock.patch.object(
                self.window.file_actions, 'rename_page_dialog') as asked:
            area._rename_page()
        asked.assert_not_called()

    def test_the_page_menu_selects_every_page(self):
        self._load()
        grid = self.panel._image_area._grid
        self.assertGreater(grid.model.get_n_items(), 1,
                           'the fixture has too few pages')
        grid.unselect_all()

        self.panel._image_area._select_all()
        pump()

        self.assertEqual(grid.get_selected_positions(),
                         list(range(grid.model.get_n_items())))

    def test_the_page_menu_takes_a_removal_back(self):
        before = self._first_page_removed()
        self.assertEqual(self._pages(), before[1:])

        self.panel._image_area.activate_action('editor.undo', None)

        self.assertEqual(self._pages(), before)

    def test_the_page_menu_makes_an_undone_removal_again(self):
        before = self._first_page_removed()
        self.panel._image_area.activate_action('editor.undo', None)

        self.panel._image_area.activate_action('editor.redo', None)

        self.assertEqual(self._pages(), before[1:])

    def test_the_page_menu_takes_every_change_back_at_once(self):
        """Undo all returns the pages to how the editor opened them, and
        Redo makes each change again in turn."""
        self._load()
        before = self._pages()
        grid = self.panel._image_area._grid
        for _ in range(2):
            grid.select_only(0)
            self.panel._image_area._remove_pages()
        self.assertEqual(self._pages(), before[2:])

        self.panel._image_area.activate_action('editor.undo-all',
                                                  None)

        self.assertEqual(self._pages(), before)
        self.assertFalse(self.panel.undo_all())
        self.assertTrue(self.panel.redo())
        self.assertEqual(self._pages(), before[1:])

    def _open_after_a_window_change(self):
        """Close the editor, take a page out in the main window, and open
        the editor again; return how many pages the book then has."""
        self.window.hide_editor()
        pump()
        self.window.select_page(1)
        self.window.file_actions.delete_page()
        pump()
        pages = len(self.window.imagehandler.get_image_files())
        edit_panel.open_editor(None, self.window)
        pump()
        self.panel = self.window.built_panel(edit_panel.EditPanel)
        return pages

    def test_the_window_s_undo_takes_back_the_editor_s_change(self):
        """Edit → Undo and Redo, and their keys, are not greyed under the
        editor: the editor's changes are the book's, on the one stack."""
        before = self._first_page_removed()
        self.window.uimanager.actions.get_action('undo').activate()
        self.assertEqual(before, self._pages())
        self.window.uimanager.actions.get_action('redo').activate()
        self.assertEqual(before[1:], self._pages())

    def _asked_by(self, undo_all):
        """Run <undo_all> over a change the window made before the editor
        opened, check that it asks once and takes nothing back meanwhile,
        and answer Keep them."""
        pages = self._open_after_a_window_change()
        undo_all()
        pump()
        self.assertEqual(pages, len(self.window.imagehandler.get_image_files()),
                         'Undo all took the window\'s change back unasked')
        asked = self._undo_questions()
        self.assertEqual(1, len(asked), 'Undo all did not ask once')
        asked[0].emit('response', Response.NO)
        return pages

    def test_the_window_s_undo_all_asks_as_the_editor_s_does(self):
        """Edit → Undo all under the editor is the editor's Undo all,
        which asks before taking back the window's own changes."""
        self._asked_by(
            self.window.uimanager.actions.get_action('undo_all').activate)
        pump()

    def test_undo_all_asks_before_taking_back_the_windows_changes(self):
        """Undo all takes back the main window's changes made before the
        editor opened too: it asks first, saying how many, and takes them
        back only if the reader says so."""
        pages = self._asked_by(lambda: self.assertFalse(self.panel.undo_all()))
        pump()
        self.assertTrue(self.window.file_actions.can_undo(),
                        'refusing the question took the change back')
        self.assertFalse(self.panel.undo_all())
        asked = self._undo_questions()
        self.assertEqual(1, len(asked))
        asked[0].emit('response', Response.YES)
        pump()
        self.assertEqual(pages + 1,
                         len(self.window.imagehandler.get_image_files()))
        self.assertFalse(self.window.file_actions.can_undo())
        for dialog in prompts_over(self.window):
            dialog.destroy()
        pump()

    def test_undo_all_counts_only_the_window_changes_still_there(self):
        """A change of the main window's that was undone in the editor is
        gone: Undo all over the editor's own change after it asks nothing,
        as none of the window's changes is left to take back."""
        self._open_after_a_window_change()
        self.assertTrue(self.panel.undo())
        pump()
        self._load()
        self.panel._image_area._grid.select_only(0)
        self.panel._image_area._remove_pages()
        pump()
        self.assertTrue(self.panel.undo_all())
        pump()
        self.assertEqual([], self._undo_questions(),
                         'Undo all asked about a window change already undone')
        self.assertFalse(self.window.file_actions.can_undo())

    def test_the_question_counts_what_an_earlier_editor_changed(self):
        """The changes made before the editor opened include those it
        made when it was open before, which the question called the main
        window's; and one change was "1 of the changes"."""
        self._first_page_removed()
        self.window.hide_editor()
        pump()
        edit_panel.open_editor(None, self.window)
        pump()
        self.panel = self.window.built_panel(edit_panel.EditPanel)
        self.assertFalse(self.panel.undo_all())
        pump()
        asked, = self._undo_questions()
        texts = label_texts(asked)
        self.assertIn('Undo earlier changes too?', texts)
        self.assertIn('Undo all also takes back 1 change made to the book '
                      'before the editor opened.', texts)
        asked.emit('response', Response.NO)
        pump()

    def _undo_questions(self):
        """The questions Undo all asks, shown or not yet."""
        return [dialog for dialog in prompts_over(self.window)
                if any(text.startswith('Undo all also takes back')
                       for text in label_texts(dialog))]

    def test_undoing_what_was_never_changed_is_not_an_error(self):
        self._load()
        before = self._pages()
        self.assertFalse(self.panel.undo())
        self.assertFalse(self.panel.undo_all())
        self.assertFalse(self.panel.redo())
        self.assertEqual(self._pages(), before)

    def test_a_change_after_an_undo_leaves_nothing_to_redo(self):
        """The undone change is not one the editor can arrive at any
        more: the listing went somewhere else instead."""
        self._load()
        area = self.panel._image_area
        area._grid.select_only(0)
        area._remove_pages()
        self.panel.undo()

        area._grid.select_only(1)
        area._remove_pages()
        self.assertFalse(self.panel.redo())

    def test_a_closed_editor_shows_nothing_and_keeps_its_entries(self):
        """The hidden editor's grid holds no page, so nothing is drawn
        or made for it; the entries stay, the one an undo brought back
        among them, for the next opening to show at once."""
        self._load()
        grid = self.panel._image_area._grid
        self.assertGreater(grid.store.get_n_items(), 0)
        grid.select_only(0)
        self.panel._image_area._remove_pages()
        self.panel.undo()
        pages = self._pages()
        self.window.hide_editor()
        self.assertEqual(grid.store.get_n_items(), 0)
        self.assertEqual(set(pages), set(self.panel._image_area._made))

    def test_an_undone_page_keeps_the_thumbnail_that_was_made_for_it(self):
        """A snapshot is the entries themselves, not their paths."""
        self._load()
        grid = self.panel._image_area._grid
        first = grid.get_item(0)
        grid.select_only(0)
        self.panel._image_area._remove_pages()
        self.panel.undo()
        self.assertIs(grid.get_item(0), first)

    def test_a_reordering_drag_can_be_undone(self):
        self._load()
        before = self._pages()
        self.assertGreater(len(before), 2, 'the fixture has too few pages')
        self.assertTrue(self.panel._image_area._grid.move_item(0, 2))
        self.assertNotEqual(self._pages(), before)

        self.panel.undo()
        self.assertEqual(self._pages(), before)

    def _png_copies(self, *names):
        """Copies of a PNG in the temporary folder, under <names>."""
        added = []
        for name in names:
            path = os.path.join(self.tmp_dir, name)
            with open(get_testfile_path('images', '03-PNG-RGB.png'), 'rb') \
                    as source, open(path, 'wb') as copy:
                copy.write(source.read())
            added.append(path)
        return added

    def test_an_import_is_one_change_however_many_files_it_added(self):
        self._load()
        pages = self._pages()
        added = self._png_copies('imported-1.png', 'imported-2.png')
        self.panel.import_files(added)
        self.assertEqual(self._pages(), pages + added)

        self.assertTrue(self.panel.undo())
        self.assertEqual(self._pages(), pages)

    def test_import_adds_after_the_selection_and_picks_out_what_it_added(self):
        """Import added at the end whatever was picked out, while Paste
        adds after it; and neither picked out the pages it added."""
        self._load()
        pages = self._pages()
        added = self._png_copies('imported-1.png', 'imported-2.png')
        area = self.panel._image_area
        area._grid.select_only(0)
        with unittest.mock.patch.object(
                edit_panel.file_dialogs, 'ask',
                lambda parent, kind, chosen, **options: chosen(added)):
            self.panel.ask_import()
        self.assertEqual(pages[:1] + added + pages[1:], self._pages())
        self.assertEqual(added, area.selected_paths())

    def test_delete_picks_out_the_page_that_takes_the_place(self):
        """After Delete the grid picked out the pages it had just taken
        out, which is none, so a second Delete did nothing."""
        self._load()
        area = self.panel._image_area
        pages = self._pages()
        self.assertGreater(len(pages), 3, 'the fixture has too few pages')
        area._grid.select_only(1)
        area._remove_pages()
        self.assertEqual([pages[2]], area.selected_paths())
        area._grid.select_only(len(pages) - 2)
        area._remove_pages()
        self.assertEqual([pages[-2]], area.selected_paths())

    def test_importing_nothing_is_not_a_change_to_undo(self):
        self._load()
        self.panel.import_files([os.path.join(self.tmp_dir, 'not there')])
        self.assertFalse(self.panel.undo())

    def test_a_file_import_leaves_out_says_so(self):
        """A file that is neither a picture nor a comment file was left
        out with no word."""
        self._load()
        added = self._png_copies('imported-1.png')
        others = [os.path.join(self.tmp_dir, name)
                  for name in ('notes.md', 'credits.docx')]
        for other in others:
            with open(other, 'w'):
                pass
        with unittest.mock.patch.object(self.window.osd, 'show') as shown:
            self.panel.import_files(added + others)
        shown.assert_called_once_with(
            '2 files left out: not pictures or comment files')

    def test_removing_a_comment_file_can_be_undone(self):
        area = self.panel._comment_area
        before = area.get_file_listing()
        self.assertTrue(before, 'the fixture archive has no comment file')

        area._list.select_only(0)
        area._remove_file()
        self.assertEqual(area.get_file_listing(), before[1:])

        self._press('<Control>z')
        self.assertEqual(area.get_file_listing(), before)

    def test_several_comment_files_go_at_once_and_one_undo_brings_them_back(self):
        area = self.panel._comment_area
        before = self._two_comment_files_added()

        area._list.select_only(0)
        area._list.selection.select_item(1, False)
        area._remove_file()
        self.assertEqual(area.get_file_listing(), before[2:])

        self._press('<Control>z')
        self.assertEqual(area.get_file_listing(), before)

    def test_a_comment_file_is_not_renamed_while_several_are_picked_out(self):
        area = self.panel._comment_area
        before = self._two_comment_files_added()

        area._list.select_only(0)
        area._list.selection.select_item(1, False)
        try:
            area._rename_file()
            pump()
            self.assertEqual([], prompts_over(self.window),
                             'a name was asked for several files at once')
        finally:
            for prompt in prompts_over(self.window):
                prompt.destroy()
            pump()
        self.assertEqual(area.get_file_listing(), before)

    def test_the_comment_menu_offers_remove_not_rename_over_several(self):
        self._load()
        area = self.panel._comment_area
        self._two_comment_files_added()
        hold_open(area._popup_menu)
        area._list.select_only(0)
        area._list.selection.select_item(1, False)
        area._key_press(None, Gdk.KEY_Menu, 0, Gdk.ModifierType(0))
        pump()
        area._popup_menu.popdown()
        pump()
        self.assertEqual(
            [False, True],
            [area._actions.lookup_action(name).get_enabled()
             for name in ('rename', 'remove')])

    def _two_comment_files_added(self) -> list[str]:
        """Two more comment files in the editor; the listing they make."""
        area = self.panel._comment_area
        for name in ('first.txt', 'second.txt'):
            path = os.path.join(self.tmp_dir, name)
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('a note')
        self.panel.import_files(
            [os.path.join(self.tmp_dir, name) for name in ('first.txt', 'second.txt')])
        return area.get_file_listing()

    # -- The pages picked out in the window --------------------------------

    def test_the_editor_opens_with_the_windows_pages_picked_out(self):
        """The pages the reader picked out are the ones the editor was
        opened to do something about."""
        self.window.select_page(2)
        self._load()
        listing = self.panel._image_area.get_file_listing()
        self.assertEqual(self.panel._image_area.selected_paths(),
                         [listing[1]])

    def test_closing_the_editor_picks_nothing_out_in_the_window(self):
        """A selection in the editor is only that: closing it used to
        pick the selected pages out in the window, outlined in red to be
        removed."""
        self._three_pages_or_more()
        self.panel._image_area._grid.select_positions([0, 2])
        self.window.hide_editor()
        pump()
        self.assertEqual(set(), self.window.selected_pages)

    def test_applying_picks_out_nothing_the_editor_selected(self):
        """Apply used to pick the editor's selection out in the window,
        to be removed."""
        listing = self._three_pages_or_more()
        self.panel._image_area._grid.select_positions([2])
        self._apply(list(reversed(listing)))
        self.assertEqual([], self.window.selected_page_paths())

    def test_applying_keeps_the_windows_picks_on_their_pages(self):
        """The listing is a new one, so the numbers are new too: what
        the window had picked out is carried over by its file rather
        than by where it stood, and one the editor took out is gone."""
        listing = self._three_pages_or_more()
        self.window.select_page_paths([listing[0], listing[1]])
        self.panel._image_area._grid.unselect_all()
        self._apply([listing[2], listing[0]] + listing[3:])
        self.assertEqual([listing[0]], self.window.selected_page_paths())

    # -- Which format a save writes ---------------------------------------

    def test_a_save_is_a_cbz_unless_the_reader_asks_otherwise(self):
        self.assertEqual(self.panel.save_format(),
                         (constants.ZIP, '.cbz'))

    def test_a_save_can_keep_the_format_the_book_was_opened_in(self):
        """A ZIP saved back as a ZIP keeps the extension it had, rather
        than being renamed to the one MComix would have given it."""
        prefs['save archive format'] = constants.SAVE_KEEP_FORMAT
        self.assertEqual(self.panel.save_format(),
                         (constants.ZIP, '.zip'))
        chooser = self._save_as_chooser()
        self.assertEqual(chooser.save_name, '01-ZIP-Normal.zip')
        self.assertIsNone(chooser.title,
                          'the format is the one that was opened, so '
                          'there is nothing to say about it')

    def test_a_format_that_cannot_be_written_is_still_saved_as_a_cbz(self):
        """Nothing makes an LHA out of a book."""
        prefs['save archive format'] = constants.SAVE_KEEP_FORMAT
        with unittest.mock.patch.object(self.window.filehandler,
                                        'archive_type', constants.LHA):
            self.assertEqual(self.panel.save_format(),
                             (constants.ZIP, '.cbz'))

    def test_saving_every_archive_as_a_zip_comes_first(self):
        """A tar, which MComix writes, is still saved as a ZIP, under
        the name it takes as one."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        for name, offered in (('Book.cbt', 'Book.cbz'),
                              ('Book.tar.gz', 'Book.zip')):
            with self.subTest(name), \
                    unittest.mock.patch.object(
                        self.window.filehandler, 'archive_type',
                        constants.TAR), \
                    unittest.mock.patch.object(
                        self.window.filehandler, 'get_path_to_base',
                        lambda name=name: os.path.join(self.tmp_dir, name)):
                self.assertEqual(self.panel.save_format(),
                                 (constants.ZIP, offered[-4:]))
                chooser = self._save_as_chooser()
                self.assertEqual(chooser.save_name, offered)
                self.assertEqual(chooser.title, 'Save as a ZIP archive')
                chooser.destroy()
                pump()

    def test_saving_every_archive_as_a_zip_offers_a_zip_its_own_name(self):
        """A ZIP is one already: Save as offered "Book.cbz" for
        "Book.zip", which wrote a copy of the book beside it."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        self.assertEqual(self.panel.save_format(),
                         (constants.ZIP, '.zip'))
        chooser = self._save_as_chooser()
        self.assertEqual(chooser.save_name, '01-ZIP-Normal.zip')
        self.assertIsNone(chooser.title,
                          'the book is a ZIP and stays one, so there is '
                          'nothing to say about it')

    def _tar_book(self):
        """Open a tar of the test book's pages, and the editor on it."""
        book = os.path.join(self.tmp_dir, 'Book.cbt')
        with tarfile.open(book, 'w') as tar:
            for number, name in enumerate(('02-JPG-RGB.jpg',
                                           '03-PNG-RGB.png'), 1):
                tar.add(get_testfile_path('images', name),
                        arcname='%02d.%s' % (number, name[-3:]))
        self.window.hide_editor()
        self.window.filehandler.open_file(book)
        self.wait_for_pages()
        edit_panel.open_editor(None, self.window)
        pump()
        self.panel = self.window.built_panel(edit_panel.EditPanel)
        return book

    def test_saving_every_archive_as_a_zip_replaces_the_book(self):
        """A tar saved as the ZIP Save as offers, "Book.cbz" for
        "Book.cbt", was written beside it, leaving the book twice;
        "Always a ZIP, replacing other formats" replaces it, as saving
        from the window does."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        book = self._tar_book()
        target = os.path.join(self.tmp_dir, self._save_as_chooser().save_name)
        self.assertEqual(target, os.path.join(self.tmp_dir, 'Book.cbz'))
        self.panel._pack_archive(target)
        pump()
        self.assertFalse(os.path.exists(book), 'the tar is still there')
        with zipfile.ZipFile(target) as saved:
            self.assertEqual(2, len([name for name in saved.namelist()
                                     if name.endswith(('.jpg', '.png'))]),
                             saved.namelist())
        self.assertEqual(target, self.window.filehandler.get_path_to_base())

    def test_a_zip_saved_over_a_file_there_already_leaves_the_book(self):
        """Saved as the ZIP's name where a file of that name is there
        already, Save As writes over that file, as it does anywhere: the
        tar is not replaced by it."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        book = self._tar_book()
        target = os.path.join(self.tmp_dir, 'Book.cbz')
        with open(target, 'wb') as there:
            there.write(b'another file')
        self.panel._pack_archive(target)
        pump()
        self.assertTrue(os.path.exists(book), 'the tar was replaced')
        self.assertEqual(book, self.window.filehandler.get_path_to_base())
        self.assertTrue(zipfile.is_zipfile(target))

    def test_a_zip_that_replaces_the_book_holds_the_book_as_it_stands(self):
        """The close on the way to the ZIP offered to write the window's
        own change, and writing it made a second ZIP of the tar that
        had just gone.  The ZIP holds the book's pages as they stand,
        the window's change among them, and nothing is left unwritten."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        self._tar_book()
        listing = self.window.imagehandler.get_image_files()
        self.window.file_actions.apply_listing(listing[:1])
        self.assertTrue(self.window.file_actions.has_unsaved_changes())
        target = os.path.join(self.tmp_dir, 'Book.cbz')
        self.panel._pack_archive(target)
        pump()
        self.assertEqual([], [window for window in Gtk.Window.list_toplevels()
                              if isinstance(window,
                                            message_dialog.MessageDialog)
                              and window.get_visible()])
        self.assertEqual(target, self.window.filehandler.get_path_to_base())
        self.assertEqual(1, self.window.imagehandler.get_number_of_pages())

    def test_a_saved_archive_leaves_the_window_taking_input(self):
        """The window is held insensitive while the archive is written.
        Once it is saved the editor closes, and a window still insensitive
        takes no input and greys its menus, which the reader sees as a
        freeze."""
        self._load()
        target = os.path.join(self.tmp_dir, 'Saved.cbz')
        self.assertTrue(self.panel.pack_archive(target))
        pump()
        self.assertTrue(os.path.exists(target))
        self.assertTrue(self.window.get_sensitive(),
                        'the window stayed insensitive after the save')

    def test_a_zip_saved_under_another_name_is_a_copy(self):
        """Any name but the one the book takes as a ZIP is a new file,
        as Save as always writes, and so is one of another format."""
        for chosen, name in ((constants.SAVE_ALL_AS_ZIP, 'Other.cbz'),
                             (constants.SAVE_ZIP_ONLY, 'Book.cbz')):
            with self.subTest(name):
                prefs['save archive format'] = chosen
                book = self._tar_book()
                target = os.path.join(self.tmp_dir, name)
                self.panel._pack_archive(target)
                pump()
                self.assertTrue(os.path.exists(book))
                self.assertTrue(os.path.exists(target))
                os.unlink(target)

    def test_a_zip_that_does_not_read_back_leaves_the_book(self):
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        book = self._tar_book()
        target = os.path.join(self.tmp_dir, 'Book.cbz')
        standing = len(prompts_over(self.window))
        with unittest.mock.patch.object(
                archive_packer, 'check_zip',
                side_effect=OSError(errno.EIO, 'bad CRC')):
            self.panel._pack_archive(target)
            pump()
        try:
            self.assertEqual(len(prompts_over(self.window)), standing + 1,
                             'the failure was not reported')
            self.assertTrue(os.path.exists(book))
            self.assertFalse(os.path.exists(target))
        finally:
            for dialog in prompts_over(self.window):
                dialog.destroy()
            pump()

    def test_a_format_is_only_offered_where_its_program_is_installed(self):
        """A 7z needs 7-Zip and a RAR needs rar, neither of which
        MComix installs; unrar, which is what a RAR is read with, only
        ever reads."""
        prefs['save archive format'] = constants.SAVE_KEEP_FORMAT
        for archive_type, finder, found in (
                (constants.SEVENZIP, 'szip_executable', '/usr/bin/7z'),
                (constants.RAR, 'rar_executable', '/usr/bin/rar')):
            with unittest.mock.patch.object(self.window.filehandler,
                                            'archive_type', archive_type):
                with unittest.mock.patch.object(archive_packer, finder,
                                                lambda: None):
                    self.assertEqual(self.panel.save_format(),
                                     (constants.ZIP, '.cbz'))
                with unittest.mock.patch.object(archive_packer, finder,
                                                lambda found=found: found):
                    self.assertEqual(self.panel.save_format(),
                                     (archive_type, '.zip'))

    def test_a_page_thumbnail_is_turned_as_the_page_is_shown(self):
        """The editor's thumbnails stood a page with an Exif rotation
        the way the file stores it, not the way MComix shows it."""
        path = get_testfile_path('images', 'landscape-exif-270-rotation.jpg')
        pixbuf = self.panel._image_area._generate_thumbnail(path)
        self.assertGreater(pixbuf.get_width(), pixbuf.get_height())

    def test_save_as_opens_a_chooser_saying_what_it_writes(self):
        chooser = self._save_as_chooser()
        self.assertIsNotNone(chooser)
        self.assertEqual(chooser.title, 'Save as a ZIP archive')
        self.assertEqual(['All archives', 'ZIP archives'],
                         [each.get_name() for each in chooser.filters[:2]])

    def test_save_as_offers_the_archive_under_a_name_of_its_own(self):
        chooser = self._save_as_chooser()
        self.assertEqual(chooser.save_name, '01-ZIP-Normal.cbz')

    def test_import_asks_for_images(self):
        imported = []
        with unittest.mock.patch.object(
                self.panel, 'import_files',
                lambda paths, position=None: imported.append(paths)):
            self.panel.ask_import()
            pump()
            chooser = file_dialog_standing()
            self.assertEqual('open', chooser.kind)
            # It had no title and the desktop's "Open" over a book that
            # is open already.
            self.assertEqual('Import pages and comment files', chooser.title)
            self.assertEqual('_Import', chooser.accept_label)
            self.assertEqual(
                ['All images', 'Comment files'],
                [each.get_name() for each in chooser.filters[:2]])
            # Absolute on every system: Windows reads "/a.jpg" as "\\a.jpg".
            paths = [os.path.join(self.tmp_dir, name)
                     for name in ('a.jpg', 'b.png')]
            chooser.files_chosen(paths)
        self.assertEqual([paths], imported)


    def test_import_offers_a_filter_that_shows_the_comment_files(self):
        self.panel.ask_import()
        pump()
        chooser = file_dialog_standing()
        comments = chooser.filters[1]
        chooser.files_chosen([])
        for name, wanted in (('info.txt', True), ('ComicInfo.XML', True),
                             ('01.png', False)):
            with self.subTest(name):
                info = Gio.FileInfo()
                info.set_name(name)
                info.set_display_name(name)
                self.assertEqual(wanted, comments.match(info))


class EditorOpensAtThePageTest(MComixTest):

    """The editor opened scrolled to the book's start, whatever page the
    window showed: on page 40 of 60, the reader had to find it again."""

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        # Pages of a page's proportions: the 1x1 samples make cells so
        # low that all sixty fit, and nothing is left to scroll to.
        page = os.path.join(self.tmp_dir, 'page.jpg')
        drawn_page(1, (300, 450)).save(page)
        path = os.path.join(self.tmp_dir, 'long.cbz')
        with zipfile.ZipFile(path, 'w') as book:
            for number in range(60):
                book.write(page, 'page%02d.jpg' % number)
        self.open_main_window(open_path=path)
        self.wait_for_pages()
        self.window.set_page(40)
        pump()

    def tearDown(self):
        self.window.hide_editor()
        self.close_main_window()
        super().tearDown()

    def _open(self):
        edit_panel.open_editor(None, self.window)
        pump()
        panel = self.window.built_panel(edit_panel.EditPanel)
        grid = panel._image_area._grid
        self.assertTrue(wait_for(lambda: grid.store.get_n_items() == 60))
        pump()
        return grid

    def _on_screen(self, grid, position):
        first, last = grid._positions_on_screen()
        return first <= position <= last

    def test_it_opens_at_the_page_on_screen(self):
        grid = self._open()
        self.assertTrue(wait_for(lambda: self._on_screen(grid, 39)
                                 and grid.get_vadjustment().get_value() > 0))
        self.assertTrue(wait_for(lambda: grid.focused_position() == 39))
        self.assertEqual([], grid.get_selected_positions())

    def test_it_opens_at_the_first_page_picked_out(self):
        self.window.set_page(55)
        pump()
        with unittest.mock.patch.object(
                self.window, 'selected_page_paths',
                return_value=[self.window.imagehandler.get_image_files()[49]]):
            grid = self._open()
        self.assertTrue(wait_for(lambda: self._on_screen(grid, 49)
                                 and grid.get_vadjustment().get_value() > 0))
        self.assertTrue(wait_for(lambda: grid.focused_position() == 49))
        self.assertEqual([49], grid.get_selected_positions())


class SavedArchiveContentsTest(MainWindowLaterTest):

    """What a saved archive holds besides its pages.

    An archive carries more than the pictures MComix draws and the
    comments it reads: a ComicInfo.xml, an OPF, a JSON sidecar.  The
    editor writes a new archive out of what it was given, so anything
    the file handler does not hand over is dropped the moment a book is
    saved.
    """

    def setUp(self):
        super().setUp()
        self.source = os.path.join(self.tmp_dir, 'Book.cbz')
        page = get_testfile_path('images', '03-PNG-RGB.png')
        with zipfile.ZipFile(self.source, 'w', zipfile.ZIP_DEFLATED) as book:
            for number in (1, 2, 3):
                book.write(page, 'pages/%02d.png' % number)
            book.writestr('ComicInfo.xml',
                          '<ComicInfo><Series>S</Series></ComicInfo>')
            book.writestr('metadata.json', '{"series": "S"}')
            book.writestr('info.txt', 'read me')
            book.writestr('extra/notes.md', 'notes')
            book.writestr('__MACOSX/._notes.md', 'junk')
            # Beside the page, as bsdtar and zip on macOS leave them.
            book.writestr('pages/._01.png', 'junk')
            book.writestr('._info.txt', 'junk')
        self.open_main_window(open_path=self.source)
        self.wait_for_pages()
        edit_panel.open_editor(None, self.window)
        pump()
        self.panel = self.window.built_panel(edit_panel.EditPanel)

    def test_save_in_the_row_writes_the_book_and_is_greyed_without_changes(
            self):
        """The editor's edits go into the book at once; Save, beside Save
        As…, writes them over its archive as File > Save does."""
        save = self.panel._actions.lookup_action('save')
        self.panel.load_original_files()
        pump()
        self.assertFalse(save.get_enabled(), 'Save with nothing to write')
        self.panel._image_area._grid.select_only(0)
        self.panel._image_area._remove_pages()
        pump()
        self.assertTrue(save.get_enabled(), 'a change left Save greyed')
        self.panel._write_button.emit('clicked')
        pump()
        with zipfile.ZipFile(self.source) as written:
            pages = [name for name in written.namelist()
                     if name.endswith('.png')
                     and not os.path.basename(name).startswith('._')]
        self.assertEqual(2, len(pages), written.namelist())
        self.assertFalse(save.get_enabled(), 'Save stayed up once saved')

    def test_a_save_ends_with_a_picture_imported_from_another_drive(self):
        """On Windows os.path.relpath() raises ValueError for two paths
        on different drives.  A picture imported from D: into a book
        unpacked on C: was asked for its name within the archive after
        the archive had been written, and the error left the editor on
        screen, insensitive, for good."""
        imported = os.path.join(self.tmp_dir, 'elsewhere', 'imported.png')
        os.makedirs(os.path.dirname(imported))
        shutil.copy(get_testfile_path('images', '03-PNG-RGB.png'), imported)
        if not self.panel._image_area.get_file_listing():
            self.panel.load_original_files()
            pump()
        self.panel.import_files([imported])
        pump()
        real = os.path.relpath

        def relpath(path, start=os.curdir):
            if os.path.abspath(path) == imported:
                raise ValueError("path is on mount 'D:', start on mount 'C:'")
            return real(path, start)

        with unittest.mock.patch('os.path.relpath', side_effect=relpath), \
                unittest.mock.patch.object(self.window,
                                           'hide_editor') as closed:
            self.panel._pack_archive(self.source)
            pump()
        closed.assert_called_once_with()
        with zipfile.ZipFile(self.source) as saved:
            self.assertEqual(
                len([name for name in saved.namelist()
                     if name.endswith('.png')]), 4)

    def tearDown(self):
        self.window.hide_editor()
        super().tearDown()

    def _saved(self):
        """Save the book under a new name, and say what is in it."""
        target = os.path.join(self.tmp_dir, 'Saved.cbz')
        self.panel._pack_archive(target)
        pump()
        with zipfile.ZipFile(target) as saved:
            return sorted(saved.namelist())

    def _skipped_names(self):
        """The names of the pages of the open book marked to be passed
        over, as the store has them."""
        return sorted(name for name in (
            'pages/01.png', 'pages/02.png', 'pages/03.png',
            '1 - Book.png', '2 - Book.png', '3 - Book.png')
            if page_marks.marked(self.source, name, page_marks.SKIP))

    def test_saved_over_the_open_book_a_mark_stays_on_its_page(self):
        """The pages are numbered anew by any save, and the editor's
        followed nothing: the second page was skipped until the book
        was next opened, and not after."""
        page_marks.mark(self.source, 'pages/02.png', page_marks.SKIP, True)
        self.panel._pack_archive(self.source)
        pump()
        self.assertEqual(['2 - Book.png'], self._skipped_names())
        self.assertEqual('2 - Book.png',
                         self.window.filehandler.page_member(2))
        self.assertTrue(self.window.imagehandler.is_skipped(2))

    def test_saved_over_the_open_book_it_supersedes_the_window_s_changes(
            self):
        """The book's changes are what the editor saves, and once saved
        they are the archive's: an undo after the save is a change of
        its own, which the archive does not hold."""
        actions = self.window.file_actions
        listing = self.window.imagehandler.get_image_files()
        self.assertEqual(3, len(listing), 'the book is not the fixture')
        actions.apply_listing(listing[:2])
        self.assertTrue(actions.has_unsaved_changes())
        saved = list(self.panel._image_area.get_file_listing())
        self.assertEqual(listing[:2], saved)

        self.panel._pack_archive(self.source)
        pump()

        self.assertEqual(saved, self.window.imagehandler.get_image_files())
        self.assertFalse(actions.has_unsaved_changes())
        self.assertTrue(actions.undo())
        self.assertEqual(listing,
                         self.window.imagehandler.get_image_files())
        self.assertTrue(actions.has_unsaved_changes())

    def test_saved_over_the_open_book_no_page_is_left_picked_out(self):
        """A page is selected in the editor by the click that drags it,
        and the editor handed its selection to the window when it closed
        after the save: the moved page came back outlined in red, picked
        out to be removed from the book just written."""
        area = self.panel._image_area
        if not area.get_file_listing():
            self.panel.load_original_files()
            pump()
        self.window.select_page(3)
        grid = area._grid
        grid.select_positions([0])
        area._remove_pages()
        last = len(area.get_file_listing()) - 1
        grid.select_positions([last])
        self.assertTrue(grid.move_items([last], 0, False, last))
        self.assertTrue(area.selected_paths())
        # Opened as the menu opens it, so that the save closes it.

        self.panel._pack_archive(self.source)
        pump()

        self.assertEqual(set(), self.window.selected_pages)

    def test_saved_under_another_name_the_window_keeps_its_picks(self):
        """The open book is not the one written, so what the reader had
        picked out in it stays, and the editor's selection is not added."""
        area = self.panel._image_area
        if not area.get_file_listing():
            self.panel.load_original_files()
            pump()
        self.window.select_page(2)
        area._grid.select_positions([0])
        self._saved()
        self.assertEqual({2}, self.window.selected_pages)

    def test_with_webp_pages_a_mark_follows_its_page_to_the_new_name(self):
        """Stored as a WebP, a page is called something else again: what
        is kept by its name has to find it under that one, from the
        editor and from the main window alike."""
        prefs['png pages as webp when saving'] = True
        page_marks.mark(self.source, 'pages/02.png', page_marks.SKIP, True)
        self.panel._pack_archive(self.source)
        pump()
        with zipfile.ZipFile(self.source) as saved:
            self.assertEqual(['1 - Book.webp', '2 - Book.webp',
                              '3 - Book.webp'],
                             sorted(name for name in saved.namelist()
                                    if name.endswith('.webp')))
        self.assertTrue(page_marks.marked(self.source, '2 - Book.webp',
                                          page_marks.SKIP))
        self.assertEqual('2 - Book.webp',
                         self.window.filehandler.page_member(2))
        self.assertTrue(self.window.imagehandler.is_skipped(2))

        page_marks.mark(self.source, '3 - Book.webp', page_marks.SKIP, True)
        self.assertTrue(self.window.file_actions.save_archive())
        # The book's files are still the PNGs it was unpacked to: made
        # WebPs again, its pages keep their names.
        self.assertTrue(page_marks.marked(self.source, '3 - Book.webp',
                                          page_marks.SKIP))
        self.assertEqual('3 - Book.webp',
                         self.window.filehandler.page_member(3))

    def test_saved_under_another_name_the_open_book_keeps_its_own(self):
        page_marks.mark(self.source, 'pages/02.png', page_marks.SKIP, True)
        self._saved()
        self.assertEqual(['pages/02.png'], self._skipped_names())
        self.assertEqual('pages/02.png',
                         self.window.filehandler.page_member(2))
        self.assertFalse(page_marks.any_marked(
            os.path.join(self.tmp_dir, 'Saved.cbz'), page_marks.SKIP))

    def test_saved_over_another_book_the_library_is_told(self):
        """That book's cover and size are no longer what they were."""
        with unittest.mock.patch.object(backend.LibraryBackend(),
                                        'book_rewritten') as told:
            self._saved()
        told.assert_called_once_with(
            os.path.join(self.tmp_dir, 'Saved.cbz'))

    def test_saved_with_its_date_kept_the_open_book_is_not_taken_for_changed(
            self):
        prefs['keep dates when saving'] = True
        os.utime(self.source, (1_000_000_000, 1_100_000_000))
        self.window.filehandler._archive_stamp = \
            self.window.filehandler._stamp(self.source)
        self.panel._pack_archive(self.source)
        pump()
        self.assertEqual(1_100_000_000, int(os.stat(self.source).st_mtime))
        self.assertFalse(self.window.filehandler.archive_changed_outside())
        # What was unpacked is under the old names, and is not kept.
        self.assertFalse(self.window.filehandler._pages_as_unpacked)

    def test_the_pages_are_there_under_the_names_the_editor_gives_them(self):
        self.assertEqual([name for name in self._saved()
                          if name.endswith('.png')],
                         ['1 - Saved.png', '2 - Saved.png', '3 - Saved.png'])

    def test_a_metadata_file_is_not_dropped(self):
        self.assertIn('metadata.json', self._saved())

    def test_a_carried_file_keeps_the_directory_it_was_in(self):
        self.assertIn('extra/notes.md', self._saved())

    def test_the_files_the_finder_leaves_behind_are_still_left_behind(self):
        """They are not part of the book, which is why they are left out
        of the pages as well."""
        self.assertEqual([name for name in self._saved()
                          if '__MACOSX' in name], [])

    def test_the_files_a_mac_leaves_beside_the_pages_are_no_pages(self):
        """An AppleDouble file of a zip made with zip or bsdtar on macOS
        sorted first, so page 1 was a picture that could not be read."""
        self.assertEqual(3, self.window.imagehandler.get_number_of_pages())
        self.assertEqual([name for name in self._saved()
                          if os.path.basename(name).startswith('._')], [])

    def test_a_comment_file_is_written_once_and_not_carried_as_well(self):
        self.assertEqual(self._saved().count('ComicInfo.xml'), 1)

    def test_a_comment_file_is_saved_under_the_name_it_was_given(self):
        """The name a comment is renamed to in the editor is the name
        the save writes it under, as a page's is."""
        area = self.panel._comment_area
        rows = [row.name for row in area._list.each_row()]
        self.assertIn('info.txt', rows, 'the fixture holds no comment file')
        area._list.select_only(rows.index('info.txt'))
        with unittest.mock.patch.object(
                edit_comment_area.rename_dialog, 'ask') as asked:
            area._rename_file()
        asked.call_args.kwargs['answered'](Response.OK, 'Notes.txt')

        saved = self._saved()
        self.assertIn('Notes.txt', saved)
        self.assertNotIn('info.txt', saved)


# vim: expandtab:sw=4:ts=4
