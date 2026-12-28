"""EPUB books: the pictures of their pages, in the order of the spine.

The books are written here, after the EPUB 3.3 specification: an OCF
ZIP container with its mimetype, META-INF/container.xml naming the
package document, and the package's manifest and spine.
"""

import io
import os
import re
import time
import unittest.mock
import zipfile

from PIL import Image

from . import MComixTest, wait_for
from .test_file_handler import _WindowTest

from mcomix import archive_tools
from mcomix import comicinfo
from mcomix import constants
from mcomix.archive import epub
from mcomix.preferences import prefs


def picture(colour=(200, 40, 40), size=(40, 60), kind='PNG'):
    data = io.BytesIO()
    Image.new('RGB', size, colour).save(data, kind)
    return data.getvalue()


def xhtml(body):
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>p</title>'
            '</head><body>%s</body></html>' % body).encode('utf-8')


def svg_page(href):
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 40 60">'
            '<image width="40" height="60" xlink:href="%s"/></svg>' % href).encode('utf-8')


class Book:

    """An EPUB to write: files under OEBPS/, a manifest item for each
    file, and the spine, the ids of items in reading order."""

    def __init__(self, package='OEBPS/content.opf'):
        self.package = package
        self.files = {}
        self.items = []
        self.spine = []
        self.metadata = ('<dc:title>A comic</dc:title>'
                         '<dc:identifier id="id">urn:uuid:1</dc:identifier>'
                         '<dc:language>en</dc:language>')
        self.direction = None
        #: The id of the NCX item the spine names, if any.
        self.toc = None
        self.extra = {}
        #: Whether the package document is written where the container
        #: says it is.
        self.package_written = True

    def add(self, name, data, media_type, spine=False, linear=True):
        """Put <data> at OEBPS/<name>, in the manifest, and in the spine
        if <spine>."""
        identifier = 'item%d' % len(self.items)
        self.files['OEBPS/' + name] = data
        self.items.append((identifier, name, media_type))
        if spine:
            self.spine.append((identifier, linear))
        return self

    def page(self, name, image, kind='PNG'):
        """A page of its own: OEBPS/<name>.xhtml showing OEBPS/images/<image>."""
        self.add('images/' + image, picture(kind=kind),
                 'image/png' if kind == 'PNG' else 'image/jpeg')
        self.add(name + '.xhtml', xhtml('<img src="images/%s" alt=""/>' % image),
                 'application/xhtml+xml', spine=True)
        return self

    def write(self, path, mimetype=epub.MIMETYPE):
        manifest = ''.join(
            '<item id="%s" href="%s" media-type="%s"%s/>' % (
                item[:3] + ((' properties="%s"' % item[3]) if len(item) > 3
                            else '',))
            for item in self.items)
        spine = ''.join('<itemref idref="%s"%s/>' % (identifier, '' if linear
                                                     else ' linear="no"')
                        for identifier, linear in self.spine)
        direction = (' page-progression-direction="%s"' % self.direction
                     if self.direction else '')
        if self.toc:
            direction += ' toc="%s"' % self.toc
        package = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
            'unique-identifier="id"><metadata '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">%s</metadata>'
            '<manifest>%s</manifest><spine%s>%s</spine></package>'
            % (self.metadata, manifest, direction, spine))
        if self.metadata is None:
            package = re.sub('<metadata .*</metadata>', '', package)
        container = (
            '<?xml version="1.0"?>\n<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="%s" media-type="application/oebps-package+xml"/>'
            '</rootfiles></container>' % self.package)
        with zipfile.ZipFile(path, 'w') as book:
            if mimetype is not None:
                book.writestr('mimetype', mimetype, zipfile.ZIP_STORED)
            book.writestr('META-INF/container.xml', container, zipfile.ZIP_DEFLATED)
            if self.package_written:
                book.writestr(self.package, package, zipfile.ZIP_DEFLATED)
            for name, data in {**self.files, **self.extra}.items():
                book.writestr(name, data, zipfile.ZIP_DEFLATED)
        return path


class EpubTest(MComixTest):

    def write(self, book, name='book.epub', **kwargs):
        return book.write(os.path.join(self.tmp_dir, name), **kwargs)

    def open(self, book, **kwargs):
        archive = epub.EpubArchive(self.write(book, **kwargs))
        self.addCleanup(archive.close)
        return archive

    def test_a_page_has_the_date_its_member_was_stored_with(self):
        """An EPUB is a ZIP, so the status bar has a date for each page
        and need not fall back on the date of the book."""
        archive = self.open(Book().page('p1', 'a.png'))
        name = next(archive.iter_contents())
        stored = archive._zip.getinfo(archive._listed()[name]).date_time
        self.assertEqual(time.mktime(stored + (0, 0, -1)), archive.member_date(name))

    def test_a_page_of_a_book_with_no_spine_has_its_date_too(self):
        path = os.path.join(self.tmp_dir, 'plain.epub')
        with zipfile.ZipFile(path, 'w') as book:
            book.writestr('mimetype', epub.MIMETYPE)
            book.writestr(zipfile.ZipInfo('OEBPS/a.png', (2001, 2, 3, 4, 5, 6)), b'x')
        archive = epub.EpubArchive(path)
        self.addCleanup(archive.close)
        self.assertEqual(time.mktime((2001, 2, 3, 4, 5, 6, 0, 0, -1)),
                         archive.member_date(next(archive.iter_contents())))

    def test_an_epub_is_told_by_its_mimetype(self):
        book = Book().page('p1', 'a.png')
        self.assertEqual(constants.EPUB, archive_tools.archive_mime_type(
            self.write(book)))
        # Whatever it is called, and with a line break after the type.
        self.assertEqual(constants.EPUB, archive_tools.archive_mime_type(
            self.write(book, 'book.zip', mimetype=epub.MIMETYPE + b'\n')))
        self.assertEqual(constants.ZIP, archive_tools.archive_mime_type(
            self.write(book, 'none.cbz', mimetype=None)))
        self.assertEqual(constants.ZIP, archive_tools.archive_mime_type(
            self.write(book, 'other.zip', mimetype=b'application/zip')))
        self.assertTrue(archive_tools.is_archive_file('A Book.epub'))

    def test_what_is_not_an_epub(self):
        """A "mimetype" member is read only while it is short enough to
        be one, and a file that is no ZIP is no EPUB either."""
        book = Book().page('p1', 'a.png')
        padded = epub.MIMETYPE.ljust(64)
        self.assertEqual(constants.EPUB, archive_tools.archive_mime_type(
            self.write(book, 'padded.zip', mimetype=padded)))
        self.assertEqual(constants.ZIP, archive_tools.archive_mime_type(
            self.write(book, 'long.zip', mimetype=padded + b' ')))
        text = os.path.join(self.tmp_dir, 'text.epub')
        with open(text, 'wb') as file:
            file.write(b'PK\x03\x04 and then words')
        self.assertFalse(epub.is_epub(text))

    def test_a_package_document_too_large_to_read(self):
        """is read as no package: the pictures by their names."""
        book = Book().page('p1', 'b.png').page('p2', 'a.png')
        size = self.open(book)._zip.getinfo(book.package).file_size
        for largest, names in ((size, ['page00001.png', 'page00002.png']),
                               (size - 1, ['OEBPS/images/b.png',
                                           'OEBPS/images/a.png'])):
            with self.subTest(largest=largest), \
                    unittest.mock.patch.object(epub, '_LARGEST_DOCUMENT',
                                               largest):
                listed = self.open(book, name='%d.epub' % largest
                                   ).list_contents()
                self.assertEqual(names, [name.replace(os.sep, '/')
                                         for name in listed
                                         if name != comicinfo.NAME])

    def test_pages_come_in_the_order_of_the_spine(self):
        """Not in the order of the pictures' names: a converter names
        them after hashes, or as it pleases."""
        book = Book().page('p1', 'zz.png').page('p2', 'aa.jpg', 'JPEG') \
            .page('p3', 'mm.png')
        archive = self.open(book)
        self.assertEqual(['page00001.png', 'page00002.jpg', 'page00003.png',
                          comicinfo.NAME], archive.list_contents())
        self.assertEqual(book.files['OEBPS/images/aa.jpg'],
                         self.extracted(archive, 'page00002.jpg'))

    def test_what_a_spine_document_shows(self):
        """A picture in the spine itself, an SVG page with its image, an
        XHTML page with two pictures; a chapter of text alone, an item
        out of the linear reading order, and a picture shown again are
        no pages."""
        book = Book()
        book.add('images/cover.png', picture((1, 1, 1)), 'image/png', spine=True)
        book.add('images/svg.png', picture((2, 2, 2)), 'image/png')
        book.add('svg.svg', svg_page('images/svg.png'), 'image/svg+xml', spine=True)
        book.add('text.xhtml', xhtml('<p>Chapter one</p>'),
                 'application/xhtml+xml', spine=True)
        book.add('images/a.png', picture((3, 3, 3)), 'image/png')
        book.add('images/b.png', picture((4, 4, 4)), 'image/png')
        book.add('two.xhtml', xhtml('<div><img src="images/a.png"/></div>'
                                    '<p><img src="images/b.png"/></p>'),
                 'application/xhtml+xml', spine=True)
        book.add('notes.xhtml', xhtml('<img src="images/a.png"/>'),
                 'application/xhtml+xml', spine=True, linear=False)
        book.add('again.xhtml', xhtml('<img src="images/cover.png"/>'),
                 'application/xhtml+xml', spine=True)
        archive = self.open(book)
        pages = [name for name in archive.list_contents() if name != comicinfo.NAME]
        self.assertEqual(4, len(pages))
        for name, source in zip(pages, ('cover', 'svg', 'a', 'b')):
            self.assertEqual(book.files['OEBPS/images/%s.png' % source],
                             self.extracted(archive, name))

    def test_references_relative_escaped_and_with_fragments(self):
        book = Book(package='content/package.opf')
        book.files['images/My Page.png'] = picture()
        book.items.append(('i', '../images/My Page.png', 'image/png'))
        book.add('../text/p.xhtml', xhtml('<img src="../images/My%20Page.png#x"/>'),
                 'application/xhtml+xml', spine=True)
        # add() put it under OEBPS/; the package is elsewhere here.
        book.files['text/p.xhtml'] = book.files.pop('OEBPS/../text/p.xhtml')
        archive = self.open(book)
        self.assertEqual(['page00001.png'], archive.list_contents()[:1])
        self.assertEqual(book.files['images/My Page.png'],
                         self.extracted(archive, 'page00001.png'))

    def test_references_from_the_root_and_fragments_alone(self):
        """A reference written from the container's root names its member
        from there; one that is a fragment alone names no picture."""
        book = Book()
        book.add('images/a.png', picture(), 'image/png')
        book.add('p.xhtml', xhtml('<img src="#top"/><img src="/OEBPS/images/a.png"/>'),
                 'application/xhtml+xml', spine=True)
        archive = self.open(book)
        self.assertEqual(['page00001.png'], archive.list_contents()[:1])
        self.assertEqual(book.files['OEBPS/images/a.png'],
                         self.extracted(archive, 'page00001.png'))

    def test_what_the_book_says_of_itself(self):
        """Its title, authors, publisher and year in a ComicInfo.xml, and
        a book that turns its pages from right to left read so."""
        book = Book().page('p1', 'a.png').page('p2', 'b.png')
        book.metadata += ('<dc:creator>Mangaka One</dc:creator>'
                          '<dc:creator>Two</dc:creator>'
                          '<dc:publisher>Press</dc:publisher>'
                          '<dc:date>2021-05-04</dc:date>')
        book.direction = 'rtl'
        path = os.path.join(self.tmp_dir, 'out', comicinfo.NAME)
        self.extracted(self.open(book), comicinfo.NAME)
        self.assertTrue(comicinfo.reads_right_to_left(path))
        self.assertEqual([('Title', 'A comic'), ('Year', '2021'),
                          ('Writer', 'Mangaka One, Two'), ('Publisher', 'Press')],
                         _fields(path))
        book.direction = 'ltr'
        self.extracted(self.open(book, name='ltr.epub'), comicinfo.NAME)
        self.assertFalse(comicinfo.reads_right_to_left(path))

    def _chapters(self, book, name='book.epub'):
        archive = self.open(book, name=name)
        self.extracted(archive, comicinfo.NAME)
        pages = [entry for entry in archive.list_contents()
                 if entry != comicinfo.NAME]
        return comicinfo.chapters(
            os.path.join(self.tmp_dir, 'out', comicinfo.NAME), len(pages))

    def test_the_navigation_document_names_the_chapters(self):
        """A chapter starts on the first picture of the document its link
        points at, fragment or not; a link to a page of text alone, with
        no picture, names no chapter."""
        book = Book().page('p1', 'a.png').page('p2', 'b.png').page('p3', 'c.png')
        book.add('notes.xhtml', xhtml('<p>Notes</p>'), 'application/xhtml+xml',
                 spine=True)
        book.add('nav.xhtml', xhtml(
            '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="landmarks">'
            '<ol><li><a href="p3.xhtml">Not this one</a></li></ol></nav>'
            '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc">'
            '<ol><li><a href="p1.xhtml">Cover</a></li>'
            '<li><a href="p2.xhtml#top"><span>Chapter</span> 1</a>'
            '<ol><li><a href="images/c.png">Part two</a></li></ol></li>'
            '<li><a href="notes.xhtml">Notes</a></li></ol></nav>'),
            'application/xhtml+xml')
        book.items[-1] += ('nav',)
        self.assertEqual([('Cover', 1), ('Chapter 1', 2), ('Part two', 3)],
                         self._chapters(book))

    def test_a_link_inside_a_link_is_part_of_its_title(self):
        """Links nested in each other were each a chapter with the text
        of all those inside: 8000 took 0.6 s, and twice as many four
        times that."""
        book = Book().page('p1', 'a.png')
        book.add('nav.xhtml', xhtml(
            '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc">'
            '<a href="p1.xhtml">One<a href="p1.xhtml"> and two</a></a></nav>'),
            'application/xhtml+xml')
        book.items[-1] += ('nav',)
        self.assertEqual([('One and two', 1)], self._chapters(book))

    def test_a_document_the_spine_names_again_is_read_once(self):
        """It was read each time it was named: 400 times a page of 5000
        paragraphs, a file of 1.3 KB, took 0.8 s to list."""
        book = Book().page('p1', 'a.png').page('p2', 'b.png')
        book.spine = book.spine * 50
        archive = self.open(book)
        with unittest.mock.patch.object(epub, '_parse', wraps=epub._parse) as parse:
            names = archive.list_contents()
        self.assertEqual(['page00001.png', 'page00002.png'],
                         [name for name in names if name != comicinfo.NAME])
        read = [call.args[1] for call in parse.call_args_list]
        self.assertEqual(sorted(set(read)), sorted(read))

    def test_an_ncx_names_them_where_there_is_no_navigation_document(self):
        book = Book().page('p1', 'a.png').page('p2', 'b.png')
        book.add('toc.ncx', (
            '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"'
            ' version="2005-1"><navMap>'
            '<navPoint id="n1"><navLabel><text>Start</text></navLabel>'
            '<content src="p1.xhtml"/>'
            '<navPoint id="n2"><navLabel><text>Later</text></navLabel>'
            '<content src="p2.xhtml"/></navPoint></navPoint>'
            '</navMap></ncx>'), 'application/x-dtbncx+xml')
        book.toc = book.items[-1][0]
        self.assertEqual([('Start', 1), ('Later', 2)], self._chapters(book))

    def test_a_book_without_a_table_of_contents_names_no_chapters(self):
        self.assertEqual([], self._chapters(Book().page('p1', 'a.png')))

    def test_a_comicinfo_the_book_carries_is_listed_as_it_is(self):
        book = Book().page('p1', 'a.png')
        carried = b'<?xml version="1.0"?><ComicInfo><Series>S</Series></ComicInfo>'
        book.extra['ComicInfo.xml'] = carried
        archive = self.open(book)
        self.assertEqual(['page00001.png', comicinfo.NAME], archive.list_contents())
        self.assertEqual(carried, self.extracted(archive, comicinfo.NAME))

    def test_drm(self):
        """encryption.xml naming a picture encrypted is DRM; one naming
        fonts obfuscated, as books without DRM carry, is not."""
        encrypted = (
            '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
            'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
            '<enc:EncryptionMethod Algorithm="%s"/><enc:CipherData>'
            '<enc:CipherReference URI="OEBPS/%s"/></enc:CipherData>'
            '</enc:EncryptedData></encryption>')
        book = Book().page('p1', 'a.png')
        book.extra['META-INF/encryption.xml'] = encrypted % (
            'http://www.w3.org/2001/04/xmlenc#aes128-cbc', 'images/a.png')
        with self.assertRaises(epub.UnpackException) as raised:
            epub.EpubArchive(self.write(book))
        self.assertEqual('Could not open book.epub: it is protected by DRM.',
                         str(raised.exception))
        book.extra['META-INF/encryption.xml'] = encrypted % (
            'http://www.idpf.org/2008/embedding', 'fonts/f.otf')
        self.assertEqual(['page00001.png'], self.open(book).list_contents()[:1])

    def test_without_a_package_the_pictures_by_their_names(self):
        """A container naming no package, or one that does not parse,
        leaves the pictures as a ZIP archive would list them, made safe
        to write as every handler's names are."""
        book = Book().page('p1', 'b.png').page('p2', 'a.png')
        book.package_written = False
        book.extra['../outside.png'] = picture()
        archive = self.open(book)
        names = archive.list_contents()
        self.assertEqual({'OEBPS/images/a.png', 'OEBPS/images/b.png',
                          'outside.png'},
                         {name.replace(os.sep, '/') for name in names})
        self.extracted(archive, 'outside.png')
        self.assertFalse(os.path.exists(os.path.join(self.tmp_dir, 'outside.png')))

    def test_a_document_in_an_encoding_python_has_no_codec_for(self):
        """expat hands the declared encoding to Python's codecs, and an
        unknown one raised LookupError out of the handler
        (fuzz/fuzz_epub.py): such a package document is one that does
        not parse, and the pictures are listed by their names."""
        book = Book().page('p1', 'a.png')
        book.package_written = False
        book.extra[book.package] = (
            b'<?xml version="1.0" encoding="x-unknown"?><package/>')
        names = self.open(book).list_contents()
        self.assertEqual(['OEBPS/images/a.png'],
                         [name.replace(os.sep, '/') for name in names])

    def test_what_the_book_does_not_hold_or_cannot_give(self):
        """A spine document missing from the archive is passed over, a
        package without metadata says nothing of the book, and a page
        that is not there or will not read extracts as nothing."""
        book = Book().page('p1', 'a.png').page('p2', 'b.png')
        del book.files['OEBPS/p1.xhtml']
        book.metadata = None
        archive = self.open(book)
        self.assertEqual(['page00001.png'], archive.list_contents())
        self.assertEqual(picture(), self.extracted(archive, 'page00001.png'))
        out = os.path.join(self.tmp_dir, 'out')
        os.remove(os.path.join(out, 'page00001.png'))
        archive.extract('missing.png', out)
        with unittest.mock.patch.object(archive._zip, 'read',
                                        side_effect=zipfile.BadZipFile('CRC')):
            archive.extract('page00001.png', out)
        self.assertEqual([], os.listdir(out))

    def test_a_reference_that_is_no_url_is_passed_over(self):
        """urlsplit() raises ValueError for one, and the book did not
        open: for an item of the package, a picture of a page or an
        entry of the contents alike."""
        broken = '//['
        book = Book().page('p1', 'a.png')
        book.add('p2.xhtml', xhtml('<img src="%s"/><img src="images/b.png"/>'
                                   % broken), 'application/xhtml+xml',
                 spine=True)
        book.add('images/b.png', picture(), 'image/png')
        book.items.append(('broken', broken, 'image/png'))
        book.add('nav.xhtml', xhtml(
            '<nav epub:type="toc"><ol><li><a href="%s">Lost</a></li>'
            '<li><a href="p2.xhtml">Two</a></li></ol></nav>' % broken),
                 'application/xhtml+xml')
        book.items[-1] += ('nav',)
        self.assertEqual(['page00001.png', 'page00002.png'],
                         self.open(book).list_contents()[:2])
        self.assertEqual([('Two', 2)], self._chapters(book, 'again.epub'))

    def test_a_book_of_text_alone_has_no_pages(self):
        book = Book().add('t.xhtml', xhtml('<p>Words</p>'),
                          'application/xhtml+xml', spine=True)
        self.assertEqual([comicinfo.NAME], self.open(book).list_contents())


def _fields(path):
    return [(field, text) for field, text in comicinfo.describe(path)
            if field in ('Title', 'Year', 'Writer', 'Publisher')]


class EpubBookTest(_WindowTest):

    def test_it_opens_as_a_book_of_its_pages(self):
        path = Book().page('p1', 'a.png').page('p2', 'b.png').write(
            os.path.join(self.tmp_dir, 'book.epub'))
        self.assertTrue(self.handler.open_file(path))
        self.wait_for_pages(2)
        self.assertEqual(constants.EPUB, self.handler.archive_type)

    def test_a_book_read_right_to_left_opens_in_manga_mode(self):
        prefs['default manga mode'] = False
        book = Book().page('p1', 'a.png').page('p2', 'b.png')
        book.direction = 'rtl'
        self.assertTrue(self.handler.open_file(
            book.write(os.path.join(self.tmp_dir, 'book.epub'))))
        self.assertTrue(wait_for(lambda: self.window.is_manga_mode, seconds=20),
                        'the book was not read right to left')

# vim: expandtab:sw=4:ts=4
