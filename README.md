# Digital Evidence Chain-of-Custody System

A secure system to **log the acquisition, transfer, and verification of digital
evidence** with cryptographic, tamper-evident custody tracking — the digital
equivalent of the paper "chain-of-custody form" used in forensics, but one that
can *prove* it was never altered.

**Tech stack:** Python · Flask · PostgreSQL (SQLAlchemy, with a zero-setup SQLite
fallback) · SHA256/MD5 file hashing · a built-in SHA256 **hash-chain ledger**
(a private "blockchain", designed to swap in Hyperledger Fabric later).

---

## Table of contents
1. [What problem it solves](#1-what-problem-it-solves)
2. [How it works (the concepts)](#2-how-it-works-the-concepts)
3. [How tamper-proofing works](#3-how-tamper-proofing-works)
4. [Installation](#4-installation)
5. [How you'll use it — web dashboard](#5-how-youll-use-it--web-dashboard)
6. [How you'll use it — REST API](#6-how-youll-use-it--rest-api)
7. [A full real-world walkthrough](#7-a-full-real-world-walkthrough)
8. [Running on PostgreSQL](#8-running-on-postgresql)
9. [Tests & verification](#9-tests--verification)
10. [Project layout](#10-project-layout)
11. [Security notes & limitations](#11-security-notes--limitations)

---

## 1. What problem it solves

When digital evidence (a disk image, a phone export, a log file) is seized, the
court needs to trust two things:

1. **The file was never modified** after it was collected.
2. **Every person who handled it is recorded**, in order, with no gaps and no
   secret edits to that record.

This tool guarantees both. When evidence is acquired it is fingerprinted with
SHA256 + MD5; every hand-off, access, note, and check is written to an
**append-only, cryptographically chained custody log**. At any moment anyone can
press **Verify** and the system will re-prove the file is byte-for-byte
unchanged *and* that nobody has tampered with the custody history itself.

---

## 2. How it works (the concepts)

There are two core records:

### Evidence
One row per item of digital evidence. Created at "acquisition" time. Holds the
identity and the integrity fingerprint:

| Field | Meaning |
|---|---|
| `evidence_id` | Human-readable id, e.g. `EVD-2026-000001` |
| `case_number` | The case it belongs to |
| `sha256`, `md5` | Fingerprints computed from the file at acquisition |
| `filename`, `size_bytes`, `content_type` | Original file metadata |
| `stored_path` | Where the file is held on disk (named by its SHA256) |
| `acquired_by`, `current_custodian` | Who collected it / who holds it now |
| `status` | `ACTIVE`, `RELEASED`, or `DESTROYED` |

The uploaded file is stored under `evidence_store/<sha256>` — the storage name
*is* the fingerprint, so the bytes on disk are bound to their hash.

### Custody event (the ledger)
Every action becomes one immutable entry in that evidence item's custody log.
Event types:

| Event | When it's written |
|---|---|
| `ACQUIRE` | The item is first logged into the system (genesis entry) |
| `TRANSFER` | Custody passes from one custodian to another |
| `ACCESS` | The file is downloaded / read |
| `NOTE` | An officer records an observation |
| `VERIFY` | An integrity check is run (records the outcome) |
| `RELEASE` | The item leaves active custody (closes the chain) |

Each entry records **who** (`actor`, an authenticated officer), **what**,
**from → to** custodian, free-text **notes**, and a **timestamp** — and is
linked to the previous entry by a hash (next section).

### The lifecycle

```
 ACQUIRE ──▶ TRANSFER ──▶ ACCESS / NOTE / VERIFY (any number, any order) ──▶ RELEASE
   │                                                                            │
 file hashed,                                                          chain closed to
 chain genesis                                                         new transfers
```

---

## 3. How tamper-proofing works

Two independent checks run on every **Verify**:

### (a) File integrity
The stored bytes are streamed and re-hashed with SHA256, then compared to the
value recorded at acquisition. If even one byte changed, the hashes differ and
verification fails.

### (b) Custody-chain integrity (the "blockchain" part)
Every custody entry stores a hash of itself **plus the previous entry's hash**:

```
entry_hash = SHA256( canonical_json(entry_fields)  ‖  prev_hash )
```

- The first (genesis) entry uses `prev_hash = 0000…0` (64 zeros).
- Every later entry chains onto the prior entry's `entry_hash`.

```
 ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
 │ ACQUIRE     │     │ TRANSFER    │     │ VERIFY      │
 │ prev=000…0  │ ──▶ │ prev=h0     │ ──▶ │ prev=h1     │
 │ hash=h0     │     │ hash=h1     │     │ hash=h2     │
 └─────────────┘     └─────────────┘     └─────────────┘
```

Because each link depends on all history before it, **editing, reordering, or
deleting any past entry changes its hash and breaks every hash after it** — and
`Verify` reports exactly which entry first broke. You cannot quietly rewrite the
custody record, even with direct database access. (On PostgreSQL a database
trigger additionally blocks `UPDATE`/`DELETE` on the log — see `schema.sql`.)

> This *is* a private, append-only blockchain. The `entry_hash` values are the
> natural anchor points to publish to **Hyperledger Fabric** if you later want a
> distributed ledger — no change to the logic above.

---

## 4. Installation

```bash
# 1. create an isolated environment
python3 -m venv .venv
source .venv/bin/activate

# 2. install dependencies
pip install -r requirements.txt

# 3. (optional) configuration — sensible defaults work without this
cp .env.example .env

# 4. (optional) load demo data so the dashboard isn't empty
python seed.py

# 5. start it
python run.py
```

Then open **http://127.0.0.1:5000**.

> **No database to install.** With no `DATABASE_URL` set, the app uses a local
> SQLite file (`instance/evidence_coc.sqlite3`) so it runs anywhere. To use the
> production database (PostgreSQL) set `DATABASE_URL` — see §8. The
> `/api/v1/health` endpoint always reports which backend is live.

---

## 5. How you'll use it — web dashboard

The dashboard is the everyday interface for officers.

1. **Sign in.** Open the app → you're sent to the sign-in page. Enter your API
   key. Demo keys: `devkey-001` (Det. Sarah Chen) or `devkey-002` (Officer Raj
   Patel). Your key maps to your name, which is stamped on every action you take.

2. **Acquire evidence.** On the home page, use the *Acquire New Evidence* form:
   choose the file, enter a case number, an optional description, and an optional
   initial custodian (defaults to you). On submit the file is hashed and you get
   a new `EVD-…` id with the ACQUIRE entry already in its log.

3. **Open an item.** Click any row in the Evidence Register to see its full
   detail: metadata, SHA256/MD5, current custodian, and the complete custody log.

4. **Act on it** (from the detail page, while status is `ACTIVE`):
   - **Transfer custody** — hand it to another custodian (e.g. "Forensics Lab").
   - **Add note** — record an observation into the log.
   - **Download** — retrieve the file (this is logged as an ACCESS event).
   - **Release** — close the item out of active custody.

5. **Verify integrity** — press the **Verify integrity** button any time. You get
   a clear ✅/⛔ panel showing whether the file hash still matches and whether the
   custody chain is intact, and the check itself is recorded in the log.

6. **Filter** the register by case number from the home page.

---

## 6. How you'll use it — REST API

For automation, integrations, or scripting. Base path: `/api/v1`. Every write
endpoint needs the header `X-API-Key: <key>` (or `Authorization: Bearer <key>`);
the key identifies the officer recorded as the actor.

| Method & path | Purpose |
|---|---|
| `GET  /health` | Liveness + active DB backend |
| `POST /evidence` | Acquire evidence — multipart: `file`, `case_number`, `description`, `custodian` |
| `GET  /evidence` | List evidence (optional `?case_number=`) |
| `GET  /evidence/<id>` | Evidence detail + full custody log |
| `GET  /evidence/<id>/download` | Download the file (logs an ACCESS event) |
| `POST /evidence/<id>/transfer` | Transfer custody — JSON: `to_custodian`, `notes` |
| `POST /evidence/<id>/note` | Append a note — JSON: `notes` |
| `POST /evidence/<id>/release` | Release from active custody |
| `POST /evidence/<id>/verify` | Re-hash file + validate chain → returns `overall_ok` |
| `GET  /evidence/<id>/custody-log` | The hash-chained ledger |

`<id>` accepts either the `EVD-…` id or the internal UUID. A `verify` that fails
returns HTTP `409` with the details so monitoring tools can alert on it.

---

## 7. A full real-world walkthrough

Scenario: a detective seizes a laptop, hands the disk image to the lab, the lab
verifies it, and later someone tampers with the file — and the system catches it.

```bash
# start the server first (python run.py), then:
KEY=devkey-001
BASE=http://127.0.0.1:5000/api/v1

# 1) Acquire the disk image — it gets hashed and an EVD id
echo "disk image bytes" > image.dd
RESP=$(curl -s -X POST $BASE/evidence -H "X-API-Key: $KEY" \
  -F "file=@image.dd" \
  -F "case_number=CASE-2026-014" \
  -F "description=Seized laptop disk image, Exhibit A")
EID=$(echo "$RESP" | jq -r .evidence_id)
echo "Acquired $EID"

# 2) Transfer custody to the forensics lab
curl -s -X POST $BASE/evidence/$EID/transfer -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"to_custodian":"Forensics Lab — A. Gomez","notes":"hand-off for analysis"}'

# 3) Verify — everything intact (overall_ok = true)
curl -s -X POST $BASE/evidence/$EID/verify -H "X-API-Key: $KEY" | jq .overall_ok

# 4) Someone tampers with the stored file...
#    (find it under evidence_store/<sha256> and alter it)
# 5) Verify again — now overall_ok = false, file_integrity_ok = false
curl -s -X POST $BASE/evidence/$EID/verify -H "X-API-Key: $KEY" | jq '{overall_ok, file_integrity_ok}'

# 6) Read the whole tamper-evident custody log
curl -s $BASE/evidence/$EID/custody-log -H "X-API-Key: $KEY" | jq .
```

A ready-made version of this is in **`demo_api.sh`** — just run `./demo_api.sh`
against a running server.

---

## 8. Running on PostgreSQL

PostgreSQL is the production database. Two ways to point the app at it:

**Option A — Docker (recommended):**
```bash
docker compose up -d        # starts postgres:16, applies schema.sql + the append-only trigger
export DATABASE_URL=postgresql+psycopg2://coc:coc@localhost:5432/evidence_coc
python run.py
```

**Option B — an existing Postgres server:** set `DATABASE_URL` to its connection
string (the `postgres://`, `postgresql://`, and `postgresql+psycopg2://` forms
are all accepted) and start the app; tables are created automatically.

Confirm the backend:
```bash
curl -s http://127.0.0.1:5000/api/v1/health
# {"db_backend":"postgresql","status":"ok"}
```

The PostgreSQL path has been verified end-to-end (schema creation,
acquire/transfer/verify, and both tamper-detection mechanisms) — see
`verify_postgres.py`, which spins up a real Postgres and runs the full flow.

---

## 9. Tests & verification

```bash
# integrity unit tests (no pytest needed)
python tests/test_coc.py
#   PASS test_acquire_creates_hashes_and_genesis
#   PASS test_transfer_extends_chain
#   PASS test_file_tamper_is_detected
#   PASS test_chain_tamper_is_detected

# full end-to-end check against a REAL PostgreSQL server
python verify_postgres.py
```

The suite covers digest generation, chain genesis/linkage, custody transfer, and
— most importantly — **detection of both file tampering and custody-log
tampering**.

---

## 10. Project layout

```
app/
  __init__.py        Flask application factory
  config.py          Config + PostgreSQL/SQLite selection
  crypto.py          SHA256/MD5 hashing + hash-chain primitives
  models.py          Evidence + CustodyEvent + chain helpers
  services.py        acquire / transfer / verify / release business logic
  auth.py            API-key authentication
  blueprints/
    api.py           JSON REST API
    web.py           Browser dashboard
  templates/  static/  HTML + CSS
schema.sql           Canonical PostgreSQL schema (+ append-only trigger)
docker-compose.yml   PostgreSQL service
tests/test_coc.py    Integrity test suite
verify_postgres.py   End-to-end check against a real Postgres
seed.py  demo_api.sh  run.py
```

---

## 11. Security notes & limitations

- **Authentication is API-key based and intentionally simple.** The demo keys
  (`devkey-001/002`) and seeded data are for evaluation; in production set real
  keys via the `API_KEYS` env var and run on a fresh database. Put the app behind
  HTTPS and a real secret (`SECRET_KEY`).
- **The hash chain proves *internal* consistency.** It detects any tampering with
  the stored file or the recorded log. For protection against an attacker who can
  rewrite the *entire* chain from genesis, anchor the latest `entry_hash`
  externally — e.g. periodically to Hyperledger Fabric (the documented optional
  extension) or a public timestamping service.
- **Hyperledger Fabric itself is not bundled.** The spec lists it as *optional*;
  tamper-proofing is delivered by the built-in hash-chain ledger, which is
  designed so the `entry_hash` values can be anchored on Fabric without changing
  any application logic.
