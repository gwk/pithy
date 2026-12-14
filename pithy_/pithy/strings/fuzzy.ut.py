# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from pithy.strings.fuzzy import fuzzy_match, fuzzy_matches, FuzzyMatch
from utest import utest


utest((0, ()), fuzzy_match, '', '')
utest(None, fuzzy_match, 'a', '')
utest(None, fuzzy_match, 'mp', 'pithy/main')
utest(None, fuzzy_match, 'pp', 'pithy')
utest((30, (0, 1, 6)), fuzzy_match, 'pim', 'pithy/main')
utest((31, (6, 7, 8)), fuzzy_match, 'abc', 'a_b_c/abc')
utest((16, (0, 3)), fuzzy_match, 'fm', 'fooMenu')
utest((14, (1, 2)), fuzzy_match, 'ss', 'ßss')
utest((-2, (3,)), fuzzy_match, 'a', 'xxxa')
utest((25, (0, 1)), fuzzy_match, 'aa', 'aaa')

utest([], fuzzy_matches, 'ab', ['ba', 'b'])
utest([FuzzyMatch('b', 0, ()), FuzzyMatch('a', 0, ())], fuzzy_matches, '', ['b', 'a'])
utest([FuzzyMatch('ab', 25, (0, 1)), FuzzyMatch('Ab', 24, (0, 1)), FuzzyMatch('aB', 24, (0, 1))],
  fuzzy_matches, 'ab', iter(['Ab', 'ba', 'aB', 'ab']))
utest([FuzzyMatch('a', 11, (0,))] * 2, fuzzy_matches, 'a', ['a', 'a'])
