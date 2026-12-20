"""page_panel.py - What the main window lays over its page area: the
archive editor, which takes the pages' place while it is open, and the
like.  PagePanel is what each of them has in common with the others:
being shown and hidden, the window's actions it greys and the keys that
wait meanwhile, where the keyboard goes as it shows, and the keys it
leaves to the window.  The window builds one panel of each kind the first
time it is shown, and keeps it (MainWindow.show_panel())."""

import weakref

from gi.repository import Gdk, Gtk

from mcomix import widgets

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


class PagePanel(Gtk.Box, widgets.Releasable):

    """A panel the main window shows over its page area, built by the
    window (MainWindow.show_panel()) with the window as its only
    argument."""

    #: Whether the panel takes the pages' place, rather than leaving
    #: them in view beside it: the sidebar of thumbnails is hidden then,
    #: the mouse turns nothing on the page area, and the panel hides any
    #: other panel shown before it.
    covers_pages = True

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
        """A key nothing in the panel took is the window's."""
        return self._window.event_handler.shortcut_key_press(
            controller, keyval, keycode, state)

    def holds_keyboard(self) -> bool:
        """Whether the panel is shown and the keyboard is in it."""
        focus = self._window.get_focus()
        return (self.get_visible() and focus is not None
                and focus.is_ancestor(self))

    def take_keyboard(self) -> None:
        """Put the keyboard in the panel as it shows: on the first thing
        in it that takes the keyboard."""
        self.child_focus(Gtk.DirectionType.TAB_FORWARD)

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

    def opened(self) -> None:
        """The window is about to show the panel."""

    def closed(self) -> None:
        """The window has hidden the panel."""


# vim: expandtab:sw=4:ts=4
