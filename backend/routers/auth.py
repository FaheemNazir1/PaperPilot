import os
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, Optional

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.auth.firebase_auth import get_current_user
from backend.db.database import (
    get_user_email_by_username,
    is_username_available,
    set_user_profile_username,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,30}$")
_AUTH_RATE_LOCK = threading.Lock()
_AUTH_ATTEMPTS: Dict[str, Deque[float]] = defaultdict(deque)


def _resolve_web_api_key() -> Optional[str]:
    for name in ("FIREBASE_WEB_API_KEY", "VITE_FIREBASE_API_KEY"):
        val = (os.getenv(name) or "").strip().strip('"\'')
        if val and not val.startswith("<"):
            return val
    env_local = Path(__file__).resolve().parent.parent.parent / ".env.local"
    if env_local.is_file():
        content = env_local.read_text(encoding="utf-8")
        m = re.search(r"^\s*VITE_FIREBASE_API_KEY\s*=\s*[\"']?([^\s\"'#]+)[\"']?", content, re.MULTILINE)
        if m and not m.group(1).startswith("<"):
            return m.group(1).strip()
    return None


def _check_signin_rate_limit(client_key: str, limit: int = 15) -> None:
    now = time.monotonic()
    with _AUTH_RATE_LOCK:
        win = _AUTH_ATTEMPTS[client_key]
        while win and now - win[0] > 60:
            win.popleft()
        if len(win) >= limit:
            raise HTTPException(status_code=429, detail="Too many sign-in attempts. Please wait a minute and try again.")
        win.append(now)


class RegisterProfileRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    username: Optional[str] = Field(default=None, max_length=30)


class UsernameSignInRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=30)
    password: str = Field(..., min_length=1, max_length=256)


@router.get("/me", response_model=Dict[str, Any])
def get_authenticated_user(current_user: Dict[str, Any] = Depends(get_current_user)):
    """
    Returns the verified application user profile from the SQLite database.
    Authenticated via Bearer Firebase ID token.
    """
    return {
        "id": current_user["id"],
        "firebase_uid": current_user["firebase_uid"],
        "name": current_user["name"],
        "email": current_user["email"],
        "username": current_user.get("username") or "",
        "profile_picture": current_user.get("profile_picture", ""),
        "created_at": current_user.get("created_at"),
        "updated_at": current_user.get("updated_at"),
    }


@router.get("/username-available")
def check_username_availability(username: str = Query(..., min_length=1, max_length=30)):
    clean = username.strip()
    if not _USERNAME_RE.match(clean):
        return {
            "available": False,
            "valid": False,
            "message": "Username must be 3–30 characters (letters, numbers, dot, underscore, or hyphen).",
        }
    return {"available": is_username_available(clean), "valid": True}


@router.post("/register-profile", response_model=Dict[str, Any])
def register_user_profile(
    body: RegisterProfileRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Stores display name and optional unique username for the authenticated Firebase user."""
    username = (body.username or "").strip()
    if username and not _USERNAME_RE.match(username):
        raise HTTPException(
            status_code=422,
            detail="Username must be 3–30 characters using letters, numbers, '.', '_', or '-'.",
        )
    try:
        updated = set_user_profile_username(current_user["id"], body.name, username)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {
        "id": updated["id"],
        "firebase_uid": updated["firebase_uid"],
        "name": updated["name"],
        "email": updated["email"],
        "username": updated.get("username") or "",
        "profile_picture": updated.get("profile_picture", ""),
    }


@router.post("/username-signin")
def verify_username_credentials(body: UsernameSignInRequest, request: Request):
    """
    Server-validated username + password sign-in via Firebase Identity Toolkit.
    Never exposes user emails for unknown usernames or unverified passwords.
    """
    client_ip = request.client.host if request.client else "unknown"
    _check_signin_rate_limit(client_ip)

    username = body.username.strip()
    if not _USERNAME_RE.match(username):
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    api_key = _resolve_web_api_key()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Username sign-in requires Firebase Web API configuration on the server. Please use email or Google sign-in.",
        )

    email = get_user_email_by_username(username)
    if not email:
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    try:
        resp = requests.post(
            f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}",
            json={"email": email, "password": body.password, "returnSecureToken": False},
            timeout=10,
        )
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="Could not reach authentication service. Please try again.")

    if resp.status_code != 200:
        err_msg = ((resp.json().get("error") or {}).get("message") or "").upper() if resp.headers.get("content-type", "").startswith("application/json") else ""
        if "TOO_MANY_ATTEMPTS" in err_msg:
            raise HTTPException(status_code=429, detail="Too many failed login attempts. Please wait and try again.")
        if "USER_DISABLED" in err_msg:
            raise HTTPException(status_code=403, detail="This account has been disabled.")
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    verified_email = resp.json().get("email") or email
    return {"verified": True, "email": verified_email}
