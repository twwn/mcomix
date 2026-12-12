"""file_chooser_base_dialog.py - Custom FileChooserDialog implementations."""

import os
import tempfile
import threading
import weakref
from gi.repository import Gio, GLib, Gtk, Pango

from collections.abc import Iterable, Iterator, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gi.repository import GdkPixbuf

from mcomix.preferences import prefs
from mcomix.dialog import Dialog
from mcomix import image_tools
from mcomix import archive_tools
from mcomix import file_browser
from mcomix import file_dialogs
from mcomix import labels
from mcomix import widgets
from mcomix import constants
from mcomix import log
from mcomix import preview
from mcomix import thumbnail_tools
from mcomix import file_provider
from mcomix import tools
from mcomix import i18n
from mcomix.archive import password as archive_password
from mcomix.i18n import _
from mcomix.dialog import Response

#: How large a preview is on a screen that has nothing to say about it.
_PREVIEW_SIZE = 128
#: How wide the name and size under a preview are allowed to be.
_PREVIEW_LABEL_WIDTH = 18


def preview_size(widget: Gtk.Widget) -> tuple[int, int]:
    """Return how large a preview should be, and what to render it at.

    The size follows the screen, as every other preview in MComix does.
    What it is rendered at follows the scale factor as well: a picture
    drawn from more pixels than it is given is sharp, where one drawn
    from fewer is not.
    """
    size = preview.scaled(_PREVIEW_SIZE, widget)
    return size, size * max(1, widget.get_scale_factor())



def file_details(path: str) -> str:
    """What the preview says about <path> below its name and size.

    A picture's size in pixels, read from its header; a book's page
    count and kind, which means listing it.  Nothing for a file MComix
    does not read, and whatever could be found out for one that fails
    part of the way.  Run off the main loop: listing a book reads it,
    and a PDF starts a process to do so.
    """
    mime = archive_tools.archive_mime_type(path)
    if mime is not None:
        details = []
        pages = _count_pages(path, mime)
        if pages is not None:
            details.append(i18n.get_translation().ngettext(
                '%d page', '%d pages', pages) % pages)
        description = archive_tools.describe(path, mime)
        if description:
            details.append(description)
        return ', '.join(details)
    if image_tools.is_image_file(path):
        try:
            width, height = image_tools.get_image_size(path)
        except Exception:
            return ''
        if width > 0 and height > 0:
            # As the properties dialog writes it.
            return '%dx%d px' % (width, height)
    return ''


def _count_pages(path: str, mime: int) -> int | None:
    """How many pages the book at <path> has, or None if it cannot be
    listed without a password or at all.

    Counted as the file handler counts them: the pictures in the book
    and in the books inside it, less what a Mac's archiver adds.
    """
    tmpdir = tempfile.mkdtemp(prefix='mcomix_preview.')
    archive = None
    try:
        # The preview is shown on the reader's behalf, not at their
        # asking, so an encrypted book is not asked the password of.
        with archive_password.never_asked() as withheld:
            archive = archive_tools.get_recursive_archive_handler(
                path, tmpdir, type=mime)
            if archive is None:
                return None
            names = archive.list_contents()
        if withheld.wanted and not names:
            # A listing that needed the password lists nothing, which is
            # not a book of no pages.  One whose names are readable -
            # a zip, which wants the password only for the pages - is
            # counted as any other.
            return None
        return len([name for name in names
                    if image_tools.is_image_file(name)
                    and not archive_tools.is_finder_file(name)])
    except Exception as error:
        log.debug('Could not count the pages of "%s": %s', path, error)
        return None
    finally:
        if archive is not None:
            archive.close()
        tools.remove_tree(tmpdir)


# The functions below run on threads of their own while the preview waits,
# and hold the dialog by a weak reference: a file or a folder that is
# slow to look into kept a closed dialog alive until it had been, and
# then the idle that handed the answer over with it.

def _find_details(dialog: "weakref.ref[_BaseFileChooserDialog]",
                  path: str) -> None:
    """Find out file_details() of <path> for <dialog>."""
    details = file_details(path)
    GLib.idle_add(_details_found, dialog, path, details)


def _details_found(dialog: "weakref.ref[_BaseFileChooserDialog]",
                   path: str, details: str) -> bool:
    found = dialog()
    if found is not None:
        found._details_found(path, details)
    return GLib.SOURCE_REMOVE


def _find_folder_cover(dialog: "weakref.ref[_BaseFileChooserDialog]",
                       folder: str, pixels: int) -> None:
    """Find the first picture in <folder>, the page a folder opened as a
    book starts on, and make its thumbnail <pixels> wide for <dialog>:
    the folder may be large, or far away."""
    try:
        pictures = file_provider.OrderedFileProvider(folder).list_files(
            file_provider.FileProvider.IMAGES)
    except ValueError:
        # Gone since it was selected.
        pictures = []
    if not pictures:
        return
    thumbnailer = thumbnail_tools.Thumbnailer(size=(pixels, pixels))
    pixbuf = thumbnailer.thumbnail(pictures[0])
    GLib.idle_add(_folder_cover_found, dialog, folder, pictures[0], pixbuf,
                  len(pictures))


def _folder_cover_found(dialog: "weakref.ref[_BaseFileChooserDialog]",
                        folder: str, cover: str,
                        pixbuf: "GdkPixbuf.Pixbuf | None",
                        pages: int) -> bool:
    found = dialog()
    if found is not None:
        found._folder_cover_found(folder, cover, pixbuf, pages)
    return GLib.SOURCE_REMOVE


class _BaseFileChooserDialog(Dialog):

    """The Open dialog: MComix' own file browser, with a preview of the
    file selected beside it.

    The base of the _MainFileChooserDialog and the
    _LibraryFileChooserDialog.  It opens in <folder>, or wherever the
    last thing that was opened came from.

    Subclasses implement files_chosen(paths), which is called once a
    choice is made, or with the empty list when the dialog is closed or
    Cancel is pressed.
    """

    _last_activated_file: str | None = None

    #: Whether "All files" is the first of the filters.
    _offers_all_files = True

    def __init__(self, parent: "Gtk.Window | None" = None,
                 folder: str | None = None) -> None:
        self._destroyed = False
        if parent is None:
            # This dialog maps itself at the end of construction, so a
            # transient parent set afterwards comes too late: GTK warns
            # about the dialog it mapped without one.
            from mcomix import main
            parent = main.main_window()
        super().__init__(title=_('Open'), transient_for=parent)
        #: The buttons, at the end of the row under the list.
        self._buttons: list[Gtk.Button] = []
        #: The button that chooses, Open or Add.
        self._open_button: Gtk.Button | None = None
        #: One-format filters, held back so the groups can come first:
        #: the name, the mime types and the extensions each was built for.
        self._pending_filters: list[tuple[str, Iterable[str], Sequence[str]]] = []
        self.browser = file_browser.FileBrowser()
        #: The file a double click or Enter chose, while it is handed on.
        self._activated: str | None = None
        # The preview sits beside the list rather than inside it, so the
        # dialog wants more height than width.
        self.browser.set_size_request(640, 560)
        chooser_row = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 10)
        widgets.pack(chooser_row, self.browser, True, True, 0)
        widgets.pack(self.get_content_area(), chooser_row, True, True, 0)
        widgets.set_border(self, 4)
        self.connect('response', self._response)
        self.browser.connect('file-activated', self._file_activated)
        self.browser.connect('selection-changed', self._selection_changed)

        preview_column = self._build_preview_column()
        widgets.pack(chooser_row, preview_column, False, False, 0)
        # As wide at first as with GTK's chooser, which had 895 pixels
        # beside the preview: the browser asks for no more than it
        # needs, and opened a fifth narrower.  It still shrinks to the
        # size requested above.
        self.set_default_size(
            895 + chooser_row.get_spacing()
            + preview_column.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            + 2 * 4, -1)
        #: The file or folder the preview is of.
        self._previewed: str | None = None

        self.place_buttons((_('_Cancel'), Response.CANCEL,
                            _('_Open'), Response.OK))
        # Open is greyed while it would choose nothing, as GTK's is.
        self.browser.connect('typed-changed', self._update_open)

        if self._offers_all_files:
            self.add_filter(_('All files'), [], ['*'])

        try:
            current_file = self._current_file()
            # The file chosen last is part of the file history, and is
            # forgotten with it.
            last_file = self.__class__._last_activated_file \
                if prefs['store recent file info'] else None

            if folder is not None:
                self.browser.set_current_folder(folder)
            # If a file is currently open, use its path
            elif current_file and os.path.exists(current_file):
                self.browser.set_current_folder(os.path.dirname(current_file))
            # If no file is open, use the last stored file
            elif last_file and os.path.exists(last_file):
                self.browser.set_file(last_file)
            # If no file was stored yet, fall back to preferences
            elif (prefs['store recent file info'] and
                    os.path.isdir(prefs['path of last browsed in filechooser'])):
                self.browser.set_current_folder(
                    prefs['path of last browsed in filechooser'])
            else:
                self.browser.set_current_folder(constants.HOME_DIR)

        except Exception as ex:  # E.g. broken prefs values.
            log.debug(ex)

        self.set_visible(True)
        self.browser.focus_files()

    def _build_preview_column(self) -> Gtk.Box:
        """The column beside the file list: the preview and, under it,
        the name, size and details of the file selected."""
        self._preview_size, self._preview_pixels = preview_size(self)
        preview_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 10)
        preview_box.set_size_request(self._preview_size + 22, -1)
        # The preview and what it says about the file sit together in
        # the middle of the column, rather than filling it.
        preview_box.set_valign(Gtk.Align.CENTER)
        widgets.set_border(preview_box, 6)
        # A Gtk.Image draws whatever it is given at an icon size; a
        # picture draws it at its own.
        self._preview_image = Gtk.Picture()
        self._preview_image.set_size_request(self._preview_size,
                                             self._preview_size)
        # A picture scales what it holds to whatever room it is given,
        # which blurs a thumbnail and makes it grow and shrink with the
        # dialog.  SCALE_DOWN never draws above the real size, and the
        # alignments keep the box from handing it any more room.
        self._preview_image.set_content_fit(Gtk.ContentFit.SCALE_DOWN)
        self._preview_image.set_halign(Gtk.Align.CENTER)
        self._preview_image.set_valign(Gtk.Align.CENTER)
        widgets.pack(preview_box, self._preview_image, False, False, 0)

        pango_scale_small = (1 / 1.2)

        self._namelabel = labels.FormattedLabel(weight=Pango.Weight.BOLD,
                                                scale=pango_scale_small)
        self._namelabel.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        widgets.pack(preview_box, self._namelabel, False, False, 0)

        self._sizelabel = labels.FormattedLabel(scale=pango_scale_small)
        self._sizelabel.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        widgets.pack(preview_box, self._sizelabel, False, False, 0)

        # A picture's size in pixels, a book's page count and kind.
        self._detailslabel = labels.FormattedLabel(scale=pango_scale_small)
        self._detailslabel.set_ellipsize(Pango.EllipsizeMode.END)
        widgets.pack(preview_box, self._detailslabel, False, False, 0)
        #: The file the details were found out for, and what they are.
        self._details: tuple[str, str] | None = None

        # An ellipsized label still asks for room enough for all of its
        # text, so the column - and with it the file list beside it -
        # moved every time the name under the preview changed.  Holding
        # the labels to a width stops that.
        for label in (self._namelabel, self._sizelabel, self._detailslabel):
            label.set_max_width_chars(_PREVIEW_LABEL_WIDTH)
            label.set_width_chars(_PREVIEW_LABEL_WIDTH)
        return preview_box

    def place_buttons(self, buttons: "Sequence[str | int]") -> None:
        """Put <buttons> - label, response, label, response - at the end
        of the row under the list, the filters being at its start, where
        a file dialog has always put the two."""
        # A window keeps its default widget without a reference, and
        # takes it back from a button that leaves only at its next
        # frame; the OK button about to be dropped would be freed while
        # still the default - GTK 4.14 warned "g_object_notify:
        # assertion 'G_IS_OBJECT (object)' failed" or crashed.
        if self.get_default_widget() in self._buttons:
            self.set_default_widget(None)
        for button in self._buttons:
            self.browser.bottom.remove(button)
        self._buttons = []

        # The arguments come in pairs, which a sequence cannot say: to
        # the checker every one of them is a label or a response.
        pairs = [(label, response)
                 for label, response in zip(buttons[::2], buttons[1::2])
                 if isinstance(label, str) and isinstance(response, int)]
        for label, response in pairs:
            button = Gtk.Button(label=label, use_underline=True)
            button.connect('clicked', self._button_clicked, response)
            self.browser.bottom.append(button)
            self._buttons.append(button)
            if response == Response.OK:
                button.add_css_class('suggested-action')
                self.set_default_widget(button)
                self._open_button = button
        # The dialog's own row of buttons, below what it holds, is left
        # empty, and an empty row still took the spacing above it.
        row = self.get_content_area().get_next_sibling()
        if isinstance(row, Gtk.Box) and row.get_first_child() is None:
            row.set_visible(False)
        self._update_open()

    def _button_clicked(self, _button: Gtk.Button, response: int) -> None:
        self.response(response)

    def _file_activated(self, _browser: file_browser.FileBrowser,
                        path: str) -> None:
        """A double click or Enter on a file chooses it: that file, which
        a path typed may name while another is selected, or none is; or,
        where it is one of several selected, all of them."""
        self._activated = path
        try:
            self.response(Response.OK)
        finally:
            self._activated = None

    def list_filters(self) -> list[Gtk.FileFilter]:
        """The filters offered, in the order they were added."""
        return self.browser.list_filters()

    def add_filter(self, name: str, mimes: Iterable[str],
                   patterns: Iterable[str] = (),
                   extensions: Iterable[str] = ()) -> Gtk.FileFilter:
        """Add a filter, called <name>, for each mime type in <mimes>,
        each pattern in <patterns> and each of <extensions>."""
        ffilter = Gtk.FileFilter()
        for mime in mimes:
            ffilter.add_mime_type(mime)
        for pattern in patterns:
            ffilter.add_pattern(pattern)
        file_dialogs.add_extensions(ffilter, extensions)

        ffilter.set_name(name)
        self.browser.add_filter(ffilter)
        return ffilter

    def add_archive_filters(self) -> None:
        """Offer the archive formats, everything before one format."""
        self._add_group(_('All archives'), _('%s archives'),
                        archive_tools.get_supported_formats(),
                        file_dialogs.COMMON_ARCHIVES)

    def add_image_filters(self) -> None:
        """Offer the image formats, everything before one format."""
        self._add_group(_('All images'), _('%s images'),
                        image_tools.get_supported_formats(),
                        file_dialogs.COMMON_IMAGES)

    def _add_group(self, everything: str, one: str,
                   supported_formats: dict[str, tuple[set[str], set[str]]],
                   common: Sequence[str]) -> None:
        """Add a filter for all of <supported_formats> and one for each.

        The list was in alphabetical order, which put ANI, APM and APNG
        ahead of JPEG and PNG - true, and no use to anyone looking for a
        comic.  The formats a reader actually opens come first now, in
        the order below, and the rest follow alphabetically after them.
        """
        ffilter = Gtk.FileFilter()
        ffilter.set_name(everything)
        for name in file_dialogs.by_familiarity(supported_formats, common):
            mime_types, extensions = supported_formats[name]
            self._pending_filters.append(
                (one % name, mime_types, sorted(extensions)))
            for mime in mime_types:
                ffilter.add_mime_type(mime)
            file_dialogs.add_extensions(ffilter, extensions)
        self.browser.add_filter(ffilter)

    def add_pending_filters(self) -> None:
        """Add the one-format filters held back while the groups were
        being offered, so that every "All ..." comes first."""
        for name, mimes, extensions in self._pending_filters:
            self.add_filter(name, mimes, extensions=extensions)
        self._pending_filters = []

    @staticmethod
    def _matches(ffilter: "Gtk.FileFilter | None", path: str) -> bool:
        """Whether the browser would list <path> under <ffilter>.

        The filter itself is asked, rather than rules kept beside it:
        those were matched against Python's mimetypes, which reads the
        system's mime.types files, and one of them calls .cbz a RAR
        comic.  The content type is guessed from the name alone, so
        that a walk over a large folder opens none of its files.
        """
        if ffilter is None:
            return True
        name = os.path.basename(path)
        info = Gio.FileInfo()
        info.set_display_name(GLib.filename_display_name(name))
        info.set_content_type(Gio.content_type_guess(name, None)[0])
        return ffilter.match(info)

    def collect_files_from_subdir(self, path: str, filter: "Gtk.FileFilter | None",
                                  recursive: bool = False) -> Iterator[str]:
        """Yield the files under <path> that <filter> accepts.

        Only the files directly in <path>, unless <recursive> is set.
        """

        for root, dirs, files in tools.walk_outside_trash(path):
            for file in files:
                full_path = os.path.join(root, file)
                if self._matches(filter, full_path):
                    yield full_path

            if not recursive:
                break

    def should_open_recursive(self) -> bool:
        return False

    def folder_opens_as_itself(self, folder: str,
                               ffilter: "Gtk.FileFilter | None") -> bool:
        """Whether <folder>, the one thing chosen, is handed on as the
        folder rather than as the files in it that <ffilter> shows."""
        return False

    def _response(self, widget: Gtk.Widget, response: int) -> None:
        """Work out what was chosen and hand it to files_chosen().

        A directory among the chosen paths is walked for the files it
        holds, so what goes out is files, unless folder_opens_as_itself()
        says the one directory chosen goes out.  Anything but OK is an
        empty list.
        """
        if response != Response.OK:
            self.files_chosen([])
            self._destroyed = True
            return
        typed = self.browser.typed_path()
        if self._activated is not None:
            # Enter on one of several files selected chooses them all,
            # as Open does and GTK's chooser did.
            selected = self.browser.get_selected_paths()
            chosen = (selected if self._activated in selected
                      else [self._activated])
        elif typed is not None and (os.path.lexists(typed)
                                    or not self.browser.get_selected_paths()):
            # A path typed is taken as Enter takes it: a file is chosen
            # through 'file-activated', a folder shown.  A name only
            # begun, which names nothing, gives way to what is selected.
            self.browser.location_entry.emit('activate')
            return
        else:
            chosen = self.browser.get_selected_paths()
        if not chosen:
            return

        filter = self.browser.get_filter()
        paths = []
        for path in chosen:
            if (len(chosen) == 1 and os.path.isdir(path)
                    and self.folder_opens_as_itself(path, filter)):
                paths.append(path)
            elif os.path.isdir(path):
                subdir_files = list(self.collect_files_from_subdir(
                    path, filter, self.should_open_recursive()))
                file_provider.FileProvider.sort_files(subdir_files)
                paths.extend(subdir_files)
            else:
                paths.append(path)
        self._files_accepted(paths, chosen[0])

    def files_chosen(self, paths: list[str]) -> None:
        """Called with the paths that were chosen, or with an empty list
        when the dialog was cancelled.  Subclasses implement it."""
        raise NotImplementedError('Subclasses must override files_chosen.')

    def _files_accepted(self, paths: list[str], first_path: str) -> None:
        """Hand the chosen <paths> on."""
        # Neither the folder nor the file is kept if the user chose not
        # to keep a file history.
        if prefs['store recent file info']:
            # Recent files are shown in place of a folder; the folder of
            # the one chosen is where the reader was then.
            prefs['path of last browsed in filechooser'] = \
                self.browser.get_current_folder() \
                or os.path.dirname(first_path)
            self.__class__._last_activated_file = first_path
        else:
            prefs['path of last browsed in filechooser'] = \
                constants.HOME_DIR
            self.__class__._last_activated_file = None
        self.files_chosen(paths)
        self._destroyed = True

    def _update_open(self, *_args: object) -> None:
        """Grey Open while nothing is selected or typed."""
        if self._open_button is not None:
            self._open_button.set_sensitive(
                bool(self.browser.get_selected_paths())
                or self.browser.typed_path() is not None)

    def _selection_changed(self, *_args: object) -> None:
        selected = self.browser.get_selected_paths()
        self._update_open()
        path = selected[0] if selected else None
        if path != self._previewed:
            self._previewed = path
            self._update_preview()

    def _update_preview(self, *args: object) -> None:
        path = self._previewed

        if path and os.path.isfile(path):
            thumbnailer = thumbnail_tools.Thumbnailer(
                size=(self._preview_pixels, self._preview_pixels),
                archive_support=True)
            thumbnailer.thumbnail_finished += self._preview_thumbnail_finished
            thumbnailer.thumbnail(path, threaded=True)
            thread = threading.Thread(target=_find_details,
                                      args=(weakref.ref(self), path))
            thread.name += '-preview-details'
            thread.daemon = True
            thread.start()
        else:
            self._clear_preview()
            if path and os.path.isdir(path):
                thread = threading.Thread(
                    target=_find_folder_cover,
                    args=(weakref.ref(self), path, self._preview_pixels))
                thread.name += '-preview-folder'
                thread.daemon = True
                thread.start()

    def _clear_preview(self) -> None:
        """Show no preview, and nothing under it."""
        self._preview_image.set_paintable(None)
        self._namelabel.set_text('')
        self._sizelabel.set_text('')
        self._detailslabel.set_text('')

    def _folder_cover_found(self, folder: str, cover: str,
                            pixbuf: "GdkPixbuf.Pixbuf | None",
                            pages: int) -> bool:
        """Preview <folder> by its first picture <cover>, if <folder> is
        still what is selected."""
        if self._destroyed or folder != self._previewed:
            return GLib.SOURCE_REMOVE
        if pixbuf is None:
            pixbuf = image_tools.missing_image_icon(self._preview_pixels,
                                                    self._preview_pixels)
        else:
            pixbuf = image_tools.add_border(
                image_tools.turned_as_shown(pixbuf, cover), 1)
        self._preview_image.set_paintable(image_tools.pixbuf_to_texture(pixbuf))
        self._namelabel.set_text(os.path.basename(folder))
        self._sizelabel.set_text('')
        self._detailslabel.set_text(i18n.get_translation().ngettext(
            '%d page', '%d pages', pages) % pages)
        return GLib.SOURCE_REMOVE

    def _details_found(self, path: str, details: str) -> bool:
        """Keep what was found out about <path>, and show it if <path> is
        the file the preview is showing."""
        if self._destroyed or path != self._previewed:
            return GLib.SOURCE_REMOVE
        self._details = (path, details)
        if self._namelabel.get_text() == os.path.basename(path):
            self._detailslabel.set_text(details)
        return GLib.SOURCE_REMOVE

    def _preview_thumbnail_finished(self, filepath: str,
                                    pixbuf: "GdkPixbuf.Pixbuf | None") -> None:
        """ Called when the thumbnailer has finished creating
        the thumbnail for <filepath>. """

        if self._destroyed:
            return

        # What is being previewed is what the poll last saw selected.
        if self._previewed and self._previewed == filepath:

            if pixbuf is None and not (image_tools.is_image_file(filepath)
                                       or archive_tools.is_archive_file(filepath)):
                # Not something MComix reads, which "All files" lists.
                self._clear_preview()
                return

            if pixbuf is None:
                # A picture or a book whose thumbnail could not be made
                # is shown as the library and the thumbnail bar show it,
                # rather than as though nothing were selected.
                pixbuf = image_tools.missing_image_icon(self._preview_pixels,
                                                        self._preview_pixels)
            else:
                pixbuf = image_tools.add_border(
                    image_tools.turned_as_shown(pixbuf, filepath), 1)
            self._preview_image.set_paintable(
                image_tools.pixbuf_to_texture(pixbuf))
            self._namelabel.set_text(os.path.basename(filepath))
            # What was found out about this file, if it came first; what
            # comes later is set by _details_found().
            self._detailslabel.set_text(
                self._details[1] if self._details is not None
                and self._details[0] == filepath else '')
            try:
                size = tools.format_byte_size(os.stat(filepath).st_size)
            except OSError:
                # Gone since it was selected.
                size = ''
            self._sizelabel.set_text(size)

    def _current_file(self) -> str | None:
        """The book that is open, or None if none is."""
        # Deferred: main reaches this module through
        # file_chooser_main_dialog, so it cannot be imported at the
        # top of it.
        from mcomix import main
        window = main.main_window()
        return None if window is None else window.filehandler.get_path_to_base()

# vim: expandtab:sw=4:ts=4
