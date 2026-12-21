"""The keyboard shortcut editor in the preferences dialog.

It was a Gtk.TreeStore of groups and the actions under them, drawn by a
Gtk.TreeView whose shortcut columns were Gtk.CellRendererAccels. What
the renderers did - taking the next combination pressed, clearing on
backspace, and taking a shortcut away from wherever it was bound before
- is what these are about.
"""

import os
import unittest.mock

from gi.repository import Gdk, GLib, Graphene, Gtk

from . import MComixTest, descendants, pump, wait_for

from mcomix import column_list
from mcomix import constants
from mcomix import keybindings
from mcomix import keybindings_editor
from mcomix import preferences_dialog


class _StubUIManager:

    def __init__(self):
        self.announced = []

    def set_accelerator(self, name, accelerator):
        self.announced.append((name, accelerator))


class _StubWindow:

    def __init__(self):
        self.uimanager = _StubUIManager()


class KeybindingEditorTest(MComixTest):

    ACTION = 'next_page'
    OTHER = 'previous_page'

    def setUp(self):
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)
        self.window = _StubWindow()
        self.manager = keybindings._KeybindingManager(self.window)
        self.manager.register(self.ACTION, ['<Control>n'], lambda *a: None)
        self.manager.register(self.OTHER, ['<Control>p'], lambda *a: None)
        self.editor = keybindings_editor.KeybindingEditorWindow(self.manager)
        pump()
        # register() announces what it bound; the tests are about what
        # the editor announces afterwards.
        self.window.uimanager.announced = []

    def _row(self, action):
        return self.editor.action_rows[action]

    def _shown(self):
        return [row.title for row in self.editor._list.each_row()]

    # -- How wide it comes out --------------------------------------------

    def test_the_list_fits_the_width_the_preferences_dialog_opens_at(self):
        """The Shortcuts tab is the widest thing in the dialog - a name
        and four shortcuts beside it - so it is what the dialog's width
        is chosen for.  Where it does not fit, the columns are squeezed
        down to their minimum and the names are ellipsized away to
        nothing before the list will scroll sideways.
        """
        wanted = self.editor._list.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        room = (preferences_dialog._PreferencesDialog._DEFAULT_WIDTH
                - self._DIALOG_CHROME)
        self.assertLessEqual(wanted, room)

    #: What the dialog's own borders and the notebook's take out of the
    #: width the dialog is given, measured on GTK 4.22.
    _DIALOG_CHROME = 32

    def test_the_columns_are_ruled_off_from_one_another(self):
        """Four columns of shortcuts beside the names they belong to are
        hard to read down without a line between them."""
        self.assertIn('column-separators',
                      self.editor._list.get_css_classes())

    # -- What it lists ----------------------------------------------------

    def test_the_groups_open_in_the_menu_bar_s_order(self):
        """The groups came sorted by name and closed, so the list read
        "Autorotate by height" first and showed no action until a group
        was opened: they follow the menu bar, File first, and are open."""
        rows = list(self.editor._list.each_row())
        groups = [row.title for row in rows if row.action is None]
        self.assertEqual(['File', 'Edit', 'View mode', 'Zoom'], groups[:4])
        self.assertEqual('External commands', groups[-1])
        self.assertCountEqual(
            groups, set(info['group']
                        for info in keybindings.BINDING_INFO.values()))
        self.assertEqual(len(groups) + len(keybindings.BINDING_INFO),
                         len(rows), 'a group was left closed')

    def test_the_search_lists_the_actions_whose_name_or_key_holds_it(self):
        """Two hundred actions were found only by reading down the list:
        the field above it narrows the list to the actions whose name or
        key holds what is typed, under their groups, and empty shows
        them all again."""
        everything = self._shown()
        title = keybindings.BINDING_INFO[self.ACTION]['title']
        group = keybindings.BINDING_INFO[self.ACTION]['group']
        self.editor.search.set_text(title.upper())
        self.editor.search.emit('search-changed')
        shown = self._shown()
        self.assertIn(title, shown)
        self.assertLess(shown.index(group), shown.index(title))
        self.assertTrue(all(title.casefold() in name.casefold()
                            for name in shown
                            if name not in self._groups()))

        # By the key as the list spells it.
        label = column_list.accelerator_label('<Control>p')
        self.editor.search.set_text(label)
        self.editor.search.emit('search-changed')
        self.assertIn(keybindings.BINDING_INFO[self.OTHER]['title'],
                      self._shown())
        self.assertNotIn(title, self._shown())

        # A key taken by an action listed comes off the one not listed.
        self.editor._rebound(0)(self._row(self.ACTION), '<Control>p')
        self.assertEqual('', self._row(self.OTHER).key0)

        self.editor.search.set_text('')
        self.editor.search.emit('search-changed')
        self.assertEqual(everything, self._shown())

    @staticmethod
    def _groups():
        return {info['group'] for info in keybindings.BINDING_INFO.values()}

    def test_an_action_s_menu_gives_it_its_default_keys_back(self):
        """Only Reset keys, which resets every action, gave defaults
        back: an action's right-click menu gives that one its own, taken
        off whichever action holds them now, and saves."""
        self.editor._rebound(0)(self._row(self.ACTION), '<Control>m')
        self.editor._rebound(0)(self._row(self.OTHER), '<Control>n')
        self.assertEqual('<Control>m', self._row(self.ACTION).key0)
        # The Menu key offers it for the action selected.
        self.editor._list.select_row(self._row(self.ACTION))
        with unittest.mock.patch('mcomix.widgets.popup_at') as popped:
            self.assertTrue(self.editor._menu_key_pressed(
                None, Gdk.KEY_Menu, 0, Gdk.ModifierType(0)))
        menu = popped.call_args.args[0].get_menu_model()
        self.assertEqual('Reset to default keys',
                         menu.get_item_attribute_value(
                             0, 'label', None).get_string())
        self.editor._list.activate_action(
            'keys.reset', GLib.Variant('s', self.ACTION))
        self.assertEqual('<Control>n', self._row(self.ACTION).key0)
        self.assertEqual('', self._row(self.ACTION).key1)
        self.assertEqual('', self._row(self.OTHER).key0)
        self.assertEqual(self.ACTION, self.manager.action_for(
            keybindings.parse_accelerator('<Control>n')))
        self.assertIsNone(self.manager.action_for(
            keybindings.parse_accelerator('<Control>m')))
        self.assertIn((self.ACTION, '<Control>n'),
                      self.window.uimanager.announced)
        self.assertIn((self.OTHER, ''), self.window.uimanager.announced)
        with open(constants.KEYBINDINGS_CONF_PATH) as stored:
            self.assertIn('<Control>n', stored.read())

    def _right_click_on(self, row):
        """Right-click the cell that shows <row>, in a window of its own,
        and answer what was offered: the labels of the menu that popped
        up, or None where none did.  A row out of sight has no cell."""
        window = Gtk.Window(child=self.editor, default_width=900,
                            default_height=700)
        self.addCleanup(window.destroy)
        window.present()

        # On a shortcut's cell, which holds widgets of its own, the
        # first of which the click lands on; a heading has none.
        kind = (column_list._AccelCell if row.action is not None
                else column_list._TextCell)

        def cell():
            return next((widget for widget in descendants(self.editor._list)
                         if getattr(widget, 'row', None) is row
                         and isinstance(widget, kind)
                         and widget.get_width() > 0), None)
        self.assertTrue(wait_for(lambda: cell() is not None))
        ok, point = cell().compute_point(
            self.editor._list, Graphene.Point().init(
                cell().get_width() / 2, cell().get_height() / 2))
        self.assertTrue(ok)
        with unittest.mock.patch('mcomix.widgets.popup_at') as popped:
            self.editor._right_clicked(None, 1, point.x, point.y)
        if not popped.called:
            return None
        menu = popped.call_args.args[0].get_menu_model()
        return [menu.get_item_attribute_value(
            index, 'label', None).get_string()
            for index in range(menu.get_n_items())]

    def test_a_right_click_on_an_action_offers_its_reset(self):
        # The first group's first action: on screen without scrolling.
        row = self.editor._list.get_row(1)
        self.assertIsNotNone(row.action)
        self.editor._list.select_row(self.editor._list.get_row(0))
        self.assertEqual(['Reset to default keys'],
                         self._right_click_on(row))
        self.assertIs(row, self.editor._list.get_selected_row())

    def test_a_right_click_on_a_group_heading_offers_nothing(self):
        self.assertIsNone(self._right_click_on(self.editor._list.get_row(0)))

    def test_the_menu_key_offers_nothing_without_an_action_selected(self):
        """Nothing selected, or a group's heading: the key is left to
        the list."""
        for row in (None, self.editor._list.get_row(0)):
            with self.subTest(row=row):
                if row is None:
                    self.editor._list.selection.unselect_all()
                else:
                    self.editor._list.select_row(row)
                with unittest.mock.patch('mcomix.widgets.popup_at') as popped:
                    self.assertFalse(self.editor._menu_key_pressed(
                        None, Gdk.KEY_Menu, 0, Gdk.ModifierType(0)))
                popped.assert_not_called()

    def test_the_actions_of_a_group_are_under_it(self):
        group = keybindings.BINDING_INFO[self.ACTION]['group']
        self.editor._list.expand_to(self._row(self.ACTION))
        shown = self._shown()
        title = keybindings.BINDING_INFO[self.ACTION]['title']
        self.assertIn(title, shown)
        self.assertLess(shown.index(group), shown.index(title))

    def test_a_group_heading_stands_for_no_action(self):
        heading = self.editor._list.get_row(0)
        self.assertIsNone(heading.action)

    def test_an_action_shows_the_shortcut_it_is_bound_to(self):
        self.assertEqual(self._row(self.ACTION).key0, '<Control>n')

    def test_an_action_with_one_shortcut_shows_nothing_in_the_others(self):
        self.assertEqual(self._row(self.ACTION).key1, '')

    # -- Rebinding --------------------------------------------------------

    def test_pressing_a_combination_binds_it(self):
        rebound = self.editor._rebound(1)
        rebound(self._row(self.ACTION), '<Control>j')
        self.assertEqual(self._row(self.ACTION).key1, '<Control>j')
        self.assertIn(
            Gtk.accelerator_parse('<Control>j')[1:],
            self.manager.get_bindings_for_action(self.ACTION))

    def test_a_shortcut_is_taken_off_the_action_that_had_it(self):
        """A combination answers to one action, so binding it somewhere
        else has to clear it where it was."""
        self.editor._rebound(1)(self._row(self.ACTION), '<Control>p')
        self.assertEqual(self._row(self.ACTION).key1, '<Control>p')
        self.assertEqual(self._row(self.OTHER).key0, '')

    def test_a_key_taken_from_another_function_is_said(self):
        """A key given to one function came off another without a word,
        and that one may be far down the list or hidden by the search:
        the line under the list names the key and the function, until
        the next change."""
        self.assertFalse(self.editor.taken.get_visible())
        self.editor._rebound(0)(self._row(self.ACTION), '<Control>p')
        self.assertTrue(self.editor.taken.get_visible())
        self.assertEqual(
            '%s was taken from "%s".' % (
                column_list.accelerator_label('<Control>p'),
                keybindings.BINDING_INFO[self.OTHER]['title']),
            self.editor.taken.get_text())
        self.editor._rebound(1)(self._row(self.ACTION), '<Control>q')
        self.assertFalse(self.editor.taken.get_visible())

    def test_binding_a_shortcut_the_action_already_has_elsewhere_moves_it(self):
        self.editor._rebound(1)(self._row(self.ACTION), '<Control>n')
        self.assertEqual(self._row(self.ACTION).key1, '<Control>n')
        self.assertEqual(self._row(self.ACTION).key0, '')

    def _bound(self, action):
        """The shortcuts the manager holds for <action>, as names."""
        return [Gtk.accelerator_name(*binding)
                for binding in self.manager.get_bindings_for_action(action)]

    def test_moving_a_shortcut_onto_another_of_its_own_replaces_it(self):
        """The reader gives an action a second shortcut, then puts the
        first one in that second column on top of it.  The shortcut
        being replaced has to go: the editor clears the column it came
        from either way, so a manager that kept it showed the reader a
        shortcut that was gone from the dialog and still working, and
        back again the next time the dialog was opened."""
        self.editor._rebound(1)(self._row(self.ACTION), '<Control>j')
        self.assertEqual(self._bound(self.ACTION),
                         ['<Control>n', '<Control>j'])
        self.editor._rebound(1)(self._row(self.ACTION), '<Control>n')
        self.assertEqual(self._bound(self.ACTION), ['<Control>n'],
                         'the shortcut that was replaced is still bound')

    def test_rebinding_a_shortcut_to_what_it_already_is_keeps_it(self):
        """Nothing has to change, and nothing may be lost either."""
        self.editor._rebound(0)(self._row(self.ACTION), '<Control>n')
        self.assertEqual(self._bound(self.ACTION), ['<Control>n'])
        self.assertEqual(self._row(self.ACTION).key0, '<Control>n')

    def test_the_menus_are_told_about_the_first_shortcut(self):
        self.editor._rebound(0)(self._row(self.ACTION), '<Control>k')
        self.assertIn((self.ACTION, '<Control>k'),
                      self.window.uimanager.announced)

    def test_the_menus_stop_showing_a_key_taken_from_another_function(self):
        """A key given to one function came off another, and the menus
        went on showing it against the other: View > Rotate 90 degrees
        showed R after R was given to Delete."""
        self.editor._rebound(1)(self._row(self.ACTION), '<Control>p')
        self.assertIn((self.OTHER, ''), self.window.uimanager.announced)
        self.manager.edit_accel(self.OTHER, '<Control>x', '')
        self.manager.edit_accel(self.OTHER, '<Control>y', '')
        self.window.uimanager.announced = []
        self.editor._rebound(0)(self._row(self.ACTION), '<Control>x')
        self.assertIn((self.OTHER, '<Control>y'),
                      self.window.uimanager.announced)

    # -- Clearing ---------------------------------------------------------

    def test_clearing_unbinds_the_shortcut(self):
        self.editor._rebound(0)(self._row(self.ACTION), None)
        self.assertEqual(self._row(self.ACTION).key0, '')
        self.assertEqual(self.manager.get_bindings_for_action(self.ACTION), [])
        self.assertIn((self.ACTION, ''), self.window.uimanager.announced)

    def test_clearing_a_shortcut_that_was_not_there_changes_nothing(self):
        self.editor._rebound(2)(self._row(self.ACTION), None)
        self.assertEqual(self._row(self.ACTION).key0, '<Control>n')
        self.assertEqual(self.window.uimanager.announced, [])

    def test_a_group_heading_has_no_shortcut_to_rebind(self):
        heading = self.editor._list.get_row(0)
        self.editor._rebound(0)(heading, '<Control>q')
        self.assertEqual(self.window.uimanager.announced, [])

# vim: expandtab:sw=4:ts=4
