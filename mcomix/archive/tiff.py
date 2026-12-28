"""A TIFF of several pages, read as a book of them.

A TIFF holds any number of pictures one after the other, and a scanner
or a fax program saves a document of several pages as one such file.
TiffArchive lists each of those pictures as a page and writes it out,
when it is wanted, as a TIFF of its own, which is then read like any
other image.  Pillow does the reading and the writing.

Not every picture in a TIFF is a page: a smaller copy of one, kept for
previews, and a transparency mask are marked as such, and are left out.
A TIFF with one page is no book, and stays the image it is.
"""

import os
import re
import threading
from collections.abc import Iterator

from PIL import Image, features

from mcomix import log
from mcomix.archive import archive_base

#: How a TIFF begins, in either byte order, and a BigTIFF after them.
SIGNATURES = (b'II*\x00', b'MM\x00*', b'II+\x00', b'MM\x00+')
#: The names a TIFF is taken for a book under.  A camera's raw file is
#: a TIFF by its first bytes too, with a preview and the sensor's data
#: as its pictures, and is no book.
_EXTENSIONS = ('.tif', '.tiff')

#: The tag that says what kind of picture one is, and its bits for a
#: reduced copy of another picture and for a transparency mask.
_NEW_SUBFILE_TYPE = 254
_REDUCED_IMAGE = 1
_MASK = 4

#: The tags for the dots to the unit across and down, and the most one
#: may exceed the other by and still be believed.
_X_RESOLUTION = 282
_Y_RESOLUTION = 283
_MOST_STRETCH = 4
_ORIENTATION = 274

_PAGE_NAME = re.compile(r'^page([0-9]+)\.tif$')


#: The longest side of what is taken for a preview where nothing marks
#: it: Exif lays a camera's TIFF out as the photograph and then its
#: thumbnail of 160 by 120, and has no tag for saying which is which.
_PREVIEW_SIDE = 256


def _is_page(image: Image.Image, first: tuple[int, int] | None) -> bool:
    """Whether the picture <image> stands at is a page of its own;
    <first> is the size of the file's first picture, None for that
    picture itself."""
    tags = getattr(image, 'tag_v2', {})
    kind = tags.get(_NEW_SUBFILE_TYPE)
    if isinstance(kind, int):
        return not kind & (_REDUCED_IMAGE | _MASK)
    if first is None:
        return True
    width, height = image.size
    return not (max(width, height) <= _PREVIEW_SIDE
                and width < first[0] and height < first[1])


def _stretch(image: Image.Image) -> tuple[float, float] | None:
    """How far the picture <image> stands at is to be widened and
    heightened for its dots to be square, None where they are: a fax in
    standard resolution has 204 dots to the inch across and 98 down,
    and shown dot for pixel is a sheet half as tall as it was."""
    tags = getattr(image, 'tag_v2', {})
    try:
        across = float(tags.get(_X_RESOLUTION, 0))
        down = float(tags.get(_Y_RESOLUTION, 0))
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if across <= 0 or down <= 0:
        return None
    ratio = max(across, down) / min(across, down)
    # Nearly square is square, and a ratio no device has is a mistake
    # in the file.
    if not 1.05 < ratio <= _MOST_STRETCH:
        return None
    # The tags speak of the picture as it is stored; turned onto its
    # side, as it is read, across is down.
    if tags.get(_ORIENTATION) in (5, 6, 7, 8):
        across, down = down, across
    return (1.0, ratio) if down < across else (ratio, 1.0)


def _page_frames(image: Image.Image, at_most: int | None = None) \
        -> list[int]:
    """Which of the pictures in <image> are pages, by their position in
    the file; no more than <at_most> of them are looked for.

    A damaged picture is left out.  Two in a row end the file: where
    Pillow cannot read a picture's directory it does not learn where the
    next one is either, and fails on the same one for ever.
    """
    frames: list[int] = []
    first: tuple[int, int] | None = None
    frame = 0
    damaged = False
    while at_most is None or len(frames) < at_most:
        try:
            image.seek(frame)
            if _is_page(image, first):
                frames.append(frame)
            if first is None:
                first = image.size
            damaged = False
        except EOFError:
            break
        except Exception as error:
            # Pillow fails on a damaged directory in many ways:
            # SyntaxError, TypeError, KeyError and ValueError among them.
            log.warning('TIFF picture %d: %s', frame + 1, error)
            if damaged:
                break
            damaged = True
        frame += 1
    return frames


def is_book(path: str, magic: bytes) -> bool:
    """Whether the file at <path>, which begins with <magic>, is a TIFF
    of more than one page.  Never raises: a TIFF that cannot be read is
    no book."""
    if not magic.startswith(SIGNATURES) \
            or not path.lower().endswith(_EXTENSIONS):
        return False
    try:
        with Image.open(path, formats=('TIFF',)) as image:
            return len(_page_frames(image, 2)) == 2
    except Exception:
        return False


class TiffArchive(archive_base.BaseArchive):

    """The pages of a TIFF, as though they were the files of an archive.

    The TIFF stays open for as long as the handler does: a page is read
    out of it when it is extracted.
    """

    def __init__(self, archive: str) -> None:
        super().__init__(archive)
        self._image: Image.Image | None = Image.open(
            archive, formats=('TIFF',))
        #: The position in the file of each page, in the order listed.
        self._frames: list[int] | None = None
        #: One picture of the file is current at a time, so one page is
        #: read at a time.
        self._reading = threading.Lock()

    def _pages(self) -> list[int]:
        """The position of each page; none once the file is closed.
        Called with the file to itself."""
        if self._image is None:
            return []
        if self._frames is None:
            self._frames = _page_frames(self._image)
        return self._frames

    def iter_contents(self) -> Iterator[str]:
        """Name each page after its number in the document."""
        with self._reading:
            count = len(self._pages())
        for number in range(1, count + 1):
            yield 'page%05d.tif' % number

    def extract(self, filename: str, destination_dir: str) -> None:
        """Write page <filename> to <destination_dir> as a TIFF of that
        one picture, turned the way the document says it is to be seen.
        """
        match = _PAGE_NAME.match(filename)
        if match is None:
            return
        destination_path = os.path.join(destination_dir, filename)
        with self._reading:
            image = self._image
            frames = self._pages()
            if image is None or not 0 < int(match[1]) <= len(frames):
                return
            image.seek(frames[int(match[1]) - 1])
            # Pillow checks the size of the first picture alone, when
            # it opens the file.
            width, height = image.size
            stretch = _stretch(image)
            ratio = max(stretch) if stretch is not None else 1
            if Image.MAX_IMAGE_PIXELS is not None \
                    and width * height * ratio > Image.MAX_IMAGE_PIXELS:
                raise Image.DecompressionBombError(
                    '%s: page of %dx%d pixels' % (filename, width, height))
            # A copy, which has the pixels, turned as the document says,
            # and the colour profile, and none of the document's tags:
            # Pillow hands every tag of the file it saves from to
            # libtiff, which refuses some of them and has taken the
            # process down over others.
            page = image.copy()
        if stretch is not None:
            page = page.resize(
                (round(page.width * stretch[0]),
                 round(page.height * stretch[1])),
                Image.Resampling.NEAREST if page.mode in ('1', 'P')
                else Image.Resampling.BILINEAR)
        # Packed without loss, whatever the document packed it with: a
        # scan of text to a hundredth of its size, anything else to
        # what costs the least time.  What libtiff will not pack that
        # way is written as it is, and a mode TIFF cannot hold as
        # the nearest it can.
        packed = None
        if features.check('libtiff'):
            packed = 'group4' if page.mode == '1' else 'tiff_lzw'
        # Pillow turns La, grey whose alpha it was multiplied by, into
        # nothing but LA.
        nearest = ('LA' if page.mode == 'La'
                   else 'RGBA' if page.has_transparency_data else 'RGB')
        failure: Exception | None = None
        for compression, mode in ((packed, None), (None, None),
                                  (None, nearest)):
            try:
                picture = page if mode is None else page.convert(mode)
                with self._create_file(destination_path) as new:
                    picture.save(new, format='TIFF', compression=compression)
                return
            except (OSError, ValueError, RuntimeError, KeyError) as error:
                failure = failure or error
        assert failure is not None
        raise failure

    def close(self) -> None:
        """Let go of the file."""
        with self._reading:
            if self._image is not None:
                self._image.close()
                self._image = None


# vim: expandtab:sw=4:ts=4
