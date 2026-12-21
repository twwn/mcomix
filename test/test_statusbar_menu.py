""" Tests for the status bar's right-click menu, which picks the fields
it shows. """

import unittest.mock

from gi.repository import GLib, Gtk

from . import MComixTest, clipboard_text
from .test_statusbar import StatusbarTest, shown_text

from mcomix import constants
from mcomix import status
from mcomix.preferences import prefs


class StatusbarFieldsMenuTest(StatusbarTest):

    def _ticks(self):
        """What each entry would show, read from the action behind it.

        A Gtk.PopoverMenu keeps no list of items to walk; the state that
        decides the tick is on the action either way.
        """
        return {label: self.bar._field_actions.lookup_action(
                    name).get_state().get_boolean()
                for name, label, bit in status.Statusbar.FIELDS}

    def _set(self, name, ticked):
        self.bar._field_actions.lookup_action(name).change_state(
            GLib.Variant('b', ticked))

    def test_every_field_is_offered(self):
        self.assertEqual(len(self._ticks()), len(status.Statusbar.FIELDS))

    def test_a_field_is_named_for_what_it_shows_and_says_so_on_hover(self):
        """"Show path" showed the book's name, and no field said what it
        was."""
        labels = {name: label for name, label, bit in status.Statusbar.FIELDS}
        self.assertEqual('Book na_me', labels['rootpath'])
        for name, label, bit in status.Statusbar.FIELDS:
            self.assertEqual(label.replace('_', ''),
                             self.bar._fields[bit].get_tooltip_text())

    def test_the_ticks_start_from_the_preference(self):
        ticks = self._ticks()
        self.assertTrue(ticks['_Page number'])
        self.assertTrue(ticks['Page _file name'])
        self.assertFalse(ticks['Page si_ze and scale'])

    def test_ticking_a_field_turns_it_on(self):
        self._set('resolution', True)
        self.assertTrue(prefs['statusbar fields'] & constants.STATUS_RESOLUTION)
        self.assertTrue(self._ticks()['Page si_ze and scale'])

    def test_unticking_a_field_turns_it_off(self):
        self._set('pagenumber', False)
        self.assertFalse(prefs['statusbar fields'] & constants.STATUS_PAGE)
        self.assertFalse(self._ticks()['_Page number'])

    def test_a_field_unticked_leaves_the_bar_at_once(self):
        self.bar.set_page_number([3], 12)
        self.bar.set_filename('page-003.jpg')
        self.bar.update()
        self._set('filename', False)
        self.assertNotIn('page-003.jpg', shown_text(self.bar))

    def test_a_right_click_on_the_bar_opens_the_menu_where_it_was(self):
        clicks = [controller for controller in self.bar.observe_controllers()
                  if isinstance(controller, Gtk.GestureClick)]
        self.assertEqual([0], [click.get_button() for click in clicks],
                         'one gesture, for every button')
        gesture = unittest.mock.Mock()
        with unittest.mock.patch('mcomix.widgets.popup_at') as popup_at:
            gesture.get_current_button.return_value = 1
            self.bar._button_released(gesture, 1, 10, 5)
            popup_at.assert_not_called()
            gesture.get_current_button.return_value = 3
            self.bar._button_released(gesture, 1, 10, 5)
        popup_at.assert_called_once_with(self.bar._fields_menu, self.bar, 10, 5)

    def test_the_other_fields_are_left_alone(self):
        before = prefs['statusbar fields']
        self._set('resolution', True)
        self.assertEqual(prefs['statusbar fields'],
                         before | constants.STATUS_RESOLUTION)


class StatusbarCopyTest(MComixTest):

    """Copying what the bar knows of the file being read (upstream
    feature request 14)."""

    def setUp(self):
        super().setUp()
        self.bar = status.Statusbar()
        self.window = Gtk.Window()
        self.window.set_child(self.bar)
        self.copied = []
        patcher = unittest.mock.patch.object(
            self.bar, '_put_on_clipboard', self.copied.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.window.destroy()
        super().tearDown()

    def test_the_file_name_is_copied_as_the_bar_shows_it(self):
        self.bar.set_filename('02.jpg, 03.jpg')
        self.bar._field_actions.activate_action('copy-filename', None)
        self.assertEqual(['02.jpg, 03.jpg'], self.copied)

    def test_the_path_is_the_whole_one(self):
        self.bar.set_path('/books/Some Book.cbz')
        self.bar._field_actions.activate_action('copy-path', None)
        self.assertEqual(['/books/Some Book.cbz'], self.copied)

    def test_the_text_copied_is_on_the_clipboard(self):
        """The tests above stand in for the clipboard; this one reads
        it."""
        self.assertEqual('/books/Some Book.cbz', clipboard_text(
            self.bar, lambda: status.Statusbar._put_on_clipboard(
                '/books/Some Book.cbz')))

    def test_nothing_to_copy_leaves_the_entry_insensitive(self):
        self.bar.set_filename('01.jpg')
        gesture = unittest.mock.Mock()
        gesture.get_current_button.return_value = 3
        with unittest.mock.patch('mcomix.widgets.popup_at'):
            self.bar._button_released(gesture, 1, 0, 0)
        actions = self.bar._field_actions
        self.assertTrue(actions.lookup_action('copy-filename').get_enabled())
        self.assertFalse(actions.lookup_action('copy-path').get_enabled())

# vim: expandtab:sw=4:ts=4
