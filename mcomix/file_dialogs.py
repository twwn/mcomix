"""The desktop's own file dialogs, for saving and choosing a folder.

Gtk.FileDialog asks the desktop: the file chooser portal where one is
installed, the system's dialog on Windows, GTK's own elsewhere.  It
answers in a callback, and with an error where the user dismissed it.
"""

from collections.abc import Callable, Iterable, Sequence
from typing import cast

from gi.repository import Gio, GLib, Gtk

from mcomix import archive_tools
from mcomix import image_tools
from mcomix import log
from mcomix import message_dialog
from mcomix.i18n import _

#: The formats a comic reader is asked for, before the rest.
COMMON_ARCHIVES = ('ZIP', 'RAR', '7z', 'Tar', 'PDF')
COMMON_IMAGES = ('JPEG', 'PNG', 'WEBP', 'GIF', 'AVIF', 'JXL', 'TIFF', 'BMP')

#: What a dialog does: save one file, open files, or choose a folder.
SAVE, OPEN, FOLDER = 'save', 'open', 'folder'


def by_familiarity(names: Iterable[str], common: Sequence[str]) -> list[str]:
    """<names>, with the ones a reader expects first."""
    known = [name for name in common if name in names]
    return known + sorted(name for name in names if name not in known)


def add_extensions(ffilter: Gtk.FileFilter, extensions: Iterable[str]) -> None:
    """Let <ffilter> take a file named with any of <extensions>, in any case.

    A pattern such as "*.cbz" is matched case by case, so a name in
    capitals got in only through its content type.  GIO on Windows has
    none for .cbz or .cb7, and the chooser there left LOUD.CBZ out, as
    did adding a folder of books to the library.  A suffix is matched
    without regard to case.
    """
    for extension in sorted(extensions):
        ffilter.add_suffix(extension)


def format_filters(archives: bool = False,
                   images: bool = False) -> list[Gtk.FileFilter]:
    """A filter for all archives and for all images, as asked for, then
    one for each format, the familiar ones first.

    The list was in alphabetical order, which put ANI, APM and APNG
    ahead of JPEG and PNG - true, and no use to anyone looking for a
    comic.
    """
    groups: list[tuple[str, str, dict[str, tuple[set[str], set[str]]],
                       Sequence[str]]] = []
    if archives:
        groups.append((_('All archives'), _('%s archives'),
                       archive_tools.get_supported_formats(), COMMON_ARCHIVES))
    if images:
        groups.append((_('All images'), _('%s images'),
                       image_tools.get_supported_formats(), COMMON_IMAGES))
    everything = []
    each = []
    for name, one, formats, common in groups:
        group = Gtk.FileFilter(name=name)
        everything.append(group)
        for format_name in by_familiarity(formats, common):
            mime_types, extensions = formats[format_name]
            single = Gtk.FileFilter(name=one % format_name)
            for mime in mime_types:
                group.add_mime_type(mime)
                single.add_mime_type(mime)
            add_extensions(group, extensions)
            add_extensions(single, extensions)
            each.append(single)
    return everything + each


def ask(parent: Gtk.Window | None, kind: str,
        chosen: Callable[[list[str]], object], *, title: str | None = None,
        folder: str | None = None, name: str | None = None,
        filters: Sequence[Gtk.FileFilter] = (),
        accept: str | None = None) -> None:
    """Ask the desktop for files to open, a name to save as, or a folder
    (<kind>), starting in <folder> with <name> filled in, and hand the
    paths chosen to <chosen>; a dismissed dialog hands over nothing, and
    one the desktop failed to show says so.  <accept> names the button
    that chooses, in place of the desktop's Open or Save."""
    dialog = Gtk.FileDialog(modal=True)
    if title is not None:
        dialog.set_title(title)
    if accept is not None:
        dialog.set_accept_label(accept)
    if folder:
        dialog.set_initial_folder(Gio.File.new_for_path(folder))
    if name is not None:
        dialog.set_initial_name(name)
    if filters:
        store = Gio.ListStore(item_type=Gtk.FileFilter)
        for each in filters:
            store.append(each)
        dialog.set_filters(store)
        dialog.set_default_filter(filters[0])

    def answered(dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            if kind == OPEN:
                files = dialog.open_multiple_finish(result)
                found = [] if files is None else [
                    cast(Gio.File, file) for file in files]
            elif kind == SAVE:
                found = [dialog.save_finish(result)]
            else:
                found = [dialog.select_folder_finish(result)]
        except GLib.Error as error:
            # Dismissed or cancelled is an answer.  A desktop whose
            # portal could not show the dialog, such as one set to a
            # backend that does not start, is said so, rather than
            # leaving the command doing nothing.
            if error.matches(Gtk.DialogError.quark(),
                             Gtk.DialogError.FAILED):
                log.warning('The file dialog could not be shown: %s',
                            error.message)
                failed = message_dialog.MessageDialog(
                    parent, buttons=Gtk.ButtonsType.OK, modal=True)
                failed.set_text(_('The file dialog could not be shown'),
                                error.message)
                failed.run_async(lambda _response: None)
            return
        paths = [path for path in (each.get_path() for each in found
                                   if each is not None)
                 if path]
        if paths:
            chosen(paths)

    if kind == OPEN:
        dialog.open_multiple(parent, None, answered)
    elif kind == SAVE:
        dialog.save(parent, None, answered)
    else:
        dialog.select_folder(parent, None, answered)
