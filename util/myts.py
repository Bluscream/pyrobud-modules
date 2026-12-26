"""myTeamspeak login helpers, free of Pyrobud imports so they can be tested alone."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping


def hash_password(email: str, password: str) -> str:
    """Hash a password the way myteamspeak.com does in the browser before login.

    The API only accepts this hash. A plain password gets ERROR_LOGIN_FAILED, the same
    answer as a wrong one.
    """
    salt = f"{email.lower()}ts3Login{password}"
    digest = hashlib.pbkdf2_hmac(
        "sha512", password.encode(), salt.encode(), 10_000, dklen=48
    )
    return base64.b64encode(digest).decode("ascii")


def session_id(response: Mapping[str, object]) -> str:
    """Return the session of a login response, or raise ValueError with the reason."""
    data = response.get("data")
    session = data.get("sessionId") if isinstance(data, Mapping) else None
    if isinstance(session, str) and session:
        return session
    reason = response.get("error") or response.get("message") or "no session returned"
    raise ValueError(f"myTeamspeak login failed: `{reason}`")
