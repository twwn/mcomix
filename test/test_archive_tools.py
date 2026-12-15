
import ctypes
import io
import lzma
import os
import shutil
import sys
import tarfile
import time
import unittest.mock
import zipfile

from . import MComixTest, copy_rar_set, get_testfile_path

from mcomix import archive_tools
from mcomix import constants
from mcomix import tools
from mcomix.archive import rar


_EXTENSION_TO_MIME_TYPES = {
    'cbz': constants.ZIP,
    'zip': constants.ZIP,
    # ZIP files of bzip2 members, which Python's zipfile reads itself.
    'zip.bz2': constants.ZIP,
    'rar': constants.RAR,
    # The volumes of Multivolume.rar: each starts with the RAR signature.
    'part1.rar': constants.RAR,
    'part2.rar': constants.RAR,
    'part3.rar': constants.RAR,
    'tar': constants.TAR,
    'tar.gz': constants.GZIP,
    'tar.bz2': constants.BZIP2,
    # Python's tarfile module reads xz compressed tarballs itself, so these
    # are handled as plain tar rather than handed to the 7z executable.
    'tar.xz': constants.TAR,
    'pdf': constants.PDF,
    '7z': constants.SEVENZIP,
    'lha': constants.LHA,
}

_ARCHIVE_TYPE_NAMES = {
    constants.ZIP: 'zip',
    constants.RAR: 'rar',
    constants.TAR: 'tar',
    constants.GZIP: 'gzip',
    constants.BZIP2: 'bzip2',
    constants.XZ: 'xz',
    constants.PDF: 'pdf',
    constants.SEVENZIP: '7z',
    constants.LHA: 'lha',
    constants.ZIP_EXTERNAL: 'zip (external)',
}


class ArchiveToolsTest(MComixTest):

    def test_archive_mime_type(self):

        dir = get_testfile_path('archives')
        for filename in os.listdir(dir):
            ext = '.'.join(filename.split('.')[1:])
            path = os.path.join(dir, filename)
            archive_type = archive_tools.archive_mime_type(path)
            expected_type = _EXTENSION_TO_MIME_TYPES.get(ext, '???')
            msg = (
                'archive_mime_type("%s") failed; '
                'result differs: %s [%s] instead of %s [%s]'
                % (path,
                   archive_type, _ARCHIVE_TYPE_NAMES.get(archive_type, '???'),
                   expected_type, _ARCHIVE_TYPE_NAMES.get(expected_type, '???'))
            )
            self.assertEqual(archive_type, expected_type, msg=msg)

    def test_a_tarball_s_short_names_are_books(self):
        # Opened, they are read by their content; Next archive, the
        # folder walk and the library go by the name, as for .tar.gz.
        for name in ('A.tgz', 'A.tbz', 'A.tbz2', 'A.txz', 'A.TGZ'):
            with self.subTest(name=name):
                self.assertTrue(archive_tools.is_archive_file(name))

    def test_only_the_first_volume_of_a_rar_set_is_a_book(self):
        for part, later in ((1, False), (2, True), (3, True)):
            with self.subTest(part=part):
                self.assertEqual(later, archive_tools.is_later_volume(
                    get_testfile_path('archives',
                                      'Multivolume.part%d.rar' % part)))
        for name in ('RAR4.rar', 'RAR5.rar', '01-ZIP-Normal.zip'):
            with self.subTest(name=name):
                self.assertFalse(archive_tools.is_later_volume(
                    get_testfile_path('archives', name)))

    def test_a_later_volume_leads_to_the_first_one_beside_it(self):
        for width in (1, 2):
            with self.subTest(width=width):
                first, second, third = copy_rar_set(
                    os.path.join(self.tmp_dir, 'width%d' % width),
                    width=width)
                self.assertEqual(first, archive_tools.first_volume(second))
                self.assertEqual(first, archive_tools.first_volume(third))
                self.assertIsNone(archive_tools.first_volume(first))
                os.remove(first)
                self.assertIsNone(archive_tools.first_volume(second))

    def test_the_first_volume_of_a_set_has_the_rest_with_it(self):
        for width in (1, 2):
            with self.subTest(width=width):
                names = copy_rar_set(
                    os.path.join(self.tmp_dir, 'width%d' % width), width)
                self.assertEqual(names, archive_tools.volume_set(names[0]))
                # A later volume is not a book: it has no set of its own.
                self.assertEqual([names[1]],
                                 archive_tools.volume_set(names[1]))

    def test_a_set_ends_at_the_first_volume_missing(self):
        first, _second, third = copy_rar_set(self.tmp_dir)
        os.remove(_second)
        self.assertEqual([first], archive_tools.volume_set(first))

    def test_a_file_named_as_a_later_volume_that_is_none_is_left(self):
        first = copy_rar_set(self.tmp_dir, parts=(1,))[0]
        shutil.copy(get_testfile_path('archives', 'RAR5.rar'),
                    os.path.join(self.tmp_dir, 'Set.part2.rar'))
        self.assertEqual([first], archive_tools.volume_set(first))

    def test_a_set_renamed_keeps_its_numbering(self):
        folder = os.path.join(self.tmp_dir, 'set')
        for width, typed, expected in (
                (1, 'New.rar', ['New.part1.rar', 'New.part2.rar']),
                (1, 'New.part1.cbr', ['New.part1.cbr', 'New.part2.cbr']),
                # Typed with the volume number and no extension.
                (1, 'New.part1', ['New.part1.rar', 'New.part2.rar']),
                (2, 'New.rar', ['New.part01.rar', 'New.part02.rar']),
                (2, 'New.part1.rar', ['New.part01.rar', 'New.part02.rar'])):
            with self.subTest(width=width, typed=typed):
                volumes = [os.path.join(folder, 'Set.part%s.rar'
                                        % str(part).zfill(width))
                           for part in (1, 2)]
                self.assertEqual(
                    [os.path.join(folder, name) for name in expected],
                    archive_tools.volume_set_renamed(volumes, typed))
        self.assertEqual([os.path.join(folder, 'New.cbz')],
                         archive_tools.volume_set_renamed(
                             [os.path.join(folder, 'Old.cbz')], 'New.cbz'))

    def test_a_book_in_one_file_is_its_own_set(self):
        for name in ('03-RAR-Normal.rar', '01-ZIP-Normal.zip'):
            with self.subTest(name=name):
                path = get_testfile_path('archives', name)
                self.assertEqual([path], archive_tools.volume_set(path))

    def test_a_book_that_is_no_later_volume_leads_nowhere(self):
        self.assertIsNone(archive_tools.first_volume(
            get_testfile_path('archives', '03-RAR-Normal.rar')))

    def test_a_later_rar_4_volume_is_told_by_its_flags(self):
        """The rar here writes only RAR 5, so the main header of a RAR 4
        volume is written by hand: CRC16, type 0x73, the flags, size."""
        def header(flags):
            return (b'Rar!\x1a\x07\x00' + b'\x00\x00\x73'
                    + flags.to_bytes(2, 'little') + b'\x0d\x00' + bytes(6))
        volume, new_numbering, first_volume = 0x0001, 0x0010, 0x0100
        for flags, later in (
                (volume | new_numbering, True),
                (volume | new_numbering | first_volume, False),
                # Before RAR 3, which named the others name.r00 and so on.
                (volume, False),
                (0, False)):
            with self.subTest(flags=hex(flags)):
                path = os.path.join(self.tmp_dir, 'set.part2.rar')
                with open(path, 'wb') as volume_file:
                    volume_file.write(header(flags))
                self.assertEqual(later, archive_tools.is_later_volume(path))

    def test_a_rar_head_read_as_far_as_its_main_header(self):
        """RAR 5 gives the archive flags after the header's own, and
        after the sizes of an extra and a data area where the header
        says it has them; a head whose first header is not the main
        archive header, or which is cut short, is no later volume."""
        rar5 = b'Rar!\x1a\x07\x01\x00' + bytes(4)
        rar4 = b'Rar!\x1a\x07\x00' + bytes(2)
        for name, head, later in (
                # Size, type 1, flags 3, the two areas' sizes, then the
                # archive flags: a volume, with its number, 1.
                ('RAR 5 with both areas', rar5 + b'\x08\x01\x03\x05\x00\x03\x01'
                 + bytes(8), True),
                ('RAR 5 first volume with both areas',
                 rar5 + b'\x08\x01\x03\x05\x00\x01' + bytes(8), False),
                ('RAR 5 file header first',
                 rar5 + b'\x08\x02\x00\x03\x01' + bytes(8), False),
                ('RAR 5 cut short', rar5 + b'\x08\x01\x03', False),
                ('RAR 4 file header first',
                 rar4 + b'\x74\x11\x00\x0d\x00' + bytes(6), False),
                ('RAR 4 cut short', rar4, False)):
            with self.subTest(name):
                path = os.path.join(self.tmp_dir, 'set.part2.rar')
                with open(path, 'wb') as volume_file:
                    volume_file.write(head)
                self.assertEqual(later, archive_tools.is_later_volume(path))

    def _later_rar_4_volume(self, name, later=True, age=3600):
        """A RAR 4 main header, of a later volume or a first one, written
        <age> seconds ago."""
        flags = 0x0011 if later else 0x0111
        path = os.path.join(self.tmp_dir, name)
        with open(path, 'wb') as volume_file:
            volume_file.write(b'Rar!\x1a\x07\x00' + b'\x00\x00\x73'
                              + flags.to_bytes(2, 'little')
                              + b'\x0d\x00' + bytes(6))
        then = time.time() - age
        os.utime(path, (then, then))
        return path

    def _reads(self, path):
        """How often is_later_volume(<path>) opens the file."""
        real_open = open
        with unittest.mock.patch('builtins.open',
                                 side_effect=real_open) as opened:
            archive_tools.is_later_volume(path)
        return sum(1 for call in opened.call_args_list
                   if call.args and call.args[0] == path)

    def test_a_file_asked_about_again_is_not_read_again(self):
        """The book's number among its folder's asks about every archive
        in the folder each time a book opens, Next archive included."""
        path = self._later_rar_4_volume('kept.part2.rar')
        self.assertEqual(1, self._reads(path))
        self.assertEqual(0, self._reads(path))
        self.assertTrue(archive_tools.is_later_volume(path))

    def test_a_book_not_named_as_a_later_volume_is_not_read(self):
        """The book's number among its folder's asks about every archive
        in the folder: read, the first open of a book among 17,000 took
        seconds on a disk.  A RAR set's later volumes are named
        name.partN.rar, and a KFX book's parts .kfx."""
        for name in ('Book 07.cbz', 'Book 07.cbr', 'Book 07.rar',
                     'Book 07.cb7', 'Book 07.pdf', 'Book 07.epub'):
            with self.subTest(name=name):
                path = self._later_rar_4_volume(name)
                self.assertEqual(0, self._reads(path))
                self.assertFalse(archive_tools.is_later_volume(path))
        for name in ('Book.part2.rar', 'Book.part02.cbr', 'Book.PART2.RAR'):
            with self.subTest(name=name):
                path = self._later_rar_4_volume(name)
                self.assertEqual(1, self._reads(path))
                self.assertTrue(archive_tools.is_later_volume(path))
        for name in ('Book.kfx', 'Book.azw3'):
            with self.subTest(name=name):
                path = self._later_rar_4_volume(name, later=False)
                self.assertEqual(1, self._reads(path))

    def test_a_file_written_again_is_read_again(self):
        path = self._later_rar_4_volume('changed.part2.rar')
        self.assertTrue(archive_tools.is_later_volume(path))
        self._later_rar_4_volume('changed.part2.rar', later=False, age=1800)
        self.assertFalse(archive_tools.is_later_volume(path))

    def test_a_file_written_just_now_is_read_each_time(self):
        """It may be written again within the same tick of the clock its
        time comes from, under the same size: nothing tells that apart."""
        path = self._later_rar_4_volume('new.part2.rar', age=0)
        self.assertEqual(1, self._reads(path))
        self.assertEqual(1, self._reads(path))

    def test_a_rar_that_ends_inside_its_header_is_not_a_later_volume(self):
        path = os.path.join(self.tmp_dir, 'short.rar')
        with open(path, 'wb') as short:
            short.write(b'Rar!\x1a\x07\x01\x00\x00\x00\x00\x00\x8c')
        self.assertFalse(archive_tools.is_later_volume(path))

    def test_empty_tar_is_a_tar(self):

        path = os.path.join(self.tmp_dir, 'empty.tar')
        tarfile.open(path, 'w:').close()
        self.assertEqual(archive_tools.archive_mime_type(path), constants.TAR)

    def test_the_formats_with_no_fixture_are_told_by_their_first_bytes(self):
        """PDF, MOBI, KFX, and a single file compressed with xz or lzma
        that is not a tarball: test/files/archives holds none of them.  A
        KFX book wrapped in DRM is one too, for its handler to refuse."""
        page = b'not a tarball, only what was compressed'
        for name, content, expected in (
                ('book.pdf', b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n', constants.PDF),
                ('book.mobi', bytes(60) + b'BOOKMOBI' + bytes(8),
                 constants.MOBI),
                ('book.kfx', b'CONT\x02\x00' + bytes(12), constants.KFX),
                ('book.azw', b'\xeaDRMION\xee' + bytes(10), constants.KFX),
                ('page.xz', lzma.compress(page), constants.XZ),
                ('page.lzma', lzma.compress(page, format=lzma.FORMAT_ALONE),
                 constants.XZ)):
            with self.subTest(name=name):
                path = os.path.join(self.tmp_dir, name)
                with open(path, 'wb') as archive:
                    archive.write(content)
                self.assertEqual(expected,
                                 archive_tools.archive_mime_type(path))

    def test_zero_filled_file_is_not_an_archive(self):

        # A run of zero bytes is a well-formed empty archive as far as
        # tarfile is concerned, and reading one as a tar used to hand the
        # whole file to every decompressor tarfile knows before saying so.
        path = os.path.join(self.tmp_dir, 'broken.zip')
        with open(path, 'wb') as broken:
            broken.write(b'\0' * (tarfile.RECORDSIZE * 8))
        self.assertIsNone(archive_tools.archive_mime_type(path))


class NestedZipTypeTest(MComixTest):

    """An archive whose last member is a zip stored as it is: zipfile.
    is_zipfile() finds that zip's directory near the end of the file,
    and the whole archive was typed as the zip, so only its last volume
    showed."""

    def _volume(self):
        volume = io.BytesIO()
        with zipfile.ZipFile(volume, 'w') as book:
            book.write(get_testfile_path('images', '03-PNG-RGB.png'),
                       '01.png')
        return volume.getvalue()

    def test_a_tar_of_cbz_volumes_is_a_tar(self):
        path = os.path.join(self.tmp_dir, 'series.tar')
        with tarfile.open(path, 'w') as series:
            for name in ('vol1.cbz', 'vol2.cbz'):
                data = self._volume()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                series.addfile(info, io.BytesIO(data))
        self.assertEqual(constants.TAR, archive_tools.archive_mime_type(path))

    def test_a_signature_goes_before_a_zip_found_at_the_end(self):
        for signature, expected in ((b'Rar!\x1a\x07\x00', constants.RAR),
                                    (b'7z\xbc\xaf\x27\x1c', constants.SEVENZIP)):
            path = os.path.join(self.tmp_dir, 'series')
            with open(path, 'wb') as series:
                series.write(signature + bytes(100) + self._volume())
            self.assertEqual(expected, archive_tools.archive_mime_type(path))

    def test_a_zip_behind_a_program_is_still_a_zip(self):
        """A self-extracting zip starts with the program that unpacks
        it, not with "PK"."""
        path = os.path.join(self.tmp_dir, 'book.exe')
        with open(path, 'wb') as book:
            book.write(b'MZ' + bytes(1000) + self._volume())
        self.assertEqual(constants.ZIP, archive_tools.archive_mime_type(path))


class FinderFileTest(MComixTest):

    """What macOS writes beside a book is no part of it
    (tools.is_finder_file)."""

    def test_the_files_macos_writes_are_told_apart(self):
        for name in ('__MACOSX/pages/._01.png', '._01.png', 'pages/._01.png',
                     '__MACOSX/info.txt'):
            self.assertTrue(tools.is_finder_file(name), name)
        for name in ('01.png', 'pages/01.png', '.hidden.png', 'a._b.png',
                     '_01.png', 'MACOSX/01.png'):
            self.assertFalse(tools.is_finder_file(name), name)

    def test_they_are_not_counted_as_pages(self):
        """A zip made on macOS with zip or bsdtar counted every page
        twice in the library and the file chooser."""
        path = os.path.join(self.tmp_dir, 'book.cbz')
        page = get_testfile_path('images', '03-PNG-RGB.png')
        with zipfile.ZipFile(path, 'w') as book:
            for number in (1, 2):
                book.writestr('._%02d.png' % number, b'\0\5\26\7')
                book.write(page, '%02d.png' % number)
            book.write(page, '__MACOSX/._01.png')
        self.assertEqual((constants.ZIP, 2),
                         archive_tools.get_archive_info(path)[:2])


def _libunrar_load(test):
    """Look for libunrar where the system has none and nothing loads;
    returns what that answered and every path it tried."""
    if sys.platform == 'win32':
        test.skipTest('Windows searches for DLLs by its own rules')
    tried = []

    def load(path):
        tried.append(path)
        raise OSError('not loaded')

    # Cached for the process: cleared on both sides, so that neither
    # this answer nor an earlier one outlives the patch.
    rar._get_unrar_dll.cache_clear()
    test.addCleanup(rar._get_unrar_dll.cache_clear)
    with unittest.mock.patch('ctypes.util.find_library',
                             return_value=None), \
            unittest.mock.patch.object(ctypes.cdll, 'LoadLibrary', load):
        loaded = rar._get_unrar_dll()
    return loaded, tried


class UnrarLibraryTest(MComixTest):

    def test_libunrar_is_not_loaded_from_the_current_directory(self):
        """Where the system had no libunrar, the one in whatever
        directory MComix was started from was loaded: a library planted
        in a folder of downloads ran as MComix."""
        loaded, tried = _libunrar_load(self)
        self.assertIsNone(loaded)
        self.assertTrue(tried, 'nothing was tried, so this proves nothing')
        cwd = os.getcwd()
        self.assertEqual([path for path in tried
                          if os.path.dirname(os.path.abspath(path)) == cwd],
                         [])


class FlatpakUnrarTest(MComixTest):

    def test_the_flatpak_s_libunrar_is_tried(self):
        """libunrar's makefile gives the library no soname, so
        find_library() does not answer for the one the Flatpak builds."""
        _loaded, tried = _libunrar_load(self)
        self.assertIn('/app/lib/libunrar.so', tried)


class DescribeTest(MComixTest):

    def test_a_tarball_is_described_by_its_compression(self):
        """An xz compressed tarball is of type TAR, since tarfile reads
        it like a plain one, and was described as a plain one although
        a gzip or bzip2 compressed one was not."""
        for name, described in (('SolidFlat.tar', 'Tar archive'),
                                ('SolidFlat.tar.gz',
                                 'Gzip compressed tar archive'),
                                ('SolidFlat.tar.bz2',
                                 'Bzip2 compressed tar archive'),
                                ('SolidFlat.tar.xz',
                                 'XZ compressed tar archive')):
            with self.subTest(name):
                path = get_testfile_path('archives', name)
                self.assertEqual(described, archive_tools.describe(
                    path, archive_tools.archive_mime_type(path)))


class CannotOpenTest(MComixTest):
    """What a reader is told about an archive that no installed handler
    opens.  It said "Non-supported archive format" of a RAR on a system
    with no unrar, which left them to guess what to install (upstream
    forum topic d6af396b68)."""

    def test_the_message_names_what_the_format_needs(self):
        for name, said in (
                ('04-7Z-Normal.7z',
                 'Could not open 04-7Z-Normal.7z: it needs 7z.'),
                ('03-RAR-Normal.rar',
                 'Could not open 03-RAR-Normal.rar: it needs unrar or 7z.'),
                ('Flat.lha', 'Could not open Flat.lha: it needs 7z or lha.')):
            with self.subTest(name):
                self.assertEqual(said, archive_tools.cannot_open(
                    get_testfile_path('archives', name)))

    def test_a_pdf_needs_pymupdf_or_mutool(self):
        self.assertEqual(
            'Could not open book.pdf: it needs PyMuPDF or mutool.',
            archive_tools.cannot_open(os.path.join('nowhere', 'book.pdf'),
                                      constants.PDF))

    def test_a_file_of_no_known_format_is_said_to_be_unsupported(self):
        path = os.path.join(self.tmp_dir, 'notes.txt')
        with open(path, 'w') as fp:
            fp.write('nothing an archive handler reads')
        self.assertEqual('Non-supported archive format: notes.txt',
                         archive_tools.cannot_open(path))

    def test_every_format_without_a_handler_of_its_own_names_one(self):
        """A handler added without a helper would leave its format with
        the message that names nothing."""
        for archive_type in archive_tools._HANDLERS:
            with self.subTest(archive_type):
                if archive_type in (constants.ZIP, constants.TAR,
                                    constants.GZIP, constants.BZIP2,
                                    constants.MOBI, constants.KFX,
                                    constants.EPUB, constants.TIFF):
                    self.assertEqual([], archive_tools.helpers(archive_type))
                else:
                    self.assertTrue(archive_tools.helpers(archive_type))


class _Unpacking:

    """An archive of three files whose unpacking all at once fails after
    the first, and whose <failing> files fail by themselves, raising
    <error>."""

    NAMES = ['01.png', '02.png', '03.png']

    def __init__(self, failing=(), error=OSError('Bad CRC-32')):
        self.failing = failing
        self.error = error
        #: The files unpacked one by one, in order.
        self.alone = []

    def iter_extract(self, names, directory):
        yield names[0]
        raise OSError('Bad CRC-32')

    def extract(self, name, directory):
        self.alone.append(name)
        if name in self.failing:
            raise self.error


class ExtractEachTest(MComixTest):

    def extract_each(self, archive, fatal=lambda error: None):
        unpacked = []
        left_out = archive_tools.extract_each(
            archive, _Unpacking.NAMES, self.tmp_dir, unpacked.append, fatal)
        return left_out, unpacked

    def test_a_file_out_is_not_unpacked_again(self):
        archive = _Unpacking()
        left_out, unpacked = self.extract_each(archive)
        self.assertEqual({}, left_out)
        self.assertEqual(['02.png', '03.png'], archive.alone)
        self.assertEqual(_Unpacking.NAMES, unpacked)

    def test_a_file_that_fails_alone_is_left_out(self):
        left_out, unpacked = self.extract_each(_Unpacking(['02.png']))
        self.assertEqual({'02.png': 'Bad CRC-32'}, left_out)
        self.assertEqual(_Unpacking.NAMES, unpacked)

    def test_each_error_is_put_to_fatal(self):
        full = OSError(28, 'No space left on device')
        seen = []
        self.extract_each(_Unpacking(['03.png'], full), seen.append)
        self.assertEqual(['Bad CRC-32', full], [
            error if error is full else str(error) for error in seen])
