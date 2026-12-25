"""Portability functions for MComix."""

import ctypes
import locale
import os
import platform
import sys
import time
import uuid
from collections.abc import Callable

from mcomix import constants


def invalid_filesystem_chars() -> str:
    """List of characters that cannot be used in filenames on the target platform."""
    if sys.platform == "win32":
        return r':*?"<>|' + "".join([chr(i) for i in range(0, 32)])
    else:
        return ""


#: The windowing system each of GDK's display classes talks to.
_WINDOWING = {
    'GdkWaylandDisplay': 'Wayland',
    'GdkX11Display': 'X11',
    'GdkWin32Display': 'Windows',
    'GdkMacosDisplay': 'macOS',
    'GdkBroadwayDisplay': 'Broadway',
}

#: What a free desktop session says of itself, in the order logged.
_SESSION_VARIABLES = ('XDG_CURRENT_DESKTOP', 'XDG_SESSION_DESKTOP',
                      'DESKTOP_SESSION', 'XDG_SESSION_TYPE')


def describe_desktop(display: str) -> str:
    """One line on the desktop MComix runs on, for the log: the windowing
    system GDK talks to, named from the class of its display (<display>,
    such as 'GdkWaylandDisplay'), then what the system or the session
    says of itself.

    A report of how the window behaves (the pointer, fullscreen, the
    title bar) depends on these more than on anything else, and the
    reporter does not always know them.
    """
    parts = [_WINDOWING.get(display, display)]
    if sys.platform == 'win32':
        parts.append(platform.platform())
    elif sys.platform == 'darwin':
        parts.append('macOS ' + platform.mac_ver()[0])
    else:
        if display == 'GdkX11Display' and os.environ.get('WAYLAND_DISPLAY'):
            parts[0] = 'X11 (Xwayland)'
        parts.extend(f'{name}={os.environ[name]}'
                     for name in _SESSION_VARIABLES if os.environ.get(name))
        if os.path.exists('/.flatpak-info'):
            parts.append('in a Flatpak')
    return ', '.join(parts)


#: The variables that name the language of messages, in the order
#: gettext reads them.
_LANGUAGE_VARIABLES = ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")


def get_default_locale() -> str:
    """Gets the user's default locale."""
    if sys.platform == "win32":
        windll = ctypes.windll.kernel32
        code = windll.GetUserDefaultUILanguage()
        # Python's table leaves out some of the languages Windows can be
        # displayed in, such as K'iche' (0x0486).
        return locale.windows_locale.get(code, "C")
    # What locale.getdefaultlocale() did with these variables, which
    # Pythons 3.12 and 3.13 warn is to be removed: the first that is set,
    # of LANGUAGE its first language, made a full name by
    # locale.normalize() and taken without its encoding and modifier.
    for variable in _LANGUAGE_VARIABLES:
        value = os.environ.get(variable, "")
        if variable == "LANGUAGE":
            value = next((name for name in value.split(":") if name), "")
        if value:
            break
    else:
        return "C"
    name = locale.normalize(value).partition("@")[0]
    if "." in name:
        return name.partition(".")[0]
    # Either "C" itself, or a name locale.normalize() has no entry for,
    # such as the BCP 47 shaped zh_Hans_CN. Nothing better than "C" is
    # known.
    return "C"


def name_process(name: str) -> None:
    """Give this process the name ps, top and pkill know it by, on Linux.

    The kernel names a process after the file it executes: "mcomix" for
    the script a launcher or a shell runs, but "python3" for an MComix
    started as the interpreter given the script or the package, as
    process.launch_mcomix() starts the one a new window opens in.  The
    kernel keeps the first 15 bytes.  Elsewhere, and where /proc cannot
    be written, the name stays as it is.
    """
    if not sys.platform.startswith('linux'):
        return
    try:
        with open('/proc/self/comm', 'w', encoding='utf-8') as comm:
            comm.write(name)
    except OSError:
        pass


#: The kernel's questions for the UUID of a file system
#: (FS_IOC_GETFSUUID, <linux/fs.h>: a length and 16 bytes) and for the
#: serial number of a FAT one (FAT_IOCTL_GET_VOLUME_ID,
#: <linux/msdos_fs.h>: 32 bits).
_GET_FILESYSTEM_UUID = 0x80111500
_GET_FAT_VOLUME_ID = 0x80047213
#: Where udev links each block device by the UUID of what is on it.
_DEVICES_BY_UUID = '/dev/disk/by-uuid'
#: Where udev keeps what it knows of each device, a block device in
#: b<major>:<minor>: a line for each property, E:<name>=<value>.
_UDEV_RECORDS = '/run/udev/data'
#: The property udev names the link after.
_UUID_PROPERTY = b'E:ID_FS_UUID_ENC='


def filesystem_id(path: str) -> str | None:
    """What the file system <path> lies on is known by wherever it is
    plugged in, on Linux: its UUID, or the serial number FAT, exFAT and
    NTFS have in its place, as blkid writes them.

    None elsewhere, where the system does not tell, and for a file
    system without a block device of its own: a tmpfs has a new UUID
    each time it is mounted.  The kernel is asked first, since it
    answers in any sandbox; it knows no answer for exFAT and NTFS, which
    only udev tells: by its links in /dev/disk or, in Flatpak's sandbox,
    which has none, by its records, which the manifest lets MComix read.
    """
    if not sys.platform.startswith('linux'):
        return None
    try:
        device = os.stat(path).st_dev
    except (OSError, ValueError):
        return None
    if os.major(device) == 0:
        return None
    return (_filesystem_id_from_kernel(path)
            or _filesystem_id_from_udev_links(device)
            or _filesystem_id_from_udev_record(device))


def _filesystem_id_from_kernel(path: str) -> str | None:
    """filesystem_id() as the kernel tells it, or None."""
    if not sys.platform.startswith('linux'):
        return None
    import fcntl
    try:
        opened = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        answer = bytearray(17)
        try:
            fcntl.ioctl(opened, _GET_FILESYSTEM_UUID, answer)
        except OSError:
            pass
        else:
            if answer[0] == 16 and any(answer[1:]):
                return str(uuid.UUID(bytes=bytes(answer[1:])))
        answer = bytearray(4)
        try:
            fcntl.ioctl(opened, _GET_FAT_VOLUME_ID, answer)
        except OSError:
            return None
        serial = int.from_bytes(answer, sys.byteorder)
        return '%04X-%04X' % divmod(serial, 1 << 16) if serial else None
    finally:
        os.close(opened)


def _filesystem_id_from_udev_links(device: int) -> str | None:
    """filesystem_id() as udev's links name block device <device>, or
    None."""
    try:
        names = os.listdir(_DEVICES_BY_UUID)
    except OSError:
        return None
    for name in names:
        try:
            if os.stat(os.path.join(_DEVICES_BY_UUID, name)).st_rdev == device:
                return name
        except OSError:
            # Unplugged since the folder was read.
            continue
    return None


def _filesystem_id_from_udev_record(device: int) -> str | None:
    """filesystem_id() as udev's record of block device <device> has it,
    or None."""
    record = f'b{os.major(device)}:{os.minor(device)}'
    try:
        with open(os.path.join(_UDEV_RECORDS, record), 'rb') as lines:
            for line in lines:
                if line.startswith(_UUID_PROPERTY):
                    return os.fsdecode(
                        line.removeprefix(_UUID_PROPERTY).strip()) or None
    except OSError:
        pass
    return None


def seconds_since_process_start() -> float | None:
    """How long ago, by the system's clock, this process was created.

    Known on Windows only, where MComix.exe loads its DLLs before any
    Python runs; None elsewhere.
    """
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        # FILETIMEs, counted in 100 ns, read as the 64-bit numbers they are.
        created, exited, kernel, user, now = (ctypes.c_uint64() for _ in range(5))
        # The handle GetCurrentProcess() answers with, as a pointer:
        # ctypes would pass the int it returns as 32 bits.
        this_process = ctypes.c_void_p(-1)
        if not kernel32.GetProcessTimes(this_process, ctypes.byref(created),
                                        ctypes.byref(exited), ctypes.byref(kernel),
                                        ctypes.byref(user)):
            return None
        kernel32.GetSystemTimeAsFileTime(ctypes.byref(now))
        return (now.value - created.value) / 10_000_000
    return None


# What Windows answers a rename or removal of a file that is open, in
# this process or another: ERROR_SHARING_VIOLATION, and
# ERROR_ACCESS_DENIED from os.replace() over one.
_WINDOWS_ERRORS_OF_AN_OPEN_FILE = frozenset((5, 32))
# The seconds waited before each attempt after the first: under one in all.
_WAITS_FOR_AN_OPEN_FILE = (0.01, 0.02, 0.05, 0.1, 0.2, 0.4)


def once_closed(attempt: Callable[[], None]) -> None:
    """Call <attempt>, a rename or removal of a file, until Windows lets
    it through.

    Windows refuses to rename or remove a file that something has open,
    where Linux lets it go.  The thumbnail bar reading a page again, a
    virus scanner or Explorer's preview holds a file for a moment, so
    the attempt is made again for up to a second, and then fails as its
    last try does.
    """
    for wait in _WAITS_FOR_AN_OPEN_FILE:
        try:
            attempt()
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in _WINDOWS_ERRORS_OF_AN_OPEN_FILE:
                raise
        time.sleep(wait)
    attempt()


def rename_once_closed(rename: Callable[[str, str], None], source: str,
                       target: str) -> None:
    """Rename <source> to <target> with <rename>, os.rename or os.replace,
    trying again while Windows holds it open (once_closed())."""
    once_closed(lambda: rename(source, target))


def is_system_ui_dark_themed() -> constants.SystemThemeLightness:
    """Determine if the system is configured to use a dark theme by default."""
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
            ) as personalize_handle:
                _, values_count, _ = winreg.QueryInfoKey(personalize_handle)
                for key_index in range(values_count):
                    key_name, key_value, _ = winreg.EnumValue(
                        personalize_handle, key_index
                    )

                    if key_name == "AppsUseLightTheme":
                        if key_value == 0:
                            return constants.SystemThemeLightness.DARK
                        else:
                            return constants.SystemThemeLightness.LIGHT

                return constants.SystemThemeLightness.LIGHT
        except OSError:
            return constants.SystemThemeLightness.UNKNOWN
    return _colour_scheme_from_portal()


#: Where a freedesktop session keeps the colour scheme, and how long to
#: wait for the answer.  It is one round trip on a healthy session.
_APPEARANCE_NAMESPACE = "org.freedesktop.appearance"
_PORTAL_TIMEOUT_MS = 1000
#: What the portal answers with.
_PORTAL_NO_PREFERENCE, _PORTAL_DARK, _PORTAL_LIGHT = range(3)


def _colour_scheme_from_portal() -> constants.SystemThemeLightness:
    """Ask the desktop portal which colour scheme the session prefers.

    This is where a Wayland desktop keeps the setting.  GTK4 reads the
    portal for settings of its own, but does not turn a dark colour
    scheme into gtk-application-prefer-dark-theme by itself - libadwaita
    is what usually does that - so a plain GTK4 program stays light
    unless it asks.
    """
    from gi.repository import Gio, GLib

    try:
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error:
        return constants.SystemThemeLightness.UNKNOWN

    arguments = GLib.Variant("(ss)", (_APPEARANCE_NAMESPACE, "color-scheme"))
    for method in ("ReadOne", "Read"):
        # ReadOne is the newer of the two; a portal that predates it
        # answers Read instead, wrapped in one more variant.
        try:
            answer = connection.call_sync(
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.Settings",
                method, arguments, None, Gio.DBusCallFlags.NONE,
                _PORTAL_TIMEOUT_MS, None)
        except GLib.Error:
            continue
        value = answer.unpack()[0]
        while isinstance(value, GLib.Variant):
            value = value.unpack()
        if value == _PORTAL_DARK:
            return constants.SystemThemeLightness.DARK
        if value == _PORTAL_LIGHT:
            return constants.SystemThemeLightness.LIGHT
        return constants.SystemThemeLightness.UNKNOWN

    return constants.SystemThemeLightness.UNKNOWN


# vim: expandtab:sw=4:ts=4
