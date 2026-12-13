import unittest

from check_scrape_health import check

BASELINE = {'sources': {'simplify': 31, 'jobright': 4}, 'max_error_lines': 2}


class CheckTest(unittest.TestCase):
    def test_healthy(self):
        log = 'simplify: 30 EE/hardware candidates\nCompetitor [jobright]: 4 EE candidates\n'
        self.assertEqual(check(log, BASELINE), [])

    def test_zero_candidates(self):
        log = 'simplify: 0 EE/hardware candidates\nCompetitor [jobright]: 4 EE candidates\n'
        self.assertEqual(len(check(log, BASELINE)), 1)

    def test_missing_source(self):
        log = 'simplify: 30 EE/hardware candidates\n'
        self.assertEqual(check(log, BASELINE), ['jobright: no result in log'])

    def test_too_many_errors(self):
        log = ('simplify: 30 EE/hardware candidates\njobright: 4 EE candidates\n'
               'Lever error [a]: x\nLever error [b]: x\nLever error [c]: x\n')
        self.assertEqual(len(check(log, BASELINE)), 1)


if __name__ == '__main__':
    unittest.main()
