from datetime import datetime, timedelta, timezone
import unittest

from jobmate.routing import decide

NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)
JOB = {
    "company": "Acme", "score": 84, "coverage": 80, "blockers": [], "active": True,
    "ats_type": "greenhouse", "apply_url": "https://job-boards.greenhouse.io/acme/jobs/123",
    "source_timestamp": NOW - timedelta(days=3), "source_timestamp_kind": "first_published",
}
CHANNELS = {
    "employer_ats": {"enabled": True, "daily_limit": 5, "outreach_limit": 0},
    "email": {"enabled": True, "daily_limit": 0, "outreach_limit": 2},
    "linkedin": {"enabled": True, "daily_limit": 4, "outreach_limit": 1},
}
PREFERENCES = {"channels": CHANNELS, "approval_required": True, "min_match_score": 75}
REFERRER = {"kind": "referrer", "channel": "linkedin"}
RECRUITER = {"kind": "recruiter", "channel": "email"}


class RoutingTests(unittest.TestCase):
    def route(self, job=None, preferences=None, contacts=(), usage=None, applied=False):
        return decide({**JOB, **(job or {})}, {**PREFERENCES, **(preferences or {})},
                      contacts, usage or {}, applied, NOW)

    def test_known_recent_referral_prefers_referral_and_records_direct_fallback(self):
        result = self.route(contacts=[RECRUITER, REFERRER])
        self.assertEqual(result["strategy"], "REFERRAL_FIRST")
        self.assertEqual(result["channel"], "linkedin")
        self.assertEqual(result["fallback"]["destination"], JOB["apply_url"])
        self.assertEqual(result["evidence"]["publication_age_days"], 3)
        self.assertTrue(result["evidence"]["advisory_only"])

    def test_exhausted_outreach_prefers_available_recruiter_then_direct(self):
        usage = {("linkedin", "outreach"): 1}
        self.assertEqual(self.route(contacts=[REFERRER, RECRUITER], usage=usage)["strategy"],
                         "EMAIL_RECRUITER")
        usage[("email", "outreach")] = 2
        self.assertEqual(self.route(contacts=[REFERRER, RECRUITER], usage=usage)["strategy"], "DIRECT_ATS")

    def test_created_or_old_timestamp_cannot_justify_outreach(self):
        for job in ({"source_timestamp_kind": "provider_created"},
                    {"source_timestamp": NOW - timedelta(days=30)}):
            result = self.route(job=job, contacts=[REFERRER])
            self.assertEqual(result["strategy"], "DIRECT_ATS")
        created = self.route(job={"source_timestamp_kind": "provider_created"})
        self.assertIsNone(created["evidence"]["publication_age_days"])

    def test_portal_handoff_requires_verified_allowed_url_and_remaining_cap(self):
        verified = {"kind": "portal", "channel": "linkedin",
                    "destination": "https://www.linkedin.com/jobs/view/123"}
        usage = {("employer_ats", "application"): 5}
        result = self.route(contacts=[verified], usage=usage)
        self.assertEqual(result["strategy"], "PORTAL_APPLY")
        self.assertEqual(result["destination"], verified["destination"])
        spoof = {**verified, "destination": "https://linkedin.com@elsewhere.example/jobs/123"}
        self.assertEqual(self.route(contacts=[spoof], usage=usage)["strategy"], "SKIP")

    def test_skips_closed_duplicate_excluded_and_ineligible_jobs(self):
        for job in ({"active": False}, {"score": 74}, {"coverage": 59}, {"blockers": ["salary"]}):
            with self.subTest(job=job):
                self.assertEqual(self.route(job=job)["strategy"], "SKIP")
        self.assertEqual(self.route(applied=True)["strategy"], "SKIP")
        self.assertEqual(self.route(preferences={"blocked_employers": ["ACME"]})["strategy"], "SKIP")
        self.assertEqual(self.route(preferences={"channels": {}})["strategy"], "SKIP")
        ext = self.route(job={"ats_type": "workday", "apply_url": "https://trimble.wd1.myworkdayjobs.com/en-US/job/123"})
        self.assertEqual(ext["strategy"], "SKIP")
        self.assertIn("External board (workday)", ext["reason"])
