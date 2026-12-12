"""Tests for file_dialogs: the desktop's own dialogs, asked through
Gtk.FileDialog, which every test has a stand-in for."""

import functools
import os
from unittest import mock

from . import MComixTest, file_dialog_standing

from mcomix import file_dialogs


class AskTest(MComixTest):

    def test_what_the_dialog_is_asked_with(self):
        filters = file_dialogs.format_filters(images=True)
        file_dialogs.ask(None, file_dialogs.SAVE, print, title='Title',
                         folder=self.tmp_dir, name='page.jpg',
                         filters=filters)
        dialog = file_dialog_standing()
        self.assertEqual(('save', 'Title', self.tmp_dir, 'page.jpg'),
                         (dialog.kind, dialog.title, dialog.folder,
                          dialog.save_name))
        self.assertEqual(filters, dialog.filters)
        self.assertIs(filters[0], dialog.default_filter)

    def test_nothing_asked_for_is_left_as_the_desktop_has_it(self):
        file_dialogs.ask(None, file_dialogs.FOLDER, print)
        dialog = file_dialog_standing()
        self.assertEqual(('folder', None, None, None, [], None),
                         (dialog.kind, dialog.title, dialog.folder,
                          dialog.save_name, dialog.filters,
                          dialog.default_filter))

    def test_each_kind_answers_with_its_paths_and_a_dismissal_with_none(self):
        # Absolute on every system: Windows reads "/a.jpg" as "\\a.jpg".
        at = functools.partial(os.path.join, self.tmp_dir)
        for kind, paths in ((file_dialogs.SAVE, [at('saved.jpg')]),
                            (file_dialogs.OPEN, [at('a.jpg'), at('b.jpg')]),
                            (file_dialogs.FOLDER, [at('folder')])):
            with self.subTest(kind=kind):
                chosen = mock.Mock()
                file_dialogs.ask(None, kind, chosen)
                self.assertEqual(kind, file_dialog_standing().kind)
                file_dialog_standing().files_chosen(paths)
                chosen.assert_called_once_with(paths)
                file_dialogs.ask(None, kind, chosen)
                file_dialog_standing().files_chosen([])
                chosen.assert_called_once()
        self.assertIsNone(file_dialog_standing())


    def test_a_dialog_the_desktop_failed_to_show_is_reported(self):
        chosen = mock.Mock()
        file_dialogs.ask(None, file_dialogs.SAVE, chosen)
        with mock.patch.object(file_dialogs.message_dialog.MessageDialog,
                               'run_async', autospec=True) as shown, \
                self.assertLogs('mcomix', 'WARNING'):
            file_dialog_standing().failed('Backend call failed')
        chosen.assert_not_called()
        dialog = shown.call_args.args[0]
        self.addCleanup(dialog.destroy)
        self.assertEqual('Backend call failed',
                         dialog._secondary.get_text())


class FormatFiltersTest(MComixTest):

    def test_every_group_first_then_each_format_the_familiar_ones_first(self):
        names = [each.get_name()
                 for each in file_dialogs.format_filters(True, True)]
        self.assertEqual(['All archives', 'All images', 'ZIP archives'],
                         names[:3])
        archives = [name for name in names[2:] if name.endswith(' archives')]
        self.assertEqual(['ZIP archives', 'RAR archives'], archives[:2])
        images = [name for name in names[2:] if name.endswith(' images')]
        self.assertEqual('JPEG images', images[0])
        self.assertLess(names.index(archives[-1]), names.index(images[0]))
        self.assertEqual([], file_dialogs.format_filters())

    def test_a_name_in_capitals_is_let_through(self):
        from gi.repository import Gio
        group = file_dialogs.format_filters(archives=True)[0]
        info = Gio.FileInfo()
        info.set_display_name('LOUD.CBZ')
        info.set_name('LOUD.CBZ')
        self.assertTrue(group.match(info))

    def test_familiar_names_come_first(self):
        self.assertEqual(['B', 'A', 'C'],
                         file_dialogs.by_familiarity(['A', 'B', 'C'], ['B', 'X']))
