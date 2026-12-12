# -*- mode: python ; coding: utf-8 -*-


import glob
import importlib.util
import os
import shutil
import sys
from importlib import metadata

from PyInstaller.utils.hooks import copy_metadata


def list_files(basedir, *patterns):
    """ Locates all files in <basedir> that match one of <patterns>. """

    all_files = []
    for dirpath, _, _ in os.walk(basedir):

        for pattern in patterns:
            cur_pattern = os.path.join(dirpath, pattern)
            all_files.extend([os.path.normpath(path)
                              for path in glob.glob(cur_pattern)])

    return all_files


def compiled_catalogues():
    """Compiles each mcomix/messages/<lang>/LC_MESSAGES/mcomix.po into
    PyInstaller's work folder, xz-compressed, as setup.py does for the
    wheel: Git carries no .mo.  Yields (compiled file, folder it goes to in the
    bundle)."""
    spec = importlib.util.spec_from_file_location(
        'mcomix_catalogues', os.path.join('mcomix', 'catalogues.py'))
    catalogues = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(catalogues)
    for source in list_files('mcomix/messages', '*.po'):
        folder = os.path.dirname(source)
        target = os.path.join(workpath, 'catalogues', folder,
                              catalogues.PACKED_NAME)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as compiled:
            compiled.write(catalogues.pack(catalogues.compile_po(source)))
        yield target, folder


added_files = list(compiled_catalogues())
added_files.extend([(os.path.join('..', path),
                     os.path.split(path)[0])
                    for path in list_files('mcomix/images', '*.png', '*.svg')])

# PyMuPDF's record of its own version, under the names
# mcomix/archive/pdf_multi.py asks for: PyPI's, and the one MSYS2 packs
# it as.  MComix reads it to settle whether it can open a PDF itself;
# where it is missing it imports PyMuPDF to ask, and every start then
# loaded libmupdf.dll and its bindings, 67 MB, before the window showed.
for distribution in ('PyMuPDF', 'pymupdf-lite'):
    try:
        added_files.extend(copy_metadata(distribution))
    except metadata.PackageNotFoundError:
        pass

# The languages MComix speaks: the translations of GTK, GLib and
# libadwaita are collected for these alone, as MComix' own are.
languages = sorted(name for name in os.listdir('mcomix/messages')
                   if os.path.isdir(os.path.join('mcomix/messages', name)))

# GLib starts the session bus an MComix finds the one already running
# by ("Open files in the window that is already open") with gdbus.exe,
# which it looks for beside libgio-2.0-0.dll.  PyInstaller collects the
# DLL and not the program, and without it every MComix found itself
# alone.  The destination is the folder the DLLs go to.
binaries = []
if sys.platform == 'win32':
    gdbus = shutil.which('gdbus.exe')
    if gdbus is not None:
        binaries.append((gdbus, '.'))

a = Analysis(['../mcomixstarter.py'],
             pathex=[],
             binaries=binaries,
             datas=added_files,
             # PyGObject imports these itself, when a cairo context
             # crosses into Python - as the on-screen display draws with
             # one - so PyInstaller cannot see them; left out, the
             # display raised "Couldn't find foreign struct converter
             # for 'cairo.Context'" and drew nothing.
             hiddenimports=['cairo', 'gi._gi_cairo'],
             hookspath=[],
             # PyInstaller's GTK hook freezes GTK 3 unless it is told
             # which GTK this is, and with no GTK 3 installed it collected
             # nothing at all: no icon theme, so the toolbar's Adwaita
             # icons were missing, no GTK translations, so the file
             # chooser was English in every language, and no Windows
             # font configuration.
             hooksconfig={
                 'gi': {
                     'module-versions': {'Gtk': '4.0', 'Gdk': '4.0'},
                     'icons': ['Adwaita', 'hicolor'],
                     'themes': [],
                     'languages': languages,
                 },
             },
             runtime_hooks=[],
             # Nothing in MComix speaks TLS or needs OpenSSL's hashes, but
             # PyGObject imports asyncio, which imports ssl if it can, and
             # hashlib prefers _hashlib: left in, every start loaded
             # libcrypto and libssl, 6 MB that Windows' antivirus and
             # Smart App Control check before the window can show.
             # Without them asyncio leaves TLS out and hashlib uses its
             # own md5, which is all the thumbnails need.
             excludes=['ssl', '_ssl', '_hashlib'],
             # The code in an archive inside the executable: as .pyc files
             # beside it, it takes some 8 MB more unpacked, in 1,800 files.
             noarchive=False)

# The icon theme's X11 cursors: GTK on Windows draws the system's.
a.datas = [entry for entry in a.datas
           if not entry[0].replace('\\', '/').startswith(
               'share/icons/Adwaita/cursors/')]

pyz = PYZ(a.pure)


# MComix.exe, without a console: "-W debug -o FILE" writes the log that
# MComix.Console.exe, dropped for the 5.7 MB its copy of the code took,
# was there to show.
exe = EXE(pyz,
          a.scripts,
          [],
          exclude_binaries=True,
          name='MComix',
          debug=False,
          bootloader_ignore_signals=False,
          strip=False,
          upx=False,
          console=False,
          disable_windowed_traceback=False,
          target_arch=None,
          version='version_file.txt',
          codesign_identity=None,
          entitlements_file=None,
          icon='../mcomix/images/mcomix.ico')

coll = COLLECT(exe,
               a.binaries,
               a.datas,
               strip=False,
               upx=False,
               name='MComix')
