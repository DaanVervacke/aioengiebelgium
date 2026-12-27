"""Endpoint catalog: the method, URL, params, body, user agent and parser of each API endpoint."""

import calendar
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from typing import Any, NoReturn

from .const import (
    ACCOUNTS_BASE_URL,
    BILLING_BASE_URL,
    BILLING_V2_BASE_URL,
    BOOLEAN_FEATURE_FLAG_BASE_URL,
    BUSINESS_AGREEMENTS_BASE_URL,
    COMMUNICATIONS_V2_BASE_URL,
    ENERGY_INSIGHTS_V2_BASE_URL,
    EPEX_BASE_URL,
    EV_BASE_URL,
    EV_V2_BASE_URL,
    FEATURE_FLAG_APP_VERSION,
    FEATURE_FLAG_PLATFORM,
    FEATURE_FLAG_PLATFORM_VERSION,
    HAPPY_HOUR_BASE_URL,
    PEAKS_BASE_URL,
    PREMISES_BASE_URL,
    REWARDS_BASE_URL,
    USER_AGENT_BROWSER,
    USER_AGENT_NATIVE,
    EpexGranularity,
    FeatureFlagKey,
    UsageGranularity,
)
from .exceptions import (
    EngieBeCommunicationError,
    EngieBeEpexNotPublishedError,
    EngieBeInvalidArgumentsError,
    EngieBeInvoiceNotFoundError,
    EngieBeInvoiceNotSettledError,
)
from .models import (
    AccountBalance,
    AssetBrandsResponse,
    BillingPeriodUsage,
    BudgetBillingPlanDetails,
    BusinessAgreementDetail,
    ChargingSessionChargeSettings,
    ChargingSessionDetails,
    ChargingSessionsPage,
    ChargingSessionsSummary,
    CommunicationPreferencesResponse,
    CustomerAccountDetail,
    CustomerAccountRelations,
    ElectricVehiclesResponse,
    EnergyContractsResponse,
    EnergyScore,
    EpexPayload,
    EvServiceInfo,
    FeatureFlag,
    HappyHourEligibility,
    HappyHourEvent,
    HappyHourMonthReport,
    HappyHourServiceStatus,
    InvoiceComposition,
    InvoiceConsumptionDetails,
    InvoiceDetails,
    InvoicesPage,
    MeteringServicePointsResponse,
    MeterReadsResponse,
    MonthlyBilledBudget,
    MonthlyPeaks,
    PeaksResponse,
    PricesResponse,
    RewardBalanceDetails,
    RewardsPayoutsResponse,
    ServicePoint,
    SolarSurplusForecasts,
    TouSchedulesResponse,
    UsageDetailsResponse,
    UserInvitationsResponse,
    VehicleChargeSettings,
    ean_with_delivery_point_suffix,
)
from .parsers import (
    parse_account_balance,
    parse_asset_brands,
    parse_billing_period_usage,
    parse_budget_billing_plan_details,
    parse_business_agreement_detail,
    parse_charging_session_charge_settings,
    parse_charging_session_details,
    parse_charging_sessions_page,
    parse_charging_sessions_summary,
    parse_communication_preferences,
    parse_customer_account_detail,
    parse_customer_account_relations,
    parse_electric_vehicles,
    parse_energy_contracts,
    parse_energy_score,
    parse_epex_prices,
    parse_ev_service_info,
    parse_feature_flag,
    parse_happy_hour_eligibility,
    parse_happy_hour_event,
    parse_happy_hour_month_report,
    parse_happy_hour_service_status,
    parse_invoice_composition,
    parse_invoice_consumption_details,
    parse_invoice_details,
    parse_invoices,
    parse_meter_reads,
    parse_monthly_billed_budget,
    parse_monthly_peaks,
    parse_peaks,
    parse_prices,
    parse_reward_balance,
    parse_reward_payouts,
    parse_service_point,
    parse_service_points,
    parse_solar_surplus_forecasts,
    parse_tou_schedules,
    parse_usage_details,
    parse_user_invitations,
    parse_vehicle_charge_settings,
)


@dataclass(frozen=True, slots=True)
class WireRequest:
    method: str
    url: str
    user_agent: str
    optional_auth: bool
    params: dict[str, str] | None
    json_body: dict[str, Any] | None
    extra_headers: dict[str, str] | None
    expect_body: bool = True
    accept: str | None = None


@dataclass(frozen=True, slots=True)
class Endpoint[ArgsT, ModelT]:
    """One API endpoint: the wire facts to call it and parse its response."""

    name: str
    method: str
    url: str | Callable[[ArgsT], str]
    parse: Callable[[Any, ArgsT], ModelT]
    user_agent: str = USER_AGENT_NATIVE
    params: dict[str, str] | Callable[[ArgsT], dict[str, str]] | None = None
    json_body: Callable[[ArgsT], dict[str, Any]] | None = None
    optional_auth: bool = False
    not_found_error: Callable[[ArgsT], EngieBeCommunicationError] | None = None
    bad_request_error: Callable[[ArgsT], EngieBeCommunicationError] | None = None
    expect_body: bool = True
    accept: str | None = None
    binary: bool = False

    def build(self, args: ArgsT) -> WireRequest:
        json_body = None if self.json_body is None else self.json_body(args)
        extra_headers: dict[str, str] | None = None
        if json_body is not None:
            extra_headers = {"Content-Type": "application/json"}
        return WireRequest(
            method=self.method,
            url=self.url if isinstance(self.url, str) else self.url(args),
            user_agent=self.user_agent,
            optional_auth=self.optional_auth,
            params=self.params(args) if callable(self.params) else self.params,
            json_body=json_body,
            extra_headers=extra_headers,
            expect_body=self.expect_body,
            accept=self.accept,
        )

    def raise_error(self, err: EngieBeCommunicationError, args: ArgsT) -> NoReturn:
        """Re-raise ``err``, applying the endpoint's 404 or 400 remap when configured."""
        if self.not_found_error is not None and err.status == HTTPStatus.NOT_FOUND:
            raise self.not_found_error(args) from err
        if self.bad_request_error is not None and err.status == HTTPStatus.BAD_REQUEST:
            raise self.bad_request_error(args) from err
        raise err


_DIGITS_RE = re.compile(r"[0-9]+")
_EAN_RE = re.compile(r"[0-9]+(?:_ID[0-9]+)?")
_DELIVERY_POINT_ID_RE = re.compile(r"[0-9]+_ID[0-9]+")
_SUFFIXED_EAN_RE = re.compile(r"[0-9]{18}_ID[0-9]+")
_MIN_MONTH = 1
_MIN_BATTERY_LEVEL = 0
_MAX_BATTERY_LEVEL = 100
_MAX_DEPARTURE_OVERRIDE_AHEAD = timedelta(days=7)
_MAX_MONTH = 12
_MIN_YEAR = 2000
_MAX_YEAR = 2100
_MIN_DAY = 1


def _clean_digits(label: str, value: str) -> str:
    cleaned = value.replace(" ", "")
    if not _DIGITS_RE.fullmatch(cleaned):
        msg = f"{label} must be digits: {cleaned!r}"
        raise EngieBeInvalidArgumentsError(msg)
    return cleaned


def _clean_ban(value: str) -> str:
    return _clean_digits("business agreement number", value)


def _clean_can(value: str) -> str:
    return _clean_digits("customer account number", value)


def _validate_ean(label: str, value: str) -> None:
    if not _EAN_RE.fullmatch(value):
        msg = f"{label} must be digits with an optional _ID<n> suffix: {value!r}"
        raise EngieBeInvalidArgumentsError(msg)


def _validate_delivery_point_id(value: str) -> None:
    if not _DELIVERY_POINT_ID_RE.fullmatch(value):
        msg = f"delivery point id must be digits with an _ID<n> suffix: {value!r}"
        raise EngieBeInvalidArgumentsError(msg)


def _validate_optional_suffixed_ean(value: str | None) -> None:
    if value is not None and not _SUFFIXED_EAN_RE.fullmatch(value):
        msg = f"ean must be 18 digits with an _ID<n> suffix: {value!r}"
        raise EngieBeInvalidArgumentsError(msg)


def _validate_positive_id(label: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        msg = f"{label} must be a positive integer: {value!r}"
        raise EngieBeInvalidArgumentsError(msg)


def _validate_date_range(
    start: date,
    end: date,
    *,
    start_label: str = "start_date",
    end_label: str = "end_date",
) -> None:
    if start > end:
        msg = f"{start_label} {start} is after {end_label} {end}"
        raise EngieBeInvalidArgumentsError(msg)


def _validate_year_month(year: int, month: int) -> None:
    if not _MIN_MONTH <= month <= _MAX_MONTH:
        msg = f"month must be between {_MIN_MONTH} and {_MAX_MONTH}: {month}"
        raise EngieBeInvalidArgumentsError(msg)
    if not _MIN_YEAR <= year <= _MAX_YEAR:
        msg = f"year must be between {_MIN_YEAR} and {_MAX_YEAR}: {year}"
        raise EngieBeInvalidArgumentsError(msg)


@dataclass(frozen=True, slots=True)
class NoArgs:
    """Args for endpoints that take no caller input."""


@dataclass(frozen=True, slots=True)
class BanArgs:
    ban: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))


@dataclass(frozen=True, slots=True)
class CanArgs:
    can: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "can", _clean_can(self.can))


@dataclass(frozen=True, slots=True)
class VehicleArgs:
    vehicle_id: int

    def __post_init__(self) -> None:
        _validate_positive_id("vehicle id", self.vehicle_id)


@dataclass(frozen=True, slots=True)
class UpdateSessionChargeSettingsArgs:
    vehicle_id: int
    departure_time_override: datetime | None
    target_battery_level: int
    direct: bool

    def __post_init__(self) -> None:
        _validate_positive_id("vehicle id", self.vehicle_id)
        departure = self.departure_time_override
        if not isinstance(self.direct, bool):
            msg = f"direct must be a bool: {self.direct!r}"
            raise EngieBeInvalidArgumentsError(msg)
        if departure is not None:
            if departure.tzinfo is None:
                msg = "departure_time_override must be timezone-aware"
                raise EngieBeInvalidArgumentsError(msg)
            if departure > datetime.now(UTC) + _MAX_DEPARTURE_OVERRIDE_AHEAD:
                msg = (
                    "departure_time_override can be at most "
                    f"{_MAX_DEPARTURE_OVERRIDE_AHEAD.days} days ahead: {departure}"
                )
                raise EngieBeInvalidArgumentsError(msg)
            if self.direct:
                msg = "departure_time_override must be None when direct is True"
                raise EngieBeInvalidArgumentsError(msg)
        level = self.target_battery_level
        if (
            isinstance(level, bool)
            or not isinstance(level, int)
            or not _MIN_BATTERY_LEVEL <= level <= _MAX_BATTERY_LEVEL
        ):
            msg = (
                f"target_battery_level must be an integer between {_MIN_BATTERY_LEVEL} "
                f"and {_MAX_BATTERY_LEVEL}: {level!r}"
            )
            raise EngieBeInvalidArgumentsError(msg)


@dataclass(frozen=True, slots=True)
class ChargingSessionArgs:
    session_id: int

    def __post_init__(self) -> None:
        _validate_positive_id("charging session id", self.session_id)


@dataclass(frozen=True, slots=True)
class ChargingSessionsArgs:
    can: str
    start_date: date
    end_date: date
    page_number: int
    page_size: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "can", _clean_can(self.can))
        _validate_date_range(self.start_date, self.end_date)
        if self.page_number < 0:
            msg = f"page_number must not be negative: {self.page_number}"
            raise EngieBeInvalidArgumentsError(msg)
        if self.page_size < 1:
            msg = f"page_size must be at least 1: {self.page_size}"
            raise EngieBeInvalidArgumentsError(msg)


@dataclass(frozen=True, slots=True)
class CanDateRangeArgs:
    can: str
    start_date: date
    end_date: date

    def __post_init__(self) -> None:
        object.__setattr__(self, "can", _clean_can(self.can))
        _validate_date_range(self.start_date, self.end_date)


@dataclass(frozen=True, slots=True)
class EanArgs:
    ean: str

    def __post_init__(self) -> None:
        _validate_ean("EAN", self.ean)
        if "_" not in self.ean:
            object.__setattr__(self, "ean", ean_with_delivery_point_suffix(self.ean))


@dataclass(frozen=True, slots=True)
class MonthArgs:
    ban: str
    year: int
    month: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        _validate_year_month(self.year, self.month)


@dataclass(frozen=True, slots=True)
class PeaksArgs:
    ban: str
    year: int
    month: int
    day: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        _validate_year_month(self.year, self.month)
        if self.day is None:
            return
        last_day = calendar.monthrange(self.year, self.month)[1]
        if not _MIN_DAY <= self.day <= last_day:
            msg = f"day must be between {_MIN_DAY} and {last_day}: {self.day}"
            raise EngieBeInvalidArgumentsError(msg)


def _peaks_params(args: PeaksArgs) -> dict[str, str]:
    params = {"year": str(args.year), "month": str(args.month)}
    if args.day is not None:
        params["day"] = str(args.day)
    return params


@dataclass(frozen=True, slots=True)
class PeaksRangeArgs(EanArgs):
    """Args for the v2 peaks range endpoint: BAN, EAN and a half-open date range."""

    ban: str
    start_date: date
    end_date: date
    include_daily_peaks: bool
    include_captar: bool

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        _validate_date_range(self.start_date, self.end_date)


@dataclass(frozen=True, slots=True)
class PricesArgs:
    ban: str
    ean: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        _validate_optional_suffixed_ean(self.ean)


def _prices_params(args: PricesArgs) -> dict[str, str]:
    params = {"maxGranularity": "MONTHLY"}
    if args.ean is not None:
        params["ean"] = args.ean
    return params


@dataclass(frozen=True, slots=True)
class ContractsArgs:
    ban: str
    include_inactive: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))


@dataclass(frozen=True, slots=True)
class UsageArgs:
    ban: str
    start_date: date
    end_date: date
    granularity: UsageGranularity
    include_simulation: bool
    ean: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        _validate_date_range(self.start_date, self.end_date)
        _validate_optional_suffixed_ean(self.ean)


def _usage_params(args: UsageArgs) -> dict[str, str]:
    params = {
        "startDate": args.start_date.isoformat(),
        "endDate": args.end_date.isoformat(),
        "granularity": str(args.granularity),
        "includeSimulation": "true" if args.include_simulation else "false",
    }
    if args.ean is not None:
        params["eanWithSuffix"] = args.ean
    return params


@dataclass(frozen=True, slots=True)
class SolarArgs:
    ban: str
    delivery_point_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        _validate_delivery_point_id(self.delivery_point_id)


@dataclass(frozen=True, slots=True)
class FlagArgs:
    flag: FeatureFlagKey
    ban: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))


@dataclass(frozen=True, slots=True)
class MeterReadsArgs:
    ban: str
    latest: bool
    start_date: date | None
    end_date: date | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        if (self.start_date is None) != (self.end_date is None):
            msg = "start_date and end_date must be given together"
            raise EngieBeInvalidArgumentsError(msg)
        if self.latest and self.start_date is not None:
            msg = "latest cannot be combined with a date range"
            raise EngieBeInvalidArgumentsError(msg)
        if self.start_date is not None and self.end_date is not None:
            _validate_date_range(self.start_date, self.end_date)


@dataclass(frozen=True, slots=True)
class InvoicesArgs:
    can: str
    page_number: int = 0
    page_size: int = 20

    def __post_init__(self) -> None:
        object.__setattr__(self, "can", _clean_can(self.can))
        if self.page_number < 0:
            msg = f"page_number must not be negative: {self.page_number}"
            raise EngieBeInvalidArgumentsError(msg)
        if self.page_size < 1:
            msg = f"page_size must be at least 1: {self.page_size}"
            raise EngieBeInvalidArgumentsError(msg)


@dataclass(frozen=True, slots=True)
class InvoiceArgs:
    invoice_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "invoice_id", _clean_digits("invoice id", self.invoice_id))


@dataclass(frozen=True, slots=True)
class BanInvoiceArgs:
    ban: str
    invoice_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "ban", _clean_ban(self.ban))
        object.__setattr__(self, "invoice_id", _clean_digits("invoice id", self.invoice_id))


_INVOICE_DIVISIONS = frozenset({"ELECTRICITY", "GAS"})


@dataclass(frozen=True, slots=True)
class InvoiceCompositionArgs(BanInvoiceArgs):
    division: str

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.division not in _INVOICE_DIVISIONS:
            msg = f"division must be ELECTRICITY or GAS: {self.division!r}"
            raise EngieBeInvalidArgumentsError(msg)


@dataclass(frozen=True, slots=True)
class ExportArgs:
    can: str
    start_date: date
    end_date: date
    csv: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "can", _clean_can(self.can))
        _validate_date_range(self.start_date, self.end_date)


def _meter_reads_params(args: MeterReadsArgs) -> dict[str, str]:
    if args.latest:
        return {"latest": "true"}
    if args.start_date is not None and args.end_date is not None:
        return {"startDate": args.start_date.isoformat(), "endDate": args.end_date.isoformat()}
    return {}


@dataclass(frozen=True, slots=True)
class EpexArgs:
    from_dt: datetime
    to_dt: datetime
    granularity: EpexGranularity

    def __post_init__(self) -> None:
        if self.from_dt.tzinfo is None or self.to_dt.tzinfo is None:
            msg = "timezone-aware datetimes required"
            raise EngieBeInvalidArgumentsError(msg)
        _validate_date_range(self.from_dt, self.to_dt, start_label="from_dt", end_label="to_dt")


def _iso_ms_z(value: datetime) -> str:
    """UTC ISO-8601 with milliseconds and a literal Z suffix, as EPEX expects."""
    utc_value = value.astimezone(UTC)
    iso = utc_value.isoformat(timespec="milliseconds").removesuffix("+00:00")
    return f"{iso}Z"


def _epex_params(args: EpexArgs) -> dict[str, str]:
    return {
        "from": _iso_ms_z(args.from_dt),
        "to": _iso_ms_z(args.to_dt),
        "granularity": str(args.granularity),
    }


def _epex_not_published(args: EpexArgs) -> EngieBeEpexNotPublishedError:
    window = f"{_iso_ms_z(args.from_dt)}..{_iso_ms_z(args.to_dt)}"
    msg = f"EPEX prices not yet published for {window}"
    return EngieBeEpexNotPublishedError(msg)


def _feature_flag_body(args: FlagArgs) -> dict[str, Any]:
    return {
        "name": args.flag.value,
        "additionalContext": {
            "contractAccountId": args.ban,
            "platform": FEATURE_FLAG_PLATFORM,
            "platformVersion": FEATURE_FLAG_PLATFORM_VERSION,
            "appVersion": FEATURE_FLAG_APP_VERSION,
        },
    }


def _update_session_charge_settings_body(args: UpdateSessionChargeSettingsArgs) -> dict[str, Any]:
    departure = args.departure_time_override
    return {
        "departureTimeOverride": (
            departure.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            if departure is not None
            else None
        ),
        "targetBatteryLevel": args.target_battery_level,
        "direct": args.direct,
    }


PRICES: Endpoint[PricesArgs, PricesResponse] = Endpoint(
    name="prices",
    method="GET",
    url=lambda a: f"{BILLING_BASE_URL}/business-agreements/{a.ban}/supplier-energy-prices",
    params=_prices_params,
    user_agent=USER_AGENT_BROWSER,
    parse=lambda raw, _a: parse_prices(raw),
)

ENERGY_CONTRACTS: Endpoint[ContractsArgs, EnergyContractsResponse] = Endpoint(
    name="energy_contracts",
    method="GET",
    url=lambda a: f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{a.ban}/energy-contracts",
    params=lambda a: {
        "filter": (
            "ALL_ENERGY_CONTRACTS" if a.include_inactive else "ONLY_ACTIVE_ENERGY_CONTRACTS"
        ),
        "includeActions": "true",
        "includeSapData": "true",
    },
    user_agent=USER_AGENT_BROWSER,
    parse=lambda raw, _a: parse_energy_contracts(raw),
)

SERVICE_POINT: Endpoint[EanArgs, ServicePoint] = Endpoint(
    name="service_point",
    method="GET",
    url=lambda a: f"{PREMISES_BASE_URL}/service-points/{a.ean}",
    user_agent=USER_AGENT_BROWSER,
    parse=lambda raw, a: parse_service_point(raw, a.ean),
)

CUSTOMER_ACCOUNT_RELATIONS: Endpoint[NoArgs, CustomerAccountRelations] = Endpoint(
    name="customer_account_relations",
    method="GET",
    url=f"{ACCOUNTS_BASE_URL}/customer-account-relations",
    params={"withBusinessAgreements": "SMART_APP"},
    parse=lambda raw, _a: parse_customer_account_relations(raw),
)

MONTHLY_PEAKS: Endpoint[PeaksArgs, MonthlyPeaks] = Endpoint(
    name="monthly_peaks",
    method="GET",
    url=lambda a: (
        f"{PEAKS_BASE_URL}/private/customers/me/contract-accounts/{a.ban}/energy-insights/peaks"
    ),
    params=_peaks_params,
    parse=lambda raw, _a: parse_monthly_peaks(raw),
)

PEAKS_V2: Endpoint[PeaksRangeArgs, PeaksResponse] = Endpoint(
    name="peaks_v2",
    method="GET",
    url=lambda a: (
        f"{ENERGY_INSIGHTS_V2_BASE_URL}/business-agreements/{a.ban}/service-points/{a.ean}/peaks"
    ),
    params=lambda a: {
        "startDate": a.start_date.isoformat(),
        "endDate": a.end_date.isoformat(),
        "includeDailyPeaks": "true" if a.include_daily_peaks else "false",
        "includeCaptar": "true" if a.include_captar else "false",
    },
    parse=lambda raw, _a: parse_peaks(raw),
)

HAPPY_HOUR_EVENT: Endpoint[BanArgs, HappyHourEvent] = Endpoint(
    name="happy_hour_event",
    method="GET",
    url=lambda a: f"{HAPPY_HOUR_BASE_URL}/business-agreements/{a.ban}/happy-hour-event",
    parse=lambda raw, _a: parse_happy_hour_event(raw),
)

HAPPY_HOUR_MONTH_REPORT: Endpoint[MonthArgs, HappyHourMonthReport] = Endpoint(
    name="happy_hour_month_report",
    method="GET",
    url=lambda a: (
        f"{HAPPY_HOUR_BASE_URL}/business-agreements/{a.ban}/month-report/{a.year:04d}-{a.month:02d}"
    ),
    parse=lambda raw, _a: parse_happy_hour_month_report(raw),
)

USAGE_DETAILS: Endpoint[UsageArgs, UsageDetailsResponse] = Endpoint(
    name="usage_details",
    method="GET",
    url=lambda a: f"{ENERGY_INSIGHTS_V2_BASE_URL}/business-agreements/{a.ban}/usage-details",
    params=_usage_params,
    parse=lambda raw, _a: parse_usage_details(raw),
)

SOLAR_SURPLUS_FORECASTS: Endpoint[SolarArgs, SolarSurplusForecasts] = Endpoint(
    name="solar_surplus_forecasts",
    method="GET",
    url=lambda a: (
        f"{HAPPY_HOUR_BASE_URL}/business-agreements/{a.ban}"
        f"/solar-surplus/{a.delivery_point_id}/forecasts"
    ),
    parse=lambda raw, _a: parse_solar_surplus_forecasts(raw),
)

FEATURE_FLAG: Endpoint[FlagArgs, FeatureFlag] = Endpoint(
    name="feature_flag",
    method="POST",
    url=BOOLEAN_FEATURE_FLAG_BASE_URL,
    json_body=_feature_flag_body,
    parse=lambda raw, _a: parse_feature_flag(raw),
)

TOU_SCHEDULES: Endpoint[BanArgs, TouSchedulesResponse] = Endpoint(
    name="tou_schedules",
    method="GET",
    url=lambda a: f"{BILLING_BASE_URL}/business-agreements/{a.ban}/tou-schedules",
    parse=lambda raw, _a: parse_tou_schedules(raw),
)

ACCOUNT_BALANCE: Endpoint[BanArgs, AccountBalance] = Endpoint(
    name="account_balance",
    method="GET",
    url=lambda a: f"{BILLING_BASE_URL}/business-agreements/{a.ban}/account-balance",
    parse=lambda raw, _a: parse_account_balance(raw),
)

SERVICE_POINTS: Endpoint[BanArgs, MeteringServicePointsResponse] = Endpoint(
    name="service_points",
    method="GET",
    url=lambda a: f"{HAPPY_HOUR_BASE_URL}/business-agreements/{a.ban}/service-points",
    params={"loadMeteringSourcesStatus": "true"},
    parse=lambda raw, _a: parse_service_points(raw),
)

METER_READS: Endpoint[MeterReadsArgs, MeterReadsResponse] = Endpoint(
    name="meter_reads",
    method="GET",
    url=lambda a: f"{HAPPY_HOUR_BASE_URL}/business-agreements/{a.ban}/meter-reads",
    params=_meter_reads_params,
    parse=lambda raw, _a: parse_meter_reads(raw),
)

MONTHLY_BILLED_BUDGET: Endpoint[BanArgs, MonthlyBilledBudget] = Endpoint(
    name="monthly_billed_budget",
    method="GET",
    url=lambda a: f"{BILLING_V2_BASE_URL}/business-agreements/{a.ban}/monthly-billed-budgets",
    parse=lambda raw, _a: parse_monthly_billed_budget(raw),
)

BILLING_PERIOD_USAGE: Endpoint[BanArgs, BillingPeriodUsage] = Endpoint(
    name="billing_period_usage",
    method="GET",
    url=lambda a: f"{HAPPY_HOUR_BASE_URL}/business-agreements/{a.ban}/billing-period-usage-details",
    parse=lambda raw, _a: parse_billing_period_usage(raw),
)

BUDGET_BILLING_PLAN: Endpoint[BanArgs, BudgetBillingPlanDetails] = Endpoint(
    name="budget_billing_plan",
    method="GET",
    url=lambda a: f"{BILLING_V2_BASE_URL}/business-agreements/{a.ban}/billing-period-bbp-details",
    parse=lambda raw, _a: parse_budget_billing_plan_details(raw),
)

HAPPY_HOUR_ELIGIBILITY: Endpoint[BanArgs, HappyHourEligibility] = Endpoint(
    name="happy_hour_eligibility",
    method="GET",
    url=lambda a: (
        f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{a.ban}/happy-hour-eligibility"
    ),
    parse=lambda raw, _a: parse_happy_hour_eligibility(raw),
)

HAPPY_HOUR_SERVICE_STATUS: Endpoint[BanArgs, HappyHourServiceStatus] = Endpoint(
    name="happy_hour_service_status",
    method="GET",
    url=lambda a: f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{a.ban}/happy-hour-service",
    parse=lambda raw, _a: parse_happy_hour_service_status(raw),
)

ACTIVATE_HAPPY_HOUR_SERVICE: Endpoint[BanArgs, HappyHourServiceStatus] = Endpoint(
    name="activate_happy_hour_service",
    method="POST",
    url=lambda a: (
        f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{a.ban}/happy-hour-service/_activate"
    ),
    parse=lambda raw, _a: parse_happy_hour_service_status(raw),
)

CANCEL_HAPPY_HOUR_SERVICE: Endpoint[BanArgs, None] = Endpoint(
    name="cancel_happy_hour_service",
    method="DELETE",
    url=lambda a: f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{a.ban}/happy-hour-service",
    expect_body=False,
    parse=lambda _raw, _a: None,
)

ENERGY_SCORE: Endpoint[MonthArgs, EnergyScore] = Endpoint(
    name="energy_score",
    method="GET",
    url=lambda a: f"{ENERGY_INSIGHTS_V2_BASE_URL}/business-agreements/{a.ban}/energy-score",
    params=lambda a: {"year": str(a.year), "month": str(a.month)},
    parse=lambda raw, _a: parse_energy_score(raw),
)

SMART_CHARGE_SERVICES: Endpoint[CanArgs, EvServiceInfo] = Endpoint(
    name="smart_charge_services",
    method="GET",
    url=lambda a: f"{EV_BASE_URL}/customer-accounts/{a.can}/services",
    params={"type": "SMART_CHARGE"},
    parse=lambda raw, _a: parse_ev_service_info(raw),
)

ELECTRIC_VEHICLES: Endpoint[CanArgs, ElectricVehiclesResponse] = Endpoint(
    name="electric_vehicles",
    method="GET",
    url=lambda a: f"{EV_V2_BASE_URL}/customer-accounts/{a.can}/vehicles",
    params={"includeInactive": "true"},
    parse=lambda raw, _a: parse_electric_vehicles(raw),
)

VEHICLE_CHARGE_SETTINGS: Endpoint[VehicleArgs, VehicleChargeSettings] = Endpoint(
    name="vehicle_charge_settings",
    method="GET",
    url=lambda a: f"{EV_V2_BASE_URL}/vehicles/{a.vehicle_id}/charge-settings",
    parse=lambda raw, _a: parse_vehicle_charge_settings(raw),
)

LATEST_CHARGING_SESSION: Endpoint[VehicleArgs, ChargingSessionDetails] = Endpoint(
    name="latest_charging_session",
    method="GET",
    url=lambda a: f"{EV_V2_BASE_URL}/vehicles/{a.vehicle_id}/charging-sessions/latest",
    parse=lambda raw, _a: parse_charging_session_details(raw),
)

LATEST_CHARGING_SESSION_CHARGE_SETTINGS: Endpoint[VehicleArgs, ChargingSessionChargeSettings] = (
    Endpoint(
        name="latest_charging_session_charge_settings",
        method="GET",
        url=lambda a: (
            f"{EV_V2_BASE_URL}/vehicles/{a.vehicle_id}/charging-sessions/latest/charge-settings"
        ),
        parse=lambda raw, _a: parse_charging_session_charge_settings(raw),
    )
)

UPDATE_LATEST_CHARGING_SESSION_CHARGE_SETTINGS: Endpoint[
    UpdateSessionChargeSettingsArgs, ChargingSessionChargeSettings
] = Endpoint(
    name="update_latest_charging_session_charge_settings",
    method="PUT",
    url=lambda a: (
        f"{EV_V2_BASE_URL}/vehicles/{a.vehicle_id}/charging-sessions/latest/charge-settings"
    ),
    json_body=_update_session_charge_settings_body,
    parse=lambda raw, _a: parse_charging_session_charge_settings(raw),
)

CHARGING_SESSIONS: Endpoint[ChargingSessionsArgs, ChargingSessionsPage] = Endpoint(
    name="charging_sessions",
    method="GET",
    url=lambda a: f"{EV_V2_BASE_URL}/customer-accounts/{a.can}/charging-sessions",
    params=lambda a: {
        "startDate": a.start_date.isoformat(),
        "endDate": a.end_date.isoformat(),
        "pageSize": str(a.page_size),
        "pageNumber": str(a.page_number),
    },
    parse=lambda raw, _a: parse_charging_sessions_page(raw),
)

CHARGING_SESSION: Endpoint[ChargingSessionArgs, ChargingSessionDetails] = Endpoint(
    name="charging_session",
    method="GET",
    url=lambda a: f"{EV_V2_BASE_URL}/charging-sessions/{a.session_id}",
    parse=lambda raw, _a: parse_charging_session_details(raw),
)

CHARGING_SESSIONS_SUMMARY: Endpoint[CanDateRangeArgs, ChargingSessionsSummary] = Endpoint(
    name="charging_sessions_summary",
    method="GET",
    url=lambda a: f"{EV_BASE_URL}/customer-accounts/{a.can}/charging-sessions-summary",
    params=lambda a: {
        "granularity": "MONTHLY",
        "startDate": a.start_date.isoformat(),
        "endDate": a.end_date.isoformat(),
    },
    parse=lambda raw, _a: parse_charging_sessions_summary(raw),
)

EPEX_PRICES: Endpoint[EpexArgs, EpexPayload] = Endpoint(
    name="epex_prices",
    method="GET",
    url=EPEX_BASE_URL,
    params=_epex_params,
    user_agent=USER_AGENT_BROWSER,
    optional_auth=True,
    not_found_error=_epex_not_published,
    parse=lambda raw, a: parse_epex_prices(raw, granularity_minutes=a.granularity.minutes),
)

CUSTOMER_ACCOUNT_DETAIL: Endpoint[CanArgs, CustomerAccountDetail] = Endpoint(
    name="customer_account_detail",
    method="GET",
    url=lambda a: f"{ACCOUNTS_BASE_URL}/customer-accounts/{a.can}",
    parse=lambda raw, _a: parse_customer_account_detail(raw),
)

USER_INVITATIONS: Endpoint[NoArgs, UserInvitationsResponse] = Endpoint(
    name="user_invitations",
    method="GET",
    url=f"{ACCOUNTS_BASE_URL}/user-invitations",
    parse=lambda raw, _a: parse_user_invitations(raw),
)

CUSTOMER_ACCOUNT_USER_INVITATIONS: Endpoint[CanArgs, UserInvitationsResponse] = Endpoint(
    name="customer_account_user_invitations",
    method="GET",
    url=lambda a: f"{ACCOUNTS_BASE_URL}/customer-accounts/{a.can}/user-invitations",
    parse=lambda raw, _a: parse_user_invitations(raw),
)

INVOICES: Endpoint[InvoicesArgs, InvoicesPage] = Endpoint(
    name="invoices",
    method="GET",
    url=lambda a: f"{BILLING_BASE_URL}/customer-accounts/{a.can}/invoices",
    params=lambda a: {"pageSize": str(a.page_size), "pageNumber": str(a.page_number)},
    parse=lambda raw, _a: parse_invoices(raw),
)

INVOICE_DOCUMENT: Endpoint[InvoiceArgs, bytes] = Endpoint(
    name="invoice_document",
    method="GET",
    url=lambda a: f"{BILLING_BASE_URL}/invoice/{a.invoice_id}/document",
    accept="application/pdf",
    binary=True,
    parse=lambda raw, _a: raw,
)


def _invoice_not_settled(args: InvoiceCompositionArgs) -> EngieBeInvoiceNotSettledError:
    msg = f"Invoice {args.invoice_id} has no end date, so it has no composition"
    return EngieBeInvoiceNotSettledError(msg)


def _invoice_not_found(args: BanInvoiceArgs) -> EngieBeInvoiceNotFoundError:
    msg = f"Invoice {args.invoice_id} not found for business agreement {args.ban}"
    return EngieBeInvoiceNotFoundError(msg)


def _invoice_url(args: BanInvoiceArgs) -> str:
    return f"{BILLING_BASE_URL}/business-agreements/{args.ban}/invoices/{args.invoice_id}"


INVOICE_COMPOSITION: Endpoint[InvoiceCompositionArgs, InvoiceComposition] = Endpoint(
    name="invoice_composition",
    method="GET",
    url=lambda a: f"{_invoice_url(a)}/composition",
    params=lambda a: {"division": a.division},
    user_agent=USER_AGENT_BROWSER,
    not_found_error=_invoice_not_found,
    bad_request_error=_invoice_not_settled,
    parse=lambda raw, a: parse_invoice_composition(raw, division=a.division),
)

INVOICE_CONSUMPTION_DETAILS: Endpoint[BanInvoiceArgs, InvoiceConsumptionDetails] = Endpoint(
    name="invoice_consumption_details",
    method="GET",
    url=lambda a: f"{_invoice_url(a)}/consumption-details",
    user_agent=USER_AGENT_BROWSER,
    not_found_error=_invoice_not_found,
    parse=lambda raw, _a: parse_invoice_consumption_details(raw),
)

INVOICE_DETAILS: Endpoint[BanInvoiceArgs, InvoiceDetails] = Endpoint(
    name="invoice_details",
    method="GET",
    url=lambda a: f"{_invoice_url(a)}/invoice-details",
    user_agent=USER_AGENT_BROWSER,
    not_found_error=_invoice_not_found,
    parse=lambda raw, _a: parse_invoice_details(raw),
)

CHARGING_SESSIONS_EXPORT: Endpoint[ExportArgs, bytes] = Endpoint(
    name="charging_sessions_export",
    method="GET",
    url=lambda a: f"{EV_BASE_URL}/customer-accounts/{a.can}/charging-sessions/export",
    params=lambda a: {
        "start": a.start_date.isoformat(),
        "end": a.end_date.isoformat(),
        **({"format": "CSV"} if a.csv else {}),
    },
    accept="*/*",
    binary=True,
    parse=lambda raw, _a: raw,
)

ASSET_BRANDS: Endpoint[NoArgs, AssetBrandsResponse] = Endpoint(
    name="asset_brands",
    method="GET",
    url=f"{EV_V2_BASE_URL}/asset-brands",
    parse=lambda raw, _a: parse_asset_brands(raw),
)

COMMUNICATION_PREFERENCES: Endpoint[CanArgs, CommunicationPreferencesResponse] = Endpoint(
    name="communication_preferences",
    method="GET",
    url=lambda a: (
        f"{COMMUNICATIONS_V2_BASE_URL}/customer-accounts/{a.can}/communication-preferences"
    ),
    parse=lambda raw, _a: parse_communication_preferences(raw),
)

REWARD_BALANCE: Endpoint[CanArgs, RewardBalanceDetails] = Endpoint(
    name="reward_balance",
    method="GET",
    url=lambda a: f"{REWARDS_BASE_URL}/customer-accounts/{a.can}/reward-balance-details",
    parse=lambda raw, _a: parse_reward_balance(raw),
)

REWARD_PAYOUTS: Endpoint[CanArgs, RewardsPayoutsResponse] = Endpoint(
    name="reward_payouts",
    method="GET",
    url=lambda a: f"{REWARDS_BASE_URL}/customer-accounts/{a.can}/payouts",
    parse=lambda raw, _a: parse_reward_payouts(raw),
)

BUSINESS_AGREEMENT_DETAIL: Endpoint[BanArgs, BusinessAgreementDetail] = Endpoint(
    name="business_agreement_detail",
    method="GET",
    url=lambda a: f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{a.ban}",
    parse=lambda raw, _a: parse_business_agreement_detail(raw),
)

CATALOG: tuple[Endpoint[Any, Any], ...] = (
    PRICES,
    ENERGY_CONTRACTS,
    SERVICE_POINT,
    CUSTOMER_ACCOUNT_RELATIONS,
    MONTHLY_PEAKS,
    PEAKS_V2,
    HAPPY_HOUR_EVENT,
    HAPPY_HOUR_MONTH_REPORT,
    USAGE_DETAILS,
    SOLAR_SURPLUS_FORECASTS,
    FEATURE_FLAG,
    TOU_SCHEDULES,
    ACCOUNT_BALANCE,
    SERVICE_POINTS,
    METER_READS,
    MONTHLY_BILLED_BUDGET,
    BILLING_PERIOD_USAGE,
    BUDGET_BILLING_PLAN,
    HAPPY_HOUR_ELIGIBILITY,
    HAPPY_HOUR_SERVICE_STATUS,
    ACTIVATE_HAPPY_HOUR_SERVICE,
    CANCEL_HAPPY_HOUR_SERVICE,
    ENERGY_SCORE,
    SMART_CHARGE_SERVICES,
    ELECTRIC_VEHICLES,
    VEHICLE_CHARGE_SETTINGS,
    LATEST_CHARGING_SESSION,
    LATEST_CHARGING_SESSION_CHARGE_SETTINGS,
    UPDATE_LATEST_CHARGING_SESSION_CHARGE_SETTINGS,
    CHARGING_SESSIONS,
    CHARGING_SESSION,
    CHARGING_SESSIONS_SUMMARY,
    EPEX_PRICES,
    CUSTOMER_ACCOUNT_DETAIL,
    USER_INVITATIONS,
    CUSTOMER_ACCOUNT_USER_INVITATIONS,
    INVOICES,
    INVOICE_DOCUMENT,
    INVOICE_COMPOSITION,
    INVOICE_CONSUMPTION_DETAILS,
    INVOICE_DETAILS,
    CHARGING_SESSIONS_EXPORT,
    ASSET_BRANDS,
    COMMUNICATION_PREFERENCES,
    REWARD_BALANCE,
    REWARD_PAYOUTS,
    BUSINESS_AGREEMENT_DETAIL,
)
"""Every endpoint descriptor. The wire-contract tests iterate this registry."""
