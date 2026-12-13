"""The on-screen display, the fullscreen page counter and the Leave
fullscreen button.

_scale_font() is the only arithmetic in the OSD: the rest of it lays
out a box and draws it.  None of them reads more off the window than
its canvas, its size, how far it is scrolled and whether it fills the
screen, so a stand-in window exercises them without a real one.
"""

import types
from unittest import mock

import cairo
from gi.repository import Gdk, Graphene, Gsk, Gtk
from gi.repository import Pango

from . import MComixTest

from mcomix import osd
from mcomix.osd import LeaveFullscreenButton, OnScreenDisplay, PageCounter
from mcomix.preferences import prefs


class ScaleFontTest(MComixTest):

    """What size the OSD settles on for a given width."""

    def setUp(self):
        super().setUp()
        # __init__ only stores the window, and _scale_font() never looks
        # at it, so the OSD needs no main window to be measured.
        self.osd = OnScreenDisplay(None)
        self.label = Gtk.Label()

    def _scaled(self, text, max_width):
        """The point size _scale_font() leaves behind for <text>."""
        layout = self.label.create_pango_layout(text)
        font = layout.get_context().get_font_description()
        if font is None:
            font = Pango.FontDescription()
        font.set_weight(Pango.Weight.BOLD)
        self.osd._scale_font(font, layout, max_width)
        return font.get_size() // Pango.SCALE

    def test_text_that_always_fits_reaches_the_largest_size(self):
        # SIZE_MAX is 60 and the docstring calls it a size that is
        # tried; the range that walks up to it used to stop at 55.
        self.assertEqual(60, self._scaled('1', 1 << 20))

    def test_the_font_the_layout_holds_is_the_one_returned(self):
        layout = self.label.create_pango_layout('1')
        font = layout.get_context().get_font_description()
        if font is None:
            font = Pango.FontDescription()
        self.osd._scale_font(font, layout, 1 << 20)
        described = layout.get_font_description()
        self.assertIsNotNone(described)
        self.assertEqual(font.get_size(), described.get_size())

    def test_text_that_never_fits_stays_at_the_smallest_size(self):
        # Every size is too wide, including the first, so the loop puts
        # back what the font came in with rather than a tried size.
        layout = self.label.create_pango_layout('a very long line indeed')
        font = layout.get_context().get_font_description()
        if font is None:
            font = Pango.FontDescription()
        before = font.get_size()
        self.osd._scale_font(font, layout, 1)
        self.assertEqual(before, font.get_size())


class DrawTest(MComixTest):

    """What the OSD draws over the pages: no test drew it before, since
    the canvas only runs its overlays when a frame is rendered."""

    def _rendered(self, text, rect, size=(200, 100)):
        """Draw the OSD of <text> at <rect>, render it over a <size>
        field of grey, and answer with the rendered texture."""
        overlays = {}
        page_area = types.SimpleNamespace(
            set_overlay=lambda name, draw: overlays.__setitem__(name, draw))
        osd = OnScreenDisplay(types.SimpleNamespace(page_area=page_area))
        layout = Gtk.Label().create_pango_layout(text)
        osd._draw_osd(layout, rect)
        self.assertEqual([OnScreenDisplay._OVERLAY], list(overlays))
        return self._render(overlays[OnScreenDisplay._OVERLAY], size)

    def _render(self, draw, size):
        """Render what <draw> puts on a snapshot over a <size> field of
        grey, and answer with the rendered texture."""
        snapshot = Gtk.Snapshot()
        field = Graphene.Rect().init(0, 0, *size)
        grey = Gdk.RGBA()
        grey.parse('#808080')
        snapshot.append_color(grey, field)
        draw(snapshot)
        renderer = Gsk.CairoRenderer()
        renderer.realize_for_display(Gdk.Display.get_default())
        self.addCleanup(renderer.unrealize)
        return renderer.render_texture(snapshot.to_node(), field)

    def _pixels(self, texture):
        """The texture's pixels, as rows of (red, green, blue)."""
        downloader = Gdk.TextureDownloader.new(texture)
        downloader.set_format(Gdk.MemoryFormat.R8G8B8)
        data, stride = downloader.download_bytes()
        data = data.get_data()
        return [[tuple(data[y * stride + 3 * x:y * stride + 3 * x + 3])
                 for x in range(texture.get_width())]
                for y in range(texture.get_height())]

    def test_the_box_is_black_and_drawn_where_it_is_asked(self):
        pixels = self._pixels(self._rendered('', (20, 30, 100, 40)))
        self.assertEqual((0, 0, 0), pixels[31][21])
        self.assertEqual((0, 0, 0), pixels[68][118])
        self.assertEqual((128, 128, 128), pixels[29][21])
        self.assertEqual((128, 128, 128), pixels[71][118])
        self.assertEqual((128, 128, 128), pixels[50][19])
        self.assertEqual((128, 128, 128), pixels[50][121])

    def test_the_page_counter_sits_on_a_box_the_page_shows_through(self):
        """The counter's box, in the lower right corner, is black at
        0.6: the grey under it comes through at 0.4."""
        counter = PageCounter(types.SimpleNamespace(
            get_visible_area_size=lambda: (200, 100),
            scroll_offset=lambda: (0, 0)))
        layout = Gtk.Label().create_pango_layout('')
        pixels = self._pixels(self._render(
            lambda snapshot: counter._draw(snapshot, layout), (200, 100)))
        for value in pixels[100 - PageCounter._MARGIN - 3][
                200 - PageCounter._MARGIN - 3]:
            self.assertAlmostEqual(0.4 * 128, value, delta=1)
        self.assertEqual((128, 128, 128),
                         pixels[100 - PageCounter._MARGIN + 3][190])

    def test_the_text_is_white_inside_the_box(self):
        # The drawing is clipped to the box, so text laid out anywhere
        # but at the box would not show at all: the box stands well
        # away from the origin for that to tell.
        pixels = self._pixels(self._rendered('MMMM', (100, 30, 90, 60)))
        # Near white rather than white: how much of a glyph comes out
        # at full white is the font renderer's to decide.
        white = [(x, y) for y, row in enumerate(pixels)
                 for x, pixel in enumerate(row) if min(pixel) > 200]
        self.assertTrue(white, 'no text was drawn in the box')
        self.assertTrue(all(100 <= x < 190 and 30 <= y < 90
                            for x, y in white))


class _StubPageArea:

    """The canvas, keeping the overlays laid on it and the texts laid
    out for them."""

    def __init__(self):
        self.overlays = {}
        self.laid = []
        self.texts = []
        self._label = Gtk.Label()

    def create_pango_layout(self, text):
        self.texts.append(text)
        return self._label.create_pango_layout(text)

    def set_overlay(self, name, draw):
        self.laid.append(name)
        self.overlays[name] = draw


class _StubWindow:

    """A fullscreen window showing page 3 of 10, scrolled by
    <offset>."""

    def __init__(self):
        self.page_area = _StubPageArea()
        self.offset = (0, 0)
        self.filehandler = types.SimpleNamespace(file_loaded=True)
        self.imagehandler = types.SimpleNamespace(
            get_number_of_pages=lambda: 10)

    def get_visible_area_size(self):
        return 800, 600

    def scroll_offset(self):
        return self.offset

    def is_fullscreen(self):
        return True

    def pages_read(self):
        return [3]


class ShowTest(MComixTest):

    """Where OnScreenDisplay.show() puts its box, and how long."""

    def setUp(self):
        super().setUp()
        self.window = _StubWindow()
        self.osd = OnScreenDisplay(self.window)

    def tearDown(self):
        self.osd.clear()
        super().tearDown()

    def test_long_text_is_wrapped_and_its_blank_lines_kept(self):
        self.osd.show('word ' * 30 + '\n\nnext')
        text = self.window.page_area.texts[-1]
        self.assertTrue(all(len(line) <= 70 for line in text.split('\n')),
                        text)
        self.assertIn('word\n\nnext', text)

    def test_the_box_follows_the_scrolled_view(self):
        self.osd.show('Page 3')
        unscrolled = self.osd._last_osd_rect
        self.window.offset = (100, 50)
        self.osd.show('Page 3')
        x, y, width, height = unscrolled
        self.assertEqual((x + 100, y + 50, width, height),
                         self.osd._last_osd_rect)

    def test_the_box_goes_after_a_while_or_when_cleared(self):
        self.osd.show('Page 3')
        self.assertIsNotNone(self.window.page_area.overlays['osd'])
        self.assertTrue(self.osd._timer.running)
        self.osd.clear()
        self.assertIsNone(self.window.page_area.overlays['osd'])
        self.assertIsNone(self.osd._last_osd_rect)
        self.assertFalse(self.osd._timer.running)


class PageCounterUpdateTest(MComixTest):

    """When the fullscreen page counter is drawn again."""

    def setUp(self):
        super().setUp()
        self.window = _StubWindow()
        self.counter = PageCounter(self.window)

    def tearDown(self):
        self.counter._hide()
        super().tearDown()

    def test_the_same_pages_are_drawn_again_only_when_asked(self):
        with mock.patch.dict(prefs, {'page counter': PageCounter.ALWAYS,
                                     'page counter clock': False}):
            self.counter.update()
            laid = len(self.window.page_area.laid)
            self.counter.update()
            self.assertEqual(laid, len(self.window.page_area.laid))
            self.counter.update(again=True)
            self.assertEqual(laid + 1, len(self.window.page_area.laid))
        self.assertEqual('3 / 10', self.counter.text())

    def test_the_clock_is_kept_only_while_the_counter_stays(self):
        with mock.patch.dict(prefs, {'page counter': PageCounter.ALWAYS,
                                     'page counter clock': True}):
            self.counter.update()
            self.assertTrue(self.counter._clock.running)
            self.assertFalse(self.counter._timer.running)
        self.counter._hide()
        with mock.patch.dict(prefs, {'page counter': PageCounter.AFTER_TURN,
                                     'page counter clock': True}):
            self.counter.update(again=True)
            self.assertFalse(self.counter._clock.running)
            self.assertTrue(self.counter._timer.running)

    def test_the_counter_stays_in_the_corner_of_the_scrolled_view(self):
        boxes = []

        def black_box(snapshot, rect, alpha):
            boxes.append(rect)
            return cairo.Context(
                cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))

        layout = self.window.page_area.create_pango_layout('3 / 10')
        with mock.patch.object(osd, '_black_box', black_box):
            self.counter._draw(None, layout)
            self.window.offset = (100, 50)
            self.counter._draw(None, layout)
        x, y, width, height = boxes[0]
        self.assertEqual((x + 100, y + 50, width, height), boxes[1])


class LeaveFullscreenButtonTest(MComixTest):

    """The pointer on the Leave fullscreen button keeps it there."""

    def setUp(self):
        super().setUp()
        self.button = LeaveFullscreenButton(_StubWindow())
        patched = mock.patch.dict(prefs, {'pointer hide delay': 1000})
        patched.start()
        self.addCleanup(patched.stop)

    def tearDown(self):
        self.button.release()
        super().tearDown()

    def test_the_button_stays_while_the_pointer_is_on_it(self):
        self.button.pointer_moved()
        self.assertTrue(self.button.widget.get_visible())
        self.button._entered(None, 0, 0)
        self.button._time_up()
        self.assertTrue(self.button.widget.get_visible())
        self.button._timer.stop()
        # Leaving starts the wait again.
        self.button._left(None)
        self.assertTrue(self.button._timer.running)
        self.button._time_up()
        self.assertFalse(self.button.widget.get_visible())

    def test_a_new_delay_waits_again_only_with_the_pointer_off_it(self):
        self.button.pointer_moved()
        self.button._entered(None, 0, 0)
        self.button._timer.stop()
        self.button.delay_changed()
        self.assertFalse(self.button._timer.running)
        self.button._left(None)
        self.button._timer.stop()
        self.button.delay_changed()
        self.assertTrue(self.button._timer.running)
