"""Integration check against a REAL PostgreSQL server (userspace, via pgserver).

Proves the production database path works end-to-end: schema creation on
Postgres, acquire/transfer/verify, and both tamper-detection mechanisms.
"""
import io
import os
import tempfile

import pgserver


class _Upload:
    def __init__(self, content, name):
        self._c = content
        self.filename = name
        self.mimetype = "application/octet-stream"
    def save(self, path):
        with open(path, "wb") as fh:
            fh.write(self._c)


def main():
    pgdata = tempfile.mkdtemp(prefix="pg_verify_")
    print(f"Starting real PostgreSQL in {pgdata} ...")
    server = pgserver.get_server(pgdata)
    try:
        uri = server.get_uri()
        print("Postgres URI:", uri)
        os.environ["DATABASE_URL"] = uri  # config normalizes -> postgresql+psycopg2

        # Import AFTER setting DATABASE_URL so config picks it up.
        from app import create_app
        from app.extensions import db
        from app.models import Evidence, verify_chain
        from app.services import acquire_evidence, transfer_custody, verify_evidence

        app = create_app()
        store = tempfile.mkdtemp(prefix="evstore_")

        ok = True
        with app.app_context():
            backend = app.config["DB_BACKEND"]
            print("Active DB backend:", backend)
            assert backend == "postgresql", "NOT running on postgres!"

            # Confirm tables really exist in Postgres.
            from sqlalchemy import inspect
            tables = sorted(inspect(db.engine).get_table_names())
            print("Tables created in Postgres:", tables)
            assert "evidence" in tables and "custody_event" in tables

            # 1. Acquire
            ev = acquire_evidence(
                file_storage=_Upload(b"real postgres evidence bytes", "exhibit.bin"),
                case_number="PG-CASE-1", description="postgres integration",
                officer="Det. Sarah Chen", store_dir=store,
            )
            print(f"[1] Acquired {ev.evidence_id}  sha256={ev.sha256[:16]}…  md5={ev.md5[:16]}…")
            assert len(ev.sha256) == 64 and len(ev.md5) == 32

            # 2. Transfer
            transfer_custody(ev, to_custodian="Forensics Lab", officer="Det. Sarah Chen")
            ev = Evidence.query.filter_by(evidence_id=ev.evidence_id).first()
            print(f"[2] Transferred -> custodian now '{ev.current_custodian}', chain len {ev.events.count()}")

            # 3. Verify intact
            r = verify_evidence(ev, officer="Det. Sarah Chen", record=True)
            print(f"[3] Verify intact -> overall_ok={r['overall_ok']} file_ok={r['file_integrity_ok']} chain_intact={r['chain']['chain_intact']}")
            assert r["overall_ok"] is True

            # 4. Tamper the FILE -> must be detected
            with open(ev.stored_path, "wb") as fh:
                fh.write(b"PLANTED EVIDENCE")
            r2 = verify_evidence(ev, officer="Auditor", record=False)
            print(f"[4] After file tamper -> overall_ok={r2['overall_ok']} file_ok={r2['file_integrity_ok']} (expect False/False)")
            assert r2["overall_ok"] is False and r2["file_integrity_ok"] is False

            # 5. Tamper the CHAIN in the DB directly -> must be detected
            first = list(ev.events)[0]
            db.session.execute(
                db.text("UPDATE custody_event SET notes='FORGED' WHERE id=:i"),
                {"i": first.id},
            )
            db.session.commit()
            db.session.expire_all()
            ev = Evidence.query.filter_by(evidence_id=ev.evidence_id).first()
            chain = verify_chain(ev)
            print(f"[5] After chain tamper -> chain_intact={chain['chain_intact']} broken_links={len(chain['broken_links'])} (expect False/>=1)")
            assert chain["chain_intact"] is False and chain["broken_links"]

            print("\nALL POSTGRES INTEGRATION CHECKS PASSED ✅")
        return 0 if ok else 1
    finally:
        print("Stopping PostgreSQL ...")
        server.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
