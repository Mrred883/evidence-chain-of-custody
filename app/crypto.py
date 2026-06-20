"""Cryptographic primitives for evidence integrity and the custody hash-chain.

Two independent integrity mechanisms:

1. File integrity   -- SHA256 + MD5 digests computed at acquisition. Re-hashing
                       the stored bytes later and comparing proves the evidence
                       file itself was not altered.

2. Chain integrity  -- Every custody-log entry is cryptographically linked to
                       the one before it: ``entry_hash = SHA256(canonical(entry)
                       + prev_hash)``. This forms a private, append-only
                       blockchain per evidence item. Editing, reordering or
                       deleting any historical entry breaks every hash that
                       follows it, making tampering detectable.

The same hashing scheme is the natural interface to a real distributed ledger
(e.g. Hyperledger Fabric): the ``entry_hash`` values can be anchored on-chain
without changing any of the logic below.
"""
import hashlib
import json
from datetime import timezone

GENESIS_PREV_HASH = "0" * 64
_CHUNK = 1024 * 1024  # 1 MiB streaming chunks


def canonical_ts(dt) -> str:
    """Backend-independent timestamp string for hashing.

    The entry_hash must reproduce identically whether the datetime is the
    in-memory tz-aware value (at creation) or the value reloaded from the DB
    (SQLite drops tzinfo; Postgres may normalize the zone). We pin everything to
    UTC with fixed microsecond precision so the hashed bytes never depend on the
    storage backend's datetime fidelity.
    """
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def hash_file(path):
    """Stream a file from disk and return (sha256_hex, md5_hex, size_bytes)."""
    sha = hashlib.sha256()
    md5 = hashlib.md5()
    size = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(_CHUNK)
            if not chunk:
                break
            size += len(chunk)
            sha.update(chunk)
            md5.update(chunk)
    return sha.hexdigest(), md5.hexdigest(), size


def hash_stream(fileobj):
    """Hash a werkzeug/file-like stream, returning (sha256, md5, size).

    Consumes the stream; caller should rewind (seek(0)) if it needs to re-read.
    """
    sha = hashlib.sha256()
    md5 = hashlib.md5()
    size = 0
    while True:
        chunk = fileobj.read(_CHUNK)
        if not chunk:
            break
        if isinstance(chunk, str):
            chunk = chunk.encode("utf-8")
        size += len(chunk)
        sha.update(chunk)
        md5.update(chunk)
    return sha.hexdigest(), md5.hexdigest(), size


def canonical_payload(fields: dict) -> str:
    """Deterministic JSON serialization used as the hashed message.

    sort_keys + tight separators guarantees the same bytes are produced
    regardless of dict insertion order or platform.
    """
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str)


def compute_entry_hash(fields: dict, prev_hash: str) -> str:
    """Hash a custody entry, chained onto prev_hash.

    ``fields`` must contain every immutable attribute of the entry EXCEPT the
    entry_hash itself. ``prev_hash`` is folded in so each link depends on the
    full preceding history.
    """
    payload = canonical_payload(fields)
    h = hashlib.sha256()
    h.update(payload.encode("utf-8"))
    h.update(prev_hash.encode("utf-8"))
    return h.hexdigest()
