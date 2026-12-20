"""about_dialog.py - About dialog."""

from gi.repository import Gtk
import pkgutil
import webbrowser

from mcomix import constants
from mcomix import strings
from mcomix import image_tools
from mcomix.i18n import _

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


class _AboutDialog(Gtk.AboutDialog):

    def __init__(self, window: "main.MainWindow") -> None:
        # A GTK4 window is transient for another, not parented to it.
        super().__init__(transient_for=window)

        self.set_name(constants.APPNAME)
        self.set_program_name(constants.APPNAME)
        self.set_version(constants.VERSION)
        self.set_website('https://github.com/twwn/mcomix')
        self.set_copyright('Copyright © 2005-2026')

        icon_data = pkgutil.get_data('mcomix', 'images/mcomix.png')
        if icon_data is not None:
            pixbuf = image_tools.load_pixbuf_data(icon_data)
            # A GTK4 logo is a paintable, not a pixbuf.
            self.set_logo(image_tools.pixbuf_to_texture(pixbuf))

        comment = \
            _('%s is an image viewer specifically designed to handle comic books.') % \
            constants.APPNAME + ' ' + \
            _('It reads ZIP, RAR, 7z, tar and LHA archives, PDF, DjVu, EPUB, AZW3 and KFX files, as well as plain image files.')
        self.set_comments(comment)

        # GTK's own words and link for GPL-2.0-or-later, as pyproject.toml
        # names it, translated by GTK's catalogue: the sentence written
        # here said only "the GNU General Public License", linked to
        # version 2 alone, over plain http.
        self.set_license_type(Gtk.License.GPL_2_0)

        authors = ['%s: %s' % (name, description) for name, description in strings.AUTHORS]
        self.set_authors(authors)

        translators = ['%s: %s' % (name, description) for name, description in strings.TRANSLATORS]
        self.set_translator_credits("\n".join(translators))

        artists = ['%s: %s' % (name, description) for name, description in strings.ARTISTS]
        self.set_artists(artists)

        self.connect('activate-link', self._on_activate_link)

        self.set_visible(True)

    def _on_activate_link(self, about_dialog: Gtk.AboutDialog,
                          uri: str) -> bool:
        webbrowser.open(uri)
        return True

# vim: expandtab:sw=4:ts=4
