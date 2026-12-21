"""ui.py - UI definitions for main window.
"""

from gi.repository import Gdk, Gio, GLib, Gtk

import dataclasses
import weakref

from collections.abc import Callable, Sequence
from typing import NamedTuple, Protocol, TYPE_CHECKING

from mcomix import bookmark_backend
from mcomix import bookmark_menu
from mcomix import column_list
from mcomix import move_menu
from mcomix import openwith_menu
from mcomix import edit_panel
from mcomix import enhance_panel
from mcomix import preferences_dialog
from mcomix import recent
from mcomix import dialog_handler
from mcomix import widgets
from mcomix import keybindings
from mcomix import constants
from mcomix import file_chooser_main_dialog
from mcomix.preferences import prefs
from mcomix.library import view as library_view
from mcomix.i18n import _, pgettext

if TYPE_CHECKING:
    from mcomix import main


def _gio_name(name: str) -> str:
    """The name a Gio action can be registered under.

    Gio action names take alphanumerics, hyphens and dots, and MComix'
    names are full of underscores, so those become hyphens.  Nothing
    outside this module needs to know: actions are asked for by the names
    MComix has always used.
    """
    return name.replace('_', '-')


# What a callback answers with is discarded - running a Gio action has
# no result to give back - so these say object rather than None: several
# of them are methods that report whether they did anything.

#: What a plain action's callback is handed: the action that ran.
type _PlainCallback = Callable[[Gio.SimpleAction], object]

#: What one added with user data is handed: the action and that data.
type _DataCallback[D] = Callable[[Gio.SimpleAction, D], object]

#: What a toggle's or a radio group's callback is handed: the action in
#: MComix' own shape, which is what get_active() is asked of.
type _ToggleCallback = Callable[["Action"], object]


class _Described(Protocol):

    """What every row of every action table says about its action.

    _remember() wants only these three, and the two kinds of row differ
    in what comes after them.
    """

    @property
    def name(self) -> str: ...
    @property
    def icon(self) -> "str | None": ...
    @property
    def label(self) -> "str | None": ...


class _Entry[C](NamedTuple):

    """One row of an action table.

    The rows are three or four fields long, so the fields are named here
    rather than read out by index.  The callback is what the short rows
    leave off: a menu that only opens a submenu has nothing to do.

    There is no tooltip among them.  A GTK4 menu item shows none, and a
    tool button says the name the Shortcuts tab gives its action, with
    its key (MainUI.tool_tip()).

    <C> is the shape of the callback, which is what tells the tables
    apart: a plain action's is handed the Gio action, a toggle's is
    handed MComix' own wrapper around it.
    """

    #: The name MComix knows the action by, which is also what the
    #: keybindings and the menu layouts refer to.
    name: str
    #: The icon a tool button draws, if this action has one.
    icon: str | None
    #: What a menu item is labelled.  Only the tool bar's expander, which
    #: is a spacer rather than anything to click, has none.
    label: str | None
    #: What running it does.
    callback: "C | None" = None


class _Choice(NamedTuple):

    """One row of a radio table, which is an _Entry whose last field is
    the value that member stands for rather than a callback: the group
    has one callback of its own."""

    name: str
    icon: str | None
    label: str | None
    value: int = 0


class Action:

    """One of the window's actions, in the shape the rest of MComix asks
    for it.

    The callers activate an action, turn a toggle on or off, and make an
    action sensitive or not.  Gio spells those differently - a toggle is
    set by handing its action a GLib.Variant, and a member of a radio
    group is a target on the group's one action - so this keeps the
    spelling in one place.
    """

    def __init__(self, action: Gio.SimpleAction,
                 target: "GLib.Variant | None" = None) -> None:
        self._action = action
        self._target = target

    def detailed(self, prefix: str) -> "tuple[str, GLib.Variant | None]":
        """How a menu item or tool button addresses this action."""
        return '%s.%s' % (prefix, self._action.get_name()), self._target

    def activate(self, *args: object) -> None:
        self._action.activate(self._target)

    def set_active(self, active: bool) -> None:
        # Gio.SimpleAction.change_state() announces a change even to the
        # value the action already holds, and the callback runs for it,
        # so only a real change is asked for.
        if bool(active) != self.get_active():
            self._action.change_state(GLib.Variant('b', bool(active)))

    def show_active(self, active: bool) -> None:
        """Draw this toggle as on or off without running what it does.

        set_active() asks the action to change, which is how a menu item
        that has been clicked is answered.  This is for a state that is
        already true - the preference it stands for has been read
        somewhere else - where only the tick beside the item is out of
        step: Gio.SimpleAction.set_state() moves it without the
        change-state the callback hangs off.
        """
        self._action.set_state(GLib.Variant('b', bool(active)))

    def get_active(self) -> bool:
        state = self._action.get_state()
        # Only a toggle is asked whether it is on, and a toggle is
        # stateful; a plain action would answer with no state at all.
        assert state is not None
        return bool(state.get_boolean())

    def get_current_value(self) -> int:
        """The value the radio group this belongs to currently holds."""
        state = self._action.get_state()
        # As above: only a member of a radio group is asked this, and
        # the group's action holds the value as its state.
        assert state is not None
        return int(state.get_int32())

    def set_sensitive(self, sensitive: bool) -> None:
        self._action.set_enabled(bool(sensitive))

    def get_sensitive(self) -> bool:
        return bool(self._action.get_enabled())


class Actions:

    """The window's actions, under the names the rest of MComix uses.

    The tables handed to add(), add_toggle() and add_radio() are
    (name, icon name, label, and a callback or, for a radio entry, its
    value); the last may be left out.

    There is no accelerator among them: keybindings.py holds those, and
    the shortcuts editor edits them.
    """

    #: The prefix menu items and tool buttons address these actions by.
    PREFIX = 'win'

    def __init__(self) -> None:
        self.group = Gio.SimpleActionGroup()
        self._by_name: dict[str, Action] = {}
        self._labels: dict[str, str] = {}
        self._icons: dict[str, str | None] = {}
        self._stateful: set[str] = set()
        #: Asked, with an action's name, whether something else answered
        #: for its menu item, tool button or key (the window's panels:
        #: MainWindow.panels_take()), before the action runs.
        self.taken: Callable[[str], bool] = lambda name: False

    def get_action(self, name: str) -> Action:
        return self._by_name[name]

    def detailed(self, name: str) -> "tuple[str, GLib.Variant | None]":
        return self._by_name[name].detailed(self.PREFIX)

    def label(self, name: str) -> str:
        return self._labels[name]

    def icon(self, name: str) -> str | None:
        return self._icons[name]

    def is_stateful(self, name: str) -> bool:
        """Whether the action shows as pressed when it is on."""
        return name in self._stateful

    def _remember(self, entry: _Described, action: Gio.SimpleAction,
                  target: "GLib.Variant | None" = None,
                  stateful: bool = False) -> None:
        self._by_name[entry.name] = Action(action, target)
        # The tool bar's expander is the one entry with no label, being
        # a spacer rather than anything to click, and the tool bar skips
        # it before it asks for one.
        self._labels[entry.name] = entry.label or ''
        self._icons[entry.name] = entry.icon
        if stateful:
            self._stateful.add(entry.name)

    def add(self, entries: "Sequence[_Entry[_PlainCallback]]") -> None:
        """Add plain actions, each run with the action itself."""
        for entry in entries:
            action = Gio.SimpleAction.new(_gio_name(entry.name), None)
            if entry.callback is not None:
                action.connect('activate', self._activated, entry.name,
                               entry.callback)
            self.group.add_action(action)
            self._remember(entry, action)

    def add_with_data[D](self, entries: "Sequence[_Entry[_DataCallback[D]]]",
                         user_data: D) -> None:
        """Add plain actions, each run with the action and <user_data>.

        The dialogs are what needs this: one function opens any of them,
        and which one is what the data says.
        """
        for entry in entries:
            action = Gio.SimpleAction.new(_gio_name(entry.name), None)
            if entry.callback is not None:
                action.connect('activate', self._activated_with_data,
                               entry.name, entry.callback, user_data)
            self.group.add_action(action)
            self._remember(entry, action)

    def add_toggle(self,
                   entries: "Sequence[_Entry[_ToggleCallback]]") -> None:
        """Add actions that are on or off."""
        for entry in entries:
            action = Gio.SimpleAction.new_stateful(
                _gio_name(entry.name), None, GLib.Variant('b', False))
            action.connect('change-state', self._toggled,
                           entry.name, entry.callback)
            action.connect('activate', self._toggle_activated, entry.name)
            self.group.add_action(action)
            self._remember(entry, action, stateful=True)

    def add_radio(self, name: str, entries: "Sequence[_Choice]",
                  value: int, on_change: _ToggleCallback) -> None:
        """Add one group of mutually exclusive actions.

        One stateful action holds the value the group is set to, and each
        member is a target on it: the value that member stands for.
        """
        action = Gio.SimpleAction.new_stateful(
            name, GLib.VariantType.new('i'), GLib.Variant('i', value))
        action.connect('change-state', self._radio_changed, on_change)
        self.group.add_action(action)
        for choice in entries:
            self._remember(choice, action,
                           GLib.Variant('i', choice.value), stateful=True)

    def _activated(self, action: Gio.SimpleAction,
                   parameter: "GLib.Variant | None", name: str,
                   callback: _PlainCallback) -> None:
        if not self.taken(name):
            callback(action)

    def _activated_with_data[D](self, action: Gio.SimpleAction,
                                parameter: "GLib.Variant | None", name: str,
                                callback: "_DataCallback[D]",
                                user_data: D) -> None:
        if not self.taken(name):
            callback(action, user_data)

    def _toggle_activated(self, action: Gio.SimpleAction,
                          parameter: "GLib.Variant | None",
                          name: str) -> None:
        """A toggle's menu item, tool button or key: turn it the other
        way, as Gio does for a toggle with no handler of its own, unless
        a panel over the pages answers for it.  Only the key asked the
        panels before: over the library, View > Thumbnails toggled the
        hidden thumbnails while F9 beside it toggled the collections."""
        if self.taken(name):
            return
        state = action.get_state()
        assert state is not None
        action.change_state(GLib.Variant('b', not state.get_boolean()))

    def _toggled(self, action: Gio.SimpleAction, value: GLib.Variant,
                 name: str,
                 callback: "_ToggleCallback | None") -> None:
        action.set_state(value)
        if callback is not None:
            callback(self._by_name[name])

    def _radio_changed(self, action: Gio.SimpleAction, value: GLib.Variant,
                       on_change: "_ToggleCallback | None") -> None:
        action.set_state(value)
        if on_change is not None:
            on_change(Action(action))


@dataclasses.dataclass(frozen=True)
class _Heading:

    """In a menu layout, in place of None: the start of a section with a
    heading over it, by the name of its text in MainUI._headings.  GTK
    draws a section's label as a heading, where a greyed item had read as
    one more choice, with a letter that did nothing.  Not a tuple, which
    a layout's submenus are."""

    heading: str


#: A menu layout: the names of the actions its items run, None where a
#: separator goes, a _Heading where a section with a heading starts, and
#: a (name, sub-layout) pair for a submenu.
type _Layout = "Sequence[str | None | _Heading | tuple[str, _Layout]]"


#: What turns or flips the page, and the rest of what is done to how it
#: looks: the menu bar's Image menu and the right-click menu's submenu
#: of the same name.
_IMAGE = ('rotate_90', 'rotate_270', 'rotate_180', None,
          'flip_horiz', 'flip_vert', None,
          ('menu_autorotate', ('no_autorotation',
                               _Heading('height'),
                               'rotate_90_height', 'rotate_270_height',
                               _Heading('width'),
                               'rotate_90_width', 'rotate_270_width')),
          'keep_transformation', None,
          'invert_color', 'enhance_image')

#: The bars: the View menu's Bars submenu, and the menu a right click
#: on the menu bar or the toolbar opens.  Named Bars, not Toolbars:
#: one of its items is a toolbar.
_BARS = ('menubar', 'toolbar', 'statusbar', 'menu_statusbar_fields',
         'scrollbar', 'thumbnails', None, 'hide_all')

#: How the pages are laid out and drawn: the View menu, and the
#: right-click menu's View submenu.
_VIEW = ('fullscreen', None,
         'double_page', 'title_page_alone', 'manga_mode', 'continuous_mode',
         None,
         'best_fit_mode', 'fit_width_mode', 'fit_height_mode',
         'fit_size_mode', 'fit_manual_mode', None,
         ('menu_zoom', ('zoom_in', 'zoom_out', 'zoom_original')),
         'stretch', 'crop_borders', None,
         'lens', 'osd_panel', 'slideshow', None,
         ('menu_toolbars', _BARS))

#: Moving through the book and on to the next: the Go menu and the
#: right-click menu's Go submenu.  Smart scrolling is how the keys and
#: the wheel move through a page, so which way it goes is chosen here.
_GO = ('next_page', 'previous_page', 'go_to',
       'first_page', 'last_page', 'random_page', None,
       'go_back', 'go_forward', None,
       'next_archive', 'previous_archive', 'random_archive', 'shuffle_books',
       'library_order', None,
       'next_directory', 'previous_directory', None,
       'invert_scroll')

#: What is done to the page the right-click menu was opened over: its
#: Page submenu.  Deleting it stands apart, where a slip of the pointer
#: from its neighbours cannot reach it.
_PAGE = ('copy_page_popup', 'extract_page_popup',
         'rename_page_popup', 'write_turn_popup',
         'skip_page_popup',
         'page_alone_popup', 'library_cover_popup', 'remove_bookmark_popup',
         'unpick_pages',
         None,
         'delete_page_popup')

#: The menu bar.  None is a separator, and a pair is a submenu.
_MENUBAR = (
    ('menu_file', ('open', 'menu_recent', 'library', None,
                   'save_book', 'extract_page', 'print_page', 'properties', 'comments',
                   None,
                   'menu_open_with', 'open_containing_folder', None,
                   'refresh_archive', None,
                   'rename_book', 'menu_move_to',
                   ('menu_free_space', ('store_webp', 'shrink_pages',
                                        'repack_book')), None,
                   'delete', 'delete_permanently', None,
                   'close', 'save_and_quit', 'quit')),
    ('menu_edit', ('undo', 'redo', 'undo_all', None,
                   'copy_page', 'unpick_pages', None,
                   'edit_archive', None,
                   'preferences')),
    ('menu_view', _VIEW),
    ('menu_go', _GO),
    'menu_bookmarks',
    ('menu_image', _IMAGE),
    ('menu_help', ('manual', 'shortcuts', None, 'about')),
)

#: The right-click menu.  An item of its top level that is disabled is
#: left out rather than greyed: the menu is opened on something, and
#: says what can be done there.  So does its Page submenu; the others
#: keep every item in its place.
_POPUP = (
    # Shown only while the window fills the screen: the item under
    # View, two levels down, was the only way out with the mouse
    # (upstream feature requests 86 and 135).
    'leave_fullscreen',
    None,
    # The menu is opened on a page, so what is done to that page leads
    # (upstream feature requests 98 and 105), in a submenu of its own
    # that keeps the top level short.
    ('menu_page_popup', _PAGE),
    # Only while an animated page is on screen (MainWindow
    # ._ready_page_menu()): its keys, P, ] and [, were in no menu.
    ('menu_animation_popup', ('pause_animation', 'faster_animation',
                              'slower_animation')),
    ('menu_go_popup', _GO),
    ('menu_view_popup', _VIEW),
    ('menu_image_popup', _IMAGE),
    'menu_bookmarks_popup',
    None,
    'open', 'menu_recent', 'library',
    None,
    'menu_move_to_popup', 'rename_book',
    None,
    'edit_archive',
    None,
    'menu_open_with_popup', 'open_containing_folder_popup', 'properties',
    None,
    'preferences',
    None,
    'close', 'quit',
)

#: The tool bar.
_TOOLBAR = ('library', None,
            'previous_archive', 'first_page', 'previous_page', 'go_to',
            'next_page', 'last_page', 'next_archive', None,
            'fullscreen', 'slideshow', 'expander',
            'best_fit_mode', 'fit_width_mode', 'fit_height_mode',
            'fit_size_mode', 'fit_manual_mode', None,
            'double_page', 'manga_mode', 'continuous_mode', None,
            'lens')

#: The tool bar's buttons in the order a narrow window hides them, the
#: least used first; Previous page and Next page, not here, stay.  Each
#: has its key and its place in the menu bar besides.  The two halves of
#: a pair go together: Next book without Previous book, or Last page
#: without First page, read as a row cut short.
_TOOLBAR_GIVES_UP = (
    ('lens',), ('fit_manual_mode',), ('slideshow',), ('fit_size_mode',),
    ('fit_height_mode',), ('continuous_mode',), ('manga_mode',),
    ('previous_archive', 'next_archive'), ('go_to',),
    ('first_page', 'last_page'), ('fit_width_mode',), ('double_page',),
    ('best_fit_mode',), ('fullscreen',), ('library',))

#: Every button the tool bar may give up.
_TOOLBAR_GIVING_UP = frozenset(
    name for pair in _TOOLBAR_GIVES_UP for name in pair)


class _Toolbar(Gtk.Box):
    """A row of buttons that gives up the least used of them where the
    window is too narrow for all, instead of holding the window wide.

    GTK4 has no tool bar that overflows; a box asks for every button's
    width, which held the main window at 952 pixels or more.  This one
    asks only for the buttons that always stay: see _ToolbarLayout.
    """

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self.add_css_class('toolbar')
        #: The button of each name in _TOOLBAR_GIVES_UP.
        self.named: dict[str, Gtk.Widget] = {}
        #: The buttons greyed for as long as what is shown stays: under
        #: a panel over the pages, or in a strip (set_dormant()).
        self.dormant: frozenset[str] = frozenset()
        # A widget with a layout manager is measured and allocated by
        # it alone, its own vfuncs unused.
        self.set_layout_manager(_ToolbarLayout(self))

    def set_dormant(self, names: frozenset[str]) -> None:
        """Have the buttons of <names> give way first: greyed while the
        library or the archive editor has the pages' place, the page
        buttons kept their room and the book buttons, which still
        worked, went.  Only greys that last are given: the greys of a
        book closed as the next opens would move every button for a
        moment."""
        names = names & _TOOLBAR_GIVING_UP
        if names != self.dormant:
            self.dormant = names
            self.queue_allocate()


class _ToolbarLayout(Gtk.BoxLayout):
    """The tool bar's layout: a box's, but at allocation it hides with
    set_child_visible(), as GtkNotebook does its tabs that do not fit,
    the buttons in _TOOLBAR_GIVES_UP from its start until the rest fit,
    those greyed for what is shown (_Toolbar.dormant) first.  A
    separator goes with the buttons on one side of it.
    """

    def __init__(self, toolbar: _Toolbar) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self._toolbar = weakref.ref(toolbar)
        self._named = toolbar.named

    @staticmethod
    def _children(toolbar: Gtk.Widget) -> list[Gtk.Widget]:
        children = []
        child = toolbar.get_first_child()
        while child is not None:
            if child.get_visible():
                children.append(child)
            child = child.get_next_sibling()
        return children

    def _spacing(self, toolbar: Gtk.Widget,
                 children: list[Gtk.Widget]) -> int:
        """The room between two children: the theme's, which the box
        adds to its own spacing and does not tell.  The box lays out a
        child set_child_visible() has hidden all the same."""
        if len(children) < 2:
            return self.get_spacing()
        natural = Gtk.BoxLayout.do_measure(
            self, toolbar, Gtk.Orientation.HORIZONTAL, -1)[1]
        used = sum(child.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                   for child in children)
        return max(0, (natural - used) // (len(children) - 1))

    @staticmethod
    def _shown(children: list[Gtk.Widget],
               hidden: "set[Gtk.Widget]") -> list[Gtk.Widget]:
        """<children> but <hidden>, and but each separator that no longer
        has a button on both sides before the next separator."""
        def group_shows(start: int, step: int) -> bool:
            index = start
            while 0 <= index < len(children):
                child = children[index]
                if isinstance(child, Gtk.Separator):
                    return False
                if child not in hidden and child.get_hexpand() is False:
                    return True
                index += step
            return False
        return [child for index, child in enumerate(children)
                if child not in hidden
                and (not isinstance(child, Gtk.Separator)
                     or (group_shows(index - 1, -1)
                         and group_shows(index + 1, 1)))]

    def _width(self, shown: list[Gtk.Widget], spacing: int,
               which: int) -> int:
        return (sum(child.measure(Gtk.Orientation.HORIZONTAL, -1)[which]
                    for child in shown)
                + spacing * max(0, len(shown) - 1))

    def _fitting(self, children: list[Gtk.Widget], spacing: int,
                 width: int) -> list[Gtk.Widget]:
        hidden: set[Gtk.Widget] = set()
        shown = self._shown(children, hidden)
        toolbar = self._toolbar()
        dormant = toolbar.dormant if toolbar is not None else frozenset()
        order = ([pair for pair in _TOOLBAR_GIVES_UP
                  if dormant.issuperset(pair)]
                 + [pair for pair in _TOOLBAR_GIVES_UP
                    if not dormant.issuperset(pair)])
        for pair in order:
            if self._width(shown, spacing, 0) <= width:
                break
            hidden.update(self._named[name] for name in pair
                          if name in self._named)
            shown = self._shown(children, hidden)
        return shown

    # pygobject-stubs 2.19 widens the orientation to its nick strings as
    # well, which GTK never hands a vfunc; older stubs do not.
    def do_measure(self, toolbar: Gtk.Widget,
                   orientation: Gtk.Orientation,  # type: ignore[override, unused-ignore]
                   for_size: int) -> tuple[int, int, int, int]:
        if orientation != Gtk.Orientation.HORIZONTAL:
            return Gtk.BoxLayout.do_measure(self, toolbar, orientation,
                                            for_size)
        children = self._children(toolbar)
        spacing = self._spacing(toolbar, children)
        least = self._fitting(children, spacing, 0)
        return (self._width(least, spacing, 0),
                self._width(self._shown(children, set()), spacing, 1),
                -1, -1)

    def do_allocate(self, toolbar: Gtk.Widget, width: int, height: int,
                    baseline: int) -> None:
        # Laid out here: the box would keep the room of a hidden child.
        children = self._children(toolbar)
        spacing = self._spacing(toolbar, children)
        shown = self._fitting(children, spacing, width)
        for child in children:
            if child.get_child_visible() != (child in shown):
                child.set_child_visible(child in shown)
        which = 1 if self._width(shown, spacing, 1) <= width else 0
        sizes = [child.measure(Gtk.Orientation.HORIZONTAL, -1)[which]
                 for child in shown]
        expanding = [child for child in shown if child.get_hexpand()]
        slack = max(0, width - sum(sizes) - spacing * max(0, len(shown) - 1))
        right_to_left = toolbar.get_direction() == Gtk.TextDirection.RTL
        x = 0
        for child, size in zip(shown, sizes):
            if child in expanding:
                size += slack // len(expanding)
            allocation = Gdk.Rectangle()
            allocation.x = width - x - size if right_to_left else x
            allocation.y = 0
            allocation.width = size
            allocation.height = height
            child.size_allocate(allocation, baseline)
            x += size + spacing


def _offer_bars(clicks: Gtk.GestureClick, _count: int, x: float, y: float,
                manager: "weakref.ref[MainUI]") -> None:
    """Open the bars' menu where the menu bar or the tool bar was right
    clicked."""
    ui = manager()
    widget = clicks.get_widget()
    if ui is not None and widget is not None:
        clicks.set_state(Gtk.EventSequenceState.CLAIMED)
        widgets.popup_at(ui.bars_popup, widget, x, y)


class MenubarKeyboard:

    """Where the keyboard goes when a menu of the menu bar shuts.

    GTK puts the focus on the menu bar's item once its menu shuts,
    whether the reader chose an item, pressed Escape or clicked away,
    and even where the menu never had the keyboard.  There it is out of
    sight, and the keys of the library's covers and the archive editor,
    which answer only while the keyboard is in them, stop answering.  So
    it is given back: to what had it before the menu bar took it, or to
    the panel that covers the pages if that is where it was or the
    chosen item has opened one, as the right-click menus, which are
    popovers of the window, give it back by themselves.

    F10 puts the keyboard on the first item with no menu open, as GTK
    has it, so that Left and Right go along the bar and Down opens a
    menu: that is left alone, and Escape there gives the keyboard back
    (EventHandler.key_press_event()).
    """

    def __init__(self, window: "main.MainWindow",
                 menubar: Gtk.PopoverMenuBar) -> None:
        self._window = weakref.ref(window)
        self._menubar = menubar
        #: What had the keyboard before the menu bar took it.
        self._before: Gtk.Widget | None = None
        # Held weakly: GTK holds the handler out of the collector's
        # sight, and through it the window.
        window.connect('notify::focus-widget', MenubarKeyboard._moved,
                       weakref.ref(self))

    def holds_keyboard(self) -> bool:
        """Whether the keyboard is in the menu bar or an open menu of
        it."""
        window = self._window()
        focus = window.get_focus() if window is not None else None
        return focus is not None and focus.is_ancestor(self._menubar)

    def menu_open(self) -> bool:
        """Whether a menu of the menu bar is open."""
        return any(
            isinstance(widget, Gtk.Popover) and widget.get_visible()
            for widget in widgets.descendants(
                self._menubar,
                lambda widget: not isinstance(widget, Gtk.Popover)))

    def watch_menus(self) -> None:
        """Hear each menu of the menu bar shut: a menu that had the
        keyboard leaves it on its item, where it already was if the
        menu was opened by a click, and the focus does not move.  The
        menu bar builds new menus for each new model."""
        held = weakref.ref(self)
        for widget in widgets.descendants(
                self._menubar,
                lambda widget: not isinstance(widget, Gtk.Popover)):
            if isinstance(widget, Gtk.Popover):
                widget.connect('closed', MenubarKeyboard._menu_shut, held)

    @staticmethod
    def _menu_shut(menu: Gtk.Popover,
                   held: "weakref.ref[MenubarKeyboard]") -> None:
        keyboard = held()
        if keyboard is not None:
            # Looked at once the menu bar is done, since the item the
            # menu ran may move the keyboard itself, as a panel that
            # opens takes it; and before the window's next events,
            # which may hide the menu bar, as Fullscreen does.
            GLib.idle_add(keyboard._give_back_if_left,
                          priority=GLib.PRIORITY_HIGH)

    @staticmethod
    def _moved(window: Gtk.Window, pspec: object,
               held: "weakref.ref[MenubarKeyboard]") -> None:
        keyboard = held()
        focus = window.get_focus()
        if keyboard is not None and (
                focus is None or not focus.is_ancestor(keyboard._menubar)):
            keyboard._before = focus

    def _give_back_if_left(self) -> bool:
        if self.holds_keyboard() and not self.menu_open():
            self.give_back()
        return GLib.SOURCE_REMOVE

    def give_back(self) -> None:
        """Take the keyboard off the menu bar, and give it to what had
        it before, or to the panel over the pages."""
        window = self._window()
        if window is None:
            return
        before, self._before = self._before, None
        panel = window.covering_panel()
        if (before is not None and before.get_root() is window
                and before.get_mapped()
                and (panel is None or before.is_ancestor(panel))
                and before.grab_focus()):
            return
        if panel is not None:
            panel.take_keyboard()
        else:
            window.set_focus(None)


class MainUI:

    def __init__(self, window: "main.MainWindow") -> None:
        self._window = window
        self.actions = self._actions = Actions()
        #: The accelerator each action currently answers to, by name.
        self._accelerators: dict[str, str] = {}
        #: The idle that will build the menus again, if one is pending.
        self._rebuild_pending: int | None = None
        #: The tool bar's buttons, by the name of their action.
        self._tool_buttons: dict[str, Gtk.Button] = {}
        #: The headings of the menus' sections that have one (_Heading).
        self._headings = {
            'height': _('When height exceeds width'),
            'width': _('When width exceeds height')}
        #: What a tool button says other than its action's name: the
        #: slideshow's says whether it starts or stops one, where its
        #: menu item, a tick, is "Slideshow".
        self._tool_texts: dict[str, str] = {'slideshow': _('Start slideshow')}
        #: Whether the right-click menu's model is the one the keys
        #: shown now would build.
        self._popup_built = False

        def _action_lambda(fn: Callable[..., object],  # type: ignore[explicit-any]  # the function it wraps takes whatever it takes
                           *args: object) -> _PlainCallback:
            """A callback that runs <fn> with <args> and nothing else."""
            def run(_action: Gio.SimpleAction) -> None:
                fn(*args)
            return run

        # ----------------------------------------------------------------
        # Create actions for the menus.
        # ----------------------------------------------------------------
        self._actions.add([
            _Entry('copy_page', 'edit-copy', _('_Copy'),
                   window.clipboard.copy_page),
            _Entry('copy_page_popup', 'edit-copy', _('_Copy page'),
                   window.clipboard.copy_popup_page),
            _Entry('delete', 'edit-delete', _('_Delete'),
                   window.file_actions.delete),
            _Entry('delete_permanently', 'edit-delete', _('Delete permanently'),
                   window.file_actions.delete_permanently),
            _Entry('open_containing_folder', 'folder-open', _('Ope_n containing folder'),
                   window.file_actions.open_containing_folder),
            _Entry('open_containing_folder_popup', 'folder-open', _('Open containing folder'),
                   window.file_actions.open_popup_containing_folder),
            _Entry('rename_page_popup', 'document-edit', _('Re_name page…'),
                   window.file_actions.rename_popup_page),
            _Entry('write_turn_popup', 'mcomix-rotate-90', _('Save rotation to _file'),
                   window.file_actions.write_turn_popup),
            _Entry('rename_book', 'document-edit', _('Rename arc_hive…'),
                   window.file_actions.rename_book),
            _Entry('store_webp', 'document-save', _('Make pages smaller _without loss…'),
                   window.file_actions.store_pages_as_webp),
            _Entry('shrink_pages', 'document-save', _('Shrin_k oversized pages…'),
                   window.file_actions.shrink_pages),
            _Entry('repack_book', 'document-save', _('Repack as _ZIP…'),
                   window.file_actions.repack_book),
            _Entry('delete_page_popup', 'edit-delete', _('_Delete page'),
                   window.file_actions.delete_popup_page),
            _Entry('remove_bookmark_popup', 'edit-delete', _('_Remove bookmark'),
                   _action_lambda(self._remove_popup_bookmark)),
            _Entry('unpick_pages', 'edit-clear', _('Pu_t back pages picked out'),
                   window.clear_selection),
            _Entry('undo', 'edit-undo', _('_Undo'),
                   window.file_actions.undo),
            _Entry('undo_all', 'edit-undo', _('Undo a_ll'),
                   window.undo_all),
            _Entry('redo', 'edit-redo', _('_Redo'),
                   window.file_actions.redo),
            _Entry('next_page', 'go-next-symbolic', _('_Next page'), _action_lambda(window.flip_page, +1)),
            _Entry('previous_page', 'go-previous-symbolic', _('_Previous page'), _action_lambda(window.flip_page, -1)),
            _Entry('first_page', 'go-first-symbolic', _('_First page'), _action_lambda(window.first_page)),
            _Entry('last_page', 'go-last-symbolic', _('_Last page'), _action_lambda(window.last_page)),
            _Entry('random_page', None, _('R_andom page'), _action_lambda(window.random_page)),
            _Entry('osd_panel', None, _('Page _information'), _action_lambda(window.show_info_panel)),
            _Entry('menu_animation_popup', None, _('_Animation')),
            _Entry('pause_animation', None, _('_Pause or resume'), window.toggle_animation),
            _Entry('faster_animation', None, _('_Faster'), window.faster_animation),
            _Entry('slower_animation', None, _('_Slower'), window.slower_animation),
            _Entry('random_archive', None, _('Random boo_k'), _action_lambda(window.filehandler.open_random_archive)),
            _Entry('go_to', 'go-jump-symbolic', _('_Go to page…'), window.page_select),
            # TRANSLATORS: Go back to the page a jump (Home, End, Go to
            # page, a thumbnail, a bookmark) left, as a browser goes back.
            _Entry('go_back', 'go-previous-symbolic', _('Ba_ck'), window.go_back),
            # TRANSLATORS: Go again to the page "Back" left, as a browser
            # goes forward.
            _Entry('go_forward', 'go-next-symbolic', _('For_ward'), window.go_forward),
            _Entry('refresh_archive', 'view-refresh', _('Re_fresh'),
                   window.filehandler.refresh_file),
            _Entry('next_archive', 'media-skip-forward-symbolic', _('Next _book'), window.filehandler.next_archive),
            _Entry('previous_archive', 'media-skip-backward-symbolic', _('Previous b_ook'), window.filehandler.previous_archive),
            _Entry('next_directory', 'edit-redo', _('Ne_xt folder'), window.filehandler.open_next_directory),
            _Entry('previous_directory', 'edit-undo', _('Pre_vious folder'), window.filehandler.open_previous_directory),
            _Entry('zoom_in', 'zoom-in', _('Zoom _in'), window.manual_zoom_in),
            _Entry('zoom_out', 'zoom-out', _('Zoom _out'), window.manual_zoom_out),
            _Entry('zoom_original', 'zoom-original', _('_Normal size'), window.manual_zoom_original),
            _Entry('leave_fullscreen', 'view-restore-symbolic', _('Leave _fullscreen'),
                   _action_lambda(self._leave_fullscreen)),
            # TRANSLATORS: Closes the open book.  A dialog's Close button,
            # which closes the dialog, is the "_Close" without a context.
            _Entry('close', 'window-close', pgettext('File menu', '_Close'), _action_lambda(window.filehandler.close_file)),
            _Entry('quit', 'application-exit', _('_Quit'), window.close_program),
            _Entry('save_and_quit', 'application-exit', _('Quit and r_esume later'),
                   window.save_and_terminate_program),
            _Entry('rotate_90', 'mcomix-rotate-90', _('_Rotate 90° clockwise'), window.rotate_90),
            _Entry('rotate_180', 'mcomix-rotate-180', _('Rotate _180°'), window.rotate_180),
            _Entry('rotate_270', 'mcomix-rotate-270', _('Rotat_e 90° counterclockwise'), window.rotate_270),
            _Entry('flip_horiz', 'mcomix-flip-horizontal', _('Fli_p horizontally'), window.flip_horizontally),
            _Entry('flip_vert', 'mcomix-flip-vertical', _('Flip _vertically'), window.flip_vertically),
            _Entry('save_book', 'document-save', pgettext('File menu', '_Save'),
                   window.file_actions.save_book),
            _Entry('extract_page', 'document-save-as', _('Save page _as…'), window.file_actions.extract_page),
            _Entry('print_page', 'document-print', _('_Print…'), window.printer.print_page),
            _Entry('extract_page_popup', 'document-save-as', _('Save page _as…'),
                   window.file_actions.extract_popup_page),
            _Entry('menu_zoom', 'mcomix-zoom', _('_Zoom')),
            _Entry('menu_recent', 'text-x-generic', _('_Recent')),
            _Entry('menu_bookmarks_popup', 'mcomix-add-bookmark', _('_Bookmarks')),
            _Entry('menu_bookmarks', None, _('_Bookmarks')),
            _Entry('menu_toolbars', None, _('B_ars')),
            # The fields a right click on the status bar picks, there
            # for the keyboard too.
            _Entry('menu_statusbar_fields', None, _('Statusbar _fields')),
            _Entry('menu_edit', None, _('_Edit')),
            _Entry('menu_open_with', 'document-open', _('Open _with')),
            _Entry('menu_open_with_popup', 'document-open', _('Open _with')),
            # Its own access key: M is Comments' in the File menu.
            _Entry('menu_move_to', 'folder-symbolic', _('Mo_ve to')),
            _Entry('menu_move_to_popup', 'folder-symbolic', _('_Move to')),
            _Entry('menu_file', None, _('_File')),
            _Entry('menu_view', None, _('_View')),
            _Entry('menu_view_popup', 'mcomix-image', _('_View')),
            _Entry('menu_go', None, _('_Go')),
            _Entry('menu_go_popup', 'go-next', _('_Go')),
            _Entry('menu_image', None, _('_Image')),
            # The top level of the right-click menu has no letter left
            # for it in several languages, as for the items without one
            # above it.
            # Image, Page and Open containing folder have no letter in
            # the right-click menu: twenty items leave none free for
            # them in English (Page: P, A, G and E are taken) or in
            # several catalogues (Image in pl and gl, the folder in ca,
            # de, es, fr, gl, id and it).
            _Entry('menu_image_popup', 'mcomix-transform', _('Image')),
            _Entry('menu_page_popup', None, _('Page')),
            # A msgid of its own: the library's covers' menu has "Free up
            # space" too, among keys that leave no letter free for it.
            _Entry('menu_free_space', None, _('Free _up space')),
            _Entry('menu_help', None, _('_Help')),
            _Entry('manual', 'help-browser', _('_Manual'),
                   _action_lambda(self._open_manual)),
            _Entry('menu_autorotate', None, _('_Auto-rotate image')),
            _Entry('expander', None, None, None)])

        self._actions.add_toggle([
            _Entry('fullscreen', 'view-fullscreen-symbolic', _('_Fullscreen'), window.change_fullscreen),
            _Entry('double_page', 'view-dual-symbolic', _('_Double page mode'), window.change_double_page),
            _Entry('title_page_alone', None, _('_Title page alone'), window.change_title_page_alone),
            _Entry('skip_page_popup', None, _('S_kip this page'),
                   window.change_skip_page),
            _Entry('page_alone_popup', None, _('_Show this page alone'),
                   window.change_page_alone),
            _Entry('library_cover_popup', None, _('Cover in the _library'),
                   window.change_library_cover),
            _Entry('toolbar', None, _('_Toolbar'), window.change_toolbar_visibility),
            _Entry('menubar', None, _('_Menubar'), window.change_menubar_visibility),
            _Entry('statusbar', None, _('St_atusbar'), window.change_statusbar_visibility),
            _Entry('scrollbar', None, _('S_crollbars'), window.change_scrollbar_visibility),
            _Entry('thumbnails', None, _('Th_umbnails'), window.change_thumbnails_visibility),
            _Entry('hide_all', None, _('H_ide all'), window.change_hide_all),
            _Entry('manga_mode', 'view-mirror-symbolic', _('_Manga mode'), window.change_manga_mode),
            _Entry('continuous_mode', 'view-continuous-symbolic', _('_Continuous mode'), window.change_continuous_mode),
            _Entry('invert_scroll', 'edit-undo', _('_Invert smart scroll'), window.change_invert_scroll),
            _Entry('shuffle_books', None, _('_Shuffle books'),
                   window.change_shuffle_books),
            _Entry('library_order', None, _('Books in library o_rder'),
                   window.change_library_order),
            _Entry('keep_transformation', None, _('_Keep transformation'),
                   window.change_keep_transformation),
            _Entry('slideshow', 'media-playback-start-symbolic', _('Slid_eshow'), window.slideshow.toggle),
            _Entry('lens', 'mcomix-lens-symbolic', _('Magnifying _lens'), window.lens.toggle),
            _Entry('stretch', None, _('St_retch small images'),
                   window.change_stretch),
            _Entry('crop_borders', None, _('Cro_p borders'),
                   window.change_crop_borders),
            _Entry('invert_color', None, _('_Invert image colors'), window.change_invert_color)])

        # Note: Don't change the default value for the radio buttons unless
        # also fixing the code for setting the correct one on start-up in main.py.
        self._actions.add_radio('zoom-mode', [
            _Choice('best_fit_mode', 'zoom-fit-best-symbolic', _('_Best fit mode'), constants.ZoomMode.BEST),
            _Choice('fit_width_mode', 'mcomix-fit-width-symbolic', _('Fit _width mode'), constants.ZoomMode.WIDTH),
            _Choice('fit_height_mode', 'mcomix-fit-height-symbolic', _('Fit _height mode'), constants.ZoomMode.HEIGHT),
            _Choice('fit_size_mode', 'mcomix-fit-size-symbolic', _('Fit _size mode'), constants.ZoomMode.SIZE),
            _Choice('fit_manual_mode', 'mcomix-fit-manual-symbolic', _('Ma_nual zoom mode'), constants.ZoomMode.MANUAL)],
            3, window.change_zoom_mode)

        # Automatically rotate image if width>height or height>width
        self._actions.add_radio('autorotation', [
            _Choice('no_autorotation', None, _('_Never'), constants.AUTOROTATE_NEVER),
            # The rotations are on one level of the menu under two
            # headings, and each pair needs letters the other has not.
            _Choice('rotate_90_width', 'mcomix-rotate-90',
                    pgettext('auto-rotate, when width exceeds height',
                             'Rotate 90° _clockwise'),
                    constants.AUTOROTATE_WIDTH_90),
            _Choice('rotate_270_width', 'mcomix-rotate-270',
                    pgettext('auto-rotate, when width exceeds height',
                             'Rot_ate 90° counterclockwise'),
                    constants.AUTOROTATE_WIDTH_270),
            _Choice('rotate_90_height', 'mcomix-rotate-90', _('_Rotate 90° clockwise'), constants.AUTOROTATE_HEIGHT_90),
            _Choice('rotate_270_height', 'mcomix-rotate-270', _('Rotat_e 90° counterclockwise'), constants.AUTOROTATE_HEIGHT_270)],
            prefs['auto rotate depending on size'], window.change_autorotation)

        self._actions.add_with_data([
            _Entry('about', 'help-about', _('_About MComix'), dialog_handler.open_dialog)], (window, 'about-dialog'))

        self._actions.add_with_data([
            _Entry('comments', 'mcomix-comments', _('Co_mments'), dialog_handler.open_dialog)], (window, 'comments-dialog'))

        self._actions.add_with_data([
            _Entry('properties', 'document-properties', _('Proper_ties'), dialog_handler.open_dialog)], (window, 'properties-dialog'))

        self._actions.add_with_data([
            _Entry('preferences', 'preferences-system', _('_Preferences'), preferences_dialog.open_dialog),
            _Entry('shortcuts', 'preferences-desktop-keyboard-shortcuts', _('_Keyboard shortcuts'),
                   preferences_dialog.open_shortcuts)], window)

        # Some actions added separately since they need extra arguments.
        self._actions.add_with_data([
            _Entry('open', 'document-open', _('_Open…'), file_chooser_main_dialog.open_main_filechooser_dialog)], window)

        # What shows and hides a panel over the pages is ticked while it
        # is shown (follow_panels()).  None asks anything first, so none
        # has an ellipsis.
        self._actions.add_toggle([
            _Entry('edit_archive', 'document-edit-symbolic', _('_Edit archive'),
                   self._panel_toggle(edit_panel.open_editor)),
            _Entry('enhance_image', 'mcomix-enhance-image', _('Enha_nce image'),
                   self._panel_toggle(enhance_panel.toggle)),
            _Entry('library', 'view-grid-symbolic', _('_Library'),
                   self._panel_toggle(library_view.toggle))])

        self._window.insert_action_group(Actions.PREFIX, self._actions.group)
        # Enabled while an animated page is on screen, as the right-click
        # menu opens (MainWindow._ready_page_menu()).
        self._actions.get_action('menu_animation_popup').set_sensitive(False)
        # The status bar's own, for its fields' submenu in the menus here.
        self._window.insert_action_group(
            'statusbar', window.statusbar.field_actions)
        self._actions.taken = window.panels_take

        # The three menus whose contents change while the program runs
        # keep models of their own, spliced into the layouts below.
        self.bookmarks = bookmark_menu.BookmarksMenu(self, window)
        self.recent = recent.RecentFilesMenu(window)
        self._openwith = openwith_menu.OpenWithMenu(window)
        self.move_to = move_menu.MoveToMenu(window, self.recent)

        # A GTK4 menu bar is a row of popovers.  Both menus are empty
        # until build_menus(): a model is built with the keys its items
        # show, and those are known once the window has registered them.
        self.menubar = Gtk.PopoverMenuBar.new_from_model(None)
        self.menubar_keyboard = MenubarKeyboard(window, self.menubar)
        # A sliding menu would lay the short entries of the top level
        # out to fit "Previous archive" and its accelerator, three pages
        # down (widgets.context_menu()).
        self.popup = widgets.context_menu(Gio.Menu())
        self.popup.set_parent(window)
        self.toolbar = self._build_toolbar()
        # A right click on the menu bar or the tool bar offers the bars,
        # as programs with a menu bar do: the tool bar is put away there,
        # where it is, rather than through the View menu.  The handler
        # holds this manager weakly: GTK holds it out of sight of the
        # collector, and the closed window would stay.
        self.bars_popup = widgets.context_menu(Gio.Menu())
        self.bars_popup.set_parent(window)
        for bar in (self.menubar, self.toolbar):
            clicks = Gtk.GestureClick()
            clicks.set_button(Gdk.BUTTON_SECONDARY)
            clicks.connect('pressed', _offer_bars, weakref.ref(self))
            bar.add_controller(clicks)

        # The popup is not shown here.  It is a Gtk.PopoverMenu, and a
        # popover that is visible is *open*: it takes an input grab, and
        # on Wayland it is an xdg_popup the compositor has to be asked
        # for, which GTK waits on while the window maps.  It is shown by
        # popup_at() when there is a place to point it at.

    def set_accelerator(self, name: str, accelerator: str) -> None:
        """Show <accelerator> against <name>'s items in the menus.

        Gtk.AccelMap is gone in GTK4, and with it the accelerator paths
        that kept a menu item's label in step with the keybinding.  A
        GTK4 menu takes the accelerator as an attribute of the model
        item, so the models are built again when one changes - once, from
        an idle, however many bindings are registered at a time.
        """
        if self._accelerators.get(name) == accelerator:
            return
        self._accelerators[name] = accelerator
        if self._rebuild_pending is None:
            self._rebuild_pending = GLib.idle_add(self._rebuild_menus)

    def accelerator(self, name: str) -> str | None:
        """The accelerator the menus show for the keybinding action
        <name>, if it has one."""
        return self._accelerators.get(name)

    #: The menu items whose binding has another name: the page menu's
    #: Leave fullscreen does what Escape, exit_fullscreen, does.
    _BOUND_AS = {'leave_fullscreen': 'exit_fullscreen'}

    #: The right-click items that do something other than the binding
    #: they are named after, and so show no key: Copy page copies the
    #: one page the menu was opened over, where copy_page (CTRL+C)
    #: copies the view, both pages in double page mode.
    _UNBOUND = frozenset(('copy_page_popup',))

    def menu_key(self, item: str) -> str | None:
        """The key the menu item <item> shows.  An item of the
        right-click menu, X_popup, does to the page or book the menu was
        opened over what the binding X does to the one on screen, so it
        shows X's key: the Page submenu showed none, F2 and Ctrl+Shift+S
        included."""
        if item in self._UNBOUND:
            return None
        item = self._BOUND_AS.get(item, item)
        return (self._accelerators.get(item)
                or self._accelerators.get(item.removesuffix('_popup')))

    def tool_tip(self, name: str) -> str:
        """What the tool button for <name> says while the pointer is
        over it: the name the Shortcuts tab gives the action, and the
        key it has now, so that the button teaches the key."""
        text = self._tool_texts.get(name) \
            or keybindings.BINDING_INFO[name]['title']
        key = column_list.accelerator_label(self._accelerators.get(name, ''))
        if not key:
            return text
        # TRANSLATORS: A tool button's tooltip: what the button does,
        # and the key that does it too, such as "Next page (Page Down)".
        return _('%(action)s (%(key)s)') % {'action': text, 'key': key}

    def set_tool_text(self, name: str, text: str) -> None:
        """Have the tool button for <name> say <text>, with its key."""
        self._tool_texts[name] = text
        button = self._tool_buttons.get(name)
        if button is not None:
            button.set_tooltip_text(self.tool_tip(name))

    def build_menus(self) -> None:
        """Build the menus now, rather than from the idle a change of
        accelerator leaves.  The window calls this once it has
        registered its keybindings, each of which changes one."""
        if self._rebuild_pending is not None:
            GLib.source_remove(self._rebuild_pending)
        self._rebuild_menus()

    def _rebuild_menus(self) -> bool:
        self._rebuild_pending = None
        self.menubar.set_menu_model(self._build(_MENUBAR))
        self.bars_popup.set_menu_model(self._build(_BARS))
        # The right-click menu is built when it is next opened: built
        # here, it was 10 ms of every start, for a menu many readers
        # never open.
        self._popup_built = False
        if self.popup.get_visible():
            self.ready_popup()
        # The bookmarks menu builds its fixed entries itself.
        self.bookmarks.refresh()
        # The tool buttons name their keys as the menus do.
        for name, button in self._tool_buttons.items():
            button.set_tooltip_text(self.tool_tip(name))
        self._window.leave_fullscreen_button.widget.set_tooltip_text(
            self.tool_tip('exit_fullscreen'))
        # A middle click on a recent file or a bookmark opens it in an
        # MComix of its own, and a menu model says nothing about which
        # button reached an item.  A new model is a new set of popovers
        # below the root.
        widgets.watch_menu_clicks(self.menubar)
        self.menubar_keyboard.watch_menus()
        return GLib.SOURCE_REMOVE

    def ready_popup(self) -> None:
        """Build the right-click menu, unless the one there shows the
        keys of now."""
        if self._popup_built:
            return
        self._popup_built = True
        self.popup.set_menu_model(self._build(_POPUP, hide_disabled=True))
        widgets.watch_menu_clicks(self.popup)

    def release(self) -> None:
        """Let go of the closed window.

        An action's handler is held with the action in C, out of sight
        of Python's collector, and most of them are the window's own
        methods or closures over it; while a group holds its actions,
        the window cannot be freed.  So every group the menus keep is
        emptied, this one's own included.
        """
        widgets.empty_action_group(self._actions.group)
        for menu in (self.bookmarks, self.recent, self._openwith,
                     self.move_to):
            menu.release()

    def _remove_popup_bookmark(self) -> None:
        page = self._window.popup_page
        if page is not None:
            bookmark_backend.BookmarksStore.remove_for_page(page)

    def _open_manual(self) -> None:
        """Open the manual, which is the docs folder as GitHub Pages
        publishes it, in the program the desktop opens web pages with."""
        launcher = Gtk.UriLauncher.new(constants.MANUAL_URL)
        launcher.launch(self._window, None,
                        lambda _source, result: self._manual_shown(
                            launcher, result))

    def _manual_shown(self, launcher: Gtk.UriLauncher,
                      result: Gio.AsyncResult) -> None:
        try:
            launcher.launch_finish(result)
        except GLib.Error as error:
            if any(error.matches(Gtk.dialog_error_quark(), code)
                   for code in (Gtk.DialogError.DISMISSED,
                                Gtk.DialogError.CANCELLED)):
                return
            self._window.osd.show(_('Could not open the manual: %s')
                                  % error.message)

    def _leave_fullscreen(self) -> None:
        """Turn the fullscreen toggle off, which leaves fullscreen."""
        self._actions.get_action('fullscreen').set_active(False)

    #: The submenus of the right-click menu that act on the open book.
    _NEEDS_A_BOOK = ('menu_page_popup', 'menu_move_to_popup',
                     'menu_open_with_popup')

    #: The submenus of the right-click menu that leave out what is
    #: disabled, as its top level does: what can be done to the page it
    #: was opened over, which changes with the page.
    _HIDES_DISABLED = ('menu_page_popup',)

    #: What the menu bar leaves out, rather than greys, while it does not
    #: apply to the open book: the archive cannot be written again, or
    #: has no page to make smaller (FileActions.can_store_pages_as_webp()
    #: and its twins).
    _HIDDEN_WHILE_DISABLED = ('store_webp', 'shrink_pages', 'repack_book',
                              'menu_free_space',
                              # The right-click menu's, while no page on
                              # screen is animated.
                              'menu_animation_popup')

    def _dynamic(self, name: str) -> "Gio.Menu | None":
        """The model of a submenu that is rebuilt as the program runs."""
        return {'menu_recent': self.recent.model,
                'menu_open_with': self._openwith.model,
                'menu_open_with_popup': self._openwith.model,
                'menu_bookmarks': self.bookmarks.model,
                'menu_bookmarks_popup': self.bookmarks.model,
                'menu_move_to': self.move_to.model,
                'menu_move_to_popup': self.move_to.model,
                'menu_statusbar_fields':
                    self._window.statusbar.fields_model}.get(name)

    def _hide_without_a_book(self, submenu: Gio.MenuItem, name: str) -> None:
        """Have the right-click menu leave out <submenu>, called <name>,
        while no book is open, if it needs one.

        The menu leaves out what it cannot do, and with no book open
        there is no page to act on, nothing to move and nothing to open
        with another program.  A submenu is hidden as an item is, by an
        action that is disabled: the one its own name stands for, which
        does nothing but be enabled while a book is open
        (set_sensitivities()).
        """
        if name in self._NEEDS_A_BOOK:
            self._hide_while_disabled(submenu, name)

    def _hide_while_disabled(self, submenu: Gio.MenuItem, name: str) -> None:
        """Leave out <submenu> while the action <name> stands for, which
        does nothing but be enabled, is disabled."""
        submenu.set_attribute_value(
            'action', GLib.Variant('s', self._actions.detailed(name)[0]))
        submenu.set_attribute_value(
            'hidden-when', GLib.Variant('s', 'action-disabled'))

    def _build(self, layout: _Layout,
               hide_disabled: bool = False) -> Gio.Menu:
        """Turn one of the layouts below into a Gio.Menu.

        A layout is a sequence of action names, with None where the XML
        this replaces had a separator - a menu model says that by starting
        a new section - and a (name, sub-layout) pair for a submenu.

        <hide_disabled> leaves an item of the top level out while its
        action is disabled, which is the right-click menu's way; the
        items of a submenu are greyed as everywhere else, but in those
        _HIDES_DISABLED names.
        """
        model = Gio.Menu()
        section = Gio.Menu()
        heading: str | None = None
        for item in layout:
            if item is None or isinstance(item, _Heading):
                if section.get_n_items():
                    model.append_section(heading, section)
                section = Gio.Menu()
                heading = (self._headings[item.heading]
                           if isinstance(item, _Heading) else None)
                continue
            if isinstance(item, tuple):
                name, contents = item
                submenu = Gio.MenuItem.new_submenu(
                    self._actions.label(name),
                    self._build(contents, hide_disabled
                                and name in self._HIDES_DISABLED))
                if hide_disabled:
                    self._hide_without_a_book(submenu, name)
                if name in self._HIDDEN_WHILE_DISABLED:
                    self._hide_while_disabled(submenu, name)
                section.append_item(submenu)
                continue
            dynamic = self._dynamic(item)
            if dynamic is not None:
                # Built and rebuilt elsewhere.
                submenu = Gio.MenuItem.new_submenu(self._actions.label(item),
                                                   dynamic)
                if hide_disabled:
                    self._hide_without_a_book(submenu, item)
                section.append_item(submenu)
                continue
            detailed, target = self._actions.detailed(item)
            entry = widgets.menu_item(self._actions.label(item), detailed,
                                      self.menu_key(item), target)
            if hide_disabled or item in self._HIDDEN_WHILE_DISABLED:
                entry.set_attribute_value('hidden-when',
                                          GLib.Variant('s', 'action-disabled'))
            section.append_item(entry)
        if section.get_n_items():
            model.append_section(heading, section)
        return model

    def _build_toolbar(self) -> _Toolbar:
        """Build the tool bar, which is a row of buttons on the actions.

        Gtk.Toolbar and every one of its items is gone in GTK4.  A tool
        bar there is a box of ordinary buttons carrying the 'toolbar'
        style class, which is what gives them the flat look.
        """
        toolbar = _Toolbar()
        for name in _TOOLBAR:
            if name is None:
                toolbar.append(Gtk.Separator.new(Gtk.Orientation.VERTICAL))
                continue
            if name == 'expander':
                # Takes up the slack between the two groups of buttons.
                expander = Gtk.Box()
                expander.set_hexpand(True)
                toolbar.append(expander)
                continue
            detailed, target = self._actions.detailed(name)
            stateful = self._actions.is_stateful(name)
            button = Gtk.ToggleButton() if stateful else Gtk.Button()
            icon = Gtk.Image.new_from_icon_name(self._actions.icon(name))
            # Gtk.IconSize.LARGE_TOOLBAR by another name.
            icon.set_icon_size(Gtk.IconSize.LARGE)
            button.set_child(icon)
            button.set_has_frame(False)
            # Keep the focus out of the tool bar, or space and the arrow
            # keys would work it instead of turning pages.
            button.set_can_focus(False)
            button.set_focus_on_click(False)
            self._tool_buttons[name] = button
            button.set_tooltip_text(self.tool_tip(name))
            # An icon alone: the name the Shortcuts tab gives the action.
            widgets.name_for_screen_reader(
                button, keybindings.BINDING_INFO[name]['title'])
            if target is not None:
                button.set_action_target_value(target)
            button.set_action_name(detailed)
            toolbar.append(button)
            if name in _TOOLBAR_GIVING_UP:
                toolbar.named[name] = button
            if name == 'slideshow':
                self.slideshow_button = button
        return toolbar

    def update_undo(self) -> None:
        """Grey Undo and Undo all while nothing can be taken back, and
        Redo while nothing taken back can be made again."""
        live = (self._window.filehandler.file_loaded
                and 'undo' not in self._window.panels_grey())
        files = self._window.file_actions
        for name, possible in (('undo', files.can_undo()),
                               ('undo_all', files.can_undo()),
                               ('redo', files.can_redo())):
            self._actions.get_action(name).set_sensitive(live and possible)

    def update_save(self) -> None:
        """Grey File > Save unless the open book has changes its
        archive does not hold and can be written back to take them."""
        self._actions.get_action('save_book').set_sensitive(
            self._window.filehandler.file_loaded
            and 'save_book' not in self._window.panels_grey()
            and self._window.file_actions.has_unsaved_changes())

    #: The check items that show and hide a panel over the pages
    #: (page_panel.PagePanel.toggled_by).
    _PANEL_TOGGLES = ('library', 'edit_archive', 'enhance_image')

    def _panel_toggle(self, toggle: "Callable[[object, main.MainWindow], None]"
                      ) -> _ToggleCallback:
        """What the check item that runs <toggle> does: show its panel
        or hide it, and then tick the item as the panel is, since a
        library shown without a book stays when it is asked away."""
        def run(action: Action) -> None:
            toggle(action, self._window)
            self.follow_panels()
        return run

    def follow_panels(self) -> None:
        """Tick the check items of the panels shown, and only those."""
        shown = {panel.toggled_by for panel in self._window.shown_panels()}
        for name in self._PANEL_TOGGLES:
            self._actions.get_action(name).show_active(name in shown)

    #: What a strip greys (set_sensitivities()).
    _GREYED_IN_A_STRIP = frozenset((
        'double_page', 'title_page_alone', 'manga_mode', 'best_fit_mode',
        'fit_width_mode', 'fit_height_mode', 'fit_size_mode',
        'fit_manual_mode'))

    #: The actions offered at all times but while a panel over the pages
    #: greys them (page_panel.COVERED_GREYS and the panels' own).
    _GREYED_ONLY_BY_PANELS = ('lens', 'invert_color', 'zoom_in', 'zoom_out',
                              'zoom_original', 'menu_move_to',
                              'menu_open_with', 'thumbnails')

    def set_sensitivities(self) -> None:
        """Sets the main UI's widget's sensitivities appropriately."""
        general = ('properties',
                   'edit_archive',
                   'extract_page',
                   'extract_page_popup',
                   'print_page',
                   'copy_page_popup',
                   'rename_page_popup',
                   'skip_page_popup',
                   'delete_page_popup',
                   'undo',
                   'redo',
                   'undo_all',
                   'save_and_quit',
                   'close',
                   'delete',
                   'delete_permanently',
                   'open_containing_folder',
                   'open_containing_folder_popup',
                   'copy_page',
                   'slideshow',
                   'rotate_90',
                   'rotate_180',
                   'rotate_270',
                   'flip_horiz',
                   'flip_vert',
                   'next_page',
                   'previous_page',
                   'first_page',
                   'last_page',
                   'random_page',
                   'osd_panel',
                   'go_to',
                   'refresh_archive',
                   'next_archive',
                   'previous_archive',
                   'next_directory',
                   'previous_directory',
                   'keep_transformation',
                   'enhance_image') + self._NEEDS_A_BOOK

        general_sensitive = self._window.filehandler.file_loaded
        # What waits while a panel over the pages is shown, such as the
        # archive editor's (page_panel.PagePanel.greys).
        greyed = self._window.panels_grey()

        for name in general:
            sensitive = general_sensitive and name not in greyed
            self._actions.get_action(name).set_sensitive(sensitive)

        # Picked from the folder's archives: there are none to pick from
        # with a folder of pictures open.
        self._actions.get_action('random_archive').set_sensitive(
            general_sensitive
            and self._window.filehandler.archive_type is not None)

        self._actions.get_action('comments').set_sensitive(
            general_sensitive
            and self._window.filehandler.get_number_of_comments() > 0)

        file_actions = self._window.file_actions
        any_applies = False
        for name, applies in (
                ('store_webp', file_actions.can_store_pages_as_webp),
                ('shrink_pages', file_actions.can_shrink_pages),
                ('repack_book', file_actions.can_repack_book)):
            sensitive = general_sensitive and applies()
            self._actions.get_action(name).set_sensitive(sensitive)
            any_applies = any_applies or sensitive
        self._actions.get_action('menu_free_space').set_sensitive(any_applies)
        self.update_save()
        self.update_undo()

        # Only a book picked from the library can walk its books.
        library_order = self._actions.get_action('library_order')
        library_order.set_sensitive(
            self._window.filehandler.can_walk_library_list())
        library_order.show_active(
            self._window.filehandler.walks_library_list())

        # A folder of images has no one file to rename; its pages are
        # renamed one by one.
        self._actions.get_action('rename_book').set_sensitive(
            general_sensitive
            and self._window.filehandler.archive_type is not None)

        # A page stands alone only where two are shown side by side.
        self._actions.get_action('page_alone_popup').set_sensitive(
            general_sensitive and self._window.is_double_page)

        # A strip is one column read downwards: the modes that say how
        # pages sit side by side have nothing to say in it, and keep
        # what they were set to for when it is left.
        # Nor do the fit modes: a strip is drawn at a share of the
        # view's width, which zooming in and out changes.
        for name in self._GREYED_IN_A_STRIP:
            self._actions.get_action(name).set_sensitive(
                not self._window.is_continuous)

        # Only pages that were picked out can be put back.
        self._actions.get_action('unpick_pages').set_sensitive(
            general_sensitive and bool(self._window.selected_pages))

        self.set_history_sensitivities()

        self.bookmarks.set_sensitive(general_sensitive)

        # What a panel over the pages greys is greyed whatever the rest
        # above made of it, and what nothing above sets is offered again
        # once no panel greys it.
        for name in self._GREYED_ONLY_BY_PANELS:
            self._actions.get_action(name).set_sensitive(name not in greyed)
        for name in greyed:
            self._actions.get_action(name).set_sensitive(False)
        self.move_to.update_sensitivity()
        self._openwith.update_sensitivity()
        self._window.statusbar.pages_hidden = (
            self._window.covering_panel() is not None)
        # The tool bar gives up first what stays greyed while the panel
        # or the strip is shown, not what a book closing as the next
        # opens greys for a moment.
        self.toolbar.set_dormant(
            frozenset(greyed) | (self._GREYED_IN_A_STRIP
                                 if self._window.is_continuous
                                 else frozenset()))

    def set_history_sensitivities(self) -> None:
        """Offer Back and Forward only where there is a page to go to,
        and not while a panel over the pages greys them, as the archive
        editor's does."""
        greyed = self._window.panels_grey()
        self._actions.get_action('go_back').set_sensitive(
            'go_back' not in greyed and self._window.can_go_back())
        self._actions.get_action('go_forward').set_sensitive(
            'go_forward' not in greyed and self._window.can_go_forward())

# vim: expandtab:sw=4:ts=4
