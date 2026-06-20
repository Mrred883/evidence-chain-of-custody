"""Business logic shared by the REST API and the web UI."""
import os
import secrets
from datetime import datetime, timezone

from werkzeug.utils import secure_filename

from .extensions import db
from .crypto import hash_file
from .models import (
    Evidence,
    EVENT_ACQUIRE,
    EVENT_TRANSFER,
    EVENT_VERIFY,
    EVENT_ACCESS,
    EVENT_RELEASE,
    EVENT_NOTE,
    append_event,
    verify_chain,
)


class ServiceError(Exception):
    """Raised for expected, user-facing failures (mapped to 4xx)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def generate_evidence_id():
    """Generate a unique human-readable evidence id: EVD-YYYY-NNNNNN."""
    year = datetime.now(timezone.utc).year
    # Count existing items this year to form a running number; collisions are
    # resolved with a random suffix retry.
    prefix = f"EVD-{year}-"
    count = Evidence.query.filter(Evidence.evidence_id.like(prefix + "%")).count()
    for _ in range(10):
        candidate = f"{prefix}{count + 1:06d}"
        if not Evidence.query.filter_by(evidence_id=candidate).first():
            return candidate
        count += 1
    # Fallback: random token
    return f"{prefix}{secrets.token_hex(3).upper()}"


def acquire_evidence(*, file_storage, case_number, description, officer,
                     custodian=None, store_dir):
    """Persist an uploaded file, compute digests and open the custody chain.

    Returns the created Evidence object (transaction committed).
    """
    if not file_storage or not file_storage.filename:
        raise ServiceError("a file is required to acquire evidence")
    if not case_number:
        raise ServiceError("case_number is required")

    os.makedirs(store_dir, exist_ok=True)
    original_name = secure_filename(file_storage.filename) or "evidence.bin"

    # Save to a temporary unique path first, then rename to the sha256 name so
    # identical bytes deduplicate naturally and the on-disk name is integrity-bound.
    tmp_path = os.path.join(store_dir, f".incoming-{secrets.token_hex(8)}")
    file_storage.save(tmp_path)
    try:
        sha256, md5, size = hash_file(tmp_path)
        final_path = os.path.join(store_dir, sha256)
        if os.path.exists(final_path):
            os.remove(tmp_path)  # identical content already stored
        else:
            os.replace(tmp_path, final_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    custodian = custodian or officer
    evidence = Evidence(
        evidence_id=generate_evidence_id(),
        case_number=case_number.strip(),
        description=(description or "").strip(),
        filename=original_name,
        content_type=getattr(file_storage, "mimetype", None) or "application/octet-stream",
        size_bytes=size,
        stored_path=final_path,
        sha256=sha256,
        md5=md5,
        acquired_by=officer,
        current_custodian=custodian,
        status="ACTIVE",
    )
    db.session.add(evidence)
    db.session.flush()  # assign evidence.id before appending the genesis event

    append_event(
        evidence,
        event_type=EVENT_ACQUIRE,
        actor=officer,
        to_custodian=custodian,
        notes=f"Evidence acquired: {original_name} ({size} bytes)",
        file_sha256_at_event=sha256,
        integrity_ok=True,
    )
    db.session.commit()
    return evidence


def transfer_custody(evidence, *, to_custodian, officer, notes=""):
    if evidence.status != "ACTIVE":
        raise ServiceError(f"cannot transfer evidence in status {evidence.status}")
    if not to_custodian:
        raise ServiceError("to_custodian is required")
    from_custodian = evidence.current_custodian
    if to_custodian.strip() == from_custodian:
        raise ServiceError("to_custodian is already the current custodian")

    append_event(
        evidence,
        event_type=EVENT_TRANSFER,
        actor=officer,
        from_custodian=from_custodian,
        to_custodian=to_custodian.strip(),
        notes=notes,
    )
    evidence.current_custodian = to_custodian.strip()
    db.session.commit()
    return evidence


def log_access(evidence, *, officer, notes=""):
    append_event(evidence, event_type=EVENT_ACCESS, actor=officer, notes=notes)
    db.session.commit()
    return evidence


def add_note(evidence, *, officer, notes):
    if not notes:
        raise ServiceError("notes is required")
    append_event(evidence, event_type=EVENT_NOTE, actor=officer, notes=notes)
    db.session.commit()
    return evidence


def release_evidence(evidence, *, officer, notes=""):
    if evidence.status != "ACTIVE":
        raise ServiceError(f"evidence already in status {evidence.status}")
    append_event(
        evidence,
        event_type=EVENT_RELEASE,
        actor=officer,
        from_custodian=evidence.current_custodian,
        notes=notes or "Evidence released from active custody",
    )
    evidence.status = "RELEASED"
    db.session.commit()
    return evidence


def verify_evidence(evidence, *, officer, record=True):
    """Full integrity check: recompute the file digest AND validate the chain.

    Records a VERIFY event capturing the observed digest and the outcome.
    """
    file_ok = False
    observed_sha = None
    file_present = os.path.exists(evidence.stored_path)
    if file_present:
        observed_sha, _, _ = hash_file(evidence.stored_path)
        file_ok = observed_sha == evidence.sha256

    chain_result = verify_chain(evidence)
    overall_ok = file_present and file_ok and chain_result["chain_intact"]

    if record:
        note_parts = []
        if not file_present:
            note_parts.append("stored file MISSING")
        elif not file_ok:
            note_parts.append("file hash MISMATCH (tampered)")
        else:
            note_parts.append("file hash OK")
        note_parts.append(
            "chain intact" if chain_result["chain_intact"] else "chain BROKEN"
        )
        append_event(
            evidence,
            event_type=EVENT_VERIFY,
            actor=officer,
            notes="Integrity verification: " + "; ".join(note_parts),
            file_sha256_at_event=observed_sha,
            integrity_ok=overall_ok,
        )
        db.session.commit()

    return {
        "evidence_id": evidence.evidence_id,
        "file_present": file_present,
        "file_integrity_ok": file_ok,
        "expected_sha256": evidence.sha256,
        "observed_sha256": observed_sha,
        "chain": chain_result,
        "overall_ok": overall_ok,
        "verified_by": officer,
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }
