"""The rows-and-columns list behind MComix' several list dialogs.

This is what a Gtk.TreeView over a Gtk.ListStore was. What the store
kept in numbered columns is a plain attribute on a row here, and what a
cell renderer drew is an ordinary widget, so the things worth pinning
are the ones the TreeView did for itself: reading a row back, selecting
one, and answering which row is under the pointer.
"""

import unittest.mock

from gi.repository import Gdk, Graphene, Gtk, Pango

from . import (MComixTest, children, descendants, focused_row,
               keep_focus_within, label_texts, pump)

from mcomix import column_list


class ColumnListViewTest(MComixTest):

    NAMES = ('one', 'two', 'three')

    def setUp(self):
        super().setUp()
        self.view = column_list.ColumnListView()
        self.view.add_text_column('Name', 'name', expand=True)
        self.view.add_text_column('Size', 'size')
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_child(self.view)
        self.window = self.window_holding(self.scroller, (400, 300))
        self.view.set_rows(column_list.Row(name=name, size=str(len(name)))
                           for name in self.NAMES)
        self._settle()

    def _settle(self):
        for _ in range(20):
            pump()
            self.scroller.allocate(400, 300, -1, None)

    def _names(self):
        return [row.name for row in self.view.each_row()]

    def test_the_heading_row_can_be_hidden_and_shown_again(self):
        """GTK builds the heading row as the view's first child, named
        "header"; hiding it leaves the rows."""
        header = self.view.get_first_child()
        self.assertEqual('header', header.get_css_name())
        self.assertIn('Name', label_texts(header))
        self.view.set_headers_visible(False)
        self.assertFalse(header.get_visible())
        self.assertEqual(list(self.NAMES), self._names())
        self.view.set_headers_visible(True)
        self.assertTrue(header.get_visible())

    def _present(self, view):
        """Put <view> on screen, so that it draws cells to look at."""
        scroller = Gtk.ScrolledWindow()
        scroller.set_child(view)
        window = self.window_holding(scroller, (400, 300))
        for _ in range(20):
            pump()
            scroller.allocate(400, 300, -1, None)
        return window

    def _cell_at(self, position, view=None):
        """A cell of the row drawn at <position>, whichever column."""
        for cell in self._drawn_cells(self.view if view is None else view):
            if cell.position == position:
                return cell
        return None

    @staticmethod
    def _drawn_cells(view):
        """Every text cell <view> has on screen."""
        return [widget for widget in descendants(view)
                if isinstance(widget, column_list._TextCell)]

    def _cells(self):
        """The text of every cell that is on screen, whatever column."""
        return label_texts(self.view)

    # -- What is in it ----------------------------------------------------

    def test_the_rows_are_the_ones_that_were_set(self):
        self.assertEqual(self._names(), list(self.NAMES))

    def test_setting_rows_again_replaces_the_ones_that_were_there(self):
        self.view.set_rows([column_list.Row(name='only', size='4')])
        self.assertEqual(self._names(), ['only'])

    def test_a_row_can_be_added_to_the_end(self):
        self.view.append_row(column_list.Row(name='four', size='4'))
        self.assertEqual(self._names(), list(self.NAMES) + ['four'])

    def test_a_row_can_be_taken_out(self):
        row = self.view.get_row(1)
        self.assertTrue(self.view.remove_row(row))
        self.assertEqual(self._names(), ['one', 'three'])

    def test_taking_out_a_row_that_is_not_there_says_so(self):
        self.assertFalse(self.view.remove_row(column_list.Row(name='no')))
        self.assertEqual(self._names(), list(self.NAMES))

    def test_clearing_empties_the_list(self):
        self.view.clear()
        self.assertEqual(self._names(), [])

    # -- What it draws ----------------------------------------------------

    def test_a_column_shows_the_attribute_it_was_given(self):
        cells = self._cells()
        for name in self.NAMES:
            self.assertIn(name, cells)

    def test_a_row_that_changed_redraws_itself(self):
        row = self.view.get_row(0)
        row.name = 'renamed'
        row.changed()
        self._settle()
        self.assertIn('renamed', self._cells())

    def test_a_column_can_read_the_text_off_the_row_itself(self):
        view = column_list.ColumnListView()
        view.add_text_column('Shouted', 'name',
                             text=lambda row: row.name.upper())
        view.set_rows([column_list.Row(name='quiet')])
        self.assertEqual([row.name for row in view.each_row()], ['quiet'])

    # -- Selection --------------------------------------------------------

    def test_nothing_is_selected_to_begin_with(self):
        """A Gtk.SingleSelection selects the first row on its own.

        A Gtk.TreeView did not, and the dialogs built on this one ask
        whether anything is selected to decide what their buttons do.
        """
        self.assertIsNone(self.view.get_selected_row())

    def test_selecting_a_row_by_identity_finds_it(self):
        row = self.view.get_row(2)
        self.assertTrue(self.view.select_row(row))
        self.assertIs(self.view.get_selected_row(), row)

    def test_selecting_a_row_that_is_not_shown_says_so(self):
        self.assertFalse(self.view.select_row(column_list.Row(name='no')))

    def test_selecting_one_row_deselects_the_one_before(self):
        self.view.select_only(0)
        self.view.select_only(2)
        self.assertEqual(self.view.get_selected_positions(), [2])

    def test_unselecting_does_not_need_the_selections_own_unselect_all(self):
        """GTK 4.14's Gtk.SingleSelection has no unselect_all(), and the
        one it inherits does nothing there; the row stayed selected."""
        with unittest.mock.patch.object(Gtk.SingleSelection, 'unselect_all',
                                        lambda selection: False):
            self.view.select_only(1)
            self.view.unselect_all()
        self.assertEqual(self.view.get_selected_positions(), [])

    def test_more_than_one_row_can_be_selected_where_that_was_asked_for(self):
        view = column_list.ColumnListView(multiple=True)
        view.add_text_column('Name', 'name')
        view.set_rows(column_list.Row(name=name) for name in self.NAMES)
        view.selection.select_item(0, True)
        view.selection.select_item(2, False)
        self.assertEqual(view.get_selected_positions(), [0, 2])

    # -- Where the pointer is ---------------------------------------------

    def test_no_row_is_under_a_point_outside_the_list(self):
        self.assertIsNone(self.view.row_at(-10.0, -10.0))

    def test_the_row_under_a_point_is_the_one_drawn_there(self):
        found = [self.view.row_at(20.0, y) for y in range(0, 200, 5)]
        found = [row for row in found if row is not None]
        self.assertTrue(found, 'no row was found anywhere in the list')
        self.assertIn(found[0], list(self.view.each_row()))

    # -- Reordering -------------------------------------------------------

    def test_moving_a_row_later_puts_it_where_it_was_dropped(self):
        self.assertTrue(self.view.move_row(0, 2))
        self.assertEqual(self._names(), ['two', 'three', 'one'])

    def test_moving_a_row_earlier_puts_it_where_it_was_dropped(self):
        self.assertTrue(self.view.move_row(2, 0))
        self.assertEqual(self._names(), ['three', 'one', 'two'])

    def test_moving_a_row_onto_itself_changes_nothing(self):
        self.assertFalse(self.view.move_row(1, 1))
        self.assertEqual(self._names(), list(self.NAMES))

    def test_moving_from_or_to_nowhere_changes_nothing(self):
        self.assertFalse(self.view.move_row(-1, 1))
        self.assertFalse(self.view.move_row(0, len(self.NAMES)))
        self.assertEqual(self._names(), list(self.NAMES))

    def _reorderable_sorted_by_name(self):
        """A view of NAMES that rows can be dragged in, its Name heading
        sorting them backwards."""
        view = column_list.ColumnListView()
        column = view.add_text_column('Name', 'name',
                                      sort_key=lambda row: row.name)
        view.set_rows(column_list.Row(name=name) for name in self.NAMES)
        view.set_reorderable(True)
        view.sort_by(column, descending=True)
        return view

    def test_a_drag_is_refused_while_a_heading_is_sorting(self):
        """A drag moves a row in the store, which is not what is shown.

        The positions a cell carries are the ones the view draws it at;
        a heading that is sorting puts the rows in an order of its own,
        so those are not the store's any more and a drop would move
        whichever row happened to sit at that number.
        """
        view = self._reorderable_sorted_by_name()
        self._present(view)
        self.assertEqual([row.name for row in view.each_row()],
                         ['two', 'three', 'one'])

        dropped = self._cell_at(2, view)
        self.assertIsNotNone(dropped, 'no cell was drawn to drop onto')
        self.assertIsNone(view._reorder_prepare(None, 0.0, 0.0, dropped))
        self.assertFalse(
            view._reorder_drop(None, 'application/x-mcomix-row-position:0',
                               0.0, 0.0, dropped))
        self.assertEqual([row.name for row in view.each_row()],
                         ['two', 'three', 'one'])
        view.sort_by(None)
        pump()
        self.assertEqual([row.name for row in view.each_row()],
                         list(self.NAMES))

    def test_a_drag_is_allowed_again_once_nothing_is_sorting(self):
        view = self._reorderable_sorted_by_name()
        view.sort_by(None)
        self._present(view)

        dropped = self._cell_at(2, view)
        self.assertIsNotNone(dropped, 'no cell was drawn to drop onto')
        self.assertIsNotNone(view._reorder_prepare(None, 0.0, 0.0, dropped))
        self.assertTrue(
            view._reorder_drop(None, 'application/x-mcomix-row-position:0',
                               0.0, 0.0, dropped))
        self.assertEqual([row.name for row in view.each_row()],
                         ['two', 'three', 'one'])

    def test_set_reorderable_gives_each_cell_a_drag_source(self):
        """Gtk.ColumnView has a set_reorderable() of its own, which only
        lets the headings be dragged.  Found first among the view's bases
        it took the call, so no cell got a drag source and no row of the
        bookmarks or the Open with commands could be dragged."""
        view = column_list.ColumnListView()
        view.add_text_column('Name', 'name')
        view.set_rows(column_list.Row(name=name) for name in self.NAMES)
        view.set_reorderable(True)
        self._present(view)
        cell = self._cell_at(0, view)
        self.assertIsNotNone(cell, 'no cell was drawn where the first row is')
        controllers = cell.observe_controllers()
        self.assertTrue(any(
            isinstance(controllers.get_item(index), Gtk.DragSource)
            for index in range(controllers.get_n_items())))

    def test_a_cell_says_where_it_sits_now_not_where_it_was_bound(self):
        """GTK does not bind a cell again for rows removed before it, so
        a position remembered from the last bind named whichever row had
        moved into that place - and a drop after a removal moved it."""
        self.view.set_reorderable(True)
        self.view.remove_row(next(self.view.each_row()))
        self._settle()
        self.assertEqual(self._names(), ['two', 'three'])
        cell = self._cell_at(0)
        self.assertIsNotNone(cell, 'no cell was drawn where the first row is')
        self.assertTrue(self.view._reorder_drop(
            None, 'application/x-mcomix-row-position:1', 0.0, 0.0, cell))
        self.assertEqual(self._names(), ['three', 'two'])

    def test_a_drop_carrying_something_else_is_refused(self):
        self.view.set_reorderable(True)
        cells = [widget for widget in descendants(self.view)
                 if isinstance(widget, column_list._TextCell)]
        self.assertTrue(cells, 'no cell was drawn to drop onto')
        cell = cells[0]
        self.assertFalse(
            self.view._reorder_drop(None, 'text/plain:0', 0.0, 0.0, cell))
        self.assertFalse(
            self.view._reorder_drop(None, 'application/x-mcomix-row-position'
                                    ':nowhere', 0.0, 0.0, cell))
        self.assertEqual(self._names(), list(self.NAMES))

    # -- Finding a row by typing ------------------------------------------

    def test_typing_the_first_letters_of_a_name_selects_that_row(self):
        self.view.set_search_attribute('name')
        self.assertTrue(self.view._search_typed(None, ord('t'), 0,
                                                Gdk.ModifierType(0)))
        self.assertTrue(self.view._search_typed(None, ord('h'), 0,
                                                Gdk.ModifierType(0)))
        self.assertEqual([row.name for row in self.view.get_selected_rows()],
                         ['three'])

    def test_the_row_found_by_typing_takes_the_keyboard_focus(self):
        """Enter and the arrow keys act on the row with the focus.  It
        stayed on the row clicked before, so Enter opened that one and
        not the one the typing had highlighted."""
        self.view.set_search_attribute('name')
        # GTK moves the focus to a row only within a list that has it.
        self.view.grab_focus()
        keep_focus_within(self.window)
        self.view.select_and_focus(0)
        self._settle()
        self.assertEqual(self._focused(), 'one')
        keep_focus_within(self.window)
        self.view._search_typed(None, ord('t'), 0, Gdk.ModifierType(0))
        self.view._search_typed(None, ord('h'), 0, Gdk.ModifierType(0))
        self._settle()
        self.assertEqual(self._focused(), 'three')

    def _focused(self):
        """The name of the row the window's focus widget shows."""
        row = focused_row(self.window)
        return None if row is None else row.name

    def test_typing_something_no_row_starts_with_selects_nothing(self):
        self.view.set_search_attribute('name')
        self.assertFalse(self.view._search_typed(None, ord('z'), 0,
                                                 Gdk.ModifierType(0)))
        self.assertEqual(self.view.get_selected_rows(), [])

    def test_a_space_or_a_key_that_types_nothing_is_no_search(self):
        """Nor is typing into a list that has nothing to search by."""
        self.assertFalse(self.view._search_typed(None, ord('t'), 0,
                                                 Gdk.ModifierType(0)))
        self.view.set_search_attribute('name')
        for keyval in (Gdk.KEY_space, Gdk.KEY_Tab, Gdk.KEY_Shift_L):
            with self.subTest(key=Gdk.keyval_name(keyval)):
                self.assertFalse(self.view._search_typed(
                    None, keyval, 0, Gdk.ModifierType(0)))
        self.assertEqual(self.view.get_selected_rows(), [])
        # And none of them went into what has been typed so far.
        self.assertTrue(self.view._search_typed(None, ord('o'), 0,
                                                Gdk.ModifierType(0)))
        self.assertEqual([row.name for row in self.view.get_selected_rows()],
                         ['one'])

    # -- Where a drop lands -----------------------------------------------

    def test_a_drop_lands_before_into_or_after_by_the_height_on_the_row(self):
        """The top quarter of a row is before it, the bottom quarter
        after it, and the middle on it, as Gtk.TreeView read it."""
        bounds = None
        for cell in self.view._each_cell():
            if cell.row is not None and cell.row.name == 'two':
                found, bounds = cell.compute_bounds(self.view)
                self.assertTrue(found)
                break
        self.assertIsNotNone(bounds, 'the row was not drawn')
        top, height = bounds.origin.y, bounds.size.height
        x = bounds.origin.x + 1
        for fraction, where in ((0.1, self.view.DROP_BEFORE),
                                (0.5, self.view.DROP_INTO),
                                (0.9, self.view.DROP_AFTER)):
            with self.subTest(fraction=fraction):
                row, position = self.view.drop_at(x, top + fraction * height)
                self.assertEqual(('two', where), (row.name, position))
        self.assertIsNone(self.view.drop_at(x, 10000))

    def test_a_shortcut_is_left_to_whoever_wants_it(self):
        self.view.set_search_attribute('name')
        self.assertFalse(self.view._search_typed(
            None, ord('t'), 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertEqual(self.view.get_selected_rows(), [])

    # -- Rows under rows --------------------------------------------------

    def test_a_tree_shows_only_the_top_level_until_it_is_expanded(self):
        view = column_list.ColumnListView(tree=True)
        view.add_text_column('Name', 'name')
        view.set_rows([column_list.Row(
            name='group', children=[column_list.Row(name='under')])])
        self.assertEqual([row.name for row in view.each_row()], ['group'])
        view.expand_all()
        self.assertEqual([row.name for row in view.each_row()],
                         ['group', 'under'])

    def test_a_row_with_no_children_is_not_expandable(self):
        view = column_list.ColumnListView(tree=True)
        view.add_text_column('Name', 'name')
        view.set_rows([column_list.Row(name='alone')])
        view.expand_all()
        self.assertEqual([row.name for row in view.each_row()], ['alone'])

    def test_a_row_of_a_tree_is_read_back_without_its_wrapper(self):
        """A Gtk.TreeListModel hands out a Gtk.TreeListRow around each
        row, which is not what any caller wants back."""
        view = column_list.ColumnListView(tree=True)
        view.add_text_column('Name', 'name')
        row = column_list.Row(name='group', children=[])
        view.set_rows([row])
        self.assertIs(view.get_row(0), row)

    # -- Shortcuts --------------------------------------------------------

    def test_an_accelerator_column_reports_what_was_pressed(self):
        view = column_list.ColumnListView()
        rebound = []
        view.add_accel_column('Key', 'key',
                              lambda row, accel: rebound.append((row, accel)))
        row = column_list.Row(key='<Control>a')
        view.set_rows([row])
        self._present(view)
        cells = [widget for widget in descendants(view)
                 if isinstance(widget, column_list._AccelCell)]
        self.assertTrue(cells, 'the column drew no cell')
        cell = cells[0]
        self.assertEqual(self._caps(cell.label), [Gtk.accelerator_get_label(0, Gdk.ModifierType.CONTROL_MASK), 'A'])
        self.assertIsNone(self._hint(cell.label))
        # Nothing is taken until the cell has been clicked.
        self.assertFalse(
            cell._pressed(None, Gdk.KEY_b, 0, Gdk.ModifierType.CONTROL_MASK))
        cell.emit('clicked')
        self.assertEqual(self._caps(cell.label), [])
        # "New accelerator…" named the thing a reader has no word for,
        # and not what to do.
        self.assertEqual(self._hint(cell.label), 'Press a key…')
        # A modifier pressed on its own, on the way to a combination,
        # is no shortcut: it is swallowed and the cell goes on
        # waiting.
        self.assertTrue(cell._pressed(None, Gdk.KEY_Control_L, 0,
                                      Gdk.ModifierType.CONTROL_MASK))
        self.assertEqual(rebound, [])
        self.assertTrue(cell.capturing)
        self.assertTrue(
            cell._pressed(None, Gdk.KEY_b, 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertEqual(rebound, [(row, '<Control>b')])
        # The arrows and Tab are what MComix' own defaults use,
        # though GTK keeps them for moving the focus: the editor
        # took no key of the two, so a default cleared could not be
        # given back by hand (upstream support request 27).
        for keyval, state, name in (
                (Gdk.KEY_Left, 0, 'Left'),
                (Gdk.KEY_KP_Down, 0, 'KP_Down'),
                (Gdk.KEY_Tab, 0, 'Tab'),
                (Gdk.KEY_ISO_Left_Tab, Gdk.ModifierType.SHIFT_MASK,
                 '<Shift>ISO_Left_Tab')):
            cell.emit('clicked')
            self.assertTrue(cell._pressed(None, keyval, 0,
                                          Gdk.ModifierType(state)))
            self.assertEqual(rebound[-1], (row, name))
        del rebound[1:]
        # Backspace clears it, escape leaves it alone.
        cell.emit('clicked')
        self.assertTrue(cell._pressed(None, Gdk.KEY_BackSpace, 0,
                                      Gdk.ModifierType(0)))
        self.assertEqual(rebound[-1], (row, None))
        # As does the keypad's Delete, which is not a key to bind.
        del rebound[1:]
        cell.emit('clicked')
        self.assertTrue(cell._pressed(None, Gdk.KEY_KP_Delete, 0,
                                      Gdk.ModifierType(0)))
        self.assertEqual(rebound[-1], (row, None))
        cell.emit('clicked')
        self.assertTrue(cell._pressed(None, Gdk.KEY_Escape, 0,
                                      Gdk.ModifierType(0)))
        self.assertEqual(len(rebound), 2)
        # With a modifier they are combinations like any other:
        # MComix' own defaults include Shift+Delete, Ctrl+BackSpace
        # and Alt+Return, which only cancelled or cleared the cell.
        for keyval, state, name in (
                (Gdk.KEY_Delete, Gdk.ModifierType.SHIFT_MASK,
                 '<Shift>Delete'),
                (Gdk.KEY_BackSpace, Gdk.ModifierType.CONTROL_MASK,
                 '<Control>BackSpace'),
                (Gdk.KEY_Return, Gdk.ModifierType.ALT_MASK,
                 '<Alt>Return'),
                (Gdk.KEY_Escape, Gdk.ModifierType.CONTROL_MASK,
                 '<Control>Escape')):
            cell.emit('clicked')
            self.assertTrue(cell._pressed(None, keyval, 0, state))
            self.assertEqual(rebound[-1], (row, name))

    def test_a_cell_left_waiting_for_a_shortcut_stops_waiting(self):
        """A cell clicked and then left - for another cell, or anywhere
        else - went on showing "Press a key…" in place of its
        shortcut, and the next key pressed when the focus came back to
        it became the shortcut.  A Gtk.CellRendererAccel stopped editing
        when the focus left it."""
        view = column_list.ColumnListView()
        rebound = []
        view.add_accel_column('Key', 'key',
                              lambda row, accel: rebound.append((row, accel)))
        rows = [column_list.Row(key='<Control>a'),
                column_list.Row(key='<Control>b')]
        view.set_rows(rows)
        self._present(view)
        cells = [widget for widget in descendants(view)
                 if isinstance(widget, column_list._AccelCell)]
        self.assertEqual(2, len(cells))
        first, second = sorted(cells, key=lambda cell: cell.accelerator)
        first.grab_focus()
        first.emit('clicked')
        self.assertTrue(first.capturing)
        second.grab_focus()
        pump()
        self.assertFalse(first.capturing)
        self.assertIsNone(self._hint(first.label))
        self.assertEqual(self._caps(first.label), [Gtk.accelerator_get_label(0, Gdk.ModifierType.CONTROL_MASK), 'A'])
        self.assertFalse(first._pressed(
            None, Gdk.KEY_x, 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertEqual([], rebound)

    def test_a_press_on_a_cell_that_takes_clicks_selects_its_row(self):
        """Text rewritten in place and a check box each take the click
        for themselves, so a row of nothing else could not be selected
        with the mouse (the Open with editor, seen with real clicks)."""
        view = column_list.ColumnListView()
        view.add_editable_column('Name', 'name', lambda row, text: None)
        view.add_toggle_column('On', 'on', lambda row, value: None)
        view.set_rows([column_list.Row(name='one', on=False),
                       column_list.Row(name='two', on=False)])

        class Press:
            def __init__(self, state=0):
                self.state = Gdk.ModifierType(state)

            def get_current_event_state(self):
                return self.state

        self._present(view)
        cells = [widget for widget in descendants(view)
                 if isinstance(widget, (column_list._EditableCell,
                                        column_list._ToggleCell))
                 and widget.row is not None
                 and widget.row.name == 'two']
        self.assertEqual(2, len(cells))
        for cell in cells:
            with self.subTest(cell=type(cell).__name__):
                view.unselect_all()
                ok, point = cell.compute_point(
                    view, Graphene.Point().init(2, 2))
                self.assertTrue(ok)
                view._pressed_on_cell(Press(), 1, point.x, point.y)
                self.assertEqual([1], view.get_selected_positions())
        # Ctrl or Shift held: adding to a selection is the row's.
        view.unselect_all()
        view._pressed_on_cell(Press(Gdk.ModifierType.CONTROL_MASK), 1,
                              point.x, point.y)
        self.assertEqual([], view.get_selected_positions())

    def test_a_row_that_takes_no_shortcut_holds_the_column_open_anyway(self):
        """A group heading stands over the actions under it and has no
        shortcut of its own, so its cell is empty and cannot be pressed.

        It is not hidden, though: a Gtk.ColumnView sizes a column from
        the cells that are on screen, and a hidden cell asks for no
        width, so a list showing only headings drew its shortcut
        columns too narrow even for their own headings.
        """
        view = column_list.ColumnListView()
        view.add_accel_column('Key', 'key', lambda row, accel: None,
                              bindable=lambda row: row.key is not None)
        view.set_rows([column_list.Row(key=None),
                       column_list.Row(key='<Control>a')])
        self._present(view)
        cells = [widget for widget in descendants(view)
                 if isinstance(widget, column_list._AccelCell)]
        self.assertEqual(len(cells), 2, 'the column drew the wrong cells')
        self.assertTrue(cells[0].get_visible())
        self.assertFalse(cells[0].get_sensitive())
        # An action nothing is bound to shows nothing, not the hint
        # a cell puts up while it waits for a combination.
        self.assertIsNone(cells[0].label.get_first_child())
        self.assertTrue(cells[1].get_sensitive())

    def test_an_accelerator_cell_is_the_same_width_whatever_it_shows(self):
        """A Gtk.ColumnView asks the cells that are on screen how wide
        the column should be, where a Gtk.TreeView asked the whole
        model, so a cell that measured what it holds made the column a
        different width every time the list was scrolled - and key
        caps, which are drawn as wide as they come to, took that width
        out of the column beside it."""
        box = Gtk.Box()
        self.window_holding(box)
        empty = column_list._AccelCell()
        long = column_list._AccelCell()
        # Four caps cannot be drawn under their minimum widths,
        # whatever the desktop's language calls them.
        long.accelerator = '<Control><Shift><Alt>a'
        long._show()
        for cell in (empty, long):
            box.append(cell)
        pump()
        self.assertEqual(
            empty.measure(Gtk.Orientation.HORIZONTAL, -1)[1],
            long.measure(Gtk.Orientation.HORIZONTAL, -1)[1])
        # What does not fit is cut off, and spelled out instead.
        self.assertIsNone(empty.get_tooltip_text())
        self.assertEqual(
            long.get_tooltip_text(),
            Gtk.accelerator_get_label(
                *Gtk.accelerator_parse('<Control><Shift><Alt>a')[1:]))

    @staticmethod
    def _cap_widths(label):
        """How wide each key cap of a shortcut label wants to be."""
        return [child.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                for child in children(label)
                if isinstance(child, Gtk.Label)
                and 'keycap' in child.get_css_classes()]

    @staticmethod
    def _caps(label):
        """What each key cap of a shortcut label says."""
        return [child.get_text() for child in children(label)
                if isinstance(child, Gtk.Label)
                and 'keycap' in child.get_css_classes()]

    @staticmethod
    def _hint(label):
        """The hint a shortcut label shows in place of key caps, or
        None."""
        hints = [child.get_text() for child in children(label)
                 if isinstance(child, Gtk.Label)
                 and 'dim-label' in child.get_css_classes()]
        return hints[0] if hints else None

    @staticmethod
    def _accel_cell(accelerator):
        """An _AccelCell showing <accelerator>."""
        cell = column_list._AccelCell()
        cell.accelerator = accelerator
        cell._show()
        return cell

    def _drawn_accel_cell(self, accelerator):
        """An _AccelCell showing <accelerator>, drawn in a window of
        its own."""
        box = Gtk.Box()
        self.window_holding(box)
        cell = self._accel_cell(accelerator)
        box.append(cell)
        pump()
        return cell

    def test_a_key_with_a_sign_on_it_is_drawn_as_that_sign(self):
        """GTK spells out Page Up, Backspace and Tab, which are the
        longest things in a column of shortcuts."""
        cell = column_list._AccelCell()
        for accelerator, sign in (('Page_Up', '\u21de'),
                                  ('BackSpace', '\u232b'),
                                  ('Tab', '\u21e5'),
                                  ('Menu', '\u2630'),
                                  ('Print', '\u2399'),
                                  ('<Control><Shift>Home', '\u21f1')):
            cell.accelerator = accelerator
            cell._show()
            self.assertEqual(self._caps(cell.label)[-1], sign)

    def test_the_caps_are_not_joined_up_with_plusses(self):
        """Keys drawn as keys read as keys held down together, and the
        plusses are a third of the width of a short shortcut."""
        cell = self._accel_cell('<Control><Shift>Page_Up')
        self.assertEqual(len(self._caps(cell.label)), 3)
        self.assertEqual(len(list(children(cell.label))), 3)

    def test_the_modifiers_but_shift_keep_the_names_they_are_given(self):
        """Ctrl and Alt are printed as words, and are left as words."""
        cell = self._accel_cell('<Control><Alt>Page_Up')
        caps = self._caps(cell.label)
        self.assertEqual(len(caps), 3)
        self.assertEqual(
            caps[:2],
            [Gtk.accelerator_get_label(0, Gdk.ModifierType.CONTROL_MASK),
             Gtk.accelerator_get_label(0, Gdk.ModifierType.ALT_MASK)])

    def test_shift_is_drawn_as_the_sign_printed_on_it(self):
        """It is the widest of the modifiers in several languages -
        German spells it "Umschalt" - and the only one a keyboard puts
        a sign on rather than a word."""
        cell = self._accel_cell('<Control><Shift>Page_Up')
        caps = self._caps(cell.label)
        self.assertEqual(len(caps), 3)
        self.assertEqual(caps[0], '\u21e7')
        self.assertEqual(
            caps[1], Gtk.accelerator_get_label(0, Gdk.ModifierType.CONTROL_MASK))

    def test_a_key_without_a_sign_is_spelled_out_as_gtk_spells_it(self):
        """As the tooltip spells the whole shortcut out: a letter is
        the capital printed on its key, not the name of its keyval."""
        for accelerator in ('<Control>adiaeresis', 'F5', 'KP_Multiply'):
            parsed, keyval, _modifiers = Gtk.accelerator_parse(accelerator)
            self.assertTrue(parsed)
            cell = self._accel_cell(accelerator)
            self.assertEqual(self._caps(cell.label)[-1],
                             Gtk.accelerator_get_label(keyval, 0))

    def test_the_hint_goes_once_the_cell_stops_waiting(self):
        """The hint stands in for the caps only while the next key
        pressed is the new shortcut."""
        cell = self._accel_cell('<Control>a')
        cell.emit('clicked')
        self.assertEqual(self._caps(cell.label), [])
        cell._pressed(None, Gdk.KEY_Escape, 0, 0)
        self.assertIsNone(self._hint(cell.label))
        self.assertEqual(self._caps(cell.label), [Gtk.accelerator_get_label(0, Gdk.ModifierType.CONTROL_MASK), 'A'])

    def test_the_caps_are_drawn_as_the_theme_draws_a_shortcuts(self):
        """The theme styles the key caps of a shortcut by its CSS name,
        which a Gtk.ShortcutLabel had and its stand-in keeps."""
        cell = self._accel_cell('<Control>a')
        self.assertEqual(cell.label.get_css_name(), 'shortcut')

    def test_a_key_of_the_numeric_keypad_keeps_the_mark_that_is_its_own(self):
        """The mark is what tells it from the key of the same name, so
        the sign is drawn with the mark rather than instead of it - and
        the key is left spelled out where the two cannot be told apart,
        which is the case in Spanish, Polish and Japanese."""
        cell = column_list._AccelCell()
        for accelerator, sign in (('KP_Page_Up', '\u21de'),
                                  ('KP_Page_Down', '\u21df'),
                                  ('KP_Home', '\u21f1'),
                                  ('KP_Right', '\u2192')):
            cell.accelerator = accelerator
            cell._show()
            drawn = self._caps(cell.label)[-1]
            spelled_out = Gtk.accelerator_get_label(
                Gtk.accelerator_parse(accelerator)[1], 0)
            if not spelled_out.endswith(')'):
                self.assertEqual(drawn, spelled_out)
                continue
            self.assertTrue(drawn.startswith(sign), drawn)
            self.assertTrue(drawn.endswith(')'), drawn)
            self.assertLess(len(drawn), len(spelled_out))

    def test_the_plain_key_of_that_name_is_drawn_as_the_sign_alone(self):
        """Nothing marks it, because there is nothing to tell it from."""
        cell = self._accel_cell('Page_Down')
        self.assertEqual(self._caps(cell.label)[-1], '\u21df')

    def test_an_accelerator_is_drawn_at_the_size_its_caps_come_to(self):
        """The cell asks for one width whatever it holds; the shortcut
        in it is drawn at its own, rather than stretched to fill the
        cell out."""
        cell = self._drawn_accel_cell('<Control>a')
        wanted = cell.label.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        self.assertTrue(wanted, 'the shortcut was not drawn at all')
        # More room than the caps need, as a wide column would give.
        cell.allocate(wanted * 3,
                      cell.measure(Gtk.Orientation.VERTICAL, -1)[1],
                      -1, None)
        pump()
        self.assertEqual(cell.label.get_width(), wanted)

    def test_a_shortcut_too_wide_for_its_cell_is_cut_in_whole_letters(self):
        """Clipping alone cut through whatever letter fell on the edge
        of the cell.  The caps ellipsize instead, so what is dropped is
        dropped as text, and the tooltip spells the shortcut out."""
        # Four caps cannot be drawn under their minimum widths.
        cell = self._drawn_accel_cell('<Control><Shift><Alt>a')
        room = cell.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        self.assertGreater(
            cell.label.measure(Gtk.Orientation.HORIZONTAL, -1)[1], room,
            'the shortcut fits, and says nothing about one that does not')
        cell.allocate(room, cell.measure(Gtk.Orientation.VERTICAL, -1)[1],
                      -1, None)
        pump()
        self.assertLessEqual(cell.label.get_width(), room)
        ellipsized = [child.get_ellipsize()
                      for child in children(cell.label)
                      if isinstance(child, Gtk.Label)
                      and 'keycap' in child.get_css_classes()]
        self.assertTrue(ellipsized, 'the label drew no caps')
        self.assertTrue(all(mode == Pango.EllipsizeMode.END
                            for mode in ellipsized))

    # -- Text rewritten in place ------------------------------------------

    def _editable_view(self, edited, editable=None):
        view = column_list.ColumnListView()
        view.add_editable_column('Name', 'name', edited, editable=editable)
        view.set_rows(column_list.Row(name=name, fixed=name == 'two')
                      for name in self.NAMES)
        self._present(view)
        cells = [widget for widget in descendants(view)
                 if isinstance(widget, column_list._EditableCell)]
        return {cell.row.name: cell for cell in cells}

    def test_a_cell_rewritten_hands_its_row_the_new_text(self):
        edits = []
        cell = self._editable_view(
            lambda row, text: edits.append((row.name, text)))['three']
        cell.start_editing()
        self.assertEqual([], edits, 'an edit begun was taken for its end')
        cell.set_text('drei')
        cell.stop_editing(True)
        self.assertEqual([('three', 'drei')], edits)

    def test_a_row_that_may_not_be_rewritten_is_not_editable(self):
        cells = self._editable_view(lambda row, text: None,
                                    editable=lambda row: not row.fixed)
        self.assertFalse(cells['two'].get_editable())
        self.assertTrue(cells['one'].get_editable())

    # -- Checkboxes and choices -------------------------------------------

    def test_a_toggle_column_reports_the_click_with_the_row_it_was_in(self):
        view = column_list.ColumnListView()
        toggled = []
        view.add_toggle_column('On', 'on',
                               lambda row, state: toggled.append((row, state)))
        row = column_list.Row(on=False)
        view.set_rows([row])
        self._present(view)
        boxes = [widget for widget in descendants(view)
                 if isinstance(widget, Gtk.CheckButton)]
        self.assertTrue(boxes, 'the column drew no checkbox')
        boxes[0].set_active(True)
        self.assertEqual(toggled, [(row, True)])

    def _shelf_choice(self, row):
        """The drop-down a Shelf choice column draws for <row> alone,
        and the list of the picks it reports."""
        view = column_list.ColumnListView()
        chosen = []
        view.add_choice_column('Shelf', 'shelf',
                               lambda: ['top', 'middle', 'bottom'],
                               lambda row, name: chosen.append((row, name)))
        view.set_rows([row])
        self._present(view)
        cells = [cell for cell in view._each_cell()
                 if isinstance(cell, Gtk.DropDown)]
        self.assertEqual(1, len(cells), 'the column drew no drop-down')
        return cells[0], chosen

    def test_a_choice_column_reports_the_pick_with_the_row_it_was_in(self):
        """The watch list's collection column: a pick in the drop-down
        is handed over as the row and the name picked, and the cell
        starts out on the choice the row holds."""
        row = column_list.Row(shelf='middle')
        cell, chosen = self._shelf_choice(row)
        self.assertEqual(1, cell.get_selected())
        self.assertEqual([], chosen)
        cell.set_selected(2)
        self.assertEqual(chosen, [(row, 'bottom')])

    def test_a_choice_no_longer_offered_shows_the_first(self):
        """A drop-down cannot be left with nothing chosen, so a value
        no longer offered shows the first choice; it is not reported as
        picked."""
        cell, chosen = self._shelf_choice(column_list.Row(shelf='gone'))
        self.assertEqual(0, cell.get_selected())
        self.assertEqual([], chosen)

# vim: expandtab:sw=4:ts=4
