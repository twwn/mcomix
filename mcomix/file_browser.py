"""file_browser.py - A folder's files to choose from, in a list of MComix' own.

GTK 4.10 deprecated Gtk.FileChooserWidget, and what it put in its place,
Gtk.FileDialog, only runs as a window of its own: it cannot sit inside an
MComix dialog beside the preview, nor follow MComix' colours.  This is the
list such a dialog holds instead.
"""

import functools
import os
import stat
import sys
import threading
import unicodedata
import weakref
from collections.abc import Callable
from typing import Concatenate, cast

from gi.repository import Gdk, Gio, GLib, GObject, Graphene, Gtk, Pango

from mcomix import chooser_settings
from mcomix import constants
from mcomix import i18n
from mcomix import log
from mcomix import message_dialog
from mcomix import tools
from mcomix import widgets
from mcomix.dialog import Response
from mcomix.i18n import _
from mcomix.preferences import prefs

#: How far below the folder shown a search looks, and how much it finds
#: before it stops: enough for a collection of books, without walking a
#: whole disk from its top.
SEARCH_DEPTH = 8
SEARCH_RESULTS = 2000
#: How long a search walks, in milliseconds, before the spinner says so,
#: as GTK's chooser waits: a quick one does not flash it.
SPINNER_DELAY = 1500

#: What the list reads of each file.  The content type is for the
#: filters that go by mime type; Gio guesses it from the name of a local
#: file, and reads the file only where the name leaves it in doubt.
_ATTRIBUTES = ','.join((
    Gio.FILE_ATTRIBUTE_STANDARD_NAME,
    Gio.FILE_ATTRIBUTE_STANDARD_DISPLAY_NAME,
    Gio.FILE_ATTRIBUTE_STANDARD_TYPE,
    Gio.FILE_ATTRIBUTE_STANDARD_IS_HIDDEN,
    Gio.FILE_ATTRIBUTE_STANDARD_IS_BACKUP,
    Gio.FILE_ATTRIBUTE_STANDARD_SIZE,
    Gio.FILE_ATTRIBUTE_STANDARD_ICON,
    Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH,
    Gio.FILE_ATTRIBUTE_THUMBNAIL_IS_VALID,
    Gio.FILE_ATTRIBUTE_STANDARD_CONTENT_TYPE,
    Gio.FILE_ATTRIBUTE_TIME_MODIFIED,
    Gio.FILE_ATTRIBUTE_ACCESS_CAN_RENAME,
    Gio.FILE_ATTRIBUTE_ACCESS_CAN_TRASH,
    Gio.FILE_ATTRIBUTE_ACCESS_CAN_DELETE,
))


def file_of(info: Gio.FileInfo) -> Gio.File:
    """The file <info>, an item of a Gtk.DirectoryList, describes."""
    return cast(Gio.File, info.get_attribute_object('standard::file'))


def recent_files_enabled() -> bool:
    """Whether the desktop keeps recent files: its privacy settings can
    turn them off, and GTK's chooser then lists no Recent place."""
    settings = Gtk.Settings.get_default()
    return settings is None or settings.props.gtk_recent_files_enabled


#: Read once: each read of an attribute of Gio goes through PyGObject's
#: module proxy, and the sorters ask is_folder() tens of thousands of
#: times over a large folder.
_DIRECTORY = Gio.FileType.DIRECTORY


def is_folder(info: Gio.FileInfo) -> bool:
    """Whether <info> describes a folder, or a link to one."""
    return info.get_file_type() == _DIRECTORY


def thumbnail_of(info: Gio.FileInfo) -> str | None:
    """The thumbnail the desktop keeps of the file <info>, while it is
    up to date."""
    thumbnail = info.get_attribute_byte_string(
        Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH)
    if thumbnail and (
            not info.has_attribute(Gio.FILE_ATTRIBUTE_THUMBNAIL_IS_VALID)
            or info.get_attribute_boolean(
                Gio.FILE_ATTRIBUTE_THUMBNAIL_IS_VALID)):
        return thumbnail
    return None


def type_icon(info: Gio.FileInfo) -> Gio.Icon:
    """The icon of the type of the file <info>, in colour, as GTK's
    chooser shows it."""
    return info.get_icon() or Gio.ThemedIcon.new('text-x-generic')


def show_icon(image: Gtk.Image, info: Gio.FileInfo) -> None:
    """Show in <image> what GTK's chooser shows beside the file <info>:
    its thumbnail, or else the icon of its type.

    The thumbnail is read off the main loop, the icon shown meanwhile,
    and it is shown as a texture: an image draws a GIcon square, which
    stretched a cover to the icon's size, where it keeps the shape of a
    texture.
    """
    icon = type_icon(info)
    image.set_from_gicon(icon)
    thumbnail = thumbnail_of(info)
    if thumbnail is None:
        return

    def loaded(source: Gio.File, result: Gio.AsyncResult,
               _data: None) -> None:
        try:
            data = source.load_bytes_finish(result)[0]
            texture = Gdk.Texture.new_from_bytes(data)
        except GLib.Error:
            return
        # Unless the image has been given another file meanwhile.
        if image.get_gicon() is icon:
            image.set_from_paintable(texture)

    Gio.File.new_for_path(thumbnail).load_bytes_async(None, loaded, None)


def _gtk(message: str) -> str:
    """<message> as GTK translates it, for what the browser says as
    GTK's chooser does: its dates, its kinds of file and its tooltips
    read as in GTK's own, and MComix' catalogues need not repeat them.
    Untranslated where GTK's catalogue is missing or lacks it."""
    return GLib.dgettext('gtk40', message)


@functools.cache
def _categories() -> dict[str, str]:
    """The kinds of file GTK's chooser names in its Type column, by the
    generic icon of their content type, in GTK's words."""
    return {
        'application-x-executable': _gtk('Program'),
        'audio-x-generic': _gtk('Audio'),
        'font-x-generic': _gtk('Font'),
        'image-x-generic': _gtk('Image'),
        'package-x-generic': _gtk('Archive'),
        'text-html': _gtk('Markup'),
        'text-x-generic': _gtk('Text'),
        'text-x-generic-template': _gtk('Text'),
        'text-x-script': _gtk('Program'),
        'video-x-generic': _gtk('Video'),
        'x-office-address-book': _gtk('Contacts'),
        'x-office-calendar': _gtk('Calendar'),
        'x-office-document': _gtk('Document'),
        'x-office-presentation': _gtk('Presentation'),
        'x-office-spreadsheet': _gtk('Spreadsheet'),
    }


def type_text(info: Gio.FileInfo) -> str:
    """What the Type column says of the file <info>: its kind as GTK's
    chooser names it, or else the description of its content type;
    nothing for a folder."""
    content = info.get_content_type()
    if is_folder(info) or not content:
        return ''
    return _content_text(content)


@functools.lru_cache(maxsize=512)
def _content_text(content: str) -> str:
    # Asked of each file the Type column shows, and twice for each
    # comparison as the column sorts: shared mime info looked up anew
    # each time.
    generic = Gio.content_type_get_generic_icon_name(content)
    return (_categories().get(generic or '')
            or Gio.content_type_get_description(content))


def _size_key(info: Gio.FileInfo) -> int:
    return 0 if is_folder(info) else info.get_size()


#: When a recent file was last used, as the desktop noted it.
_USED = 'mcomix::used'


def _shown_time(info: Gio.FileInfo) -> GLib.DateTime | None:
    """When the Modified column says <info>'s file was changed: for a
    recent file, as GTK's chooser has it, when it was last used, which
    is the order the recent files come in."""
    if info.has_attribute(_USED):
        return GLib.DateTime.new_from_unix_utc(
            info.get_attribute_uint64(_USED))
    return info.get_modification_date_time()


def _modified_key(info: Gio.FileInfo) -> int:
    modified = _shown_time(info)
    return 0 if modified is None else modified.to_unix()


def _folder_key(info: Gio.FileInfo) -> bool:
    # False sorts first.
    return not is_folder(info)


def _sorter(key: Callable[[Gio.FileInfo], "tools.SupportsLessThan"],
            descending: bool = False) -> Gtk.CustomSorter:
    """A sorter by <key>, comparing the pairs in Python, where PyGObject
    cannot build a closure expression."""
    sign = -1 if descending else 1

    def compare(left: object, right: object, _data: object) -> int:
        # The type named as a string: cast() would otherwise look
        # Gio.FileInfo up through PyGObject's module proxy at each call.
        first = key(cast('Gio.FileInfo', left))
        second = key(cast('Gio.FileInfo', right))
        return sign * (int(second < first) - int(first < second))
    return Gtk.CustomSorter.new(compare)


@functools.cache
def _closures() -> bool:
    """Whether PyGObject can build a Gtk.ClosureExpression, which it can
    from 3.48 on.  With one a sorter makes each file's key once and
    compares them in C: Python comparing the pairs made a folder of
    10,000 books take 315 ms to sort, rather than 17 ms."""
    # Dependency floor: PyGObject 3.48 makes this always true, and
    # _sorter() can go.
    try:
        Gtk.ClosureExpression.new(str, lambda _info: '', None)
    except TypeError:
        return False
    return True


#: A key SortBy takes: what Python compares as it compares the
#: names' natural keys.
SortKey = str | int | bytes | tuple['SortKey', ...]


def sort_text(key: SortKey) -> str:
    """<key> as text that sorts as Python sorts the key, compared code
    point by code point (as strcmp() compares UTF-8): two keys give the
    same text only when they are equal.  The numbers in it are never
    negative, and wherever two keys are compared the items in the same
    place are of the same kind, as in tools.natural_key().

    Each item ends with what sorts below anything that can follow it:
    a text is "\x03" and the text itself, its "\x01" and "\x02" made
    "\x02\x02" and "\x02\x03", then "\x01"; a tuple is its items, then
    "\x01"; a number is its digits, after the count of digits and the
    count of those."""
    if isinstance(key, tuple):
        return ''.join([sort_text(item) for item in key]) + '\x01'
    if isinstance(key, int):
        digits = str(key)
        count = str(len(digits))
        return chr(0x30 + len(count)) + count + digits
    if isinstance(key, bytes):
        # Byte by byte, as strcmp() compares GLib's collation keys.
        key = key.decode('latin-1')
    elif not key.isascii():
        # A name in another encoding, as Python reads it on Linux, has
        # characters no UTF-8 can carry, which PyGObject would refuse.
        key = key.encode('utf-8', 'surrogatepass').decode('utf-8',
                                                            'replace')
    return '\x03' + key.replace('\x02', '\x02\x03').replace(
        '\x01', '\x02\x02') + '\x01'


#: The type of a number key: a size does not fit in Python's int as
#: PyGObject takes it, a gint.  The annotations take only a Python
#: type, where PyGObject takes a GType as well.
_INT64 = cast('type[int]', GObject.TYPE_INT64)

#: Each byte of UTF-8 to the one that sorts in its place backwards.
_BACKWARDS = bytes([0] + [256 - byte for byte in range(1, 256)])


def backwards_text(text: str) -> str:
    """What sorts, compared as strcmp() compares, in the reverse order
    of <text>, which holds no NUL: each byte of its UTF-8 is turned
    round, and what follows a text that another begins with sorts
    below the end of that text, which comes after it."""
    return text.encode('utf-8').translate(_BACKWARDS).decode(
        'latin-1') + '\u0100'


class SortBy:
    """What a column of the file list sorts by: a key of each file,
    a number where <number>; <text>, where given, gives sort_text() of
    the key, kept from one sort to the next."""

    def __init__(self, key: Callable[[Gio.FileInfo], SortKey],
                 number: bool = False,
                 text: Callable[[Gio.FileInfo], str] | None = None
                 ) -> None:
        self.key = key
        self.number = number
        self.text = text

    def sorter(self, descending: bool = False) -> Gtk.Sorter:
        """A sorter by the key, made once for each file and compared in
        C where PyGObject allows.  One that compares the pairs itself,
        as Gtk.ColumnViewSorter does, has every pair's keys made again:
        a folder of 10,000 books took longer to sort than with none."""
        key = self.key
        if not _closures():
            return _sorter(key, descending)
        if self.number:
            return Gtk.NumericSorter(
                expression=Gtk.ClosureExpression.new(
                    _INT64, key, None),
                sort_order=Gtk.SortType.DESCENDING if descending
                else Gtk.SortType.ASCENDING)

        def made(info: Gio.FileInfo) -> str:
            return sort_text(key(info))
        text = self.text or made

        def backwards(info: Gio.FileInfo) -> str:
            return backwards_text(text(info))
        return Gtk.StringSorter(
            expression=Gtk.ClosureExpression.new(
                str, backwards if descending else text,
                None),
            ignore_case=False, collation=Gtk.Collation.NONE)


def modified_text(info: Gio.FileInfo, now: GLib.DateTime,
                  with_time: bool = False, twelve_hour: bool = False) -> str:
    """When <info>'s file was last changed, as GTK's chooser says it:
    the time if it was today, then "Yesterday", the day of the week
    within a week of <now>, the day and month within its year, and
    the day, month and year before; <with_time>, the time after each
    of them."""
    stamp = _shown_time(info)
    modified = None if stamp is None else stamp.to_local()
    if modified is None:
        return ''

    def midnight(when: GLib.DateTime) -> GLib.DateTime:
        day = GLib.DateTime.new_local(when.get_year(), when.get_month(),
                                      when.get_day_of_month(), 0, 0, 0)
        assert day is not None
        return day

    days_ago = (midnight(now).difference(midnight(modified))
                // GLib.TIME_SPAN_DAY)
    time = _gtk('%l:%M %p') if twelve_hour else _gtk('%H:%M')
    if days_ago < 1:
        format = '' if with_time else time
    elif days_ago < 2:
        format = _gtk('Yesterday')
    elif days_ago < 7:
        format = '%a'
    elif now.get_year() == modified.get_year():
        format = _gtk('%-e %b')
    else:
        # GTK leaves this one untranslated.
        format = '%-e %b %Y'
    if with_time:
        format = (format + ' ' + time).strip()
    # %l pads an hour of one digit.
    return ' '.join(cast(str, modified.format(format)).split())


#: What a column's factory calls to build or fill a cell.
_Factory = Callable[[Gtk.SignalListItemFactory, Gtk.ListItem], None]


class _Cell(Gtk.Box):

    """What a cell of the list shows, under the CSS name of GTK's
    chooser's cells, which the themes pad."""

    __gtype_name__ = 'MComixFileCell'

    def __init__(self, child: Gtk.Widget, item: Gtk.ListItem) -> None:
        super().__init__()
        self.append(child)
        #: The position of the row the cell is in: which row has the
        #: focus, which GTK does not say.  The item moves the cell from
        #: row to row, and holds it, so the cell must not hold the item.
        self.position = Gtk.INVALID_LIST_POSITION
        item.connect('notify::position', _cell_moved, self)


def _cell_moved(item: Gtk.ListItem, _spec: GObject.ParamSpec,
                cell: _Cell) -> None:
    cell.position = item.get_position()


def _focused_position(view: Gtk.Widget) -> int | None:
    """The position of the row in <view> that has the focus, if one has."""
    root = view.get_root()
    focus = root.get_focus() if root is not None else None
    if focus is None or not focus.is_ancestor(view):
        return None
    # The focus is on a row, which holds the cells, or on a cell.
    cell = focus.get_ancestor(_Cell)
    if isinstance(cell, _Cell):
        return cell.position
    for widget in widgets.descendants(focus):
        if isinstance(widget, _Cell):
            return widget.position
    return None


_Cell.set_css_name('filelistcell')


def _in_cell(item: Gtk.ListItem) -> Gtk.Widget:
    """What the cell of <item> shows."""
    return cast(Gtk.Widget, cast(_Cell, item.get_child()).get_first_child())


def _bound(item: Gtk.ListItem) -> Gio.FileInfo:
    """The file <item> is bound to, its full path set as the tooltip of
    the cell, as GTK's chooser sets it on every cell."""
    info = cast(Gio.FileInfo, item.get_item())
    file = file_of(info)
    path = file.get_path()
    cast(_Cell, item.get_child()).set_tooltip_text(
        i18n.to_display_string(path) if path is not None else file.get_uri())
    return info


class _Listing(widgets.Selecting, Gtk.ColumnView):

    """The column view of a FileBrowser."""

    __gtype_name__ = 'MComixFileListing'


class _Buttons(Gtk.Box):

    """The path bar's buttons, under the CSS name of GTK's chooser's
    path bar, which the themes pad."""

    __gtype_name__ = 'MComixPathBarButtons'


_Buttons.set_css_name('pathbar')


class _Grid(widgets.Selecting, Gtk.GridView):

    """The grid view of a FileBrowser: a large icon or thumbnail each,
    its name under it."""

    __gtype_name__ = 'MComixFileGrid'


def _below(widget: Gtk.Widget, within: Gtk.Widget) -> tuple[float, float]:
    """Where a menu opened from the keyboard for <widget> goes in
    <within>: by its start, under it."""
    found, point = widget.compute_point(
        within, Graphene.Point().init(0, widget.get_height()))
    return (point.x, point.y) if found else (0, 0)


def _hidden_names(folder: str) -> frozenset[str]:
    """The names <folder>'s .hidden file hides, one a line, as GLib
    reads it for the file list."""
    try:
        with open(os.path.join(folder, '.hidden'), encoding='utf-8',
                  errors='surrogateescape') as names:
            return frozenset(line.rstrip('\n') for line in names)
    except OSError:
        return frozenset()


def _hidden(entry: "os.DirEntry[str]", listed: frozenset[str]) -> bool:
    """Whether the file list would hide <entry> as hidden or a backup:
    its name starts with a dot or ends with "~", its folder's .hidden
    file names it (<listed>), or on Windows it is marked hidden, as
    AppData is."""
    if entry.name.startswith('.') or entry.name.endswith('~') \
            or entry.name in listed:
        return True
    if sys.platform == 'win32':
        try:
            attributes = entry.stat(follow_symlinks=False).st_file_attributes
        except OSError:
            return False
        return bool(attributes & stat.FILE_ATTRIBUTE_HIDDEN)
    return False


def _walked_into(entry: "os.DirEntry[str]", device: int | None) -> bool:
    """Whether the search walks into <entry>: a folder, and not a link
    to one, a Windows junction (whose loops it would follow down to the
    last level) or another file system (from / that is /proc, /sys and
    every share mounted) than <device>, the folder shown's; nor into a
    trash, whose books were thrown away.

    A btrfs subvolume has a device of its own too, and is left out
    with the mounts: telling the two apart takes the mount table, and
    snapshots are subvolumes, each of which would list every book
    again."""
    try:
        if not entry.is_dir(follow_symlinks=False) or entry.is_junction() \
                or tools.is_trash(entry.path):
            return False
        # Windows gives a folder listed no device, 0.
        return sys.platform == 'win32' or device is None \
            or entry.stat(follow_symlinks=False).st_dev == device
    except OSError:
        return False


def _folded(text: str) -> str:
    """<text> as the search compares it, as GTK's chooser does: without
    regard to case, and without accents, so that "arger" finds "Ärger",
    whether written as one character or as a letter and a mark, as the
    names out of macOS are."""
    if text.isascii():
        return text.lower()
    return ''.join(char for char in unicodedata.normalize('NFD', text)
                   if not unicodedata.combining(char)).casefold()


def _found(words: tuple[str, ...], name: str) -> bool:
    """Whether every one of the search's <words> is in <name>, in any
    order: "batman 01" finds "Batman - 01.cbz", as in GTK's chooser."""
    folded = _folded(name)
    return all(word in folded for word in words)


def _label(widget: Gtk.Widget, text: str) -> None:
    """Name <widget> to a screen reader with <text>, as GTK's chooser
    names its own."""
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])


def _focus_in(widget: Gtk.Widget) -> bool:
    """Whether the focus is in <widget>, on it or on what it holds."""
    root = widget.get_root()
    focus = root.get_focus() if root is not None else None
    return focus is not None and (focus is widget
                                  or focus.is_ancestor(widget))


def _place_key(path: str) -> str:
    """<path> as two spellings of one folder share it."""
    return os.path.normcase(os.path.normpath(path))


def _same_file(one: Gio.File | None, other: Gio.File | None) -> bool:
    return one is not None and other is not None and one.equal(other)


def _cell_at(view: Gtk.Widget, x: float, y: float) -> "_Cell | None":
    """The cell of the row at <x>, <y> in <view>, the list or the grid,
    or None beside the rows.  A click on the padding GTK puts round a
    cell, or between a row's cells, is on that row too: one gesture on
    each cell left it to the view's, which took it for a click beside
    the rows."""
    picked = view.pick(x, y, Gtk.PickFlags.DEFAULT)
    if picked is None:
        return None
    if isinstance(picked, _Cell):
        return picked
    ancestor = picked.get_ancestor(_Cell)
    if isinstance(ancestor, _Cell):
        return ancestor
    for widget in widgets.descendants(view):
        if not isinstance(widget, _Cell):
            continue
        # The cell's own box, then, in the list, its row; not the
        # view's list of rows, which holds them all.
        holder = widget.get_parent()
        while holder is not None and holder is not view \
                and not isinstance(holder, Gtk.ListBase):
            if holder is picked:
                return widget
            holder = holder.get_parent()
    return None


def _renaming_popover(text: str, heading: str
                      ) -> tuple[Gtk.Popover, Gtk.Entry, Gtk.Button]:
    """A popover asking for a new name, <text> to start from, with a
    Rename button beside it and <heading> above, which names the entry
    to a screen reader too, as GTK's chooser and places ask: for a file
    and for a bookmark."""
    entry = Gtk.Entry(text=text, hexpand=True)
    button = Gtk.Button(label=_gtk('_Rename'), use_underline=True)
    button.add_css_class('suggested-action')
    line = Gtk.Box(spacing=6)
    line.append(entry)
    line.append(button)
    label = Gtk.Label(label=heading, xalign=0, mnemonic_widget=entry)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.append(label)
    box.append(line)
    return Gtk.Popover(child=box), entry, button


def _drag_source() -> Gtk.DragSource:
    """What lets a file's cell be dragged out, to a file manager, a
    text field or the places, as GTK's chooser's cells are: copied,
    never moved, as files dropped on the list are taken."""
    source = Gtk.DragSource(actions=Gdk.DragAction.COPY)
    source.connect('prepare', _drag_prepare)
    return source


def _drag_prepare(source: Gtk.DragSource, _x: float, _y: float
                  ) -> Gdk.ContentProvider | None:
    cell = source.get_widget()
    browser = None if cell is None else cell.get_ancestor(FileBrowser)
    if not isinstance(cell, _Cell) or not isinstance(browser, FileBrowser) \
            or cell.position == Gtk.INVALID_LIST_POSITION:
        return None
    paths = browser.dragged_paths(cell.position)
    return _paths_content(paths) if paths else None


def _paths_content(paths: list[str]) -> Gdk.ContentProvider:
    """What offers <paths> as the files themselves, which a file manager
    pastes, as GTK's chooser copies them, and as text, a line each,
    which a text field takes."""
    files = Gdk.FileList.new_from_list(
        [Gio.File.new_for_path(path) for path in paths])
    return Gdk.ContentProvider.new_union([
        Gdk.ContentProvider.new_for_value(files),
        Gdk.ContentProvider.new_for_value(
            '\n'.join(i18n.to_display_string(path) for path in paths))])


def _hidden_info(info: Gio.FileInfo) -> bool:
    """Whether <info> is of a hidden file or a backup, which the browser
    leaves out until asked for them."""
    # GLib marks backups by their trailing "~" on Unix alone.
    return (info.get_is_hidden() or info.get_is_backup()
            or info.get_name().endswith('~'))


def _nowhere(*_args: object) -> None:
    """Where a released path bar or places pane goes."""


def _nothing() -> None:
    """What a released places pane does for Recent."""


class _PathBar(Gtk.ScrolledWindow):

    """A button for each folder from the top, or from home for a folder
    in it, down to the one shown, as in GTK's chooser.

    Going up keeps the buttons of the folders below, so that the way
    back down is a click, as in GTK's chooser.
    """

    __gtype_name__ = 'MComixPathBar'

    def __init__(self, go: Callable[[str, str | None], None]) -> None:
        """<go> is called with the folder of a button clicked, and the
        folder of the button after it, or None at the last."""
        # Scrolled by the buttons marked, with no scroll bar: one that
        # is not an overlay took the bar's height from its buttons.
        super().__init__(vscrollbar_policy=Gtk.PolicyType.NEVER,
                         hscrollbar_policy=Gtk.PolicyType.EXTERNAL,
                         hexpand=True)
        self._go = go
        self._box = _Buttons()
        self._box.add_css_class('linked')
        self.set_child(self._box)
        #: The folders the buttons stand for, from the top down.
        self.folders: list[Gio.File] = []
        #: The folder marked as the one shown.
        self._shown: Gio.File | None = None
        #: The button to scroll into view at the next allocation.
        self._scroll_to: Gtk.Widget | None = None
        #: The drives and shares mounted, by the folder of their root.
        self._mounts: dict[str, Gio.Mount] = {}

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        Gtk.ScrolledWindow.do_size_allocate(self, width, height, baseline)
        button, self._scroll_to = self._scroll_to, None
        if button is not None and button.get_parent() is self._box:
            cast(Gtk.Viewport, self.get_child()).scroll_to(button, None)

    def mark(self, folder: Gio.File) -> None:
        """Mark <folder> as the one shown, building the buttons anew
        unless it is one of them already."""
        self._shown = folder
        if not any(folder.equal(kept) for kept in self.folders):
            home = Gio.File.new_for_path(GLib.get_home_dir())
            # A drive or a share mounted starts at its root, as the
            # places name it: above a share are GVfs' own folders, such
            # as /run/user/1000/gvfs.
            self._mounts = {}
            for mount in Gio.VolumeMonitor.get().get_mounts():
                root = mount.get_root().get_path()
                if root is not None:
                    self._mounts[_place_key(root)] = mount
            # Going up past the first button keeps the ones below, and
            # adds every folder between.
            above = (self.folders[0] if self.folders
                     and self.folders[0].has_prefix(folder) else None)
            way: list[Gio.File] = []
            step = (folder if above is None else above.get_parent())
            while step is not None:
                way.insert(0, step)
                if step.equal(home) or self._mount(step) is not None:
                    break
                step = step.get_parent()
            self.folders = way + (self.folders if above is not None else [])
            widgets.empty(self._box)
            for each in self.folders:
                self._box.append(self._button(each))
        shown: Gtk.Widget | None = None
        button = self._box.get_first_child()
        for each in self.folders:
            assert isinstance(button, Gtk.ToggleButton)
            button.set_active(each.equal(folder))
            if each.equal(folder):
                shown = button
            button = button.get_next_sibling()
        if shown is not None:
            # Where the bar may be too narrow for all.  Once laid out:
            # an idle callback ran before the new buttons had their
            # sizes, and the bar stayed at its start.
            self._scroll_to = shown
            self.queue_allocate()

    def mark_recent(self) -> None:
        """Stand for the recent files with a lone button, as GTK's
        chooser does, in place of the folder last shown, which stayed
        marked as if shown."""
        self._shown = None
        self.folders = []
        widgets.empty(self._box)
        button = Gtk.ToggleButton(active=True)
        content = Gtk.Box(spacing=4)
        content.append(Gtk.Image(icon_name='document-open-recent-symbolic'))
        content.append(Gtk.Label(label=_('Recent')))
        button.set_child(content)
        # Clicked, it stays as it is: nothing else is shown.
        button.connect('toggled', lambda button: button.set_active(True))
        self._box.append(button)

    def below(self) -> Gio.File | None:
        """The folder of the button after the one marked: the way back
        down that going up keeps.  None at the last button, or with no
        button marked."""
        for above, each in zip(self.folders, self.folders[1:]):
            if self._shown is not None and above.equal(self._shown):
                return each
        return None

    def release(self) -> None:
        """Let go of the browser, whose method <go> was: the browser
        holds the bar in C, and the bar would hold it in Python."""
        self._go = _nowhere

    def _mount(self, folder: Gio.File) -> Gio.Mount | None:
        """The drive or share mounted at <folder>, if one is."""
        path = folder.get_path()
        return self._mounts.get(_place_key(path)) if path else None

    def _button(self, folder: Gio.File) -> Gtk.ToggleButton:
        path = folder.get_path() or ''
        name = folder.get_basename() if folder.get_parent() else None
        button = Gtk.ToggleButton(tooltip_text=i18n.to_display_string(path))
        mount = self._mount(folder)
        if name is None:
            button.set_icon_name('drive-harddisk-symbolic')
            # An icon alone says nothing to a screen reader.
            _label(button, _('Computer'))
        elif mount is not None:
            content = Gtk.Box(spacing=4)
            content.append(Gtk.Image(gicon=mount.get_symbolic_icon()))
            content.append(Gtk.Label(label=mount.get_name()))
            button.set_child(content)
        elif os.path.normcase(path) == os.path.normcase(
                GLib.get_home_dir()):
            content = Gtk.Box(spacing=4)
            content.append(Gtk.Image(icon_name='user-home-symbolic'))
            content.append(Gtk.Label(label=i18n.to_display_string(name)))
            button.set_child(content)
        else:
            button.set_label(i18n.to_display_string(name))
        button.connect('clicked', self._clicked, folder)
        return button

    def _clicked(self, _button: Gtk.ToggleButton, folder: Gio.File) -> None:
        below = None
        for above, each in zip(self.folders, self.folders[1:]):
            if above.equal(folder):
                below = each.get_path()
        self._go(folder.get_path() or '', below)
        # A click toggles the button off, and on the folder shown the
        # browser has nothing to show anew, which would mark it again.
        if self._shown is not None:
            self.mark(self._shown)


_SPECIAL_FOLDERS = (
    (GLib.UserDirectory.DIRECTORY_DESKTOP, 'user-desktop-symbolic'),
    (GLib.UserDirectory.DIRECTORY_DOCUMENTS, 'folder-documents-symbolic'),
    (GLib.UserDirectory.DIRECTORY_DOWNLOAD, 'folder-download-symbolic'),
    (GLib.UserDirectory.DIRECTORY_PICTURES, 'folder-pictures-symbolic'),
)


def bookmarked(path: str, present: Callable[[str], bool] = os.path.isdir
               ) -> list[tuple[str, str]]:
    """The local folders in GTK's bookmarks file at <path> that are
    <present>, as (path, name) pairs: the name the bookmark gives, or the
    folder's own."""
    found = []
    try:
        with open(path, encoding='utf-8', errors='replace') as bookmarks:
            lines = bookmarks.read().splitlines()
    except OSError:
        return []
    for line in lines:
        uri, _space, name = line.strip().partition(' ')
        if not uri.startswith('file://'):
            continue
        folder = Gio.File.new_for_uri(uri).get_path()
        if folder is not None and present(folder):
            found.append((folder, name or os.path.basename(folder) or folder))
    return found


def add_bookmarks(path: str, folders: list[str]) -> None:
    """Put <folders> at the top of GTK's bookmarks file at <path>, as
    GTK's chooser does, leaving out those bookmarked already."""
    try:
        # As bytes: a name in a line need not be UTF-8, and is kept as
        # it is.
        with open(path, 'rb') as old:
            lines = old.read().splitlines()
    except FileNotFoundError:
        lines = []
    there = {Gio.File.new_for_uri(line.partition(b' ')[0].decode(
        'ascii', 'replace')).get_path()
        for line in lines if line.startswith(b'file://')}
    new = [Gio.File.new_for_path(folder).get_uri().encode('ascii')
           for folder in folders if folder not in there]
    if not new:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with tools.atomic_write(path, binary=True) as bookmarks:
        bookmarks.write(b'\n'.join(new + lines) + b'\n')


def edit_bookmark(path: str, folder: str, name: str | None) -> None:
    """Rename <folder>'s bookmark in GTK's bookmarks file at <path> to
    <name>, the folder's own name for an empty one, or remove it for
    None, as GTK's places do."""
    try:
        with open(path, 'rb') as old:
            lines = old.read().splitlines()
    except FileNotFoundError:
        return
    uri = Gio.File.new_for_path(folder).get_uri().encode('ascii')
    kept = []
    for line in lines:
        # By the folder, as bookmarked() lists it: the line's location
        # may be written another way, with a trailing slash or other
        # escapes.
        if not line.startswith(b'file://') or Gio.File.new_for_uri(
                line.partition(b' ')[0].decode('ascii', 'replace')
                ).get_path() != folder:
            kept.append(line)
        elif name is not None:
            kept.append(uri + b' ' + name.encode('utf-8') if name else uri)
    with tools.atomic_write(path, binary=True) as bookmarks:
        bookmarks.write(b''.join(line + b'\n' for line in kept))


def _launched(launcher: GObject.Object | None, result: Gio.AsyncResult,
              _data: object) -> None:
    """The file manager's answer: a desktop without one, or a choice
    of program turned down, leaves nothing to say in the chooser."""
    try:
        cast(Gtk.FileLauncher, launcher).open_containing_folder_finish(
            result)
    except GLib.Error as error:
        log.debug('Could not show the folder: %s', error.message)


class _Generation:

    """Which run of a thread's work is still wanted, bumped each time
    one stops being: the thread reads it where it would otherwise read
    the browser, whose last reference it could then be the one to drop,
    away from the main thread, when the window closed meanwhile."""

    def __init__(self) -> None:
        self.value = 0

    def next(self) -> int:
        self.value += 1
        return self.value


def _hand_over[**P](browser: "weakref.ref[FileBrowser]",
                    method: "Callable[Concatenate[FileBrowser, P], bool]",
                    *args: P.args, **kwargs: P.kwargs) -> bool:
    """Give the browser, if still there, what one of its threads found:
    the threads hold it by a weak reference, so that a walk stuck in a
    dead mount does not keep a closed chooser alive."""
    found = browser()
    if found is not None:
        method(found, *args, **kwargs)
    return GLib.SOURCE_REMOVE


def _look_for_bookmarks(places: "weakref.ref[_Places]", folders: list[str],
                        generation: int) -> None:
    """Hand <places> which of <folders> are gone.  By a weak reference,
    as the browser's threads hold the browser (_Generation)."""
    missing = {folder for folder in folders if not os.path.isdir(folder)}
    GLib.idle_add(_places_checked, places, generation, missing)


def _places_checked(places: "weakref.ref[_Places]", generation: int,
                    missing: set[str]) -> bool:
    found = places()
    if found is not None:
        found._bookmarks_checked(generation, missing)
    return GLib.SOURCE_REMOVE


class _Places(Gtk.Box):

    """The places to go to at once: home and the folders the desktop
    names in it, GTK's bookmarks, mounted drives, the top.  A right
    click offers what GTK's places do for the one clicked."""

    __gtype_name__ = 'MComixPlaces'

    #: GTK's bookmarks, which Files and GTK's chooser share.
    bookmarks_file = os.path.join(GLib.get_user_config_dir(), 'gtk-3.0',
                                  'bookmarks')

    def __init__(self, go: Callable[[str], None],
                 recent: Callable[[], None]) -> None:
        super().__init__()
        self._go = go
        self._recent = recent
        self.add_css_class('sidebar')
        self.listing = Gtk.ListBox()
        self.listing.add_css_class('navigation-sidebar')
        self.listing.set_header_func(self._separate)
        self.listing.connect('row-activated', self._activated)
        self.scrolled = Gtk.ScrolledWindow(
            child=self.listing, hscrollbar_policy=Gtk.PolicyType.NEVER,
            hexpand=True)
        self.append(self.scrolled)
        #: The place shown: a folder, or None for the recent files.
        self._folder: Gio.File | None = None
        self._monitor = Gio.VolumeMonitor.get()
        self._handlers = [self._monitor.connect(signal, self._mounts_changed)
                          for signal in ('mount-added', 'mount-removed',
                                         'volume-added', 'volume-removed')]
        #: What tells of a change to the bookmarks file, as another
        #: program makes it, and the file it watches.
        self._bookmarks_monitor: Gio.FileMonitor | None = None
        self._watched = ''
        #: How wide the places are until the line beside them is moved,
        #: once measured in the window.
        self.natural_width = 148
        #: The bookmarks as the file said them when last listed.
        self._bookmarks_read: list[tuple[str, str]] = []
        #: The bookmarked folders and the drives, by path, as last
        #: listed.
        self._bookmarked: set[str] = set()
        #: Those of them listed as bookmarks, not as Home, a folder the
        #: desktop names or a drive.
        self._bookmark_rows: set[str] = set()
        self._mounts: dict[str, Gio.Mount] = {}
        #: The bookmarked folders found missing, which are not listed.
        #: They are looked for away from the main loop, as GTK's
        #: sidebar does: one on a mount that no longer answers would
        #: otherwise hang the window.
        self._missing: set[str] = set()
        self._check_generation = 0
        #: Whether a look is under way, and whether the places were
        #: listed anew meanwhile.  One look at a time: each waits as
        #: long as a dead mount does, and a fill() each time the
        #: bookmarks, mounts or drives changed started another beside
        #: it, which piled up behind the same mount.
        self._checking = False
        self._check_again = False
        #: The place right-clicked, while its menu is open.
        self._clicked: Gtk.ListBoxRow | None = None
        self._actions = Gio.SimpleActionGroup()
        self._action_handlers: list[tuple[Gio.SimpleAction, int]] = []
        for name, act in (('open', self._open), ('copy', self._copy),
                          ('add-bookmark', self._add_bookmark),
                          ('rename', self._rename),
                          ('remove', self._remove),
                          ('unmount', self._unmount),
                          ('eject', self._eject)):
            action = Gio.SimpleAction.new(name, None)
            self._action_handlers.append(
                (action, action.connect('activate', act)))
            self._actions.add_action(action)
        self.insert_action_group('places', self._actions)
        # GTK's places' menu, in its words; what does not apply to the
        # place is left out.
        model = Gio.Menu()
        for label, name in ((_gtk('_Open'), 'open'),
                            (_gtk('_Add Bookmark'), 'add-bookmark'),
                            (_gtk('_Rename'), 'rename'),
                            (_gtk('_Remove'), 'remove'),
                            (_gtk('_Copy Location'), 'copy'),
                            (_gtk('_Unmount'), 'unmount'),
                            (_gtk('_Eject'), 'eject')):
            item = Gio.MenuItem.new(label, 'places.' + name)
            item.set_attribute_value('hidden-when',
                                     GLib.Variant('s', 'action-disabled'))
            model.append_item(item)
        #: The menu, built when first opened.
        self._menu_model = model
        self._menu: Gtk.PopoverMenu | None = None
        clicks = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        clicks.connect('pressed', self._menu_pressed)
        self.listing.add_controller(clicks)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._menu_key)
        self.listing.add_controller(keys)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect('drop', self._dropped)
        self.listing.add_controller(drop)
        self.fill()

    def places(self) -> list[list[tuple[str, str, Gio.Icon | str]]]:
        """What the pane lists, as (path, name, icon), each path once, in
        groups as GTK's chooser has them: home and the folders the
        desktop names in it, the bookmarks, the drives mounted, the
        top."""
        home = GLib.get_home_dir()
        folders: list[tuple[str, str, Gio.Icon | str]] = [
            (home, _('Home'), 'user-home-symbolic')]
        for kind, icon in _SPECIAL_FOLDERS:
            folder = GLib.get_user_special_dir(kind)
            if folder and os.path.isdir(folder):
                folders.append((folder, os.path.basename(folder), icon))
        bookmarks: list[tuple[str, str, Gio.Icon | str]] = [
            (folder, name, 'folder-symbolic')
            for folder, name in bookmarked(
                self.bookmarks_file,
                lambda folder: folder not in self._missing)]
        self._bookmarked = {folder for folder, _name, _icon in bookmarks}
        self._bookmark_rows = set()
        mounts: list[tuple[str, str, Gio.Icon | str]] = []
        self._mounts = {}
        for mount in self._monitor.get_mounts():
            folder = mount.get_root().get_path()
            if folder is not None:
                mounts.append((folder, mount.get_name(),
                               mount.get_symbolic_icon()))
                self._mounts[folder] = mount
        top: list[tuple[str, str, Gio.Icon | str]] = []
        if sys.platform == 'win32':
            for drive in os.listdrives():
                top.append((drive, drive, 'drive-harddisk-symbolic'))
        else:
            top.append((os.sep, _('Computer'), 'drive-harddisk-symbolic'))
        seen: set[str] = set()
        groups = []
        for group in (folders, bookmarks, mounts, top):
            unique = []
            for place in group:
                key = _place_key(place[0])
                if key not in seen:
                    seen.add(key)
                    unique.append(place)
                    if group is bookmarks:
                        self._bookmark_rows.add(place[0])
            if unique:
                groups.append(unique)
        return groups

    def fill(self, check: bool = True) -> None:
        """List the places anew, and look for the bookmarked folders
        again unless not to <check>."""
        self.listing.remove_all()
        places = self.places()
        self._bookmarks_read = bookmarked(self.bookmarks_file,
                                          lambda _folder: True)
        self._watch_bookmarks()
        if check:
            self._check_bookmarks()
        # The recent files go with home's folders.
        recent: list[tuple[str | None, str, Gio.Icon | str]] = (
            [(None, _('Recent'), 'document-open-recent-symbolic')]
            if recent_files_enabled() else [])
        groups: list[list[tuple[str | None, str, Gio.Icon | str]]] = [
            [*recent, *places[0]]]
        groups.extend([*group] for group in places[1:])
        volumes = self._volumes()
        if volumes:
            # With the drives mounted, or else before the top.
            drives = next(
                (group for group in groups
                 if all(path in self._mounts for path, _name, _icon in group)),
                None)
            if drives is None:
                drives = []
                groups.insert(len(groups) - 1, drives)
            start = len(drives)
            drives.extend((None, volume.get_name(), volume.get_symbolic_icon())
                          for volume in volumes)
        for number, group in enumerate(groups):
            for index, (path, name, icon) in enumerate(group):
                row = Gtk.Box()
                image = (Gtk.Image.new_from_icon_name(icon)
                         if isinstance(icon, str)
                         else Gtk.Image.new_from_gicon(icon))
                image.add_css_class('sidebar-icon')
                row.append(image)
                label = Gtk.Label(label=i18n.to_display_string(name), xalign=0,
                                  ellipsize=Pango.EllipsizeMode.END)
                label.add_css_class('sidebar-label')
                row.append(label)
                # Built as GTK's chooser builds its places, which the
                # themes pad.
                item = Gtk.ListBoxRow(
                    child=Gtk.Revealer(child=row, reveal_child=True),
                    tooltip_text=None if path is None else i18n.to_display_string(path))
                item.path = path  # type: ignore[attr-defined]
                item.group = number  # type: ignore[attr-defined]
                #: The drive to mount for the place, which has no folder
                #: until it is mounted.
                item.volume = (  # type: ignore[attr-defined]
                    volumes[index - start] if volumes and group is drives
                    and index >= start else None)
                self.listing.append(item)
        if self.get_root() is not None:
            self.measure_width()
        self.set_size_request(48, -1)
        self.mark(self._folder)

    def _volumes(self) -> list[Gio.Volume]:
        """The drives that are there and not mounted, which GTK's places
        list too and mount when chosen."""
        return [volume for volume in self._monitor.get_volumes()
                if volume.get_mount() is None and volume.can_mount()]

    def measure_width(self) -> int:
        """How wide the places are until the line beside them is moved:
        as wide as the names, with room for a scroll bar the desktop
        does not lay over them, within the widths of GTK's chooser's
        places.  A longer name is cut short, and the line beside the
        places moves to widen them, or to narrow them down to the icons.
        Measured in the window, where a theme's rules for the chooser
        reach the places; measured before, they were missed."""
        natural = self.listing.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        if not (self.scrolled.get_overlay_scrolling()
                and self.get_settings().props.gtk_overlay_scrolling):
            natural += self.scrolled.get_vscrollbar().measure(
                Gtk.Orientation.HORIZONTAL, -1)[1]
        self.natural_width = min(max(natural, 148), 260)
        return self.natural_width

    @staticmethod
    def _separate(row: Gtk.ListBoxRow, before: Gtk.ListBoxRow | None) -> None:
        """A line above the first place of each group but the first."""
        first = (before is not None
                 and row.group != before.group)  # type: ignore[attr-defined]
        if first and row.get_header() is None:
            row.set_header(Gtk.Separator())
        elif not first and row.get_header() is not None:
            row.set_header(None)

    def bookmark(self, number: int) -> str | None:
        """The folder of the bookmark <number> places down, counted from
        0, as the pane lists the bookmarks."""
        folders = [row.path for row in self.rows()  # type: ignore[attr-defined]
                   if row.path in self._bookmark_rows]  # type: ignore[attr-defined]
        return folders[number] if number < len(folders) else None

    def take_focus(self) -> None:
        """Give the place selected the focus, or else the first."""
        row = self.listing.get_selected_row() \
            or self.listing.get_row_at_index(0)
        if row is not None:
            row.grab_focus()

    def rows(self) -> list[Gtk.ListBoxRow]:
        rows = []
        index = 0
        while (row := self.listing.get_row_at_index(index)) is not None:
            rows.append(row)
            index += 1
        return rows

    def mark(self, folder: Gio.File | None) -> None:
        """Select the place that is <folder>, or the recent files for
        None, or nothing."""
        self._folder = folder
        for row in self.rows():
            path = row.path  # type: ignore[attr-defined]
            if row.volume is not None:  # type: ignore[attr-defined]
                continue
            if (path is None if folder is None
                    else path is not None
                    and folder.equal(Gio.File.new_for_path(path))):
                self.listing.select_row(row)
                return
        self.listing.unselect_all()

    def _activated(self, _listing: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        path = row.path  # type: ignore[attr-defined]
        volume = row.volume  # type: ignore[attr-defined]
        if volume is not None:
            volume.mount(Gio.MountMountFlags.NONE, self._mount_operation(),
                         None, self._mounted, None)
        elif path is None:
            self._recent()
        else:
            self._go(path)

    def _mounted(self, volume: Gio.Volume, result: Gio.AsyncResult,
                 _data: None) -> None:
        """Go to the drive just mounted."""
        try:
            volume.mount_finish(result)
        except GLib.Error as error:
            self._mount_failed(_gtk('Unable to access “%s”'), volume, error)
            return
        mount = volume.get_mount()
        path = None if mount is None else mount.get_root().get_path()
        if path is not None:
            self._go(path)

    def _mounts_changed(self, *_args: object) -> None:
        self.fill()

    def _watch_bookmarks(self) -> None:
        """Watch the bookmarks file, as GTK's chooser does, for a
        bookmark another program adds or removes while the places are
        shown."""
        if self._watched == self.bookmarks_file:
            return
        self._unwatch_bookmarks()
        self._watched = self.bookmarks_file
        try:
            monitor = Gio.File.new_for_path(self._watched).monitor_file(
                Gio.FileMonitorFlags.NONE, None)
        except GLib.Error:
            return
        monitor.connect('changed', self._bookmarks_changed)
        self._bookmarks_monitor = monitor

    def _unwatch_bookmarks(self) -> None:
        if self._bookmarks_monitor is not None:
            self._bookmarks_monitor.cancel()
            GObject.signal_handlers_destroy(self._bookmarks_monitor)
            self._bookmarks_monitor = None

    def _bookmarks_changed(self, _monitor: Gio.FileMonitor, _file: Gio.File,
                           _other: Gio.File | None,
                           event: Gio.FileMonitorEvent) -> None:
        # A file rewritten in place says CHANGED as each piece is
        # written, and CHANGES_DONE_HINT once; one replaced, as GLib
        # replaces it, says CREATED.  The places are listed anew only
        # where the bookmarks changed, not after MComix' own change,
        # listed already, so as not to take the rows from under a menu.
        if event in (Gio.FileMonitorEvent.CHANGES_DONE_HINT,
                     Gio.FileMonitorEvent.CREATED,
                     Gio.FileMonitorEvent.DELETED) \
                and bookmarked(self.bookmarks_file, lambda _folder: True) \
                != self._bookmarks_read:
            self.fill()

    def _check_bookmarks(self) -> None:
        if self._checking:
            self._check_again = True
            return
        self._checking = True
        self._check_generation += 1
        generation = self._check_generation
        folders = [folder for folder, _name in
                   bookmarked(self.bookmarks_file, lambda _folder: True)]

        threading.Thread(target=_look_for_bookmarks, daemon=True,
                         args=(weakref.ref(self), folders, generation)
                         ).start()

    def _bookmarks_checked(self, generation: int, missing: set[str]) -> bool:
        if generation != self._check_generation:
            # Released, or stale.
            return GLib.SOURCE_REMOVE
        self._checking = False
        if self._check_again:
            # What was looked for may have changed meanwhile.
            self._check_again = False
            self._check_bookmarks()
            return GLib.SOURCE_REMOVE
        if missing != self._missing:
            self._missing = missing
            self.fill(check=False)
        return GLib.SOURCE_REMOVE

    def _menu_pressed(self, gesture: Gtk.GestureClick, _n_press: int,
                      x: float, y: float) -> None:
        """Open the menu for the place clicked, with what applies to it:
        a bookmark is renamed or removed, a drive unmounted or ejected,
        and a folder not bookmarked yet bookmarked."""
        row = self.listing.get_row_at_y(int(y))
        if row is None:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._menu_for(row, x, y)

    def _menu_key(self, _controller: Gtk.EventControllerKey, keyval: int,
                  _keycode: int, state: Gdk.ModifierType) -> bool:
        """The menu from the keyboard, for the place with the focus."""
        row = self.listing.get_focus_child()
        if not widgets.menu_key(keyval, state) \
                or not isinstance(row, Gtk.ListBoxRow):
            return False
        self._menu_for(row, *_below(row, self.listing))
        return True

    def _menu_for(self, row: Gtk.ListBoxRow, x: float, y: float) -> None:
        """Open the menu for the place in <row>, at (<x>, <y>) in the
        list."""
        self._clicked = row
        path = row.path  # type: ignore[attr-defined]
        mount = self._mounts.get(path) if path is not None else None
        for name, enabled in (
                ('open', True),
                ('copy', path is not None),
                ('add-bookmark',
                 path is not None and path not in self._bookmarked),
                # Only on a row that is the bookmark: one for Home, say,
                # is listed as Home, and renaming it would change
                # nothing there.
                ('rename', path in self._bookmark_rows),
                ('remove', path in self._bookmark_rows),
                ('unmount', mount is not None and mount.can_unmount()),
                ('eject', mount is not None and mount.can_eject())):
            cast(Gio.SimpleAction, self._actions.lookup_action(
                name)).set_enabled(enabled)
        if self._menu is None:
            self._menu = widgets.context_menu(self._menu_model)
            self._menu.set_parent(self)
        widgets.popup_at(self._menu, self.listing, x, y)

    def _clicked_path(self) -> str | None:
        if self._clicked is None:
            return None
        return cast(str | None, self._clicked.path)  # type: ignore[attr-defined]

    def _open(self, *_args: object) -> None:
        if self._clicked is not None:
            self._activated(self.listing, self._clicked)

    def _copy(self, *_args: object) -> None:
        path = self._clicked_path()
        if path is not None:
            self.get_clipboard().set_content(_paths_content([path]))

    def _dropped(self, _target: Gtk.DropTarget, files: Gdk.FileList,
                 _x: float, _y: float) -> bool:
        """Bookmark the folders dropped, as GTK's places do a folder
        dropped between them.  Nothing is moved or copied into the place
        dropped on, as GTK's do with a file: the chooser is for picking
        files, and a drop that misses its place would move them."""
        folders = [path for path in (each.get_path()
                                     for each in files.get_files())
                   if path is not None and os.path.isdir(path)]
        if not folders:
            return False
        add_bookmarks(self.bookmarks_file, folders)
        self.fill()
        return True

    def _add_bookmark(self, *_args: object) -> None:
        path = self._clicked_path()
        if path is not None:
            add_bookmarks(self.bookmarks_file, [path])
            self.fill()

    def _remove(self, *_args: object) -> None:
        path = self._clicked_path()
        if path is not None:
            edit_bookmark(self.bookmarks_file, path, None)
            self.fill()

    def _rename(self, *_args: object) -> None:
        """Ask for the bookmark's new name beside it, as GTK's places do;
        Enter or Rename gives it, an empty one the folder's own."""
        row, path = self._clicked, self._clicked_path()
        if row is None or path is None:
            return
        label = next(child for child in widgets.descendants(row)
                     if isinstance(child, Gtk.Label))
        popover, entry, button = _renaming_popover(label.get_text(),
                                                   _gtk('Name'))
        popover.set_parent(row)

        def done(*_args: object) -> None:
            edit_bookmark(self.bookmarks_file, path, entry.get_text().strip())
            popover.popdown()
            self.fill()

        button.connect('clicked', done)
        entry.connect('activate', done)
        popover.connect('closed', self._rename_closed)
        popover.popup()

    def _rename_closed(self, popover: Gtk.Popover) -> None:
        # After it has shut, which a row the listing removes may not
        # wait for.
        GLib.idle_add(popover.unparent)

    def _unmount(self, *_args: object) -> None:
        mount = self._mounts.get(self._clicked_path() or '')
        if mount is not None:
            mount.unmount_with_operation(
                Gio.MountUnmountFlags.NONE, self._mount_operation(), None,
                self._unmounted, None)

    def _eject(self, *_args: object) -> None:
        mount = self._mounts.get(self._clicked_path() or '')
        if mount is not None:
            mount.eject_with_operation(
                Gio.MountUnmountFlags.NONE, self._mount_operation(), None,
                self._ejected, None)

    def _unmounted(self, mount: Gio.Mount, result: Gio.AsyncResult,
                   _data: None) -> None:
        try:
            mount.unmount_with_operation_finish(result)
        except GLib.Error as error:
            self._mount_failed(_gtk('Unable to unmount “%s”'), mount, error)

    def _ejected(self, mount: Gio.Mount, result: Gio.AsyncResult,
                 _data: None) -> None:
        try:
            mount.eject_with_operation_finish(result)
        except GLib.Error as error:
            self._mount_failed(_gtk('Unable to eject “%s”'), mount, error)

    def _mount_failed(self, what: str, mount: Gio.Mount | Gio.Volume,
                      error: GLib.Error) -> None:
        """Say why the drive could not be mounted or let go of, as GTK's
        places do; not when its question was answered already."""
        if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED):
            return
        root = self.get_root()
        dialog = message_dialog.MessageDialog(
            root if isinstance(root, Gtk.Window) else None,
            buttons=Gtk.ButtonsType.OK, modal=True)
        dialog.set_text(what % mount.get_name(), error.message)
        dialog.run_async(lambda _response: None)

    def _mount_operation(self) -> Gtk.MountOperation:
        """What asks, over the chooser, for a drive's password, or which
        programs to stop when the drive is busy."""
        root = self.get_root()
        return Gtk.MountOperation(
            parent=root if isinstance(root, Gtk.Window) else None)

    def release(self) -> None:
        self._check_generation += 1
        self._unwatch_bookmarks()
        for handler in self._handlers:
            self._monitor.disconnect(handler)
        self._handlers = []
        for action, handler in self._action_handlers:
            action.disconnect(handler)
        self._action_handlers = []
        self._clicked = None
        if self._menu is not None and self._menu.get_parent() is not None:
            self._menu.unparent()
        # The browser's methods, as for the path bar.
        self._go = _nowhere
        self._recent = _nothing


_Places.set_css_name('placessidebar')


class FileBrowser(Gtk.Box, widgets.Releasable):

    """The files of one folder, folders first, to pick one or several of.

    It lists the folder as Gio reads it, in the background, and keeps up
    with what changes in it while it is shown.  Enter or a double click
    on a folder goes into it; on a file, it says 'file-activated'.
    """

    __gtype_name__ = 'MComixFileBrowser'

    __gsignals__ = {
        # What is selected changed.
        'selection-changed': (GObject.SignalFlags.RUN_LAST, None, ()),
        # What typed_path() answers may have changed: the location entry
        # was shown, hidden or typed into.
        'typed-changed': (GObject.SignalFlags.RUN_LAST, None, ()),
        # A file was opened with Enter or a double click: its path, as
        # an object, since a name that is not UTF-8 is no GTK string.
        'file-activated': (GObject.SignalFlags.RUN_LAST, None, (object,)),
    }

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._show_hidden = False
        self._file_filter: Gtk.FileFilter | None = None
        #: The names to select once the folder has loaded, the first
        #: of them focused.
        self._to_select: list[str] = []
        #: Whether a search's walk is under way.
        self._walking = False
        #: What turns the spinner on once a search has walked a while.
        self._spinner_source = 0
        #: What asks what a file dropped is, until it answers.
        self._drop_query: Gio.Cancellable | None = None
        #: The file just renamed, to be selected once it is listed.
        self._renamed: Gio.File | None = None

        self._directory = Gtk.DirectoryList(attributes=_ATTRIBUTES,
                                            monitored=True)
        self._directory_handlers = [self._directory.connect(
            'notify::loading', self._loading_changed)]
        self._filter = Gtk.CustomFilter.new(self._shows)
        #: What a search found below the folder shown.
        self._found = Gio.ListStore(item_type=Gio.FileInfo)
        #: The search's words, folded (_folded()); none while not
        #: searching.
        self._search: tuple[str, ...] = ()
        #: Raised to tell a search's walk that it is no longer wanted.
        self._search_generation = _Generation()
        #: The name _name_selected() last put in the location entry,
        #: which goes again with the file it named; a name typed stays.
        self._named: str | None = None
        sources = Gio.ListStore(item_type=Gio.ListModel)  # type: ignore[type-var, type-abstract]
        sources.append(self._directory)
        sources.append(self._found)
        #: The files used of late, shown in place of a folder.
        self._recent = Gio.ListStore(item_type=Gio.FileInfo)
        self._showing_recent = False
        #: Counts the listings of the recent files, which are looked up
        #: away from the main loop: one on a mount that no longer
        #: answers would otherwise hang the window.
        self._recent_generation = _Generation()
        self._recent_loading = False
        sources.append(self._recent)
        #: Where the recent files come from.
        self.recent_manager = Gtk.RecentManager.get_default()
        self._sorted = Gtk.SortListModel(model=Gtk.FilterListModel(
            model=Gtk.FlattenListModel(model=sources), filter=self._filter))
        #: What the selection model says to the browser, until it is
        #: replaced or released.
        self._selection_handlers: list[int] = []
        self.listing = _Listing()
        self.listing.connect('activate', self._activated)
        #: The same files as a grid, in the same order and selection.
        grid_cells = Gtk.SignalListItemFactory()
        grid_cells.connect('setup', self._setup_grid_cell)
        grid_cells.connect('bind', self._bind_grid_cell)
        self.grid = _Grid(factory=grid_cells, max_columns=16)
        self.grid.connect('activate', self._activated)
        # Named as the views of GTK's chooser are not, which a screen
        # reader otherwise reads as a list or grid of nothing in
        # particular.
        for view in (self.listing, self.grid):
            _label(view, _('Files'))
        #: Whether the files are shown as a grid, rather than a list.
        self._grid_shown = False
        # Several files at once, as both dialogs choose them.
        self._set_selection(Gtk.MultiSelection())

        #: Each name's sort key, in the order the reader has pages put
        #: in by name.  For the folder shown.
        self._name_keys: dict[
            str, tools.NaturalKey | tuple[bytes, tools.NaturalKey]] = {}
        #: What each column sorts by.
        self._sort_by: dict[Gtk.ColumnViewColumn, SortBy] = {}
        #: The text each name's key is sorted by in C.
        self._name_texts: dict[str, str] = {}
        name = self._add_column(_('Name'), self._bind_name, self._setup_name,
                                SortBy(self._name_key, text=self._name_text))
        name.set_expand(True)
        self.size_column = self._add_column(
            _('Size'), self._bind_size, self._setup_figure,
            SortBy(_size_key, number=True))
        self.type_column = self._add_column(
            _('Type'), self._bind_type, self._setup_type,
            SortBy(lambda info: tools.natural_key(type_text(info))))
        settings = chooser_settings.store()
        #: Whether the Modified column gives the time beside the date,
        #: and the time on a 12-hour clock.
        self._show_time = settings.get_str('date-format') == 'with-time'
        self._twelve_hour = settings.get_str('clock-format') == '12h'
        modified = self._modified_column = self._add_column(
            _('Modified'), self._bind_modified, self._setup_figure,
            SortBy(_modified_key, number=True))
        #: The columns a sort is kept by, under the names GTK's settings
        #: give them.
        self._sort_columns = {'name': name, 'size': self.size_column,
                              'type': self.type_column, 'modified': modified}
        self.size_column.set_visible(settings.get_bool('show-size-column'))
        self.type_column.set_visible(settings.get_bool('show-type-column'))
        #: Where below the folder shown a search found each file.
        self.folder_column = self._add_column(
            _('Folder'), self._bind_folder, self._setup_folder,
            SortBy(self._folder_of_key))
        self.folder_column.set_visible(False)
        # Folders first, whichever column the files are sorted by,
        # unless the reader chose otherwise.
        self._folders_first = settings.get_bool('sort-directories-first')
        self._folder_sorter = SortBy(
            lambda info: int(_folder_key(info)), number=True).sorter()
        # Files of one size or date by name, not in the order the disk
        # lists them, which changes as files come and go.
        self._tiebreak = SortBy(self._tiebreak_key,
                                text=self._tiebreak_text).sorter()
        #: How the column view sorts: by the heading clicked last.
        self._column_sorter = cast(Gtk.ColumnViewSorter,
                                   self.listing.get_sorter())
        self._sort_handler = self._column_sorter.connect(
            'changed', self._sort_changed)
        # A column view sorts nothing until a heading is clicked.
        self._sort_as_kept()

        #: Where the folder is: a button for each folder on the way, or
        #: the path typed in place of them.
        self.path_bar = _PathBar(self._go_from_bar)
        self.location_entry = Gtk.Entry(hexpand=True)
        _label(self.location_entry, _gtk('Location'))
        self.location_entry.connect('activate', self._location_typed)
        self.location_entry.connect('changed', self._location_changed)
        typing = Gtk.EventControllerKey()
        # Before the entry's own handling, which moves the focus on Tab.
        typing.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        typing.connect('key-pressed', self._location_key)
        self.location_entry.add_controller(typing)
        self.search_entry = Gtk.SearchEntry(placeholder_text=_('Search'),
                                            hexpand=True)
        # A placeholder is gone once something is typed.
        _label(self.search_entry, _('Search'))
        self.search_entry.connect('search-changed', self._search_changed)
        self.search_entry.connect('stop-search', self._search_stopped)
        down = Gtk.EventControllerKey()
        down.connect('key-pressed', self._search_key)
        self.search_entry.add_controller(down)
        #: The path bar, or in its place the path typed or the search,
        #: as in GTK's chooser.
        self._where = Gtk.Stack()
        self._where.add_child(self.path_bar)
        self._where.add_child(self.location_entry)
        self._where.add_child(self.search_entry)
        self._where.connect('notify::visible-child',
                            lambda *_args: self.emit('typed-changed'))
        #: Shows the search in place of the path bar while it is down.
        self.search_button = Gtk.ToggleButton(
            icon_name='edit-find-symbolic', tooltip_text=_('Search'))
        self.search_button.connect('toggled', self._search_toggled)
        top = Gtk.Box(spacing=6, margin_top=6, margin_bottom=6,
                      margin_start=6, margin_end=6)
        #: Shows the files as a grid or as a list, as in GTK's chooser.
        self.view_button = Gtk.Button()
        self.view_button.connect('clicked', self._view_clicked)
        #: Turns while a search walks the folders below, as in GTK's
        #: chooser.
        self.search_spinner = Gtk.Spinner(visible=False)
        top.append(self._where)
        top.append(self.search_spinner)
        top.append(self.view_button)
        top.append(self.search_button)
        # Set off from the dialog as in GTK's chooser: the path bar and
        # the list on the background of a view.
        header = Gtk.Box(name='pathbarbox')
        header.add_css_class('view')
        header.append(top)
        browsing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        browsing.append(header)

        #: The list or the grid, whichever is shown.
        self._views = Gtk.Stack(vexpand=True, hexpand=True)
        for view in (self.listing, self.grid):
            self._views.add_child(Gtk.ScrolledWindow(
                child=view, hscrollbar_policy=Gtk.PolicyType.NEVER))
        #: Why the folder shows nothing, where it could not be read.
        self.problem = Gtk.Label(wrap=True, visible=False,
                                 justify=Gtk.Justification.CENTER,
                                 margin_start=12, margin_end=12)
        self.problem.add_css_class('dim-label')
        #: What a search that found nothing shows, as GTK's chooser does.
        self.no_results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                  spacing=12, visible=False,
                                  halign=Gtk.Align.CENTER,
                                  valign=Gtk.Align.CENTER)
        self.no_results.add_css_class('dim-label')
        self.no_results.append(Gtk.Image(icon_name='edit-find-symbolic',
                                         pixel_size=72))
        heading = Gtk.Label(label=_gtk('No Results Found'),
                            attributes=Pango.AttrList.from_string(
                                '0 -1 weight bold, 0 -1 scale 1.44'))
        self.no_results.append(heading)
        self.no_results.append(Gtk.Label(label=_gtk('Try a different search')))
        listed = Gtk.Overlay(child=self._views)
        listed.add_css_class('view')
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect('drop', self._dropped)
        listed.add_controller(drop)
        listed.add_overlay(self.problem)
        listed.add_overlay(self.no_results)
        browsing.append(listed)
        #: The filters to choose from, in the order added, and their names
        #: as the drop-down shows them.
        self._filters: list[Gtk.FileFilter] = []
        self._filter_names = Gtk.StringList()
        self.filter_choice = Gtk.DropDown(
            model=self._filter_names, visible=False,
            tooltip_text=_gtk('Select which types of files are shown'))
        _label(self.filter_choice, _gtk('Filter'))
        self.filter_choice.connect('notify::selected', self._filter_chosen)
        #: The row under the list: the filters at its start, and room at
        #: its end for the buttons of the dialog the browser is in.
        self.bottom = Gtk.Box(spacing=6, margin_top=6, margin_bottom=6,
                              margin_start=6, margin_end=6)
        self.bottom.append(self.filter_choice)
        # Pushes what the dialog adds to the end of the row, the
        # filters staying at its start.
        self.bottom.append(Gtk.Box(hexpand=True))
        browsing.append(self.bottom)
        #: The places to go to at once: home, its folders, bookmarks,
        #: drives.
        self.places = _Places(self.set_current_folder, self.show_recent)
        self._paned = Gtk.Paned(start_child=self.places, end_child=browsing,
                                resize_start_child=False,
                                shrink_start_child=False,
                                # Nor the list, as in GTK's chooser: the
                                # line dragged right cut off the filter
                                # and the dialog's buttons under it.
                                shrink_end_child=False, vexpand=True)
        # Where the line was left the last time, as GTK's chooser keeps
        # it, or as wide as the places' names, once they can be measured
        # (do_realize).
        width = settings.get_int('sidebar-width')
        #: Whether the line beside the places has been put in place.
        self._width_placed = width > 0
        self._paned.set_position(width if width > 0
                                 else self.places.natural_width)
        self.append(self._paned)
        self._directory_handlers.append(self._directory.connect(
            'notify::error', self._error_changed))
        self._directory_handlers.append(self._directory.connect(
            'notify::loading', lambda *_args: self._show_search_state()))
        # Whatever changes what is listed - the filter, the files coming
        # and going, the recent files still arriving - says again
        # whether the search found nothing.
        self._sorted_handler = self._sorted.connect(
            'items-changed', self._items_changed)

        #: The menus' ticks, and what each says to the browser, until it
        #: is released.
        self._toggle_handlers: list[tuple[Gio.SimpleAction, int]] = []
        #: The menu, built when first opened.
        self._menu_model = self._build_menu()
        self._menu: Gtk.PopoverMenu | None = None
        #: The question of a file's new name, while it is asked.
        self._renaming: Gtk.Popover | None = None
        self._menu_point: tuple[Gtk.Widget, float, float] = (self._views,
                                                             0, 0)
        #: The input methods of the list and the grid, and what each
        #: hands over.
        self._composers: list[tuple[Gtk.IMContext, int]] = []
        for view in (self.listing, self.grid):
            # Tab leaves the list for the filter and the buttons, where
            # it stepped through every row: the arrows go from row to
            # row.  GTK's chooser keeps the default.
            view.set_tab_behavior(Gtk.ListTabBehavior.ITEM)
            # Letters typed into the list go through an input method, as
            # into a text field: a dead key and the letter after it, or a
            # word composed in an input method, arrive as what they make.
            starts = Gtk.EventControllerKey()
            composer = Gtk.IMMulticontext()
            composer.set_client_widget(view)
            self._composers.append((composer, composer.connect(
                'commit', self._typed_into_list, view)))
            starts.set_im_context(composer)
            view.add_controller(starts)
            # Which an input method such as IBus composes only for.
            focus = Gtk.EventControllerFocus()
            focus.connect('enter', lambda _focus, im: im.focus_in(), composer)
            focus.connect('leave', lambda _focus, im: im.focus_out(), composer)
            view.add_controller(focus)
            up = Gtk.EventControllerKey()
            # Before the view's own handling, which keeps Up at the top.
            up.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            up.connect('key-pressed', self._up_from_the_list)
            view.add_controller(up)
            # On a row, for it; beside the rows, for the folder shown.
            clicks = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            clicks.connect('pressed', self._menu_pressed, None)
            view.add_controller(clicks)
            menu_keys = Gtk.EventControllerKey()
            menu_keys.connect('key-pressed', self._menu_key)
            view.add_controller(menu_keys)
        self.show_grid(settings.get_str('view-type') == 'grid')
        self.set_show_hidden(settings.get_bool('show-hidden'))

        keys = self._keys = Gtk.ShortcutController()
        # As GTK's chooser binds them.  A key an entry takes, as it
        # takes CTRL+V and ".", goes to the entry first.
        bindings: list[tuple[str, Callable[[], object]]] = [
            ('<Alt>Up|<Alt>KP_Up', self.go_up),
            ('<Alt>Down|<Alt>KP_Down', self.go_down),
            ('<Alt>Home|<Alt>KP_Home', self.go_home),
            ('<Alt>d', self.go_desktop),
            ('<Alt>r', self.show_recent),
            ('<Alt>p', self.places.take_focus),
            ('<Control>l', self._toggle_location),
            ('<Control>v', self._paste_location),
            ('period', functools.partial(self.show_location, '.')),
            ('slash|KP_Divide', functools.partial(self.show_location, '/')),
            ('asciitilde', functools.partial(self.show_location, '~')),
            ('<Control>f|<Alt>s|Find', self._toggle_search),
            ('<Control>h', self._toggle_hidden)]
        # ALT+1 to ALT+0: the first ten bookmarks.
        bindings.extend((f'<Alt>{(number + 1) % 10}',
                         functools.partial(self._go_to_bookmark, number))
                        for number in range(10))
        for trigger, act in bindings:
            keys.add_shortcut(Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string(trigger),
                Gtk.CallbackAction.new(self._shortcut(act))))
        self.add_controller(keys)

    def do_realize(self) -> None:
        Gtk.Box.do_realize(self)
        if not self._width_placed:
            self._width_placed = True
            self._paned.set_position(self.places.measure_width())

    @staticmethod
    def _shortcut(act: Callable[[], object]
                  ) -> Callable[[Gtk.Widget, "GLib.Variant | None"], bool]:
        def run(_widget: Gtk.Widget, _args: "GLib.Variant | None") -> bool:
            act()
            return True
        return run

    def _add_column(self, title: str, bind: _Factory, setup: _Factory,
                    sort_by: SortBy) -> Gtk.ColumnViewColumn:
        factory = Gtk.SignalListItemFactory()
        factory.connect('setup', setup)
        factory.connect('bind', bind)
        # The column's sorter makes its heading one to click; the files
        # are sorted by those _sort_by_heading() puts together.
        column = Gtk.ColumnViewColumn(title=title, factory=factory,
                                      sorter=sort_by.sorter(),
                                      resizable=True)
        self._sort_by[column] = sort_by
        self.listing.append_column(column)
        return column

    @staticmethod
    def _setup_name(_factory: Gtk.SignalListItemFactory,
                    item: Gtk.ListItem) -> None:
        row = Gtk.Box(spacing=6, hexpand=True)
        row.append(Gtk.Image())
        row.append(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END))
        cell = _Cell(row, item)
        cell.add_controller(_drag_source())
        item.set_child(cell)

    @staticmethod
    def _setup_figure(_factory: Gtk.SignalListItemFactory,
                      item: Gtk.ListItem) -> None:
        label = Gtk.Label(xalign=1, hexpand=True)
        label.add_css_class('numeric')
        item.set_child(_Cell(label, item))

    @staticmethod
    def _bind_name(_factory: Gtk.SignalListItemFactory,
                   item: Gtk.ListItem) -> None:
        info = _bound(item)
        icon = cast(Gtk.Image, _in_cell(item).get_first_child())
        show_icon(icon, info)
        label = cast(Gtk.Label, icon.get_next_sibling())
        label.set_text(info.get_display_name())

    @staticmethod
    def _bind_size(_factory: Gtk.SignalListItemFactory,
                   item: Gtk.ListItem) -> None:
        info = _bound(item)
        cast(Gtk.Label, _in_cell(item)).set_text(
            '' if is_folder(info) else tools.format_byte_size(info.get_size()))

    @staticmethod
    def _setup_type(_factory: Gtk.SignalListItemFactory,
                    item: Gtk.ListItem) -> None:
        item.set_child(_Cell(Gtk.Label(
            xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END), item))

    @staticmethod
    def _bind_type(_factory: Gtk.SignalListItemFactory,
                   item: Gtk.ListItem) -> None:
        cast(Gtk.Label, _in_cell(item)).set_text(type_text(_bound(item)))

    def _bind_modified(self, _factory: Gtk.SignalListItemFactory,
                       item: Gtk.ListItem) -> None:
        info = _bound(item)
        now = GLib.DateTime.new_now_local()
        assert now is not None
        cast(Gtk.Label, _in_cell(item)).set_text(modified_text(
            info, now, self._show_time, self._twelve_hour))

    @staticmethod
    def _setup_folder(_factory: Gtk.SignalListItemFactory,
                      item: Gtk.ListItem) -> None:
        item.set_child(_Cell(Gtk.Label(
            xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.START),
            item))

    @staticmethod
    def _setup_grid_cell(_factory: Gtk.SignalListItemFactory,
                         item: Gtk.ListItem) -> None:
        # As GTK's chooser's grid: a 96-pixel icon, up to three lines of
        # name under it.
        cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        cell.append(Gtk.Image(pixel_size=96, margin_start=6, margin_end=6))
        name = Gtk.Label(lines=3, wrap=True, max_width_chars=16,
                         wrap_mode=Pango.WrapMode.WORD_CHAR,
                         ellipsize=Pango.EllipsizeMode.MIDDLE,
                         justify=Gtk.Justification.CENTER)
        cell.append(name)
        whole = _Cell(cell, item)
        whole.add_controller(_drag_source())
        item.set_child(whole)

    @staticmethod
    def _bind_grid_cell(_factory: Gtk.SignalListItemFactory,
                        item: Gtk.ListItem) -> None:
        info = _bound(item)
        icon = cast(Gtk.Image, _in_cell(item).get_first_child())
        show_icon(icon, info)
        name = cast(Gtk.Label, icon.get_next_sibling())
        name.set_text(info.get_display_name())

    @property
    def files(self) -> "_Listing | _Grid":
        """The list or the grid, whichever is shown."""
        return self.grid if self.is_grid() else self.listing

    def is_grid(self) -> bool:
        """Whether the files are shown as a grid."""
        return self._grid_shown

    def _give_model(self) -> None:
        """Give the files to the view shown alone: the other, hidden,
        still built a cell for each file shown as the files came, went
        and were filtered."""
        grid = self._grid_shown
        self.listing.set_model(None if grid else self.listing.selection)
        self.grid.set_model(self.grid.selection if grid else None)

    def show_grid(self, grid: bool) -> None:
        """Show the files as a grid, or as a list, and keep the choice
        for the next file chooser."""
        chooser_settings.store().set('view-type', 'grid' if grid else 'list')
        focused = self.files.get_focus_child() is not None \
            or self.files.has_focus()
        view = self.grid if grid else self.listing
        self._grid_shown = grid
        self._give_model()
        self._views.set_visible_child(cast(Gtk.Widget, view.get_parent()))
        # Named for what the button switches to, as in GTK's chooser.
        self.view_button.set_icon_name(
            'view-list-symbolic' if grid else 'view-grid-symbolic')
        self.view_button.set_tooltip_text(
            _gtk('List View') if grid else _gtk('Grid View'))
        selected = view.get_selected_positions()
        if selected:
            # The whole selection stays; it went down to its first.
            view.focus_on(selected[0])
        elif focused:
            view.grab_focus()

    def _view_clicked(self, _button: Gtk.Button) -> None:
        self.show_grid(not self.is_grid())

    def focus_files(self) -> None:
        """Give the list or the grid the keyboard focus."""
        self.files.grab_focus()

    def folder_of(self, info: Gio.FileInfo) -> str:
        """The folder <info> is in, from the folder shown down: empty for
        the folder shown itself."""
        path = file_of(info).get_path()
        shown = self.get_current_folder()
        if path is None:
            return ''
        if shown is None:
            # A recent file, from anywhere: as GTK's chooser says where
            # it is, from the home folder down where it is in it.
            place = Gio.File.new_for_path(os.path.dirname(path))
            home = Gio.File.new_for_path(GLib.get_home_dir())
            if place.equal(home):
                return _('Home')
            below = home.get_relative_path(place)
            return below if below is not None else os.path.dirname(path)
        folder = os.path.relpath(os.path.dirname(path), shown)
        return '' if folder == os.curdir else folder

    def _folder_of_key(self, info: Gio.FileInfo) -> tools.NaturalKey:
        return tools.natural_key(self.folder_of(info))

    def _bind_folder(self, _factory: Gtk.SignalListItemFactory,
                     item: Gtk.ListItem) -> None:
        folder = self.folder_of(_bound(item))
        cast(Gtk.Label, _in_cell(item)).set_text(
            i18n.to_display_string(folder))

    def _name_key(self, info: Gio.FileInfo
                  ) -> tools.NaturalKey | tuple[bytes, tools.NaturalKey]:
        # The order the reader has a book's pages put in by name: GLib's,
        # as GTK's chooser orders names, where "GLib order" is chosen,
        # and the natural order otherwise.  GLib's puts "Ärger" by
        # "Apfel" rather than after "Zorro", but "P1" after "p10".
        name = info.get_name()
        key = self._name_keys.get(name)
        if key is None:
            display = info.get_display_name()
            key = self._name_keys[name] = (
                tools.glib_order_key(display)
                if prefs['sort by'] == constants.SORT_NAME_GLIB
                else tools.natural_key(display))
        return key

    def _name_text(self, info: Gio.FileInfo) -> str:
        name = info.get_name()
        text = self._name_texts.get(name)
        if text is None:
            text = self._name_texts[name] = sort_text(self._name_key(info))
        return text

    def _tiebreak_key(self, info: Gio.FileInfo) -> SortKey:
        # The recent files, until a heading is clicked, stay newest
        # first, as they came.
        if self._showing_recent \
                and self._column_sorter.get_primary_sort_column() is None:
            return ()
        return self._name_key(info)

    def _tiebreak_text(self, info: Gio.FileInfo) -> str:
        if self._showing_recent \
                and self._column_sorter.get_primary_sort_column() is None:
            return ''
        return self._name_text(info)

    def _set_selection(self, selection: Gtk.MultiSelection) -> None:
        selection.set_model(self._sorted)
        self.listing.selection = self.grid.selection = selection
        self._give_model()
        # A band dragged out over the files selects them, as GTK's
        # chooser lets it where several may be selected.
        self.listing.set_enable_rubberband(True)
        self.grid.set_enable_rubberband(True)
        # A selection model says nothing when what was selected goes
        # from the list, the whole folder's on going to another: the
        # dialog's preview stayed on a file no longer there.
        self._selection_handlers = [
            selection.connect('selection-changed', self._selection_changed),
            selection.connect('items-changed', self._selection_changed),
            selection.connect('selection-changed', self._name_selected)]

    def _selection_changed(self, *_args: object) -> None:
        self.emit('selection-changed')

    def _name_selected(self, *_args: object) -> None:
        """The location typed takes the name of a file picked in the
        list while it is shown, as in GTK's chooser; not while it is
        being typed into.  Where several are picked, or a folder, the
        name it put there goes again, so that Open takes what is
        picked; a name typed stays."""
        if self._where.get_visible_child() is not self.location_entry \
                or self.is_recent() or _focus_in(self.location_entry):
            return
        infos = self.selected_infos()
        if len(infos) == 1 and not is_folder(infos[0]):
            self._named = infos[0].get_display_name()
            self.location_entry.set_text(self._named)
        elif self.location_entry.get_text() == self._named:
            self.location_entry.set_text('')

    def _shows(self, item: GObject.Object) -> bool:
        info = cast(Gio.FileInfo, item)
        if not self._show_hidden and _hidden_info(info):
            return False
        if self._search and not _found(self._search,
                                       info.get_display_name()):
            return False
        # A filter picks among files: every folder stays, to go into.
        if self._file_filter is None or is_folder(info):
            return True
        return self._file_filter.match(info)

    def release(self) -> None:
        """Let go of the callbacks GTK holds, once the window is closed."""
        self._search_generation.next()
        self._recent_generation.next()
        if self._drop_query is not None:
            self._drop_query.cancel()
        self._stop_spinner()
        self.places.release()
        self.path_bar.release()
        # What GTK holds of the browser's methods, out of sight of
        # Python's collector: the browser was never freed.
        while self._keys.get_n_items():
            self._keys.remove_shortcut(
                cast(Gtk.Shortcut, self._keys.get_item(0)))
        widgets.empty_action_group(self._actions)
        for action, handler in self._toggle_handlers:
            action.disconnect(handler)
        self._toggle_handlers = []
        # An input method may hold its context beyond the window.
        for composer, handler in self._composers:
            composer.disconnect(handler)
            composer.set_client_widget(None)
        self._composers = []
        # Where the line beside the places was left, once it was shown.
        if self._paned.get_width() > 0:
            chooser_settings.store().set('sidebar-width',
                                         self._paned.get_position())
        self.insert_action_group('browser', None)
        if self._sort_handler:
            self._column_sorter.disconnect(self._sort_handler)
            self._sort_handler = 0
        for handler in self._directory_handlers:
            self._directory.disconnect(handler)
        self._directory_handlers = []
        if self._sorted_handler:
            self._sorted.disconnect(self._sorted_handler)
            self._sorted_handler = 0
        for handler in self._selection_handlers:
            self.listing.selection.disconnect(handler)
        self._selection_handlers = []
        if self._menu is not None:
            self._menu.unparent()
        if self._renaming is not None:
            self._renaming.unparent()
            self._renaming = None
        self._directory.set_file(None)
        self._filter.set_filter_func(None)
        self._sorted.set_sorter(None)
        # The tie-break's key reads the browser, and so do the columns'.
        if isinstance(self._tiebreak, Gtk.CustomSorter):
            self._tiebreak.set_sort_func(None)
        else:
            cast(Gtk.StringSorter, self._tiebreak).set_expression(None)
        self._sort_by.clear()
        self.listing.set_model(None)
        self.grid.set_model(None)
        self.grid.set_factory(None)
        for column in list(cast("Gio.ListModel[Gtk.ColumnViewColumn]",
                                self.listing.get_columns())):
            column.set_factory(None)
            column.set_sorter(None)

    # The folder.

    def set_current_folder(self, path: str) -> None:
        """Show the folder at <path>."""
        # Gio makes a relative path absolute, and takes out "." and "..".
        folder = Gio.File.new_for_path(path)
        current = self._directory.get_file()
        # The folder searched from, gone to again (its place clicked, a
        # file dropped from it), ends the search as another folder does.
        self.stop_search()
        if current is not None and current.equal(folder):
            return
        self._to_select = []
        self._renamed = None
        self._name_keys.clear()
        self._name_texts.clear()
        self._leave_location()
        if self._showing_recent \
                and self._column_sorter.get_primary_sort_column() is None:
            self._sort_as_kept()
        self._showing_recent = False
        self._recent_generation.next()
        self._recent_loading = False
        self._recent.remove_all()
        self._show_folder_column(False)
        self._directory.set_file(folder)
        self.path_bar.mark(folder)
        self.places.mark(folder)

    def show_recent(self) -> None:
        """Show the files used of late, as the desktop has noted them, in
        place of a folder: those still there, the latest 200; nothing
        where the desktop keeps none."""
        if not recent_files_enabled():
            return
        self._to_select = []
        self._renamed = None
        self.stop_search()
        self._leave_location()
        self._directory.set_file(None)
        used = sorted(((item.get_modified().to_unix(),
                        Gio.File.new_for_uri(item.get_uri()).get_path())
                       for item in self.recent_manager.get_items()),
                      key=lambda each: each[0], reverse=True)
        paths = [(path, when) for when, path in used if path is not None]
        self._recent_generation.next()
        self._recent_loading = True
        self._recent.remove_all()
        threading.Thread(target=self._look_up_recent, daemon=True,
                         args=(weakref.ref(self), paths,
                               self._recent_generation,
                               self._recent_generation.value)).start()
        self._showing_recent = True
        # Newest first, as the desktop's own chooser lists them, until a
        # heading is clicked: sorted by name, the latest were lost among
        # the rest.
        self.listing.sort_by_column(None, Gtk.SortType.ASCENDING)
        self._show_folder_column(True)
        self.places.mark(None)
        self.path_bar.mark_recent()

    @staticmethod
    def _look_up_recent(browser: "weakref.ref[FileBrowser]",
                        paths: list[tuple[str, int]], current: _Generation,
                        generation: int) -> None:
        """Hand the files at <paths> still there to <browser>, in their
        order and in batches, the first 200, each with the time it was
        used, which <paths> gives beside it."""
        def wanted() -> bool:
            return current.value == generation

        found = 0
        batch: list[Gio.FileInfo] = []
        try:
            for path, when in paths:
                if not wanted():
                    return
                info = FileBrowser._info_of(path)
                if info is None:
                    continue
                info.set_attribute_uint64(_USED, max(when, 0))
                batch.append(info)
                found += 1
                if found == 200:
                    return
                if len(batch) >= 25:
                    GLib.idle_add(_hand_over, browser,
                                  FileBrowser._add_recent, generation, batch,
                                  False)
                    batch = []
        finally:
            GLib.idle_add(_hand_over, browser, FileBrowser._add_recent,
                          generation, batch, True)

    def _add_recent(self, generation: int, batch: list[Gio.FileInfo],
                    last: bool) -> bool:
        if generation == self._recent_generation.value:
            self._recent.splice(self._recent.get_n_items(), 0, batch)
            if last:
                self._recent_loading = False
                self._show_search_state()
        return GLib.SOURCE_REMOVE

    def is_recent(self) -> bool:
        """Whether the recent files are shown in place of a folder."""
        return self._showing_recent

    def get_current_folder(self) -> str | None:
        """The path of the folder shown, if any."""
        folder = self._directory.get_file()
        return None if folder is None else folder.get_path()

    def is_loading(self) -> bool:
        """Whether the folder, or the recent files, are still being
        read."""
        return self._recent_loading or self._directory.is_loading()

    def set_file(self, path: str, *others: str) -> None:
        """Show the folder holding <path>, with that file selected, and
        <others> in the same folder too."""
        path = os.path.normpath(os.path.abspath(path))
        self.set_current_folder(os.path.dirname(path))
        self._to_select = [os.path.basename(path)] + [
            os.path.basename(other) for other in others]
        if not self.is_loading():
            self._select_named()

    def _dropped(self, _target: Gtk.DropTarget, files: Gdk.FileList,
                 _x: float, _y: float) -> bool:
        """Go where files dropped on the list are, as GTK's chooser does:
        into a folder dropped alone, or else to the first file's folder
        with it selected, and the others there too.
        The file is asked what it is without waiting for the answer,
        which a dead mount would hold up; a later drop cancels the
        question, so that two drops cannot land out of order.

        A drop is taken as a copy only, unlike in GTK's chooser: a drag
        that moves takes the files away from where it came from, as the
        editor's pages are, and the list takes nothing."""
        dropped = files.get_files()
        if not dropped or dropped[0].get_path() is None:
            return False
        first = dropped[0]
        folder = first.get_parent()
        others = [cast(str, other.get_path()) for other in dropped[1:]
                  if other.get_path() is not None
                  and _same_file(folder, other.get_parent())]
        if self._drop_query is not None:
            self._drop_query.cancel()
        query = self._drop_query = Gio.Cancellable()

        def answered(_file: Gio.File, result: Gio.AsyncResult,
                     _data: None) -> None:
            if self._drop_query is query:
                self._drop_query = None
            try:
                info = first.query_info_finish(result)
            except GLib.Error:
                return
            path = cast(str, first.get_path())
            if len(dropped) == 1 \
                    and info.get_file_type() == Gio.FileType.DIRECTORY:
                self.set_current_folder(path)
            else:
                self.set_file(path, *others)
        first.query_info_async(Gio.FILE_ATTRIBUTE_STANDARD_TYPE,
                               Gio.FileQueryInfoFlags.NONE,
                               GLib.PRIORITY_DEFAULT, query, answered, None)
        return True

    def go_up(self) -> None:
        """Show the folder above, with the one just left selected."""
        folder = self.get_current_folder()
        if folder is None:
            return
        if Gio.File.new_for_path(folder).get_parent() is not None:
            self._show_selected(folder)

    def _go_from_bar(self, folder: str, below: str | None) -> None:
        """Show <folder>, clicked in the path bar, with <below>, the
        folder after it there, selected, as GTK's chooser does: the way
        up by Alt+Up and by the bar ends alike."""
        if below is None:
            self.set_current_folder(folder)
        else:
            self._show_selected(below)

    def _show_selected(self, path: str) -> None:
        """Show the folder holding <path>, with it selected; hidden files
        are shown too where <path> is one, as in GTK's chooser."""
        if not self._show_hidden:
            try:
                info = Gio.File.new_for_path(path).query_info(
                    f'{Gio.FILE_ATTRIBUTE_STANDARD_NAME},'
                    f'{Gio.FILE_ATTRIBUTE_STANDARD_IS_HIDDEN},'
                    f'{Gio.FILE_ATTRIBUTE_STANDARD_IS_BACKUP}',
                    Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
            except GLib.Error:
                pass
            else:
                if _hidden_info(info):
                    self.set_show_hidden(True)
        self.set_file(path)

    def go_down(self) -> None:
        """Show the folder going up left, back down the path bar."""
        below = self.path_bar.below()
        if below is not None and below.get_path() is not None \
                and self.get_current_folder() is not None:
            self.set_current_folder(cast(str, below.get_path()))

    def go_home(self) -> None:
        """Show the home folder."""
        self.set_current_folder(GLib.get_home_dir())

    def go_desktop(self) -> None:
        """Show the desktop's folder, where there is one.  None where it
        is the home folder, which is how xdg-user-dirs turns a folder
        off, and GTK's chooser does nothing then; ALT+Home goes home."""
        folder = GLib.get_user_special_dir(
            GLib.UserDirectory.DIRECTORY_DESKTOP)
        if folder and os.path.isdir(folder) and os.path.normpath(folder) \
                != os.path.normpath(GLib.get_home_dir()):
            self.set_current_folder(folder)

    def _go_to_bookmark(self, number: int) -> None:
        folder = self.places.bookmark(number)
        if folder is not None:
            self.set_current_folder(folder)

    def _error_changed(self, *_args: object) -> None:
        error = self._directory.get_error()
        self.problem.set_visible(error is not None)
        if error is not None:
            self.problem.set_text(
                _('The folder could not be read: %s') % error.message)

    # The search.

    def set_search(self, words: str) -> None:
        """Show only what is named with <words>: in the folder shown at
        once, then below it as a walk finds it."""
        folded = tuple(_folded(words).split())
        if folded == self._search:
            return
        self._search = folded
        self._show_folder_column(bool(folded) or self.is_recent())
        self._search_generation.next()
        self._found.remove_all()
        self._filter.changed(Gtk.FilterChange.DIFFERENT)
        folder = self.get_current_folder()
        self._walking = bool(folded) and folder is not None
        self._show_search_state()
        if folded and folder is not None:
            threading.Thread(
                target=self._walk, daemon=True,
                args=(weakref.ref(self), folder, folded, self._show_hidden,
                      self._search_generation,
                      self._search_generation.value)).start()

    def is_searching(self) -> bool:
        """Whether a search's walk is still under way."""
        return self._walking

    @staticmethod
    def _walk(browser: "weakref.ref[FileBrowser]", top: str,
              words: tuple[str, ...], hidden: bool, current: _Generation,
              generation: int) -> None:
        """Look below <top>, breadth first, for names with <words>, and
        hand what it finds to <browser> in batches."""
        def wanted() -> bool:
            return current.value == generation

        found = 0
        batch: list[Gio.FileInfo] = []
        level = [top]
        try:
            device = os.stat(top).st_dev
        except OSError:
            device = None
        try:
            # The folder shown, then SEARCH_DEPTH levels below it.
            for _depth in range(SEARCH_DEPTH + 1):
                below = []
                for folder in level:
                    try:
                        with os.scandir(folder) as entries:
                            entries_now = list(entries)
                    except OSError:
                        continue
                    listed = frozenset() if hidden else _hidden_names(folder)
                    for entry in entries_now:
                        if not wanted():
                            return
                        if not hidden and _hidden(entry, listed):
                            continue
                        if _walked_into(entry, device):
                            below.append(entry.path)
                        # The folder shown is filtered as it is listed.
                        if folder == top or not _found(words, entry.name):
                            continue
                        info = FileBrowser._info_of(entry.path)
                        if info is None:
                            continue
                        batch.append(info)
                        found += 1
                        if found >= SEARCH_RESULTS:
                            return
                        if len(batch) >= 50:
                            GLib.idle_add(_hand_over, browser,
                                          FileBrowser._add_found, generation,
                                          batch)
                            batch = []
                level = below
        finally:
            if batch:
                GLib.idle_add(_hand_over, browser, FileBrowser._add_found,
                              generation, batch)
            GLib.idle_add(_hand_over, browser, FileBrowser._walk_ended,
                          generation)

    @staticmethod
    def _info_of(path: str) -> Gio.FileInfo | None:
        place = Gio.File.new_for_path(path)
        try:
            info = place.query_info(_ATTRIBUTES, Gio.FileQueryInfoFlags.NONE,
                                    None)
        except GLib.Error:
            return None
        # As a Gtk.DirectoryList sets it on what it lists.
        info.set_attribute_object('standard::file', cast(GObject.Object, place))
        return info

    def _add_found(self, generation: int, batch: list[Gio.FileInfo]) -> bool:
        if generation == self._search_generation.value:
            self._found.splice(self._found.get_n_items(), 0, batch)
        return GLib.SOURCE_REMOVE

    def _walk_ended(self, generation: int) -> bool:
        if generation == self._search_generation.value:
            self._walking = False
            self._show_search_state()
        return GLib.SOURCE_REMOVE

    def _show_search_state(self) -> None:
        """Turn the spinner, with a busy pointer, once the search has
        walked a while, and say so once it has found nothing, in the
        folder shown or below it."""
        if not self._walking:
            self._stop_spinner()
        elif not self._spinner_source \
                and not self.search_spinner.get_visible():
            self._spinner_source = GLib.timeout_add(SPINNER_DELAY,
                                                    self._spin)
        self.no_results.set_visible(
            bool(self._search) and not self._walking
            and not self.is_loading() and self._sorted.get_n_items() == 0)

    def _spin(self) -> bool:
        self._spinner_source = 0
        self.search_spinner.set_visible(True)
        self.search_spinner.set_spinning(True)
        self.set_cursor_from_name('progress')
        return GLib.SOURCE_REMOVE

    def _stop_spinner(self) -> None:
        if self._spinner_source:
            GLib.source_remove(self._spinner_source)
            self._spinner_source = 0
        self.search_spinner.set_visible(False)
        self.search_spinner.set_spinning(False)
        self.set_cursor(None)

    def _search_changed(self, entry: Gtk.SearchEntry) -> None:
        self.set_search(entry.get_text())

    def start_search(self) -> None:
        """Show the search in place of the path bar, to type into."""
        self.search_button.set_active(True)
        self.search_entry.grab_focus()
        # grab_focus() selects all of it, which the next key would replace.
        self.search_entry.set_position(-1)

    def _toggle_search(self) -> None:
        """Start the search, or end it where it is under way, and give
        the list the focus back."""
        if self.search_button.get_active():
            self.stop_search()
            self.files.grab_focus()
        else:
            self.start_search()

    def stop_search(self) -> None:
        """End the search, and show the path bar again."""
        if self.search_button.get_active():
            # Which ends it (_search_toggled).
            self.search_button.set_active(False)
        else:
            # A search set from outside, with the button up.
            self.search_entry.set_text('')
            self.set_search('')

    def _search_toggled(self, button: Gtk.ToggleButton) -> None:
        if button.get_active():
            self._where.set_visible_child(self.search_entry)
            self.search_entry.grab_focus()
        else:
            self.search_entry.set_text('')
            self.set_search('')
            if self._where.get_visible_child() is self.search_entry:
                self._where.set_visible_child(self.path_bar)
                self.files.grab_focus()

    def _search_stopped(self, _entry: Gtk.SearchEntry) -> None:
        self.stop_search()
        self.files.grab_focus()

    def _search_key(self, _controller: Gtk.EventControllerKey, keyval: int,
                    _keycode: int, _state: Gdk.ModifierType) -> bool:
        if keyval not in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            return False
        # Down from the search goes into what it found.
        if self._sorted.get_n_items():
            self.files.grab_focus()
            self.files.select_and_focus(0)
        return True

    # The typed location.

    def show_location(self, text: str | None = None) -> None:
        """Let a path be typed in place of the path bar: <text>, or the
        folder shown."""
        if text is None:
            folder = self.get_current_folder()
            text = '' if folder is None else os.path.join(folder, '')
        self.stop_search()
        self.location_entry.set_text(i18n.to_display_string(text))
        self._where.set_visible_child(self.location_entry)
        self.location_entry.grab_focus()
        # grab_focus() selects all of it, which the next key would replace.
        self.location_entry.set_position(-1)

    def _toggle_location(self) -> None:
        """Show the location entry; where it is shown already, give it
        the focus, or the path bar back where it has it."""
        if self._where.get_visible_child() is not self.location_entry:
            self.show_location()
        elif _focus_in(self.location_entry):
            self.hide_location()
        else:
            self.location_entry.grab_focus()
            self.location_entry.set_position(-1)

    def _paste_location(self) -> None:
        """Show the location entry with what the clipboard holds, as
        GTK's chooser does: a path or a location copied elsewhere."""
        self.get_clipboard().read_text_async(None, self._location_pasted)

    def _location_pasted(self, clipboard: Gdk.Clipboard,
                         result: Gio.AsyncResult) -> None:
        try:
            text = clipboard.read_text_finish(result)
        except GLib.Error:
            return
        # The first of several paths copied a line each.
        lines = (text or '').strip().splitlines()
        if lines:
            self.show_location(lines[0].strip())

    def hide_location(self) -> None:
        """Show the path bar again, and the list the focus."""
        self._where.set_visible_child(self.path_bar)
        self.files.grab_focus()

    def _leave_location(self) -> None:
        """Put the path bar back over a location being typed, as another
        folder is shown: what was typed belonged to the folder before,
        and Open would otherwise go back to it rather than open what is
        chosen in this one.  GTK's chooser empties its entry then."""
        if self._where.get_visible_child() is not self.location_entry:
            return
        self.location_entry.set_text('')
        if _focus_in(self.location_entry):
            self.hide_location()
        else:
            self._where.set_visible_child(self.path_bar)

    def _typed_into_list(self, _typing: Gtk.IMContext, text: str,
                         view: Gtk.Widget) -> None:
        """A path begun in the list opens the location entry with it;
        any other text begins a search with it, as a file manager
        does."""
        # What an input method hands over as the focus leaves, such as
        # the accent of a dead key Fcitx kept, was not typed here.
        if not _focus_in(view):
            return
        # As GTK's chooser takes them, "." as the start of a path below.
        if text in ('/', '~', '.', os.sep):
            self.show_location(text)
        elif text.isprintable() and not text.isspace():
            self.search_entry.set_text(self.search_entry.get_text() + text)
            self.start_search()

    def _up_from_the_list(self, controller: Gtk.EventControllerKey,
                          keyval: int, _keycode: int,
                          _state: Gdk.ModifierType) -> bool:
        """Up off the top row goes back to the search, while there is
        one."""
        if keyval not in (Gdk.KEY_Up, Gdk.KEY_KP_Up) \
                or not self.search_entry.get_text():
            return False
        # The row with the focus, which Up leaves, not the selection, which
        # Up off a row but the first left alone.
        if _focused_position(cast(Gtk.Widget, controller.get_widget())) != 0:
            return False
        self.start_search()
        return True

    # The right-click menu.

    def _build_menu(self) -> Gio.Menu:
        """GTK's chooser's menu, in its words.  Open With File Manager
        and Add to Bookmarks take a file's folder too, where GTK's offer
        them for folders alone."""
        actions = self._actions = Gio.SimpleActionGroup()
        for name, act in (('visit', self._visit),
                          ('open-folder', self._open_folder),
                          ('copy-path', self._copy_path),
                          ('add-bookmark', self._add_bookmark),
                          ('rename', self._rename),
                          ('delete', self._delete),
                          ('trash', self._trash)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', act)
            actions.add_action(action)
        self._hidden_action = self._toggle(
            'show-hidden', False, self.set_show_hidden)
        self._folders_action = self._toggle(
            'folders-first', self._folders_first, self.set_sort_folders_first)
        self._size_action = self._toggle(
            'show-size', self.size_column.get_visible(),
            self.show_size_column)
        self._type_action = self._toggle(
            'show-type', self.type_column.get_visible(),
            self.show_type_column)
        self._time_action = self._toggle(
            'show-time', self._show_time, self.show_time)
        self.insert_action_group('browser', actions)
        # Each heading's menu, as in GTK's chooser.
        headings = Gio.Menu()
        headings.append(_gtk('_Size'), 'browser.show-size')
        headings.append(_gtk('T_ype'), 'browser.show-type')
        headings.append(_gtk('_Time'), 'browser.show-time')
        for column in cast("Gio.ListModel[Gtk.ColumnViewColumn]",
                           self.listing.get_columns()):
            column.set_header_menu(headings)
        files = Gio.Menu()
        files.append(_gtk('_Visit File'), 'browser.visit')
        files.append(_gtk('_Open With File Manager'), 'browser.open-folder')
        files.append(_gtk('_Copy Location'), 'browser.copy-path')
        files.append(_gtk('_Add to Bookmarks'), 'browser.add-bookmark')
        changes = Gio.Menu()
        changes.append(_gtk('_Rename'), 'browser.rename')
        changes.append(_gtk('_Delete'), 'browser.delete')
        changes.append(_gtk('_Move to Trash'), 'browser.trash')
        view = Gio.Menu()
        view.append(_gtk('Show _Hidden Files'), 'browser.show-hidden')
        view.append(_gtk('Sort _Folders Before Files'),
                    'browser.folders-first')
        model = Gio.Menu()
        model.append_section(None, files)
        model.append_section(None, changes)
        model.append_section(None, view)
        return model

    def _open_menu(self, widget: Gtk.Widget, x: float, y: float) -> None:
        if self._menu is None:
            self._menu = widgets.context_menu(self._menu_model)
            # On the stack, which is shown whichever view is.
            self._menu.set_parent(self._views)
        widgets.popup_at(self._menu, widget, x, y)

    def _menu_pressed(self, gesture: Gtk.GestureClick, _n_press: int,
                      x: float, y: float, _data: None) -> None:
        """Open the menu, for the row clicked: it is selected first,
        unless it is among those selected already."""
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        view = gesture.get_widget()
        assert view is not None
        cell = _cell_at(view, x, y)
        if cell is not None:
            position = cell.position
            if position not in self.listing.get_selected_positions():
                self.listing.select_only(position)
        else:
            self.listing.unselect_all()
        self._menu_enable()
        #: Where the menu was opened, for Rename to ask there.
        self._menu_point = (view, x, y)
        self._open_menu(view, x, y)

    def _menu_key(self, controller: Gtk.EventControllerKey, keyval: int,
                  _keycode: int, state: Gdk.ModifierType) -> bool:
        """The menu from the keyboard, as a right click beside the row
        with the focus opens it: for the files selected, or else the
        folder shown."""
        if not widgets.menu_key(keyval, state):
            return False
        view = controller.get_widget()
        assert view is not None
        focus = cast(Gtk.Root, self.get_root()).get_focus()
        x, y = (_below(focus, view)
                if focus is not None and focus.is_ancestor(view) else (0, 0))
        self._menu_enable()
        self._menu_point = (view, x, y)
        self._open_menu(view, x, y)
        return True

    def _menu_enable(self) -> None:
        """Offer what applies to the files selected, or else to the
        folder shown."""
        infos = self.selected_infos()
        selected = bool(infos)
        can_trash = bool(infos) and all(
            info.get_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_TRASH)
            for info in infos)
        for name, enabled in (
                # A found or recent file's folder is not the one shown.
                ('visit', selected and (bool(self._search)
                                        or self.is_recent())),
                ('open-folder', selected or not self.is_recent()),
                ('add-bookmark', selected or not self.is_recent()),
                # One file renamed, the files sent to the trash where
                # they can be, and deleted only where not.  GTK's own
                # chooser offers these only when saving; here they are
                # in the Open dialogs too, to tidy the books browsed.
                ('rename', len(infos) == 1 and infos[0].get_attribute_boolean(
                    Gio.FILE_ATTRIBUTE_ACCESS_CAN_RENAME)),
                ('trash', can_trash),
                ('delete', bool(infos) and not can_trash and all(
                    info.get_attribute_boolean(
                        Gio.FILE_ATTRIBUTE_ACCESS_CAN_DELETE)
                    for info in infos))):
            cast(Gio.SimpleAction, self._actions.lookup_action(
                name)).set_enabled(enabled)

    def _visit(self, *_args: object) -> None:
        """Go to the folder of the file found or recent, and select it."""
        paths = self.get_selected_paths()
        if paths:
            self.stop_search()
            self.set_file(paths[0])

    def _open_folder(self, *_args: object) -> None:
        """Show the file or folder selected in the file manager, in its
        folder, as GTK's chooser does; or, with nothing selected, open
        the folder shown, which was shown in its parent."""
        paths = self.get_selected_paths()
        target = paths[0] if paths else self.get_current_folder()
        if target is None:
            return
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(target))
        root = self.get_root()
        window = root if isinstance(root, Gtk.Window) else None
        if paths:
            launcher.open_containing_folder(window, None, _launched, None)
        else:
            launcher.launch(window, None, _launched, None)

    def bookmark_targets(self) -> list[str]:
        """What Add to Bookmarks adds: each folder selected, the folder
        of each file selected, or else the folder shown."""
        paths = self.get_selected_paths()
        if not paths:
            folder = self.get_current_folder()
            return [] if folder is None else [folder]
        targets = []
        for path in paths:
            target = path if os.path.isdir(path) else os.path.dirname(path)
            if target not in targets:
                targets.append(target)
        return targets

    def _add_bookmark(self, *_args: object) -> None:
        add_bookmarks(self.places.bookmarks_file, self.bookmark_targets())
        self.places.fill()

    def _rename(self, *_args: object) -> None:
        """Ask for the file's new name where the menu was, as GTK's
        chooser does; Rename stays off until the name is a new one."""
        infos = self.selected_infos()
        if len(infos) != 1:
            return
        source = file_of(infos[0])
        name = infos[0].get_display_name()
        popover, entry, button = _renaming_popover(name, _gtk('Name'))
        button.set_sensitive(False)
        self._renaming = popover
        popover.set_parent(self._views)

        def changed(*_args: object) -> None:
            new = entry.get_text()
            # "." and ".." name the folder and its parent, not a file.
            button.set_sensitive(bool(new.strip()) and new != name
                                 and new not in ('.', '..')
                                 and '/' not in new and os.sep not in new)

        def done(*_args: object) -> None:
            if not button.get_sensitive():
                return
            popover.popdown()
            parent = source.get_parent()
            assert parent is not None
            try:
                target = parent.get_child_for_display_name(entry.get_text())
                source.move(target, Gio.FileCopyFlags.NONE, None, None)
            except GLib.Error as error:
                self._report(_gtk('The file could not be renamed'), error)
            else:
                # The folder's monitor lists the file anew under its new
                # name, which leaves nothing selected; GTK's chooser
                # selects it again.
                self._renamed = target
                self._changed_on_disk(source, target)

        entry.connect('changed', changed)
        entry.connect('activate', done)
        button.connect('clicked', done)
        popover.connect('closed', self._rename_closed)
        widget, x, y = self._menu_point
        widgets.popup_at(popover, widget, x, y)
        entry.grab_focus()

    def _changed_on_disk(self, file: Gio.File,
                         renamed: Gio.File | None = None) -> None:
        """Take <file> out of the files found and the recent files, or
        put <renamed> in its place, once the browser itself has trashed,
        deleted or renamed it.  Only the folder shown is watched, and a
        row left behind would lead to a file that is gone."""
        path = None if renamed is None else renamed.get_path()
        for store in (self._found, self._recent):
            for index in range(store.get_n_items()):
                info = cast(Gio.FileInfo, store.get_item(index))
                if file_of(info).equal(file):
                    new = None if path is None else self._info_of(path)
                    store.splice(index, 1, [] if new is None else [new])
                    break

    def _rename_closed(self, popover: Gtk.Popover) -> None:
        if self._renaming is popover:
            self._renaming = None
        GLib.idle_add(popover.unparent)

    def _trash(self, *_args: object) -> None:
        for info in self.selected_infos():
            file_of(info).trash_async(GLib.PRIORITY_DEFAULT, None,
                                      self._trashed, None)

    def _trashed(self, file: Gio.File, result: Gio.AsyncResult,
                 _data: None) -> None:
        try:
            file.trash_finish(result)
        except GLib.Error as error:
            self._report(_gtk('The file could not be moved to the Trash'),
                         error)
        else:
            self._changed_on_disk(file)

    def _delete(self, *_args: object) -> None:
        """Ask before deleting each file selected, one after the other,
        as GTK's chooser does."""
        self._confirm_delete(list(self.selected_infos()))

    def _confirm_delete(self, infos: list[Gio.FileInfo]) -> None:
        if not infos:
            return
        info, *rest = infos
        dialog = message_dialog.MessageDialog(self._window(), modal=True)
        dialog.set_text(
            _gtk('Are you sure you want to permanently delete “%s”?')
            % info.get_display_name(),
            _gtk('If you delete an item, it will be permanently lost.'))
        # Enter keeps the file, as in MComix' other confirmations: the
        # delete cannot be undone.
        dialog.add_confirmation_buttons(_gtk('_Cancel'), Response.CANCEL,
                                        _gtk('_Delete'), Response.ACCEPT)

        def answered(response: int) -> None:
            if response == Response.ACCEPT:
                try:
                    file_of(info).delete(None)
                except GLib.Error as error:
                    self._report(_gtk('The file could not be deleted'),
                                 error)
                else:
                    self._changed_on_disk(file_of(info))
            self._confirm_delete(rest)

        dialog.run_async(answered)

    def _report(self, what: str, error: GLib.Error) -> None:
        """Say what could not be done to a file, and why, as GTK's
        chooser does."""
        dialog = message_dialog.MessageDialog(
            self._window(), buttons=Gtk.ButtonsType.OK, modal=True)
        dialog.set_text(what, error.message)
        dialog.run_async(lambda _response: None)

    def _window(self) -> Gtk.Window | None:
        root = self.get_root()
        return root if isinstance(root, Gtk.Window) else None

    def copied_paths(self) -> list[str]:
        """What Copy Location copies: the paths selected, or the folder
        shown."""
        folder = self.get_current_folder()
        return self.get_selected_paths() or ([folder] if folder else [])

    def _copy_path(self, *_args: object) -> None:
        paths = self.copied_paths()
        if paths:
            self.get_clipboard().set_content(_paths_content(paths))

    def _toggle(self, name: str, state: bool,
                chosen: Callable[[bool], None]) -> Gio.SimpleAction:
        """A tick in a menu, which calls <chosen> with what it is set to."""
        action = Gio.SimpleAction.new_stateful(
            name, None, GLib.Variant('b', state))
        self._toggle_handlers.append((action, action.connect(
            'change-state', lambda _action, value:
            chosen(value.get_boolean()))))
        self._actions.add_action(action)
        return action

    def show_size_column(self, shown: bool) -> None:
        """Show the Size column, or hide it, and keep the choice."""
        self.size_column.set_visible(shown)
        chooser_settings.store().set('show-size-column', shown)
        self._size_action.set_state(GLib.Variant('b', shown))

    def show_type_column(self, shown: bool) -> None:
        """Show the Type column, or hide it, and keep the choice."""
        self.type_column.set_visible(shown)
        chooser_settings.store().set('show-type-column', shown)
        self._type_action.set_state(GLib.Variant('b', shown))

    def show_time(self, shown: bool) -> None:
        """Give the time beside the date in the Modified column, or the
        date alone, and keep the choice."""
        self._show_time = shown
        chooser_settings.store().set(
            'date-format', 'with-time' if shown else 'regular')
        self._time_action.set_state(GLib.Variant('b', shown))
        # Bound anew, every row says it the new way.
        factory = self._modified_column.get_factory()
        self._modified_column.set_factory(None)
        self._modified_column.set_factory(factory)

    def _location_key(self, _controller: Gtk.EventControllerKey, keyval: int,
                      _keycode: int, state: Gdk.ModifierType) -> bool:
        if keyval == Gdk.KEY_Escape:
            # A key handler rather than a shortcut: the dialog holding
            # the browser closes on Escape, and the entry comes first.
            self.hide_location()
            return True
        # Ctrl+Tab moves the focus on, as out of any widget that takes
        # Tab for itself.
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_KP_Tab) \
                and not state & Gdk.ModifierType.CONTROL_MASK:
            if not self._complete():
                self.location_entry.error_bell()
            return True
        return False

    def _location_changed(self, *_args: object) -> None:
        self.location_entry.remove_css_class('error')
        self.emit('typed-changed')

    def _typed_path(self) -> str:
        """The path typed, made absolute against the folder shown.  A
        URI, as a file manager or a web page copies a file's location,
        stands for its file where it has a local path (a share the
        desktop has mounted has one too); otherwise it stays as typed,
        and is not found."""
        text = self.location_entry.get_text()
        # Not a drive letter on Windows, which reads as a scheme too.
        if '://' in text:
            return Gio.File.new_for_uri(text.strip()).get_path() or text
        typed = os.path.expanduser(text)
        # Where no folder is shown, as among the recent files, from home
        # rather than from wherever MComix was started.
        return os.path.join(self.get_current_folder() or GLib.get_home_dir(),
                            typed)

    def typed_path(self) -> str | None:
        """The path typed into the location entry while it is shown, made
        absolute against the folder shown; None if nothing is typed, or
        no more than the folder shown, which Ctrl+L starts from."""
        if (self._where.get_visible_child() is not self.location_entry
                or not self.location_entry.get_text()):
            return None
        path = os.path.normpath(self._typed_path())
        folder = self.get_current_folder()
        if folder is not None and _place_key(path) == _place_key(folder):
            return None
        return path

    def _location_typed(self, _entry: Gtk.Entry) -> None:
        path = os.path.normpath(self._typed_path())
        if os.path.isdir(path):
            self.set_current_folder(path)
            self.hide_location()
        elif os.path.isfile(path):
            self.set_file(path)
            self.hide_location()
            self.emit('file-activated', path)
        else:
            # Kept, to be put right.
            self.location_entry.add_css_class('error')

    def _complete(self) -> bool:
        """Complete the name being typed as far as the names in its folder
        agree, and say whether that added anything."""
        text = self.location_entry.get_text()
        path = self._typed_path()
        folder, partial = os.path.split(path)
        try:
            with os.scandir(folder or os.sep) as entries:
                matches = [(entry.name, entry.is_dir()) for entry in entries
                           if os.path.normcase(entry.name).startswith(
                               os.path.normcase(partial))
                           and (self._show_hidden or partial.startswith('.')
                                or not entry.name.startswith('.'))]
        except OSError:
            return False
        if not matches:
            return False
        common = os.path.commonprefix([name for name, _folder in matches])
        if len(matches) == 1 and matches[0][1]:
            common = os.path.join(common, '')
        if len(common) <= len(partial):
            return False
        self.location_entry.set_text(
            i18n.to_display_string(text + common[len(partial):]))
        self.location_entry.set_position(-1)
        return True

    def _loading_changed(self, *_args: object) -> None:
        if not self.is_loading():
            self._select_named()

    def _items_changed(self, _model: Gtk.SortListModel, position: int,
                       _removed: int, added: int) -> None:
        self._show_search_state()
        if self._renamed is None:
            return
        for index in range(position, position + added):
            info = cast(Gio.FileInfo, self._sorted.get_item(index))
            if file_of(info).equal(self._renamed):
                self._renamed = None
                # Not while the list is still telling its views.
                tools.call_soon(self._select_file, file_of(info))
                return

    def _select_file(self, file: Gio.File) -> None:
        for position in range(self._sorted.get_n_items()):
            info = cast(Gio.FileInfo, self._sorted.get_item(position))
            if file_of(info).equal(file):
                self.files.select_and_focus(position)
                return

    def _select_named(self) -> None:
        names, self._to_select = self._to_select, []
        if not names:
            return
        first, others = None, []
        for position in range(self._sorted.get_n_items()):
            name = cast(Gio.FileInfo, self._sorted.get_item(position)).get_name()
            if name == names[0]:
                first = position
            elif name in names[1:]:
                others.append(position)
        if first is None:
            # Hidden, or filtered out: the others are selected still.
            if not others:
                return
            first = others.pop(0)
        self.files.select_and_focus(first)
        for position in others:
            self.listing.selection.select_item(position, False)

    def _activated(self, _view: Gtk.ColumnView, position: int) -> None:
        info = cast(Gio.FileInfo, self._sorted.get_item(position))
        path = file_of(info).get_path()
        if path is None:
            return
        if is_folder(info):
            self.set_current_folder(path)
        else:
            self.emit('file-activated', path)

    # What is shown, and what is selected.

    def set_filter(self, file_filter: Gtk.FileFilter | None) -> None:
        """Show only the files <file_filter> lets through, and every folder."""
        self._file_filter = file_filter
        if file_filter in self._filters:
            self.filter_choice.set_selected(self._filters.index(file_filter))
        self._filter.changed(Gtk.FilterChange.DIFFERENT)

    def add_filter(self, file_filter: Gtk.FileFilter) -> None:
        """Offer <file_filter> to choose; the first offered is the one in
        use until another is set, as in GTK's chooser."""
        self._filters.append(file_filter)
        self._filter_names.append(file_filter.get_name() or '')
        # The drop-down selects the first name added, which sets it.
        self.filter_choice.set_visible(True)

    def list_filters(self) -> list[Gtk.FileFilter]:
        """The filters offered, in the order added."""
        return list(self._filters)

    def _filter_chosen(self, *_args: object) -> None:
        chosen = self.filter_choice.get_selected()
        if (chosen < len(self._filters)
                and self._filters[chosen] is not self._file_filter):
            self.set_filter(self._filters[chosen])

    def get_filter(self) -> Gtk.FileFilter | None:
        """The filter set_filter() set last."""
        return self._file_filter

    def set_show_hidden(self, show: bool) -> None:
        """Show hidden files and backups too, or leave them out."""
        if show == self._show_hidden:
            return
        self._show_hidden = show
        chooser_settings.store().set('show-hidden', show)
        self._hidden_action.set_state(GLib.Variant('b', show))
        self._filter.changed(Gtk.FilterChange.LESS_STRICT if show
                             else Gtk.FilterChange.MORE_STRICT)
        # A search walks again: it went into hidden folders or not.
        if self._search:
            words, self._search = self._search, ()
            self.set_search(' '.join(words))

    def get_show_hidden(self) -> bool:
        return self._show_hidden

    def set_sort_folders_first(self, first: bool) -> None:
        """Sort folders before files, or among them, and keep the
        choice."""
        if first == self._folders_first:
            return
        self._folders_first = first
        chooser_settings.store().set('sort-directories-first', first)
        self._folders_action.set_state(GLib.Variant('b', first))
        self._sort_by_heading()

    def get_sort_folders_first(self) -> bool:
        return self._folders_first

    def _show_folder_column(self, shown: bool) -> None:
        """Show the Folder column or hide it.  Hidden, the list was still
        sorted by it, with no heading marked, every file's key alike: it
        goes back to the column kept."""
        self.folder_column.set_visible(shown)
        if not shown and self._column_sorter.get_primary_sort_column() \
                is self.folder_column:
            self._sort_as_kept()

    def _sort_as_kept(self) -> None:
        """Sort by the column and in the order kept from the last time."""
        settings = chooser_settings.store()
        self.listing.sort_by_column(
            self._sort_columns.get(settings.get_str('sort-column'),
                                   self._sort_columns['name']),
            Gtk.SortType.DESCENDING
            if settings.get_str('sort-order') == 'descending'
            else Gtk.SortType.ASCENDING)

    def _sort_by_heading(self) -> None:
        """Sort the files by the heading clicked last, in its order,
        folders first where the reader chose that, and each set of
        files alike by name.  The column view's own sorter is not among
        them: it compares the pairs itself, which makes every pair's
        keys again."""
        # A new sorter rather than changed() on one that is there: the
        # list keeps the keys it has made of a sorter that says it has
        # changed but makes keys of the same kind.
        sorter = Gtk.MultiSorter()
        if self._folders_first:
            sorter.append(self._folder_sorter)
        column = self._column_sorter.get_primary_sort_column()
        if column is not None:
            sorter.append(self._sort_by[column].sorter(
                self._column_sorter.get_primary_sort_order()
                == Gtk.SortType.DESCENDING))
        # Files a sort by name finds alike have one name: only a search
        # lists those, from two folders.
        if column is not self._sort_columns['name']:
            sorter.append(self._tiebreak)
        self._sorted.set_sorter(sorter)

    def _sort_changed(self, sorter: Gtk.ColumnViewSorter,
                      _change: Gtk.SorterChange) -> None:
        """Sort by the heading clicked, and keep the column and order
        for the next browser: not the recent files' order, nor a sort
        by the Folder column, which GTK's settings have no name for."""
        self._sort_by_heading()
        column = sorter.get_primary_sort_column()
        names = [key for key, kept in self._sort_columns.items()
                 if kept is column]
        if self._showing_recent or not names:
            return
        settings = chooser_settings.store()
        settings.set('sort-column', names[0])
        settings.set('sort-order', 'descending'
                     if sorter.get_primary_sort_order()
                     == Gtk.SortType.DESCENDING else 'ascending')

    def _toggle_hidden(self) -> None:
        self.set_show_hidden(not self._show_hidden)

    def shown_names(self) -> list[str]:
        """The names of the files listed, in the order shown."""
        return [cast(Gio.FileInfo, self._sorted.get_item(position)).get_name()
                for position in range(self._sorted.get_n_items())]

    def selected_infos(self) -> list[Gio.FileInfo]:
        """What the list knows of the files selected, in the order
        shown."""
        return [cast(Gio.FileInfo, self._sorted.get_item(position))
                for position in self.listing.get_selected_positions()]

    def dragged_paths(self, position: int) -> list[str]:
        """What a drag from the file at <position> carries: the files
        selected, where it is one of them, as GTK's chooser drags them;
        or else that file alone."""
        if position in self.listing.get_selected_positions():
            return self.get_selected_paths()
        info = self._sorted.get_item(position)
        path = None if info is None \
            else file_of(cast(Gio.FileInfo, info)).get_path()
        return [] if path is None else [path]

    def get_selected_paths(self) -> list[str]:
        """The paths of the files and folders selected, in the order shown."""
        paths = []
        for position in self.listing.get_selected_positions():
            path = file_of(cast(Gio.FileInfo,
                                self._sorted.get_item(position))).get_path()
            if path is not None:
                paths.append(path)
        return paths


# The CSS name of GTK's chooser, which the themes style: the line
# round it, its places' background and the padding of its cells.
FileBrowser.set_css_name('filechooser')
