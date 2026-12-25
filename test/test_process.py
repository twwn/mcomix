
import ast
import contextlib
import importlib.machinery
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest.mock

from . import MComixTest, wait_for

from mcomix import process


def _create_file(path, rights='r'):
    mode = 0
    for r, m in (
        ('r', stat.S_IRUSR),
        ('w', stat.S_IWUSR),
        ('x', stat.S_IXUSR),
    ):
        if r in rights:
            mode |= m
    dir = os.path.dirname(path)
    if not os.path.exists(dir):
        os.makedirs(dir)
    open(path, 'w+b').close()
    os.chmod(path, mode)


def _create_tree(root, entries):
    for name, rights in entries:
        full_path = os.path.join(root, name)
        _create_file(full_path, rights)


class ProcessTest(MComixTest):

    @unittest.skipIf(sys.platform == 'win32', 'os.defpath holds no sh there')
    def test_with_no_path_set_the_default_one_is_searched(self):
        environ = {name: value for name, value in os.environ.items()
                   if name != 'PATH'}
        with unittest.mock.patch.dict(os.environ, environ, clear=True):
            found = process.find_executable(('sh',))
        self.assertIsNotNone(found)
        self.assertIn(os.path.dirname(found), os.defpath.split(os.pathsep))

    def test_on_windows_a_program_in_the_working_directory_is_not_run(self):
        """Explorer opens a book with its folder as the working
        directory, where a downloaded 7z.exe would have come first."""
        root_dir = os.path.abspath(tempfile.mkdtemp(dir=self.tmp_dir))
        _create_tree(root_dir, (('7z.exe', 'rx'), ('path/7z.exe', 'rx')))
        self.enterContext(unittest.mock.patch.object(sys, 'platform', 'win32'))
        self.enterContext(unittest.mock.patch.object(
            process, '_exe_dir', os.path.join(root_dir, 'mcomix'),
            create=True))
        self.enterContext(unittest.mock.patch.dict(
            os.environ, PATH=os.path.join(root_dir, 'path')))
        self.enterContext(contextlib.chdir(root_dir))
        self.assertEqual(os.path.join(root_dir, 'path', '7z.exe'),
                         process.find_executable(('7z',)))

    def test_on_windows_a_batch_file_is_found_by_its_own_name(self):
        """It was looked for with '.exe' added, and one that runs was
        called no valid executable."""
        root_dir = os.path.abspath(tempfile.mkdtemp(dir=self.tmp_dir))
        _create_tree(root_dir, (
            ('here.bat', 'rx'), ('path/one.bat', 'rx'), ('path/two.CMD', 'rx'),
            ('path/three.exe', 'rx')))
        self.enterContext(unittest.mock.patch.object(sys, 'platform', 'win32'))
        self.enterContext(unittest.mock.patch.object(
            process, '_exe_dir', os.path.join(root_dir, 'mcomix'),
            create=True))
        self.enterContext(unittest.mock.patch.dict(
            os.environ, PATH=os.path.join(root_dir, 'path')))
        self.enterContext(contextlib.chdir(root_dir))
        for name in ('one.bat', 'two.CMD'):
            with self.subTest(name):
                self.assertEqual(os.path.join(root_dir, 'path', name),
                                 process.find_executable((name,)))
        self.assertIsNone(process.find_executable(('one',)))
        self.assertIsNone(process.find_executable(('three.bat',)))
        # Not out of the working directory, as no program is.
        self.assertIsNone(process.find_executable(('here.bat',)))

    def test_find_executable(self):
        root_dir = os.path.abspath(tempfile.mkdtemp(dir=self.tmp_dir))

        if 'win32' == sys.platform:
            self.enterContext(
                unittest.mock.patch.object(process, '_exe_dir', 'dir4'))
            tree = (
                ('bin1.exe', 'rx'),
                ('bin3.exe', 'rx'),
                ('dir1/bin1.exe', 'rx'),
                ('dir1/bin2', 'rx'),
                ('dir2/bin1.exe', 'rx'),
                ('dir3/bin2.exe', 'rx'),
                ('dir3/bin4.exe', 'rx'),
                ('dir3/dir/bin2.exe', 'rx'),
                ('dir4/bin4.exe', 'rx'),
                ('dir4/bin5.exe', 'rx'),
            )
            tests = (
                # Absolute path, unchanged.
                ([sys.executable], None, sys.executable),
                # Same without .exe extension.
                ([sys.executable[:-4]], None, sys.executable),
                # Must still be valid, though...
                (['C:/invalid/invalid'], None, None),
                # bin1 in workdir should not be picked up.
                (['bin1.exe'], None, 'dir1/bin1.exe'),
                (['bad', 'bin1.exe'], None, 'dir1/bin1.exe'),
                # Same without .exe extension.
                (['bin1'], None, 'dir1/bin1.exe'),
                # bin2 in dir1 or bin2 @ind dir3 should not be picked up.
                (['bin2'], None, 'dir3/bin2.exe'),
                # Candidate with a directory component.
                (['./bin3'], None, 'bin3.exe'),
                # And a custom working directory.
                (['dir/bin2'], 'dir3', 'dir3/dir/bin2.exe'),
                # Check main executable directory is searched too.
                # (with higher priority than PATH)
                (['bin4'], None, 'dir4/bin4.exe'),
                # Whatever the working directory.
                (['bin4'], 'dir3', 'dir4/bin4.exe'),
            )
        else:
            tree = (
                ('bin1', 'rx'),
                ('bin3', 'rx'),
                ('dir1/bin1', 'rx'),
                ('dir1/bin2', 'r '),
                ('dir2/bin1', 'rx'),
                ('dir2/bin2', '  '),
                ('dir3/bin1', 'rx'),
                ('dir3/bin2', 'rx'),
                ('dir3/bin3', 'r '),
                ('dir3/bin4', 'rx'),
                ('dir3/dir/bin2', 'rx'),
                ('dir3/dir/bin3', 'rw '),
            )
            tests = (
                # Absolute path, unchanged.
                (['/bin/true'], None, '/bin/true'),
                # Must still be valid, though...
                (['/invalid/invalid'], None, None),
                # bin1 in workdir should not be picked up.
                (['bin1'], None, 'dir1/bin1'),
                # Check all candidates.
                (['bad', 'bin1'], None, 'dir1/bin1'),
                # bin2 in dir1 should not be picked up (not executable).
                (['bin2'], None, 'dir3/bin2'),
                # Same with bin3.
                (['bin3'], None, None),
                # Candidate with a directory component.
                (['./bin3'], None, 'bin3'),
                # And a custom working directory.
                (['dir/bin2'], 'dir3', 'dir3/dir/bin2'),
                # But must still be valid...
                (['dir/bin3'], 'dir3', None),
            )

        _create_tree(root_dir, tree)
        self.enterContext(unittest.mock.patch.dict(
            os.environ, PATH=os.pathsep.join(('dir1', 'dir2', 'dir3'))))
        self.enterContext(contextlib.chdir(root_dir))

        for candidates, workdir, expected in tests:
            if expected is not None:
                expected = os.path.normpath(os.path.join(root_dir, expected))
            with self.subTest(candidates=candidates, workdir=workdir):
                self.assertEqual(
                    expected,
                    process.find_executable(candidates, workdir=workdir))

    @unittest.skipIf(sys.platform == 'win32', 'file names are UTF-16 there, '
                     'with no bytes to escape')
    def test_an_argument_the_locale_cannot_encode(self):
        """ Paths read from the filesystem carry undecodable bytes as
        surrogate escapes, and those must reach the spawned process
        unchanged rather than raising while the argument vector is built. """
        name = 'a\udcffb'
        with tempfile.TemporaryDirectory(prefix='surrogate.') as tmp_dir:
            path = os.path.join(tmp_dir, name)
            proc = process.popen(('/bin/cp', '/dev/null', path))
            proc.stdout.close()
            self.assertEqual(0, proc.wait())
            self.assertEqual([name], os.listdir(tmp_dir))

    def test_a_candidate_is_found_only_where_it_runs_and_is_accepted(self):
        folder = os.path.abspath(tempfile.mkdtemp(dir=self.tmp_dir))
        name = 'tool.exe' if sys.platform == 'win32' else 'tool'
        _create_file(os.path.join(folder, name), 'rx')
        self.enterContext(unittest.mock.patch.dict(os.environ, PATH=folder))
        asked = []

        def accept(answer):
            def candidate(path):
                asked.append(path)
                return answer
            return candidate

        found = os.path.join(folder, name)
        self.assertEqual(found, process.find_executable(
            ('tool',), is_valid_candidate=accept(True)))
        self.assertEqual([found], asked)
        self.assertIsNone(process.find_executable(
            ('tool',), is_valid_candidate=accept(False)))

    @unittest.skipIf(sys.platform == 'win32', 'every file is runnable there')
    def test_an_accepted_candidate_still_has_to_run(self):
        folder = os.path.abspath(tempfile.mkdtemp(dir=self.tmp_dir))
        _create_file(os.path.join(folder, 'tool'), 'r')
        self.enterContext(unittest.mock.patch.dict(os.environ, PATH=folder))
        self.assertIsNone(process.find_executable(
            ('tool',), is_valid_candidate=lambda path: True))


#: A child that writes where it runs, what its environment says, what it
#: was handed and something on its error stream.
_REPORTER = ("import os, sys; sys.stdout.write(os.getcwd() + '|' + "
             "os.environ.get('MCOMIX_PROBE', '') + '|' + sys.stdin.read()); "
             "sys.stderr.write('complaint')")


#: Names a page can have on Windows that cmd.exe would act on, and
#: arguments a reader can type.
_NAMES_FOR_A_BATCH_FILE = (
    'a&echo.INJECTED>hit.txt&.jpg', 'a&calc.jpg', '100%.jpg',
    '%PATH%.jpg', '%PATH:~0,3%&echo.INJECTED>hit.txt&.jpg', '%1%%cd%.jpg',
    '!PATH!.jpg', '^&^.jpg', "(a) 'b', c=d; e.jpg", 'two words & more.jpg',
    'C:\\some & folder\\', '\u732b & \u72ac.jpg', '--size=1,2', 'plain.jpg', '')


class WindowsCommandLineTest(MComixTest):

    """The line a command of "Open with" is run by on Windows."""

    def test_a_program_is_given_the_line_subprocess_writes(self):
        cmd = ['x', 'a&b.jpg', 'two words', 'say "hi"', 'end\\', '']
        for exe in ('/bin/x.exe', None):
            with self.subTest(exe):
                self.assertEqual(subprocess.list2cmdline(cmd),
                                 process.windows_command_line(cmd, exe))

    def test_a_batch_file_is_told_by_its_name(self):
        for name in ('x.bat', 'X.BAT', 'x.cmd', 'x.exe.Cmd', 'x.bat. .'):
            with self.subTest(name):
                self.assertTrue(process.is_batch_file(name))
        for name in ('x', 'x.exe', 'bat', 'x.bat.exe', 'x.bat/y', 'x.bats'):
            with self.subTest(name):
                self.assertFalse(process.is_batch_file(name))

    def test_what_a_batch_file_is_handed_is_quoted_for_the_shell(self):
        script = os.path.abspath(os.path.join('a & %b%', 'x.bat'))
        line = process.windows_command_line(
            ['x.bat', 'plain-1.jpg', 'a&b.jpg', '%PATH%', '', 'say "hi"',
             'back\\"slash', 'C:\\end\\', 'C:\\in\\side', 'a\u00a0b'],
            script)
        self.assertEqual(
            'cmd.exe /e:ON /v:OFF /c ""%s" plain-1.jpg "a&b.jpg" '
            '"%%%%cd:~,%%PATH%%%%cd:~,%%" "" "say ""hi""" '
            '"back\\\\""slash" "C:\\end\\\\" C:\\in\\side "a\u00a0b""'
            % script.replace('%', '%%cd:~,%'), line)

    def test_a_line_break_is_refused(self):
        """cmd.exe ends the line at one."""
        for arg in ('a\nb', 'a\rb', 'a\0b'):
            with self.subTest(arg), self.assertRaises(ValueError):
                process.windows_command_line(['x.bat', arg], 'x.bat')

    @unittest.skipUnless(sys.platform == 'win32', 'cmd.exe is Windows only')
    def test_no_name_runs_or_is_replaced_in_a_batch_file(self):
        folder = tempfile.mkdtemp(prefix='a & %PATH% ', dir=self.tmp_dir)
        reporter = os.path.join(folder, 'report.py')
        with open(reporter, 'w', encoding='utf-8') as stream:
            stream.write('import json, sys\n'
                         'with open("part", "w") as stream:\n'
                         '    json.dump(sys.argv[1:], stream)\n')
        script = os.path.join(folder, 'handed on.bat')
        with open(script, 'w', encoding='ascii') as stream:
            stream.write('@"%s" "%%~dp0report.py" %%*\n'
                         '@move /y part done >nul\n' % sys.executable)
        done = os.path.join(folder, 'done')
        for name in _NAMES_FOR_A_BATCH_FILE:
            with self.subTest(name):
                process.Win32Popen([script, '-x', name, 'last'], folder)
                self.assertTrue(wait_for(
                    lambda: os.path.isfile(done), seconds=20))
                with open(done) as stream:
                    self.assertEqual(['-x', name, 'last'], json.load(stream))
                self.assertTrue(wait_for(lambda: _removed(done), seconds=20))
        self.assertEqual({'report.py', 'handed on.bat'},
                         set(os.listdir(folder)))
        self.assertTrue(wait_for(lambda: _removed(folder), seconds=20))

    @unittest.skipUnless(sys.platform == 'win32', 'Win32Popen is Windows only')
    def test_a_batch_file_beside_the_book_is_not_run(self):
        """Windows itself looks in the working directory, which is the
        book's folder when Explorer opened it."""
        folder = tempfile.mkdtemp(dir=self.tmp_dir)
        with open(os.path.join(folder, 'mcomix-tool.bat'), 'w') as stream:
            stream.write('@echo ran>ran\n')
        with contextlib.chdir(folder), \
                self.assertRaises(FileNotFoundError):
            process.Win32Popen(['mcomix-tool.bat'])


def _removed(path):
    """Remove <path>, which Windows keeps while a process uses it."""
    try:
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
    except OSError:
        return False
    return True


class StreamsTest(MComixTest):

    """call() and popen() hand the child the streams, the folder and
    the environment they are given."""

    def _assert_reported(self, folder, out, err):
        where, probe, given = out.decode().split('|')
        self.assertTrue(os.path.samefile(folder, where), where)
        self.assertEqual(('set', 'handed'), (probe, given))
        self.assertEqual(b'complaint', err)

    def test_popen(self):
        folder = tempfile.mkdtemp(dir=self.tmp_dir)
        child = process.popen(
            [sys.executable, '-c', _REPORTER], stdin=process.PIPE,
            stdout=process.PIPE, stderr=process.PIPE, workdir=folder,
            env=dict(os.environ, MCOMIX_PROBE='set'))
        out, err = child.communicate(b'handed', timeout=60)
        self._assert_reported(folder, out, err)

    def test_call(self):
        folder = tempfile.mkdtemp(dir=self.tmp_dir)
        given = os.path.join(self.tmp_dir, 'given')
        with open(given, 'wb') as stream:
            stream.write(b'handed')
        with open(given, 'rb') as stdin, \
                tempfile.TemporaryFile(dir=self.tmp_dir) as stdout, \
                tempfile.TemporaryFile(dir=self.tmp_dir) as stderr:
            self.assertTrue(process.call(
                [sys.executable, '-c', _REPORTER], stdin=stdin,
                stdout=stdout, stderr=stderr, workdir=folder,
                env=dict(os.environ, MCOMIX_PROBE='set')))
            stdout.seek(0)
            stderr.seek(0)
            self._assert_reported(folder, stdout.read(), stderr.read())

    @unittest.skipIf(sys.platform == 'win32', 'no SIGCHLD there')
    def test_only_the_programs_left_running_are_collected(self):
        """The handler of SIGCHLD took every child that had ended: one
        another thread was about to wait for was gone when it asked, and
        subprocess calls that a success.  A 7z, unrar or mutool that
        failed was taken to have worked."""
        waited_for, left = (process.popen([sys.executable, '-c', 'exit(3)'],
                                          stdout=process.NULL)
                            for _number in range(2))
        process.leave_running(left)
        for child in (waited_for, left):
            # Ended, and left there to be collected.
            with contextlib.suppress(ChildProcessError):
                os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        process.collect_ended()
        self.assertEqual(3, left.returncode)
        self.assertEqual([], process._left_running)
        self.assertIsNone(waited_for.returncode)
        self.assertEqual(3, waited_for.wait(timeout=60))

    @unittest.skipUnless(sys.platform == 'win32', 'Win32Popen is Windows only')
    def test_on_windows_a_program_starts_on_its_own_in_its_folder(self):
        folder = tempfile.mkdtemp(dir=self.tmp_dir)
        started = os.path.join(folder, 'started')
        script = ('import os, sys; open("started", "w").write('
                  '"%d %s" % (os.getpid(), sys.argv[1]))')
        pid = process.Win32Popen([sys.executable, '-c', script, 'two words'],
                                 folder)
        self.assertTrue(wait_for(lambda: os.path.isfile(started)
                                 and os.path.getsize(started) > 0, seconds=20))
        with open(started) as stream:
            self.assertEqual('%d two words' % pid, stream.read())
        self.assertTrue(wait_for(lambda: _removed(folder), seconds=20))

    def test_call_says_whether_the_child_succeeded(self):
        self.assertTrue(process.call([sys.executable, '-c', 'pass']))
        self.assertFalse(process.call(
            [sys.executable, '-c', 'raise SystemExit(3)']))


class LaunchTest(MComixTest):

    """Starting another MComix, which is what a middle click on a recent
    file or a bookmark does."""

    def setUp(self):
        super().setUp()
        self.spawned = []

        def popen(command, **kwargs):
            self.spawned.append(list(command))
            return unittest.mock.Mock()
        patch = unittest.mock.patch.object(process, 'popen',
                                           side_effect=popen)
        patch.start()
        self.addCleanup(patch.stop)

    def _as_main(self, name):
        """Pretend the program was started as the module <name>."""
        main = types.ModuleType('__main__')
        main.__spec__ = importlib.machinery.ModuleSpec(
            name, None, is_package=False)
        return unittest.mock.patch.dict(sys.modules, {'__main__': main})

    def test_a_module_run_is_started_the_same_way(self):
        """sys.argv[0] names mcomix/__main__.py after "python -m mcomix",
        and running that file as a script fails: its relative imports
        have no package to resolve against."""
        with self._as_main('mcomix.__main__'):
            self.assertEqual(process.mcomix_command(),
                             [sys.executable, '-m', 'mcomix'])

    def test_a_script_is_started_by_its_path(self):
        main = types.ModuleType('__main__')
        main.__spec__ = None
        with unittest.mock.patch.dict(sys.modules, {'__main__': main}), \
                unittest.mock.patch.object(sys, 'argv', ['bin/mcomix']):
            self.assertEqual(process.mcomix_command(),
                             [sys.executable, os.path.abspath('bin/mcomix')])

    def test_a_frozen_build_is_its_own_executable(self):
        with unittest.mock.patch.object(sys, 'frozen', True, create=True):
            self.assertEqual(process.mcomix_command(), [sys.executable])

    @unittest.skipIf(sys.platform == 'win32', 'Win32Popen is used there')
    def test_it_is_started_for_a_window_of_its_own(self):
        """A middle click asks for a second window; with "Open files in
        the window that is already open" set, an MComix started plainly
        would hand the file back to the window it was clicked in."""
        with self._as_main('mcomix.__main__'):
            process.launch_mcomix('/books/one.cbz')
        self.assertIn('--new-window', self.spawned[0])

    @unittest.skipIf(sys.platform == 'win32', 'Win32Popen is used there')
    def test_its_output_goes_nowhere(self):
        """Not to the pipe popen() makes by default, which nobody reads:
        filled, it stops the new program at its next line of log."""
        with unittest.mock.patch.object(process, 'popen') as spawn, \
                self._as_main('mcomix.__main__'):
            process.launch_mcomix('/books/one.cbz')
        self.assertEqual({'stdout': process.NULL}, spawn.call_args.kwargs)

    @unittest.skipIf(sys.platform == 'win32', 'Win32Popen is used there')
    def test_the_file_is_the_last_argument(self):
        with self._as_main('mcomix.__main__'):
            process.launch_mcomix('/books/one.cbz')
        self.assertEqual(self.spawned,
                         [[sys.executable, '-m', 'mcomix', '--new-window',
                           '/books/one.cbz']])

    @unittest.skipIf(sys.platform == 'win32', 'Win32Popen is used there')
    def test_a_page_is_passed_on(self):
        """A bookmark is a file and a page, so opening one elsewhere has
        to name the page as well."""
        with self._as_main('mcomix.__main__'):
            process.launch_mcomix('/books/one.cbz', 7)
        self.assertEqual(self.spawned, [[sys.executable, '-m', 'mcomix',
                                         '--new-window', '--page', '7',
                                         '/books/one.cbz']])

    @unittest.skipIf(sys.platform == 'win32', 'Win32Popen is used there')
    def test_the_file_of_the_page_is_passed_on(self):
        """A bookmark in an archive also names the file of its page,
        which finds the page wherever the archive's sort order has put
        it; the new program is told it too."""
        with self._as_main('mcomix.__main__'):
            process.launch_mcomix('/books/one.cbz', 7, 'pages/07.jpg')
        self.assertEqual(self.spawned, [[
            sys.executable, '-m', 'mcomix', '--new-window', '--page', '7',
            '--page-member', 'pages/07.jpg', '/books/one.cbz']])

    @unittest.skipIf(sys.platform == 'win32', 'Win32Popen is used there')
    def test_no_file_starts_it_as_a_launcher_would(self):
        """Restarting with nothing open passes nothing on, and leaves
        the new program to read the preferences for what to open."""
        with self._as_main('mcomix.__main__'):
            process.launch_mcomix(None, 3)
        self.assertEqual(self.spawned, [[sys.executable, '-m', 'mcomix',
                                         '--new-window']])

    @unittest.skipIf(sys.platform == 'win32', 'Win32Popen is used there')
    def test_no_page_means_no_page_argument(self):
        """0 is what a recent file is opened with, and it leaves the
        choice to the file handler: the first page, or the last one
        read."""
        with self._as_main('mcomix.__main__'):
            process.launch_mcomix('/books/one.cbz', 0)
        self.assertNotIn('--page', self.spawned[0])


class NoConsoleWindowTest(unittest.TestCase):

    """Every program MComix starts is started without a console window.

    MComix.exe is a windowed program with no console of its own, so a
    console program it starts - 7z, unrar, mutool - gets a new console
    window, which flashes up for as long as it runs, unless it is
    started with CREATE_NO_WINDOW.  process.call() and process.popen()
    pass process.CREATIONFLAGS; a call to subprocess itself has to
    pass it too.
    """

    _STARTS = {'run', 'Popen', 'call', 'check_call', 'check_output'}

    def test_every_subprocess_call_passes_the_creation_flags(self):
        root = os.path.dirname(process.__file__)
        missing = []
        for directory, _dirs, files in os.walk(root):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(directory, name)
                with open(path, encoding='utf-8') as source:
                    tree = ast.parse(source.read(), path)
                for node in ast.walk(tree):
                    if (isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Attribute)
                            and node.func.attr in self._STARTS
                            and isinstance(node.func.value, ast.Name)
                            and node.func.value.id == 'subprocess'
                            and not any(keyword.arg == 'creationflags'
                                        for keyword in node.keywords)):
                        missing.append('%s:%d' % (
                            os.path.relpath(path, root), node.lineno))
        self.assertEqual(missing, [])
