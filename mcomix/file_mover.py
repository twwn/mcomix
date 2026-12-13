"""file_mover.py - Moving the opened file, or the archive it is in,
into another directory."""

import contextlib
import errno
import itertools
import os
import shutil
import tempfile
import threading
from collections.abc import Callable
from typing import BinaryIO

from mcomix import portability
from mcomix import tools


def same_file_system(path: str, directory: str) -> bool:
    """Whether <path> and <directory> live on the same file system.

    Two paths that do share one are moved between by a rename, which
    costs nothing whatever the file weighs; two that do not are moved by
    copying the whole of it and removing the original.
    """
    return os.stat(path).st_dev == os.stat(directory).st_dev


def check_room_for(path: str, directory: str) -> None:
    """Raise ENOSPC if <path> will not fit in <directory>.

    Only a move that crosses file systems needs room at all: within one
    the file is renamed and not a byte of it is written again.  Across
    them shutil.move() copies the file and unlinks the original
    afterwards, so the whole of it has to fit at the far end before any
    of it is given up at the near one.  Letting the copy run into a full
    disk works - it raises, and the half-written file is removed - but
    only after however long it takes to write a book, and with the disk
    full in the meantime.
    """
    if same_file_system(path, directory):
        return
    if os.path.getsize(path) > shutil.disk_usage(directory).free:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), directory)


def lies_in(path: str, directory: str) -> bool:
    """Whether the file at <path> is in <directory> already, by
    whatever path either is reached: moving it there would find its own
    name taken by itself."""
    try:
        return os.path.samefile(os.path.dirname(os.path.abspath(path)),
                                directory)
    except OSError:
        return False


def can_replace(taken: "list[tuple[str, str]]") -> bool:
    """Whether a move may write over every file in <taken>, as taken()
    lists them: each a file, and not the volume moving to it.

    A folder of that name is no file to write over, nor is the file a
    symbolic link leads to, and a book moved into the folder it is in
    finds its own name taken by itself.
    """
    return all(_replaceable(volume, target) for volume, target in taken)


def _replaceable(path: str, target: str) -> bool:
    """Whether moving <path> to <target> may write over what is there."""
    try:
        return os.path.isfile(target) and not os.path.islink(target) \
            and not os.path.samefile(path, target)
    except OSError:
        return False


def _check_name_free(path: str, target: str, replace: bool) -> None:
    """Raise FileExistsError if <target> is taken, unless <replace> asks
    for a file there to be written over and it may be."""
    if os.path.lexists(target) and not (
            replace and _replaceable(path, target)):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)


def _landing(volumes: list[str], directory: str,
             name: "str | None") -> list[tuple[str, str]]:
    """Each of <volumes>, as archive_tools.volume_set() gives them, with
    where it lands moved into <directory> and called <name> there (its
    own name where None).  A RAR set keeps its numbering under a new
    name (archive_tools.volume_set_renamed()), since the reader finds
    each volume by the name of the one before."""
    from mcomix import archive_tools
    renamed = archive_tools.volume_set_renamed(
        volumes, name or os.path.basename(volumes[0]))
    return [(volume, os.path.join(directory, os.path.basename(target)))
            for volume, target in zip(volumes, renamed)]


def taken(path: str, directory: str,
          name: "str | None" = None) -> list[tuple[str, str]]:
    """The files of the book at <path> whose names something in
    <directory> holds, moved there and called <name> (its own name
    where None): each with the path it would take."""
    from mcomix import archive_tools
    return _taken(archive_tools.volume_set(path), directory, name)


def _taken(volumes: list[str], directory: str,
           name: "str | None") -> list[tuple[str, str]]:
    """taken(), for the book in <volumes>."""
    return [(volume, target)
            for volume, target in _landing(volumes, directory, name)
            if os.path.lexists(target)]


def free_name(path: str, directory: str) -> str:
    """The first name with a number put to it, "Book (1).cbz" on, that
    the book at <path> can be moved into <directory> under without
    taking a name something there holds, for each of its volumes."""
    from mcomix import archive_tools
    volumes = archive_tools.volume_set(path)
    for number in itertools.count(1):
        name = archive_tools.numbered_name(volumes, number)
        if not _taken(volumes, directory, name):
            return name
    raise AssertionError('itertools.count() does not end')


def move_file(path: str, directory: str, *, name: "str | None" = None,
              replace: bool = False,
              waiting: "Callable[[Copy], None] | None" = None) -> str:
    """Move <path> into <directory>, called <name> there (its own name
    where None), and return where it now is.

    Raises FileExistsError if <directory> holds a file of that name
    already: a move is not a way to overwrite one unasked, and
    shutil.move() would replace it without a word.  <replace> asks for
    it to be written over, where it is a file (can_replace()).  Raises
    OSError for anything else that goes wrong on the way - no room at
    the far end, or a directory that will not be written to - having
    moved nothing and replaced nothing.  A move to another file system
    copies the file on a thread of its own, which <waiting> is handed
    to wait on (Copy); a copy it stops raises ECANCELED, as having
    moved nothing.
    """
    target = os.path.join(directory, name or os.path.basename(path))
    _check_name_free(path, target, replace)
    check_room_for(path, directory)
    if same_file_system(path, directory):
        # A rename, which Windows refuses for a moment while something
        # reads the file.  shutil.move() would answer that by copying
        # the file and then failing to remove the original, leaving the
        # book in both places.
        portability.rename_once_closed(_renaming(replace), path, target)
    else:
        _move_across_file_systems(path, target, replace, waiting)
    return target


def move_book(path: str, directory: str, *, name: "str | None" = None,
              replace: bool = False,
              waiting: "Callable[[Copy], None] | None" = None) -> str:
    """Move the book at <path> into <directory>, and return where it now
    is: move_file(), with the later volumes of the RAR set <path> is
    the first of (archive_tools.volume_set()).

    The set is listed as one book and read from its first volume, which
    without the rest beside it is a book cut short, and the rest would
    be listed nowhere.  So it moves whole or not at all: every name is
    checked free, and the room for all of them, before the first file
    goes, and a volume that fails on the way takes the ones moved
    before it back.  <name> is the first volume's; the set keeps its
    numbering under it (_landing()).  <waiting> waits on each copy, as
    for move_file(); the volumes moved before one that is stopped are
    taken back without it.
    """
    # Deferred: archive_tools imports the archive handlers, which
    # moving a loose image has no use for.
    from mcomix import archive_tools
    volumes = archive_tools.volume_set(path)
    if len(volumes) == 1:
        return move_file(path, directory, name=name, replace=replace,
                         waiting=waiting)
    landing = _landing(volumes, directory, name)
    for volume, target in landing:
        _check_name_free(volume, target, replace)
    if not same_file_system(path, directory) and sum(
            os.path.getsize(volume) for volume in volumes) \
            > shutil.disk_usage(directory).free:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), directory)
    moved: list[tuple[str, str]] = []
    try:
        for volume, target in landing:
            moved.append((volume, move_file(
                volume, directory, name=os.path.basename(target),
                replace=replace, waiting=waiting)))
    except OSError:
        for volume, target in reversed(moved):
            with contextlib.suppress(OSError):
                move_file(target, os.path.dirname(volume),
                          name=os.path.basename(volume))
        raise
    return moved[0][1]


def _renaming(replace: bool) -> Callable[[str, str], None]:
    """os.replace() where a move is to write over a file (<replace>),
    which it does in one step; os.rename() otherwise, which refuses to
    on Windows."""
    return os.replace if replace else os.rename


class Copy:

    """A file copied on a thread of its own, for a move to another file
    system: a large book on a slow disk takes minutes, and the windows
    stay drawn meanwhile, and the copy can be stopped (save_progress
    shows it as a save is shown)."""

    #: How much is read and written at a time, in bytes.
    CHUNK = 1 << 20

    def __init__(self, source: str, destination: str) -> None:
        self._source = source
        self._destination = destination
        self._total = os.path.getsize(source)
        self._copied = 0
        self._stop = threading.Event()
        self._error: OSError | None = None
        self._thread = threading.Thread(target=self._run, name='move')

    def start(self) -> None:
        self._thread.start()

    def finished(self, timeout: "float | None" = 0) -> bool:
        """Whether the copy is done, having waited up to <timeout>
        seconds for it (None: until it is)."""
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def stop(self) -> None:
        """Have the copy leave off before its next chunk."""
        self._stop.set()

    def progress(self) -> tuple[int, int]:
        """How many bytes are copied, out of how many."""
        return self._copied, self._total

    def raise_error(self) -> None:
        """Raise what the finished copy failed with, if anything."""
        if self._error is not None:
            raise self._error

    def _run(self) -> None:
        try:
            _copy_file(self._source, self._destination, self)
        except OSError as error:
            self._error = error

    def write_to(self, destination: BinaryIO, data: bytes) -> None:
        """Write <data>, a chunk of the file, unless the copy is to
        stop: then raise ECANCELED."""
        if self._stop.is_set():
            raise OSError(errno.ECANCELED, os.strerror(errno.ECANCELED),
                          self._destination)
        destination.write(data)
        self._copied += len(data)


def _copy_file(source: str, destination: str, copy: Copy) -> None:
    """Copy <source> to <destination> a chunk at a time, through <copy>,
    and then its times and mode, as shutil.copy2() does."""
    with open(source, 'rb') as reading, open(destination, 'wb') as writing:
        while data := reading.read(copy.CHUNK):
            copy.write_to(writing, data)
    shutil.copystat(source, destination)


def _until_copied(copy: Copy) -> None:
    copy.finished(None)


def _move_across_file_systems(
        path: str, target: str, replace: bool,
        waiting: "Callable[[Copy], None] | None" = None) -> None:
    """Copy <path> to <target>, and remove the original.

    The copy is written beside <target> under a name of its own, and
    takes <target>'s only once it is whole: a copy that fails, for a
    full disk or anything else, leaves no part of itself behind for a
    second try to find its name taken, and leaves the file it was to
    replace (<replace>) as it was.  An original that will not go, from
    a folder that can be read and not written to, has its copy taken
    back where nothing was replaced; where a file was, the book stays
    in both places rather than in neither.
    """
    handle, part = tempfile.mkstemp(dir=os.path.dirname(target),
                                    prefix='.' + os.path.basename(target),
                                    suffix='.part')
    os.close(handle)
    try:
        copy = Copy(path, part)
        copy.start()
        (waiting or _until_copied)(copy)
        copy.raise_error()
        portability.rename_once_closed(_renaming(replace), part, target)
    except OSError:
        with contextlib.suppress(OSError):
            tools.remove_file(part)
        raise
    # The copy has the original's attributes, which on Windows may be
    # read-only, and Windows removes neither without being told to.
    try:
        tools.remove_file(path)
    except OSError:
        if not replace:
            with contextlib.suppress(OSError):
                tools.remove_file(target)
        raise


# vim: expandtab:sw=4:ts=4
