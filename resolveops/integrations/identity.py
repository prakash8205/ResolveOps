"""IdentityProvider implementations.

local : username + bcrypt password in resolveops.users (demo users seeded in Phase 5)
entra : stub - Microsoft Entra ID (OIDC authorization-code flow via MSAL). App registration settings
        are documented in docs/SWITCH_TO_REAL_SYSTEMS.md; roles come from app roles in the ID token
        and projects from group membership.
"""
from __future__ import annotations

import bcrypt

from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.integrations.base import AuthenticatedUser

# bcrypt of a random string: used so unknown users take the same time as wrong passwords
_DUMMY_HASH = bcrypt.hashpw(b"timing-equaliser", bcrypt.gensalt(rounds=12))


def hash_password(password: str) -> str:
    if len(password.encode()) > 72:
        raise ValueError("bcrypt only uses the first 72 bytes; use a shorter password")
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], password_hash.encode())
    except ValueError:
        return False


class LocalIdentityProvider:
    def __init__(self, pool) -> None:
        self.pool = pool

    def _row(self, username: str):
        with self.pool.connection() as conn:
            return conn.execute("select * from resolveops.users where username=%s and active", (username,)).fetchone()

    @staticmethod
    def _to_user(row) -> AuthenticatedUser:
        return AuthenticatedUser(username=row["username"], display_name=row["display_name"],
                                 roles=list(row["roles"]), projects=list(row["projects"]), email=row["email"])

    def authenticate(self, username: str, password: str) -> AuthenticatedUser | None:
        row = self._row(username)
        if not row:
            verify_password(password, _DUMMY_HASH.decode())
            return None
        return self._to_user(row) if verify_password(password, row["password_hash"]) else None

    def get_user(self, username: str) -> AuthenticatedUser | None:
        row = self._row(username)
        return self._to_user(row) if row else None


class EntraIdentityProvider:
    """Stub: implement with msal.ConfidentialClientApplication (auth-code flow) when AUTH_MODE=entra."""

    def __init__(self, *_args, **_kwargs) -> None:
        raise ResolveOpsError("AUTH_MODE=entra is not implemented yet - see docs/SWITCH_TO_REAL_SYSTEMS.md",
                              code=ErrorCode.NOT_CONFIGURED)
