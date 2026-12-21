"""edit_panel.py - The archive editor: the pages and the comment files it
lists, the changes made to them and their undo, the import of files, the
save, and the buttons that do those.  The main window shows it in place of
the pages while it is open (MainWindow.show_editor()), which builds it
once and shows and hides it from then on, as it does each of its
page_panel.PagePanel."""

import os
from gi.repository import Gio, GLib, Gtk
import re
import weakref

from mcomix.preferences import prefs
from mcomix import archive_packer
from mcomix import file_dialogs
from mcomix import image_tools
from mcomix import log
from mcomix import edit_image_area
from mcomix import edit_comment_area
from mcomix import edit_menus
from mcomix import column_list
from mcomix import page_panel
from mcomix import tools
from mcomix import widgets
from mcomix import constants
from mcomix import message_dialog
from mcomix import webp_books
from mcomix import i18n
from mcomix.i18n import _, pgettext

from mcomix.dialog import Response

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main

def _undo_key_tooltip(_button: Gtk.Button, _x: int, _y: int, _keyboard: bool,
                      tooltip: Gtk.Tooltip,
                      window: "weakref.ref[main.MainWindow]") -> bool:
    """Name the key Undo has now, as the Undo button's tooltip; no
    tooltip while it has none."""
    alive = window()
    key = column_list.accelerator_label(
        (alive.uimanager.menu_key('undo') if alive is not None else None)
        or '')
    if not key:
        return False
    tooltip.set_text(key)
    return True


def _history_menu(button: Gtk.MenuButton,
                  panel: "weakref.ref[EditPanel]") -> None:
    """Build the Undo arrow's menu as it opens, with the keys Undo all
    and Redo have now, and the tab row's buttons folded into it."""
    alive = panel()
    popover = button.get_popover()
    # The popover the button made of its first model takes the new one:
    # Gtk.MenuButton.set_menu_model() would make a popover each time.
    if alive is not None and isinstance(popover, Gtk.PopoverMenu):
        menu = Gio.Menu()
        menu.append_section(None, edit_menus.history(alive._window,
                                                     undo=False))
        folded = Gio.Menu()
        for folding in alive._folding:
            if not folding.get_visible():
                folded.append(folding.get_label(),
                              folding.get_action_name())
        if folded.get_n_items():
            menu.append_section(None, folded)
        popover.set_menu_model(menu)


class EditPanel(page_panel.PagePanel):

    """The archive editor's lists and the work done on them: reordering
    images, removing and adding images or comment files, and saving the
    result, in the format the preference 'save archive format' names
    or as a ZIP through Save as.

    The window builds one, the first time the editor opens, and keeps it:
    opened() and closed() follow each showing, and forget_book() lets go
    of what it holds of a book that has closed.
    """

    #: What waits while the editor has the pages' place: what acts on
    #: the page out of sight (page_panel.COVERED_GREYS), zooming it, and
    #: what renames or rewrites the archive under the editor's unsaved
    #: changes - Rename archive and Free up space, which the File menu
    #: leaves out while disabled.  Their keys wait too
    #: (waits below).  What is about the book being edited stays: its
    #: Properties and comments, Open with, Open containing folder, and
    #: Save, which writes the editor's changes.  So does the window's
    #: undo: the editor's changes are the book's, on the one stack.
    toggled_by = 'edit_archive'

    greys = page_panel.COVERED_GREYS | frozenset((
        'zoom_in', 'zoom_out', 'zoom_original', 'rename_book',
        'store_webp', 'shrink_pages', 'repack_book', 'menu_free_space'))

    #: The key actions that do nothing while the editor has the pages'
    #: place: those of the greyed entries, and the keys that turn and
    #: scroll the page on screen (page_panel.COVERED_WAITS), but for those
    #: take_action() answers in the editor.  The window's undo keys do not
    #: wait: they take back the editor's changes, which are the book's.
    waits = page_panel.COVERED_WAITS | page_panel.keys_of(greys)

    def __init__(self, window: "main.MainWindow") -> None:
        super().__init__(window)
        self.file_handler = window.filehandler
        # How many of the changes the book had before the editor opened are
        # still on the undo stack: Undo all takes those back too, and asks
        # first when there are any (undo_all()).  An undo that reaches below
        # them takes them off for good, so book_changed() lowers it.
        self._changes_before = 0

        self._image_area = edit_image_area._ImageArea(self, window)
        self._comment_area = edit_comment_area._CommentArea(window)

        # The buttons share the tab row: Import, which adds to the book and
        # closes nothing, at its start; Close, which only leaves the editor,
        # and Save As at its end.  The row is on screen at once, so its
        # labels have a context of their own: each language picks letters
        # none of the others in the row takes.  Import and Save As open a
        # dialog first, and say so with an ellipsis.
        self._import_button = Gtk.Button.new_with_mnemonic(
            pgettext('archive editor', '_Import…'))
        self._import_button.set_margin_start(6)
        # Room above and below, as at the side: filling the row's
        # height, the buttons met the frame's line above them and the
        # tabs' below.
        self._import_button.set_margin_top(4)
        self._import_button.set_margin_bottom(4)
        self._close_button = Gtk.Button.new_with_mnemonic(
            pgettext('archive editor', '_Close'))
        self._save_button = Gtk.Button.new_with_mnemonic(
            pgettext('archive editor', 'Save _as…'))
        # Writes the book as File > Save does, over its own archive: the
        # editor's edits are in the book at once, and this is what keeps
        # them.  Greyed while there is nothing to write.
        self._write_button = Gtk.Button.new_with_mnemonic(
            pgettext('archive editor', '_Save'))
        self._write_button.add_css_class('suggested-action')
        ends = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ends.set_margin_end(6)
        ends.set_margin_top(4)
        ends.set_margin_bottom(4)
        # What the editor does as a whole, for its buttons, its keys and
        # both lists' menus alike: those are inside the panel, so
        # "editor.undo" names the same action wherever it is.
        self._actions = Gio.SimpleActionGroup()
        for name, done in (('import', self.ask_import),
                           ('close', self.close),
                           ('save-as', self.save_as),
                           ('save', self._save),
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
        self._write_button.set_action_name('editor.save')
        # Undo, Undo all and Redo: the page list and the comment list name
        # them in their menus, but the editor showed no control that did.
        # Their keys are the window's Undo, Undo all and Redo.  A split
        # button: its face undoes at one click, as the Undo key does, and
        # the arrow joined to it holds the other two.  The face's tooltip
        # and the arrow's menu show the keys the commands have when they
        # are asked for, after the preferences may have changed them.
        self._undo_button = Gtk.Button.new_with_mnemonic(
            pgettext('archive editor', '_Undo'))
        self._undo_button.set_action_name('editor.undo')
        self._undo_button.set_has_tooltip(True)
        self._undo_button.connect('query-tooltip', _undo_key_tooltip,
                                  weakref.ref(window))
        self._history_button = Gtk.MenuButton(
            icon_name='pan-down-symbolic',
            menu_model=edit_menus.history(window, undo=False))
        self._history_button.set_create_popup_func(_history_menu,
                                                   weakref.ref(self))
        split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        split.add_css_class('linked')
        split.append(self._undo_button)
        split.append(self._history_button)
        widgets.pack(ends, split, False, False, 0)
        widgets.pack(ends, self._close_button, False, False, 0)
        widgets.pack(ends, self._save_button, False, False, 0)
        widgets.pack(ends, self._write_button, False, False, 0)

        notebook = Gtk.Notebook()
        widgets.set_border(notebook, 6)
        # What the reader calls them everywhere else.
        notebook.append_page(self._image_area, Gtk.Label(
            label=pgettext('archive editor', 'Pages')))
        notebook.append_page(self._comment_area, Gtk.Label(label=_('Comment files')))
        notebook.set_action_widget(self._import_button, Gtk.PackType.START)
        notebook.set_action_widget(ends, Gtk.PackType.END)
        self._notebook = notebook
        widgets.pack(self, notebook, True, True, 0)
        #: The tab row's buttons that fold into the Undo arrow's menu, in
        #: the order they go, where the pages are narrower than the row
        #: (_fit_tab_row()).  Undo and Save stay: the row was laid out at
        #: its width all the same, and its end, Save first, went past
        #: the window's edge.
        self._folding = (self._import_button, self._save_button,
                         self._close_button)
        #: The width each of them gave the row back as it folded.
        self._widths: dict[Gtk.Widget, int] = {}
        self._resized = 0

        # The keys of the editor work whichever of its two lists has the
        # focus; both lists name them in their right-click menus, which is
        # all the menu there is.  They are the notebook's rather than the
        # panel's so that a key goes to them before the panel hands what is
        # left to the window: GTK runs a widget's own controllers in an
        # order of its own, and Escape left fullscreen as well.
        # Undo, Undo all and Redo are not among them: the window's keys
        # for them reach the editor's changes, which are the book's, and
        # follow a key given them in the preferences.
        shortcuts = Gtk.ShortcutController()
        shortcuts.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string('Escape'),
            Gtk.NamedAction.new('editor.close')))
        notebook.add_controller(shortcuts)

    def release(self) -> None:
        """Take the editor's actions out, once the window is closed: each
        holds a method of this panel, in C, where Python's collector
        cannot see the cycle (widgets.empty_action_group())."""
        if self._resized:
            self._window.page_area.disconnect(self._resized)
            self._resized = 0
        self.insert_action_group('editor', None)
        widgets.empty_action_group(self._actions)
        # The lists refer to the panel, and the notebook holds them where
        # the collector cannot see it: out of it, the panel and its lists
        # are a cycle the collector can see.
        while self._notebook.get_n_pages():
            self._notebook.remove_page(-1)

    def _save(self) -> None:
        """Save: write the book over its archive, as File > Save does."""
        self._window.file_actions.save_book()

    def unwritten_changed(self) -> None:
        """Grey Save unless the book has changes its archive does not
        hold and can be written back to take them; and Undo and Undo all
        while nothing can be taken back, Redo while nothing taken back
        can be made again."""
        files = self._window.file_actions
        for name, enabled in (('save', files.has_unsaved_changes()),
                              ('undo', files.can_undo()),
                              ('undo-all', files.can_undo()),
                              ('redo', files.can_redo())):
            action = self._actions.lookup_action(name)
            assert isinstance(action, Gio.SimpleAction)
            action.set_enabled(enabled)

    def take_action(self, action: str | None) -> bool:
        """The window's keys for renaming, deleting, copying and saving
        the page on screen do the same to what is selected in the list on
        show: F2, Delete, CTRL+C and CTRL+SHIFT+S, or whatever keys the
        preferences give those commands."""
        area = self._notebook.get_nth_page(self._notebook.get_current_page())
        if isinstance(area, (edit_image_area._ImageArea,
                             edit_comment_area._CommentArea)):
            return area.answer_key(action)
        return False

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
        self.unwritten_changed()
        self._notebook.set_current_page(0)
        self._image_area.opened()
        self._comment_area.opened()
        self._resized = self._window.page_area.connect(
            'resized', self._fit_tab_row)
        self._fit_tab_row()

    def _fit_tab_row(self, *args: object) -> None:
        """Fold the tab row's buttons into the Undo arrow's menu, Import
        first, until the row is as narrow as the pages, and unfold them
        where they fit again.  A panel over the pages is laid out at its
        own width however narrow the window is."""
        room = self._window.page_area.get_width()
        if room <= 0:
            return

        def least() -> int:
            return self._notebook.measure(Gtk.Orientation.HORIZONTAL, -1)[0]

        # The last folded first, while the row would still fit.
        for button in reversed(self._folding):
            if not button.get_visible():
                if least() + self._widths.get(button, 0) > room:
                    break
                button.set_visible(True)
        for button in self._folding:
            if least() <= room:
                break
            if button.get_visible():
                before = least()
                button.set_visible(False)
                self._widths[button] = before - least()

    def closed(self) -> None:
        """The window has hidden the editor: nothing here follows the
        book, or makes thumbnails, until it opens again."""
        if self._resized:
            self._window.page_area.disconnect(self._resized)
            self._resized = 0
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
        # It opens where the reader is: at the first of those pages, or
        # else at the page on screen, rather than at the book's start.
        self._image_area.show_from(
            self._window.imagehandler.get_current_page() - 1)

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

    def pack_archive(self, archive_path: str) -> bool:
        """Write the book out as an archive at <archive_path>, in the
        format save_format() says (FileActions.write_book()); whether it
        was saved, which is what lets the editor go."""
        files = self._window.file_actions
        # Written over the open book, nothing the window had picked out
        # is one of its pages any longer.
        unpicks = files.takes_book_place(archive_path)
        # The window takes no input while the book is written.
        self._window.set_sensitive(False)
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        try:
            saved = files.write_book(archive_path, self.save_format()[0])
        finally:
            self._window.set_sensitive(True)
        if saved and unpicks:
            self._window.select_page_paths(())
        return saved

    # -- Taking a change back ---------------------------------------------

    # The changes the editor makes are the book's, so the book's undo takes
    # them back, and the lists are shown again from the book.

    def undo(self) -> bool:
        """Take back the last change made to the book."""
        return self._window.file_actions.undo()

    def undo_all(self) -> bool:
        """Take back every change made to the book since it was opened.

        Those include the changes made before the editor opened, in the
        main window or in the editor open before, so when there are any
        the reader is asked first, and the changes are taken back only if
        they say so.  False when nothing was
        taken back here and now: nothing to undo, or the question is still
        open."""
        # Lowered here too, for a change that reached the stack without
        # passing book_changed().
        before = min(self._changes_before,
                     self._window.file_actions.undo_count())
        if before == 0:
            return self._window.file_actions.undo_all()
        dialog = message_dialog.MessageDialog(
            self._window, modal=True, buttons=Gtk.ButtonsType.NONE)
        dialog.set_text(
            _('Undo earlier changes too?'),
            i18n.get_translation().ngettext(
                'Undo all also takes back %d change made to the book '
                'before the editor opened.',
                'Undo all also takes back %d changes made to the book '
                'before the editor opened.', before) % before)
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
        self._say_left_out(len(paths) - len(images) - len(comments))
        return self._window.file_actions.add_files(images, position, comments)

    def _say_left_out(self, count: int) -> None:
        """Say that <count> of the files chosen or dropped were neither
        pictures nor comment files: they were left out with no word."""
        if count:
            self._window.osd.show(i18n.get_translation().ngettext(
                '%d file left out: not a picture or a comment file',
                '%d files left out: not pictures or comment files',
                count) % count)

    def import_dropped(self, paths: list[str], position: int) -> bool:
        """Add copies of the files dropped from another program, the
        images before the page at <position>; whether any was added.

        Copies, kept with the book (FileHandler.keep_copy()): a page
        dragged from another MComix is a file that one deletes when its
        book closes.  A file that cannot be copied is left out.
        """
        images, comments = self._importable(paths)
        self._say_left_out(len(paths) - len(images) - len(comments))
        copies = []
        for path in images + comments:
            try:
                copies.append(self._window.filehandler.keep_copy(path))
            except OSError:
                log.warning(_('! Could not read %s'), path)
        return self.import_files(copies, position)

    def ask_import(self) -> None:
        """Ask for files to add to the archive, over the editor; the
        images go after the last page selected, as a paste does, or at
        the end."""
        # The comment files have a filter of their own: the dialog
        # takes them as it takes images (_importable()), but the
        # chooser held only image filters, and so no way to pick one.
        comments = Gtk.FileFilter(name=_('Comment files'))
        file_dialogs.add_extensions(comments,
                                    prefs['comment extensions'])
        filters = file_dialogs.format_filters(images=True)
        # Named, title and button, for what it does: the desktop's
        # chooser said "Open", with no title, over a book already open.
        file_dialogs.ask(self._window, file_dialogs.OPEN,
                         lambda paths: self.import_files(
                             paths, self._image_area.insertion_point()),
                         title=_('Import pages and comment files'),
                         accept=_('_Import'),
                         filters=filters[:1] + [comments] + filters[1:])

    def load_original_files(self) -> bool:
        """Fill the lists from the book.  Runs from the idle queue, where
        the panel may have been hidden already: then there is nothing to
        fill.  Save As and Import write and add to the book, not the
        lists, so nothing waits for them."""
        if self.get_visible():
            self.fetch()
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
            self._window, file_dialogs.SAVE,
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


def open_editor(action: object, window: "main.MainWindow") -> None:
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


# vim: expandtab:sw=4:ts=4
