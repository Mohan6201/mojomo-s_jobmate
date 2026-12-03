import unittest

from jobmate.scoring import score_job


def job(description, title="Senior DevOps Engineer", locations=("Chennai, India",), workplace="hybrid"):
    return {"title": title, "description": description, "locations": locations, "workplace": workplace}


def fact(kind, value):
    return {"kind": kind, "value": value}


class ScoringTests(unittest.TestCase):
    def test_all_components_and_no_unapproved_skill_credit(self):
        profile = [fact("skill", "AWS"), fact("skill", "Terraform"),
                   fact("experience", "Helped with a Kubernetes migration"),
                   fact("experience_years", "4.1")]
        preferences = {"target_roles": ["DevOps Engineer"], "locations": ["Chennai"],
                       "work_modes": ["hybrid"],
                       "minimum_salary": {"currency": "INR", "annual_amount": 1_400_000}}
        description = ("Amazon Web Services, Terraform, and Kubernetes.\n"
                       "5+ years of DevOps experience.\nINR 1,200,000 - 1,600,000 per year.")
        result = score_job(profile, preferences, job(description))
        skills = result["components"]["skills"]["evidence"]
        self.assertEqual(skills["matched_approved"], ["AWS", "Terraform"])
        self.assertEqual(skills["mentioned_without_approval"], ["Kubernetes"])
        self.assertEqual(result["coverage"], 100)
        self.assertEqual(result["components"]["experience"]["value"], .82)
        self.assertEqual(result["components"]["salary"]["value"], .5)
        self.assertFalse(result["blockers"])
        self.assertTrue(0 <= result["score"] <= 100)

    def test_unknown_salary_workplace_and_experience_are_excluded_from_coverage(self):
        preferences = {"locations": ["India"], "work_modes": ["remote"],
                       "minimum_salary": {"currency": "INR", "annual_amount": 1_000_000}}
        result = score_job([fact("skill", "Python")], preferences,
                           job("Python. Competitive salary. Several years.", locations=("Remote",),
                               workplace="remote"))
        self.assertEqual(result["coverage"], 50)
        self.assertIsNone(result["components"]["location"]["value"])
        self.assertIsNone(result["components"]["experience"]["value"])
        self.assertIsNone(result["components"]["salary"]["value"])

    def test_known_salary_and_location_conflicts_are_explicit(self):
        preferences = {"locations": ["India"], "work_modes": ["remote"],
                       "minimum_salary": {"currency": "USD", "annual_amount": 100_000},
                       "work_authorization": [{"country": "US", "status": "requires_sponsorship"}]}
        result = score_job([fact("skill", "Python")], preferences,
                           job("Python. No visa sponsorship. USD 60,000–80,000 annual.",
                               locations=("USA",), workplace="onsite"))
        self.assertEqual(set(result["blockers"]), {"location_or_work_mode_conflict",
                                                   "published_salary_below_minimum",
                                                   "explicit_us_sponsorship_conflict"})

    def test_conflicting_experience_and_salary_evidence_stay_unknown(self):
        profile = [fact("experience_years", "4.1"), fact("experience", "5 years")]
        result = score_job(profile, {"minimum_salary": {"currency": "USD", "annual_amount": 95000}},
                           job("3 years of experience.\n5 years of experience.\n"
                               "USD 80,000 per year. USD 100,000 per year."))
        self.assertIsNone(result["components"]["experience"]["value"])
        self.assertIsNone(result["components"]["salary"]["value"])

    def test_location_picker_values_against_employer_geography(self):
        cases = [
            ("Bangalore", "Bengaluru, India", "hybrid", True),
            ("Bangalore, Karnataka", "India", "onsite", True),
            ("Pune, India", "Chennai, India", "hybrid", False),
            ("India", "Chennai, India", "onsite", None),
            ("Remote – India only", "Chennai, India", "remote", True),
            ("Remote – U.S. or Canada", "Chennai, India", "remote", False),
            ("Remote – U.S. or Canada", "Seattle, United States", "remote", True),
            ("Remote – worldwide", "Chennai, India", "remote", True),
            ("Remote only", "Chennai, India", "remote", None),
            ("Remote – APAC", "India", "remote", None),
            ("Remote – United States excluding New York", "New York, United States", "remote", None),
        ]
        for offered, preferred, mode, expected in cases:
            with self.subTest(offered=offered, preferred=preferred):
                result = score_job([], {"locations": [preferred], "work_modes": [mode]},
                                   job("", locations=(offered,), workplace=mode))
                self.assertIs(result["components"]["location"]["evidence"]["geography_matched"], expected)

    def test_embedding_is_reproducible_and_never_reports_a_skill(self):
        data = job("Need Terraform and Kubernetes.")
        profile = [fact("experience", "Terraform and Kubernetes")]
        first = score_job(profile, {}, data)
        self.assertEqual(first, score_job(profile, {}, data))
        self.assertGreater(first["components"]["embedding"]["value"], 0)
        self.assertEqual(first["components"]["skills"]["evidence"]["matched_approved"], [])

    def test_role_filters_use_title_specialty_and_not_shared_skills(self):
        targets = ["AWS DevOps Engineer", "SRE", "Cloud Engineer", "Platform Engineer"]
        cases = [
            ("Senior DevOps Engineer (AWS)", ["AWS DevOps Engineer"]),
            ("DevOps Engineer", ["AWS DevOps Engineer"]),
            ("Azure DevOps Engineer", []),
            ("Staff Site Reliability Engineer II", ["SRE"]),
            ("Cloud Engineer / DevOps Engineer", ["AWS DevOps Engineer", "Cloud Engineer"]),
            ("Senior Infrastructure Platform Engineer", ["Platform Engineer"]),
            ("Data Platform Engineer", []),
            ("Cloud Security Engineer", []),
            ("DevOps Manager", []),
            ("Software Engineer", []),
        ]
        for title, expected in cases:
            with self.subTest(title=title):
                result = score_job([fact("skill", "AWS")], {"target_roles": targets},
                                   job("AWS required", title=title))
                evidence = result["components"]["title"]["evidence"]
                self.assertEqual(evidence["matched_roles"], expected)
