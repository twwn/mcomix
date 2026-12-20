"""What the program does before it has a window to say it in."""

import io
import os
import re
import sys
import tomllib
import unittest.mock

import gi
# PIL.Image compares PIL.__version__ with its extension's version when it
# is first imported, so it has to be in before the tests patch that.
import PIL.Image

from . import MComixTest, NORMAL_ZIP, process_name

from mcomix import run
from mcomix import constants
from mcomix.preferences import prefs

PYPROJECT = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(run.__file__))), 'pyproject.toml')


def _answer_enter(test):
    """Answer the "Press ENTER" that wait_and_exit() asks on Windows,
    for as long as <test> runs; pytest refuses to read standard input."""
    answer = unittest.mock.patch('builtins.input', return_value='')
    answer.start()
    test.addCleanup(answer.stop)


def _just_below(version):
    """The version before <version>: its last nonzero component one
    less, the ones after it as high as they go ('10.2.0' -> '10.1.999')."""
    parts = [int(part) for part in version.split('.')]
    last = max(index for index, part in enumerate(parts) if part)
    parts[last] -= 1
    parts[last + 1:] = [999] * (len(parts) - last - 1)
    return '.'.join(map(str, parts))


class RequiredPillowTest(MComixTest):

    """run.py let MComix start with a Pillow older than the one
    pyproject.toml required, so a distribution packaging MComix outside
    pip could ship a Pillow no test had been run against."""

    def setUp(self):
        super().setUp()
        _answer_enter(self)

    @unittest.skipUnless(os.path.isfile(PYPROJECT),
                         'not running from a source tree')
    def test_pyproject_declares_the_same_minimum(self):
        with open(PYPROJECT, 'rb') as fp:
            dependencies = tomllib.load(fp)['project']['dependencies']
        for name, required in (('Pillow', run.PIL_VERSION_REQUIRED),
                               ('PyGObject', run.PYGOBJECT_VERSION_REQUIRED)):
            with self.subTest(name=name):
                declared = [match.group(1) for match in
                            (re.fullmatch(name + r'\s*>=\s*(\S+)', dependency)
                             for dependency in dependencies) if match]
                self.assertEqual([required], declared)

    def test_an_older_pillow_or_pygobject_exits_with_a_message(self):
        for module, version in (
                (PIL, _just_below(run.PIL_VERSION_REQUIRED)),
                (gi, _just_below(run.PYGOBJECT_VERSION_REQUIRED))):
            with self.subTest(module=module.__name__), \
                    unittest.mock.patch.object(module, '__version__',
                                               version), \
                    self.assertRaises(SystemExit) as caught:
                run.setup_dependencies()
            self.assertEqual(1, caught.exception.code)

    def test_the_required_pillow_and_pygobject_start(self):
        with unittest.mock.patch.object(PIL, '__version__',
                                        run.PIL_VERSION_REQUIRED), \
                unittest.mock.patch.object(gi, '__version__',
                                           run.PYGOBJECT_VERSION_REQUIRED):
            run.setup_dependencies()


class DependencyCheckTest(MComixTest):

    """setup_dependencies() reports a missing dependency rather than
    letting it out as a traceback."""

    def setUp(self):
        super().setUp()
        _answer_enter(self)

    def _fail_with(self, error):
        with unittest.mock.patch.object(gi, 'require_version',
                                        side_effect=error):
            with self.assertRaises(SystemExit) as caught:
                run.setup_dependencies()
        return caught.exception

    def test_an_unavailable_namespace_exits_with_a_message(self):
        # This is what gi.require_version() raises, and the only thing it
        # documents raising.
        exit = self._fail_with(
            ValueError('Namespace Gtk not available for version 4.0'))
        self.assertEqual(1, exit.code)

    def test_a_namespace_already_loaded_elsewhere_exits_too(self):
        exit = self._fail_with(
            ValueError('Namespace Gtk is already loaded with version 3.0'))
        self.assertEqual(1, exit.code)


class WaitAndExitTest(MComixTest):

    def test_without_a_console_it_exits_rather_than_asking(self):
        """MComix.exe has no standard input or output; asking whether
        they were closed raised AttributeError in place of the exit."""
        with unittest.mock.patch.object(run.sys, 'platform', 'win32'), \
                unittest.mock.patch.object(run.sys, 'stdin', None), \
                unittest.mock.patch.object(run.sys, 'stdout', None), \
                self.assertRaises(SystemExit) as exited:
            run.wait_and_exit()
        self.assertEqual(1, exited.exception.code)


class ProcessNameTest(MComixTest):

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only')
    def test_every_mcomix_goes_by_the_same_name(self):
        """One started as "python3 <script> --new-window", as a new
        window is, was named python3, and "pkill mcomix" missed it."""
        name = process_name(self)
        with unittest.mock.patch.object(
                run.preferences, 'read_preferences_file',
                side_effect=_StoppedHere), \
                self.assertRaises(_StoppedHere):
            run.run()
        self.assertEqual('mcomix', name())


class GarbageCollectionTest(MComixTest):

    """The cyclic garbage collector runs on the main thread alone: on
    another, a GTK object it frees is finalised there."""

    def test_the_main_loop_runs_the_collector_in_place_of_python(self):
        with unittest.mock.patch.object(run.gc, 'disable') as disable, \
                unittest.mock.patch('gi.repository.GLib.timeout_add') \
                as timeout_add:
            run.collect_garbage_on_the_main_thread()
        disable.assert_called_once_with()
        timeout_add.assert_called_once_with(run.COLLECT_CHECK_MS,
                                            run._collect_if_due)

    def test_the_oldest_generation_due_is_collected(self):
        for counts, collected in (((10, 0, 0), []),
                                  ((700, 0, 0), [0]),
                                  ((700, 10, 3), [1]),
                                  ((700, 10, 10), [2])):
            with self.subTest(counts=counts), \
                    unittest.mock.patch.object(
                        run.gc, 'get_count', return_value=counts), \
                    unittest.mock.patch.object(
                        run.gc, 'get_threshold', return_value=(700, 10, 10)), \
                    unittest.mock.patch.object(run.gc, 'collect') as collect:
                self.assertTrue(run._collect_if_due())
                self.assertEqual(collected, [call.args[0] for call
                                             in collect.call_args_list])


class _StoppedHere(Exception):

    """Ends run() at its first step after the name."""


class ArgumentTest(MComixTest):

    """The command line, which is also how MComix asks another MComix to
    open something: a middle click on a bookmark starts one with the
    bookmark's file and its page."""

    def test_a_book_is_opened_at_its_first_page_by_default(self):
        opts, args = run.parse_arguments(['/books/one.cbz'])
        self.assertEqual(args, ['/books/one.cbz'])
        self.assertEqual(opts.page, 0)

    def test_a_page_can_be_named(self):
        opts, args = run.parse_arguments(['--page', '7', '/books/one.cbz'])
        self.assertEqual(args, ['/books/one.cbz'])
        self.assertEqual(opts.page, 7)

    def test_the_file_of_the_page_can_be_named(self):
        """What a bookmark in an archive hands a second MComix, beside
        the page: the name within the archive of the page's file."""
        opts, args = run.parse_arguments(
            ['--page', '7', '--page-member', 'pages/07.jpg',
             '/books/one.cbz'])
        self.assertEqual(args, ['/books/one.cbz'])
        self.assertEqual(opts.page_member, 'pages/07.jpg')

    def test_the_file_of_the_page_is_not_in_the_help(self):
        """It is for MComix to hand another MComix, not for a reader to
        type."""
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) \
                as printed, self.assertRaises(SystemExit):
            run.parse_arguments(['--help'])
        self.assertNotIn('page-member', printed.getvalue())

    def test_a_log_file_can_be_named(self):
        """The one way to read the log of MComix.exe, which has no
        console; -o was accepted and ignored."""
        opts, args = run.parse_arguments(['-o', 'mcomix.log', '/books/one.cbz'])
        self.assertEqual(args, ['/books/one.cbz'])
        self.assertEqual(opts.output, 'mcomix.log')
        # Python 3.14's argparse colours its help where the environment
        # asks for colour, as FORCE_COLOR does, whatever it writes to.
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) \
                as printed, self.assertRaises(SystemExit), \
                unittest.mock.patch.dict(os.environ, {'PYTHON_COLORS': '0'}):
            run.parse_arguments(['--help'])
        self.assertIn('-o FILE', printed.getvalue())

    def _open(self, argv):
        opts, args = run.parse_arguments(argv)
        return run.what_to_open(opts, args)

    def test_the_last_file_is_opened_at_the_file_of_its_page(self):
        """What 9c4095ef keeps for "auto load last file" reaches the
        window: the page's file as well as its number."""
        book = NORMAL_ZIP
        prefs['auto load last file'] = True
        prefs['path to last file'] = book
        prefs['page of last file'] = 2
        prefs['member of last file'] = 'images/02-JPG-RGB.jpg'
        self.assertEqual((book, 2, 'images/02-JPG-RGB.jpg'), self._open([]))

    def test_a_last_file_kept_by_an_older_mcomix_has_no_file_of_its_page(self):
        book = NORMAL_ZIP
        prefs['auto load last file'] = True
        prefs['path to last file'] = book
        prefs['page of last file'] = 2
        self.assertEqual((book, 2, None), self._open([]))

    def test_a_book_named_on_the_command_line_wins(self):
        """The last file's page and its file are about the last file,
        not about the book that was named."""
        prefs['auto load last file'] = True
        prefs['path to last file'] = NORMAL_ZIP
        prefs['page of last file'] = 2
        prefs['member of last file'] = 'images/02-JPG-RGB.jpg'
        self.assertEqual(('/books/one.cbz', 0, None),
                         self._open(['/books/one.cbz']))

    def test_a_last_file_that_is_gone_is_not_opened(self):
        prefs['auto load last file'] = True
        prefs['path to last file'] = '/books/gone.cbz'
        prefs['member of last file'] = 'pages/02.jpg'
        self.assertEqual((None, 0, None), self._open([]))

    def test_a_page_that_is_not_a_number_is_refused(self):
        with self.assertRaises(SystemExit):
            run.parse_arguments(['--page', 'seven', '/books/one.cbz'])


class MakeDirectoriesTest(MComixTest):

    def test_directories_another_mcomix_has_just_made_are_taken_as_made(self):
        """MComix runs one process per window, and two started at once
        on a new account both found the directories missing; the one
        that made them second died of FileExistsError."""
        for directory in (constants.DATA_DIR, constants.CONFIG_DIR):
            os.makedirs(directory, exist_ok=True)
        # What the second process saw: missing when it looked, there by
        # the time it made them.
        with unittest.mock.patch('os.path.exists', return_value=False):
            run.make_directories()
        self.assertTrue(os.path.isdir(constants.DATA_DIR))
        self.assertTrue(os.path.isdir(constants.CONFIG_DIR))

    @unittest.skipIf(sys.platform == 'win32',
                     'Windows keeps no POSIX mode bits on a directory')
    def test_they_are_made_for_the_user_alone(self):
        run.make_directories()
        for directory in (constants.DATA_DIR, constants.CONFIG_DIR):
            self.assertEqual(0o700, os.stat(directory).st_mode & 0o777)

    def test_one_that_cannot_be_made_is_gone_without(self):
        """MComix quit at start, without a window or a word, where its
        data folder could not be made; the settings' folder still is."""
        blocked = os.path.join(self.tmp_dir, 'a file')
        with open(blocked, 'w'):
            pass
        data = os.path.join(blocked, 'mcomix')
        with unittest.mock.patch.object(constants, 'DATA_DIR', data), \
                self.assertLogs('mcomix', 'WARNING') as logged:
            run.make_directories()
        self.assertIn(data, logged.output[0])
        self.assertTrue(os.path.isdir(constants.CONFIG_DIR))

    def test_the_library_opens_at_start_when_asked_for(self):
        """-l asks for it once; the preference asks every time, except
        over a book named on the command line: a file manager's
        double-click opened the book under the library."""
        opts, args = run.parse_arguments([])
        self.assertFalse(run.shows_library(opts, args))
        opts, args = run.parse_arguments(['-l'])
        self.assertTrue(run.shows_library(opts, args))
        prefs['open library on startup'] = True
        opts, args = run.parse_arguments([])
        self.assertTrue(run.shows_library(opts, args))
        opts, args = run.parse_arguments(['book.cbz'])
        self.assertFalse(run.shows_library(opts, args))
        opts, args = run.parse_arguments(['-l', 'book.cbz'])
        self.assertTrue(run.shows_library(opts, args))

# vim: expandtab:sw=4:ts=4
