import unittest

from jobmate.dry_run_plan import (
    compute_run_progress,
    find_missing_required_fields,
    inspection_target,
    is_autopilot_eligible,
    is_reusable_screening_question,
    propose,
    resume_draft,
    reviewed_answers,
    validate_run_preferences,
)
from jobmate.outreach_routes import PREBUILT_EMAIL_SCENARIOS, _build_scenario_template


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

    def test_splits_full_name_and_maps_links(self):
        fields = [
            {"label": "First Name *", "type": "text", "required": True},
            {"label": "Last Name *", "type": "text", "required": True},
            {"label": "LinkedIn Profile", "type": "text", "required": False},
            {"label": "GitHub", "type": "url", "required": False},
        ]
        facts = [
            {"kind": "name", "value": "Mohana Srinivasan"},
            {"kind": "link", "value": "https://www.linkedin.com/in/mohana"},
            {"kind": "link", "value": "https://github.com/mohana"},
        ]
        proposals = propose(fields, facts)
        self.assertEqual([item["proposal"] for item in proposals], [
            "Mohana", "Srinivasan", "https://www.linkedin.com/in/mohana", "https://github.com/mohana",
        ])
        self.assertEqual(proposals[0]["source"], "name")
        self.assertEqual(proposals[2]["source"], "link")

    def test_profile_details_location_headline_and_eeo_handoff(self):
        fields = [
            {"label": "Current Location *", "type": "text", "required": True},
            {"label": "Location (City) *", "type": "text", "required": True},
            {"label": "Current country of residence *", "type": "text", "required": True},
            {"label": "Current Headline", "type": "text", "required": False},
            {"label": "Total years of professional work experience *", "type": "text", "required": True},
            {"label": "Veteran Status", "type": "select", "required": False},
            {"label": "It is important to us to create an accessible and inclusive interview experience", "type": "textarea", "required": False},
        ]
        proposals = propose(
            fields,
            [],
            preferences={"locations": ["Remote", "Chennai, India"]},
            details={"headline": "Senior Cloud & DevOps Engineer", "experience_years": 4},
        )
        self.assertEqual(proposals[0]["proposal"], "Chennai, India")
        self.assertEqual(proposals[0]["source"], "profile_details")
        self.assertEqual(proposals[1]["proposal"], "Chennai")
        self.assertEqual(proposals[2]["proposal"], "India")
        self.assertEqual(proposals[3]["proposal"], "Senior Cloud & DevOps Engineer")
        self.assertEqual(proposals[4]["proposal"], "4")
        self.assertIsNone(proposals[5]["proposal"])
        self.assertEqual(proposals[5]["source"], "handoff_required")
        self.assertIsNone(proposals[6]["proposal"])
        self.assertEqual(proposals[6]["source"], "handoff_required")

    def test_autopilot_gate_approves_complete_verified_forms_and_holds_risks(self):
        verified_fields = [
            {"id": "1", "label": "Full Name", "type": "text", "required": True, "source": "name"},
            {"id": "2", "label": "Email", "type": "email", "required": True, "source": "email"},
        ]
        ok, reason = is_autopilot_eligible(verified_fields, {"1": "Mohan", "2": "mohan@example.com"})
        self.assertTrue(ok)
        self.assertIn("2 field(s)", reason)

        with_optional_eeo = verified_fields + [
            {"id": "3", "label": "Veteran Status", "type": "select", "required": False, "source": "handoff_required"}
        ]
        ok_opt, _ = is_autopilot_eligible(with_optional_eeo, {"1": "Mohan", "2": "mohan@example.com"})
        self.assertTrue(ok_opt)

        with_required_eeo = verified_fields + [
            {"id": "3", "label": "Preferred Pronoun", "type": "text", "required": True, "source": "handoff_required"}
        ]
        ok_sens, _ = is_autopilot_eligible(with_required_eeo, {"1": "Mohan", "2": "mohan@example.com"})
        self.assertFalse(ok_sens)

        with_ai_req = verified_fields + [
            {"id": "4", "label": "Why Stripe?", "type": "textarea", "required": True, "source": "ai_copilot"}
        ]
        ok_ai, _ = is_autopilot_eligible(with_ai_req, {"1": "Mohan", "2": "mohan@example.com", "4": "Draft"})
        self.assertFalse(ok_ai)

        with_missing_file = verified_fields + [
            {"id": "5", "label": "Resume PDF", "type": "file", "required": True, "source": None}
        ]
        ok_file, _ = is_autopilot_eligible(with_missing_file, {"1": "Mohan", "2": "mohan@example.com"})
        self.assertFalse(ok_file)

    def test_select_option_matching_and_uploaded_resume_attachment(self):
        fields = [
            {"label": "Resume / CV *", "type": "file", "required": True},
            {"label": "Are you legally authorized to work in India?", "type": "select", "required": True, "options": ["-- Select --", "Yes, authorized", "No"]},
            {"label": "Country", "type": "select", "required": True, "options": ["United States", "India", "United Kingdom"]},
        ]
        proposals = propose(
            fields,
            [{"kind": "name", "value": "Mohan"}],
            preferences={"work_authorization_details": [{"country": "IN", "authorized": "yes", "sponsorship_now": "no", "sponsorship_later": "no"}], "nationality": "India"},
            uploaded_resume={"filename": "Mohana_Srinivasan-Resume.pdf", "has_file": True},
        )
        self.assertEqual(proposals[0]["source"], "uploaded_resume")
        self.assertEqual(proposals[0]["attachment_filename"], "Mohana_Srinivasan-Resume.pdf")
        self.assertTrue(proposals[0]["attachment_ready"])
        self.assertEqual(proposals[1]["proposal"], "Yes, authorized")
        self.assertEqual(proposals[2]["proposal"], "India")
        ok, _ = is_autopilot_eligible(proposals, {"2": "Yes, authorized", "3": "India"})
        self.assertTrue(ok)

    def test_compute_run_progress_tracks_stages_and_form_percentages(self):
        q = compute_run_progress(state="queued", audit=[{"event": "queued"}])
        self.assertEqual(q["progress_pct"], 15)
        self.assertEqual(q["stages"][0]["status"], "active")

        insp = compute_run_progress(
            state="inspecting",
            audit=[{"event": "queued"}, {"event": "tailoring"}, {"event": "form_filling"}],
        )
        self.assertEqual(insp["progress_pct"], 48)

        fields = [
            {"id": "1", "type": "text", "required": True, "source": "name"},
            {"id": "2", "type": "email", "required": True, "source": "email"},
            {"id": "3", "type": "textarea", "required": False, "source": None},
            {"id": "4", "type": "file", "required": True, "source": "uploaded_resume", "attachment_ready": True},
        ]
        rev = compute_run_progress(state="needs_approval", fields=fields, answers={"1": "Mohan", "2": "m@x.com"})
        self.assertEqual(rev["form_pct"], 67)
        self.assertEqual(rev["required_ready"], 3)
        self.assertEqual(rev["required_total"], 3)
        self.assertEqual(rev["progress_pct"], 75)

        app = compute_run_progress(state="approved", fields=fields, answers={"1": "Mohan", "2": "m@x.com"}, tracked_state="applied", receipt_ref="GH-123")
        self.assertEqual(app["progress_pct"], 100)
        self.assertTrue(app["is_submitted"])
        self.assertTrue(all(st["status"] == "done" for st in app["stages"]))

    def test_validate_run_preferences_enforces_role_location_score_and_cap(self):
        prefs = {
            "target_roles": ["DevOps Engineer"],
            "min_match_score": 55,
            "min_route_coverage": 60,
            "channels": {"employer_ats": {"enabled": True, "daily_limit": 5}},
        }
        good_scored = {
            "score": 65,
            "coverage": 80,
            "blockers": [],
            "components": {
                "title": {"evidence": {"matched_roles": ["DevOps Engineer"]}},
                "location": {"value": 0.95, "evidence": {"geography_matched": True, "mode_matched": True, "priority": 2, "preferred_pair": {"location": "Chennai, India", "mode": "onsite"}}},
            },
        }
        ok = validate_run_preferences(job={"company": "Tekion", "title": "Senior DevOps"}, scored=good_scored, prefs=prefs)
        self.assertTrue(ok["passed"])

        bad_loc = {
            **good_scored,
            "blockers": ["location_or_work_mode_conflict"],
            "components": {
                "title": {"evidence": {"matched_roles": ["DevOps Engineer"]}},
                "location": {"value": 0.0, "evidence": {"geography_matched": False, "mode_matched": True, "locations": ["Germany (Remote)"], "workplace": "remote"}},
            },
        }
        hold = validate_run_preferences(job={"company": "Grafana", "title": "SRE", "locations": ["Germany (Remote)"]}, scored=bad_loc, prefs=prefs)
        self.assertFalse(hold["passed"])
        self.assertIn("Germany (Remote)", hold["summary"])

    def test_sponsorship_by_job_country_and_prior_employment_verification(self):
        facts = [
            {"kind": "name", "value": "Mohana Srinivasan"},
            {"kind": "email", "value": "mohan@example.com"},
        ]
        prefs = {
            "work_authorization": [
                {"country": "IN", "status": "authorized"},
                {"country": "US", "status": "requires_sponsorship"},
            ]
        }
        details = {"work_history": [{"company": "TCS", "title": "Cloud Engineer"}]}
        fields = [
            {"label": "First Name", "type": "text", "required": True},
            {"label": "Will you now or in the future require employment sponsorship?", "type": "select", "required": True, "options": ["Yes", "No"]},
            {"label": "Have you ever worked at MongoDB before?", "type": "select", "required": True, "options": ["Yes", "No"]},
            {"label": "Have you ever worked at TCS before?", "type": "select", "required": True, "options": ["Yes", "No"]},
        ]
        india_res = propose(
            fields,
            facts,
            prefs,
            details=details,
            job={"company": "MongoDB (India)", "title": "Cloud Operations Engineer", "locations": ["Bengaluru"]},
        )
        self.assertEqual(india_res[1]["proposal"], "No")
        self.assertEqual(india_res[2]["proposal"], "No")
        self.assertEqual(india_res[3]["proposal"], "Yes")
        ok, _ = is_autopilot_eligible(india_res, {item["id"]: item["proposal"] for item in india_res if item["proposal"]})
        self.assertTrue(ok)

        us_res = propose(
            [fields[1]],
            facts,
            prefs,
            details=details,
            job={"company": "MongoDB", "title": "Cloud Engineer", "locations": ["New York, NY"]},
        )
        self.assertEqual(us_res[0]["proposal"], "Yes")

    def test_saved_answers_notice_opt_ins_discovery_and_prebuilt_emails(self):
        fields = [
            {"label": "Would you like to stay up to date with MongoDB Culture?", "type": "select", "required": False, "options": ["Yes", "No"]},
            {"label": "How did you learn about this job?", "type": "checkbox", "required": True, "options": ["Other", "Linkedin", "Glassdoor"]},
            {"label": "What is your notice period?", "type": "select", "required": True, "options": ["Immediate", "30 days", "60 days"]},
            {"label": "Expected CTC", "type": "number", "required": True},
            {"label": "Custom security policy question", "type": "select", "required": True, "options": ["Agree", "Decline"]},
            {"label": "Do you, now or in the future, require a work permit, visa, or additional right to work support?", "type": "select", "required": True, "options": ["Yes", "No"]},
            {"label": "Zscaler Privacy Policy", "type": "checkbox", "required": True, "options": ["I Agree"]},
        ]
        proposals = propose(
            fields,
            [{"kind": "name", "value": "Mohan"}],
            preferences={
                "notice_days": 0,
                "minimum_salary": {"currency": "INR", "annual_amount": 1800000},
                "work_authorization": [{"country": "IN", "status": "authorized"}],
            },
            saved_answers={"Custom security policy question": "Agree"},
            job={"company": "Zscaler (India)", "title": "SRE", "locations": ["Bengaluru, India"]},
        )
        self.assertEqual(proposals[0]["proposal"], "No")
        self.assertEqual(proposals[1]["proposal"], "Linkedin")
        self.assertEqual(proposals[2]["proposal"], "Immediate")
        self.assertEqual(proposals[3]["proposal"], "1800000")
        self.assertEqual(proposals[4]["proposal"], "Agree")
        self.assertEqual(proposals[4]["source"], "saved_answer")
        self.assertEqual(proposals[5]["proposal"], "No")
        self.assertEqual(proposals[6]["proposal"], "I Agree")

        self.assertTrue(is_reusable_screening_question({"label": "Expected CTC", "type": "text"}))
        self.assertFalse(is_reusable_screening_question({"label": "Gender", "type": "select", "source": "handoff_required"}))
        self.assertFalse(is_reusable_screening_question({"label": "First Name", "type": "text"}))

        tpl = _build_scenario_template(
            PREBUILT_EMAIL_SCENARIOS[0]["id"],
            sender="Mohana Srinivasan",
            headline="Senior DevOps Engineer",
            years="5",
            skills=["AWS", "Kubernetes", "Terraform"],
            notice_days=0,
            location_str="Chennai Hybrid, Bengaluru Hybrid",
            company="Freshworks",
            role_title="Senior SRE",
            recipient_name="Priya",
        )
        self.assertIn("Freshworks", tpl["subject"])
        self.assertIn("immediate onboarding", tpl["body"])
        self.assertIn("Kubernetes", tpl["body"])

    def test_paused_form_blockers_tekion_grafana_okta_gitlab(self):
        fields = [
            {"label": "Resume/CV", "type": "file", "required": True},
            {"label": "Resume/CV", "type": "textarea", "required": True},
            {"label": "LinkedIn Profile (Strongly Preferred)", "type": "text", "required": True},
            {"label": "Total Years of Work Experience", "type": "text", "required": True},
            {"label": "What is your notice period? (e.g., Immediate, 15 days, 30 days)", "type": "textarea", "required": True},
            {"label": "What country and time zone are you based in?", "type": "text", "required": True},
            {"label": "Are you based in the UK, Germany, Sweden, Spain or Ireland?", "type": "select", "required": True, "options": ["Yes", "No"]},
            {"label": "Have you previously been employed by Okta, Inc. or any of its subsidiaries in the past?", "type": "select", "required": True, "options": ["Yes", "No"]},
            {"label": "Will you now or in the future require sponsorship for employment visa status?", "type": "text", "required": True},
            {"label": "Nationality", "type": "text", "required": True},
            {"label": "Veteran Status", "type": "text", "required": False},
        ]
        proposals = propose(
            fields,
            [{"kind": "name", "value": "Mohana Srinivasan"}, {"kind": "experience_years", "value": "4"}],
            preferences={
                "notice_days": 0,
                "country": "IN",
                "work_authorization": [{"country": "IN", "status": "authorized"}],
            },
            details={
                "linkedin_url": "https://www.linkedin.com/in/mohan6201",
                "location": "Chennai, Tamil Nadu, India",
                "work_history": [{"company": "CloudScale Infra", "role": "AWS DevOps Engineer"}],
            },
            uploaded_resume={"id": 1, "filename": "Mohana_Srinivasan-Resume.pdf", "has_file": True},
            job={"company": "Okta (India)", "title": "Cloud Engineer", "locations": ["Bengaluru, India"]},
        )
        by_label = {item["label"]: item for item in proposals}
        self.assertTrue(proposals[0]["attachment_ready"])
        self.assertEqual(proposals[0]["source"], "uploaded_resume")
        self.assertEqual(proposals[1]["proposal"], "See attached PDF résumé (Mohana_Srinivasan-Resume.pdf).")
        self.assertEqual(by_label["LinkedIn Profile (Strongly Preferred)"]["proposal"], "https://www.linkedin.com/in/mohan6201")
        self.assertEqual(by_label["Total Years of Work Experience"]["proposal"], "4")
        self.assertEqual(
            by_label["What is your notice period? (e.g., Immediate, 15 days, 30 days)"]["proposal"],
            "Immediate joiner (0 days notice)",
        )
        self.assertIn("IST", by_label["What country and time zone are you based in?"]["proposal"])
        self.assertEqual(by_label["Are you based in the UK, Germany, Sweden, Spain or Ireland?"]["proposal"], "No")
        self.assertEqual(by_label["Have you previously been employed by Okta, Inc. or any of its subsidiaries in the past?"]["proposal"], "No")
        self.assertEqual(by_label["Will you now or in the future require sponsorship for employment visa status?"]["proposal"], "No")
        self.assertEqual(by_label["Nationality"]["proposal"], "Indian")
        self.assertEqual(by_label["Veteran Status"]["source"], "handoff_required")
        answers = {p["id"]: p["proposal"] for p in proposals if p.get("proposal")}
        self.assertEqual(find_missing_required_fields(proposals, answers), [])
        ok, _ = is_autopilot_eligible(proposals, answers)
        self.assertTrue(ok)
