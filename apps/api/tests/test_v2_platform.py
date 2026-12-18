import os
import unittest

from jobmate.channels.gmail import _ats_for_url, _clean_job_url, _extract_jobs_from_email
from jobmate.channels.india_feeds import _ats_from_url
from jobmate.channels.referral_parser import extract_referral_jobs
from jobmate.discovery_routes import _format_osm_place
from jobmate.interview_coach_routes import build_coach_kit, evaluate_practice_answer
from jobmate.linkedin_routes import _build_four_parts
from jobmate.llm import (
    DEFAULT_MODELS,
    GEMINI_FALLBACK_MODELS,
    is_transient_gemini_error,
    normalize_gemini_model,
    resolve_llm_config,
)
from jobmate.quality import evaluate_job_quality
from jobmate.resume_pdf import RESUME_TEMPLATES, build_tailored_pdf
from jobmate.resume_studio_routes import analyze_ats_resume
from jobmate.role_intelligence import (
    CURATED_BOARD_PACKS,
    dynamic_interview_questions,
    infer_domain_profile,
    recommended_packs_for_user,
)
from jobmate.updates_routes import PLACEHOLDER_PATTERN, _parse_inbox_row
from jobmate.vault import decrypt_payload, encrypt_payload, mask_secret


class V2PlatformTests(unittest.TestCase):
    def test_vault_encrypt_decrypt_and_masking(self):
        secret = {"api_key": "sk-test-1234567890", "provider": "openai"}
        blob = encrypt_payload(secret)
        self.assertNotIn("sk-test", blob)
        self.assertEqual(decrypt_payload(blob), secret)
        self.assertEqual(mask_secret("sk-test-1234567890"), "sk-t...7890")

    def test_gmail_alert_job_extraction_linkedin_and_naukri(self):
        html = """
        <div>
          <a href="https://www.linkedin.com/comm/jobs/view/4123456789/?utm_source=alert&trk=xyz">Senior DevOps Engineer at Stripe</a>
          <a href="https://www.naukri.com/job-listings-cloud-engineer-chennai-0-to-5-years-12345678?src=jobsearch">Cloud Engineer - FreshWorks</a>
          <a href="https://www.linkedin.com/in/someone">Profile Link Ignored</a>
        </div>
        """
        jobs = _extract_jobs_from_email("New job alerts for DevOps", "jobalerts-noreply@linkedin.com", html, "")
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["ats_type"], "linkedin")
        self.assertEqual(jobs[0]["apply_url"], "https://www.linkedin.com/jobs/view/4123456789")
        self.assertEqual(jobs[0]["company"], "Stripe")
        self.assertEqual(jobs[1]["ats_type"], "naukri")
        self.assertEqual(jobs[1]["company"], "FreshWorks")
        self.assertEqual(jobs[1]["locations"], ["Chennai, India"])
        neo = _extract_jobs_from_email(
            "Neo Early Alert: SPECTRAFORCE  is Hiring for Hiring | Site\r\n Reliability Engineer (SRE) | Chennai | 5+ Years.",
            "donotreply@naukri.com",
            '<a href="https://tr.naukri.com?data=%7B%7D&redirect=https%3A%2F%2Fwww.naukri.com%2Fjob-apply-agent%3FjobId%3D171226036320%26cta%3Dapply_now">Apply now</a>',
            "",
        )
        self.assertEqual(len(neo), 1)
        self.assertEqual(neo[0]["company"], "SPECTRAFORCE")
        self.assertEqual(neo[0]["title"], "Site Reliability Engineer (SRE)")
        self.assertEqual(neo[0]["locations"], ["Chennai, India"])
        self.assertEqual(neo[0]["apply_url"], "https://www.naukri.com/job-apply-agent?jobId=171226036320")
        pro_nvite = _extract_jobs_from_email(
            "Career Opportunity | AI Evaluation Engineer | Chennai",
            "Naukri Pro Nvite <naukri@messages.naukri.com>",
            '<a href="https://trk.naukri.com/l/click?redirectUrl=https%3A%2F%2Fwww.naukri.com%2Fjob-details-ai-evaluation-engineer-171226099999%3Fsrc%3Dnvite">View &amp; Apply</a>',
            "",
        )
        self.assertEqual(len(pro_nvite), 1)
        self.assertEqual(pro_nvite[0]["title"], "AI Evaluation Engineer")
        self.assertEqual(pro_nvite[0]["locations"], ["Chennai, India"])
        self.assertEqual(
            pro_nvite[0]["apply_url"],
            "https://www.naukri.com/job-details-ai-evaluation-engineer-171226099999",
        )
        self.assertIsNone(_ats_for_url("http://insecure.example.com/jobs/1"))

    def test_oauth_callback_routes_have_no_double_prefix(self):
        from jobmate.api import app

        paths = {getattr(r, "path", "") for r in app.routes}
        self.assertIn("/api/auth/google/callback", paths)
        self.assertIn("/api/channels/gmail/oauth/callback", paths)
        self.assertNotIn("/api/channels/api/channels/gmail/oauth/callback", paths)
        from jobmate.channels_routes import _clean_oauth_field

        self.assertEqual(
            _clean_oauth_field('"client_secret":"GOCSPX-AbcDef1234567890_xyz"', "secret"),
            "GOCSPX-AbcDef1234567890_xyz",
        )
        self.assertEqual(
            _clean_oauth_field('"123456-abc.apps.googleusercontent.com",', "id"),
            "123456-abc.apps.googleusercontent.com",
        )

    def test_security_headers_and_sign_in_ui_csp_clean(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from jobmate.api import app

        with patch.dict("os.environ", {"JOBMATE_ORIGIN": "http://127.0.0.1:18080"}):
            client = TestClient(app)
            res = client.get("/")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers.get("permissions-policy"), "camera=(), microphone=(), geolocation=(), payment=()")
            self.assertIn("default-src 'none'", res.headers.get("content-security-policy", ""))
            self.assertNotIn("style=", res.text)
            self.assertNotIn("show-setup", res.text)
            self.assertIn("live-pill", res.text)
            self.assertIn("telemetry-strip", res.text)
        self.assertEqual(_clean_job_url("https://www.linkedin.com/comm/jobs/view/99/?trk=abc"), "https://www.linkedin.com/jobs/view/99")

    def test_role_intelligence_adapts_across_domains(self):
        devops = infer_domain_profile(["AWS DevOps Engineer", "Site Reliability Engineer"], skills=["Kubernetes", "Terraform"])
        self.assertEqual(devops["domain_key"], "cloud_devops")
        devops_packs = recommended_packs_for_user(["AWS DevOps Engineer"])
        self.assertTrue(devops_packs["packs"][0]["recommended"])
        self.assertIn(devops_packs["packs"][0]["id"], {"chennai_india_devops", "cloud_devops"})
        self.assertTrue(any(p["id"] == "cloud_devops" and p["recommended"] for p in devops_packs["packs"]))

        fe = infer_domain_profile(["Senior Frontend Engineer"], skills=["React", "TypeScript", "CSS"])
        self.assertEqual(fe["domain_key"], "frontend_ui")
        qs = dynamic_interview_questions(
            {"title": "Senior Frontend Engineer", "company": "Vercel"},
            ["React", "TypeScript"],
            ["WebGL"],
            fe,
        )
        self.assertTrue(any("React" in q["question"] for q in qs))
        self.assertFalse(any("Kubernetes" in q["question"] for q in qs))

    def test_discovery_osm_formatting_and_ats_pdf_generation(self):
        self.assertEqual(
            _format_osm_place({"address": {"city": "Bengaluru", "country": "India"}}),
            "Bengaluru, India",
        )
        self.assertEqual(
            _format_osm_place({"address": {"state": "Tamil Nadu", "country": "India"}}),
            "Tamil Nadu, India",
        )
        filename, pdf_bytes = build_tailored_pdf(
            owner_email="mohan@example.com",
            profile_details={
                "full_name": "Mohana Srinivasan",
                "headline": "Senior DevOps & SRE — Kubernetes · AWS",
                "location": "Chennai, India",
                "work_history": [
                    {
                        "title": "DevOps Engineer",
                        "company": "Acme Cloud",
                        "start": "2022",
                        "end": "Present",
                        "bullets": ["Cut deploy time by 45% using Terraform & EKS"],
                    }
                ],
                "education_entries": [
                    {"degree": "B.E.", "field": "Computer Science", "school": "Anna University", "year": "2020"}
                ],
            },
            facts=[
                {"kind": "skill", "value": "Kubernetes"},
                {"kind": "skill", "value": "Terraform"},
                {"kind": "experience", "value": "Managed multi-region AWS clusters"},
            ],
            job={"title": "Platform Engineer", "company": "Cloudflare", "location": "Remote"},
            tailored_kit={
                "summary_pitch": "Production SRE focused on reliability • GitOps • IaC.",
                "matched_skills": ["Kubernetes", "Terraform"],
                "ranked_experience": [{"text": "Managed multi-region AWS clusters"}],
            },
        )
        self.assertTrue(filename.endswith(".pdf"))
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1."))
        self.assertGreater(len(pdf_bytes), 900)

    def test_gemini_4_hydrogen_default_and_normalization(self):
        self.assertEqual(DEFAULT_MODELS["gemini"], "gemini-4-hydrogen")
        self.assertEqual(GEMINI_FALLBACK_MODELS[0], "gemini-3.5-flash-lite")
        self.assertIn("gemma-4-26b-a4b-it", GEMINI_FALLBACK_MODELS)
        self.assertEqual(normalize_gemini_model("gemini-2.5-flash"), "gemini-4-hydrogen")
        self.assertEqual(normalize_gemini_model("gemini-2.0-flash"), "gemini-4-hydrogen")
        self.assertEqual(normalize_gemini_model("gemini-4-neon"), "gemini-4-neon")
        self.assertTrue(
            is_transient_gemini_error(
                ValueError("Error code: 503 - {'error': {'message': 'gemini-4-hydrogen is currently experiencing high demand', 'code': 'service_unavailable'}}")
            )
        )
        self.assertTrue(
            is_transient_gemini_error(
                ValueError("Error code: 429 - {'error': {'code': 'too_many_requests'}}")
            )
        )
        self.assertFalse(is_transient_gemini_error(ValueError("400 API_KEY_INVALID")))
        prev = os.environ.get("GEMINI_API_KEY")
        try:
            os.environ["GEMINI_API_KEY"] = "test-key"
            cfg = resolve_llm_config()
            self.assertEqual(cfg["provider"], "gemini")
            self.assertEqual(cfg["model"], "gemini-4-hydrogen")
        finally:
            if prev is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = prev

    def test_interview_coach_kit_and_grounded_evaluation(self):
        questions, flashcards, model = build_coach_kit(
            company="Cloudflare",
            role_title="Senior DevOps Engineer",
            jd_text="Own Kubernetes multi-region reliability, Terraform modules, and SLO telemetry.",
            skills=["Kubernetes", "Terraform", "Prometheus", "AWS"],
            bullets=["Built multi-region EKS clusters with Terraform"],
            headline="Lead DevOps Engineer",
            llm_cfg=None,
        )
        self.assertEqual(model, "deterministic")
        self.assertEqual(len(questions), 5)
        self.assertEqual(len(flashcards), 4)
        self.assertTrue(all(q.get("question") for q in questions))

        feedback, eval_model = evaluate_practice_answer(
            company="Cloudflare",
            role_title="Senior DevOps Engineer",
            question=questions[0],
            answer_text="I migrated Kubernetes clusters using Terraform across AWS regions cleanly.",
            skills=["Kubernetes", "Terraform", "AWS"],
            bullets=["Built multi-region EKS clusters with Terraform"],
            llm_cfg=None,
        )
        self.assertEqual(eval_model, "deterministic")
        self.assertGreaterEqual(feedback["score"], 0.0)
        self.assertLessEqual(feedback["score"], 10.0)
        self.assertTrue(feedback["keep"])
        self.assertTrue(feedback["fix"])
        self.assertIn("[add:", feedback["stronger_answer"])

    def test_linkedin_four_part_optimizer_and_placeholder_guard(self):
        sections, model = _build_four_parts(
            target_role="Staff Platform Engineer",
            current_profile={
                "headline": "DevOps Engineer",
                "about": "",
                "experience": "",
                "skills": "Docker, Linux",
            },
            truth={
                "full_name": "Mohan",
                "headline": "Senior DevOps Engineer",
                "skills": ["Kubernetes", "Terraform", "AWS", "ArgoCD"],
                "bullets": ["Automated GitOps deployments with ArgoCD across EKS"],
                "experience_years": "6",
                "roles": ["Staff Platform Engineer"],
                "linkedin_url": "",
            },
            llm_cfg=None,
        )
        self.assertEqual(model, "deterministic")
        self.assertEqual(set(sections.keys()), {"headline", "about", "experience", "skills"})
        for key in ("headline", "about", "experience", "skills"):
            self.assertTrue(sections[key]["proposed"])
            self.assertTrue(sections[key]["rationale"])

        self.assertIsNotNone(PLACEHOLDER_PATTERN.match("N/A"))
        self.assertIsNotNone(PLACEHOLDER_PATTERN.match("tbd"))
        self.assertIsNotNone(PLACEHOLDER_PATTERN.match("none"))
        self.assertIsNotNone(PLACEHOLDER_PATTERN.match("---"))
        self.assertIsNone(PLACEHOLDER_PATTERN.match("Referred by Engineering Manager on LinkedIn"))

        parsed = _parse_inbox_row(
            {
                "provider": "gmail_inbox",
                "sender": "verify@greenhouse.io",
                "subject": "[verification_otp: 849201] Security code for Stripe",
                "parsed_count": 1,
                "received_at": None,
                "created_at": "2026-12-04T05:00:00Z",
            }
        )
        self.assertEqual(parsed["category"], "verification_otp")
        self.assertEqual(parsed["otp_code"], "849201")
        self.assertEqual(parsed["title"], "Security code for Stripe")

    def test_quality_scoring_chennai_pack_and_whatsapp_referral_extraction(self):
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        direct_fresh = evaluate_job_quality(
            company="Freshworks",
            title="Senior DevOps Engineer",
            description="Kubernetes, AWS, Terraform in Chennai.",
            locations=("Chennai, India",),
            workplace="hybrid",
            source_timestamp=now - timedelta(hours=8),
            referrer_count=1,
            now=now,
        )
        self.assertFalse(direct_fresh["is_agency"])
        self.assertEqual(direct_fresh["freshness"], "fresh_48h")
        self.assertEqual(direct_fresh["location_tier"], "1st Pref · Chennai Hybrid")
        self.assertGreaterEqual(direct_fresh["callback_readiness"], 85)

        agency_stale = evaluate_job_quality(
            company="Randstad India",
            title="Cloud Ops - Confidential Client",
            description="Hiring for our direct client on C2H basis.",
            locations=("Bengaluru, India",),
            workplace="onsite",
            source_timestamp=now - timedelta(days=35),
            now=now,
        )
        self.assertTrue(agency_stale["is_agency"])
        self.assertEqual(agency_stale["freshness"], "stale")
        self.assertLess(agency_stale["callback_readiness"], 40)

        self.assertIn("chennai_india_devops", CURATED_BOARD_PACKS)
        self.assertIn("remote_feeds_pack", CURATED_BOARD_PACKS)
        self.assertEqual(_ats_from_url("https://apply.workable.com/j/ABC123"), "workable")
        self.assertEqual(_ats_from_url("https://foo.pinpointhq.com/en/postings/1"), "pinpoint")
        raw_chat = (
            "[04/12/26, 9:15 am] Karthik: Company: Freshworks\n"
            "Role: Lead DevOps Engineer (Chennai Hybrid)\n"
            "Hiring for AWS Kubernetes Terraform. Email resume to karthik.r@freshworks.com for referral!\n"
            "Apply: https://jobs.smartrecruiters.com/Freshworks/123456"
        )
        jobs, model = extract_referral_jobs(raw_chat, llm_cfg=None)
        self.assertEqual(model, "deterministic")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["company"], "Freshworks")
        self.assertEqual(jobs[0]["workplace"], "hybrid")
        self.assertIn("Chennai, India", jobs[0]["locations"])
        self.assertEqual(jobs[0]["referrer_email"], "karthik.r@freshworks.com")

    def test_resume_studio_multi_template_pdf_and_ats_scorer(self):
        self.assertGreaterEqual(len(RESUME_TEMPLATES), 5)
        draft = {
            "full_name": "Mohana Srinivasan",
            "headline": "AWS DevOps & Site Reliability Engineer",
            "email": "mohan@example.com",
            "phone": "+91 9876543210",
            "location": "Chennai, India",
            "linkedin_url": "https://linkedin.com/in/mohana",
            "github_url": "https://github.com/mohana",
            "summary": "AWS DevOps engineer automating Docker CI/CD pipelines and observability.",
            "skills": ["AWS", "Docker", "Python", "Prometheus", "Grafana", "GitHub Actions"],
            "work_history": [
                {
                    "title": "AWS DevOps Engineer",
                    "company": "NeonAI",
                    "period": "2023 - Present",
                    "highlights": [
                        "Automated AWS CodePipeline and Docker ECS Fargate deployments reducing release time by 45%.",
                        "Configured Prometheus, Grafana, and Loki monitoring across 12 microservices.",
                    ],
                }
            ],
            "education_entries": [{"degree": "B.E.", "field": "Engineering", "school": "AVS", "year": "2018"}],
        }
        market = [
            {"title": "DevOps Engineer", "company": "Tekion", "description": "AWS Kubernetes Terraform Docker Linux Python Prometheus CI/CD."},
            {"title": "SRE", "company": "Trimble", "description": "AWS Docker Kubernetes Terraform Jenkins Grafana Helm."},
        ]
        score = analyze_ats_resume(draft=draft, market_jds=market, llm_cfg=None)
        self.assertGreaterEqual(score["total_score"], 55)
        self.assertLessEqual(score["total_score"], 100)
        self.assertEqual(score["market_jobs_sampled"], 2)
        self.assertTrue(any(k["keyword"] == "Kubernetes" for k in score["missing_keywords"]))

        for tpl in RESUME_TEMPLATES:
            fname, pdf_bytes = build_tailored_pdf(
                owner_email="mohan@example.com",
                template_id=tpl["id"],
                draft_override=draft,
            )
            self.assertTrue(fname.endswith(".pdf"))
            self.assertTrue(pdf_bytes.startswith(b"%PDF-1."))

    def test_autopilot_live_snapshot_returns_pipeline_workers_and_feed(self):
        from datetime import datetime, timezone
        from jobmate.summary_routes import _autopilot_live_snapshot

        now = datetime.now(timezone.utc)

        class _FakeCursor:
            def __init__(self, row=None, rows=None):
                self._row = row
                self._rows = rows or []

            def fetchone(self):
                return self._row

            def fetchall(self):
                return self._rows

        class _FakeDb:
            def execute(self, sql, params=None):
                if "SELECT previews_paused FROM owner" in sql:
                    return _FakeCursor(row={"previews_paused": False})
                if "count(*)::int AS c FROM application_dry_runs" in sql:
                    return _FakeCursor(row={"c": 1})
                if "AS direct_total" in sql:
                    return _FakeCursor(row={"direct_total": 3, "direct_ready": 1, "score_45_plus": 5, "best_score": 68})
                if "FROM worker_telemetry" in sql:
                    return _FakeCursor(rows=[{"worker_name": "dry-run-autopilot", "phase": "watching", "headline": "Scanning", "detail": {}, "updated_at": now}])
                if "AS queued" in sql:
                    return _FakeCursor(row={"queued": 0, "inspecting": 1, "needs_approval": 0, "approved": 1, "rejected": 0, "failed": 0})
                if "FROM application_dry_runs run" in sql:
                    return _FakeCursor(rows=[
                        {
                            "id": "r1", "job_id": 10, "company": "Tekion", "title": "DevOps Engineer",
                            "ats_type": "ashby", "destination": "https://jobs.ashbyhq.com/tekion/10",
                            "state": "inspecting", "reason": None, "tracked_state": None, "receipt_ref": None,
                            "audit": [{"event": "autopilot_auto_queued", "at": now.isoformat()}],
                            "created_at": now, "updated_at": now,
                        },
                        {
                            "id": "r2", "job_id": 11, "company": "Contentstack", "title": "Senior SRE",
                            "ats_type": "lever", "destination": "https://jobs.lever.co/contentstack/11",
                            "state": "approved", "reason": "Autopilot verified 8 field(s)", "tracked_state": None, "receipt_ref": None,
                            "audit": [], "created_at": now, "updated_at": now,
                        },
                        {
                            "id": "r3", "job_id": 12, "company": "OldCorp", "title": "Legacy SRE",
                            "ats_type": "greenhouse", "destination": "https://boards.greenhouse.io/old/12",
                            "state": "approved", "reason": "Autopilot paused: Required field missing", "tracked_state": None, "receipt_ref": None,
                            "audit": [], "created_at": now, "updated_at": now,
                        },
                    ])
                if "FROM job_alerts_inbox" in sql:
                    return _FakeCursor(rows=[{
                        "id": 99, "provider": "gmail", "sender": "naukri@messages.naukri.com",
                        "subject": "Career Opportunity | AWS DevOps Engineer",
                        "parsed_count": 1, "created_at": now,
                    }])
                if "FROM agent_runs r" in sql:
                    return _FakeCursor(rows=[])
                if "FROM security_audit_logs" in sql:
                    return _FakeCursor(rows=[])
                if "FROM notification_deliveries" in sql:
                    return _FakeCursor(rows=[])
                if "FROM ingestion_status" in sql:
                    return _FakeCursor(rows=[])
                return _FakeCursor(rows=[])

        snap = _autopilot_live_snapshot(
            _FakeDb(),
            1,
            (3, [], {"automation_mode": "autopilot"}, "digest123"),
            {"automation_mode": "autopilot", "min_match_score": 75, "channels": {"employer_ats": {"enabled": True, "daily_limit": 5}}},
            now,
        )
        self.assertEqual(snap["automation_mode"], "autopilot")
        self.assertEqual(snap["direct_ats_ready_count"], 1)
        self.assertEqual(snap["best_live_score"], 68)
        self.assertEqual(snap["ready_to_submit_count"], 1)
        self.assertTrue(snap["pipeline_runs"][1]["clean_ready"])
        self.assertTrue(snap["pipeline_runs"][2]["stale_paused"])
        self.assertFalse(snap["pipeline_runs"][2]["clean_ready"])
        self.assertEqual(len(snap["workers"]), 1)
        self.assertEqual(snap["pipeline_runs"][0]["company"], "Tekion")
        self.assertEqual(snap["background_feed"][0]["event"], "autopilot_auto_queued")
        self.assertTrue(any(item["category"] == "inbox" for item in snap["background_feed"]))

    def test_rendercv_preview_and_role_tailor_preserve_honest_scores(self):
        from jobmate.resume_pdf import render_resume_preview_pages
        from jobmate.resume_studio_routes import analyze_ats_resume, tailor_draft_to_job

        draft = {
            "full_name": "Mohana Srinivasan",
            "headline": "AWS DevOps Engineer",
            "email": "mohan@example.com",
            "phone": "+91 98400 12345",
            "location": "Chennai, India",
            "linkedin_url": "https://linkedin.com/in/mohana",
            "skills": ["Docker", "AWS", "Terraform", "Python"],
            "work_history": [
                {
                    "title": "DevOps Engineer",
                    "company": "CloudOps",
                    "period": "2022 - Present",
                    "highlights": [
                        "Managed SQL database backups.",
                        "Automated Terraform and AWS ECS deployments cutting release latency by 40%.",
                    ],
                }
            ],
        }
        prev = render_resume_preview_pages(owner_email="mohan@example.com", template_id="classic_jake", draft_override=draft)
        self.assertGreaterEqual(prev["page_count"], 1)
        self.assertTrue(prev["pages"][0].startswith("data:image/png;base64,"))

        tailored = tailor_draft_to_job(
            draft=draft,
            facts=[
                {"kind": "skill", "value": "Docker"},
                {"kind": "skill", "value": "AWS"},
                {"kind": "skill", "value": "Terraform"},
                {"kind": "experience_years", "value": "4"},
            ],
            prefs={"target_roles": ["DevOps Engineer"], "locations": ["Chennai, India"], "work_modes": ["hybrid"]},
            job={
                "title": "Senior DevOps Engineer",
                "company": "Tekion",
                "locations": ["Chennai, India"],
                "workplace": "hybrid",
                "description": "Need Terraform, AWS, Kubernetes, CI/CD, and Docker automation.",
            },
        )
        self.assertEqual(tailored["tailored_draft"]["skills"][-1], "Python")
        self.assertIn("Terraform", tailored["tailored_draft"]["work_history"][0]["highlights"][0])
        self.assertGreaterEqual(tailored["after_score"], tailored["before_score"])
        self.assertIn("Kubernetes", tailored["missing_skills"])

        raw_eval = analyze_ats_resume(
            draft=draft,
            raw_text="- Architected Terraform and Kubernetes pipelines cutting deploy time by 55%.\nContact: test@example.com",
            target_jd="Terraform, Kubernetes, AWS, CI/CD",
        )
        self.assertEqual(raw_eval["total_score"], sum(p["score"] for p in raw_eval["pillars"]))


if __name__ == "__main__":
    unittest.main()
