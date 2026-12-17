import unittest

from jobmate.profile_routes import (
    compute_completeness,
    group_experience_lines,
    hydrate_from_facts,
    parse_education_lines,
    synthesize_facts,
)


class StructuredProfileTests(unittest.TestCase):
    def test_group_experience_and_parse_education(self):
        exp = [
            "AWS DevOps Engineer Nov 2025 – Jun 2026",
            "Acme Cloud",
            "Automated EKS clusters with Terraform.",
            "Site Engineer Nov 2018 – Dec 2020",
        ]
        roles = group_experience_lines(exp)
        self.assertEqual(len(roles), 2)
        self.assertEqual(roles[0]["title"], "AWS DevOps Engineer")
        self.assertEqual(roles[0]["company"], "Acme Cloud")
        self.assertEqual(roles[0]["start"], "Nov 2025")
        self.assertEqual(roles[0]["end"], "Jun 2026")
        self.assertIn("Automated EKS", roles[0]["summary"])

        edu = parse_education_lines(["B.E., Civil Engineering — AVS Engineering College (Jun 2014 – Apr 2018)"])
        self.assertEqual(edu[0]["degree"], "B.E.")
        self.assertEqual(edu[0]["field"], "Civil Engineering")
        self.assertEqual(edu[0]["school"], "AVS Engineering College")

    def test_hydrate_and_synthesize_roundtrip(self):
        facts = [
            {"kind": "name", "value": "Mohana Srinivasan"},
            {"kind": "email", "value": "mohan@example.com"},
            {"kind": "phone", "value": "+91 8098885683"},
            {"kind": "link", "value": "https://linkedin.com/in/mohan6201"},
            {"kind": "experience_years", "value": "4.1"},
            {"kind": "skill", "value": "AWS"},
            {"kind": "skill", "value": "Terraform"},
            {"kind": "skill", "value": "Kubernetes"},
            {"kind": "experience", "value": "AWS DevOps Engineer Nov 2025 – Jun 2026"},
            {"kind": "education", "value": "B.E., Civil Engineering — AVS Engineering College (2018)"},
        ]
        details = hydrate_from_facts(facts)
        self.assertEqual(details["full_name"], "Mohana Srinivasan")
        self.assertEqual(details["phone_country_code"], "+91")
        self.assertEqual(details["experience_years"], 4)
        self.assertEqual(details["experience_months"], 1)
        synthesized = synthesize_facts(details)
        kinds = {f["kind"] for f in synthesized}
        self.assertTrue({"name", "email", "phone", "link", "skill", "experience_years", "experience", "education"} <= kinds)
        comp = compute_completeness(details, True, {"target_roles": ["DevOps Engineer"], "locations": ["Chennai, India"]})
        self.assertEqual(comp["score"], 100)


if __name__ == "__main__":
    unittest.main()
