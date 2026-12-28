"""Redaction guard: debug logging never leaks secrets."""

import logging
import re
from collections.abc import Callable
from typing import Any

import pytest
from aioresponses import aioresponses

from aioengiebelgium.client import EngieBeClient
from aioengiebelgium.const import BILLING_BASE_URL
from aioengiebelgium.exceptions import (
    EngieBeAuthenticationError,
    EngieBeCommunicationError,
)
from tests.conftest import (
    _AUTH_CODE,
    _LOGIN_STATE,
    _MFA_STATE,
    _OAUTH_STATE,
    _PASSWORD,
    _TOKEN_URL,
    _USERNAME,
    _q,
    _register_credentials_phase,
    _register_submit_shortcircuit,
)

_MFA_CODE = "654321"
_ERROR_BODY_SENTINEL = "sekrit-token-DEADBEEF"


async def test_debug_logs_never_contain_secrets(
    caplog: pytest.LogCaptureFixture,
    load_fixture: Callable[[str], dict[str, Any]],
) -> None:
    """A full mocked auth flow + refresh + getters + error bodies leaks no secret."""
    caplog.set_level(logging.DEBUG, logger="aioengiebelgium")

    prices_url = f"{BILLING_BASE_URL}/business-agreements/123/supplier-energy-prices"
    with aioresponses() as m:
        _register_credentials_phase(m)
        client = EngieBeClient()
        flow = await client.async_start_authentication(_USERNAME, _PASSWORD)
        code_verifier = flow._code_verifier
        expected_state = flow._expected_state
        _register_submit_shortcircuit(m, state=expected_state)
        await flow.async_submit_mfa(_MFA_CODE)

        m.post(
            _q(_TOKEN_URL),
            payload={"access_token": "second-access", "refresh_token": "second-refresh"},
        )
        await client.async_refresh_token()

        m.get(_q(prices_url), status=401)
        m.post(
            _q(_TOKEN_URL),
            payload={"access_token": "third-access", "refresh_token": "third-refresh"},
        )
        m.get(_q(prices_url), payload=load_fixture("prices_sample.json"))
        await client.async_get_prices("123")

        m.get(_q(prices_url), status=500, body=_ERROR_BODY_SENTINEL)
        with pytest.raises(EngieBeCommunicationError):
            await client.async_get_prices("123")

        m.post(
            _q(_TOKEN_URL),
            status=400,
            body=f'{{"error": "invalid_grant", "hint": "{_ERROR_BODY_SENTINEL}"}}',
            content_type="application/json",
        )
        with pytest.raises(EngieBeAuthenticationError):
            await client.async_refresh_token()

        await client.close()

    messages = [record.getMessage() for record in caplog.records]

    library_messages = [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("aioengiebelgium")
    ]
    assert any("auth step: password submitted" in message for message in library_messages)
    assert any("refresh: rotating tokens" in message for message in library_messages)
    assert any("request unauthorized (401)" in message for message in library_messages)

    secrets = [
        _USERNAME,
        _PASSWORD,
        _MFA_CODE,
        _AUTH_CODE,
        _OAUTH_STATE,
        _LOGIN_STATE,
        _MFA_STATE,
        "postmfastate",
        code_verifier,
        expected_state,
        "new-access",
        "new-refresh",
        "second-access",
        "second-refresh",
        "third-access",
        "third-refresh",
        _ERROR_BODY_SENTINEL,
    ]
    for message in messages:
        for secret in secrets:
            assert secret not in message, f"secret leaked into log output: {message!r}"


async def test_debug_logs_mask_customer_numbers(caplog: pytest.LogCaptureFixture) -> None:
    """Request logs keep the path shape and hide the customer, agreement and EAN numbers."""
    caplog.set_level(logging.DEBUG, logger="aioengiebelgium")
    ean = "541448860000000001_ID1"
    with aioresponses() as m:
        m.get(re.compile(".*"), payload={}, repeat=True)
        client = EngieBeClient(access_token="access")
        await client.async_get_account_balance("002200000001")
        await client.async_get_reward_balance("1500000001")
        await client.async_get_service_point(ean)
        await client.close()

    assert "/business-agreements/***/" in caplog.text
    for number in ("002200000001", "1500000001", "541448860000000001"):
        assert number not in caplog.text
