"""Pure predicates and membership-edge transitions for cost, happy-hour and solar-surplus rules."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from math import fsum
from operator import gt, lt
from typing import Literal, Protocol

from .const import SolarSurplusLevel
from .exceptions import EngieBeInvalidArgumentsError
from .models import (
    ActiveTouPrice,
    EpexPayload,
    EpexSlot,
    HappyHourEvent,
    HappyHourWindow,
    SolarSurplusForecasts,
    SolarSurplusSlot,
    _require_aware,
)

_SOLAR_LEVEL_ORDER: tuple[SolarSurplusLevel, ...] = (
    SolarSurplusLevel.NO_SURPLUS,
    SolarSurplusLevel.MINIMAL_SURPLUS,
    SolarSurplusLevel.LOW_SURPLUS,
    SolarSurplusLevel.HIGH_SURPLUS,
)


class HappyHourTransitionKind(StrEnum):
    """Kinds of happy-hour state changes."""

    STARTED = "happy_hour_started"
    ENDED = "happy_hour_ended"


@dataclass(frozen=True, slots=True)
class HappyHourTransition:
    """A happy-hour state change between two fetches, carrying the window that started or ended."""

    kind: HappyHourTransitionKind
    window: HappyHourWindow


class EpexTransitionKind(StrEnum):
    """Kinds of EPEX market-price changes."""

    PRICE_CROSSED_BELOW = "epex_price_crossed_below"
    PRICE_CROSSED_ABOVE = "epex_price_crossed_above"
    SLOT_CHANGED = "epex_slot_changed"
    CHEAPEST_BLOCK_STARTED = "epex_cheapest_block_started"
    CHEAPEST_BLOCK_ENDED = "epex_cheapest_block_ended"
    DEAREST_BLOCK_STARTED = "epex_dearest_block_started"
    DEAREST_BLOCK_ENDED = "epex_dearest_block_ended"


@dataclass(frozen=True, slots=True)
class EpexBlock:
    """A run of time-adjacent payload slots with the lowest or highest average price."""

    start: datetime
    end: datetime
    slots: tuple[EpexSlot, ...]
    average_value_eur_per_kwh: float


@dataclass(frozen=True, slots=True)
class EpexTransition:
    """An EPEX price state change between two fetches, with covering slots and rule context."""

    kind: EpexTransitionKind
    slot: EpexSlot
    """The covering slot after the change."""
    previous_slot: EpexSlot | None
    """The covering slot before the change."""
    threshold_eur_per_kwh: float | None = None
    """The crossing threshold, set on threshold transitions."""
    block: EpexBlock | None = None
    """The block entered or left, set on block transitions."""


class SupplierPriceTransitionKind(StrEnum):
    """Kinds of supplier time-of-use price changes."""

    PRICE_CHANGED = "supplier_price_changed"
    PRICE_CROSSED_BELOW = "supplier_price_crossed_below"
    PRICE_CROSSED_ABOVE = "supplier_price_crossed_above"


@dataclass(frozen=True, slots=True)
class SupplierPriceTransition:
    """A supplier price change between two fetches, carrying both active prices."""

    kind: SupplierPriceTransitionKind
    active: ActiveTouPrice
    """The active price after the change."""
    previous: ActiveTouPrice | None
    """The active price before the change."""
    threshold_eur_per_kwh: float | None = None
    """The crossing threshold, set on threshold transitions."""


class SolarSurplusTransitionKind(StrEnum):
    """Kinds of solar-surplus forecast changes."""

    LEVEL_ROSE = "solar_surplus_level_rose"
    LEVEL_FELL = "solar_surplus_level_fell"
    VALUE_CROSSED_ABOVE = "solar_surplus_crossed_above"
    VALUE_CROSSED_BELOW = "solar_surplus_crossed_below"
    WINDOW_STARTED = "solar_surplus_window_started"
    WINDOW_ENDED = "solar_surplus_window_ended"


@dataclass(frozen=True, slots=True)
class SolarSurplusTransition:
    """A solar-surplus state change between two fetches, with covering slots and criteria."""

    kind: SolarSurplusTransitionKind
    slot: SolarSurplusSlot | None
    """The covering slot after the change."""
    previous_slot: SolarSurplusSlot | None
    """The covering slot before the change."""
    level: SolarSurplusLevel | None = None
    """The crossing or window criterion level."""
    value_kwh: float | None = None
    """The crossing or window criterion value."""


_EPEX_THRESHOLD_KINDS: Mapping[str, EpexTransitionKind] = {
    "below": EpexTransitionKind.PRICE_CROSSED_BELOW,
    "above": EpexTransitionKind.PRICE_CROSSED_ABOVE,
}

_SUPPLIER_THRESHOLD_KINDS: Mapping[str, SupplierPriceTransitionKind] = {
    "below": SupplierPriceTransitionKind.PRICE_CROSSED_BELOW,
    "above": SupplierPriceTransitionKind.PRICE_CROSSED_ABOVE,
}

_SOLAR_LEVEL_KINDS: Mapping[str, SolarSurplusTransitionKind] = {
    "rose": SolarSurplusTransitionKind.LEVEL_ROSE,
    "fell": SolarSurplusTransitionKind.LEVEL_FELL,
}

_SOLAR_VALUE_KINDS: Mapping[str, SolarSurplusTransitionKind] = {
    "above": SolarSurplusTransitionKind.VALUE_CROSSED_ABOVE,
    "below": SolarSurplusTransitionKind.VALUE_CROSSED_BELOW,
}


class _SlotCovering[Slot](Protocol):
    def slot_covering(self, now: datetime) -> Slot | None: ...


def _require_positive(value: float, name: str) -> None:
    if value <= 0:
        msg = f"{name} must be positive"
        raise EngieBeInvalidArgumentsError(msg)


def _require_block_slots(block_slots: int) -> None:
    if block_slots < 1:
        msg = "block_slots must be at least 1"
        raise EngieBeInvalidArgumentsError(msg)


def _transition_kind[Kind](direction: str, kinds: Mapping[str, Kind]) -> Kind:
    """Return the transition kind of ``direction``, raising for one outside ``kinds``."""
    if direction not in kinds:
        msg = f"direction must be one of {', '.join(kinds)}"
        raise EngieBeInvalidArgumentsError(msg)
    return kinds[direction]


def _require_moments(previous: object | None, previous_now: datetime | None, now: datetime) -> None:
    """Raise unless both moments are aware, in order, and ``previous`` has its own."""
    _require_aware(now)
    if previous_now is None:
        if previous is not None:
            msg = "previous_now is required with a previous fetch"
            raise EngieBeInvalidArgumentsError(msg)
        return
    _require_aware(previous_now)
    if previous_now.astimezone(UTC) > now.astimezone(UTC):
        msg = "previous_now must not be after now"
        raise EngieBeInvalidArgumentsError(msg)


def _covering_slots[Slot](
    previous: _SlotCovering[Slot] | None,
    current: _SlotCovering[Slot],
    previous_now: datetime | None,
    now: datetime,
) -> tuple[Slot, Slot] | None:
    """Return the slot of each fetch at its own moment, or ``None`` without a pair."""
    if previous is None or previous_now is None:
        return None
    previous_slot = previous.slot_covering(previous_now)
    current_slot = current.slot_covering(now)
    if previous_slot is None or current_slot is None:
        return None
    return previous_slot, current_slot


def _require_known_level(level: SolarSurplusLevel) -> None:
    """Raise for a criterion level that is unknown instead of a rung."""
    if level == SolarSurplusLevel.NO_DATA:
        msg = "level must not be no_data"
        raise EngieBeInvalidArgumentsError(msg)


def _level_rank(level: str | None) -> int | None:
    """Return the rank of a slot level, with unknown levels as ``None``."""
    if level is None:
        return None
    for rank, known in enumerate(_SOLAR_LEVEL_ORDER):
        if known == level:
            return rank
    return None


def _crossed(
    direction: Literal["below", "above"],
    previous_value: float,
    current_value: float,
    threshold: float,
) -> bool:
    """Return whether the value crossed the threshold, keeping equality on the old side."""
    if direction == "below":
        return previous_value >= threshold and current_value < threshold
    return previous_value <= threshold and current_value > threshold


def _crossed_values(
    direction: Literal["below", "above"],
    previous_value: float | None,
    current_value: float | None,
    threshold: float,
) -> bool:
    """Return whether the optional values crossed the threshold, unknown values as no crossing."""
    if previous_value is None or current_value is None:
        return False
    return _crossed(direction, previous_value, current_value, threshold)


def _epex_price_passes(
    payload: EpexPayload,
    *,
    threshold_eur_per_kwh: float,
    now: datetime,
    comparison: Callable[[float, float], bool],
) -> bool:
    """Return whether the covering slot's market price passes the threshold comparison."""
    _require_aware(now)
    _require_positive(threshold_eur_per_kwh, name="threshold_eur_per_kwh")
    slot = payload.slot_covering(now)
    return slot is not None and comparison(slot.value_eur_per_kwh, threshold_eur_per_kwh)


def epex_price_below(
    payload: EpexPayload,
    *,
    threshold_eur_per_kwh: float,
    now: datetime,
) -> bool:
    """Return whether the covering EPEX slot's market price is below the threshold."""
    return _epex_price_passes(
        payload,
        threshold_eur_per_kwh=threshold_eur_per_kwh,
        now=now,
        comparison=lt,
    )


def epex_price_above(
    payload: EpexPayload,
    *,
    threshold_eur_per_kwh: float,
    now: datetime,
) -> bool:
    """Return whether the covering EPEX slot's market price is strictly above the threshold."""
    return _epex_price_passes(
        payload,
        threshold_eur_per_kwh=threshold_eur_per_kwh,
        now=now,
        comparison=gt,
    )


def _average_value(run: tuple[EpexSlot, ...]) -> float:
    return fsum(slot.value_eur_per_kwh for slot in run) / len(run)


def epex_block(
    payload: EpexPayload,
    *,
    block_slots: int,
    dearest: bool = False,
) -> EpexBlock | None:
    """Return the cheapest (or dearest) contiguous run of ``block_slots`` payload slots."""
    _require_block_slots(block_slots)
    slots = payload.slots
    if len(slots) < block_slots:
        return None
    runs = [
        slots[i : i + block_slots]
        for i in range(len(slots) - block_slots + 1)
        if all(slots[i + k - 1].end == slots[i + k].start for k in range(1, block_slots))
    ]
    if not runs:
        return None
    best = max(runs, key=_average_value) if dearest else min(runs, key=_average_value)
    return EpexBlock(
        start=best[0].start,
        end=best[-1].end,
        slots=tuple(best),
        average_value_eur_per_kwh=_average_value(best),
    )


def epex_in_block(
    payload: EpexPayload,
    *,
    block_slots: int,
    now: datetime,
    dearest: bool = False,
) -> bool:
    """Return whether ``now`` falls inside the computed cheapest or dearest block."""
    _require_aware(now)
    block = epex_block(payload, block_slots=block_slots, dearest=dearest)
    return block is not None and block.start <= now < block.end


def _supplier_price_passes(
    active: ActiveTouPrice,
    *,
    threshold_eur_per_kwh: float,
    comparison: Callable[[float, float], bool],
) -> bool:
    """Return whether the active supplier's VAT-inclusive price passes the threshold comparison."""
    _require_positive(threshold_eur_per_kwh, name="threshold_eur_per_kwh")
    return active.price_value is not None and comparison(active.price_value, threshold_eur_per_kwh)


def supplier_price_below(
    active: ActiveTouPrice,
    *,
    threshold_eur_per_kwh: float,
) -> bool:
    """Return whether the active supplier's VAT-inclusive price is below the threshold."""
    return _supplier_price_passes(
        active, threshold_eur_per_kwh=threshold_eur_per_kwh, comparison=lt
    )


def supplier_price_above(
    active: ActiveTouPrice,
    *,
    threshold_eur_per_kwh: float,
) -> bool:
    """Return whether the active supplier's VAT-inclusive price is strictly above the threshold."""
    return _supplier_price_passes(
        active, threshold_eur_per_kwh=threshold_eur_per_kwh, comparison=gt
    )


def solar_surplus_available(
    forecasts: SolarSurplusForecasts,
    *,
    now: datetime,
) -> bool:
    """Return whether the covering slot has a surplus level or a positive forecast value."""
    _require_aware(now)
    slot = forecasts.slot_covering(now)
    if slot is None:
        return False
    if slot.value is not None and slot.value > 0:
        return True
    rank = _level_rank(slot.level)
    return rank is not None and rank >= _SOLAR_LEVEL_ORDER.index(SolarSurplusLevel.MINIMAL_SURPLUS)


def solar_surplus_level_at_least(
    forecasts: SolarSurplusForecasts,
    *,
    level: SolarSurplusLevel,
    now: datetime,
) -> bool:
    """Return whether the covering slot's level orders at or above ``level``."""
    _require_aware(now)
    _require_known_level(level)
    slot = forecasts.slot_covering(now)
    if slot is None:
        return False
    rank = _level_rank(slot.level)
    return rank is not None and rank >= _SOLAR_LEVEL_ORDER.index(level)


def solar_surplus_value_at_least(
    forecasts: SolarSurplusForecasts,
    *,
    value_kwh: float,
    now: datetime,
) -> bool:
    """Return whether the covering slot's forecast value is at least ``value_kwh``."""
    _require_aware(now)
    _require_positive(value_kwh, name="value_kwh")
    slot = forecasts.slot_covering(now)
    return slot is not None and slot.value is not None and slot.value >= value_kwh


def happy_hour_transitions(
    previous: HappyHourEvent | None,
    current: HappyHourEvent,
    now: datetime,
    *,
    previous_now: datetime | None,
) -> tuple[HappyHourTransition, ...]:
    """Return the happy-hour change between ``previous_now`` and ``now``."""
    _require_moments(previous, previous_now, now)
    if previous is None or previous_now is None:
        return ()
    previous_window = previous.current_window(previous_now)
    current_window = current.current_window(now)
    if (
        previous_window is not None
        and current_window is not None
        and current_window.start <= previous_window.end
    ):
        return ()
    transitions: list[HappyHourTransition] = []
    if previous_window is not None:
        transitions.append(HappyHourTransition(HappyHourTransitionKind.ENDED, previous_window))
    if current_window is not None:
        transitions.append(HappyHourTransition(HappyHourTransitionKind.STARTED, current_window))
    return tuple(transitions)


def epex_threshold_transitions(
    previous: EpexPayload | None,
    current: EpexPayload,
    now: datetime,
    *,
    previous_now: datetime | None,
    threshold_eur_per_kwh: float,
    direction: Literal["below", "above"],
) -> tuple[EpexTransition, ...]:
    """Return the threshold crossing between the EPEX slots at ``previous_now`` and ``now``."""
    _require_moments(previous, previous_now, now)
    _require_positive(threshold_eur_per_kwh, name="threshold_eur_per_kwh")
    kind = _transition_kind(direction, _EPEX_THRESHOLD_KINDS)
    pair = _covering_slots(previous, current, previous_now, now)
    if pair is None:
        return ()
    previous_slot, current_slot = pair
    if not _crossed_values(
        direction,
        previous_slot.value_eur_per_kwh,
        current_slot.value_eur_per_kwh,
        threshold_eur_per_kwh,
    ):
        return ()
    return (
        EpexTransition(
            kind=kind,
            slot=current_slot,
            previous_slot=previous_slot,
            threshold_eur_per_kwh=threshold_eur_per_kwh,
        ),
    )


def epex_slot_transitions(
    previous: EpexPayload | None,
    current: EpexPayload,
    now: datetime,
    *,
    previous_now: datetime | None,
) -> tuple[EpexTransition, ...]:
    """Return the change between the EPEX slots at ``previous_now`` and ``now``."""
    _require_moments(previous, previous_now, now)
    pair = _covering_slots(previous, current, previous_now, now)
    if pair is None:
        return ()
    previous_slot, current_slot = pair
    if (
        previous_slot.start == current_slot.start
        and previous_slot.value_eur_per_kwh == current_slot.value_eur_per_kwh
    ):
        return ()
    return (
        EpexTransition(
            kind=EpexTransitionKind.SLOT_CHANGED,
            slot=current_slot,
            previous_slot=previous_slot,
        ),
    )


def _block_transition_kind(*, dearest: bool, started: bool) -> EpexTransitionKind:
    if dearest:
        return (
            EpexTransitionKind.DEAREST_BLOCK_STARTED
            if started
            else EpexTransitionKind.DEAREST_BLOCK_ENDED
        )
    return (
        EpexTransitionKind.CHEAPEST_BLOCK_STARTED
        if started
        else EpexTransitionKind.CHEAPEST_BLOCK_ENDED
    )


def epex_block_transitions(
    previous: EpexPayload | None,
    current: EpexPayload,
    now: datetime,
    *,
    previous_now: datetime | None,
    block_slots: int,
    dearest: bool = False,
) -> tuple[EpexTransition, ...]:
    """Return the cheapest or dearest block edge between ``previous_now`` and ``now``."""
    _require_moments(previous, previous_now, now)
    _require_block_slots(block_slots)
    if previous is None or previous_now is None:
        return ()
    pair = _covering_slots(previous, current, previous_now, now)
    if pair is None:
        return ()
    previous_slot, current_slot = pair
    previous_block = epex_block(previous, block_slots=block_slots, dearest=dearest)
    current_block = epex_block(current, block_slots=block_slots, dearest=dearest)
    if previous_block is None or current_block is None:
        return ()
    was_in = previous_block.start <= previous_now < previous_block.end
    is_in = current_block.start <= now < current_block.end
    if was_in and is_in and current_block.start < previous_block.end:
        return ()
    edges = ((was_in, False, previous_block), (is_in, True, current_block))
    return tuple(
        EpexTransition(
            kind=_block_transition_kind(dearest=dearest, started=started),
            slot=current_slot,
            previous_slot=previous_slot,
            block=block,
        )
        for inside, started, block in edges
        if inside
    )


def supplier_price_transitions(
    previous: ActiveTouPrice | None,
    current: ActiveTouPrice,
) -> tuple[SupplierPriceTransition, ...]:
    """Return the supplier time-of-use price changes between two fetches."""
    if previous is None:
        return ()
    changed = previous.slot_code != current.slot_code or (
        previous.price_value is not None
        and current.price_value is not None
        and previous.price_value != current.price_value
    )
    if not changed:
        return ()
    return (SupplierPriceTransition(SupplierPriceTransitionKind.PRICE_CHANGED, current, previous),)


def supplier_price_threshold_transitions(
    previous: ActiveTouPrice | None,
    current: ActiveTouPrice,
    *,
    threshold_eur_per_kwh: float,
    direction: Literal["below", "above"],
) -> tuple[SupplierPriceTransition, ...]:
    """Return the threshold crossings of the active supplier price."""
    _require_positive(threshold_eur_per_kwh, name="threshold_eur_per_kwh")
    kind = _transition_kind(direction, _SUPPLIER_THRESHOLD_KINDS)
    if previous is None:
        return ()
    if not _crossed_values(
        direction, previous.price_value, current.price_value, threshold_eur_per_kwh
    ):
        return ()
    return (
        SupplierPriceTransition(
            kind=kind,
            active=current,
            previous=previous,
            threshold_eur_per_kwh=threshold_eur_per_kwh,
        ),
    )


def solar_surplus_level_transitions(
    previous: SolarSurplusForecasts | None,
    current: SolarSurplusForecasts,
    now: datetime,
    *,
    previous_now: datetime | None,
    level: SolarSurplusLevel,
    direction: Literal["rose", "fell"],
) -> tuple[SolarSurplusTransition, ...]:
    """Return the level crossing between the solar slots at ``previous_now`` and ``now``."""
    _require_moments(previous, previous_now, now)
    _require_known_level(level)
    kind = _transition_kind(direction, _SOLAR_LEVEL_KINDS)
    pair = _covering_slots(previous, current, previous_now, now)
    if pair is None:
        return ()
    previous_slot, current_slot = pair
    previous_rank = _level_rank(previous_slot.level)
    current_rank = _level_rank(current_slot.level)
    if previous_rank is None or current_rank is None:
        return ()
    required = _SOLAR_LEVEL_ORDER.index(level)
    crossed = (
        previous_rank < required <= current_rank
        if kind is SolarSurplusTransitionKind.LEVEL_ROSE
        else current_rank < required <= previous_rank
    )
    if not crossed:
        return ()
    return (
        SolarSurplusTransition(
            kind,
            slot=current_slot,
            previous_slot=previous_slot,
            level=level,
        ),
    )


def solar_surplus_value_transitions(
    previous: SolarSurplusForecasts | None,
    current: SolarSurplusForecasts,
    now: datetime,
    *,
    previous_now: datetime | None,
    value_kwh: float,
    direction: Literal["above", "below"],
) -> tuple[SolarSurplusTransition, ...]:
    """Return the value crossing between the solar slots at ``previous_now`` and ``now``."""
    _require_moments(previous, previous_now, now)
    _require_positive(value_kwh, name="value_kwh")
    kind = _transition_kind(direction, _SOLAR_VALUE_KINDS)
    pair = _covering_slots(previous, current, previous_now, now)
    if pair is None:
        return ()
    previous_slot, current_slot = pair
    if not _crossed_values(direction, previous_slot.value, current_slot.value, value_kwh):
        return ()
    return (
        SolarSurplusTransition(
            kind=kind,
            slot=current_slot,
            previous_slot=previous_slot,
            value_kwh=value_kwh,
        ),
    )


def _criterion_state(
    slot: SolarSurplusSlot,
    *,
    level: SolarSurplusLevel | None,
    value_kwh: float | None,
) -> bool | None:
    """Return the criterion outcome for a slot, with any unknown dimension as ``None``."""
    rank = _level_rank(slot.level)
    if (level is not None and rank is None) or (value_kwh is not None and slot.value is None):
        return None
    if level is not None and rank is not None and rank < _SOLAR_LEVEL_ORDER.index(level):
        return False
    return value_kwh is None or slot.value is None or slot.value >= value_kwh


def solar_surplus_window_transitions(
    previous: SolarSurplusForecasts | None,
    current: SolarSurplusForecasts,
    now: datetime,
    *,
    previous_now: datetime | None,
    level: SolarSurplusLevel | None = None,
    value_kwh: float | None = None,
) -> tuple[SolarSurplusTransition, ...]:
    """Return the surplus window edge between ``previous_now`` and ``now``."""
    _require_moments(previous, previous_now, now)
    if level is None and value_kwh is None:
        msg = "a level or value_kwh criterion is required"
        raise EngieBeInvalidArgumentsError(msg)
    if level is not None:
        _require_known_level(level)
    if value_kwh is not None:
        _require_positive(value_kwh, name="value_kwh")
    pair = _covering_slots(previous, current, previous_now, now)
    if pair is None:
        return ()
    previous_slot, current_slot = pair
    was_in = _criterion_state(previous_slot, level=level, value_kwh=value_kwh)
    is_in = _criterion_state(current_slot, level=level, value_kwh=value_kwh)
    if was_in is None or is_in is None:
        return ()
    if is_in == was_in:
        return ()
    kind = (
        SolarSurplusTransitionKind.WINDOW_STARTED
        if is_in
        else SolarSurplusTransitionKind.WINDOW_ENDED
    )
    return (
        SolarSurplusTransition(
            kind=kind,
            slot=current_slot,
            previous_slot=previous_slot,
            level=level,
            value_kwh=value_kwh,
        ),
    )
