""" Tests for the freedesktop.org thumbnail store. """

import os
import shutil
import sys
import unittest.mock
import zipfile
from hashlib import md5

import PIL.Image
import PIL.PngImagePlugin
from gi.repository import GdkPixbuf, Gio

from . import (MComixTest, get_testfile_path, refuse_passwords,
               replace_held_once, wait_for)

from mcomix import constants
from mcomix import image_tools
from mcomix import thumbnail_tools
from mcomix.preferences import prefs


class ThumbnailFailureTest(MComixTest):

    """A file named like a picture that will not decode as one.

    Whether a file is a picture is decided by its name, so a damaged
    page goes all the way to the decoder before anything finds out.
    """

    def setUp(self):
        super().setUp()
        self._thumbnailer = thumbnail_tools.Thumbnailer(store_on_disk=False,
                                                        size=(128, 128))
        self._source = os.path.join(self.tmp_dir, 'damaged.png')
        with open(self._source, 'wb') as damaged:
            damaged.write(b'not a picture at all')

    def test_a_thumbnail_that_cannot_be_made_is_none(self):
        """What thumbnail() says it answers when creation fails; the
        archive editor and the library both test for None."""
        self.assertIsNone(self._thumbnailer.thumbnail(self._source))

    def test_a_threaded_one_still_says_it_has_finished(self):
        """The file chooser's preview waits on thumbnail_finished, and
        the thread used to die before sending it, leaving the preview
        showing the picture selected before."""
        finished = []
        self._thumbnailer.thumbnail_finished += \
            lambda path, pixbuf: finished.append((path, pixbuf))
        self.assertIsNone(self._thumbnailer.thumbnail(self._source,
                                                      threaded=True))
        self.assertTrue(wait_for(lambda: finished, seconds=10),
                        'the thread never said it had finished')
        self.assertEqual(finished, [(self._source, None)])


class ThumbnailNameTest(MComixTest):

    """The name a thumbnail is stored under.

    The freedesktop specification names it after a hash of the file's
    URI, which every application works out the same way; a file has one
    thumbnail whatever path a caller happens to hold it by."""

    def setUp(self):
        super().setUp()
        self._thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=os.path.join(self.tmp_dir, 'thumbnails'), size=(128, 128))

    def test_a_relative_path_names_the_same_thumbnail_as_an_absolute_one(self):
        """A relative path made a URI of its own, so the same file was
        thumbnailed again under a name nothing else would look for."""
        absolute = get_testfile_path('images', 'red.png')
        directory, name = os.path.split(absolute)
        saved = os.getcwd()
        os.chdir(directory)
        try:
            self.assertEqual(self._thumbnailer._path_to_thumbpath(absolute),
                             self._thumbnailer._path_to_thumbpath(name))
            self.assertEqual(
                self._thumbnailer._path_to_thumbpath(absolute),
                self._thumbnailer._path_to_thumbpath(
                    os.path.join('.', name)))
        finally:
            os.chdir(saved)

    def test_the_name_is_the_one_every_other_program_works_out(self):
        """The URI was built by urllib's pathname2url(), which escapes
        the brackets, commas and plus signs GLib - and so GNOME's and
        KDE's thumbnailers - leave as they are, and from Python 3.14 on
        gives an absolute path an empty authority of its own, so that
        every URI began "file://///".  No thumbnail MComix stored was
        found by anything else, nor one anything else stored by
        MComix."""
        for name in ('Batman (2016) #1.cbz', 'w\u00e4hle, 1+1=2.png'):
            source = os.path.join(self.tmp_dir, name)
            uri = Gio.File.new_for_path(source).get_uri()
            self.assertEqual(
                md5(uri.encode('utf-8')).hexdigest() + '.png',
                os.path.basename(self._thumbnailer._path_to_thumbpath(source)))

    def test_a_thumbnail_held_open_for_a_moment_is_still_stored(self):
        """Windows refuses to replace a file something has open, as a
        virus scanner opens the one just written: the thumbnail was not
        stored, and was made again every time."""
        source = os.path.join(self.tmp_dir, 'red.png')
        shutil.copy(get_testfile_path('images', 'red.png'), source)
        thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=self._thumbnailer.dst_dir, store_on_disk=True,
            size=(128, 128))
        with replace_held_once() as refusals:
            thumbnailer.thumbnail(source)
        self.assertEqual([], refusals)
        self.assertTrue(os.path.isfile(thumbnailer._path_to_thumbpath(source)))

    def test_the_uri_stored_with_it_is_the_file_s(self):
        source = os.path.join(self.tmp_dir, 'red (1).png')
        shutil.copy(get_testfile_path('images', 'red.png'), source)
        thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=self._thumbnailer.dst_dir, store_on_disk=True,
            size=(128, 128))
        thumbnailer.thumbnail(source)
        with PIL.Image.open(thumbnailer._path_to_thumbpath(source)) as stored:
            self.assertEqual(Gio.File.new_for_path(source).get_uri(),
                             stored.info['Thumb::URI'])


class CoverGuessTest(MComixTest):

    """Which picture of a book its thumbnail is made from: one named as
    the cover or the front, if there is one, else the first page."""

    def _guess(self, *names):
        thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=os.path.join(self.tmp_dir, 'thumbnails'), size=(128, 128))
        return thumbnailer._guess_cover(names)

    def test_a_picture_named_the_cover_goes_before_the_first_page(self):
        self.assertEqual('z/Cover.jpg',
                         self._guess('01.jpg', '02.jpg', 'z/Cover.jpg'))
        self.assertEqual('front.png', self._guess('01.jpg', 'front.png'))

    def test_the_back_cover_the_credits_and_a_mac_s_files_are_passed_over(self):
        self.assertEqual('02.jpg', self._guess(
            'back cover.jpg', '__MACOSX/._cover.jpg', '._01.jpg',
            'credits-cover.jpg',
            'notes.txt', '02.jpg', '10.jpg'))

    def test_a_banner_before_the_first_page_is_passed_over(self):
        """Upstream feature request 65: the scanners' banner sorts first
        and was every such book's cover, the real one being second."""
        for banner in ('000 banner.jpg', 'Banne r.png', 'ban_ner.jpg',
                       'a/B-A-N-N-E-R.gif'):
            self.assertEqual('001.jpg',
                             self._guess(banner, '001.jpg', '002.jpg'), banner)

    def test_a_book_of_nothing_but_banners_or_credits_has_a_cover(self):
        """A filter that takes every page leaves the first of them: the
        credits filter gave such a book no cover at all."""
        self.assertEqual('Banner 01.jpg',
                         self._guess('Banner 02.jpg', 'Banner 01.jpg'))
        self.assertEqual('credit-1.jpg',
                         self._guess('credit-2.jpg', 'credit-1.jpg'))

    def test_without_a_named_cover_the_first_page_in_reading_order(self):
        self.assertEqual('2.jpg', self._guess('10.jpg', '2.jpg', 'notes.txt'))

    def test_a_book_of_no_pictures_has_no_cover(self):
        self.assertIsNone(self._guess('notes.txt', 'ComicInfo.xml'))


class ThumbnailReuseTest(MComixTest):

    """Whether a thumbnail already on disk can stand in for a new one.

    The store is shared with every other application on the desktop, so
    what is found there was not necessarily written by MComix.
    """

    def setUp(self):
        super().setUp()
        self._store = os.path.join(self.tmp_dir, 'thumbnails')
        self._thumbnailer = thumbnail_tools.Thumbnailer(dst_dir=self._store,
                                                        store_on_disk=True,
                                                        size=(128, 128))
        self._source = get_testfile_path('images', 'red.png')

    @unittest.skipIf(sys.platform == 'win32',
                     'Windows keeps no POSIX mode bits on a file')
    def test_a_thumbnail_is_written_under_another_name_and_moved_in(self):
        """The store is read by every program on the desktop while
        MComix writes to it, so the specification asks for a thumbnail
        to be written to a temporary file in the same directory and
        renamed into place; it was written in place, where another
        reader could meet half of it, and made private only afterwards."""
        savev = GdkPixbuf.Pixbuf.savev
        written = []

        def save(pixbuf, path, *args):
            written.append((path, oct(os.stat(path).st_mode & 0o777)
                            if os.path.exists(path) else None))
            return savev(pixbuf, path, *args)

        with unittest.mock.patch.object(GdkPixbuf.Pixbuf, 'savev', save):
            self._thumbnailer.thumbnail(self._source)
        final = self._thumbnailer._path_to_thumbpath(self._source)
        self.assertEqual(1, len(written))
        path, mode = written[0]
        self.assertNotEqual(final, path, 'it was written in place')
        self.assertEqual(os.path.dirname(final), os.path.dirname(path))
        self.assertEqual('0o600', mode,
                         'what was being written could be read by others')
        self.assertFalse(os.path.exists(path), 'the temporary file stayed')
        self.assertEqual(0o600, os.stat(final).st_mode & 0o777)

    def test_a_thumbnail_that_cannot_be_stored_is_still_made(self):
        """A store that refuses the file - full, or read-only - costs
        the next start the work again, and nothing else: the thumbnail
        is shown, and the half-written file does not stay behind."""
        refused = OSError(28, 'No space left on device')
        with unittest.mock.patch.object(thumbnail_tools.os, 'replace',
                                        side_effect=refused):
            pixbuf = self._thumbnailer.thumbnail(self._source)
        self.assertIsNotNone(pixbuf)
        final = self._thumbnailer._path_to_thumbpath(self._source)
        self.assertEqual([], os.listdir(os.path.dirname(final)))

    def _write_thumbnail(self, size=(128, 96), source=None, **text):
        """Put a thumbnail for <source> in the store, of <size> and
        carrying the tEXt chunks named in <text>."""
        source = source or self._source
        path = self._thumbnailer._path_to_thumbpath(source)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        info = PIL.PngImagePlugin.PngInfo()
        for key, value in text.items():
            info.add_text(key.replace('__', '::'), value)
        PIL.Image.new('RGB', size).save(path, 'PNG', pnginfo=info)
        return path

    def _small_source(self, size=(90, 110)):
        """An image smaller than the thumbnail size in both directions,
        with a thumbnail of it already in the store."""
        source = os.path.join(self.tmp_dir, 'small.png')
        PIL.Image.new('RGB', size).save(source)
        self._write_thumbnail(
            size=size, source=source,
            Thumb__MTime=str(int(os.stat(source).st_mtime)),
            Thumb__Image__Width=str(size[0]),
            Thumb__Image__Height=str(size[1]))
        return source

    def test_a_thumbnail_of_another_age_is_not_reused(self):
        self._write_thumbnail(Thumb__MTime='1')
        self.assertIsNone(
            self._thumbnailer._stored_thumbnail(self._source))

    def test_a_thumbnail_that_names_no_time_is_not_reused(self):
        # It used to raise KeyError out of thumbnail(), which is reached
        # for every cover the library draws.
        self._write_thumbnail(Software='something else')
        self.assertIsNone(
            self._thumbnailer._stored_thumbnail(self._source))

    def test_a_thumbnail_whose_time_is_not_a_number_is_not_reused(self):
        self._write_thumbnail(Thumb__MTime='the day before yesterday')
        self.assertIsNone(
            self._thumbnailer._stored_thumbnail(self._source))

    def test_a_thumbnail_of_a_picture_smaller_than_the_box_is_reused(self):
        """Nothing is scaled up, so a cover smaller than the thumbnail size
        is stored at its own size.  Comparing that against the box made
        every such thumbnail look stale, and one was written again on every
        single look - a cache that only cost writes."""
        source = self._small_source()
        self.assertIsNotNone(self._thumbnailer._stored_thumbnail(source))

    def test_a_thumbnail_made_for_another_size_is_not_reused(self):
        source = self._small_source()
        self._thumbnailer.width = self._thumbnailer.height = 64
        self.assertIsNone(self._thumbnailer._stored_thumbnail(source),
                          'a thumbnail larger than the box was reused')

    def test_a_small_thumbnail_that_names_no_dimensions_is_not_reused(self):
        """Without them there is no telling a picture that was smaller than
        the box from a thumbnail made for a smaller box."""
        source = os.path.join(self.tmp_dir, 'small.png')
        PIL.Image.new('RGB', (90, 110)).save(source)
        self._write_thumbnail(
            size=(90, 110), source=source,
            Thumb__MTime=str(int(os.stat(source).st_mtime)))
        self.assertIsNone(self._thumbnailer._stored_thumbnail(source))

    def test_a_thumbnail_of_a_source_that_is_gone_is_kept(self):
        """It is the only thing left that describes the file."""
        source = self._small_source()
        os.remove(source)
        self.assertIsNotNone(self._thumbnailer._stored_thumbnail(source))

    def test_the_thumbnail_that_comes_back_is_the_one_on_disk(self):
        """It is decoded out of the file the checks were made on, so the
        picture and the checks have to agree about which file that was."""
        mtime = str(int(os.stat(self._source).st_mtime))
        self._write_thumbnail(size=(128, 96), Thumb__MTime=mtime)
        pixbuf = self._thumbnailer._stored_thumbnail(self._source)
        self.assertIsNotNone(pixbuf)
        self.assertEqual((128, 96),
                         (pixbuf.get_width(), pixbuf.get_height()))

    def test_a_thumbnail_that_cannot_be_decoded_is_made_again(self):
        """Its header is whole, so every check passes and the decode is
        what fails.  gdk-pixbuf, which used to do the decoding, hands back
        as much of a half-written PNG as it managed to read, so the
        library drew a cover that was part grey and kept drawing it until
        the source file changed."""
        mtime = str(int(os.stat(self._source).st_mtime))
        path = self._write_thumbnail(Thumb__MTime=mtime)
        with open(path, 'rb') as fp:
            whole = fp.read()
        with open(path, 'wb') as fp:
            fp.write(whole[:len(whole) // 2])
        self.assertIsNone(self._thumbnailer._stored_thumbnail(self._source))
        self.assertIsNotNone(self._thumbnailer.thumbnail(self._source),
                             'no new thumbnail was made for the broken one')

    def test_the_name_does_not_depend_on_the_machine_s_encoding(self):
        """The store is shared, so the name has to be the one every other
        application works out.  _file_uri() percent-encodes anything
        outside ASCII, which is what makes the encoding immaterial - this
        asserts that rather than assuming it."""
        source = os.path.join(self.tmp_dir, 'w\u00e4hle.png')
        uri = self._thumbnailer._path_to_thumbpath(source)
        self.assertTrue(
            os.path.basename(uri).removesuffix('.png').isascii())
        self.assertTrue(
            thumbnail_tools._file_uri(source).isascii(),
            'the URI carried a character the hash would have to encode')


class ThumbnailFollowTest(MComixTest):

    """A thumbnail kept for a file that moved goes with it."""

    def setUp(self):
        super().setUp()
        self._thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=os.path.join(self.tmp_dir, 'thumbnails'),
            store_on_disk=True, size=(128, 128))
        self._old = os.path.join(self.tmp_dir, 'old.png')
        self._new = os.path.join(self.tmp_dir, 'new.png')
        shutil.copy(get_testfile_path('images', 'red.png'), self._old)
        self._thumbnailer.thumbnail(self._old)
        self._stored = self._thumbnailer._path_to_thumbpath(self._old)
        self.assertTrue(os.path.isfile(self._stored))

    def test_it_is_stored_under_the_new_name(self):
        self._thumbnailer.follow(self._old, self._new)
        self.assertFalse(os.path.exists(self._stored))
        self.assertTrue(os.path.isfile(
            self._thumbnailer._path_to_thumbpath(self._new)))

    def test_one_that_cannot_be_moved_stays_where_it_was(self):
        with unittest.mock.patch.object(thumbnail_tools.os, 'replace',
                                        side_effect=OSError('refused')):
            self._thumbnailer.follow(self._old, self._new)
        self.assertTrue(os.path.isfile(self._stored))
        self.assertFalse(os.path.exists(
            self._thumbnailer._path_to_thumbpath(self._new)))

    def test_with_none_stored_nothing_happens(self):
        os.remove(self._stored)
        with unittest.mock.patch.object(thumbnail_tools.os,
                                        'replace') as moved:
            self._thumbnailer.follow(self._old, self._new)
        moved.assert_not_called()


class WebPStoreTest(MComixTest):

    """A store nothing but MComix reads, such as the library's, keeps
    its thumbnails as WebP, a fifth of the size of PNG, with the keys a
    PNG one has in its tEXt chunks in its XMP; and the PNG ones an older
    MComix stored there become WebP as they are read."""

    def setUp(self):
        super().setUp()
        self._store = os.path.join(self.tmp_dir, 'covers')
        self._source = os.path.join(self.tmp_dir, 'source.jpg')
        shutil.copy(get_testfile_path('images', 'landscape-no-exif.jpg'),
                    self._source)
        self._thumbnailer = self._in(self._store, 'webp')
        self._png = self._thumbnailer._stored_paths(self._source)[1]

    @staticmethod
    def _in(store, stored_as):
        return thumbnail_tools.Thumbnailer(
            dst_dir=store, store_on_disk=True, size=(128, 128),
            stored_as=stored_as)

    @staticmethod
    def _keys(path):
        with PIL.Image.open(path) as stored:
            info = (thumbnail_tools._info_of_xmp(stored.info.get('xmp'))
                    if stored.format == 'WEBP' else stored.info)
            return stored.format, {key: value for key, value in info.items()
                                   if isinstance(value, str)}

    def _reused(self, thumbnailer=None):
        with unittest.mock.patch.object(
                thumbnail_tools.Thumbnailer, '_create_thumbnail') as made:
            pixbuf = (thumbnailer or self._thumbnailer).thumbnail(self._source)
        made.assert_not_called()
        self.assertIsNotNone(pixbuf)
        return pixbuf

    def test_it_is_webp_with_the_keys_a_png_one_has(self):
        self._thumbnailer.thumbnail(self._source)
        stored = self._thumbnailer._path_to_thumbpath(self._source)
        self.assertTrue(stored.endswith('.webp'), stored)
        png = self._in(os.path.join(self.tmp_dir, 'shared'), 'png')
        png.thumbnail(self._source)
        format, keys = self._keys(stored)
        self.assertEqual('WEBP', format)
        self.assertEqual(self._keys(png._path_to_thumbpath(self._source)),
                         ('PNG', keys))
        self.assertIn('Thumb::MTime', keys)

    def test_it_is_used_again_and_drawn_from(self):
        made = self._thumbnailer.thumbnail(self._source)
        pixbuf = self._reused()
        self.assertEqual((made.get_width(), made.get_height()),
                         (pixbuf.get_width(), pixbuf.get_height()))
        drawn = image_tools.fit_in_rectangle(
            pixbuf, pixbuf.get_width() // 2, pixbuf.get_height() // 2)
        self._thumbnailer.keep_sized(self._source, drawn, (1,), pixbuf)
        self.assertIsNotNone(self._thumbnailer.sized(self._source, (1,)))

    def test_a_png_an_older_mcomix_stored_becomes_webp(self):
        self._in(self._store, 'png').thumbnail(self._source)
        _format, keys = self._keys(self._png)
        self._reused()
        self.assertFalse(os.path.exists(self._png))
        self.assertEqual(('WEBP', keys), self._keys(
            self._thumbnailer._path_to_thumbpath(self._source)))
        self._reused()

    def test_one_made_anew_takes_the_png_s_place(self):
        self._in(self._store, 'png').thumbnail(self._source)
        os.utime(self._source, (0, 0))
        self._thumbnailer.thumbnail(self._source)
        self.assertFalse(os.path.exists(self._png))
        self.assertEqual(
            [os.path.basename(self._thumbnailer._path_to_thumbpath(
                self._source))], os.listdir(self._store))

    def test_one_without_its_keys_is_made_again(self):
        os.makedirs(self._store)
        PIL.Image.new('RGB', (128, 96)).save(
            self._thumbnailer._path_to_thumbpath(self._source), 'WEBP')
        with unittest.mock.patch.object(
                thumbnail_tools.Thumbnailer, '_create_thumbnail') as made:
            self._thumbnailer.thumbnail(self._source)
        made.assert_called_once()

    def test_both_are_deleted(self):
        self._thumbnailer.thumbnail(self._source)
        self._in(self._store, 'png').thumbnail(self._source)
        self.assertEqual(2, len(os.listdir(self._store)))
        self._thumbnailer.delete(self._source)
        self.assertEqual([], os.listdir(self._store))

    def test_a_png_follows_its_file(self):
        self._in(self._store, 'png').thumbnail(self._source)
        new = os.path.join(self.tmp_dir, 'new.jpg')
        self._thumbnailer.follow(self._source, new)
        self.assertEqual([self._thumbnailer._stored_paths(new)[1]],
                         [os.path.join(self._store, name)
                          for name in os.listdir(self._store)])

    def test_where_webp_cannot_keep_the_keys_it_stays_png(self):
        with unittest.mock.patch.object(thumbnail_tools, '_webp_keeps_xmp',
                                        return_value=False):
            thumbnailer = self._in(self._store, 'webp')
        thumbnailer.thumbnail(self._source)
        self.assertEqual('PNG', self._keys(
            thumbnailer._path_to_thumbpath(self._source))[0])
        self._reused(thumbnailer)

    def test_this_pillow_keeps_them(self):
        self.assertTrue(thumbnail_tools._webp_keeps_xmp())


class SharedFoldersTest(MComixTest):

    """The store every program shares has a folder for each size of
    thumbnail, as the specification names them: "normal" for 128
    pixels, "large" for 256, "x-large" for 512 and "xx-large" for 1024.
    MComix stored every size in "normal", where its file chooser put
    previews 256 pixels high on a screen of twice the scale, and any
    other size made the thumbnail stored there over again."""

    def setUp(self):
        super().setUp()
        self._source = os.path.join(self.tmp_dir, 'page.jpg')
        PIL.Image.new('RGB', (1200, 1800), (30, 60, 90)).save(self._source)
        self._root = os.path.dirname(constants.THUMBNAIL_PATH)

    def _shown(self, size, store_on_disk=True):
        """The thumbnail answered for <size>, and how often one was made
        for it."""
        thumbnailer = thumbnail_tools.Thumbnailer(
            store_on_disk=store_on_disk, size=(size, size))
        with unittest.mock.patch.object(
                thumbnail_tools.Thumbnailer, '_create_thumbnail_pixbuf',
                wraps=thumbnail_tools.Thumbnailer._create_thumbnail_pixbuf,
                autospec=True) as made:
            pixbuf = thumbnailer.thumbnail(self._source)
        return pixbuf, made.call_count

    def _stored(self, folder):
        """The largest side of the thumbnail stored in <folder>."""
        (name,) = os.listdir(os.path.join(self._root, folder))
        with PIL.Image.open(os.path.join(self._root, folder, name)) as stored:
            return max(stored.size)

    def test_each_size_is_stored_in_its_folder_at_the_folder_s_size(self):
        for asked, folder, size in ((80, 'normal', 128),
                                    (170, 'large', 256),
                                    (300, 'x-large', 512),
                                    (1000, 'xx-large', 1024)):
            with self.subTest(asked=asked):
                pixbuf, made = self._shown(asked)
                self.assertEqual(1, made)
                self.assertEqual(asked, pixbuf.get_height())
                self.assertEqual(size, self._stored(folder))

    def test_one_larger_than_every_folder_is_the_largest_s(self):
        pixbuf, _made = self._shown(1500)
        self.assertEqual(1024, pixbuf.get_height())
        self.assertEqual(1024, self._stored('xx-large'))

    def test_another_size_of_the_same_folder_is_not_made_again(self):
        self.assertEqual(1, self._shown(80)[1])
        self.assertEqual(0, self._shown(128)[1])
        self.assertEqual(0, self._shown(100)[1])
        self.assertEqual(['normal'], os.listdir(self._root))

    def test_what_another_program_stored_for_the_size_is_used(self):
        thumbnail_tools.Thumbnailer(
            dst_dir=os.path.join(self._root, 'large'), store_on_disk=True,
            size=(256, 256)).thumbnail(self._source)
        pixbuf, made = self._shown(200)
        self.assertEqual(0, made)
        self.assertEqual(200, pixbuf.get_height())

    def test_one_fitted_to_the_size_asked_is_still_upright(self):
        pixbuf, _made = self._shown(80)
        self.assertIs(True, getattr(pixbuf, image_tools.UPRIGHT, None))
        pixbuf, made = self._shown(80)
        self.assertEqual(0, made)
        self.assertIs(True, getattr(pixbuf, image_tools.UPRIGHT, None))

    def test_a_file_gone_takes_its_thumbnails_of_every_size(self):
        other = os.path.join(self.tmp_dir, 'other.jpg')
        shutil.copy(self._source, other)
        self._shown(80)
        self._shown(170)
        thumbnail_tools.Thumbnailer(store_on_disk=True,
                                    size=(80, 80)).thumbnail(other)
        os.remove(self._source)
        thumbnail_tools.forget_shared(self._source)
        self.assertEqual([], os.listdir(os.path.join(self._root, 'large')))
        self.assertEqual(
            [os.path.basename(thumbnail_tools.Thumbnailer(
                size=(80, 80))._path_to_thumbpath(other))],
            os.listdir(os.path.join(self._root, 'normal')))

    def test_a_file_still_there_keeps_them(self):
        """Another took its name, or the move did not happen."""
        self._shown(80)
        thumbnail_tools.forget_shared(self._source)
        self.assertEqual(128, self._stored('normal'))

    def test_one_not_stored_is_made_at_the_size_asked(self):
        with unittest.mock.patch.object(
                thumbnail_tools.image_tools, 'load_pixbuf_size',
                wraps=thumbnail_tools.image_tools.load_pixbuf_size) as load:
            pixbuf, _made = self._shown(80, store_on_disk=False)
        self.assertEqual(80, pixbuf.get_height())
        self.assertEqual((80, 80), load.call_args.args[1:])
        self.assertFalse(os.path.exists(self._root))


class ArchiveCoverOrientationTest(MComixTest):

    """The thumbnail of an archive is of its cover, and is turned the
    way that picture is shown - the Exif orientation of a file inside
    the archive, which nothing can read off the archive's path.

    The picture is 210 pixels wide and 297 high, and its Exif data turns
    it a quarter, so it is shown wider than it is high.
    """

    def setUp(self):
        super().setUp()
        self._archive = os.path.join(self.tmp_dir, 'turned.cbz')
        with zipfile.ZipFile(self._archive, 'w') as archive:
            archive.write(get_testfile_path(
                'images', 'landscape-exif-270-rotation.jpg'), '01.jpg')
        self._store = os.path.join(self.tmp_dir, 'thumbnails')

    def _shown(self):
        thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=self._store, store_on_disk=True, archive_support=True,
            size=(128, 128))
        pixbuf = thumbnailer.thumbnail(self._archive)
        self.assertIsNotNone(pixbuf)
        return image_tools.turned_as_shown(pixbuf, self._archive)

    def test_a_new_thumbnail_is_turned_as_its_cover_is(self):
        prefs['auto rotate from exif'] = True
        shown = self._shown()
        self.assertGreater(shown.get_width(), shown.get_height())

    def test_one_from_the_store_is_turned_as_well(self):
        """What is stored is upright, as other programs reading the
        store expect; what the cover's orientation was is stored with
        it."""
        prefs['auto rotate from exif'] = True
        self._shown()
        with PIL.Image.open(thumbnail_tools.Thumbnailer(
                dst_dir=self._store)._path_to_thumbpath(self._archive)) as stored:
            self.assertGreater(stored.size[0], stored.size[1])
        shown = self._shown()
        self.assertGreater(shown.get_width(), shown.get_height())

    def test_one_from_the_store_is_turned_back_where_exif_is_not_followed(self):
        prefs['auto rotate from exif'] = True
        self._shown()
        prefs['auto rotate from exif'] = False
        shown = self._shown()
        self.assertLess(shown.get_width(), shown.get_height())

    def test_it_is_left_as_it_is_where_exif_is_not_followed(self):
        prefs['auto rotate from exif'] = False
        shown = self._shown()
        self.assertLess(shown.get_width(), shown.get_height())

    def test_the_store_is_told_it_is_the_archive_s(self):
        """The URI, size and type written with it were those of the
        cover, extracted to a temporary file, so other programs, which
        check the URI, took it for a thumbnail of that file."""
        self._shown()
        with PIL.Image.open(thumbnail_tools.Thumbnailer(
                dst_dir=self._store)._path_to_thumbpath(self._archive)) as stored:
            self.assertEqual(Gio.File.new_for_path(self._archive).get_uri(),
                             stored.info['Thumb::URI'])
            self.assertEqual(str(os.stat(self._archive).st_size),
                             stored.info['Thumb::Size'])
            # GIO on Windows knows file types by the registry's names
            # and has no MIME type for .cbz: "application/x-ext-cbz".
            if sys.platform != 'win32':
                self.assertEqual('application/vnd.comicbook+zip',
                                 stored.info['Thumb::Mimetype'])
            self.assertEqual(('210', '297'),
                             (stored.info['Thumb::Image::Width'],
                              stored.info['Thumb::Image::Height']))

    def test_a_stored_cover_that_says_nothing_of_it_is_made_again(self):
        """A store only MComix writes to - the library's covers - holds
        thumbnails made before the orientation was kept; they are made
        again, or those covers would stay unturned for good."""
        prefs['auto rotate from exif'] = True
        self._shown()
        path = thumbnail_tools.Thumbnailer(
            dst_dir=self._store)._path_to_thumbpath(self._archive)
        with PIL.Image.open(path) as stored:
            info = PIL.PngImagePlugin.PngInfo()
            for key, value in stored.info.items():
                if isinstance(value, str) and 'MComix::' not in key:
                    info.add_text(key, value)
            stored.load()
            stored.save(path, 'PNG', pnginfo=info)
        thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=self._store, store_on_disk=True, archive_support=True,
            size=(128, 128), cover_orientation_required=True)
        shown = image_tools.turned_as_shown(
            thumbnailer.thumbnail(self._archive), self._archive)
        self.assertGreater(shown.get_width(), shown.get_height())
        with PIL.Image.open(path) as stored:
            self.assertIn('X-MComix::Orientation', stored.info)


class EncryptedArchiveThumbnailTest(MComixTest):

    """A thumbnail of an encrypted archive is made without asking for
    its password, and shows a lock.

    The library draws a cover for every book it holds, again whenever
    it draws them, and the file chooser previews whatever is selected:
    each of those asked for the password of an encrypted book, one
    dialog after another.
    """

    def setUp(self):
        super().setUp()
        self.asked = refuse_passwords(self)

    def _thumbnail(self, name, size=128):
        return thumbnail_tools.Thumbnailer(
            dst_dir=os.path.join(self.tmp_dir, 'thumbnails'),
            store_on_disk=True, archive_support=True,
            size=(size, size)).thumbnail(get_testfile_path('archives', name))

    def test_no_password_is_asked_for(self):
        for name in ('Encrypted.zip', 'Encrypted.rar', 'Encrypted.7z',
                     'EncryptedHeader.rar', 'EncryptedHeader.7z'):
            with self.subTest(name):
                self._thumbnail(name)
        self.assertEqual([], self.asked)

    def test_the_thumbnail_is_a_lock(self):
        for name in ('Encrypted.zip', 'Encrypted.rar', 'Encrypted.7z'):
            with self.subTest(name):
                self.assertIs(image_tools.locked_image_icon(128),
                              self._thumbnail(name))

    def test_the_lock_is_drawn_at_the_size_of_the_thumbnail(self):
        """It was drawn at 64 pixels whatever the size, and the library,
        whose covers are made at 500, scaled it up into a blur."""
        lock = self._thumbnail('Encrypted.zip', size=500)
        self.assertEqual((500, 500), (lock.get_width(), lock.get_height()))

    def test_the_lock_is_not_stored(self):
        """It stands for a thumbnail that could not be made; the store
        is for thumbnails."""
        self._thumbnail('Encrypted.zip')
        self.assertFalse(os.path.exists(os.path.join(self.tmp_dir,
                                                     'thumbnails')))


class ForeignThumbnailOrientationTest(MComixTest):

    """A thumbnail another program put in the shared store is not turned
    again.

    GNOME's and KDE's thumbnailers store a picture turned upright by its
    Exif orientation already; MComix stores it as it is in the file, and
    turns it when it draws it.  Turning one of theirs by the picture's
    Exif turned it past upright.
    """

    def setUp(self):
        super().setUp()
        prefs['auto rotate from exif'] = True
        self._store = os.path.join(self.tmp_dir, 'thumbnails')
        self._source = os.path.join(self.tmp_dir, 'turned.jpg')
        # 210 wide and 297 high in the file, shown the other way round.
        shutil.copy(get_testfile_path(
            'images', 'landscape-exif-270-rotation.jpg'), self._source)
        self._thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=self._store, store_on_disk=True, size=(128, 128))

    def _stored(self, software, size=(128, 91)):
        """Put a thumbnail of the source of <size> in the store, as
        <software> writes one; upright unless <size> says otherwise."""
        path = self._thumbnailer._path_to_thumbpath(self._source)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        info = PIL.PngImagePlugin.PngInfo()
        info.add_text('Thumb::MTime', str(int(os.stat(self._source).st_mtime)))
        info.add_text('Software', software)
        PIL.Image.new('RGB', size).save(path, 'PNG', pnginfo=info)

    def _shown(self):
        pixbuf = self._thumbnailer.thumbnail(self._source)
        return image_tools.turned_as_shown(pixbuf, self._source)

    def test_one_another_program_wrote_is_left_as_it_is(self):
        self._stored('GNOME::ThumbnailFactory')
        shown = self._shown()
        self.assertEqual((128, 91), (shown.get_width(), shown.get_height()))

    def test_one_an_older_mcomix_wrote_is_turned(self):
        """An older MComix stored the picture as it is in the file."""
        self._stored('MComix 3.1.0', size=(91, 128))
        shown = self._shown()
        self.assertEqual((128, 91), (shown.get_width(), shown.get_height()))

    def test_mcomix_stores_its_own_upright(self):
        """As GNOME's and KDE's thumbnailers do, and as a file manager
        reading the store shows them: stored as the picture is in the
        file, a turned photograph lay on its side there."""
        path = self._thumbnailer._path_to_thumbpath(self._source)
        self._shown()
        with PIL.Image.open(path) as stored:
            self.assertGreater(stored.size[0], stored.size[1])
        shown = self._shown()
        self.assertGreater(shown.get_width(), shown.get_height())

    def test_an_upright_one_is_turned_back_where_exif_is_not_followed(self):
        self._stored('GNOME::ThumbnailFactory')
        prefs['auto rotate from exif'] = False
        shown = self._shown()
        self.assertEqual((91, 128), (shown.get_width(), shown.get_height()))

    def test_a_small_turned_picture_s_thumbnail_is_reused(self):
        """A picture smaller than the box is stored at its own size, and
        stored upright a quarter-turned one is that size the other way
        round; compared with its size as in the file, the thumbnail
        looked stale and was made again on every look."""
        small = os.path.join(self.tmp_dir, 'small.jpg')
        exif = PIL.Image.Exif()
        exif[274] = 6
        PIL.Image.new('RGB', (60, 90)).save(small, exif=exif)
        self._thumbnailer.thumbnail(small)
        with unittest.mock.patch.object(
                self._thumbnailer, '_create_thumbnail',
                wraps=self._thumbnailer._create_thumbnail) as made:
            pixbuf = self._thumbnailer.thumbnail(small)
        self.assertFalse(made.called, 'the stored thumbnail was not reused')
        self.assertEqual((90, 60), (pixbuf.get_width(), pixbuf.get_height()))


class SizedThumbnailTest(MComixTest):

    """A thumbnail kept as it was drawn: at the size shown, as the bytes
    of its pixels.  A library cover is stored 500 pixels high and drawn
    125 high, and every cover in view was decoded whole and scaled down
    each time the program started."""

    MADE_FOR = (40, 60, 1)

    def setUp(self):
        super().setUp()
        self._store = os.path.join(self.tmp_dir, 'thumbnails')
        self._thumbnailer = thumbnail_tools.Thumbnailer(
            dst_dir=self._store, store_on_disk=True, size=(128, 128))
        self._source = os.path.join(self.tmp_dir, 'source.png')
        shutil.copy(get_testfile_path('images', 'red.png'), self._source)
        self._thumbnail = self._thumbnailer.thumbnail(self._source)
        self._drawn = image_tools.fit_in_rectangle(
            self._thumbnail, 40, 60, scale_up=True)
        self._kept = self._thumbnailer._path_to_sizedpath(self._source)

    def _keep(self, thumbnail=None):
        self._thumbnailer.keep_sized(self._source, self._drawn,
                                     self.MADE_FOR,
                                     thumbnail or self._thumbnail)

    def _sized(self, made_for=MADE_FOR):
        return self._thumbnailer.sized(self._source, made_for)

    def test_none_is_kept_until_one_is(self):
        self.assertIsNone(self._sized())

    def test_what_was_kept_is_what_comes_back(self):
        self._keep()
        kept = self._sized()
        self.assertEqual(
            (self._drawn.get_width(), self._drawn.get_height(),
             self._drawn.get_has_alpha(), self._drawn.get_rowstride()),
            (kept.get_width(), kept.get_height(),
             kept.get_has_alpha(), kept.get_rowstride()))
        self.assertEqual(self._drawn.get_pixels(), kept.get_pixels())

    def test_none_is_kept_of_one_drawn_as_large_as_it_is_stored(self):
        # Kept as raw pixels it would weigh ten times the stored picture,
        # and drawing it costs no scaling; one kept before at a smaller
        # size goes.
        self._keep()
        self.assertTrue(os.path.exists(self._kept))
        self._drawn = self._thumbnail.copy()
        self._keep()
        self.assertFalse(os.path.exists(self._kept))
        self.assertIsNone(self._sized())

    def test_one_with_transparency_comes_back_with_it(self):
        self._drawn = self._drawn.add_alpha(False, 0, 0, 0)
        self._keep()
        kept = self._sized()
        self.assertTrue(kept.get_has_alpha())
        self.assertEqual(self._drawn.get_pixels(), kept.get_pixels())

    def test_it_comes_back_without_the_thumbnail_being_opened(self):
        self._keep()
        with unittest.mock.patch.object(
                thumbnail_tools.Image, 'open',
                side_effect=AssertionError('decoded')) as opened:
            self.assertIsNotNone(self._sized())
        opened.assert_not_called()

    def test_one_drawn_from_a_thumbnail_read_back_is_kept_too(self):
        """Not only from the one just made: at the next start every
        thumbnail is read from the store."""
        with unittest.mock.patch.object(
                self._thumbnailer, '_create_thumbnail') as made:
            again = self._thumbnailer.thumbnail(self._source)
        made.assert_not_called()
        self._keep(again)
        self.assertIsNotNone(self._sized())

    def test_it_is_not_one_of_the_thumbnails(self):
        """The store holds picture files, one per source, and is listed
        as that."""
        self._keep()
        self.assertTrue(os.path.isfile(self._kept))
        self.assertEqual(
            [os.path.basename(
                self._thumbnailer._path_to_thumbpath(self._source))],
            os.listdir(self._store))

    def test_it_is_not_answered_for_anything_else_it_could_be_made_for(self):
        self._keep()
        for other in ((41, 60, 1), (40, 60, 2), (40, 60), (40, 60, 1, 0)):
            with self.subTest(made_for=other):
                self.assertIsNone(self._sized(other))

    def test_a_changed_source_makes_it_stale(self):
        self._keep()
        later = os.stat(self._source).st_mtime + 10
        os.utime(self._source, (later, later))
        self.assertIsNone(self._sized())

    def test_a_source_that_is_gone_does_not(self):
        """As for the thumbnail itself, which is shown for a file on a
        drive that is not there."""
        self._keep()
        os.remove(self._source)
        self.assertIsNotNone(self._sized())

    def test_another_thumbnail_in_its_place_makes_it_stale(self):
        """Of the same source and with the same modification time: the
        library's cover of a book for which another page was chosen."""
        self._keep()
        stored = self._thumbnailer._path_to_thumbpath(self._source)
        stat = os.stat(stored)
        os.utime(stored, ns=(stat.st_atime_ns,
                             stat.st_mtime_ns + 2_000_000_000))
        self.assertIsNone(self._sized())

    def test_a_thumbnail_that_is_gone_makes_it_stale(self):
        self._keep()
        os.remove(self._thumbnailer._path_to_thumbpath(self._source))
        self.assertIsNone(self._sized())

    def test_it_is_not_kept_of_a_thumbnail_that_went_meanwhile(self):
        """delete() removes the thumbnail and then what was kept of it;
        one kept between the two would be left for good."""
        os.remove(self._thumbnailer._path_to_thumbpath(self._source))
        self._keep()
        self.assertFalse(os.path.exists(self._kept))
        self.assertEqual([], os.listdir(os.path.dirname(self._kept)))

    def test_it_is_not_kept_of_a_thumbnail_that_is_not_stored(self):
        unstored = thumbnail_tools.Thumbnailer(
            dst_dir=self._store, store_on_disk=False, size=(128, 128))
        other = os.path.join(self.tmp_dir, 'other.png')
        shutil.copy(self._source, other)
        unstored.keep_sized(other, self._drawn, self.MADE_FOR,
                            unstored.thumbnail(other))
        self.assertFalse(os.path.exists(
            self._thumbnailer._path_to_sizedpath(other)))

    def test_it_is_deleted_with_the_thumbnail(self):
        self._keep()
        self._thumbnailer.delete(self._source)
        self.assertFalse(os.path.exists(self._kept))

    def test_it_follows_the_thumbnail(self):
        self._keep()
        moved = os.path.join(self.tmp_dir, 'moved.png')
        shutil.move(self._source, moved)
        self._thumbnailer.follow(self._source, moved)
        self.assertFalse(os.path.exists(self._kept))
        kept = self._thumbnailer.sized(moved, self.MADE_FOR)
        self.assertIsNotNone(kept)
        self.assertEqual(self._drawn.get_pixels(), kept.get_pixels())

    def test_one_cut_short_is_not_used(self):
        self._keep()
        with open(self._kept, 'rb') as file:
            whole = file.read()
        for length in (0, 10, len(whole) // 2, len(whole) - 1):
            with self.subTest(length=length):
                with open(self._kept, 'wb') as file:
                    file.write(whole[:length])
                self.assertIsNone(self._sized())

    def test_a_file_that_is_something_else_is_not_used(self):
        self._keep()
        with open(self._kept, 'rb') as file:
            magic, numbers, pixels = file.read().split(b'\n', 2)
        for content in (b'\x89PNG\r\n\x1a\n' + pixels,
                        magic + b'\nfour words not numbers\n' + pixels,
                        magic + b'\n1 2 3\n' + pixels,
                        magic + b'\n-' + numbers + b'\n' + pixels):
            with self.subTest(content=content[:40]):
                with open(self._kept, 'wb') as file:
                    file.write(content)
                self.assertIsNone(self._sized())

    def test_a_thumbnailer_told_to_make_everything_anew_does_not_use_it(self):
        self._keep()
        anew = thumbnail_tools.Thumbnailer(
            dst_dir=self._store, store_on_disk=True, size=(128, 128),
            force_recreation=True)
        self.assertIsNone(anew.sized(self._source, self.MADE_FOR))

    def test_a_store_that_cannot_be_written_keeps_nothing_and_says_nothing(self):
        with unittest.mock.patch.object(thumbnail_tools.tempfile, 'mkstemp',
                                        side_effect=OSError('read-only')):
            self._keep()
        self.assertIsNone(self._sized())

    def test_nothing_is_left_behind_where_it_cannot_be_put_in_place(self):
        with unittest.mock.patch.object(thumbnail_tools.os, 'replace',
                                        side_effect=OSError('refused')):
            self._keep()
        self.assertEqual([], os.listdir(os.path.dirname(self._kept)))

# vim: expandtab:sw=4:ts=4
