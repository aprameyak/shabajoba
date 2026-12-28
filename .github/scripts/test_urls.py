import unittest

from validate_listings import validate_entry


def violations(url):
    entry = {
        'company': 'Acme', 'role': 'Electrical Engineering Intern', 'location': 'Austin, TX',
        'type': 'summer', 'season': 'Summer 2027', 'education': 'Undergrad', 'url': url,
        'sponsorship': 'Unknown', 'citizenship': 'Unknown', 'date_added': '2026-01-01',
    }
    return [v for _, _, v in validate_entry(entry) if v.startswith('url must')]


class UrlTest(unittest.TestCase):
    def test_http_and_closed_urls_pass(self):
        for url in ('', 'http://example.com/job', 'https://example.com/job'):
            self.assertEqual(violations(url), [], url)

    def test_other_urls_fail(self):
        for url in ('example.com/job', 'javascript:alert(1)', 'ftp://example.com'):
            self.assertEqual(len(violations(url)), 1, url)

    def test_malformed_http_urls_fail(self):
        for url in ('http://', 'https:///job', 'https://example.com:99999/job', 'https://[bad/job'):
            self.assertEqual(len(violations(url)), 1, url)


if __name__ == '__main__':
    unittest.main()
