"""The KFX handler, over books put together here.

No KFX comic free of DRM is to be had, so the books are built from the
description of the format: containers whose entities are Ion values
written by test_ion.dumps(), and pictures made by Pillow.
"""

import io
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock

from PIL import Image, ImageChops

from . import MComixTest, removal_held_once, replace_held_once, wait_for
from .test_file_handler import _WindowTest
from .test_ion import Annotated, dumps

from mcomix import archive_tools
from mcomix import comicinfo
from mcomix import constants
from mcomix.archive import kfx
from mcomix.archive.ion import Symbol
from mcomix.preferences import prefs

# The symbols of YJ_symbols the books below use.
NAMELESS = Symbol(348)
RAW_MEDIA, EXTERNAL_RESOURCE, DOCUMENT_DATA, METADATA = 417, 164, 538, 258
CONTAINER_ENTITY_MAP = 419
SECTION, STORYLINE, STYLE, BOOK_METADATA = 260, 259, 157, 490
CONTAINER, IMAGE, ZOOM_TARGET = Symbol(270), Symbol(271), Symbol(439)
SCALE_FIT, PAGE_SPREAD = Symbol(326), Symbol(437)
JPG, PNG, JXR, PDF = Symbol(285), Symbol(284), Symbol(548), Symbol(565)
RIGHT_TO_LEFT, VERTICAL_RIGHT_TO_LEFT = Symbol(375), Symbol(559)

#: The max_id of the YJ_symbols import: the highest symbol ID it
#: reaches, the system symbols counted.  The book's own symbols follow.
SHARED_MAX_ID = 859


def picture(size=(8, 12), colour=(200, 30, 90), format='JPEG', image=None):
    """A picture of <size>, all <colour> or <image>, encoded as <format>."""
    data = io.BytesIO()
    (image or Image.new('RGB', size, colour)).save(data, format)
    return data.getvalue()


def jpeg_xr(image):
    """<image> encoded losslessly as JPEG XR by jxrlib's JxrEncApp,
    which reads a BMP of colour and a PNM of grey."""
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, 'in.bmp' if image.mode == 'RGB' else 'in.pnm')
        image.save(source)
        encoded = os.path.join(folder, 'out.jxr')
        subprocess.run([shutil.which('JxrEncApp'), '-i', source, '-o', encoded,
                        '-q', '1'], check=True, stdout=subprocess.DEVNULL)
        with open(encoded, 'rb') as fp:
            return fp.read()


#: Where jxrlib is not installed, the tests of JPEG XR are skipped.
with_jxrlib = unittest.skipUnless(
    shutil.which('JxrEncApp') and shutil.which('JxrDecApp'),
    'jxrlib (JxrEncApp and JxrDecApp) is not installed')


def gradient(width, height):
    """A picture no two of whose pixels are alike, as far as it goes."""
    image = Image.new('RGB', (width, height))
    image.putdata([(x * 7 % 256, y * 5 % 256, (x * y) % 256)
                   for y in range(height) for x in range(width)])
    return image


class Book:

    """A KFX book being put together: its own symbols, and its entities."""

    def __init__(self, shared_max_id=SHARED_MAX_ID):
        self.shared_max_id = shared_max_id
        self.symbols = []
        self.entities = []

    def symbol(self, text):
        """The book's own symbol for <text>, added if it is new."""
        if text not in self.symbols:
            self.symbols.append(text)
        return Symbol(self.shared_max_id + 1 + self.symbols.index(text))

    def add(self, type, name, value):
        """An entity of <type>, named <name> (None for none), holding
        <value>: bytes as they are, anything else as Ion."""
        name = NAMELESS if name is None else self.symbol(name)
        payload = value if isinstance(value, bytes) else dumps(value)
        self.entities.append((type, name, payload))

    def reading_order(self, *sections, source=DOCUMENT_DATA, fields=()):
        self.add(source, None, {169: [{178: Symbol(351), 170: [
            self.symbol(section) for section in sections]}], **dict(fields)})

    def resource(self, name, location, size=(8, 12), format=JPG, fields=()):
        """The external resource <name>, whose bytes are at <location>,
        with <fields> besides."""
        value = {175: self.symbol(name), 161: format, 162: 'image/jpg',
                 422: size[0], 423: size[1], **dict(fields)}
        if location is not None:
            value[165] = location
        self.add(EXTERNAL_RESOURCE, name, value)

    def page(self, section, resource):
        """Section <section>, a page drawing resource <resource>."""
        self.add(SECTION, section, {174: self.symbol(section), 141: [
            {155: 1, 159: CONTAINER, 156: SCALE_FIT, 66: 8, 67: 12,
             146: [{155: 2, 159: IMAGE, 175: self.symbol(resource)}]}]})

    def picture_page(self, number, data):
        """Section c<number>, a page showing the JPEG <data>."""
        self.page('c%d' % number, 'e%d' % number)
        self.resource('e%d' % number, 'rsrc%d' % number)
        self.add(RAW_MEDIA, 'rsrc%d' % number, data)

    def comic(self, *pages, document=()):
        """A comic of <pages>, pictures in reading order, each its own
        page, resource and bytes; the last picture's bytes the last
        entity.  <document> adds to the document data."""
        self.reading_order(*('c%d' % number for number in range(len(pages))),
                           fields=document)
        for number, data in enumerate(pages):
            self.picture_page(number, data)
        return self

    def container(self, container_id='CR!TEST', info=None, symbols=True,
                  entity_info=None, types=None):
        """The book as one container, or the part of it of <types>.
        <info> and <entity_info> add to or replace what the container
        info and each entity's say."""
        index = b''
        data = b''
        for type, name, payload in self.entities:
            if types is not None and type not in types:
                continue
            header = dumps({410: 0, 411: 0, **(entity_info or {})})
            entity = (b'ENTY' + struct.pack('<HI', 1, 10 + len(header))
                      + header + payload)
            index += struct.pack('<IIQQ', name, type, len(data), len(entity))
            data += entity
        table = dumps(Annotated([3], {
            6: [{4: 'YJ_symbols', 5: 10, 8: self.shared_max_id}],
            7: list(self.symbols),
            8: self.shared_max_id + len(self.symbols)})) if symbols else b''
        index_start = 18
        table_start = index_start + len(index)
        info_start = table_start + len(table)
        fields = {409: container_id, 410: 0, 411: 0, 412: 4096,
                  413: index_start, 414: len(index)}
        if table:
            fields.update({415: table_start, 416: len(table)})
        fields.update(info or {})
        container_info = dumps(fields)
        trailer = b'[]'
        start = info_start + len(container_info) + len(trailer)
        header = b'CONT' + struct.pack('<HIII', 2, start, info_start,
                                       len(container_info))
        return header + index + table + container_info + trailer + data


#: The parts a book is split into, by the entities each holds.
MAIN_TYPES = (DOCUMENT_DATA, SECTION, STORYLINE)
METADATA_TYPES = (BOOK_METADATA, CONTAINER_ENTITY_MAP, EXTERNAL_RESOURCE)
RESOURCE_TYPES = (RAW_MEDIA,)


def split_book(pages, main='CR!MAIN', metadata='CR!META', resources='CR!RES',
               numbered_apart=False):
    """A comic of <pages>, as Amazon delivers one: its main container,
    its metadata container, whose map names the other two, and its
    resource container, which has no symbol table of its own and names
    its entities by the metadata container's.  <numbered_apart> numbers
    the main container's own symbols differently from the others'."""
    book = Book().comic(*pages)
    book.add(BOOK_METADATA, None, {491: []})
    book.add(CONTAINER_ENTITY_MAP, None, {252: [
        {155: main, 181: [book.symbol('c0')]},
        {155: resources, 181: [book.symbol('rsrc0')]}]})
    main_book = book
    if numbered_apart:
        main_book = Book()
        main_book.symbol('numbered apart')
        main_book.comic(*pages)
    return (main_book.container(main, types=MAIN_TYPES),
            book.container(metadata, types=METADATA_TYPES),
            book.container(resources, types=RESOURCE_TYPES, symbols=False))


class KfxTest(MComixTest):

    def write(self, data, name='book.kfx'):
        path = os.path.join(self.tmp_dir, name)
        with open(path, 'wb') as fp:
            fp.write(data)
        return path

    def open(self, data):
        archive = kfx.KfxArchive(self.write(data))
        self.addCleanup(archive.close)
        return archive

    def test_a_comic(self):
        """A book of one container lists its pages in reading order, and
        each holds its picture's bytes as the book stores them; a file
        that begins as a container is a KFX book, whatever its name."""
        pages = [picture(colour=(n * 60, 0, 0)) for n in range(3)]
        archive = self.open(Book().comic(*pages).container())
        self.assertEqual(['page00001.jpg', 'page00002.jpg', 'page00003.jpg'],
                         archive.list_contents())
        for number, data in enumerate(pages, 1):
            self.assertEqual(data, self.extracted(archive, 'page%05d.jpg' % number))
        self.assertEqual(constants.KFX, archive_tools.archive_mime_type(
            self.write(Book().comic(pages[0]).container(), 'book')))
        self.assertEqual((constants.KFX, 3), archive_tools.get_archive_info(
            self.write(Book().comic(*pages).container()))[:2])

    def test_reading_order(self):
        """The pages come in the reading order's order, whatever order
        the container keeps their entities in."""
        book = Book()
        for number in (2, 0, 1):
            book.page('c%d' % number, 'e%d' % number)
            book.resource('e%d' % number, 'rsrc%d' % number, format=PNG)
            book.add(RAW_MEDIA, 'rsrc%d' % number,
                     picture(colour=(number, 0, 0), format='PNG'))
        book.reading_order('c0', 'c1', 'c2')
        archive = self.open(book.container())
        self.assertEqual([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [
            Image.open(io.BytesIO(self.extracted(archive, name))).getpixel((0, 0))
            for name in archive.list_contents()])

    def test_older_books_keep_the_order_in_their_metadata(self):
        book = Book()
        for number in (1, 0):
            book.page('c%d' % number, 'e%d' % number)
            book.resource('e%d' % number, 'rsrc%d' % number)
            book.add(RAW_MEDIA, 'rsrc%d' % number, picture((number + 1, 1)))
        book.reading_order('c0', 'c1', source=METADATA)
        archive = self.open(book.container())
        self.assertEqual(picture((1, 1)),
                         self.extracted(archive, 'page00001.jpg'))

    def test_a_spread(self):
        """A section that is a spread shows its two pages, in the order
        its storyline lists them."""
        book = Book()
        book.picture_page(0, picture((1, 1)))
        book.add(SECTION, 'spread', {174: book.symbol('spread'), 141: [
            {155: 10, 159: CONTAINER, 156: PAGE_SPREAD,
             176: book.symbol('story')}]})
        book.add(STORYLINE, 'story', {176: book.symbol('story'), 146: [
            {155: 11 + side, 159: CONTAINER, 156: SCALE_FIT, 146: [
                {155: 13 + side, 159: IMAGE, 175: book.symbol('half%d' % side)}]}
            for side in (0, 1)]})
        for side in (0, 1):
            book.resource('half%d' % side, 'h%d' % side)
            book.add(RAW_MEDIA, 'h%d' % side, picture((2 + side, 1)))
        book.reading_order('c0', 'spread')
        archive = self.open(book.container())
        self.assertEqual(3, len(archive.list_contents()))
        self.assertEqual(picture((2, 1)), self.extracted(archive, 'page00002.jpg'))
        self.assertEqual(picture((3, 1)), self.extracted(archive, 'page00003.jpg'))

    def test_what_is_not_shown(self):
        """An element marked to be ignored, and a zoom target, which
        repeats a panel, draw no page; a background, the element's own
        or its style's, does."""
        book = Book()
        book.add(SECTION, 's', {174: book.symbol('s'), 141: [
            {155: 1, 159: CONTAINER, 146: [
                {155: 2, 159: IMAGE, 175: book.symbol('hidden'), 69: True},
                {155: 3, 159: ZOOM_TARGET, 146: [
                    {155: 4, 159: IMAGE, 175: book.symbol('zoomed')}]},
                {155: 5, 159: CONTAINER, 157: book.symbol('style')},
                {155: 6, 159: CONTAINER, 479: book.symbol('own')},
            ]}]})
        book.add(STYLE, 'style', {479: book.symbol('styled')})
        for number, name in enumerate(('hidden', 'zoomed', 'styled', 'own')):
            book.resource(name, name)
            book.add(RAW_MEDIA, name, picture((number + 1, 1)))
        book.reading_order('s')
        archive = self.open(book.container())
        self.assertEqual(['page00001.jpg', 'page00002.jpg'], archive.list_contents())
        self.assertEqual(picture((3, 1)), self.extracted(archive, 'page00001.jpg'))
        self.assertEqual(picture((4, 1)), self.extracted(archive, 'page00002.jpg'))

    def test_without_a_reading_order(self):
        """A book without a reading order shows its pictures in the order
        its container lists them, but not a thumbnail, another
        resolution of a picture, or a picture of the Kindle's own."""
        book = Book()
        book.resource('e0', 'r0', fields={214: Annotated([164], book.symbol('thumb'))})
        book.resource('thumb', 'rt')
        book.resource('e1', 'r1', fields={635: [book.symbol('big')]})
        book.resource('big', 'rb', size=(16, 24))
        book.resource('toc', 'rc')
        book.add(387, None, {212: [book.symbol('toc')]})
        for location in ('r0', 'rt', 'r1', 'rb', 'rc'):
            book.add(RAW_MEDIA, location, picture())
        archive = self.open(book.container())
        self.assertEqual(['page00001.jpg', 'page00002.jpg'], archive.list_contents())

    def test_the_largest_resolution(self):
        """Of a picture's resolutions, the one larger than the rest in
        both width and height is shown; one larger in one only, one
        whose bytes are not there, and one in a format not shown (JPEG
        XR, without JxrDecApp) are passed over."""
        self.without_jxrlib()
        book = Book()
        book.page('c0', 'e0')
        book.resource('e0', 'small', fields={635: [
            book.symbol(name) for name in ('large', 'wide', 'gone', 'jxr')]})
        book.resource('wide', 'wide', size=(100, 12))
        book.resource('gone', 'nowhere', size=(400, 600))
        book.resource('jxr', 'jxr', size=(300, 450), format=JXR)
        book.resource('large', 'large', size=(16, 24))
        for number, location in enumerate(('small', 'wide', 'jxr', 'large')):
            book.add(RAW_MEDIA, location, picture(colour=(number, 0, 0)))
        book.reading_order('c0')
        archive = self.open(book.container())
        self.assertEqual(picture(colour=(3, 0, 0)),
                         self.extracted(archive, 'page00001.jpg'))

    def without_jxrlib(self):
        """Look for JxrDecApp where there is none, for this test."""
        patch = mock.patch.object(kfx, '_jxr_decoder', lambda: None)
        patch.start()
        self.addCleanup(patch.stop)

    def tiled(self, padding, primary=False, missing=(), stored_as=PNG,
              encode=lambda image: picture(image=image, format='PNG'),
              width=23, height=17):
        """A comic of one page whose picture, <width> by <height>, is cut
        into tiles of 10 by 6 overlapping by <padding>, the resolution
        shown or the page's own; and the picture.  The tiles are
        <stored_as>, each written by <encode>."""
        image = gradient(width, height)
        size = (10, 6)
        book = Book()
        rows = []
        for top in range(0, height, size[1]):
            row = []
            for left in range(0, width, size[0]):
                name = 'tile-%d-%d' % (top, left)
                box = (max(left - padding, 0), max(top - padding, 0),
                       min(left + size[0] + padding, width),
                       min(top + size[1] + padding, height))
                if name not in missing:
                    book.add(RAW_MEDIA, name, encode(image.crop(box)))
                row.append(name)
            rows.append(row)
        tiles = {636: rows, 637: size[0], 638: size[1], 797: padding}
        book.page('c0', 'e0')
        if primary:
            book.resource('e0', None, size=(width, height), format=stored_as,
                          fields=tiles)
        else:
            book.resource('e0', 'small', format=PNG, fields={635: [book.symbol('big')]})
            book.add(RAW_MEDIA, 'small', picture(format='PNG'))
            book.resource('big', None, size=(width, height), format=stored_as,
                          fields=tiles)
        book.reading_order('c0')
        return self.open(book.container()), image

    def test_tiles(self):
        """A picture cut into tiles is put together as it was, the tiles
        overlapping or not, and listed as a PNG."""
        for padding in (0, 2, 5):
            with self.subTest(padding=padding):
                archive, image = self.tiled(padding)
                self.assertEqual(['page00001.png'], archive.list_contents())
                shown = Image.open(io.BytesIO(
                    self.extracted(archive, 'page00001.png')))
                self.assertEqual(image.size, shown.size)
                self.assertIsNone(ImageChops.difference(
                    image, shown.convert('RGB')).getbbox())

    def test_missing_tiles(self):
        """A tile missing from another resolution of the picture passes
        that resolution over; from the page's own picture, it leaves a
        gap."""
        archive, _image = self.tiled(2, missing=('tile-6-10',))
        self.assertEqual(['page00001.png'], archive.list_contents())
        self.assertEqual((8, 12), Image.open(io.BytesIO(
            self.extracted(archive, 'page00001.png'))).size)
        archive, image = self.tiled(2, primary=True, missing=('tile-6-10',))
        shown = Image.open(io.BytesIO(self.extracted(archive, 'page00001.png')))
        self.assertEqual((10, 6, 20, 12), ImageChops.difference(
            image, shown.convert('RGB')).getbbox())
        self.assertEqual((255, 255, 255), shown.convert('RGB').getpixel((15, 9)))

    def test_tiles_of_a_picture_larger_than_pillow_opens(self):
        """A picture to be put together from tiles is left out where
        the size the book gives it is more than Pillow opens in one
        piece: a damaged or hostile book would otherwise have a canvas
        of any size made for it."""
        with mock.patch.object(Image, 'MAX_IMAGE_PIXELS', 23 * 17 - 1):
            archive, _image = self.tiled(0, primary=True)
            self.assertEqual([], archive.list_contents())
        with mock.patch.object(Image, 'MAX_IMAGE_PIXELS', 23 * 17):
            archive, _image = self.tiled(0, primary=True)
            self.assertEqual(['page00001.png'], archive.list_contents())

    def test_tiles_in_grey_and_a_last_cell_one_pixel_wide(self):
        """Tiles in grey make a picture in grey, and a last column or row
        of the grid one pixel across is drawn as any other."""
        archive, image = self.tiled(
            2, width=21, height=13,
            encode=lambda image: picture(image=image.convert('L'), format='PNG'))
        shown = Image.open(io.BytesIO(self.extracted(archive, 'page00001.png')))
        self.assertEqual('L', shown.mode)
        self.assertEqual((21, 13), shown.size)
        self.assertIsNone(ImageChops.difference(image.convert('L'), shown).getbbox())

    @with_jxrlib
    def test_jpeg_xr(self):
        """With JxrDecApp installed, a resolution in JPEG XR is shown
        like any other, decoded to a TIFF; a picture in grey stays in
        grey."""
        for image in (gradient(30, 40), gradient(30, 40).convert('L')):
            with self.subTest(mode=image.mode):
                book = Book()
                book.page('c0', 'e0')
                book.resource('e0', 'small', fields={635: [book.symbol('xr')]})
                book.add(RAW_MEDIA, 'small', picture())
                book.resource('xr', 'xr', size=(30, 40), format=JXR)
                book.add(RAW_MEDIA, 'xr', jpeg_xr(image))
                book.reading_order('c0')
                archive = self.open(book.container())
                self.assertEqual(['page00001.tif'], archive.list_contents())
                shown = Image.open(io.BytesIO(
                    self.extracted(archive, 'page00001.tif')))
                self.assertEqual(image.mode, shown.mode)
                self.assertIsNone(ImageChops.difference(image, shown).getbbox())
                self.assertEqual(['page00001.tif'],
                                 os.listdir(os.path.join(self.tmp_dir, 'out')))

    @with_jxrlib
    def test_jpeg_xr_decoded_while_windows_holds_its_files(self):
        """The JPEG XR given to JxrDecApp and the TIFF it writes are
        removed once read; Windows refuses that for a moment while a
        virus scanner reads them, which made the page fail."""
        book = Book()
        book.page('c0', 'e0')
        book.resource('e0', 'xr', size=(30, 40), format=JXR)
        book.add(RAW_MEDIA, 'xr', jpeg_xr(gradient(30, 40)))
        book.reading_order('c0')
        archive = self.open(book.container())
        with removal_held_once('*.jxr', '*.tif') as refused:
            shown = Image.open(io.BytesIO(
                self.extracted(archive, 'page00001.tif')))
            # Tiles are decoded each to a TIFF of their own.
            tiled, _image = self.tiled(2, stored_as=JXR, encode=jpeg_xr)
            self.extracted(tiled, 'page00001.png')
        self.assertEqual((30, 40), shown.size)
        self.assertEqual({'.jxr', '.tif'},
                         {os.path.splitext(path)[1] for path in refused})

    @with_jxrlib
    def test_jpeg_xr_tiles(self):
        archive, image = self.tiled(2, stored_as=JXR, encode=jpeg_xr)
        self.assertEqual(['page00001.png'], archive.list_contents())
        shown = Image.open(io.BytesIO(self.extracted(archive, 'page00001.png')))
        self.assertIsNone(ImageChops.difference(image, shown.convert('RGB')).getbbox())
        self.assertEqual(['page00001.png'],
                         os.listdir(os.path.join(self.tmp_dir, 'out')))

    def _pdf_book(self):
        """A book of three pages that are pages of one embedded PDF, the
        second, the first and a fourth it does not have, which Pillow
        writes: pages of 20 by 30 and 40 by 50 points."""
        pdf = io.BytesIO()
        first, second = Image.new('RGB', (20, 30), 'red'), Image.new('RGB', (40, 50), 'blue')
        first.save(pdf, 'PDF', resolution=72, save_all=True, append_images=[second])
        book = Book()
        book.add(RAW_MEDIA, 'replica', pdf.getvalue())
        for number, page in enumerate((1, 0, 3)):
            book.page('c%d' % number, 'p%d' % number)
            book.resource('p%d' % number, 'replica', size=(20, 30), format=PDF,
                          fields={564: page})
        book.reading_order('c0', 'c1', 'c2')
        return book.container()

    @unittest.skipUnless(archive_tools.pdf_available(),
                         'neither PyMuPDF nor MuPDF is installed')
    def test_pages_of_an_embedded_pdf(self):
        """Print replicas, and comics made from PDFs, keep their pages as
        pages of an embedded PDF, which were passed over: such a book
        showed nothing.  They are rendered with MComix' own PDF handler;
        a page the PDF does not have is left out, and the PDF is written
        out once and taken away with the book."""
        archive = kfx.KfxArchive(self.write(self._pdf_book()))
        self.assertEqual(['page00001.png', 'page00002.png', 'page00003.png'],
                         archive.list_contents())
        sizes = []
        for name in ('page00001.png', 'page00002.png'):
            page = Image.open(io.BytesIO(self.extracted(archive, name)))
            sizes.append(page.size)
            self.assertEqual({'blue' if name == 'page00001.png' else 'red'},
                             {self._colour(page.convert('RGB').getpixel((2, 2)))})
        # The second page is the larger one, at whatever resolution the
        # handler renders: both ways round in proportion.
        self.assertGreater(sizes[0][0], sizes[1][0])
        destination = os.path.join(self.tmp_dir, 'none')
        archive.extract('page00003.png', destination)
        self.assertFalse(os.path.exists(os.path.join(destination, 'page00003.png')))
        folder = archive._pdf_folder
        self.assertTrue(os.path.isdir(folder))
        archive.close()
        self.assertFalse(os.path.exists(folder))

    @unittest.skipUnless(archive_tools.pdf_available(),
                         'neither PyMuPDF nor MuPDF is installed')
    def test_a_page_of_an_embedded_pdf_while_windows_holds_it(self):
        """A page is rendered beside the book's PDF and moved into
        place; Windows refuses the move for a moment while a virus
        scanner reads the page just written."""
        archive = kfx.KfxArchive(self.write(self._pdf_book()))
        self.addCleanup(archive.close)
        with replace_held_once() as refusals:
            page = Image.open(io.BytesIO(
                self.extracted(archive, 'page00001.png')))
        self.assertEqual([], refusals)
        self.assertEqual({'blue'}, {self._colour(page.convert('RGB').getpixel((2, 2)))})

    @staticmethod
    def _colour(pixel):
        red, green, blue = pixel
        return 'red' if red > 200 and blue < 60 else 'blue' if blue > 200 and red < 60 else pixel

    def test_pages_of_an_embedded_pdf_without_a_pdf_handler(self):
        """Without PyMuPDF or MuPDF they are passed over, as before: a
        format that needs a program is offered only where it is there."""
        with unittest.mock.patch.object(archive_tools, 'pdf_available', lambda: False):
            archive = self.open(self._pdf_book())
            self.assertEqual([], archive.list_contents())

    def test_jpeg_xr_without_jxrlib(self):
        """Without JxrDecApp, a page whose picture is in JPEG XR alone,
        whole or in tiles, is left out."""
        self.without_jxrlib()
        book = Book()
        book.page('c0', 'e0')
        book.resource('e0', 'xr', format=JXR)
        book.add(RAW_MEDIA, 'xr', b'II\xbc\x01')
        book.reading_order('c0')
        self.assertEqual([], self.open(book.container()).list_contents())
        archive, _image = self.tiled(0, primary=True, stored_as=JXR,
                                     encode=lambda image: b'II\xbc\x01')
        self.assertEqual([], archive.list_contents())

    def test_symbol_tables(self):
        """The book's own symbols follow the YJ_symbols import, wherever
        its max_id puts them, and where it has none, the table's own
        max_id says where they end."""
        for shared_max_id in (626, 700, 900):
            with self.subTest(shared_max_id=shared_max_id):
                book = Book(shared_max_id).comic(picture())
                self.assertEqual(['page00001.jpg'],
                                 self.open(book.container()).list_contents())
        book = Book(700).comic(picture())
        data = book.container()
        # The import's max_id, field 8, made null: dumps() writes 700 as
        # 22 02 bc, null.int is 2f, and a field $0 holding a pad of one
        # byte keeps the length.
        imported = bytes.fromhex('88 22 02 bc')
        self.assertEqual(1, data.count(imported))
        data = data.replace(imported, bytes.fromhex('88 2f 80 00'))
        self.assertEqual(['page00001.jpg'], self.open(data).list_contents())

    def comic_info(self, archive):
        """The ComicInfo.xml <archive> lists, written out."""
        self.assertEqual(comicinfo.NAME, archive.list_contents()[-1])
        destination = os.path.join(self.tmp_dir, 'out')
        archive.extract(comicinfo.NAME, destination)
        return os.path.join(destination, comicinfo.NAME)

    def test_what_the_book_says_of_itself(self):
        """The book's title, authors, publisher and year, and that it
        reads right to left, are listed as a ComicInfo.xml, which is
        what MComix reads them from."""
        book = Book().comic(picture(), document={192: RIGHT_TO_LEFT})
        book.add(BOOK_METADATA, None, {491: [
            {495: 'kindle_capability_metadata', 258: [
                {492: 'yj_fixed_layout', 307: 1}]},
            {495: 'kindle_title_metadata', 258: [
                {492: key, 307: value} for key, value in (
                    ('title', 'Night Watch'), ('author', 'Ann Author'),
                    ('author', 'Bo Artist'), ('publisher', 'Press'),
                    ('issue_date', '2021-03-04'), ('cover_image', 'e0'))]}]})
        path = self.comic_info(self.open(book.container()))
        self.assertEqual([('Title', 'Night Watch'), ('Year', '2021'),
                          ('Writer', 'Ann Author, Bo Artist'),
                          ('Publisher', 'Press')],
                         comicinfo.describe(path))
        with open(path, encoding='utf-8') as fp:
            self.assertIn('<Title>Night Watch</Title><Year>2021</Year>'
                          '<Writer>Ann Author, Bo Artist</Writer>'
                          '<Publisher>Press</Publisher>'
                          '<Manga>YesAndRightToLeft</Manga>', fp.read())
        self.assertTrue(comicinfo.reads_right_to_left(path))

    def test_older_books_and_vertical_writing(self):
        """An older book keeps its title and authors in its metadata, the
        authors joined by "&"; vertical lines from the right read right
        to left too."""
        book = Book().comic(picture(), document={560: VERTICAL_RIGHT_TO_LEFT})
        book.add(METADATA, None, {153: 'Old', 222: 'Ann & Bo'})
        path = self.comic_info(self.open(book.container()))
        self.assertEqual([('Title', 'Old'), ('Writer', 'Ann, Bo')],
                         comicinfo.describe(path))
        self.assertTrue(comicinfo.reads_right_to_left(path))
        book = Book().comic(picture(), document={192: Symbol(376)})
        book.add(METADATA, None, {153: 'Left to right'})
        path = self.comic_info(self.open(book.container()))
        self.assertFalse(comicinfo.reads_right_to_left(path))

    def test_drm(self):
        """A book wrapped in DRM, or whose container says it is
        encrypted, is refused, and the reader is told why; entities that
        say they are encrypted show nothing."""
        book = Book().comic(picture())
        for data in (kfx.DRM_SIGNATURE + bytes(100),
                     book.container(info={411: 1})):
            with self.subTest(data[:8]):
                path = self.write(data)
                self.assertEqual(constants.KFX,
                                 archive_tools.archive_mime_type(path))
                with self.assertRaisesRegex(kfx.UnpackException,
                                            'book.kfx.*protected by DRM'):
                    kfx.KfxArchive(path)
        archive = self.open(book.container(entity_info={411: 1}))
        self.assertEqual([], archive.list_contents())

    def test_compressed(self):
        """A container or an entity that says it is compressed, which no
        KFX known to MComix is, is read as damaged: the book is refused,
        the entity shows nothing."""
        book = Book().comic(picture())
        with self.assertRaisesRegex(kfx.UnpackException, 'book.kfx'):
            kfx.KfxArchive(self.write(book.container(info={410: 1})))
        archive = self.open(book.container(entity_info={410: 1}))
        self.assertEqual([], archive.list_contents())

    def test_damaged(self):
        """A container that is cut short or garbled is refused with a
        message, or its pages are left out, rather than failing."""
        data = Book().comic(picture(), picture()).container()
        for broken in (b'CONT', data[:30], data[:4] + bytes(len(data) - 4),
                       data[:6] + b'\xff' * 12 + data[18:]):
            with self.subTest(broken[:20]):
                with self.assertRaisesRegex(kfx.UnpackException, 'book.kfx'):
                    kfx.KfxArchive(self.write(broken))
        # The second picture's bytes, the last entity, cut off.
        archive = self.open(data[:-10])
        self.assertEqual(['page00001.jpg'], archive.list_contents())


    def test_a_kfx_zip_zipfile_cannot_read(self):
        """A ZIP of a version zipfile does not read raised
        NotImplementedError past the handler (fuzz/fuzz_kfx.py found
        it); it is a book MComix cannot read."""
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            archive.writestr('CR!TEST.kfx', Book().comic(picture()).container())
        data = bytearray(data.getvalue())
        directory = data.rindex(b'PK\x01\x02')
        # "Version needed to extract" in the central directory: 23.6,
        # as the fuzzer wrote it; zipfile reads up to 6.3.
        struct.pack_into('<H', data, directory + 6, 236)
        with self.assertRaisesRegex(kfx.UnpackException, 'not a Kindle book'):
            kfx.KfxArchive(self.write(bytes(data)))

    def test_tiles_no_decoder_reads(self):
        """A tile whose bytes are no picture failed the whole page with
        UnidentifiedImageError (fuzz/fuzz_kfx.py); it leaves a gap, as a
        missing tile does.  A picture none of whose tiles decodes is no
        picture: the page is left out, as one whose bytes are not
        there."""
        encoded = []

        def first_garbled(image):
            encoded.append(image)
            if len(encoded) == 1:
                return b'not a picture'
            return picture(image=image, format='PNG')

        archive, image = self.tiled(0, primary=True, encode=first_garbled)
        shown = Image.open(io.BytesIO(self.extracted(archive, 'page00001.png')))
        self.assertEqual((0, 0, 10, 6), ImageChops.difference(
            image, shown.convert('RGB')).getbbox())
        archive, _image = self.tiled(0, primary=True,
                                     encode=lambda image: b'not a picture')
        destination = os.path.join(self.tmp_dir, 'none')
        archive.extract('page00001.png', destination)
        self.assertFalse(os.path.exists(os.path.join(destination, 'page00001.png')))


class KfxBookTest(_WindowTest):

    def test_it_opens_as_a_book_of_its_pages(self):
        path = os.path.join(self.tmp_dir, 'book.kfx')
        with open(path, 'wb') as fp:
            fp.write(Book().comic(picture(), picture()).container())
        self.assertTrue(self.handler.open_file(path))
        self.wait_for_pages(2)
        self.assertEqual(constants.KFX, self.handler.archive_type)

    def test_a_book_read_right_to_left_opens_in_manga_mode(self):
        prefs['default manga mode'] = False
        path = os.path.join(self.tmp_dir, 'book.kfx')
        with open(path, 'wb') as fp:
            fp.write(Book().comic(picture(), picture(),
                                  document={192: RIGHT_TO_LEFT}).container())
        self.assertTrue(self.handler.open_file(path))
        self.assertTrue(wait_for(lambda: self.window.is_manga_mode, seconds=20),
                        'the book was not read right to left')

    def test_drm_is_named_to_the_reader(self):
        path = os.path.join(self.tmp_dir, 'book.kfx')
        with open(path, 'wb') as fp:
            fp.write(kfx.DRM_SIGNATURE + bytes(100))
        self.assertFalse(self.handler.open_file(path))
        self.assertEqual('Could not open book.kfx: it is protected by DRM.',
                         self.window.statusbar.message.get_text())


class SplitBookTest(MComixTest):

    """A book in several files, as a Kindle or one of the Kindle apps
    keeps one, opened from any of them."""

    def write(self, files):
        """Write <files>, a path under tmp_dir for each content."""
        for name, data in files.items():
            path = os.path.join(self.tmp_dir, *name.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as fp:
                fp.write(data)

    def pages(self, name):
        """The pages of the book opened from <name>."""
        archive = kfx.KfxArchive(os.path.join(self.tmp_dir, *name.split('/')))
        self.addCleanup(archive.close)
        names = archive.list_contents()
        destination = os.path.join(self.tmp_dir, 'out', name)
        pages = []
        for page in names:
            archive.extract(page, destination)
            with open(os.path.join(destination, page), 'rb') as fp:
                pages.append(fp.read())
        return pages

    def test_a_kindle(self):
        """The main container in documents, the others in the .sdr
        folder named after it: opened from any of the three."""
        pages = [picture((n + 1, 1)) for n in range(3)]
        main, metadata, resources = split_book(pages)
        self.write({'Book_B000000001.kfx': main,
                    'Book_B000000001.sdr/assets/metadata.kfx': metadata,
                    'Book_B000000001.sdr/assets/attachables/CR!RES.kfx': resources,
                    'Book_B000000001.sdr/assets/voucher': b'licence',
                    'Book_B000000001.sdr/Book_B000000001.sdr.yjr': b'state'})
        for name in ('Book_B000000001.kfx',
                     'Book_B000000001.sdr/assets/metadata.kfx',
                     'Book_B000000001.sdr/assets/attachables/CR!RES.kfx'):
            with self.subTest(name):
                self.assertEqual(pages, self.pages(name))

    def test_kindle_for_pc(self):
        """All three in one folder, named as Kindle for PC names them."""
        pages = [picture((n + 1, 1)) for n in range(2)]
        main, metadata, resources = split_book(pages)
        self.write({'B000000001_EBOK/B000000001_EBOK.azw': main,
                    'B000000001_EBOK/CR!META.azw.md': metadata,
                    'B000000001_EBOK/CR!RES.azw.res': resources})
        self.assertEqual(pages, self.pages('B000000001_EBOK/B000000001_EBOK.azw'))
        self.assertEqual(pages, self.pages('B000000001_EBOK/CR!META.azw.md'))

    def test_parts_numbered_apart(self):
        """A container without a symbol table of its own names its
        entities by the metadata container's, which need not number
        them as the main container numbers its own."""
        pages = [picture((n + 1, 1)) for n in range(2)]
        main, metadata, resources = split_book(pages, numbered_apart=True)
        self.write({'apart/A.kfx': main, 'apart/M.kfx': metadata,
                    'apart/R.kfx': resources})
        self.assertEqual(pages, self.pages('apart/A.kfx'))
        self.assertEqual(pages, self.pages('apart/M.kfx'))

    def test_other_books_beside_it(self):
        """Two books split in one folder each keep to their own parts:
        the map says which they are."""
        first = split_book([picture((1, 1))])
        second = split_book([picture((2, 1)), picture((3, 1))], 'CR!MAIN2',
                            'CR!META2', 'CR!RES2')
        self.write(dict(zip(('first.kfx', 'first-meta.kfx', 'first-res.kfx',
                             'second.kfx', 'second-meta.kfx', 'second-res.kfx'),
                            first + second)))
        self.assertEqual([picture((1, 1))], self.pages('first.kfx'))
        self.assertEqual([picture((2, 1)), picture((3, 1))],
                         self.pages('second-res.kfx'))

    def test_only_the_part_with_the_pages_is_a_book_in_a_folder(self):
        """Every part opens the whole book, so a folder of a book's parts
        listed it once for each, and a watched folder added each to the
        library.  The parts other than the one with the pages are later
        volumes, as those of a RAR set are; a single-container book, a
        part whose main container is not beside it and two books in one
        folder are told apart."""
        self.write(dict(zip(('apps/CR!MAIN.kfx', 'apps/CR!META.kfx', 'apps/CR!RES.kfx'),
                            split_book([picture()]))))
        self.write(dict(zip(('two/first.kfx', 'two/first-meta.kfx',
                             'two/second.kfx', 'two/second-res.kfx'),
                            split_book([picture()])[:2]
                            + split_book([picture()], 'CR!MAIN2', 'CR!META2',
                                         'CR!RES2')[::2])))
        self.write({'alone/meta.kfx': split_book([picture()])[1],
                    'whole/book.kfx': Book().comic(picture()).container(),
                    'whole/other.kfx': Book().comic(picture()).container()})
        for name, later in (('apps/CR!MAIN.kfx', False), ('apps/CR!META.kfx', True),
                            ('apps/CR!RES.kfx', True), ('two/first.kfx', False),
                            ('two/first-meta.kfx', True), ('two/second.kfx', False),
                            ('two/second-res.kfx', False), ('alone/meta.kfx', False),
                            ('whole/book.kfx', False), ('whole/other.kfx', False)):
            with self.subTest(name):
                self.assertEqual(later, archive_tools.is_later_volume(
                    os.path.join(self.tmp_dir, *name.split('/'))))

    def test_the_folder_is_read_again_when_a_part_comes_or_goes(self):
        """A folder of the apps' kind is indexed once, not read again
        for each part, and the index follows a part copied in or taken
        away; a Kindle's .sdr folder is read as before."""
        main, metadata, resources = split_book([picture()])
        self.write({'apps/CR!META.kfx': metadata, 'apps/CR!RES.kfx': resources})
        meta = os.path.join(self.tmp_dir, 'apps', 'CR!META.kfx')
        self.assertFalse(archive_tools.is_later_volume(meta))
        self.write({'apps/CR!MAIN.kfx': main})
        self.assertTrue(archive_tools.is_later_volume(meta))
        os.remove(os.path.join(self.tmp_dir, 'apps', 'CR!MAIN.kfx'))
        self.assertFalse(archive_tools.is_later_volume(meta))
        self.write({'Book_B1.kfx': main,
                    'Book_B1.sdr/assets/metadata.kfx': metadata,
                    'Book_B1.sdr/assets/attachables/CR!RES.kfx': resources})
        for name, later in (('Book_B1.kfx', False),
                            ('Book_B1.sdr/assets/metadata.kfx', True),
                            ('Book_B1.sdr/assets/attachables/CR!RES.kfx', True)):
            with self.subTest(name):
                self.assertEqual(later, archive_tools.is_later_volume(
                    os.path.join(self.tmp_dir, *name.split('/'))))

    def test_a_part_that_leaves_the_folder_s_time_as_it_was_is_seen(self):
        """A file system's clock ticks: about every 16 ms on Windows, every
        2 s on FAT.  A part copied in within the tick of the last change
        leaves the folder's time as it was."""
        main, metadata, resources = split_book([picture()])
        self.write({'apps/CR!META.kfx': metadata, 'apps/CR!RES.kfx': resources})
        folder = os.path.join(self.tmp_dir, 'apps')
        meta = os.path.join(folder, 'CR!META.kfx')
        written = os.stat(folder).st_mtime_ns
        self.assertFalse(archive_tools.is_later_volume(meta))
        self.write({'apps/CR!MAIN.kfx': main})
        os.utime(folder, ns=(written, written))
        self.assertTrue(archive_tools.is_later_volume(meta))
        os.remove(os.path.join(folder, 'CR!MAIN.kfx'))
        os.utime(folder, ns=(written, written))
        self.assertFalse(archive_tools.is_later_volume(meta))

    def test_a_part_that_could_not_be_opened_is_tried_again(self):
        """A scanner or a copy can hold a file for a moment, and a change of
        its permissions leaves its time as it was: what is remembered for
        as long as the file stays the same is what the file holds, not
        that it could not be opened."""
        main, metadata, resources = split_book([picture()])
        self.write({'apps/CR!MAIN.kfx': main, 'apps/CR!META.kfx': metadata,
                    'apps/CR!RES.kfx': resources})
        meta = os.path.join(self.tmp_dir, 'apps', 'CR!META.kfx')
        with mock.patch.object(kfx, 'open', create=True,
                               side_effect=PermissionError(13, 'in use')):
            self.assertFalse(archive_tools.is_later_volume(meta))
        self.assertTrue(archive_tools.is_later_volume(meta))

    def test_a_folder_left_alone_is_indexed_once(self):
        """Past the tick the index is kept, for every part of the folder,
        and read again when the folder's time moves."""
        main, metadata, resources = split_book([picture()])
        self.write({'apps/CR!MAIN.kfx': main, 'apps/CR!META.kfx': metadata,
                    'apps/CR!RES.kfx': resources})
        folder = os.path.join(self.tmp_dir, 'apps')
        meta = os.path.join(folder, 'CR!META.kfx')
        res = os.path.join(folder, 'CR!RES.kfx')
        written = os.stat(folder).st_mtime_ns - 3_600_000_000_000
        os.utime(folder, ns=(written, written))
        with mock.patch.object(kfx, '_read_folder_index',
                               wraps=kfx._read_folder_index) as read:
            self.assertTrue(archive_tools.is_later_volume(meta))
            self.assertTrue(archive_tools.is_later_volume(res))
            self.assertTrue(archive_tools.is_later_volume(meta))
            self.assertEqual(1, read.call_count)
            written += 1_000_000_000
            os.utime(folder, ns=(written, written))
            self.assertTrue(archive_tools.is_later_volume(meta))
            self.assertEqual(2, read.call_count)

    def test_the_folders_under_it_are_indexed_too(self):
        """A folder of the apps' kind is indexed with its assets,
        attachables and assets/attachables, which need not all be there;
        a change in one of them is seen as one in the folder itself is,
        and a file there that is no container hides none of the rest."""
        main, metadata, resources = split_book([picture()])
        self.write({'apps/CR!META.kfx': metadata,
                    'apps/assets/CR!RES.kfx': resources,
                    'apps/assets/attachables/CR!JUNK.kfx': b'no container'})
        folder = os.path.join(self.tmp_dir, 'apps')
        folders = [folder, os.path.join(folder, 'assets'),
                   os.path.join(folder, 'assets', 'attachables')]
        written = os.stat(folder).st_mtime_ns - 3_600_000_000_000
        for each in folders:
            os.utime(each, ns=(written, written))
        meta = os.path.join(folder, 'CR!META.kfx')
        self.assertFalse(archive_tools.is_later_volume(meta))
        self.write({'apps/assets/attachables/CR!MAIN.kfx': main})
        written += 1_000_000_000
        os.utime(folders[2], ns=(written, written))
        self.assertTrue(archive_tools.is_later_volume(meta))

    def test_a_book_of_one_container_looks_no_further(self):
        """A book in one container is that container, whatever lies
        beside it."""
        main, metadata, resources = split_book([picture((1, 1))])
        # Its own picture, e0 as the split book's is, but at another
        # location: joined to the split one, e0 would be the split one's.
        whole = Book()
        whole.page('c0', 'e0')
        whole.resource('e0', 'w0')
        whole.add(RAW_MEDIA, 'w0', picture((5, 1)))
        whole.reading_order('c0')
        self.write({'whole.kfx': whole.container('CR!MAIN'),
                    'meta.kfx': metadata, 'res.kfx': resources})
        self.assertEqual([picture((5, 1))], self.pages('whole.kfx'))

    def test_drm(self):
        """A book whose main container is wrapped in DRM is refused,
        opened from a part that is not, as is one whose missing part has
        a voucher beside it.  Without either, what is there is shown."""
        main, metadata, resources = split_book([picture((1, 1))])
        cases = (
            ({'meta.kfx': metadata, 'res.kfx': resources,
              'main.kfx': kfx.DRM_SIGNATURE + bytes(100)}, True),
            ({'meta.kfx': metadata, 'res.kfx': resources, 'voucher': b''}, True),
            ({'meta.kfx': metadata, 'res.kfx': resources,
              'B000000001_EBOK.voucher': b''}, True),
            ({'meta.kfx': metadata, 'res.kfx': resources}, False),
        )
        for number, (files, refused) in enumerate(cases):
            with self.subTest(files=sorted(files)):
                folder = 'book%d' % number
                self.write({folder + '/' + name: data for name, data in files.items()})
                if refused:
                    with self.assertRaisesRegex(kfx.UnpackException, 'DRM'):
                        self.pages(folder + '/meta.kfx')
                else:
                    self.assertEqual([picture((1, 1))], self.pages(folder + '/meta.kfx'))


class KfxZipTest(MComixTest):

    """A KFX-ZIP: the files of a book, gathered into a ZIP archive by the
    KFX Input plugin, flattened to their names."""

    def zipped(self, files, compression=zipfile.ZIP_STORED, name='book.kfx-zip'):
        path = os.path.join(self.tmp_dir, name)
        with zipfile.ZipFile(path, 'w', compression) as archive:
            for member, data in files.items():
                archive.writestr(member, data)
        return path

    def pages(self, path):
        self.assertEqual(constants.KFX, archive_tools.archive_mime_type(path))
        archive = kfx.KfxArchive(path)
        self.addCleanup(archive.close)
        destination = os.path.join(self.tmp_dir, 'out')
        pages = []
        for page in archive.list_contents():
            archive.extract(page, destination)
            with open(os.path.join(destination, page), 'rb') as fp:
                pages.append(fp.read())
        return pages

    def test_a_split_book(self):
        """The parts of a book, named as Kindle for PC names them, the
        voucher beside them, stored or compressed: the book in order."""
        pages = [picture((n + 1, 1)) for n in range(3)]
        main, metadata, resources = split_book(pages)
        files = {'B000000001_EBOK.azw': main, 'CR!META.azw.md': metadata,
                 'CR!RES.azw.res': resources, 'B000000001_EBOK.voucher': b''}
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            with self.subTest(compression=compression):
                self.assertEqual(pages, self.pages(self.zipped(files, compression)))
        # The main container listed first, numbering its own symbols
        # apart from the metadata container, by whose the resource
        # container's entities are named.
        main, metadata, resources = split_book(pages, numbered_apart=True)
        self.assertEqual(pages, self.pages(self.zipped(
            {'A.azw': main, 'M.azw.md': metadata, 'R.azw.res': resources})))

    def test_a_book_of_one_container(self):
        pages = [picture((1, 1)), picture((2, 1))]
        self.assertEqual(pages, self.pages(self.zipped(
            {'book.kfx': Book().comic(*pages).container()}, name='book.zip')))

    def test_drm(self):
        """A part wrapped in DRM refuses the book: the plugin leaves a
        book in a KFX-ZIP where it could not join it into one file."""
        main, metadata, resources = split_book([picture()])
        path = self.zipped({'Book_B000000001.kfx': kfx.DRM_SIGNATURE + bytes(100),
                            'metadata.kfx': metadata, 'CR!RES.kfx': resources,
                            'voucher': b''})
        self.assertEqual(constants.KFX, archive_tools.archive_mime_type(path))
        with self.assertRaisesRegex(kfx.UnpackException,
                                    'book.kfx-zip: it is protected by DRM'):
            kfx.KfxArchive(path)

    def test_a_comic_that_carries_a_kfx_book_is_a_zip(self):
        """A ZIP with pages in it is a comic, whatever else it holds; one
        whose .kfx file is not a container is no KFX-ZIP."""
        book = Book().comic(picture()).container()
        for files in ({'01.jpg': picture(), 'extra.kfx': book},
                      {'notes.kfx': b'not a container'}):
            with self.subTest(sorted(files)):
                self.assertEqual(constants.ZIP, archive_tools.archive_mime_type(
                    self.zipped(files, name='comic.cbz')))
