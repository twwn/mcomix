# Troubleshooting

## Logs

A log says what MComix did, and is the first thing a bug report needs.

```bash
mcomix -W debug -o mcomix.log
```

On Windows, in PowerShell (the installer puts MComix in `C:\Program Files\MComix`; for the zip, use its folder):

```powershell
& 'C:\Program Files\MComix\MComix.exe' -W debug -o "$HOME\mcomix.log"
```

- `-W` sets the detail: `all`, `debug`, `info`, `warn` (default) or `error`.
- `-o` writes the log to a file as well. `MComix.exe` has no console, so on Windows the file is the only way to see it.
- An error MComix did not expect is logged with its traceback.
- From `info` on, the log names the desktop: Wayland, X11 or Windows, and the desktop and session type the system reports.

## A book does not open

- RAR, 7z, LHA and PDF need a helper program or library: see [Install](install.md#requirements). The Windows packages carry them.
- MComix does not use `unrar-free`.
- A PDF that will not open although PyMuPDF is installed: PyMuPDF may fail to load, such as after a system update replaced a library it was built against.
  - MComix then logs a warning saying why, and opens PDFs with `mutool` where that works.
  - Reinstall or update PyMuPDF.
- Every page missing, and the status bar saying there is no room left to unpack: the folder books are unpacked in is full. Free room there, or choose another folder under "Unpack books in" on the preferences' Advanced tab.
- Otherwise, run MComix with a log as above, open the book, and attach the log to a bug report.

## The window stays black, flickers or crashes at start

GTK draws with the graphics card, and some drivers fail at it. Its software renderer avoids them:

- Linux: `GSK_RENDERER=cairo mcomix`
- Windows, in PowerShell: `$env:GSK_RENDERER = 'cairo'; & 'C:\Program Files\MComix\MComix.exe'`

If that helps, set `GSK_RENDERER=cairo` in your environment for good, and mention the driver in a bug report.

## MComix stops responding

On Linux and macOS, MComix writes where each of its threads is when it receives `SIGUSR1`, and keeps running.
`pgrep -af mcomix` lists its process (`pidof` finds nothing: the process is Python's); send the signal to its number, not to a process naming `multiprocessing`:

```bash
/bin/kill -USR1 <number>
```

`/bin/kill` takes the signal's name in every shell, nushell's included.

The threads go to MComix' standard error, or to the file `-o` names:

- Started from the desktop's menu on Linux: usually the journal. `journalctl --user -e` shows its end, the threads last.
- Started from a terminal: that terminal.
- `ls -l /proc/<number>/fd/2` says which on Linux: `socket:` is the journal, `/dev/pts/` a terminal, and `/dev/null` means the threads are lost. Start MComix with `-o mcomix.log` to catch the next hang.
- On macOS, a MComix started from the Finder writes nowhere: start it from a terminal.

Attach what it wrote to a bug report.

## MComix takes long to start

Start it with a log, as above, at `-W debug`.
Each step of the start is logged as it begins, to the millisecond: the session bus (where "Open files in the window that is already open" is on), GTK, building the main window, showing it, the fonts of the status bar, "Started".
On Windows the first line says how long the process ran before Python started: that time goes to Windows loading MComix' files, an antivirus scanning them for instance.
The second says how long MComix' own modules took to load, GLib's libraries among them.
Each step also says how much processor time MComix had used.
Far less processor time than time taken means MComix waited: for the disk, or for an antivirus, which scans in a process of its own.
About as much means the processor was busy with MComix: a slow or emulated one, as on Windows on Arm.
On Windows 11, Smart App Control checks every file of a program that is not signed, and MComix' package is not.
Windows may then say it scans MComix before it opens.
A log of such a start shows little processor time against a long wait.
Attach the log to a bug report.

## Wrong version

- "Help → About MComix" shows the version; so does `mcomix --version` on Linux.
- This MComix counts year and month, as 26.09.
- MComix 3.x is the original on GTK 3: the `mcomix` package of Linux distributions, Flathub, WinGet and Scoop.

## Settings and data

What | Linux | Windows
-----|-------|--------
Preferences (`preferences.conf`), keys (`keybindings.conf`) | `~/.config/mcomix` | `%APPDATA%\MComix`
Library, bookmarks, last pages, page turns, reading directions, pages to skip or to show alone, library covers | `~/.local/share/mcomix` | `%APPDATA%\MComix`
Thumbnails of books and images | `~/.cache/thumbnails`, shared with other programs | `%LOCALAPPDATA%\MComix\thumbnails`
Library covers as last drawn, to show them sooner | `~/.cache/mcomix` | `%LOCALAPPDATA%\MComix`

On Linux, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_CACHE_HOME` move these.
The Flatpak keeps them in `~/.var/app/io.github.twwn.mcomix`, under `config`, `data` and `cache`; its thumbnails stay in that `cache`, shared with no other program.

The last two can be deleted: MComix makes them again.

A book's covers go when it leaves the library, and its thumbnails when MComix deletes, moves or renames it.
Once a day, as MComix starts, it also removes the covers that belong to no book and are more than a day old, and what older versions left in the data folder: `library_covers_sized`, and on Windows `.thumbnails`.

Preferences MComix cannot read (`preferences.conf`) are renamed `preferences.conf.broken`, and the defaults are used.
Where the file is damaged while MComix runs, it is renamed at the next save, and the new one holds only what was changed since the start.
Preferences from an older version are copied to `preferences.conf.v<N>` before they are converted, `<N>` being the old format's number.

A library MComix cannot read (`library.db`) is renamed `library.db.broken`, and an empty one is started.
One it cannot open at all is left alone; the library then lasts until MComix quits.
A change the library's file refuses is said over the covers, with the reason where it is one to act on:

- the file can only be read: give it write permission, or move the data folder off a read-only share;
- another program is using it: close the other MComix;
- the disk is full;
- the file is damaged;
- it could not be read or written.

A damaged bookmarks file (`bookmarks.pickle`) is renamed `bookmarks.pickle.broken`.
The bookmarks read before the damage are kept.

Page turns, page marks and reading directions MComix cannot read (`page_rotations.json`, `page_marks.json`, `reading_directions.json`) are renamed `<name>.broken`, and start empty.

To start over, quit MComix and delete `preferences.conf`, `keybindings.conf`, or the whole folder.
Without quitting: "Ask every prompt again" on the Behavior tab of the preferences asks every question again, and "Reset keys" on the Shortcuts tab puts back the default keys.

## Reporting a bug

1. Check the [open issues](https://github.com/twwn/mcomix/issues).
2. [Open a bug report](https://github.com/twwn/mcomix/issues/new/choose): the form asks for the version, the system and the steps.
3. Attach the log, and a book that shows the problem if you can share one.

A question goes to [Discussions](https://github.com/twwn/mcomix/discussions).

A security problem goes to a [private advisory](https://github.com/twwn/mcomix/security/advisories/new) instead: see [Security](../SECURITY.md).
