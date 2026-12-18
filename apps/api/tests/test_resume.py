from io import BytesIO
import unittest
from zipfile import ZipFile

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject
from jobmate.resume import ResumeError, extract_candidates, extract_pdf_uri_links, extract_text


def docx(xml: str) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return data.getvalue()


class ResumeTests(unittest.TestCase):
    def test_only_explicit_skills_enter_review(self):
        text = ("A. Candidate\ncontact@example.com\n"
                "Technical skills: Terraform, AWS, AWS\n"
                "EXPERIENCE\nWorked on builds at Example Company\n"
                "Education\nBachelor of Engineering\n"
                "PROJECTS\nKubernetes learning project")
        candidates = extract_candidates(text)
        skills = [fact for fact in candidates if fact["kind"] == "skill"]
        self.assertEqual([fact["value"] for fact in skills], ["Terraform", "AWS"])
        self.assertEqual(skills[0]["line"], 3)
        self.assertEqual(skills[0]["evidence"], "Technical skills: Terraform, AWS, AWS")
        self.assertIn("Worked on builds at Example Company", [fact["value"] for fact in candidates])
        self.assertIn("Bachelor of Engineering", [fact["value"] for fact in candidates])

    def test_word_paragraphs_keep_one_line_per_paragraph_and_merge_runs(self):
        xml = '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
            <w:body><w:p><w:r><w:t>Technical </w:t></w:r>
            <w:r><w:t>skills: AWS</w:t></w:r></w:p></w:body></w:document>'''
        text = extract_text("resume.docx", docx(xml))
        self.assertEqual(text, "Technical skills: AWS")
        self.assertEqual(extract_candidates(text)[0]["value"], "AWS")

    def test_does_not_expand_entities(self):
        dangerous = '<!DOCTYPE x [<!ENTITY y "text">]><x>&y;</x>'
        with self.assertRaises(ResumeError):
            extract_text("resume.docx", docx(dangerous))

    def test_txt_and_format_checks(self):
        self.assertEqual(extract_text("resume.TXT", b"Skills: CI/CD"), "Skills: CI/CD")
        for filename, data in [("resume.pdf", b"text"), ("resume.txt", b"\xff"),
                               ("resume.docx", b"PK\x03\x04garbage"), ("resume.txt", b"  ")]:
            with self.subTest(filename=filename), self.assertRaises(ResumeError):
                extract_text(filename, data)

    def test_extracts_name_years_and_merges_wrapped_lines(self):
        text = (
            "Mohana Srinivasan\n"
            "Senior DevOps Engineer with 6.5 years of experience\n"
            "EXPERIENCE\n"
            "• Designed multi-region Kubernetes clusters on AWS\n"
            "with automated Terraform modules and GitOps.\n"
            "• Built zero-downtime CI/CD pipelines."
        )
        candidates = extract_candidates(text)
        by_kind = {}
        for item in candidates:
            by_kind.setdefault(item["kind"], []).append(item["value"])
        self.assertEqual(by_kind.get("name"), ["Mohana Srinivasan"])
        self.assertEqual(by_kind.get("experience_years"), ["6.5"])
        self.assertEqual(by_kind.get("experience"), [
            "Designed multi-region Kubernetes clusters on AWS with automated Terraform modules and GitOps.",
            "Built zero-downtime CI/CD pipelines.",
        ])

    def test_extracts_schemeless_links_black_circle_bullets_and_date_range_years(self):
        text = (
            "Mohana Srinivasan\n"
            "mohandevopssme@gmail.com | +91 8098885683 | linkedin.com/in/mohan6201 | github.com/Mohan6201 | m-s-r-portfolio.vercel.app\n"
            "Skills & Tools: AWS, Terraform, Docker\n"
            "EXPERIENCE\n"
            "AWS DevOps Engineer Nov 2025 – Jun 2026\n"
            "● Automated EKS deployments.\n"
            "Site Engineer Nov 2018 – Dec 2020\n"
            "● Managed power grid infrastructure."
        )
        candidates = extract_candidates(text)
        links = [c["value"] for c in candidates if c["kind"] == "link"]
        skills = [c["value"] for c in candidates if c["kind"] == "skill"]
        years = [c["value"] for c in candidates if c["kind"] == "experience_years"]
        exp = [c["value"] for c in candidates if c["kind"] == "experience"]
        self.assertEqual(links, [
            "https://linkedin.com/in/mohan6201",
            "https://github.com/Mohan6201",
            "https://m-s-r-portfolio.vercel.app",
        ])
        self.assertEqual(skills, ["AWS", "Terraform", "Docker"])
        self.assertEqual(years, ["2.8"])
        self.assertIn("Automated EKS deployments.", exp)

    def test_extract_pdf_uri_links_from_annotations(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=200, height=200)
        annot = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(50), NumberObject(50)]),
            NameObject("/A"): DictionaryObject({
                NameObject("/S"): NameObject("/URI"),
                NameObject("/URI"): TextStringObject("https://www.linkedin.com/in/mohan6201"),
            }),
        })
        page[NameObject("/Annots")] = ArrayObject([annot])
        buf = BytesIO()
        writer.write(buf)
        raw = buf.getvalue()
        self.assertIn("https://www.linkedin.com/in/mohan6201", extract_pdf_uri_links(raw))
        extracted = extract_text("resume.pdf", raw)
        self.assertIn("https://www.linkedin.com/in/mohan6201", extracted)

    def test_extracts_core_technical_skills_with_colon_sublabels_and_parentheticals(self):
        text = (
            "MOHANA SRINIVASAN\n"
            "AWS DevOps Engineer with 4 years of IT experience\n"
            "CORE TECHNICAL SKILLS\n"
            "Infrastructure: Windows Server 2019/2022, Linux Administration,\n"
            "Active Directory\n"
            "Cloud (AWS): EC2, ECS Fargate, ECR, IAM, Route 53, VPC\n"
            "DevOps & Automation: Docker, Docker Compose, GitHub Actions, Terraform, Bash, Python\n"
            "Monitoring & Observability: Prometheus, Grafana, AWS CloudWatch (metrics, logs, alarms)\n"
            "KEY ACHIEVEMENTS\n"
            "Built 100+ CodePipeline pipelines."
        )
        candidates = extract_candidates(text)
        skills = [c["value"] for c in candidates if c["kind"] == "skill"]
        for expected in ("AWS", "EC2", "ECS Fargate", "ECR", "Terraform", "Bash", "Docker Compose", "Linux Administration", "AWS CloudWatch", "Active Directory", "VPC"):
            self.assertIn(expected, skills)
        self.assertNotIn("logs", skills)
        self.assertNotIn("Built 100+ CodePipeline pipelines.", skills)


if __name__ == "__main__":
    unittest.main()
