"""Minimal API-key authentication for the REST API.

Each request to a protected endpoint must send a valid key via the
``X-API-Key`` header (or ``Authorization: Bearer <key>``). The key maps to the
officer's name, which is recorded as the ``actor`` on custody events so the log
always attributes actions to an authenticated identity.
"""
from functools import wraps

from flask import current_app, g, jsonify, request


def _extract_key():
    key = request.headers.get("X-API-Key")
    if key:
        return key.strip()
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def current_officer():
    """Return the authenticated officer name, or None."""
    return getattr(g, "officer", None)


def require_api_key(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        key = _extract_key()
        api_keys = current_app.config["API_KEYS"]
        if not key or key not in api_keys:
            return jsonify(error="unauthorized", detail="valid X-API-Key required"), 401
        g.officer = api_keys[key]
        g.api_key = key
        return fn(*args, **kwargs)

    return wrapper
