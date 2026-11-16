"""Authentication, role permissions, per-user rate limits and a small response cache for the API.

.NET analogy: JWT bearer authentication + [Authorize(Policy=...)] attributes + the ASP.NET rate-limiter
middleware + IMemoryCache. Everything is checked HERE, in the API; the UI only hides what a role cannot use.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from resolveops.config import get_settings
from resolveops.integrations.identity import hash_password, verify_password
from resolveops.observability.logging import get_logger, log_event

log = get_logger(__name__)
ISSUER = "resolveops"
ALGORITHM = "HS256"

# ----------------------------------------------------------------------------- roles and permissions
# One table decides who may do what (scope v2 §2.3). Projects are a second, independent check.
PERMISSIONS: dict[str, set[str]] = {
    "support_engineer": {"ask", "bugs.read"},
    "developer": {"ask", "bugs.read", "approvals.propose", "approvals.read_own"},
    "manager": {"ask", "bugs.read", "approvals.propose", "approvals.read_all", "approvals.decide", "report.read"},
}

# (username, display name, role, projects, settings attribute holding the password)
DEMO_USERS = [
    ("support.engineer", "Sam Support", "support_engineer", ["Alpha", "Beta"], "demo_password_support"),
    ("developer", "Dev Alpha", "developer", ["Alpha"], "demo_password_developer"),
    ("manager", "Maya Manager", "manager", ["Alpha", "Beta"], "demo_password_manager"),
]


@dataclass(frozen=True)
class Principal:
    username: str
    display_name: str
    role: str
    projects: tuple[str, ...]

    def can(self, permission: str) -> bool:
        return permission in PERMISSIONS.get(self.role, set())

    def can_see(self, project: str | None) -> bool:
        return project is not None and project in self.projects


def seed_demo_users(pool) -> list[str]:
    """Create/refresh the 3 demo users from AUTH_DEMO_PASSWORD_* (skips a user whose password is not set)."""
    auth = get_settings().auth
    seeded = []
    with pool.connection() as conn:
        for username, display, role, projects, attr in DEMO_USERS:
            pw = getattr(auth, attr).get_secret_value()
            if not pw:
                continue
            row = conn.execute("select password_hash from resolveops.users where username=%s", (username,)).fetchone()
            pw_hash = row["password_hash"] if row and verify_password(pw, row["password_hash"]) else hash_password(pw)
            conn.execute("""insert into resolveops.users (username, display_name, email, password_hash, roles, projects)
                            values (%s,%s,%s,%s,%s,%s)
                            on conflict (username) do update set display_name=excluded.display_name,
                              password_hash=excluded.password_hash, roles=excluded.roles,
                              projects=excluded.projects, active=true""",
                         (username, display, f"{username}@resolveops.example", pw_hash, [role], projects))
            seeded.append(username)
        conn.commit()
    return seeded


# ----------------------------------------------------------------------------- tokens
def _secret() -> str:
    secret = get_settings().auth.token_secret.get_secret_value()
    if len(secret) < 32:
        raise HTTPException(503, detail={"code": "NOT_CONFIGURED",
                                         "message": "AUTH_TOKEN_SECRET missing - run scripts/setup/init_local_secrets.py"})
    return secret


def issue_token(username: str, role: str, projects: list[str]) -> tuple[str, datetime]:
    exp = datetime.now(timezone.utc) + timedelta(minutes=get_settings().auth.token_ttl_minutes)
    token = jwt.encode({"iss": ISSUER, "sub": username, "role": role, "projects": projects,
                        "iat": datetime.now(timezone.utc), "exp": exp}, _secret(), algorithm=ALGORITHM)
    return token, exp


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(401, detail={"code": "UNAUTHORIZED", "message": message},
                         headers={"WWW-Authenticate": "Bearer"})


bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    if creds is None:
        raise _unauthorized("missing bearer token")
    try:
        claims = jwt.decode(creds.credentials, _secret(), algorithms=[ALGORITHM], issuer=ISSUER,
                            options={"require": ["exp", "sub", "iss"]})
    except jwt.ExpiredSignatureError:
        raise _unauthorized("session expired - log in again") from None
    except jwt.PyJWTError:
        raise _unauthorized("invalid token") from None
    # Re-read the user on every request: a deactivated user or a changed role takes effect immediately.
    from resolveops.integrations.factory import identity
    user = identity().get_user(claims["sub"])
    if user is None or not user.roles:
        raise _unauthorized("unknown or inactive user")
    return Principal(user.username, user.display_name, user.roles[0], tuple(user.projects))


def require(permission: str):
    """Dependency factory: 403 unless the caller's role has `permission`."""
    def dep(user: Principal = Depends(current_user)) -> Principal:
        if not user.can(permission):
            log_event(log, "forbidden", username=user.username, role=user.role, permission=permission)
            raise HTTPException(403, detail={"code": "FORBIDDEN",
                                             "message": f"role '{user.role}' may not perform '{permission}'"})
        return user
    return dep


def require_project(user: Principal, project: str | None) -> None:
    if not user.can_see(project):
        raise HTTPException(403, detail={"code": "FORBIDDEN", "message": f"not authorised for project {project}"})


# ----------------------------------------------------------------------------- rate limit + cache
class RateLimiter:
    """Sliding one-minute window per key (in memory: one API process; Redis would be used for several)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, per_minute: int) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= per_minute:
                retry = max(1, int(60 - (now - q[0])) + 1)
                raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": f"limit {per_minute}/min"},
                                    headers={"Retry-After": str(retry)})
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class TTLCache:
    def __init__(self, max_items: int = 256) -> None:
        self._data: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()
        self.max_items = max_items

    @staticmethod
    def key(*parts) -> str:
        return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()

    def get(self, key: str):
        with self._lock:
            hit = self._data.get(key)
            if hit and hit[0] > time.monotonic():
                return hit[1]
            self._data.pop(key, None)
            return None

    def put(self, key: str, value, ttl: float) -> None:
        with self._lock:
            if len(self._data) >= self.max_items:
                self._data.pop(min(self._data, key=lambda k: self._data[k][0]))
            self._data[key] = (time.monotonic() + ttl, value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


limiter = RateLimiter()
cache = TTLCache()


def rate_limited(bucket: str):
    """Dependency factory: per-user limit for one bucket ('ask' uses API_ASK_PER_MINUTE)."""
    def dep(request: Request, user: Principal = Depends(current_user)) -> Principal:
        api = get_settings().api
        limiter.check(f"{bucket}:{user.username}", api.ask_per_minute if bucket == "ask" else api.requests_per_minute)
        return user
    return dep
