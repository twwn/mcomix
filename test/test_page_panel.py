"""The panels the main window lays over its pages (page_panel.PagePanel):
what one greys and holds back while it is shown, where the keyboard goes,
and how a panel that takes the pages' place stands to one that leaves
them in view."""

import unittest.mock

from gi.repository import Gdk, Gtk

from . import MComixTest, descendants, key_typed, pump
from .test_key_press import _Controller, bindings_recorded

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


class _TwoButtons(_Covering):

    """A panel with two things in it that take the keyboard."""

    def __init__(self, window):
        super().__init__(window)
        self.second = Gtk.Button(label='Second')
        self.append(self.second)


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

    def _menu_bar_popovers(self):
        """The menus of the menu bar's items, File's first."""
        return [widget for widget in descendants(self.window.menubar)
                if isinstance(widget, Gtk.PopoverMenu)
                and widget.get_parent().get_parent() is self.window.menubar]

    def test_a_menu_of_the_menu_bar_gives_the_keyboard_back(self):
        """GTK leaves the keyboard on the menu bar once one of its menus
        shuts, where the keys of a panel that answers only while it has
        the keyboard stopped answering."""
        panel = self.window.show_panel(_Covering)
        pump()
        self.assertIs(panel.button, self.window.get_focus())
        menu = self._menu_bar_popovers()[0]
        menu.popup()
        pump()
        self.assertTrue(menu.get_visible())
        menu.popdown()
        pump()
        self.assertIs(panel.button, self.window.get_focus())
        self.assertTrue(self.window.panel_has_keyboard())

    def test_the_keyboard_on_the_menu_bar_is_left_while_a_menu_is_open(self):
        """F10 puts the keyboard on the first item, then opens its menu:
        the menu keeps it."""
        self.window.show_panel(_Covering)
        pump()
        menu = self._menu_bar_popovers()[0]
        item = menu.get_parent()
        self.assertTrue(item.grab_focus())
        menu.popup()
        pump()
        focus = self.window.get_focus()
        self.assertTrue(focus is item or focus.is_ancestor(menu),
                        'the keyboard was taken from the open menu')
        menu.popdown()

    def test_the_keyboard_f10_puts_on_the_menu_bar_stays(self):
        """F10 puts the keyboard on the first item with no menu open:
        only a menu that shuts gives it back."""
        self.window.show_panel(_Covering)
        pump()
        item = self._menu_bar_popovers()[0].get_parent()
        self.assertTrue(item.grab_focus())
        pump()
        self.assertIs(item, self.window.get_focus())

    def _put_the_menu_bar_away(self):
        """Have fullscreen hide the menu bar while it has the keyboard, as
        View > Fullscreen chosen with the mouse does."""
        prefs['hide all in fullscreen'] = True
        self.assertTrue(
            self._menu_bar_popovers()[0].get_parent().grab_focus())
        fullscreen = unittest.mock.patch.object(
            self.window, 'is_fullscreen', return_value=True)
        fullscreen.start()
        self.addCleanup(fullscreen.stop)
        self.window.follow_hiding()
        self.window.draw_image()
        pump()
        self.assertFalse(self.window.menubar.get_visible())

    def test_the_menu_bar_put_away_gives_a_panel_the_keyboard(self):
        panel = self.window.show_panel(_Covering)
        pump()
        self._put_the_menu_bar_away()
        self.assertIs(panel.button, self.window.get_focus())

    def test_the_menu_bar_put_away_gives_the_pages_the_keyboard(self):
        """Over the pages the window itself takes the keys, with nothing
        in it focused."""
        self._put_the_menu_bar_away()
        self.assertIsNone(self.window.get_focus())

    def test_tab_goes_round_the_panel_and_shows_nothing(self):
        """Tab showed the page information at every press, and the walk
        left the panel, where Tab is the window's key."""
        executed = bindings_recorded(self, self.window)
        panel = self.window.show_panel(_TwoButtons)
        pump()
        self.assertIs(panel.button, self.window.get_focus())
        shift = Gdk.ModifierType.SHIFT_MASK
        for keyval, state, focus in (
                (Gdk.KEY_Tab, Gdk.ModifierType(0), panel.second),
                (Gdk.KEY_Tab, Gdk.ModifierType(0), panel.button),
                (Gdk.KEY_ISO_Left_Tab, shift, panel.second),
                (Gdk.KEY_ISO_Left_Tab, shift, panel.button)):
            keycode, typed = key_typed(self.window, keyval, state)
            self.assertEqual(Gdk.EVENT_STOP, panel._key_left(
                _Controller(), typed, keycode, state))
            self.assertIs(focus, self.window.get_focus())
        self.assertEqual([], executed)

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
