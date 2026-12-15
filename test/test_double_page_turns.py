"""Which pages double page mode shows together, turning either way.

Turning forward, a narrow page just before a wide one is shown on its
own, and whether it is depends on how the run of narrow pages before it
was paired.  Turning back used to pair the two pages before the current
one wherever it could, so a book showed other spreads going back than
it had going forward: a folder of three narrow pages and then two wide
ones read 1+2, 3, 4, 5 forward and 5, 4, 2+3, 1+2 back.
"""

import os
import shutil
import tempfile
import unittest.mock
import zipfile

from . import MainWindowLaterTest, get_testfile_path, pump, wait_for

from mcomix import constants
from mcomix.preferences import prefs

_PAGES = {'N': get_testfile_path('images', 'portrait-no-exif.png'),
          'W': get_testfile_path('images', 'landscape-no-exif.png')}


class DoublePageTurnsTest(MainWindowLaterTest):

    def setUp(self):
        super().setUp()
        prefs['default double page'] = True

    def _open(self, layout, archive=False):
        """Open a book of narrow (N) and wide (W) pages, all extracted."""
        if archive:
            path = os.path.join(self.tmp_dir, layout + '.cbz')
            with zipfile.ZipFile(path, 'w') as book:
                for number, kind in enumerate(layout, 1):
                    book.write(_PAGES[kind], '%02d.png' % number)
        else:
            folder = tempfile.mkdtemp(prefix=layout + '-', dir=self.tmp_dir)
            for number, kind in enumerate(layout, 1):
                shutil.copy(_PAGES[kind],
                            os.path.join(folder, '%02d.png' % number))
            path = os.path.join(folder, '01.png')
        self.open_main_window(open_path=path)
        handler = self.window.imagehandler
        self.assertTrue(wait_for(
            lambda: handler.get_number_of_pages() == len(layout),
            seconds=20))
        self.assertTrue(wait_for(
            lambda: all(handler.page_is_available(page)
                        for page in range(1, len(layout) + 1)),
            seconds=20))
        pump()

    def _shown(self):
        page = self.window.imagehandler.get_current_page()
        if self.window.displayed_double():
            return '%d+%d' % (page, page + 1)
        return str(page)

    def _turn(self, step, single_step=False):
        self.window.flip_page(step, single_step=single_step)
        pump()
        return self._shown()

    def _both_ways(self):
        """The spreads shown turning to the end, and back to the start."""
        last = self.window.imagehandler.get_number_of_pages()
        forward = [self._shown()]
        while self.window.imagehandler.get_current_page() + \
                self.window.displayed_double() < last:
            forward.append(self._turn(+1))
        back = []
        while self.window.imagehandler.get_current_page() > 1:
            back.append(self._turn(-1))
        return forward, back

    def _assert_the_same_spreads(self, layout, archive=False):
        self._open(layout, archive)
        forward, back = self._both_ways()
        self.assertEqual(back, forward[-2::-1],
                         'forward %s, back %s' % (forward, back))

    def test_back_shows_the_spreads_seen_forward_in_a_folder(self):
        self._assert_the_same_spreads('NNNWWN')

    def test_back_shows_the_spreads_seen_forward_in_an_archive(self):
        # The title page stands on its own in an archive, which moves
        # the pairing of every run after it by one.
        self._assert_the_same_spreads('NNNNWWN', archive=True)

    def test_back_shows_the_spreads_seen_forward_past_two_wide_pages(self):
        self._assert_the_same_spreads('NNNWNNNWN')

    def test_back_after_a_single_step_shows_nothing_on_screen_again(self):
        """A single step moves the pairing by one page.  The pairing
        forward from the start of the book would then put the page
        before the one on screen with the page on screen; the turn
        back pairs the two before it instead."""
        prefs['virtual double page for fitting images'] = \
            constants.SHOW_DOUBLE_AS_ONE_WIDE
        self._open('NNNNNN')
        self.assertEqual(self._turn(+1), '3+4')
        self.assertEqual(self._turn(+1, single_step=True), '4+5')
        self.assertEqual(self._turn(-1), '2+3')

    def test_back_before_the_pages_are_extracted_pairs_the_two_before(self):
        """The pairing forward needs the size of every page back to the
        last wide one; with one of them not out of the archive yet, the
        two pages before the current one are paired where they can be,
        as they always were."""
        self._open('NNNWWN')
        handler = self.window.imagehandler
        self.window.set_page(4)
        pump()
        available = handler.page_is_available

        def not_page_one(page=None):
            return page != 1 and available(page)

        with unittest.mock.patch.object(handler, 'page_is_available',
                                        not_page_one):
            self.assertEqual(self.window._previous_spread(4), 2)

    def test_back_past_a_wide_page_after_a_single_step_stops_after_it(self):
        """After a single step the spread before the pages on screen
        would reach into them, and the page before that is wide: the
        turn back lands on the page after the wide one rather than
        skipping it."""
        self._open('NWNNN')
        self.assertEqual(self._turn(+1), '2')
        self.assertEqual(self._turn(+1), '3+4')
        self.assertEqual(self._turn(+1, single_step=True), '4+5')
        self.assertEqual(self.window._previous_spread(4), 3)

    def test_end_shows_the_spread_turning_forward_ends_with(self):
        """End showed the last page alone, even where turning forward
        shows it beside the page before."""
        title, wide = (constants.SHOW_DOUBLE_AS_ONE_TITLE,
                       constants.SHOW_DOUBLE_AS_ONE_WIDE)
        for layout, alone, end in (('NNNNN', title | wide, '4+5'),
                                   ('NNNNNN', title | wide, '6'),
                                   ('WNNNW', title | wide, '5'),
                                   ('NWNN', title | wide, '3+4'),
                                   # Wide pages paired as any other.
                                   ('NNWWNN', title, '6'),
                                   ('NNWWNN', 0, '5+6')):
            with self.subTest(layout=layout, alone=alone):
                prefs['virtual double page for fitting images'] = alone
                self._open(layout)
                self.window.last_page()
                pump()
                shown = self._shown()
                forward, _back = self._both_ways()
                # Closed before anything is asserted, so that a failure
                # leaves no window for the next layout's to meet.
                self.close_main_window()
                self.assertEqual(end, shown)
                self.assertEqual(end, forward[-1])

    def test_end_with_one_page_at_a_time_shows_the_last_two(self):
        """Turned one page at a time, the pages are shown in every
        pairing, and the last turn shows the last two where they pair."""
        prefs['double step in double page mode'] = False
        for layout, end in (('NNNNNN', '5+6'), ('NNNNW', '5')):
            with self.subTest(layout=layout):
                self._open(layout)
                self.window.last_page()
                pump()
                shown = self._shown()
                self.close_main_window()
                self.assertEqual(end, shown)

    def test_end_before_the_pages_are_out_settles_once_they_are(self):
        """Without the size of every page back to the last wide one,
        End shows the last two pages, and moves on to the last alone
        once the sizes say turning forward shows it so."""
        self._open('NNNNNN')
        handler = self.window.imagehandler
        available = handler.page_is_available

        def not_page_one(page=None):
            return page != 1 and available(page)

        with unittest.mock.patch.object(handler, 'page_is_available',
                                        not_page_one):
            self.window.last_page()
            pump()
            self.assertEqual('5+6', self._shown())
        self.window._page_available(1)
        pump()
        self.assertEqual('6', self._shown())

    def test_one_page_back_from_a_wide_page_shows_two_before_it(self):
        """A turn of one page back from a wide page after narrow ones
        showed the narrow page before it alone, as a turn of two does."""
        self._open('WNNNW')
        self.window.last_page()
        pump()
        self.assertEqual('5', self._shown())
        self.assertEqual(['3+4', '2+3', '1'],
                         [self._turn(-1, single_step=True)
                          for _turn in range(3)])

    def test_one_page_on_before_a_wide_page_shows_the_wide_page(self):
        """A turn of one page on from the two narrow pages before a
        wide one showed the second of them again, alone."""
        self._open('WNNNW')
        self.assertEqual(['2+3', '3+4', '5'],
                         [self._turn(+1, single_step=True)
                          for _turn in range(3)])

    def test_one_page_at_a_time_turns_the_same_way(self):
        """With pages turned one at a time by the preference, as by
        CTRL+PageDown and CTRL+PageUp."""
        prefs['double step in double page mode'] = False
        self._open('NWNNNW')
        self.assertEqual(['2', '3+4', '4+5', '6', '4+5', '3+4', '2', '1'],
                         [self._turn(step) for step in (1,) * 4 + (-1,) * 4])

    def test_one_page_on_from_the_last_two_opens_the_next_book(self):
        """Nothing is left to come in: the last page alone was shown
        again before."""
        self._open('NNNNN')
        self.window.last_page()
        pump()
        self.assertEqual('4+5', self._shown())
        with unittest.mock.patch.object(self.window, 'next_book') as on:
            self._turn(+1, single_step=True)
        on.assert_called_once_with()

# vim: expandtab:sw=4:ts=4
