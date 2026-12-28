"""Exception hierarchy for the ENGIE Belgium API client."""

from http import HTTPStatus


class EngieBeError(Exception):
    """Base exception for the ENGIE Belgium API client errors."""

    def __init__(self, msg: str, *, status: int | None = None) -> None:
        super().__init__(msg)
        self.status = status


class EngieBeCommunicationError(EngieBeError):
    """Communication errors (timeout, network, non-auth HTTP >= 400)."""


class EngieBeTimeoutError(EngieBeCommunicationError):
    """A request exceeded its timeout."""


class EngieBeEpexNotPublishedError(EngieBeCommunicationError):
    """EPEX day-ahead prices not yet published for the requested window."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg, status=HTTPStatus.NOT_FOUND)


class EngieBeInvoiceNotSettledError(EngieBeCommunicationError):
    """The invoice has no end date, so it has no composition. Prepayments are like this."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg, status=HTTPStatus.BAD_REQUEST)


class EngieBeInvoiceNotFoundError(EngieBeCommunicationError):
    """The invoice does not exist or does not belong to the business agreement."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg, status=HTTPStatus.NOT_FOUND)


class EngieBeInvalidResponseError(EngieBeError):
    """A response below HTTP 400 the client cannot use, such as a redirect or a non-JSON body."""


class EngieBeAuthenticationError(EngieBeError):
    """Authentication errors: bad credentials, a bad or missing token, or a finished flow."""


class EngieBeMfaError(EngieBeAuthenticationError):
    """MFA-related errors (invalid code)."""


class EngieBeCaptchaRequiredError(EngieBeAuthenticationError):
    """A page in the login flow carries a captcha, so this network cannot log in."""


class EngieBeAuthFlowError(EngieBeCommunicationError):
    """The auth machinery could not follow the responses the server returned. Retry the flow."""


class EngieBeClientClosedError(EngieBeError):
    """The client was closed. Create a new EngieBeClient."""


class EngieBeInvalidArgumentsError(EngieBeError, ValueError):
    """A caller argument the client rejects before any request, also a ValueError."""


_CLOSED_MESSAGE = "Client is closed. Create a new EngieBeClient"


def _api_error_for(status: int) -> EngieBeError:
    """Build the exception for an HTTP error: authentication at 401, communication otherwise."""
    if status == HTTPStatus.UNAUTHORIZED:
        msg = "Authentication failed (401)"
        return EngieBeAuthenticationError(msg, status=status)
    msg = f"API error {status}"
    return EngieBeCommunicationError(msg, status=status)
