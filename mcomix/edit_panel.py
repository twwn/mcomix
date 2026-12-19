"""edit_panel.py - The archive editor: the pages and the comment files it
lists, the changes made to them and their undo, the import of files, the
save, and the buttons that do those.  The main window shows it in place of
the pages while it is open (MainWindow.show_editor()), which builds it
once and shows and hides it from then on."""

import os
from gi.repository import Gdk, Gio, GLib, Gtk
import re

from mcomix.preferences import prefs
from mcomix import archive_packer
from mcomix import file_dialogs
from mcomix import image_tools
from mcomix import log
from mcomix import edit_image_area
from mcomix import edit_comment_area
from mcomix import tools
from mcomix import widgets
from mcomix import constants
from mcomix import message_dialog
from mcomix import save_progress
from mcomix import webp_books
from mcomix.i18n import _
from mcomix.library import backend

from mcomix.dialog import Response

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main

class EditPanel(Gtk.Box, widgets.Releasable):

    """The archive editor's lists and the work done on them: reordering
    images, removing and adding images or comment files, and saving the
    result as a ZIP archive.

    The window builds one, the first time the editor opens, and keeps it:
    opened() and closed() follow each showing, and forget_book() lets go
    of what it holds of a book that has closed.
    """

    def __init__(self, window: "main.MainWindow") -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        # Over the pages, which would show through otherwise.
        self.add_css_class('background')
        self.file_handler = window.filehandler
        self._window = window
        # How many of the changes the book had before the editor opened are
        # still on the undo stack: Undo all takes those back too, and asks
        # first when there are any (undo_all()).  An undo that reaches below
        # them takes them off for good, so book_changed() lowers it.
        self._changes_before = 0

        self._image_area = edit_image_area._ImageArea(self, window)
        self._comment_area = edit_comment_area._CommentArea(self, window)

        # The buttons share the tab row: Import, which adds to the book and
        # closes nothing, at its start; Close, which only leaves the editor,
        # and Save As at its end.
        self._import_button = Gtk.Button.new_with_mnemonic(_('_Import'))
        self._import_button.set_margin_start(6)
        self._close_button = Gtk.Button.new_with_mnemonic(_('_Close'))
        self._save_button = Gtk.Button.new_with_mnemonic(_('Save _As'))
        ends = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ends.set_margin_end(6)
        # What the editor does as a whole, for its buttons, its keys and
        # both lists' menus alike: those are inside the panel, so
        # "editor.undo" names the same action wherever it is.
        self._actions = Gio.SimpleActionGroup()
        for name, done in (('import', self.ask_import),
                           ('close', self.close),
                           ('save-as', self.save_as),
                           ('undo', self.undo),
                           ('undo-all', self.undo_all),
                           ('redo', self.redo)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate',
                           lambda _action, _param, done=done: done())
            self._actions.add_action(action)
        self.insert_action_group('editor', self._actions)
        self._import_button.set_action_name('editor.import')
        self._close_button.set_action_name('editor.close')
        self._save_button.set_action_name('editor.save-as')
        # Undo, Undo all and Redo: the page list and the comment list name
        # them in their menus, but the editor showed no control that did.
        # Their keys, Ctrl+Z and Ctrl+Y, are the same actions.
        history = Gio.Menu()
        history.append(_('_Undo'), 'editor.undo')
        history.append(_('Undo a_ll'), 'editor.undo-all')
        history.append(_('_Redo'), 'editor.redo')
        self._history_button = Gtk.MenuButton(label=_('_Undo'),
                                              use_underline=True)
        self._history_button.set_menu_model(history)
        widgets.pack(ends, self._history_button, False, False, 0)
        widgets.pack(ends, self._close_button, False, False, 0)
        widgets.pack(ends, self._save_button, False, False, 0)

        notebook = Gtk.Notebook()
        widgets.set_border(notebook, 6)
        notebook.append_page(self._image_area, Gtk.Label(label=_('Images')))
        notebook.append_page(self._comment_area, Gtk.Label(label=_('Comment files')))
        notebook.set_action_widget(self._import_button, Gtk.PackType.START)
        notebook.set_action_widget(ends, Gtk.PackType.END)
        self._notebook = notebook
        widgets.pack(self, notebook, True, True, 0)

        # The keys of the editor work whichever of its two lists has the
        # focus; both lists name them in their right-click menus, which is
        # all the menu there is.  They are the notebook's rather than the
        # panel's so that a key goes to them before the panel hands what is
        # left to the window: GTK runs a widget's own controllers in an
        # order of its own, and Escape left fullscreen as well.
        shortcuts = Gtk.ShortcutController()
        for accelerator, name in (('<Control>z', 'undo'),
                                  ('<Control>y', 'redo'),
                                  ('<Control><Shift>z', 'redo'),
                                  ('Escape', 'close')):
            shortcuts.add_shortcut(Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string(accelerator),
                Gtk.NamedAction.new('editor.' + name)))
        notebook.add_controller(shortcuts)
        # The window lets a key pressed in here go by its shortcuts; what
        # the editor's lists, buttons and keys above leave comes up to the
        # panel, and is the window's after all.
        leftover = Gtk.EventControllerKey()
        leftover.connect('key-pressed', self._key_left)
        self.add_controller(leftover)

    def release(self) -> None:
        """Take the editor's actions out, once the window is closed: each
        holds a method of this panel, in C, where Python's collector
        cannot see the cycle (widgets.empty_action_group())."""
        self.insert_action_group('editor', None)
        widgets.empty_action_group(self._actions)
        # The lists refer to the panel, and the notebook holds them where
        # the collector cannot see it: out of it, the panel and its lists
        # are a cycle the collector can see.
        while self._notebook.get_n_pages():
            self._notebook.remove_page(-1)

    def _key_left(self, controller: Gtk.EventControllerKey, keyval: int,
                  keycode: int, state: Gdk.ModifierType) -> bool:
        """A key nothing in the panel took is the window's."""
        return self._window.event_handler.shortcut_key_press(
            controller, keyval, keycode, state)

    def editor_window(self) -> Gtk.Window:
        """The window the panel is in: the parent of what the editor asks,
        and the one a save holds insensitive while it writes."""
        root = self.get_root()
        assert isinstance(root, Gtk.Window), 'the editor is not in a window'
        return root

    def take_keyboard(self) -> None:
        """Put the keyboard on the page list as the editor opens.  The
        panel's keys, Escape among them, reach it only while the focus is
        inside it, so until a click on a page nothing in the editor took
        them."""
        self._image_area.take_keyboard()

    def opened(self) -> None:
        """The window shows the editor again: it starts from the page
        list, and Undo all counts the changes the book has now as the
        window's."""
        self._changes_before = self._window.file_actions.undo_count()
        self._notebook.set_current_page(0)
        self._image_area.opened()
        self._comment_area.opened()

    def closed(self) -> None:
        """The window has hidden the editor: nothing here follows the
        book, or makes thumbnails, until it opens again."""
        self._history_button.popdown()
        self._image_area.closed()
        self._comment_area.closed()

    def forget_book(self) -> None:
        """The book has closed: let go of its pages' thumbnails."""
        self._image_area.forget_book()

    def fetch(self) -> None:
        """Fill both lists from the book the editor is about."""
        self._image_area.fetch_images()
        self._comment_area.fetch_comments()
        # The pages the reader picked out in the window are the ones
        # the editor was opened to do something about, so they are
        # selected here.  Nothing goes back the other way: a
        # selection here is no reason to remove a page there.
        self._image_area.select_paths(self._window.selected_page_paths())

    def book_changed(self) -> None:
        """The book has changed in the window, or in this editor, which
        makes its changes in the window: both lists show what it holds
        now.  Each keeps what the reader had picked out, by file."""
        self._changes_before = min(self._changes_before,
                                   self._window.file_actions.undo_count())
        self._image_area.fetch_images()
        self._comment_area.fetch_comments()

    def save_format(self) -> tuple[int, str]:
        """Which format a save writes, and the extension that goes with it.

        A CBZ, as it always was, unless the reader has asked for the
        archive to come back in the format it was opened in and that is
        one MComix can write: a RAR is read with a program that cannot
        make one, a PDF is not a format a book of pages goes back into,
        and a 7z needs 7-Zip installed.  Asking for every archive to be
        saved as a ZIP comes before that, and there the extension is the
        one the book has as a ZIP: a ZIP keeps its own, so that Save as
        offers the book under its own name rather than a copy beside it.
        """
        archive_type = self.file_handler.archive_type
        source = self.file_handler.get_path_to_base() or ''
        chosen = prefs['save archive format']
        if chosen == constants.SAVE_ALL_AS_ZIP:
            return constants.ZIP, os.path.splitext(
                webp_books.zip_name(source))[1]
        if (chosen == constants.SAVE_KEEP_FORMAT
                and archive_type is not None
                and archive_packer.can_write(archive_type)):
            extension = os.path.splitext(source)[1]
            if extension:
                return archive_type, extension
        return constants.ZIP, '.cbz'

    def save_name(self, extension: str) -> str:
        """The name Save as offers for the book written with <extension>:
        its own, but for the extension.  Where the extension changes, a
        tar's double one goes as a whole, so that "Book.tar.gz" is
        offered as "Book.cbz" rather than "Book.tar.cbz"."""
        source = os.path.basename(self.file_handler.get_path_to_base() or '')
        stem, own = os.path.splitext(source)
        if extension != own:
            stem = os.path.splitext(webp_books.zip_name(source))[0]
        return stem + extension

    def keeps_format(self, archive_type: int) -> bool:
        """Whether a save as <archive_type> writes the book in the format
        it was opened in because the reader asked for that format: the
        one it has, or a ZIP for every book where it is a ZIP already."""
        opened = self.file_handler.archive_type
        chosen = prefs['save archive format']
        if chosen == constants.SAVE_KEEP_FORMAT:
            return archive_type == opened
        return chosen == constants.SAVE_ALL_AS_ZIP \
            and opened in (constants.ZIP, constants.ZIP_EXTERNAL)

    def _replaces_book(self, archive_path: str) -> bool:
        """Whether a save at <archive_path> takes the book's place.

        Where every archive is saved as a ZIP, "replacing other formats",
        a RAR, 7z or tar saved under the name it takes as a ZIP - the one
        Save as offers - replaces it, as saving from the window does
        (FileActions.save_archive()): it used to be written beside it,
        and the book was there twice.  Under any other name, or over a
        file there already, it is a new file, as Save as always writes.
        """
        book = self.file_handler.get_path_to_base()
        if book is None or prefs['save archive format'] \
                != constants.SAVE_ALL_AS_ZIP \
                or self.file_handler.archive_type in (
                    constants.ZIP, constants.ZIP_EXTERNAL) \
                or self._window.file_actions.writeable_archive_type() \
                != constants.ZIP:
            return False
        own = os.path.normcase(os.path.abspath(webp_books.zip_name(book)))
        return os.path.normcase(os.path.abspath(archive_path)) == own \
            and not os.path.lexists(archive_path)

    def pack_archive(self, archive_path: str) -> bool:
        """Write the chosen files out as an archive at <archive_path>;
        whether it was saved, which is what lets the editor go."""
        window = self.editor_window()
        window.set_sensitive(False)
        self._window.cursor_handler.set_busy(True)

        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)

        # The book holds the pages and comments the archive is written
        # with, as the editor shows them: the window is where they are
        # changed.  A new archive written without what the archive had
        # besides them is not the archive that was opened: it has lost
        # its metadata.
        images = self._window.imagehandler.get_image_files()
        comments = self._window.file_actions.comment_paths()
        # The packer reads each file's size before it writes it, so a
        # page or a comment still inside the archive it came from would
        # raise FileNotFoundError and lose the save.
        self.file_handler.wait_for_files(images + comments)
        carried_files = self.file_handler.get_other_files()
        replaces = self._replaces_book(archive_path)
        # The archive may be the one being written over.
        self.file_handler.release_archive()

        saved = over_book = False
        try:
            written = archive_packer.write_archive(
                archive_path,
                images,
                comments,
                carried_files=carried_files,
                archive_type=self.save_format()[0],
                permissions_from=self.file_handler.get_path_to_base()
                if self.file_handler.archive_type is not None else None,
                # A page or a comment file renamed in the book is renamed in
                # whatever the editor writes as well: the two are the same.
                page_names=self._window.file_actions.page_names(),
                comment_names=self._window.file_actions.comment_names(),
                waiting=save_progress.waiting(self.editor_window(), archive_path,
                                              also=(self._window,)),
                webp_pages=prefs['png pages as webp when saving'])
            book = self.file_handler.get_path_to_base()
            replaces = replaces and book is not None
            over_book = (not replaces
                         and self.file_handler.archive_type is not None
                         and book is not None and os.path.exists(book)
                         and os.path.samefile(book, archive_path))
            if replaces:
                # The book goes for good once the ZIP takes its place,
                # so the ZIP is read back first.
                try:
                    archive_packer.check_zip(archive_path, written.values())
                except OSError:
                    tools.remove_file(archive_path)
                    raise
            saved = True
            if replaces:
                assert book is not None
                self._window.file_actions.replaced_by_zip(
                    book, archive_path, written)
            elif over_book and book is not None:
                # Written over the book that is open: its pages are
                # called something else now, and what is kept by their
                # names follows them, as it does when the window writes
                # the book back.  Written anywhere else it is another
                # book, which starts with nothing kept for it.  What
                # the window still had to write is superseded by this.
                self._window.file_actions.book_written(book, written,
                                                       images)
            else:
                # Perhaps written over a book of the library.
                backend.LibraryBackend().book_rewritten(archive_path)
        except archive_packer.Cancelled:
            # Stopped by the reader, who goes on editing: nothing went
            # wrong to tell them about.
            window.set_sensitive(True)
            return False
        except OSError as error:
            log.error(_('! Could not save the archive %(archivefile)s: '
                        '%(error)s'),
                      {'archivefile': archive_path, 'error': error})
        finally:
            self._window.cursor_handler.set_busy(False)

        if saved:
            # The window was made insensitive for the write, and is the
            # reader's again: the editor is about to close, and a window
            # left insensitive takes no input and greys its menus.
            window.set_sensitive(True)
            # Written over the open book, nothing the window had picked
            # out is one of its pages any longer.
            if replaces or over_book:
                self._window.select_page_paths(())
            return True

        dialog = message_dialog.MessageDialog(
            self._window, buttons=Gtk.ButtonsType.CLOSE)
        dialog.set_text(
            _("The new archive could not be saved!"),
            _("The original files have not been removed."))
        dialog.run_async(lambda response: window.set_sensitive(True))
        return False

    # -- Taking a change back ---------------------------------------------

    # The changes the editor makes are the book's, so the book's undo takes
    # them back, and the lists are shown again from the book.

    def undo(self) -> bool:
        """Take back the last change made to the book."""
        return self._window.file_actions.undo()

    def undo_all(self) -> bool:
        """Take back every change made to the book since it was opened.

        Those include the changes the main window made before the editor
        opened, so when there are any the reader is asked first, and the
        changes are taken back only if they say so.  False when nothing was
        taken back here and now: nothing to undo, or the question is still
        open."""
        # Lowered here too, for a change that reached the stack without
        # passing book_changed().
        before = min(self._changes_before,
                     self._window.file_actions.undo_count())
        if before == 0:
            return self._window.file_actions.undo_all()
        dialog = message_dialog.MessageDialog(
            self.editor_window(), modal=True, buttons=Gtk.ButtonsType.NONE)
        dialog.set_text(
            _('Undo all'),
            _('Undo all also takes back %d of the changes the main window made '
              'before the editor opened.') % before)
        dialog.add_confirmation_buttons(_('_Keep them'), Response.NO,
                                        _('Undo a_ll'), Response.YES)
        dialog.run_async(self._undo_all_answered)
        return False

    def _undo_all_answered(self, response: int) -> None:
        """Take back every change to the book, as the reader asked."""
        if response == Response.YES:
            self._window.file_actions.undo_all()

    def redo(self) -> bool:
        """Make the last change taken back again."""
        return self._window.file_actions.redo()

    # -- Adding files -----------------------------------------------------

    @staticmethod
    def _importable(paths: list[str]) -> tuple[list[str], list[str]]:
        """The images among <paths>, and the comment files."""
        # The extensions are read as text, not as a pattern: see
        # FileHandler.update_comment_extensions().
        comment_re = re.compile(
            r'\.' + tools.fixed_strings_regex(prefs['comment extensions'])
            + r'\s*$', re.I)

        images = [path for path in paths if image_tools.is_image_file(path)]
        comments = [path for path in paths
                    if path not in images and os.path.isfile(path)
                    and comment_re.search(path)]
        return images, comments

    def import_files(self, paths: list[str],
                     position: int | None = None) -> bool:
        """Add the chosen <paths> to the book, the images at the end or
        before the page at <position>; whether any was added.

        One change to the book however many files were chosen, so that a
        single undo takes the whole import back.
        """
        images, comments = self._importable(paths)
        if not self._window.file_actions.add_files(images, position, comments):
            return False
        self.book_changed()
        return True

    def import_dropped(self, paths: list[str], position: int) -> bool:
        """Add copies of the files dropped from another program, the
        images before the page at <position>; whether any was added.

        Copies, kept with the book (FileHandler.keep_copy()): a page
        dragged from another MComix is a file that one deletes when its
        book closes.  A file that cannot be copied is left out.
        """
        images, comments = self._importable(paths)
        copies = []
        for path in images + comments:
            try:
                copies.append(self._window.filehandler.keep_copy(path))
            except OSError:
                log.warning(_('! Could not read %s'), path)
        return self.import_files(copies, position)

    def import_kept(self, paths: list[str], position: int) -> bool:
        """Add files the book keeps already (FileHandler.kept_path()),
        the images before the page at <position>; whether any was
        added."""
        return self.import_files(paths, position)

    def ask_import(self) -> None:
        """Ask for files to add to the archive, over the editor."""
        # The comment files have a filter of their own: the dialog
        # takes them as it takes images (_importable()), but the
        # chooser held only image filters, and so no way to pick one.
        comments = Gtk.FileFilter(name=_('Comment files'))
        file_dialogs.add_extensions(comments,
                                    prefs['comment extensions'])
        filters = file_dialogs.format_filters(images=True)
        file_dialogs.ask(self.editor_window(), file_dialogs.OPEN,
                         self.import_files,
                         filters=filters[:1] + [comments] + filters[1:])

    def load_original_files(self) -> bool:
        """Fill the lists from the book, with the buttons that act on them
        held insensitive until it is done.  Runs from the idle queue, where
        the panel may have been hidden already: then there is nothing to
        fill."""
        if not self.get_visible():
            return False
        widgets.simple_action(self._actions, 'save-as').set_enabled(False)
        widgets.simple_action(self._actions, 'import').set_enabled(False)
        self._window.cursor_handler.set_busy(True)
        try:
            self.fetch()
        finally:
            # The cursor belongs to the main window: whatever gets out of the
            # call above, the program must not be left pointing at a wait
            # cursor over an editor that can neither save nor import.
            self._window.cursor_handler.set_busy(False)
            widgets.simple_action(self._actions, 'save-as').set_enabled(True)
            widgets.simple_action(self._actions, 'import').set_enabled(True)
        return False

    def save_as(self) -> None:
        """Ask where to save the pages and comment files as an archive."""
        # There is an archive to save under another name whenever the
        # editor is shown at all.
        src_path = self.file_handler.get_path_to_base() or ''
        archive_type, extension = self.save_format()

        # The title says what a save writes whatever was opened.  It is left
        # plain only where the reader has asked for a format and the book is
        # in it already: there it says nothing that the name does not.  The
        # desktop's dialog has no room for a note of MComix' own.
        file_dialogs.ask(
            self.editor_window(), file_dialogs.SAVE,
            lambda paths: self._pack_archive(paths[0]),
            title=(None if self.keeps_format(archive_type)
                   else _('Save as a ZIP archive')),
            folder=os.path.dirname(src_path),
            name=self.save_name(extension),
            filters=file_dialogs.format_filters(archives=True))

    def _pack_archive(self, archive_path: str) -> None:
        """Write the chosen files out as an archive at <archive_path>, and
        hide the editor if that saved them."""
        if self.pack_archive(archive_path):
            self.close()

    def close(self) -> None:
        """Close and Escape: the editor goes.  Its changes are the book's
        already, so nothing is lost: the book keeps them until it is
        written or closed.  A question left open when the book went is
        answered for nothing: the editor is hidden already."""
        self._window.hide_editor()


def open_editor(action: Gio.SimpleAction, window: "main.MainWindow") -> None:
    """Edit archive: the open book's pages and comment files take the pages'
    place in the window until the editor is closed, saved, or the book
    closes.  Asked for while it is shown already, it closes the editor as
    Close does, so that Edit archive, CTRL+E, toggles it."""
    if window.editor_shown():
        window.hide_editor()
        return
    panel = window.show_editor()
    # From the idle queue, so that the window shows the editor before the
    # pages are read into it.
    GLib.idle_add(panel.load_original_files)


def ask_before_closing(parent: "main.MainWindow", *,
                       closing: "Callable[[], None]",
                       keeping: "Callable[[], None]") -> None:
    """Ask whether to close a book the archive editor is holding work in.

    The caller has found that the book holds changes no archive holds
    (FileActions.edits_pending()).  <closing> runs
    when the reader lets the book go, <keeping> when they would rather go
    on editing, and the close is then off: this is the one question on the
    way out that can stop it, because what the editor holds cannot be
    written from anywhere else once the book has gone.
    """
    dialog = message_dialog.MessageDialog(
        parent, modal=True, buttons=Gtk.ButtonsType.NONE)
    dialog.set_text(
        _('Close the book with changes that are not saved?'),
        _('The book has changes that no archive holds. They go with the '
          'book.'))
    # A confirmation defaults to the answer that changes nothing, and the
    # one that throws the editor's work away is drawn as what it is.
    dialog.add_confirmation_buttons(_('_Go on editing'), Response.NO,
                                    _('_Close the book'), Response.YES)
    dialog.run_async(
        lambda response: closing() if response == Response.YES else keeping())


# vim: expandtab:sw=4:ts=4
