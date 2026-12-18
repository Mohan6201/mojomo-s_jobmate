import unittest

from jobmate.scoring import classify_job_taxonomy, score_job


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

    def test_chennai_hybrid_onsite_bengaluru_hybrid_and_remote_anywhere_rules(self):
        prefs = {
            "locations": ["Chennai, India", "Bengaluru, India", "Remote"],
            "work_modes": ["hybrid", "onsite", "remote"],
            "location_priorities": [
                {"location": "Chennai, India", "mode": "hybrid"},
                {"location": "Chennai, India", "mode": "onsite"},
                {"location": "Bengaluru, India", "mode": "hybrid"},
                {"location": "Remote", "mode": "remote"},
            ],
        }
        profile = [fact("skill", "AWS"), fact("skill", "Terraform")]

        ch_hyb = score_job(profile, prefs, job("AWS Terraform.", locations=("Chennai, India",), workplace="hybrid"))
        ch_on = score_job(profile, prefs, job("AWS Terraform.", locations=("Chennai, India",), workplace="onsite"))
        blr_hyb = score_job(profile, prefs, job("AWS Terraform.", locations=("Bengaluru, India",), workplace="hybrid"))
        blr_on = score_job(profile, prefs, job("AWS Terraform.", locations=("Bengaluru, India",), workplace="onsite"))
        rem_any = score_job(profile, prefs, job("AWS Terraform.", locations=("Remote - EMEA",), workplace="remote"))

        self.assertEqual(ch_hyb["components"]["location"]["value"], 1.0)
        self.assertEqual(ch_hyb["components"]["location"]["evidence"]["priority"], 1)
        self.assertEqual(ch_on["components"]["location"]["value"], 0.95)
        self.assertEqual(blr_hyb["components"]["location"]["value"], 0.9)
        self.assertEqual(blr_hyb["blockers"], [])
        self.assertEqual(blr_on["components"]["location"]["value"], 0.0)
        self.assertIn("location_or_work_mode_conflict", blr_on["blockers"])
        self.assertEqual(rem_any["components"]["location"]["value"], 0.85)
        self.assertEqual(rem_any["blockers"], [])

    def test_aws_service_aliases_and_date_range_experience_fallback(self):
        profile = [
            fact("skill", "AWS IAM"),
            fact("skill", "Amazon RDS"),
            fact("experience", "Infrastructure Engineer Apr 2022 – Aug 2025"),
        ]
        res = score_job(profile, {}, job("Need IAM and RDS. Minimum of 4 years of experience required."))
        skills = res["components"]["skills"]["evidence"]["matched_approved"]
        self.assertEqual(skills, ["AWS IAM", "Amazon RDS"])
        exp = res["components"]["experience"]["evidence"]
        self.assertGreaterEqual(exp["confirmed_years"], 3.0)
        self.assertEqual(exp["posting_minimum_years"], 4.0)

    def test_country_locked_remote_rejected_when_outside_preferred_countries(self):
        prefs = {
            "locations": ["Chennai, India", "Bengaluru, India", "Remote"],
            "work_modes": ["hybrid", "onsite", "remote"],
            "location_priorities": [
                {"location": "Chennai, India", "mode": "hybrid"},
                {"location": "Chennai, India", "mode": "onsite"},
                {"location": "Bengaluru, India", "mode": "hybrid"},
                {"location": "Remote", "mode": "remote"},
            ],
        }
        profile = [fact("skill", "AWS"), fact("skill", "Prometheus")]
        for locked in ("Germany (Remote)", "Sweden (Remote)", "Spain (Remote)", "Europe Only", "North America Only"):
            res = score_job(profile, prefs, job("AWS Prometheus", locations=(locked,), workplace="remote"))
            self.assertIn("location_or_work_mode_conflict", res["blockers"])
        us_mix = score_job(
            profile,
            prefs,
            job("AWS Prometheus", locations=("Austin", "Miami", "Raleigh", "United States"), workplace="remote"),
        )
        self.assertIn("location_or_work_mode_conflict", us_mix["blockers"])
        hybrid_desc = score_job(
            profile,
            prefs,
            job("We are hiring in Bengaluru for our hybrid working model with AWS and Prometheus.", locations=("Bengaluru",), workplace=None),
        )
        self.assertEqual(hybrid_desc["components"]["location"]["evidence"]["workplace"], "hybrid")
        self.assertEqual(hybrid_desc["components"]["location"]["evidence"]["priority"], 3)
        self.assertEqual(hybrid_desc["blockers"], [])
        global_rem = score_job(profile, prefs, job("AWS Prometheus", locations=("Anywhere in the World",), workplace="remote"))
        self.assertNotIn("location_or_work_mode_conflict", global_rem["blockers"])

    def test_resdex_boolean_skill_synonyms_match_accurately(self):
        profile = [fact("skill", "Kubernetes"), fact("skill", "Terraform"), fact("skill", "CI/CD"), fact("skill", "GitHub Actions")]
        result = score_job(profile, {"target_roles": ["DevOps Engineer"]}, job("Looking for K8s, IaC, Continuous Integration, and GH Actions.", workplace="remote", locations=("India",)))
        matched = set(result["components"]["skills"]["evidence"]["matched_approved"])
        self.assertEqual(matched, {"Kubernetes", "Terraform", "CI/CD", "GitHub Actions"})

    def test_job_taxonomy_classification_and_user_intent_filters(self):
        self.assertEqual(
            classify_job_taxonomy("Staff Site Reliability Engineer", "AWS, Kubernetes, Terraform"),
            {"category": "Cloud / DevOps / SRE", "seniority": "staff"},
        )
        self.assertEqual(
            classify_job_taxonomy("Senior Machine Learning Engineer", "PyTorch LLM"),
            {"category": "Data / AI / ML", "seniority": "senior"},
        )
        self.assertEqual(
            classify_job_taxonomy("Frontend React Engineer", "TypeScript Next.js"),
            {"category": "Frontend / Design", "seniority": "mid"},
        )
        intent_prefs = {
            "target_roles": ["DevOps Engineer"],
            "target_seniorities": ["mid", "senior"],
            "target_categories": ["Cloud / DevOps / SRE"],
            "must_have_skills": ["Terraform"],
            "avoid_keywords": ["Mainframe"],
        }
        profile = [fact("skill", "AWS"), fact("skill", "Kubernetes"), fact("skill", "Terraform")]
        good = score_job(profile, intent_prefs, job("AWS Kubernetes Terraform infrastructure", title="Senior DevOps Engineer", workplace="hybrid", locations=("Chennai",)))
        self.assertEqual(good["taxonomy"]["seniority"], "senior")
        self.assertEqual(good["blockers"], [])

        staff_avoid = score_job(profile, intent_prefs, job("AWS Kubernetes Mainframe support", title="Staff DevOps Engineer", workplace="hybrid", locations=("Chennai",)))
        self.assertIn("seniority_mismatch", staff_avoid["blockers"])
        self.assertIn("avoid_keyword_conflict", staff_avoid["blockers"])
        self.assertIn("missing_must_have_skill", staff_avoid["blockers"])

    def test_aws_domain_filtering_blocks_atlassian_dba_emea_and_azure_only_leaks(self):
        aws_profile = [
            fact("skill", "AWS"), fact("skill", "Terraform"), fact("skill", "Docker"),
            fact("skill", "AWS IAM"), fact("skill", "Amazon ECS"), fact("skill", "Prometheus"),
            fact("skill", "Grafana"), fact("experience_years", "4.0"),
        ]
        prefs = {
            "target_roles": [
                "AWS DevOps Engineer", "DevOps Engineer", "Cloud Engineer", "Site Reliability Engineer",
            ],
            "target_seniorities": ["mid", "senior"],
            "target_categories": ["Cloud / DevOps / SRE"],
            "locations": ["Chennai, India", "Bengaluru, India", "Remote"],
            "work_modes": ["hybrid", "onsite", "remote"],
        }

        dropbox_jira = score_job(
            aws_profile,
            prefs,
            job(
                "Headquarters: Remote - US: Select locations\nOwn Jira Service Management & Confluence Cloud workflows using Python.",
                title="Senior Atlassian Cloud Engineer, Jira Service Management",
                locations=("Anywhere in the World",),
                workplace="remote",
            ),
        )
        self.assertEqual(dropbox_jira["components"]["title"]["evidence"]["matched_roles"], [])
        self.assertIn("location_or_work_mode_conflict", dropbox_jira["blockers"])

        keeper_emea = score_job(
            aws_profile,
            prefs,
            job(
                "Headquarters: County Cork, Ireland; Remote, Ireland\nQualified candidates must permanently reside in Ireland. AWS Docker IAM.",
                title="Senior DevOps Engineer, EMEA",
                locations=("Anywhere in the World",),
                workplace="remote",
            ),
        )
        self.assertIn("location_or_work_mode_conflict", keeper_emea["blockers"])

        tekion_dba = score_job(
            aws_profile,
            prefs,
            job("AWS ECS IAM DBA database tuning.", title="Senior DevOps, DBA engineer", locations=("Chennai, India",), workplace="onsite"),
        )
        self.assertEqual(tekion_dba["components"]["title"]["evidence"]["matched_roles"], [])

        azure_only = score_job(
            aws_profile,
            prefs,
            job("Azure DevOps pipelines, AKS clusters, Terraform.", title="Azure DevOps Engineer", locations=("Chennai, India",), workplace="hybrid"),
        )
        self.assertEqual(azure_only["components"]["title"]["evidence"]["matched_roles"], [])
        self.assertIn("cloud_provider_mismatch", azure_only["blockers"])

        aws_real = score_job(
            aws_profile,
            prefs,
            job(
                "Looking for AWS DevOps Engineer skilled in Terraform, Docker, ECS, IAM, Prometheus, Grafana.",
                title="Senior AWS DevOps Engineer",
                locations=("Chennai, India",),
                workplace="hybrid",
            ),
        )
        empty_stub = score_job(
            aws_profile,
            prefs,
            job("Early Alert: Recruiting Agency hiring DevOps Engineer in Chennai 4+ years.", title="DevOps Engineer", locations=("Chennai, India",), workplace=None),
        )
        self.assertEqual(aws_real["blockers"], [])
        self.assertIn("AWS DevOps Engineer", aws_real["components"]["title"]["evidence"]["matched_roles"])
        self.assertGreater(aws_real["score"], empty_stub["score"])
        self.assertLessEqual(empty_stub["score"], 52)

        procurement_role = score_job(
            aws_profile,
            {**prefs, "target_roles": ["Infrastructure & Cloud Engineer"]},
            job("Infrastructure sourcing.", title="Procurement Operations Lead, Infrastructure", locations=("Bengaluru, India",), workplace="hybrid"),
        )
        self.assertEqual(procurement_role["components"]["title"]["evidence"]["matched_roles"], [])

        us_city_conflict = score_job(
            aws_profile,
            {
                **prefs,
                "location_priorities": [
                    {"location": "Chennai, India", "mode": "hybrid"},
                    {"location": "Bengaluru, India", "mode": "hybrid"},
                    {"location": "Remote", "mode": "remote"},
                ],
            },
            job("AWS Terraform", title="Senior Cloud Engineer", locations=("Mountain View, California",), workplace=None),
        )
        self.assertIn("location_or_work_mode_conflict", us_city_conflict["blockers"])

        blr_untagged = score_job(
            aws_profile,
            {
                **prefs,
                "location_priorities": [
                    {"location": "Chennai, India", "mode": "hybrid"},
                    {"location": "Bengaluru, India", "mode": "hybrid"},
                    {"location": "Remote", "mode": "remote"},
                ],
            },
            job("AWS Terraform", title="Senior Cloud Engineer", locations=("Bengaluru",), workplace=None),
        )
        self.assertTrue(blr_untagged["components"]["location"]["evidence"]["geography_matched"])
        self.assertEqual(blr_untagged["blockers"], [])
