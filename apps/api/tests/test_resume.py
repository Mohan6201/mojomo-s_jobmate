from io import BytesIO
import unittest
from zipfile import ZipFile

from jobmate.resume import ResumeError, extract_candidates, extract_text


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


if __name__ == "__main__":
    unittest.main()
