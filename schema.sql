-- PostgreSQL schema for the Digital Evidence Chain-of-Custody System.
-- The application also creates these tables automatically via SQLAlchemy
-- (db.create_all()); this file documents the canonical schema and seeds the
-- Postgres container on first boot.

CREATE TABLE IF NOT EXISTS evidence (
    id                 VARCHAR(36)  PRIMARY KEY,
    evidence_id        VARCHAR(32)  UNIQUE NOT NULL,
    case_number        VARCHAR(64)  NOT NULL,
    description        TEXT         NOT NULL DEFAULT '',
    filename           VARCHAR(512) NOT NULL,
    content_type       VARCHAR(255) NOT NULL DEFAULT 'application/octet-stream',
    size_bytes         BIGINT       NOT NULL DEFAULT 0,
    stored_path        VARCHAR(1024) NOT NULL,
    sha256             VARCHAR(64)  NOT NULL,
    md5                VARCHAR(32)  NOT NULL,
    acquired_by        VARCHAR(255) NOT NULL,
    current_custodian  VARCHAR(255) NOT NULL,
    status             VARCHAR(32)  NOT NULL DEFAULT 'ACTIVE',
    acquired_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_evidence_case   ON evidence (case_number);
CREATE INDEX IF NOT EXISTS ix_evidence_sha256 ON evidence (sha256);

CREATE TABLE IF NOT EXISTS custody_event (
    id                    VARCHAR(36) PRIMARY KEY,
    evidence_pk           VARCHAR(36) NOT NULL REFERENCES evidence(id) ON DELETE CASCADE,
    seq                   INTEGER     NOT NULL,
    event_type            VARCHAR(16) NOT NULL,
    actor                 VARCHAR(255) NOT NULL,
    from_custodian        VARCHAR(255),
    to_custodian          VARCHAR(255),
    notes                 TEXT         NOT NULL DEFAULT '',
    file_sha256_at_event  VARCHAR(64),
    integrity_ok          BOOLEAN,
    timestamp             TIMESTAMPTZ  NOT NULL DEFAULT now(),
    prev_hash             VARCHAR(64)  NOT NULL,
    entry_hash            VARCHAR(64)  NOT NULL,
    CONSTRAINT uq_evidence_seq UNIQUE (evidence_pk, seq)
);

CREATE INDEX IF NOT EXISTS ix_custody_evidence ON custody_event (evidence_pk);
CREATE INDEX IF NOT EXISTS ix_custody_hash     ON custody_event (entry_hash);

-- Tamper-resistance at the DB layer: block UPDATE/DELETE on the custody log so
-- the append-only ledger cannot be silently rewritten even with DB access.
-- (Application logic never updates these rows; this enforces it defensively.)
CREATE OR REPLACE FUNCTION custody_event_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'custody_event is append-only; % is not permitted', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_custody_no_mutate ON custody_event;
CREATE TRIGGER trg_custody_no_mutate
    BEFORE UPDATE OR DELETE ON custody_event
    FOR EACH ROW EXECUTE FUNCTION custody_event_immutable();
