"""What holds of every book a handler opens, for the targets that open
one: nothing raised says only that the reader did not fall over."""

import os
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable

from mcomix import comicinfo
from mcomix.archive import archive_base


def unpack(archive: archive_base.BaseArchive, folder: str,
           writes_comicinfo: Callable[[], bool] = lambda: False) -> None:
    """List the open <archive> and extract each page into <folder>.

    Each name is listed once and stays inside <folder>, and nothing is
    written that is not listed.  Where <writes_comicinfo> says, once the
    book is listed, that its ComicInfo.xml is of MComix's own making, it
    has to be one that can be read.
    """
    names = archive.list_contents()
    if len(set(names)) != len(names):
        raise AssertionError('listed twice: %r' % names)
    root = os.path.abspath(folder)
    for name in names:
        if not os.path.abspath(os.path.join(root, name)).startswith(root + os.sep):
            raise AssertionError('outside the folder: %r' % name)
        archive.extract(name, folder)
    written = {os.path.relpath(os.path.join(parent, name), root)
               for parent, _folders, files in os.walk(root) for name in files}
    unlisted = written - {os.path.normpath(name) for name in names}
    if unlisted:
        raise AssertionError('written and not listed: %r' % unlisted)
    if writes_comicinfo() and comicinfo.NAME in names:
        ElementTree.parse(os.path.join(root, comicinfo.NAME))
