import pytest
from anpr_core.controller import ControllerLink, ControllerSave, view_of
from anpr_core.edge import Verification, VerificationStatus, confirms_digits
from pydantic import ValidationError


def _save(**changes: object) -> ControllerSave:
    values: dict[str, object] = {
        "enabled": True,
        "url": "http://172.19.22.11:8080",
        "side": "LEFT",
    }
    return ControllerSave.model_validate({**values, **changes})


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("172.19.22.11:8080", "http://172.19.22.11:8080"),
        ("  http://172.19.22.11:8080/ ", "http://172.19.22.11:8080"),
        ("https://controller.local", "https://controller.local"),
    ],
)
def test_the_address_gets_a_scheme_and_loses_the_trailing_slash(typed: str, kept: str) -> None:
    assert _save(url=typed).url == kept


@pytest.mark.parametrize("url", ["http://172.19.22.11:8080/api/v1", "http://", "ftp://host", ""])
def test_an_address_with_a_path_or_no_host_is_refused(url: str) -> None:
    with pytest.raises(ValidationError):
        _save(url=url)


def test_a_blank_token_means_keep_the_saved_one_and_a_pasted_one_loses_its_newline() -> None:
    assert _save(token="  ").token is None
    assert _save(token="abc\n").token == "abc"
    assert _save().token is None


def test_only_left_and_right_are_sides() -> None:
    with pytest.raises(ValidationError):
        _save(side="CENTRE")


def test_what_the_dashboard_sees_never_holds_the_token() -> None:
    link = ControllerLink(enabled=True, url="http://h:8080", token="s3cret-token", side="RIGHT")
    view = view_of(link)
    assert view is not None
    assert "s3cret-token" not in view.model_dump_json()
    assert (view.enabled, view.url, view.side) == (True, "http://h:8080", "RIGHT")
    assert view_of(None) is None


def _check(**changes: object) -> Verification:
    values: dict[str, object] = {
        "status": VerificationStatus.VERIFIED,
        "match_type": "ALL_DIGITS",
        "matched_value": "1871",
    }
    return Verification.model_validate({**values, **changes})


def test_only_an_exact_digit_match_confirms_the_read() -> None:
    assert confirms_digits(_check(), "1871")
    assert not confirms_digits(_check(matched_value="1872"), "1871")
    assert not confirms_digits(_check(match_type="THREE_DIGITS"), "1871")
    assert not confirms_digits(_check(status=VerificationStatus.NOT_FOUND), "1871")
    assert not confirms_digits(None, "1871")
    assert not confirms_digits(_check(), None)
