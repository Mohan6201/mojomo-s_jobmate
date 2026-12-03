from datetime import date, datetime, timezone
import unittest

from jobmate.tracking import application_key, public_posting_url, validate_receipt, validate_transition


class TrackingTests(unittest.TestCase):
    def test_role_key_normalizes_whitespace_and_case(self):
        self.assertEqual(application_key(" ACME ", "Cloud  Engineer"), application_key("acme", "cloud engineer"))
        self.assertNotEqual(application_key("ACME", "Cloud Engineer"), application_key("ACME", "Platform Engineer"))

    def test_posting_url_keeps_role_but_rejects_account_links(self):
        self.assertEqual(public_posting_url("https://employer.example/apply?role=Cloud%20Engineer#top"),
                         "https://employer.example/apply?role=Cloud%20Engineer")
        for url in ("http://employer.example/apply", "https://person@employer.example/apply",
                    "https://employer.example/apply?token=secret", "https://team.local/apply"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                public_posting_url(url)

    def test_receipt_preserves_known_date_without_inventing_time(self):
        now = datetime(2026, 12, 2, 15, tzinfo=timezone.utc)
        result = validate_receipt("EXAMPLE-123", "Application Received!",
                                  submitted_on=date(2026, 12, 2), now=now)
        self.assertEqual(result, date(2026, 12, 2))

    def test_incomplete_or_unconfirmed_receipts_are_rejected(self):
        now = datetime(2026, 12, 2, 15, tzinfo=timezone.utc)
        for excerpt, day in (("Ready to apply", date(2026, 12, 2)),
                             ("Application was not received", date(2026, 12, 2)),
                             ("Application received", date(2026, 12, 3))):
            with self.subTest(excerpt=excerpt), self.assertRaises(ValueError):
                validate_receipt("EXAMPLE-123", excerpt, submitted_on=day, now=now)
        with self.assertRaises(ValueError):
            validate_receipt("EXAMPLE-123", "Application received",
                              submitted_at=datetime(2026, 12, 1), now=now)

    def test_status_transition_never_marks_applied_directly(self):
        validate_transition("applied", "interview")
        validate_transition("interview", "offer")
        with self.assertRaises(ValueError):
            validate_transition("needs_approval", "applied")
        with self.assertRaises(ValueError):
            validate_transition("saved", "offer")
