"""Token lifecycle: the OAuth token pair, its lock, rotation, and delivery."""

import asyncio
import json
import logging
from base64 import urlsafe_b64decode
from collections import deque
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import aiohttp

from ._oauth import exchange_token
from .const import OAUTH_AUDIENCE, OAUTH_SCOPES, REDIRECT_URI
from .exceptions import (
    _CLOSED_MESSAGE,
    EngieBeAuthenticationError,
    EngieBeClientClosedError,
    EngieBeInvalidArgumentsError,
)

_LOGGER = logging.getLogger(__name__)

_EXPIRY_SKEW = timedelta(seconds=30)

_ENCLOSING_DELIVERIES: ContextVar[frozenset[asyncio.Task[None]]] = ContextVar(
    "aioengiebelgium_enclosing_deliveries", default=frozenset()
)


def _cancel_aimed_at_current_task() -> bool:
    """Whether the running task itself is the target of the pending cancellation."""
    task = asyncio.current_task()
    return task is None or task.cancelling() > 0


def _runs_inside(delivery: asyncio.Task[None]) -> bool:
    """Whether the running code is the delivery task or a task its callback started."""
    return delivery in _ENCLOSING_DELIVERIES.get()


async def _wait_for_delivery(delivery: asyncio.Task[None]) -> None:
    """Wait for a delivery task, shielding the caller from a cancel aimed at the delivery."""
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
        self._rotations: set[asyncio.Task[tuple[str, str]]] = set()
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
        """Close the lifecycle, then wait so closing cannot drop queued pairs."""
        async with self._lock:
            self._closed = True
        await self.wait_delivered()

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
            raise EngieBeInvalidArgumentsError(msg)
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
        """Adopt a pair from a completed auth flow, returning after the consumer persisted it."""
        async with self._lock:
            if self._closed:
                raise EngieBeClientClosedError(_CLOSED_MESSAGE)
            self._record_rotation(access_token, refresh_token)
        await self.wait_delivered()

    async def refresh(self) -> tuple[str, str]:
        """Refresh tokens in a task a cancelled caller leaves running, then wait for delivery."""
        if not self._refresh_token:
            msg = "No refresh token available"
            raise EngieBeAuthenticationError(msg)

        rotation = asyncio.get_running_loop().create_task(self._rotate(self._refresh_token))
        self._rotations.add(rotation)
        rotation.add_done_callback(self._finish_rotation)
        await asyncio.wait({rotation})
        pair = rotation.result()
        await self.wait_delivered()
        return pair

    async def replace(self, rejected_access_token: str | None) -> None:
        """Refresh unless a rotation already replaced the access token the server rejected."""
        if self._access_token == rejected_access_token:
            await self.refresh()
        else:
            await self.wait_delivered()

    async def _rotate(self, refresh_at_entry: str) -> tuple[str, str]:
        """Exchange the refresh token, reusing a rotation that finished while waiting its turn."""
        async with self._lock:
            if self._refresh_token != refresh_at_entry:
                return cast("tuple[str, str]", (self._access_token, self._refresh_token))
            if self._closed:
                raise EngieBeClientClosedError(_CLOSED_MESSAGE)

            _LOGGER.debug("refresh: rotating tokens")
            access_token, refresh_token = await exchange_token(
                self._session_provider(),
                {
                    "refresh_token": refresh_at_entry,
                    "audience": OAUTH_AUDIENCE,
                    "grant_type": "refresh_token",
                    "scope": OAUTH_SCOPES,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": self._client_id,
                },
                timeout=self._timeout,
            )

            self._record_rotation(access_token, refresh_token)
            self._start_delivery()
            _LOGGER.debug("refresh: tokens rotated")
            return access_token, refresh_token

    def _finish_rotation(self, rotation: asyncio.Task[tuple[str, str]]) -> None:
        """Release a finished rotation and log its failure."""
        self._rotations.discard(rotation)
        if not rotation.cancelled() and (err := rotation.exception()) is not None:
            _LOGGER.debug("refresh failed (%s)", type(err).__name__)

    def _record_rotation(self, access_token: str, refresh_token: str) -> None:
        """Store a rotated pair and queue its delivery (the caller holds the lock)."""
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._cache_claims(_jwt_payload(access_token))
        self._rotation_seq += 1
        if self._on_rotation is not None:
            self._pending.append((self._rotation_seq, access_token, refresh_token))

    def pending_delivery(self) -> asyncio.Task[None] | None:
        """The latest delivery task, or None when nothing was delivered yet."""
        return self._delivery

    def inside_delivery(self) -> bool:
        """Whether the running code belongs to a callback that has not finished."""
        delivery = self._delivery
        return delivery is not None and not delivery.done() and _runs_inside(delivery)

    def _start_delivery(self) -> None:
        """Start the drain task when pairs are queued and no drain is running."""
        if self._on_rotation is None or not self._pending:
            return
        if self._delivery is None or self._delivery.done():
            self._delivery = asyncio.Task(self._drain_pending(self._on_rotation))

    async def wait_delivered(self) -> None:
        """Wait until the consumer persisted the newest pair."""
        self._start_delivery()
        while (
            (delivery := self._delivery) is not None
            and not delivery.done()
            and not _runs_inside(delivery)
        ):
            await _wait_for_delivery(delivery)
            self._start_delivery()

    async def _drain_pending(self, on_rotation: Callable[[str, str], Awaitable[None]]) -> None:
        """Deliver queued pairs in rotation order, dropping superseded ones."""
        if self._delivery is not None:
            _ENCLOSING_DELIVERIES.set(_ENCLOSING_DELIVERIES.get() | {self._delivery})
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
