"""Fuzz target: a TIFF of several pages, told from a picture, listed and
unpacked by mcomix.archive.tiff.

The pictures themselves are Pillow's and libtiff's to read; what is
fuzzed is which of them are pages, and what MComix makes of their sizes,
resolutions and the way up they are.  is_book() answers with True or
False; a file it takes for a book opens and lists at least two pages,
whatever is damaged.  A page that cannot be decoded raises, which leaves
it out of the book as a missing one.  An exception elsewhere, a hang or
memory without bound is a finding.
"""

import os
import shutil
import sys
import tempfile
import warnings

import _setup  # noqa: F401  # the path and the folders, before MComix

import atheris

with atheris.instrument_imports(include=['mcomix']):
    from mcomix.archive import tiff

FOLDER = tempfile.mkdtemp(prefix='mcomix-fuzz-tiff-')
BOOK = os.path.join(FOLDER, 'book.tif')
OUT = os.path.join(FOLDER, 'out')


def TestOneInput(data: bytes) -> None:
    with open(BOOK, 'wb') as fp:
        fp.write(data)
    with warnings.catch_warnings(action='ignore'):  # Pillow's, of damaged tags
        if not tiff.is_book(BOOK, data[:8]):
            return
        archive = tiff.TiffArchive(BOOK)
        try:
            names = archive.list_contents()
            if len(names) < 2 or len(set(names)) != len(names):
                raise AssertionError('listed: %r' % names)
            for name in names:
                try:
                    archive.extract(name, OUT)
                except Exception:
                    pass
        finally:
            archive.close()
            shutil.rmtree(OUT, ignore_errors=True)


if __name__ == '__main__':
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
