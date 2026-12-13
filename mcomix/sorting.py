"""Sorters that compare keys in C.

A Gtk.CustomSorter calls Python for every pair it compares, and a list
of 10,000 makes about 120,000 pairs.  The sorters here make a key of
each item once, through a Gtk.ClosureExpression, and leave comparing
them to GTK: text compared as strcmp() compares it, or a number.
"""

from collections.abc import Callable
from typing import cast

from gi.repository import GObject, Gtk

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
INT64 = cast('type[int]', GObject.TYPE_INT64)

#: Each byte of UTF-8 to the one that sorts in its place backwards.
BACKWARDS = bytes([0] + [256 - byte for byte in range(1, 256)])


def backwards_text(text: str) -> str:
    """What sorts, compared as strcmp() compares, in the reverse order
    of <text>, which holds no NUL: each byte of its UTF-8 is turned
    round, and what follows a text that another begins with sorts
    below the end of that text, which comes after it."""
    return text.encode('utf-8').translate(BACKWARDS).decode(
        'latin-1') + '\u0100'


class SortBy[Item: GObject.Object]:
    """What a column of the file list sorts by: a key of each file,
    a number where <number>; <text>, where given, gives sort_text() of
    the key, kept from one sort to the next."""

    def __init__(self, key: Callable[[Item], SortKey],
                 number: bool = False,
                 text: Callable[[Item], str] | None = None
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
        if self.number:
            return Gtk.NumericSorter(
                expression=Gtk.ClosureExpression.new(
                    INT64, key, None),
                sort_order=Gtk.SortType.DESCENDING if descending
                else Gtk.SortType.ASCENDING)

        def made(item: Item) -> str:
            return sort_text(key(item))
        text = self.text or made

        def backwards(item: Item) -> str:
            return backwards_text(text(item))
        return Gtk.StringSorter(
            expression=Gtk.ClosureExpression.new(
                str, backwards if descending else text,
                None),
            ignore_case=False, collation=Gtk.Collation.NONE)
