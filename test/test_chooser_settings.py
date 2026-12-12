"""Tests of where the file browser keeps how it shows the files."""

from gi.repository import Gio

from mcomix import chooser_settings
from mcomix.preferences import prefs

from . import MComixTest, pump


class ChooserSettingsTest(MComixTest):

    def test_gtks_settings_where_installed(self):
        settings = chooser_settings.ChooserSettings(
            Gio.memory_settings_backend_new())
        if settings.settings is None:
            self.skipTest("GTK's file chooser settings are not installed")
        self.assertEqual('list', settings.get('view-type'))
        settings.set('view-type', 'grid')
        settings.set('show-hidden', True)
        settings.set('sidebar-width', 200)
        self.assertEqual('grid', settings.settings.get_string('view-type'))
        self.assertEqual(('grid', True, 200),
                         (settings.get_str('view-type'),
                          settings.get_bool('show-hidden'),
                          settings.get_int('sidebar-width')))
        # A nick GTK's schema does not know is not written.
        settings.set('view-type', 'columns')
        self.assertEqual('grid', settings.get('view-type'))
        self.assertEqual({}, prefs['file chooser settings'])

    def test_a_value_set_as_it_is_is_not_written(self):
        """Every browser that opened wrote back what it had read, and
        GTK's settings told every program watching of a change."""
        settings = chooser_settings.ChooserSettings(
            Gio.memory_settings_backend_new())
        if settings.settings is None:
            self.skipTest("GTK's file chooser settings are not installed")
        settings.set('view-type', 'grid')
        changed = []
        settings.settings.connect('changed', lambda _s, key: changed.append(key))
        settings.set('view-type', 'grid')
        settings.set('show-hidden', False)
        # The backend tells of a change from the main loop.
        pump()
        self.assertEqual([], changed)
        settings.set('show-hidden', True)
        pump()
        self.assertEqual(['show-hidden'], changed)

    def test_mcomixs_preferences_where_not(self):
        settings = chooser_settings.ChooserSettings(use_gtk=False)
        self.assertIsNone(settings.settings)
        self.assertEqual('ascending', settings.get('sort-order'))
        settings.set('sort-order', 'descending')
        settings.set('show-type-column', False)
        self.assertEqual({'sort-order': 'descending',
                          'show-type-column': False},
                         prefs['file chooser settings'])
        self.assertEqual('descending', settings.get_str('sort-order'))
        self.assertFalse(settings.get_bool('show-type-column'))
        # What is back at the default is no longer kept.
        settings.set('sort-order', 'ascending')
        self.assertEqual({'show-type-column': False},
                         prefs['file chooser settings'])
        # Nor is a value of the wrong kind believed.
        prefs['file chooser settings'] = {'sidebar-width': 'wide'}
        self.assertEqual(-1, settings.get_int('sidebar-width'))
