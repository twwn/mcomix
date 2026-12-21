"""page_panel.py - What the main window lays over its page area: the
archive editor, which takes the pages' place while it is open, and the
like.  PagePanel is what each of them has in common with the others:
being shown and hidden, the window's actions it greys and the keys that
wait meanwhile, where the keyboard goes as it shows, and the keys it
leaves to the window.  The window builds one panel of each kind the first
time it is shown, and keeps it (MainWindow.show_panel())."""

import weakref

from gi.repository import Gdk, Gtk

from mcomix import keybindings
from mcomix import widgets

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


#: The window's actions on the page on screen or on its file, which a
#: panel that takes the pages' place greys: they would turn, transform,
#: copy, save, print, delete or move what is out of sight, or magnify
#: it or invert its colours.  Delete and CTRL+C are the panels' own keys
#: for what they select, so the window's entries that show those keys
#: would act on the hidden page in their name.  The Move to submenus
#: grey their entries (move_menu.MoveToMenu).
COVERED_GREYS = frozenset((
    'next_page', 'previous_page', 'first_page', 'last_page', 'random_page',
    'go_to',
    'go_back', 'go_forward', 'slideshow', 'rotate_90', 'rotate_180',
    'rotate_270', 'flip_horiz', 'flip_vert', 'keep_transformation',
    'enhance_image', 'copy_page', 'extract_page', 'print_page', 'delete',
    'osd_panel',
    'delete_permanently', 'menu_move_to', 'menu_move_to_popup', 'lens',
    'invert_color',
    # The sidebar of thumbnails is hidden under such a panel: F9 changed
    # it out of sight, to show only once the panel had gone, and over
    # the library the key is the list of collections' (take_action()).
    'thumbnails'))



def keys_of(actions: frozenset[str]) -> frozenset[str]:
    """Those of the window's <actions> that have a key of their own: a
    submenu has none."""
    return actions & keybindings.BINDING_INFO.keys()


#: The key actions that do nothing while a panel has the pages' place:
#: those of the entries COVERED_GREYS greys, and the keys that turn and
#: scroll the page on screen, open its menu or lay its details over it.
COVERED_WAITS = keys_of(COVERED_GREYS) | frozenset((
    *('%s_page%s' % (way, kind)
      for way in ('next', 'previous')
      for kind in ('', '_singlestep', '_dynamic', '_singlestep_dynamic',
                   '_ff', '_ff_dynamic')),
    *('scroll_%s' % where
      for where in ('down', 'up', 'left', 'right', 'middle',
                    'left_bottom', 'middle_bottom', 'right_bottom',
                    'left_middle', 'right_middle',
                    'left_top', 'middle_top', 'right_top')),
    'smart_scroll_down', 'smart_scroll_up',
    'skip_page', 'page_alone', 'library_cover', 'write_turn',
    'rename_page', 'popup_menu'))


class PagePanel(Gtk.Box, widgets.Releasable):

    """A panel the main window shows over its page area, built by the
    window (MainWindow.show_panel()) with the window as its only
    argument."""

    #: Whether the panel takes the pages' place, rather than leaving
    #: them in view beside it: the sidebar of thumbnails is hidden then,
    #: the mouse turns nothing on the page area, and the panel hides any
    #: other panel shown before it.
    covers_pages = True

    #: The check item of the menus that shows and hides the panel, ticked
    #: while it is shown (MainUI.follow_panels()), by the name ui.MainUI
    #: gives it; None for a panel no item stands for.
    toggled_by: str | None = None

    #: The window's actions greyed while the panel is shown, by the
    #: names ui.MainUI gives them.
    greys: frozenset[str] = frozenset()

    #: The key actions that do nothing while the panel is shown, by the
    #: names keybindings.py knows them by.
    waits: frozenset[str] = frozenset()

    def __init__(self, window: 'main.MainWindow',
                 orientation: Gtk.Orientation = Gtk.Orientation.VERTICAL
                 ) -> None:
        super().__init__(orientation=orientation, spacing=0)
        self._window_ref = weakref.ref(window)
        # Over the pages, which would show through otherwise.
        self.add_css_class('background')
        # The window lets a key pressed in here go by its shortcuts
        # (holds_keyboard()); what the panel's lists, buttons and keys
        # leave comes up to the panel, and is the window's after all.
        leftover = Gtk.EventControllerKey()
        leftover.connect('key-pressed', self._key_left)
        self.add_controller(leftover)
        # The pointer moving over the panel shows the Leave fullscreen
        # button that lies over it, as it does over the pages.
        #: Where it last moved to, in the panel.
        self._last_motion: tuple[float, float] | None = None
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._pointer_moved)
        self.add_controller(motion)

    @property
    def _window(self) -> 'main.MainWindow':
        """The window the panel is shown in.

        Held weakly: GTK holds the panel for as long as the window's
        widgets stand, and a plain reference would keep the window alive
        with it once it is closed.
        """
        window = self._window_ref()
        assert window is not None, 'the main window is gone'
        return window

    def _key_left(self, controller: Gtk.EventControllerKey, keyval: int,
                  keycode: int, state: Gdk.ModifierType) -> bool:
        """A key nothing in the panel took is the window's, but Tab,
        which moves the keyboard from one thing in the panel to the
        next and round again, without the window's page information,
        which Tab shows there."""
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab,
                      Gdk.KEY_KP_Tab) and not state & (
                Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            self.move_keyboard(
                Gtk.DirectionType.TAB_BACKWARD
                if keyval == Gdk.KEY_ISO_Left_Tab
                or state & Gdk.ModifierType.SHIFT_MASK
                else Gtk.DirectionType.TAB_FORWARD)
            return Gdk.EVENT_STOP
        return self._window.event_handler.shortcut_key_press(
            controller, keyval, keycode, state)

    def move_keyboard(self, direction: Gtk.DirectionType) -> None:
        """Move the keyboard to the next thing in the panel that takes
        it, in <direction>, and from the last to the first.  Out of the
        panel, the window's keys would be the keyboard's, and Tab there
        shows the page information rather than moving it back."""
        if not self.child_focus(direction):
            # From the start again, as the window goes round.
            self._window.set_focus(None)
            self.child_focus(direction)

    def _pointer_moved(self, controller: Gtk.EventControllerMotion,
                       x: float, y: float) -> None:
        """Only a motion that went somewhere: hiding the button changes
        what lies under the pointer, and GTK makes up a motion for that
        (EventHandler.mouse_move_event())."""
        if (x, y) != self._last_motion:
            self._last_motion = (x, y)
            self._window.leave_fullscreen_button.pointer_moved()

    def holds_keyboard(self) -> bool:
        """Whether the panel is shown and the keyboard is in it."""
        focus = self._window.get_focus()
        return (self.get_visible() and focus is not None
                and focus.is_ancestor(self))

    def take_keyboard(self) -> None:
        """Put the keyboard in the panel as it shows: on the first thing
        in it that takes the keyboard."""
        self.child_focus(Gtk.DirectionType.TAB_FORWARD)

    def keyboard_back(self) -> None:
        """Take the keyboard back from a bar the window hides while the
        panel shows."""
        self.take_keyboard()

    def take_action(self, action: str | None) -> bool:
        """Whether the panel answers for the window's key action <action>
        itself, while it is shown, and has; the window runs it otherwise
        (MainWindow.panels_take())."""
        return False

    def answer_escape(self) -> bool:
        """Whether the panel, shown, answered Escape pressed with the
        keyboard outside it, before the window does what Escape is bound
        to; and has."""
        return False

    def bars_hidden(self, hidden: bool) -> None:
        """Hide all has put the window's bars away (<hidden>) or not, as
        the window lays them out: a bar of the panel's own goes and comes
        with them."""

    def opened(self) -> None:
        """The window is about to show the panel."""

    def closed(self) -> None:
        """The window has hidden the panel."""


# vim: expandtab:sw=4:ts=4
