"""Hierarchy pins for the exception taxonomy."""

from http import HTTPStatus

import pytest

from aioengiebelgium.exceptions import (
    EngieBeAuthenticationError,
    EngieBeAuthFlowError,
    EngieBeCaptchaRequiredError,
    EngieBeClientClosedError,
    EngieBeCommunicationError,
    EngieBeEpexNotPublishedError,
    EngieBeError,
    EngieBeInvalidArgumentsError,
    EngieBeInvalidResponseError,
    EngieBeInvoiceNotFoundError,
    EngieBeInvoiceNotSettledError,
    EngieBeMfaError,
    EngieBeTimeoutError,
    _api_error_for,
)


def test_api_error_for_maps_401_to_authentication_error() -> None:
    err = _api_error_for(HTTPStatus.UNAUTHORIZED)
    assert isinstance(err, EngieBeAuthenticationError)
    assert str(err) == "Authentication failed (401)"
    assert err.status == HTTPStatus.UNAUTHORIZED


def test_api_error_for_maps_other_statuses_to_communication_error() -> None:
    err = _api_error_for(HTTPStatus.INTERNAL_SERVER_ERROR)
    assert type(err) is EngieBeCommunicationError
    assert str(err) == "API error 500"
    assert err.status == HTTPStatus.INTERNAL_SERVER_ERROR


def test_communication_handler_catches_epex_not_published() -> None:
    msg = "not published yet"
    with pytest.raises(EngieBeCommunicationError):
        raise EngieBeEpexNotPublishedError(msg)


def test_communication_handler_catches_timeout_error() -> None:
    msg = "timed out"
    with pytest.raises(EngieBeCommunicationError):
        raise EngieBeTimeoutError(msg)


def test_epex_not_published_carries_404_status() -> None:
    assert EngieBeEpexNotPublishedError("not published").status == HTTPStatus.NOT_FOUND


def test_invoice_not_settled_is_a_communication_error_with_400_status() -> None:
    msg = "no end date"
    with pytest.raises(EngieBeCommunicationError) as excinfo:
        raise EngieBeInvoiceNotSettledError(msg)
    assert excinfo.value.status == HTTPStatus.BAD_REQUEST


def test_invoice_not_found_is_a_communication_error_with_404_status() -> None:
    msg = "unknown invoice"
    with pytest.raises(EngieBeCommunicationError) as excinfo:
        raise EngieBeInvoiceNotFoundError(msg)
    assert excinfo.value.status == HTTPStatus.NOT_FOUND


def test_authentication_handler_catches_mfa_error() -> None:
    msg = "invalid code"
    with pytest.raises(EngieBeAuthenticationError):
        raise EngieBeMfaError(msg)


def test_authentication_handler_catches_captcha_required() -> None:
    msg = "captcha requested"
    with pytest.raises(EngieBeAuthenticationError):
        raise EngieBeCaptchaRequiredError(msg)


def test_auth_flow_error_is_a_communication_error() -> None:
    err = EngieBeAuthFlowError("unrecognized page")
    assert isinstance(err, EngieBeCommunicationError)
    assert not isinstance(err, EngieBeAuthenticationError)


def test_authentication_handler_does_not_catch_auth_flow_error() -> None:
    msg = "unrecognized page"
    with pytest.raises(EngieBeError) as excinfo:
        raise EngieBeAuthFlowError(msg)
    assert not isinstance(excinfo.value, EngieBeAuthenticationError)


def test_invalid_arguments_error_is_caught_by_both_families() -> None:
    err = EngieBeInvalidArgumentsError("month must be between 1 and 12: 13")
    assert isinstance(err, EngieBeError)
    assert isinstance(err, ValueError)
    assert err.status is None


def test_invalid_arguments_error_never_means_an_api_failure() -> None:
    msg = "EAN must be digits with an optional _ID<n> suffix"
    with pytest.raises(EngieBeError) as excinfo:
        raise EngieBeInvalidArgumentsError(msg)
    assert type(excinfo.value) is EngieBeInvalidArgumentsError


@pytest.mark.parametrize(
    "exception_type",
    [
        EngieBeAuthFlowError,
        EngieBeAuthenticationError,
        EngieBeCaptchaRequiredError,
        EngieBeClientClosedError,
        EngieBeCommunicationError,
        EngieBeEpexNotPublishedError,
        EngieBeInvalidArgumentsError,
        EngieBeInvalidResponseError,
        EngieBeInvoiceNotFoundError,
        EngieBeInvoiceNotSettledError,
        EngieBeMfaError,
        EngieBeTimeoutError,
    ],
)
def test_all_errors_subclass_base(exception_type: type[EngieBeError]) -> None:
    assert issubclass(exception_type, EngieBeError)
