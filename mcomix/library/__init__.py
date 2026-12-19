"""The library, the main window's view of it and what that is built
from."""

import weakref

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix.library import view


class LibraryPart:

    """An area of the library's view, which holds the view weakly."""

    _library_ref: 'weakref.ref[view.LibraryView]'

    @property
    def _library(self) -> 'view.LibraryView':
        """The library's view this area is part of.

        Held weakly: GTK holds the area for as long as the window's
        widgets stand, which is for good once the window is closed,
        and a plain reference would keep the view alive with it.
        """
        library = self._library_ref()
        assert library is not None, 'the library view is gone'
        return library


# vim: expandtab:sw=4:ts=4
