"""Parsers that turn the raw ENGIE API payloads into the data models."""

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from types import MappingProxyType
from typing import Any, Literal

from ._slotcodes import canonicalise_slot_code
from .const import EPEX_MWH_TO_KWH
from .exceptions import EngieBeInvalidResponseError
from .models import (
    AccountBalance,
    AccountRelation,
    AssetBrand,
    AssetBrandsResponse,
    AutoProducer,
    BillingDetails,
    BillingOverview,
    BillingPeriodUsage,
    BudgetBillingPlan,
    BudgetBillingPlanContractPeriod,
    BudgetBillingPlanDetails,
    BudgetBillingPlanLimits,
    BudgetBillingPlanProposal,
    BudgetBillingPlanProposalFactor,
    BusinessAgreement,
    BusinessAgreementAddresses,
    BusinessAgreementDetail,
    Captar,
    ChargeSettingValue,
    ChargingSession,
    ChargingSessionChargeSettings,
    ChargingSessionConsumption,
    ChargingSessionDetails,
    ChargingSessionsPage,
    ChargingSessionsSummary,
    ChargingSessionsSummaryEntry,
    CommunicationCategory,
    CommunicationChannel,
    CommunicationPreferenceItem,
    CommunicationPreferences,
    CommunicationPreferencesResponse,
    ConsumptionAddress,
    ContactChannel,
    ContractInfo,
    CustomerAccount,
    CustomerAccountDetail,
    CustomerAccountRelations,
    DataAvailability,
    DepartureTimes,
    EanPrices,
    ElectricityUsage,
    ElectricVehicle,
    ElectricVehiclesResponse,
    EnergyContract,
    EnergyContractsResponse,
    EnergyCostPair,
    EnergyScore,
    EnergyScoreActions,
    EnergyScoreCriteria,
    EnergyScoreDataAvailability,
    EnergyScoreDetails,
    EnergyScoreQuestionAnswer,
    EpexPayload,
    EpexSlot,
    EvService,
    EvServiceInfo,
    FeatureFlag,
    FinancialTransaction,
    GasUsage,
    HappyHourComparison,
    HappyHourEligibility,
    HappyHourEvent,
    HappyHourMonthData,
    HappyHourMonthReport,
    HappyHourServiceStatus,
    HappyHourWindow,
    Invoice,
    InvoiceBillingPeriod,
    InvoiceComposition,
    InvoiceCompositionComponent,
    InvoiceConsumptionDetails,
    InvoiceConsumptionItem,
    InvoiceDeductedPrepayment,
    InvoiceDetails,
    InvoiceDetailsEnergy,
    InvoiceDetailsServices,
    InvoiceDeviation,
    InvoiceDocument,
    InvoiceMeter,
    InvoiceMeterRegister,
    InvoiceRegisterConsumption,
    InvoicesPage,
    MeasuredDataWindow,
    MeteringConfiguration,
    MeteringDataSource,
    MeteringDataSources,
    MeteringServicePoint,
    MeteringServicePointsResponse,
    MeterRead,
    MeterReadsResponse,
    MeterRegisterRead,
    MonthlyBilledBudget,
    MonthlyPeaks,
    MonthReportHistoryEntry,
    PaymentSlice,
    Peak,
    PeaksMonthItem,
    PeaksResponse,
    PricePeriod,
    PriceSlot,
    PricesResponse,
    PrimaryContact,
    ProductConfiguration,
    RewardBalanceDetails,
    RewardsPayoutsResponse,
    ServicePoint,
    ServicePointInstallation,
    ServicePointMarketDetails,
    SimulatedCost,
    SimulatedEnergy,
    SimulatedFlow,
    SmartChargeOutcome,
    SolarSurplusDay,
    SolarSurplusForecasts,
    SolarSurplusSlot,
    TimedPeak,
    TouCombinedDirectionSchedule,
    TouCombinedSchedule,
    TouCombinedSlot,
    TouDirectionSchedule,
    TouGridMeterSchedule,
    TouSchedule,
    TouScheduleItem,
    TouSchedulesResponse,
    TouSlot,
    UsageDetailsResponse,
    UsageDirectionBreakdown,
    UsageElectricityBreakdown,
    UsageItem,
    UsageTouCrossPart,
    UsageTouPart,
    UserInvitationsResponse,
    VehicleCapabilities,
    VehicleChargeSettings,
    VehicleChargeState,
    bare_ean,
)

_LOGGER = logging.getLogger(__name__)
_COMPACT_YEAR_MONTH_LENGTH = 6


def _as_float_or_none(value: Any) -> float | None:
    """Coerce to a float. Malformed and non-numeric input becomes None."""
    try:
        return float(value)
    except ValueError, TypeError:
        return None


def _as_int_or_none(value: Any) -> int | None:
    """Coerce to an int. Malformed and non-numeric input becomes None."""
    try:
        return int(value)
    except ValueError, TypeError:
        return None


def _as_bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _as_bool(value: Any) -> bool:
    """Parse a wire boolean from a bool or true/false string of any case, anything else as False."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.lower()
        if lowered == "false":
            return False
        if lowered == "true":
            return True
    return False


def _as_object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_date(value: Any) -> date | None:
    """Parse an ISO date or datetime string into a calendar date."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        try:
            return datetime.fromisoformat(value).date()
        except ValueError:
            _LOGGER.debug("malformed date value: %s", value)
            return None


def _as_year_month(value: Any) -> date | None:
    """Parse a ``YYYY-MM`` wire value into the month's start date."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(f"{value}-01")
    except ValueError:
        _LOGGER.debug("malformed year-month value: %s", value)
        return None


def _as_compact_year_month(value: Any) -> date | None:
    """Parse a ``YYYYMM`` wire value into the month's start date."""
    if not isinstance(value, str) or len(value) != _COMPACT_YEAR_MONTH_LENGTH:
        return None
    return _as_year_month(f"{value[:4]}-{value[4:]}")


def _as_aware_datetime(value: Any) -> datetime | None:
    """Parse an ISO datetime string, returning None for naive or invalid input."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return None if parsed.tzinfo is None else parsed


def _parse_items_counted[T](
    data: object,
    item_parser: Callable[[dict[str, Any]], T | None],
    label: str,
) -> tuple[list[T], int]:
    """Parse a list defensively, returning the items and the skipped-entry count."""
    if not isinstance(data, list):
        return [], 0
    n_skipped = 0
    items: list[T] = []
    for raw in data:
        item = item_parser(raw) if isinstance(raw, dict) else None
        if item is None:
            n_skipped += 1
            continue
        items.append(item)
    if n_skipped:
        _LOGGER.debug("skipped %d malformed %s entries", n_skipped, label)
    return items, n_skipped


@dataclass(slots=True)
class _NestedSkipTally:
    count: int = 0


_nested_skip_tally: ContextVar[_NestedSkipTally | None] = ContextVar(
    "_nested_skip_tally", default=None
)


@contextmanager
def _tally_nested_skips() -> Iterator[_NestedSkipTally]:
    """Count every nested entry skip recorded inside the block."""
    tally = _NestedSkipTally()
    token = _nested_skip_tally.set(tally)
    try:
        yield tally
    finally:
        _nested_skip_tally.reset(token)


def _parse_items[T](
    data: object,
    item_parser: Callable[[dict[str, Any]], T | None],
    label: str,
) -> list[T]:
    """Parse a nested list defensively and add its dropped entries to the open tally."""
    items, skipped = _parse_items_counted(data, item_parser, label)
    _record_nested_skips(skipped)
    return items


def _record_nested_skips(skipped: int) -> None:
    tally = _nested_skip_tally.get()
    if tally is not None:
        tally.count += skipped


def _parse_raw_mappings(data: object) -> tuple[tuple[Mapping[str, Any], ...], int]:
    """Keep a list of raw mappings as-is, counting non-mapping elements as skipped."""
    if not isinstance(data, list):
        return (), 0
    items = tuple(entry for entry in data if isinstance(entry, dict))
    return items, len(data) - len(items)


def _parse_raw_items(data: dict[str, Any]) -> tuple[tuple[Mapping[str, Any], ...], int]:
    """Parse a top-level ``items`` list of raw mappings, counting malformed entries."""
    raw = data.get("items")
    if raw is None:
        return (), 0
    items, skipped = _parse_raw_mappings(raw)
    if not isinstance(raw, list):
        skipped += 1
    return items, skipped


def _parse_business_agreement(ag: dict[str, Any]) -> BusinessAgreement | None:
    ban = ag.get("businessAgreementNumber")
    if not isinstance(ban, str) or not ban:
        return None

    address = _parse_address(ag.get("consumptionAddress"))

    elec_raw = ag.get("electricityContract")
    elec = (
        ContractInfo(
            has_smart_meter=bool(elec_raw.get("hasSmartMeter")),
            active=bool(elec_raw.get("active")),
            has_solar=bool(elec_raw.get("hasSolar")),
        )
        if isinstance(elec_raw, dict)
        else None
    )

    gas_raw = ag.get("gasContract")
    gas = (
        ContractInfo(
            has_smart_meter=bool(gas_raw.get("hasSmartMeter")),
            active=bool(gas_raw.get("active")),
        )
        if isinstance(gas_raw, dict)
        else None
    )

    return BusinessAgreement(
        business_agreement_number=ban,
        active=bool(ag.get("active")),
        consumption_address=address,
        electricity_contract=elec,
        gas_contract=gas,
    )


def _parse_account_relation(item: dict[str, Any]) -> AccountRelation | None:
    ca = item.get("customerAccount")
    if not isinstance(ca, dict):
        return None
    can = ca.get("customerAccountNumber")
    if not isinstance(can, str) or not can:
        return None
    agreements = _parse_items(
        ca.get("businessAgreements"), _parse_business_agreement, "business agreement"
    )
    return AccountRelation(
        id=_as_str(item.get("id")),
        admin=bool(item.get("admin")),
        customer_account=CustomerAccount(
            customer_account_number=can,
            name=ca.get("name"),
            segment=ca.get("segment"),
            language=ca.get("language"),
            business_agreements=tuple(agreements),
        ),
    )


def parse_customer_account_relations(data: dict[str, Any]) -> CustomerAccountRelations:
    with _tally_nested_skips() as nested:
        accounts, skipped = _parse_items_counted(
            data.get("items"), _parse_account_relation, "account relation"
        )
    return CustomerAccountRelations(
        accounts=tuple(accounts), skipped_entries=skipped + nested.count
    )


def _parse_price_slot(s: dict[str, Any]) -> PriceSlot:
    return PriceSlot(
        time_of_use_slot_code=_as_str(s.get("timeOfUseSlotCode")),
        price_value=_as_float_or_none(s.get("priceValue")),
        price_value_excl_vat=_as_float_or_none(s.get("priceValueExclVAT")),
        price_value_in_euro_per_kwh=_as_float_or_none(s.get("priceValueInEuroPerKWH")),
        price_value_in_eurocent_per_kwh=_as_float_or_none(s.get("priceValueInEurocentPerKWH")),
        price_value_excl_vat_in_euro_per_kwh=_as_float_or_none(
            s.get("priceValueExclVATInEuroPerKWH")
        ),
        price_value_excl_vat_in_eurocent_per_kwh=_as_float_or_none(
            s.get("priceValueExclVATInEuroCentPerKWH")
        ),
    )


def _parse_price_slots(raw_list: Any) -> tuple[PriceSlot, ...]:
    return tuple(_parse_items(raw_list, _parse_price_slot, "price slot"))


def _parse_price_period(period: dict[str, Any]) -> PricePeriod:
    configs_raw = period.get("proportionalPriceConfigurations")
    configs = configs_raw if isinstance(configs_raw, dict) else {}
    return PricePeriod(
        valid_from=_as_date(period.get("from")),
        valid_to=_as_date(period.get("to")),
        vat_tariff=_as_float_or_none(period.get("vatTariff")),
        offtake=_parse_price_slots(configs.get("offtake")),
        injection=_parse_price_slots(configs.get("injection")),
    )


def _parse_ean_prices(item: dict[str, Any]) -> EanPrices:
    return EanPrices(
        ean=_as_str(item.get("ean")),
        periods=tuple(_parse_items(item.get("prices"), _parse_price_period, "price")),
    )


def parse_prices(data: dict[str, Any]) -> PricesResponse:
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(data.get("items"), _parse_ean_prices, "price")
    return PricesResponse(items=tuple(items), skipped_entries=skipped + nested.count)


def _parse_energy_contract(item: dict[str, Any]) -> EnergyContract:
    pc_raw = item.get("productConfiguration")
    pc = None
    if isinstance(pc_raw, dict):
        tou_raw = pc_raw.get("contractItemTimeOfUseConfigurationList")
        tou_items, tou_skipped = _parse_raw_mappings(tou_raw)
        _record_nested_skips(tou_skipped)
        pc = ProductConfiguration(
            energy_product=pc_raw.get("energyProduct"),
            type=pc_raw.get("type"),
            green_level=_as_str_or_none(pc_raw.get("greenLevel")),
            green_origin=_as_str_or_none(pc_raw.get("greenOrigin")),
            care_level=_as_str_or_none(pc_raw.get("careLevel")),
            duration=_as_str_or_none(pc_raw.get("duration")),
            service_component=_as_str_or_none(pc_raw.get("serviceComponent")),
            contract_item_time_of_use_configuration_list=tou_items,
        )
    return EnergyContract(
        business_agreement_number=_as_str(item.get("businessAgreementNumber")),
        service_point_number=_as_str(item.get("servicePointNumber")),
        division=_as_str(item.get("division")),
        status=_as_str(item.get("status")),
        product_configuration=pc,
        contract_id=_as_str_or_none(item.get("contractId")),
        contract_item_id=_as_str_or_none(item.get("contractItemId")),
        contract_type=_as_str_or_none(item.get("contractType")),
        billing_contract_number=_as_str_or_none(item.get("billingContractNumber")),
        business_scenario=_as_str_or_none(item.get("businessScenario")),
        start_date=_as_date(item.get("startDate")),
        end_date=_as_date(item.get("endDate")),
        commercialization_start_date=_as_date(item.get("commercializationStartDate")),
        customer_agreement_date=_as_date(item.get("customerAgreementDate")),
        desired_contract_start_date=_as_date(item.get("desiredContractStartDate")),
        legal_contract_start_date=_as_date(item.get("legalContractStartDate")),
        sales_closure=_as_str_or_none(item.get("salesClosure")),
        action=_as_str_or_none(item.get("action")),
    )


def parse_energy_contracts(data: dict[str, Any]) -> EnergyContractsResponse:
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(
            data.get("items"), _parse_energy_contract, "energy contract"
        )
    return EnergyContractsResponse(items=tuple(items), skipped_entries=skipped + nested.count)


def _parse_peak(data: dict[str, Any]) -> Peak | None:
    start = _as_aware_datetime(data.get("start"))
    end = _as_aware_datetime(data.get("end"))
    if start is None or end is None:
        return None
    return Peak(
        peak_kw=_as_float_or_none(data.get("peakKW")),
        peak_kwh=_as_float_or_none(data.get("peakKWh")),
        start=start,
        end=end,
    )


def _parse_optional_peak(data: Any) -> Peak | None:
    return _parse_peak(data) if isinstance(data, dict) else None


def parse_monthly_peaks(data: dict[str, Any]) -> MonthlyPeaks:
    daily, skipped = _parse_items_counted(data.get("dailyPeaks"), _parse_peak, "daily peak")
    return MonthlyPeaks(
        year=_as_int_or_none(data.get("year")),
        month=_as_int_or_none(data.get("month")),
        peak_of_the_month=_parse_optional_peak(data.get("peakOfTheMonth")),
        daily_peaks=tuple(daily),
        skipped_entries=skipped,
        previous_peak_of_the_month=_parse_optional_peak(data.get("previousPeakOfTheMonth")),
    )


def _parse_timed_peak(data: dict[str, Any]) -> TimedPeak | None:
    time_ = _as_aware_datetime(data.get("time"))
    if time_ is None:
        return None
    return TimedPeak(
        time=time_,
        peak_kw=_as_float_or_none(data.get("peakKW")),
        peak_kwh=_as_float_or_none(data.get("peakKWh")),
    )


def _parse_optional_timed_peak(data: Any) -> TimedPeak | None:
    return _parse_timed_peak(data) if isinstance(data, dict) else None


def _parse_captar(data: Any) -> Captar | None:
    if not isinstance(data, dict):
        return None
    return Captar(
        peak_kw=_as_float_or_none(data.get("peak")),
        average_captar_peak_period=_as_int_or_none(data.get("averageCaptarPeakPeriod")),
    )


def _parse_peaks_month_item(data: dict[str, Any]) -> PeaksMonthItem:
    return PeaksMonthItem(
        year=_as_int_or_none(data.get("year")),
        month=_as_int_or_none(data.get("month")),
        daily_peaks=tuple(_parse_items(data.get("dailyPeaks"), _parse_timed_peak, "daily peak")),
        peak_of_the_month=_parse_optional_timed_peak(data.get("peakOfTheMonth")),
        previous_peak_of_the_month=_parse_optional_timed_peak(data.get("previousPeakOfTheMonth")),
        captar=_parse_captar(data.get("captar")),
    )


def parse_peaks(data: dict[str, Any]) -> PeaksResponse:
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(
            data.get("items"), _parse_peaks_month_item, "peaks month item"
        )
    return PeaksResponse(items=tuple(items), skipped_entries=skipped + nested.count)


def _parse_financial_transaction(tx: dict[str, Any]) -> FinancialTransaction:
    return FinancialTransaction(
        type=tx.get("type"),
        due_amount=_as_float_or_none(tx.get("dueAmount")),
        open_amount=_as_float_or_none(tx.get("openAmount")),
        due_date=_as_date(tx.get("dueDate")),
        invoice_type=tx.get("invoiceType"),
    )


def parse_account_balance(data: dict[str, Any]) -> AccountBalance:
    overview_raw = data.get("overview")
    overview = (
        BillingOverview(
            total_amount=_as_float_or_none(overview_raw.get("totalAmount")),
            open_amount=_as_float_or_none(overview_raw.get("openAmount")),
            due_amount=_as_float_or_none(overview_raw.get("dueAmount")),
            pending_online_payments_amount=_as_float_or_none(
                overview_raw.get("pendingOnlinePaymentsAmount")
            ),
            installment_plan_amount=_as_float_or_none(overview_raw.get("installmentPlanAmount")),
        )
        if isinstance(overview_raw, dict)
        else None
    )

    details_raw = data.get("details")
    details = None
    skipped = 0
    if isinstance(details_raw, dict):
        txns, skipped = _parse_items_counted(
            details_raw.get("financialTransactions"),
            _parse_financial_transaction,
            "financial transaction",
        )
        pending_raw = details_raw.get("pendingOnlinePayments")
        pending, pending_skipped = _parse_raw_mappings(pending_raw)
        details = BillingDetails(
            financial_transactions=tuple(txns),
            invoice_structured_communication=details_raw.get("invoiceStructuredCommunication"),
            pending_online_payments=pending,
        )
        skipped += pending_skipped

    return AccountBalance(
        status=data.get("status"),
        overview=overview,
        details=details,
        refund_blocked=_as_bool(data.get("refundBlocked")),
        skipped_entries=skipped,
    )


def _parse_epex_entry(entry: dict[str, Any]) -> tuple[datetime, float] | None:
    period = _as_aware_datetime(entry.get("period"))
    value_raw = entry.get("value")
    if period is None or value_raw is None:
        return None
    try:
        return (period, float(value_raw))
    except ValueError, TypeError:
        return None


def parse_epex_prices(data: dict[str, Any], *, granularity_minutes: int = 60) -> EpexPayload:
    """Parse the EPEX day-ahead prices response."""
    requested = timedelta(minutes=granularity_minutes)
    raw_slots, skipped = _parse_items_counted(data.get("timeSeries"), _parse_epex_entry, "EPEX")

    raw_slots.sort(key=lambda pair: pair[0])
    deduped: list[tuple[datetime, float]] = []
    for entry in raw_slots:
        if deduped and entry[0] == deduped[-1][0]:
            continue
        deduped.append(entry)
    dropped = len(raw_slots) - len(deduped)
    if dropped:
        _LOGGER.debug("dropped %d EPEX slot(s) with duplicate start times", dropped)
    raw_slots = deduped

    starts = [start for start, _ in raw_slots]
    spacings = [nxt - cur for cur, nxt in pairwise(starts)]
    if spacings:
        observed = Counter(spacings).most_common(1)[0][0]
        if observed != requested:
            _LOGGER.debug(
                "observed EPEX slot spacing %s differs from requested granularity %s",
                observed,
                requested,
            )
    else:
        observed = requested

    slots_list = []
    for i, (start, value) in enumerate(raw_slots):
        end = start + observed
        if i + 1 < len(starts):
            end = min(starts[i + 1], end)
        slots_list.append(
            EpexSlot(
                start=start,
                end=end,
                value_eur_per_kwh=round(value / EPEX_MWH_TO_KWH, 6),
            )
        )

    pub_time = _as_aware_datetime(data.get("publicationTime"))

    return EpexPayload(
        slots=tuple(slots_list),
        publication_time=pub_time,
        market_date=_as_date(data.get("marketDate")),
        slot_duration=observed,
        skipped_entries=skipped + dropped,
    )


def _parse_happy_hour_window(sub: Any) -> HappyHourWindow | None:
    if not isinstance(sub, dict):
        return None
    start = _as_aware_datetime(sub.get("startTime"))
    end = _as_aware_datetime(sub.get("endTime"))
    if start is None or end is None:
        return None
    return HappyHourWindow(start=start, end=end)


def parse_happy_hour_event(data: dict[str, Any]) -> HappyHourEvent:
    """Parse the happy-hour-event response."""
    n_skipped = 0
    windows: list[HappyHourWindow] = []
    for key in ("today", "tomorrow"):
        raw = data.get(key)
        if raw is None:
            continue
        window = _parse_happy_hour_window(raw)
        if window is None:
            n_skipped += 1
            continue
        windows.append(window)
    if n_skipped:
        _LOGGER.debug("skipped %d malformed happy hour window entries", n_skipped)
    windows.sort(key=lambda w: w.start)
    return HappyHourEvent(windows=tuple(windows), skipped_entries=n_skipped)


def _parse_happy_hour_data(raw: dict[str, Any]) -> HappyHourMonthData:
    comparison = None
    comp_raw = raw.get("comparisonToPreviousMonth")
    if isinstance(comp_raw, dict):
        comparison = HappyHourComparison(
            consumption_kwh_pct_change=_as_float_or_none(
                comp_raw.get("consumptionKWhPercentageChange")
            ),
            eligible_hours_pct_change=_as_float_or_none(
                comp_raw.get("numberOfEligibleHappyHoursPercentageChange")
            ),
            reward_euros_pct_change=_as_float_or_none(comp_raw.get("rewardEurosPercentageChange")),
        )
    return HappyHourMonthData(
        consumption_kwh=_as_float_or_none(raw.get("consumptionKWh")),
        eligible_hours=_as_int_or_none(raw.get("numberOfEligibleHappyHours")),
        reward_euros=_as_float_or_none(raw.get("rewardEuros")),
        is_calculation_ongoing=bool(raw.get("isCalculationOngoing", False)),
        comparison=comparison,
    )


def _parse_energy_cost_pair(raw: Any) -> EnergyCostPair | None:
    if not isinstance(raw, dict):
        return None
    return EnergyCostPair(
        kwh=_as_float_or_none(raw.get("kWh")),
        cost=_as_float_or_none(raw.get("cost")),
    )


def _parse_month_report_history_entry(entry: dict[str, Any]) -> MonthReportHistoryEntry | None:
    year_month = _as_year_month(entry.get("yearMonth"))
    if year_month is None:
        return None
    hh = entry.get("happyHour")
    return MonthReportHistoryEntry(
        year_month=year_month,
        happy_hour=_parse_happy_hour_data(hh) if isinstance(hh, dict) else None,
        electricity_offtake=_parse_energy_cost_pair(entry.get("electricityOfftake")),
        electricity_injection=_parse_energy_cost_pair(entry.get("electricityInjection")),
        gas=_parse_energy_cost_pair(entry.get("gas")),
    )


def _parse_simulated_flow(raw: Any, key: str) -> SimulatedFlow | None:
    if not isinstance(raw, dict):
        return None
    return SimulatedFlow(value=_as_float_or_none(raw.get(key)))


def _parse_simulated_energy(raw: Any) -> SimulatedEnergy | None:
    if not isinstance(raw, dict):
        return None
    return SimulatedEnergy(
        electricity_offtake=_parse_simulated_flow(raw.get("electricityOfftake"), "kWh"),
        electricity_injection=_parse_simulated_flow(raw.get("electricityInjection"), "kWh"),
        gas=_parse_simulated_flow(raw.get("gas"), "kWh"),
    )


def _parse_simulated_cost(raw: Any) -> SimulatedCost | None:
    if not isinstance(raw, dict):
        return None
    return SimulatedCost(
        electricity_offtake=_parse_simulated_flow(raw.get("electricityOfftake"), "amount"),
        electricity_injection=_parse_simulated_flow(raw.get("electricityInjection"), "amount"),
        total=_as_float_or_none(raw.get("total")),
        gas=_parse_simulated_flow(raw.get("gas"), "amount"),
    )


def _month_block_gas(block: Any) -> dict[str, Any] | None:
    gas = block.get("gas") if isinstance(block, dict) else None
    return gas if isinstance(gas, dict) else None


def _parse_month_gas(energy: Any, cost: Any) -> EnergyCostPair | None:
    energy_gas = _month_block_gas(energy)
    cost_gas = _month_block_gas(cost)
    if energy_gas is None and cost_gas is None:
        return None
    return EnergyCostPair(
        kwh=_as_float_or_none(energy_gas.get("kWh")) if energy_gas is not None else None,
        cost=_as_float_or_none(cost_gas.get("amount")) if cost_gas is not None else None,
    )


def _parse_month_electricity_energy(block: Any) -> UsageElectricityBreakdown | None:
    if not isinstance(block, dict):
        return None
    return UsageElectricityBreakdown(
        offtake=_parse_usage_energy_direction(block.get("electricityOfftake")),
        injection=_parse_usage_energy_direction(block.get("electricityInjection")),
    )


def _parse_month_electricity_costs(block: Any) -> UsageElectricityBreakdown | None:
    if not isinstance(block, dict):
        return None
    return UsageElectricityBreakdown(
        offtake=_parse_usage_cost_direction(block.get("electricityOfftake")),
        injection=_parse_usage_cost_direction(block.get("electricityInjection")),
    )


def parse_happy_hour_month_report(data: dict[str, Any]) -> HappyHourMonthReport:
    current = None
    simulated_energy = None
    simulated_cost = None
    gas = None
    month_energy = None
    month_costs = None
    costs_total = None
    month_raw = data.get("month")
    if isinstance(month_raw, dict):
        hh = month_raw.get("happyHour")
        if isinstance(hh, dict):
            current = _parse_happy_hour_data(hh)
        simulated_energy = _parse_simulated_energy(month_raw.get("simulatedEnergy"))
        simulated_cost = _parse_simulated_cost(month_raw.get("simulatedCost"))
        energy_raw = month_raw.get("energy")
        cost_raw = month_raw.get("cost")
        gas = _parse_month_gas(energy_raw, cost_raw)
        month_energy = _parse_month_electricity_energy(energy_raw)
        month_costs = _parse_month_electricity_costs(cost_raw)
        costs_total = _usage_cost_value(cost_raw, "total")

    history, skipped = _parse_items_counted(
        data.get("history"), _parse_month_report_history_entry, "month report history"
    )
    year_month = _as_year_month(data.get("yearMonth"))
    partial_historical_data = data.get("partialHistoricalData")
    partial_year_month_data = data.get("partialYearMonthData")
    return HappyHourMonthReport(
        current=current,
        history=tuple(history),
        year_month=year_month,
        partial_historical_data=(
            partial_historical_data if isinstance(partial_historical_data, bool) else None
        ),
        partial_year_month_data=(
            partial_year_month_data if isinstance(partial_year_month_data, bool) else None
        ),
        simulated_energy=simulated_energy,
        simulated_cost=simulated_cost,
        skipped_entries=skipped,
        gas=gas,
        energy=month_energy,
        costs=month_costs,
        costs_total=costs_total,
    )


def parse_feature_flag(data: dict[str, Any]) -> FeatureFlag:
    return FeatureFlag(
        value=bool(data.get("value")),
        reason=data.get("reason") if isinstance(data.get("reason"), str) else None,
    )


def _normalize_vocab(value: Any) -> str | None:
    """Lowercase an open-vocabulary code, passing non-strings through as None."""
    return value.lower() if isinstance(value, str) else None


def _parse_solar_surplus_slot(slot: dict[str, Any]) -> SolarSurplusSlot | None:
    start_time = _as_aware_datetime(slot.get("startTime"))
    if start_time is None:
        return None
    value_raw = slot.get("value")
    try:
        value = float(value_raw) if value_raw is not None else None
    except ValueError, TypeError:
        value = None
    return SolarSurplusSlot(
        start_time=start_time,
        value=value,
        level=_normalize_vocab(slot.get("level")),
    )


def _parse_solar_surplus_day(day: dict[str, Any]) -> SolarSurplusDay:
    slots = _parse_items(day.get("details"), _parse_solar_surplus_slot, "solar surplus")
    return SolarSurplusDay(
        forecast_date=_as_date(day.get("forecastDate")),
        forecast_creation_date=_as_aware_datetime(day.get("forecastCreationDate")),
        inference_key=_normalize_vocab(day.get("inferenceKey")),
        level=_normalize_vocab(day.get("level")),
        details=tuple(slots),
    )


def parse_solar_surplus_forecasts(data: dict[str, Any]) -> SolarSurplusForecasts:
    with _tally_nested_skips() as nested:
        days, skipped = _parse_items_counted(
            data.get("forecasts"), _parse_solar_surplus_day, "solar surplus"
        )
    return SolarSurplusForecasts(forecasts=tuple(days), skipped_entries=skipped + nested.count)


def _parse_tou_slot(s: dict[str, Any]) -> TouSlot | None:
    start_time = s.get("startTime")
    end_time = s.get("endTime")
    slot_code = s.get("slotCode")
    if (
        not isinstance(start_time, str)
        or not isinstance(end_time, str)
        or not isinstance(slot_code, str)
    ):
        return None
    return TouSlot(
        start_time=start_time,
        end_time=end_time,
        slot_code=canonicalise_slot_code(slot_code),
        cost_indicator=_as_cost_indicator(s.get("costIndicator")),
    )


def _as_cost_indicator(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _parse_tou_slots(data: Any) -> tuple[TouSlot, ...]:
    return tuple(_parse_items(data, _parse_tou_slot, "TOU slot"))


def _parse_tou_combined_slot(s: dict[str, Any]) -> TouCombinedSlot | None:
    start_time = s.get("startTime")
    end_time = s.get("endTime")
    supplier_code = s.get("supplierSlotCode")
    dgo_tgo_code = s.get("dgoTgoSlotCode")
    if (
        not isinstance(start_time, str)
        or not isinstance(end_time, str)
        or not isinstance(supplier_code, str)
        or not isinstance(dgo_tgo_code, str)
    ):
        return None
    return TouCombinedSlot(
        start_time=start_time,
        end_time=end_time,
        supplier_slot_code=canonicalise_slot_code(supplier_code),
        dgo_tgo_slot_code=canonicalise_slot_code(dgo_tgo_code),
        cost_indicator=_as_cost_indicator(s.get("costIndicator")),
    )


def _parse_tou_combined_slots(data: Any) -> tuple[TouCombinedSlot, ...]:
    return tuple(_parse_items(data, _parse_tou_combined_slot, "TOU combined slot"))


def _parse_tou_combined_direction(data: Any) -> TouCombinedDirectionSchedule | None:
    if not isinstance(data, dict):
        return None
    return TouCombinedDirectionSchedule(
        monday=_parse_tou_combined_slots(data.get("monday")),
        tuesday=_parse_tou_combined_slots(data.get("tuesday")),
        wednesday=_parse_tou_combined_slots(data.get("wednesday")),
        thursday=_parse_tou_combined_slots(data.get("thursday")),
        friday=_parse_tou_combined_slots(data.get("friday")),
        saturday=_parse_tou_combined_slots(data.get("saturday")),
        sunday=_parse_tou_combined_slots(data.get("sunday")),
    )


def _parse_tou_combined_schedule(data: Any) -> TouCombinedSchedule | None:
    if not isinstance(data, dict):
        return None
    return TouCombinedSchedule(
        supplier_active_configuration_id=_as_str_or_none(data.get("supplierActiveConfigurationId")),
        dgo_tgo_active_configuration_id=_as_str_or_none(data.get("dgoTgoActiveConfigurationId")),
        offtake=_parse_tou_combined_direction(data.get("offtake")),
        injection=_parse_tou_combined_direction(data.get("injection")),
    )


def _derive_optimal_slot_code(
    direction: Literal["offtake", "injection"],
    slots_by_weekday: Iterable[tuple[TouSlot, ...]],
) -> str | None:
    """Pick the week-wide cheapest (offtake) or dearest (injection) slot code by costIndicator."""
    ranked = [s for day in slots_by_weekday for s in day if s.cost_indicator is not None]
    if not ranked:
        return None
    picker = min if direction == "offtake" else max
    return picker(ranked, key=lambda s: (s.cost_indicator, s.slot_code)).slot_code


def _parse_tou_direction(
    data: Any, direction: Literal["offtake", "injection"]
) -> TouDirectionSchedule | None:
    if not isinstance(data, dict):
        return None
    weekdays = (
        _parse_tou_slots(data.get("monday")),
        _parse_tou_slots(data.get("tuesday")),
        _parse_tou_slots(data.get("wednesday")),
        _parse_tou_slots(data.get("thursday")),
        _parse_tou_slots(data.get("friday")),
        _parse_tou_slots(data.get("saturday")),
        _parse_tou_slots(data.get("sunday")),
    )
    wire_optimal = data.get("optimalTimeslotCode")
    optimal = (
        canonicalise_slot_code(wire_optimal)
        if isinstance(wire_optimal, str) and wire_optimal
        else _derive_optimal_slot_code(direction, weekdays)
    )
    return TouDirectionSchedule(
        optimal_timeslot_code=optimal,
        monday=weekdays[0],
        tuesday=weekdays[1],
        wednesday=weekdays[2],
        thursday=weekdays[3],
        friday=weekdays[4],
        saturday=weekdays[5],
        sunday=weekdays[6],
    )


def _parse_tou_schedule(data: Any) -> TouSchedule | None:
    if not isinstance(data, dict):
        return None
    config_id = data.get("activeConfigurationId")
    return TouSchedule(
        active_configuration_id=config_id if isinstance(config_id, str) else None,
        offtake=_parse_tou_direction(data.get("offtake"), "offtake"),
        injection=_parse_tou_direction(data.get("injection"), "injection"),
    )


def _parse_tou_grid_meter(meter: Any) -> TouGridMeterSchedule | None:
    if not isinstance(meter, dict):
        return None
    grid_meter_number = meter.get("gridMeterNumber")
    exclusive_night = meter.get("exclusiveNightMeter")
    return TouGridMeterSchedule(
        grid_meter_number=grid_meter_number if isinstance(grid_meter_number, str) else None,
        exclusive_night_meter=exclusive_night if isinstance(exclusive_night, bool) else None,
        supplier=_parse_tou_schedule(meter.get("supplierSchedule")),
        dgo_tgo=_parse_tou_schedule(meter.get("dgoTgoSchedule")),
        combined=_parse_tou_combined_schedule(meter.get("combinedSchedule")),
    )


def _parse_tou_schedule_item(item: dict[str, Any]) -> TouScheduleItem | None:
    ean = item.get("eanWithSuffix")
    if not isinstance(ean, str):
        return None
    meters = tuple(
        _parse_items(
            item.get("gridMeterTimeOfUseSchedules"), _parse_tou_grid_meter, "TOU grid meter"
        )
    )
    return TouScheduleItem(ean_with_suffix=ean, grid_meter_schedules=meters)


def parse_tou_schedules(data: dict[str, Any]) -> TouSchedulesResponse:
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(
            data.get("items"), _parse_tou_schedule_item, "TOU schedule"
        )
    return TouSchedulesResponse(items=tuple(items), skipped_entries=skipped + nested.count)


def _parse_usage_tou_parts(
    data: Any, slot_code_key: str, *, value_key: str
) -> tuple[UsageTouPart, ...]:
    def _parse_one(part: dict[str, Any]) -> UsageTouPart | None:
        slot_code = _as_str_or_none(part.get(slot_code_key))
        if slot_code is None:
            return None
        return UsageTouPart(
            slot_code=slot_code,
            value=_as_float_or_none(part.get(value_key)),
            percentage_of_sum=_as_float_or_none(part.get("percentageOfSum")),
            has_volume_simulation_percentage=_as_bool_or_none(
                part.get("hasVolumeSimulationPercentage")
            ),
        )

    return tuple(_parse_items(data, _parse_one, "usage TOU part"))


def _parse_usage_tou_cross_parts(data: Any, *, value_key: str) -> tuple[UsageTouCrossPart, ...]:
    """Parse the joint ``parts`` list, keeping both slot codes lossless and distinct."""

    def _parse_one(part: dict[str, Any]) -> UsageTouCrossPart | None:
        supplier_code = _as_str_or_none(part.get("supplierTimeOfUseTimeSlotCode"))
        distribution_code = _as_str_or_none(part.get("distributionTimeOfUseTimeSlotCode"))
        if supplier_code is None or distribution_code is None:
            return None
        return UsageTouCrossPart(
            supplier_slot_code=supplier_code,
            distribution_slot_code=distribution_code,
            value=_as_float_or_none(part.get(value_key)),
            percentage_of_sum=_as_float_or_none(part.get("percentageOfSum")),
        )

    return tuple(_parse_items(data, _parse_one, "usage TOU cross part"))


def _parse_usage_energy_direction(data: Any) -> UsageDirectionBreakdown | None:
    if not isinstance(data, dict):
        return None
    sum_raw = data.get("kWhSum")
    return UsageDirectionBreakdown(
        kwh_sum=_as_float_or_none(sum_raw),
        parts=_parse_usage_tou_cross_parts(data.get("parts"), value_key="kWh"),
        supplier_parts=_parse_usage_tou_parts(
            data.get("supplierParts"), "timeOfUseTimeSlotCode", value_key="kWh"
        ),
        distribution_parts=_parse_usage_tou_parts(
            data.get("distributionParts"), "timeOfUseTimeSlotCode", value_key="kWh"
        ),
    )


def _parse_usage_cost_direction(data: Any) -> UsageDirectionBreakdown | None:
    if not isinstance(data, dict):
        return None
    sum_raw = data.get("amountSum")
    return UsageDirectionBreakdown(
        amount_sum=_as_float_or_none(sum_raw),
        parts=_parse_usage_tou_cross_parts(data.get("parts"), value_key="amount"),
        supplier_parts=_parse_usage_tou_parts(
            data.get("supplierParts"), "timeOfUseTimeSlotCode", value_key="amount"
        ),
        distribution_parts=_parse_usage_tou_parts(
            data.get("distributionParts"), "timeOfUseTimeSlotCode", value_key="amount"
        ),
    )


def _parse_usage_electricity_energy(data: Any) -> UsageElectricityBreakdown | None:
    if not isinstance(data, dict):
        return None
    return UsageElectricityBreakdown(
        offtake=_parse_usage_energy_direction(data.get("offtake")),
        injection=_parse_usage_energy_direction(data.get("injection")),
        netto=_as_float_or_none(data.get("netto")),
    )


def _parse_usage_electricity_costs(data: Any) -> UsageElectricityBreakdown | None:
    if not isinstance(data, dict):
        return None
    return UsageElectricityBreakdown(
        offtake=_parse_usage_cost_direction(data.get("offtake")),
        injection=_parse_usage_cost_direction(data.get("injection")),
        netto=_as_float_or_none(data.get("netto")),
    )


def _usage_electricity_block(data: Any) -> Any:
    return data.get("electricity") if isinstance(data, dict) else None


def _usage_cost_value(data: Any, key: str) -> float | None:
    return _as_float_or_none(data.get(key)) if isinstance(data, dict) else None


def _parse_usage_gas(energy: Any, costs: Any) -> GasUsage | None:
    gas_raw = energy.get("gas") if isinstance(energy, dict) else None
    if not isinstance(gas_raw, dict):
        return None
    return GasUsage(kwh=_as_float_or_none(gas_raw.get("kWh")), cost=_usage_cost_value(costs, "gas"))


def _parse_usage_item(raw: dict[str, Any]) -> UsageItem | None:
    start = _as_aware_datetime(raw.get("start"))
    end = _as_aware_datetime(raw.get("end"))
    if start is None or end is None:
        return None
    energy = raw.get("energy")
    elec = _usage_electricity_block(energy)
    month_energy = _parse_usage_electricity_energy(elec)
    costs = raw.get("costs")
    simulated_energy = raw.get("simulatedEnergy")
    simulated_costs = raw.get("simulatedCosts")
    electricity = (
        ElectricityUsage(
            offtake_kwh=(
                month_energy.offtake.kwh_sum if month_energy.offtake is not None else None
            ),
            injection_kwh=(
                month_energy.injection.kwh_sum if month_energy.injection is not None else None
            ),
            netto_kwh=month_energy.netto,
        )
        if month_energy is not None
        else None
    )
    return UsageItem(
        start=start,
        end=end,
        partial_data=bool(raw.get("partialData", False)),
        electricity=electricity,
        gas=_parse_usage_gas(energy, costs),
        energy=month_energy,
        costs=_parse_usage_electricity_costs(_usage_electricity_block(costs)),
        simulated_energy=_parse_usage_electricity_energy(
            _usage_electricity_block(simulated_energy)
        ),
        simulated_costs=_parse_usage_electricity_costs(_usage_electricity_block(simulated_costs)),
        gas_and_electricity_cost=_usage_cost_value(costs, "gasAndElectricitySum"),
        simulated_gas=_parse_usage_gas(simulated_energy, simulated_costs),
        simulated_gas_and_electricity_cost=_usage_cost_value(
            simulated_costs, "gasAndElectricitySum"
        ),
    )


def parse_usage_details(data: dict[str, Any]) -> UsageDetailsResponse:
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(data.get("items"), _parse_usage_item, "usage")
        total_raw = data.get("total")
        total = _parse_usage_item(total_raw) if isinstance(total_raw, dict) else None
    return UsageDetailsResponse(
        items=tuple(items), total=total, skipped_entries=skipped + nested.count
    )


def _parse_metering_configuration(sub: Any) -> MeteringConfiguration | None:
    if not isinstance(sub, dict):
        return None
    return MeteringConfiguration(
        metering_method_frequency=_as_str_or_none(sub.get("meteringMethodFrequency")),
        metering_method_type=_as_str_or_none(sub.get("meteringMethodType")),
        metering_reads_for_information=_as_str_or_none(sub.get("meteringReadsForInformation")),
        register_type_configuration=_as_str_or_none(sub.get("registerTypeConfiguration")),
        smart_meter_regime=_as_str_or_none(sub.get("smartMeterRegime")),
        supplier_billing_frequency=_as_str_or_none(sub.get("supplierBillingFrequency")),
        meter_regime=_as_str_or_none(sub.get("meterRegime")),
    )


def _parse_auto_producer(sub: Any) -> AutoProducer | None:
    if not isinstance(sub, dict):
        return None
    return AutoProducer(
        active=bool(sub.get("active")),
        date_from=_as_date(sub.get("dateFrom")),
        installation_year_before_2024=_as_bool_or_none(sub.get("installationYearBefore2024")),
        kva=_as_float_or_none(sub.get("kva")),
    )


def _parse_service_point_installation(sub: Any) -> ServicePointInstallation | None:
    if not isinstance(sub, dict):
        return None
    sharing_raw = sub.get("energySharingList")
    sharing, sharing_skipped = _parse_raw_mappings(sharing_raw)
    _record_nested_skips(sharing_skipped)
    return ServicePointInstallation(
        installation_id=_as_str_or_none(sub.get("installationId")),
        rtp_component_id=_as_str_or_none(sub.get("RTPComponentID")),
        budget_meter=bool(sub.get("budgetMeter")),
        budget_meter_from_date=_as_date(sub.get("budgetMeterFromDate")),
        service_component=_as_str_or_none(sub.get("serviceComponent")),
        auto_producer=_parse_auto_producer(sub.get("autoProducer")),
        energy_sharing_list=sharing,
        gas_conversion_coefficient=_as_float_or_none(sub.get("gasConversionCoefficient")),
        metering_configuration=_parse_metering_configuration(sub.get("meteringConfiguration")),
    )


def _parse_service_point_market_details(sub: Any) -> ServicePointMarketDetails | None:
    if not isinstance(sub, dict):
        return None
    return ServicePointMarketDetails(
        dgo=_as_str_or_none(sub.get("dgo")),
        grid=_as_str_or_none(sub.get("grid")),
        installation=_parse_service_point_installation(sub.get("installation")),
    )


def parse_service_point(data: dict[str, Any], requested_ean: str) -> ServicePoint:
    """Parse a service-point response, keying ean_energy_types by the bare payload EAN."""
    division = _as_str_or_none(data.get("division"))
    ean = _as_str_or_none(data.get("ean"))
    ean_map = {} if division is None else {bare_ean(ean or requested_ean): division}
    with _tally_nested_skips() as nested:
        market_details = _parse_service_point_market_details(data.get("marketDetails"))
    return ServicePoint(
        ean_energy_types=MappingProxyType(ean_map),
        ean=ean,
        division=division,
        type=_as_str_or_none(data.get("type")),
        charging_station=bool(data.get("chargingStation")),
        ean_blocked=_as_bool_or_none(data.get("eanBlocked")),
        premises_id=_as_str_or_none(data.get("premisesId")),
        market_details=market_details,
        skipped_entries=nested.count,
    )


def _parse_measured_window(sub: Any) -> MeasuredDataWindow | None:
    if not isinstance(sub, dict):
        return None
    return MeasuredDataWindow(
        available=bool(sub.get("available")),
        start=_as_aware_datetime(sub.get("start")),
        end=_as_aware_datetime(sub.get("end")),
    )


def _parse_data_availability(sub: Any) -> DataAvailability | None:
    measured = sub.get("measured") if isinstance(sub, dict) else None
    if not isinstance(measured, dict):
        return None
    return DataAvailability(
        quarter_hourly=_parse_measured_window(measured.get("quarterHourly")),
        daily=_parse_measured_window(measured.get("daily")),
    )


def _parse_metering_data_source(sub: Any, status_key: str) -> MeteringDataSource | None:
    if not isinstance(sub, dict):
        return None
    return MeteringDataSource(
        active=bool(sub.get("active")),
        applicable=bool(sub.get("applicable")),
        service_start_date=_as_aware_datetime(sub.get("serviceStartDate")),
        service_end_date=_as_aware_datetime(sub.get("serviceEndDate")),
        status=_as_str_or_none(sub.get(status_key)),
        type=_as_str_or_none(sub.get("type")),
        upgradable_to=_as_str_or_none(sub.get("upgradableTo")),
    )


def _parse_metering_data_sources(sub: Any) -> MeteringDataSources | None:
    if not isinstance(sub, dict):
        return None
    return MeteringDataSources(
        p1=_parse_metering_data_source(sub.get("p1"), "dongleStatus"),
        p4=_parse_metering_data_source(sub.get("p4"), "mandateStatus"),
        billing=_parse_metering_data_source(sub.get("billing"), "status"),
        meter_reads=_parse_metering_data_source(sub.get("meterReads"), "status"),
        imv=_parse_metering_data_source(sub.get("imv"), "status"),
    )


def _parse_metering_service_point(item: dict[str, Any]) -> MeteringServicePoint | None:
    ean = _as_str_or_none(item.get("ean"))
    if ean is None:
        return None
    return MeteringServicePoint(
        ean=ean,
        ean_with_suffix=_as_str_or_none(item.get("eanWithSuffix")),
        division=_as_str_or_none(item.get("division")),
        metering_method_type=_as_str_or_none(item.get("meteringMethodType")),
        has_solar=bool(item.get("hasSolar")),
        region=_as_str_or_none(item.get("region")),
        dgo=_as_str_or_none(item.get("dgo")),
        data_availability=_parse_data_availability(item.get("dataAvailability")),
        data_sources=_parse_metering_data_sources(item.get("dataSources")),
    )


def parse_service_points(data: dict[str, Any]) -> MeteringServicePointsResponse:
    items, skipped = _parse_items_counted(
        data.get("items"), _parse_metering_service_point, "service point"
    )
    return MeteringServicePointsResponse(items=tuple(items), skipped_entries=skipped)


def _parse_meter_register_read(raw: dict[str, Any]) -> MeterRegisterRead | None:
    index_read = raw.get("indexRead")
    if isinstance(index_read, bool) or not isinstance(index_read, int | float):
        return None
    return MeterRegisterRead(
        meter_number=_as_str_or_none(raw.get("meterNumber")),
        register_number=_as_str_or_none(raw.get("registerNumber")),
        index_read=float(index_read),
        unit=_as_str_or_none(raw.get("unit")),
        register_type=_as_str_or_none(raw.get("registerType")),
        direction=_as_str_or_none(raw.get("direction")),
        active=bool(raw.get("active")),
        minimum_index_read_range=_as_float_or_none(raw.get("minimumIndexReadRange")),
        maximum_index_read_range=_as_float_or_none(raw.get("maximumIndexReadRange")),
    )


def _parse_meter_read(item: dict[str, Any]) -> MeterRead | None:
    ean = _as_str_or_none(item.get("ean"))
    read_date = _as_date(item.get("meterReadDate"))
    if ean is None or read_date is None:
        return None
    raw_registers = item.get("registers")
    registers, skipped_registers = _parse_items_counted(
        raw_registers, _parse_meter_register_read, "meter register"
    )
    if raw_registers and not registers:
        return None
    _record_nested_skips(skipped_registers)
    return MeterRead(
        ean=ean,
        read_date=read_date,
        ean_with_suffix=_as_str_or_none(item.get("eanWithSuffix")),
        division=_as_str_or_none(item.get("division")),
        origin=_as_str_or_none(item.get("origin")),
        registers=tuple(registers),
    )


def parse_meter_reads(data: dict[str, Any]) -> MeterReadsResponse:
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(data.get("items"), _parse_meter_read, "meter read")
    ordered = sorted(items, key=lambda m: (m.read_date, m.ean, m.origin or "", m.division or ""))
    return MeterReadsResponse(items=tuple(ordered), skipped_entries=skipped + nested.count)


def _parse_payment_slice(raw: dict[str, Any]) -> PaymentSlice | None:
    payment_date = _as_date(raw.get("date"))
    if payment_date is None:
        return None
    return PaymentSlice(payment_date=payment_date, status=_as_str_or_none(raw.get("status")))


def parse_monthly_billed_budget(data: dict[str, Any]) -> MonthlyBilledBudget:
    payments, skipped = _parse_items_counted(
        data.get("payments"), _parse_payment_slice, "budget payment"
    )
    return MonthlyBilledBudget(
        start_date=_as_date(data.get("from")),
        end_date=_as_date(data.get("to")),
        already_used_amount=_as_float_or_none(data.get("alreadyUsedAmount")),
        already_used_amount_ratio=_as_float_or_none(data.get("alreadyUsedAmountRatio")),
        already_paid_amount=_as_float_or_none(data.get("alreadyPaidAmount")),
        expected_cost_amount=_as_float_or_none(data.get("expectedCostAmount")),
        expected_month_cost_amount=_as_float_or_none(data.get("expectedMonthCostAmount")),
        current_month_cost_amount=_as_float_or_none(data.get("currentMonthCostAmount")),
        last_invoiced_amount=_as_float_or_none(data.get("lastInvoicedAmount")),
        payments=tuple(payments),
        skipped_entries=skipped,
    )


def parse_billing_period_usage(data: dict[str, Any]) -> BillingPeriodUsage:
    return BillingPeriodUsage(
        start_date=_as_date(data.get("startDate")),
        end_date=_as_date(data.get("endDate")),
        expected_year_invoice=_as_float_or_none(data.get("expectedYearInvoice")),
        used_amount=_as_float_or_none(data.get("usedAmount")),
        used_amount_ratio=_as_float_or_none(data.get("usedAmountRatio")),
        used_amount_failure_reason=_as_str_or_none(data.get("usedAmountFailureReason")),
    )


def _parse_bbp_proposal_factor(raw: dict[str, Any]) -> BudgetBillingPlanProposalFactor:
    return BudgetBillingPlanProposalFactor(
        event=_as_str_or_none(raw.get("event")),
        weight=_as_float_or_none(raw.get("weight")),
        change_type=_as_str_or_none(raw.get("changeType")),
    )


def _parse_bbp_proposal(sub: Any) -> tuple[BudgetBillingPlanProposal | None, int]:
    if not isinstance(sub, dict):
        return None, 0
    factors, skipped = _parse_items_counted(
        sub.get("evaluationContext"), _parse_bbp_proposal_factor, "proposal factor"
    )
    proposal = BudgetBillingPlanProposal(
        change_type=_as_str_or_none(sub.get("changeType")),
        simulation_date=_as_date(sub.get("simulationDate")),
        proposed_amount=_as_float_or_none(sub.get("proposedAmount")),
        significant=bool(sub.get("significant")),
        outlier=bool(sub.get("outlier")),
        evaluation_context=tuple(factors),
    )
    return proposal, skipped


def _parse_bbp_limits(sub: Any) -> BudgetBillingPlanLimits | None:
    if not isinstance(sub, dict):
        return None
    return BudgetBillingPlanLimits(
        lower_limit=_as_float_or_none(sub.get("lowerLimit")),
        upper_limit=_as_float_or_none(sub.get("upperLimit")),
        exceptional_limit=_as_float_or_none(sub.get("exceptionalLimit")),
    )


def _parse_budget_billing_plan(sub: Any) -> tuple[BudgetBillingPlan | None, int]:
    if not isinstance(sub, dict):
        return None, 0
    raw_slices = sub.get("paymentSlices") or sub.get("slices")
    slices, skipped = _parse_items_counted(raw_slices, _parse_payment_slice, "payment slice")
    plan = BudgetBillingPlan(
        current_amount=_as_float_or_none(sub.get("currentAmount")),
        monthly_amount=_as_float_or_none(sub.get("monthlyAmount")),
        billing_cycle=_as_str_or_none(sub.get("billingCycle")),
        remaining_slices=_as_int_or_none(sub.get("remainingSlices")),
        amount_paid=_as_float_or_none(sub.get("amountPaid")),
        billing_cycle_total=_as_float_or_none(sub.get("billingCycleTotal")),
        next_partial_invoice_date=_as_date(sub.get("nextPartialInvoiceDate")),
        payment_slices=tuple(slices),
    )
    return plan, skipped


def _parse_bbp_contract_period(
    raw: dict[str, Any],
) -> tuple[BudgetBillingPlanContractPeriod, int]:
    plan, plan_skipped = _parse_budget_billing_plan(raw.get("budgetBillingPlan"))
    proposal, proposal_skipped = _parse_bbp_proposal(raw.get("bbpProposal"))
    period = BudgetBillingPlanContractPeriod(
        contract_id=_as_str_or_none(raw.get("contractId")),
        energy_contract_configuration_id=_as_str_or_none(raw.get("energyContractConfigurationId")),
        division=_as_str_or_none(raw.get("division")),
        start_date=_as_date(raw.get("startDate")),
        end_date=_as_date(raw.get("endDate")),
        is_contract_for_chm=bool(raw.get("isContractForCHM")),
        is_contract_for_bana=bool(raw.get("isContractForBANA")),
        is_contract_for_uncommon_registers=bool(raw.get("isContractForUncommonRegisters")),
        plan=plan,
        plan_updatable=bool(raw.get("budgetBillingPlanUpdatable")),
        plan_updatable_information=_as_str_or_none(
            raw.get("budgetBillingPlanUpdatableInformation")
        ),
        update_limits=_parse_bbp_limits(raw.get("bbpUpdateLimits")),
        proposal=proposal,
        proposal_evaluation_status=_as_str_or_none(raw.get("bbpProposalEvaluationStatus")),
        expected_periodic_invoice_amount=_as_float_or_none(
            raw.get("expectedPeriodicInvoiceAmount")
        ),
        remaining_amount=_as_float_or_none(raw.get("remainingAmount")),
        has_insufficient_history_after_move=bool(raw.get("hasInsufficientHistoryAfterMove")),
        has_meter_replacement=bool(raw.get("hasMeterReplacement")),
    )
    return period, plan_skipped + proposal_skipped


def parse_budget_billing_plan_details(data: dict[str, Any]) -> BudgetBillingPlanDetails:
    plan, plan_skipped = _parse_budget_billing_plan(data.get("budgetBillingPlan"))
    proposal, proposal_skipped = _parse_bbp_proposal(data.get("bbpProposal"))
    periods, periods_skipped = _parse_items_counted(
        data.get("periodDetailsPerContract"),
        _parse_bbp_contract_period,
        "budget billing plan contract period",
    )
    nested_skipped = sum(skipped for _period, skipped in periods)
    return BudgetBillingPlanDetails(
        business_agreement_id=_as_str_or_none(data.get("businessAgreementId")),
        start_date=_as_date(data.get("startDate")),
        end_date=_as_date(data.get("endDate")),
        plan=plan,
        plan_updatable=bool(data.get("budgetBillingPlanUpdatable")),
        plan_updatable_information=_as_str_or_none(
            data.get("budgetBillingPlanUpdatableInformation")
        ),
        update_limits=_parse_bbp_limits(data.get("bbpUpdateLimits")),
        proposal=proposal,
        proposal_evaluation_status=_as_str_or_none(data.get("bbpProposalEvaluationStatus")),
        expected_periodic_invoice_amount=_as_float_or_none(
            data.get("expectedPeriodicInvoiceAmount")
        ),
        remaining_amount=_as_float_or_none(data.get("remainingAmount")),
        has_different_billing_cycle=bool(data.get("hasDifferentBillingCycle")),
        has_different_invoice_frequencies=bool(data.get("hasDifferentInvoiceFrequencies")),
        has_unaligned_billing_periods=bool(data.get("hasUnalignedBillingPeriods")),
        has_chm=bool(data.get("hasCHM")),
        has_bana=bool(data.get("hasBANA")),
        has_uncommon_registers=bool(data.get("hasUncommonRegisters")),
        has_insufficient_history_after_move=bool(data.get("hasInsufficientHistoryAfterMove")),
        has_meter_replacement=bool(data.get("hasMeterReplacement")),
        contract_periods=tuple(period for period, _skipped in periods),
        skipped_entries=plan_skipped + proposal_skipped + periods_skipped + nested_skipped,
    )


def parse_happy_hour_eligibility(data: dict[str, Any]) -> HappyHourEligibility:
    raw_reasons = data.get("reasons")
    candidates = raw_reasons if isinstance(raw_reasons, list) else []
    reasons = tuple(reason for reason in candidates if isinstance(reason, str) and reason)
    skipped = len(candidates) - len(reasons)
    if skipped:
        _LOGGER.debug("skipped %d malformed happy hour eligibility reason entries", skipped)
    return HappyHourEligibility(
        eligible=_as_bool_or_none(data.get("eligible")),
        reasons=reasons,
        skipped_entries=skipped,
    )


def parse_happy_hour_service_status(data: dict[str, Any]) -> HappyHourServiceStatus:
    return HappyHourServiceStatus(
        status=_as_str_or_none(data.get("status")),
        status_date=_as_aware_datetime(data.get("statusDate")),
    )


def _parse_energy_data_availability(value: Any) -> EnergyScoreDataAvailability | None:
    if not isinstance(value, dict):
        return None
    return EnergyScoreDataAvailability(
        meter_type=_as_str_or_none(value.get("meterType")),
        automatic_data_flow=_as_str_or_none(value.get("automaticDataFlow")),
        has_meter_reads_in_current_month=_as_bool_or_none(value.get("hasMeterReadsInCurrentMonth")),
        has_consumption_data_end_of_month=_as_bool_or_none(
            value.get("hasConsumptionDataEndOfMonth")
        ),
    )


def _parse_energy_score_question_answer(value: Any) -> EnergyScoreQuestionAnswer | None:
    if not isinstance(value, dict):
        return None
    return EnergyScoreQuestionAnswer(
        question_id=_as_int_or_none(value.get("id")),
        answer_score_value=_as_int_or_none(value.get("answerScoreValue")),
        answer_bool=_as_bool_or_none(value.get("answerBool")),
        answer_label=_as_str_or_none(value.get("answerLabel")),
    )


def _parse_energy_score_criteria(value: Any) -> EnergyScoreCriteria | None:
    if not isinstance(value, dict):
        return None
    return EnergyScoreCriteria(
        consumption_availability=_as_bool_or_none(value.get("consumptionAvailability")),
        energy_question=_as_bool_or_none(value.get("energyQuestion")),
        has_checked_monthly_graph=_as_bool_or_none(value.get("hasCheckedMonthlyGraph")),
        sobriety_electricity=_as_bool_or_none(value.get("sobrietyElectricity")),
        sobriety_gas=_as_bool_or_none(value.get("sobrietyGas")),
    )


def _parse_energy_score_actions(value: Any) -> EnergyScoreActions | None:
    if not isinstance(value, dict):
        return None
    return EnergyScoreActions(
        activate_automatic_data=_as_bool_or_none(value.get("activateAutomaticData")),
        enter_meter_reads=_as_bool_or_none(value.get("enterMeterReads")),
        present_energy_question=_as_bool_or_none(value.get("presentEnergyQuestion")),
    )


def _parse_energy_score_details(details: Any) -> EnergyScoreDetails | None:
    if not isinstance(details, dict):
        return None
    availability = _as_object(details.get("consumptionGranularityAvailabilityDetails"))
    return EnergyScoreDetails(
        contract_configuration=_as_str_or_none(details.get("contractConfiguration")),
        viewed_energy_score_details=_as_bool_or_none(details.get("viewedEnergyScoreDetails")),
        has_checked_monthly_graph_details=_as_bool_or_none(
            details.get("hasCheckedMonthlyGraphDetails")
        ),
        energy_question=_parse_energy_score_question_answer(details.get("energyQuestionDetails")),
        electricity=_parse_energy_data_availability(availability.get("electricity")),
        gas=_parse_energy_data_availability(availability.get("gas")),
    )


def parse_energy_score(data: dict[str, Any]) -> EnergyScore:
    return EnergyScore(
        business_agreement_number=_as_str_or_none(data.get("businessAgreementNumber")),
        score=_as_str_or_none(data.get("score")),
        last_updated=_as_date(data.get("lastUpdated")),
        criteria=_parse_energy_score_criteria(data.get("scoring")),
        actions=_parse_energy_score_actions(data.get("actions")),
        details=_parse_energy_score_details(data.get("details")),
    )


def _parse_ev_service(raw: dict[str, Any]) -> EvService | None:
    service_type = _as_str_or_none(raw.get("type"))
    if service_type is None:
        return None
    return EvService(
        type=service_type,
        status=_as_str_or_none(raw.get("status")),
        activation=_as_aware_datetime(raw.get("activation")),
        deactivation=_as_aware_datetime(raw.get("deactivation")),
    )


def parse_ev_service_info(data: dict[str, Any]) -> EvServiceInfo:
    services, skipped = _parse_items_counted(data.get("services"), _parse_ev_service, "EV service")
    return EvServiceInfo(
        has_rewardable_contract=_as_bool_or_none(data.get("hasRewardableContract")),
        customer_onboarded=_as_bool_or_none(data.get("customerOnboarded")),
        services=tuple(services),
        skipped_entries=skipped,
    )


def _as_id(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _parse_capability(value: Any) -> bool | None:
    return _as_bool_or_none(value.get("isCapable")) if isinstance(value, dict) else None


def _parse_vehicle_capabilities(value: Any) -> VehicleCapabilities | None:
    if not isinstance(value, dict):
        return None
    return VehicleCapabilities(
        information=_parse_capability(value.get("information")),
        charge_state=_parse_capability(value.get("chargeState")),
        location=_parse_capability(value.get("location")),
        odometer=_parse_capability(value.get("odometer")),
        set_max_current=_parse_capability(value.get("setMaxCurrent")),
        start_charging=_parse_capability(value.get("startCharging")),
        stop_charging=_parse_capability(value.get("stopCharging")),
        smart_charging=_parse_capability(value.get("smartCharging")),
    )


def _parse_vehicle_charge_state(value: Any) -> VehicleChargeState | None:
    if not isinstance(value, dict):
        return None
    return VehicleChargeState(
        status=_normalize_vocab(value.get("status")),
        updated_at=_as_aware_datetime(value.get("updatedAt")),
        charge_power=_as_float_or_none(value.get("chargePower")),
        battery_level=_as_int_or_none(value.get("batteryLevel")),
        max_battery_level=_as_int_or_none(value.get("maxBatteryLevel")),
        range=_as_int_or_none(value.get("range")),
        policy_state=_normalize_vocab(value.get("policyState")),
        session_type=_normalize_vocab(value.get("sessionType")),
        session_has_error=_as_bool_or_none(value.get("sessionHasError")),
        business_agreement_number=_as_str_or_none(value.get("businessAgreementNumber")),
    )


def _parse_electric_vehicle(raw: dict[str, Any]) -> ElectricVehicle | None:
    vehicle_id = _as_id(raw.get("id"))
    if vehicle_id is None:
        return None
    return ElectricVehicle(
        id=vehicle_id,
        vin=_as_str_or_none(raw.get("vin")),
        active=_as_bool_or_none(raw.get("active")),
        reachable=_as_bool_or_none(raw.get("reachable")),
        model_name=_as_str_or_none(raw.get("modelName")),
        display_name=_as_str_or_none(raw.get("displayName")),
        brand_name=_as_str_or_none(raw.get("brandName")),
        brand_id=_as_int_or_none(raw.get("brandId")),
        brand_logo_url=_as_str_or_none(raw.get("brandLogoUrl")),
        year=_as_int_or_none(raw.get("year")),
        capabilities=_parse_vehicle_capabilities(raw.get("capabilities")),
        charge_state=_parse_vehicle_charge_state(raw.get("chargeState")),
        updated_at=_as_aware_datetime(raw.get("updatedAt")),
        created_at=_as_aware_datetime(raw.get("createdAt")),
    )


def parse_electric_vehicles(data: dict[str, Any]) -> ElectricVehiclesResponse:
    items, skipped = _parse_items_counted(
        data.get("items"), _parse_electric_vehicle, "electric vehicle"
    )
    return ElectricVehiclesResponse(items=tuple(items), skipped_entries=skipped)


def _as_wall_time(value: Any) -> time | None:
    if not isinstance(value, str):
        return None
    try:
        return time.fromisoformat(value)
    except ValueError:
        _LOGGER.debug("malformed time value: %s", value)
        return None


def _parse_departure_times(value: Any) -> DepartureTimes | None:
    if not isinstance(value, dict):
        return None
    days = _as_object(value.get("currentValue"))
    return DepartureTimes(
        mode=_normalize_vocab(value.get("enable")),
        monday=_as_wall_time(days.get("monday")),
        tuesday=_as_wall_time(days.get("tuesday")),
        wednesday=_as_wall_time(days.get("wednesday")),
        thursday=_as_wall_time(days.get("thursday")),
        friday=_as_wall_time(days.get("friday")),
        saturday=_as_wall_time(days.get("saturday")),
        sunday=_as_wall_time(days.get("sunday")),
    )


def _parse_charge_setting_value(value: Any) -> ChargeSettingValue | None:
    if not isinstance(value, dict):
        return None
    return ChargeSettingValue(
        mode=_normalize_vocab(value.get("enable")),
        current_value=_as_int_or_none(value.get("currentValue")),
        min_value=_as_int_or_none(value.get("minValue")),
        max_value=_as_int_or_none(value.get("maxValue")),
    )


def parse_vehicle_charge_settings(data: dict[str, Any]) -> VehicleChargeSettings:
    return VehicleChargeSettings(
        departure_times=_parse_departure_times(data.get("departureTimes")),
        smart_charging_enabled=_as_bool_or_none(data.get("smartChargingEnabled")),
        solar_charging_enabled=_as_bool_or_none(data.get("solarChargingEnabled")),
        battery_reserve=_parse_charge_setting_value(data.get("batteryReserve")),
        target_battery_level=_parse_charge_setting_value(data.get("targetBatteryLevel")),
        max_target_battery_level=_as_int_or_none(data.get("maxAllowedTargetSoC")),
    )


def _parse_smart_charge_outcome(value: Any) -> SmartChargeOutcome | None:
    if not isinstance(value, dict):
        return None
    off_target = _as_object(value.get("offTarget"))
    return SmartChargeOutcome(
        state=_normalize_vocab(value.get("state")),
        battery_level_at_ready_by=_as_int_or_none(off_target.get("batteryLevelAtReadyBy")),
        minimum_charge_target_reached_at=_as_aware_datetime(
            off_target.get("minimumChargeTargetReachedAt")
        ),
    )


def _parse_charging_session(raw: dict[str, Any]) -> ChargingSession | None:
    session_id = _as_id(raw.get("id"))
    if session_id is None:
        return None
    return ChargingSession(
        id=session_id,
        vehicle_name=_as_str_or_none(raw.get("vehicleName")),
        session_type=_normalize_vocab(raw.get("sessionType")),
        status=_normalize_vocab(raw.get("status")),
        source=_normalize_vocab(raw.get("source")),
        start=_as_aware_datetime(raw.get("start")),
        end=_as_aware_datetime(raw.get("end")),
        pause_end=_as_aware_datetime(raw.get("pauseEnd")),
        battery_level_start=_as_int_or_none(raw.get("batteryLevelStart")),
        battery_level_end=_as_int_or_none(raw.get("batteryLevelEnd")),
        total_consumption_kwh=_as_float_or_none(raw.get("totalConsumptionKwh")),
        cost=_as_float_or_none(raw.get("cost")),
        reward=_as_float_or_none(raw.get("reward")),
        business_agreement_number=_as_str_or_none(raw.get("businessAgreementNumber")),
        smart_charge_outcome=_parse_smart_charge_outcome(raw.get("smartChargeOutcome")),
        updated_at=_as_aware_datetime(raw.get("updatedAt")),
    )


def _parse_charging_session_consumption(raw: dict[str, Any]) -> ChargingSessionConsumption | None:
    start = _as_aware_datetime(raw.get("start"))
    kwh = raw.get("kwh")
    if start is None or isinstance(kwh, bool) or not isinstance(kwh, int | float):
        return None
    return ChargingSessionConsumption(start=start, kwh=float(kwh))


def parse_charging_session_details(data: dict[str, Any]) -> ChargingSessionDetails:
    raw_session = data.get("session")
    consumptions, skipped = _parse_items_counted(
        data.get("consumptions"), _parse_charging_session_consumption, "charging consumption"
    )
    session = None
    if isinstance(raw_session, dict):
        session = _parse_charging_session(raw_session)
    if raw_session is not None and session is None:
        _LOGGER.debug("skipped malformed charging session: %r", raw_session)
        skipped += 1
    return ChargingSessionDetails(
        session=session,
        consumptions=tuple(consumptions),
        skipped_entries=skipped,
    )


def parse_charging_session_charge_settings(data: dict[str, Any]) -> ChargingSessionChargeSettings:
    return ChargingSessionChargeSettings(
        target_battery_level=_as_int_or_none(data.get("targetBatteryLevel")),
        departure_time_override=_as_aware_datetime(data.get("departureTimeOverride")),
        direct=_as_bool_or_none(data.get("direct")),
    )


def parse_charging_sessions_page(data: dict[str, Any]) -> ChargingSessionsPage:
    items, skipped = _parse_items_counted(
        data.get("items"), _parse_charging_session, "charging session"
    )
    page = _as_object(data.get("page"))
    return ChargingSessionsPage(
        items=tuple(items),
        page_number=_as_int_or_none(page.get("number")),
        page_size=_as_int_or_none(page.get("size")),
        total_items=_as_int_or_none(page.get("totalItems")),
        total_pages=_as_int_or_none(page.get("totalPages")),
        skipped_entries=skipped,
    )


def _parse_charging_sessions_summary_entry(
    raw: dict[str, Any],
) -> ChargingSessionsSummaryEntry | None:
    start = _as_aware_datetime(raw.get("start"))
    if start is None:
        return None
    return ChargingSessionsSummaryEntry(
        start=start,
        session_count=_as_int_or_none(raw.get("sessionCount")),
        total_consumption_kwh=_as_float_or_none(raw.get("totalConsumptionKwh")),
        managed_consumption_kwh=_as_float_or_none(raw.get("managedConsumptionKwh")),
        public_consumption_kwh=_as_float_or_none(raw.get("publicConsumptionKwh")),
        cost=_as_float_or_none(raw.get("cost")),
        reward=_as_float_or_none(raw.get("reward")),
    )


def parse_charging_sessions_summary(data: dict[str, Any]) -> ChargingSessionsSummary:
    items, skipped = _parse_items_counted(
        data.get("items"), _parse_charging_sessions_summary_entry, "charging sessions summary"
    )
    return ChargingSessionsSummary(
        oldest_session_reached=_as_bool_or_none(data.get("oldestSessionReached")),
        items=tuple(items),
        skipped_entries=skipped,
    )


def _parse_contact_channel(sub: Any) -> ContactChannel | None:
    if not isinstance(sub, dict):
        return None
    return ContactChannel(
        address=_as_str_or_none(sub.get("address")),
        number=_as_str_or_none(sub.get("number")),
        country_code=_as_str_or_none(sub.get("countryCode")),
        standard=bool(sub.get("standard")),
        do_not_use=bool(sub.get("doNotUse")),
        index=_as_str_or_none(sub.get("index")),
    )


def _parse_address(sub: Any) -> ConsumptionAddress | None:
    if not isinstance(sub, dict):
        return None
    return ConsumptionAddress(
        street=_as_str_or_none(sub.get("street")),
        house_number=_as_str_or_none(sub.get("houseNumber")),
        postal_code=_as_str_or_none(sub.get("postalCode")),
        city=_as_str_or_none(sub.get("city")),
        country=_as_str_or_none(sub.get("country")),
        country_code=_as_str_or_none(sub.get("countryCode")),
        premises_number=_as_str_or_none(sub.get("premisesNumber")),
        box_number=_as_str_or_none(sub.get("boxNumber")),
        po_box=_as_str_or_none(sub.get("poBox")),
        floor=_as_str_or_none(sub.get("floor")),
        room_number=_as_str_or_none(sub.get("roomNumber")),
        supplement=_as_str_or_none(sub.get("supplement")),
        location_supplement=_as_str_or_none(sub.get("locationSupplement")),
    )


def _parse_primary_contact(sub: Any) -> PrimaryContact | None:
    if not isinstance(sub, dict):
        return None
    return PrimaryContact(
        address=_parse_address(sub.get("address")),
        email_address=_parse_contact_channel(sub.get("emailAddress")),
        mobile_number=_parse_contact_channel(sub.get("mobileNumber")),
        phone_number=_parse_contact_channel(sub.get("phoneNumber")),
    )


def parse_customer_account_detail(data: dict[str, Any]) -> CustomerAccountDetail:
    """Parse the customer-accounts/{can} response, raising without a customerAccountNumber."""
    can = _as_str_or_none(data.get("customerAccountNumber"))
    if can is None:
        msg = "customer account detail response has no customerAccountNumber"
        raise EngieBeInvalidResponseError(msg)
    return CustomerAccountDetail(
        customer_account_number=can,
        segment=_as_str_or_none(data.get("segment")),
        language=_as_str_or_none(data.get("language")),
        name=_as_str_or_none(data.get("name")),
        type=_as_str_or_none(data.get("type")),
        title=_as_str_or_none(data.get("title")),
        first_name=_as_str_or_none(data.get("firstName")),
        last_name=_as_str_or_none(data.get("lastName")),
        nick_name=_as_str_or_none(data.get("nickName")),
        partner_first_name=_as_str_or_none(data.get("partnerFirstName")),
        partner_last_name=_as_str_or_none(data.get("partnerLastName")),
        organisation_name1=_as_str_or_none(data.get("organisationName1")),
        organisation_name2=_as_str_or_none(data.get("organisationName2")),
        gender=_as_str_or_none(data.get("gender")),
        nationality=_as_str_or_none(data.get("nationality")),
        legal_form=_as_str_or_none(data.get("legalForm")),
        birth_date=_as_date(data.get("birthDate")),
        company_number=_as_str_or_none(data.get("companyNumber")),
        vat_number=_as_str_or_none(data.get("vatNumber")),
        vat_liable=bool(data.get("vatLiable")),
        belgian_vat_co_contractor=bool(data.get("belgianVATCoContractor")),
        relevant_for_injection_invoice_vat_rule=bool(
            data.get("relevantForInjectionInvoiceVATRule")
        ),
        national_register_number=_as_str_or_none(data.get("nationalRegisterNumber")),
        einvoice=_as_str_or_none(data.get("einvoice")),
        primary_contact=_parse_primary_contact(data.get("primaryContact")),
    )


def parse_user_invitations(data: dict[str, Any]) -> UserInvitationsResponse:
    """Parse a user-invitations response. Items are kept as raw mappings."""
    items, skipped = _parse_raw_items(data)
    return UserInvitationsResponse(items=items, skipped_entries=skipped)


def _parse_invoice_document(raw: dict[str, Any]) -> InvoiceDocument:
    return InvoiceDocument(
        document_id=_as_str_or_none(raw.get("documentId")),
        document_type=_as_str_or_none(raw.get("documentType")),
    )


def _parse_invoice_billing_period(raw: dict[str, Any]) -> InvoiceBillingPeriod:
    return InvoiceBillingPeriod(division=_as_str_or_none(raw.get("division")))


def _parse_invoice(raw: dict[str, Any]) -> Invoice | None:
    invoice_id = _as_str_or_none(raw.get("invoiceId"))
    if invoice_id is None:
        return None
    documents = _parse_items(raw.get("documents"), _parse_invoice_document, "invoice document")
    periods = _parse_items(
        raw.get("billingPeriodDetails"), _parse_invoice_billing_period, "invoice billing period"
    )
    payments, payments_skipped = _parse_raw_mappings(raw.get("onlinePayments"))
    _record_nested_skips(payments_skipped)
    return Invoice(
        invoice_id=invoice_id,
        business_agreement_number=_as_str_or_none(raw.get("businessAgreementNumber")),
        creation_date=_as_date(raw.get("creationDate")),
        type=_as_str_or_none(raw.get("type")),
        type_group=_as_str_or_none(raw.get("typeGroup")),
        status=_as_str_or_none(raw.get("status")),
        status_group=_as_str_or_none(raw.get("statusGroup")),
        amount=_as_float_or_none(raw.get("amount")),
        open_amount=_as_float_or_none(raw.get("openAmount")),
        due_date=_as_date(raw.get("dueDate")),
        online_payment_status=_as_str_or_none(raw.get("onlinePaymentStatus")),
        available_in_zoomit=bool(raw.get("availableInZoomit")),
        documents=tuple(documents),
        billing_period_details=tuple(periods),
        online_payments=payments,
        clearing_value_date=_as_date(raw.get("clearingValueDate")),
        payment_reference=_as_str_or_none(raw.get("paymentReference")),
        posting_date=_as_date(raw.get("postingDate")),
    )


def parse_invoices(data: dict[str, Any]) -> InvoicesPage:
    """Parse one page of the customer-accounts/{can}/invoices response."""
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(data.get("items"), _parse_invoice, "invoice")
    page_raw = data.get("page")
    page = page_raw if isinstance(page_raw, dict) else {}
    return InvoicesPage(
        items=tuple(items),
        page_size=_as_int_or_none(page.get("size")),
        total_items=_as_int_or_none(page.get("totalItems")),
        total_pages=_as_int_or_none(page.get("totalPages")),
        page_number=_as_int_or_none(page.get("number")),
        maximum_bulk_download_size=_as_int_or_none(data.get("maximumBulkDownloadSize")),
        maximum_download_request_size=_as_int_or_none(data.get("maximumDownloadRequestSize")),
        skipped_entries=skipped + nested.count,
    )


def _parse_composition_component(value: Any) -> InvoiceCompositionComponent | None:
    if not isinstance(value, dict):
        return None
    return InvoiceCompositionComponent(
        amount=_as_float_or_none(value.get("amount")),
        percentage=_as_float_or_none(value.get("percentage")),
        grid_operator_id=_as_str_or_none(value.get("gridOperatorID")),
    )


def parse_invoice_composition(data: dict[str, Any], *, division: str) -> InvoiceComposition:
    """Parse the invoices/{id}/composition response, raising without an invoiceId."""
    invoice_id = _as_str_or_none(data.get("invoiceId"))
    if invoice_id is None:
        msg = "invoice composition has no invoiceId"
        raise EngieBeInvalidResponseError(msg)
    return InvoiceComposition(
        invoice_id=invoice_id,
        division=_as_str_or_none(data.get("division")) or division,
        energy_product=_as_str_or_none(data.get("energyProduct")),
        invoice_date=_as_date(data.get("invoiceDate")),
        social_tariff_or_employee=_as_bool(data.get("socialTariffOrEmployee")),
        energy=_parse_composition_component(data.get("energyComponent")),
        green=_parse_composition_component(data.get("greenComponent")),
        grid=_parse_composition_component(data.get("gridComponent")),
        tax=_parse_composition_component(data.get("taxComponent")),
    )


def _parse_invoice_details_energy(data: Any) -> list[InvoiceDetailsEnergy]:
    items: list[InvoiceDetailsEnergy] = []
    skipped = 0
    for division, raw in _as_object(data).items():
        if not isinstance(raw, dict):
            skipped += 1
            continue
        items.append(
            InvoiceDetailsEnergy(
                division=division,
                amount=_as_float_or_none(raw.get("amount")),
                discount=_as_float_or_none(raw.get("discount")),
                injection=_as_str_or_none(raw.get("injection")),
            )
        )
    _record_nested_skips(skipped)
    return items


def _parse_invoice_details_services(value: Any) -> InvoiceDetailsServices | None:
    if not isinstance(value, dict):
        return None
    return InvoiceDetailsServices(
        amount=_as_float_or_none(value.get("amount")),
        discount=_as_float_or_none(value.get("discount")),
    )


def _parse_deducted_prepayment(raw: dict[str, Any]) -> InvoiceDeductedPrepayment:
    return InvoiceDeductedPrepayment(
        month=_as_compact_year_month(raw.get("partialInvoiceDate")),
        amount=_as_float_or_none(raw.get("amount")),
    )


def _parse_price_deviation(raw: dict[str, Any]) -> InvoiceDeviation:
    return InvoiceDeviation(
        division=_as_str_or_none(raw.get("priceDivision")),
        deviation=_as_str_or_none(raw.get("priceDeviation")),
    )


def _parse_consumption_deviation(raw: dict[str, Any]) -> InvoiceDeviation:
    return InvoiceDeviation(
        division=_as_str_or_none(raw.get("consumptionDivision")),
        deviation=_as_str_or_none(raw.get("consumptionDeviation")),
    )


def parse_invoice_details(data: dict[str, Any]) -> InvoiceDetails:
    """Parse the invoices/{id}/invoice-details response, raising without an invoiceNumber."""
    invoice_id = _as_str_or_none(data.get("invoiceNumber"))
    if invoice_id is None:
        msg = "invoice details have no invoiceNumber"
        raise EngieBeInvalidResponseError(msg)
    circle = _as_object(data.get("invoiceCircle"))
    table = _as_object(data.get("priceTable"))
    shock = _as_object(data.get("invoiceShock"))
    with _tally_nested_skips() as nested:
        energy = _parse_invoice_details_energy(table.get("energy"))
        deducted = _parse_items(
            data.get("partialInvoicesDeducted"), _parse_deducted_prepayment, "deducted prepayment"
        )
        price_deviations = _parse_items(
            shock.get("priceAdjustment"), _parse_price_deviation, "price deviation"
        )
        consumption_deviations = _parse_items(
            shock.get("yearlyConsumption"), _parse_consumption_deviation, "consumption deviation"
        )
    return InvoiceDetails(
        invoice_id=invoice_id,
        business_agreement_number=_as_str_or_none(data.get("businessAgreementNumber")),
        invoice_type=_as_str_or_none(data.get("invoiceType")),
        service_component=_as_str_or_none(data.get("serviceComponent")),
        period_start=_as_date(circle.get("periodStartDate")),
        period_end=_as_date(circle.get("periodEndDate")),
        energy=tuple(energy),
        products_and_services=_parse_invoice_details_services(table.get("pNs")),
        prepayment=_as_float_or_none(table.get("prepayment")),
        dunning=_as_float_or_none(table.get("dunning")),
        trc_costs=_as_float_or_none(table.get("trcCosts")),
        total=_as_float_or_none(table.get("total")),
        amount_due=_as_float_or_none(table.get("amountDue")),
        prepayments_deducted=tuple(deducted),
        price_deviations=tuple(price_deviations),
        consumption_deviations=tuple(consumption_deviations),
        skipped_entries=nested.count,
    )


def _parse_invoice_register_consumption(raw: dict[str, Any]) -> InvoiceRegisterConsumption:
    return InvoiceRegisterConsumption(
        register_type=_as_str_or_none(raw.get("registerType")),
        consumption=_as_float_or_none(raw.get("consumption")),
        consumption_percentage=_as_float_or_none(raw.get("consumptionPercentage")),
        grid_id=_as_str_or_none(raw.get("gridId")),
    )


def _parse_invoice_meter_register(raw: dict[str, Any]) -> InvoiceMeterRegister:
    return InvoiceMeterRegister(
        register_type=_as_str_or_none(raw.get("registerType")),
        metering_direction=_as_str_or_none(raw.get("meteringDirection")),
        index_type=_as_str_or_none(raw.get("indexType")),
        current_index=_as_float_or_none(raw.get("currentIndex")),
    )


def _parse_invoice_meter(raw: dict[str, Any]) -> InvoiceMeter:
    registers = _parse_items(
        raw.get("registers"), _parse_invoice_meter_register, "invoice meter register"
    )
    return InvoiceMeter(
        meter_number=_as_str_or_none(raw.get("meterNumber")),
        meter_type=_as_str_or_none(raw.get("meterType")),
        registers=tuple(registers),
    )


def _parse_invoice_consumption_item(raw: dict[str, Any]) -> InvoiceConsumptionItem | None:
    invoice_id = _as_str_or_none(raw.get("invoiceNumber"))
    division = _as_str_or_none(raw.get("division"))
    if invoice_id is None or division is None:
        return None
    registers = _parse_items(
        raw.get("eanConsumption"),
        _parse_invoice_register_consumption,
        "invoice register consumption",
    )
    meters = _parse_items(raw.get("eanIndex"), _parse_invoice_meter, "invoice meter")
    return InvoiceConsumptionItem(
        invoice_id=invoice_id,
        division=division,
        ean=_as_str_or_none(raw.get("ean")),
        start_date=_as_date(raw.get("startDate")),
        end_date=_as_date(raw.get("endDate")),
        meter_read_date=_as_date(raw.get("meterReadDate")),
        number_days=_as_int_or_none(raw.get("numberDays")),
        consumption_total=_as_float_or_none(raw.get("consumptionTotal")),
        electric_vehicle=_as_bool(raw.get("electricVehicle")),
        registers=tuple(registers),
        meters=tuple(meters),
    )


def parse_invoice_consumption_details(data: dict[str, Any]) -> InvoiceConsumptionDetails:
    """Parse the business-agreements/{ban}/invoices/{id}/consumption-details response."""
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(
            data.get("invoiceConsumptionItems"),
            _parse_invoice_consumption_item,
            "invoice consumption item",
        )
    return InvoiceConsumptionDetails(items=tuple(items), skipped_entries=skipped + nested.count)


def _parse_asset_brand(raw: dict[str, Any]) -> AssetBrand | None:
    brand_id = raw.get("brandId")
    if isinstance(brand_id, bool) or not isinstance(brand_id, int):
        return None
    return AssetBrand(
        brand_id=brand_id,
        brand_name=_as_str_or_none(raw.get("brandName")),
        connectable=bool(raw.get("connectable")),
        connectivity=_as_str_or_none(raw.get("connectivity")),
        asset_type=_as_str_or_none(raw.get("assetType")),
        logo_url=_as_str_or_none(raw.get("logoUrl")),
    )


def parse_asset_brands(data: dict[str, Any]) -> AssetBrandsResponse:
    """Parse the ev asset-brands response."""
    items, skipped = _parse_items_counted(data.get("items"), _parse_asset_brand, "asset brand")
    return AssetBrandsResponse(items=tuple(items), skipped_entries=skipped)


def _parse_comm_channel(raw: dict[str, Any]) -> CommunicationChannel:
    return CommunicationChannel(
        enabled=bool(raw.get("enabled")), type=_as_str_or_none(raw.get("type"))
    )


def _parse_comm_item(raw: dict[str, Any]) -> CommunicationPreferenceItem:
    channels = _parse_items(raw.get("channels"), _parse_comm_channel, "communication channel")
    return CommunicationPreferenceItem(
        item_id=_as_id(raw.get("itemId")),
        item_name=_as_str_or_none(raw.get("itemName")),
        status=bool(raw.get("status")),
        channels=tuple(channels),
    )


def _parse_comm_category(raw: dict[str, Any]) -> CommunicationCategory:
    items = _parse_items(raw.get("items"), _parse_comm_item, "communication preference item")
    return CommunicationCategory(
        category_id=_as_id(raw.get("categoryId")),
        category_name=_as_str_or_none(raw.get("categoryName")),
        status=bool(raw.get("status")),
        items=tuple(items),
    )


def _parse_comm_preferences(raw: dict[str, Any]) -> CommunicationPreferences:
    categories = _parse_items(raw.get("categories"), _parse_comm_category, "communication category")
    paused, paused_skipped = _parse_raw_mappings(raw.get("pausedChannels"))
    _record_nested_skips(paused_skipped)
    return CommunicationPreferences(
        categories=tuple(categories),
        all_communications_paused=bool(raw.get("allCommunicationsPaused")),
        paused_channels=paused,
    )


def parse_communication_preferences(data: dict[str, Any]) -> CommunicationPreferencesResponse:
    """Parse the communication-preferences response."""
    with _tally_nested_skips() as nested:
        items, skipped = _parse_items_counted(
            data.get("items"), _parse_comm_preferences, "communication preferences"
        )
    return CommunicationPreferencesResponse(
        items=tuple(items), skipped_entries=skipped + nested.count
    )


def parse_reward_balance(data: dict[str, Any]) -> RewardBalanceDetails:
    """Parse the reward-balance-details response."""
    return RewardBalanceDetails(
        open_amount=_as_float_or_none(data.get("openAmount")),
        payout_threshold=_as_float_or_none(data.get("payoutThreshold")),
    )


def parse_reward_payouts(data: dict[str, Any]) -> RewardsPayoutsResponse:
    """Parse the rewards payouts response. Items are kept as raw mappings."""
    items, skipped = _parse_raw_items(data)
    return RewardsPayoutsResponse(items=items, skipped_entries=skipped)


def _parse_ba_addresses(sub: Any) -> BusinessAgreementAddresses | None:
    if not isinstance(sub, dict):
        return None
    return BusinessAgreementAddresses(
        mrc_address_equal_to_consumption_address=bool(
            sub.get("mrcAddressEqualToConsumptionAddress")
        ),
        correspondence_address_equal_to_consumption_address=bool(
            sub.get("correspondenceAddressEqualToConsumptionAddress")
        ),
        correspondence_address=_parse_address(sub.get("correspondenceAddress")),
        consumption_address=_parse_address(sub.get("consumptionAddress")),
        meter_reading_card_address=_parse_address(sub.get("meterReadingCardAddress")),
    )


def parse_business_agreement_detail(data: dict[str, Any]) -> BusinessAgreementDetail:
    """Parse the business-agreements/{ban} response."""
    return BusinessAgreementDetail(
        is_protected_customer=bool(data.get("isProtectedCustomer")),
        language=_as_str_or_none(data.get("language")),
        status=_as_str_or_none(data.get("status")),
        addresses=_parse_ba_addresses(data.get("addresses")),
    )
