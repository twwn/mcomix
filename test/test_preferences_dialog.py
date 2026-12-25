"""The preferences dialog, and the state its controls come up in.

A pair of radio buttons stands for one either/or preference. Two of them
were given a preference each instead, and the one the first button was
given is not a preference at all: nothing reads it, and reading the
preferences file drops what it does not know, so whatever the button
said went out with the wash.
"""

import contextlib
import os
import shutil
import unittest.mock

from gi.repository import GdkPixbuf, Gtk

from . import (MainWindowOpenTest, NORMAL_ZIP, children, descendants,
               file_dialog_standing, library_refusing_writes, prompts_over,
               pump, visible_prompts)

from mcomix import constants
from mcomix import file_handler
from mcomix import i18n
from mcomix import keybindings
from mcomix import message_dialog
from mcomix import osd
from mcomix import preferences_dialog
from mcomix import theme
from mcomix import image_tools
from mcomix.dialog import Response
from mcomix.preferences import prefs
from mcomix.library import pixbuf_cache


class PreferencesDialogTest(MainWindowOpenTest):

    def tearDown(self):
        if self.dialog is not None:
            self.dialog.destroy()
        super().tearDown()

    dialog = None

    def _open(self):
        self.dialog = preferences_dialog._PreferencesDialog(self.window)
        pump()
        return self.dialog

    def test_a_tab_keeps_its_sections_together_at_the_top(self):
        """A row that asked for the slack spread the shorter tabs' sections
        out over the height the longest tab gave the dialog, with a gap
        of a hundred pixels and more between one section and the next."""
        dialog = self._open()
        notebook = dialog.notebook
        tabs = [notebook.get_nth_page(n).get_child()
                for n in range(notebook.get_n_pages())
                if notebook.get_nth_page(n) is not dialog.shortcuts]
        self.assertEqual(5, len(tabs))
        spread = [type(tab).__name__ for tab in tabs
                  if tab.compute_expand(Gtk.Orientation.VERTICAL)]
        self.assertEqual([], spread)

    def _labelled(self, text):
        """The label or check button of the open dialog reading <text>."""
        for widget in descendants(self.dialog):
            if isinstance(widget, (Gtk.Label, Gtk.CheckButton)) \
                    and widget.get_label() == text:
                return widget
        self.fail('nothing reads %r' % text)

    def test_a_label_beside_a_control_names_it(self):
        """add_row() tied no label to its control: Preferences' spinners,
        dropdowns, entries and colour buttons had no name for a screen
        reader, and a click on the label did nothing."""
        dialog = self._open()
        tied = []
        for widget in descendants(dialog):
            row = widget.get_parent()
            if not isinstance(widget, Gtk.Label) or row is None \
                    or row.get_next_sibling() is None \
                    or row.get_valign() != Gtk.Align.CENTER \
                    or widget.get_use_markup():
                # A section's heading is no control's.
                continue
            control = widget.get_mnemonic_widget()
            self.assertIsNotNone(control, widget.get_label())
            self.assertNotIsInstance(control, Gtk.Box, widget.get_label())
            self.assertTrue(Gtk.test_accessible_has_relation(
                control, Gtk.AccessibleRelation.LABELLED_BY),
                widget.get_label())
            tied.append(control)
        self.assertGreater(len(tied), 20)
        for kind in (Gtk.SpinButton, Gtk.DropDown, Gtk.Entry):
            self.assertTrue(any(isinstance(control, kind)
                                for control in tied), kind)

    def test_a_preference_that_does_nothing_is_greyed(self):
        """Steps past the edge with no turning at the edge, click zones
        with no turning by click, a rendering intent with no profile, a
        clock with no page number, a background colour while the colour
        is picked from the page: each stood ready to be set, and setting
        it did nothing."""
        prefs['flip with wheel'] = False
        prefs['flip with click'] = True
        prefs['screen profile'] = ''
        prefs['page counter'] = osd.PageCounter.NEVER
        prefs['smart bg'] = True
        prefs['smart thumb bg'] = False
        self._open()
        wheel = self._labelled('Turn the page when scrolling past its edge')
        click = self._labelled('Flip pages with a left click')
        steps = self._labelled('Steps past the edge before the page turns:')
        fits = self._labelled('Count the steps also when the page fits')
        zones = self._labelled('Where a click lands:')
        intent = self._labelled('Rendering intent:')
        clock = self._labelled('Show the time beside the page number')
        fixed = self._labelled('Use this color as background:')
        colours = [widget for widget in descendants(self.dialog)
                   if isinstance(widget, Gtk.ColorDialogButton)]
        self.assertEqual([False, False, True, False, False],
                         [widget.get_sensitive() for widget in
                          (steps, fits, zones, intent, clock)])
        self.assertEqual([False, True],
                         [button.get_sensitive() for button in colours])
        wheel.set_active(True)
        click.set_active(False)
        fixed.set_active(True)
        self.assertEqual([True, True, False],
                         [widget.get_sensitive() for widget in
                          (steps, fits, zones)])
        self.assertTrue(colours[0].get_sensitive())
        profile, = [widget for widget in descendants(self.dialog)
                    if isinstance(widget, Gtk.Entry)
                    and (widget.get_tooltip_text() or '').startswith(
                        'The ICC profile')]
        profile.set_text('/screen.icc')
        self.assertTrue(intent.get_sensitive())
        counter, = [widget for widget in descendants(self.dialog)
                    if isinstance(widget, Gtk.DropDown)
                    and (widget.get_tooltip_text() or '').startswith(
                        'The pages on screen')]
        counter.set_value(osd.PageCounter.ALWAYS)
        self.assertTrue(clock.get_sensitive())

    def test_added_books_are_shrunk_only_where_they_are_made_smaller(self):
        self._open()
        added = self._labelled(
            'Make books smaller when they are added to the library')
        shrink = self._labelled(
            'Shrink the oversized pages of those books too')
        self.assertFalse(added.get_active() or shrink.get_active())
        self.assertFalse(shrink.get_sensitive())
        added.set_active(True)
        self.assertTrue(shrink.get_sensitive())

    def _entry(self, tooltip):
        """The entry of the open dialog whose tooltip starts <tooltip>."""
        entry, = [widget for widget in descendants(self.dialog)
                  if isinstance(widget, Gtk.Entry)
                  and (widget.get_tooltip_text() or '').startswith(tooltip)]
        return entry

    def test_a_path_is_chosen_in_a_dialog_and_one_typed_wrong_is_said(self):
        """The screen's colour profile and the unpack folder were bare
        entries: a path had to be typed, "~" was taken literally, and
        one typed wrong was only written to the log."""
        home = os.path.expanduser('~')
        with open(os.path.join(home, 'screen.icc'), 'wb'):
            pass
        os.mkdir(os.path.join(home, 'ram'))
        self._open()
        where = Gtk.EntryIconPosition.SECONDARY
        for tooltip, kind, wrong, right, preference in (
                ('The ICC profile', 'open', '~/gone.icc', '~/screen.icc',
                 'screen profile'),
                ('The folder archives', 'folder', '~/gone', '~/ram',
                 'unpack folder')):
            with self.subTest(preference=preference):
                entry = self._entry(tooltip)
                self.assertIsNone(entry.get_icon_name(where))
                entry.set_text(wrong)
                entry.emit('activate')
                self.assertEqual(wrong, prefs[preference])
                self.assertEqual('dialog-warning-symbolic',
                                 entry.get_icon_name(where))
                self.assertTrue(entry.get_icon_tooltip_text(where))
                entry.set_text(right)
                entry.emit('activate')
                self.assertIsNone(entry.get_icon_name(where))
                chooser = entry.get_next_sibling()
                chooser.emit('clicked')
                asked = file_dialog_standing()
                self.assertEqual(kind, asked.kind)
                # A profile's folder; a folder itself.
                self.assertEqual(home if kind == 'open'
                                 else os.path.join(home, 'ram'),
                                 asked.folder)
                self.assertEqual(['Color profiles'] if kind == 'open'
                                 else [], [each.get_name()
                                           for each in asked.filters])
                chosen = os.path.join(home, os.path.basename(right))
                asked.files_chosen([chosen])
                self.assertEqual(chosen, entry.get_text())
                self.assertEqual(chosen, prefs[preference])
        prefs['unpack folder'] = '~/ram'
        self.assertEqual(os.path.join(home, 'ram'),
                         os.path.normpath(file_handler.unpack_folder()))

    def test_forgetting_what_was_read_is_not_what_enter_answers(self):
        """Turning off "Remember recently opened files" offers to delete
        the Recent menu and every last read page.  Yes was the button
        Enter pressed: the one answer that loses something was the one a
        reader gave by pressing Enter."""
        dialog = self._open()
        asked = []
        with unittest.mock.patch.object(
                message_dialog.MessageDialog, 'run_async',
                lambda question, _answered: asked.append(question)), \
             unittest.mock.patch.object(self.window.uimanager.recent,
                                        'count', return_value=1):
            dialog._store_recent_changed(False)
        question, = asked
        try:
            keep = question.get_widget_for_response(Response.NO)
            delete = question.get_widget_for_response(Response.YES)
            self.assertIs(keep, question.get_default_widget())
            self.assertTrue(delete.has_css_class('destructive-action'))
            self.assertEqual(['_Keep them', '_Delete'],
                             [keep.get_label(), delete.get_label()])
        finally:
            question.destroy()

    def test_the_fit_size_rows_name_their_unit_and_say_what_they_do(self):
        """The four rows read "Fixed width for wide pages:" and the like,
        with no unit and no tooltip, under a heading the View menu did
        not use for the mode."""
        made = {}
        original = preferences_dialog._PreferencesDialog._create_pref_spinner

        def record(dialog, prefkey, *args):
            made[prefkey] = original(dialog, prefkey, *args)
            return made[prefkey]

        with unittest.mock.patch.object(preferences_dialog._PreferencesDialog,
                                        '_create_pref_spinner', record):
            self._open()
        labels = {label.get_mnemonic_widget(): label.get_label()
                  for label in descendants(self.dialog)
                  if isinstance(label, Gtk.Label)}
        for preference in ('fit to size width wide', 'fit to size height wide',
                           'fit to size width other',
                           'fit to size height other'):
            with self.subTest(preference=preference):
                spinner = made[preference]
                self.assertIn('(in pixels)', labels[spinner])
                self.assertTrue(spinner.get_tooltip_text())
        self.assertIn('Fit size mode', [label.get_label() for label in
                                        descendants(self.dialog)
                                        if isinstance(label, Gtk.Label)])

    def test_no_limit_is_shown_as_a_word_and_kept_past_the_focus(self):
        """0 threads is one per processor and -1 pages the whole book,
        which only the tooltips said: the spinners now say "Auto" and
        "All".  GTK reads a word as 0, so leaving the field set the
        cache to 0 pages, until it was told to keep the value."""
        made = {}
        original = preferences_dialog._PreferencesDialog._create_pref_spinner

        def record(dialog, prefkey, *args):
            made[prefkey] = original(dialog, prefkey, *args)
            return made[prefkey]

        prefs['max pages to cache'] = -1
        prefs['max threads'] = 0
        with unittest.mock.patch.object(preferences_dialog._PreferencesDialog,
                                        '_create_pref_spinner', record):
            self._open()
        pump()
        for preference, word in (('max extract threads', 'Auto'),
                                 ('max threads', 'Auto'),
                                 ('max pages to cache', 'All')):
            with self.subTest(preference=preference):
                spinner = made[preference]
                self.assertEqual(word, spinner.get_text())
                kept = prefs[preference]
                spinner.update()
                pump()
                self.assertEqual(kept, prefs[preference])
                self.assertEqual(word, spinner.get_text())
        cache = made['max pages to cache']
        cache.set_value(12)
        self.assertEqual('12', cache.get_text())
        cache.set_value(-1)
        self.assertEqual('All', cache.get_text())

    def test_the_gap_between_two_pages_goes_up_to_the_largest_gap(self):
        """The spinner stopped at 2 pixels, too narrow a gutter to see."""
        bounds = {}
        original = preferences_dialog._PreferencesDialog._create_pref_spinner

        def record(dialog, prefkey, scale, lower, upper, *rest):
            bounds[prefkey] = (lower, upper)
            return original(dialog, prefkey, scale, lower, upper, *rest)

        with unittest.mock.patch.object(
                preferences_dialog._PreferencesDialog,
                '_create_pref_spinner', record):
            self._open()
        self.assertEqual((0, preferences_dialog.LARGEST_PAGE_GAP),
                         bounds['space between two pages'])
        self.assertEqual(100, preferences_dialog.LARGEST_PAGE_GAP)

    def _typed_and_closed(self, factory, make, typed, response):
        """Type <typed> into the field <factory> makes, as a reader does,
        without Enter or Tab, and answer the dialog with <response>."""
        made = []
        original = getattr(preferences_dialog._PreferencesDialog, factory)

        def record(dialog, *args):
            field = original(dialog, *args)
            if make(args):
                made.append(field)
            return field

        with unittest.mock.patch.object(
                preferences_dialog._PreferencesDialog, factory, record):
            dialog = self._open()
        field, = made
        notebook = dialog.notebook
        for number in range(notebook.get_n_pages()):
            if field.is_ancestor(notebook.get_nth_page(number)):
                notebook.set_current_page(number)
        pump()
        field.grab_focus()
        field.set_text(typed)
        pump()
        dialog.response(response)
        pump()

    def test_a_number_typed_and_left_is_kept_when_the_dialog_closes(self):
        """A spinner takes a typed number in when it loses the focus,
        and closing the window took the focus from nothing."""
        for response in (Response.CLOSE, Response.DELETE_EVENT):
            with self.subTest(response=response):
                prefs['thumbnail size'] = 80
                self._typed_and_closed(
                    '_create_pref_spinner',
                    lambda args: args[0] == 'thumbnail size', '123',
                    response)
                self.assertEqual(123, prefs['thumbnail size'])
                self.dialog.destroy()

    def test_a_folder_typed_and_left_is_kept_when_the_dialog_closes(self):
        prefs['unpack folder'] = ''
        folder = os.path.join(self.tmp_dir, 'unpacked')
        self._typed_and_closed('_create_unpack_folder_entry',
                               lambda args: True, folder, Response.CLOSE)
        self.assertEqual(folder, prefs['unpack folder'])

    def _background_buttons(self):
        """The two buttons of the Background section, in the order they
        are shown: the fixed colour, then the one off the page."""
        found = [widget for widget
                 in descendants(self.dialog.notebook.get_nth_page(0))
                 if isinstance(widget, Gtk.CheckButton)]
        fixed = [button for button in found
                 if button.get_label() == 'Use this color as background:']
        dynamic = [button for button in found
                   if button.get_label() == 'Use dynamic background color']
        self.assertTrue(fixed and dynamic, 'the pair was not built')
        return fixed[0], dynamic[0]

    # -- What the pair shows ----------------------------------------------

    def test_a_spinner_stores_its_value_in_the_unit_of_the_preference(self):
        """Four spinners show another unit than the preference is kept
        in: the slideshow delay and the pointer's in seconds for
        milliseconds, the smart
        scroll step in per cent for a fraction, and the lens
        magnification with a decimal place.  Everything else is a whole
        number of pixels or pages.  The spinners are the dialog's own,
        which are told the unit where they are made."""
        made = {}
        original = preferences_dialog._PreferencesDialog._create_pref_spinner

        def record(dialog, prefkey, *args):
            made[prefkey] = original(dialog, prefkey, *args)
            return made[prefkey]

        with unittest.mock.patch.object(preferences_dialog._PreferencesDialog,
                                        '_create_pref_spinner', record):
            self._open()
        for preference, shown, stored in (
                ('slideshow delay', 2.5, 2500),
                ('pointer hide delay', 0.5, 500),
                ('smart scroll percentage', 40, 0.4),
                # Not 0.35000000000000003, which 35 * 0.01 comes to.
                ('smart scroll percentage', 35, 0.35),
                ('lens magnification', 2.5, 2.5),
                ('thumbnail size', 120, 120),
                ('max pages to cache', -1, -1)):
            made[preference].set_value(shown)
            self.assertEqual(prefs[preference], stored, preference)
            self.assertIs(type(prefs[preference]), type(stored), preference)

    def test_turning_pages_by_their_metadata_turns_the_thumbnails_too(self):
        """The sidebar's thumbnails are turned as the pages are, so
        changing the preference has to make them again, not only
        redraw the page."""
        dialog = self._open()
        button = Gtk.CheckButton(active=not prefs['auto rotate from exif'])
        with unittest.mock.patch.object(self.window.thumbnailsidebar,
                                        'resize') as remade:
            dialog._check_button_cb(button, 'auto rotate from exif')
        remade.assert_called_once_with()
        self.assertEqual(prefs['auto rotate from exif'], button.get_active())

    def test_reading_folders_with_the_ones_in_them_reopens_the_book(self):
        """The folder that is open gains or loses the pictures of the
        folders in it at once, not when it is next opened."""
        dialog = self._open()
        button = Gtk.CheckButton(active=True)
        with unittest.mock.patch.object(self.window.filehandler,
                                        'refresh_file') as reopened:
            dialog._check_button_cb(button, 'open folder tree as one book')
        reopened.assert_called_once_with()
        self.assertTrue(prefs['open folder tree as one book'])

    def test_turning_pages_by_their_metadata_forgets_the_drawn_covers(self):
        """The library's covers are kept as they were drawn, turned or
        not; with the library closed, the next one opened would have
        drawn them the old way from what was kept."""
        dialog = self._open()
        cache = pixbuf_cache.get_pixbuf_cache()
        cache.add('/books/kept.cbz', image_tools.missing_page())
        button = Gtk.CheckButton(active=not prefs['auto rotate from exif'])
        dialog._check_button_cb(button, 'auto rotate from exif')
        self.assertIsNone(cache.get('/books/kept.cbz'))

    def test_the_pair_shows_the_colour_the_preference_names(self):
        prefs['smart bg'] = False
        self._open()
        fixed, dynamic = self._background_buttons()
        self.assertTrue(fixed.get_active(),
                        'the dialog came up showing neither of the two')
        self.assertFalse(dynamic.get_active())

    def test_the_pair_shows_the_colour_off_the_page(self):
        prefs['smart bg'] = True
        self._open()
        fixed, dynamic = self._background_buttons()
        self.assertTrue(dynamic.get_active())
        self.assertFalse(fixed.get_active())

    # -- What picking one writes ------------------------------------------

    def test_picking_the_colour_off_the_page_is_remembered(self):
        prefs['smart bg'] = False
        self._open()
        _fixed, dynamic = self._background_buttons()
        dynamic.set_active(True)
        self.assertTrue(prefs['smart bg'])

    def test_picking_a_fixed_colour_is_remembered(self):
        prefs['smart bg'] = True
        self._open()
        fixed, _dynamic = self._background_buttons()
        fixed.set_active(True)
        self.assertFalse(prefs['smart bg'])

    def test_the_pair_writes_no_key_that_is_not_a_preference(self):
        """The first button had a key of its own, which is not a
        preference at all: nothing reads it, and reading the preferences
        file back drops every key it does not know."""
        known = set(prefs)
        self._open()
        fixed, dynamic = self._background_buttons()
        for button in (fixed, dynamic, fixed):
            button.set_active(True)
        self.assertEqual(set(prefs) - known, set())

    # -- The colour the fixed button stands beside -------------------------

    def _colour_buttons(self):
        """The colour buttons of the Background section, in the order
        they are shown: the page background, then the thumbnails'."""
        found = [widget for widget
                 in descendants(self.dialog.notebook.get_nth_page(0))
                 if isinstance(widget, Gtk.ColorDialogButton)]
        self.assertTrue(found, 'no colour button was built')
        return found

    def test_picking_a_background_colour_is_remembered(self):
        """Gtk.ColorButton said 'color-set' once a colour had been
        picked.  What replaced it says nothing of the kind: the colour
        arrives as a change to the rgba property, and a button left
        listening for the old signal would hear nothing at all."""
        prefs['bg colour'] = [0.0, 0.0, 0.0, 1.0]
        self._open()
        self._colour_buttons()[0].set_rgba(image_tools.rgba(0.25, 0.5, 0.75, 1.0))
        self.assertEqual([round(value, 2) for value in prefs['bg colour']],
                         [0.25, 0.5, 0.75, 1.0])

    def test_a_colour_button_comes_up_showing_the_colour_it_stands_for(self):
        prefs['thumb bg colour'] = [1.0, 0.0, 0.5, 1.0]
        self._open()
        rgba = self._colour_buttons()[1].get_rgba()
        self.assertEqual([round(value, 2) for value in
                          (rgba.red, rgba.green, rgba.blue, rgba.alpha)],
                         [1.0, 0.0, 0.5, 1.0])

    def test_the_thumbnail_pair_is_the_same_arrangement(self):
        prefs['smart thumb bg'] = False
        self._open()
        found = [widget for widget
                 in descendants(self.dialog.notebook.get_nth_page(0))
                 if isinstance(widget, Gtk.CheckButton)]
        fixed = [button for button in found
                 if button.get_label()
                 == 'Use this color as the thumbnail background:']
        self.assertTrue(fixed and fixed[0].get_active())

    # -- Taking back a "Do not ask again" ----------------------------------

    _DELETE = message_dialog.RememberedDialog.DELETE_OPENED_FILE
    _REMOVE = message_dialog.RememberedDialog.LIBRARY_REMOVE_BOOK_FROM_DISK
    _RESUME = message_dialog.RememberedDialog.RESUME_FROM_LAST_READ_PAGE

    def _choosers(self):
        """What each prompt is answered with, by the prompt.

        The Behaviour tab builds one chooser per entry of
        message_dialog.REMEMBERED_DIALOGS, in that order.
        """
        return dict(zip(message_dialog.REMEMBERED_DIALOGS,
                        self._open()._remembered_answers))

    def test_every_prompt_that_can_be_answered_for_good_is_listed(self):
        """A prompt with nowhere to take its answer back can only be
        cleared along with every other one."""
        choosers = self._choosers()
        self.assertEqual(list(message_dialog.REMEMBERED_DIALOGS),
                         list(choosers))
        for prompt, chooser in choosers.items():
            self.assertIsNotNone(chooser.get_parent(),
                                 '%s is on no page' % prompt)

    def test_a_prompt_that_was_never_answered_asks_every_time(self):
        for prompt, chooser in self._choosers().items():
            self.assertIsNone(chooser.get_value(), prompt)

    def test_it_shows_the_answer_that_is_stored(self):
        prefs['stored dialog choices'][self._DELETE] = int(Response.OK)
        self.assertEqual(int(Response.OK),
                         self._choosers()[self._DELETE].get_value())

    def test_one_answer_can_be_taken_back_on_its_own(self):
        prefs['stored dialog choices'][self._DELETE] = int(Response.OK)
        prefs['stored dialog choices'][self._REMOVE] = int(Response.YES)
        self._choosers()[self._DELETE].set_value(None)
        pump()
        self.assertEqual({self._REMOVE: int(Response.YES)},
                         prefs['stored dialog choices'])

    def test_an_answer_can_be_given_here_rather_than_at_the_prompt(self):
        """Picking one is the "Do not ask again" tick, without waiting
        for the prompt to come up."""
        self._choosers()[self._RESUME].set_value(int(Response.NO))
        pump()
        self.assertEqual({self._RESUME: int(Response.NO)},
                         prefs['stored dialog choices'])
        self.assertTrue(self.dialog.ask_again_button.get_sensitive())

    def test_clearing_them_all_puts_every_chooser_back_to_asking(self):
        prefs['stored dialog choices'][self._DELETE] = int(Response.OK)
        choosers = self._choosers()
        self.dialog.ask_again_button.emit('clicked')
        pump()
        self.assertIsNone(choosers[self._DELETE].get_value())

    def test_the_button_row_holds_close_alone_on_every_tab(self):
        """It held a second button that read "Clear dialog choices" on
        five tabs and "Reset keys" on the sixth: it changed as the tabs
        did, and neither said which tab's settings it reset.  Each now
        sits in the tab it acts on."""
        prefs['stored dialog choices'][self._DELETE] = int(Response.OK)
        self._open()
        row = self.dialog.get_widget_for_response(Response.CLOSE).get_parent()
        for page in range(self.dialog.notebook.get_n_pages()):
            self.dialog.notebook.set_current_page(page)
            pump()
            labels = [child.get_label() for child in children(row)
                      if child.get_visible()]
            self.assertEqual(['_Close'], labels, page)
        self.assertTrue(self.dialog.ask_again_button.is_ancestor(
            self.dialog.notebook.get_nth_page(1)))
        self.assertTrue(self.dialog.reset_keys_button.is_ancestor(
            self.dialog.shortcuts))

    def test_ask_every_prompt_again_is_the_way_back_from_do_not_ask(self):
        """It is the only way back from every "Do not ask again" tick
        at once."""
        prefs['stored dialog choices'][self._DELETE] = int(Response.OK)
        self._open()
        self.assertEqual('Ask _every prompt again',
                         self.dialog.ask_again_button.get_label())
        self.assertTrue(self.dialog.ask_again_button.get_sensitive())

    def test_with_nothing_remembered_there_is_nothing_to_clear(self):
        self._open()
        self.assertFalse(self.dialog.ask_again_button.get_sensitive())

    def test_pressing_it_forgets_the_answers_and_says_so(self):
        prefs['stored dialog choices'][self._DELETE] = int(Response.OK)
        prefs['stored dialog choices'][self._REMOVE] = int(Response.YES)
        self._open()
        self.dialog.ask_again_button.emit('clicked')
        pump()
        self.assertEqual({}, prefs['stored dialog choices'])
        self.assertFalse(self.dialog.ask_again_button.get_sensitive())

    # -- Changing the interface language -----------------------------------

    def _pick_language(self, language):
        """Pick <language> in the dialog's language chooser."""
        self._open()
        self.dialog._language_chooser.set_value(language)
        pump()
        return visible_prompts()

    def test_picking_another_language_offers_a_restart(self):
        """Most of the interface is translated before any window exists,
        so the language picked here cannot reach the one on screen."""
        prompts = self._pick_language('de')
        self.assertEqual(1, len(prompts))
        self.assertEqual('de', prefs['language'])
        prompts[0].destroy()

    def test_picking_the_language_in_use_offers_nothing(self):
        """A reader who picks another language and then picks the one
        they started in is back where they were."""
        self._open()
        self.dialog._language_chooser.set_value('de')
        pump()
        for prompt in visible_prompts():
            prompt.destroy()
        pump()
        self.dialog._language_chooser.set_value('auto')
        pump()
        self.assertEqual([], visible_prompts())
        self.assertEqual('auto', prefs['language'])

    def test_every_translation_can_be_picked(self):
        """Lithuanian was translated in 2017 and never offered: the list
        of languages is written out by hand, and nothing held it to the
        catalogues that ship."""
        messages = os.path.join(
            os.path.dirname(preferences_dialog.__file__), 'messages')
        shipped = {name for name in os.listdir(messages)
                   if os.path.isfile(os.path.join(
                       messages, name, 'LC_MESSAGES', 'mcomix.po'))}
        self.assertGreater(len(shipped), 20)
        self._open()
        offered = set(self.dialog._language_chooser._values)
        self.assertEqual(set(), shipped - offered)
        self.assertEqual(set(), offered - shipped - {'auto', 'en'})

    def test_the_offer_follows_the_interface_not_the_stored_choice(self):
        """A reader who picks a language and declines the restart leaves
        the preference ahead of the interface, and this dialog is built
        afresh every time it is opened.  A second opening compared the
        next choice against the preference, so picking the language
        actually on screen offered a restart that would change nothing.
        """
        with unittest.mock.patch.object(i18n, '_language_preference',
                                        'auto'):
            # What the earlier, declined choice left behind.
            prefs['language'] = 'de'
            self._open()
            self.dialog._language_chooser.set_value('auto')
            pump()
            self.assertEqual([], visible_prompts())
            self.assertEqual('auto', prefs['language'])

    def test_answering_yes_starts_mcomix_again(self):
        restarted = []
        self.window.restart_program = lambda: restarted.append(True)
        prompts = self._pick_language('de')
        prompts[0].response(Response.YES)
        pump()
        self.assertEqual([True], restarted)

    def test_answering_no_leaves_the_program_where_it_is(self):
        """The preference is kept even so: it is what the next start
        reads."""
        restarted = []
        self.window.restart_program = lambda: restarted.append(True)
        prompts = self._pick_language('de')
        prompts[0].response(Response.NO)
        pump()
        self.assertEqual([], restarted)
        self.assertEqual('de', prefs['language'])

    def _answer_the_reset(self, response):
        pump()
        asked = prompts_over(self.dialog)
        self.assertEqual(1, len(asked), 'Reset keys asked nothing')
        asked[0].response(response)
        pump()

    def _reset_keys_over_one_given_by_hand(self):
        """Give next_page Ctrl+F9, then press Reset keys on the Shortcuts
        tab.  Returns the key manager and next_page's default keys."""
        km = keybindings.keybinding_manager(self.window)
        default = list(km.get_bindings_for_action('next_page'))
        km.edit_accel('next_page', '<Control>F9', '')
        self.assertIn(keybindings.parse_accelerator('<Control>F9'),
                      km.get_bindings_for_action('next_page'))
        self._open()
        shortcuts = self.dialog.notebook.page_num(self.dialog.shortcuts)
        self.dialog.notebook.set_current_page(shortcuts)
        pump()
        self.dialog.reset_keys_button.emit('clicked')
        return km, default

    def test_reset_keys_asks_and_cancel_keeps_the_keys(self):
        """It clears every key given by hand and saves that at once."""
        km = self._reset_keys_over_one_given_by_hand()[0]
        self.assertIn(keybindings.parse_accelerator('<Control>F9'),
                      km.get_bindings_for_action('next_page'))
        self._answer_the_reset(Response.CANCEL)
        self.assertIn(keybindings.parse_accelerator('<Control>F9'),
                      km.get_bindings_for_action('next_page'))

    def test_reset_keys_puts_the_defaults_back_and_they_still_work(self):
        """Reset keys empties the key manager - callbacks and all - and
        has the window register its keys again, so a key has to reach
        its action afterwards as well as be listed."""
        km, default = self._reset_keys_over_one_given_by_hand()
        self._answer_the_reset(Response.OK)
        self.assertEqual(default, km.get_bindings_for_action('next_page'))
        reached = []
        with unittest.mock.patch.object(
                self.window, 'flip_page',
                side_effect=lambda *args, **kwargs: reached.append(args)):
            km.execute(default[0])
        self.assertTrue(reached, 'the default key reaches nothing')
        with open(constants.KEYBINDINGS_CONF_PATH) as stored:
            self.assertTrue('<Control>F9' not in stored.read(),
                            'the key given by hand was saved after the reset')

    def _never_store_recent(self, recent_count):
        """Turn "Remember recently opened files" off, over a recent
        list of <recent_count> and one book's page remembered.
        Returns the stood-in recent list and the questions asked."""
        prefs['store recent file info'] = True
        last_read = self.window.filehandler.last_read_page
        last_read.set_enabled(True)
        book = os.path.join(self.tmp_dir, 'book.cbz')
        shutil.copy(NORMAL_ZIP, book)
        last_read.set_page(book, 3)
        recent = unittest.mock.Mock()
        recent.count.return_value = recent_count
        self.window.uimanager.recent = recent
        self._open()
        button = unittest.mock.Mock()
        button.get_active.return_value = False
        self.dialog._check_button_cb(button, 'store recent file info')
        pump()
        return recent, visible_prompts()

    def test_never_storing_recent_files_asks_to_forget_them(self):
        recent, questions = self._never_store_recent(2)
        self.assertEqual(1, len(questions))
        questions[0].response(Response.YES)
        pump()
        recent.remove_all.assert_called_once_with()
        self.assertEqual(0, self.window.filehandler.last_read_page.count())
        self.assertFalse(prefs['store recent file info'])

    def test_keys_reset_that_cannot_be_saved_say_so(self):
        self._open()
        with unittest.mock.patch.object(
                keybindings.tools, 'atomic_write',
                side_effect=PermissionError(13, 'Permission denied')), \
                self.assertLogs('mcomix', level='ERROR'):
            self.dialog._reset_keys()
            pump()
        said, = visible_prompts()
        self.assertEqual(
            'Could not save "%s" to "%s"' % (
                os.path.basename(constants.KEYBINDINGS_CONF_PATH),
                os.path.dirname(constants.KEYBINDINGS_CONF_PATH)),
            said._primary.get_text())
        self.assertEqual('Permission denied', said._secondary.get_text())
        said.destroy()
        pump()

    def test_a_library_that_refuses_to_forget_them_says_so(self):
        _recent, questions = self._never_store_recent(2)
        with library_refusing_writes(
                self.window.filehandler.last_read_page.backend), \
                unittest.mock.patch.object(self.window.osd, 'show') as shown:
            questions[0].response(Response.YES)
            pump()
        shown.assert_called_once_with(
            'Could not change the library: its file can only be read.')

    def test_keeping_them_forgets_nothing(self):
        recent, questions = self._never_store_recent(2)
        questions[0].response(Response.NO)
        pump()
        recent.remove_all.assert_not_called()


class PreferenceCallbacksTest(MainWindowOpenTest):

    """What each control of the dialog stores, and what it has the
    window do beside storing it."""

    #: What the callbacks may call on the window, by name.
    TARGETS = ('draw_image', 'set_bg_colour', 'change_zoom_mode',
               'update_space', 'slideshow.update_delay',
               'thumbnailsidebar.resize',
               'thumbnailsidebar.toggle_page_numbers_visible',
               'imagehandler.do_cacheing',
               'event_handler.reset_extra_scroll_events',
               'filehandler.update_comment_extensions',
               'filehandler.refresh_file',
               'thumbnailsidebar.change_thumbnail_background_color',
               'load_library_covers',
               'cursor_handler.delay_changed',
               'leave_fullscreen_button.delay_changed',
               'zoom.set_steps')

    def setUp(self):
        super().setUp()
        self.dialog = preferences_dialog._PreferencesDialog(self.window)
        pump()

    def tearDown(self):
        self.dialog.destroy()
        super().tearDown()

    def _called(self, callback):
        """Run <callback> with the window's methods stood in for, and
        return the names of those it called."""
        mocks = {}
        with contextlib.ExitStack() as stack:
            for name in self.TARGETS:
                owner = self.window
                *path, attribute = name.split('.')
                for step in path:
                    owner = getattr(owner, step)
                mocks[name] = stack.enter_context(
                    unittest.mock.patch.object(owner, attribute))
            callback()
        return {name for name, mock in mocks.items() if mock.called}

    #: What the spinners that show another unit than their preference's
    #: are made with; the test of the units has the dialog's own.
    _SCALES = {'slideshow delay': 1000.0, 'pointer hide delay': 1000.0,
               'smart scroll percentage': 0.01}

    def _spin(self, preference, value):
        spinner = unittest.mock.Mock()
        spinner.get_value.return_value = value
        scale = self._SCALES.get(preference, 1)
        return self._called(
            lambda: self.dialog._spinner_cb(spinner, preference, scale))

    def _check(self, preference, active):
        button = unittest.mock.Mock()
        button.get_active.return_value = active
        return self._called(
            lambda: self.dialog._check_button_cb(button, preference))

    def test_each_spinner_stores_its_value_and_has_the_window_follow(self):
        for preference, value, stored, called in (
                ('slideshow delay', 2.5, 2500, {'slideshow.update_delay'}),
                ('pointer hide delay', 3.5, 3500,
                 {'cursor_handler.delay_changed',
                  'leave_fullscreen_button.delay_changed'}),
                ('smart scroll percentage', 40, 0.4, set()),
                ('lens magnification', 2.5, 2.5, set()),
                ('thumbnail size', 90, 90,
                 {'thumbnailsidebar.resize', 'draw_image'}),
                ('thumbnail border width', 3, 3,
                 {'thumbnailsidebar.resize', 'draw_image',
                  'load_library_covers'}),
                ('max pages to cache', 5, 5, {'imagehandler.do_cacheing'}),
                ('number of key presses before page turn', 2, 2,
                 {'event_handler.reset_extra_scroll_events'}),
                ('fit to size width wide', 500, 500, {'change_zoom_mode'}),
                ('space between two pages', 4, 4, {'update_space'}),
                ('zoom steps', 8, 8, {'zoom.set_steps', 'draw_image'})):
            with self.subTest(preference=preference):
                self.assertEqual(called, self._spin(preference, value))
                self.assertEqual(stored, prefs[preference])

    def test_each_check_button_has_the_window_follow(self):
        for preference, active, called in (
                ('smart bg', True, {'draw_image'}),
                ('smart bg', False, {'set_bg_colour'}),
                ('checkered bg for transparent images', True, {'draw_image'}),
                ('show page numbers on thumbnails', True,
                 {'thumbnailsidebar.toggle_page_numbers_visible'}),
                ('smart thumb bg', True, {'draw_image'}),
                ('smart thumb bg', False,
                 {'thumbnailsidebar.change_thumbnail_background_color'})):
            with self.subTest(preference=preference, active=active):
                self.assertEqual(called, self._check(preference, active))
                self.assertEqual(active, prefs[preference])

    def test_hiding_everything_in_fullscreen_redraws_only_in_fullscreen(self):
        for fullscreen, called in ((False, set()), (True, {'draw_image'})):
            with self.subTest(fullscreen=fullscreen), \
                    unittest.mock.patch.object(self.window, 'is_fullscreen',
                                               return_value=fullscreen):
                self.assertEqual(called,
                                 self._check('hide all in fullscreen', True))

    def test_a_thumbnail_background_colour_is_stored_and_shown(self):
        """Shown at once where the thumbnails do not take their colour
        off the page; where they do, the next page drawn shows it."""
        button = unittest.mock.Mock()
        # Built by image_tools.rgba(): PyGObject 3.48, the floor, hands
        # the arguments of Gdk.RGBA(red=...) to nothing.
        button.get_rgba.return_value = image_tools.rgba(1.0, 0.5, 0.25, 1.0)
        for smart, called in (
                (False,
                 {'thumbnailsidebar.change_thumbnail_background_color'}),
                (True, set())):
            with self.subTest(smart=smart):
                prefs['smart thumb bg'] = smart
                prefs['thumb bg colour'] = [0.0, 0.0, 0.0, 1.0]
                with unittest.mock.patch.object(
                        self.window.filehandler, 'file_loaded', True):
                    self.assertEqual(called, self._called(
                        lambda: self.dialog._color_button_cb(
                            button, None, 'thumb bg colour')))
                self.assertEqual([1.0, 0.5, 0.25, 1.0],
                                 prefs['thumb bg colour'])

    def test_every_scaling_quality_is_offered(self):
        """Nearest neighbour, for pixel art, and Pillow's two filters,
        beside gdk-pixbuf's fast and bilinear scaling."""
        for value in (int(GdkPixbuf.InterpType.NEAREST),
                      int(GdkPixbuf.InterpType.TILES),
                      int(GdkPixbuf.InterpType.BILINEAR),
                      constants.SCALING_BICUBIC, constants.SCALING_LANCZOS):
            with self.subTest(value=value):
                prefs['scaling quality'] = value
                chooser = self.dialog._create_scaling_quality_combobox()
                self.assertEqual(value, chooser.get_value())

    def test_the_double_page_choice_is_stored_and_redrawn(self):
        chooser = unittest.mock.Mock()
        chooser.get_value.return_value = constants.SHOW_DOUBLE_AS_ONE_WIDE
        self.assertEqual({'draw_image'}, self._called(
            lambda: self.dialog._double_page_changed_cb(chooser)))
        self.assertEqual(constants.SHOW_DOUBLE_AS_ONE_WIDE,
                         prefs['virtual double page for fitting images'])

    def _choose(self, callback, value):
        chooser = unittest.mock.Mock()
        chooser.get_value.return_value = value
        return self._called(lambda: getattr(self.dialog, callback)(chooser))

    def test_each_chooser_stores_its_value_and_has_the_window_follow(self):
        """A choice that changes the order of the pages opens the book
        again, one that changes how they are drawn draws them again, and
        a choice that is the one already made does neither."""
        refresh, draw = {'filehandler.refresh_file'}, {'draw_image'}
        prefs['scaling quality'] = 2
        prefs['animation mode'] = constants.ANIMATION_NORMAL
        for callback, preference, value, called in (
                ('_double_page_autoresize_changed_cb',
                 'double page autoresize',
                 constants.DOUBLE_PAGE_AUTORESIZE_FIT_SIZE, draw),
                ('_scaling_quality_changed_cb', 'scaling quality',
                 constants.SCALING_LANCZOS, draw),
                ('_scaling_quality_changed_cb', 'scaling quality',
                 constants.SCALING_LANCZOS, set()),
                ('_animation_mode_changed_cb', 'animation mode',
                 constants.ANIMATION_DISABLED, refresh),
                ('_animation_mode_changed_cb', 'animation mode',
                 constants.ANIMATION_DISABLED, set())):
            with self.subTest(callback=callback, value=value, called=called):
                self.assertEqual(called, self._choose(callback, value))
                self.assertEqual(value, prefs[preference])

    def test_each_sort_dropdown_stores_its_pick_and_opens_the_book_again(
            self):
        """The pages are listed in the new order, so the book is read
        again rather than drawn again."""
        for build, picks in (
                ('_create_sort_by_control',
                 (('sort by', constants.SORT_NAME, constants.SORT_SIZE),
                  ('sort order', constants.SORT_ASCENDING,
                   constants.SORT_DESCENDING))),
                ('_create_archive_sort_by_control',
                 (('sort archive by', constants.SORT_NAME,
                   constants.SORT_NAME_LITERAL),
                  ('sort archive order', constants.SORT_ASCENDING,
                   constants.SORT_DESCENDING)))):
            for preference, before, _after in picks:
                prefs[preference] = before
            row = getattr(self.dialog, build)()
            for chooser, (preference, before, after) in zip(children(row),
                                                            picks):
                with self.subTest(preference=preference):
                    self.assertEqual(before, chooser.get_value())
                    self.assertEqual(
                        {'filehandler.refresh_file'},
                        self._called(lambda: chooser.set_value(after)))
                    self.assertEqual(after, prefs[preference])

    def test_the_page_number_choice_is_stored_and_shown_again(self):
        prefs['page counter'] = 0
        box = self.dialog._create_page_counter_combobox()
        with unittest.mock.patch.object(
                self.window.page_counter, 'update') as update:
            box.set_selected(2)
            box.set_selected(2)
        self.assertEqual(2, prefs['page counter'])
        update.assert_called_once_with(again=True)

    def test_a_screen_profile_typed_in_is_stored_and_redraws_once(self):
        entry = self.dialog._create_screen_profile_entry()
        with unittest.mock.patch.object(
                self.window.enhancer, 'signal_update') as update:
            entry.set_text(' /a/screen.icc ')
            entry.emit('activate')
            entry.emit('activate')
        self.assertEqual('/a/screen.icc', prefs['screen profile'])
        update.assert_called_once_with()

    def test_the_rendering_intent_redraws_only_where_a_profile_is_set(self):
        prefs['rendering intent'] = 0
        box = self.dialog._create_rendering_intent_combobox()
        for profile, intent, calls in (('', 1, 0), ('/a/screen.icc', 3, 1)):
            prefs['screen profile'] = profile
            with self.subTest(profile=profile), unittest.mock.patch.object(
                    self.window.enhancer, 'signal_update') as update:
                box.set_selected(intent)
                self.assertEqual(intent, prefs['rendering intent'])
                self.assertEqual(calls, update.call_count)

    def test_a_colour_scheme_repaints_the_page_and_the_thumbnails(self):
        """They are painted from a colour, not from the style sheet the
        scheme changes."""
        with unittest.mock.patch.object(theme, 'apply_colour_scheme') as \
                applied:
            called = self._choose('_colour_scheme_changed_cb', theme.DARK)
        applied.assert_called_once_with()
        self.assertEqual(theme.DARK, prefs['colour scheme'])
        self.assertEqual({'set_bg_colour',
                          'thumbnailsidebar.change_thumbnail_background_color'},
                         called)

    def test_the_typed_fields_store_on_enter_and_when_left(self):
        """Each field typed into is stored when Enter is pressed in it
        and when the focus leaves it, as GTK4's focus controller tells."""
        for factory, typed, key, stored in (
                ('_create_screen_profile_entry', '/a/screen.icc',
                 'screen profile', '/a/screen.icc'),
                ('_create_unpack_folder_entry', '/a/folder',
                 'unpack folder', '/a/folder'),
                ('_create_extensions_entry', 'txt, nfo',
                 'comment extensions', ['txt', 'nfo'])):
            for way in ('enter', 'leave'):
                with self.subTest(factory=factory, way=way):
                    entry = getattr(self.dialog, factory)()
                    prefs[key] = [] if isinstance(stored, list) else ''
                    entry.set_text(typed)
                    if way == 'enter':
                        entry.emit('activate')
                    else:
                        focus, = [
                            controller for controller
                            in entry.observe_controllers()
                            if isinstance(controller,
                                          Gtk.EventControllerFocus)]
                        focus.emit('leave')
                    self.assertEqual(stored, prefs[key])

    def test_the_comment_extensions_are_read_out_of_their_entry(self):
        entry = unittest.mock.Mock()
        entry.get_text.return_value = 'txt, nfo ,, xml'
        self.assertEqual({'filehandler.update_comment_extensions'},
                         self._called(lambda: self.dialog._entry_cb(entry)))
        self.assertEqual(['txt', 'nfo', 'xml'], prefs['comment extensions'])

# vim: expandtab:sw=4:ts=4
