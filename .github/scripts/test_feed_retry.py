import unittest
from unittest import mock

import requests

import scrape_jobs


class GetFeedTests(unittest.TestCase):
    def run_get(self, *results):
        with mock.patch.object(scrape_jobs.requests, 'get', side_effect=results) as get:
            with mock.patch.object(scrape_jobs.time, 'sleep'):
                return scrape_jobs.get_feed('u'), get.call_count

    def test_retries_server_errors_and_dropped_connections(self):
        ok = mock.Mock(status_code=200)
        self.assertEqual(self.run_get(mock.Mock(status_code=503), requests.ConnectionError(), ok), (ok, 3))

    def test_does_not_retry_client_errors(self):
        missing = mock.Mock(status_code=404)
        self.assertEqual(self.run_get(missing), (missing, 1))

    def test_returns_the_last_server_error(self):
        down = mock.Mock(status_code=503)
        self.assertEqual(self.run_get(down, down, down, down), (down, 4))


class JobrightHealthTests(unittest.TestCase):
    @mock.patch.object(scrape_jobs, 'get_feed')
    def test_seen_openings_count_once_without_being_added_again(self, feed):
        row = '| Acme | [Electrical Engineering Intern - Summer 2027](https://jobright.ai/jobs/info/abc) | Austin, TX |'
        feed.return_value.text = row + '\n' + row
        with mock.patch('builtins.print') as log:
            job, = scrape_jobs.scrape_jobright(set())
            self.assertEqual(scrape_jobs.scrape_jobright({job['key']}), [])
            log.assert_called_with('jobright: 1 EE candidates')


if __name__ == '__main__':
    unittest.main()
