"""Tests for the chain-of-custody integrity guarantees.

Run with:  python -m pytest -q   (or)  python tests/test_coc.py
"""
import io
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Evidence, CustodyEvent, verify_chain
from app.services import acquire_evidence, transfer_custody, verify_evidence


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    DB_BACKEND = "sqlite-memory"
    TESTING = True


def make_app(tmp_store):
    app = create_app(TestConfig)
    app.config["EVIDENCE_STORE"] = tmp_store
    app.config["API_KEYS"] = {"k1": "Officer One", "k2": "Officer Two"}
    return app


def _fake_upload(content=b"forensic disk image bytes", name="image.dd"):
    fs = io.BytesIO(content)
    # Mimic werkzeug FileStorage interface used by the service.
    class FS:
        filename = name
        mimetype = "application/octet-stream"
        def save(self, path):
            with open(path, "wb") as fh:
                fh.write(content)
    return FS()


def _acquire(app, store):
    with app.app_context():
        ev = acquire_evidence(
            file_storage=_fake_upload(),
            case_number="CASE-1", description="d",
            officer="Officer One", store_dir=store,
        )
        return ev.evidence_id


def test_acquire_creates_hashes_and_genesis(tmp_path):
    store = str(tmp_path / "store")
    app = make_app(store)
    eid = _acquire(app, store)
    with app.app_context():
        ev = Evidence.query.filter_by(evidence_id=eid).first()
        assert len(ev.sha256) == 64
        assert len(ev.md5) == 32
        assert ev.evidence_id.startswith("EVD-")
        events = list(ev.events)
        assert len(events) == 1
        assert events[0].event_type == "ACQUIRE"
        assert events[0].prev_hash == "0" * 64
        assert verify_chain(ev)["chain_intact"] is True


def test_transfer_extends_chain(tmp_path):
    store = str(tmp_path / "store")
    app = make_app(store)
    eid = _acquire(app, store)
    with app.app_context():
        ev = Evidence.query.filter_by(evidence_id=eid).first()
        transfer_custody(ev, to_custodian="Lab Tech", officer="Officer One")
        ev = Evidence.query.filter_by(evidence_id=eid).first()
        events = list(ev.events)
        assert len(events) == 2
        assert events[1].event_type == "TRANSFER"
        assert events[1].prev_hash == events[0].entry_hash
        assert ev.current_custodian == "Lab Tech"
        assert verify_chain(ev)["chain_intact"] is True


def test_file_tamper_is_detected(tmp_path):
    store = str(tmp_path / "store")
    app = make_app(store)
    eid = _acquire(app, store)
    with app.app_context():
        ev = Evidence.query.filter_by(evidence_id=eid).first()
        # Tamper the stored bytes directly.
        with open(ev.stored_path, "wb") as fh:
            fh.write(b"EVIDENCE PLANTED / ALTERED")
        result = verify_evidence(ev, officer="Officer Two", record=True)
        assert result["file_integrity_ok"] is False
        assert result["overall_ok"] is False


def test_chain_tamper_is_detected(tmp_path):
    store = str(tmp_path / "store")
    app = make_app(store)
    eid = _acquire(app, store)
    with app.app_context():
        ev = Evidence.query.filter_by(evidence_id=eid).first()
        transfer_custody(ev, to_custodian="Lab Tech", officer="Officer One")
        # Maliciously rewrite a historical custody entry's notes in the DB
        # without recomputing the hash chain.
        ev = Evidence.query.filter_by(evidence_id=eid).first()
        first = list(ev.events)[0]
        first.notes = "BACKDATED / FORGED NOTE"
        db.session.commit()

        result = verify_chain(ev)
        assert result["chain_intact"] is False
        assert result["broken_links"]


if __name__ == "__main__":
    import tempfile, traceback
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for t in tests:
        with tempfile.TemporaryDirectory() as d:
            class P:  # minimal tmp_path stand-in
                def __truediv__(self, other):
                    return os.path.join(d, other)
            try:
                t(P())
                print(f"PASS  {t.__name__}")
                passed += 1
            except Exception:
                print(f"FAIL  {t.__name__}")
                traceback.print_exc()
    print(f"\n{passed}/{len(tests)} passed")
    sys.exit(0 if passed == len(tests) else 1)
