"""Tests for the myTeamspeak login helpers."""

from __future__ import annotations

import pytest

from util.myts import (
    LoginError,
    badge_path,
    has_text_formatting,
    hash_password,
    is_mistyped_setcreds,
    parse_response,
    pick_code,
    renewal_from,
    session_id,
    split_otp,
)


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


def test_missing_otp_is_told_apart_from_a_wrong_password() -> None:
    with pytest.raises(LoginError) as caught:
        session_id({"code": 401, "error": "ERROR_AUTH_REQUIRES_OTP"})
    assert caught.value.needs_otp
    assert not LoginError("ERROR_LOGIN_FAILED").needs_otp


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("THANKYOU25 123456", ("THANKYOU25", "123456")),
        ("THANKYOU25", ("THANKYOU25", None)),
        ("FIRST1 SECOND2", ("FIRST1 SECOND2", None)),
    ],
)
def test_split_otp(text: str, expected: tuple[str, str | None]) -> None:
    assert split_otp(text) == expected


def test_renewal_is_only_kept_for_2fa_accounts() -> None:
    info = {"otpRenewalToken": "t", "deviceId": 7, "other": 1}
    response = {"data": {"alternativeLoginInformation": info}}
    assert renewal_from(response) == {"otpRenewalToken": "t", "deviceId": 7}
    assert renewal_from({"data": {"alternativeLoginInformation": None}}) is None


def test_badge_path_uses_the_address_from_the_login() -> None:
    response = {"resources": {"redeem-badge": {"uri": "/v2/badge/{badgeCode}/redeem"}}}
    assert badge_path(response, "CODE1") == "/api/v2/badge/CODE1/redeem"
    assert badge_path({}, "CODE1") == "/api/badges/CODE1"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (".myst_setcreds a@b.de pw", True),
        (".myts_setcred a@b.de pw", True),
        (".MYTS_SETCREDS a@b.de pw", True),
        (".myts_setcreds a@b.de pw", False),
        (".redeem THANKYOU25 123456", False),
        ("myst_setcreds a@b.de pw", False),
        (".myst_setcreds", False),
    ],
)
def test_mistyped_setcreds(text: str, expected: bool) -> None:
    known = {"myts_setcreds", "mysts_setcreds", "redeem"}
    assert is_mistyped_setcreds(text, ".", known) is expected


def test_formatting_that_changes_the_password_is_noticed() -> None:
    bold = type("MessageEntityBold", (), {})()
    email = type("MessageEntityEmail", (), {})()
    assert has_text_formatting([email, bold])
    assert not has_text_formatting([email])
    assert not has_text_formatting(None)


def test_empty_success_answer_is_not_an_error() -> None:
    assert parse_response(204, b"") == {}
