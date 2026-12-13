import binascii
import gc
import os
import math
import shutil
import struct
import tempfile
import unittest
import unittest.mock
import weakref

from gi.repository import Gdk, GdkPixbuf, GLib

from collections import namedtuple
from PIL import Image, ImageChops, ImageDraw
from io import BytesIO
from difflib import unified_diff

from . import MComixTest, get_testfile_path, pixel, solid_pixbuf

from mcomix import constants
from mcomix import image_tools
from mcomix import preferences
from mcomix.preferences import prefs


_IMAGE_MODES = (
    # Can be
    # saved    GDK     PIL
    # to PNG?  mode    mode
    (True, 'RGB', '1'),  # (1-bit pixels, black and white, stored with one pixel per byte)
    (True, 'RGB', 'L'),  # (8-bit pixels, black and white)
    (True, 'RGBA', 'LA'),  # (8-bit pixels, black and white with alpha)
    (True, 'RGBA', 'P'),  # (8-bit pixels, mapped to any other mode using a color palette)
    (True, 'RGB', 'RGB'),  # (3x8-bit pixels, true color)
    (True, 'RGBA', 'RGBA'),  # (4x8-bit pixels, true color with transparency mask)
    (False, 'RGB', 'RGBX'),  # (4x8-bit pixels, true color with padding)
    (False, 'RGB', 'CMYK'),  # (4x8-bit pixels, color separation)
    (False, 'RGB', 'YCbCr'),  # (3x8-bit pixels, color video format)
    (False, 'RGB', 'HSV'),  # (3x8-bit pixels, Hue, Saturation, Value color space)
    (False, 'RGB', 'I'),  # (32-bit signed integer pixels)
    (False, 'RGB', 'F'),  # (32-bit floating point pixels)
)

_TestImage = namedtuple('TestImage', 'name format size mode has_alpha rotation')

_TEST_IMAGES = (
    _TestImage('01-JPG-Indexed.jpg', 'JPEG', (1,   1), 'L', False, 0),
    _TestImage('02-JPG-RGB.jpg', 'JPEG', (1,   1), 'RGB', False, 0),
    _TestImage('03-PNG-RGB.png', 'PNG', (1,   1), 'RGB', False, 0),
    _TestImage('04-PNG-Indexed.png', 'PNG', (1,   1), 'P', False, 0),
    _TestImage('05-PNG-RGBA.png', 'PNG', (1,   1), 'RGBA', True, 0),
    _TestImage('animated.gif', 'GIF', (210, 210), 'RGBA', True, 0),
    _TestImage('blue.png', 'PNG', (100, 100), 'RGB', False, 0),
    _TestImage('checkerboard.png', 'PNG', (128, 128), 'RGBA', True, 0),
    _TestImage('landscape-exif-270-rotation.jpg', 'JPEG', (210, 297), 'L', False, 270),
    _TestImage('landscape-exif-270-rotation.png', 'PNG', (210, 297), 'LA', True, 270),
    _TestImage('landscape-no-exif.jpg', 'JPEG', (297, 210), 'L', False, 0),
    _TestImage('landscape-no-exif.png', 'PNG', (297, 210), 'LA', True, 0),
    _TestImage('pattern.jpg', 'JPEG', (200, 100), 'RGB', False, 0),
    _TestImage('pattern-opaque-rgba.png', 'PNG', (200, 100), 'RGBA', True, 0),
    _TestImage('pattern-opaque-rgb.png', 'PNG', (200, 100), 'RGB', False, 0),
    _TestImage('pattern-transparent-rgba.png', 'PNG', (200, 100), 'RGBA', True, 0),
    _TestImage('portrait-exif-180-rotation.jpg', 'JPEG', (210, 297), 'L', False, 180),
    _TestImage('portrait-exif-180-rotation.png', 'PNG', (210, 297), 'LA', True, 180),
    _TestImage('portrait-no-exif.jpg', 'JPEG', (210, 297), 'L', False, 0),
    _TestImage('portrait-no-exif.png', 'PNG', (210, 297), 'LA', True, 0),
    _TestImage('red.png', 'PNG', (100, 100), 'RGB', False, 0),
    _TestImage('transparent.png', 'PNG', (200, 150), 'RGBA', True, 0),
    _TestImage('transparent-indexed.png', 'PNG', (200, 150), 'P', True, 0),
)

_TEST_IMAGE_BY_NAME = {im.name: im for im in _TEST_IMAGES}

#: The test images carrying Exif rotation, and their unrotated counterparts.
_ROTATED_TEST_IMAGES = (
    # JPEG.
    'landscape-exif-270-rotation.jpg',
    'landscape-no-exif.jpg',
    'portrait-exif-180-rotation.jpg',
    'portrait-no-exif.jpg',
    # PNG.
    'landscape-exif-270-rotation.png',
    'landscape-no-exif.png',
    'portrait-exif-180-rotation.png',
    'portrait-no-exif.png',
)


def get_test_image(name):
    return _TEST_IMAGE_BY_NAME[name]


def get_image_path(basename):
    return get_testfile_path('images', basename)


# Example output:
#
#              ____ data in hexadecimal format, '*' indicate repeated content
#             v
#
# 0001800: ffffffff ffffffff ffffffff ffffffff ffffffff ffffffff ffffffff ffffffff
# 0000080: *
# 0001880: cbcbcbff 232323ff ffffffff ffffffff 717171ff 0e0e0eff 666666ff ffffffff
#
#    ^____ data address, or size of repeated content
#
def xhexdump(data, group_size=4):
    addr, size = 0, 0
    io = BytesIO(data)
    chunk_size = group_size * 8
    prev_addr, prev_hex = (0, '')

    def format_line(addr, hex):
        return '%07x: %s' % (addr, hex)

    while True:
        chunk = io.read(chunk_size)
        if not chunk:
            if addr > (prev_addr + chunk_size):
                yield format_line(addr - prev_addr, '*')
            break
        size += len(chunk)
        chunk = binascii.hexlify(chunk).decode('ascii')
        hex = []
        for s in range(0, chunk_size * 2, group_size * 2):
            hex.append(chunk[s:s+(group_size*2)])
        hex = ' '.join(hex)
        if hex != prev_hex:
            if addr > (prev_addr + chunk_size):
                yield format_line(addr - prev_addr, '*')
            yield format_line(addr, hex)
            prev_addr, prev_hex = addr, hex
        addr += chunk_size
    if size != prev_addr:
        yield '%07x' % size


def hexdump(data, group_size=4):
    return list(xhexdump(data, group_size=group_size))


#: Ghostscript's copy of the Adobe RGB (1998) profile, where it is installed.
_ADOBE_RGB_PROFILE = '/usr/share/ghostscript/iccprofiles/a98.icc'
#: Ghostscript's default CMYK profile, where it is installed.
_CMYK_PROFILE = '/usr/share/ghostscript/iccprofiles/default_cmyk.icc'


class ImageToolsTest(MComixTest):

    def assertImagesEqual(self, im1, im2, max_diff=20, compare_content=True):
        def fail(diff_type, diff_fmt, *args):
            self.fail('Images are not equal, result %s differs: %s'
                      % (diff_type, diff_fmt % args))

        def info(im):
            if isinstance(im, GdkPixbuf.Pixbuf):
                width, stride = im.get_width(), im.get_rowstride()
                line_size = width * im.get_n_channels()
                if stride == line_size:
                    pixels = im.get_pixels()
                else:
                    assert stride > line_size
                    io = BytesIO(im.get_pixels())
                    pixels = b''
                    while True:
                        line = io.read(line_size)
                        if not line:
                            break
                        pixels += line
                        leftover = io.read(stride - line_size)
                        if not leftover:
                            break
                        assert len(leftover) == (stride - line_size)
                mode = 'RGBA' if im.get_has_alpha() else 'RGB'
                return mode, (im.get_width(), im.get_height()), pixels
            if isinstance(im, Image.Image):
                return im.mode, im.size, im.tobytes()
            raise ValueError('unsupported class %s' % type(im))
        mode1, size1, pixels1 = info(im1)
        mode2, size2, pixels2 = info(im2)
        if mode1 != mode2:
            fail('mode', '%s instead of %s', mode1, mode2)
        if size1 != size2:
            fail('size', '%s instead of %s', size1, size2)
        if not compare_content:
            return
        assert mode1 in ('RGB', 'RGBA')
        group_size = 3 if 'RGB' == mode1 else 4
        hex1 = hexdump(pixels1, group_size=group_size)
        hex2 = hexdump(pixels2, group_size=group_size)
        diff = unified_diff(hex1, hex2, fromfile='result', tofile='expected', lineterm='')
        diff_lines = []
        for line in diff:
            if len(diff_lines) > max_diff:
                diff_lines.append('[...] diff truncated, change max_diff to increase limit.')
                break
            diff_lines.append(line)
        if diff_lines:
            fail('content', '\n%s\n', '\n'.join(diff_lines))

    def test_temporary_directory_outlives_a_test(self):
        # GTK4 decodes at a size through glycin, which unpacks into the
        # directory GLib pinned the first time anything asked it for one;
        # GLib caches that answer and never reads the environment again.
        # Point the environment at a directory that is already gone, the
        # way tearDown() leaves the one setUp() made, and the decode still
        # has to work - otherwise every sized load from the second test
        # onwards fails and load_pixbuf_size() quietly answers from PIL.
        gone = tempfile.mkdtemp()
        shutil.rmtree(gone)
        os.environ['TMPDIR'] = os.environ['TEMP'] = os.environ['TMP'] = gone
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(
            get_image_path('blue.png'), 50, 50)
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()), (50, 50))

    def test_load_pixbuf_basic(self):
        for image in _TEST_IMAGES:
            image_path = get_image_path(image.name)
            expected_mode = 'RGBA' if image.has_alpha else 'RGB'
            im = Image.open(image_path).convert(expected_mode)
            pixbuf = image_tools.load_pixbuf(image_path)
            with self.subTest(image=image.name):
                self.assertImagesEqual(pixbuf, im,
                                       compare_content=image.format != 'JPEG')

    def test_load_pixbuf_falls_back_to_pil(self):
        # load_pixbuf() no longer asks which loader to prefer, so a format
        # gdk-pixbuf has no loader for has to come back from PIL by way of
        # gdk-pixbuf failing on it first.
        path = os.path.join(self.tmp_dir, 'image.pcx')
        Image.new('RGB', (17, 11), (10, 20, 30)).save(path, 'PCX')
        pixbuf = image_tools.load_pixbuf(path)
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()), (17, 11))

    def test_load_pixbuf_modes(self):
        tmp_file = tempfile.NamedTemporaryFile(prefix='image.',
                                               suffix='.png', delete=False)
        tmp_file.close()
        base_im = Image.open(get_image_path('transparent.png'))
        for supported, expected_pixbuf_mode, mode in _IMAGE_MODES:
            if not supported:
                continue
            input_im = base_im.convert(mode)
            input_im.save(tmp_file.name)
            pixbuf = image_tools.load_pixbuf(tmp_file.name)
            expected_im = input_im.convert(expected_pixbuf_mode)
            with self.subTest(mode=mode):
                self.assertImagesEqual(pixbuf, expected_im)

    def test_load_pixbuf_invalid(self):
        self.assertRaises(IOError, image_tools.load_pixbuf, os.devnull)

    def test_load_pixbuf_size_basic(self):
        # Same as test_load_pixbuf_basic:
        # load bunch of images at their
        # normal resolution.
        prefs['checkered bg for transparent images'] = False
        for image in _TEST_IMAGES:
            if image.name in (
                'transparent.png',
                'transparent-indexed.png',
            ):
                # Avoid complex transparent image, since PIL
                # and GdkPixbuf may yield different results.
                continue
            image_path = get_image_path(image.name)
            expected_mode = 'RGBA' if image.has_alpha else 'RGB'
            expected = Image.open(image_path).convert(expected_mode)
            if image.has_alpha:
                background = Image.new('RGBA', image.size, color='white')
                expected = Image.alpha_composite(background, expected)
            result = image_tools.load_pixbuf_size(image_path,
                                                  image.size[0],
                                                  image.size[1])
            with self.subTest(image=image.name):
                self.assertImagesEqual(result, expected,
                                       compare_content=image.format != 'JPEG')

    def test_load_pixbuf_size_dimensions(self):
        # Use both:
        # - a format with support for resizing at the decoding stage: JPEG
        # - a format that does not support resizing at the decoding stage: PNG
        for name in (
            'pattern.jpg',
            'pattern-opaque-rgba.png',
        ):
            image = get_test_image(name)
            image_path = get_image_path(image.name)
            # Check image is unchanged if smaller than target dimensions.
            target_size = 2 * image.size[0], 2 * image.size[1]
            expected = image_tools.load_pixbuf_size(image_path, *image.size)
            result = image_tools.load_pixbuf_size(image_path, *target_size)
            with self.subTest(name=name, target_size=target_size):
                self.assertImagesEqual(result, expected)
            # Check image is scaled down if bigger than target dimensions,
            # and that aspect ratio is kept.
            target_size = image.size[0], image.size[1] // 2
            result = image_tools.load_pixbuf_size(image_path,
                                                  *target_size)
            with self.subTest(name=name, target_size=target_size):
                self.assertEqual((result.get_width(), result.get_height()),
                                 (image.size[0] // 2, image.size[1] // 2))

    def test_load_pixbuf_size_of_nothing(self):
        # A widget that has not been given its size yet asks for a box
        # with a zero side.  gdk-pixbuf refuses that scale and PIL then
        # divides by it, so this used to raise ZeroDivisionError.
        path = get_image_path('pattern.jpg')  # 200x100
        for (width, height), expected in (((0, 0), (1, 1)),
                                          ((0, 50), (1, 1)),
                                          ((50, 0), (2, 1))):
            # A zero side asks for one pixel, and the ratio is kept, so
            # 50x0 of a 2:1 image is two pixels by one.
            pixbuf = image_tools.load_pixbuf_size(path, width, height)
            self.assertEqual((pixbuf.get_width(), pixbuf.get_height()),
                             expected,
                             'load_pixbuf_size(%d, %d)' % (width, height))

    def test_load_pixbuf_size_invalid(self):
        self.assertRaises(IOError, image_tools.load_pixbuf_size,
                          os.devnull, 50, 50)

    def test_a_jpeg_is_scaled_by_pil(self):
        """PIL's draft() decodes a JPEG at a fraction of its size, and
        where gdk-pixbuf's loaders are sandboxed it is several times
        faster: a thumbnail of a 1200x1800 page took 0.8 ms against
        9-11 ms."""
        real = GdkPixbuf.Pixbuf.new_from_file_at_size
        with unittest.mock.patch.object(GdkPixbuf.Pixbuf,
                                        'new_from_file_at_size',
                                        wraps=real) as by_gdk_pixbuf:
            pixbuf = image_tools.load_pixbuf_size(
                get_image_path('landscape-no-exif.jpg'), 64, 64)
        self.assertEqual(64, pixbuf.get_width())
        by_gdk_pixbuf.assert_not_called()

    def test_a_png_is_still_scaled_by_gdk_pixbuf(self):
        """draft() does nothing for a PNG, so PIL would decode all of it."""
        real = GdkPixbuf.Pixbuf.new_from_file_at_size
        with unittest.mock.patch.object(GdkPixbuf.Pixbuf,
                                        'new_from_file_at_size',
                                        wraps=real) as by_gdk_pixbuf:
            image_tools.load_pixbuf_size(
                get_image_path('landscape-no-exif.png'), 64, 64)
        by_gdk_pixbuf.assert_called_once()

    def test_a_scaled_jpeg_keeps_its_exif_orientation(self):
        """Scaling what draft() left makes a new pixbuf, which would
        otherwise say nothing of the orientation gdk-pixbuf reports."""
        pixbuf = image_tools.load_pixbuf_size(
            get_image_path('landscape-exif-270-rotation.jpg'), 64, 64)
        self.assertEqual(270, image_tools.get_implied_rotation(pixbuf))

    def _adobe_rgb_red(self, size):
        """A JPEG of <size> pixels a side, all of one red stored in Adobe
        RGB with the profile embedded; its path, and that red in sRGB."""
        from PIL import ImageCms
        with open(_ADOBE_RGB_PROFILE, 'rb') as fp:
            profile = fp.read()
        path = os.path.join(self.tmp_dir, 'adobe-rgb.jpg')
        Image.new('RGB', (size, size), (200, 30, 30)).save(
            path, quality=98, icc_profile=profile)
        expected = ImageCms.profileToProfile(
            Image.new('RGB', (1, 1), (200, 30, 30)), BytesIO(profile),
            ImageCms.createProfile('sRGB')).getpixel((0, 0))
        return path, expected

    def _assert_first_pixel_is(self, pixbuf, expected):
        """<pixbuf>'s first pixel is <expected>, give or take 3 a
        channel."""
        red = tuple(pixbuf.get_pixels()[:3])
        for got, want in zip(red, expected):
            self.assertAlmostEqual(got, want, delta=3, msg=(red, expected))

    @unittest.skipUnless(os.path.isfile(_ADOBE_RGB_PROFILE),
                         'needs an Adobe RGB colour profile')
    def test_a_scaled_jpeg_with_a_colour_profile_comes_out_in_srgb(self):
        """glycin converts a picture with an embedded profile into
        sRGB, so a page read through gdk-pixbuf is shown converted;
        read through PIL, the thumbnail of the same page showed the
        stored numbers, and an Adobe RGB red came out duller."""
        path, expected = self._adobe_rgb_red(64)

        pixbuf = image_tools.load_pixbuf_size(path, 32, 32)

        self._assert_first_pixel_is(pixbuf, expected)

    @unittest.skipUnless(os.path.isfile(_ADOBE_RGB_PROFILE),
                         'needs an Adobe RGB colour profile')
    def test_a_page_pil_reads_in_gdk_pixbufs_place_comes_out_in_srgb(self):
        """A page gdk-pixbuf will not read is read by PIL, which hands
        over the stored numbers where glycin would have converted them;
        the same page would then look different depending on which of
        the two read it."""
        path, expected = self._adobe_rgb_red(8)
        with open(path, 'rb') as fp:
            data = fp.read()

        def refuse(*args):
            raise GLib.Error('refused')

        with unittest.mock.patch.object(GdkPixbuf.Pixbuf, 'new_from_file',
                                        refuse), \
                unittest.mock.patch.object(GdkPixbuf, 'PixbufLoader',
                                           unittest.mock.Mock(
                                               side_effect=GLib.Error('no'))):
            for pixbuf in (image_tools.load_pixbuf(path),
                           image_tools.load_pixbuf_data(data)):
                self._assert_first_pixel_is(pixbuf, expected)

    # Expose a rounding error bug in load_pixbuf_size.
    def test_load_pixbuf_rounding_error(self):
        image_size = (2063, 3131)
        target_size = (500, 500)
        expected_size = (329, 500)
        tmp_file = tempfile.NamedTemporaryFile(prefix='image.',
                                               suffix='.png', delete=False)
        tmp_file.close()
        im = Image.new('RGB', image_size)
        im.save(tmp_file.name)
        pixbuf = image_tools.load_pixbuf_size(tmp_file.name, *target_size)
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()), expected_size)

    def test_convert_rgba_to_rgba8int(self):
        # What GdkPixbuf.Pixbuf.fill() takes, from the Gdk.RGBA
        # components the background colour preference holds.
        for colour, expected in (
                ([0.0, 0.0, 0.0, 1.0], 0x000000FF),
                ([1.0, 1.0, 1.0, 1.0], 0xFFFFFFFF),
                ([1.0, 0.0, 0.0, 1.0], 0xFF0000FF),
                ([0.0, 1.0, 0.0, 0.0], 0x00FF0000),
                # The default grey, which is what 5000 >> 8 gave
                # when these were 16-bit components.
                (preferences.DEFAULT_BG_COLOUR, 0x131313FF),
                # Short of an alpha, and out of range.
                ([0.0, 0.0, 1.0], 0x0000FFFF),
                ([-1.0, 2.0, 0.5, 1.0], 0x00FF80FF),
        ):
            self.assertEqual(image_tools.convert_rgba_to_rgba8int(colour),
                             expected,
                             'convert_rgba_to_rgba8int(%r)' % (colour,))

    def test_the_lens_can_fill_its_canvas_with_the_background_colour(self):
        # The colour preferences became Gdk.RGBA components, and this is
        # the one place still reading them as 16-bit integers: the lens
        # raised TypeError on every use.
        pixbuf = solid_pixbuf(2, 2, image_tools.convert_rgba_to_rgba8int(
            prefs['bg colour']), has_alpha=True)
        self.assertEqual(pixbuf.get_pixels()[:4], bytes((0x13, 0x13, 0x13, 0xFF)))

    def test_pixbuf_to_pil(self):
        for image in (
            'transparent.png',
            'transparent-indexed.png',
            'pattern-opaque-rgb.png',
            'pattern-opaque-rgba.png',
            'pattern-transparent-rgba.png',
        ):
            pixbuf = image_tools.load_pixbuf(get_image_path(image))
            im = image_tools.pixbuf_to_pil(pixbuf)
            with self.subTest(image=image):
                self.assertImagesEqual(im, pixbuf)

    def test_a_page_cut_out_of_a_wider_one_converts(self):
        """A page with its borders cut off shares the whole page's
        pixels and their rowstride, and its last row ends where the
        page does, short of a whole stride.  Pillow asks for every row
        in full: a transparent page cropped so raised "buffer is not
        large enough" while being scaled, and nothing was drawn."""
        for alpha in (True, False):
            with self.subTest(alpha=alpha):
                whole = solid_pixbuf(10, 6, 0x336699ff, has_alpha=alpha)
                part = whole.new_subpixbuf(2, 1, 5, 4)
                self.assertLess(len(part.get_pixels()),
                                part.get_rowstride() * part.get_height())
                im = image_tools.pixbuf_to_pil(part)
                self.assertEqual((5, 4), im.size)
                self.assertImagesEqual(im, part)

    def test_pil_to_pixbuf(self):
        base_im = Image.open(get_image_path('transparent.png'))
        for _, expected_pixbuf_mode, mode in _IMAGE_MODES:
            input_im = base_im.convert(mode)
            pixbuf = image_tools.pil_to_pixbuf(input_im)
            expected_im = input_im.convert(expected_pixbuf_mode)
            with self.subTest(mode=mode):
                self.assertImagesEqual(pixbuf, expected_im)
        # TODO: test keep_orientation

    def _check_image_info(self, path, expected, description):
        image_format, dimensions = image_tools.get_image_info(path)
        result = (image_format,) + tuple(dimensions)
        msg = (
            'get_image_info(%s) failed; '
            'result differs: %s:%dx%d instead of %s:%dx%d'
            % ((description,) + result + expected)
        )
        self.assertEqual(result, expected, msg=msg)

    def test_get_image_info(self):
        for image in _TEST_IMAGES:
            self._check_image_info(get_image_path(image.name),
                                   (image.format,) + image.size,
                                   '"%s"' % image.name)

    def test_get_image_info_invalid(self):
        self._check_image_info(os.devnull, ('Unknown filetype', 0, 0),
                               'invalid image')

    def test_a_picture_too_large_for_pil_is_an_unknown_one(self):
        """Pillow refuses a picture of more than twice
        Image.MAX_IMAGE_PIXELS with DecompressionBombError, which is not
        the IOError that was caught, so a picture gdk-pixbuf cannot name
        raised out of the size a page is laid out at."""
        path = get_image_path('blue.png')

        def unknown(*args):
            raise GLib.Error('not a format gdk-pixbuf knows')

        with unittest.mock.patch.object(GdkPixbuf.Pixbuf, 'get_file_info',
                                        unknown), \
                unittest.mock.patch.object(Image, 'MAX_IMAGE_PIXELS', 10):
            self.assertEqual(('Unknown filetype', (0, 0)),
                             image_tools.get_image_info(path))
            self.assertEqual((0, 0), image_tools.get_image_size(path))

    def test_get_implied_rotation(self):
        for name in _ROTATED_TEST_IMAGES:
            image = get_test_image(name)
            pixbuf = image_tools.load_pixbuf(get_image_path(name))
            rotation = image_tools.get_implied_rotation(pixbuf)
            self.assertEqual(rotation, image.rotation,
                             msg='get_implied_rotation(%s) failed: %u instead of %u'
                             % (image, rotation, image.rotation))

    def test_the_orientation_of_gdk_pixbufs_own_loader_counts(self):
        """gdk-pixbuf's loaders, which a tree without glycin uses (the
        Windows build), give the Exif orientation as an option of the
        pixbuf, where PIL's is noted on it; a pixbuf made from it, as by
        scaling, has no options and keeps the orientation noted."""
        pixbuf = solid_pixbuf(4, 2, 0xffffffff)
        self.assertIsNone(image_tools.exif_orientation(pixbuf))
        self.assertTrue(pixbuf.set_option('orientation', '6'))
        self.assertEqual('6', image_tools.exif_orientation(pixbuf))
        self.assertEqual(90, image_tools.get_implied_rotation(pixbuf))
        fitted = image_tools.fit_in_rectangle(pixbuf, 2, 1)
        self.assertIsNone(fitted.get_option('orientation'))
        image_tools.carry_orientation(pixbuf, fitted)
        self.assertEqual(90, image_tools.get_implied_rotation(fitted))
        # What MComix noted wins over the loader's option.
        setattr(pixbuf, 'orientation', '8')
        self.assertEqual('8', image_tools.exif_orientation(pixbuf))

    def test_get_implied_rotation_from_file(self):
        # Reading the header has to agree with decoding the image; the
        # virtual double page check relies on it instead of loading a
        # pixbuf for every page it is asked about.
        for name in _ROTATED_TEST_IMAGES:
            image = get_test_image(name)
            rotation = image_tools.get_implied_rotation_from_file(get_image_path(name))
            self.assertEqual(rotation, image.rotation,
                             msg='get_implied_rotation_from_file(%s) failed: %u instead of %u'
                             % (image, rotation, image.rotation))

    def test_get_size_rotation_follows_the_auto_rotate_setting(self):
        """Each setting turns only the pages of its own shape, and a
        square page under none of them."""
        wide, tall, square = (300, 200), (200, 300), (200, 200)
        expected = {
            constants.AUTOROTATE_NEVER: (0, 0, 0),
            constants.AUTOROTATE_WIDTH_90: (90, 0, 0),
            constants.AUTOROTATE_WIDTH_270: (270, 0, 0),
            constants.AUTOROTATE_HEIGHT_90: (0, 90, 0),
            constants.AUTOROTATE_HEIGHT_270: (0, 270, 0),
        }
        for setting, rotations in expected.items():
            prefs['auto rotate depending on size'] = setting
            with self.subTest(setting=setting):
                self.assertEqual(rotations, tuple(
                    image_tools.get_size_rotation(*size)
                    for size in (wide, tall, square)))

    def test_get_implied_rotation_from_file_invalid(self):
        self.assertEqual(image_tools.get_implied_rotation_from_file(os.devnull), 0)

    def test_a_png_turned_by_its_exif_chunk_is_turned_without_glycin(self):
        """gdk-pixbuf's own PNG loader, which the Windows build uses,
        reads no eXIf chunk; glycin's does.  The header says the page
        is turned, so the page loaded has to say so too."""
        path = os.path.join(self.tmp_dir, 'turned.png')
        exif = Image.Exif()
        exif[0x0112] = 6
        Image.new('RGB', (10, 30)).save(path, exif=exif)
        new_from_file = GdkPixbuf.Pixbuf.new_from_file

        def without_glycin(name):
            # What the classic loader hands back: no options at all.
            return new_from_file(name).copy()

        with unittest.mock.patch.object(GdkPixbuf.Pixbuf, 'new_from_file',
                                        without_glycin):
            pixbuf = image_tools.load_pixbuf(path)
        self.assertEqual(90, image_tools.get_implied_rotation(pixbuf))
        self.assertEqual(90, image_tools.get_implied_rotation_from_file(path))

    def test_get_image_header(self):
        # load_pixbuf_size() takes the format and the dimensions from here
        # rather than from get_image_info(), so the two have to agree.
        for image in _TEST_IMAGES:
            path = get_image_path(image.name)
            self.assertEqual(image_tools.get_image_header(path),
                             image_tools.get_image_info(path),
                             msg='get_image_header("%s") disagrees with '
                                 'get_image_info()' % image.name)

    def test_get_image_header_invalid(self):
        # Nothing identifies it, so the answer has to be the one
        # load_pixbuf_size() reads as "let the loader raise".
        self.assertEqual(image_tools.get_image_header(os.devnull),
                         ('Unknown filetype', (0, 0)))

    def test_get_image_size(self):
        for image in _TEST_IMAGES:
            self.assertEqual(image_tools.get_image_size(get_image_path(image.name)),
                             image.size,
                             msg='get_image_size("%s") failed' % image.name)

    def test_get_image_size_invalid(self):
        self.assertEqual(image_tools.get_image_size(os.devnull), (0, 0))

    def test_fit_in_rectangle_one_unbounded_dimension(self):
        # A negative side means "as large as it likes in this
        # direction", bounded only by RENDER_SIZE_LIMIT, so the other
        # side is what decides the scale.
        pixbuf = solid_pixbuf(200, 400, 0)
        for width, height, expected in ((-1, 100, (50, 100)),
                                        (100, -1, (100, 200))):
            result = image_tools.fit_in_rectangle(pixbuf, width, height)
            self.assertEqual((result.get_width(), result.get_height()),
                             expected,
                             msg='fit_in_rectangle(200x400 => %dx%d) failed'
                                 % (width, height))

    def test_fit_in_rectangle_both_dimensions_unbounded(self):
        # There is no rectangle to fit in.  This used to bound the width
        # and leave the height negative, which the clamp below turned
        # into one pixel: a 200x400 page came back 1 pixel high.
        pixbuf = solid_pixbuf(200, 400, 0)
        self.assertRaises(ValueError,
                          image_tools.fit_in_rectangle, pixbuf, -1, -1)

    def test_fit_in_rectangle_a_side_of_zero_is_one_pixel(self):
        # load_pixbuf_size() relies on this: it clamps a zero side to one
        # itself, saying that fit_in_rectangle() would have anyway.
        pixbuf = solid_pixbuf(200, 400, 0)
        result = image_tools.fit_in_rectangle(pixbuf, 0, 0)
        self.assertEqual((result.get_width(), result.get_height()), (1, 1))

    def test_fit_in_rectangle_dimensions(self):
        # Test dimensions handling.
        for input_size, target_size, scale_up, keep_ratio, expected_size in (
            # Exactly the same size.
            ((200, 100), (200, 100), False, False, (200, 100)),
            ((200, 100), (200, 100), False,  True, (200, 100)),
            ((200, 100), (200, 100),  True, False, (200, 100)),
            ((200, 100), (200, 100),  True,  True, (200, 100)),
            # Smaller.
            ((200, 100), (400, 400), False, False, (200, 100)),
            ((200, 100), (400, 400), False,  True, (200, 100)),
            ((200, 100), (400, 400),  True, False, (400, 400)),
            ((200, 100), (400, 400),  True,  True, (400, 200)),
            # Bigger.
            ((800, 600), (200, 200), False, False, (200, 200)),
            ((800, 600), (200, 200), False,  True, (200, 150)),
            ((800, 600), (200, 200),  True, False, (200, 200)),
            ((800, 600), (200, 200),  True,  True, (200, 150)),
            # One dimension bigger, the other smaller.
            ((200, 400), (200, 200), False, False, (200, 200)),
            ((200, 400), (200, 200), False,  True, (100, 200)),
            ((200, 400), (200, 200),  True, False, (200, 200)),
            ((200, 400), (200, 200),  True,  True, (100, 200)),
        ):
            for invert_dimensions in (False, True):
                if invert_dimensions:
                    input_size = input_size[1], input_size[0]
                    target_size = target_size[1], target_size[0]
                    expected_size = expected_size[1], expected_size[0]
                pixbuf = solid_pixbuf(*input_size, 0)
                result = image_tools.fit_in_rectangle(pixbuf,
                                                      target_size[0],
                                                      target_size[1],
                                                      scale_up=scale_up,
                                                      keep_ratio=keep_ratio)
                with self.subTest(input_size=input_size,
                                  target_size=target_size,
                                  scale_up=scale_up, keep_ratio=keep_ratio):
                    self.assertEqual(
                        expected_size,
                        (result.get_width(), result.get_height()))

    def test_fit_in_rectangle_rotation(self):
        image_size = 128
        rect_size = 32
        # Start with a black image.
        im = Image.new('RGB', (image_size, image_size), color='black')
        draw = ImageDraw.Draw(im)
        # Paint top-left corner white.
        draw.rectangle((0, 0, rect_size, rect_size), fill='white')
        # Corner colors, starting top-left, rotating clock-wise.
        corners_colors = ('white', 'black', 'black', 'black')
        pixbuf = image_tools.pil_to_pixbuf(im)
        for rotation in (
            0, 90, 180, 270,
            -90, -180, -270,
            90 * 5, -90 * 7
        ):
            for target_size in (
                (image_size, image_size),
                (image_size // 2, image_size // 2),
            ):
                result = image_tools.fit_in_rectangle(pixbuf,
                                                      target_size[0],
                                                      target_size[1],
                                                      rotation=rotation)
                # First check size.
                with self.subTest(rotation=rotation, target_size=target_size):
                    self.assertEqual(
                        target_size, (result.get_width(), result.get_height()))
                # And then check corners.
                expected_corners_colors = list(corners_colors)
                for _ in range(1, 1 + (rotation % 360) // 90):
                    expected_corners_colors.insert(0, expected_corners_colors.pop(-1))
                result_corners_colors = []
                corner = solid_pixbuf(1, 1, 0x888888)
                corners_positions = [0, 0, target_size[0] - 1, target_size[0] - 1]
                for _ in range(4):
                    x, y = corners_positions[0:2]
                    result.copy_area(x, y, 1, 1, corner, 0, 0)
                    color = corner.get_pixels()[0:3]
                    color = binascii.hexlify(color).decode('ascii')
                    if 'ffffff' == color:
                        color = 'white'
                    elif '000000' == color:
                        color = 'black'
                    result_corners_colors.append(color)
                    corners_positions.insert(0, corners_positions.pop(-1))
                # Swap bottom corners for spatial display.
                result_corners_colors.append(result_corners_colors.pop(-2))
                expected_corners_colors.append(expected_corners_colors.pop(-2))
                with self.subTest(rotation=rotation, target_size=target_size):
                    self.assertEqual(expected_corners_colors,
                                     result_corners_colors)

    def test_fit_in_rectangle_opaque_no_resize(self):
        # Check opaque image is unchanged when not resizing.
        for image in (
            'pattern-opaque-rgb.png',
            'pattern-opaque-rgba.png',
        ):
            input = image_tools.load_pixbuf(get_image_path(image))
            width, height = input.get_width(), input.get_height()
            for scaling_quality in range(constants.SCALING_LANCZOS + 1):
                prefs['scaling quality'] = scaling_quality
                result = image_tools.fit_in_rectangle(input, width, height,
                                                      scaling_quality=scaling_quality)
                with self.subTest(image=image, scaling_quality=scaling_quality):
                    self.assertImagesEqual(result, input)

    def test_fit_in_rectangle_transparent_no_resize(self):
        # And with a transparent test image, check alpha blending.
        image = 'pattern-transparent-rgba.png'
        control = Image.open(get_image_path(image))
        # Create checkerboard background.
        checker_bg = Image.new('RGBA', control.size)
        checker = Image.open(get_image_path('checkerboard.png'))
        for x in range(0, control.size[0], checker.size[0]):
            for y in range(0, control.size[1], checker.size[1]):
                checker_bg.paste(checker, (x, y))
        # Create whhite background.
        white_bg = Image.new('RGBA', control.size, color='white')
        assert control.size == white_bg.size
        width, height = control.size
        for use_checker_bg in (False, True):
            prefs['checkered bg for transparent images'] = use_checker_bg
            expected = Image.alpha_composite(
                checker_bg if use_checker_bg else white_bg,
                control
            )
            for scaling_quality in range(constants.SCALING_LANCZOS + 1):
                prefs['scaling quality'] = scaling_quality
                result = image_tools.fit_in_rectangle(image_tools.pil_to_pixbuf(control),
                                                      width, height,
                                                      scaling_quality=scaling_quality)
                with self.subTest(checker=use_checker_bg,
                                  scaling_quality=scaling_quality):
                    self.assertImagesEqual(result, expected)


class PillowScalingTest(MComixTest):

    """The scaling qualities gdk-pixbuf has no interpolation for, which
    Pillow scales with."""

    WIDTH, HEIGHT = 1200, 40
    #: What a page is scaled to: 42% of its width.
    SCALED = 504

    def _stripes(self, period):
        """Vertical stripes <period> pixels apart, of contrast 200."""
        row = bytes(round(127.5 + 100 * math.sin(2 * math.pi * x / period))
                    for x in range(self.WIDTH))
        grey = Image.frombytes('L', (self.WIDTH, 1), row)
        return image_tools.pil_to_pixbuf(
            grey.resize((self.WIDTH, self.HEIGHT)).convert('RGB'))

    def _contrast(self, pixbuf, scaling_quality):
        """Half the range of the grey <pixbuf> is scaled to, past the
        edges the filters see beyond."""
        scaled = image_tools.fit_in_rectangle(
            pixbuf, self.SCALED, -1, scaling_quality=scaling_quality)
        self.assertEqual(self.SCALED, scaled.get_width())
        row = image_tools.pixbuf_to_pil(scaled).convert('L').crop(
            (8, 8, self.SCALED - 8, 9))
        low, high = row.getextrema()
        return (high - low) / 2

    def test_lanczos_draws_no_moire_and_keeps_what_the_screen_can_show(self):
        """Stripes finer than the screen can show became moiré at a
        third of their contrast, scaled bilinearly; those it can show
        lost some of theirs."""
        bilinear = int(GdkPixbuf.InterpType.BILINEAR)
        lanczos = constants.SCALING_LANCZOS
        fine, coarse = self._stripes(3.3), self._stripes(12)
        self.assertGreater(self._contrast(fine, bilinear), 20)
        self.assertLess(self._contrast(fine, lanczos), 5)
        self.assertLess(self._contrast(coarse, bilinear), 95)
        self.assertGreater(self._contrast(coarse, lanczos), 97)
        self.assertLess(self._contrast(fine, constants.SCALING_BICUBIC),
                        self._contrast(fine, bilinear))

    def test_far_smaller_still_draws_no_moire(self):
        """A page scaled to an eighth is averaged in blocks before it
        is filtered, which must not bring the moiré back."""
        self.WIDTH, self.HEIGHT, self.SCALED = 6000, 200, 720
        lanczos = constants.SCALING_LANCZOS
        self.assertLess(self._contrast(self._stripes(11.7), lanczos), 3)
        self.assertGreater(self._contrast(self._stripes(41.7), lanczos), 93)

    def test_scaled_in_bands_as_in_one_piece(self):
        """A page is scaled in bands of rows on threads of their own;
        put back together they are what Pillow scales in one piece,
        give or take one level, at the seams too."""
        page = Image.new('L', (1200, 1700), 255)
        draw = ImageDraw.Draw(page)
        for line in range(0, 1700, 7):
            draw.line([(0, line), (1200, 1700 - line)], fill=0,
                      width=1 + line % 3)
        page = page.convert('RGB')
        for scaling_quality, pil_filter, size in (
                (constants.SCALING_LANCZOS, Image.Resampling.LANCZOS,
                 (504, 714)),
                (constants.SCALING_LANCZOS, Image.Resampling.LANCZOS,
                 (1900, 2692)),
                (constants.SCALING_BICUBIC, Image.Resampling.BICUBIC,
                 (504, 714))):
            with self.subTest(scaling_quality=scaling_quality, size=size), \
                    unittest.mock.patch.object(image_tools.tools,
                                               'thread_count',
                                               return_value=8):
                scaled = image_tools.fit_in_rectangle(
                    image_tools.pil_to_pixbuf(page), *size, scale_up=True,
                    keep_ratio=False, scaling_quality=scaling_quality)
                whole = page.resize(size, pil_filter, reducing_gap=3.0)
                difference = ImageChops.difference(
                    image_tools.pixbuf_to_pil(scaled), whole)
                self.assertLessEqual(max(high for low, high
                                         in difference.getextrema()), 1)

    def test_a_transparent_edge_leaves_no_dark_fringe(self):
        """The alpha channel is scaled premultiplied, then composited:
        the transparent black beside a red half does not darken it."""
        prefs['checkered bg for transparent images'] = False
        im = Image.new('RGBA', (100, 40), (0, 0, 0, 0))
        im.paste((255, 0, 0, 255), (50, 0, 100, 40))
        for scaling_quality in (constants.SCALING_BICUBIC,
                                constants.SCALING_LANCZOS):
            with self.subTest(scaling_quality=scaling_quality):
                scaled = image_tools.fit_in_rectangle(
                    image_tools.pil_to_pixbuf(im), 38, 15, keep_ratio=False,
                    scaling_quality=scaling_quality)
                self.assertEqual((38, 15), (scaled.get_width(),
                                            scaled.get_height()))
                composited = image_tools.pixbuf_to_pil(scaled)
                self.assertEqual((255, 255),
                                 composited.getchannel('A').getextrema())
                row = composited.convert('RGB')
                for red, green, blue in (row.getpixel((x, 7))
                                         for x in range(38)):
                    self.assertGreaterEqual(red, 250)
                    self.assertAlmostEqual(green, blue, delta=2)

    def test_turned_after_it_is_scaled(self):
        im = Image.new('RGB', (300, 100), (0, 0, 255))
        im.paste((255, 0, 0), (0, 0, 150, 100))
        scaled = image_tools.fit_in_rectangle(
            image_tools.pil_to_pixbuf(im), 40, 120, rotation=90,
            scaling_quality=constants.SCALING_LANCZOS)
        self.assertEqual((40, 120), (scaled.get_width(), scaled.get_height()))
        turned = image_tools.pixbuf_to_pil(scaled)
        self.assertEqual((255, 0, 0), turned.getpixel((20, 10)))
        self.assertEqual((0, 0, 255), turned.getpixel((20, 110)))

    def test_pixel_art_keeps_its_pixels_with_nearest(self):
        art = Image.new('RGB', (3, 2), (255, 255, 255))
        art.putpixel((1, 0), (255, 0, 0))
        art.putpixel((2, 1), (0, 0, 255))
        enlarged = image_tools.pixbuf_to_pil(image_tools.fit_in_rectangle(
            image_tools.pil_to_pixbuf(art), 12, 8, scale_up=True,
            scaling_quality=int(GdkPixbuf.InterpType.NEAREST)))
        self.assertEqual(art.resize((12, 8), Image.Resampling.NEAREST)
                         .tobytes(), enlarged.tobytes())

    def test_gdk_pixbuf_scales_bilinearly_where_pillow_cannot(self):
        """The lens and a drag's cover scale with gdk-pixbuf, which has
        no Lanczos; nor a number no MComix wrote."""
        for value in (constants.SCALING_BICUBIC, constants.SCALING_LANCZOS,
                      17, -1):
            with self.subTest(value=value):
                prefs['scaling quality'] = value
                self.assertEqual(GdkPixbuf.InterpType.BILINEAR,
                                 image_tools.scaling_quality_preference())
        prefs['scaling quality'] = 3
        self.assertEqual(GdkPixbuf.InterpType.HYPER,
                         image_tools.scaling_quality_preference())


class BorderTest(MComixTest):

    """Cutting the plain margins off a page ("crop borders")."""

    #: Where _drawing() draws, right and bottom past its last pixel.
    DRAWN = (90, 120, 1111, 1581)

    def _drawing(self, size=(1200, 1700), margin='white',
                 art=(90, 120, 1110, 1580), colour=(30, 30, 30)):
        """A page: <art> drawn on <margin>."""
        page = Image.new('RGB', size, margin)
        draw = ImageDraw.Draw(page)
        draw.rectangle(art, outline=colour, width=4)
        for line in range(art[1], art[3], 40):
            draw.line((art[0], line, art[2], min(art[3], line + 30)),
                      fill=colour, width=2)
        return page

    def _scanned(self, page, quality=75):
        """<page> saved as a JPEG and read back."""
        data = BytesIO()
        page.save(data, 'JPEG', quality=quality)
        return image_tools.pil_to_pixbuf(Image.open(data).convert('RGB'))

    def _page(self, quality=75, **drawing):
        """A scanned page (_drawing())."""
        return self._scanned(self._drawing(**drawing), quality)

    def _assert_found(self, page, drawn=DRAWN, slack=6):
        """border_box() of <page> scanned holds the <drawn> box and no
        more than <slack> pixels of margin beyond it on any side."""
        box = image_tools.border_box(self._scanned(page))
        for found, edge, outwards in zip(box, drawn, (-1, -1, 1, 1)):
            self.assertGreaterEqual((found - edge) * outwards, 0,
                                    (box, drawn))
            self.assertLessEqual((found - edge) * outwards, slack,
                                 (box, drawn))

    def test_the_margins_of_a_scan_are_found_within_a_block(self):
        pixbuf = self._page()
        left, top, right, bottom = image_tools.border_box(pixbuf)
        # One block of the page's side in 400 more than the drawing, on
        # every side: 3 pixels here.
        for found, drawn in ((left, 90), (top, 120)):
            self.assertLessEqual(found, drawn)
            self.assertGreaterEqual(found, drawn - 6)
        for found, drawn in ((right, 1111), (bottom, 1581)):
            self.assertGreaterEqual(found, drawn)
            self.assertLessEqual(found, drawn + 6)
        cropped = image_tools.without_borders(pixbuf)
        self.assertEqual((right - left, bottom - top),
                         (cropped.get_width(), cropped.get_height()))
        self.assertIs(cropped, image_tools.without_borders(pixbuf))

    def test_a_page_cut_is_freed_with_its_cut(self):
        """The cut shares the page's pixels and so holds the page in C,
        where Python's collector does not look: the page holding its cut
        made a cycle nothing freed, and every page "crop borders" had
        looked at stayed in memory, gigabytes of scans after a few
        books."""
        pixbuf = self._page()
        page = weakref.ref(pixbuf)
        cut = weakref.ref(image_tools.without_borders(pixbuf))
        del pixbuf
        gc.collect()
        self.assertIsNone(cut())
        self.assertIsNone(page())

    def test_black_margins_and_a_corner_the_drawing_reaches(self):
        pixbuf = self._page(margin='black', colour=(240, 240, 240))
        self.assertLessEqual(image_tools.border_box(pixbuf)[0], 90)
        self.assertGreater(image_tools.border_box(pixbuf)[0], 80)
        # A drawing in the top left corner outvotes nothing: the other
        # three corners are margin.
        page = Image.new('RGB', (1200, 1700), 'white')
        ImageDraw.Draw(page).rectangle((0, 0, 1110, 1580), fill='navy')
        left, top, right, bottom = image_tools.border_box(
            image_tools.pil_to_pixbuf(page))
        self.assertEqual((0, 0), (left, top))
        self.assertAlmostEqual(1111, right, delta=6)
        self.assertAlmostEqual(1581, bottom, delta=6)
        # And one reaching the bottom right keeps the pixels there that
        # do not make a whole block: 1201 is not a multiple of 3.
        page = Image.new('RGB', (1201, 1700), 'white')
        ImageDraw.Draw(page).rectangle((90, 120, 1200, 1699), fill='navy')
        self.assertEqual((1201, 1700), image_tools.border_box(
            image_tools.pil_to_pixbuf(page))[2:])

    def test_a_page_without_margins_or_mostly_blank_is_left_whole(self):
        gradient = image_tools.pil_to_pixbuf(
            Image.linear_gradient('L').resize((1200, 1700)).convert('RGB'))
        for pixbuf in (gradient, self._page(art=(500, 800, 700, 900))):
            with self.subTest():
                self.assertEqual((0, 0, 1200, 1700),
                                 image_tools.border_box(pixbuf))
                self.assertIs(pixbuf, image_tools.without_borders(pixbuf))

    def test_the_cut_page_is_turned_as_the_whole_one(self):
        pixbuf = self._page()
        setattr(pixbuf, 'orientation', '6')
        self.assertEqual(90, image_tools.get_implied_rotation(
            image_tools.without_borders(pixbuf)))

    def test_a_moving_page_is_not_cut(self):
        animation = image_tools.load_pixbuf(get_image_path('animated.gif'))
        self.assertIs(animation, image_tools.without_borders(animation))

    def test_specks_are_cut_and_a_stroke_out_of_the_drawing_kept(self):
        page = self._drawing()
        draw = ImageDraw.Draw(page)
        for x, y in ((40, 600), (600, 50), (1160, 900), (300, 1650),
                     (1150, 60)):
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(30, 30, 30))
        draw.line((600, 1580, 600, 1640), fill=(30, 30, 30), width=2)
        self._assert_found(page, self.DRAWN[:3] + (1641,))

    def test_a_scanner_s_edges_are_cut_with_the_margin(self):
        bed, lid, edge = (12, 12, 12), (200, 200, 200), (110, 110, 110)

        def shadow(draw):
            # A book's spine, darkening the right side to its edge.
            for x in range(80):
                draw.line((1199 - x, 0, 1199 - x, 1699),
                          fill=(110 + x * 145 // 80,) * 3)

        for name, scan in (
                ('bed along a side',
                 lambda draw: draw.rectangle((0, 0, 50, 1699), fill=bed)),
                ('bed in a corner', lambda draw: (
                    draw.rectangle((0, 0, 1199, 40), fill=bed),
                    draw.rectangle((0, 0, 35, 1699), fill=bed))),
                ('lid and the paper\'s edge', lambda draw: (
                    draw.rectangle((0, 0, 1199, 1699), outline=lid, width=30),
                    draw.rectangle((30, 30, 1169, 1669), outline=edge,
                                   width=3))),
                ('spine', shadow)):
            with self.subTest(name):
                page = self._drawing()
                scan(ImageDraw.Draw(page))
                self._assert_found(page)

    def test_a_page_scanned_askew(self):
        page = self._drawing()
        ink = page.convert('L').point(lambda value: 255 * (value < 128))
        bed = Image.new('RGB', (1300, 1800), (15, 15, 15))
        drawn = Image.new('L', bed.size)
        for whole, turned in ((bed, page.rotate(
                1.5, expand=True, fillcolor=(15, 15, 15))),
                (drawn, ink.rotate(1.5, expand=True))):
            whole.paste(turned, ((whole.width - turned.width) // 2,
                                 (whole.height - turned.height) // 2))
        self._assert_found(bed, drawn.getbbox(), slack=9)

    def test_a_pale_panel_without_a_line_round_it(self):
        page = Image.new('RGB', (1200, 1700), 'white')
        ImageDraw.Draw(page).rectangle((90, 120, 1110, 1580),
                                       fill=(205, 205, 205))
        self._assert_found(page)


class ThumbnailMoireTest(MComixTest):

    """A thumbnail of a page of screentones: stripes far finer than the
    thumbnail can show, which should come out as plain grey."""

    def test_fine_stripes_come_out_grey(self):
        row = bytes(round(127.5 + 100 * math.sin(2 * math.pi * x / 30))
                    for x in range(2400))
        page = Image.frombytes('L', (2400, 1), row).resize((2400, 3400))
        for name in ('stripes.png', 'stripes.jpg'):
            with self.subTest(name=name):
                path = os.path.join(self.tmp_dir, name)
                page.convert('RGB').save(path, quality=95)
                thumbnail = image_tools.pixbuf_to_pil(
                    image_tools.load_pixbuf_size(path, 160, 160)).convert('L')
                self.assertEqual(160, thumbnail.height)
                low, high = thumbnail.crop(
                    (3, 80, thumbnail.width - 3, 81)).getextrema()
                self.assertLess(high - low, 8)


class CmykJpegTest(MComixTest):

    """A JPEG stored in CMYK with a colour profile, as print scans come
    (upstream feature requests 137 and 128).  gdk-pixbuf, glycin among
    its loaders, turned it into RGB without its profile, so the page was
    shown in other colours than its thumbnail, which PIL had read."""

    def _write(self, profile=True):
        path = os.path.join(self.tmp_dir, 'cmyk.jpg')
        options = {}
        if profile:
            with open(_CMYK_PROFILE, 'rb') as fp:
                options['icc_profile'] = fp.read()
        # Process red: no cyan or black, all magenta and yellow.
        Image.new('CMYK', (64, 64), (0, 255, 255, 0)).save(
            path, quality=95, **options)
        return path

    @unittest.skipUnless(os.path.isfile(_CMYK_PROFILE),
                         'needs a CMYK colour profile')
    def test_the_page_comes_out_as_its_thumbnail_does(self):
        path = self._write()
        page = image_tools.pixbuf_to_pil(
            image_tools.load_pixbuf(path)).getpixel((32, 32))
        thumbnail = image_tools.pixbuf_to_pil(
            image_tools.load_pixbuf_size(path, 32, 32)).getpixel((16, 16))
        for got, want in zip(page, thumbnail):
            self.assertAlmostEqual(got, want, delta=3, msg=(page, thumbnail))
        # Converted by the profile: a printed red is not the screen's.
        self.assertLess(page[0], 250, page)
        self.assertGreater(page[1], 15, page)

    def test_without_a_profile_it_is_read_as_before(self):
        path = self._write(profile=False)
        self.assertEqual((255, 0, 0), image_tools.pixbuf_to_pil(
            image_tools.load_pixbuf(path)).getpixel((32, 32)))

    def test_other_jpegs_are_not_taken_for_cmyk(self):
        self.assertFalse(image_tools._is_cmyk_jpeg(
            get_image_path('02-JPG-RGB.jpg')))
        self.assertFalse(image_tools._is_cmyk_jpeg(
            get_image_path('blue.png')))
        self.assertTrue(image_tools._is_cmyk_jpeg(self._write(profile=False)))


class FramesNotInTimeTest(MComixTest):

    """A file may hold several pictures that are not an animation: the
    pages of a scanned TIFF, the preview a camera stores behind its
    JPEG.  Pillow calls each animated, and such a page then flipped
    through its pictures for as long as it was shown."""

    def test_the_pages_of_a_tiff_are_not_an_animation(self):
        path = os.path.join(self.tmp_dir, 'scan.tif')
        first, *rest = [Image.new('RGB', (40, 60), colour)
                        for colour in ('red', 'green', 'blue')]
        first.save(path, save_all=True, append_images=rest)
        with Image.open(path) as im:
            self.assertEqual(im.n_frames, 3, 'the test wrote one page')
        self.assertFalse(image_tools.file_animates(path))

    def test_a_jpeg_with_a_second_picture_is_not_an_animation(self):
        # Written by Pillow 13 as an MPO, red with green behind it:
        # Pillow 10.1 writes one that Pillow itself does not read as one.
        path = get_testfile_path('images', 'two-pictures.jpg')
        with Image.open(path) as im:
            self.assertEqual((im.format, im.n_frames), ('MPO', 2))
        self.assertFalse(image_tools.file_animates(path))
        pixbuf = image_tools.load_pixbuf(path)
        self.assertFalse(image_tools.is_animation(pixbuf))
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()), (40, 60))

    def test_a_gif_and_a_webp_still_are(self):
        for name in ('animated.gif', 'animated.webp'):
            with self.subTest(name):
                self.assertTrue(image_tools.file_animates(
                    get_testfile_path('images', name)))


class EnhanceTest(MComixTest):

    """The enhancements of the dialog, on a picture that has an alpha
    channel: a thumbnail of a transparent page, or the library's
    cover of a book with no page that will load."""

    def _transparent(self):
        im = Image.new('RGBA', (4, 2), (40, 80, 120, 255))
        im.putpixel((3, 1), (200, 100, 0, 0))
        im.putpixel((2, 1), (10, 250, 60, 128))
        return image_tools.pil_to_pixbuf(im)

    def test_inverted_colours_keep_their_transparency(self):
        im = image_tools.pixbuf_to_pil(image_tools.enhance(
            self._transparent(), invert_color=True))
        self.assertEqual('RGBA', im.mode)
        self.assertEqual((215, 175, 135, 255), im.getpixel((0, 0)))
        self.assertEqual(0, im.getpixel((3, 1))[3])
        self.assertEqual((245, 5, 195, 128), im.getpixel((2, 1)))

    def test_automatic_contrast_is_applied_and_keeps_the_transparency(self):
        """It was left out for a picture with an alpha channel."""
        im = Image.new('RGBA', (2, 2), (100, 100, 100, 255))
        im.putpixel((1, 0), (150, 150, 150, 255))
        im.putpixel((1, 1), (120, 120, 120, 0))
        im = image_tools.pixbuf_to_pil(image_tools.enhance(
            image_tools.pil_to_pixbuf(im), autocontrast=True))
        self.assertEqual('RGBA', im.mode)
        self.assertEqual((0, 0, 0, 255), im.getpixel((0, 0)))
        self.assertEqual((255, 255, 255, 255), im.getpixel((1, 0)))
        self.assertEqual(0, im.getpixel((1, 1))[3])


class GammaTest(MComixTest):

    """Gamma bends the middle tones and leaves black and white where
    they are (upstream feature request 70)."""

    def _grey(self, level, mode='RGB'):
        colour = (level,) * 3 + ((255,) if mode == 'RGBA' else ())
        return image_tools.pil_to_pixbuf(Image.new(mode, (2, 2), colour))

    def _enhanced(self, level, gamma, mode='RGB'):
        return image_tools.pixbuf_to_pil(
            image_tools.enhance(self._grey(level, mode), gamma=gamma))

    def test_above_one_it_lightens_the_middle_tones(self):
        # 128/255 to the power 1/2: 0.709, 181 of 255.
        self.assertEqual((181, 181, 181), self._enhanced(128, 2.0).getpixel((0, 0)))

    def test_below_one_it_darkens_them(self):
        # To the power 2: 0.252, 64 of 255.
        self.assertEqual((64, 64, 64), self._enhanced(128, 0.5).getpixel((0, 0)))

    def test_black_and_white_stay(self):
        for level in (0, 255):
            for gamma in (0.5, 2.0):
                self.assertEqual((level,) * 3,
                                 self._enhanced(level, gamma).getpixel((0, 0)))

    def test_one_changes_nothing(self):
        self.assertEqual((128, 128, 128), self._enhanced(128, 1.0).getpixel((0, 0)))

    def test_the_alpha_channel_is_left_alone(self):
        self.assertEqual((181, 181, 181, 255),
                         self._enhanced(128, 2.0, 'RGBA').getpixel((0, 0)))


class EnhanceSlidersTest(MComixTest):

    """What the contrast, saturation and sharpness sliders do, each
    turned all the way down or up on a picture of colours and edges."""

    def _picture(self):
        im = Image.new('RGB', (4, 4), (200, 40, 40))
        for x in range(2):
            for y in range(4):
                im.putpixel((x, y), (20, 60, 220))
        im.putpixel((3, 3), (250, 250, 250))
        return image_tools.pil_to_pixbuf(im)

    def _enhanced(self, **values):
        return image_tools.pixbuf_to_pil(
            image_tools.enhance(self._picture(), **values))

    def test_no_contrast_leaves_one_colour(self):
        im = self._enhanced(contrast=0.0)
        self.assertEqual(1, len(im.getcolors()))

    def test_no_saturation_leaves_greys(self):
        im = self._enhanced(saturation=0.0)
        colours = [colour for count, colour in im.getcolors()]
        self.assertTrue(all(r == g == b for r, g, b in colours))
        self.assertGreater(len(colours), 1)

    def test_sharpness_changes_the_pixels_at_an_edge(self):
        original = image_tools.pixbuf_to_pil(self._picture())
        im = self._enhanced(sharpness=2.0)
        self.assertNotEqual(original.tobytes(), im.tobytes())
        self.assertEqual(original.tobytes(),
                         self._enhanced(sharpness=1.0).tobytes())


class InSrgbTest(MComixTest):

    """A picture PIL reads, brought into sRGB from the colour profile it
    carries."""

    def _with_profile(self, profile):
        im = Image.new('RGB', (2, 2), (200, 30, 30))
        exif = Image.Exif()
        exif[0x0112] = 6  # Orientation: turned a quarter clockwise.
        im.info['icc_profile'] = profile
        im.info['exif'] = exif.tobytes()
        return im

    def test_a_profile_littlecms_cannot_read_leaves_the_picture_alone(self):
        """ImageCms.PyCMSError, which it raises, is not the OSError it
        was taken for, and the picture was not read at all."""
        im = self._with_profile(b'not a colour profile')
        self.assertIs(im, image_tools._in_srgb(im))

    def test_a_page_with_such_a_profile_is_read_by_pil(self):
        """Where gdk-pixbuf will not read the page either, there was
        nothing left to show it with."""
        path = os.path.join(self.tmp_dir, 'unreadable-profile.jpg')
        Image.new('RGB', (8, 8), (200, 30, 30)).save(
            path, quality=98, icc_profile=b'not a colour profile' * 4)

        def refuse(*args):
            raise GLib.Error('refused')

        with unittest.mock.patch.object(GdkPixbuf.Pixbuf, 'new_from_file',
                                        refuse), \
                unittest.mock.patch.object(
                    GdkPixbuf.Pixbuf, 'new_from_file_at_size', refuse):
            pixbuf = image_tools.load_pixbuf(path)
            thumbnail = image_tools.load_pixbuf_size(path, 4, 4)
        self.assertEqual(8, pixbuf.get_width())
        self.assertEqual(4, thumbnail.get_width())

    def test_the_exif_data_goes_along_with_the_converted_picture(self):
        """The orientation is read from it after the conversion."""
        from PIL import ImageCms
        profile = ImageCms.ImageCmsProfile(
            ImageCms.createProfile('sRGB')).tobytes()
        im = self._with_profile(profile)
        converted = image_tools._in_srgb(im)
        self.assertIsNot(im, converted)
        self.assertEqual(im.info['exif'], converted.info.get('exif'))


def screen_profile(white=(0.85, 1.0, 0.6)):
    """An ICC profile of a screen: Adobe RGB primaries, gamma 2.2, and
    a white of <white> unlike sRGB's, so that the absolute colorimetric
    intent converts differently from the others.  Built here because
    Pillow makes none but sRGB, and a profile file on the system is not
    there in every CI job."""
    def s15(value):
        return struct.pack('>i', round(value * 65536))

    def xyz(x, y, z):
        return b'XYZ \0\0\0\0' + s15(x) + s15(y) + s15(z)

    curve = b'curv\0\0\0\0' + struct.pack('>IH', 1, round(2.2 * 256))
    description = (b'desc\0\0\0\0' + struct.pack('>I', 5) + b'Test\0'
                   + b'\0' * 8 + b'\0' * 3 + b'\0' * 67)
    tags = ((b'desc', description), (b'wtpt', xyz(*white)),
            (b'rXYZ', xyz(0.6097, 0.3111, 0.0195)),
            (b'gXYZ', xyz(0.2053, 0.6257, 0.0609)),
            (b'bXYZ', xyz(0.1492, 0.0632, 0.7446)),
            (b'rTRC', curve), (b'gTRC', curve), (b'bTRC', curve),
            (b'cprt', b'text\0\0\0\0none\0'))
    offset = 128 + 4 + 12 * len(tags)
    table = body = b''
    for signature, data in tags:
        data += b'\0' * (-len(data) % 4)
        table += signature + struct.pack('>II', offset + len(body), len(data))
        body += data
    header = (struct.pack('>I', offset + len(body)) + b'\0' * 4
              + bytes((4, 0x30, 0, 0)) + b'mntrRGB XYZ ' + b'\0' * 12
              + b'acsp' + b'\0' * 28 + s15(0.9642) + s15(1.0) + s15(0.8249)
              + b'\0' * 48)
    return header + struct.pack('>I', len(tags)) + table + body


class ToScreenTest(MComixTest):

    """A page converted from sRGB into the screen's colour profile
    (upstream feature request 128)."""

    def setUp(self):
        super().setUp()
        image_tools._screen_transform.cache_clear()
        self.addCleanup(image_tools._screen_transform.cache_clear)
        self.profile = os.path.join(self.tmp_dir, 'screen.icc')
        with open(self.profile, 'wb') as fp:
            fp.write(screen_profile())

    def _expected(self, colour, intent):
        from PIL import ImageCms
        return ImageCms.profileToProfile(
            Image.new('RGB', (1, 1), colour), ImageCms.createProfile('sRGB'),
            self.profile, renderingIntent=ImageCms.Intent(intent),
            outputMode='RGB').getpixel((0, 0))

    def test_the_page_comes_out_in_the_screens_colours(self):
        pixbuf = image_tools.pil_to_pixbuf(Image.new('RGB', (4, 4), (200, 30, 30)))
        for intent in (0, 3):
            with self.subTest(intent=intent):
                converted = image_tools.to_screen(pixbuf, self.profile, intent)
                self.assertEqual(self._expected((200, 30, 30), intent),
                                 tuple(converted.get_pixels()[:3]))
        self.assertNotEqual(self._expected((200, 30, 30), 0),
                            self._expected((200, 30, 30), 3))

    def test_transparency_is_kept(self):
        pixbuf = image_tools.pil_to_pixbuf(
            Image.new('RGBA', (4, 4), (200, 30, 30, 77)))
        converted = image_tools.to_screen(pixbuf, self.profile, 0)
        self.assertTrue(converted.get_has_alpha())
        self.assertEqual(self._expected((200, 30, 30), 0) + (77,),
                         tuple(converted.get_pixels()[:4]))

    def test_without_a_profile_the_page_is_left_as_it_is(self):
        pixbuf = image_tools.pil_to_pixbuf(Image.new('RGB', (4, 4), (200, 30, 30)))
        self.assertIs(pixbuf, image_tools.to_screen(pixbuf, '', 0))

    def test_a_profile_that_cannot_be_read_leaves_the_page_and_says_so_once(self):
        pixbuf = image_tools.pil_to_pixbuf(Image.new('RGB', (4, 4), (200, 30, 30)))
        for path in (os.path.join(self.tmp_dir, 'gone.icc'), self.tmp_dir):
            with self.subTest(path=path), \
                    self.assertLogs('mcomix', 'WARNING') as logged:
                self.assertIs(pixbuf, image_tools.to_screen(pixbuf, path, 0))
                self.assertIs(pixbuf, image_tools.to_screen(pixbuf, path, 0))
            self.assertEqual(1, len(logged.records))

    def test_a_profile_changed_on_disk_is_read_again(self):
        pixbuf = image_tools.pil_to_pixbuf(Image.new('RGB', (4, 4), (200, 30, 30)))
        before = tuple(image_tools.to_screen(pixbuf, self.profile, 3).get_pixels()[:3])
        with open(self.profile, 'wb') as fp:
            fp.write(screen_profile(white=(0.9642, 1.0, 0.8249)))
        os.utime(self.profile, ns=(1, 1))
        after = tuple(image_tools.to_screen(pixbuf, self.profile, 3).get_pixels()[:3])
        self.assertNotEqual(before, after)
        self.assertEqual(self._expected((200, 30, 30), 3), after)

    def test_the_enhancer_converts_after_enhancing(self):
        """The enhancements work on sRGB values; what the screen gets
        is the enhanced page in its own colours."""
        from mcomix import enhance_backend
        enhancer = enhance_backend.ImageEnhancer(unittest.mock.Mock())
        enhancer.invert_color = True
        pixbuf = image_tools.pil_to_pixbuf(Image.new('RGB', (4, 4), (200, 30, 30)))
        prefs['screen profile'] = self.profile
        prefs['rendering intent'] = 0
        shown = enhancer.enhance(pixbuf)
        self.assertEqual(self._expected((55, 225, 225), 0),
                         tuple(shown.get_pixels()[:3]))
        prefs['screen profile'] = ''
        self.assertEqual((55, 225, 225),
                         tuple(enhancer.enhance(pixbuf).get_pixels()[:3]))


class MissingImageIconTest(MComixTest):

    """The picture shown for an image that would not load."""

    def test_it_is_drawn_as_large_as_fits_the_size_asked_for(self):
        # The page it shows is 134 by 200.
        for box, size in (((134, 200), (134, 200)),
                          ((400, 400), (268, 400)),
                          ((134, 1000), (134, 200)),
                          ((64, 64), (43, 64))):
            with self.subTest(box=box):
                icon = image_tools.missing_image_icon(*box)
                self.assertEqual(size, (icon.get_width(), icon.get_height()))

    def test_the_same_size_is_drawn_once(self):
        self.assertIs(image_tools.missing_image_icon(40, 60),
                      image_tools.missing_image_icon(40, 60))

    def test_it_is_known_for_what_it_is_after_the_cache_has_moved_on(self):
        """The main window draws a page that would not load again at the
        size it is shown at, and tells it by this: an identity test
        against the cache failed once eight other sizes had pushed the
        page's own one out."""
        page = image_tools.missing_page()
        for side in range(30, 40):
            image_tools.missing_image_icon(side, side)
        self.assertTrue(image_tools.is_missing_image(page))
        self.assertFalse(image_tools.is_missing_image(
            GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 4, 4)))

    def test_without_an_svg_loader_it_is_a_square_the_size_asked_for(self):
        """gdk-pixbuf can be built without one, and then the icon theme
        has nothing to offer either where its icon is an SVG, as
        Adwaita's is."""
        real = GdkPixbuf.Pixbuf.new_from_file_at_size

        def without_svg(path, width, height):
            if path.endswith('.svg'):
                raise GLib.Error('Unrecognized image file format')
            return real(path, width, height)

        image_tools._draw_missing_image.cache_clear()
        self.addCleanup(image_tools._draw_missing_image.cache_clear)
        with unittest.mock.patch.object(GdkPixbuf.Pixbuf,
                                        'new_from_file_at_size',
                                        without_svg):
            icon = image_tools.missing_image_icon(48, 64)
        self.assertEqual((48, 48), (icon.get_width(), icon.get_height()))


class PixbufToTextureTest(MComixTest):

    """Gdk.Texture.new_for_pixbuf() is deprecated as of GTK 4.20, so the
    texture is built out of the pixbuf's own memory format instead."""

    def _drawn(self, has_alpha):
        """A small pixbuf with a different colour in each quarter."""
        channels = 4 if has_alpha else 3
        pixbuf = solid_pixbuf(6, 4, 0x102030ff, has_alpha=has_alpha)
        pixbuf.new_subpixbuf(0, 0, 3, 2).fill(0xff8000ff)
        pixbuf.new_subpixbuf(3, 2, 3, 2).fill(0x0080ffff)
        self.assertEqual(pixbuf.get_n_channels(), channels)
        return pixbuf

    def _downloaded(self, texture):
        """The texture's pixels, as RGBA rows with no padding.

        Gdk.Texture.download() writes Cairo's premultiplied BGRA, and a
        downloader is what asks for a format of one's own.
        """
        downloader = Gdk.TextureDownloader.new(texture)
        downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
        data, stride = downloader.download_bytes()
        pixels = data.get_data()
        width = texture.get_width() * 4
        return b''.join(pixels[y * stride:y * stride + width]
                        for y in range(texture.get_height()))

    def _expected(self, pixbuf):
        """The same pixels, read off the pixbuf a row at a time.

        A pixbuf's rows are padded out to a rowstride that is wider than
        the pixels in them, so a texture built with the wrong stride
        comes out sheared rather than merely wrong.
        """
        pixels = pixbuf.get_pixels()
        stride = pixbuf.get_rowstride()
        channels = pixbuf.get_n_channels()
        rows = []
        for y in range(pixbuf.get_height()):
            row = pixels[y * stride:y * stride + pixbuf.get_width() * channels]
            if channels == 3:
                row = b''.join(row[x:x + 3] + b'\xff'
                               for x in range(0, len(row), 3))
            rows.append(row)
        return b''.join(rows)

    def test_a_texture_holds_the_pixels_the_pixbuf_held(self):
        for has_alpha in (True, False):
            with self.subTest(has_alpha=has_alpha):
                pixbuf = self._drawn(has_alpha)
                texture = image_tools.pixbuf_to_texture(pixbuf)
                self.assertEqual(texture.get_width(), pixbuf.get_width())
                self.assertEqual(texture.get_height(), pixbuf.get_height())
                self.assertEqual(self._downloaded(texture),
                                 self._expected(pixbuf))

    def test_the_texture_keeps_what_it_was_given(self):
        """It used to be handed the pixbuf's own pixels, so painting
        over the pixbuf painted over the texture."""
        pixbuf = self._drawn(True)
        texture = image_tools.pixbuf_to_texture(pixbuf)
        before = self._downloaded(texture)
        pixbuf.fill(0x000000ff)
        self.assertEqual(self._downloaded(texture), before)


class CombinePixbufsTest(MComixTest):

    """Two pages copied into the one image a spread makes.

    Only the clipboard asks for this, and it asks with the pages at the
    size they came in at rather than the size they are shown at, so two
    scans of different heights are the usual case rather than a corner.
    It also asks along whichever axis the view distributes the pages on,
    which a quarter turn of the view changes from the width to the
    height.
    """

    #: Opaque red and opaque green, as Pixbuf.fill() takes them.
    RED = 0xFF0000FF
    GREEN = 0x00FF00FF

    def test_the_first_page_goes_on_the_left(self):
        combined = image_tools.combine_pixbufs(
            solid_pixbuf(4, 6, self.RED), solid_pixbuf(4, 6, self.GREEN))
        self.assertEqual((8, 6),
                         (combined.get_width(), combined.get_height()))
        self.assertEqual((255, 0, 0), pixel(combined, 1, 1))
        self.assertEqual((0, 255, 0), pixel(combined, 5, 1))

    def test_the_first_page_goes_on_top_along_the_height(self):
        """A view turned by a quarter turn stacks the two pages, and asks
        for them stacked the same way."""
        combined = image_tools.combine_pixbufs(
            solid_pixbuf(6, 4, self.RED), solid_pixbuf(6, 4, self.GREEN),
            constants.PageAxis.HEIGHT)
        self.assertEqual((6, 8),
                         (combined.get_width(), combined.get_height()))
        self.assertEqual((255, 0, 0), pixel(combined, 1, 1))
        self.assertEqual((0, 255, 0), pixel(combined, 1, 5))

    def test_what_neither_page_covers_is_filled(self):
        """The result is as tall as the taller page, so the shorter one's
        column has pixels below it that no copy_area() writes.
        GdkPixbuf.Pixbuf.new() does not clear the buffer it allocates, so
        what was there was undefined - black on this machine, but not
        promised to be anything."""
        combined = image_tools.combine_pixbufs(
            solid_pixbuf(4, 3, self.RED), solid_pixbuf(4, 6, self.GREEN))
        self.assertEqual((8, 6),
                         (combined.get_width(), combined.get_height()))
        self.assertEqual((255, 0, 0), pixel(combined, 1, 1),
                         'the short page is not where it should be')
        self.assertEqual((255, 255, 255), pixel(combined, 1, 5),
                         'the gap below the short page was left undefined')

    def test_what_neither_page_covers_is_filled_when_stacked(self):
        """The same gap, on the axis the pages are not distributed on."""
        combined = image_tools.combine_pixbufs(
            solid_pixbuf(3, 4, self.RED), solid_pixbuf(6, 4, self.GREEN),
            constants.PageAxis.HEIGHT)
        self.assertEqual((6, 8),
                         (combined.get_width(), combined.get_height()))
        self.assertEqual((255, 0, 0), pixel(combined, 1, 1),
                         'the narrow page is not where it should be')
        self.assertEqual((255, 255, 255), pixel(combined, 5, 1),
                         'the gap beside the narrow page was left undefined')

    def test_the_gap_is_transparent_where_there_is_an_alpha_channel(self):
        """A page with transparency in it is copied onto a pixbuf that has
        somewhere to put it, and then the gap can be transparent rather
        than a colour the pages never had."""
        combined = image_tools.combine_pixbufs(
            solid_pixbuf(4, 3, self.RED, has_alpha=True),
            solid_pixbuf(4, 6, self.GREEN, has_alpha=True))
        self.assertTrue(combined.get_has_alpha())
        self.assertEqual((255, 255, 255, 0), pixel(combined, 1, 5))

    def test_one_page_with_an_alpha_channel_is_enough_to_keep_it(self):
        combined = image_tools.combine_pixbufs(
            solid_pixbuf(4, 6, self.RED, has_alpha=True),
            solid_pixbuf(4, 6, self.GREEN))
        self.assertTrue(combined.get_has_alpha(),
                        'the transparency of the first page was dropped')

class RgbaTest(unittest.TestCase):

    """Colours built with rgba() carry the components they were given."""

    def test_the_colour_constants_are_black_and_white(self):
        # Built as Gdk.RGBA(0.0, 0.0, 0.0, 1.0), both were transparent
        # black on PyGObject 3.50 and earlier, which ignores the arguments.
        self.assertEqual('rgb(0,0,0)', image_tools.RGBA_BLACK.to_string())
        self.assertEqual('rgb(255,255,255)', image_tools.RGBA_WHITE.to_string())

    def test_every_component_is_the_one_given(self):
        colour = image_tools.rgba(0.25, 0.5, 0.75, 0.5)
        self.assertEqual([0.25, 0.5, 0.75, 0.5],
                         [colour.red, colour.green, colour.blue, colour.alpha])

    def test_a_colour_is_opaque_unless_said_otherwise(self):
        self.assertEqual(1.0, image_tools.rgba(0.1, 0.2, 0.3).alpha)


class _Format:

    """Enough of a GdkPixbuf.PixbufFormat for get_supported_formats()."""

    def __init__(self, name, mime_types, extensions, disabled=False):
        self._answers = name, mime_types, extensions
        self._disabled = disabled

    def get_name(self):
        return self._answers[0]

    def get_mime_types(self):
        return self._answers[1]

    def get_extensions(self):
        return self._answers[2]

    def is_disabled(self):
        return self._disabled


class SupportedFormatsTest(MComixTest):

    def _gdk_formats(self, *formats):
        """The formats get_supported_formats() makes of gdk-pixbuf
        offering <formats>, leaving out what Pillow offers."""
        with unittest.mock.patch.object(GdkPixbuf.Pixbuf, 'get_formats',
                                        return_value=list(formats)), \
                unittest.mock.patch.object(Image, 'MIME', {}), \
                unittest.mock.patch.object(Image, 'EXTENSION', {}), \
                unittest.mock.patch.object(Image, 'init'):
            return image_tools.get_supported_formats.__wrapped__()

    def test_a_format_filed_under_no_extension_is_not_offered(self):
        """gdk-pixbuf 2.44 offers its legacy XPM loader with a mime type
        and no extension, beside the XPM loader that has one, and the
        file chooser listed "LEGACY-XPM images" as a format of its own."""
        formats = self._gdk_formats(
            _Format('legacy-xpm', ['image/x-xpixmap'], []),
            _Format('xpm', ['image/x-xpixmap'], ['xpm']))
        self.assertEqual(formats, {'XPM': ({'image/x-xpixmap'}, {'xpm'})})

    def test_a_disabled_format_is_not_offered(self):
        formats = self._gdk_formats(
            _Format('png', ['image/png'], ['png'], disabled=True))
        self.assertEqual(formats, {})


class EdgeColourTest(MComixTest):

    """The colour of the paper, which the dynamic background is painted
    in: the commonest colour of the group of near shades that covers the
    most of the two outer edges."""

    def _page(self, *rows):
        """A page one pixel wide, of (count, colour) runs top to bottom;
        both of its edges are that one column."""
        colours = [colour for count, colour in rows for _ in range(count)]
        image = Image.new('RGB', (1, len(colours)))
        image.putdata(colours)
        return image_tools.pil_to_pixbuf(image)

    def _expect(self, colour, answer):
        self.assertEqual([component / 255.0 for component in colour] + [1.0],
                         answer)

    def test_no_page_is_black(self):
        self.assertEqual([0.0, 0.0, 0.0, 1.0],
                         image_tools.get_most_common_edge_colour([]))

    def test_one_colour_is_that_colour(self):
        self._expect((250, 245, 240), image_tools.get_most_common_edge_colour(
            self._page((10, (250, 245, 240)))))

    def test_near_shades_are_counted_together(self):
        """Three greys a shade apart outnumber the one red that is
        commoner than any of them alone."""
        page = self._page((4, (201, 201, 201)), (3, (199, 200, 200)),
                          (3, (202, 199, 200)), (5, (200, 30, 30)))
        self._expect((201, 201, 201),
                     image_tools.get_most_common_edge_colour(page))

    def test_of_two_pages_the_outer_edges_are_read(self):
        """The left of the first page and the right of the second, and
        not the second page's left, which is where the two meet."""
        blue, green, red = (20, 40, 200), (20, 200, 40), (200, 20, 20)
        first = self._page((5, blue), (5, green))
        # Two columns deep, as the edge is: its left column red, its
        # right blue.
        image = Image.new('RGB', (4, 10))
        image.putdata([red, red, blue, blue] * 10)
        second = image_tools.pil_to_pixbuf(image)
        self._expect(blue,
                     image_tools.get_most_common_edge_colour([first, second]))

    def test_a_group_is_counted_whole_whatever_lies_between_its_shades(self):
        """Sorted by colour, a shade of another group can fall between
        two of one group's; the group was then counted in two halves and
        lost to a smaller one."""
        page = self._page((3, (186, 0, 0)), (4, (187, 100, 0)),
                          (3, (188, 0, 0)))
        self._expect((186, 0, 0), image_tools.get_most_common_edge_colour(page))

    def test_two_pages_are_read_at_their_outer_edges(self):
        white = self._page((10, (255, 255, 255)))
        black = self._page((10, (0, 0, 0)))
        wide = Image.new('RGB', (10, 10), (0, 0, 0))
        wide.paste((255, 255, 255), (0, 0, 2, 10))
        left = image_tools.pil_to_pixbuf(wide)
        self._expect((255, 255, 255),
                     image_tools.get_most_common_edge_colour((left, white)))
        self._expect((0, 0, 0),
                     image_tools.get_most_common_edge_colour((black, black)))


class RawExifProfileTest(MComixTest):

    """The orientation ImageMagick writes into a PNG as a text chunk,
    "Raw profile type exif", in hex, rather than as an eXIf chunk."""

    @staticmethod
    def _profile(orientation=6, header='exif', size=None, hexdata=None):
        exif = Image.Exif()
        exif[0x0112] = orientation
        data = exif.tobytes()
        return '\n%s\n%8d\n%s\n' % (
            header, len(data) if size is None else size,
            data.hex() if hexdata is None else hexdata)

    def _pixbuf(self, profile):
        pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 4, 2)
        pixbuf.set_option('tEXt::Raw profile type exif', profile)
        return pixbuf

    def test_the_turn_is_read_out_of_the_profile(self):
        self.assertEqual(90, image_tools.get_implied_rotation(
            self._pixbuf(self._profile(6))))
        self.assertEqual(270, image_tools.get_implied_rotation(
            self._pixbuf(self._profile(8))))

    def test_a_profile_that_does_not_hold_up_turns_nothing(self):
        for name, profile in (
                ('another header', self._profile(header='iptc')),
                ('a size that does not match', self._profile(size=3)),
                ('something other than hex', self._profile(hexdata='xyz')),
                ('too few lines', '\nexif\n')):
            with self.subTest(name):
                self.assertEqual(0, image_tools.get_implied_rotation(
                    self._pixbuf(profile)))


class WebPDecoderTest(MComixTest):

    """Which decoder load_pixbuf() asks first for a WebP page.

    PIL decodes a lossy WebP in half the time gdk-pixbuf takes here, and
    a lossless one more slowly (upstream bug 160 measured WebP pages at
    2.7 times the cost of the same pages as PNG).
    """

    def _saved(self, name, **options):
        image = Image.new('RGB', (64, 48), (200, 30, 30))
        ImageDraw.Draw(image).rectangle((0, 24, 63, 47), fill=(30, 30, 200))
        if options.pop('alpha', False):
            image = image.convert('RGBA')
            image.putalpha(200)
        path = os.path.join(self.tmp_dir, name)
        image.save(path, **options)
        return path

    def _loaded(self, path):
        """The pixbuf load_pixbuf() makes of <path>, and whether
        gdk-pixbuf was asked for it."""
        with unittest.mock.patch.object(
                image_tools.GdkPixbuf.Pixbuf, 'new_from_file',
                wraps=GdkPixbuf.Pixbuf.new_from_file) as gdk:
            pixbuf = image_tools.load_pixbuf(path)
        return pixbuf, gdk.called

    def test_a_lossy_webp_goes_to_pil(self):
        for name, options in (('lossy.webp', {'quality': 90}),
                              ('alpha.webp', {'quality': 90, 'alpha': True})):
            with self.subTest(name=name):
                pixbuf, asked_gdk = self._loaded(self._saved(name, **options))
                self.assertFalse(asked_gdk)
                self.assertEqual((64, 48), (pixbuf.get_width(),
                                            pixbuf.get_height()))

    def test_a_lossless_webp_stays_with_gdk_pixbuf(self):
        pixbuf, asked_gdk = self._loaded(
            self._saved('lossless.webp', lossless=True))
        self.assertTrue(asked_gdk)
        self.assertEqual((64, 48), (pixbuf.get_width(), pixbuf.get_height()))

    def test_other_formats_stay_with_gdk_pixbuf(self):
        for name in ('page.png', 'page.jpg'):
            with self.subTest(name=name):
                _pixbuf, asked_gdk = self._loaded(self._saved(name))
                self.assertTrue(asked_gdk)


class AvifThroughPluginTest(unittest.TestCase):

    """pillow-avif-plugin stands in where Pillow cannot read AVIF itself
    (upstream patch 60)."""

    def _ask(self, pillow_reads, plugin_installed):
        imported = []

        def check_module(name):
            if pillow_reads is None:
                raise ValueError('Unknown module %s' % name)
            return pillow_reads

        def import_module(name):
            imported.append(name)
            if not plugin_installed:
                raise ImportError(name)

        with unittest.mock.patch.object(image_tools.features, 'check_module',
                                        check_module), \
                unittest.mock.patch.object(image_tools.importlib,
                                           'import_module', import_module):
            answer = image_tools._avif_through_plugin()
        return answer, imported

    def test_a_pillow_that_reads_avif_is_left_alone(self):
        self.assertEqual((False, []), self._ask(True, True))

    def test_a_pillow_built_without_libavif_takes_the_plugin(self):
        self.assertEqual((True, ['pillow_avif']), self._ask(False, True))

    def test_a_pillow_older_than_avif_takes_the_plugin(self):
        self.assertEqual((True, ['pillow_avif']), self._ask(None, True))

    def test_without_the_plugin_nothing_changes(self):
        self.assertEqual((False, ['pillow_avif']), self._ask(None, False))

# vim: expandtab:sw=4:ts=4
