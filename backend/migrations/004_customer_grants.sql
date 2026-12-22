CREATE TABLE IF NOT EXISTS "public".customer_grants (
 link_id UUID NOT NULL REFERENCES "public".customer_account_links(id) ON DELETE CASCADE,
 central_sid UUID NOT NULL,
 encrypted_payload BYTEA NOT NULL,
 expires_at TIMESTAMPTZ NOT NULL,
 revoked_at TIMESTAMPTZ,
 PRIMARY KEY(link_id,central_sid)
);
