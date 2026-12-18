import unittest

from jobmate.outreach_routes import _build_scenario_template
from jobmate.resume_studio_routes import analyze_ats_resume
from jobmate.role_intelligence import benchmark_examples_for_domain, infer_roles_from_resume_text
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

    def test_role_intelligence_adapts_across_domains_from_resume_input(self):
        frontend_roles = infer_roles_from_resume_text(
            "Jane Doe\nFrontend Engineer | React & Next.js\nBuilt design systems.",
            [{"kind": "experience", "value": "Senior Frontend Developer 2022 - Present"}],
            "Frontend Engineer",
        )
        self.assertIn("Frontend Engineer", frontend_roles)
        fe_examples = benchmark_examples_for_domain("frontend_ui")
        self.assertIn("Web Vitals", fe_examples[0]["category"])

        ats = analyze_ats_resume(
            draft={
                "headline": "Frontend React Engineer",
                "email": "jane@example.com",
                "phone": "+1 555-0100",
                "linkedin_url": "https://linkedin.com/in/janedoe",
                "skills": ["React", "TypeScript", "Next.js", "Tailwind", "CSS", "Accessibility"],
                "work_history": [
                    {
                        "title": "Frontend Engineer",
                        "company": "Acme",
                        "highlights": ["Reduced LCP by 42% across 12 Next.js routes."],
                    }
                ],
            }
        )
        self.assertIn("Core Web Vitals", ats["realtime_examples"][0]["category"])

    def test_outreach_template_uses_verified_career_brain_achievement_and_portfolio(self):
        rendered = _build_scenario_template(
            "recruiter_reply_shortlist",
            sender="Mohana Srinivasan",
            headline="AWS DevOps Engineer",
            years=4.0,
            skills=["AWS", "Terraform", "Docker"],
            notice_days=0,
            location_str="Chennai, Bengaluru",
            domain_label="DevOps, SRE & Cloud Infrastructure",
            achievement="Cut cold build times by 75% across 100+ CodePipeline services.",
            links_line="https://m-s-r-portfolio.vercel.app",
            company="Contentstack",
            role_title="Senior SRE",
        )
        self.assertIn("75% across 100+ CodePipeline services", rendered["body"])
        self.assertIn("https://m-s-r-portfolio.vercel.app", rendered["body"])
        self.assertIn("immediate onboarding (0 days notice)", rendered["body"].lower())

    def test_infers_linux_systems_admin_when_resume_proves_linux_and_windows_infra(self):
        roles = infer_roles_from_resume_text(
            "AWS DevOps Engineer managing Linux and Windows Server infrastructure.",
            [
                {"kind": "skill", "value": "Linux"},
                {"kind": "skill", "value": "Windows Server"},
                {"kind": "skill", "value": "Hyper-V"},
                {"kind": "skill", "value": "Active Directory"},
                {"kind": "skill", "value": "AWS"},
            ],
            "DevOps Engineer",
        )
        self.assertIn("Linux Administrator", roles)
        self.assertIn("Systems Administrator", roles)


if __name__ == "__main__":
    unittest.main()
