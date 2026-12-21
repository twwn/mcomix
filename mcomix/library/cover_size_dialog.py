"""cover_size_dialog.py - "Cover size > Custom…", in the library.

A dialog of its own, apart from book_area.py: that module builds the
covers' menus, and test_messages reads every access key it holds as one
menu, which this dialog's buttons are not part of.
"""

from collections.abc import Callable

from gi.repository import Gtk

from mcomix import constants
from mcomix import message_dialog
from mcomix import widgets
from mcomix.dialog import Response
from mcomix.i18n import _


def ask(parent: Gtk.Window, size: int,
        answered: Callable[[int | None], None]) -> None:
    """Ask for a cover size, starting at <size>, and hand <answered> the
    size chosen, or None where the reader gave up."""
    # Cancel beside the button that sets it, which says what it does:
    # OK alone left Escape as the only way back.
    dialog = message_dialog.MessageDialog(parent, destroy_with_parent=True)
    dialog.add_buttons(_('_Cancel'), Response.CANCEL,
                       _('_Set size'), Response.OK)
    dialog.set_default_response(Response.OK)
    dialog.set_text(_('Set library cover size'))

    adjustment = Gtk.Adjustment.new(size, 20, constants.MAX_LIBRARY_COVER_SIZE,
                                    10, 25, 0)
    scale = Gtk.Scale.new(Gtk.Orientation.HORIZONTAL, adjustment)
    scale.set_size_request(200, -1)
    scale.set_digits(0)
    scale.set_draw_value(True)
    scale.set_value_pos(Gtk.PositionType.LEFT)
    # The marks stay unnamed: Normal (250) and Large (300) stand 50 of the
    # scale's 480 apart, under 20 pixels on a scale 200 wide, and their
    # names would run into each other.  The Cover size menu names them.
    for mark in (constants.SIZE_HUGE, constants.SIZE_LARGE,
                 constants.SIZE_NORMAL, constants.SIZE_SMALL,
                 constants.SIZE_TINY):
        scale.add_mark(mark, Gtk.PositionType.TOP, None)

    # The number beside the scale had no unit, and the scale no name a
    # screen reader could give.
    label = Gtk.Label(label=_('Cover size (in pixels):'), xalign=0)
    label.set_mnemonic_widget(scale)
    widgets.pack(dialog.get_content_area(), label, False, False, 0)
    widgets.pack(dialog.get_content_area(), scale, True, True, 0)

    def size_chosen(response: int) -> None:
        # The adjustment is not the scale: it is a plain object the
        # closure holds, and reading it owes nothing to the dialog
        # run_async() has already taken down.
        answered(int(adjustment.get_value()) if response == Response.OK
                 else None)

    dialog.run_async(size_chosen)
