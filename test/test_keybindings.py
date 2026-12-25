"""Which action a key press reaches.

The manager holds one dictionary from accelerator to action.  These are
about what it does with a combination that is not in it, which is what
every key the reader presses over the page area goes through.
"""

import ast
import json
import os
import re
from unittest import mock

from gi.repository import Gtk

from . import MComixTest

from mcomix import constants
from mcomix import keybindings
from mcomix import message_dialog
from mcomix import preferences
import mcomix.event


def _event_tree():
    """mcomix/event.py, parsed, for what its source says."""
    source = os.path.join(os.path.dirname(mcomix.event.__file__), 'event.py')
    with open(source, encoding='utf-8') as fp:
        return ast.parse(fp.read())


class _StubUIManager:

    """Standing in for ui.MainUI, which is only told the shortcut to
    show beside an action in the menus."""

    def __init__(self):
        self.accelerators = {}

    def set_accelerator(self, name, accelerator):
        self.accelerators[name] = accelerator


class _StubWindow:

    def __init__(self):
        self.uimanager = _StubUIManager()


class KeybindingExecuteTest(MComixTest):

    def setUp(self):
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)
        self.manager = keybindings._KeybindingManager(_StubWindow())
        self.fired = []
        # The two MComix really binds to S, which differ by Shift alone.
        self.manager.register('slideshow', ['<Control>S'],
                              self.fired.append, args=['slideshow'])
        self.manager.register('extract_page', ['<Control><Shift>s'],
                              self.fired.append, args=['extract_page'])

    def _press(self, accelerator):
        self.manager.execute(keybindings.parse_accelerator(accelerator))

    def test_the_accelerator_pressed_is_the_action_that_runs(self):
        self._press('<Control>S')
        self._press('<Control><Shift>s')
        self.assertEqual(['slideshow', 'extract_page'], self.fired)

    def test_a_modifier_the_binding_does_not_ask_for_reaches_nothing(self):
        """Ctrl+Alt+S is bound to nothing, and is not Ctrl+S with an Alt
        that happens to be down: it must not start the slideshow."""
        self._press('<Control><Alt>S')
        self.assertEqual([], self.fired)

    def test_a_binding_is_not_reached_by_dropping_one_of_its_modifiers(self):
        """Ctrl+Shift+S extracts a page.  Shift+S is not that shortcut
        with the Control let go of; it is bound to nothing."""
        self._press('<Shift>S')
        self.assertEqual([], self.fired)

    def test_an_action_is_called_with_what_it_was_registered_with(self):
        called = []
        self.manager.register('close', ['<Control>W'],
                              lambda **kwargs: called.append(kwargs),
                              kwargs={'confirm': False})
        self._press('<Control>W')
        self.assertEqual([{'confirm': False}], called)

    def test_an_action_registered_without_a_callback_activates_its_namesake(self):
        """Most keys do what the menu entry of the same name does, and
        are registered without a callback of their own."""
        activated = []

        class _Action:
            def __init__(self, name):
                self.name = name

            def activate(self):
                activated.append(self.name)

        class _ActionGroup:
            def get_action(self, name):
                return _Action(name)

        self.manager._window.actiongroup = _ActionGroup()
        self.manager.register('double_page', ['d'])
        self._press('d')
        self.assertEqual(['double_page'], activated)

    def test_a_key_bound_to_nothing_is_a_no_op(self):
        self._press('<Control>y')
        self.assertEqual([], self.fired)


class StoredKeybindingsTest(MComixTest):

    """What the manager makes of the accelerators in keybindings.conf.

    That file is written by MComix but is plain JSON a reader can edit,
    and one written by an earlier version can spell an accelerator in a
    way this GTK no longer reads.  Nothing in it may leave an action
    with a key that cannot be pressed.
    """

    def setUp(self):
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)

    def _stored_manager(self, stored, defaults, moves=None):
        """Return a manager over a keybindings.conf holding <stored>,
        with each (action, default) of <defaults> registered on it to
        add the action to self.fired, with no key where the default is
        None; given <moves>, as
        preferences.keybinding_moves holds them, it takes them over."""
        if moves is not None:
            self.addCleanup(preferences.keybinding_moves.clear)
            preferences.keybinding_moves[:] = moves
        with open(constants.KEYBINDINGS_CONF_PATH, 'w') as fp:
            json.dump(stored, fp)
        self.window = _StubWindow()
        manager = keybindings._KeybindingManager(self.window)
        self.fired = []
        for action, default in defaults:
            manager.register(action, [default] if default else [],
                             self.fired.append, args=[action])
        if moves is not None:
            manager.take_over_moved_keys()
        return manager

    def _manager(self, stored):
        """A manager over <stored> with the four actions the tests use
        registered on it."""
        return self._stored_manager(stored, (
            ('slideshow', '<Control>S'),
            ('extract_page', '<Control><Shift>s'),
            ('close', '<Control>W'),
            ('quit', '<Control>Q')))

    def _press(self, manager, accelerator):
        manager.execute(keybindings.parse_accelerator(accelerator))

    @staticmethod
    def _refused():
        """The settings folder taking no file, for a with block."""
        return mock.patch.object(
            keybindings.tools, 'atomic_write',
            side_effect=PermissionError(13, 'Permission denied'))

    def test_moved_keys_that_cannot_be_saved_do_not_stop_the_start(self):
        """The error left the window half built, and MComix did not
        start after an update with a settings folder it may only read."""
        with self._refused(), self.assertLogs('mcomix', level='ERROR'), \
                mock.patch.object(message_dialog, 'tell_not_saved') as told:
            manager = self._stored_manager(
                {}, (('close', '<Control>W'), ('quit', '<Control>Q')),
                moves=[('quit', '<Control>W', None)])
        self._press(manager, '<Control>W')
        self.assertEqual(['quit'], self.fired)
        told.assert_not_called()

    def test_a_changed_key_that_cannot_be_saved_says_so(self):
        """It raised, and the list of shortcuts said nothing."""
        manager = self._manager({})
        for name, change in (
                ('edited', lambda: manager.edit_accel('quit', 'F8', '')),
                ('cleared', lambda: manager.clear_accel('quit', 'F8')),
                ('reset', lambda: manager.reset_action('quit'))):
            with self.subTest(name), self._refused(), \
                    self.assertLogs('mcomix', level='ERROR'), \
                    mock.patch.object(message_dialog,
                                      'tell_not_saved') as told:
                change()
                told.assert_called_once_with(
                    self.window, constants.KEYBINDINGS_CONF_PATH, mock.ANY)
        self.assertEqual([keybindings.parse_accelerator('<Control>Q')],
                         manager.get_bindings_for_action('quit'))

    def test_a_first_start_without_the_file_logs_no_error(self):
        """A new profile has no keybindings.conf, and every first start
        logged "Couldn't load keybindings: [Errno 2] No such file or
        directory" as an error, about a file nothing had been asked to
        write yet."""
        self.assertFalse(os.path.exists(constants.KEYBINDINGS_CONF_PATH))
        with self.assertNoLogs('mcomix', level='ERROR'):
            manager = keybindings._KeybindingManager(_StubWindow())
        manager.register('slideshow', ['<Control>S'], lambda: None)
        self.assertEqual([keybindings.parse_accelerator('<Control>S')],
                         manager.get_bindings_for_action('slideshow'))

    def _escape_manager(self, stored):
        """A manager over <stored> with Leave fullscreen on Escape and
        Quit on Ctrl+Q by default, and Escape moved to Quit."""
        return self._stored_manager(
            stored, (('exit_fullscreen', 'Escape'), ('quit', '<Control>Q')),
            [('quit', 'Escape', None)])

    def test_a_moved_key_reaches_its_new_action(self):
        """With nothing stored, Quit keeps its own default as well: an
        action takes its defaults only where it holds no key."""
        for stored in ({}, {'exit_fullscreen': ['Escape'],
                            'quit': ['<Control>q']}):
            with self.subTest(stored=stored):
                manager = self._escape_manager(stored)
                self._press(manager, 'Escape')
                self._press(manager, '<Control>Q')
                self.assertEqual(['quit', 'quit'], self.fired)
                self.assertEqual(
                    [], manager.get_bindings_for_action('exit_fullscreen'))
                with open(constants.KEYBINDINGS_CONF_PATH) as fp:
                    self.assertIn('Escape', json.load(fp)['quit'])

    def test_the_keys_of_three_commands_reach_the_one_they_became(self):
        """26.12.1 had a command for each way to make a book smaller."""
        manager = self._stored_manager(
            {'store_webp': ['<Control>1'], 'shrink_pages': [],
             'repack_book': ['<Control>3'], 'make_smaller': ['<Control>4']},
            [('make_smaller', None)])
        for accelerator in ('<Control>1', '<Control>3', '<Control>4'):
            self._press(manager, accelerator)
        self.assertEqual(['make_smaller'] * 3, self.fired)
        manager.save()
        with open(constants.KEYBINDINGS_CONF_PATH) as fp:
            stored = json.load(fp)
        self.assertEqual(3, len(stored['make_smaller']))
        self.assertNotIn('store_webp', stored)

    def test_a_function_whose_keys_were_removed_stays_without(self):
        """Its default keys were back at the next start: the file had an
        empty list for it, as for every function without a key."""
        manager = self._manager({})
        with mock.patch.object(message_dialog, 'tell_not_saved'):
            manager.clear_accel('close', '<Control>W')
        # A key taken for another function leaves the one it came off
        # without any as well.
        manager.edit_accel('extract_page', '<Control>Q', '')
        for start in ('next', 'the one after'):
            with self.subTest(start):
                with open(constants.KEYBINDINGS_CONF_PATH) as fp:
                    manager = self._manager(json.load(fp))
                self._press(manager, '<Control>W')
                self.assertEqual([], self.fired)
                self.assertEqual([], manager.get_bindings_for_action('quit'))
                self.assertNotIn('close', self.window.uimanager.accelerators)
                manager.save()
        manager.reset_action('close')
        with open(constants.KEYBINDINGS_CONF_PATH) as fp:
            manager = self._manager(json.load(fp))
        self._press(manager, '<Control>W')
        self.assertEqual(['close'], self.fired)

    def test_all_functions_reset_have_their_default_keys(self):
        manager = self._manager({'close': [], 'without keys': ['close', 7]})
        self.assertEqual([], manager.get_bindings_for_action('close'))
        manager.clear_all()
        manager.register('close', ['<Control>W'], lambda: None)
        self.assertEqual([keybindings.parse_accelerator('<Control>W')],
                         manager.get_bindings_for_action('close'))

    def test_the_menus_show_the_first_key_each_action_holds(self):
        """The menus read the key beside an action from what the manager
        tells them; an action holding none is not mentioned."""
        self._manager({'slideshow': ['<Control>F5', '<Control>S'],
                       'close': []})
        self.assertEqual(
            {'slideshow': Gtk.accelerator_name(
                *keybindings.parse_accelerator('<Control>F5')),
             'extract_page': Gtk.accelerator_name(
                 *keybindings.parse_accelerator('<Control><Shift>s')),
             'close': Gtk.accelerator_name(
                 *keybindings.parse_accelerator('<Control>W')),
             'quit': Gtk.accelerator_name(
                 *keybindings.parse_accelerator('<Control>Q'))},
            self.window.uimanager.accelerators)

    def test_an_old_key_file_gives_ctrl_s_to_save_and_f5_to_the_slideshow(
            self):
        """File > Save came on CTRL+S, which the slideshow had; the
        slideshow took F5 from Refresh, which took CTRL+R.  The moves are
        those a preferences file from before format 15 queues."""
        self.addCleanup(preferences.keybinding_moves.clear)
        preferences.keybinding_moves.clear()
        preferences._migrate_preferences(
            {preferences._FORMAT_VERSION_KEY: 14})
        moves = list(preferences.keybinding_moves)
        manager = self._stored_manager(
            {'slideshow': ['<Control>S'],
             'refresh_archive': ['<Control><Shift>R', 'F5']},
            (('save_book', '<Control>S'), ('slideshow', 'F5'),
             ('refresh_archive', '<Control>R')), moves)
        expected = {'save_book': ['<Control>S'], 'slideshow': ['F5'],
                    'refresh_archive': ['<Control><Shift>R', '<Control>R']}
        for name, accelerators in expected.items():
            self.assertEqual(
                [keybindings.parse_accelerator(accelerator)
                 for accelerator in accelerators],
                manager.get_bindings_for_action(name), name)

    def test_the_menus_show_the_keys_an_old_key_file_moves(self):
        """The menus learn a moved key from both ends: File > Save
        shows CTRL+S and Slideshow F5 in the first session after the
        upgrade, not only after the next start."""
        self.addCleanup(preferences.keybinding_moves.clear)
        preferences.keybinding_moves.clear()
        preferences._migrate_preferences(
            {preferences._FORMAT_VERSION_KEY: 14})
        self._stored_manager(
            {'slideshow': ['<Control>S'], 'refresh_archive': ['F5']},
            (('save_book', '<Control>S'), ('slideshow', 'F5'),
             ('refresh_archive', '<Control>R')),
            list(preferences.keybinding_moves))
        shown = self.window.uimanager.accelerators
        for name, accelerator in (('save_book', '<Control>S'),
                                  ('slideshow', 'F5'),
                                  ('refresh_archive', '<Control>R')):
            self.assertEqual(Gtk.accelerator_name(
                *keybindings.parse_accelerator(accelerator)),
                shown.get(name), name)

    def test_an_old_key_file_gives_ctrl_m_to_hide_all(self):
        """CTRL+M went from the menubar to Hide all: off the menubar
        where it still had it, onto Hide all where it was free, and left
        with an action it was given to by hand."""
        self.addCleanup(preferences.keybinding_moves.clear)
        defaults = (('menubar', None), ('hide_all', 'i'),
                    ('slideshow', 'F5'))
        ctrl_m = keybindings.parse_accelerator('<Control>M')
        for stored, holder in (
                ({'menubar': ['<Control>m'], 'hide_all': ['i']}, 'hide_all'),
                ({'menubar': ['<Control>b'], 'hide_all': ['i']}, 'hide_all'),
                ({'menubar': [], 'slideshow': ['<Control>m']}, 'slideshow')):
            with self.subTest(stored=stored):
                preferences.keybinding_moves.clear()
                preferences._migrate_preferences(
                    {preferences._FORMAT_VERSION_KEY: 15})
                manager = self._stored_manager(
                    stored, [(name, key) for name, key in defaults if key],
                    list(preferences.keybinding_moves))
                self.assertEqual(holder, manager._binding_to_action[ctrl_m])
                if holder == 'hide_all':
                    self.assertEqual(
                        'i', self.window.uimanager.accelerators['hide_all'])
                self.assertNotIn(
                    ctrl_m, manager.get_bindings_for_action('menubar'))
                self.assertEqual(keybindings.parse_accelerator('i'),
                                 manager.get_bindings_for_action(
                                     'hide_all')[0])

    def test_an_old_key_file_takes_n_off_minimize(self):
        """N hid the window at a slip of the finger.  It comes off
        Minimize, and stays with an action it was given to by hand."""
        self.addCleanup(preferences.keybinding_moves.clear)
        n = keybindings.parse_accelerator('n')
        for stored, holder in (({'minimize': ['n']}, None),
                               ({'minimize': ['n', 'F9']}, None),
                               ({'minimize': [], 'slideshow': ['n']},
                                'slideshow')):
            with self.subTest(stored=stored):
                preferences.keybinding_moves.clear()
                preferences._migrate_preferences(
                    {preferences._FORMAT_VERSION_KEY: 16})
                manager = self._stored_manager(
                    stored, [('minimize', None), ('slideshow', 'F5')],
                    list(preferences.keybinding_moves))
                self.assertEqual(holder, manager._binding_to_action.get(n))
                self.assertNotIn(
                    n, manager.get_bindings_for_action('minimize'))
        self.assertEqual([keybindings.parse_accelerator('F9')],
                         self._stored_manager(
                             {'minimize': ['n', 'F9']}, [('minimize', None)],
                             [('', 'n', 'minimize')])
                         .get_bindings_for_action('minimize'))

    def test_the_menus_show_what_a_moved_key_leaves_its_holder(self):
        """A key moved off an action changes the key its menu shows: the
        next it holds, or none."""
        for stored, left in (
                ({'exit_fullscreen': ['Escape', 'F11']}, 'F11'),
                ({}, '')):
            with self.subTest(stored=stored):
                self._escape_manager(stored)
                self.assertEqual(
                    left,
                    self.window.uimanager.accelerators['exit_fullscreen'])
                self.assertEqual(
                    Gtk.accelerator_name(
                        *keybindings.parse_accelerator('<Control>Q')),
                    self.window.uimanager.accelerators['quit'])

    def test_a_move_that_does_not_apply_does_not_stop_the_next(self):
        """Each kind of move that is passed over - a key already where
        it goes, a new default whose key is taken, a key held by another
        action than the one named - leaves the moves after it to run."""
        escape = keybindings.parse_accelerator('Escape')
        for skipped in (('quit', '<Control>Q', None),
                        ('quit', '<Control>S', ''),
                        ('quit', '<Control>S', 'close')):
            with self.subTest(skipped=skipped):
                manager = self._stored_manager(
                    {}, (('exit_fullscreen', 'Escape'),
                         ('quit', '<Control>Q'),
                         ('slideshow', '<Control>S')),
                    [skipped, ('quit', 'Escape', None)])
                self.assertIn(escape, manager.get_bindings_for_action('quit'))

    def test_no_move_taken_leaves_the_file_as_it_was(self):
        """The file is written again only where a move changed a key."""
        stored = {'quit': ['Escape']}
        self._escape_manager(stored)
        with open(constants.KEYBINDINGS_CONF_PATH) as fp:
            self.assertEqual(json.dumps(stored), fp.read())

    def test_a_key_already_where_it_is_moved_to_is_left(self):
        manager = self._escape_manager({'quit': ['Escape']})
        self.assertEqual([keybindings.parse_accelerator('Escape')],
                         manager.get_bindings_for_action('quit'))

    def _ten_page_manager(self, stored):
        """A manager over <stored> with SHIFT+ALT+Left moved, as format 7
        moves it, from Back 10 pages to 10 pages to the left."""
        return self._stored_manager(
            stored, (('previous_page_ff', '<Shift>Page_Up'),
                     ('zoom_in', 'plus'),
                     ('previous_page_ff_dynamic', '<Shift><Alt>Left')),
            [('previous_page_ff_dynamic', '<Shift><Alt>Left',
              'previous_page_ff')])

    def test_a_key_moves_off_the_action_that_held_it_by_default(self):
        left = keybindings.parse_accelerator('<Shift><Alt>Left')
        manager = self._ten_page_manager(
            {'previous_page_ff': ['<Shift>Page_Up', '<Shift><Alt>Left'],
             'zoom_in': ['plus']})
        self.assertEqual(
            [left], manager.get_bindings_for_action('previous_page_ff_dynamic'))
        self.assertEqual([keybindings.parse_accelerator('<Shift>Page_Up')],
                         manager.get_bindings_for_action('previous_page_ff'))

    def test_a_key_the_reader_bound_elsewhere_stays_there(self):
        left = keybindings.parse_accelerator('<Shift><Alt>Left')
        manager = self._ten_page_manager(
            {'previous_page_ff': ['<Shift>Page_Up'],
             'zoom_in': ['plus', '<Shift><Alt>Left']})
        self.assertIn(left, manager.get_bindings_for_action('zoom_in'))
        self.assertEqual(
            [], manager.get_bindings_for_action('previous_page_ff_dynamic'))

    def _new_default_manager(self, stored):
        """A manager over <stored> with CTRL+Plus given to Zoom in as
        a new default, as format 10 gives it."""
        return self._stored_manager(
            stored, (('zoom_in', 'plus'), ('slideshow', '<Control>S')),
            [('zoom_in', '<Control>plus', '')])

    def test_a_new_default_joins_the_keys_a_file_lists(self):
        """Every keybindings.conf lists Zoom in, which therefore never
        took a default added later."""
        manager = self._new_default_manager(
            {'zoom_in': ['plus'], 'slideshow': ['<Control>S']})
        self.assertEqual(
            [keybindings.parse_accelerator(key)
             for key in ('plus', '<Control>plus')],
            manager.get_bindings_for_action('zoom_in'))

    def test_a_new_default_the_reader_bound_elsewhere_stays_there(self):
        plus = keybindings.parse_accelerator('<Control>plus')
        manager = self._new_default_manager(
            {'zoom_in': ['plus'], 'slideshow': ['<Control>plus']})
        self.assertEqual([plus], manager.get_bindings_for_action('slideshow'))
        self.assertNotIn(plus, manager.get_bindings_for_action('zoom_in'))

    def test_a_file_of_the_wrong_shape_leaves_the_defaults(self):
        """Any JSON that was not an object of lists of names stopped
        MComix before it had a window, and a name where a list belongs
        bound every letter of it."""
        default = [keybindings.parse_accelerator('<Control>S')]
        for stored in ([], 'x', {'slideshow': None},
                       {'slideshow': '<Control>S'}, {'slideshow': [1]}):
            with self.subTest(stored=stored):
                manager = self._manager(stored)
                self.assertEqual(default,
                                 manager.get_bindings_for_action('slideshow'))

    def test_a_shortcut_ignored_does_not_stop_the_ones_after_it(self):
        """Each kind of stored entry that is dropped - not a name, not
        an accelerator, a key another action holds - leaves the entries
        after it in the list bound."""
        f5 = keybindings.parse_accelerator('F5')
        for bad in (1, '<Nonsense>', '<Control>W'):
            with self.subTest(bad=bad):
                manager = self._manager({'close': ['<Control>W'],
                                         'quit': [bad, 'F5']})
                self.assertEqual(
                    [f5], manager.get_bindings_for_action('quit'))

    def test_a_file_that_is_not_json_leaves_the_defaults(self):
        with open(constants.KEYBINDINGS_CONF_PATH, 'w') as fp:
            fp.write('not json')
        with self.assertLogs('mcomix', level='ERROR'):
            manager = keybindings._KeybindingManager(_StubWindow())
        manager.register('slideshow', ['<Control>S'], lambda: None)
        self.assertEqual([keybindings.parse_accelerator('<Control>S')],
                         manager.get_bindings_for_action('slideshow'))

    def test_a_file_it_cannot_read_is_kept_rather_than_written_over(self):
        """The defaults it falls back to were saved on quitting, over
        the reader's hand-edited file with its one stray comma (upstream
        bug 155).  The file is kept beside, as preferences.conf is."""
        for content in ('{"slideshow": ["<Control>S"],}', '[]'):
            with self.subTest(content=content):
                with open(constants.KEYBINDINGS_CONF_PATH, 'w') as fp:
                    fp.write(content)
                with self.assertLogs('mcomix', level='ERROR'):
                    manager = keybindings._KeybindingManager(_StubWindow())
                manager.register('slideshow', ['<Control>S'], lambda: None)
                manager.save()
                with open(constants.KEYBINDINGS_CONF_PATH + '.broken') as fp:
                    self.assertEqual(content, fp.read())

    def test_a_shortcut_this_gtk_cannot_read_falls_back_to_the_default(self):
        """A stored accelerator that does not parse used to be kept as
        the (0, 0) parse_accelerator() answers with.  That is a binding
        no key press can produce, and it filled the action's list, so
        the default was never applied: one bad line left the action with
        no shortcut at all."""
        manager = self._manager({'slideshow': ['no-such-key']})
        self.assertEqual([keybindings.parse_accelerator('<Control>S')],
                         manager.get_bindings_for_action('slideshow'))
        self._press(manager, '<Control>S')
        self.assertEqual(['slideshow'], self.fired)

    def test_two_shortcuts_this_gtk_cannot_read_are_not_the_same_shortcut(self):
        """Every accelerator that fails to parse comes back as the same
        (0, 0), so two of them in one file read as two actions asking
        for one key.  They are two unrelated bad lines."""
        manager = self._manager({'slideshow': ['no-such-key'],
                                 'extract_page': ['also-bad']})
        self._press(manager, '<Control>S')
        self._press(manager, '<Control><Shift>s')
        self.assertEqual(['slideshow', 'extract_page'], self.fired)

    def test_an_unreadable_shortcut_is_not_written_back_over_the_stored_one(self):
        """Gtk.accelerator_name(0, 0) is the empty string, so saving a
        kept (0, 0) replaced the accelerator the reader had written with
        nothing, and the typo could not be corrected by hand afterwards
        because the original spelling was gone."""
        manager = self._manager({'slideshow': ['no-such-key']})
        manager.save()
        with open(constants.KEYBINDINGS_CONF_PATH) as fp:
            self.assertEqual(['<Control>s'], json.load(fp)['slideshow'])

    def test_one_shortcut_stored_for_two_actions_reaches_only_one(self):
        """<Mod1>x and <Alt>x are the same accelerator - the first is
        how MComix wrote the Alt key before GTK4 - so a file can hold
        one binding under two actions.  Only one action can answer a key
        press, and the other must not go on showing the key in its menu
        label and its editor row."""
        manager = self._manager({'close': ['<Mod1>x'], 'quit': ['<Alt>x']})
        alt_x = keybindings.parse_accelerator('<Alt>x')
        holders = [action for action in ('close', 'quit')
                   if alt_x in manager.get_bindings_for_action(action)]
        self.assertEqual(['close'], holders)
        self._press(manager, '<Alt>x')
        self.assertEqual(['close'], self.fired)
        # quit stored nothing that survived, so it keeps its default.
        self._press(manager, '<Control>Q')
        self.assertEqual(['close', 'quit'], self.fired)


class DefaultKeybindingsTest(MComixTest):

    """The accelerators the actions in event.py register with.

    A default that Gtk.accelerator_parse() will not read is the one case
    _initialize()'s guard cannot catch, because it never goes near the
    keybindings file: register() would claim
    keybindings.UNREADABLE for it, and the action would end up with no
    key that can be pressed.  Nothing would say so - the shortcuts
    editor would show the action with an empty accelerator, as it does
    for one that is genuinely unbound.  So the defaults are read out of
    the source rather than from a running window, which needs neither a
    MainWindow nor the manager singleton.
    """

    #: Actions whose names are built at import time rather than written
    #: out, so that ast cannot read them as constants.
    GENERATED = 'execute_command_'

    def _registered(self):
        """Return {action name: [accelerator, ...]} for every
        manager.register() call in event.py whose arguments are literal.

        The name and the accelerators of a call that builds either of
        them come back as None, so that a call this cannot read shows up
        rather than being silently left out.
        """
        tree = _event_tree()

        def literal(node):
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.List) and all(
                    isinstance(e, ast.Constant) for e in node.elts):
                return [e.value for e in node.elts]
            return None

        return [(literal(call.args[0]), literal(call.args[1]))
                for call in ast.walk(tree)
                if isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == 'register'
                and len(call.args) >= 2]

    def test_every_default_accelerator_can_be_parsed(self):
        unreadable = [(action, accelerator)
                      for action, accelerators in self._registered()
                      if accelerators is not None
                      for accelerator in accelerators
                      if keybindings.parse_accelerator(accelerator)
                      == keybindings.UNREADABLE]
        self.assertEqual([], unreadable)

    def test_no_default_key_is_given_to_two_actions(self):
        """The action registered first keeps a key given to two, and
        the other is left without it: Print page took CTRL+P from the
        previous folder that way."""
        holders = {}
        for action, accelerators in self._registered():
            for accelerator in accelerators or ():
                holders.setdefault(keybindings.parse_accelerator(accelerator),
                                   []).append(action)
        self.assertEqual({}, {key: actions for key, actions in holders.items()
                              if len(set(actions)) > 1})

    def test_every_action_the_editor_offers_is_registered(self):
        """BINDING_INFO is what the shortcuts editor lists, so an action
        in it that nothing registers is a row the reader can give a key
        to that then runs nothing."""
        registered = {action for action, _accelerators in self._registered()
                      if action is not None}
        self.assertEqual(
            [], [action for action in keybindings.BINDING_INFO
                 if action not in registered
                 and not action.startswith(self.GENERATED)])

    def test_the_generated_command_actions_are_registered(self):
        """The nine external command actions are registered in a loop, so
        their names are not literals and the check above cannot see
        them.  What can be read is that the loop is there."""
        self.assertTrue(
            any(action is None for action, _accelerators
                in self._registered()))
        self.assertEqual(
            9, len([action for action in keybindings.BINDING_INFO
                    if action.startswith(self.GENERATED)]))


class DocumentedMouseBindingsTest(MComixTest):

    """What docs/shortcuts.md promises the mouse can do.

    The page documented "Mouse4" for the OSD panel, and event.py had a
    branch for button 4 to match - but GDK turns X11 buttons 4 and 5 into
    scroll events and never hands them to a click gesture, so the branch
    could not run and the documented binding did nothing.  Nothing noticed
    because the code and the page agreed with each other while both were
    wrong about GTK.
    """

    #: The page's name for each button the handlers act on.  The thumb
    #: buttons are named for what a mouse prints on them, which is how a
    #: reader knows them; nothing prints a number on a mouse button.
    SPELLINGS = {1: 'LeftMouse', 2: 'MiddleMouse', 3: 'RightMouse',
                 8: 'BackMouse', 9: 'ForwardMouse'}

    #: Any word with Mouse in it, which is how the page names both the
    #: buttons and the wheel.
    MOUSE_WORD = re.compile(r'\b\w*Mouse\w*\b')

    #: The wheel among those: GDK reports it as a scroll rather than as
    #: a button, so it is no business of the click handlers.
    WHEEL_WORD = re.compile(r'\bMouseWheel\w*\b')

    def _named_on_the_page(self):
        """Every button name docs/shortcuts.md uses."""
        page = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(mcomix.event.__file__))),
            'docs', 'shortcuts.md')
        with open(page, encoding='utf-8') as fp:
            return set(self.MOUSE_WORD.findall(
                self.WHEEL_WORD.sub('', fp.read())))

    def _documented_buttons(self):
        """Every button the keybindings page names, by number."""
        by_name = {name: button for button, name in self.SPELLINGS.items()}
        return {by_name[name] for name in self._named_on_the_page()
                if name in by_name}

    def _handled_buttons(self):
        """Every button the click handlers in event.py branch on."""
        tree = _event_tree()
        handled = set()
        for function in ast.walk(tree):
            if not (isinstance(function, ast.FunctionDef)
                    and function.name in ('mouse_press_event',
                                          'mouse_release_event')):
                continue
            for node in ast.walk(function):
                if (isinstance(node, ast.Compare)
                        and isinstance(node.left, ast.Name)
                        and node.left.id == 'button'
                        and len(node.comparators) == 1
                        and isinstance(node.comparators[0], ast.Constant)):
                    handled.add(node.comparators[0].value)
        return handled

    def test_the_page_names_no_button_the_handlers_do_not_act_on(self):
        self.assertEqual(set(), self._documented_buttons()
                         - self._handled_buttons())

    def test_the_page_names_every_button_under_a_name_spellings_knows(self):
        """A button documented under a name nothing here recognises is a
        binding the comparison above quietly skips, which is how "Mouse4"
        stayed on the page while it could not fire."""
        self.assertEqual(set(), self._named_on_the_page()
                         - set(self.SPELLINGS.values()))

    def test_the_handlers_act_on_no_button_gdk_reports_as_a_scroll(self):
        """Buttons 4 and 5 are the wheel on X11 and arrive as scroll
        events: a branch on either of them in a click handler is dead."""
        self.assertEqual(set(), self._handled_buttons() & {4, 5})

    def test_the_buttons_the_handlers_do_act_on_are_the_expected_ones(self):
        """So that a branch added or lost shows up here rather than only
        in whichever of the two assertions above happens to cover it."""
        self.assertEqual({1, 2, 3, 8, 9}, self._handled_buttons())


class DocumentedKeyBindingsTest(MComixTest):

    """Whether docs/shortcuts.md names the keys MComix binds.

    The page is the only list of the bindings a reader ever sees, and
    nothing checked it: it said the first page was on "Pos1", which is the
    German name for Home, it put the single-step page turns on CTRL+SHIFT
    when they are on CTRL, and it left out the keypad key of every pair
    that has one.  Compared by parsing both sides into (keyval, modifiers)
    rather than by spelling, so the page can go on writing KeyPadHome for
    what Gtk calls KP_Home.
    """

    #: Each row of the page whose keys can be compared one for one with
    #: an action in BINDING_INFO.  A mouse binding inside a row is
    #: skipped - DocumentedMouseBindingsTest covers those - and a row
    #: standing for several actions is left out of the table entirely,
    #: which is why "Scroll to left, right, bottom, top" and the two
    #: rows naming a whole-page turn beside a ten-page one are absent.
    ROWS = {
        'Open': 'open',
        'Library: shows it, or gives the pages back': 'library',
        'Close': 'close',
        'Previous page': 'previous_page',
        'Page to the right': 'next_page_dynamic',
        'Page to the left': 'previous_page_dynamic',
        'Back 10 pages': 'previous_page_ff',
        '10 pages to the right': 'next_page_ff_dynamic',
        '10 pages to the left': 'previous_page_ff_dynamic',
        'Next single page (in double page mode)': 'next_page_singlestep',
        'Single page to the right (in double page mode)':
            'next_page_singlestep_dynamic',
        'Single page to the left (in double page mode)':
            'previous_page_singlestep_dynamic',
        'Previous single page (in double page mode)':
            'previous_page_singlestep',
        'First page': 'first_page',
        'Last page': 'last_page',
        'Go to page': 'go_to',
        'Next book': 'next_archive',
        'Previous book': 'previous_archive',
        'Next folder': 'next_directory',
        'Previous folder': 'previous_directory',
        'Scroll down': 'scroll_down',
        'Scroll up': 'scroll_up',
        'Scroll left': 'scroll_left',
        'Scroll right': 'scroll_right',
        'Invert smart scroll': 'invert_scroll',
        'Page information': 'osd_panel',
        'Fullscreen': 'fullscreen',
        'Leave fullscreen': 'exit_fullscreen',
        'Double page mode': 'double_page',
        'Manga mode': 'manga_mode',
        'Continuous mode': 'continuous_mode',
        'Slideshow': 'slideshow',
        'Pause or resume animation': 'pause_animation',
        'Best fit mode': 'best_fit_mode',
        'Fit width mode': 'fit_width_mode',
        'Fit height mode': 'fit_height_mode',
        'Fit size mode': 'fit_size_mode',
        'Manual zoom mode': 'fit_manual_mode',
        'Stretch small images': 'stretch',
        'Crop borders': 'crop_borders',
        'Zoom in': 'zoom_in',
        'Zoom out': 'zoom_out',
        'Normal size': 'zoom_original',
        'Rotate 90° clockwise': 'rotate_90',
        'Rotate 90° counterclockwise': 'rotate_270',
        'Keep transformation': 'keep_transformation',
        'Invert image colors': 'invert_color',
        'Thumbnails': 'thumbnails',
        'Hide all': 'hide_all',
        'Preferences': 'preferences',
        'Manual': 'manual',
        'Keyboard shortcuts': 'shortcuts',
        'Archive comments': 'comments',
        'Properties': 'properties',
        'Enhance image': 'enhance_image',
        'Save page as': 'extract_page',
        'Refresh: reads the book again from its folder or archive':
            'refresh_archive',
        'Save: writes the changes to the pages into the archive':
            'save_book',
        'Delete: the pages picked out, or the file': 'delete',
        'Undo': 'undo',
        'Redo': 'redo',
        'Add bookmark': 'add_bookmark',
        'Edit archive': 'edit_archive',
        'Edit bookmarks': 'edit_bookmarks',
        'Quit': 'quit',
        'Quit and resume later': 'save_and_quit',
    }

    #: How the page writes each modifier.
    MODIFIERS = {'CTRL+': '<Control>', 'SHIFT+': '<Shift>', 'ALT+': '<Alt>'}

    #: How the page spells a key Gtk calls something else.  Gtk's names
    #: for the printable keys are lower case and, unlike a letter, do not
    #: parse in any other case.  Looked up as a whole name rather than
    #: replaced as a substring, because Space is inside BackSpace.
    KEY_NAMES = {
        'PageDown': 'Page_Down',
        'PageUp': 'Page_Up',
        'Backspace': 'BackSpace',
        'TAB': 'Tab',
        'Plus': 'plus',
        'Minus': 'minus',
        'Equal': 'equal',
        'Space': 'space',
        '?': 'question',
    }

    #: What the page puts in front of a keypad key's name.
    KEYPAD = 'KeyPad'

    def _page(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(mcomix.event.__file__))),
            'docs', 'shortcuts.md')
        with open(path, encoding='utf-8') as fp:
            return fp.read()

    def _documented(self):
        """Return {row label: {binding, ...}} for the rows in ROWS."""
        documented = {}
        for line in self._page().splitlines():
            label, _, bindings = line.partition(' | ')
            if label not in self.ROWS:
                continue
            documented[label] = {
                keybindings.parse_accelerator(self._translate(key))
                for key in map(str.strip, bindings.split(','))
                if 'Mouse' not in key}
        return documented

    def _translate(self, key):
        """Turn the page's spelling of <key> into Gtk's."""
        for theirs, ours in self.MODIFIERS.items():
            key = key.replace(theirs, ours)
        # Whatever follows the last modifier is the key's own name.
        modifiers, bracket, name = key.rpartition('>')
        keypad = name.startswith(self.KEYPAD)
        if keypad:
            name = name[len(self.KEYPAD):]
        name = self.KEY_NAMES.get(name, name)
        return modifiers + bracket + ('KP_' + name if keypad else name)

    def _registered(self):
        """Return {action: {binding, ...}} from event.py's defaults."""
        tree = _event_tree()
        return {
            call.args[0].value: {keybindings.parse_accelerator(element.value)
                                 for element in call.args[1].elts}
            for call in ast.walk(tree)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == 'register' and len(call.args) >= 2
            and isinstance(call.args[0], ast.Constant)
            and isinstance(call.args[1], ast.List)
            and all(isinstance(element, ast.Constant)
                    for element in call.args[1].elts)}

    def test_every_row_this_test_names_is_on_the_page(self):
        """So that renaming a row silently drops it out of the comparison
        rather than being checked against nothing."""
        self.assertEqual(set(self.ROWS), set(self._documented()))

    def test_no_documented_key_is_one_gtk_cannot_read(self):
        """A spelling neither the page nor SPELLINGS accounts for parses
        as UNREADABLE, which would otherwise quietly compare equal to
        another unreadable one."""
        unreadable = {label for label, bindings in self._documented().items()
                      if keybindings.UNREADABLE in bindings}
        self.assertEqual(set(), unreadable)

    def test_the_page_names_the_keys_the_actions_are_bound_to(self):
        registered = self._registered()
        documented = self._documented()
        wrong = {label: (documented[label], registered[action])
                 for label, action in self.ROWS.items()
                 if documented[label] != registered[action]}
        self.assertEqual({}, wrong)


class DocumentedTitlesTest(MComixTest):

    """Whether docs/shortcuts.md names each function as the Shortcuts
    tab does.

    The page tells the reader to find a function by typing its name into
    the tab's search field, and 29 of its rows named one in words the
    tab does not use ("Open file" for Open, "Reset zoom" for Normal
    size), so the field found nothing.  A row starts with the tab's
    title, word for word; an explanation follows after a colon or in
    brackets.
    """

    #: Rows of what the mouse does with no function in the tab behind
    #: it.
    GESTURES = {
        'Scroll by dragging the page',
        'Pick a page out, or put it back',
        'Mark a page to swap, or swap it with the marked one',
        'Swap two pages side by side',
    }

    _page = DocumentedKeyBindingsTest._page
    _registered = DocumentedKeyBindingsTest._registered

    def _titles(self, group=None):
        return {info['title'] for info in keybindings.BINDING_INFO.values()
                if group is None or info['group'] == group}

    def _names_titles(self, label, titles):
        """Whether <label>, up to its explanation, is one title or a
        range "<title> to <title>"."""
        head = re.split(r': | \(', label, maxsplit=1)[0]
        return head in titles or all(
            part in titles for part in head.split(' to '))

    def _table(self, header):
        """Return the cells of the rows of every table under <header>."""
        rows, inside = [], False
        for line in self._page().splitlines():
            if line == header:
                inside = True
            elif inside and not line.strip():
                inside = False
            elif inside and not line.startswith('-'):
                rows.append([cell.strip() for cell in line.split(' | ')])
        return rows

    def test_every_function_row_starts_with_the_tab_s_title(self):
        rows = self._table('Function | Binding')
        self.assertGreater(len(rows), 80)
        titles = self._titles()
        self.assertEqual([], [
            row[0] for row in rows if row[0] not in self.GESTURES
            and not self._names_titles(row[0], titles)])

    def test_the_keyless_table_files_each_function_under_its_tab_group(self):
        rows = self._table('Group | Functions')
        self.assertTrue(rows)
        wrong = []
        for group, functions in rows:
            titles = self._titles(group)
            wrong += [(group, name) for name in
                      re.sub(r' \(.*?\)', '', functions).split(', ')
                      if name not in titles]
        self.assertEqual([], wrong)

    def test_the_keyless_table_lists_every_function_without_a_key(self):
        registered = self._registered()
        listed = {(group, name) for group, functions
                  in self._table('Group | Functions')
                  for name in re.sub(r' \(.*?\)', '', functions).split(', ')}
        keyless = {(info['group'], info['title'])
                   for action, info in keybindings.BINDING_INFO.items()
                   if not registered.get(action)
                   # Registered in a loop, which _registered() does
                   # not read; the table above gives them 1 to 9.
                   and info['group'] != 'External commands'}
        self.assertEqual(set(), keyless - listed)

    def test_the_editor_table_names_the_functions_whose_keys_it_takes(self):
        rows = self._table('Editor command | Default key | Takes the key of')
        self.assertTrue(rows)
        titles = self._titles()
        self.assertEqual([], [
            name for row in rows for name in row[2].split(', ')
            if name not in titles])

# vim: expandtab:sw=4:ts=4
