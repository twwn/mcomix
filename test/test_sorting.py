"""The sorters that compare keys in C."""

import random

from mcomix import sorting, tools

from . import MComixTest


class SortTextTest(MComixTest):

    """The text a key is sorted by, in C, as strcmp() compares its
    UTF-8."""

    def _key_sets(self):
        chosen = random.Random(7)
        letters = 'aAbZ0129 -_.\x01\x02\u00e4\u00b2\u0100\U0001f600'
        names = {''.join(chosen.choice(letters)
                         for _ in range(chosen.randrange(8)))
                 for _ in range(300)}
        names |= {'', '0', '00', '007', '7', '1' * 40, '9' * 39, 'a\x01',
                  'a\x02', 'a\x01b', 'a'}
        # Of one kind in each place, as the keys the list sorts by are.
        return ([tools.natural_key(name) for name in names],
                [tools.glib_order_key(name) for name in names],
                [(), ('',), ('a',), ('a', ''), ('a', 'b'), ('ab',)],
                [(), (('a',), 'z'), (('a', ''),), ((), ''), (('',),),
                 (('a',),)],
                [(), (0,), (9,), (10,), (10, 'a'), (100,), (10 ** 12,)])

    def test_the_text_of_a_key_sorts_as_the_key(self):
        for keys in self._key_sets():
            texts = [sorting.sort_text(key).encode('utf-8')
                     for key in keys]
            backwards = [sorting.backwards_text(
                sorting.sort_text(key)).encode('utf-8') for key in keys]
            wrong = [(first, second)
                     for one, first in enumerate(keys)
                     for other, second in enumerate(keys)
                     if (first < second) != (texts[one] < texts[other])
                     or (first == second) != (texts[one] == texts[other])
                     or (first < second)
                     != (backwards[one] > backwards[other])]
            self.assertEqual([], wrong[:5])
