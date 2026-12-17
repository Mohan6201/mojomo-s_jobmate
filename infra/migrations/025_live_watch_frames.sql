CREATE TABLE IF NOT EXISTS dry_run_frames (
    id bigserial PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES application_dry_runs(id) ON DELETE CASCADE,
    seq integer NOT NULL,
    stage text NOT NULL DEFAULT '',
    headline text NOT NULL DEFAULT '',
    field_label text NOT NULL DEFAULT '',
    typed_value text NOT NULL DEFAULT '',
    image bytea NOT NULL,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    UNIQUE (run_id, seq)
);

CREATE INDEX IF NOT EXISTS dry_run_frames_run_seq_idx
    ON dry_run_frames (run_id, seq);

ALTER TABLE dry_run_frames ENABLE ROW LEVEL SECURITY;
