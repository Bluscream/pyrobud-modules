"""Tests for the myTeamspeak login helpers."""

from __future__ import annotations

import pytest

from util.myts import hash_password, session_id


@pytest.mark.parametrize(
    ("email", "password", "expected"),
    [
        # Reference values produced by myteamspeak.com's own hashedPassword().
        (
            "User@Example.com",
            "Tr0ub4dor&3",
            "4JuW8MSLSW27//wOrTjzbDwO9ztnb49ATco6fqMEa9s6FfQsjxZmUNRP+nRdW95E",
        ),
        (
            "a@b.de",
            "pässwörd",
            "2aWaaDGenfvShWeaoTs0208cqXRwlJbEn9NRSsXu7qVepUAkYTRKxHLqa4CGxYqa",
        ),
    ],
)
def test_hash_matches_the_website(email: str, password: str, expected: str) -> None:
    assert hash_password(email, password) == expected


def test_session_id_is_read_from_a_successful_login() -> None:
    assert session_id({"code": 200, "data": {"sessionId": "abc"}}) == "abc"


def test_rejected_login_names_the_reason() -> None:
    response = {"code": 401, "error": "ERROR_LOGIN_FAILED", "message": ""}
    with pytest.raises(ValueError, match="ERROR_LOGIN_FAILED"):
        session_id(response)
