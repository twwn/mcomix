"""The translation template against the strings the source actually marks.

A msgid that never reaches mcomix.pot cannot be translated, in any
language, however complete a catalogue looks; one that lingers after its
string is gone wastes a translator's attention. Both drift in silently,
because nothing about a stale template shows up when the program runs.
"""

import ast
import functools
import gettext
import glob
import io
import os
import re
import shutil
import subprocess
import unittest
from xml.etree import ElementTree

from . import MComixTest

from mcomix import catalogues
from mcomix import constants
from mcomix import ui


MESSAGES_PATH = os.path.join(constants.BASE_PATH, 'mcomix', 'messages')
TEMPLATE_PATH = os.path.join(MESSAGES_PATH, 'mcomix.pot')


#: British spellings, which MComix' English does not use: it is spelled
#: in American English, as GTK's and GNOME's own English is.  Each
#: alternative is a British form whose American one differs:
#: -our for -or, -ise for -ize, -re for -er, grey, licence as a noun,
#: a consonant doubled before -ed or -ing, and words of their own.
BRITISH = re.compile(r"""\b(?:
    \w*(?:colo|behavio|favo|hono|humo|labo|neighbo|flavo|harbo|rumo|armo
        |odo|vapo|savo|endeavo)ur\w*
  | \w*(?:organi|recogni|optimi|minimi|maximi|customi|normali|initiali
        |seriali|synchroni|prioriti|summari|visuali|finali|authori|categori
        |capitali|speciali|standardi|memori|apologi|utili|reali|personali)
      s(?:e|ed|es|ing|ation|ations|er|ers)\b
  | (?:cent|met|lit|theat|fib|calib)res?\b | (?:cent|met|lit)red\b
  | gre(?:y|yed|ys|yish|yscale)\b
  | licences?\b
  | (?:cancel|label|model|signal|level|total|fuel|channel|tunnel|dial
        |marshal|funnel|jewel|panel|pedal|rival|equal|travel)
      l(?:ed|ing|er|ers)\b
  | catalogues?\b | dialogues?\b | analogue\b
  | anti-?clockwise\b | whilst\b | amongst\b | judgement\b | programmes?\b
  | analys(?:e|ed|es|ing)\b | defence\b | offence\b | manoeuvre\w*
  | artefacts?\b | ageing\b | learnt\b | spelt\b
)""", re.IGNORECASE | re.VERBOSE)

#: Words BRITISH takes for British that are names: calibre, the e-book
#: program, is spelled so by its makers.
BRITISH_EXCEPTIONS = frozenset(('calibre',))


def british_forms(text):
    """The British spellings in <text>, but the names spelled so."""
    return [found.group(0) for found in BRITISH.finditer(text)
            if found.group(0).lower() not in BRITISH_EXCEPTIONS]


def read_msgids(path):
    """The set of msgids <path> defines, ignoring obsolete entries and
    the header, whose msgid is empty."""
    msgids, parts, reading = set(), [], False
    with open(path, encoding='utf-8') as catalogue:
        for line in catalogue:
            line = line.rstrip('\n')
            if line.startswith('msgid '):
                reading, parts = True, [line[len('msgid '):]]
            elif reading and line.startswith('"'):
                parts.append(line)
            elif reading:
                msgids.add(''.join(part[1:-1] for part in parts))
                reading = False
    if reading:
        msgids.add(''.join(part[1:-1] for part in parts))
    msgids.discard('')
    return msgids


def catalogue_paths():
    """Every language's .po, in order."""
    return sorted(glob.glob(
        os.path.join(MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.po')))


def languages():
    """The language of every catalogue, in order."""
    return [os.path.basename(os.path.dirname(os.path.dirname(path)))
            for path in catalogue_paths()]


@functools.cache
def load_catalogue(language):
    """What MComix translates with in <language>: its .po compiled, as
    a checkout compiles it and a build does."""
    return gettext.GNUTranslations(io.BytesIO(catalogues.compile_po(
        os.path.join(MESSAGES_PATH, language, 'LC_MESSAGES', 'mcomix.po'))))


def read_catalogue(language):
    """What <language>'s catalogue translates, without its header."""
    translations = dict(load_catalogue(language)._catalog)
    translations.pop('', None)
    return translations


@unittest.skipIf(shutil.which('xgettext') is None, 'xgettext is not installed')
class TemplateTest(MComixTest):

    """mcomix.pot names every string the source marks for translation."""

    def _extract(self):
        """The msgids xgettext finds in the source right now. The file set
        is the one docs/development.md documents.

        The header is kept, though read_msgids() drops it again: it is
        where xgettext states the encoding it wrote, and asked to omit
        it xgettext writes ASCII instead and drops what will not fit -
        a msgid of "Rotate 90° CW" comes back as "Rotate 90 CW".
        """
        extracted = os.path.join(self.tmp_dir, 'extracted.pot')
        sources = []
        for pattern in ('mcomix/*.py', 'mcomix/archive/*.py',
                        'mcomix/library/*.py'):
            sources.extend(sorted(glob.glob(
                os.path.join(constants.BASE_PATH, pattern))))
        self.assertTrue(sources, 'no sources to extract from')
        subprocess.run(
            ['xgettext', '-LPython', '-o', extracted, '--from-code=utf-8',
             '--keyword=pgettext:1c,2']
            + sources,
            check=True, capture_output=True)
        return read_msgids(extracted)

    def test_the_template_holds_every_marked_string(self):
        missing = self._extract() - read_msgids(TEMPLATE_PATH)
        self.assertEqual(set(), missing,
                         'strings the source marks that mcomix.pot lacks; '
                         'regenerate it as docs/development.md says')

    def test_the_template_holds_nothing_the_source_dropped(self):
        stale = read_msgids(TEMPLATE_PATH) - self._extract()
        self.assertEqual(set(), stale,
                         'strings in mcomix.pot the source no longer marks; '
                         'regenerate it as docs/development.md says')

    def test_every_catalogue_covers_the_template(self):
        template = read_msgids(TEMPLATE_PATH)
        for path in catalogue_paths():
            missing = template - read_msgids(path)
            self.assertEqual(set(), missing,
                             '%s is behind the template; msgmerge it'
                             % os.path.relpath(path, constants.BASE_PATH))

    def test_catalogues_carry_no_references(self):
        """Where a msgid is used is in mcomix.pot. In a catalogue the
        references' line numbers changed with every edit of the source,
        and so did all 24 catalogues; merge as docs/development.md says.
        The obsolete entries stay: test_wiki reads them as the labels
        MComix has dropped."""
        for path in catalogue_paths():
            with open(path, encoding='utf-8') as catalogue:
                kept = [line for line in catalogue if line.startswith('#:')]
            self.assertEqual([], kept[:3], os.path.relpath(
                path, constants.BASE_PATH))

    def test_an_ellipsis_is_one_character(self):
        """Labels and messages write "…", not three full stops, in the
        source and in every translation."""
        dotted = sorted(msgid for msgid in read_msgids(TEMPLATE_PATH)
                        if '...' in msgid)
        self.assertEqual([], dotted, 'write "…" in the source')
        for language in languages():
            dotted = sorted(text for text in read_catalogue(language).values()
                            if '...' in text)
            self.assertEqual([], dotted, language)

    def test_the_template_is_spelled_in_american_english(self):
        """Every string MComix shows is in American English: "colour",
        "Behaviour", "grey" and "anticlockwise" stood in the
        Preferences dialog, the menus, the Enhance card and the
        Shortcuts tab, where GTK's own labels are American."""
        british = sorted((form, msgid) for msgid in read_msgids(TEMPLATE_PATH)
                         for form in british_forms(msgid))
        self.assertEqual([], british)

    def test_the_manual_and_the_metadata_are_in_american_english(self):
        """As the strings are: the pages under docs/, the README, and
        the English of the desktop file and the AppStream metainfo.
        Code, in a block or between backticks, is not prose: a
        parameter or a module may keep its name."""
        root = constants.BASE_PATH
        texts = {}
        for path in sorted(glob.glob(os.path.join(root, 'docs', '**', '*.md'),
                                     recursive=True)) + [
                os.path.join(root, 'README.md')]:
            with open(path, encoding='utf-8') as page:
                text = re.sub(r'(?ms)^```.*?^```', '', page.read())
            texts[os.path.relpath(path, root)] = re.sub(r'`[^`\n]*`', '',
                                                         text)
        desktop = os.path.join(root, 'share', 'applications', 'mcomix.desktop')
        with open(desktop, encoding='utf-8') as entries:
            # Name[de]= and the like are the translators'.
            texts['mcomix.desktop'] = '\n'.join(
                line for line in entries if re.match(r'[A-Za-z]+=', line))
        metainfo = os.path.join(root, 'share', 'metainfo',
                                'mcomix.metainfo.xml')
        english = [element.text or '' for element
                   in ElementTree.parse(metainfo).iter()
                   if '{http://www.w3.org/XML/1998/namespace}lang'
                   not in element.attrib]
        texts['mcomix.metainfo.xml'] = '\n'.join(english)
        british = sorted((name, form) for name, text in texts.items()
                         for form in british_forms(text))
        self.assertEqual([], british)

    def test_the_british_spellings_are_found_and_names_are_not(self):
        for text, found in (
                ('Background colour', ['colour']),
                ('Behaviour', ['Behaviour']),
                ('Organised by the centre', ['Organised', 'centre']),
                ('A grey licence, cancelled', ['grey', 'licence',
                                               'cancelled']),
                ('Rotate 90° anticlockwise', ['anticlockwise']),
                ('Background color, behavior, gray, centered', []),
                ('Installed and called, our four tours', []),
                ('Comics from Calibre', []),
                ('Otherwise, a precise rise', [])):
            with self.subTest(text):
                self.assertEqual(found, british_forms(text))

    #: Words a label capitalizes past its first word: proper names, the
    #: names of keys, and the names MComix gives its own places.
    PROPER_NAMES = frozenset((
        'MComix', 'Comix', 'GLib', 'GObject', 'GTK', 'Pillow', 'Python',
        'Imaging', 'Library', 'Fork', 'Kindle', 'Nautilus', 'Recent',
        'Chinese', 'Portuguese', 'Exif', 'WebP', 'DjVu', 'ComicRack',
        'Windows', 'Flatpak', 'Page', 'Up', 'Down', 'Home', 'End',
        'Save'))

    def test_labels_are_in_sentence_case(self):
        """A label MComix writes capitalizes its first word and proper
        names only: "Collect Books with Errors" and "Untick All" stood
        among hundreds of labels such as "Keep both" and "Add
        bookmark".  A label here is a msgid of a few words that is not a
        sentence; words in capitals only, such as ZIP, are names.  The
        parts of a window title, "Book.cbz – 12 / 200 – Slideshow", each
        start as a label does."""
        def words_of(text: str) -> list[str]:
            return re.findall(r"[A-Za-z][A-Za-z'-]*", text)
        title_case = []
        for msgid in read_msgids(TEMPLATE_PATH):
            text = msgid.replace('_', '').rstrip('…:')
            words = words_of(text)
            if len(words) < 2 or len(words) > 8 or text.endswith(('.', '?')):
                continue
            if any(word[0].isupper() and not word.isupper()
                   and word not in self.PROPER_NAMES
                   for part in text.split(' – ')
                   for word in words_of(part)[1:]):
                title_case.append(msgid)
        self.assertEqual([], sorted(title_case))


class MnemonicTest(MComixTest):

    """No two items of one menu answer to the same Alt key.

    Two that do are both out of reach of it: GTK moves the highlight
    from one to the other instead of activating either, so the key that
    should run a command runs nothing.  A translated menu is where this
    goes wrong, because the letters a translation offers are not the
    ones the English label did, and it has gone wrong here twice - once
    for 261 items across ten languages, and again for 30 more that crept
    back in as items were added to the menus afterwards.

    The menus are read from ui.py rather than from a window that has
    been built: a built window's labels are already translated into one
    language, and checking all 24 would mean building 24 windows.  The
    layouts are module constants, and the label each action carries is
    taken out of the _Entry() and _Choice() calls with ast, so the menus
    this checks are the menus the program builds.  The radio items'
    _Choice() calls were left out once, and with them the clashes of
    View and Auto-rotate image: B and S each answered two items of View,
    in English and 21 catalogues, and none of Auto-rotate's had a key
    that ran it.
    """

    @staticmethod
    def _label_msgids():
        """The msgid of every action's label, by action name."""
        source = os.path.join(constants.BASE_PATH, 'mcomix', 'ui.py')
        msgids = {}
        for node in ast.walk(ast.parse(
                open(source, encoding='utf-8').read())):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in ('_Entry', '_Choice')
                    and isinstance(node.args[0], ast.Constant)):
                continue
            if len(node.args) < 3:
                continue
            label = node.args[2]
            if not (isinstance(label, ast.Call)
                    and isinstance(label.func, ast.Name)
                    and all(isinstance(arg, ast.Constant)
                            for arg in label.args)):
                continue
            if label.func.id == '_':
                msgids[node.args[0].value] = label.args[0].value
            elif label.func.id == 'pgettext':
                # A (context, msgid) pair, translated with its context.
                msgids[node.args[0].value] = (label.args[0].value,
                                              label.args[1].value)
        return msgids

    @classmethod
    def _menus(cls, layout, msgids, title):
        """Yield (name, [msgid, ...]) for <layout> and its submenus.

        A section is a run of items with a separator drawn round it, not
        a scope of its own - everything on one level of a menu answers
        to the same key press - so the sections are flattened.
        """
        here = []
        for item in layout:
            if item is None:
                continue
            if isinstance(item, tuple):
                name, contents = item
                here.append(name)
                yield from cls._menus(contents, msgids, name)
            else:
                here.append(item)
        yield title, [msgids[name] for name in here if name in msgids]

    #: The modules that build a menu of their own rather than through
    #: ui.py, or a window whose every key is in view at once.  Each
    #: builds exactly one, and every translatable string in it that
    #: carries a mnemonic is a label of that menu or window, so the
    #: module is the scope - which is why a module holding dialog
    #: buttons as well, where Gtk.ButtonsType shows one set and not
    #: another, is not on this list.
    MENU_MODULES = (
        'mcomix/bookmark_menu.py',
        'mcomix/edit_image_area.py',
        'mcomix/edit_comment_area.py',
        'mcomix/library/book_area.py',
        'mcomix/library/collection_area.py',
        'mcomix/openwith_menu.py',
        'mcomix/printing.py',
        'mcomix/status.py',
    )

    #: The modules whose labels go into the menus of a module above as
    #: well: the archive editor's two lists end their menus with the
    #: same Undo, Undo all and Redo, which edit_menus.py builds.
    MENU_PARTS = {
        'mcomix/edit_image_area.py': ('mcomix/edit_menus.py',),
        'mcomix/edit_comment_area.py': ('mcomix/edit_menus.py',),
    }

    @classmethod
    def _module_menus(cls):
        """The menus built outside ui.py, by the module that builds one.

        ui.py names its labels in a table this can read; these modules
        write theirs where they use them, so what is collected is every
        string the module marks for translation, and the ones carrying a
        mnemonic are the menu.
        """
        found = {}
        for relative in cls.MENU_MODULES:
            labels = []
            for part in (relative,) + cls.MENU_PARTS.get(relative, ()):
                path = os.path.join(constants.BASE_PATH, part)
                for node in ast.walk(ast.parse(
                        open(path, encoding='utf-8').read())):
                    if not (isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Name)
                            and node.func.id == '_' and node.args
                            and isinstance(node.args[0], ast.Constant)
                            and isinstance(node.args[0].value, str)):
                        continue
                    label = node.args[0].value
                    if (cls._mnemonic(label) is not None
                            and label not in labels):
                        labels.append(label)
            found[relative] = labels
        return found

    @classmethod
    def _all_menus(cls):
        """Every menu in the program, as the msgids of its labels."""
        msgids = cls._label_msgids()
        found = {}
        for layout, title in ((ui._MENUBAR, 'menu bar'),
                              (ui._POPUP, 'right-click')):
            for name, in_menu in cls._menus(layout, msgids, title):
                # The menu bar and the right-click menu share submenus.
                found.setdefault(name, [])
                for msgid in in_menu:
                    if msgid not in found[name]:
                        found[name].append(msgid)
        found.update(cls._module_menus())
        return found

    @staticmethod
    def _mnemonic(label):
        """The letter <label> answers to, or None if it names none.

        A CJK catalogue writes the mnemonic as a trailing "(_A)", which
        needs no special case: it is the character after the underscore
        either way.
        """
        underscore = label.find('_')
        if underscore < 0 or underscore == len(label) - 1:
            return None
        return label[underscore + 1].upper()

    #: The window's menu items that go without an access key, by menu:
    #: in File, only N and Y are free for Delete permanently, and N is
    #: Open containing folder's; in the right-click menu, Page has none
    #: of P, A, G and E free in English, and Image and Open containing
    #: folder none in several catalogues.
    WITHOUT_KEY = {
        'menu_file': {'Delete permanently'},
        'right-click': {'Page', 'Image', 'Open containing folder'},
    }

    def test_the_window_s_menu_items_each_have_an_access_key(self):
        """Twenty items of the menu bar and the right-click menu had
        none, among items that had one: Back, Forward, Crop borders,
        Skip this page and others."""
        menus = {}
        for layout, title in ((ui._MENUBAR, 'menu bar'),
                              (ui._POPUP, 'right-click')):
            for name, in_menu in self._menus(layout, self._label_msgids(),
                                             title):
                menus.setdefault(name, set()).update(
                    msgid[1] if isinstance(msgid, tuple) else msgid
                    for msgid in in_menu)
        for name, labels in menus.items():
            with self.subTest(name):
                self.assertEqual(
                    set(), {label for label in labels if '_' not in label}
                    - self.WITHOUT_KEY.get(name, set()))

    def test_the_menus_are_read_from_the_source(self):
        """The reading above finds menus at all, so that a change to how
        ui.py is written cannot quietly turn the test below into one
        that checks nothing."""
        menus = self._all_menus()
        self.assertIn('menu_edit', menus)
        self.assertIn('_Undo', menus['menu_edit'])
        self.assertGreater(len(menus), 8)
        self.assertTrue(all(menus.values()))
        # And the menus the modules build themselves.
        self.assertIn('_Undo', menus['mcomix/edit_image_area.py'])
        self.assertIn('_Undo', menus['mcomix/edit_comment_area.py'])
        self.assertIn('_Open', menus['mcomix/library/book_area.py'])
        self.assertEqual(sorted(self.MENU_MODULES),
                         sorted(self._module_menus()))

    def test_no_translation_drops_the_mnemonic_its_label_carries(self):
        """A label with an Alt key in English has one in every language.

        The underscore is not part of the wording, so a translator who
        writes the sentence without it leaves that button or menu item
        with no key at all - reachable only with the mouse, in that
        language and nowhere else.  It is invisible from the outside:
        nothing about the program looks wrong, the key simply does
        nothing.  41 labels across 13 languages had lost theirs.
        """
        template = [msgid for msgid in read_msgids(TEMPLATE_PATH)
                    if self._mnemonic(msgid) is not None]
        self.assertTrue(template, 'no labels carry a mnemonic')
        for language in languages():
            catalogue = load_catalogue(language)
            with self.subTest(language=language):
                for msgid in template:
                    label = catalogue.gettext(msgid)
                    if label == msgid:
                        # Untranslated, so it still carries the English
                        # one; test_every_catalogue_covers_the_template
                        # is what watches for those.
                        continue
                    self.assertIsNotNone(
                        self._mnemonic(label),
                        '%r is translated as %r, which has no mnemonic'
                        % (msgid, label))

    def test_no_menu_has_two_items_on_one_key(self):
        """In every catalogue, and in English, which no catalogue
        translates."""
        menus = self._all_menus()
        self.assertTrue(languages(), 'no catalogues to check')
        for language in ['en'] + languages():
            catalogue = (gettext.NullTranslations() if language == 'en'
                         else load_catalogue(language))
            for menu, msgids in menus.items():
                if language == 'en' and menu in self.MENU_MODULES:
                    # A module's menus are read as one level, submenus
                    # and all, so a letter its submenu shares with the
                    # top level reads as a clash it is not.
                    continue
                with self.subTest(language=language, menu=menu):
                    taken = {}
                    for msgid in msgids:
                        label = (catalogue.pgettext(*msgid)
                                 if isinstance(msgid, tuple)
                                 else catalogue.gettext(msgid))
                        key = self._mnemonic(label)
                        if key is None:
                            continue
                        self.assertNotIn(
                            key, taken,
                            '%r and %r both answer to Alt+%s'
                            % (taken.get(key), label, key))
                        taken[key] = label


class CloseTest(MComixTest):

    """The File menu's Close closes the book, a dialog's Close the
    dialog.  They shared one msgid, and the Spanish, Swedish and
    Indonesian catalogues, translating the menu's, put "close file" on
    every dialog's Close button."""

    def test_a_dialog_s_close_names_no_file(self):
        for language, word in (('es', 'archivo'), ('sv', 'fil'),
                               ('id', 'berkas')):
            with self.subTest(language=language):
                catalogue = load_catalogue(language)
                self.assertNotIn(
                    word, catalogue.gettext('_Close').replace('_', ''))
                self.assertIn(word, catalogue.pgettext(
                    'File menu', '_Close').replace('_', ''))


class DialogMnemonicTest(MComixTest):

    """No two labels a dialog shows at once answer to the same Alt key.

    MnemonicTest above covers the menus, where one level of one menu is a
    scope.  A dialog is different: its buttons and its field labels are all
    on screen together, so they are one scope, and GTK answers a key two of
    them share by moving the highlight between them instead of activating
    either.

    The scopes below are written out rather than collected from the
    modules, because a module is not a scope.  message_dialog.py holds five
    button labels and Gtk.ButtonsType shows one set of them at a time;
    file_chooser_base_dialog.py has a Cancel/Open pair and a Cancel/Save
    pair, never both; and the preferences dialog has one button whose label
    switches with the tab.  Grouping by module reports all of those as
    clashes and none of them is one.
    """

    #: Every set of labels a reader can see at one time, by what to call it
    #: in a failure.
    SCOPES = {
        'bookmark dialog': ('C_lear bookmarks', '_Remove', '_Close'),
        'archive editor': (('archive editor', '_Import…'),
                           ('archive editor', '_Undo'),
                           ('archive editor', '_Close'),
                           ('archive editor', 'Save _as…'),
                           ('archive editor', '_Save')),
        'enhance dialog': ('R_eset', '_Revert', '_Save', '_OK', '_Brightness:',
                           '_Contrast:', 'Sat_uration:', 'S_harpness:',
                           '_Automatically adjust contrast',
                           '_Invert image colors'),
        'file chooser, opening': ('_Cancel', '_Open'),
        'file chooser, saving': ('_Cancel', '_Save'),
        'library file chooser': ('_Cancel', '_Add'),
        'custom cover size': ('_Cancel', '_Set size'),
        'library, empty': (('library, empty', '_Open…'), '_Add…',
                           '_Watched folders…'),
        'library bar': ('_Add…', '_Watched folders…'),
        'watch list': ('_Scan now', '_Close', '_Add', '_Remove',
                       '_Exclude…', '_Include',
                       '_Look for new books when the library is first shown'),
        'preferences, shortcuts tab': ('_Close', '_Reset keys'),
        'preferences, behaviour tab': ('_Close', 'Ask _every prompt again'),
        'restart for the language': ('_Later', '_Restart'),
        'continue reading': ('Start _over', '_Continue'),
        'rename': ('_Cancel', '_Rename'),
        "deleted book's bookmarks": ('_Keep', '_Remove'),
        "open book's bookmarks": ('_Cancel', '_Remove'),
        'clear all bookmarks': ('_Cancel', '_Remove all'),
        'replace a bookmark': ('_Cancel', '_Keep both', '_Replace'),
        'relocate books': ('_Cancel', '_Relocate'),
        'new collection': ('_Cancel', 'C_reate'),
        'password': ('_Cancel', '_Unlock'),
        'books to the trash': ('_Cancel', 'Move to _trash'),
        # The prompts that offer to be answered for good, with the tick
        # that does it.
        'continue reading, remembered': ('Start _over', '_Continue',
                                         'Do not _ask again'),
        'replace a bookmark, remembered': ('_Cancel', '_Keep both',
                                           '_Replace', 'Do not _ask again'),
        "deleted book's bookmarks, remembered": ('_Keep', '_Remove',
                                                 'Do not _ask again'),
        'books to the trash, remembered': ('_Cancel', 'Move to _trash',
                                           'Do not _ask again'),
        'write the archive again': ('_Not now', '_Save',
                                    'Do not _ask again'),
        'write before closing': ('_Go on editing', '_Close the book',
                                 'Do not _ask again'),
        'delete the opened file': ('_Cancel', 'Move to _trash',
                                   'Do not _ask again'),
        'remove picked-out pages': ('_Keep them', '_Remove',
                                    'Do not _ask again'),
        'join books': ('_Cancel', '_Join'),
        'bookmark menu': ('Add _bookmark', '_Edit bookmarks…',
                          'C_lear bookmarks'),
        'WebP summary': ('_Save log…', 'Collect books with _errors',
                         '_Close'),
        'duplicates window': ('Tick _recommended', '_Untick all',
                              '_Select in library', '_Close'),
    }

    @classmethod
    def _clashing_scopes(cls, translate):
        """The scopes in which <translate> puts two labels on one key."""
        clashing = {}
        for scope, msgids in cls.SCOPES.items():
            taken = {}
            for msgid in msgids:
                # A label with a context of its own is (context, msgid).
                label = translate(*msgid) if isinstance(msgid, tuple) \
                    else translate(msgid)
                key = MnemonicTest._mnemonic(label)
                if key is None:
                    continue
                if key in taken:
                    clashing.setdefault(scope, []).append(
                        (key, taken[key], label))
                else:
                    taken[key] = label
        return clashing

    def test_every_label_a_scope_names_is_in_the_template(self):
        """A label renamed in the source would otherwise drop out of its
        scope silently, and the scope would go on being checked with one
        label fewer."""
        template = set(read_msgids(TEMPLATE_PATH))
        missing = sorted({msgid[1] if isinstance(msgid, tuple) else msgid
                          for msgids in self.SCOPES.values()
                          for msgid in msgids} - template)
        self.assertEqual([], missing)

    def test_every_label_a_scope_names_carries_a_mnemonic(self):
        without = sorted({msgid for msgids in self.SCOPES.values()
                          for msgid in msgids
                          if MnemonicTest._mnemonic(
                              msgid[1] if isinstance(msgid, tuple)
                              else msgid) is None})
        self.assertEqual([], without)

    def test_no_dialog_has_two_labels_on_one_key_in_english(self):
        """The English labels are the program's own, so none of this is a
        translator's to decide: Clear bookmarks shared Alt+C with Close,
        Apply shared Alt+A with Save As, and Saturation shared it with
        Automatically adjust contrast."""
        self.assertEqual({}, self._clashing_scopes(
            lambda *msgid: msgid[-1]))

    def test_no_dialog_has_two_labels_on_one_key_in_any_translation(self):
        """Seventy-one of these were left when the test was written, in
        twenty-two languages, and they were recorded in a list of known
        clashes rather than fixed: which letter a translated label should
        answer to instead has to be a letter that language's wording
        actually contains, so it is a translator's decision and not a
        script's.  They have all been made, and a new one is a failure
        rather than something to add to a list."""
        found = {}
        for language in languages():
            catalogue = load_catalogue(language)
            for scope, clashes in self._clashing_scopes(
                    lambda *msgid: catalogue.pgettext(*msgid)
                    if len(msgid) == 2
                    else catalogue.gettext(*msgid)).items():
                found[(language, scope)] = clashes
        self.assertEqual({}, found, 'a dialog has two labels on one key')


class TermTest(unittest.TestCase):

    """A catalogue that names one thing in two ways."""

    #: Spellings each catalogue has given up for the one GTK's own catalogue
    #: for that language uses: 책갈피 for a bookmark in Korean, and סימנייה
    #: and סימניות for one and several in Hebrew.  And a translation left
    #: over from another string: Russian named Fit size mode "Реальный
    #: размер", actual size, in the Shortcuts tab and above the
    #: Preferences rows that set the sizes.
    REJECTED = {
        'ko': ('북마크',),
        'he': ('סמניות', 'סימניה'),
        'ru': ('Реальный размер',),
    }

    def test_a_bookmark_is_named_one_way(self):
        """The Korean catalogue called the Bookmarks menu 북마크 and its
        items 책갈피, and the Hebrew one spelled the word three ways; the
        Shortcuts tab shows the group's name above its keys' titles, so
        the two spellings stood one above the other."""
        for language, spellings in self.REJECTED.items():
            translations = read_catalogue(language).values()
            for spelling in spellings:
                with self.subTest(language=language, spelling=spelling):
                    self.assertEqual([], [text for text in translations
                                          if spelling in text])

    #: What each catalogue called a folder before it took the word GTK's
    #: own catalogue has, as the beginning its forms share.  Polish and
    #: Italian had it the other way round: most of their messages said
    #: katalog and cartella, as GTK does.
    OLD_FOLDER = {
        'ca': 'directori', 'cs': 'adresář', 'de': 'verzeichnis',
        'el': 'κατάλογο|καταλόγ', 'fa': 'شاخه', 'fr': 'répertoire',
        'gl': 'directorio', 'he': 'מדור', 'hr': 'direktorij',
        'id': 'direktori', 'it': 'directory', 'ja': 'ディレクトリ',
        'ko': '디렉토리|디렉터리', 'pl': 'folder', 'pt_BR': 'diretório',
        'ru': 'каталог|директори', 'sv': 'katalog', 'uk': 'каталог',
        'zh_CN': '目录', 'zh_TW': '目錄',
    }

    #: The messages that keep that word: a command's working directory, and
    #: the home folder, which GTK names with it in Chinese.
    DIRECTORIES = {
        'Working directory', '"%s" does not have a valid working directory.',
        'Home', 'Otherwise it opens in the home folder.',
    }

    def test_a_folder_is_named_one_way(self):
        """Twenty catalogues said both: the German Go menu had "Nächstes
        Verzeichnis" and "Zufälliges Buch im Ordner"."""
        slips = []
        for language, word in self.OLD_FOLDER.items():
            for msgid, text in read_catalogue(language).items():
                if msgid in self.DIRECTORIES:
                    continue
                # A placeholder's name is not the reader's.
                shown = re.sub(r'%\(\w+\)', '', text).replace('_', '')
                if re.search(word, shown, re.IGNORECASE):
                    slips.append((language, text))
        self.assertEqual([], slips)


class SlipTest(unittest.TestCase):

    """What a translation lost of its English message, or says by other
    words than the program does."""

    @staticmethod
    def _bare(label):
        """<label> as a message quotes it: without the mnemonic and the
        punctuation at its end."""
        return re.sub(r'\(_?\w\)', '', label).replace('_', '').rstrip(
            ' .:\u2026\uff1a\u3002').lower()

    def test_a_label_is_quoted_as_it_reads(self):
        """A message that sends the reader to an option or a menu names
        it by the words it carries: the tooltip of "Where a click lands"
        named "Flip pages with a left click" by words of its own in 18
        catalogues."""
        slips = []
        checked = 0
        for language in languages():
            labels = {}
            messages = {}
            for msgid, text in read_catalogue(language).items():
                if isinstance(msgid, str):
                    msgid = msgid.rpartition('\x04')[2]
                    labels.setdefault(self._bare(msgid), set()).add(
                        self._bare(text))
                    messages[msgid] = text.replace('_', '').lower()
            for msgid, text in messages.items():
                for quoted in re.findall(r'"([^"]+)"', msgid):
                    says = labels.get(self._bare(quoted))
                    if says:
                        checked += 1
                        if not any(label in text for label in says):
                            slips.append((language, quoted, sorted(says)))
        self.assertGreater(checked, 24, 'no quoted label was found')
        self.assertEqual([], slips)

    def test_a_translation_ends_as_its_message_does(self):
        """A colon before a field and the ellipsis of an item that asks
        for more stay, wherever the language puts its mnemonic, and no
        sentence stops at a comma or a blank."""
        slips = []
        for language in languages():
            for msgid, text in read_catalogue(language).items():
                if not isinstance(msgid, str):
                    continue
                text = re.sub(r'\s*\(_?\w\)$', '', text)
                if (msgid.endswith(':')
                        and not text.endswith((':', '\uff1a'))
                        or msgid.endswith('\u2026') and '\u2026' not in text
                        or not msgid.endswith((' ', ','))
                        and text.endswith((' ', ','))):
                    slips.append((language, msgid, text))
        self.assertEqual([], slips)


class CompilerTest(MComixTest):

    """mcomix/catalogues.py compiles a .po as GNU msgfmt does."""

    #: What msgfmt leaves out (a fuzzy entry, an obsolete one, an
    #: untranslated one) and what it keeps in a form of its own (context,
    #: plural forms, escapes, strings over several lines).
    SAMPLE = r'''msgid ""
msgstr ""
"POT-Creation-Date: 2026-12-12 14:51+0100\n"
"Content-Type: text/plain; charset=UTF-8\n"
"Plural-Forms: nplurals=3; plural=(n==1 ? 0 : n>=2 && n<=4 ? 1 : 2);\n"

#, fuzzy
msgid "fuzzy"
msgstr "unsure"

#, fuzzy
#~ msgid "old"
#~ msgstr "gone"

#: mcomix/ui.py:1
msgid "after the obsolete one"
msgstr "tab\t\"quoted\" \\ \101\x42"

msgctxt "File menu"
msgid "_Close"
msgstr "_Schließen"

msgid "one book"
msgid_plural "%d books"
msgstr[0] "a"
msgstr[1] ""
msgstr[2] "c"

msgid "none"
msgid_plural "nones"
msgstr[0] ""
msgstr[1] ""
msgstr[2] ""

msgid "untranslated"
msgstr ""

#, python-format
msgid ""
"over %s "
"lines"
msgstr ""
"über %s "
"Zeilen"
'''

    def _msgfmt(self, path):
        return subprocess.run(['msgfmt', '--no-hash', path, '-o', '-'],
                              check=True, capture_output=True).stdout

    def test_the_sample_compiles_to_what_it_says(self):
        compiled = catalogues.compile_mo(catalogues.parse(self.SAMPLE))
        catalogue = gettext.GNUTranslations(io.BytesIO(compiled))
        self.assertEqual('_Schließen', catalogue.pgettext('File menu', '_Close'))
        self.assertEqual('_Close', catalogue.gettext('_Close'))
        self.assertEqual('tab\t"quoted" \\ AB',
                         catalogue.gettext('after the obsolete one'))
        self.assertEqual('c', catalogue.ngettext('one book', '%d books', 5))
        self.assertEqual('über %s Zeilen', catalogue.gettext('over %s lines'))
        for msgid in ('fuzzy', 'old', 'untranslated'):
            self.assertEqual(msgid, catalogue.gettext(msgid))
        self.assertEqual('nones', catalogue.ngettext('none', 'nones', 5))
        self.assertNotIn('POT-Creation-Date', catalogue._catalog[''])

    @unittest.skipIf(shutil.which('msgfmt') is None, 'msgfmt is not installed')
    def test_it_writes_what_msgfmt_writes(self):
        """Byte for byte, for the sample and every catalogue."""
        sample = os.path.join(self.tmp_dir, 'sample.po')
        with open(sample, 'w', encoding='utf-8') as po:
            po.write(self.SAMPLE)
        for path in [sample] + catalogue_paths():
            with self.subTest(catalogue=os.path.relpath(path, MESSAGES_PATH)):
                self.assertEqual(self._msgfmt(path),
                                 catalogues.compile_po(path))

    def test_a_message_given_twice_is_refused(self):
        with self.assertRaises(ValueError):
            catalogues.parse('msgid "a"\nmsgstr "b"\n\nmsgid "a"\nmsgstr "c"\n')

    def test_a_line_it_cannot_read_is_refused(self):
        for text in ('msgid "a"\nmsgstr "b\n', 'msgid "a"\nmsgstr[x] "b"\n',
                     '"stray"\n', 'msgid "a"\nmsgstr "\\q"\n'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                catalogues.parse(text)


# vim: expandtab:sw=4:ts=4
