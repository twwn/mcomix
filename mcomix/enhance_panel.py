"""enhance_panel.py - Enhance image: the brightness, contrast,
saturation, sharpness and gamma the pages are drawn with, beside a
histogram of the page as enhanced, in a card the main window lays over a
corner of its pages, which go on turning under it."""

import math

from gi.repository import Gdk, GdkPixbuf, Graphene, Gtk
from . import histogram

from mcomix import widgets
from mcomix.preferences import prefs
from mcomix import image_tools
from mcomix import page_panel
from mcomix.i18n import _

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


def _gamma_position(gamma: float) -> float:
    """Where the gamma scale stands for <gamma>: its logarithm, so that
    0.5 and 2 lie as far either side of 1, and within the scale's -1 to
    1 whatever a hand-edited preferences file holds."""
    return min(1.0, max(-1.0, math.log2(gamma))) if gamma > 0 else -1.0


class EnhancePanel(page_panel.PagePanel):

    """The controls of the window's ImageEnhancer, in a card over the top
    end corner of the pages, which its title row drags elsewhere.

    A window of its own stood, on Wayland, in the middle of the main
    window: over the page whose colours it changed.  The card covers a
    corner, which for an upright page in a wide window is the ground
    beside it.  The end one is where adjustments stand in the viewers
    and editors of pictures, and leaves the start to the thumbnails; in
    fullscreen the card keeps out of the Leave fullscreen button's
    corner, where its own close button would lie under that one.

    It is opaque, on the window's own ground: a translucent card would
    blend into the part of the page it covers, changing the colours it
    is there to judge, and its labels would be read against the
    drawing.  A card in the way is dragged aside.  Where it was dragged
    to is kept while MComix runs, not from one start to the next: what
    it was moved off was the page under it.
    """

    covers_pages = False

    toggled_by = 'enhance_image'

    #: Pixels between the card and the edges of the pages, as the OSD's
    #: box and the leave-fullscreen button keep.
    _MARGIN = 12

    #: The longest side of the page the histogram is counted on.
    _HISTOGRAM_SOURCE_SIZE = 512

    def __init__(self, window: "main.MainWindow") -> None:
        super().__init__(window)
        # Placed by its margins from the end and the top of the pages
        # (_place_card()); at the bottom it keeps its distance, and its
        # controls scroll where the pages are shorter than it.
        self.set_halign(Gtk.Align.END)
        self.set_valign(Gtk.Align.START)
        self.set_margin_bottom(self._MARGIN)
        #: Where the card was dragged to, as its distances from the end
        #: and the top of the pages, kept as asked for while the pages
        #: are too small for it; None leaves it in its corner.
        self._place: tuple[float, float] | None = None
        #: The page the histogram was last counted on, and that page cut
        #: down for it.
        self._small: tuple[GdkPixbuf.Pixbuf, GdkPixbuf.Pixbuf] | None = None
        #: The distances the card stood at as a drag began.
        self._dragged_from = (0, 0)
        #: Where the title row stood in the window as a drag began.
        self._row_from = (0.0, 0.0)
        self._resized = 0

        self._enhancer = window.enhancer
        self._block = False

        card = Gtk.Box.new(Gtk.Orientation.VERTICAL, 10)
        widgets.set_border(card, 6)
        frame = Gtk.Frame(child=card)
        self._frame = frame
        self.append(frame)
        # Escape closes the card while the keyboard is in it, before the
        # panel hands what is left to the window, whose Escape leaves
        # fullscreen; and the keys a slider would take for itself go to
        # the window first, so they are heard before the slider.
        self._keys = Gtk.EventControllerKey()
        self._keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._keys.connect('key-pressed', self._key_pressed)
        frame.add_controller(self._keys)

        title_row = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 6)
        title = Gtk.Label(label=_('Enhance image'), xalign=0, hexpand=True)
        title.add_css_class('heading')
        title_row.append(title)
        close = Gtk.Button.new_from_icon_name('window-close-symbolic')
        close.add_css_class('flat')
        close.set_tooltip_text(_('Close'))
        widgets.name_for_screen_reader(close, _('Close'))
        close.connect('clicked', self._close)
        title_row.append(close)
        card.append(title_row)
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', self._drag_begun)
        drag.connect('drag-update', self._dragged)
        title_row.add_controller(drag)
        title_row.set_cursor_from_name('move')
        self._title_row = title_row
        # The controls are as tall as they need, unless the pages are
        # shorter: then they scroll between the title and the buttons
        # rather than running over the statusbar and out of the window.
        # The scrollbar is GTK's overlay one, which takes no width: one
        # that does narrows the controls under it, the card being as
        # wide as they are.
        vbox = Gtk.Box.new(Gtk.Orientation.VERTICAL, 10)
        card.append(Gtk.ScrolledWindow(
            child=vbox, hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True, propagate_natural_width=True))

        # A Gtk.Image draws whatever it is given at an icon size; a
        # picture draws it at its own.
        self._hist_image = Gtk.Picture()
        # Drawn at its own size, however wide the card is.
        self._hist_image.set_content_fit(Gtk.ContentFit.SCALE_DOWN)
        self._hist_image.set_size_request(262, 170)
        widgets.pack(vbox, self._hist_image, True, True, 0)
        self._logarithmic_button = \
            Gtk.CheckButton.new_with_mnemonic(_('_Logarithmic scale'))
        self._logarithmic_button.set_tooltip_text(
            _('Draw the histogram on a logarithmic scale, where colors few pixels have still show.'))
        self._logarithmic_button.set_active(prefs['histogram logarithmic'])
        self._logarithmic_button.connect('toggled', self._logarithmic_toggled)
        widgets.pack(vbox, self._logarithmic_button, False, False, 0)
        widgets.pack(vbox, Gtk.Separator.new(Gtk.Orientation.HORIZONTAL), True, True, 0)

        hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 4)
        widgets.pack(vbox, hbox, False, False, 2)
        vbox_left = Gtk.Box.new(Gtk.Orientation.VERTICAL, 4)
        vbox_right = Gtk.Box.new(Gtk.Orientation.VERTICAL, 4)
        widgets.pack(hbox, vbox_left, False, False, 2)
        widgets.pack(hbox, vbox_right, True, True, 2)

        def _create_scale(label_text: str) -> Gtk.Scale:
            label = Gtk.Label(label=label_text)
            label.set_xalign(1)
            label.set_use_underline(True)
            widgets.pack(vbox_left, label, True, False, 2)
            adj = Gtk.Adjustment.new(0.0, -1.0, 1.0, 0.01, 0.1, 0.0)
            scale = Gtk.Scale.new(Gtk.Orientation.HORIZONTAL, adj)
            scale.connect('value-changed', self._change_values)
            label.set_mnemonic_widget(scale)
            widgets.pack(vbox_right, scale, True, False, 2)
            return scale

        self._brightness_scale = _create_scale(_('_Brightness:'))
        self._contrast_scale = _create_scale(_('_Contrast:'))
        self._saturation_scale = _create_scale(_('Sat_uration:'))
        self._sharpness_scale = _create_scale(_('S_harpness:'))
        # Gamma is a ratio: the scale's -1 to 1 is 0.5 to 2, even steps
        # either side of 1.
        self._gamma_scale = _create_scale(_('_Gamma:'))

        widgets.pack(vbox, Gtk.Separator.new(Gtk.Orientation.HORIZONTAL), True, True, 0)

        self._autocontrast_button = \
            Gtk.CheckButton.new_with_mnemonic(_('_Automatically adjust contrast'))
        self._autocontrast_button.set_tooltip_text(
            _('Automatically adjust contrast (both lightness and darkness), separately for each color band.'))
        widgets.pack(vbox, self._autocontrast_button, False, False, 2)
        self._autocontrast_button.connect('toggled', self._change_values)

        self._invert_color_button = \
            Gtk.CheckButton.new_with_mnemonic(_('_Invert image colors'))
        self._invert_color_button.set_tooltip_text(
            _('Invert (negate) image colors.'))
        widgets.pack(vbox, self._invert_color_button, False, False, 2)
        self._invert_color_button.connect('toggled', self._change_values)

        buttons = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 6)
        buttons.set_halign(Gtk.Align.END)
        for label, tooltip, clicked in (
                (_('R_eset'),
                 _('Turn every enhancement off.'),
                 self._reset),
                (_('_Revert'), _('Go back to the values last saved.'),
                 self._revert),
                # The values apply to every book as soon as they are
                # set; Save keeps them across a restart.
                (_('_Save'),
                 _('Keep these values for the next start. They apply to '
                   'every book already.'),
                 self._save)):
            button = Gtk.Button.new_with_mnemonic(label)
            button.set_tooltip_text(tooltip)
            button.connect('clicked', clicked)
            buttons.append(button)
        # Below the controls, as the title is above them: what keeps or
        # undoes the values stays in sight however short the pages are.
        card.append(buttons)

    def opened(self) -> None:
        """The window is about to show the card: its controls stand at
        the enhancements in force, whoever set them meanwhile, and it
        follows the pages and the enhancer until it is hidden."""
        self._block = True
        self._brightness_scale.set_value(self._enhancer.brightness - 1)
        self._contrast_scale.set_value(self._enhancer.contrast - 1)
        self._saturation_scale.set_value(self._enhancer.saturation - 1)
        self._sharpness_scale.set_value(self._enhancer.sharpness - 1)
        self._gamma_scale.set_value(_gamma_position(self._enhancer.gamma))
        self._autocontrast_button.set_active(self._enhancer.autocontrast)
        self._invert_color_button.set_active(self._enhancer.invert_color)
        self._block = False
        self._contrast_scale.set_sensitive(
            not self._autocontrast_button.get_active())

        self._window.imagehandler.page_available += self._on_page_available
        self._window.filehandler.file_closed += self._on_book_close
        self._window.page_changed += self._on_page_change
        self._enhancer.signal_update += self._follow_enhancer
        self._resized = self._window.page_area.connect(
            'resized', self._place_card)
        self._place_card()
        self._on_page_change()

    def closed(self) -> None:
        """Stop hearing about the book, which a hidden card shows nothing
        of: one left listening would go on drawing a histogram for every
        page turned."""
        self._window.imagehandler.page_available -= self._on_page_available
        self._window.filehandler.file_closed -= self._on_book_close
        self._window.page_changed -= self._on_page_change
        self._enhancer.signal_update -= self._follow_enhancer
        self._window.page_area.disconnect(self._resized)
        self._small = None

    def take_keyboard(self) -> None:
        """Put the keyboard on the first slider, which its arrow keys
        then move."""
        self._brightness_scale.grab_focus()

    #: The keys a slider keeps: the arrows, alone, which move it, and
    #: Tab, which moves the keyboard on.  A slider takes others for
    #: itself too - Page Down moved the brightness, Home blacked out the
    #: page, plus and minus moved it rather than zooming, CTRL+Right
    #: rather than turning one page - where the manual promises the
    #: window's keys; they are the window's.
    _SLIDER_KEYS = frozenset((
        Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down,
        Gdk.KEY_KP_Left, Gdk.KEY_KP_Right, Gdk.KEY_KP_Up, Gdk.KEY_KP_Down,
        Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_KP_Tab))

    #: The keys the card's buttons do not take either, which are the
    #: window's wherever the keyboard is in the card.
    _WINDOW_KEYS = frozenset((
        Gdk.KEY_Page_Up, Gdk.KEY_Page_Down, Gdk.KEY_Home, Gdk.KEY_End,
        Gdk.KEY_KP_Page_Up, Gdk.KEY_KP_Page_Down, Gdk.KEY_KP_Home,
        Gdk.KEY_KP_End))

    _MODIFIERS = (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
                  | Gdk.ModifierType.ALT_MASK)

    def _key_pressed(self, controller: Gtk.EventControllerKey, keyval: int,
                     keycode: int, state: Gdk.ModifierType) -> bool:
        if keyval == Gdk.KEY_Escape and not state & self._MODIFIERS:
            self._close()
            return Gdk.EVENT_STOP
        if keyval in self._WINDOW_KEYS or (
                self._slider_has_keyboard()
                and not (keyval in self._SLIDER_KEYS
                         and not state & (Gdk.ModifierType.CONTROL_MASK
                                          | Gdk.ModifierType.ALT_MASK))):
            self._key_left(controller, keyval, keycode, state)
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def _slider_has_keyboard(self) -> bool:
        focus = self._window.get_focus()
        return focus is not None and (
            isinstance(focus, Gtk.Range)
            or focus.get_ancestor(Gtk.Range) is not None)

    def answer_escape(self) -> bool:
        """Escape, pressed with the keyboard on the pages, closes the
        card before it does what it is bound to."""
        self._close()
        return True

    def _close(self, *args: object) -> None:
        self._window.hide_panel(EnhancePanel)

    def _drag_begun(self, gesture: Gtk.GestureDrag, x: float,
                    y: float) -> None:
        self._dragged_from = (self.get_margin_end(), self.get_margin_top())
        self._row_from = self._row_in_window()

    def _row_in_window(self) -> tuple[float, float]:
        found, point = self._title_row.compute_point(
            self._window, Graphene.Point().init(0, 0))
        return (point.x, point.y) if found else (0.0, 0.0)

    def _dragged(self, gesture: Gtk.GestureDrag, dx: float,
                 dy: float) -> None:
        """Follow the pointer, the title row under it.

        The gesture measures from where the pointer was in the title
        row, which moves with the card: what the card has moved since
        the drag began is added back, or the card went half as far as
        the pointer, by steps of nothing and twice the way.
        """
        row = self._row_in_window()
        dx += row[0] - self._row_from[0]
        dy += row[1] - self._row_from[1]
        if self.get_direction() != Gtk.TextDirection.RTL:
            # The distance is from the end, which is on the right.
            dx = -dx
        self._place = (self._dragged_from[0] + dx, self._dragged_from[1] + dy)
        self._place_card()

    def _place_card(self, *args: object) -> None:
        """Put the card where it was dragged to, or in its corner, and
        inside the pages as large as they are now: as tall as its
        controls where they leave it room, below the Leave fullscreen
        button where it would lie under it."""
        pages = self._window.page_area
        card = self._frame.get_preferred_size()[1]
        end, top = self._place or (self._MARGIN, self._MARGIN)
        end = max(self._MARGIN, min(end, pages.get_width() - card.width
                                    - self._MARGIN))
        highest = self._MARGIN
        if self._window.is_fullscreen():
            button_width, button_height = \
                self._window.leave_fullscreen_button.corner()
            if end < button_width:
                highest += button_height
        top = max(highest, min(top, pages.get_height() - card.height
                               - self._MARGIN))
        self.set_margin_end(round(end))
        self.set_margin_top(round(top))

    def _follow_enhancer(self) -> None:
        """Show what the enhancer holds, whoever changed it.

        Ctrl+I inverts the colours without the card; its checkbox
        would otherwise go on saying they were not, and the next move of
        any control would set them back from it.
        """
        self._block = True
        self._invert_color_button.set_active(self._enhancer.invert_color)
        self._block = False
        # The histogram is of the page as enhanced, which just changed.
        self._on_page_change()

    def _logarithmic_toggled(self, button: Gtk.CheckButton) -> None:
        prefs['histogram logarithmic'] = button.get_active()
        self._on_page_change()

    def _on_book_close(self) -> None:
        self.clear_histogram()

    def _on_page_change(self) -> None:
        if not self._window.imagehandler.page_is_available():
            self.clear_histogram()
            return
        # The histogram describes the current page alone, even when a
        # second one is shown beside it: the enhancements it drives are
        # applied to both, and two histograms would not say which.
        # And of the page as the enhancements leave it, which is what
        # the sliders are moved to judge (upstream feature request 70);
        # a page cut down to the histogram's own width first, since a
        # count of each colour hardly changes with the size and the
        # sliders redraw it as they move.
        self.draw_histogram(self._enhancer.enhanced(self._small_page()))

    def _small_page(self) -> GdkPixbuf.Pixbuf:
        """The current page as shown, cut down for the histogram.

        Kept while that page is shown: every step of a slider asks for
        it, and scaling a large page took a third of the step.
        """
        page = self._window.imagehandler.get_shown_pixbufs(1)[0]
        if self._small is None or self._small[0] is not page:
            self._small = (page, image_tools.fit_in_rectangle(
                page, self._HISTOGRAM_SOURCE_SIZE,
                self._HISTOGRAM_SOURCE_SIZE,
                scaling_quality=GdkPixbuf.InterpType.BILINEAR))
        return self._small[1]

    def _on_page_available(self, page_number: int) -> None:
        current_page_number = self._window.imagehandler.get_current_page()
        if current_page_number == page_number:
            self._on_page_change()

    def draw_histogram(self, pixbuf: GdkPixbuf.Pixbuf) -> None:
        """Draw a histogram representing <pixbuf> in the card."""
        histogram_pixbuf = histogram.draw_histogram(
            pixbuf, logarithmic=prefs['histogram logarithmic'])
        self._hist_image.set_paintable(
            image_tools.pixbuf_to_texture(histogram_pixbuf))

    def clear_histogram(self) -> None:
        """Clear the histogram in the card."""
        self._small = None
        self._hist_image.set_paintable(None)

    def _change_values(self, *args: object) -> None:
        if self._block:
            return

        self._enhancer.brightness = self._brightness_scale.get_value() + 1
        self._enhancer.contrast = self._contrast_scale.get_value() + 1
        self._enhancer.saturation = self._saturation_scale.get_value() + 1
        self._enhancer.sharpness = self._sharpness_scale.get_value() + 1
        self._enhancer.gamma = 2 ** self._gamma_scale.get_value()
        self._enhancer.autocontrast = self._autocontrast_button.get_active()
        self._contrast_scale.set_sensitive(
            not self._autocontrast_button.get_active())
        self._enhancer.invert_color = self._invert_color_button.get_active()
        # Ctrl+I toggles the inversion through an action with a state of
        # its own, the only enhancement that has one; left behind, that
        # state would make the next Ctrl+I set the colours to what they
        # already are.  The colours are already what the enhancer says,
        # so the state moves without running the action's own handler.
        self._window.actiongroup.get_action('invert_color').show_active(
            self._enhancer.invert_color)
        self._enhancer.signal_update()

    def _save(self, *args: object) -> None:
        """Keep the values for the books opened from now on, and for the
        next start."""
        self._change_values()
        prefs['brightness'] = self._enhancer.brightness
        prefs['contrast'] = self._enhancer.contrast
        prefs['saturation'] = self._enhancer.saturation
        prefs['sharpness'] = self._enhancer.sharpness
        prefs['gamma'] = self._enhancer.gamma
        prefs['auto contrast'] = self._enhancer.autocontrast
        prefs['invert color'] = self._enhancer.invert_color

    def _revert(self, *args: object) -> None:
        """Go back to the values last saved."""
        self._show_values(prefs['brightness'], prefs['contrast'],
                          prefs['saturation'], prefs['sharpness'],
                          prefs['auto contrast'], prefs['invert color'],
                          prefs['gamma'])

    def _reset(self, *args: object) -> None:
        """Take every enhancement off, without saving: "Revert" goes
        back to what was saved, which is not this once it has been."""
        self._show_values(1.0, 1.0, 1.0, 1.0, False, False, 1.0)

    def _show_values(self, brightness: float, contrast: float,
                     saturation: float, sharpness: float,
                     autocontrast: bool, invert_color: bool,
                     gamma: float) -> None:
        """Set the controls to these values, and the pages with them."""
        self._block = True
        self._gamma_scale.set_value(_gamma_position(gamma))
        self._brightness_scale.set_value(brightness - 1.0)
        self._contrast_scale.set_value(contrast - 1.0)
        self._saturation_scale.set_value(saturation - 1.0)
        self._sharpness_scale.set_value(sharpness - 1.0)
        self._autocontrast_button.set_active(autocontrast)
        self._invert_color_button.set_active(invert_color)
        self._block = False
        self._change_values()


def toggle(action: object, window: "main.MainWindow") -> None:
    """Enhance image, E: show the card over the pages, or hide it if it
    is shown, so that the key toggles it."""
    if window.panel_shown(EnhancePanel) is not None:
        window.hide_panel(EnhancePanel)
    else:
        window.show_panel(EnhancePanel)


# vim: expandtab:sw=4:ts=4
