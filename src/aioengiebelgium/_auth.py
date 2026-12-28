"""OAuth2/PKCE + MFA authentication flow for the ENGIE Belgium API."""

import hashlib
import html
import logging
import os
import re
from base64 import urlsafe_b64encode
from collections.abc import Awaitable, Callable, Mapping
from http import HTTPStatus
from typing import Self
from urllib.parse import parse_qs, urlsplit

import aiohttp

from ._oauth import exchange_token
from ._transport import DEFAULT_TIMEOUT, OwnedSession, request
from .const import (
    APP_SCHEME,
    AUTH_BASE_URL,
    OAUTH_AUDIENCE,
    OAUTH_SCOPES,
    REDIRECT_URI,
    USER_AGENT_BROWSER,
    MfaMethod,
)
from .exceptions import (
    EngieBeAuthenticationError,
    EngieBeAuthFlowError,
    EngieBeCaptchaRequiredError,
    EngieBeMfaError,
    _api_error_for,
)

_LOGGER = logging.getLogger(__name__)

_BROWSER_HEADERS: dict[str, str] = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8,"
        "application/signed-exchange;v=b3;q=0.7"
    ),
    "User-Agent": USER_AGENT_BROWSER,
    "sec-ch-ua": '"Chromium";v="142", "Google Chrome";v="142", "Not_A Brand";v="99"',
    "sec-ch-ua-mobile": "?1",
    "sec-ch-ua-platform": '"Android"',
}

_STATE_IN_URL_RE = re.compile(r"[?&]state=([a-zA-Z0-9_-]+)")
_ANCHOR_HREF_RE = re.compile(r'<a\b[^>]*\bhref="([^"]*)"', re.IGNORECASE)
_HIDDEN_INPUT_RE = re.compile(r'<input\b[^>]*\btype="hidden"[^>]*>', re.IGNORECASE)
_INPUT_NAME_RE = re.compile(r'\bname="([^"]+)"')
_INPUT_VALUE_RE = re.compile(r"""\bvalue=(["'])(.*?)\1""")

_PRIMARY_FORM = 'data-form-primary="true"'
_PICK_AUTHENTICATOR_FORM = "ulp-action-form-pick-authenticator"

_FIELD_ERROR_MARKER = 'class="ulp-input-error-message"'
_CAPTCHA_WIDGET_RE = re.compile(r"<div\b[^>]*\sdata-captcha-provider=", re.IGNORECASE)

_CAPTCHA_MESSAGE = (
    "A page in the ENGIE login flow requested a captcha, which this client cannot solve. "
    "The IP address is likely flagged, retry from another network"
)


def _base64url(data: bytes) -> str:
    return urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _generate_pkce() -> tuple[str, str, str, str]:
    state = os.urandom(16).hex()
    nonce = os.urandom(16).hex()
    code_verifier = _base64url(os.urandom(32))
    code_challenge = _base64url(hashlib.sha256(code_verifier.encode("ascii")).digest())
    return state, nonce, code_verifier, code_challenge


def _query_param(url: str, name: str) -> str | None:
    values = parse_qs(urlsplit(url).query).get(name)
    return values[0] if values else None


def _form_scope(body: str, *, form_marker: str = _PRIMARY_FORM) -> str | None:
    """Inner HTML of the first form matching ``form_marker``, or None when absent."""
    pattern = re.compile(
        rf"<form\b[^>]*\b{re.escape(form_marker)}(?![\w-])[^>]*>(.*?)</form>",
        re.DOTALL | re.IGNORECASE,
    )
    match = pattern.search(body)
    return match.group(1) if match else None


def _hidden_inputs_in(scope: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for tag_match in _HIDDEN_INPUT_RE.finditer(scope):
        tag = tag_match.group(0)
        name_match = _INPUT_NAME_RE.search(tag)
        if not name_match:
            continue
        value_match = _INPUT_VALUE_RE.search(tag)
        result[name_match.group(1)] = html.unescape(value_match.group(2)) if value_match else ""
    return result


def _harvest_hidden_inputs(body: str, *, form_marker: str = _PRIMARY_FORM) -> dict[str, str]:
    """Return {name: value} for all hidden inputs inside the first form matching form_marker."""
    scope = _form_scope(body, form_marker=form_marker)
    return {} if scope is None else _hidden_inputs_in(scope)


def _state_from_body(body: str) -> str | None:
    """Extract state from the primary form's hidden input, or the redirect link's ``?state=``."""
    scope = _form_scope(body)
    if scope is None:
        for href_match in _ANCHOR_HREF_RE.finditer(body):
            state_match = _STATE_IN_URL_RE.search(href_match.group(1))
            if state_match:
                return state_match.group(1)
        return None
    state = _hidden_inputs_in(scope).get("state")
    if state:
        return state
    match = _STATE_IN_URL_RE.search(scope)
    return match.group(1) if match else None


def _state_from_redirect(body: str, headers: Mapping[str, str]) -> str | None:
    """Continuation state of a redirect stub: the Location header first, the body second."""
    state = _query_param(headers.get("Location", ""), "state")
    if state:
        return state
    return _state_from_body(body)


async def _fetch_page(
    session: aiohttp.ClientSession,
    method: str,
    path: str,
    params: dict[str, str],
    *,
    data: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> tuple[str, Mapping[str, str], int]:
    """Fetch one login page of any status, raising only when it asks for a captcha."""
    async with request(
        session,
        method=method,
        url=f"{AUTH_BASE_URL}{path}",
        params=params,
        headers=_BROWSER_HEADERS,
        data=data,
        allow_redirects=False,
        raise_on_error=False,
        timeout=timeout,
    ) as response:
        body = await response.text(errors="replace")
        if _CAPTCHA_WIDGET_RE.search(body):
            raise EngieBeCaptchaRequiredError(_CAPTCHA_MESSAGE)
        return body, response.headers, response.status


async def _require_page(
    session: aiohttp.ClientSession,
    method: str,
    path: str,
    params: dict[str, str],
    *,
    data: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> tuple[str, Mapping[str, str]]:
    """Fetch one login page, raising for an error status."""
    body, headers, status = await _fetch_page(
        session, method, path, params, data=data, timeout=timeout
    )
    if status >= HTTPStatus.BAD_REQUEST:
        raise _api_error_for(status)
    return body, headers


async def _auth_request(
    session: aiohttp.ClientSession,
    method: str,
    path: str,
    state: str,
    *,
    data: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> str:
    """Request one login form page and return its body."""
    params = {"state": state, "ui_locales": "nl"}
    body, _ = await _require_page(session, method, path, params, data=data, timeout=timeout)
    return body


async def _form_post(
    session: aiohttp.ClientSession,
    path: str,
    state: str,
    data: dict[str, str],
    *,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> tuple[str, Mapping[str, str], int]:
    """POST one browser form without raising on error status: the caller reads the page."""
    params = {"state": state, "ui_locales": "nl"}
    return await _fetch_page(session, "POST", path, params, data=data, timeout=timeout)


async def _resume_authorization(
    session: aiohttp.ClientSession,
    login_state: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> tuple[str, Mapping[str, str]]:
    return await _require_page(
        session, "GET", "/authorize/resume", {"state": login_state}, timeout=timeout
    )


class AuthFlow:
    """An in-progress login: the credentials phase is done and the MFA challenge awaits the code."""

    def __init__(
        self,
        *,
        owned_session: OwnedSession,
        login_state: str,
        mfa_challenge_state: str,
        mfa_form_inputs: dict[str, str],
        code_verifier: str,
        expected_state: str,
        mfa_method: MfaMethod,
        client_id: str,
        token_adopter: Callable[[str, str], Awaitable[None]],
        on_finished: Callable[[AuthFlow], None],
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._owned = owned_session
        self._session = owned_session.session
        self._login_state = login_state
        self._mfa_challenge_state = mfa_challenge_state
        self._mfa_form_inputs = mfa_form_inputs
        self._code_verifier = code_verifier
        self._expected_state = expected_state
        self._mfa_method = mfa_method
        self._client_id = client_id
        self._token_adopter = token_adopter
        self._on_finished = on_finished
        self._timeout = timeout
        self._finished = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.async_abort()

    async def async_submit_mfa(self, code: str) -> tuple[str, str]:
        """Submit the MFA code and finish the login, raising EngieBeMfaError on a wrong code."""
        if self._finished:
            msg = "The login flow already finished"
            raise EngieBeAuthenticationError(msg)
        try:
            access_token, refresh_token = await self._run_code_phase(code)
        except EngieBeMfaError:
            raise
        except BaseException:
            await self._finish()
            raise
        await self._finish()
        await self._token_adopter(access_token, refresh_token)
        return access_token, refresh_token

    async def async_abort(self) -> None:
        """Abandon the flow, closing the session if the flow created it."""
        await self._finish()

    async def _finish(self) -> None:
        self._finished = True
        self._on_finished(self)
        await self._owned.close_if_owned()

    async def _run_code_phase(self, mfa_code: str) -> tuple[str, str]:
        """Submit the code, follow the resume redirect and trade the code for tokens."""
        body, mfa_headers, mfa_status = await _submit_mfa_code(
            self._session,
            self._mfa_challenge_state,
            mfa_code,
            self._mfa_method,
            self._mfa_form_inputs,
            timeout=self._timeout,
        )
        _LOGGER.debug("auth step: MFA code submitted (%s)", self._mfa_method.value)

        error_inputs = _harvest_hidden_inputs(body)
        error_state = error_inputs.get("state")
        if error_state == self._mfa_challenge_state or _FIELD_ERROR_MARKER in body:
            if error_inputs:
                self._mfa_form_inputs = error_inputs
            if error_state:
                self._mfa_challenge_state = error_state
            msg = "Invalid MFA code"
            raise EngieBeMfaError(msg)

        if not _state_from_redirect(body, mfa_headers):
            _raise_for_non_auth_error(mfa_status)
            msg = "MFA submission returned an unrecognized page (no continuation state)"
            raise EngieBeAuthFlowError(msg)

        body, resp_headers = await _resume_authorization(
            self._session, self._login_state, timeout=self._timeout
        )

        location = resp_headers.get("Location", "")
        if not location.startswith(f"{REDIRECT_URI}?"):
            msg = "Resume did not redirect to the callback"
            raise EngieBeAuthFlowError(msg)
        auth_code = self._extract_callback_code(location)
        _LOGGER.debug("auth step: authorization code received")

        return await self._exchange_code_for_tokens(auth_code)

    def _extract_callback_code(self, location: str) -> str:
        if _query_param(location, "state") != self._expected_state:
            msg = "OAuth state mismatch"
            raise EngieBeAuthFlowError(msg)
        auth_code = _query_param(location, "code")
        if not auth_code:
            msg = "Callback redirect missing authorization code"
            raise EngieBeAuthFlowError(msg)
        return auth_code

    async def _exchange_code_for_tokens(self, auth_code: str) -> tuple[str, str]:
        access_token, refresh_token = await exchange_token(
            self._session,
            {
                "code": auth_code,
                "grant_type": "authorization_code",
                "redirect_uri": REDIRECT_URI,
                "code_verifier": self._code_verifier,
                "client_id": self._client_id,
            },
            timeout=self._timeout,
        )
        _LOGGER.debug("auth step: tokens received")
        return access_token, refresh_token


async def start_auth_flow(
    owned_session: OwnedSession,
    *,
    client_id: str,
    username: str,
    password: str,
    mfa_method: MfaMethod,
    token_adopter: Callable[[str, str], Awaitable[None]],
    on_finished: Callable[[AuthFlow], None],
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> AuthFlow:
    """Run the credentials phase of the OAuth2/PKCE login and return the pending flow."""
    session = owned_session.session
    state, nonce, code_verifier, code_challenge = _generate_pkce()

    authorize_params = {
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id,
        "response_type": "code",
        "ui_locales": "nl",
        "state": state,
        "nonce": nonce,
        "scope": OAUTH_SCOPES,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "audience": OAUTH_AUDIENCE,
        "app_scheme": APP_SCHEME,
        "cancel_redirect": f"{APP_SCHEME}://cancel-registration-redirect",
    }
    body, authorize_headers = await _require_page(
        session, "GET", "/authorize", authorize_params, timeout=timeout
    )
    authorize_state = _state_from_redirect(body, authorize_headers)
    if not authorize_state:
        msg = "Failed to extract authorize state from response"
        raise EngieBeAuthFlowError(msg)
    _LOGGER.debug("auth step: authorize page fetched")

    identifier_body = await _auth_request(
        session, "GET", "/u/login/identifier", authorize_state, timeout=timeout
    )
    identifier_inputs = _harvest_hidden_inputs(identifier_body)

    await _auth_request(
        session,
        "POST",
        "/u/login/identifier",
        authorize_state,
        data={**identifier_inputs, "username": username},
        timeout=timeout,
    )
    _LOGGER.debug("auth step: username submitted")

    password_body = await _auth_request(
        session, "GET", "/u/login/password", authorize_state, timeout=timeout
    )
    password_inputs = _harvest_hidden_inputs(password_body)

    body, password_headers, password_status = await _form_post(
        session,
        "/u/login/password",
        authorize_state,
        {**password_inputs, "username": username, "password": password},
        timeout=timeout,
    )

    if password_status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        _LOGGER.debug(
            "password submit error: status %s, body length %s", password_status, len(body)
        )
        _raise_for_non_auth_error(password_status)
    if _FIELD_ERROR_MARKER in body:
        msg = "Invalid credentials"
        raise EngieBeAuthenticationError(msg, status=password_status)
    login_state = _state_from_redirect(body, password_headers)
    if not login_state:
        if password_status == HTTPStatus.BAD_REQUEST:
            msg = "Invalid credentials"
            raise EngieBeAuthenticationError(msg, status=password_status)
        _raise_for_non_auth_error(password_status)
        msg = "Login failed: could not extract login state (bad credentials?)"
        raise EngieBeAuthenticationError(msg)
    _LOGGER.debug("auth step: password submitted")

    body, resume_headers = await _resume_authorization(session, login_state, timeout=timeout)
    mfa_challenge_state = _state_from_redirect(body, resume_headers)
    if not mfa_challenge_state:
        msg = "Failed to extract MFA challenge state"
        raise EngieBeAuthFlowError(msg)

    mfa_form_inputs = await _prime_mfa_challenge(
        session, mfa_challenge_state, mfa_method, timeout=timeout
    )
    _LOGGER.debug("auth step: MFA challenge requested (%s)", mfa_method.value)

    return AuthFlow(
        owned_session=owned_session,
        login_state=login_state,
        mfa_challenge_state=mfa_challenge_state,
        mfa_form_inputs=mfa_form_inputs,
        code_verifier=code_verifier,
        expected_state=state,
        mfa_method=mfa_method,
        client_id=client_id,
        token_adopter=token_adopter,
        on_finished=on_finished,
        timeout=timeout,
    )


def _raise_for_non_auth_error(status: int) -> None:
    """Raise EngieBeCommunicationError for an HTTP status of 400 or higher other than 401."""
    if status >= HTTPStatus.BAD_REQUEST and status != HTTPStatus.UNAUTHORIZED:
        raise _api_error_for(status)


async def _prime_mfa_challenge(
    session: aiohttp.ClientSession,
    challenge_state: str,
    mfa_method: MfaMethod,
    *,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> dict[str, str]:
    """Trigger the MFA challenge and return the primary form's hidden inputs for the code POST."""
    match mfa_method:
        case MfaMethod.SMS:
            body = await _auth_request(
                session,
                "GET",
                "/u/mfa-sms-challenge",
                challenge_state,
                timeout=timeout,
            )
        case MfaMethod.EMAIL:
            body = await _switch_to_email_mfa(session, challenge_state, timeout=timeout)
    return _harvest_hidden_inputs(body)


async def _submit_mfa_code(
    session: aiohttp.ClientSession,
    challenge_state: str,
    mfa_code: str,
    mfa_method: MfaMethod,
    mfa_form_inputs: dict[str, str],
    *,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> tuple[str, Mapping[str, str], int]:
    match mfa_method:
        case MfaMethod.SMS:
            path = "/u/mfa-sms-challenge"
            data = {**mfa_form_inputs, "code": mfa_code}
        case MfaMethod.EMAIL:
            path = "/u/mfa-email-challenge"
            data = {**mfa_form_inputs, "code": mfa_code, "action": "default"}
    return await _form_post(session, path, challenge_state, data, timeout=timeout)


async def _switch_to_email_mfa(
    session: aiohttp.ClientSession,
    challenge_state: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> str:
    """Switch the MFA method to email and return the email challenge page."""
    sms_body = await _auth_request(
        session, "GET", "/u/mfa-sms-challenge", challenge_state, timeout=timeout
    )
    pick_inputs = _harvest_hidden_inputs(sms_body, form_marker=_PICK_AUTHENTICATOR_FORM)
    await _auth_request(
        session,
        "POST",
        "/u/mfa-sms-challenge",
        challenge_state,
        data={**pick_inputs, "action": "pick-authenticator"},
        timeout=timeout,
    )
    options_body = await _auth_request(
        session, "GET", "/u/mfa-login-options", challenge_state, timeout=timeout
    )
    options_inputs = _harvest_hidden_inputs(options_body)
    await _auth_request(
        session,
        "POST",
        "/u/mfa-login-options",
        challenge_state,
        data={**options_inputs, "action": "email::1"},
        timeout=timeout,
    )
    return await _auth_request(
        session, "GET", "/u/mfa-email-challenge", challenge_state, timeout=timeout
    )
