"""process.py - Process spawning module."""

import ctypes
import errno
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import IO


NULL = subprocess.DEVNULL
PIPE = subprocess.PIPE
STDOUT = subprocess.STDOUT

# What subprocess accepts for a standard stream: one of the constants
# above, an open file, or None to inherit the caller's stream.
type Redirect = int | IO[bytes] | None


#: What every program MComix runs is started with: on Windows,
#: CREATE_NO_WINDOW, so that a console program such as unrar or 7z does
#: not open a console window of its own; nothing elsewhere.
CREATIONFLAGS = 0x08000000 if sys.platform == 'win32' else 0


# Cannot spawn processes with PythonW/Win32 unless stdin
# and stderr are redirected to a pipe/devnull as well.
def call(args: Sequence[str | bytes], stdin: Redirect = NULL,
         stdout: Redirect = NULL, stderr: Redirect = NULL,
         workdir: str | None = None,
         env: Mapping[str, str] | None = None) -> bool:
    """Run <args> and say whether it succeeded.

    <workdir> is the directory it runs in, which is what an archiver
    that names its entries after the files it is given needs: the names
    are then the ones under that directory.  <env> is its environment,
    MComix' own where none is given.
    """
    return subprocess.call(args, stdin=stdin, stdout=stdout,
                           stderr=stderr, cwd=workdir, env=env,
                           creationflags=CREATIONFLAGS) == 0


def popen(args: Sequence[str | bytes], stdin: Redirect = NULL,
          stdout: Redirect = PIPE, stderr: Redirect = NULL,
          workdir: str | None = None,
          env: Mapping[str, str] | None = None) -> subprocess.Popen[bytes]:
    """Start <args>, in <workdir> and with <env> if they are given."""
    return subprocess.Popen(args, stdin=stdin,
                            stdout=stdout, stderr=stderr, cwd=workdir,
                            env=env, creationflags=CREATIONFLAGS)


#: The programs started and left to run on their own, until each has
#: ended and been collected.
_left_running: list[subprocess.Popen[bytes]] = []


def leave_running(program: subprocess.Popen[bytes]) -> None:
    """Have <program>, which nothing waits for, collected once it ends."""
    _left_running.append(program)
    # It may have ended already, its signal come and gone.
    collect_ended()


def collect_ended(*_signal: object) -> None:
    """Collect the programs left running that have ended, which would
    stay zombies otherwise: run.py's handler of SIGCHLD.

    Each is asked after by itself.  os.waitpid(-1) would take any child
    there is, also one another thread is just waiting for: subprocess
    then finds none and reports success, whatever the program said.
    """
    _left_running[:] = [program for program in _left_running
                        if program.poll() is None]


def find_executable(candidates: Iterable[str], workdir: str | None = None,
                    is_valid_candidate: Callable[[str], bool] | None = None) -> str | None:
    """ Find executable in path.

    Return an absolute path to a valid executable or None.

    <workdir> default to the current working directory if not set.

    <is_valid_candidate> is an optional function that must return True
    if the path passed in argument is a valid candidate (to check for
    version number, symlinks to an unsupported variant, etc...).

    If a candidate has a directory component,
    it will be checked relative to <workdir>.

    On Windows:

    - '.exe' will be appended to each candidate if not already, except
      to the name of a batch file, which is found as it is

    - MComix executable directory is prepended to the path on Windows
      (to support embedded tools/executables in the distribution).

    - <workdir> is not searched, as it is not on Unix: a book opened
      from Explorer has its own folder as the working directory, and a
      7z.exe or unrar.exe downloaded beside it would have been the one
      run.

    On Unix:

    - a valid candidate must have execution right

    """
    if workdir is None:
        workdir = os.getcwd()
    workdir = os.path.abspath(workdir)

    # os.defpath where PATH is not set at all, as shutil.which() does:
    # MComix started from a service or a bare environment stopped with
    # KeyError the first time it looked for 7z or unrar.
    search_path = os.environ.get('PATH', os.defpath).split(os.pathsep)
    if sys.platform == 'win32':
        search_path.insert(0, _exe_dir)

    def is_valid_exe(exe: str) -> bool:
        return os.path.isfile(exe) and os.access(exe, os.R_OK | os.X_OK)

    if is_valid_candidate is None:
        is_valid = is_valid_exe
    else:
        def is_valid(exe: str) -> bool:
            return is_valid_exe(exe) and is_valid_candidate(exe)

    for name in candidates:

        # On Windows, must end with '.exe', or name a batch file
        if sys.platform == 'win32':
            if not name.endswith('.exe') and not is_batch_file(name):
                name = name + '.exe'

        # Absolute path?
        if os.path.isabs(name):
            if is_valid(name):
                return name

        # Does candidate have a directory component?
        elif os.path.dirname(name):
            # Yes, check relative to working directory.
            path = os.path.normpath(os.path.join(workdir, name))
            if is_valid(path):
                return path

        # Look in search path.
        else:
            for directory in search_path:
                path = os.path.abspath(os.path.join(directory, name))
                if is_valid(path):
                    return path

    return None


def is_batch_file(path: str) -> bool:
    """Whether Windows runs <path> through cmd.exe.

    It drops dots and spaces from the end of a name before it opens the
    file, so "tool.bat ." is a batch file as well.
    """
    return path.rstrip('. ').lower().endswith(('.bat', '.cmd'))


#: An argument cmd.exe reads as it is, without quotes.
_PLAIN_ARGUMENT = re.compile(r'[\w#$*+\-./:?@\\]+')

#: What cmd.exe replaces by nothing: the empty part of the variable "cd",
#: which is always set.  Before a "%", it keeps that one from beginning
#: the name of a variable; between quotes nothing else does.
_NO_VARIABLE = '%%cd:~,'


def _batch_argument(arg: str) -> str:
    """Write <arg> so that cmd.exe hands it to a batch file as text."""
    if any(c in arg for c in '\r\n\0'):
        raise ValueError('a line break cannot be passed to a batch file')
    if _PLAIN_ARGUMENT.fullmatch(arg) and not arg.endswith('\\'):
        return arg
    # A quotation mark is doubled, and the backslashes before one, the
    # closing one included, are too, for the programs the file runs.
    arg = re.sub(r'(\\*)"', r'\1\1""', arg)
    arg = re.sub(r'(\\+)$', r'\1\1', arg)
    return '"%s"' % arg.replace('%', _NO_VARIABLE + '%')


def windows_command_line(cmd: Sequence[str], exe: str | None) -> str:
    """The line Windows is given to run <cmd>, whose program
    find_executable() found at <exe>.

    Windows runs a batch file through cmd.exe, which reads the line by
    rules of its own: with the quotes subprocess.list2cmdline() writes,
    "&" in the name of a page began a second command, and "%NAME%" was
    replaced.  So the line for cmd.exe is written here, the way Rust's
    standard library does it.
    """
    if exe is None or not is_batch_file(exe):
        return subprocess.list2cmdline(cmd)
    # The outermost quotes are the ones "/c" takes off.  The switches
    # turn on what _NO_VARIABLE needs, and turn off "!NAME!".
    script = os.path.abspath(exe).replace('%', _NO_VARIABLE + '%')
    return 'cmd.exe /e:ON /v:OFF /c "%s"' % ' '.join(
        ['"%s"' % script, *map(_batch_argument, cmd[1:])])


if sys.platform == 'win32':

    _exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))

    def _command_prompt() -> str:
        """The path of Windows' own cmd.exe."""
        folder = ctypes.create_unicode_buffer(260)
        ctypes.windll.kernel32.GetSystemDirectoryW(folder, len(folder))
        return os.path.join(folder.value, 'cmd.exe')

    def Win32Popen(cmd: Sequence[str], workdir: str | None = None) -> int:
        """Start <cmd> on its own, in <workdir> if one is given, and
        return its process id.

        What sets this apart from popen() is that the program is looked
        up with find_executable() - MComix' own directory first, then
        PATH, with '.exe' added - and started with the console window it
        asks for and none of MComix' handles, where popen() hides the
        console and redirects the standard streams.  With no stream
        redirected, subprocess hands the new process no handle at all.

        A batch file that is not found is an error here: Windows would
        look for it in MComix' working directory too, which may be the
        folder of a downloaded book, and would run it without the
        quoting of windows_command_line().
        """
        exe = find_executable((cmd[0],), workdir=workdir)
        line = windows_command_line(cmd, exe)
        if is_batch_file(exe or cmd[0]):
            if exe is None:
                raise FileNotFoundError(
                    errno.ENOENT, os.strerror(errno.ENOENT), cmd[0])
            exe = _command_prompt()
        # Not CREATIONFLAGS: a console program the reader runs, such as
        # a script, shows its console.
        return subprocess.Popen(line, executable=exe, cwd=workdir,
                                creationflags=0).pid


def mcomix_command() -> list[str]:
    """How to start another MComix, given how this one was started.

    A frozen build is one executable and takes its arguments directly.
    Everything else is the interpreter running either a script or a
    package: sys.argv[0] names the script an installed entry point or
    mcomixstarter.py was reached by, but names mcomix/__main__.py once
    "python -m mcomix" is what started the program - and running that
    file as a script fails, its relative imports having no package to
    resolve against.
    """
    if getattr(sys, 'frozen', False):
        return [sys.executable]
    spec = getattr(sys.modules['__main__'], '__spec__', None)
    if spec is not None and spec.parent:
        return [sys.executable, '-m', spec.parent]
    return [sys.executable, os.path.abspath(sys.argv[0])]


def launch_mcomix(path: "str | None" = None, page: int = 0,
                  member: "str | None" = None) -> None:
    """Open <path> in an MComix of its own, at <page> if one is given.

    <member> is the name within the archive at <path> of the file of that
    page, which the new program finds the page by where the archive
    still has it, wherever its sort order has put it.

    The new program is passed the file the way the command line would
    pass it, so a file that has gone missing is reported by the reader
    that was asked to show it, as it would be from a shell.  With no
    path it starts as a launcher would start it, on whatever the
    preferences say to open; a page without a file to find it in is
    nothing to pass on.
    """
    # A window of its own is what was asked for, whatever "single
    # instance" would do with a file opened from outside.
    command = mcomix_command() + ['--new-window']
    if path is not None:
        if page:
            command += ['--page', str(page)]
        if member is not None:
            command += ['--page-member', member]
        command.append(path)
    # It runs on its own from here.
    if sys.platform == 'win32':
        Win32Popen(command)
    else:
        leave_running(popen(command, stdout=NULL))


# vim: expandtab:sw=4:ts=4
