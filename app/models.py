"""Database models for the chain-of-custody system.

Tables
------
Evidence       -- one row per acquired digital evidence item.
CustodyEvent   -- append-only, hash-chained custody log (the "blockchain").
"""
import uuid
from datetime import datetime, timezone

from .extensions import db
from .crypto import GENESIS_PREV_HASH, compute_entry_hash, canonical_ts


def _uuid():
    return str(uuid.uuid4())


def utcnow():
    return datetime.now(timezone.utc)


# Custody event types -------------------------------------------------------
EVENT_ACQUIRE = "ACQUIRE"
EVENT_TRANSFER = "TRANSFER"
EVENT_VERIFY = "VERIFY"
EVENT_ACCESS = "ACCESS"
EVENT_RELEASE = "RELEASE"
EVENT_NOTE = "NOTE"

EVENT_TYPES = {
    EVENT_ACQUIRE,
    EVENT_TRANSFER,
    EVENT_VERIFY,
    EVENT_ACCESS,
    EVENT_RELEASE,
    EVENT_NOTE,
}


class Evidence(db.Model):
    __tablename__ = "evidence"

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    # Human-readable evidence identifier, e.g. EVD-2026-000001
    evidence_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    case_number = db.Column(db.String(64), nullable=False, index=True)
    description = db.Column(db.Text, nullable=False, default="")

    # Original file metadata
    filename = db.Column(db.String(512), nullable=False)
    content_type = db.Column(db.String(255), nullable=False, default="application/octet-stream")
    size_bytes = db.Column(db.BigInteger, nullable=False, default=0)
    stored_path = db.Column(db.String(1024), nullable=False)

    # Integrity digests captured at acquisition
    sha256 = db.Column(db.String(64), nullable=False, index=True)
    md5 = db.Column(db.String(32), nullable=False)

    # Custody state
    acquired_by = db.Column(db.String(255), nullable=False)
    current_custodian = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="ACTIVE")  # ACTIVE/RELEASED/DESTROYED
    acquired_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    events = db.relationship(
        "CustodyEvent",
        backref="evidence",
        order_by="CustodyEvent.seq",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def to_dict(self, include_events=False):
        data = {
            "id": self.id,
            "evidence_id": self.evidence_id,
            "case_number": self.case_number,
            "description": self.description,
            "filename": self.filename,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "md5": self.md5,
            "acquired_by": self.acquired_by,
            "current_custodian": self.current_custodian,
            "status": self.status,
            "acquired_at": self.acquired_at.isoformat() if self.acquired_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_events:
            data["custody_log"] = [e.to_dict() for e in self.events]
        return data


class CustodyEvent(db.Model):
    """A single, immutable, hash-chained entry in an evidence item's custody log."""

    __tablename__ = "custody_event"
    __table_args__ = (
        db.UniqueConstraint("evidence_pk", "seq", name="uq_evidence_seq"),
    )

    id = db.Column(db.String(36), primary_key=True, default=_uuid)
    evidence_pk = db.Column(
        db.String(36), db.ForeignKey("evidence.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq = db.Column(db.Integer, nullable=False)  # 0-based position in this item's chain

    event_type = db.Column(db.String(16), nullable=False)
    actor = db.Column(db.String(255), nullable=False)  # who performed the action
    from_custodian = db.Column(db.String(255), nullable=True)
    to_custodian = db.Column(db.String(255), nullable=True)
    notes = db.Column(db.Text, nullable=False, default="")

    # For VERIFY/ACQUIRE events: the file digest observed at that moment.
    file_sha256_at_event = db.Column(db.String(64), nullable=True)
    integrity_ok = db.Column(db.Boolean, nullable=True)

    timestamp = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    # Hash-chain linkage
    prev_hash = db.Column(db.String(64), nullable=False)
    entry_hash = db.Column(db.String(64), nullable=False, index=True)

    def chained_fields(self) -> dict:
        """The immutable fields that are bound into entry_hash."""
        return {
            "evidence_pk": self.evidence_pk,
            "seq": self.seq,
            "event_type": self.event_type,
            "actor": self.actor,
            "from_custodian": self.from_custodian,
            "to_custodian": self.to_custodian,
            "notes": self.notes,
            "file_sha256_at_event": self.file_sha256_at_event,
            "integrity_ok": self.integrity_ok,
            "timestamp": canonical_ts(self.timestamp),
        }

    def recompute_hash(self) -> str:
        return compute_entry_hash(self.chained_fields(), self.prev_hash)

    def to_dict(self):
        return {
            "id": self.id,
            "seq": self.seq,
            "event_type": self.event_type,
            "actor": self.actor,
            "from_custodian": self.from_custodian,
            "to_custodian": self.to_custodian,
            "notes": self.notes,
            "file_sha256_at_event": self.file_sha256_at_event,
            "integrity_ok": self.integrity_ok,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }


# --- Custody-log helpers ---------------------------------------------------

def append_event(evidence, *, event_type, actor, from_custodian=None,
                 to_custodian=None, notes="", file_sha256_at_event=None,
                 integrity_ok=None, timestamp=None):
    """Create and link a new custody event onto an evidence item's chain.

    Computes seq and prev_hash from the current tail, then the entry_hash.
    The caller is responsible for committing the surrounding transaction.
    """
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event_type: {event_type}")

    last = (
        CustodyEvent.query.filter_by(evidence_pk=evidence.id)
        .order_by(CustodyEvent.seq.desc())
        .first()
    )
    seq = 0 if last is None else last.seq + 1
    prev_hash = GENESIS_PREV_HASH if last is None else last.entry_hash

    event = CustodyEvent(
        evidence_pk=evidence.id,
        seq=seq,
        event_type=event_type,
        actor=actor,
        from_custodian=from_custodian,
        to_custodian=to_custodian,
        notes=notes or "",
        file_sha256_at_event=file_sha256_at_event,
        integrity_ok=integrity_ok,
        timestamp=timestamp or utcnow(),
        prev_hash=prev_hash,
    )
    event.entry_hash = event.recompute_hash()
    db.session.add(event)
    return event


def verify_chain(evidence):
    """Walk an evidence item's custody chain and validate every link.

    Returns a dict describing the result, including the index of the first
    broken link (if any).
    """
    events = list(
        CustodyEvent.query.filter_by(evidence_pk=evidence.id)
        .order_by(CustodyEvent.seq)
        .all()
    )
    expected_prev = GENESIS_PREV_HASH
    broken = []
    for idx, ev in enumerate(events):
        problems = []
        if ev.seq != idx:
            problems.append(f"seq mismatch (expected {idx}, got {ev.seq})")
        if ev.prev_hash != expected_prev:
            problems.append("prev_hash does not match preceding entry")
        if ev.recompute_hash() != ev.entry_hash:
            problems.append("entry_hash does not match recomputed content")
        if problems:
            broken.append({"seq": ev.seq, "id": ev.id, "problems": problems})
        expected_prev = ev.entry_hash

    return {
        "evidence_id": evidence.evidence_id,
        "chain_length": len(events),
        "chain_intact": len(broken) == 0,
        "broken_links": broken,
    }
