"""Tests for the pure rule-evaluation functions in aioengiebelgium.evaluation."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from aioengiebelgium.const import SolarSurplusLevel
from aioengiebelgium.evaluation import (
    EpexTransitionKind,
    HappyHourTransition,
    HappyHourTransitionKind,
    SolarSurplusTransitionKind,
    SupplierPriceTransitionKind,
    epex_block,
    epex_block_transitions,
    epex_in_block,
    epex_price_above,
    epex_price_below,
    epex_slot_transitions,
    epex_threshold_transitions,
    happy_hour_transitions,
    solar_surplus_available,
    solar_surplus_level_at_least,
    solar_surplus_level_transitions,
    solar_surplus_value_at_least,
    solar_surplus_value_transitions,
    solar_surplus_window_transitions,
    supplier_price_above,
    supplier_price_below,
    supplier_price_threshold_transitions,
    supplier_price_transitions,
)
from aioengiebelgium.exceptions import EngieBeInvalidArgumentsError
from aioengiebelgium.models import (
    ActiveTouPrice,
    EpexPayload,
    EpexSlot,
    HappyHourEvent,
    HappyHourWindow,
    SolarSurplusDay,
    SolarSurplusForecasts,
    SolarSurplusSlot,
)

_BRUSSELS = ZoneInfo("Europe/Brussels")
_START = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
_NOW = datetime(2026, 5, 4, 12, 30, tzinfo=UTC)


def _epex_payload(
    values: Sequence[float], start: datetime = _START, *, duration_minutes: int = 60
) -> EpexPayload:
    return EpexPayload(
        slots=tuple(
            EpexSlot(
                start=start + timedelta(minutes=i * duration_minutes),
                end=start + timedelta(minutes=(i + 1) * duration_minutes),
                value_eur_per_kwh=value,
            )
            for i, value in enumerate(values)
        )
    )


def _slot_at(index: int, start: datetime = _START, *, duration_minutes: int = 60) -> EpexSlot:
    return EpexSlot(
        start=start + timedelta(minutes=index * duration_minutes),
        end=start + timedelta(minutes=(index + 1) * duration_minutes),
        value_eur_per_kwh=0.0,
    )


def _window(start: datetime, *, hours: float = 2.0) -> HappyHourWindow:
    return HappyHourWindow(start=start, end=start + timedelta(hours=hours))


def _solar_slot(
    start: datetime, *, value: float | None = None, level: str | None = None
) -> SolarSurplusSlot:
    return SolarSurplusSlot(start_time=start, value=value, level=level)


def _solar(*slots: SolarSurplusSlot) -> SolarSurplusForecasts:
    return SolarSurplusForecasts(forecasts=(SolarSurplusDay(forecast_date=None, details=slots),))


def _price(slot_code: str = "peak", value: float | None = 0.20) -> ActiveTouPrice:
    return ActiveTouPrice(slot_code=slot_code, price_value=value, price_value_excl_vat=0.17)


def _solar_at(
    index: int,
    value: float | None = None,
    level: str | None = None,
) -> SolarSurplusForecasts:
    return _solar(_solar_slot(_START + timedelta(hours=index), value=value, level=level))


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda now: happy_hour_transitions(None, HappyHourEvent(), now, previous_now=now),
            id="happy_hour",
        ),
        pytest.param(
            lambda now: epex_threshold_transitions(
                None,
                _epex_payload((0.10,)),
                now,
                previous_now=now,
                threshold_eur_per_kwh=0.08,
                direction="below",
            ),
            id="epex_threshold",
        ),
        pytest.param(
            lambda now: epex_slot_transitions(None, _epex_payload((0.10,)), now, previous_now=now),
            id="epex_slot",
        ),
        pytest.param(
            lambda now: epex_block_transitions(
                None, _epex_payload((0.10, 0.05)), now, previous_now=now, block_slots=2
            ),
            id="epex_block",
        ),
        pytest.param(
            lambda now: solar_surplus_level_transitions(
                None,
                _solar_at(0, level="low_surplus"),
                now,
                previous_now=now,
                level=SolarSurplusLevel.LOW_SURPLUS,
                direction="rose",
            ),
            id="solar_level",
        ),
        pytest.param(
            lambda now: solar_surplus_value_transitions(
                None,
                _solar_at(0, value=1.0),
                now,
                previous_now=now,
                value_kwh=0.5,
                direction="above",
            ),
            id="solar_value",
        ),
        pytest.param(
            lambda now: solar_surplus_window_transitions(
                None,
                _solar_at(0, level="low_surplus"),
                now,
                previous_now=now,
                level=SolarSurplusLevel.LOW_SURPLUS,
            ),
            id="solar_window",
        ),
    ],
)
def test_transitions_without_baseline_never_fire(invoke: Callable[[datetime], object]) -> None:
    assert invoke(_NOW) == ()


def test_epex_price_below_true_under_threshold() -> None:
    payload = _epex_payload((0.05,))
    assert epex_price_below(payload, threshold_eur_per_kwh=0.08, now=_NOW) is True


def test_epex_price_below_false_at_or_above_threshold() -> None:
    payload = _epex_payload((0.08,))
    assert epex_price_below(payload, threshold_eur_per_kwh=0.08, now=_NOW) is False
    payload = _epex_payload((0.10,))
    assert epex_price_below(payload, threshold_eur_per_kwh=0.08, now=_NOW) is False


def test_epex_price_below_false_without_covering_slot() -> None:
    payload = _epex_payload((0.05,), start=_START + timedelta(hours=2))
    assert epex_price_below(payload, threshold_eur_per_kwh=0.08, now=_NOW) is False


def test_epex_price_above_true_over_threshold() -> None:
    payload = _epex_payload((0.10,))
    assert epex_price_above(payload, threshold_eur_per_kwh=0.08, now=_NOW) is True


def test_epex_price_above_false_at_or_below_threshold() -> None:
    payload = _epex_payload((0.08,))
    assert epex_price_above(payload, threshold_eur_per_kwh=0.08, now=_NOW) is False
    payload = _epex_payload((0.05,))
    assert epex_price_above(payload, threshold_eur_per_kwh=0.08, now=_NOW) is False


def test_epex_price_above_false_without_covering_slot() -> None:
    payload = _epex_payload((0.10,), start=_START + timedelta(hours=2))
    assert epex_price_above(payload, threshold_eur_per_kwh=0.08, now=_NOW) is False


def test_epex_block_returns_cheapest_run() -> None:
    payload = _epex_payload((0.20, 0.05, 0.06, 0.20))
    block = epex_block(payload, block_slots=2)
    assert block is not None
    assert block.start == _START + timedelta(hours=1)
    assert block.end == _START + timedelta(hours=3)
    assert block.slots == (payload.slots[1], payload.slots[2])
    assert block.average_value_eur_per_kwh == pytest.approx(0.055)


def test_epex_block_returns_dearest_run() -> None:
    payload = _epex_payload((0.05, 0.20, 0.10))
    block = epex_block(payload, block_slots=2, dearest=True)
    assert block is not None
    assert block.start == _START + timedelta(hours=1)
    assert block.average_value_eur_per_kwh == pytest.approx(0.15)


def test_epex_block_resolves_ties_to_earliest_run() -> None:
    payload = _epex_payload((0.05, 0.10, 0.10, 0.05))
    block = epex_block(payload, block_slots=2)
    assert block is not None
    assert block.start == _START


def test_epex_block_returns_none_when_payload_too_short() -> None:
    assert epex_block(_epex_payload((0.05,)), block_slots=2) is None
    assert epex_block(EpexPayload(), block_slots=1) is None


def test_epex_block_returns_none_when_no_contiguous_run() -> None:
    first = EpexSlot(start=_START, end=_START + timedelta(hours=1), value_eur_per_kwh=0.05)
    second = EpexSlot(
        start=_START + timedelta(hours=3),
        end=_START + timedelta(hours=4),
        value_eur_per_kwh=0.05,
    )
    assert epex_block(EpexPayload(slots=(first, second)), block_slots=2) is None


def test_epex_block_runs_break_at_gaps() -> None:
    gapped_cheap = EpexSlot(start=_START, end=_START + timedelta(hours=1), value_eur_per_kwh=0.02)
    gapped_dear = EpexSlot(
        start=_START + timedelta(hours=3),
        end=_START + timedelta(hours=4),
        value_eur_per_kwh=0.30,
    )
    contiguous = _epex_payload((0.10, 0.10), _START + timedelta(hours=4))
    payload = EpexPayload(slots=(gapped_cheap, gapped_dear, *contiguous.slots))
    block = epex_block(payload, block_slots=2)
    assert block is not None
    assert block.start == _START + timedelta(hours=4)
    assert block.end == _START + timedelta(hours=6)
    assert block.average_value_eur_per_kwh == pytest.approx(0.10)


def test_epex_block_tie_break_is_order_independent() -> None:
    payload = _epex_payload((0.1, 0.2, 0.3, 0.3, 0.2, 0.1))
    block = epex_block(payload, block_slots=3)
    assert block is not None
    assert block.start == _START
    assert block.slots == payload.slots[:3]
    assert block.average_value_eur_per_kwh == pytest.approx(0.2)


def test_epex_in_block_false_for_now_inside_a_gap() -> None:
    first = EpexSlot(start=_START, end=_START + timedelta(hours=1), value_eur_per_kwh=0.05)
    second = EpexSlot(
        start=_START + timedelta(hours=3),
        end=_START + timedelta(hours=4),
        value_eur_per_kwh=0.05,
    )
    payload = EpexPayload(slots=(first, second))
    now = _START + timedelta(hours=1, minutes=30)
    assert payload.slot_covering(now) is None
    assert epex_block(payload, block_slots=2) is None
    assert epex_in_block(payload, block_slots=2, now=now) is False


def test_epex_in_block_membership() -> None:
    payload = _epex_payload((0.20, 0.05, 0.06, 0.20))
    assert (
        epex_in_block(payload, block_slots=2, now=_START + timedelta(hours=1, minutes=30)) is True
    )
    assert epex_in_block(payload, block_slots=2, now=_START + timedelta(hours=1)) is True
    assert epex_in_block(payload, block_slots=2, now=_START + timedelta(hours=3)) is False
    assert epex_in_block(payload, block_slots=2, now=_START) is False


def test_epex_in_block_false_when_payload_too_short() -> None:
    assert epex_in_block(_epex_payload((0.05,)), block_slots=2, now=_NOW) is False


def test_supplier_price_below_membership() -> None:
    assert supplier_price_below(_price(value=0.10), threshold_eur_per_kwh=0.15) is True
    assert supplier_price_below(_price(value=0.15), threshold_eur_per_kwh=0.15) is False
    assert supplier_price_below(_price(value=0.20), threshold_eur_per_kwh=0.15) is False
    assert supplier_price_below(_price(value=None), threshold_eur_per_kwh=0.15) is False


def test_supplier_price_above_membership() -> None:
    assert supplier_price_above(_price(value=0.20), threshold_eur_per_kwh=0.15) is True
    assert supplier_price_above(_price(value=0.15), threshold_eur_per_kwh=0.15) is False
    assert supplier_price_above(_price(value=0.10), threshold_eur_per_kwh=0.15) is False
    assert supplier_price_above(_price(value=None), threshold_eur_per_kwh=0.15) is False


@pytest.mark.parametrize(
    ("level", "value", "expected"),
    [
        pytest.param("minimal_surplus", None, True, id="minimal_level"),
        pytest.param("low_surplus", None, True, id="low_level"),
        pytest.param("high_surplus", None, True, id="high_level"),
        pytest.param("no_surplus", None, False, id="no_surplus_level"),
        pytest.param("no_data", None, False, id="no_data_level"),
        pytest.param(None, None, False, id="none_level"),
        pytest.param("bogus", None, False, id="unknown_level"),
        pytest.param(None, 0.5, True, id="positive_value"),
        pytest.param(None, 0.0, False, id="zero_value"),
        pytest.param(None, -0.5, False, id="negative_value"),
        pytest.param("high_surplus", -0.5, True, id="negative_value_good_level"),
        pytest.param("no_surplus", 0.5, True, id="value_outweighs_level"),
        pytest.param("no_surplus", 0.0, False, id="zero_value_no_surplus_level"),
    ],
)
def test_solar_surplus_available(
    level: str | None,
    value: float | None,
    expected: bool,  # noqa: FBT001
) -> None:
    forecasts = _solar_at(0, value=value, level=level)
    assert solar_surplus_available(forecasts, now=_NOW) is expected


def test_solar_surplus_available_false_without_covering_slot() -> None:
    forecasts = _solar(_solar_slot(_START + timedelta(hours=2), value=1.0, level="high_surplus"))
    assert solar_surplus_available(forecasts, now=_NOW) is False


@pytest.mark.parametrize(
    ("slot_level", "expected"),
    [
        pytest.param("high_surplus", True, id="above"),
        pytest.param("low_surplus", True, id="equal"),
        pytest.param("minimal_surplus", False, id="below"),
        pytest.param("no_surplus", False, id="bottom"),
        pytest.param("no_data", False, id="no_data"),
        pytest.param(None, False, id="none_level"),
        pytest.param("bogus", False, id="unknown_level"),
    ],
)
def test_solar_surplus_level_at_least(slot_level: str | None, expected: bool) -> None:  # noqa: FBT001
    forecasts = _solar_at(0, level=slot_level)
    assert (
        solar_surplus_level_at_least(forecasts, level=SolarSurplusLevel.LOW_SURPLUS, now=_NOW)
        is expected
    )


def test_solar_surplus_level_at_least_false_without_covering_slot() -> None:
    forecasts = _solar(_solar_slot(_START + timedelta(hours=2), level="high_surplus"))
    assert (
        solar_surplus_level_at_least(forecasts, level=SolarSurplusLevel.LOW_SURPLUS, now=_NOW)
        is False
    )


def test_solar_surplus_value_at_least_membership() -> None:
    assert solar_surplus_value_at_least(_solar_at(0, value=0.5), value_kwh=0.5, now=_NOW) is True
    assert solar_surplus_value_at_least(_solar_at(0, value=0.4), value_kwh=0.5, now=_NOW) is False
    assert solar_surplus_value_at_least(_solar_at(0, value=None), value_kwh=0.5, now=_NOW) is False
    forecasts = _solar(_solar_slot(_START + timedelta(hours=2), value=1.0))
    assert solar_surplus_value_at_least(forecasts, value_kwh=0.5, now=_NOW) is False


def test_happy_hour_fires_as_the_clock_passes_an_announced_window() -> None:
    """One unchanged fetch reports the start and the end of a window announced earlier."""
    window = _window(_START)
    event = HappyHourEvent(windows=(window,))
    before = _START - timedelta(minutes=5)
    inside = _START + timedelta(minutes=5)
    after = _START + timedelta(hours=2)
    assert happy_hour_transitions(event, event, inside, previous_now=before) == (
        HappyHourTransition(HappyHourTransitionKind.STARTED, window),
    )
    assert happy_hour_transitions(event, event, after, previous_now=inside) == (
        HappyHourTransition(HappyHourTransitionKind.ENDED, window),
    )


def test_happy_hour_jump_to_a_later_window_ends_one_and_starts_the_other() -> None:
    first = _window(_START)
    second = _window(_START + timedelta(days=1))
    event = HappyHourEvent(windows=(first, second))
    inside_first = _START + timedelta(minutes=5)
    inside_second = inside_first + timedelta(days=1)
    assert happy_hour_transitions(event, event, inside_second, previous_now=inside_first) == (
        HappyHourTransition(HappyHourTransitionKind.ENDED, first),
        HappyHourTransition(HappyHourTransitionKind.STARTED, second),
    )


def test_epex_jump_to_a_later_block_ends_one_and_starts_the_other() -> None:
    first = _epex_payload((0.05, 0.20))
    second = EpexPayload(
        slots=tuple(
            EpexSlot(
                start=slot.start + timedelta(days=1),
                end=slot.end + timedelta(days=1),
                value_eur_per_kwh=slot.value_eur_per_kwh,
            )
            for slot in first.slots
        )
    )
    ended, started = epex_block_transitions(
        first, second, _NOW + timedelta(days=1), previous_now=_NOW, block_slots=1
    )
    assert ended.kind is EpexTransitionKind.CHEAPEST_BLOCK_ENDED
    assert ended.block == epex_block(first, block_slots=1)
    assert started.kind is EpexTransitionKind.CHEAPEST_BLOCK_STARTED
    assert started.block == epex_block(second, block_slots=1)


def test_back_to_back_happy_hours_count_as_one() -> None:
    first = _window(_START)
    second = _window(first.end)
    event = HappyHourEvent(windows=(first, second))
    before_end = first.end - timedelta(minutes=5)
    assert happy_hour_transitions(event, event, first.end, previous_now=before_end) == ()


def test_touching_epex_blocks_fire_both_edges() -> None:
    first = _epex_payload((0.05, 0.20))
    second = _epex_payload((0.20, 0.05))
    boundary = _START + timedelta(hours=1)
    kinds = [
        transition.kind
        for transition in epex_block_transitions(
            first, second, boundary, previous_now=_NOW, block_slots=1
        )
    ]
    assert kinds == [
        EpexTransitionKind.CHEAPEST_BLOCK_ENDED,
        EpexTransitionKind.CHEAPEST_BLOCK_STARTED,
    ]


def test_check_times_are_ordered_across_the_repeated_hour() -> None:
    """The second 02:10 of the night the clocks go back is later than the first 02:50."""
    tz = ZoneInfo("Europe/Brussels")
    first = datetime(2026, 10, 25, 2, 50, tzinfo=tz)
    second = datetime(2026, 10, 25, 2, 10, tzinfo=tz, fold=1)
    event = HappyHourEvent()
    assert happy_hour_transitions(event, event, second, previous_now=first) == ()
    with pytest.raises(EngieBeInvalidArgumentsError, match="must not be after now"):
        happy_hour_transitions(event, event, first, previous_now=second)


def test_first_check_without_a_baseline_is_accepted() -> None:
    event = HappyHourEvent(windows=(_window(_START),))
    assert happy_hour_transitions(None, event, _NOW, previous_now=None) == ()
    with pytest.raises(EngieBeInvalidArgumentsError, match="timezone-aware"):
        happy_hour_transitions(None, event, _NOW.replace(tzinfo=None), previous_now=None)


def test_happy_hour_missed_between_two_checks_stays_silent() -> None:
    event = HappyHourEvent(windows=(_window(_START),))
    before = _START - timedelta(minutes=5)
    after = _START + timedelta(hours=2, minutes=5)
    assert happy_hour_transitions(event, event, after, previous_now=before) == ()


def test_unchanged_epex_day_fires_each_transition_once() -> None:
    """Polling one unchanged day reports every slot, crossing and block edge exactly once."""
    payload = _epex_payload((0.20, 0.05, 0.06, 0.20))
    polls = [_START + timedelta(minutes=10 * step) for step in range(24)]
    kinds: list[EpexTransitionKind] = []
    for previous_now, now in pairwise(polls):
        found = (
            *epex_slot_transitions(payload, payload, now, previous_now=previous_now),
            *epex_threshold_transitions(
                payload,
                payload,
                now,
                previous_now=previous_now,
                threshold_eur_per_kwh=0.10,
                direction="below",
            ),
            *epex_threshold_transitions(
                payload,
                payload,
                now,
                previous_now=previous_now,
                threshold_eur_per_kwh=0.10,
                direction="above",
            ),
            *epex_block_transitions(
                payload, payload, now, previous_now=previous_now, block_slots=2
            ),
        )
        kinds.extend(transition.kind for transition in found)
    assert kinds == [
        EpexTransitionKind.SLOT_CHANGED,
        EpexTransitionKind.PRICE_CROSSED_BELOW,
        EpexTransitionKind.CHEAPEST_BLOCK_STARTED,
        EpexTransitionKind.SLOT_CHANGED,
        EpexTransitionKind.SLOT_CHANGED,
        EpexTransitionKind.PRICE_CROSSED_ABOVE,
        EpexTransitionKind.CHEAPEST_BLOCK_ENDED,
    ]


def test_solar_transitions_fire_as_the_clock_passes_a_slot() -> None:
    forecasts = _solar(
        _solar_slot(_START, value=0.1, level="no_surplus"),
        _solar_slot(_START + timedelta(hours=1), value=0.9, level="high_surplus"),
    )
    later = _NOW + timedelta(hours=1)
    (level,) = solar_surplus_level_transitions(
        forecasts,
        forecasts,
        later,
        previous_now=_NOW,
        level=SolarSurplusLevel.LOW_SURPLUS,
        direction="rose",
    )
    (value,) = solar_surplus_value_transitions(
        forecasts, forecasts, later, previous_now=_NOW, value_kwh=0.5, direction="above"
    )
    (window,) = solar_surplus_window_transitions(
        forecasts, forecasts, later, previous_now=_NOW, value_kwh=0.5
    )
    assert level.kind is SolarSurplusTransitionKind.LEVEL_ROSE
    assert value.kind is SolarSurplusTransitionKind.VALUE_CROSSED_ABOVE
    assert window.kind is SolarSurplusTransitionKind.WINDOW_STARTED
    assert window.previous_slot == forecasts.all_slots()[0]
    assert window.slot == forecasts.all_slots()[1]


@pytest.mark.parametrize(
    ("previous_now", "message"),
    [
        pytest.param(None, "previous_now is required", id="missing"),
        pytest.param(_NOW + timedelta(seconds=1), "must not be after now", id="after_now"),
        pytest.param(_NOW.replace(tzinfo=None), "timezone-aware", id="naive"),
    ],
)
def test_unusable_previous_now_raises(previous_now: datetime | None, message: str) -> None:
    event = HappyHourEvent()
    with pytest.raises(EngieBeInvalidArgumentsError, match=message):
        happy_hour_transitions(event, event, _NOW, previous_now=previous_now)


def test_happy_hour_started_at_window_boundary() -> None:
    window = _window(_START)
    previous = HappyHourEvent()
    current = HappyHourEvent(windows=(window,))
    transitions = happy_hour_transitions(previous, current, _START, previous_now=_START)
    assert transitions == (HappyHourTransition(HappyHourTransitionKind.STARTED, window),)


def test_happy_hour_ended_at_window_boundary() -> None:
    window = _window(_START)
    previous = HappyHourEvent(windows=(window,))
    current = HappyHourEvent()
    now = _START + timedelta(hours=1)
    transitions = happy_hour_transitions(previous, current, now, previous_now=now)
    assert transitions == (HappyHourTransition(HappyHourTransitionKind.ENDED, window),)


def test_happy_hour_active_at_attach_never_fires() -> None:
    window = _window(_START)
    previous = HappyHourEvent(windows=(window,))
    transitions = happy_hour_transitions(previous, previous, _NOW, previous_now=_NOW)
    assert transitions == ()


def test_happy_hour_inactive_at_attach_never_fires() -> None:
    previous = HappyHourEvent()
    transitions = happy_hour_transitions(previous, previous, _NOW, previous_now=_NOW)
    assert transitions == ()


def test_happy_hour_empty_successful_fetch_ends_active_window() -> None:
    window = _window(_START)
    previous = HappyHourEvent(windows=(window,))
    transitions = happy_hour_transitions(
        previous, HappyHourEvent(windows=()), _NOW, previous_now=_NOW
    )
    assert transitions == (HappyHourTransition(HappyHourTransitionKind.ENDED, window),)


def test_happy_hour_overlapping_windows_collapse_to_any_active() -> None:
    """Overlap keeps the any-active outcome stable, and a start carries the covering window."""
    first = _window(_START, hours=3.0)
    second = _window(_START + timedelta(hours=2), hours=2.0)
    now = _START + timedelta(hours=2, minutes=30)
    previous = HappyHourEvent(windows=(first, second))
    current = HappyHourEvent(windows=(second,))
    assert happy_hour_transitions(previous, current, now, previous_now=now) == ()
    started = happy_hour_transitions(HappyHourEvent(), current, now, previous_now=now)
    assert started == (HappyHourTransition(HappyHourTransitionKind.STARTED, second),)


def test_happy_hour_ended_across_fall_back_dst() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 10, 25, 1, 0, tzinfo=_BRUSSELS),
        end=datetime(2026, 10, 25, 3, 30, tzinfo=_BRUSSELS),
    )
    now = datetime(2026, 10, 25, 2, 45, tzinfo=_BRUSSELS)
    transitions = happy_hour_transitions(
        HappyHourEvent(windows=(window,)), HappyHourEvent(windows=()), now, previous_now=now
    )
    assert transitions == (HappyHourTransition(HappyHourTransitionKind.ENDED, window),)


def test_epex_threshold_crossed_below() -> None:
    previous = _epex_payload((0.10,))
    current = _epex_payload((0.05,))
    transitions = epex_threshold_transitions(
        previous, current, _NOW, previous_now=_NOW, threshold_eur_per_kwh=0.08, direction="below"
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is EpexTransitionKind.PRICE_CROSSED_BELOW
    assert transition.slot == current.slots[0]
    assert transition.previous_slot == previous.slots[0]
    assert transition.threshold_eur_per_kwh == 0.08


def test_epex_threshold_crossed_above() -> None:
    previous = _epex_payload((0.05,))
    current = _epex_payload((0.10,))
    transitions = epex_threshold_transitions(
        previous, current, _NOW, previous_now=_NOW, threshold_eur_per_kwh=0.08, direction="above"
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is EpexTransitionKind.PRICE_CROSSED_ABOVE
    assert transition.slot == current.slots[0]
    assert transition.previous_slot == previous.slots[0]


def test_epex_threshold_at_exact_threshold_never_fires() -> None:
    previous = _epex_payload((0.08,))
    current = _epex_payload((0.08,))
    assert (
        epex_threshold_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            threshold_eur_per_kwh=0.08,
            direction="below",
        )
        == ()
    )
    assert (
        epex_threshold_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            threshold_eur_per_kwh=0.08,
            direction="above",
        )
        == ()
    )


def test_epex_threshold_no_crossing_stays_silent() -> None:
    previous = _epex_payload((0.05,))
    current = _epex_payload((0.06,))
    assert (
        epex_threshold_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            threshold_eur_per_kwh=0.08,
            direction="below",
        )
        == ()
    )
    previous = _epex_payload((0.10,))
    current = _epex_payload((0.11,))
    assert (
        epex_threshold_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            threshold_eur_per_kwh=0.08,
            direction="above",
        )
        == ()
    )


def test_epex_threshold_crossed_below_quarter_hourly() -> None:
    previous = _epex_payload((0.10, 0.10), duration_minutes=15)
    current = _epex_payload((0.10, 0.05), duration_minutes=15)
    now = _START + timedelta(minutes=22)
    transitions = epex_threshold_transitions(
        previous, current, now, previous_now=now, threshold_eur_per_kwh=0.08, direction="below"
    )
    assert len(transitions) == 1
    assert transitions[0].kind is EpexTransitionKind.PRICE_CROSSED_BELOW
    assert transitions[0].slot == current.slots[1]
    assert transitions[0].previous_slot == previous.slots[1]


def test_epex_threshold_crossed_above_quarter_hourly() -> None:
    previous = _epex_payload((0.05, 0.05), duration_minutes=15)
    current = _epex_payload((0.05, 0.12), duration_minutes=15)
    now = _START + timedelta(minutes=22)
    transitions = epex_threshold_transitions(
        previous, current, now, previous_now=now, threshold_eur_per_kwh=0.08, direction="above"
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is EpexTransitionKind.PRICE_CROSSED_ABOVE
    assert transition.slot == current.slots[1]
    assert transition.previous_slot == previous.slots[1]


def test_epex_threshold_unknown_without_covering_slot() -> None:
    previous = _epex_payload((0.10,), start=_START + timedelta(hours=2))
    current = _epex_payload((0.05,))
    assert (
        epex_threshold_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            threshold_eur_per_kwh=0.08,
            direction="below",
        )
        == ()
    )
    assert (
        epex_threshold_transitions(
            _epex_payload((0.10,)),
            previous,
            _NOW,
            previous_now=_NOW,
            threshold_eur_per_kwh=0.08,
            direction="below",
        )
        == ()
    )


def test_epex_slot_changed_on_rollover_to_an_equal_price() -> None:
    payload = _epex_payload((0.10, 0.10))
    (transition,) = epex_slot_transitions(
        payload, payload, _START + timedelta(hours=1), previous_now=_NOW
    )
    assert transition.kind is EpexTransitionKind.SLOT_CHANGED
    assert transition.previous_slot == payload.slots[0]
    assert transition.slot == payload.slots[1]


def test_epex_block_ends_at_its_exact_end() -> None:
    payload = _epex_payload((0.20, 0.05, 0.06, 0.20))
    end = _START + timedelta(hours=3)
    (transition,) = epex_block_transitions(
        payload, payload, end, previous_now=end - timedelta(seconds=1), block_slots=2
    )
    assert transition.kind is EpexTransitionKind.CHEAPEST_BLOCK_ENDED


def test_epex_slot_changed_on_price_revision_only() -> None:
    """An unchanged covering slot stays silent, a revised price for it fires."""
    previous = _epex_payload((0.10, 0.10))
    current = _epex_payload((0.10, 0.10))
    now = _START + timedelta(hours=1, minutes=30)
    transitions = epex_slot_transitions(previous, current, now, previous_now=now)
    assert transitions == ()
    revised = _epex_payload((0.10, 0.12))
    transitions = epex_slot_transitions(previous, revised, now, previous_now=now)
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is EpexTransitionKind.SLOT_CHANGED
    assert transition.slot == revised.slots[1]
    assert transition.previous_slot == previous.slots[1]


def test_epex_slot_changed_on_price_revision_within_same_start() -> None:
    previous = _epex_payload((0.10,))
    current = _epex_payload((0.12,))
    transitions = epex_slot_transitions(previous, current, _NOW, previous_now=_NOW)
    assert len(transitions) == 1
    assert transitions[0].kind is EpexTransitionKind.SLOT_CHANGED
    assert transitions[0].slot == current.slots[0]


def test_epex_slot_unknown_without_covering_slot() -> None:
    previous = _epex_payload((0.10,), start=_START + timedelta(hours=2))
    current = _epex_payload((0.05,))
    assert epex_slot_transitions(previous, current, _NOW, previous_now=_NOW) == ()
    assert epex_slot_transitions(current, previous, _NOW, previous_now=_NOW) == ()


def test_epex_block_started_and_ended() -> None:
    covering = _epex_payload((0.20, 0.05, 0.06, 0.20))
    elsewhere = _epex_payload((0.30, 0.40, 0.05, 0.05, 0.30, 0.40))
    now = _START + timedelta(hours=1, minutes=30)

    started = epex_block_transitions(elsewhere, covering, now, previous_now=now, block_slots=2)
    assert len(started) == 1
    transition = started[0]
    assert transition.kind is EpexTransitionKind.CHEAPEST_BLOCK_STARTED
    assert transition.block is not None
    assert transition.block.start == _START + timedelta(hours=1)
    assert transition.block.end == _START + timedelta(hours=3)
    assert transition.slot == covering.slots[1]
    assert transition.previous_slot == elsewhere.slots[1]

    ended = epex_block_transitions(covering, elsewhere, now, previous_now=now, block_slots=2)
    assert len(ended) == 1
    transition = ended[0]
    assert transition.kind is EpexTransitionKind.CHEAPEST_BLOCK_ENDED
    assert transition.block is not None
    assert transition.block.start == _START + timedelta(hours=1)


def test_epex_block_unknown_when_current_payload_has_only_gapped_runs() -> None:
    previous = _epex_payload((0.20, 0.05, 0.06, 0.20))
    first = EpexSlot(start=_START, end=_START + timedelta(hours=1), value_eur_per_kwh=0.05)
    second = EpexSlot(
        start=_START + timedelta(hours=3),
        end=_START + timedelta(hours=4),
        value_eur_per_kwh=0.05,
    )
    current = EpexPayload(slots=(first, second))
    now = _START + timedelta(hours=1, minutes=30)
    assert epex_block_transitions(previous, current, now, previous_now=now, block_slots=2) == ()
    assert epex_block_transitions(current, previous, now, previous_now=now, block_slots=2) == ()


def test_epex_dearest_block_started_and_ended() -> None:
    covering = _epex_payload((0.05, 0.30, 0.29, 0.05))
    elsewhere = _epex_payload((0.30, 0.05, 0.40, 0.41, 0.05, 0.05))
    now = _START + timedelta(hours=1, minutes=30)

    started = epex_block_transitions(
        elsewhere, covering, now, previous_now=now, block_slots=2, dearest=True
    )
    assert len(started) == 1
    transition = started[0]
    assert transition.kind is EpexTransitionKind.DEAREST_BLOCK_STARTED
    assert transition.block is not None
    assert transition.block.start == _START + timedelta(hours=1)
    assert transition.block.end == _START + timedelta(hours=3)
    assert transition.slot == covering.slots[1]
    assert transition.previous_slot == elsewhere.slots[1]

    ended = epex_block_transitions(
        covering, elsewhere, now, previous_now=now, block_slots=2, dearest=True
    )
    assert len(ended) == 1
    transition = ended[0]
    assert transition.kind is EpexTransitionKind.DEAREST_BLOCK_ENDED
    assert transition.block is not None
    assert transition.block.start == _START + timedelta(hours=1)
    assert transition.block.end == _START + timedelta(hours=3)


def test_epex_block_shift_while_inside_does_not_refire() -> None:
    previous = _epex_payload((0.20, 0.05, 0.06, 0.20))
    current = _epex_payload((0.20, 0.04, 0.07, 0.20))
    now = _START + timedelta(hours=1, minutes=30)
    assert epex_block_transitions(previous, current, now, previous_now=now, block_slots=2) == ()


def test_epex_block_unchanged_outside_does_not_fire() -> None:
    previous = _epex_payload((0.30, 0.40, 0.05, 0.05, 0.30, 0.40))
    current = _epex_payload((0.31, 0.41, 0.05, 0.05, 0.31, 0.41))
    now = _START + timedelta(hours=1, minutes=30)
    assert epex_block_transitions(previous, current, now, previous_now=now, block_slots=2) == ()


def test_epex_block_unknown_when_payload_too_short() -> None:
    short = _epex_payload((0.10,))
    long_enough = _epex_payload((0.10, 0.05))
    now = _START
    assert epex_block_transitions(short, long_enough, now, previous_now=now, block_slots=2) == ()
    assert epex_block_transitions(long_enough, short, now, previous_now=now, block_slots=2) == ()


def test_epex_block_stays_silent_when_fetch_no_longer_covers_now() -> None:
    previous = _epex_payload((0.20, 0.05, 0.06, 0.20))
    tomorrow = _START + timedelta(days=1)
    current = _epex_payload((0.05, 0.05, 0.30), tomorrow)
    now = _START + timedelta(hours=1, minutes=30)
    assert epex_block_transitions(previous, current, now, previous_now=now, block_slots=2) == ()


def test_supplier_transitions_without_baseline_never_fire() -> None:
    current = _price(value=0.10)
    assert supplier_price_transitions(None, current) == ()
    assert (
        supplier_price_threshold_transitions(
            None, current, threshold_eur_per_kwh=0.15, direction="below"
        )
        == ()
    )


def test_supplier_price_changed_on_code_rollover() -> None:
    previous = _price(slot_code="peak", value=0.20)
    current = _price(slot_code="offpeak", value=0.20)
    transitions = supplier_price_transitions(previous, current)
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is SupplierPriceTransitionKind.PRICE_CHANGED
    assert transition.active is current
    assert transition.previous is previous


def test_supplier_price_changed_on_price_revision_under_same_code() -> None:
    previous = _price(slot_code="peak", value=0.20)
    current = _price(slot_code="peak", value=0.25)
    transitions = supplier_price_transitions(previous, current)
    assert len(transitions) == 1
    assert transitions[0].kind is SupplierPriceTransitionKind.PRICE_CHANGED


def test_supplier_price_unchanged_stays_silent() -> None:
    previous = _price(slot_code="peak", value=0.20)
    current = _price(slot_code="peak", value=0.20)
    assert supplier_price_transitions(previous, current) == ()


def test_supplier_price_none_price_is_unknown_under_equal_codes() -> None:
    previous = _price(slot_code="peak", value=0.20)
    unknown_current = _price(slot_code="peak", value=None)
    assert supplier_price_transitions(previous, unknown_current) == ()
    unknown_previous = _price(slot_code="peak", value=None)
    assert supplier_price_transitions(unknown_previous, previous) == ()


def test_supplier_price_code_change_fires_despite_none_price() -> None:
    previous = _price(slot_code="peak", value=None)
    current = _price(slot_code="offpeak", value=None)
    transitions = supplier_price_transitions(previous, current)
    assert len(transitions) == 1
    assert transitions[0].kind is SupplierPriceTransitionKind.PRICE_CHANGED


def test_supplier_price_threshold_crossed_below() -> None:
    previous = _price(value=0.20)
    current = _price(value=0.10)
    transitions = supplier_price_threshold_transitions(
        previous, current, threshold_eur_per_kwh=0.15, direction="below"
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is SupplierPriceTransitionKind.PRICE_CROSSED_BELOW
    assert transition.active is current
    assert transition.previous is previous
    assert transition.threshold_eur_per_kwh == 0.15


def test_supplier_price_threshold_crossed_above() -> None:
    previous = _price(value=0.10)
    current = _price(value=0.20)
    transitions = supplier_price_threshold_transitions(
        previous, current, threshold_eur_per_kwh=0.15, direction="above"
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SupplierPriceTransitionKind.PRICE_CROSSED_ABOVE


def test_supplier_price_threshold_at_exact_threshold_never_fires() -> None:
    previous = _price(value=0.15)
    current = _price(value=0.15)
    assert (
        supplier_price_threshold_transitions(
            previous, current, threshold_eur_per_kwh=0.15, direction="below"
        )
        == ()
    )
    assert (
        supplier_price_threshold_transitions(
            previous, current, threshold_eur_per_kwh=0.15, direction="above"
        )
        == ()
    )


def test_supplier_price_threshold_no_crossing_stays_silent() -> None:
    previous = _price(value=0.10)
    current = _price(value=0.11)
    assert (
        supplier_price_threshold_transitions(
            previous, current, threshold_eur_per_kwh=0.15, direction="below"
        )
        == ()
    )
    previous = _price(value=0.20)
    current = _price(value=0.21)
    assert (
        supplier_price_threshold_transitions(
            previous, current, threshold_eur_per_kwh=0.15, direction="above"
        )
        == ()
    )


def test_supplier_price_threshold_none_price_is_unknown() -> None:
    previous = _price(value=0.20)
    unknown = _price(value=None)
    current = _price(value=0.10)
    assert (
        supplier_price_threshold_transitions(
            previous, unknown, threshold_eur_per_kwh=0.15, direction="below"
        )
        == ()
    )
    assert (
        supplier_price_threshold_transitions(
            unknown, current, threshold_eur_per_kwh=0.15, direction="below"
        )
        == ()
    )


def test_solar_level_rose() -> None:
    previous = _solar_at(0, level="minimal_surplus")
    current = _solar_at(0, level="low_surplus")
    transitions = solar_surplus_level_transitions(
        previous,
        current,
        _NOW,
        previous_now=_NOW,
        level=SolarSurplusLevel.LOW_SURPLUS,
        direction="rose",
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is SolarSurplusTransitionKind.LEVEL_ROSE
    assert transition.slot == current.all_slots()[0]
    assert transition.previous_slot == previous.all_slots()[0]
    assert transition.level is SolarSurplusLevel.LOW_SURPLUS


def test_solar_level_rose_jumping_over_intermediate_levels() -> None:
    previous = _solar_at(0, level="no_surplus")
    current = _solar_at(0, level="high_surplus")
    transitions = solar_surplus_level_transitions(
        previous,
        current,
        _NOW,
        previous_now=_NOW,
        level=SolarSurplusLevel.LOW_SURPLUS,
        direction="rose",
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.LEVEL_ROSE


def test_solar_level_rose_stays_silent_when_already_at_or_above() -> None:
    previous = _solar_at(0, level="low_surplus")
    current = _solar_at(0, level="high_surplus")
    assert (
        solar_surplus_level_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            level=SolarSurplusLevel.LOW_SURPLUS,
            direction="rose",
        )
        == ()
    )


def test_solar_level_fell() -> None:
    previous = _solar_at(0, level="high_surplus")
    current = _solar_at(0, level="minimal_surplus")
    transitions = solar_surplus_level_transitions(
        previous,
        current,
        _NOW,
        previous_now=_NOW,
        level=SolarSurplusLevel.LOW_SURPLUS,
        direction="fell",
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is SolarSurplusTransitionKind.LEVEL_FELL
    assert transition.level is SolarSurplusLevel.LOW_SURPLUS


def test_solar_level_fell_stays_silent_when_still_at_or_above() -> None:
    previous = _solar_at(0, level="high_surplus")
    current = _solar_at(0, level="low_surplus")
    assert (
        solar_surplus_level_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            level=SolarSurplusLevel.LOW_SURPLUS,
            direction="fell",
        )
        == ()
    )


@pytest.mark.parametrize(
    ("previous_level", "current_level"),
    [
        pytest.param("no_data", "high_surplus", id="no_data_previous"),
        pytest.param("low_surplus", "no_data", id="no_data_current"),
        pytest.param(None, "high_surplus", id="none_previous"),
        pytest.param("low_surplus", None, id="none_current"),
        pytest.param("bogus", "high_surplus", id="unknown_previous"),
        pytest.param("low_surplus", "bogus", id="unknown_current"),
    ],
)
def test_solar_level_unknown_never_fires(
    previous_level: str | None, current_level: str | None
) -> None:
    previous = _solar_at(0, level=previous_level)
    current = _solar_at(0, level=current_level)
    assert (
        solar_surplus_level_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            level=SolarSurplusLevel.LOW_SURPLUS,
            direction="rose",
        )
        == ()
    )


def test_solar_level_unknown_without_covering_slot() -> None:
    previous = _solar(_solar_slot(_START + timedelta(hours=2), level="no_surplus"))
    current = _solar_at(0, level="high_surplus")
    assert (
        solar_surplus_level_transitions(
            previous,
            current,
            _NOW,
            previous_now=_NOW,
            level=SolarSurplusLevel.LOW_SURPLUS,
            direction="rose",
        )
        == ()
    )
    assert (
        solar_surplus_level_transitions(
            current,
            previous,
            _NOW,
            previous_now=_NOW,
            level=SolarSurplusLevel.LOW_SURPLUS,
            direction="rose",
        )
        == ()
    )


def test_solar_value_crossed_above_and_below() -> None:
    previous = _solar_at(0, value=0.4)
    current = _solar_at(0, value=0.6)
    transitions = solar_surplus_value_transitions(
        previous, current, _NOW, previous_now=_NOW, value_kwh=0.5, direction="above"
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is SolarSurplusTransitionKind.VALUE_CROSSED_ABOVE
    assert transition.value_kwh == 0.5
    assert transition.slot == current.all_slots()[0]

    transitions = solar_surplus_value_transitions(
        current, previous, _NOW, previous_now=_NOW, value_kwh=0.5, direction="below"
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.VALUE_CROSSED_BELOW


def test_solar_value_at_exact_threshold_never_fires() -> None:
    previous = _solar_at(0, value=0.5)
    current = _solar_at(0, value=0.5)
    assert (
        solar_surplus_value_transitions(
            previous, current, _NOW, previous_now=_NOW, value_kwh=0.5, direction="above"
        )
        == ()
    )
    assert (
        solar_surplus_value_transitions(
            previous, current, _NOW, previous_now=_NOW, value_kwh=0.5, direction="below"
        )
        == ()
    )


def test_solar_value_no_crossing_stays_silent() -> None:
    previous = _solar_at(0, value=0.6)
    current = _solar_at(0, value=0.7)
    assert (
        solar_surplus_value_transitions(
            previous, current, _NOW, previous_now=_NOW, value_kwh=0.5, direction="above"
        )
        == ()
    )
    previous = _solar_at(0, value=0.3)
    current = _solar_at(0, value=0.2)
    assert (
        solar_surplus_value_transitions(
            previous, current, _NOW, previous_now=_NOW, value_kwh=0.5, direction="below"
        )
        == ()
    )


def test_solar_value_none_is_unknown() -> None:
    previous = _solar_at(0, value=0.4)
    unknown = _solar_at(0, value=None)
    current = _solar_at(0, value=0.6)
    assert (
        solar_surplus_value_transitions(
            previous, unknown, _NOW, previous_now=_NOW, value_kwh=0.5, direction="above"
        )
        == ()
    )
    assert (
        solar_surplus_value_transitions(
            unknown, current, _NOW, previous_now=_NOW, value_kwh=0.5, direction="above"
        )
        == ()
    )


def test_solar_value_unknown_without_covering_slot() -> None:
    previous = _solar(_solar_slot(_START + timedelta(hours=2), value=0.4))
    current = _solar_at(0, value=0.6)
    assert (
        solar_surplus_value_transitions(
            previous, current, _NOW, previous_now=_NOW, value_kwh=0.5, direction="above"
        )
        == ()
    )
    assert (
        solar_surplus_value_transitions(
            current, previous, _NOW, previous_now=_NOW, value_kwh=0.5, direction="above"
        )
        == ()
    )


def test_solar_window_started_and_ended_with_level_criterion() -> None:
    previous = _solar_at(0, level="no_surplus")
    current = _solar_at(0, level="low_surplus")
    transitions = solar_surplus_window_transitions(
        previous, current, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is SolarSurplusTransitionKind.WINDOW_STARTED
    assert transition.level is SolarSurplusLevel.LOW_SURPLUS
    assert transition.value_kwh is None
    assert transition.slot == current.all_slots()[0]

    transitions = solar_surplus_window_transitions(
        current, previous, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.WINDOW_ENDED


def test_solar_window_started_and_ended_with_value_criterion() -> None:
    previous = _solar_at(0, value=0.4)
    current = _solar_at(0, value=0.6)
    transitions = solar_surplus_window_transitions(
        previous, current, _NOW, previous_now=_NOW, value_kwh=0.5
    )
    assert len(transitions) == 1
    transition = transitions[0]
    assert transition.kind is SolarSurplusTransitionKind.WINDOW_STARTED
    assert transition.level is None
    assert transition.value_kwh == 0.5

    transitions = solar_surplus_window_transitions(
        current, previous, _NOW, previous_now=_NOW, value_kwh=0.5
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.WINDOW_ENDED


def test_solar_window_combined_criterion_requires_both() -> None:
    """The level alone never starts the window, and losing the value ends it."""
    previous = _solar_at(0, value=0.4, level="minimal_surplus")
    level_only = _solar_at(0, value=0.4, level="high_surplus")
    both = _solar_at(0, value=0.6, level="high_surplus")
    assert (
        solar_surplus_window_transitions(
            previous,
            level_only,
            _NOW,
            previous_now=_NOW,
            level=SolarSurplusLevel.LOW_SURPLUS,
            value_kwh=0.5,
        )
        == ()
    )
    transitions = solar_surplus_window_transitions(
        previous, both, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS, value_kwh=0.5
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.WINDOW_STARTED
    transitions = solar_surplus_window_transitions(
        both,
        level_only,
        _NOW,
        previous_now=_NOW,
        level=SolarSurplusLevel.LOW_SURPLUS,
        value_kwh=0.5,
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.WINDOW_ENDED


def test_solar_window_one_slot_window() -> None:
    """A window of one meeting slot between two non-meeting slots fires like any other."""
    all_dry = _solar(
        _solar_slot(_START, level="no_surplus"),
        _solar_slot(_START + timedelta(hours=1), level="no_surplus"),
        _solar_slot(_START + timedelta(hours=2), level="no_surplus"),
    )
    middle_high = _solar(
        _solar_slot(_START, level="no_surplus"),
        _solar_slot(_START + timedelta(hours=1), level="high_surplus"),
        _solar_slot(_START + timedelta(hours=2), level="no_surplus"),
    )
    now = _START + timedelta(hours=1, minutes=30)
    started = solar_surplus_window_transitions(
        all_dry, middle_high, now, previous_now=now, level=SolarSurplusLevel.MINIMAL_SURPLUS
    )
    assert len(started) == 1
    assert started[0].kind is SolarSurplusTransitionKind.WINDOW_STARTED
    assert started[0].slot == middle_high.all_slots()[1]
    ended = solar_surplus_window_transitions(
        middle_high, all_dry, now, previous_now=now, level=SolarSurplusLevel.MINIMAL_SURPLUS
    )
    assert len(ended) == 1
    assert ended[0].kind is SolarSurplusTransitionKind.WINDOW_ENDED


def test_solar_window_unchanged_stays_silent() -> None:
    previous = _solar_at(0, level="low_surplus")
    current = _solar_at(0, level="high_surplus")
    assert (
        solar_surplus_window_transitions(
            previous, current, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
        )
        == ()
    )
    previous = _solar_at(0, level="no_surplus")
    current = _solar_at(0, level="no_data")
    assert (
        solar_surplus_window_transitions(
            previous, current, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
        )
        == ()
    )


def test_solar_window_revision_shrinking_window_around_now_fires_ended() -> None:
    previous = _solar_at(0, level="high_surplus")
    shrunk = _solar_at(0, level="no_surplus")
    transitions = solar_surplus_window_transitions(
        previous, shrunk, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.WINDOW_ENDED


def test_solar_window_unknown_without_covering_slot() -> None:
    previous = _solar(_solar_slot(_START + timedelta(hours=2), level="low_surplus"))
    current = _solar_at(0, level="high_surplus")
    assert (
        solar_surplus_window_transitions(
            previous, current, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
        )
        == ()
    )
    assert (
        solar_surplus_window_transitions(
            current, previous, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
        )
        == ()
    )


def test_solar_window_unknown_level_never_fires() -> None:
    previous = _solar_at(0, level="no_data")
    current = _solar_at(0, level="high_surplus")
    assert (
        solar_surplus_window_transitions(
            previous, current, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
        )
        == ()
    )
    assert (
        solar_surplus_window_transitions(
            current, previous, _NOW, previous_now=_NOW, level=SolarSurplusLevel.LOW_SURPLUS
        )
        == ()
    )


def test_solar_window_value_exactly_at_the_criterion_is_inside() -> None:
    (transition,) = solar_surplus_window_transitions(
        _solar_at(0, value=0.4), _solar_at(0, value=0.5), _NOW, previous_now=_NOW, value_kwh=0.5
    )
    assert transition.kind is SolarSurplusTransitionKind.WINDOW_STARTED


@pytest.mark.parametrize(
    ("value", "level"),
    [
        pytest.param(None, "no_surplus", id="low_level_unknown_value"),
        pytest.param(0.1, "no_data", id="unknown_level_low_value"),
    ],
)
def test_solar_window_combined_criterion_with_an_unknown_never_fires(
    value: float | None, level: str
) -> None:
    met = _solar_at(0, value=0.6, level="high_surplus")
    partial = _solar_at(0, value=value, level=level)
    assert (
        solar_surplus_window_transitions(
            met,
            partial,
            _NOW,
            previous_now=_NOW,
            level=SolarSurplusLevel.LOW_SURPLUS,
            value_kwh=0.5,
        )
        == ()
    )


def test_solar_window_unknown_value_never_fires() -> None:
    previous = _solar_at(0, value=None)
    current = _solar_at(0, value=0.6)
    assert (
        solar_surplus_window_transitions(previous, current, _NOW, previous_now=_NOW, value_kwh=0.5)
        == ()
    )
    assert (
        solar_surplus_window_transitions(current, previous, _NOW, previous_now=_NOW, value_kwh=0.5)
        == ()
    )


def test_solar_window_value_criterion_ignores_unknown_level() -> None:
    previous = _solar_at(0, value=0.4, level="no_data")
    current = _solar_at(0, value=0.6, level="no_data")
    transitions = solar_surplus_window_transitions(
        previous, current, _NOW, previous_now=_NOW, value_kwh=0.5
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.WINDOW_STARTED


def test_solar_level_rose_across_spring_forward_dst() -> None:
    """A nonexistent 02:45 local time normalizes into the 01:00 UTC slot."""
    slot_before = _solar_slot(datetime(2026, 3, 29, 0, 0, tzinfo=UTC), level="no_surplus")
    slot_after = _solar_slot(datetime(2026, 3, 29, 1, 0, tzinfo=UTC), level="no_surplus")
    revised = _solar_slot(datetime(2026, 3, 29, 1, 0, tzinfo=UTC), level="low_surplus")
    previous = _solar(slot_before, slot_after)
    current = _solar(slot_before, revised)
    now = datetime(2026, 3, 29, 2, 45, tzinfo=_BRUSSELS)
    transitions = solar_surplus_level_transitions(
        previous,
        current,
        now,
        previous_now=now,
        level=SolarSurplusLevel.LOW_SURPLUS,
        direction="rose",
    )
    assert len(transitions) == 1
    assert transitions[0].kind is SolarSurplusTransitionKind.LEVEL_ROSE


def test_epex_threshold_crossing_across_fall_back_dst() -> None:
    """An ambiguous 02:45 local time with fold=1 is the second pass, in the 01:00 UTC slot."""
    start = datetime(2026, 10, 25, 0, 0, tzinfo=UTC)
    previous = _epex_payload((0.10, 0.10, 0.10, 0.10), start)
    current = _epex_payload((0.10, 0.05, 0.10, 0.10), start)
    now = datetime(2026, 10, 25, 2, 45, tzinfo=_BRUSSELS, fold=1)
    transitions = epex_threshold_transitions(
        previous, current, now, previous_now=now, threshold_eur_per_kwh=0.08, direction="below"
    )
    assert len(transitions) == 1
    assert transitions[0].kind is EpexTransitionKind.PRICE_CROSSED_BELOW
    assert transitions[0].slot == current.slots[1]


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda now: epex_price_below(
                _epex_payload((0.05,)), threshold_eur_per_kwh=0.08, now=now
            ),
            id="epex_price_below",
        ),
        pytest.param(
            lambda now: epex_price_above(
                _epex_payload((0.10,)), threshold_eur_per_kwh=0.08, now=now
            ),
            id="epex_price_above",
        ),
        pytest.param(
            lambda now: epex_in_block(_epex_payload((0.05, 0.05)), block_slots=2, now=now),
            id="epex_in_block",
        ),
        pytest.param(
            lambda now: solar_surplus_available(_solar_at(0, level="low_surplus"), now=now),
            id="solar_surplus_available",
        ),
        pytest.param(
            lambda now: solar_surplus_level_at_least(
                _solar_at(0, level="low_surplus"), level=SolarSurplusLevel.LOW_SURPLUS, now=now
            ),
            id="solar_surplus_level_at_least",
        ),
        pytest.param(
            lambda now: solar_surplus_value_at_least(
                _solar_at(0, value=1.0), value_kwh=0.5, now=now
            ),
            id="solar_surplus_value_at_least",
        ),
        pytest.param(
            lambda now: happy_hour_transitions(None, HappyHourEvent(), now, previous_now=now),
            id="happy_hour",
        ),
        pytest.param(
            lambda now: epex_threshold_transitions(
                None,
                _epex_payload((0.10,)),
                now,
                previous_now=now,
                threshold_eur_per_kwh=0.08,
                direction="below",
            ),
            id="epex_threshold_transitions",
        ),
        pytest.param(
            lambda now: epex_slot_transitions(None, _epex_payload((0.10,)), now, previous_now=now),
            id="epex_slot_transitions",
        ),
        pytest.param(
            lambda now: epex_block_transitions(
                None, _epex_payload((0.10, 0.05)), now, previous_now=now, block_slots=2
            ),
            id="epex_block_transitions",
        ),
        pytest.param(
            lambda now: solar_surplus_level_transitions(
                None,
                _solar_at(0, level="low_surplus"),
                now,
                previous_now=now,
                level=SolarSurplusLevel.LOW_SURPLUS,
                direction="rose",
            ),
            id="solar_surplus_level_transitions",
        ),
        pytest.param(
            lambda now: solar_surplus_value_transitions(
                None,
                _solar_at(0, value=1.0),
                now,
                previous_now=now,
                value_kwh=0.5,
                direction="above",
            ),
            id="solar_surplus_value_transitions",
        ),
        pytest.param(
            lambda now: solar_surplus_window_transitions(
                None,
                _solar_at(0, level="low_surplus"),
                now,
                previous_now=now,
                level=SolarSurplusLevel.LOW_SURPLUS,
            ),
            id="solar_surplus_window_transitions",
        ),
    ],
)
def test_evaluation_rejects_naive_datetime(invoke: Callable[[datetime], object]) -> None:
    naive = datetime(2026, 5, 4, 12, 0)  # noqa: DTZ001
    with pytest.raises(EngieBeInvalidArgumentsError, match="timezone-aware datetimes required"):
        invoke(naive)


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda: solar_surplus_value_at_least(_solar_at(0, value=1.0), value_kwh=0.0, now=_NOW),
            id="solar_value_at_least_zero",
        ),
        pytest.param(
            lambda: solar_surplus_value_transitions(
                None,
                _solar_at(0, value=1.0),
                _NOW,
                previous_now=_NOW,
                value_kwh=0.0,
                direction="above",
            ),
            id="solar_value_zero",
        ),
        pytest.param(
            lambda: solar_surplus_window_transitions(
                None, _solar_at(0, value=1.0), _NOW, previous_now=_NOW, value_kwh=0.0
            ),
            id="solar_window_value_zero",
        ),
    ],
)
def test_non_positive_value_kwh_raises(invoke: Callable[[], object]) -> None:
    with pytest.raises(EngieBeInvalidArgumentsError, match="must be positive"):
        invoke()


def test_epex_negative_slot_prices_compare_against_positive_thresholds() -> None:
    payload = _epex_payload((-0.02,))
    assert epex_price_below(payload, threshold_eur_per_kwh=0.01, now=_NOW) is True
    assert epex_price_above(payload, threshold_eur_per_kwh=0.01, now=_NOW) is False


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda: epex_price_below(_epex_payload((0.10,)), threshold_eur_per_kwh=0.0, now=_NOW),
            id="epex_price_below_zero",
        ),
        pytest.param(
            lambda: epex_price_above(_epex_payload((0.10,)), threshold_eur_per_kwh=-0.05, now=_NOW),
            id="epex_price_above_negative",
        ),
        pytest.param(
            lambda: epex_threshold_transitions(
                None,
                _epex_payload((0.10,)),
                _NOW,
                previous_now=_NOW,
                threshold_eur_per_kwh=0.0,
                direction="below",
            ),
            id="epex_threshold_zero",
        ),
        pytest.param(
            lambda: supplier_price_below(_price(value=0.10), threshold_eur_per_kwh=0.0),
            id="supplier_price_below_zero",
        ),
        pytest.param(
            lambda: supplier_price_above(_price(value=0.10), threshold_eur_per_kwh=-0.05),
            id="supplier_price_above_negative",
        ),
        pytest.param(
            lambda: supplier_price_threshold_transitions(
                None, _price(), threshold_eur_per_kwh=0.0, direction="below"
            ),
            id="supplier_price_threshold_zero",
        ),
    ],
)
def test_non_positive_threshold_raises(invoke: Callable[[], object]) -> None:
    with pytest.raises(
        EngieBeInvalidArgumentsError, match="threshold_eur_per_kwh must be positive"
    ):
        invoke()


@pytest.mark.parametrize(
    "block_slots",
    [
        pytest.param(0, id="zero"),
        pytest.param(-2, id="negative"),
    ],
)
def test_non_positive_block_slots_raise(block_slots: int) -> None:
    with pytest.raises(EngieBeInvalidArgumentsError, match="block_slots must be at least 1"):
        epex_block(_epex_payload((0.05, 0.05)), block_slots=block_slots)
    with pytest.raises(EngieBeInvalidArgumentsError, match="block_slots must be at least 1"):
        epex_block_transitions(
            _epex_payload((0.05, 0.05)),
            _epex_payload((0.05, 0.05)),
            _NOW,
            previous_now=_NOW,
            block_slots=block_slots,
        )


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda: epex_threshold_transitions(
                None,
                _epex_payload((0.10,)),
                _NOW,
                previous_now=_NOW,
                threshold_eur_per_kwh=0.08,
                direction="sideways",  # type: ignore[arg-type]
            ),
            id="epex_threshold",
        ),
        pytest.param(
            lambda: supplier_price_threshold_transitions(
                None,
                _price(),
                threshold_eur_per_kwh=0.15,
                direction="sideways",  # type: ignore[arg-type]
            ),
            id="supplier_price_threshold",
        ),
        pytest.param(
            lambda: solar_surplus_level_transitions(
                None,
                _solar_at(0, level="low_surplus"),
                _NOW,
                previous_now=_NOW,
                level=SolarSurplusLevel.LOW_SURPLUS,
                direction="sideways",  # type: ignore[arg-type]
            ),
            id="solar_level",
        ),
        pytest.param(
            lambda: solar_surplus_value_transitions(
                None,
                _solar_at(0, value=1.0),
                _NOW,
                previous_now=_NOW,
                value_kwh=0.5,
                direction="sideways",  # type: ignore[arg-type]
            ),
            id="solar_value",
        ),
    ],
)
def test_invalid_direction_raises(invoke: Callable[[], object]) -> None:
    with pytest.raises(EngieBeInvalidArgumentsError, match="direction must be one of"):
        invoke()


def test_solar_window_without_criterion_raises() -> None:
    with pytest.raises(EngieBeInvalidArgumentsError, match="criterion is required"):
        solar_surplus_window_transitions(
            None, _solar_at(0, level="low_surplus"), _NOW, previous_now=_NOW
        )


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda: solar_surplus_level_at_least(
                _solar_at(0, level="low_surplus"), level=SolarSurplusLevel.NO_DATA, now=_NOW
            ),
            id="level_at_least",
        ),
        pytest.param(
            lambda: solar_surplus_level_transitions(
                None,
                _solar_at(0, level="low_surplus"),
                _NOW,
                previous_now=_NOW,
                level=SolarSurplusLevel.NO_DATA,
                direction="rose",
            ),
            id="level_transitions",
        ),
        pytest.param(
            lambda: solar_surplus_window_transitions(
                None,
                _solar_at(0, level="low_surplus"),
                _NOW,
                previous_now=_NOW,
                level=SolarSurplusLevel.NO_DATA,
            ),
            id="window_transitions",
        ),
    ],
)
def test_no_data_criterion_level_raises(invoke: Callable[[], object]) -> None:
    with pytest.raises(EngieBeInvalidArgumentsError, match="level must not be no_data"):
        invoke()


def test_solar_window_naive_now_without_criterion_raises_awareness_error() -> None:
    naive = datetime(2026, 5, 4, 12, 0)  # noqa: DTZ001
    with pytest.raises(EngieBeInvalidArgumentsError, match="timezone-aware datetimes required"):
        solar_surplus_window_transitions(
            None, _solar_at(0, level="low_surplus"), naive, previous_now=naive
        )


def test_kind_values_match_the_future_home_assistant_keys() -> None:
    assert HappyHourTransitionKind.STARTED.value == "happy_hour_started"
    assert HappyHourTransitionKind.ENDED.value == "happy_hour_ended"
    assert EpexTransitionKind.PRICE_CROSSED_BELOW.value == "epex_price_crossed_below"
    assert EpexTransitionKind.PRICE_CROSSED_ABOVE.value == "epex_price_crossed_above"
    assert EpexTransitionKind.SLOT_CHANGED.value == "epex_slot_changed"
    assert EpexTransitionKind.CHEAPEST_BLOCK_STARTED.value == "epex_cheapest_block_started"
    assert EpexTransitionKind.CHEAPEST_BLOCK_ENDED.value == "epex_cheapest_block_ended"
    assert EpexTransitionKind.DEAREST_BLOCK_STARTED.value == "epex_dearest_block_started"
    assert EpexTransitionKind.DEAREST_BLOCK_ENDED.value == "epex_dearest_block_ended"
    assert SupplierPriceTransitionKind.PRICE_CHANGED.value == "supplier_price_changed"
    assert SupplierPriceTransitionKind.PRICE_CROSSED_BELOW.value == "supplier_price_crossed_below"
    assert SupplierPriceTransitionKind.PRICE_CROSSED_ABOVE.value == "supplier_price_crossed_above"
    assert SolarSurplusTransitionKind.LEVEL_ROSE.value == "solar_surplus_level_rose"
    assert SolarSurplusTransitionKind.LEVEL_FELL.value == "solar_surplus_level_fell"
    assert SolarSurplusTransitionKind.VALUE_CROSSED_ABOVE.value == "solar_surplus_crossed_above"
    assert SolarSurplusTransitionKind.VALUE_CROSSED_BELOW.value == "solar_surplus_crossed_below"
    assert SolarSurplusTransitionKind.WINDOW_STARTED.value == "solar_surplus_window_started"
    assert SolarSurplusTransitionKind.WINDOW_ENDED.value == "solar_surplus_window_ended"
