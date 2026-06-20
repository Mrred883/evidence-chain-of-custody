"""JSON REST API for the chain-of-custody system.

All write endpoints require an API key (X-API-Key header); the authenticated
officer is recorded as the actor on every custody event.
"""
from flask import Blueprint, current_app, g, jsonify, request, send_file

from ..auth import require_api_key, current_officer
from ..extensions import db
from ..models import Evidence
from ..services import (
    ServiceError,
    acquire_evidence,
    transfer_custody,
    log_access,
    add_note,
    release_evidence,
    verify_evidence,
)

api = Blueprint("api", __name__, url_prefix="/api/v1")


@api.errorhandler(ServiceError)
def _handle_service_error(err):
    return jsonify(error=str(err)), err.status


def _get_evidence_or_404(evidence_id):
    ev = Evidence.query.filter_by(evidence_id=evidence_id).first()
    if ev is None:
        ev = Evidence.query.filter_by(id=evidence_id).first()
    if ev is None:
        raise ServiceError(f"evidence not found: {evidence_id}", status=404)
    return ev


@api.get("/health")
def health():
    return jsonify(status="ok", db_backend=current_app.config["DB_BACKEND"])


@api.post("/evidence")
@require_api_key
def create_evidence():
    """Acquire new evidence. multipart/form-data: file, case_number, description, custodian."""
    file_storage = request.files.get("file")
    ev = acquire_evidence(
        file_storage=file_storage,
        case_number=request.form.get("case_number", ""),
        description=request.form.get("description", ""),
        officer=current_officer(),
        custodian=request.form.get("custodian"),
        store_dir=current_app.config["EVIDENCE_STORE"],
    )
    return jsonify(ev.to_dict(include_events=True)), 201


@api.get("/evidence")
@require_api_key
def list_evidence():
    case = request.args.get("case_number")
    q = Evidence.query
    if case:
        q = q.filter_by(case_number=case)
    items = q.order_by(Evidence.created_at.desc()).all()
    return jsonify(count=len(items), items=[e.to_dict() for e in items])


@api.get("/evidence/<evidence_id>")
@require_api_key
def get_evidence(evidence_id):
    ev = _get_evidence_or_404(evidence_id)
    return jsonify(ev.to_dict(include_events=True))


@api.get("/evidence/<evidence_id>/download")
@require_api_key
def download_evidence(evidence_id):
    ev = _get_evidence_or_404(evidence_id)
    # Accessing the raw bytes is itself a custody event.
    log_access(ev, officer=current_officer(), notes="Evidence file downloaded")
    return send_file(
        ev.stored_path,
        as_attachment=True,
        download_name=ev.filename,
        mimetype=ev.content_type,
    )


@api.post("/evidence/<evidence_id>/transfer")
@require_api_key
def transfer(evidence_id):
    ev = _get_evidence_or_404(evidence_id)
    data = request.get_json(silent=True) or request.form
    ev = transfer_custody(
        ev,
        to_custodian=data.get("to_custodian", ""),
        officer=current_officer(),
        notes=data.get("notes", ""),
    )
    return jsonify(ev.to_dict(include_events=True))


@api.post("/evidence/<evidence_id>/note")
@require_api_key
def note(evidence_id):
    ev = _get_evidence_or_404(evidence_id)
    data = request.get_json(silent=True) or request.form
    ev = add_note(ev, officer=current_officer(), notes=data.get("notes", ""))
    return jsonify(ev.to_dict(include_events=True))


@api.post("/evidence/<evidence_id>/release")
@require_api_key
def release(evidence_id):
    ev = _get_evidence_or_404(evidence_id)
    data = request.get_json(silent=True) or request.form
    ev = release_evidence(ev, officer=current_officer(), notes=data.get("notes", ""))
    return jsonify(ev.to_dict(include_events=True))


@api.post("/evidence/<evidence_id>/verify")
@require_api_key
def verify(evidence_id):
    ev = _get_evidence_or_404(evidence_id)
    record = (request.get_json(silent=True) or {}).get("record", True)
    result = verify_evidence(ev, officer=current_officer(), record=record)
    status = 200 if result["overall_ok"] else 409
    return jsonify(result), status


@api.get("/evidence/<evidence_id>/custody-log")
@require_api_key
def custody_log(evidence_id):
    ev = _get_evidence_or_404(evidence_id)
    return jsonify(
        evidence_id=ev.evidence_id,
        custody_log=[e.to_dict() for e in ev.events],
    )
