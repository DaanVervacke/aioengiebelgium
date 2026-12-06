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


class EngieBeInvalidResponseError(EngieBeError):
    """A response below HTTP 400 that the client cannot use.

    The body is not the expected JSON object, or a call that expects no body
    got a status outside 2xx.
    """


class EngieBeAuthenticationError(EngieBeError):
    """Authentication errors.

    Bad credentials, no token held, an expired or rejected token, an
    ambiguous login response, or an MFA submit after the flow finished.
    """


class EngieBeMfaError(EngieBeAuthenticationError):
    """MFA-related errors (invalid code)."""


class EngieBeAuthFlowError(EngieBeCommunicationError):
    """The auth machinery could not follow the responses the server returned.

    An unrecognized page, a missing authorize or challenge state, a resume
    that did not reach the callback, an OAuth state mismatch, a callback
    without an authorization code, or a token endpoint response without
    both tokens. These are server-side or transient: retry the flow, and
    only ask for credentials again when the error names them.
    """


class EngieBeClientClosedError(EngieBeError):
    """The client was closed. Create a new EngieBeClient."""


class EngieBeInvalidArgumentsError(EngieBeError, ValueError):
    """A caller passed an argument the client rejects before any request.

    A malformed EAN, business agreement or customer account number, a
    naive datetime, an out-of-range month, page or battery level, or a
    departure time further than 7 days ahead. This never means an API
    failure: the arguments never reached the server. It also derives
    from ValueError, so code catching either family keeps working.
    """


_CLOSED_MESSAGE = "Client is closed. Create a new EngieBeClient"


def _api_error_for(status: int) -> EngieBeError:
    """Build the exception for an HTTP error status.

    Authentication at 401, communication for every other error status.
    """
    if status == HTTPStatus.UNAUTHORIZED:
        msg = "Authentication failed (401)"
        return EngieBeAuthenticationError(msg, status=status)
    msg = f"API error {status}"
    return EngieBeCommunicationError(msg, status=status)
