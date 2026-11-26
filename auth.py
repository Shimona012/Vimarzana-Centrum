"""
vimarzana_centrum / auth.py
============================
Firebase Authentication token verification + isolated local session support.
firebase_admin is initialised in history.py during lifespan startup.
This module never initialises it — it only uses it after startup is complete.
"""

import hashlib
import os
import re
from urllib.parse import unquote
from fastapi import Request
from fastapi.responses import JSONResponse


_LOCAL_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_COOKIE_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _firebase_ready() -> bool:
    """Check at call-time (not import-time) whether Firebase Admin is ready."""
    creds_file    = os.getenv("FIREBASE_CREDENTIALS_JSON", "")
    creds_content = os.getenv("FIREBASE_CREDENTIALS_JSON_CONTENT", "")
    if not (creds_file or creds_content):
        return False
    try:
        import firebase_admin
        return bool(firebase_admin._apps)
    except ImportError:
        return False


def _require_firebase_auth() -> bool:
    return os.getenv("REQUIRE_FIREBASE_AUTH", "").strip().lower() in ("1", "true", "yes")


def _local_uid_from_session(session_token: str) -> str:
    """Derive a non-spoofable per-browser local UID from a client session token."""
    digest = hashlib.sha256(session_token.encode("utf-8")).hexdigest()[:24]
    return f"local-{digest}"


async def get_current_user(request: Request) -> dict:
    """
    Verify Firebase Auth token from Authorization: Bearer <token> header.
    Returns {uid, email, name} on success.
    When REQUIRE_FIREBASE_AUTH is not enabled, supports isolated Local Investigator
    sessions via HttpOnly cookie `vimarzana_sid` (preferred for browsers) or explicit
    `X-Local-Session` header (API clients), with X-Local-User used only as display label.
    """
    auth_header    = request.headers.get("Authorization", "").strip()
    local_header   = request.headers.get("X-Local-User", "").strip()
    session_header = request.headers.get("X-Local-Session", "").strip()
    raw_cookie     = request.cookies.get("vimarzana_sid", "") if hasattr(request, "cookies") else ""
    cookie_sid     = raw_cookie.strip() if isinstance(raw_cookie, str) else ""
    fb_ready       = _firebase_ready()
    strict_auth    = _require_firebase_auth()

    # Check if caller sent a real Firebase Bearer token (not empty/null/local-)
    has_real_bearer = (
        auth_header.startswith("Bearer ")
        and not auth_header.startswith("Bearer local-")
        and auth_header[7:].strip() not in ("", "null", "undefined")
    )

    if has_real_bearer:
        if not fb_ready:
            raise _401("Authentication service is not configured on this server.")
        token = auth_header[7:].strip()
        try:
            from firebase_admin import auth as fb_auth
            decoded = fb_auth.verify_id_token(token)
            return {
                "uid":   decoded["uid"],
                "email": decoded.get("email", ""),
                "name":  decoded.get("name", decoded.get("email", "User")),
            }
        except Exception as e:
            print(f"[auth] Token verification failed: {type(e).__name__}")
            err = str(e).lower()
            if "expired" in err:
                raise _401("Session expired. Please sign in again.")
            if "revoked" in err:
                raise _401("Session revoked. Please sign in again.")
            if "project" in err or "audience" in err:
                raise _401("Authentication configuration mismatch.")
            raise _401("Authentication failed. Please sign in again.")

    # Strict mode forbids anonymous/local fallback
    if strict_auth:
        raise _401("Authentication required. Please sign in.")

    # Local Investigator mode: prefer explicit X-Local-Session for API/CLI clients,
    # otherwise use cryptographically random HttpOnly cookie `vimarzana_sid`.
    session_token = ""
    if session_header and _LOCAL_SESSION_RE.match(session_header):
        session_token = session_header
    elif cookie_sid and _COOKIE_SESSION_RE.match(cookie_sid):
        session_token = cookie_sid

    if session_token:
        raw_name = ""
        if auth_header.startswith("Bearer local-"):
            raw_name = auth_header[13:]
        elif local_header:
            raw_name = local_header
        name = (unquote(raw_name).strip()[:60]) if raw_name else "Local Investigator"
        return {
            "uid":   _local_uid_from_session(session_token),
            "email": "local@localhost",
            "name":  name or "Local Investigator",
        }

    # If Firebase IS configured and caller provided neither a valid Firebase token nor a local session ID:
    if fb_ready:
        raise _401("Please sign in or provide a valid Local Investigator session.")

    # Offline/local-dev fallback when Firebase is NOT configured
    raw_name = ""
    if auth_header.startswith("Bearer local-"):
        raw_name = auth_header[13:]
    elif local_header:
        raw_name = local_header
    name = (unquote(raw_name).strip()[:60]) if raw_name else "Local Investigator"

    return {
        "uid":   "local-user",
        "email": "local@localhost",
        "name":  name or "Local Investigator",
    }


def _401(msg: str):
    class _Resp(Exception):
        def __init__(self):
            self.response = JSONResponse(
                status_code=401, content={"error": msg}
            )
    return _Resp()
