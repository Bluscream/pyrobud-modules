"""myTeamspeak login helpers, free of Pyrobud imports so they can be tested alone."""

from __future__ import annotations

import base64
import difflib
import hashlib
import json
import re
from collections.abc import Container, Iterable, Mapping
from http import HTTPStatus
from urllib.parse import quote

OTP_REQUIRED = "ERROR_AUTH_REQUIRES_OTP"
SETCREDS_NAMES = ("mysts_setcreds", "myts_setcreds")
# Entities Telegram adds by itself or that leave the text as typed.
HARMLESS_ENTITIES = {
    f"MessageEntity{name}"
    for name in (
        "BankCard",
        "BotCommand",
        "Cashtag",
        "Code",
        "Email",
        "Hashtag",
        "Mention",
        "Phone",
        "Pre",
        "Url",
    )
}


class LoginError(ValueError):
    """The site rejected the login."""

    def __init__(self, reason: object) -> None:
        super().__init__(f"myTeamspeak login failed: `{reason}`")
        self.needs_otp = reason == OTP_REQUIRED


def has_text_formatting(entities: Iterable[object] | None) -> bool:
    """Tell whether Telegram removed characters such as ** to format the text."""
    return any(
        type(entity).__name__ not in HARMLESS_ENTITIES for entity in entities or ()
    )


def is_mistyped_setcreds(text: str, prefix: str, commands: Container[str]) -> bool:
    """Tell whether an unknown command was meant to be setcreds with credentials."""
    words = text.split()
    if len(words) < 3 or not words[0].startswith(prefix):
        return False
    name = words[0].removeprefix(prefix)
    return name not in commands and bool(
        difflib.get_close_matches(name.lower(), SETCREDS_NAMES, n=1, cutoff=0.75)
    )


def split_otp(text: str) -> tuple[str, str | None]:
    """Split "<code> <6 digits>" into the code and the 2FA code."""
    match = re.fullmatch(r"\s*(\S+)\s+([0-9]{6})\s*", text)
    return (match[1], match[2]) if match else (text, None)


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
    if status == HTTPStatus.NO_CONTENT:  # How the site confirms a redeemed badge.
        return {}
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ValueError(f"myTeamspeak sent an unexpected answer (HTTP {status}).")
    return data


def session_id(response: Mapping[str, object]) -> str:
    """Return the session of a login response, or raise LoginError with the reason."""
    data = response.get("data")
    session = data.get("sessionId") if isinstance(data, Mapping) else None
    if isinstance(session, str) and session:
        return session
    reason = response.get("error") or response.get("message") or "no session returned"
    raise LoginError(reason)


def renewal_from(response: Mapping[str, object]) -> dict[str, object] | None:
    """Return what replaces the 2FA code at the next login, if the account uses 2FA."""
    data = response.get("data")
    info = (
        data.get("alternativeLoginInformation") if isinstance(data, Mapping) else None
    )
    if not isinstance(info, Mapping) or not info.get("otpRenewalToken"):
        return None
    return {key: info.get(key) for key in ("otpRenewalToken", "deviceId")}


def badge_path(response: Mapping[str, object], code: str) -> str:
    """Return the redeem path a login response names, or the last known one."""
    resources = response.get("resources")
    link = resources.get("redeem-badge") if isinstance(resources, Mapping) else None
    uri = link.get("uri") if isinstance(link, Mapping) else None
    if not (isinstance(uri, str) and uri.startswith("/") and "{badgeCode}" in uri):
        uri = "/badges/{badgeCode}"
    return "/api" + uri.replace("{badgeCode}", quote(code, safe=""))
