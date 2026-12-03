import unittest

from jobmate.review_agents import fit_agent, review_agent, route_agent


class ReviewAgentsTests(unittest.TestCase):
    def setUp(self):
        self.fit = fit_agent({
            "score": 82, "coverage": 70, "blockers": ["location_or_work_mode_conflict"],
            "rationale": "Example",
            "components": {"skills": {"value": 1, "evidence": {"matched_approved": ["Docker"]}},
                           "salary": {"value": None}},
        })
        self.route = route_agent({"route": {"strategy": "SKIP", "reason": "Eligibility conflict"}})
        self.checks = review_agent(self.fit, self.route)

    def test_evidence_based_checklist(self):
        self.assertEqual(self.checks, ["eligibility", "skill_evidence", "missing_information", "route"])
        self.assertFalse(self.route["can_preview"])
