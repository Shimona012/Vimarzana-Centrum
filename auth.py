"""
vimarzana_centrum / auth.py
============================
Firebase Authentication token verification.
firebase_admin is initialised in history.py during lifespan startup.
This module never initialises it — it only uses it after startup is complete.
"""

from fastapi import Request
from fastapi.responses import JSONResponse
import os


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


async def get_current_user(request: Request) -> dict:
    """
    Verify Firebase Auth token from Authorization: Bearer <token> header.
    Returns {uid, email, name} on success.
    Returns local-user dict if Firebase not ready (local dev without auth).
    Raises _401 exception on bad/missing token when Firebase IS ready.
    """
    if not _firebase_ready():
        return {"uid": "local-user", "email": "local@localhost", "name": "Local User"}

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise _401("Please sign in to continue.")

    token = auth_header[7:]
    try:
        from firebase_admin import auth as fb_auth
        decoded = fb_auth.verify_id_token(token)
        return {
            "uid":   decoded["uid"],
            "email": decoded.get("email", ""),
            "name":  decoded.get("name", decoded.get("email", "User")),
        }
    except Exception as e:
        print(f"[auth] Token verification failed: {e}")
        err = str(e).lower()
        if "expired" in err:
            raise _401("Session expired. Please sign in again.")
        if "revoked" in err:
            raise _401("Session revoked. Please sign in again.")
        if "project" in err or "audience" in err:
            raise _401(
                "Firebase project mismatch — web app and service account "
                "must be from the same Firebase project."
            )
        raise _401("Authentication failed. Please sign in again.")


def _401(msg: str):
    class _Resp(Exception):
        def __init__(self):
            self.response = JSONResponse(
                status_code=401, content={"error": msg}
            )
    return _Resp()
