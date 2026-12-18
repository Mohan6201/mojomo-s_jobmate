from datetime import timezone
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from jobmate_worker.sources import Board, InvalidFeed, classify_posting_taxonomy, fetch, grouping_key, honor_robots, normalize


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

    def test_workday_supports_search_token_and_detail_payload(self):
        board = Board("workday", "trimble.wd1.myworkdayjobs.com|trimble|TrimbleCareers|Chennai", "Trimble")
        row = {
            "title": "Staff SRE",
            "externalPath": "/job/Chennai/Staff-SRE_123",
            "locationsText": "India - Chennai",
            "_detail": {
                "title": "Staff Site Reliability Engineer",
                "jobDescription": "<p>Manage AWS, Kubernetes, and Terraform.</p>",
                "remoteType": "Hybrid",
                "location": "India - Chennai",
                "startDate": "2026-12-03T08:00:00Z",
            },
        }
        job, = normalize(board, {"jobPostings": [row]})
        self.assertEqual(job.title, "Staff Site Reliability Engineer")
        self.assertEqual(job.workplace, "hybrid")
        self.assertEqual(job.locations, ("India - Chennai",))
        self.assertIn("Kubernetes", job.description)

    def test_workable_pinpoint_rippling_himalayas_jobicy_and_wwr_normalization(self):
        wb, = normalize(
            Board("workable", "acme", "Acme"),
            {
                "jobs": [
                    {
                        "shortcode": "ABC123",
                        "title": "Cloud Engineer",
                        "url": "https://apply.workable.com/j/ABC123",
                        "application_url": "https://apply.workable.com/j/ABC123/apply",
                        "telecommuting": True,
                        "city": "Chennai",
                        "country": "India",
                        "published_on": "2026-12-03",
                        "description": "<p>AWS Kubernetes</p>",
                    }
                ]
            },
        )
        self.assertEqual(wb.workplace, "remote")
        self.assertIn("Chennai", wb.locations[0])

        pp, = normalize(
            Board("pinpoint", "acme", "Acme"),
            {
                "data": [
                    {
                        "id": "p1",
                        "title": "DevOps Lead",
                        "url": "https://acme.pinpointhq.com/en/postings/p1",
                        "workplace_type": "hybrid",
                        "location": {"name": "Chennai, India"},
                        "description": "<p>Terraform</p>",
                    }
                ]
            },
        )
        self.assertEqual(pp.workplace, "hybrid")

        rp, = normalize(
            Board("rippling", "acme", "Acme"),
            [
                {
                    "uuid": "r1",
                    "name": "SRE",
                    "url": "https://ats.rippling.com/acme/jobs/r1",
                    "workLocation": {"label": "Bengaluru, India"},
                }
            ],
        )
        self.assertEqual(rp.locations, ("Bengaluru, India",))

        hm, = normalize(
            Board("himalayas", "devops", "Himalayas"),
            {
                "jobs": [
                    {
                        "guid": "https://himalayas.app/companies/foo/jobs/sre",
                        "applicationLink": "https://boards.greenhouse.io/foo/jobs/9",
                        "title": "Senior SRE",
                        "companyName": "FooCloud",
                        "locationRestrictions": ["India"],
                        "pubDate": 1796374217,
                        "description": "Prometheus and EKS",
                    }
                ]
            },
        )
        self.assertEqual(hm.company, "FooCloud")
        self.assertEqual(hm.workplace, "remote")

        jb, = normalize(
            Board("jobicy", "india", "Jobicy"),
            {
                "jobs": [
                    {
                        "id": 42,
                        "url": "https://jobicy.com/jobs/42-devops",
                        "jobTitle": "DevOps Engineer",
                        "companyName": "RemoteCo",
                        "jobGeo": "India",
                        "pubDate": "2026-12-04T05:35:13+00:00",
                        "jobDescription": "AWS and Linux",
                    }
                ]
            },
        )
        self.assertEqual(jb.company, "RemoteCo")

        wwr, = normalize(
            Board("weworkremotely", "remote-devops-sysadmin-jobs", "WWR"),
            {
                "jobs": [
                    {
                        "id": "https://weworkremotely.com/remote-jobs/acme-sre",
                        "url": "https://weworkremotely.com/remote-jobs/acme-sre",
                        "title": "AcmeCorp: Platform SRE",
                        "region": "Anywhere in the World",
                        "pubDate": "Fri, 04 Dec 2026 06:04:10 +0000",
                        "description": "<p>Kubernetes</p>",
                    }
                ]
            },
        )
        self.assertEqual(wwr.company, "AcmeCorp")
        self.assertEqual(wwr.title, "Platform SRE")

    def test_greenhouse_embedded_gh_jid_canonicalizes_to_hosted_board(self):
        row = {
            "id": 8012760003,
            "title": "Senior Engineer II - SRE",
            "location": {"name": "Chennai"},
            "absolute_url": "https://www.contentstack.com/company/careers/8012760003?gh_jid=8012760003",
            "first_published": "2026-12-01T10:00:00Z",
            "content": "<p>AWS SRE</p>",
        }
        job, = normalize(Board("greenhouse", "contentstack", "Contentstack"), {"jobs": [row, ], "meta": {"total": 1}})
        self.assertEqual(job.apply_url, "https://job-boards.greenhouse.io/contentstack/jobs/8012760003")

    def test_classify_posting_taxonomy_assigns_category_and_seniority(self):
        self.assertEqual(
            classify_posting_taxonomy("Senior Cloud DevOps Engineer", "AWS Terraform Kubernetes"),
            {"category": "Cloud / DevOps / SRE", "seniority": "senior"},
        )
        self.assertEqual(
            classify_posting_taxonomy("Software Engineer Intern", "Python React"),
            {"category": "Backend / Platform", "seniority": "entry"},
        )
