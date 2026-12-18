import unittest

from jobmate.user_intent import infer_categories_from_profile, infer_seniorities_from_profile


class UserIntentTests(unittest.TestCase):
    def test_infers_mid_senior_bands_from_experience_and_explicit_titles(self):
        self.assertEqual(infer_seniorities_from_profile(1.0, []), ["entry", "mid"])
        self.assertEqual(infer_seniorities_from_profile(6.5, ["Senior DevOps Engineer"]), ["mid", "senior"])
        self.assertEqual(infer_seniorities_from_profile(6.5, ["Staff SRE"]), ["mid", "senior", "staff"])
        self.assertEqual(infer_seniorities_from_profile(11.0, []), ["senior", "staff", "management"])
        self.assertEqual(infer_seniorities_from_profile(None, []), [])

    def test_infers_standardized_categories_from_facts_and_roles(self):
        facts = [
            {"kind": "skill", "value": "AWS"},
            {"kind": "skill", "value": "Terraform"},
            {"kind": "skill", "value": "Kubernetes"},
            {"kind": "skill", "value": "Python"},
        ]
        cats = infer_categories_from_profile(
            facts,
            {"headline": "AWS DevOps Engineer"},
            ["Senior DevOps Engineer", "Site Reliability Engineer"],
        )
        self.assertIn("Cloud / DevOps / SRE", cats)
        self.assertLessEqual(len(cats), 2)

    def test_dominant_aws_devops_category_excludes_incidental_security_tie(self):
        facts = [
            {"kind": "skill", "value": "AWS"},
            {"kind": "skill", "value": "AWS IAM"},
            {"kind": "skill", "value": "Terraform"},
            {"kind": "skill", "value": "Docker"},
            {"kind": "skill", "value": "Security Groups"},
        ]
        cats = infer_categories_from_profile(
            facts,
            {"headline": "AWS DevOps Engineer"},
            ["AWS DevOps Engineer", "DevOps Engineer", "Cloud Engineer", "Site Reliability Engineer"],
        )
        self.assertEqual(cats, ["Cloud / DevOps / SRE"])


if __name__ == "__main__":
    unittest.main()
