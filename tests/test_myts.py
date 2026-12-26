"""Tests for the myTeamspeak login helpers."""

from __future__ import annotations

import pytest

from util.myts import hash_password, parse_response, pick_code, session_id


def test_pick_code_finds_the_only_code_even_if_repeated() -> None:
    assert pick_code("use THANKYOU25 now: THANKYOU25") == "THANKYOU25"


def test_pick_code_lists_every_candidate() -> None:
    with pytest.raises(ValueError, match=r"(?s)redeem FIRST1.*redeem SECOND2"):
        pick_code("FIRST1 or SECOND2")


@pytest.mark.parametrize("text", ["q.q", "TS-BADGE-2026", "A" * 35])
def test_pick_code_never_picks_part_of_a_word(text: str) -> None:
    with pytest.raises(ValueError, match="No badge code"):
        pick_code(text)


@pytest.mark.parametrize("body", [b"", b"<html>blocked</html>", b"[]", b"\xff"])
def test_answers_that_are_not_json_objects_name_the_status(body: bytes) -> None:
    with pytest.raises(ValueError, match="HTTP 503"):
        parse_response(503, body)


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
