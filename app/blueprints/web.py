"""Browser dashboard for the chain-of-custody system.

Officers "sign in" with their API key (stored in the session); the mapped
officer name is used as the actor for any custody actions performed via the UI.
"""
from flask import (
    Blueprint, current_app, flash, redirect, render_template,
    request, send_file, session, url_for,
)

from ..extensions import db
from ..models import Evidence
from ..services import (
    ServiceError,
    acquire_evidence,
    transfer_custody,
    add_note,
    release_evidence,
    verify_evidence,
)

web = Blueprint("web", __name__)


def _officer():
    return session.get("officer")


def _require_login():
    return _officer() is not None


@web.get("/")
def index():
    if not _require_login():
        return redirect(url_for("web.login"))
    case = request.args.get("case_number", "").strip()
    q = Evidence.query
    if case:
        q = q.filter_by(case_number=case)
    items = q.order_by(Evidence.created_at.desc()).all()
    return render_template("index.html", items=items, officer=_officer(), case_filter=case)


@web.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        key = request.form.get("api_key", "").strip()
        api_keys = current_app.config["API_KEYS"]
        if key in api_keys:
            session["officer"] = api_keys[key]
            session["api_key"] = key
            flash(f"Signed in as {api_keys[key]}", "success")
            return redirect(url_for("web.index"))
        flash("Invalid API key", "error")
    return render_template("login.html")


@web.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.login"))


@web.post("/evidence")
def create():
    if not _require_login():
        return redirect(url_for("web.login"))
    try:
        ev = acquire_evidence(
            file_storage=request.files.get("file"),
            case_number=request.form.get("case_number", ""),
            description=request.form.get("description", ""),
            officer=_officer(),
            custodian=request.form.get("custodian") or None,
            store_dir=current_app.config["EVIDENCE_STORE"],
        )
        flash(f"Acquired {ev.evidence_id} (SHA256 {ev.sha256[:16]}…)", "success")
        return redirect(url_for("web.detail", evidence_id=ev.evidence_id))
    except ServiceError as e:
        flash(str(e), "error")
        return redirect(url_for("web.index"))


@web.get("/evidence/<evidence_id>")
def detail(evidence_id):
    if not _require_login():
        return redirect(url_for("web.login"))
    ev = Evidence.query.filter_by(evidence_id=evidence_id).first_or_404()
    last_verify = session.pop(f"verify_{ev.id}", None)
    return render_template(
        "detail.html", ev=ev, officer=_officer(),
        events=list(ev.events), verify=last_verify,
    )


@web.post("/evidence/<evidence_id>/transfer")
def web_transfer(evidence_id):
    if not _require_login():
        return redirect(url_for("web.login"))
    ev = Evidence.query.filter_by(evidence_id=evidence_id).first_or_404()
    try:
        transfer_custody(
            ev, to_custodian=request.form.get("to_custodian", ""),
            officer=_officer(), notes=request.form.get("notes", ""),
        )
        flash("Custody transferred", "success")
    except ServiceError as e:
        flash(str(e), "error")
    return redirect(url_for("web.detail", evidence_id=evidence_id))


@web.post("/evidence/<evidence_id>/note")
def web_note(evidence_id):
    if not _require_login():
        return redirect(url_for("web.login"))
    ev = Evidence.query.filter_by(evidence_id=evidence_id).first_or_404()
    try:
        add_note(ev, officer=_officer(), notes=request.form.get("notes", ""))
        flash("Note added", "success")
    except ServiceError as e:
        flash(str(e), "error")
    return redirect(url_for("web.detail", evidence_id=evidence_id))


@web.post("/evidence/<evidence_id>/release")
def web_release(evidence_id):
    if not _require_login():
        return redirect(url_for("web.login"))
    ev = Evidence.query.filter_by(evidence_id=evidence_id).first_or_404()
    try:
        release_evidence(ev, officer=_officer(), notes=request.form.get("notes", ""))
        flash("Evidence released", "success")
    except ServiceError as e:
        flash(str(e), "error")
    return redirect(url_for("web.detail", evidence_id=evidence_id))


@web.post("/evidence/<evidence_id>/verify")
def web_verify(evidence_id):
    if not _require_login():
        return redirect(url_for("web.login"))
    ev = Evidence.query.filter_by(evidence_id=evidence_id).first_or_404()
    result = verify_evidence(ev, officer=_officer(), record=True)
    session[f"verify_{ev.id}"] = result
    flash(
        "Integrity verified: INTACT" if result["overall_ok"]
        else "Integrity check FAILED — possible tampering",
        "success" if result["overall_ok"] else "error",
    )
    return redirect(url_for("web.detail", evidence_id=evidence_id))


@web.get("/evidence/<evidence_id>/download")
def web_download(evidence_id):
    if not _require_login():
        return redirect(url_for("web.login"))
    ev = Evidence.query.filter_by(evidence_id=evidence_id).first_or_404()
    from ..services import log_access
    log_access(ev, officer=_officer(), notes="Evidence file downloaded via dashboard")
    return send_file(ev.stored_path, as_attachment=True, download_name=ev.filename,
                     mimetype=ev.content_type)
