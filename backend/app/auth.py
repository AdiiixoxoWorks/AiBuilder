"""Local pairing, session cookies, CSRF and origin checks."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, Request, Response

from .db import Database
from .util import new_id, now_iso

SESSION_COOKIE = "mcb_session"
CSRF_HEADER = "X-MCB-CSRF"
PAIRING_FILE = "pairing_code.txt"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class RateLimiter:
    """Small in-memory sliding-window limiter for sensitive endpoints."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= now - window_seconds:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True


@dataclass
class AuthContext:
    session_id: str
    csrf_token: str
    device_name: str


class AuthManager:
    def __init__(
        self,
        db: Database,
        *,
        data_dir,
        allowed_origins: list[str],
        pairing_code: str | None = None,
        session_ttl_hours: int = 24,
    ):
        self.db = db
        self.data_dir = data_dir
        self.allowed_origins = {o.rstrip("/") for o in allowed_origins}
        self.session_ttl = timedelta(hours=session_ttl_hours)
        self.limiter = RateLimiter()
        self.pairing_code = pairing_code or self._new_pairing_code()
        self.pairing_path = data_dir / PAIRING_FILE
        try:
            self.pairing_path.write_text(self.pairing_code + "\n", encoding="utf-8")
            self.pairing_path.chmod(0o600)
        except OSError:
            pass
        self.db.delete_expired_sessions(now_iso())

    @staticmethod
    def _new_pairing_code() -> str:
        # 8 characters, unambiguous alphabet, about 40 bits of entropy. Short TTL + rate limit.
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        raw = "".join(secrets.choice(alphabet) for _ in range(8))
        return raw[:4] + "-" + raw[4:]

    def normalize_code(self, code: str) -> str:
        return code.strip().upper().replace(" ", "")

    def check_pairing_code(self, code: str) -> bool:
        return hmac.compare_digest(self.normalize_code(code), self.normalize_code(self.pairing_code))

    def origin_allowed(self, origin: str | None) -> bool:
        if not origin:
            # Non-browser tools may omit Origin. Browser mutations are protected by CSRF tokens.
            return True
        return origin.rstrip("/") in self.allowed_origins

    def enforce_origin(self, request: Request) -> None:
        origin = request.headers.get("origin")
        if origin is not None and not self.origin_allowed(origin):
            raise HTTPException(status_code=403, detail="Origin is not allowed")
        if origin is None:
            referer = request.headers.get("referer")
            if referer:
                from urllib.parse import urlparse

                parsed = urlparse(referer)
                ref_origin = f"{parsed.scheme}://{parsed.netloc}"
                if not self.origin_allowed(ref_origin):
                    raise HTTPException(status_code=403, detail="Referer origin is not allowed")

    def pair(self, code: str, device_name: str, client_key: str) -> tuple[str, AuthContext]:
        if not self.limiter.check(f"pair:{client_key}", limit=5, window_seconds=300):
            raise HTTPException(status_code=429, detail="Too many pairing attempts. Wait five minutes.")
        if not self.check_pairing_code(code):
            raise HTTPException(status_code=401, detail="Pairing code is not correct")
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        session_id = new_id("ses")
        now = datetime.now(timezone.utc)
        self.db.create_session(
            {
                "id": session_id,
                "token_hash": _hash_token(token),
                "csrf_token": csrf,
                "device_name": device_name,
                "created_at": now.isoformat(timespec="milliseconds"),
                "last_seen": now.isoformat(timespec="milliseconds"),
                "expires_at": (now + self.session_ttl).isoformat(timespec="milliseconds"),
            }
        )
        # Pairing code is single-use for this local setup; generate a fresh one for future devices.
        self.rotate_pairing_code()
        return token, AuthContext(session_id=session_id, csrf_token=csrf, device_name=device_name)

    def rotate_pairing_code(self) -> str:
        self.pairing_code = self._new_pairing_code()
        try:
            self.pairing_path.write_text(self.pairing_code + "\n", encoding="utf-8")
            self.pairing_path.chmod(0o600)
        except OSError:
            pass
        return self.pairing_code

    def authenticate(self, token: str | None) -> AuthContext | None:
        if not token:
            return None
        row = self.db.find_session_by_hash(_hash_token(token))
        if not row:
            return None
        try:
            expires = datetime.fromisoformat(row["expires_at"])
        except ValueError:
            return None
        if expires < datetime.now(timezone.utc):
            self.db.delete_session(row["id"])
            return None
        self.db.touch_session(row["id"])
        return AuthContext(session_id=row["id"], csrf_token=row["csrf_token"], device_name=row["device_name"])

    def context_from_request(self, request: Request, *, require_csrf: bool) -> AuthContext:
        self.enforce_origin(request)
        ctx = self.authenticate(request.cookies.get(SESSION_COOKIE))
        if ctx is None:
            raise HTTPException(status_code=401, detail="Not paired. Enter the pairing code from the controller.")
        if require_csrf:
            supplied = request.headers.get(CSRF_HEADER, "")
            if not supplied or not hmac.compare_digest(supplied, ctx.csrf_token):
                raise HTTPException(status_code=403, detail="Missing or invalid CSRF token")
        return ctx

    def set_session_cookie(self, response: Response, token: str) -> None:
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            httponly=True,
            samesite="strict",
            secure=False,  # localhost HTTP; never expose this server beyond loopback
            path="/",
            max_age=int(self.session_ttl.total_seconds()),
        )

    def revoke(self, ctx: AuthContext) -> None:
        self.db.delete_session(ctx.session_id)


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"
