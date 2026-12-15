"""Tests for the dialog that asks for a file's new name, and what it
offers where the name typed is taken."""

from gi.repository import Gtk

from . import MComixTest, descendants, prompts_over

from mcomix import rename_dialog
from mcomix.dialog import Response


class AnswersToATakenNameTest(MComixTest):

    """Each caller says what its clash leaves: swapping the two names,
    writing over the other file, or nothing but another name."""

    def setUp(self):
        super().setUp()
        self.parent = Gtk.Window()
        self.addCleanup(self.parent.destroy)

    def _asked(self, answers, swaps=True):
        """The dialog asking to rename "one.txt", where "two.txt" is
        taken with <answers>."""
        rename_dialog.ask(
            self.parent, title='Rename', prompt='New name:', name='one.txt',
            clash=lambda typed: rename_dialog.Clash('Taken.', answers)
            if typed == 'two.txt' else None,
            answered=lambda response, typed: None, swaps=swaps)
        dialogs = prompts_over(self.parent)
        self.assertEqual(1, len(dialogs))
        self.addCleanup(dialogs[0].destroy)
        return dialogs[0]

    def _offered(self, dialog):
        """The answers the dialog shows once "two.txt" is typed."""
        entry, = [child for child in descendants(dialog.get_content_area())
                  if isinstance(child, Gtk.Entry)]
        entry.set_text('two.txt')
        return {name for name, response in (('rename', Response.OK),
                                            ('swap', rename_dialog.SWAP),
                                            ('replace', rename_dialog.REPLACE))
                if dialog.get_widget_for_response(response).get_visible()}

    def test_a_clash_that_answers_offers_a_swap_and_a_replace(self):
        self.assertEqual({'swap', 'replace'}, self._offered(self._asked(True)))

    def test_a_caller_that_cannot_swap_offers_the_replace_alone(self):
        self.assertEqual({'replace'},
                         self._offered(self._asked(True, swaps=False)))

    def test_a_clash_that_leaves_no_answer_offers_none(self):
        """The archive editor's comment file renamed to a page's name:
        neither name can go to the other."""
        self.assertEqual(set(), self._offered(self._asked(False)))

# vim: expandtab:sw=4:ts=4
