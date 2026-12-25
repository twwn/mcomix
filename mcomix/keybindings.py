""" Dynamic hotkey management

This module handles the global hotkeys.  An action can answer to more than
one of them, which is why the bindings live here rather than on the menu
items: a menu model item carries a single accelerator, and this module
tells the menus which one to show.

Other modules register a callback under an action name, which has to be
one of the names in BINDING_INFO; anything else fails an assertion.  The
manager keeps three maps, because it has to get each of these three
things from the others: the callback and its arguments by action name,
the accelerators by action name, and the action name by accelerator.
The last is what a key press is looked up in.

The accelerators a reader has configured are read from the keybindings
file when the manager is built, before any action is registered, and the
defaults an action registers with are used only where that file held
nothing for it.
"""

from gi.repository import Gdk, Gtk
import json
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TYPE_CHECKING

from mcomix import constants
from mcomix import log
from mcomix import message_dialog
from mcomix import preferences
from mcomix import tools
from mcomix.i18n import _

if TYPE_CHECKING:
    from mcomix import main

#: A parsed accelerator: the key, and the modifiers held with it.
Binding = tuple[int, Gdk.ModifierType]

#: Bindings defined in this dictionary will appear in the configuration
#: dialog: a title to show against the action, and the group the
#: shortcuts editor files it under.
BINDING_INFO: "dict[str, dict[str, str]]" = {
    # Navigation between pages, archives, directories
    'previous_page': {'title': _('Previous page'), 'group': _('Navigation')},
    'next_page': {'title': _('Next page'), 'group': _('Navigation')},
    'previous_page_ff': {'title': _('Back 10 pages'), 'group': _('Navigation')},
    'next_page_ff': {'title': _('Forward 10 pages'), 'group': _('Navigation')},
    'previous_page_dynamic': {'title': _('Page to the left'), 'group': _('Navigation')},
    'next_page_dynamic': {'title': _('Page to the right'), 'group': _('Navigation')},
    'previous_page_ff_dynamic': {'title': _('10 pages to the left'), 'group': _('Navigation')},
    'next_page_ff_dynamic': {'title': _('10 pages to the right'), 'group': _('Navigation')},
    'previous_page_singlestep': {'title': _('Previous single page'), 'group': _('Navigation')},
    'next_page_singlestep': {'title': _('Next single page'), 'group': _('Navigation')},
    'previous_page_singlestep_dynamic': {'title': _('Single page to the left'), 'group': _('Navigation')},
    'next_page_singlestep_dynamic': {'title': _('Single page to the right'), 'group': _('Navigation')},

    'first_page': {'title': _('First page'), 'group': _('Navigation')},
    'last_page': {'title': _('Last page'), 'group': _('Navigation')},
    'go_to': {'title': _('Go to page'), 'group': _('Navigation')},
    'go_back': {'title': _('Back'), 'group': _('Navigation')},
    'go_forward': {'title': _('Forward'), 'group': _('Navigation')},

    'next_archive': {'title': _('Next book'), 'group': _('Navigation')},
    'previous_archive': {'title': _('Previous book'), 'group': _('Navigation')},
    'random_page': {'title': _('Random page'), 'group': _('Navigation')},
    'random_archive': {'title': _('Random book in the folder'),
                       'group': _('Navigation')},
    'shuffle_books': {'title': _('Shuffle books'), 'group': _('Navigation')},
    'library_order': {'title': _('Books in library order'), 'group': _('Navigation')},
    'next_directory': {'title': _('Next folder'), 'group': _('Navigation')},
    'previous_directory': {'title': _('Previous folder'), 'group': _('Navigation')},

    # Scrolling
    'scroll_left_bottom': {'title': _('Align bottom left'), 'group': _('Scroll')},
    'scroll_middle_bottom': {'title': _('Align bottom center'), 'group': _('Scroll')},
    'scroll_right_bottom': {'title': _('Align bottom right'), 'group': _('Scroll')},

    'scroll_left_middle': {'title': _('Align middle left'), 'group': _('Scroll')},
    'scroll_middle': {'title': _('Align center'), 'group': _('Scroll')},
    'scroll_right_middle': {'title': _('Align middle right'), 'group': _('Scroll')},

    'scroll_left_top': {'title': _('Align top left'), 'group': _('Scroll')},
    'scroll_middle_top': {'title': _('Align top center'), 'group': _('Scroll')},
    'scroll_right_top': {'title': _('Align top right'), 'group': _('Scroll')},

    'scroll_down': {'title': _('Scroll down'), 'group': _('Scroll')},
    'scroll_up': {'title': _('Scroll up'), 'group': _('Scroll')},
    'scroll_right': {'title': _('Scroll right'), 'group': _('Scroll')},
    'scroll_left': {'title': _('Scroll left'), 'group': _('Scroll')},

    'smart_scroll_up': {'title': _('Smart scroll up'), 'group': _('Scroll')},
    'smart_scroll_down': {'title': _('Smart scroll down'), 'group': _('Scroll')},

    # View
    'zoom_in': {'title': _('Zoom in'), 'group': _('Zoom')},
    'zoom_out': {'title': _('Zoom out'), 'group': _('Zoom')},
    'zoom_original': {'title': _('Normal size'), 'group': _('Zoom')},

    'keep_transformation': {'title': _('Keep transformation'), 'group': _('Image')},
    'rotate_90': {'title': _('Rotate 90° clockwise'), 'group': _('Image')},
    'rotate_180': {'title': _('Rotate 180°'), 'group': _('Image')},
    'rotate_270': {'title': _('Rotate 90° counterclockwise'), 'group': _('Image')},
    'flip_horiz': {'title': _('Flip horizontally'), 'group': _('Image')},
    'flip_vert': {'title': _('Flip vertically'), 'group': _('Image')},
    'no_autorotation': {'title': _('Never auto-rotate'), 'group': _('Image')},

    'rotate_90_width': {'title': _('Rotate 90° clockwise'), 'group': _('Auto-rotate by width')},
    'rotate_270_width': {'title': _('Rotate 90° counterclockwise'), 'group': _('Auto-rotate by width')},
    'rotate_90_height': {'title': _('Rotate 90° clockwise'), 'group': _('Auto-rotate by height')},
    'rotate_270_height': {'title': _('Rotate 90° counterclockwise'), 'group': _('Auto-rotate by height')},

    'double_page': {'title': _('Double page mode'), 'group': _('View mode')},
    'title_page_alone': {'title': _('Title page alone'), 'group': _('View mode')},
    'manga_mode': {'title': _('Manga mode'), 'group': _('View mode')},
    'continuous_mode': {'title': _('Continuous mode'), 'group': _('View mode')},
    'invert_scroll': {'title': _('Invert smart scroll'), 'group': _('Scroll')},

    'lens': {'title': _('Magnifying lens'), 'group': _('View mode')},
    'stretch': {'title': _('Stretch small images'), 'group': _('View mode')},
    'crop_borders': {'title': _('Crop borders'), 'group': _('View mode')},

    'best_fit_mode': {'title': _('Best fit mode'), 'group': _('View mode')},
    'fit_width_mode': {'title': _('Fit width mode'), 'group': _('View mode')},
    'fit_height_mode': {'title': _('Fit height mode'), 'group': _('View mode')},
    'fit_size_mode': {'title': _('Fit size mode'), 'group': _('View mode')},
    'fit_manual_mode': {'title': _('Manual zoom mode'), 'group': _('View mode')},

    # General UI
    'exit_fullscreen': {'title': _('Leave fullscreen'), 'group': _('User interface')},

    'osd_panel': {'title': _('Page information'), 'group': _('User interface')},
    'minimize': {'title': _('Minimize'), 'group': _('User interface')},
    'manual': {'title': _('Manual'), 'group': _('User interface')},
    'shortcuts': {'title': _('Keyboard shortcuts'),
                  'group': _('User interface')},
    'fullscreen': {'title': _('Fullscreen'), 'group': _('User interface')},
    'toolbar': {'title': _('Toolbar'), 'group': _('User interface')},
    'menubar': {'title': _('Menubar'), 'group': _('User interface')},
    'popup_menu': {'title': _('Context menu'),
                   'group': _('User interface')},
    'statusbar': {'title': _('Statusbar'), 'group': _('User interface')},
    'scrollbar': {'title': _('Scrollbars'), 'group': _('User interface')},
    'thumbnails': {'title': _('Thumbnails'), 'group': _('User interface')},
    'hide_all': {'title': _('Hide all'), 'group': _('User interface')},
    'slideshow': {'title': _('Slideshow'), 'group': _('User interface')},
    'pause_animation': {'title': _('Pause or resume animation'),
                        'group': _('User interface')},
    'faster_animation': {'title': _('Play animation faster'),
                         'group': _('User interface')},
    'slower_animation': {'title': _('Play animation slower'),
                         'group': _('User interface')},

    # File operations
    'delete': {'title': _('Delete'), 'group': _('File')},
    'delete_permanently': {'title': _('Delete permanently'),
                           'group': _('File')},
    'rename_page': {'title': _('Rename page'), 'group': _('File')},
    'rename_book': {'title': _('Rename archive'), 'group': _('File')},
    'make_smaller': {'title': _('Free up space'), 'group': _('File')},
    'undo': {'title': _('Undo'), 'group': _('Edit')},
    'redo': {'title': _('Redo'), 'group': _('Edit')},
    'undo_all': {'title': _('Undo all'), 'group': _('Edit')},
    'copy_page': {'title': _('Copy'), 'group': _('Edit')},
    'refresh_archive': {'title': _('Refresh'), 'group': _('File')},
    'save_book': {'title': _('Save'), 'group': _('File')},
    'close': {'title': _('Close'), 'group': _('File')},
    'quit': {'title': _('Quit'), 'group': _('File')},
    'save_and_quit': {'title': _('Quit and resume later'), 'group': _('File')},
    'extract_page': {'title': _('Save page as'), 'group': _('File')},
    'print_page': {'title': _('Print page'), 'group': _('File')},

    'comments': {'title': _('Archive comments'), 'group': _('File')},
    'properties': {'title': _('Properties'), 'group': _('File')},
    'preferences': {'title': _('Preferences'), 'group': _('Edit')},

    'edit_archive': {'title': _('Edit archive'), 'group': _('Edit')},
    'open_containing_folder': {'title': _('Open containing folder'), 'group': _('File')},
    'open': {'title': _('Open'), 'group': _('File')},
    'enhance_image': {'title': _('Enhance image'), 'group': _('Image')},
    'library': {'title': _('Library'), 'group': _('File')},
    'search_library': {'title': _("Search the library's covers"), 'group': _('File')},
    'invert_color': {'title': _('Invert image colors'), 'group': _('Image')},

    # Bookmarks
    'add_bookmark': {'title': _('Add bookmark'), 'group': _('Bookmarks')},
    'edit_bookmarks': {'title': _('Edit bookmarks'), 'group': _('Bookmarks')},

    # The page on screen, as its right-click menu offers.  Its bookmark
    # too: among the Bookmarks menu's commands it read as that menu's
    # Remove, which takes away all of the book's.
    'remove_bookmark': {'title': _('Remove bookmark'), 'group': _('Image')},
    'skip_page': {'title': _('Skip this page'), 'group': _('Image')},
    'page_alone': {'title': _('Show this page alone'), 'group': _('Image')},
    'library_cover': {'title': _('Cover in the library'),
                      'group': _('Image')},
    'write_turn': {'title': _('Save rotation to file'), 'group': _('Image')},
    'delete_page': {'title': _('Delete page'), 'group': _('Edit')},
    'unpick_pages': {'title': _('Put back pages picked out'),
                     'group': _('Edit')},
}

# Generate 9 entries for executing command 1 to 9
for i in range(1, 10):
    BINDING_INFO['execute_command_%d' % i] = {
            # The group says what kind of command it is, so the title
            # only has to tell one from another.
            'title': _('Command') + ' %d' % i,
            'group': _('External commands')
    }


#: What parse_accelerator() answers with for an accelerator Gtk will not
#: read.  No key press produces it, so it is not a binding, and it must
#: not be stored as one: see _initialize().
UNREADABLE: Binding = (0, Gdk.ModifierType(0))


#: The entry of keybindings.conf that lists the actions left without a
#: key although they have default ones.  Their own empty list does not
#: say so: every action without a key has one, and an action given its
#: first default key by a later MComix is to take it.
_WITHOUT_KEYS = 'without keys'


#: The actions that became one, under the names an earlier MComix stored
#: their keys by: the keys of all of them reach that one.
_BECAME = {'make_smaller': ('store_webp', 'shrink_pages', 'repack_book')}


def parse_accelerator(accelerator: str) -> Binding:
    """Return the (key, modifiers) <accelerator> stands for.

    Gtk.accelerator_parse() answers with a success flag in front of those
    two, and one that does not parse comes back as UNREADABLE.
    """
    ok, key, modifiers = Gtk.accelerator_parse(accelerator)
    if not ok and '<Mod1>' in accelerator:
        # GTK4 dropped <Mod1> for the Alt key it always stood for, and
        # will not parse it at all; keybindings.conf files written by
        # earlier versions are full of it.
        ok, key, modifiers = Gtk.accelerator_parse(
            accelerator.replace('<Mod1>', '<Alt>'))
    return (key, modifiers) if ok else UNREADABLE


class _KeybindingManager:
    def __init__(self, window: 'main.MainWindow') -> None:
        #: Main window instance
        self._window = window

        #: action name => (func, args, kwargs)
        self._action_to_callback: dict[str, tuple[Callable[..., Any],  # type: ignore[explicit-any]  # an action takes what it was registered with
                                                  Sequence[Any],
                                                  Mapping[str, Any]]] = {}
        #: action name => the accelerators that reach it
        self._action_to_bindings: dict[str, list[Binding]] = defaultdict(list)
        #: accelerator => action name
        self._binding_to_action: dict[Binding, str] = {}
        #: action name => the accelerators it was registered with, which
        #: reset_action() gives back
        self._defaults: dict[str, list[str]] = {}
        #: The actions whose keys the reader has all removed, as the
        #: file had them: they do not take their defaults.
        self._without_keys: set[str] = set()

        self._initialize()

    def register(self, name: str, bindings: Sequence[str],  # type: ignore[explicit-any]  # an action takes what it was registered with
                 callback: Callable[..., Any] | None = None,
                 args: Sequence[Any] | None = None,
                 kwargs: Mapping[str, Any] | None = None) -> None:
        """Have <callback> answer the action <name>, an entry of BINDING_INFO.

        Without a <callback> the key activates the window's action of the
        same name, as the menu entry for it does.

        <bindings> are the accelerators the action answers to by
        default, written the way Gtk.accelerator_parse() reads them, and
        they are used only where the reader's keybindings file held none
        for this action and does not say that it is to have none.  <args> and <kwargs> are passed to the callback
        whenever it runs; the key that was pressed is not, so an action
        bound to several keys cannot tell which of them reached it.

        An accelerator that already reaches another action is left where
        it is and only warned about, so of two actions asking for the
        same key the one registered first keeps it.
        """
        assert name in BINDING_INFO, "'%s' isn't a valid keyboard action." % name
        self._defaults[name] = list(bindings)

        if callback is None:
            callback = self._window.actiongroup.get_action(name).activate

        if args is None:
            args = []
        if kwargs is None:
            kwargs = {}

        # The accelerators the reader stored, or <bindings> where they
        # stored none for this action.  _initialize() has claimed the
        # stored ones already, so the loop below has only the defaults
        # left to take; the copy keeps it off the list it appends to
        # should that ever stop being true.
        keycodes = list(self._action_to_bindings[name])
        if not keycodes and name not in self._without_keys:
            keycodes = [parse_accelerator(binding) for binding in bindings]

        for keycode in keycodes:
            if keycode in self._binding_to_action:
                if self._binding_to_action[keycode] != name:
                    log.warning(_('Keybinding for "%(action)s" overrides hotkey for another action.'),
                                {"action": name})
                    log.warning('Binding %s overrides %r', keycode, self._binding_to_action[keycode])
            else:
                self._binding_to_action[keycode] = name
                self._action_to_bindings[name].append(keycode)

        # Show the key against the action in the menus.
        if self._action_to_bindings[name]:
            key, mod = self._action_to_bindings[name][0]
            self.announce_accelerator(name, Gtk.accelerator_name(key, mod))

        self._action_to_callback[name] = (callback, args, kwargs)

    def take_over_moved_keys(self) -> None:
        """Give each key preferences.keybinding_moves names to its new
        action, once every action has been registered with its keys.

        The key is taken off the action that held it, as edit_accel()
        takes it - and only off the action the move names, where it
        names one - and goes on the end of the new action's list, which
        keeps its own keys.  A move to the action '' takes the key off
        and gives it to none.  Done after registering rather than while
        reading the file: an action with nothing stored takes its
        defaults only where its list is empty.
        """
        moved = False
        while preferences.keybinding_moves:
            name, accelerator, only_from = \
                preferences.keybinding_moves.pop(0)
            binding = parse_accelerator(accelerator)
            holder = self._binding_to_action.get(binding)
            if holder == name:
                continue
            if only_from == '':
                # A new default: it goes only where the key is free.
                if holder is not None:
                    continue
            elif only_from is not None and holder != only_from:
                continue
            if holder is not None:
                self._action_to_bindings[holder].remove(binding)
                remaining = self._action_to_bindings[holder]
                self.announce_accelerator(
                    holder, Gtk.accelerator_name(*remaining[0])
                    if remaining else '')
            if name:
                self._binding_to_action[binding] = name
                self._action_to_bindings[name].append(binding)
                if self._action_to_bindings[name][0] == binding:
                    # Its first key now, so the one the menus show.
                    self.announce_accelerator(name, Gtk.accelerator_name(
                        *binding))
            elif holder is not None:
                del self._binding_to_action[binding]
            else:
                continue
            moved = True
        if moved:
            # Nothing the reader did, and no window to say it over yet:
            # raised, MComix did not start.  The keys have moved for
            # this session, and move again at the next start.
            try:
                self.save()
            except OSError as error:
                self._log_not_saved(error)

    def announce_accelerator(self, name: str, accelerator: str) -> None:
        """Tell the menus which key <name> answers to.

        Gtk.AccelMap, which the menu labels used to read this from, is
        not in GTK4; a menu model item carries its accelerator itself.
        """
        uimanager = getattr(self._window, 'uimanager', None)
        if uimanager is not None:
            uimanager.set_accelerator(name, accelerator)

    def edit_accel(self, name: str, new_binding: str, old_binding: str) -> str | None:
        """Give the action <name> the accelerator <new_binding>.

        <old_binding> is the accelerator it replaces, and is empty where
        the action is being given a further key rather than having one
        changed.  A replacement keeps the place the old key held in the
        action's list, so that the key the menus show does not move
        about; a further key goes on the end.

        An accelerator reaches one action only, so <new_binding> is
        taken off whatever action held it before.  That action's name is
        the answer, and None where the key was free.  The bindings are
        written to disk before returning.
        """
        assert name in BINDING_INFO, "'%s' isn't a valid keyboard action." % name

        nb = parse_accelerator(new_binding)
        old_action_with_nb = self._binding_to_action.get(nb)
        if old_action_with_nb is not None:
            # An accelerator answers to one action, so wherever it was
            # bound before, it is not bound there any more.
            self._binding_to_action.pop(nb)
            self._action_to_bindings[old_action_with_nb].remove(nb)

        ob = parse_accelerator(old_binding) if old_binding else None
        self._binding_to_action[nb] = name
        # Whether this replaces a key turns on whether the key being
        # replaced is a different one, not on which action held the new
        # key: the action can hold both, and then the old key has to go
        # just the same.  Testing the action instead let a key the same
        # action held in another column arrive here, take the else
        # branch, and leave the key it was replacing bound - so the
        # editor showed it gone while it went on working, and came back
        # the next time the dialog was opened.
        if ob is not None and ob != nb \
                and ob in self._action_to_bindings[name]:
            self._binding_to_action.pop(ob, None)
            position = self._action_to_bindings[name].index(ob)
            self._action_to_bindings[name][position] = nb
        else:
            self._action_to_bindings[name].append(nb)

        # The menus show each action's first key: <name>'s may have
        # changed, and the action the key came off may have lost its
        # first one, which its menu item went on showing.
        for changed in dict.fromkeys((name, old_action_with_nb)):
            if changed is not None:
                bindings = self._action_to_bindings[changed]
                self.announce_accelerator(
                    changed,
                    Gtk.accelerator_name(*bindings[0]) if bindings else '')
        self.save_change()
        return old_action_with_nb

    def clear_accel(self, name: str, binding: str) -> None:
        """ Remove binding for an action """
        assert name in BINDING_INFO, "'%s' isn't a valid keyboard action." % name

        ob = parse_accelerator(binding)
        self._action_to_bindings[name].remove(ob)
        self._binding_to_action.pop(ob)

        self.save_change()

    def reset_action(self, name: str) -> list[str]:
        """Give the action <name> back the keys it was registered with,
        taking each off whichever action holds it now, and save that.

        Returns the actions whose keys changed: <name>, then those a key
        was taken from.
        """
        assert name in BINDING_INFO, "'%s' isn't a valid keyboard action." % name
        changed = [name]
        for binding in self._action_to_bindings[name]:
            self._binding_to_action.pop(binding, None)
        self._action_to_bindings[name] = []
        for accelerator in self._defaults.get(name, []):
            binding = parse_accelerator(accelerator)
            holder = self._binding_to_action.get(binding)
            if holder is not None:
                self._action_to_bindings[holder].remove(binding)
                remaining = self._action_to_bindings[holder]
                self.announce_accelerator(
                    holder, Gtk.accelerator_name(*remaining[0])
                    if remaining else '')
                changed.append(holder)
            self._binding_to_action[binding] = name
            self._action_to_bindings[name].append(binding)
        bindings = self._action_to_bindings[name]
        self.announce_accelerator(
            name, Gtk.accelerator_name(*bindings[0]) if bindings else '')
        self.save_change()
        return changed

    def clear_all(self) -> None:
        """ Removes all keybindings. The changes are only persisted if
        save() is called afterwards. """
        self._action_to_callback = {}
        self._action_to_bindings = defaultdict(list)
        self._binding_to_action = {}
        self._without_keys = set()

    def action_for(self, keybinding: Binding) -> str | None:
        """The name of the action <keybinding> is bound to, or None."""
        return self._binding_to_action.get(keybinding)

    def execute(self, keybinding: Binding) -> None:
        """Run the action <keybinding> is bound to; a no-op if it is
        bound to none.

        A plain lookup is all this needs.  <keybinding> only ever
        carries the three modifiers an accelerator can be written with:
        the key controller in event.py masks the state the key was
        pressed with down to Control, Shift and Alt before it gets
        here, so the locks that would otherwise defeat a lookup - a
        NumLock that is on raises GDK_MOD2_MASK on every key - are
        already gone.  A combination carrying a modifier the binding
        does not ask for is a different accelerator, and reaching this
        action from it would fire Ctrl+Alt+S at the slideshow bound to
        Ctrl+S.
        """
        action = self._binding_to_action.get(keybinding)
        if action is None:
            return
        func, args, kwargs = self._action_to_callback[action]
        # Whether the key goes any further is for the key controller in
        # event.py to say, by what it answers.
        func(*args, **kwargs)

    def save(self) -> None:
        """ Stores the keybindings that have been set to disk. """
        # Collect keybindings for all registered actions
        action_to_keys = {
            action: [Gtk.accelerator_name(keyval, modifiers)
                     for keyval, modifiers in bindings]
            for action, bindings in self._action_to_bindings.items()
        }
        action_to_keys[_WITHOUT_KEYS] = [
            action for action, defaults in self._defaults.items()
            if defaults and not self._action_to_bindings[action]]
        with tools.atomic_write(constants.KEYBINDINGS_CONF_PATH) as fp:
            json.dump(action_to_keys, fp, indent=2)

    def save_change(self) -> None:
        """save() for a change the reader made, which says so when the
        file cannot be written: the change then holds until MComix
        quits."""
        try:
            self.save()
        except OSError as error:
            self._log_not_saved(error)
            message_dialog.tell_not_saved(
                self._window, constants.KEYBINDINGS_CONF_PATH, error)

    @staticmethod
    def _log_not_saved(error: OSError) -> None:
        """Log that the keys could not be written."""
        log.error('Could not save the keyboard shortcuts to %s: %s',
                  constants.KEYBINDINGS_CONF_PATH, error)

    def _initialize(self) -> None:
        """Restore the keybindings stored in keybindings.conf.

        Two kinds of entry are dropped rather than stored as bindings,
        both of which an action is better off without: keeping either
        leaves it with a key that cannot be pressed while filling its
        list, which is what register() reads to decide whether to fall
        back to the action's defaults.

        An accelerator Gtk will not parse comes back as UNREADABLE, and
        every one of them in the file is that same value, so two bad
        entries read as two actions asking for one key.  Saving one
        writes Gtk.accelerator_name(0, 0), the empty string, over the
        spelling the reader wrote, so a typo cannot be corrected by hand
        after the first save either.

        An accelerator another action has already taken is dropped
        because only one action can answer a key press - execute() looks
        it up in _binding_to_action, which holds one name - and the
        other action would go on showing it in its menu label and its
        editor row.  Two stored spellings can be one accelerator: an
        earlier MComix wrote the Alt key as <Mod1>, which parse_
        accelerator() still reads, beside an <Alt> written by this one.
        The action listed first in BINDING_INFO keeps the key, matching
        register(), where of two actions asking for the same one the
        first keeps it.
        """

        try:
            with open(constants.KEYBINDINGS_CONF_PATH, "r") as fp:
                stored_action_bindings = json.load(fp)
        except FileNotFoundError:
            # A profile that has never saved a key, whose actions all
            # take their defaults: nothing to report.
            stored_action_bindings = {}
        except Exception as e:
            log.error(_("Couldn't load keybindings: %s"), e)
            # MComix writes the bindings it runs with on quitting,
            # the defaults after a file it could not read: the
            # reader's own, a typo away from loading, went with it.
            tools.keep_broken(constants.KEYBINDINGS_CONF_PATH,
                              'keybindings file')
            stored_action_bindings = {}
        # The file is plain JSON a reader can edit by hand, so what it
        # holds is checked for shape as well as syntax: anything but an
        # object of lists of strings stopped MComix from starting, and a
        # single string where a list belongs bound each of its letters.
        if not isinstance(stored_action_bindings, dict):
            log.error(_("Couldn't load keybindings: %s"),
                      'not an object of action names')
            tools.keep_broken(constants.KEYBINDINGS_CONF_PATH,
                              'keybindings file')
            stored_action_bindings = {}

        without_keys = stored_action_bindings.get(_WITHOUT_KEYS)
        if isinstance(without_keys, list):
            self._without_keys = {action for action in without_keys
                                  if isinstance(action, str)}

        for action in BINDING_INFO:
            bindings = []
            stored = stored_action_bindings.get(action, [])
            if not isinstance(stored, list):
                log.warning('Ignoring the stored shortcuts %r for %r: '
                            'not a list', stored, action)
                stored = []
            for former in _BECAME.get(action, ()):
                keys = stored_action_bindings.get(former)
                if isinstance(keys, list):
                    stored = stored + keys
            for keyname in stored:
                if not isinstance(keyname, str):
                    log.warning('Ignoring the stored shortcut %r for %r: '
                                'not a name', keyname, action)
                    continue
                binding = parse_accelerator(keyname)
                if binding == UNREADABLE:
                    log.warning('Ignoring the stored shortcut %r for %r: '
                                'Gtk cannot read it', keyname, action)
                    continue
                if binding in self._binding_to_action:
                    log.warning('Ignoring the stored shortcut %r for %r: '
                                '%r has it', keyname, action,
                                self._binding_to_action[binding])
                    continue
                self._binding_to_action[binding] = action
                bindings.append(binding)
            self._action_to_bindings[action] = bindings

    def get_bindings_for_action(self, name: str) -> list[Binding]:
        """ Returns the accelerators bound to the action <name>, as
        (key, modifiers) pairs. """
        return self._action_to_bindings[name]


_manager: _KeybindingManager | None = None


def forget(window: 'main.MainWindow') -> None:
    """Drop the manager if it was built for <window>, which has closed.

    It holds that window's methods as the actions' callbacks, and is
    one for the process: kept, it would hold the window for good.
    """
    global _manager
    if _manager is not None and _manager._window is window:
        _manager = None


def keybinding_manager(window: 'main.MainWindow') -> _KeybindingManager:
    """ Returns a singleton instance of the keybinding manager. """
    global _manager
    if _manager:
        return _manager
    else:
        _manager = _KeybindingManager(window)
        return _manager

# vim: expandtab:sw=4:ts=4
