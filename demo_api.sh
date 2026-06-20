#!/usr/bin/env bash
# End-to-end REST API walkthrough against a running server (python run.py).
# Usage:  ./demo_api.sh   (requires curl; jq optional for pretty output)
set -euo pipefail

BASE="${BASE:-http://127.0.0.1:5000/api/v1}"
KEY="${KEY:-devkey-001}"
pp() { if command -v jq >/dev/null; then jq .; else cat; fi; }

echo "== health =="
curl -s "$BASE/health" | pp

echo "== make a sample evidence file =="
TMP="$(mktemp)"; echo "top-secret evidence payload $(date)" > "$TMP"

echo "== acquire evidence =="
RESP="$(curl -s -X POST "$BASE/evidence" -H "X-API-Key: $KEY" \
  -F "file=@$TMP;filename=note.txt" \
  -F "case_number=CASE-2026-099" \
  -F "description=Demo exhibit")"
echo "$RESP" | pp
EID="$(echo "$RESP" | (command -v jq >/dev/null && jq -r .evidence_id || sed -n 's/.*"evidence_id":"\([^"]*\)".*/\1/p'))"
echo "evidence_id = $EID"

echo "== transfer custody =="
curl -s -X POST "$BASE/evidence/$EID/transfer" -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"to_custodian":"Forensics Lab","notes":"for analysis"}' | pp

echo "== verify integrity (should be intact) =="
curl -s -X POST "$BASE/evidence/$EID/verify" -H "X-API-Key: $KEY" | pp

echo "== custody log =="
curl -s "$BASE/evidence/$EID/custody-log" -H "X-API-Key: $KEY" | pp

rm -f "$TMP"
