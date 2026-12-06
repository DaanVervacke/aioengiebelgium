"""Token lifecycle: the OAuth token pair, its lock, rotation, and delivery."""

import asyncio
import json
import logging
from base64 import urlsafe_b64decode
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import aiohttp

from ._oauth import exchange_token
from .const import OAUTH_AUDIENCE, OAUTH_SCOPES, REDIRECT_URI
from .exceptions import _CLOSED_MESSAGE, EngieBeAuthenticationError, EngieBeClientClosedError

_LOGGER = logging.getLogger(__name__)

_EXPIRY_SKEW = timedelta(seconds=30)


def _cancel_aimed_at_current_task() -> bool:
    """Whether the running task itself is the target of the pending cancellation."""
    task = asyncio.current_task()
    return task is None or task.cancelling() > 0


async def _wait_for_delivery(delivery: asyncio.Task[None]) -> None:
    """Wait for a delivery task without taking a cancel aimed at it.

    The drain task itself never waits on its own delivery, and a cancel
    aimed at the delivery does not land on the caller waiting for it.
    """
    if asyncio.current_task() is delivery:
        return
    try:
        await asyncio.shield(delivery)
    except asyncio.CancelledError:
        if _cancel_aimed_at_current_task():
            raise


def _jwt_payload(token: str) -> dict[str, Any]:
    try:
        _header, payload_b64, _signature = token.split(".")
    except ValueError:
        return {}
    try:
        payload = json.loads(urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4)))
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _jwt_expiry(payload: dict[str, Any]) -> datetime | None:
    exp = payload.get("exp")
    if not isinstance(exp, int | float):
        return None
    try:
        return datetime.fromtimestamp(exp, tz=UTC)
    except OverflowError, OSError, ValueError:
        return None


def _jwt_subject(payload: dict[str, Any]) -> str | None:
    sub = payload.get("sub")
    return sub if isinstance(sub, str) else None


class TokenLifecycle:
    """Owns the token pair: storage, refresh, and ordered rotation delivery."""

    def __init__(
        self,
        *,
        client_id: str,
        session_provider: Callable[[], aiohttp.ClientSession],
        timeout: float,
        access_token: str | None = None,
        refresh_token: str | None = None,
        on_rotation: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> None:
        self._client_id = client_id
        self._session_provider = session_provider
        self._timeout = timeout
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._on_rotation = on_rotation
        self._lock = asyncio.Lock()
        self._closed = False
        self._rotation_seq = 0
        self._pending: deque[tuple[int, str, str]] = deque()
        self._delivery: asyncio.Task[None] | None = None
        self._expiry: datetime | None = None
        self._subject: str | None = None
        if access_token is not None:
            self._cache_claims(_jwt_payload(access_token))

    def _cache_claims(self, payload: dict[str, Any]) -> None:
        self._expiry = _jwt_expiry(payload)
        self._subject = _jwt_subject(payload)

    @property
    def access_token(self) -> str | None:
        return self._access_token

    async def aclose(self) -> None:
        """Close the lifecycle, then wait so closing cannot drop queued pairs.

        Once closed no new rotation starts: refresh and adopt raise
        EngieBeClientClosedError. A rotation already recorded before the
        close is still delivered here. A close called from inside the
        delivery callback returns instead of waiting on the callback's own
        task, and a delivery cancelled by someone else is not re-raised onto
        the closer.
        """
        async with self._lock:
            self._closed = True
        if self._pending:
            await self._deliver_pending()
        delivery = self._delivery
        if delivery is None:
            return
        await _wait_for_delivery(delivery)
        if self._delivery is delivery and asyncio.current_task() is not delivery:
            self._delivery = None

    @property
    def refresh_token(self) -> str | None:
        return self._refresh_token

    @property
    def expiry(self) -> datetime | None:
        return self._expiry

    @property
    def subject(self) -> str | None:
        return self._subject

    def is_expired(self, now: datetime) -> bool:
        """Return True when the token's expiry is known and ``now`` is at or past it."""
        if now.tzinfo is None:
            msg = "timezone-aware datetimes required"
            raise ValueError(msg)
        expiry = self.expiry
        return expiry is not None and now >= expiry

    async def ensure_fresh(self) -> None:
        """Refresh proactively so the next request carries a live token."""
        if self._refresh_token is None:
            return
        if self._access_token is None:
            await self.refresh()
            return
        expiry = self.expiry
        if expiry is not None and datetime.now(UTC) >= expiry - _EXPIRY_SKEW:
            await self.refresh()

    def bearer(self) -> str:
        """The Authorization header value. Raises when unauthenticated."""
        if self._access_token is None:
            msg = "Not authenticated: log in or pass a token pair first"
            raise EngieBeAuthenticationError(msg)
        return f"Bearer {self._access_token}"

    async def adopt(self, access_token: str, refresh_token: str) -> None:
        """Adopt a pair obtained by a completed auth flow and notify the consumer.

        With an on_rotation callback set, the call returns only after the
        callback persisted the pair. Callback errors are logged, not raised.
        The callback runs outside the token lock, may re-enter, and must not
        hang: it is awaited inline. Raises EngieBeClientClosedError once the
        lifecycle is closed.
        """
        async with self._lock:
            if self._closed:
                raise EngieBeClientClosedError(_CLOSED_MESSAGE)
            self._record_rotation(access_token, refresh_token)
        await self._deliver_pending()

    async def refresh(self) -> tuple[str, str]:
        """Refresh tokens. Returns (new_access_token, new_refresh_token).

        A caller that waited on the lock while another caller rotated
        receives that rotated pair without a second request. With an
        on_rotation callback set, the call returns only after the callback
        persisted the newest pair. Callback errors are logged, not raised.
        The callback runs outside the token lock, may re-enter, and must not
        hang: it is awaited inline. Raises EngieBeClientClosedError once
        the lifecycle is closed.
        """
        if not self._refresh_token:
            msg = "No refresh token available"
            raise EngieBeAuthenticationError(msg)

        refresh_at_entry = self._refresh_token

        async with self._lock:
            if self._refresh_token != refresh_at_entry:
                return cast("tuple[str, str]", (self._access_token, self._refresh_token))
            if self._closed:
                raise EngieBeClientClosedError(_CLOSED_MESSAGE)

            _LOGGER.debug("refresh: rotating tokens")
            access_token, refresh_token = await exchange_token(
                self._session_provider(),
                {
                    "refresh_token": self._refresh_token,
                    "audience": OAUTH_AUDIENCE,
                    "grant_type": "refresh_token",
                    "scope": OAUTH_SCOPES,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": self._client_id,
                },
                timeout=self._timeout,
            )

            self._record_rotation(access_token, refresh_token)
            _LOGGER.debug("refresh: tokens rotated")

        await self._deliver_pending()
        return access_token, refresh_token

    def _record_rotation(self, access_token: str, refresh_token: str) -> None:
        """Store a rotated pair and queue its delivery (the caller holds the lock)."""
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._cache_claims(_jwt_payload(access_token))
        self._rotation_seq += 1
        if self._on_rotation is not None:
            self._pending.append((self._rotation_seq, access_token, refresh_token))

    def pending_delivery(self) -> asyncio.Task[None] | None:
        """The delivery task now running, or None when nothing is pending."""
        return self._delivery

    async def _deliver_pending(self) -> None:
        """Deliver queued pairs, waiting until the consumer persisted the newest.

        The drain runs in its own task, so cancelling the caller does not
        stop the delivery of newer pairs. Every caller waits for it: a
        concurrent refresher also returns only after the consumer's
        callback persisted the newest pair. The callback runs outside the
        token lock and may re-enter, and the drain task itself never waits
        on its own delivery.
        """
        if self._on_rotation is None:
            return
        if self._delivery is None or self._delivery.done():
            self._delivery = asyncio.get_running_loop().create_task(
                self._drain_pending(self._on_rotation)
            )
        await _wait_for_delivery(self._delivery)

    async def _drain_pending(self, on_rotation: Callable[[str, str], Awaitable[None]]) -> None:
        """Deliver queued pairs in rotation order, dropping superseded ones."""
        while self._pending:
            seq, access_token, refresh_token = self._pending.popleft()
            if seq < self._rotation_seq:
                _LOGGER.debug(
                    "dropping stale delivery: rotation %d superseded by rotation %d",
                    seq,
                    self._rotation_seq,
                )
                continue
            try:
                await on_rotation(access_token, refresh_token)
            except asyncio.CancelledError:
                if _cancel_aimed_at_current_task():
                    raise
                _LOGGER.exception("on_token_refresh callback failed")
            except Exception:
                _LOGGER.exception("on_token_refresh callback failed")
