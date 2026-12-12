"""Compiling the translation catalogues.

The repository carries each language's catalogue as a .po file only.
The build compiles them into the .mo files gettext reads and stores
those xz-compressed, as mcomix.mo.xz (setup.py and win32/mcomix.spec),
and a checkout that was never built compiles them in memory when it
starts (mcomix/i18n.py).  This module imports nothing of MComix, so the
build can load it by path before MComix is installed.

The result is what GNU msgfmt writes without its hash table, which
Python's gettext never reads: fuzzy entries, untranslated entries and
obsolete (#~) entries are left out, as msgfmt leaves them out.
"""

import lzma
import re
import struct

#: The name a build stores a compiled catalogue under, xz-compressed:
#: 0.66 MB for all of them against 2.31 MB, and under 1 ms to unpack
#: one.  zlib left 0.81 MB, bz2 0.75 MB; zstd, which left 0.71 MB, needs
#: Python 3.14.
PACKED_NAME = 'mcomix.mo.xz'

#: The escapes a PO string may hold, as in C.
_ESCAPE = re.compile(r'\\(?:([0-7]{1,3})|x([0-9a-fA-F]+)|(.))')
_SIMPLE_ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', 'a': '\a', 'b': '\b',
                   'f': '\f', 'v': '\v', '\\': '\\', '"': '"', "'": "'",
                   '?': '?'}


def _unescape_one(match: 're.Match[str]') -> str:
    octal, hexadecimal, simple = match.groups()
    if octal is not None:
        return chr(int(octal, 8))
    if hexadecimal is not None:
        return chr(int(hexadecimal, 16))
    try:
        return _SIMPLE_ESCAPES[simple]
    except KeyError:
        raise ValueError('unknown escape \\%s' % simple) from None


def _unquote(text: str, line_number: int) -> str:
    """The string a quoted PO line holds."""
    text = text.strip()
    if len(text) < 2 or text[0] != '"' or text[-1] != '"':
        raise ValueError('line %d: expected a quoted string' % line_number)
    text = text[1:-1]
    if '\\' in text:
        text = _ESCAPE.sub(_unescape_one, text)
    return text


class _Entry:

    """One message of a catalogue while it is read."""

    def __init__(self) -> None:
        self.msgctxt: str | None = None
        self.msgid: str | None = None
        self.plural: str | None = None
        self.msgstr: dict[int, str] = {}
        self.fuzzy = False

    def key(self) -> str:
        """What the .mo file files the message under."""
        assert self.msgid is not None
        key = self.msgid
        if self.plural is not None:
            key += '\0' + self.plural
        if self.msgctxt is not None:
            key = self.msgctxt + '\x04' + key
        return key

    def value(self) -> str:
        """The translation, plural forms joined by NUL.  The header
        loses its POT-Creation-Date, as msgfmt drops it: the template's
        date says nothing of the translations."""
        value = '\0'.join(self.msgstr[index]
                          for index in sorted(self.msgstr))
        if self.msgid == '':
            value = ''.join(line for line in value.splitlines(True)
                            if not line.startswith('POT-Creation-Date:'))
        return value

    def is_shipped(self) -> bool:
        """Whether msgfmt would compile this entry: translated, not
        marked fuzzy.  The header (the empty msgid) is kept fuzzy or
        not."""
        if self.msgid is None or not any(self.msgstr.values()):
            return False
        return self.msgid == '' or not self.fuzzy


def parse(text: str) -> dict[str, str]:
    """The messages a .po file compiles to, keyed as in a .mo file:
    context and msgid joined by EOT, msgid and plural msgid by NUL.
    Raises ValueError on a line it cannot read."""
    messages: dict[str, str] = {}
    entry = _Entry()
    flags: list[str] = []
    #: Where continuation lines go: ('msgid', None), ('msgstr', 0)...
    target: tuple[str, int | None] | None = None

    def finish() -> None:
        nonlocal entry
        if entry.is_shipped():
            key = entry.key()
            if key in messages:
                raise ValueError('message %r is in the catalogue twice'
                                 % key)
            messages[key] = entry.value()
        entry = _Entry()

    def append(piece: str) -> None:
        assert target is not None
        field, index = target
        if field == 'msgstr':
            assert index is not None
            entry.msgstr[index] += piece
        else:
            setattr(entry, field, getattr(entry, field) + piece)

    for line_number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            # Flags belong to the entry right below them: those of an
            # obsolete entry end with it.
            flags = []
            continue
        if line.startswith('#'):
            if line.startswith('#,'):
                flags.extend(flag.strip() for flag in line[2:].split(','))
            # #~ is an obsolete entry, #| the msgid it had before, and
            # the rest are comments and references: none is compiled.
            continue
        if line.startswith('"'):
            if target is None:
                raise ValueError('line %d: a string outside a message'
                                 % line_number)
            append(_unquote(line, line_number))
            continue
        keyword, _space, rest = line.partition(' ')
        if keyword in ('msgctxt', 'msgid') and (
                entry.msgstr or (keyword == 'msgctxt'
                                 and entry.msgid is not None)):
            finish()
        if keyword in ('msgctxt', 'msgid'):
            if keyword == 'msgid':
                entry.fuzzy = 'fuzzy' in flags
                flags = []
            setattr(entry, keyword, _unquote(rest, line_number))
            target = (keyword, None)
        elif keyword == 'msgid_plural':
            entry.plural = _unquote(rest, line_number)
            target = ('plural', None)
        elif keyword == 'msgstr' or keyword.startswith('msgstr['):
            index = 0
            if keyword != 'msgstr':
                match = re.fullmatch(r'msgstr\[(\d+)\]', keyword)
                if match is None:
                    raise ValueError('line %d: cannot read %r'
                                     % (line_number, keyword))
                index = int(match.group(1))
            entry.msgstr[index] = _unquote(rest, line_number)
            target = ('msgstr', index)
        else:
            raise ValueError('line %d: cannot read %r'
                             % (line_number, keyword))
    finish()
    return messages


def compile_mo(messages: dict[str, str]) -> bytes:
    """A .mo file holding <messages>: GNU's little-endian format, keys
    sorted as a binary search over them needs, and no hash table."""
    keys = sorted(messages)
    originals = [key.encode('utf-8') for key in keys]
    translations = [messages[key].encode('utf-8') for key in keys]
    count = len(keys)
    # The header, the two tables of (length, offset) pairs, then the
    # strings, each followed by a NUL that its length leaves out.
    start = 7 * 4 + 16 * count
    tables: list[int] = []
    data = bytearray()
    for strings in (originals, translations):
        for string in strings:
            tables += [len(string), start + len(data)]
            data += string + b'\0'
    header = struct.pack('<7I', 0x950412de, 0, count, 28, 28 + 8 * count,
                         0, 28 + 16 * count)
    return header + struct.pack('<%dI' % len(tables), *tables) + bytes(data)


def compile_po(path: str) -> bytes:
    """The .mo file the .po file at <path> compiles to."""
    with open(path, encoding='utf-8') as catalogue:
        return compile_mo(parse(catalogue.read()))


def pack(compiled: bytes) -> bytes:
    """<compiled> as a build stores it."""
    return lzma.compress(compiled, preset=9 | lzma.PRESET_EXTREME)


def unpack(packed: bytes) -> bytes:
    """The .mo file a build stored as <packed>."""
    return lzma.decompress(packed)
