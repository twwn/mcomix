"""Enhance image, a card over the pages, which draws a histogram of the
page shown."""

from unittest import mock

from PIL import Image
from gi.repository import Gdk, Graphene, Gtk

from . import MComixTest, descendants, key_typed, pump, wait_for
from .test_key_press import _Controller, bindings_recorded

from mcomix import enhance_panel
from mcomix import histogram
from mcomix import image_tools
from mcomix.preferences import prefs


class EnhancePanelTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.open_main_window_on_a_book()
        # The page itself, not only the list of pages: the card draws
        # no histogram for a page still being extracted, and a slow
        # runner reaches the tests before the extraction has finished.
        self.assertTrue(wait_for(
            self.window.imagehandler.page_is_available, seconds=20))
        pump()

    def tearDown(self):
        self._closed()
        self.close_main_window()
        super().tearDown()

    def _opened(self):
        """Show the card over the pages, and return it once shown."""
        panel = self.window.show_panel(enhance_panel.EnhancePanel)
        pump()
        return panel

    def _closed(self):
        self.window.hide_panel(enhance_panel.EnhancePanel)
        pump()

    def _toggled(self):
        self.window.actiongroup.get_action('enhance_image').activate()
        pump()
        return self.window.panel_shown(enhance_panel.EnhancePanel)

    def test_e_shows_the_card_over_the_pages_and_hides_it(self):
        panel = self._toggled()
        self.assertIsInstance(panel, enhance_panel.EnhancePanel)
        self.assertIsNone(self.window.covering_panel(),
                          'the card took the pages\' place')
        self.assertIs(panel._brightness_scale, self.window.get_focus())
        self.assertIsNone(self._toggled())

    def test_a_click_on_the_pages_gives_them_the_keyboard_back(self):
        panel = self._opened()
        self.assertTrue(self.window.panel_has_keyboard())
        click = mock.Mock()
        click.get_current_button.return_value = 1
        click.get_current_event_state.return_value = Gdk.ModifierType(0)
        self.window.event_handler.mouse_press_event(click, 1, 10.0, 10.0)
        self.assertFalse(self.window.panel_has_keyboard())
        self.assertTrue(panel.get_visible())

    def test_escape_in_the_card_closes_it(self):
        panel = self._opened()
        self.assertEqual(Gdk.EVENT_STOP, panel._key_pressed(
            None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))
        self.assertIsNone(self.window.panel_shown(enhance_panel.EnhancePanel))

    def test_escape_on_the_pages_closes_it_before_it_leaves_fullscreen(self):
        """Escape closed the card only while the keyboard was in it;
        after a click on the page it left fullscreen, or quit where it
        is bound to Quit, with the card still up."""
        self._opened()
        self.window.set_focus(None)
        executed = bindings_recorded(self, self.window)
        keycode, typed = key_typed(self.window, Gdk.KEY_Escape)
        self.window.event_handler.key_press_event(
            _Controller(), typed, keycode, Gdk.ModifierType(0))
        self.assertIsNone(self.window.panel_shown(enhance_panel.EnhancePanel))
        self.assertEqual([], executed)

    def test_the_page_keys_in_the_card_are_the_window_s(self):
        """The card puts the keyboard on a slider, and a slider takes
        Page Up and Down, Home and End itself: Page Down moved the
        brightness, and Home set it to the end that blacks out the page,
        where the manual promised the window's keys."""
        panel = self._opened()
        executed = bindings_recorded(self, self.window)
        brightness = panel._brightness_scale.get_value()
        self.assertEqual(Gtk.PropagationPhase.CAPTURE,
                         panel._keys.get_propagation_phase())
        for keyval in (Gdk.KEY_Page_Down, Gdk.KEY_Home):
            keycode, typed = key_typed(self.window, keyval)
            self.assertEqual(Gdk.EVENT_STOP, panel._key_pressed(
                _Controller(), typed, keycode, Gdk.ModifierType(0)))
        self.assertEqual([(Gdk.KEY_Page_Down, Gdk.ModifierType(0)),
                          (Gdk.KEY_Home, Gdk.ModifierType(0))], executed)
        self.assertEqual(brightness, panel._brightness_scale.get_value())

    def test_a_slider_keeps_only_its_arrows(self):
        """The zoom keys, CTRL+Right and Space moved the slider or did
        nothing, where the manual promises the window's keys."""
        panel = self._opened()
        self.assertIs(panel._brightness_scale, self.window.get_focus())
        executed = bindings_recorded(self, self.window)
        brightness = panel._brightness_scale.get_value()
        control = Gdk.ModifierType.CONTROL_MASK
        pressed = [(Gdk.KEY_plus, Gdk.ModifierType(0)),
                   (Gdk.KEY_KP_Subtract, Gdk.ModifierType(0)),
                   (Gdk.KEY_minus, control),
                   (Gdk.KEY_Right, control),
                   (Gdk.KEY_space, Gdk.ModifierType(0))]
        for keyval, state in pressed:
            keycode, typed = key_typed(self.window, keyval, state)
            with self.subTest(Gdk.keyval_name(keyval)):
                self.assertEqual(Gdk.EVENT_STOP, panel._key_pressed(
                    _Controller(), typed, keycode, state))
        self.assertEqual(len(pressed), len(executed))
        self.assertEqual(brightness, panel._brightness_scale.get_value())
        for keyval in (Gdk.KEY_Left, Gdk.KEY_Down, Gdk.KEY_Tab):
            keycode, typed = key_typed(self.window, keyval)
            with self.subTest(Gdk.keyval_name(keyval)):
                self.assertEqual(Gdk.EVENT_PROPAGATE, panel._key_pressed(
                    _Controller(), typed, keycode, Gdk.ModifierType(0)))

    def test_space_is_left_to_a_button_in_the_card(self):
        panel = self._opened()
        button = next(widget for widget in descendants(panel)
                      if isinstance(widget, Gtk.CheckButton))
        self.assertTrue(button.grab_focus())
        keycode, typed = key_typed(self.window, Gdk.KEY_space)
        self.assertEqual(Gdk.EVENT_PROPAGATE, panel._key_pressed(
            _Controller(), typed, keycode, Gdk.ModifierType(0)))

    def test_the_card_goes_under_the_archive_editor(self):
        panel = self._opened()
        self.window.show_editor()
        pump()
        self.assertFalse(panel.get_visible())
        self.assertFalse(self.window.actiongroup.get_action(
            'enhance_image').get_sensitive())
        self.window.hide_editor()

    def _histograms_drawn_turning_a_page(self):
        with mock.patch.object(histogram, 'draw_histogram',
                               wraps=histogram.draw_histogram) as drawn:
            self.turn_page()
        return drawn.call_count

    def test_the_card_shown_or_hidden_shows_no_scrollbars(self):
        """Showing or hiding the card put up both scrollbars, for a page
        that fits, until the pages were drawn again for the room they
        had lost: bars flashed along the bottom and the end of the
        pages."""
        prefs['show scrollbar'] = True
        self.window.draw_image()
        pump()
        scrollbars = self.window._scroll
        self.assertEqual([False, False],
                         [bar.get_visible() for bar in scrollbars])
        self.window.show_panel(enhance_panel.EnhancePanel)
        self.assertEqual([False, False],
                         [bar.get_visible() for bar in scrollbars])
        pump()
        self.window.hide_panel(enhance_panel.EnhancePanel)
        self.assertEqual([False, False],
                         [bar.get_visible() for bar in scrollbars])

    def _bounds(self, panel):
        """Where the card lies over the pages: its x, y, width and
        height, once laid out where its margins put it."""
        pages = panel.get_parent()

        def placed():
            found, point = panel.compute_point(pages, Graphene.Point())
            return (found and panel.get_width() > 0
                    and round(point.x) + panel.get_width()
                    + panel.get_margin_end() == pages.get_width()
                    and round(point.y) == panel.get_margin_top())

        self.assertTrue(wait_for(placed))
        found, bounds = panel.compute_bounds(pages)
        return (round(bounds.get_x()), round(bounds.get_y()),
                round(bounds.get_width()), round(bounds.get_height()))

    def _drag(self, panel, dx, dy):
        """Drag the card by its title row, as far as <dx> and <dy>."""
        drag, = (controller for controller
                 in panel._title_row.observe_controllers()
                 if isinstance(controller, Gtk.GestureDrag))
        drag.emit('drag-begin', 10.0, 10.0)
        drag.emit('drag-update', float(dx), float(dy))

    def test_the_card_opens_in_the_top_end_corner(self):
        """The corner where adjustments stand, the start one being the
        thumbnails' side."""
        panel = self._opened()
        x, y, width, height = self._bounds(panel)
        margin = enhance_panel.EnhancePanel._MARGIN
        self.assertEqual(panel.get_parent().get_width() - margin, x + width)
        self.assertEqual(margin, y)

    def test_the_title_row_drags_the_card_and_keeps_it_on_the_pages(self):
        panel = self._opened()
        x, y, width, height = self._bounds(panel)
        self._drag(panel, -100, 0)
        self.assertEqual((x - 100, y), self._bounds(panel)[:2])
        # Down as far as the card keeps the height of its controls: in
        # pages that leave it the step, the whole step.
        tall = panel._frame.get_preferred_size()[1].height
        with mock.patch.object(self.window.page_area, 'get_height',
                               return_value=tall + 2 * y + 50):
            self._drag(panel, 0, 50)
            self.assertEqual(y + 50, panel.get_margin_top())
        self._drag(panel, -100000, 100000)
        margin = enhance_panel.EnhancePanel._MARGIN
        moved = self._bounds(panel)
        self.assertEqual(margin, moved[0])
        self.assertLessEqual(moved[1] + moved[3],
                             panel.get_parent().get_height() - margin)

    def test_the_card_keeps_up_with_the_pointer_while_it_moves(self):
        """The drag measures the pointer against the title row, which
        moves with the card: after the card has gone 40 px, a pointer
        40 px further on is 40 px from where it began in the row, and
        the card has to go to 80, not stay at 40.  Over a real drag it
        went half as far as the pointer, by jerks."""
        panel = self._opened()
        x, y, width, height = self._bounds(panel)
        drag, = (controller for controller
                 in panel._title_row.observe_controllers()
                 if isinstance(controller, Gtk.GestureDrag))
        drag.emit('drag-begin', 10.0, 10.0)
        drag.emit('drag-update', -40.0, 0.0)
        self.assertTrue(wait_for(lambda: self._bounds(panel)[0] == x - 40))
        drag.emit('drag-update', -40.0, 0.0)
        self.assertTrue(wait_for(lambda: self._bounds(panel)[0] == x - 80),
                        self._bounds(panel))

    def test_the_buttons_stay_in_sight_in_short_pages(self):
        """Reset, Revert and Save came last in the controls that scroll,
        so in a window under about 760 px tall they were the first to
        leave sight, and at 1024 x 600 Gamma went with them.  They are
        below the scrolled controls, as the title is above them."""
        panel = self._opened()
        # The pages of the test's window are shorter than the card.
        self._bounds(panel)
        frame = panel._frame
        scrolled, = [widget for widget in descendants(frame)
                     if isinstance(widget, Gtk.ScrolledWindow)]
        adjustment = scrolled.get_vadjustment()
        self.assertGreater(adjustment.get_upper(),
                           adjustment.get_page_size(), 'nothing scrolls')
        buttons = [widget for widget in descendants(frame)
                   if isinstance(widget, Gtk.Button)
                   and widget.get_label() in ('R_eset', '_Revert', '_Save')]
        self.assertEqual(3, len(buttons))
        for button in buttons:
            with self.subTest(button.get_label()):
                found, bounds = button.compute_bounds(frame)
                self.assertTrue(found)
                self.assertLessEqual(bounds.get_y() + bounds.get_height(),
                                     frame.get_height())
                self.assertFalse(button.is_ancestor(scrolled))

    def test_the_card_opens_again_where_it_was_left(self):
        panel = self._opened()
        self._drag(panel, -100, 50)
        left = self._bounds(panel)
        self._closed()
        self.assertEqual(left, self._bounds(self._opened()))

    def test_the_card_stays_on_pages_made_smaller(self):
        panel = self._opened()
        self._drag(panel, -100000, 0)
        width = self.window.page_area.get_width() - 200
        with mock.patch.object(self.window.page_area, 'get_width',
                               return_value=width):
            self.window.page_area.emit('resized')
            self.assertEqual(width - enhance_panel.EnhancePanel._MARGIN,
                             panel.get_margin_end()
                             + panel.get_preferred_size()[1].width
                             - panel.get_margin_end())

    def test_in_fullscreen_the_card_keeps_out_of_the_leave_button(self):
        """Its own close button would lie under the button that leaves
        fullscreen."""
        panel = self._opened()
        button_width, button_height = \
            self.window.leave_fullscreen_button.corner()
        self.assertGreater(button_height, 0)
        with mock.patch.object(self.window, 'is_fullscreen',
                               return_value=True):
            self.window.page_area.emit('resized')
            margin = enhance_panel.EnhancePanel._MARGIN
            self.assertEqual(button_height + margin, panel.get_margin_top())
            # Away from the button, it may go up to the top.
            self._drag(panel, -button_width, -1000)
            self.assertEqual(margin, panel.get_margin_top())

    def test_a_panel_in_the_pages_place_takes_their_scrollbars(self):
        """The book's scrollbars stood beside the library or the archive
        editor in the pages' place, scrolling pages not shown; they
        come back with the pages."""
        prefs['show scrollbar'] = True
        self.open_zoomed_in()
        scrollbars = self.window._scroll
        self.assertTrue(wait_for(lambda: all(
            bar.get_visible() for bar in scrollbars)))
        self.window.show_editor()
        self.assertTrue(wait_for(lambda: not any(
            bar.get_visible() for bar in scrollbars)))
        pump()
        self.assertEqual([False, False],
                         [bar.get_visible() for bar in scrollbars])
        self.window.hide_editor()
        self.assertTrue(wait_for(lambda: all(
            bar.get_visible() for bar in scrollbars)))

    def test_an_open_card_draws_the_page_turned_to(self):
        self._opened()
        self.assertEqual(1, self._histograms_drawn_turning_a_page())

    def test_the_histogram_is_not_enlarged_with_the_card(self):
        self.assertEqual(Gtk.ContentFit.SCALE_DOWN,
                         self._opened()._hist_image.get_content_fit())

    def test_a_closed_card_draws_nothing_for_a_page_turned_to(self):
        """The dialog it was, closed with OK, was destroyed but stayed
        listening, and drew a histogram for every page turned for the rest
        of the session: one more for each time it had been opened."""
        for _time in range(2):
            self._opened()
            self._closed()
        self.assertEqual(0, self._histograms_drawn_turning_a_page())

        self._opened()
        self.assertEqual(1, self._histograms_drawn_turning_a_page())

    def test_ctrl_i_with_the_card_open_is_not_undone_by_a_slider(self):
        """Ctrl+I inverts the colours through an action of its own; the
        checkbox did not follow it, and the next move of any slider set
        the colours back from the checkbox."""
        dialog = self._opened()
        self.window.actiongroup.get_action('invert_color').activate()
        pump()
        self.assertTrue(self.window.enhancer.invert_color)
        self.assertTrue(dialog._invert_color_button.get_active())
        dialog._brightness_scale.set_value(0.5)
        pump()
        self.assertTrue(self.window.enhancer.invert_color)

    def test_the_card_follows_the_enhancer_only_while_it_is_shown(self):
        """And shows what was set meanwhile once it is shown again."""
        dialog = self._opened()
        self._closed()
        self.window.actiongroup.get_action('invert_color').activate()
        pump()
        self.assertFalse(dialog._invert_color_button.get_active())
        self._opened()
        self.assertTrue(dialog._invert_color_button.get_active())


    def test_ctrl_i_keeps_the_inversion_only_as_the_checkbox_does(self):
        """Ctrl+I saved the inversion for the next start at once, where
        the card's checkbox, like every other enhancement, is kept only
        by the card's Save; and Revert could not take it back."""
        self.assertFalse(prefs['invert color'])
        self.window.actiongroup.get_action('invert_color').activate()
        pump()
        self.assertTrue(self.window.enhancer.invert_color)
        self.assertFalse(prefs['invert color'])
        card = self._opened()
        card._revert()
        pump()
        self.assertFalse(self.window.enhancer.invert_color)
        self.window.actiongroup.get_action('invert_color').activate()
        pump()
        card._save()
        self.assertTrue(prefs['invert color'])

    def test_ticking_invert_in_the_card_lets_ctrl_i_take_it_off(self):
        """The checkbox inverted the colours and left Ctrl+I's action
        off, so the next Ctrl+I turned it on over colours that were
        inverted already, and nothing changed on screen."""
        self._opened()._invert_color_button.set_active(True)
        pump()
        self.assertTrue(self.window.enhancer.invert_color)
        self.window.actiongroup.get_action('invert_color').activate()
        pump()
        self.assertFalse(self.window.enhancer.invert_color)

    def test_save_keeps_the_values_for_the_next_start(self):
        dialog = self._opened()
        dialog._brightness_scale.set_value(0.5)
        dialog._invert_color_button.set_active(True)
        pump()
        self.assertEqual(1.0, prefs['brightness'])
        dialog._save()
        pump()
        self.assertEqual(1.5, prefs['brightness'])
        self.assertTrue(prefs['invert color'])
        self.assertTrue(
            self.window.actiongroup.get_action('invert_color').get_active())

    def test_each_control_sets_its_enhancement_and_save_keeps_it(self):
        dialog = self._opened()
        enhancer = self.window.enhancer
        dialog._autocontrast_button.set_active(True)
        pump()
        # Ticked alone, without a slider moving after it.
        self.assertTrue(enhancer.autocontrast)
        # Automatic contrast leaves the contrast slider nothing to do.
        self.assertFalse(dialog._contrast_scale.get_sensitive())
        dialog._contrast_scale.set_value(0.25)
        dialog._saturation_scale.set_value(-0.5)
        dialog._sharpness_scale.set_value(0.75)
        pump()
        self.assertEqual((1.25, 0.5, 1.75), (
            enhancer.contrast, enhancer.saturation, enhancer.sharpness))
        dialog._save()
        pump()
        self.assertEqual((1.25, 0.5, 1.75, True), (
            prefs['contrast'], prefs['saturation'], prefs['sharpness'],
            prefs['auto contrast']))
        dialog._autocontrast_button.set_active(False)
        pump()
        self.assertTrue(dialog._contrast_scale.get_sensitive())

    def test_the_card_opens_at_the_enhancements_in_force(self):
        """The sliders show what the page is drawn with, and moving one
        leaves the others' enhancements as they were."""
        enhancer = self.window.enhancer
        (enhancer.brightness, enhancer.contrast, enhancer.saturation,
         enhancer.sharpness, enhancer.gamma) = (1.5, 1.25, 0.5, 1.75, 2.0)
        enhancer.autocontrast = enhancer.invert_color = True
        dialog = self._opened()
        self.assertEqual((0.5, 0.25, -0.5, 0.75, 1.0), tuple(
            scale.get_value() for scale in (
                dialog._brightness_scale, dialog._contrast_scale,
                dialog._saturation_scale, dialog._sharpness_scale,
                dialog._gamma_scale)))
        self.assertTrue(dialog._autocontrast_button.get_active())
        self.assertTrue(dialog._invert_color_button.get_active())
        self.assertFalse(dialog._contrast_scale.get_sensitive())
        dialog._saturation_scale.set_value(0.0)
        pump()
        self.assertEqual((1.5, 1.25, 1.0, 1.75, 2.0, True, True), (
            enhancer.brightness, enhancer.contrast, enhancer.saturation,
            enhancer.sharpness, enhancer.gamma, enhancer.autocontrast,
            enhancer.invert_color))

    def test_the_gamma_slider_sets_a_ratio_either_side_of_one(self):
        """The slider runs -1 to 1, as the others do; gamma is 2 to that
        power, so that halving and doubling lie as far from 1."""
        dialog = self._opened()
        for position, gamma in ((1.0, 2.0), (-1.0, 0.5), (0.0, 1.0)):
            dialog._gamma_scale.set_value(position)
            pump()
            self.assertEqual(gamma, self.window.enhancer.gamma)
        dialog._gamma_scale.set_value(1.0)
        dialog._save()
        pump()
        self.assertEqual(2.0, prefs['gamma'])

    def test_revert_goes_back_to_the_values_last_saved(self):
        dialog = self._opened()
        dialog._brightness_scale.set_value(0.5)
        dialog._save()
        dialog._brightness_scale.set_value(-0.5)
        dialog._invert_color_button.set_active(True)
        pump()
        self.assertEqual(0.5, self.window.enhancer.brightness)
        dialog._revert()
        pump()
        self.assertEqual(1.5, self.window.enhancer.brightness)
        self.assertEqual(0.5, dialog._brightness_scale.get_value())
        self.assertFalse(self.window.enhancer.invert_color)
        self.assertFalse(
            self.window.actiongroup.get_action('invert_color').get_active())

    def test_reset_takes_every_enhancement_off_and_saves_nothing(self):
        """"Revert" said it reset to the defaults, and went back to the
        saved values: once a set had been saved, nothing in the dialog
        showed the pages as they are (upstream bug 70)."""
        dialog = self._opened()
        dialog._brightness_scale.set_value(0.5)
        dialog._autocontrast_button.set_active(True)
        dialog._gamma_scale.set_value(-1.0)
        dialog._save()
        dialog._invert_color_button.set_active(True)
        pump()
        reset, = [button for button in descendants(dialog)
                  if isinstance(button, Gtk.Button)
                  and button.get_label() == 'R_eset']
        reset.emit('clicked')
        pump()
        enhancer = self.window.enhancer
        self.assertEqual((1.0, 1.0, 1.0, 1.0, False, False, 1.0),
                         (enhancer.brightness, enhancer.contrast,
                          enhancer.saturation, enhancer.sharpness,
                          enhancer.autocontrast, enhancer.invert_color,
                          enhancer.gamma))
        self.assertEqual(0.0, dialog._gamma_scale.get_value())
        self.assertEqual(0.0, dialog._brightness_scale.get_value())
        self.assertFalse(dialog._autocontrast_button.get_active())
        self.assertFalse(
            self.window.actiongroup.get_action('invert_color').get_active())
        self.assertEqual(1.5, prefs['brightness'])
        self.assertTrue(prefs['auto contrast'])


    def _drawn(self, change):
        panel = self._opened()
        with mock.patch.object(histogram, 'draw_histogram',
                               wraps=histogram.draw_histogram) as drawn:
            change(panel)
            pump()
        return drawn

    def test_the_page_is_cut_down_once_for_all_steps_of_a_slider(self):
        """Each step scaled the whole page down again for the histogram,
        a third of what the step took on a large page."""
        panel = self._opened()
        with mock.patch.object(
                enhance_panel.image_tools, 'fit_in_rectangle',
                wraps=image_tools.fit_in_rectangle) as fitted:
            def cut_down():
                """Which pages were cut down for the histogram since."""
                pages = [call.args[0] for call in fitted.call_args_list
                         if call.args[1:] == (512, 512)]
                fitted.reset_mock()
                return pages

            for value in (0.1, 0.2, 0.3):
                panel._brightness_scale.set_value(value)
            self.assertEqual([], cut_down())
            self.window.set_page(2)
            pump()
            self.assertEqual(self.window.imagehandler.get_pixbufs(1),
                             cut_down())
        self._closed()
        self.assertIsNone(panel._small, 'a hidden card holds a page')

    def test_moving_a_slider_draws_the_page_as_enhanced(self):
        drawn = self._drawn(
            lambda dialog: dialog._invert_color_button.set_active(True))
        self.assertEqual(1, drawn.call_count)
        shown = image_tools.pixbuf_to_pil(drawn.call_args.args[0])
        page = image_tools.pixbuf_to_pil(image_tools.fit_in_rectangle(
            self.window.imagehandler.get_pixbufs(1)[0], 512, 512))
        # Inverted, each colour's count moves to the other end.
        counts = page.convert('RGB').histogram()
        inverted = [count for band in range(3)
                    for count in reversed(counts[band * 256:(band + 1) * 256])]
        self.assertNotEqual(counts, inverted)
        self.assertEqual(inverted, shown.convert('RGB').histogram())

    def test_the_logarithmic_scale_is_kept_and_drawn(self):
        prefs['histogram logarithmic'] = False
        drawn = self._drawn(
            lambda dialog: dialog._logarithmic_button.set_active(True))
        self.assertTrue(prefs['histogram logarithmic'])
        self.assertEqual(1, drawn.call_count)
        self.assertTrue(drawn.call_args.kwargs['logarithmic'])

class LogarithmicHistogramTest(MComixTest):

    def test_a_colour_few_pixels_have_still_shows(self):
        im = Image.new('RGB', (100, 100), (255, 255, 255))
        im.putpixel((0, 0), (0, 0, 0))
        pixbuf = image_tools.pil_to_pixbuf(im)

        def column_of_black(logarithmic):
            drawn = image_tools.pixbuf_to_pil(
                histogram.draw_histogram(pixbuf, logarithmic=logarithmic))
            # The bar for 0 is the histogram's first column inside its
            # two-pixel frame; count what was drawn above the floor.
            return sum(1 for y in range(drawn.height)
                       if drawn.getpixel((3, y)) not in ((30, 30, 30),
                                                         (80, 80, 80),
                                                         (0, 0, 0)))

        self.assertEqual(0, column_of_black(False))
        self.assertGreater(column_of_black(True), 5)

# vim: expandtab:sw=4:ts=4
