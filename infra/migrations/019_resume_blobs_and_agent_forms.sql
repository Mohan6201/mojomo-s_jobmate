-- Persist uploaded resume binary files for Direct ATS applying + structured ATS form preferences

ALTER TABLE resume_uploads
    ADD COLUMN IF NOT EXISTS file_bytes bytea,
    ADD COLUMN IF NOT EXISTS content_type text NOT NULL DEFAULT 'application/pdf';

ALTER TABLE application_dry_runs
    ADD COLUMN IF NOT EXISTS resume_mode text NOT NULL DEFAULT 'uploaded'
        CHECK (resume_mode IN ('uploaded', 'studio_pdf', 'tailored_pdf')),
    ADD COLUMN IF NOT EXISTS resume_document_id uuid REFERENCES saved_documents(id) ON DELETE SET NULL;
