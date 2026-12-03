import unittest

from jobmate.dry_run_plan import inspection_target, propose, resume_draft, reviewed_answers


class DryRunPlanTests(unittest.TestCase):
    def test_targets_are_scoped_to_the_verified_provider(self):
        self.assertEqual(inspection_target("lever", "https://jobs.lever.co/acme/abc?source=x"),
                         "https://jobs.lever.co/acme/abc/apply")
        self.assertEqual(inspection_target("ashby", "https://jobs.ashbyhq.com/acme/a/application"),
                         "https://jobs.ashbyhq.com/acme/a/application")
        for value in ("http://jobs.lever.co/acme/abc", "https://jobs.lever.co@elsewhere.example/acme",
                      "https://jobs.lever.co/acme/%2e%2e/other", "https://jobs.lever.co/acme//other"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                inspection_target("lever", value)

    def test_draft_prioritizes_matched_skills_and_preserves_facts(self):
        facts = [{"kind": "skill", "value": "Python"}, {"kind": "skill", "value": "AWS"},
                 {"kind": "experience", "value": "Maintained CI pipelines"}]
        self.assertEqual(resume_draft(facts, ["aws", "Invented Skill"]), {
            "skill": ["AWS", "Python"], "experience": ["Maintained CI pipelines"]})

    def test_unmapped_and_ambiguous_facts_stay_pending(self):
        fields = [{"label": "Full Name", "type": "text", "required": True},
                  {"label": "Personal email", "type": "email", "required": True},
                  {"label": "Salary History", "type": "number", "required": True},
                  {"label": "Full name", "type": "hidden", "required": True}]
        facts = [{"kind": "name", "value": "Example Owner"}, {"kind": "email", "value": "person@example.net"}]
        self.assertEqual([item["proposal"] for item in propose(fields, facts)],
                         ["Example Owner", None, None, None])
        self.assertIsNone(propose(fields, facts + [{"kind": "name", "value": "Another value"}])[0]["proposal"])

    def test_total_experience_rounds_down_and_keeps_exact_approved_value(self):
        profile = [{"kind": "experience_years", "value": "4.1"}]
        field = {"label": "Total Experience (years) *", "type": "number", "required": True,
                 "numeric_limits": {"step": "0.5"}}
        answer, = propose([field], profile)
        self.assertEqual(answer["proposal"], "4.0")
        self.assertEqual(answer["adjustment"]["exact_years"], "4.1")
        self.assertEqual(propose([{**field, "numeric_limits": {"step": "any"}}], profile)[0]["proposal"], "4.1")

    def test_experience_respects_field_base_and_leaves_unclear_questions_for_review(self):
        profile = [{"kind": "experience_years", "value": "4.1"}]
        field = {"label": "Total years of experience", "type": "number", "required": True}
        off_grid = {**field, "numeric_limits": {"min": "0.2", "step": "0.5"}}
        self.assertEqual(propose([off_grid], profile)[0]["proposal"], "3.7")
        for other in ({**field, "numeric_limits": {"min": "5", "step": "0.5"}},
                      {**field, "numeric_limits": {"max": "4"}},
                      {**field, "numeric_limits": {"step": "5"}},
                      {**field, "label": "Years of relevant experience"}):
            with self.subTest(field=other):
                self.assertIsNone(propose([other], profile)[0]["proposal"])
        self.assertIsNone(propose([field], [])[0]["proposal"])

    def test_review_checks_required_fields_and_rejects_new_or_sensitive_controls(self):
        fields = [{"id": "1", "type": "text", "required": True},
                  {"id": "2", "type": "file", "required": True},
                  {"id": "3", "type": "email", "required": False}]
        self.assertEqual(reviewed_answers(fields, {}, {"1": " Approved "}, True), {"1": "Approved"})
        for updates in ({}, {"9": "Unknown"}, {"2": "data"}, {"1": " "}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                reviewed_answers(fields, {}, updates, True)
        self.assertEqual(reviewed_answers(fields, {}, {}, False), {})
