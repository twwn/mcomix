"""The prompt that asks for an encrypted archive's password."""

import contextlib
import os
import threading

from gi.repository import Gtk

from mcomix import message_dialog
from mcomix import widgets
from mcomix.i18n import _
from mcomix.dialog import Response

from collections.abc import Callable, Iterator


class Withheld:

    """What never_asked() found out: whether anything in its block
    wanted a password."""

    def __init__(self) -> None:
        self.wanted = False


_withholding = threading.local()


@contextlib.contextmanager
def never_asked() -> Iterator[Withheld]:
    """Answer every request for a password made on this thread inside
    the block with none, without asking.

    For what works through archives on the reader's behalf rather than
    at their asking - a thumbnail, the library's listing of a book - and
    so should not put up a prompt, let alone one for every archive it
    passes.  What it answers with says whether any archive wanted one.
    """
    withheld = Withheld()
    outer = getattr(_withholding, 'current', None)
    _withholding.current = withheld
    try:
        yield withheld
    finally:
        _withholding.current = outer
        if outer is not None and withheld.wanted:
            outer.wanted = True


def withheld_here() -> bool:
    """Whether a password wanted now, on this thread, is to be withheld
    rather than asked for; if it is, never_asked() is told it was
    wanted."""
    withheld: Withheld | None = getattr(_withholding, 'current', None)
    if withheld is None:
        return False
    withheld.wanted = True
    return True


#: The passwords typed this session, by the archive's absolute path:
#: kept in memory alone, never written anywhere, so that reopening an
#: encrypted book does not ask again (upstream feature request 110).
_remembered: dict[str, str] = {}
_remembered_lock = threading.Lock()


def remembered(archive: str) -> str | None:
    """The password typed for <archive> this session, if one was."""
    with _remembered_lock:
        return _remembered.get(os.path.abspath(archive))


def remember(archive: str, password: str) -> None:
    """Keep <password> for <archive> until MComix closes."""
    with _remembered_lock:
        _remembered[os.path.abspath(archive)] = password


def follow(old: str, new: str) -> None:
    """Keep what was kept for the archive at <old> for it at <new>, where
    it has been moved to."""
    with _remembered_lock:
        if old in _remembered:
            _remembered[new] = _remembered.pop(old)


def forget(archive: str) -> None:
    """Drop what was kept for <archive>: a page would not unpack with it,
    and the next opening should ask rather than try it again."""
    with _remembered_lock:
        _remembered.pop(os.path.abspath(archive), None)


def ask_for_password(archive: str,
                     on_password: Callable[[str | None], None]
                     ) -> Callable[[], None]:
    """ Opens an input dialog to ask for the password to <archive>.

    Calls <on_password> with the password the user typed, or with None if
    they gave none.  It does not wait for the answer: this runs on the
    main thread, and the nested main loop Gtk.Dialog.run() waited in is
    exactly what let a second password dialog open on top of the first.

    Returns what takes the dialog down unanswered, for a book closed
    while it is up: <on_password> is then never called."""
    dialog = message_dialog.MessageDialog(None, modal=True)
    dialog.ask(message_dialog.Question.PASSWORD)
    dialog.set_text(
        _("The archive is password-protected:"),
        archive + '\n\n' +
        _("Please enter the password to continue:"))
    dialog.set_default_response(Response.OK)

    # GTK's own: it warns of Caps Lock, can show what was typed, and
    # does not let the text be copied out of it.
    password_box = Gtk.PasswordEntry(show_peek_icon=True,
                                     activates_default=True)
    widgets.pack(dialog.get_content_area(), password_box, True, True, 0)
    dialog.set_focus(password_box)

    def responded(response: int) -> None:
        """Hand the caller what was typed, or None if it cannot be used.

        An empty box counts as no password, as does cancelling: both
        leave the archive unreadable, and the handlers tell the two
        apart no better than the reader would.

        The box outlives the dialog, which run_async() has already taken
        down by the time this runs.
        """
        password = password_box.get_text()
        on_password(password
                    if response == Response.OK and password
                    else None)

    dialog.run_async(responded)
    return dialog.destroy

# vim: expandtab:sw=4:ts=4
