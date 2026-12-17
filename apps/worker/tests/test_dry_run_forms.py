import unittest

from jobmate_worker.dry_run_forms import extract_fields


class DryRunFormsTests(unittest.TestCase):
    def test_extract_fields_resolves_container_labels_and_file_headings(self):
        html = """
        <form>
          <div class="field">
            <label for="first_name">First Name *</label>
            <input id="first_name" type="text" required />
          </div>
          <div class="field">
            <label for="email">Email *</label>
            <input id="email" type="email" required />
          </div>
          <div class="field-wrapper">
            <label>Country *</label>
            <div class="select-shell">
              <input type="text" aria-required="true" />
              <input type="text" class="select__dummyInput" tabindex="-1" />
            </div>
          </div>
          <fieldset class="resume-group">
            <legend>Resume/CV</legend>
            <label>Attach <input type="file" name="resume_file" /></label>
          </fieldset>
          <fieldset class="cover-group">
            <legend>Cover Letter</legend>
            <label>Attach <input type="file" name="cover_letter_file" /></label>
          </fieldset>
        </form>
        """
        fields = extract_fields(html)
        self.assertEqual([f["label"] for f in fields], [
            "First Name *", "Email *", "Country *", "Resume / CV", "Cover Letter",
        ])
        self.assertTrue(fields[2]["required"])

    def test_extract_fields_captures_select_options(self):
        html = """
        <form>
          <label for="n">Full Name</label><input id="n" type="text" required />
          <label for="e">Email</label><input id="e" type="email" required />
          <label for="s">Work Authorization</label>
          <select id="s" required><option>-- Select --</option><option>Yes</option><option>No</option></select>
        </form>
        """
        fields = extract_fields(html)
        self.assertEqual(fields[2]["type"], "select")
        self.assertEqual(fields[2]["options"], ["-- Select --", "Yes", "No"])

    def test_dry_run_worker_imports_cleanly(self):
        import jobmate_worker.dry_run_worker as w
        self.assertTrue(callable(w.main))
        self.assertTrue(callable(w.autopilot_enqueue))

    def test_extract_fields_handles_ashby_formless_spa_and_grouped_radios(self):
        html = """
        <main>
          <div><h3>Autofill from resume</h3><input type="file" /></div>
          <div><label for="_systemfield_name">Name</label><input id="_systemfield_name" type="text" required /></div>
          <div><label for="_systemfield_resume">Resume</label><input id="_systemfield_resume" type="file" required /></div>
          <div><label for="_systemfield_email">Email</label><input id="_systemfield_email" type="email" required /></div>
          <fieldset>
            <legend>Preferred Work Mode</legend>
            <label><input type="radio" name="work_mode" /> Hybrid</label>
            <label><input type="radio" name="work_mode" /> On-site</label>
          </fieldset>
        </main>
        """
        fields = extract_fields(html)
        self.assertEqual([f["label"] for f in fields], ["Name", "Resume", "Email", "Preferred Work Mode"])
        self.assertEqual(fields[3]["type"], "radio")
        self.assertEqual(fields[3]["options"], ["Hybrid", "On-site"])


if __name__ == "__main__":
    unittest.main()
