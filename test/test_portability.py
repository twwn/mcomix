""" The parts of portability.py that differ between desktops. """

import errno
import locale
import os
import sys
import tempfile
import unittest.mock
import uuid

from gi.repository import Gio, GLib

from . import MComixTest, close_a_main_window, process_name

from mcomix import constants
from mcomix import portability
from mcomix import main


class _Answer:

    """Stands in for what a Gio.DBusConnection call answers with."""

    def __init__(self, value):
        self._value = value

    def unpack(self):
        return (self._value,)


class _Connection:

    def __init__(self, answers):
        #: What call_sync() answers, by method name; a GLib.Error to raise.
        self._answers = answers
        self.asked = []

    def call_sync(self, _name, _path, _interface, method, *args):
        self.asked.append(method)
        answer = self._answers.get(method)
        if isinstance(answer, GLib.Error):
            raise answer
        return _Answer(answer)


@unittest.skipIf(sys.platform == 'win32',
                 "Windows' language comes from GetUserDefaultUILanguage()")
class DefaultLocaleTest(MComixTest):

    """What the environment says the user's language is."""

    def _locale(self, name):
        with unittest.mock.patch.dict(os.environ, {'LANGUAGE': name}):
            return portability.get_default_locale()

    def test_a_locale_name_is_spelled_out_in_full(self):
        self.assertEqual('de_DE', self._locale('de'))
        self.assertEqual('he_IL', self._locale('he_IL.UTF-8'))

    def test_the_first_of_several_languages_wins(self):
        self.assertEqual('en_GB', self._locale('en_GB:en:de'))

    def test_a_name_python_cannot_parse_falls_back_on_c(self):
        # locale.normalize() has no entry for a BCP 47 shaped name, and
        # answers with ValueError rather than a locale.
        self.assertEqual('C', self._locale('zh_Hans_CN'))

    def test_the_c_locale_is_reported_as_c(self):
        self.assertEqual('C', self._locale('C'))
        self.assertEqual('C', self._locale('C.UTF-8'))

    def test_an_empty_first_language_is_passed_over(self):
        self.assertEqual('de_DE', self._locale(':de'))

    def test_a_modifier_is_left_out(self):
        self.assertEqual('sr_RS', self._locale('sr_RS@latin'))
        self.assertEqual('de_DE', self._locale('de_DE@euro'))

    def test_the_variables_are_read_in_gettext_s_order(self):
        environment = {'LANGUAGE': '', 'LC_ALL': '', 'LC_MESSAGES': 'fr_FR.UTF-8',
                       'LANG': 'de_DE.UTF-8'}
        with unittest.mock.patch.dict(os.environ, environment):
            self.assertEqual('fr_FR', portability.get_default_locale())
            del os.environ['LC_MESSAGES']
            self.assertEqual('de_DE', portability.get_default_locale())
            del os.environ['LANG']
            self.assertEqual('C', portability.get_default_locale())

    def test_python_s_getdefaultlocale_is_not_needed(self):
        """Pythons 3.12 and 3.13, the floor among them, warn that
        locale.getdefaultlocale() is to be removed; the CI's jobs on 3.12
        printed the warning."""
        with unittest.mock.patch.dict(locale.__dict__):
            del locale.getdefaultlocale
            self.assertEqual('de_DE', self._locale('de'))


class WindowsDefaultLocaleTest(MComixTest):

    """What Windows says the user's display language is."""

    def _locale(self, langid):
        kernel32 = unittest.mock.Mock()
        kernel32.GetUserDefaultUILanguage.return_value = langid
        windll = unittest.mock.Mock(kernel32=kernel32)
        with unittest.mock.patch('sys.platform', 'win32'), \
                unittest.mock.patch('ctypes.windll', windll, create=True):
            return portability.get_default_locale()

    def test_a_language_id_is_turned_into_a_locale_name(self):
        self.assertEqual('en_GB', self._locale(0x0809))

    def test_a_language_id_python_does_not_know_falls_back_on_c(self):
        """A language id missing from Python's table stopped MComix with
        KeyError before it had opened a window.

        0x1000 is LOCALE_CUSTOM_UNSPECIFIED, what Windows answers for a
        display language it has no id of its own for, and no Python has
        it.  K'iche' (0x0486) was the example first: Python 3.14 leaves
        it out, and 3.12, the floor, has it.
        """
        self.assertEqual('C', self._locale(0x1000))


class ProcessAgeTest(MComixTest):

    """How long ago Windows says the process was created."""

    def _age(self, created, now, answered=True):
        def process_times(handle, created_at, *others):
            self.assertEqual(-1 & 0xFFFFFFFFFFFFFFFF, handle.value)
            created_at._obj.value = created
            return answered

        def system_time(now_at):
            now_at._obj.value = now

        kernel32 = unittest.mock.Mock()
        kernel32.GetProcessTimes.side_effect = process_times
        kernel32.GetSystemTimeAsFileTime.side_effect = system_time
        windll = unittest.mock.Mock(kernel32=kernel32)
        with unittest.mock.patch('sys.platform', 'win32'), \
                unittest.mock.patch('ctypes.windll', windll, create=True):
            return portability.seconds_since_process_start()

    def test_the_times_are_counted_in_100_ns(self):
        self.assertEqual(90.5, self._age(10**17, 10**17 + 905_000_000))

    def test_a_process_whose_times_cannot_be_read_has_none(self):
        self.assertIsNone(self._age(0, 0, answered=False))

    def test_elsewhere_it_is_not_known(self):
        with unittest.mock.patch('sys.platform', 'linux'):
            self.assertIsNone(portability.seconds_since_process_start())


class ProcessNameTest(MComixTest):

    """The name the kernel knows MComix by."""

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only')
    def test_the_process_takes_the_name(self):
        name = process_name(self)
        portability.name_process('mcomix-named')
        self.assertEqual('mcomix-named', name())

    def test_elsewhere_the_name_is_left_alone(self):
        with unittest.mock.patch('sys.platform', 'win32'), \
                unittest.mock.patch('builtins.open') as opened:
            portability.name_process('mcomix')
        opened.assert_not_called()

    def test_a_proc_that_cannot_be_written_is_no_error(self):
        with unittest.mock.patch('sys.platform', 'linux'), \
                unittest.mock.patch('builtins.open',
                                    side_effect=PermissionError):
            portability.name_process('mcomix')


class RenameOnceClosedTest(MComixTest):

    """A rename Windows refuses because the file is open is tried again."""

    def _refusal(self, winerror):
        error = PermissionError(13, 'Permission denied')
        if winerror is not None:
            error.winerror = winerror
        return error

    def _rename(self, *answers):
        rename = unittest.mock.Mock(side_effect=answers)
        with unittest.mock.patch('time.sleep') as sleep:
            try:
                portability.rename_once_closed(rename, 'a', 'b')
            finally:
                self.calls = rename.call_count
                self.waits = [call.args[0] for call in sleep.call_args_list]

    def test_a_sharing_violation_is_waited_out(self):
        self._rename(self._refusal(32), self._refusal(32), None)
        self.assertEqual(3, self.calls)
        self.assertEqual([0.01, 0.02], self.waits)

    def test_access_denied_over_an_open_file_is_waited_out(self):
        self._rename(self._refusal(5), None)
        self.assertEqual(2, self.calls)

    def test_a_file_that_stays_open_fails_after_a_second_at_most(self):
        with self.assertRaises(PermissionError):
            self._rename(*[self._refusal(32)] * 7)
        self.assertEqual(7, self.calls)
        self.assertLess(sum(self.waits), 1)

    def test_a_refusal_without_a_windows_error_is_not_tried_again(self):
        with self.assertRaises(PermissionError):
            self._rename(self._refusal(None), None)
        self.assertEqual(1, self.calls)

    def test_other_windows_errors_are_not_tried_again(self):
        with self.assertRaises(PermissionError):
            self._rename(self._refusal(1314), None)
        self.assertEqual(1, self.calls)

    def test_other_errors_are_not_tried_again(self):
        with self.assertRaises(FileNotFoundError):
            self._rename(FileNotFoundError(2, 'No such file'), None)
        self.assertEqual(1, self.calls)


@unittest.skipIf(sys.platform == 'win32',
                 "Windows' colour scheme comes from the registry")
class ColourSchemeTest(MComixTest):

    def _detect(self, connection):
        with unittest.mock.patch.object(Gio, 'bus_get_sync',
                                        return_value=connection):
            return portability.is_system_ui_dark_themed()

    def test_the_portal_saying_dark_is_dark(self):
        self.assertEqual(self._detect(_Connection({'ReadOne': 1})),
                         constants.SystemThemeLightness.DARK)

    def test_the_portal_saying_light_is_light(self):
        self.assertEqual(self._detect(_Connection({'ReadOne': 2})),
                         constants.SystemThemeLightness.LIGHT)

    def test_no_preference_is_unknown(self):
        self.assertEqual(self._detect(_Connection({'ReadOne': 0})),
                         constants.SystemThemeLightness.UNKNOWN)

    def test_a_variant_is_unwrapped(self):
        # Read() wraps the value one deeper than ReadOne() does.
        self.assertEqual(
            self._detect(_Connection({'ReadOne': GLib.Variant('u', 1)})),
            constants.SystemThemeLightness.DARK)

    def test_a_portal_without_read_one_is_asked_for_read(self):
        connection = _Connection({
            'ReadOne': GLib.Error.new_literal(Gio.io_error_quark(), 'no', 0),
            'Read': 1})
        self.assertEqual(self._detect(connection),
                         constants.SystemThemeLightness.DARK)
        self.assertEqual(connection.asked, ['ReadOne', 'Read'])

    def test_no_portal_at_all_is_unknown(self):
        connection = _Connection({
            'ReadOne': GLib.Error.new_literal(Gio.io_error_quark(), 'no', 0),
            'Read': GLib.Error.new_literal(Gio.io_error_quark(), 'no', 0)})
        self.assertEqual(self._detect(connection),
                         constants.SystemThemeLightness.UNKNOWN)

    def test_no_session_bus_is_unknown(self):
        error = GLib.Error.new_literal(Gio.io_error_quark(), 'no bus', 0)
        with unittest.mock.patch.object(Gio, 'bus_get_sync', side_effect=error):
            self.assertEqual(portability.is_system_ui_dark_themed(),
                             constants.SystemThemeLightness.UNKNOWN)


class DescribeDesktopTest(MComixTest):

    """The log's line on the desktop, which a report of how the window
    behaves needs and its reporter may not know (issue 73)."""

    _SESSION = {'XDG_CURRENT_DESKTOP': 'GNOME', 'XDG_SESSION_TYPE': 'wayland'}

    def _describe(self, display, environment, platform='linux',
                  flatpak=False):
        names = ('XDG_CURRENT_DESKTOP', 'XDG_SESSION_DESKTOP',
                 'DESKTOP_SESSION', 'XDG_SESSION_TYPE', 'WAYLAND_DISPLAY')
        cleared = {name: '' for name in names}
        with unittest.mock.patch.dict(os.environ, cleared), \
                unittest.mock.patch.dict(os.environ, environment), \
                unittest.mock.patch.object(sys, 'platform', platform), \
                unittest.mock.patch.object(portability.os.path, 'exists',
                                           return_value=flatpak):
            return portability.describe_desktop(display)

    def test_a_wayland_session_names_the_desktop_and_the_session(self):
        self.assertEqual(
            'Wayland, XDG_CURRENT_DESKTOP=GNOME, XDG_SESSION_TYPE=wayland',
            self._describe('GdkWaylandDisplay', self._SESSION))

    def test_x11_on_a_wayland_session_is_xwayland(self):
        environment = dict(self._SESSION, WAYLAND_DISPLAY='wayland-0')
        self.assertTrue(self._describe('GdkX11Display', environment)
                        .startswith('X11 (Xwayland), '))

    def test_a_flatpak_says_so(self):
        self.assertTrue(self._describe('GdkWaylandDisplay', self._SESSION,
                                       flatpak=True)
                        .endswith(', in a Flatpak'))

    def test_a_bare_x_server_names_only_x11(self):
        self.assertEqual('X11', self._describe('GdkX11Display', {}))

    def test_windows_names_its_version(self):
        with unittest.mock.patch.object(portability.platform, 'platform',
                                        return_value='Windows-11-10.0.26100'):
            self.assertEqual('Windows, Windows-11-10.0.26100',
                             self._describe('GdkWin32Display',
                                            self._SESSION, 'win32'))

    def test_an_unknown_display_is_named_by_its_class(self):
        self.assertTrue(self._describe('GdkOtherDisplay', {})
                        .startswith('GdkOtherDisplay'))

    def test_the_main_window_logs_it(self):
        self.prepare_main_window()
        with self.assertLogs('mcomix', 'INFO') as logs:
            window = main.MainWindow()
            main.set_main_window(window)
            self.addCleanup(close_a_main_window, window)
        expected = 'Desktop: ' + portability.describe_desktop(
            type(window.get_display()).__name__)
        self.assertTrue(any(line.endswith(expected) for line in logs.output),
                        logs.output)


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux tells it')
class FilesystemIdTest(unittest.TestCase):

    """What a file system is known by, as blkid writes it."""

    _UUID = '9133dc95-d1e0-48ac-adbd-ac490304275c'

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.book = os.path.join(folder, 'book.cbz')
        self.links = os.path.join(folder, 'by-uuid')
        os.mkdir(self.links)
        self.records = os.path.join(folder, 'udev')
        os.mkdir(self.records)
        for path in (self.book, os.path.join(self.links, '7BE7-F4C0'),
                     os.path.join(self.links, 'C0047691047689E4')):
            with open(path, 'wb'):
                pass
        self.device = os.makedev(8, 17)
        self.linked = {'7BE7-F4C0': os.makedev(8, 1),
                       'C0047691047689E4': os.makedev(8, 17)}
        #: What the kernel answers each question with; None: it does not.
        self.answers = {}
        self.enterContext(unittest.mock.patch.object(
            portability, '_DEVICES_BY_UUID', self.links))
        self.enterContext(unittest.mock.patch.object(
            portability, '_UDEV_RECORDS', self.records))
        self.enterContext(unittest.mock.patch.object(
            portability.os, 'stat', self._stat))
        self.enterContext(unittest.mock.patch('fcntl.ioctl', self._ioctl))

    def _stat(self, path, **kwargs):
        return unittest.mock.Mock(
            st_dev=self.device,
            st_rdev=self.linked.get(os.path.basename(path), 0))

    def _ioctl(self, opened, question, answer):
        given = self.answers.get(question)
        if given is None:
            raise OSError(errno.ENOTTY, os.strerror(errno.ENOTTY))
        answer[:] = given
        return 0

    def _id(self):
        return portability.filesystem_id(self.book)

    def test_the_kernel_tells_the_uuid(self):
        self.answers[portability._GET_FILESYSTEM_UUID] = \
            b'\x10' + uuid.UUID(self._UUID).bytes
        self.assertEqual(self._UUID, self._id())

    def test_the_kernel_tells_the_serial_number_of_a_fat_drive(self):
        for serial, expected in ((0x7529E9B4, '7529-E9B4'),
                                 (0x0000000A, '0000-000A')):
            with self.subTest(expected):
                self.answers[portability._GET_FAT_VOLUME_ID] = \
                    serial.to_bytes(4, sys.byteorder)
                self.assertEqual(expected, self._id())

    def test_the_links_tell_what_the_kernel_does_not(self):
        """exFAT and NTFS; and a UUID or a number of zeros is none."""
        self.assertEqual('C0047691047689E4', self._id())
        self.answers[portability._GET_FILESYSTEM_UUID] = b'\x10' + bytes(16)
        self.answers[portability._GET_FAT_VOLUME_ID] = bytes(4)
        self.assertEqual('C0047691047689E4', self._id())

    def test_the_links_tell_of_a_folder_that_cannot_be_opened(self):
        self.book += '.missing'
        self.assertEqual('C0047691047689E4', self._id())

    def _record(self, name, content):
        with open(os.path.join(self.records, name), 'wb') as record:
            record.write(content)

    def test_a_sandbox_without_the_links_reads_udev_s_record(self):
        """The Flatpak has no /dev/disk, and is let read /run/udev."""
        os.rename(self.links, self.links + '.away')
        self._record('b8:1', b'E:ID_FS_UUID_ENC=7BE7-F4C0\n')
        self._record('c8:17', b'E:ID_FS_UUID_ENC=7529-E9B4\n')
        self.assertIsNone(self._id(), 'other devices')
        self._record('b8:17',
                     b'S:disk/by-uuid/C0047691047689E4\nI:3745689\n'
                     b'E:ID_FS_LABEL=\xff\nE:ID_FS_UUID=other\n'
                     b'E:ID_FS_UUID_ENC=C0047691047689E4\nV:1\n')
        self.assertEqual('C0047691047689E4', self._id())

    def test_a_record_of_a_drive_without_a_uuid_tells_nothing(self):
        self.linked.clear()
        for record in (b'', b'E:ID_FS_TYPE=exfat\nV:1\n',
                       b'E:ID_FS_UUID_ENC=\n'):
            with self.subTest(record):
                self._record('b8:17', record)
                self.assertIsNone(self._id())

    def test_nothing_tells(self):
        self.linked.clear()
        self.assertIsNone(self._id())
        os.rename(self.links, self.links + '.away')
        self.assertIsNone(self._id(), 'in a sandbox')

    def test_a_file_system_without_a_device_has_none(self):
        """A tmpfs has a new UUID at each start of the system: a book
        deleted from it would be kept for good."""
        self.device = os.makedev(0, 49)
        self.answers[portability._GET_FILESYSTEM_UUID] = \
            b'\x10' + uuid.UUID(self._UUID).bytes
        self.assertIsNone(self._id())

    def test_a_file_that_is_not_there_has_none(self):
        with unittest.mock.patch.object(portability.os, 'stat',
                                        side_effect=FileNotFoundError):
            self.assertIsNone(self._id())

# vim: expandtab:sw=4:ts=4
