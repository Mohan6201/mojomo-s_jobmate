# Jobmate Companion

This Chrome extension opens a public Greenhouse, Lever or Ashby job in the local Jobmate tracker. It uses Chrome’s temporary active-tab permission when you open the extension popup.

## Install in Chrome

From this directory, run `npm ci` and `npm run build`. Open `chrome://extensions`, turn on **Developer mode**, select **Load unpacked**, and choose this app’s `dist` directory.

Start Jobmate at `http://127.0.0.1:18080`. Open an individual posting on a supported board, select **Jobmate Companion**, and choose **Review in Jobmate**. Sign in if prompted and select **Open Jobmate workspace**. Review the job title, enter the company, and select **Save posting**.

The handoff carries the tab title and a public posting URL in the URL fragment. Jobmate clears the fragment when it opens the review form. The workspace saves the posting using your existing sign-in session after you confirm it. The browser grants temporary access to the active tab when you open the extension.

## Fill reviewed answers

Open an approved dry run in Jobmate, select **Prepare autofill**, then select **Copy approved answers**. Open the corresponding employer form and paste the answer packet into Jobmate Companion. Select **Review autofill**, verify the displayed fields and values, then select **Fill selected fields**.

Answer packets expire after 15 minutes and include the reviewed values. They use your clipboard, so replace its contents after use. The extension fills eligible empty text fields on the same supported posting. Complete any remaining fields and submit the application on the employer site.

## Capture a confirmation

After submitting on a supported page that still identifies the posting, open Jobmate Companion and choose **Check confirmation**. If it detects a visible acknowledgment, choose **Review receipt in Jobmate**. Enter the employer’s reference and the date shown, review the details, then select **Record application**.

If the employer redirects to a page that no longer identifies the posting or uses different wording, record the confirmation manually in **Applications**.
