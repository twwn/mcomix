"""Fuzz target: mcomix.comicinfo reading a ComicInfo.xml that came out
of an archive, and writing one in its place when a book is saved, and
reading the ComicBookInfo tags of a ZIP's comment.

describe() and describe_comicbookinfo() answer with the fields they read
or none, zip_comment() with bytes, reads_right_to_left() with True or
False, whatever the file holds; chapters() names pages the book has, in
their order; for_pages() answers with None or a document that parses,
counts the pages it was asked for, and is left alone when they are saved
again.  An exception, a hang or memory
without bound is a finding: the properties dialog and the main window
read the file on the main thread.
"""

import os
import sys
import tempfile
import xml.etree.ElementTree as ElementTree

import _setup  # noqa: F401  # the path and the folders, before MComix

import atheris

with atheris.instrument_imports(include=['mcomix']):
    from mcomix import comicinfo

FOLDER = tempfile.mkdtemp(prefix='mcomix-fuzz-comicinfo-')
PATH = os.path.join(FOLDER, comicinfo.NAME)
#: Pages that are not there: their sizes are left out, as for a page
#: whose picture cannot be read.
PAGES = [os.path.join(FOLDER, name) for name in ('01.jpg', '02.png', '03.webp')]


def TestOneInput(data: bytes) -> None:
    with open(PATH, 'wb') as fp:
        fp.write(data)
    comicinfo.describe(PATH)
    comicinfo.describe_comicbookinfo(data)
    comicinfo.zip_comment(PATH)
    comicinfo.reads_right_to_left(PATH)
    for count in (len(PAGES), 1):
        found = comicinfo.chapters(PATH, count)
        pages = [page for _title, page in found]
        if pages != sorted(pages) \
                or not all(title and 1 <= page <= count for title, page in found):
            raise AssertionError('chapters: %r' % found)
        written = comicinfo.for_pages(PAGES[:count], data)
        if written is not None:
            root = ElementTree.fromstring(written)
            # The first Pages is the one MComix reads, of a file that
            # has more than the one the format allows.
            pages_element = root.find('Pages')
            listed = [page.get('Image') for page in
                      (() if pages_element is None else pages_element.iterfind('Page'))]
            if root.findtext('PageCount') != str(count) \
                    or listed != [str(number) for number in range(count)]:
                raise AssertionError('counts other pages: %r' % written)
            if comicinfo.for_pages(PAGES[:count], written) is not None:
                raise AssertionError('not settled: %r' % written)


if __name__ == '__main__':
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
