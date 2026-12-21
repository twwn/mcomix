"""edit_menus.py - The archive editor's menus, and the keys they show."""

from gi.repository import Gio

from mcomix import widgets
from mcomix.i18n import _

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main

#: The editor's keys that follow none of the window's: Paste, which the
#: window does not have, and Select all, Gtk.GridView's own.
PASTE_KEY = '<Control>v'
SELECT_ALL_KEY = '<Control>a'


def item(window: "main.MainWindow", label: str, action: str,
         key_of: str | None = None, key: str | None = None) -> Gio.MenuItem:
    """A menu item for <action> under <label>, showing <key>, or else the
    key the window's action <key_of> has now: the editor answers the
    window's keys for its commands (EditPanel.take_action()), so the
    menu shows whatever key the preferences gave them."""
    if key is None and key_of is not None:
        key = window.uimanager.menu_key(key_of)
    return widgets.menu_item(label, action, key)


def history(window: "main.MainWindow", undo: bool = True) -> Gio.Menu:
    """Undo, Redo and Undo all, with their keys, in the order of the
    window's Edit menu: the section both lists' menus end with.  Without
    Undo, the menu of the Undo button's arrow, whose face undoes: Undo
    all first there, as the step beyond the face."""
    undo_all = item(window, _('Undo a_ll'), 'editor.undo-all', 'undo_all')
    redo = item(window, _('_Redo'), 'editor.redo', 'redo')
    section = Gio.Menu()
    if undo:
        section.append_item(item(window, _('_Undo'), 'editor.undo', 'undo'))
        section.append_item(redo)
        section.append_item(undo_all)
    else:
        section.append_item(undo_all)
        section.append_item(redo)
    return section


# vim: expandtab:sw=4:ts=4
