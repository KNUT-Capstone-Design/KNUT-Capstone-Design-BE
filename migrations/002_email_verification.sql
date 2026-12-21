ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at timestamptz;
CREATE TABLE IF NOT EXISTS email_verifications (
    email varchar(254) PRIMARY KEY,
    challenge_hash varchar(64) NOT NULL,
    code_hash text NOT NULL,
    expires_at timestamptz NOT NULL,
    sent_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    window_start timestamptz NOT NULL,
    sent_count integer NOT NULL DEFAULT 1,
    proof_hash varchar(64)
);
CREATE INDEX IF NOT EXISTS email_verifications_expiry_idx ON email_verifications (expires_at);
