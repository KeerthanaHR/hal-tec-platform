"""Password hashing and signed session cookie utilities (offline, stdlib-only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from typing import Any

from app.config import HOSTED_PROTOTYPE

configured_secret = os.environ.get("HAL_TEC_SECRET_KEY")
if HOSTED_PROTOTYPE and not configured_secret:
    raise RuntimeError("Set HAL_TEC_SECRET_KEY for the hosted prototype")
SECRET_KEY = (configured_secret or "hal-tec-local-lan-secret-key-change-in-prod").encode("utf-8")
SESSION_COOKIE_NAME = "hal_tec_session"


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, expected_hex = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def create_session_token(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(SECRET_KEY, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: str) -> dict[str, Any] | None:
    try:
        b64, sig = token.rsplit(".", 1)
        expected_sig = hmac.new(SECRET_KEY, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        raw = base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict) or not data.get("id") or not data.get("role"):
            return None
        return data
    except Exception:
        return None
