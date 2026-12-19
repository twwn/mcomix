"""The panels the main window lays over its pages (page_panel.PagePanel):
what one greys and holds back while it is shown, where the keyboard goes,
and how a panel that takes the pages' place stands to one that leaves
them in view."""

from gi.repository import Gdk, Gtk

from . import MComixTest, key_typed, pump
from .test_key_press import _Controller

from mcomix import page_panel
from mcomix.preferences import prefs


class _Covering(page_panel.PagePanel):

    """A panel in the pages' place, holding back one turn of the page."""

    greys = frozenset(('rotate_90',))
    waits = frozenset(('rotate_90',))

    def __init__(self, window):
        super().__init__(window)
        self.button = Gtk.Button(label='Covering')
        self.append(self.button)
        self.hooks = []

    def opened(self):
        self.hooks.append('opened')

    def closed(self):
        self.hooks.append('closed')


class _Floating(_Covering):

    """A panel that leaves the pages in view and holds back nothing."""

    covers_pages = False
    greys = frozenset()
    waits = frozenset()


class PagePanelTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.open_main_window_on_a_book()

    def tearDown(self):
        self.close_main_window()
        super().tearDown()

    def _sensitive(self, name):
        return self.window.uimanager.actions.get_action(name).get_sensitive()

    def _press_r(self):
        """Press R, which turns the page, as a panel hands on a key
        nothing in it took."""
        keycode, typed = key_typed(self.window, Gdk.KEY_r)
        self.window.event_handler.shortcut_key_press(
            _Controller(), typed, keycode, Gdk.ModifierType(0))

    def test_a_panel_greys_what_it_names_until_it_is_hidden(self):
        self.assertTrue(self._sensitive('rotate_90'))
        panel = self.window.show_panel(_Covering)
        self.assertIs(panel, self.window.panel_shown(_Covering))
        self.assertEqual(['opened'], panel.hooks)
        self.assertFalse(self._sensitive('rotate_90'))
        self.assertTrue(self._sensitive('rotate_180'),
                        'a panel greys only what it names')

        self.window.hide_panel(_Covering)
        self.assertIsNone(self.window.panel_shown(_Covering))
        self.assertIs(panel, self.window.built_panel(_Covering),
                      'a hidden panel is kept for its next showing')
        self.assertEqual(['opened', 'closed'], panel.hooks)
        self.assertTrue(self._sensitive('rotate_90'))
        self.assertIs(panel, self.window.show_panel(_Covering))

    def test_a_key_it_names_waits_while_it_is_shown(self):
        prefs['rotation'] = 0
        self.window.show_panel(_Covering)
        self._press_r()
        self.assertEqual(0, prefs['rotation'])

        self.window.hide_panel(_Covering)
        self._press_r()
        self.assertEqual(90, prefs['rotation'],
                         'R does not turn the page, so this proves nothing')

    def test_the_keyboard_goes_in_and_comes_back_out(self):
        panel = self.window.show_panel(_Covering)
        pump()
        self.assertIs(panel.button, self.window.get_focus())
        self.assertTrue(self.window.panel_has_keyboard())

        self.window.hide_panel(_Covering)
        self.assertFalse(self.window.panel_has_keyboard())
        focus = self.window.get_focus()
        self.assertFalse(focus is not None and focus.is_ancestor(panel),
                         'the keyboard stayed in a hidden panel')

    def test_only_a_panel_in_the_pages_place_hides_the_sidebar(self):
        shown = self.window._should_toggle_be_visible('show thumbnails')
        self.assertTrue(shown, 'the sidebar is hidden already: no proof')
        self.window.show_panel(_Floating)
        self.assertTrue(
            self.window._should_toggle_be_visible('show thumbnails'))
        self.assertIsNone(self.window.covering_panel())

        covering = self.window.show_panel(_Covering)
        self.assertIs(covering, self.window.covering_panel())
        self.assertFalse(
            self.window._should_toggle_be_visible('show thumbnails'))

    def test_a_panel_in_the_pages_place_hides_those_shown_before(self):
        floating = self.window.show_panel(_Floating)
        self.window.show_panel(_Covering)
        self.assertFalse(floating.get_visible())
        self.assertEqual(['opened', 'closed'], floating.hooks)
        # One that leaves the pages in view hides nothing.
        self.window.show_panel(_Floating)
        self.assertIsNotNone(self.window.panel_shown(_Covering))


# vim: expandtab:sw=4:ts=4
