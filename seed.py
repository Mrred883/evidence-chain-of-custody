"""Seed the database with a small demo case so the UI/API has data to show.

    python seed.py
"""
import io
import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app
from app.services import acquire_evidence, transfer_custody, add_note, verify_evidence


class _Upload:
    def __init__(self, content, name, mimetype="application/octet-stream"):
        self._content = content
        self.filename = name
        self.mimetype = mimetype

    def save(self, path):
        with open(path, "wb") as fh:
            fh.write(self._content)


def main():
    app = create_app()
    store = app.config["EVIDENCE_STORE"]
    with app.app_context():
        ev = acquire_evidence(
            file_storage=_Upload(b"\x00DISKIMAGE\x00" + os.urandom(2048),
                                 "suspect_laptop.dd"),
            case_number="CASE-2026-014",
            description="Full disk image of seized laptop, Exhibit A",
            officer="Det. Sarah Chen",
            store_dir=store,
        )
        transfer_custody(ev, to_custodian="Forensics Lab — A. Gomez",
                         officer="Det. Sarah Chen",
                         notes="Hand-off for analysis")
        add_note(ev, officer="Forensics Lab — A. Gomez",
                 notes="Imaged with write-blocker; working copy created")
        verify_evidence(ev, officer="Forensics Lab — A. Gomez")

        ev2 = acquire_evidence(
            file_storage=_Upload(b"chat export json...", "whatsapp_export.json",
                                 "application/json"),
            case_number="CASE-2026-014",
            description="WhatsApp chat export, Exhibit B",
            officer="Officer Raj Patel",
            store_dir=store,
        )
        print(f"Seeded: {ev.evidence_id}, {ev2.evidence_id}")
        print("Sign in to the dashboard with key 'devkey-001' or 'devkey-002'.")


if __name__ == "__main__":
    main()
