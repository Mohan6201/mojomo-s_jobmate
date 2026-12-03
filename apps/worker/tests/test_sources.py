from datetime import timezone
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from jobmate_worker.sources import Board, InvalidFeed, fetch, grouping_key, honor_robots, normalize


class IngestionAdapterTests(unittest.TestCase):
    def test_greenhouse_uses_publication_time_and_keeps_meaningful_url_parameters(self):
        row = {"id": 3, "title": "Platform Engineer", "location": {"name": "Chennai; Remote, India"},
               "absolute_url": "https://boards.greenhouse.io/acme/jobs/3?utm_source=test&view=a",
               "first_published": "2026-11-30T12:00:00-05:00", "updated_at": "2026-12-01T13:00:00Z",
               "content": "&lt;p&gt;Terraform and AWS&lt;/p&gt;"}
        board = Board("greenhouse", "acme", "Acme")
        job, = normalize(board, {"jobs": [row, row], "meta": {"total": 2}})
        self.assertEqual(job.timestamp_kind, "first_published")
        self.assertEqual(job.timestamp.hour, 17)
        self.assertEqual(job.timestamp.tzinfo, timezone.utc)
        self.assertEqual(job.apply_url, "https://job-boards.greenhouse.io/acme/jobs/3?view=a")
        self.assertEqual(job.locations, ("Chennai", "Remote, India"))
        self.assertEqual(job.description, "Terraform and AWS")

    def test_lever_treats_optional_created_time_as_provider_creation(self):
        row = {"id": "x", "text": "DevOps", "applyUrl": "https://jobs.lever.co/acme/x/apply",
               "hostedUrl": "https://jobs.lever.co/acme/x", "createdAt": 1796083200000,
               "categories": {"location": "Chennai", "allLocations": ["Chennai", "Bengaluru"]}}
        board = Board("lever", "acme", "Acme")
        job, = normalize(board, [row])
        self.assertEqual(job.timestamp_kind, "provider_created")
        self.assertEqual(job.locations, ("Chennai", "Bengaluru"))
        row.pop("createdAt")
        job, = normalize(board, [row])
        self.assertIsNone(job.timestamp)
        self.assertIsNone(job.timestamp_kind)

    def test_ashby_keeps_listed_jobs_and_preserves_last_publication(self):
        row = {"id": "x", "title": "SRE", "jobUrl": "https://jobs.ashbyhq.com/acme/x",
               "applyUrl": "https://jobs.ashbyhq.com/acme/x/application", "location": "India",
               "secondaryLocations": [{"location": "USA"}], "isListed": True,
               "publishedAt": "2026-12-01T12:00:00Z", "workplaceType": "Remote"}
        jobs = normalize(Board("ashby", "acme", "Acme"), {"jobs": [row, {**row, "isListed": False}]})
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].timestamp_kind, "last_published")
        self.assertEqual(jobs[0].workplace, "remote")
        self.assertEqual(jobs[0].locations, ("India", "USA"))

    def test_rejects_partial_snapshot_and_wrong_destination(self):
        with self.assertRaises(InvalidFeed):
            normalize(Board("greenhouse", "acme", "Acme"), {"jobs": [], "meta": {"total": 10}})
        row = {"id": "x", "text": "DevOps", "applyUrl": "https://jobs.lever.co/another/x/apply",
               "hostedUrl": "https://jobs.lever.co/acme/x"}
        with self.assertRaises(InvalidFeed):
            normalize(Board("lever", "acme", "Acme"), [row])

    def test_ashby_robots_401_allows_only_the_public_feed_request(self):
        robots_url = "https://api.ashbyhq.com/robots.txt"
        feed_url = "https://api.ashbyhq.com/posting-api/job-board/acme"
        robots_error = HTTPError(robots_url, 401, "Unauthorized", {}, None)
        feed_error = HTTPError(feed_url, 401, "Unauthorized", {}, None)
        opener = Mock()
        opener.open.side_effect = [robots_error, feed_error]

        with patch("jobmate_worker.sources.build_opener", return_value=opener), \
                patch("jobmate_worker.sources.ROBOTS_CACHE", {}), \
                self.assertRaises(HTTPError) as error:
            fetch(Board("ashby", "acme", "Acme"), "")

        self.assertIs(error.exception, feed_error)
        self.assertEqual([call.args[0].full_url for call in opener.open.call_args_list],
                         [robots_url, feed_url])

    def test_ashby_robots_401_still_blocks_other_paths(self):
        opener = Mock()
        opener.open.side_effect = HTTPError(
            "https://api.ashbyhq.com/robots.txt", 401, "Unauthorized", {}, None)
        with patch("jobmate_worker.sources.ROBOTS_CACHE", {}), self.assertRaises(HTTPError):
            honor_robots(opener, "https://api.ashbyhq.com/other", "MOJOMO-Jobmate/0.1")

    def test_ashby_honors_a_successful_robots_disallow(self):
        opener = Mock()
        response = opener.open.return_value.__enter__ = Mock()
        response.return_value.read.return_value = b"User-agent: *\nDisallow: /posting-api/"
        opener.open.return_value.__exit__ = Mock(return_value=False)
        with patch("jobmate_worker.sources.ROBOTS_CACHE", {}), self.assertRaises(InvalidFeed):
            honor_robots(opener, "https://api.ashbyhq.com/posting-api/job-board/acme", "MOJOMO-Jobmate/0.1")

    def test_grouping_normalizes_case_and_whitespace(self):
        self.assertEqual(grouping_key("ACME", "DevOps  Engineer"), grouping_key("acme", " devops engineer "))
        self.assertNotEqual(grouping_key("acme", "DevOps Engineer"), grouping_key("other", "DevOps Engineer"))
