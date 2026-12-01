-- Separate from customer sessions. Apply only to a reviewed staff session DB.
-- No plaintext browser credentials or upstream bearer tokens belong here.
CREATE TABLE IF NOT EXISTS staff_gateway_sessions (
    session_digest bytea PRIMARY KEY CHECK (octet_length(session_digest) = 32),
    key_id text NOT NULL CHECK (length(key_id) BETWEEN 1 AND 64),
    nonce bytea NOT NULL CHECK (octet_length(nonce) = 12),
    encrypted_record bytea NOT NULL
        CHECK (octet_length(encrypted_record) BETWEEN 17 AND 32768),
    issued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    CHECK (expires_at > issued_at),
    CHECK (expires_at <= issued_at + interval '10 minutes')
);
CREATE INDEX IF NOT EXISTS staff_gateway_sessions_expiry_idx
    ON staff_gateway_sessions (expires_at);
-- Revocation deletes the encrypted record; audit events remain in the
-- separate attendance audit store. Grant only explicit runtime privileges
-- after review. Key material is provisioned separately, never in this table.
