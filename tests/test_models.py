"""Tests for the pure dataclass model methods in aioengiebelgium.models."""

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from aioengiebelgium.exceptions import EngieBeInvalidArgumentsError
from aioengiebelgium.models import (
    AccountBalance,
    BillingDetails,
    ConsumptionAddress,
    EanPrices,
    EnergyContract,
    EnergyContractsResponse,
    EpexPayload,
    EpexSlot,
    FinancialTransaction,
    HappyHourEvent,
    HappyHourWindow,
    InvoiceComposition,
    InvoiceCompositionComponent,
    InvoiceCompositionPerKwh,
    InvoiceConsumptionDetails,
    InvoiceConsumptionItem,
    PricePeriod,
    PriceSlot,
    ProductConfiguration,
    SolarSurplusDay,
    SolarSurplusForecasts,
    SolarSurplusSlot,
    TouDirectionSchedule,
    TouGridMeterSchedule,
    TouSchedule,
    TouScheduleItem,
    TouSchedulesResponse,
    TouSlot,
    _parse_hhmm,
)
from aioengiebelgium.parsers import (
    parse_invoice_composition,
    parse_invoice_consumption_details,
    parse_prices,
    parse_tou_schedules,
)
from tests.conftest import LoadFixture

_BRUSSELS = ZoneInfo("Europe/Brussels")


@pytest.mark.parametrize(
    ("valid_from", "valid_to", "day", "expected"),
    [
        pytest.param(
            date(2026, 8, 1), date(2026, 9, 1), date(2026, 8, 1), True, id="start-inclusive"
        ),
        pytest.param(
            date(2026, 8, 1), date(2026, 9, 1), date(2026, 9, 1), False, id="end-exclusive"
        ),
        pytest.param(None, date(2026, 9, 1), date(2026, 8, 1), False, id="missing-start"),
        pytest.param(date(2026, 9, 1), None, date(2026, 8, 1), False, id="missing-end"),
        pytest.param(date(2026, 9, 1), date(2026, 8, 1), date(2026, 8, 15), False, id="reversed"),
        pytest.param(date(2026, 8, 1), date(2026, 8, 1), date(2026, 8, 1), False, id="zero-length"),
    ],
)
def test_price_period_contains(
    valid_from: date | None,
    valid_to: date | None,
    day: date,
    expected: bool,  # noqa: FBT001
) -> None:
    period = PricePeriod(valid_from=valid_from, valid_to=valid_to, vat_tariff=6.0)
    assert period.contains(day) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("06:00", time(6, 0), id="normal"),
        pytest.param("23:59", time(23, 59), id="max_valid"),
        pytest.param("00:00", time(0, 0), id="sentinel"),
        pytest.param("06:00:00", time(6, 0), id="with_seconds"),
        pytest.param("23:59:59", time(23, 59, 59), id="max_valid_with_seconds"),
    ],
)
def test_parse_hhmm_valid(raw: str, expected: time) -> None:
    assert _parse_hhmm(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param("0600", id="no_colon"),
        pytest.param("ab:cd", id="non_integer"),
        pytest.param("25:00", id="hour_out_of_range"),
        pytest.param("06:60", id="minute_out_of_range"),
        pytest.param("06:00:60", id="second_out_of_range"),
        pytest.param("06:00:00:00", id="too_many_parts"),
        pytest.param("7:05", id="single_digit_hour"),
        pytest.param("+7:00", id="sign"),
        pytest.param(" 7:00", id="leading_space"),
        pytest.param("1_0:00", id="underscore"),
    ],
)
def test_parse_hhmm_invalid(raw: str) -> None:
    assert _parse_hhmm(raw) is None


@pytest.mark.parametrize(
    ("duration_minutes", "expected"),
    [
        pytest.param(60, 60.0, id="hourly_slot"),
        pytest.param(15, 15.0, id="quarter_hour_slot"),
    ],
)
def test_epex_slot_duration_minutes(duration_minutes: int, expected: float) -> None:
    start = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    slot = EpexSlot(
        start=start,
        end=start + timedelta(minutes=duration_minutes),
        value_eur_per_kwh=0.05,
    )
    assert slot.duration_minutes == expected


def _epex_slot(start: datetime, *, duration_minutes: int = 60) -> EpexSlot:
    return EpexSlot(
        start=start,
        end=start + timedelta(minutes=duration_minutes),
        value_eur_per_kwh=0.05,
    )


def test_next_slot_boundary_when_now_inside_slot() -> None:
    start = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    payload = EpexPayload(slots=(_epex_slot(start),))
    now = datetime(2026, 5, 4, 12, 30, tzinfo=UTC)
    assert payload.next_slot_boundary(now) == start + timedelta(hours=1)


def test_next_slot_boundary_when_now_before_first_slot() -> None:
    earliest = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    later = datetime(2026, 5, 4, 13, 0, tzinfo=UTC)
    payload = EpexPayload(slots=(_epex_slot(earliest), _epex_slot(later)))
    now = datetime(2026, 5, 4, 11, 30, tzinfo=UTC)
    assert payload.next_slot_boundary(now) == earliest


def test_next_slot_boundary_when_now_after_all_slots() -> None:
    start = datetime(2026, 5, 4, 10, 0, tzinfo=UTC)
    payload = EpexPayload(slots=(_epex_slot(start),))
    now = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    assert payload.next_slot_boundary(now) is None


def test_next_slot_boundary_handles_gap_between_slots() -> None:
    covering = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    after_gap = datetime(2026, 5, 4, 14, 0, tzinfo=UTC)
    payload = EpexPayload(slots=(_epex_slot(covering), _epex_slot(after_gap)))
    now = datetime(2026, 5, 4, 13, 30, tzinfo=UTC)
    assert payload.next_slot_boundary(now) == after_gap


def test_next_slot_boundary_returns_none_for_empty_slots() -> None:
    payload = EpexPayload(slots=())
    now = datetime(2026, 5, 4, 12, 30, tzinfo=UTC)
    assert payload.next_slot_boundary(now) is None


def test_epex_slot_covering_returns_slot_inside_interval() -> None:
    start = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    payload = EpexPayload(slots=(_epex_slot(start),))
    slot = payload.slot_covering(datetime(2026, 5, 4, 12, 30, tzinfo=UTC))
    assert slot == _epex_slot(start)


def test_epex_slot_covering_returns_none_between_slots() -> None:
    covering = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    after_gap = datetime(2026, 5, 4, 14, 0, tzinfo=UTC)
    payload = EpexPayload(slots=(_epex_slot(covering), _epex_slot(after_gap)))
    assert payload.slot_covering(datetime(2026, 5, 4, 13, 30, tzinfo=UTC)) is None


def test_epex_slot_covering_returns_none_for_empty_slots() -> None:
    payload = EpexPayload(slots=())
    assert payload.slot_covering(datetime(2026, 5, 4, 12, 30, tzinfo=UTC)) is None


def test_epex_slot_covering_start_inclusive_end_exclusive() -> None:
    start = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)
    payload = EpexPayload(slots=(_epex_slot(start),))
    assert payload.slot_covering(start) == _epex_slot(start)
    assert payload.slot_covering(start + timedelta(hours=1)) is None


def test_happy_hour_current_window_returns_covering_window() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    assert event.current_window(datetime(2026, 5, 4, 13, 0, tzinfo=UTC)) is window


def test_happy_hour_current_window_returns_none_outside_all_windows() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    assert event.current_window(datetime(2026, 5, 4, 15, 0, tzinfo=UTC)) is None


def test_next_window_boundary_inside_window_returns_its_end() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    now = datetime(2026, 5, 4, 13, 0, tzinfo=UTC)
    assert event.next_window_boundary(now) == window.end


def test_next_window_boundary_before_first_window_returns_its_start() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    now = datetime(2026, 5, 4, 10, 0, tzinfo=UTC)
    assert event.next_window_boundary(now) == window.start


def test_next_window_boundary_inside_overlap_returns_final_end() -> None:
    first = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    second = HappyHourWindow(
        start=datetime(2026, 5, 4, 13, 30, tzinfo=UTC),
        end=datetime(2026, 5, 4, 16, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(first, second))
    now = datetime(2026, 5, 4, 13, 0, tzinfo=UTC)
    assert event.next_window_boundary(now) == second.end


def test_next_window_boundary_adjacent_windows_returns_final_end() -> None:
    first = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    second = HappyHourWindow(
        start=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 16, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(first, second))
    now = datetime(2026, 5, 4, 13, 0, tzinfo=UTC)
    assert event.next_window_boundary(now) == second.end


def test_next_window_boundary_returns_none_when_no_future_window() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    now = datetime(2026, 5, 4, 15, 0, tzinfo=UTC)
    assert event.next_window_boundary(now) is None


def test_next_window_boundary_returns_none_for_empty_windows() -> None:
    event = HappyHourEvent(windows=())
    assert event.next_window_boundary(datetime(2026, 5, 4, 12, 0, tzinfo=UTC)) is None


def test_happy_hour_is_active_inside_window() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    assert event.is_active(datetime(2026, 5, 4, 13, 0, tzinfo=UTC)) is True


def test_happy_hour_is_active_outside_all_windows() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    assert event.is_active(datetime(2026, 5, 4, 15, 0, tzinfo=UTC)) is False


def test_happy_hour_is_active_between_two_windows() -> None:
    first = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 13, 0, tzinfo=UTC),
    )
    second = HappyHourWindow(
        start=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 15, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(first, second))
    assert event.is_active(datetime(2026, 5, 4, 13, 30, tzinfo=UTC)) is False


def test_happy_hour_is_active_empty_windows() -> None:
    assert HappyHourEvent(windows=()).is_active(datetime(2026, 5, 4, tzinfo=UTC)) is False


def test_happy_hour_is_active_start_inclusive_end_exclusive() -> None:
    window = HappyHourWindow(
        start=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
        end=datetime(2026, 5, 4, 14, 0, tzinfo=UTC),
    )
    event = HappyHourEvent(windows=(window,))
    assert event.is_active(window.start) is True
    assert event.is_active(window.end) is False


def test_earliest_due_date_returns_earliest_among_open_transactions() -> None:
    details = BillingDetails(
        financial_transactions=(
            FinancialTransaction(open_amount=10.0, due_date=date(2026, 6, 15)),
            FinancialTransaction(open_amount=5.0, due_date=date(2026, 5, 20)),
            FinancialTransaction(open_amount=20.0, due_date=date(2026, 7, 1)),
        ),
    )
    balance = AccountBalance(details=details)
    result = balance.earliest_due_date(_BRUSSELS)
    assert result == datetime(2026, 5, 20, tzinfo=_BRUSSELS)


def test_earliest_due_date_no_open_transactions() -> None:
    details = BillingDetails(
        financial_transactions=(
            FinancialTransaction(open_amount=0.0, due_date=date(2026, 6, 15)),
            FinancialTransaction(open_amount=-5.0, due_date=date(2026, 5, 20)),
            FinancialTransaction(open_amount=None, due_date=date(2026, 5, 22)),
        ),
    )
    balance = AccountBalance(details=details)
    assert balance.earliest_due_date(_BRUSSELS) is None


def test_earliest_due_date_no_details() -> None:
    balance = AccountBalance(details=None)
    assert balance.earliest_due_date(_BRUSSELS) is None


def test_earliest_due_date_skips_none_due_date() -> None:
    balance = AccountBalance(
        details=BillingDetails(
            financial_transactions=(
                FinancialTransaction(open_amount=50.0, due_date=None),
                FinancialTransaction(open_amount=30.0, due_date=date(2026, 2, 15)),
            )
        )
    )
    result = balance.earliest_due_date(_BRUSSELS)
    assert result is not None
    assert result.day == 15


def _empty_week_schedule(**overrides: tuple[TouSlot, ...]) -> TouDirectionSchedule:
    return TouDirectionSchedule(
        monday=overrides.get("monday", ()),
        tuesday=overrides.get("tuesday", ()),
        wednesday=overrides.get("wednesday", ()),
        thursday=overrides.get("thursday", ()),
        friday=overrides.get("friday", ()),
        saturday=overrides.get("saturday", ()),
        sunday=overrides.get("sunday", ()),
    )


def test_current_slot_normal_case_returns_code_and_end() -> None:
    schedule = _empty_week_schedule(
        monday=(
            TouSlot(start_time="00:00", end_time="06:00", slot_code="offpeak"),
            TouSlot(start_time="06:00", end_time="22:00", slot_code="peak"),
        ),
    )
    now = datetime(2026, 7, 6, 8, 0, tzinfo=_BRUSSELS)
    code, end_dt = schedule.current_slot(now, _BRUSSELS)
    assert code == "peak"
    assert end_dt == datetime(2026, 7, 6, 22, 0, tzinfo=_BRUSSELS)


def test_current_slot_reads_captured_schedule_times(
    load_fixture: Callable[[str], dict[str, Any]],
) -> None:
    response = parse_tou_schedules(load_fixture("tou_schedules_bihoraire.json"))
    meter = response.items[0].primary_meter()
    assert meter is not None
    assert meter.supplier is not None
    assert meter.supplier.offtake is not None
    now = datetime(2026, 10, 12, 10, 0, tzinfo=_BRUSSELS)
    code, end_dt = meter.supplier.offtake.current_slot(now, _BRUSSELS)
    assert code == "peak"
    assert end_dt == datetime(2026, 10, 12, 21, 0, tzinfo=_BRUSSELS)


def test_current_slot_unparseable_times() -> None:
    slot = TouSlot(start_time="bad", end_time="00:00", slot_code="peak")
    schedule = _empty_week_schedule(monday=(slot,))
    now = datetime(2026, 1, 5, 10, 0, tzinfo=_BRUSSELS)
    code, next_transition = schedule.current_slot(now, _BRUSSELS)
    assert code is None
    assert next_transition is None


def test_current_slot_returns_none_when_no_slot_covers_now() -> None:
    schedule = _empty_week_schedule()
    now = datetime(2026, 7, 6, 4, 0, tzinfo=_BRUSSELS)
    assert schedule.current_slot(now, _BRUSSELS) == (None, None)


def test_current_slot_end_of_day_sentinel_rolls_to_next_midnight() -> None:
    schedule = _empty_week_schedule(
        monday=(TouSlot(start_time="22:00", end_time="00:00", slot_code="offpeak"),),
    )
    now = datetime(2026, 7, 6, 23, 0, tzinfo=_BRUSSELS)
    code, end_dt = schedule.current_slot(now, _BRUSSELS)
    assert code == "offpeak"
    assert end_dt == datetime(2026, 7, 7, 0, 0, tzinfo=_BRUSSELS)


def test_current_slot_midnight_wrap_matches_before_and_after_midnight() -> None:
    schedule = _empty_week_schedule(
        monday=(TouSlot(start_time="22:00", end_time="07:00", slot_code="offpeak"),),
    )
    expected_end = datetime(2026, 7, 7, 7, 0, tzinfo=_BRUSSELS)

    before_midnight = datetime(2026, 7, 6, 23, 0, tzinfo=_BRUSSELS)
    code, end_dt = schedule.current_slot(before_midnight, _BRUSSELS)
    assert code == "offpeak"
    assert end_dt == expected_end

    after_midnight = datetime(2026, 7, 7, 6, 0, tzinfo=_BRUSSELS)
    code, end_dt = schedule.current_slot(after_midnight, _BRUSSELS)
    assert code == "offpeak"
    assert end_dt == expected_end


_DST_SCHEDULE = _empty_week_schedule(
    sunday=(
        TouSlot(start_time="02:00", end_time="02:45", slot_code="peak"),
        TouSlot(start_time="02:45", end_time="03:00", slot_code="offpeak"),
    ),
)


def test_current_slot_dst_fallback_fold_zero_resolves_cest_transition() -> None:
    now = datetime(2026, 10, 25, 2, 15, tzinfo=_BRUSSELS, fold=0)
    code, end_dt = _DST_SCHEDULE.current_slot(now, _BRUSSELS)
    assert code == "peak"
    assert end_dt is not None
    assert end_dt.utcoffset() == timedelta(hours=2)
    assert end_dt.astimezone(UTC) == datetime(2026, 10, 25, 0, 45, tzinfo=UTC)


def test_current_slot_dst_fallback_fold_one_resolves_cet_transition() -> None:
    now = datetime(2026, 10, 25, 2, 15, tzinfo=_BRUSSELS, fold=1)
    code, end_dt = _DST_SCHEDULE.current_slot(now, _BRUSSELS)
    assert code == "peak"
    assert end_dt is not None
    assert end_dt.utcoffset() == timedelta(hours=1)
    assert end_dt.astimezone(UTC) == datetime(2026, 10, 25, 1, 45, tzinfo=UTC)


def test_has_multiple_slot_codes_true_for_peak_and_offpeak() -> None:
    schedule = _empty_week_schedule(
        monday=(
            TouSlot(start_time="00:00", end_time="06:00", slot_code="offpeak"),
            TouSlot(start_time="06:00", end_time="00:00", slot_code="peak"),
        ),
    )
    assert schedule.has_multiple_slot_codes() is True


def test_has_multiple_slot_codes_false_for_flat_schedule() -> None:
    schedule = _empty_week_schedule(
        monday=(TouSlot(start_time="00:00", end_time="00:00", slot_code="offpeak"),),
        tuesday=(TouSlot(start_time="00:00", end_time="00:00", slot_code="offpeak"),),
    )
    assert schedule.has_multiple_slot_codes() is False


def test_primary_meter_prefers_non_exclusive_night() -> None:
    night = TouGridMeterSchedule(grid_meter_number="A", exclusive_night_meter=True)
    day = TouGridMeterSchedule(grid_meter_number="B", exclusive_night_meter=False)
    item = TouScheduleItem(ean_with_suffix="ean_1", grid_meter_schedules=(night, day))
    assert item.primary_meter() is day


def test_primary_meter_falls_back_to_first_meter_when_only_exclusive_night() -> None:
    only = TouGridMeterSchedule(grid_meter_number="A", exclusive_night_meter=True)
    item = TouScheduleItem(ean_with_suffix="ean_1", grid_meter_schedules=(only,))
    assert item.primary_meter() is only


def test_primary_meter_falls_back_to_first_when_all_are_exclusive_night() -> None:
    a = TouGridMeterSchedule(grid_meter_number="A", exclusive_night_meter=True)
    b = TouGridMeterSchedule(grid_meter_number="B", exclusive_night_meter=True)
    item = TouScheduleItem(ean_with_suffix="ean_1", grid_meter_schedules=(a, b))
    assert item.primary_meter() is a


def test_primary_meter_prefers_day_meter_with_data_over_empty_day_meter() -> None:
    empty = TouGridMeterSchedule(grid_meter_number="EMPTY", exclusive_night_meter=False)
    schedule = TouSchedule(offtake=TouDirectionSchedule(monday=()))
    with_data = TouGridMeterSchedule(
        grid_meter_number="DATA", exclusive_night_meter=False, supplier=schedule
    )
    item = TouScheduleItem(ean_with_suffix="ean_1", grid_meter_schedules=(empty, with_data))
    assert item.primary_meter() is with_data


def test_primary_meter_returns_none_for_empty() -> None:
    item = TouScheduleItem(ean_with_suffix="ean_1")
    assert item.primary_meter() is None


def test_has_supplier_and_network_tou_split_by_source() -> None:
    """has_supplier_tou / has_network_tou inspect only their respective source."""
    split = TouSchedule(
        offtake=TouDirectionSchedule(
            monday=(
                TouSlot(start_time="00:00", end_time="06:00", slot_code="offpeak"),
                TouSlot(start_time="06:00", end_time="00:00", slot_code="peak"),
            )
        )
    )
    flat = TouSchedule(
        offtake=TouDirectionSchedule(
            monday=(TouSlot(start_time="00:00", end_time="00:00", slot_code="total_hours"),)
        )
    )
    meter = TouGridMeterSchedule(exclusive_night_meter=False, supplier=split, dgo_tgo=flat)
    item = TouScheduleItem(ean_with_suffix="ean_1", grid_meter_schedules=(meter,))
    assert item.has_supplier_tou() is True
    assert item.has_network_tou() is False
    assert item.has_tou() is True


def test_has_tou_true_when_primary_meter_has_split_offtake() -> None:
    schedule = TouSchedule(
        offtake=TouDirectionSchedule(
            monday=(
                TouSlot(start_time="00:00", end_time="06:00", slot_code="offpeak"),
                TouSlot(start_time="06:00", end_time="00:00", slot_code="peak"),
            )
        ),
    )
    meter = TouGridMeterSchedule(exclusive_night_meter=False, supplier=schedule)
    item = TouScheduleItem(ean_with_suffix="ean_1", grid_meter_schedules=(meter,))
    assert item.has_tou() is True


def test_has_tou_false_when_flat_and_empty() -> None:
    flat = TouSchedule(
        offtake=TouDirectionSchedule(
            monday=(TouSlot(start_time="00:00", end_time="00:00", slot_code="total_hours"),)
        )
    )
    meter = TouGridMeterSchedule(exclusive_night_meter=False, supplier=flat)
    item = TouScheduleItem(ean_with_suffix="ean_1", grid_meter_schedules=(meter,))
    assert item.has_tou() is False
    empty = TouScheduleItem(ean_with_suffix="ean_2")
    assert empty.has_tou() is False


def test_schedule_for_ean_found() -> None:
    item = TouScheduleItem(ean_with_suffix="541448800000000001_1")
    response = TouSchedulesResponse(items=(item,))
    assert response.schedule_for_ean("541448800000000001_1") is item


def test_schedule_for_ean_not_found() -> None:
    item = TouScheduleItem(ean_with_suffix="541448800000000001_1")
    response = TouSchedulesResponse(items=(item,))
    assert response.schedule_for_ean("missing_1") is None


def _contract(
    *,
    service_point_number: str = "541448800000000001_1",
    division: str = "ELECTRICITY",
    status: str = "ACTIVE",
    energy_product: str | None = "DYNAMIC",
) -> EnergyContract:
    product_configuration = (
        ProductConfiguration(energy_product=energy_product) if energy_product is not None else None
    )
    return EnergyContract(
        business_agreement_number="BA1",
        service_point_number=service_point_number,
        division=division,
        status=status,
        product_configuration=product_configuration,
    )


def test_is_dynamic_true_for_active_dynamic_electricity_contract() -> None:
    response = EnergyContractsResponse(items=(_contract(),))
    assert response.is_dynamic() is True


def test_is_dynamic_false_for_fixed_contracts_only() -> None:
    response = EnergyContractsResponse(items=(_contract(energy_product="FIXED"),))
    assert response.is_dynamic() is False


def test_is_dynamic_false_for_empty_items() -> None:
    assert EnergyContractsResponse(items=()).is_dynamic() is False


def test_is_dynamic_false_when_dynamic_but_not_electricity() -> None:
    response = EnergyContractsResponse(items=(_contract(division="GAS"),))
    assert response.is_dynamic() is False


def test_energy_products_by_ean_skips_none_config() -> None:
    contracts = EnergyContractsResponse(
        items=(
            EnergyContract(
                business_agreement_number="123",
                service_point_number="541448820000000001_ID1",
                division="ELECTRICITY",
                status="ACTIVE",
                product_configuration=None,
            ),
        )
    )
    assert contracts.energy_products_by_ean() == {}


def test_energy_products_by_ean_maps_active_contracts() -> None:
    response = EnergyContractsResponse(
        items=(
            _contract(service_point_number="541448800000000001_1", energy_product="DYNAMIC"),
            _contract(
                service_point_number="541448800000000002_1",
                status="INACTIVE",
                energy_product="FIXED",
            ),
        ),
    )
    assert response.energy_products_by_ean() == {"541448800000000001": "DYNAMIC"}


def test_service_points_by_ean_maps_active_contracts() -> None:
    response = EnergyContractsResponse(
        items=(
            _contract(service_point_number="541448800000000001_1", division="ELECTRICITY"),
            _contract(
                service_point_number="541448800000000002_1",
                status="INACTIVE",
                division="GAS",
            ),
        ),
    )
    assert response.service_points_by_ean() == {"541448800000000001": "ELECTRICITY"}


def test_by_ean_maps_share_bare_ean_key_domain() -> None:
    response = EnergyContractsResponse(
        items=(
            _contract(service_point_number="541448800000000001_1", energy_product="DYNAMIC"),
            _contract(
                service_point_number="541448800000000002_ID1",
                division="GAS",
                energy_product="FIXED",
            ),
        ),
    )
    products = response.energy_products_by_ean()
    service_points = response.service_points_by_ean()
    assert products.keys() == service_points.keys()
    assert set(products) == {"541448800000000001", "541448800000000002"}


def _solar_day(
    forecast_date: date, day_start: datetime, levels: tuple[str, ...]
) -> SolarSurplusDay:
    return SolarSurplusDay(
        forecast_date=forecast_date,
        details=tuple(
            SolarSurplusSlot(
                start_time=day_start + timedelta(hours=i),
                value=0.5,
                level=level,
            )
            for i, level in enumerate(levels)
        ),
    )


def _forecasts() -> SolarSurplusForecasts:
    day1_start = datetime(2026, 5, 4, 10, 0, tzinfo=UTC)
    day2_start = datetime(2026, 5, 5, 10, 0, tzinfo=UTC)
    return SolarSurplusForecasts(
        forecasts=(
            _solar_day(date(2026, 5, 4), day1_start, ("no_data", "low_surplus", "high_surplus")),
            _solar_day(date(2026, 5, 5), day2_start, ("no_data", "low_surplus", "high_surplus")),
        ),
    )


def test_all_slots_flattens_all_days() -> None:
    assert len(_forecasts().all_slots()) == 6


def test_slot_covering_returns_slot_inside_interval() -> None:
    forecasts = _forecasts()
    instant = datetime(2026, 5, 4, 10, 30, tzinfo=UTC)
    slot = forecasts.slot_covering(instant)
    assert slot is not None
    assert slot.start_time == datetime(2026, 5, 4, 10, 0, tzinfo=UTC)


def test_slot_covering_returns_none_between_slots() -> None:
    forecasts = SolarSurplusForecasts(
        forecasts=(
            SolarSurplusDay(
                forecast_date=date(2026, 5, 4),
                details=(
                    SolarSurplusSlot(
                        start_time=datetime(2026, 5, 4, 10, 0, tzinfo=UTC),
                        value=0.1,
                        level="low_surplus",
                    ),
                    SolarSurplusSlot(
                        start_time=datetime(2026, 5, 4, 12, 0, tzinfo=UTC),
                        value=0.1,
                        level="low_surplus",
                    ),
                ),
            ),
        ),
    )
    instant = datetime(2026, 5, 4, 11, 30, tzinfo=UTC)
    assert forecasts.slot_covering(instant) is None


def test_slots_for_local_date_filters_by_timezone_offset() -> None:
    tz = ZoneInfo("Europe/Brussels")
    forecasts = SolarSurplusForecasts(
        forecasts=(
            SolarSurplusDay(
                forecast_date=date(2026, 5, 4),
                details=(
                    SolarSurplusSlot(
                        start_time=datetime(2026, 5, 4, 23, 0, tzinfo=UTC),
                        value=0.1,
                        level="low_surplus",
                    ),
                    SolarSurplusSlot(
                        start_time=datetime(2026, 5, 5, 10, 0, tzinfo=UTC),
                        value=0.1,
                        level="low_surplus",
                    ),
                ),
            ),
        ),
    )
    result = forecasts.slots_for_local_date(date(2026, 5, 5), tz)
    assert len(result) == 2


def test_next_hour_boundary_returns_earliest_future_start() -> None:
    forecasts = _forecasts()
    now = datetime(2026, 5, 4, 10, 30, tzinfo=UTC)
    assert forecasts.next_hour_boundary(now) == datetime(2026, 5, 4, 11, 0, tzinfo=UTC)


def test_next_hour_boundary_returns_none_when_no_future_slots() -> None:
    forecasts = _forecasts()
    now = datetime(2026, 5, 6, tzinfo=UTC)
    assert forecasts.next_hour_boundary(now) is None


def test_has_solar_true_when_high_surplus_present() -> None:
    assert _forecasts().has_solar() is True


def test_has_solar_false_when_all_no_data() -> None:
    day_start = datetime(2026, 5, 4, 10, 0, tzinfo=UTC)
    forecasts = SolarSurplusForecasts(
        forecasts=(_solar_day(date(2026, 5, 4), day_start, ("no_data", "no_data")),),
    )
    assert forecasts.has_solar() is False


def test_has_solar_false_with_none_level() -> None:
    forecasts = SolarSurplusForecasts(
        forecasts=(
            SolarSurplusDay(
                forecast_date=date(2026, 1, 1),
                details=(
                    SolarSurplusSlot(
                        start_time=datetime(2026, 1, 1, 10, tzinfo=_BRUSSELS),
                        level=None,
                    ),
                ),
            ),
        )
    )
    assert forecasts.has_solar() is False


def test_has_solar_false_when_empty() -> None:
    assert SolarSurplusForecasts(forecasts=()).has_solar() is False


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        pytest.param(
            {
                "street": "Kerkstraat",
                "house_number": "42",
                "postal_code": "1000",
                "city": "Brussel",
            },
            "Kerkstraat 42, 1000 Brussel",
            id="all_fields",
        ),
        pytest.param(
            {"street": "Kerkstraat", "house_number": "42"},
            "Kerkstraat 42",
            id="street_only",
        ),
        pytest.param(
            {"postal_code": "1000", "city": "Brussel"},
            "1000 Brussel",
            id="city_only",
        ),
        pytest.param(
            {"street": "Kerkstraat"},
            "Kerkstraat",
            id="single_field",
        ),
        pytest.param(
            {},
            "",
            id="all_none",
        ),
    ],
)
def test_consumption_address_format(fields: dict[str, str], expected: str) -> None:
    addr = ConsumptionAddress(**fields)
    assert addr.format() == expected


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda now: EpexPayload().next_slot_boundary(now),
            id="epex_next_slot_boundary",
        ),
        pytest.param(
            lambda now: EpexPayload().slot_covering(now),
            id="epex_slot_covering",
        ),
        pytest.param(
            lambda now: HappyHourEvent().is_active(now),
            id="happy_hour_is_active",
        ),
        pytest.param(
            lambda now: HappyHourEvent().current_window(now),
            id="happy_hour_current_window",
        ),
        pytest.param(
            lambda now: HappyHourEvent().next_window_boundary(now),
            id="happy_hour_next_window_boundary",
        ),
        pytest.param(
            lambda now: SolarSurplusForecasts().slot_covering(now),
            id="solar_slot_covering",
        ),
        pytest.param(
            lambda now: SolarSurplusForecasts().next_hour_boundary(now),
            id="solar_next_hour_boundary",
        ),
        pytest.param(
            lambda now: TouDirectionSchedule().current_slot(now, _BRUSSELS),
            id="tou_current_slot",
        ),
        pytest.param(
            lambda now: EanPrices(ean="541448820000000001_ID1").active_tou_price(
                TouSchedule(), "offtake", now, _BRUSSELS
            ),
            id="active_tou_price",
        ),
    ],
)
def test_model_time_helpers_reject_naive_datetime(
    invoke: Callable[[datetime], object],
) -> None:
    naive = datetime(2026, 5, 4, 12, 0)  # noqa: DTZ001
    with pytest.raises(ValueError, match="timezone-aware datetimes required"):
        invoke(naive)


def _every_day(
    slots: tuple[TouSlot, ...],
    optimal: str | None = None,
) -> TouDirectionSchedule:
    """Build a direction schedule that repeats one slot pattern every weekday."""
    return TouDirectionSchedule(
        optimal_timeslot_code=optimal,
        monday=slots,
        tuesday=slots,
        wednesday=slots,
        thursday=slots,
        friday=slots,
        saturday=slots,
        sunday=slots,
    )


def _dual_direction_schedule() -> TouDirectionSchedule:
    peak = TouSlot(start_time="07:00", end_time="22:00", slot_code="peak")
    offpeak = TouSlot(start_time="22:00", end_time="07:00", slot_code="offpeak")
    return _every_day((peak, offpeak), "offpeak")


def _dual_prices() -> EanPrices:
    period = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2099, 12, 31),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.18,
                price_value_excl_vat=0.169811,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_OFFPEAK",
                price_value=0.09,
                price_value_excl_vat=0.084906,
            ),
        ),
    )
    return EanPrices(ean="541448820000000001_ID1", periods=(period,))


def test_active_tou_price_peak_slot_and_next_transition() -> None:
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    active = _dual_prices().active_tou_price(schedule, "offtake", now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "peak"
    assert active.price_value == 0.18
    assert active.price_value_excl_vat == 0.169811
    assert active.next_transition == datetime(2026, 11, 3, 22, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value == 0.09
    assert active.next_price_value_excl_vat == 0.084906


def test_active_tou_price_midnight_crossing_slot() -> None:
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    now = datetime(2026, 11, 3, 23, 30, tzinfo=_BRUSSELS)
    active = _dual_prices().active_tou_price(schedule, "offtake", now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "offpeak"
    assert active.price_value == 0.09
    assert active.next_transition == datetime(2026, 11, 4, 7, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "peak"
    assert active.next_price_value == 0.18


def _rollover_prices() -> EanPrices:
    first = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2026, 11, 4),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.18,
                price_value_excl_vat=0.169811,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_OFFPEAK",
                price_value=0.09,
                price_value_excl_vat=0.084906,
            ),
        ),
    )
    second = PricePeriod(
        valid_from=date(2026, 11, 4),
        valid_to=date(2099, 12, 31),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.20,
                price_value_excl_vat=0.188679,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_OFFPEAK",
                price_value=0.11,
                price_value_excl_vat=0.103774,
            ),
        ),
    )
    return EanPrices(ean="541448820000000001_ID1", periods=(first, second))


def test_active_tou_price_period_rollover_inside_night_slot() -> None:
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    before = datetime(2026, 11, 3, 23, 30, tzinfo=_BRUSSELS)
    active = _rollover_prices().active_tou_price(schedule, "offtake", before, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "offpeak"
    assert active.price_value == 0.09
    assert active.next_transition == datetime(2026, 11, 4, 0, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value == 0.11
    assert active.next_price_value_excl_vat == 0.103774
    after = datetime(2026, 11, 4, 0, 30, tzinfo=_BRUSSELS)
    active = _rollover_prices().active_tou_price(schedule, "offtake", after, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "offpeak"
    assert active.price_value == 0.11
    assert active.next_transition == datetime(2026, 11, 4, 7, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "peak"
    assert active.next_price_value == 0.20


def test_active_tou_price_period_gap_keeps_next_price_none() -> None:
    period = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2026, 11, 4),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.18,
                price_value_excl_vat=0.169811,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_OFFPEAK",
                price_value=0.09,
                price_value_excl_vat=0.084906,
            ),
        ),
    )
    prices = EanPrices(ean="541448820000000001_ID1", periods=(period,))
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    now = datetime(2026, 11, 3, 23, 30, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", now, _BRUSSELS)
    assert active is not None
    assert active.next_transition == datetime(2026, 11, 4, 0, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value is None
    assert active.next_price_value_excl_vat is None


def test_active_tou_price_missing_slot_price_appears_at_period_rollover() -> None:
    first = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2026, 11, 4),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.18,
                price_value_excl_vat=0.169811,
            ),
        ),
    )
    second = PricePeriod(
        valid_from=date(2026, 11, 4),
        valid_to=date(2099, 12, 31),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.20,
                price_value_excl_vat=0.188679,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_OFFPEAK",
                price_value=0.11,
                price_value_excl_vat=0.103774,
            ),
        ),
    )
    prices = EanPrices(ean="541448820000000001_ID1", periods=(first, second))
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    before = datetime(2026, 11, 3, 23, 30, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", before, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "offpeak"
    assert active.price_value is None
    assert active.next_transition == datetime(2026, 11, 4, 0, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value == 0.11
    after = datetime(2026, 11, 4, 0, 30, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", after, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "offpeak"
    assert active.price_value == 0.11


def test_active_tou_price_single_code_schedule_returns_none() -> None:
    total = TouSlot(start_time="00:00", end_time="00:00", slot_code="total_hours")
    schedule = TouSchedule(offtake=_every_day((total,)))
    now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    assert _dual_prices().active_tou_price(schedule, "offtake", now, _BRUSSELS) is None


def test_active_tou_price_missing_direction_returns_none() -> None:
    schedule = TouSchedule(offtake=None)
    now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    assert _dual_prices().active_tou_price(schedule, "injection", now, _BRUSSELS) is None


def test_active_tou_price_without_covering_period_keeps_slot_transition() -> None:
    period = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2020, 1, 1),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(time_of_use_slot_code="PEAK", price_value=0.18, price_value_excl_vat=0.17),
        ),
    )
    prices = EanPrices(ean="541448820000000001_ID1", periods=(period,))
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "peak"
    assert active.price_value is None
    assert active.price_value_excl_vat is None
    assert active.next_transition == datetime(2026, 11, 3, 22, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value is None


def test_active_tou_price_gap_wakes_at_next_period_start() -> None:
    first = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2026, 11, 3),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.18,
                price_value_excl_vat=0.169811,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_OFFPEAK",
                price_value=0.09,
                price_value_excl_vat=0.084906,
            ),
        ),
    )
    second = PricePeriod(
        valid_from=date(2026, 11, 4),
        valid_to=date(2099, 12, 31),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_PEAK",
                price_value=0.20,
                price_value_excl_vat=0.188679,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_OFFTAKE_OFFPEAK",
                price_value=0.11,
                price_value_excl_vat=0.103774,
            ),
        ),
    )
    prices = EanPrices(ean="541448820000000001_ID1", periods=(first, second))
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    gap_now = datetime(2026, 11, 3, 23, 30, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", gap_now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "offpeak"
    assert active.price_value is None
    assert active.next_transition == datetime(2026, 11, 4, 0, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value == 0.11
    started_now = datetime(2026, 11, 4, 0, 30, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", started_now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "offpeak"
    assert active.price_value == 0.11


def test_active_tou_price_without_matching_price_slot_keeps_transition() -> None:
    period = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2099, 12, 31),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="TOTAL_HOURS", price_value=0.1, price_value_excl_vat=0.09
            ),
        ),
    )
    prices = EanPrices(ean="541448820000000001_ID1", periods=(period,))
    schedule = TouSchedule(offtake=_dual_direction_schedule())
    now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "peak"
    assert active.price_value is None
    assert active.price_value_excl_vat is None
    assert active.next_transition == datetime(2026, 11, 3, 22, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value is None


def test_active_tou_price_joins_wire_aliases() -> None:
    night = TouSlot(start_time="22:00", end_time="06:00", slot_code="exclusive_night")
    day = TouSlot(start_time="06:00", end_time="22:00", slot_code="peak")
    direction_schedule = _every_day((day, night), "exclusive_night")
    period = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2099, 12, 31),
        vat_tariff=6.0,
        offtake=(
            PriceSlot(
                time_of_use_slot_code="HIGH_LOAD_HOURS", price_value=0.2, price_value_excl_vat=0.19
            ),
            PriceSlot(time_of_use_slot_code="EN", price_value=0.1, price_value_excl_vat=0.09),
        ),
    )
    prices = EanPrices(ean="541448820000000001_ID1", periods=(period,))
    schedule = TouSchedule(offtake=direction_schedule)
    night_now = datetime(2026, 11, 3, 23, 0, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", night_now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "exclusive_night"
    assert active.price_value == 0.1
    day_now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "offtake", day_now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "peak"
    assert active.price_value == 0.2


def test_active_tou_price_single_rate_capture_returns_none(load_fixture: LoadFixture) -> None:
    prices = parse_prices(load_fixture("prices_single_rate.json"))
    schedules = parse_tou_schedules(load_fixture("tou_schedules_single_rate.json"))
    item = schedules.items[0]
    meter = item.primary_meter()
    assert meter is not None
    supplier = meter.supplier
    assert supplier is not None
    now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    for ean_prices in prices.items:
        assert ean_prices.active_tou_price(supplier, "offtake", now, _BRUSSELS) is None


def test_active_tou_price_injection_slot_and_next_transition() -> None:
    peak = TouSlot(start_time="07:00", end_time="22:00", slot_code="peak")
    offpeak = TouSlot(start_time="22:00", end_time="07:00", slot_code="offpeak")
    direction_schedule = _every_day((peak, offpeak), "peak")
    period = PricePeriod(
        valid_from=date(2000, 1, 1),
        valid_to=date(2099, 12, 31),
        vat_tariff=6.0,
        injection=(
            PriceSlot(
                time_of_use_slot_code="S_TOU1_INJECTION_PEAK",
                price_value=0.08,
                price_value_excl_vat=0.075472,
            ),
            PriceSlot(
                time_of_use_slot_code="S_TOU1_INJECTION_OFFPEAK",
                price_value=0.04,
                price_value_excl_vat=0.037736,
            ),
        ),
    )
    prices = EanPrices(ean="541448820000000001_ID1", periods=(period,))
    schedule = TouSchedule(injection=direction_schedule)
    now = datetime(2026, 11, 3, 12, 0, tzinfo=_BRUSSELS)
    active = prices.active_tou_price(schedule, "injection", now, _BRUSSELS)
    assert active is not None
    assert active.slot_code == "peak"
    assert active.price_value == 0.08
    assert active.price_value_excl_vat == 0.075472
    assert active.next_transition == datetime(2026, 11, 3, 22, 0, tzinfo=_BRUSSELS)
    assert active.next_slot_code == "offpeak"
    assert active.next_price_value == 0.04
    assert active.next_price_value_excl_vat == 0.037736


def _composition(load_fixture: LoadFixture, name: str) -> InvoiceComposition:
    raw = load_fixture(name)
    return parse_invoice_composition(raw, division=raw["division"])


def _consumption(load_fixture: LoadFixture, name: str) -> InvoiceConsumptionDetails:
    return parse_invoice_consumption_details(load_fixture(name))


def test_per_kwh_electricity_divides_each_component_by_offtake(
    load_fixture: LoadFixture,
) -> None:
    composition = _composition(load_fixture, "invoice_composition_electricity.json")
    consumption = _consumption(load_fixture, "invoice_consumption_details_dual_fuel.json")
    result = composition.per_kwh(consumption)
    assert result is not None
    assert (result.division, result.kwh) == ("ELECTRICITY", 419.0)
    assert result.energy == pytest.approx(114.64 / 419)
    assert result.green == pytest.approx(6.25 / 419)
    assert result.grid == pytest.approx(48.68 / 419)
    assert result.tax == pytest.approx(28.89 / 419)
    assert result.total == pytest.approx((114.64 + 6.25 + 48.68 + 28.89) / 419)


def test_per_kwh_gas_has_no_green_component(load_fixture: LoadFixture) -> None:
    composition = _composition(load_fixture, "invoice_composition_gas.json")
    consumption = _consumption(load_fixture, "invoice_consumption_details_dual_fuel.json")
    result = composition.per_kwh(consumption)
    assert result is not None
    assert result.kwh == 2171.0
    assert result.green is None
    assert result.total == pytest.approx((225.41 + 34.31 + 39.42) / 2171)


def test_per_kwh_returns_none_when_division_is_absent(load_fixture: LoadFixture) -> None:
    composition = _composition(load_fixture, "invoice_composition_division_absent.json")
    consumption = InvoiceConsumptionDetails(
        items=(
            InvoiceConsumptionItem(
                invoice_id="700000000003", division="ELECTRICITY", consumption_total=239.0
            ),
        )
    )
    assert composition.per_kwh(consumption) is None


def test_per_kwh_returns_none_for_negative_correction(load_fixture: LoadFixture) -> None:
    consumption = _consumption(load_fixture, "invoice_consumption_details_correction.json")
    composition = InvoiceComposition(
        invoice_id="700000000002",
        division="ELECTRICITY",
        energy=InvoiceCompositionComponent(amount=24.72),
    )
    assert composition.per_kwh(consumption) is None


@pytest.mark.parametrize(
    "items",
    [
        pytest.param((), id="no_items"),
        pytest.param(
            (InvoiceConsumptionItem(invoice_id="7", division="GAS", consumption_total=10.0),),
            id="other_division",
        ),
        pytest.param(
            (InvoiceConsumptionItem(invoice_id="7", division="ELECTRICITY"),),
            id="no_total",
        ),
        pytest.param(
            (
                InvoiceConsumptionItem(
                    invoice_id="7", division="ELECTRICITY", consumption_total=0.0
                ),
            ),
            id="zero_kwh",
        ),
    ],
)
def test_per_kwh_returns_none_without_positive_kwh(
    items: tuple[InvoiceConsumptionItem, ...],
) -> None:
    composition = InvoiceComposition(
        invoice_id="7",
        division="ELECTRICITY",
        energy=InvoiceCompositionComponent(amount=10.0),
    )
    assert composition.per_kwh(InvoiceConsumptionDetails(items=items)) is None


def test_per_kwh_sums_every_ean_of_the_division() -> None:
    consumption = InvoiceConsumptionDetails(
        items=(
            InvoiceConsumptionItem(invoice_id="7", division="ELECTRICITY", consumption_total=60.0),
            InvoiceConsumptionItem(invoice_id="7", division="ELECTRICITY", consumption_total=40.0),
            InvoiceConsumptionItem(invoice_id="7", division="GAS", consumption_total=500.0),
        )
    )
    composition = InvoiceComposition(
        invoice_id="7",
        division="ELECTRICITY",
        energy=InvoiceCompositionComponent(amount=30.0),
        tax=InvoiceCompositionComponent(amount=None),
    )
    result = composition.per_kwh(consumption)
    assert result == InvoiceCompositionPerKwh(
        division="ELECTRICITY", kwh=100.0, total=0.3, energy=0.3
    )


@pytest.mark.parametrize(
    ("second_total", "skipped"),
    [
        pytest.param(None, 0, id="missing_total"),
        pytest.param(40.0, 1, id="skipped_entry"),
    ],
)
def test_per_kwh_returns_none_for_incomplete_consumption(
    second_total: float | None, skipped: int
) -> None:
    """A division with kWh missing gives no average instead of one that is too high."""
    consumption = InvoiceConsumptionDetails(
        items=(
            InvoiceConsumptionItem(invoice_id="7", division="ELECTRICITY", consumption_total=60.0),
            InvoiceConsumptionItem(
                invoice_id="7", division="ELECTRICITY", consumption_total=second_total
            ),
        ),
        skipped_entries=skipped,
    )
    composition = InvoiceComposition(
        invoice_id="7",
        division="ELECTRICITY",
        energy=InvoiceCompositionComponent(amount=30.0),
    )
    assert composition.per_kwh(consumption) is None


def test_per_kwh_ignores_a_missing_total_of_another_division() -> None:
    consumption = InvoiceConsumptionDetails(
        items=(
            InvoiceConsumptionItem(invoice_id="7", division="ELECTRICITY", consumption_total=100.0),
            InvoiceConsumptionItem(invoice_id="7", division="GAS"),
        )
    )
    composition = InvoiceComposition(
        invoice_id="7",
        division="ELECTRICITY",
        energy=InvoiceCompositionComponent(amount=30.0),
    )
    result = composition.per_kwh(consumption)
    assert result is not None
    assert result.total == 0.3


def test_per_kwh_rejects_consumption_of_another_invoice() -> None:
    composition = InvoiceComposition(invoice_id="7", division="GAS")
    consumption = InvoiceConsumptionDetails(
        items=(InvoiceConsumptionItem(invoice_id="8", division="GAS", consumption_total=1.0),)
    )
    with pytest.raises(EngieBeInvalidArgumentsError, match="belongs to invoice 8, not 7"):
        composition.per_kwh(consumption)


def test_consumption_details_invoice_ids_and_division_total() -> None:
    consumption = InvoiceConsumptionDetails(
        items=(
            InvoiceConsumptionItem(invoice_id="7", division="GAS", consumption_total=60.0),
            InvoiceConsumptionItem(invoice_id="7", division="GAS", consumption_total=40.0),
            InvoiceConsumptionItem(invoice_id="8", division="ELECTRICITY"),
        )
    )
    correction = InvoiceConsumptionDetails(
        items=(
            InvoiceConsumptionItem(
                invoice_id="9", division="ELECTRICITY", consumption_total=-132.0
            ),
        )
    )
    assert consumption.invoice_ids == frozenset({"7", "8"})
    assert consumption.division_total("GAS") == 100.0
    assert consumption.division_total("ELECTRICITY") is None
    assert correction.division_total("ELECTRICITY") == -132.0


def test_composition_component_per_kwh() -> None:
    assert InvoiceCompositionComponent(amount=30.0).per_kwh(100.0) == 0.3
    assert InvoiceCompositionComponent().per_kwh(100.0) is None
