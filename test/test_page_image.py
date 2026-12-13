import gc
import os
import statistics
import threading
import time
import unittest.mock
import weakref

from gi.repository import Gdk
from PIL import Image

from . import MComixTest, get_testfile_path, pump, solid_pixbuf, wait_for

from mcomix import animation
from mcomix import image_tools
from mcomix import page_image
from mcomix.page_image import PageImage


def get_image_path(basename):
    return get_testfile_path('images', basename)


#: How long each frame of a quick animation lasts, in milliseconds.
QUICK_FRAME = 40


def quick_animation(directory):
    """An animated GIF of five frames of QUICK_FRAME each, written into
    <directory>.  animated.gif shows its first frame for a second, so
    seeing that nothing more was drawn took two seconds of waiting."""
    path = os.path.join(directory, 'quick.gif')
    frames = [Image.new('RGB', (8, 8), colour)
              for colour in ('red', 'green', 'blue', 'white', 'black')]
    frames[0].save(path, save_all=True, append_images=frames[1:],
                   duration=QUICK_FRAME, loop=0)
    return path


class PageImageTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.image = PageImage()
        self.window = self.window_holding(self.image)

    def tearDown(self):
        # An animation is decoded in a thread of its own which runs until
        # the page is replaced or cleared, and destroying the window is
        # neither: a test that leaves one animating leaves its thread
        # decoding for the rest of the suite.
        self.image.clear()
        super().tearDown()

    def test_a_page_is_drawn_at_its_own_size(self):
        pixbuf = image_tools.load_pixbuf(get_image_path('blue.png'))
        self.image.show_pixbuf(pixbuf)
        paintable = self.image.get_paintable()
        self.assertEqual((paintable.get_intrinsic_width(),
                          paintable.get_intrinsic_height()), (100, 100))
        # Gtk.Image would have asked for an icon's worth of room.
        self.assertEqual(self.image.get_preferred_size()[1].width, 100)

    def test_a_page_keeps_the_pixels_it_was_given(self):
        pixbuf = image_tools.load_pixbuf(get_image_path('blue.png'))
        texture = image_tools.pixbuf_to_texture(pixbuf)
        self.assertTextureMatches(texture, pixbuf)

    def test_a_transparent_page_keeps_its_alpha(self):
        pixbuf = image_tools.load_pixbuf(
            get_image_path('pattern-transparent-rgba.png'))
        self.assertTrue(pixbuf.get_has_alpha())
        texture = image_tools.pixbuf_to_texture(pixbuf)
        self.assertTextureMatches(texture, pixbuf)

    def test_an_animated_page_advances_on_its_own(self):
        animation = image_tools.load_pixbuf(get_image_path('animated.gif'))
        self.assertTrue(image_tools.is_animation(animation))
        self.image.show_pixbuf(animation)
        paintable = self.image.get_paintable()
        self.assertIsNotNone(paintable)
        # The paintable stays; only what it draws changes, so that a
        # frame damages the page rather than the whole window.
        frames = []
        paintable.connect('invalidate-contents',
                          lambda *args: frames.append(1))
        wait_for(lambda: bool(frames))
        self.assertTrue(frames,
                        'the animation never advanced past its first frame')
        self.assertIs(self.image.get_paintable(), paintable,
                      'a frame replaced the paintable, which lays out anew')

    def test_an_animation_is_drawn_at_the_size_the_page_was_laid_out_at(self):
        # Animations skipped the fit and zoom modes, so every frame was
        # drawn at the full size of the picture and uploaded whole,
        # however small the window.
        animation = image_tools.load_pixbuf(get_image_path('animated.gif'))
        self.image.show_pixbuf(animation, (64, 48))
        paintable = self.image.get_paintable()
        self.assertEqual((paintable.get_intrinsic_width(),
                          paintable.get_intrinsic_height()), (64, 48))
        # And it stays that size as the animation runs, so that no frame
        # ever asks the window to be laid out again.
        resized = []
        frames = []
        paintable.connect('invalidate-size', lambda *args: resized.append(1))
        paintable.connect('invalidate-contents',
                          lambda *args: frames.append(1))
        wait_for(lambda: bool(frames))
        self.assertTrue(frames, 'the animation never advanced')
        self.assertFalse(resized, 'a frame asked for a new size')
        self.assertEqual((paintable.get_intrinsic_width(),
                          paintable.get_intrinsic_height()), (64, 48))

    def test_the_frames_are_closed_when_the_animation_stops(self):
        frames = unittest.mock.Mock(spec=animation.Frames)
        frames.ahead = True
        playback = unittest.mock.Mock()
        playback.is_stopped.return_value = True
        page_image._decode(frames, playback, weakref.ref(self.image))
        frames.close.assert_called_once_with()

    def test_an_animation_always_has_a_next_frame_coming(self):
        # A loader that has decoded nothing yet reports the same "no
        # more frames" a finished animation does, and taking it at its
        # word left the page standing still until something else redrew
        # it - seconds, on a slow first frame.
        animation = image_tools.load_pixbuf(get_image_path('animated.gif'))
        self.assertTrue(image_tools.is_animation(animation))
        self.image.show_pixbuf(animation)
        self.assertIsNotNone(self.image._worker,
                             'nothing is decoding the next frame')

    def test_one_picture_waits_for_nothing(self):
        still = image_tools.load_pixbuf(get_image_path('blue.png'))
        self.assertFalse(image_tools.is_animation(still))
        self.image.show_pixbuf(still)
        self.assertIsNone(self.image._worker,
                          'a single picture left a thread running')

    def _ended(self, worker):
        """Wait for the decoder thread <worker> to end, then deliver
        whatever frame it had handed the main loop before it did: after
        that nothing more can come, so no while has to be waited out."""
        worker.join(5)
        self.assertFalse(worker.is_alive(), 'the decoder went on')
        pump()

    def _parking(self):
        """An event set once the decoder of the page on screen parks on
        a pause: there it waits with no time limit, for nothing but the
        main thread."""
        condition = self.image._playback._condition
        parked = threading.Event()
        real_wait = condition.wait

        def wait(timeout=None):
            if timeout is None:
                parked.set()
            return real_wait(timeout)
        condition.wait = wait
        return parked

    def test_a_still_page_stops_the_animation_before_it(self):
        animation = image_tools.load_pixbuf(quick_animation(self.tmp_dir))
        self.image.show_pixbuf(animation)
        worker = self.image._worker
        self.image.show_pixbuf(image_tools.load_pixbuf(get_image_path('blue.png')))
        still = self.image.get_paintable()
        self._ended(worker)
        self.assertIs(self.image.get_paintable(), still,
                      'the page went on animating after it had been replaced')

    def test_clearing_a_page_stops_the_animation(self):
        animation = image_tools.load_pixbuf(quick_animation(self.tmp_dir))
        self.image.show_pixbuf(animation)
        worker = self.image._worker
        self.image.clear()
        self.assertIsNone(self.image.get_paintable())
        self._ended(worker)
        self.assertIsNone(self.image.get_paintable(),
                          'the page went on animating after it was cleared')

    def test_decoding_a_frame_does_not_add_to_the_wait_for_it(self):
        # Waiting the frame out and only then decoding the next one
        # makes a page as slow as the two together.  A page-sized
        # animation costs about as long to decode as a frame is allowed
        # to last, so thirty frames a second came out as fifteen; with
        # the wait counted from when the frame was due, decoding it is
        # paid for once rather than twice.
        delay = 40
        frames = _SlowFrames(50, delay)
        original = animation.frames
        animation.frames = lambda *args: frames
        try:
            animated = image_tools.load_pixbuf(
                get_image_path('animated.gif'))
            self.image.show_pixbuf(animated)
            drawn = []
            self.image.get_paintable().connect(
                'invalidate-contents', lambda *args: drawn.append(1))
            wait_for(lambda: len(frames.started) > 10, seconds=3)
        finally:
            animation.frames = original
        started, costs = list(frames.started), list(frames.costs)
        self.assertGreater(len(started), 10, 'the page did not animate')
        self.assertTrue(drawn, 'no frame reached the page')
        # From one decode starting to the next, against what the decode
        # itself took as measured here: 50 ms against 50, and 90 with
        # the frame waited out first.  Not a count of frames drawn in a
        # second by the clock, which a slow machine lowers whatever the
        # page does: held to 25 of 33, it came to 23 on the Windows
        # runner.  The decode is the longer of the two, so the wait for
        # the frame is over when it ends and no timer comes into it.
        period = statistics.median(
            later - sooner for sooner, later in zip(started, started[1:]))
        cost = statistics.median(costs)
        self.assertLess(
            period, cost + delay / 2000,
            'the page paid for decoding each frame on top of showing it')

    def assertTextureMatches(self, texture, pixbuf):
        """<texture> holds the pixels of <pixbuf>.

        Gdk.pixbuf_get_from_texture(), which read them back as a pixbuf
        of their own, is deprecated as of GTK 4.10.  A
        Gdk.TextureDownloader is what reads a texture out now, and it is
        asked for the format to read it in - straight RGBA rather than
        the premultiplied BGRA that download() has always answered with.
        """
        self.assertEqual((texture.get_width(), texture.get_height()),
                         (pixbuf.get_width(), pixbuf.get_height()))
        downloader = Gdk.TextureDownloader.new(texture)
        downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
        data, stride = downloader.download_bytes()
        self.assertEqual(data.get_data(), self._as_rgba(pixbuf, stride))

    @staticmethod
    def _as_rgba(pixbuf, stride):
        """<pixbuf> as the rows of RGBA a texture downloads as."""
        pixels = pixbuf.get_pixels()
        channels = pixbuf.get_n_channels()
        rowstride = pixbuf.get_rowstride()
        out = bytearray()
        for y in range(pixbuf.get_height()):
            row = y * rowstride
            for x in range(pixbuf.get_width()):
                offset = row + x * channels
                out.extend(pixels[offset:offset + 3])
                out.append(pixels[offset + 3] if channels == 4 else 255)
            # Whatever the downloader pads each row out to.
            out.extend(b'\x00' * (stride - pixbuf.get_width() * 4))
        return bytes(out)

    # -- Pausing an animated page (upstream feature request 11) ---------

    def _frames_of(self, paintable):
        frames = []
        paintable.connect('invalidate-contents',
                          lambda *args: frames.append(1))
        return frames

    def test_a_paused_animation_draws_no_more_frames(self):
        self.image.show_pixbuf(
            image_tools.load_pixbuf(quick_animation(self.tmp_dir)))
        self.assertTrue(self.image.is_animating())
        parked = self._parking()
        self.image.set_paused(True)
        self.assertTrue(self.image.is_paused())
        self.assertTrue(wait_for(parked.is_set),
                        'the decoder did not stop for the pause')
        # A frame already handed to the main loop may still arrive.
        pump()
        frames = self._frames_of(self.image.get_paintable())
        pump()
        self.assertEqual([], frames, 'a paused animation went on')

    def test_a_resumed_animation_goes_on(self):
        self.image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('animated.gif')))
        self.image.set_paused(True)
        pump()
        frames = self._frames_of(self.image.get_paintable())
        self.image.set_paused(False)
        self.assertFalse(self.image.is_paused())
        wait_for(lambda: bool(frames))
        self.assertTrue(frames, 'the animation stayed paused')

    def test_the_same_page_drawn_again_stays_paused(self):
        """A zoom or a resize draws the page again, which is no reason
        for it to start running."""
        pixbuf = image_tools.load_pixbuf(get_image_path('animated.gif'))
        self.image.show_pixbuf(pixbuf)
        self.image.set_paused(True)
        self.image.show_pixbuf(pixbuf, (64, 48))
        self.assertTrue(self.image.is_paused())

    def test_another_page_starts_running(self):
        self.image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('animated.gif')))
        self.image.set_paused(True)
        self.image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('blue.png')))
        self.assertFalse(self.image.is_animating())
        self.image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('animated.gif')))
        self.assertFalse(self.image.is_paused())

    def test_stopping_a_paused_animation_ends_its_thread(self):
        self.image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('animated.gif')))
        # A stop that did not wake the parked decoder would leave it
        # there: wait for it to be there rather than for a guessed while.
        parked = self._parking()
        self.image.set_paused(True)
        worker = self.image._worker
        self.assertTrue(wait_for(parked.is_set))
        self.image.clear()
        worker.join(5)
        self.assertFalse(worker.is_alive(),
                         'a paused decoder did not notice the stop')

    def test_a_page_dropped_while_playing_goes_here_and_stops_it(self):
        """The decoding thread held the page, so a page dropped without
        being cleared was freed on that thread when it next let go, and
        GTK frees nothing safely off the main thread; nor did the thread
        ever stop, since nothing told it to."""
        image = PageImage()
        image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('animated.gif')))
        worker = image._worker
        freed = []
        weakref.finalize(
            image, lambda: freed.append(threading.current_thread()))
        del image
        gc.collect()
        self.assertEqual([threading.main_thread()], freed)
        worker.join(5)
        self.assertFalse(worker.is_alive())


class AnimationSpeedTest(MComixTest):

    """Animated pages played faster or slower (upstream feature request
    11): a frame's time divided by the speed."""

    def _dues(self, speed, frames=4):
        """When the decoder asks for each of <frames> frames of 400 ms,
        with the page set to <speed>, and waiting costing nothing."""

        class Frames(animation.Frames):
            ahead = True

            def next(self):
                return object(), 400

        image = PageImage()
        image.set_speed(speed)
        playback = page_image._Playback()
        playback.speed = image._speed
        dues = []

        def wait_until(due):
            dues.append(due)
            if len(dues) == frames:
                playback.stop()
                return None
            return due

        playback.wait_until = wait_until
        page_image._decode(Frames(), playback, weakref.ref(image))
        pump()
        return [round(later - earlier, 3)
                for earlier, later in zip(dues, dues[1:])]

    def test_a_faster_page_waits_less_for_each_frame(self):
        self.assertEqual([0.4] * 3, self._dues(1.0))
        self.assertEqual([0.1] * 3, self._dues(4.0))
        self.assertEqual([1.6] * 3, self._dues(0.25))

    def test_a_page_playing_takes_a_new_speed_at_once(self):
        image = PageImage()
        image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('animated.gif')))
        self.addCleanup(image.clear)
        self.assertEqual(1.0, image._playback.speed)
        image.set_speed(3.0)
        self.assertEqual(3.0, image._playback.speed)

    def test_a_page_shown_later_keeps_the_speed(self):
        image = PageImage()
        image.set_speed(2.0)
        image.show_pixbuf(
            image_tools.load_pixbuf(get_image_path('animated.gif')))
        self.addCleanup(image.clear)
        self.assertEqual(2.0, image._playback.speed)


class DecoderEndsTest(MComixTest):

    """How the thread that decodes the frames goes on and how it ends,
    driven here on the test's own thread with frames made up for it."""

    def _decode(self, frames, stop_after_waits=3, stop_while_waiting=False):
        """Run the decoder over <frames>; answer with what happened in
        order ('wait', 'next', 'shown') and the playback."""
        events = []
        playback = page_image._Playback()

        def wait_until(due):
            events.append('wait')
            if events.count('wait') >= stop_after_waits:
                playback.stop()
                return None if not stop_while_waiting else due
            return due

        playback.wait_until = wait_until
        frames.events = events
        with unittest.mock.patch.object(
                page_image.GLib, 'idle_add',
                lambda *args: events.append('shown')):
            page_image._decode(frames, playback, weakref.ref(PageImage()))
        return events

    @staticmethod
    def _frames(ahead, delays):
        class Frames(animation.Frames):
            def next(self):
                self.events.append('next')
                delay = next(delays)
                if isinstance(delay, Exception):
                    raise delay
                return object(), delay

        Frames.ahead = ahead
        delays = iter(delays)
        return Frames()

    def test_a_decoder_that_cannot_work_ahead_waits_before_each_frame(self):
        """The gdk-pixbuf iterator only has the frame due now."""
        self.assertEqual(['wait', 'next', 'shown', 'wait', 'next', 'shown',
                          'wait'],
                         self._decode(self._frames(False, [100] * 5)))

    def test_one_that_can_works_before_it_waits(self):
        self.assertEqual(['next', 'wait', 'shown', 'next', 'wait', 'shown',
                          'next', 'wait'],
                         self._decode(self._frames(True, [100] * 5)))

    def test_a_frame_that_cannot_be_decoded_ends_the_animation(self):
        self.assertEqual(['next', 'wait', 'shown', 'next'], self._decode(
            self._frames(True, [100, ValueError('broken frame')])))

    def test_an_animation_that_does_not_go_round_again_ends(self):
        self.assertEqual(['next', 'wait', 'shown', 'next'], self._decode(
            self._frames(True, [100, 0])))

    def test_a_frame_decoded_as_the_animation_stops_is_not_shown(self):
        self.assertEqual(['next', 'wait'], self._decode(
            self._frames(True, [100] * 3), stop_after_waits=1,
            stop_while_waiting=True))


class _SlowFrames(animation.Frames):

    """A decoder that takes about as long as the frame it decodes."""

    ahead = True

    def __init__(self, cost, delay):
        self._cost = cost
        self._delay = delay
        #: When each decode began and how long it took, in seconds.
        self.started = []
        self.costs = []
        self._texture = image_tools.pixbuf_to_texture(solid_pixbuf(4, 4, 0))

    def next(self):
        began = time.perf_counter()
        time.sleep(self._cost / 1000.0)
        self.started.append(began)
        self.costs.append(time.perf_counter() - began)
        return self._texture, self._delay

# vim: expandtab:sw=4:ts=4
