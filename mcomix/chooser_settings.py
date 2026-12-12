"""Where MComix's own file browser keeps how it shows the files.

GTK's file chooser keeps these settings in a schema of its own, which
every GTK 4 program shares: a choice made in one program's chooser holds
in the next.  The browser reads and writes the same keys wherever that
schema is installed, so that what the reader chose in GTK's dialog
holds in MComix's too, and back.  Where it is not, the same keys are
kept in MComix's preferences."""

from __future__ import annotations

from gi.repository import Gio, GLib

from typing import cast

from mcomix.preferences import prefs

#: GTK's own settings of its file chooser.
SCHEMA = 'org.gtk.gtk4.Settings.FileChooser'

#: The keys the browser uses, with the defaults GTK's schema gives them.
DEFAULTS: dict[str, bool | str | int] = {
    'show-hidden': False,
    'sort-directories-first': True,
    'sort-column': 'name',
    'sort-order': 'ascending',
    'show-size-column': True,
    'show-type-column': True,
    'date-format': 'regular',
    'clock-format': '24h',
    'sidebar-width': -1,
    'view-type': 'list',
}


class ChooserSettings:
    """The browser's settings, from GTK's schema where it is installed,
    from the preference 'file chooser settings' otherwise."""

    def __init__(self, backend: Gio.SettingsBackend | None = None,
                 use_gtk: bool = True) -> None:
        schema = Gio.SettingsSchemaSource.get_default()
        found = None if schema is None or not use_gtk \
            else schema.lookup(SCHEMA, True)
        #: GTK's settings, or None where its schema is missing.
        self.settings: Gio.Settings | None = None
        if found is not None and all(found.has_key(key) for key in DEFAULTS):
            self.settings = Gio.Settings.new_full(found, backend, None)

    def get(self, key: str) -> bool | str | int:
        default = DEFAULTS[key]
        if self.settings is None:
            stored = prefs['file chooser settings'].get(key, default)
            return stored if type(stored) is type(default) else default
        value = self.settings.get_value(key).unpack()
        return value if isinstance(value, (bool, str, int)) else default

    def get_bool(self, key: str) -> bool:
        return bool(self.get(key))

    def get_str(self, key: str) -> str:
        return str(self.get(key))

    def get_int(self, key: str) -> int:
        value = self.get(key)
        return value if isinstance(value, int) else int(DEFAULTS[key])

    def set(self, key: str, value: bool | str | int) -> None:
        default = DEFAULTS[key]
        assert type(value) is type(default), (key, value)
        # What a browser sets as it opens is mostly what it has just
        # read: written again, GTK's settings tell every program that
        # watches them of a change.
        if self.get(key) == value:
            return
        if self.settings is None:
            stored = dict(prefs['file chooser settings'])
            if value == default:
                stored.pop(key, None)
            else:
                stored[key] = value
            prefs['file chooser settings'] = stored
            return
        # As GTK's schema types the key: a bool, an int, or the nick of
        # an enum, which takes none but its own.
        variant = GLib.Variant(
            self.settings.get_value(key).get_type_string(), value)
        # A Gio.Settings made from a schema has it.
        schema = cast(Gio.SettingsSchema, self.settings.props.settings_schema)
        if schema.get_key(key).range_check(variant):
            self.settings.set_value(key, variant)


#: The settings every browser shares, made when the first asks.
_store: ChooserSettings | None = None


def store() -> ChooserSettings:
    """The browser's settings."""
    global _store
    if _store is None:
        _store = ChooserSettings()
    return _store
