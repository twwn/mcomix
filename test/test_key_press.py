"""What a key press on the main window hands the keybinding manager.

The key controller is given a hardware keycode and the modifiers held,
and has to turn them into the accelerator a binding is written as:
lower case, with Shift only where it was not needed to type the key.
These go through the X server's own keymap, as a real key press does.
"""

import unittest.mock

from gi.repository import Gdk, Gtk

from . import MainWindowLaterTest, key_typed, pump, wait_for

from mcomix import clipboard
from mcomix import constants
from mcomix import edit_panel
from mcomix import keybindings
from mcomix.preferences import prefs


class _Controller:

    """The one thing the handler asks of its key controller."""

    def get_group(self):
        return 0


class _KeyPressWindowTest(MainWindowLaterTest):

    """A main window, and a way to press a key in it."""

    #: Preferences set before the window is made.
    WINDOW_PREFS: dict = {}

    def setUp(self):
        super().setUp()
        # The window's own keys, with no library shown: one shown has
        # the keyboard, and its covers or buttons hear a key first.
        prefs['show library without book'] = False
        prefs.update(self.WINDOW_PREFS)
        self.open_main_window()
        pump()

    def _press(self, keyval, state=Gdk.ModifierType(0)):
        """Press the key that types <keyval> unshifted, with <state> held."""
        keycode, typed = key_typed(self.window, keyval, state)
        return self.window.event_handler.key_press_event(
            _Controller(), typed, keycode, state)


def bindings_recorded(test, window):
    """Have <window>'s key bindings listed rather than carried out, for
    the rest of <test>; returns the list, of the key and modifiers each
    was looked up by."""
    executed = []
    manager = keybindings.keybinding_manager(window)
    patcher = unittest.mock.patch.object(
        manager, 'execute', side_effect=executed.append)
    patcher.start()
    test.addCleanup(patcher.stop)
    return executed


class _BindingsRecordedTest(_KeyPressWindowTest):

    """A main window whose key bindings are not carried out but listed,
    in self.executed, as the key and modifiers they were looked up by."""

    def setUp(self):
        super().setUp()
        self.executed = bindings_recorded(self, self.window)


class KeyPressTest(_BindingsRecordedTest):

    def test_shift_and_a_letter_is_the_lower_case_letter_with_shift(self):
        self._press(Gdk.KEY_n, Gdk.ModifierType.SHIFT_MASK)
        self.assertEqual([(Gdk.KEY_n, Gdk.ModifierType.SHIFT_MASK)],
                         self.executed)

    def test_shift_and_space_keeps_shift(self):
        self._press(Gdk.KEY_space, Gdk.ModifierType.SHIFT_MASK)
        self.assertEqual([(Gdk.KEY_space, Gdk.ModifierType.SHIFT_MASK)],
                         self.executed)

    def test_a_character_typed_with_shift_finds_its_binding_without_it(self):
        """Ctrl+? opens Keyboard shortcuts, and on a US layout ? is
        typed with Shift: the key arrived as Ctrl+Shift+question, and no
        binding is written with that Shift, so the key did nothing.  As
        GTK's own shortcuts do, a key with no case typed with Shift is
        looked up again without it when nothing has that Shift."""
        ctrl = Gdk.ModifierType.CONTROL_MASK
        self._press(Gdk.KEY_slash, ctrl | Gdk.ModifierType.SHIFT_MASK)
        self.assertEqual([(Gdk.KEY_question, ctrl)], self.executed)

    def test_plus_typed_with_shift_is_the_plus_binding(self):
        self._press(Gdk.KEY_equal, Gdk.ModifierType.SHIFT_MASK)
        self.assertEqual([(Gdk.KEY_plus, Gdk.ModifierType(0))],
                         self.executed)

    def test_the_modifiers_a_binding_is_looked_up_by(self):
        shift = Gdk.ModifierType.SHIFT_MASK
        for name, held, looked_up in (
                ('a plain letter', Gdk.ModifierType(0), 0),
                # Caps Lock types the letter in upper case, and a binding
                # is written in lower case: with it on, no letter key
                # reached its action.
                ('Caps Lock does not change a letter\'s binding',
                 Gdk.ModifierType.LOCK_MASK, 0),
                # Together they type the letter in lower case, which hid
                # that Shift was held at all.
                ('Caps Lock and Shift is still Shift',
                 Gdk.ModifierType.LOCK_MASK | shift, shift),
                ('a modifier no accelerator uses is left out',
                 Gdk.ModifierType.SUPER_MASK, 0)):
            with self.subTest(name):
                del self.executed[:]
                self._press(Gdk.KEY_n, held)
                self.assertEqual([(Gdk.KEY_n, looked_up)], self.executed)

    def test_the_keys_that_move_the_thumbnail_selection_are_kept(self):
        """Up, Down, Space and Enter would otherwise also move the
        thumbnail bar's selection."""
        for keyval in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_space,
                       Gdk.KEY_Return):
            with self.subTest(keyval=Gdk.keyval_name(keyval)):
                self.assertEqual(Gdk.EVENT_STOP, self._press(keyval))

    def test_control_equal_and_minus_zoom_as_in_other_programs(self):
        manager = keybindings.keybinding_manager(self.window)
        control = Gdk.ModifierType.CONTROL_MASK
        for keyval, action in ((Gdk.KEY_equal, 'zoom_in'),
                               (Gdk.KEY_minus, 'zoom_out')):
            self.executed.clear()
            self._press(keyval, control)
            # Which key types the character is the keymap's to say: on
            # Windows the first key for '-' is the keypad's, which turns
            # into KP_Subtract, as bound as the other.
            self.assertEqual(1, len(self.executed))
            self.assertIn(self.executed[0],
                          manager.get_bindings_for_action(action))
            self.assertIn((keyval, control),
                          manager.get_bindings_for_action(action))

    def test_the_keypad_has_the_keys_its_twins_have(self):
        """With NumLock off the keypad sends keys of its own, and the
        arrows turned the page with CTRL and not with ALT."""
        manager = keybindings.keybinding_manager(self.window)
        for action, key in (('delete', 'KP_Delete'),
                            ('delete_permanently', '<Shift>KP_Delete'),
                            ('previous_page_dynamic', '<Alt>KP_Left'),
                            ('next_page_dynamic', '<Alt>KP_Right'),
                            ('previous_page_ff_dynamic', '<Shift><Alt>KP_Left'),
                            ('next_page_ff_dynamic', '<Shift><Alt>KP_Right')):
            with self.subTest(key):
                self.assertIn(keybindings.parse_accelerator(key),
                              manager.get_bindings_for_action(action))

    def test_every_key_with_a_keypad_twin_has_it_bound_alike(self):
        """Read off the whole table rather than listed: CTRL with the
        keypad's 0 and ALT with its Enter did nothing while CTRL+0 and
        ALT+Return reset the zoom and showed the properties. The keypad's
        1 to 9 scroll, which the digits above the letters do not."""
        twins = {'Return': 'KP_Enter', 'Page_Up': 'KP_Page_Up',
                 'Page_Down': 'KP_Page_Down', 'Home': 'KP_Home',
                 'End': 'KP_End', 'Left': 'KP_Left', 'Right': 'KP_Right',
                 'Up': 'KP_Up', 'Down': 'KP_Down', 'Delete': 'KP_Delete',
                 'plus': 'KP_Add', 'minus': 'KP_Subtract', '0': 'KP_0'}
        manager = keybindings.keybinding_manager(self.window)
        table = manager._binding_to_action
        unlike = []
        for (keyval, modifiers), action in table.items():
            twin = twins.get(Gdk.keyval_name(keyval))
            if twin is None:
                continue
            other = table.get((Gdk.keyval_from_name(twin), modifiers))
            if other != action:
                unlike.append((Gtk.accelerator_name(keyval, modifiers),
                               action, other))
        self.assertEqual([], sorted(unlike))

    def test_f5_starts_the_slideshow_as_in_gnome_s_image_viewer(self):
        """And CTRL+R reloads the book, CTRL+S being File > Save's."""
        manager = keybindings.keybinding_manager(self.window)
        self._press(Gdk.KEY_F5)
        self.assertEqual([(Gdk.KEY_F5, 0)], self.executed)
        self.assertIn((Gdk.KEY_F5, 0),
                      manager.get_bindings_for_action('slideshow'))
        for action, accelerator in (('refresh_archive', '<Control>R'),
                                    ('save_book', '<Control>S')):
            self.assertIn(keybindings.parse_accelerator(accelerator),
                          manager.get_bindings_for_action(action))

    def test_other_keys_go_on_to_the_focused_widget(self):
        self.assertEqual(Gdk.EVENT_PROPAGATE, self._press(Gdk.KEY_n))

    def test_tab_bound_does_not_move_the_keyboard_as_well(self):
        """Tab showed the page information and moved the keyboard into
        the thumbnails besides."""
        self.assertEqual(Gdk.EVENT_STOP, self._press(Gdk.KEY_Tab))
        self.assertEqual([(Gdk.KEY_Tab, 0)], self.executed)


class EscapeTest(_BindingsRecordedTest):

    """Escape puts the pages picked out back before it does what it is
    bound to; "Escape key closes program" made that true of quitting
    too, and now that quitting is a binding of Escape like any other,
    it is true whatever the key is bound to."""

    def test_pages_picked_out_are_put_back_first(self):
        self.window.selected_pages = {1, 3}
        with unittest.mock.patch.object(self.window, 'clear_selection') \
                as cleared:
            self._press(Gdk.KEY_Escape)
        cleared.assert_called_once_with()
        self.assertEqual([], self.executed)

    def test_with_none_picked_out_escape_does_what_it_is_bound_to(self):
        self.window.selected_pages = set()
        self._press(Gdk.KEY_Escape)
        self.assertEqual([(Gdk.KEY_Escape, 0)], self.executed)


class MenuBarKeysTest(_BindingsRecordedTest):

    """F10 puts the keyboard on the menu bar's first item, as GTK has
    it: the keys that go along the bar and open its menus are the bar's
    then, not the page's, and Escape leaves it."""

    def setUp(self):
        super().setUp()
        self.item = self.window.menubar.get_first_child()
        while not self.item.get_focusable():
            self.item = self.item.get_first_child()
        self.assertTrue(self.item.grab_focus())
        pump()

    def test_the_keys_of_the_bar_are_left_to_it(self):
        for keyval in (Gdk.KEY_Down, Gdk.KEY_Right, Gdk.KEY_Return,
                       Gdk.KEY_space, Gdk.KEY_r):
            with self.subTest(Gdk.keyval_name(keyval)):
                self.assertEqual(Gdk.EVENT_PROPAGATE, self._press(keyval))
        self.assertEqual([], self.executed)
        self.assertIs(self.item, self.window.get_focus())

    def test_a_shortcut_with_control_still_runs(self):
        self._press(Gdk.KEY_q, Gdk.ModifierType.CONTROL_MASK)
        self.assertEqual(
            [(Gdk.KEY_q, int(Gdk.ModifierType.CONTROL_MASK))], self.executed)

    def test_escape_leaves_the_bar(self):
        self.assertEqual(Gdk.EVENT_STOP, self._press(Gdk.KEY_Escape))
        self.assertEqual([], self.executed)
        focus = self.window.get_focus()
        self.assertFalse(focus is not None
                         and focus.is_ancestor(self.window.menubar))


class CopyKeyTest(_KeyPressWindowTest):

    """CTRL+C copies the view, as "Edit, Copy" does.  GTK 3 gave the
    menu item that key from its stock item; the port to GTK 4 left the
    item with no key at all."""

    def setUp(self):
        # event.py registers the bound method, so the class is patched
        # before the window registers it.
        patcher = unittest.mock.patch.object(
            clipboard.Clipboard, 'copy_page', autospec=True)
        self.copy_page = patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def test_control_c_copies_the_page(self):
        self._press(Gdk.KEY_c, Gdk.ModifierType.CONTROL_MASK)
        self.copy_page.assert_called_once()

    def test_the_menu_item_shows_the_key(self):
        self.assertEqual('<Control>c',
                         self.window.uimanager.accelerator('copy_page'))


class _ScrollablePageTest(_KeyPressWindowTest):

    """A page far larger than the window, to scroll about in.

    A portrait page of 210 by 297 pixels, zoomed in eight steps, is 840
    by 1188 in a window that shows far less of it.
    """

    #: How many presses at the end of the page turn it.
    PRESSES = 3

    #: A window of a size the tests know.  Left to itself it opens at
    #: the size remembered, widened to what its menu bar and tool bar
    #: ask for and cut to the screen: 745 by 384 pixels of page under
    #: Arch's xvfb-run, whose screen is 640 by 480, and 745 by 504 on a
    #: 1280 by 1024 one - where six of these tests failed on the CI.
    #: Without the bars and the sidebar, and no larger than 640 by 480,
    #: it is the size asked for on either.
    WINDOW_PREFS = {'window width': 640, 'window height': 400,
                    'show menubar': False, 'show toolbar': False,
                    'show thumbnails': False}

    def setUp(self):
        super().setUp()
        prefs['flip with wheel'] = True
        prefs['number of key presses before page turn'] = self.PRESSES
        prefs['number of pixels to scroll per key event'] = 50
        self.open_zoomed_in()
        # Until the scroll bars have been told the zoomed page's size,
        # a frame after it is laid out, _right() and _bottom() read the
        # size of the window instead: a test that took its expected end
        # from them there, under load, expected (14, 14).
        self._settle()
        self.assertTrue(self.window.is_scrollable())
        self.page = self.window.imagehandler.get_current_page()

    def _where(self):
        return (self.window.imagehandler.get_current_page(),
                self.window._vadjust.get_value())

    def _bottom(self):
        return (self.window._vadjust.get_upper()
                - self.window.get_visible_area_size()[1])

    def _right(self):
        return (self.window._hadjust.get_upper()
                - self.window.get_visible_area_size()[0])

    def _draw_without_a_frame(self):
        """Draw the page a key turned to, and stop short of the frame
        that tells the scroll bars its size - where a key pressed
        quickly after the one before lands."""
        self.assertTrue(self.window.imagehandler.page_is_available())
        # The redraw the page turn queued, run now rather than from the
        # main loop, which could let the frame clock tick first.
        self.window._draw_image()
        self.assertIsNotNone(self.window.page_area._wanted)

    def _settle(self):
        """Wait until the page shown is drawn and its size has reached
        the scroll bars, which is a frame after the page is laid out."""
        window = self.window

        def settled():
            # A key's page turn is drawn from the idle queue, and a page
            # still on its way is left hidden: until both are done, the
            # size the scroll bars hold is the page before's.
            if (window._waiting_for_redraw
                    or not window.imagehandler.page_is_available()
                    or not window.images[0].get_visible()):
                return False
            content = window.page_area.get_content_size()
            visible = window.get_visible_area_size()
            return ((window._hadjust.get_upper(), window._vadjust.get_upper())
                    == (max(content[0], visible[0]),
                        max(content[1], visible[1])))

        self.assertTrue(wait_for(settled))
        pump()


class ArrowKeysTest(_ScrollablePageTest):

    """The arrow keys scroll the page, and turn it at the end.

    Nothing ran MainWindow.scroll() or the four plain scroll bindings:
    the wheel's tests stop at which handler it calls.
    """

    def _down(self):
        self._press(Gdk.KEY_Down)
        self._settle()

    def test_down_scrolls_the_page_by_the_step_the_preferences_give(self):
        self._down()
        self.assertEqual((self.page, 50), self._where())
        self._press(Gdk.KEY_Up)
        pump()
        self.assertEqual((self.page, 0), self._where())

    def test_down_stops_at_the_bottom_of_the_page(self):
        while self._where()[1] < self._bottom():
            self._down()
        self.assertEqual((self.page, self._bottom()), self._where())

    def test_the_page_turns_only_after_the_presses_the_preference_asks(self):
        while self._where()[1] < self._bottom():
            self._down()
        for _ in range(self.PRESSES - 1):
            self._down()
            self.assertEqual(self.page, self._where()[0],
                             'the page turned before its presses were up')
        self._down()
        self.assertEqual((self.page + 1, 0), self._where())

    def test_a_turn_from_the_menu_forgets_the_presses_counted(self):
        """Presses at the bottom of a page count towards its turn; the
        menu, the tool bar or a thumbnail turning it instead left them
        counted, and the next page turned at the first press past its
        bottom."""
        while self._where()[1] < self._bottom():
            self._down()
        for _ in range(self.PRESSES - 1):
            self._down()
        self.window.actiongroup.get_action('next_page').activate()
        self._settle()
        self.assertEqual((self.page + 1, 0), self._where())
        # Dragged to its bottom by the scroll bar, which counts nothing.
        self.window._vadjust.set_value(self._bottom())
        self._down()
        self.assertEqual(self.page + 1, self._where()[0],
                         'the presses counted on the page before turned it')

    def test_up_at_the_top_goes_back_to_the_bottom_of_the_page_before(self):
        for _ in range(self.PRESSES):
            self._press(Gdk.KEY_Up)
            self._settle()
        self.assertEqual((self.page - 1, self._bottom()), self._where())

    def test_up_before_the_page_before_is_sized_scrolls_it(self):
        """An arrow key that comes in the frame between a page turn and
        the scroll bars learning the new page's size was read against
        the page turned from: the page before, opened at its end from
        a smaller one, did not move."""
        while self._where()[1] < self._bottom():
            self._down()
        for _ in range(self.PRESSES):
            self._down()
        self.assertEqual((self.page + 1, 0), self._where())
        for _ in range(self.PRESSES - 1):
            self._press(Gdk.KEY_Up)
            self._settle()
        self._press(Gdk.KEY_Up)
        self._draw_without_a_frame()
        self._press(Gdk.KEY_Up)
        self._settle()
        self.assertEqual((self.page, self._bottom() - 50), self._where())

    def test_with_flipping_off_the_keys_only_scroll(self):
        prefs['flip with wheel'] = False
        while self._where()[1] < self._bottom():
            self._down()
        for _ in range(self.PRESSES * 2):
            self._down()
        self.assertEqual((self.page, self._bottom()), self._where())

    def test_right_scrolls_across_before_it_turns(self):
        self._press(Gdk.KEY_Right)
        self._settle()
        self.assertEqual(self.page, self._where()[0])
        self.assertEqual(50, self.window._hadjust.get_value())


class SmartScrollKeysTest(_ScrollablePageTest):

    """Space reads the page the way a comic is read, and turns it.

    The walk itself is tested on the Scrolling class alone; nothing ran
    the handler the key reaches, which asks for the step, moves the view
    and turns the page where there is nothing left to read.
    """

    def _space(self, state=Gdk.ModifierType(0)):
        self._press(Gdk.KEY_space, state)
        self._settle()
        return (self.window.imagehandler.get_current_page(),
                self.window._hadjust.get_value(),
                self.window._vadjust.get_value())

    def test_each_row_is_read_across_before_going_down(self):
        self.assertEqual((self.page, self._right(), 0), self._space())
        page, x, y = self._space()
        self.assertEqual((self.page, 0), (page, x))
        self.assertGreater(y, 0)
        # No step is longer than the share of the view the preference
        # gives.
        self.assertLessEqual(
            y, prefs['smart scroll percentage']
            * self.window.get_visible_area_size()[1])

    def test_the_page_turns_as_soon_as_it_has_been_read(self):
        """A key press turns at once: the presses the wheel has to make
        at the end of a page are for the wheel alone."""
        where = None
        for _ in range(50):
            where = self._space()
            if where[0] != self.page:
                break
        self.assertEqual((self.page + 1, 0, 0), where)

    def test_without_smart_scrolling_space_goes_straight_down(self):
        """"Use smart scrolling" off, Space scrolls down by its step and
        turns the page at its end, as the preference's tooltip says,
        rather than reading each row across first."""
        prefs['smart scroll'] = False
        page, x, y = self._space()
        self.assertEqual((self.page, 0), (page, x))
        self.assertGreater(y, 0)
        self.assertLessEqual(
            y, prefs['smart scroll percentage']
            * self.window.get_visible_area_size()[1])
        where = None
        for _ in range(50):
            where = self._space()
            if where[0] != self.page:
                break
            self.assertEqual(0, where[1])
        self.assertEqual((self.page + 1, 0, 0), where)

    def test_shift_space_goes_back_to_the_end_of_the_page_before(self):
        """The end was set on the scroll bars before they had been told
        the page's size, which is a frame later; they cut it short to
        the size of the page being left, which fits the window, and the
        page came back a few pixels from its top left corner."""
        # Read now: the page after this one is not the same size.
        end = (self.page, self._right(), self._bottom())
        for _ in range(50):
            if self._space()[0] != self.page:
                break
        self.assertEqual(end, self._space(Gdk.ModifierType.SHIFT_MASK))

    def test_manga_reads_each_row_from_the_right(self):
        self.window.actiongroup.get_action('manga_mode').set_active(True)
        self.window.draw_image(scroll_to=constants.SCROLL_TO_START)
        self._settle()
        self.assertEqual(self._right(), self.window._hadjust.get_value())
        self.assertEqual((self.page, 0, 0), self._space())
        page, x, y = self._space()
        self.assertEqual((self.page, self._right()), (page, x))
        self.assertGreater(y, 0)

    def test_a_second_shift_space_before_the_page_is_sized_reads_on_back(self):
        """A key that comes in the frame between a page turn and the
        scroll bars learning the new page's size was read against the
        page turned from.  Shift+Space back from a page that fits the
        window found the layout at the top left of the page before
        rather than at its end, and turned back past it unseen."""
        for _ in range(50):
            if self._space()[0] != self.page:
                break
        self._space(Gdk.ModifierType.SHIFT_MASK)
        expected = self._space(Gdk.ModifierType.SHIFT_MASK)
        # Once more, with the second key before the frame.
        for _ in range(50):
            if self._space()[0] != self.page:
                break
        self._press(Gdk.KEY_space, Gdk.ModifierType.SHIFT_MASK)
        self._draw_without_a_frame()
        self.assertEqual(expected,
                         self._space(Gdk.ModifierType.SHIFT_MASK))


class _Scroll:

    """What a scroll controller tells the wheel handler: the modifiers
    and the time."""

    def get_current_event_state(self):
        return Gdk.ModifierType(0)

    def get_current_event_time(self):
        return 0


class SidewaysWheelTest(_ScrollablePageTest):

    """A sideways wheel - a tilt wheel, a touchpad - on a page wider
    than the window scrolls across it before it turns it, as the wheel
    turned down scrolls down it first."""

    def _tilt(self, delta_x):
        self.window.event_handler.scroll_wheel_event(_Scroll(), delta_x, 0)
        self._settle()

    def test_a_tilt_scrolls_across_the_page(self):
        """It turned the page, after three tilts, and the page was never
        scrolled across."""
        pixels = prefs['number of pixels to scroll per mouse wheel event']
        self._tilt(1)
        self.assertEqual(self.page, self._where()[0])
        self.assertEqual(pixels, self.window._hadjust.get_value())
        self._tilt(-1)
        self.assertEqual(0, self.window._hadjust.get_value())

    def test_a_tilt_at_the_side_turns_after_the_presses_asked(self):
        while self.window._hadjust.get_value() < self._right():
            self._tilt(1)
        for _ in range(self.PRESSES - 1):
            self._tilt(1)
            self.assertEqual(self.page, self._where()[0],
                             'the page turned before its tilts were up')
        self._tilt(1)
        self.assertEqual(self.page + 1, self._where()[0])


class EditorKeysTest(_BindingsRecordedTest):

    """With the keyboard on the archive editor's panel, every key goes on
    to the panel first, and what nothing in it takes is the window's."""

    def _editor_focused(self):
        patcher = unittest.mock.patch.object(
            self.window, 'panel_has_keyboard', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_key_goes_on_to_the_editor_first(self):
        self._editor_focused()
        ctrl = Gdk.ModifierType.CONTROL_MASK
        shift = Gdk.ModifierType.SHIFT_MASK
        alt = Gdk.ModifierType.ALT_MASK
        for keyval, state in (
                (Gdk.KEY_Delete, 0), (Gdk.KEY_F2, 0), (Gdk.KEY_Escape, 0),
                (Gdk.KEY_Left, 0), (Gdk.KEY_Right, ctrl), (Gdk.KEY_Home, ctrl),
                (Gdk.KEY_Up, ctrl), (Gdk.KEY_space, 0), (Gdk.KEY_Return, 0),
                (Gdk.KEY_c, ctrl), (Gdk.KEY_z, ctrl), (Gdk.KEY_Z, ctrl | shift),
                (Gdk.KEY_Tab, 0), (Gdk.KEY_Menu, 0), (Gdk.KEY_q, ctrl),
                (Gdk.KEY_Left, alt)):
            with self.subTest(key=Gdk.keyval_name(keyval), state=int(state)):
                self.assertEqual(Gdk.EVENT_PROPAGATE,
                                 self._press(keyval, state))
                self.assertEqual([], self.executed)

    def test_the_windows_own_keys_come_back_from_the_editor(self):
        """What the panel's lists and buttons leave, the panel hands to the
        window's shortcuts."""
        self._editor_focused()
        panel = unittest.mock.Mock(_window=self.window)
        controller = unittest.mock.Mock(get_widget=lambda: panel,
                                        get_group=lambda: 0)
        ctrl = Gdk.ModifierType.CONTROL_MASK
        alt = Gdk.ModifierType.ALT_MASK
        for keyval, state in ((Gdk.KEY_q, ctrl), (Gdk.KEY_o, ctrl),
                              (Gdk.KEY_Left, alt), (Gdk.KEY_F11, 0)):
            with self.subTest(key=Gdk.keyval_name(keyval), state=int(state)):
                del self.executed[:]
                keycode, typed = key_typed(self.window, keyval, state)
                edit_panel.EditPanel._key_left(panel, controller, typed,
                                               keycode, state)
                self.assertEqual([(keyval, state)], self.executed)

    def test_without_the_editor_its_keys_are_the_windows(self):
        self.assertFalse(self.window.panel_has_keyboard())
        self._press(Gdk.KEY_Delete)
        self.assertEqual([(Gdk.KEY_Delete, 0)], self.executed)
