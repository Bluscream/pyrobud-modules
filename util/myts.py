"""myTeamspeak login helpers, free of Pyrobud imports so they can be tested alone."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Mapping


def pick_code(text: str) -> str:
    """Return the only badge code in the text, or raise ValueError with a reply."""
    # The boundaries keep a part of a longer or hyphenated word from being redeemed.
    found = re.finditer(r"(?<![\w-])[A-Z0-9]{5,30}(?![\w-])", text)
    codes = list(dict.fromkeys(match.group() for match in found))
    if not codes:
        raise ValueError("No badge code found.")
    if len(codes) > 1:
        commands = "\n".join(f"`.redeem {code}`" for code in codes)
        raise ValueError(f"Found too many possible codes:\n\n{commands}")
    return codes[0]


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


def parse_response(status: int, body: bytes) -> dict[str, object]:
    """Decode an API answer, or raise ValueError when it is not a JSON object."""
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ValueError(f"myTeamspeak sent an unexpected answer (HTTP {status}).")
    return data


def session_id(response: Mapping[str, object]) -> str:
    """Return the session of a login response, or raise ValueError with the reason."""
    data = response.get("data")
    session = data.get("sessionId") if isinstance(data, Mapping) else None
    if isinstance(session, str) and session:
        return session
    reason = response.get("error") or response.get("message") or "no session returned"
    raise ValueError(f"myTeamspeak login failed: `{reason}`")
