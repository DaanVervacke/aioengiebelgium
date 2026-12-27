"""Tests for EngieBeClient's data-fetching methods."""

import asyncio
import base64
import inspect
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from http import HTTPStatus
from typing import Any

import aiohttp
import pytest
from aioresponses import aioresponses
from syrupy.assertion import SnapshotAssertion
from yarl import URL

from aioengiebelgium import _endpoints
from aioengiebelgium._endpoints import (
    CATALOG,
    BanArgs,
    BanInvoiceArgs,
    CanArgs,
    CanDateRangeArgs,
    ChargingSessionArgs,
    ChargingSessionsArgs,
    ContractsArgs,
    EanArgs,
    Endpoint,
    EpexArgs,
    ExportArgs,
    FlagArgs,
    InvoiceArgs,
    InvoiceCompositionArgs,
    InvoicesArgs,
    MeterReadsArgs,
    MonthArgs,
    PeaksArgs,
    PeaksRangeArgs,
    PricesArgs,
    SolarArgs,
    UsageArgs,
    VehicleArgs,
)
from aioengiebelgium.client import EngieBeClient
from aioengiebelgium.const import (
    ACCOUNTS_BASE_URL,
    AUTH_BASE_URL,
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
from aioengiebelgium.exceptions import (
    EngieBeAuthenticationError,
    EngieBeCommunicationError,
    EngieBeError,
    EngieBeInvalidArgumentsError,
    EngieBeInvoiceNotFoundError,
    EngieBeInvoiceNotSettledError,
)
from aioengiebelgium.models import PricesResponse, bare_ean
from tests.conftest import LoadFixture

_ClientCall = Callable[[EngieBeClient], Awaitable[object]]

_BAN = "000000000001"
_CAN = "1500000001"
_VEHICLE_ID = 10001
_DEPARTURE = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
_SESSION_ID = 200001
_EAN = "541448860000000001_ID1"
_GAS_EAN = "541448860000000002_ID1"
_DELIVERY_POINT_ID = "541448860000000001_ID1"
_TOKEN = "test-token"

_PRICES_URL = f"{BILLING_BASE_URL}/business-agreements/{_BAN}/supplier-energy-prices"
_RELATIONS_URL = f"{ACCOUNTS_BASE_URL}/customer-account-relations"
_TOKEN_URL = f"{AUTH_BASE_URL}/oauth/token"
_USAGE_DETAILS_URL = f"{ENERGY_INSIGHTS_V2_BASE_URL}/business-agreements/{_BAN}/usage-details"
_PEAKS_V2_URL = (
    f"{ENERGY_INSIGHTS_V2_BASE_URL}/business-agreements/{_BAN}/service-points/{_EAN}/peaks"
)
_ENERGY_SCORE_URL = f"{ENERGY_INSIGHTS_V2_BASE_URL}/business-agreements/{_BAN}/energy-score"
_ENERGY_CONTRACTS_URL = (
    f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/energy-contracts"
)


def _invoice_url(invoice_id: str = "700000000001") -> str:
    return f"{BILLING_BASE_URL}/business-agreements/{_BAN}/invoices/{invoice_id}"


def _any_query(url: str) -> re.Pattern[str]:
    """Match ``url`` regardless of query string, so param order never matters."""
    return re.compile(rf"^{re.escape(url)}(\?.*)?$")


def _feature_flag_body(flag: FeatureFlagKey) -> dict[str, Any]:
    """The exact JSON body async_get_feature_flag sends for ``flag``."""
    return {
        "name": flag.value,
        "additionalContext": {
            "contractAccountId": _BAN,
            "platform": FEATURE_FLAG_PLATFORM,
            "platformVersion": FEATURE_FLAG_PLATFORM_VERSION,
            "appVersion": FEATURE_FLAG_APP_VERSION,
        },
    }


def _feature_flag_call(flag: FeatureFlagKey) -> _ClientCall:
    """A getter call bound to ``flag`` (closure keeps the parametrize list flat)."""

    def _call(client: EngieBeClient) -> Awaitable[object]:
        return client.async_get_feature_flag(_BAN, flag)

    return _call


@dataclass(frozen=True)
class _WireCase:
    """One getter call plus the exact wire request and payload expectations, held as literals."""

    id: str
    fixture_name: str | None
    call: _ClientCall
    request_method: str
    url: str
    expected_params: dict[str, str]
    expected_user_agent: str
    expected_json: dict[str, Any] | None = None
    body_bytes: bytes | None = None
    content_type: str | None = None
    expected_bytes: bytes | None = None


_WIRE_CASES: dict[str, tuple[_WireCase, ...]] = {
    "prices": (
        _WireCase(
            id="prices",
            fixture_name="prices_sample.json",
            call=lambda c: c.async_get_prices(_BAN),
            request_method="GET",
            url=_PRICES_URL,
            expected_params={"maxGranularity": "MONTHLY"},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="prices_single_ean",
            fixture_name="prices_single_ean.json",
            call=lambda c: c.async_get_prices(_BAN, ean=_EAN),
            request_method="GET",
            url=_PRICES_URL,
            expected_params={"maxGranularity": "MONTHLY", "ean": _EAN},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
    ),
    "energy_contracts": (
        _WireCase(
            id="energy_contracts_active_only",
            fixture_name="energy_contracts_dynamic_plus_fixed_gas.json",
            call=lambda c: c.async_get_energy_contracts(_BAN),
            request_method="GET",
            url=_ENERGY_CONTRACTS_URL,
            expected_params={
                "filter": "ONLY_ACTIVE_ENERGY_CONTRACTS",
                "includeActions": "true",
                "includeSapData": "true",
            },
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="energy_contracts_include_inactive",
            fixture_name="energy_contracts_dynamic_plus_fixed_gas.json",
            call=lambda c: c.async_get_energy_contracts(_BAN, include_inactive=True),
            request_method="GET",
            url=_ENERGY_CONTRACTS_URL,
            expected_params={
                "filter": "ALL_ENERGY_CONTRACTS",
                "includeActions": "true",
                "includeSapData": "true",
            },
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="energy_contracts_dynamic_elec_only",
            fixture_name="energy_contracts_dynamic_elec_only.json",
            call=lambda c: c.async_get_energy_contracts(_BAN),
            request_method="GET",
            url=_ENERGY_CONTRACTS_URL,
            expected_params={
                "filter": "ONLY_ACTIVE_ENERGY_CONTRACTS",
                "includeActions": "true",
                "includeSapData": "true",
            },
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="energy_contracts_empty",
            fixture_name="energy_contracts_empty.json",
            call=lambda c: c.async_get_energy_contracts(_BAN),
            request_method="GET",
            url=_ENERGY_CONTRACTS_URL,
            expected_params={
                "filter": "ONLY_ACTIVE_ENERGY_CONTRACTS",
                "includeActions": "true",
                "includeSapData": "true",
            },
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="energy_contracts_fixed_dual_fuel",
            fixture_name="energy_contracts_fixed_dual_fuel.json",
            call=lambda c: c.async_get_energy_contracts(_BAN),
            request_method="GET",
            url=_ENERGY_CONTRACTS_URL,
            expected_params={
                "filter": "ONLY_ACTIVE_ENERGY_CONTRACTS",
                "includeActions": "true",
                "includeSapData": "true",
            },
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="energy_contracts_green_dual_fuel",
            fixture_name="energy_contracts_green_dual_fuel.json",
            call=lambda c: c.async_get_energy_contracts(_BAN),
            request_method="GET",
            url=_ENERGY_CONTRACTS_URL,
            expected_params={
                "filter": "ONLY_ACTIVE_ENERGY_CONTRACTS",
                "includeActions": "true",
                "includeSapData": "true",
            },
            expected_user_agent=USER_AGENT_BROWSER,
        ),
    ),
    "service_point": (
        _WireCase(
            id="service_point",
            fixture_name="service_points_sample.json",
            call=lambda c: c.async_get_service_point(_EAN),
            request_method="GET",
            url=f"{PREMISES_BASE_URL}/service-points/{_EAN}",
            expected_params={},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
    ),
    "customer_account_relations": (
        _WireCase(
            id="customer_account_relations",
            fixture_name="customer_account_relations_sample.json",
            call=lambda c: c.async_get_customer_account_relations(),
            request_method="GET",
            url=_RELATIONS_URL,
            expected_params={"withBusinessAgreements": "SMART_APP"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="customer_account_relations_multi_ban_single_can",
            fixture_name="relations_multi_ban_single_can.json",
            call=lambda c: c.async_get_customer_account_relations(),
            request_method="GET",
            url=_RELATIONS_URL,
            expected_params={"withBusinessAgreements": "SMART_APP"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "monthly_peaks": (
        _WireCase(
            id="monthly_peaks",
            fixture_name="peaks_2026_04.json",
            call=lambda c: c.async_get_monthly_peaks(_BAN, 2026, 4),
            request_method="GET",
            url=(
                f"{PEAKS_BASE_URL}/private/customers/me/contract-accounts/"
                f"{_BAN}/energy-insights/peaks"
            ),
            expected_params={"year": "2026", "month": "4"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="monthly_peaks_with_previous_peak",
            fixture_name="peaks_with_previous_peak.json",
            call=lambda c: c.async_get_monthly_peaks(_BAN, 2024, 10),
            request_method="GET",
            url=(
                f"{PEAKS_BASE_URL}/private/customers/me/contract-accounts/"
                f"{_BAN}/energy-insights/peaks"
            ),
            expected_params={"year": "2024", "month": "10"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="monthly_peaks_single_day",
            fixture_name="peaks_single_day.json",
            call=lambda c: c.async_get_monthly_peaks(_BAN, 2024, 10, day=4),
            request_method="GET",
            url=(
                f"{PEAKS_BASE_URL}/private/customers/me/contract-accounts/"
                f"{_BAN}/energy-insights/peaks"
            ),
            expected_params={"year": "2024", "month": "10", "day": "4"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "peaks_v2": (
        _WireCase(
            id="peaks_v2_default_flags",
            fixture_name="peaks_v2_month_with_captar.json",
            call=lambda c: c.async_get_peaks(_BAN, _EAN, date(2026, 12, 1), date(2027, 1, 1)),
            request_method="GET",
            url=_PEAKS_V2_URL,
            expected_params={
                "startDate": "2026-12-01",
                "endDate": "2027-01-01",
                "includeDailyPeaks": "true",
                "includeCaptar": "false",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="peaks_v2_captar_without_daily_peaks",
            fixture_name="peaks_v2_year.json",
            call=lambda c: c.async_get_peaks(
                _BAN,
                _EAN,
                date(2026, 1, 1),
                date(2027, 1, 1),
                include_daily_peaks=False,
                include_captar=True,
            ),
            request_method="GET",
            url=_PEAKS_V2_URL,
            expected_params={
                "startDate": "2026-01-01",
                "endDate": "2027-01-01",
                "includeDailyPeaks": "false",
                "includeCaptar": "true",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="peaks_v2_empty_range",
            fixture_name="peaks_v2_empty_range.json",
            call=lambda c: c.async_get_peaks(_BAN, _EAN, date(2026, 12, 1), date(2026, 12, 1)),
            request_method="GET",
            url=_PEAKS_V2_URL,
            expected_params={
                "startDate": "2026-12-01",
                "endDate": "2026-12-01",
                "includeDailyPeaks": "true",
                "includeCaptar": "false",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="peaks_v2_previous_peak_absent",
            fixture_name="peaks_v2_previous_peak_absent.json",
            call=lambda c: c.async_get_peaks(_BAN, _EAN, date(2026, 2, 1), date(2026, 3, 1)),
            request_method="GET",
            url=_PEAKS_V2_URL,
            expected_params={
                "startDate": "2026-02-01",
                "endDate": "2026-03-01",
                "includeDailyPeaks": "true",
                "includeCaptar": "false",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="peaks_v2_bare_ean",
            fixture_name="peaks_v2_month_with_captar.json",
            call=lambda c: c.async_get_peaks(
                _BAN, bare_ean(_EAN), date(2026, 12, 1), date(2027, 1, 1), include_captar=True
            ),
            request_method="GET",
            url=_PEAKS_V2_URL,
            expected_params={
                "startDate": "2026-12-01",
                "endDate": "2027-01-01",
                "includeDailyPeaks": "true",
                "includeCaptar": "true",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "happy_hour_event": (
        _WireCase(
            id="happy_hour_event",
            fixture_name="happy_hour_event.json",
            call=lambda c: c.async_get_happy_hour_event(_BAN),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/happy-hour-event",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="happy_hour_event_empty",
            fixture_name="happy_hour_event_empty.json",
            call=lambda c: c.async_get_happy_hour_event(_BAN),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/happy-hour-event",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "happy_hour_month_report": (
        _WireCase(
            id="happy_hour_month_report",
            fixture_name="happy_hour_month_report.json",
            call=lambda c: c.async_get_happy_hour_month_report(_BAN, 2026, 4),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/month-report/2026-04",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="happy_hour_month_report_energy",
            fixture_name="happy_hour_month_report_energy.json",
            call=lambda c: c.async_get_happy_hour_month_report(_BAN, 2026, 8),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/month-report/2026-08",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="happy_hour_month_report_dual_fuel",
            fixture_name="happy_hour_month_report_dual_fuel.json",
            call=lambda c: c.async_get_happy_hour_month_report(_BAN, 2024, 9),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/month-report/2024-09",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "usage_details": (
        _WireCase(
            id="usage_details",
            fixture_name="usage_details_hourly.json",
            call=lambda c: c.async_get_usage_details(_BAN, date(2026, 4, 1), date(2026, 4, 30)),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2026-04-01",
                "endDate": "2026-04-30",
                "granularity": "HOURLY",
                "includeSimulation": "false",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="usage_details_include_simulation",
            fixture_name="usage_details_hourly.json",
            call=lambda c: c.async_get_usage_details(
                _BAN,
                date(2026, 4, 1),
                date(2026, 4, 30),
                include_simulation=True,
            ),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2026-04-01",
                "endDate": "2026-04-30",
                "granularity": "HOURLY",
                "includeSimulation": "true",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="usage_details_daily",
            fixture_name="usage_details_daily.json",
            call=lambda c: c.async_get_usage_details(
                _BAN,
                date(2026, 7, 1),
                date(2026, 8, 1),
                UsageGranularity.DAILY,
            ),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2026-07-01",
                "endDate": "2026-08-01",
                "granularity": "DAILY",
                "includeSimulation": "false",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="usage_details_monthly",
            fixture_name="usage_details_monthly.json",
            call=lambda c: c.async_get_usage_details(
                _BAN,
                date(2026, 7, 1),
                date(2026, 8, 1),
                UsageGranularity.MONTHLY,
            ),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2026-07-01",
                "endDate": "2026-08-01",
                "granularity": "MONTHLY",
                "includeSimulation": "false",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="usage_details_tou_simulated",
            fixture_name="usage_details_tou_simulated.json",
            call=lambda c: c.async_get_usage_details(
                _BAN,
                date(2026, 6, 1),
                date(2026, 8, 2),
                UsageGranularity.MONTHLY,
                include_simulation=True,
            ),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2026-06-01",
                "endDate": "2026-08-02",
                "granularity": "MONTHLY",
                "includeSimulation": "true",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="usage_details_yearly_dual_fuel",
            fixture_name="usage_details_yearly_dual_fuel.json",
            call=lambda c: c.async_get_usage_details(
                _BAN,
                date(2022, 1, 1),
                date(2024, 10, 5),
                UsageGranularity.YEARLY,
                include_simulation=True,
            ),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2022-01-01",
                "endDate": "2024-10-05",
                "granularity": "YEARLY",
                "includeSimulation": "true",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="usage_details_gas_only",
            fixture_name="usage_details_gas_only.json",
            call=lambda c: c.async_get_usage_details(
                _BAN,
                date(2026, 12, 1),
                date(2026, 12, 4),
                UsageGranularity.DAILY,
                ean=_GAS_EAN,
            ),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2026-12-01",
                "endDate": "2026-12-04",
                "granularity": "DAILY",
                "includeSimulation": "false",
                "eanWithSuffix": _GAS_EAN,
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="usage_details_electricity_only",
            fixture_name="usage_details_electricity_only.json",
            call=lambda c: c.async_get_usage_details(
                _BAN,
                date(2026, 12, 1),
                date(2026, 12, 2),
                UsageGranularity.DAILY,
                ean=_EAN,
            ),
            request_method="GET",
            url=_USAGE_DETAILS_URL,
            expected_params={
                "startDate": "2026-12-01",
                "endDate": "2026-12-02",
                "granularity": "DAILY",
                "includeSimulation": "false",
                "eanWithSuffix": _EAN,
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "solar_surplus_forecasts": (
        _WireCase(
            id="solar_surplus_forecasts",
            fixture_name="solar_surplus_high.json",
            call=lambda c: c.async_get_solar_surplus_forecasts(_BAN, _DELIVERY_POINT_ID),
            request_method="GET",
            url=(
                f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}"
                f"/solar-surplus/{_DELIVERY_POINT_ID}/forecasts"
            ),
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="solar_surplus_forecasts_no_data",
            fixture_name="solar_surplus_no_data.json",
            call=lambda c: c.async_get_solar_surplus_forecasts(_BAN, _DELIVERY_POINT_ID),
            request_method="GET",
            url=(
                f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}"
                f"/solar-surplus/{_DELIVERY_POINT_ID}/forecasts"
            ),
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "feature_flag": (
        *(
            _WireCase(
                id=f"feature_flag_{flag.name.lower()}",
                fixture_name="feature_flags_enrolled.json",
                call=_feature_flag_call(flag),
                request_method="POST",
                url=BOOLEAN_FEATURE_FLAG_BASE_URL,
                expected_params={},
                expected_user_agent=USER_AGENT_NATIVE,
                expected_json=_feature_flag_body(flag),
            )
            for flag in FeatureFlagKey
        ),
        _WireCase(
            id="feature_flag_not_enrolled",
            fixture_name="feature_flags_not_enrolled.json",
            call=_feature_flag_call(FeatureFlagKey.HAPPY_HOURS_SERVICE_ENABLED),
            request_method="POST",
            url=BOOLEAN_FEATURE_FLAG_BASE_URL,
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
            expected_json=_feature_flag_body(FeatureFlagKey.HAPPY_HOURS_SERVICE_ENABLED),
        ),
    ),
    "tou_schedules": (
        _WireCase(
            id="tou_schedules",
            fixture_name="tou_schedules_bihoraire.json",
            call=lambda c: c.async_get_tou_schedules(_BAN),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/business-agreements/{_BAN}/tou-schedules",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="tou_schedules_flat_all_offpeak",
            fixture_name="tou_schedules_flat_all_offpeak.json",
            call=lambda c: c.async_get_tou_schedules(_BAN),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/business-agreements/{_BAN}/tou-schedules",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="tou_schedules_combined",
            fixture_name="tou_schedules_combined.json",
            call=lambda c: c.async_get_tou_schedules(_BAN),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/business-agreements/{_BAN}/tou-schedules",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "account_balance": (
        _WireCase(
            id="account_balance",
            fixture_name="billing_open_debit.json",
            call=lambda c: c.async_get_account_balance(_BAN),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/business-agreements/{_BAN}/account-balance",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="account_balance_cleared",
            fixture_name="billing_cleared.json",
            call=lambda c: c.async_get_account_balance(_BAN),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/business-agreements/{_BAN}/account-balance",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "service_points": (
        _WireCase(
            id="service_points_dual_fuel",
            fixture_name="service_points_dual_fuel.json",
            call=lambda c: c.async_get_service_points(_BAN),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/service-points",
            expected_params={"loadMeteringSourcesStatus": "true"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="service_points_single_electricity",
            fixture_name="service_points_single_electricity.json",
            call=lambda c: c.async_get_service_points(_BAN),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/service-points",
            expected_params={"loadMeteringSourcesStatus": "true"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "meter_reads": (
        _WireCase(
            id="meter_reads_latest",
            fixture_name="meter_reads_latest.json",
            call=lambda c: c.async_get_meter_reads(_BAN, latest=True),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/meter-reads",
            expected_params={"latest": "true"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="meter_reads_date_range",
            fixture_name="meter_reads_history.json",
            call=lambda c: c.async_get_meter_reads(
                _BAN, start_date=date(2025, 9, 1), end_date=date(2026, 10, 5)
            ),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/meter-reads",
            expected_params={"startDate": "2025-09-01", "endDate": "2026-10-05"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="meter_reads_full_history",
            fixture_name="meter_reads_history.json",
            call=lambda c: c.async_get_meter_reads(_BAN),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/meter-reads",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "monthly_billed_budget": (
        _WireCase(
            id="monthly_billed_budget",
            fixture_name="monthly_billed_budget.json",
            call=lambda c: c.async_get_monthly_billed_budget(_BAN),
            request_method="GET",
            url=f"{BILLING_V2_BASE_URL}/business-agreements/{_BAN}/monthly-billed-budgets",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "billing_period_usage": (
        _WireCase(
            id="billing_period_usage",
            fixture_name="billing_period_usage.json",
            call=lambda c: c.async_get_billing_period_usage(_BAN),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/billing-period-usage-details",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="billing_period_usage_missing_data",
            fixture_name="billing_period_usage_missing_data.json",
            call=lambda c: c.async_get_billing_period_usage(_BAN),
            request_method="GET",
            url=f"{HAPPY_HOUR_BASE_URL}/business-agreements/{_BAN}/billing-period-usage-details",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "budget_billing_plan": (
        _WireCase(
            id="budget_billing_plan_monthly",
            fixture_name="budget_billing_plan_monthly.json",
            call=lambda c: c.async_get_budget_billing_plan_details(_BAN),
            request_method="GET",
            url=f"{BILLING_V2_BASE_URL}/business-agreements/{_BAN}/billing-period-bbp-details",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="budget_billing_plan_flags_only",
            fixture_name="budget_billing_plan_flags_only.json",
            call=lambda c: c.async_get_budget_billing_plan_details(_BAN),
            request_method="GET",
            url=f"{BILLING_V2_BASE_URL}/business-agreements/{_BAN}/billing-period-bbp-details",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "happy_hour_eligibility": (
        _WireCase(
            id="happy_hour_eligibility_eligible",
            fixture_name="happy_hour_eligibility_eligible.json",
            call=lambda c: c.async_get_happy_hour_eligibility(_BAN),
            request_method="GET",
            url=f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/happy-hour-eligibility",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="happy_hour_eligibility_not_eligible",
            fixture_name="happy_hour_eligibility_not_eligible.json",
            call=lambda c: c.async_get_happy_hour_eligibility(_BAN),
            request_method="GET",
            url=f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/happy-hour-eligibility",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "happy_hour_service_status": (
        _WireCase(
            id="happy_hour_service_active",
            fixture_name="happy_hour_service_active.json",
            call=lambda c: c.async_get_happy_hour_service_status(_BAN),
            request_method="GET",
            url=f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/happy-hour-service",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="happy_hour_service_not_activated",
            fixture_name="happy_hour_service_not_activated.json",
            call=lambda c: c.async_get_happy_hour_service_status(_BAN),
            request_method="GET",
            url=f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/happy-hour-service",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "activate_happy_hour_service": (
        _WireCase(
            id="activate_happy_hour_service",
            fixture_name="happy_hour_service_active.json",
            call=lambda c: c.async_activate_happy_hour_service(_BAN),
            request_method="POST",
            url=f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/happy-hour-service/_activate",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "cancel_happy_hour_service": (
        _WireCase(
            id="cancel_happy_hour_service",
            fixture_name=None,
            call=lambda c: c.async_cancel_happy_hour_service(_BAN),
            request_method="DELETE",
            url=f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/happy-hour-service",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "energy_score": (
        _WireCase(
            id="energy_score_single",
            fixture_name="energy_score_single.json",
            call=lambda c: c.async_get_energy_score(_BAN, 2024, 9),
            request_method="GET",
            url=_ENERGY_SCORE_URL,
            expected_params={"year": "2024", "month": "9"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="energy_score_dual",
            fixture_name="energy_score_dual.json",
            call=lambda c: c.async_get_energy_score(_BAN, 2024, 8),
            request_method="GET",
            url=_ENERGY_SCORE_URL,
            expected_params={"year": "2024", "month": "8"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "smart_charge_services": (
        _WireCase(
            id="smart_charge_services_active",
            fixture_name="ev_services_smart_charge_active.json",
            call=lambda c: c.async_get_smart_charge_services(_CAN),
            request_method="GET",
            url=f"{EV_BASE_URL}/customer-accounts/{_CAN}/services",
            expected_params={"type": "SMART_CHARGE"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="smart_charge_services_not_onboarded",
            fixture_name="ev_services_not_onboarded.json",
            call=lambda c: c.async_get_smart_charge_services(_CAN),
            request_method="GET",
            url=f"{EV_BASE_URL}/customer-accounts/{_CAN}/services",
            expected_params={"type": "SMART_CHARGE"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "electric_vehicles": (
        _WireCase(
            id="electric_vehicles",
            fixture_name="electric_vehicles.json",
            call=lambda c: c.async_get_electric_vehicles(_CAN),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/customer-accounts/{_CAN}/vehicles",
            expected_params={"includeInactive": "true"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="electric_vehicles_empty",
            fixture_name="electric_vehicles_empty.json",
            call=lambda c: c.async_get_electric_vehicles(_CAN),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/customer-accounts/{_CAN}/vehicles",
            expected_params={"includeInactive": "true"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "vehicle_charge_settings": (
        _WireCase(
            id="vehicle_charge_settings",
            fixture_name="vehicle_charge_settings.json",
            call=lambda c: c.async_get_vehicle_charge_settings(_VEHICLE_ID),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/vehicles/{_VEHICLE_ID}/charge-settings",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "latest_charging_session": (
        _WireCase(
            id="latest_charging_session",
            fixture_name="latest_charging_session.json",
            call=lambda c: c.async_get_latest_charging_session(_VEHICLE_ID),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/vehicles/{_VEHICLE_ID}/charging-sessions/latest",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "latest_charging_session_charge_settings": (
        _WireCase(
            id="latest_charging_session_charge_settings",
            fixture_name="latest_charging_session_charge_settings.json",
            call=lambda c: c.async_get_latest_charging_session_charge_settings(_VEHICLE_ID),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/vehicles/{_VEHICLE_ID}/charging-sessions/latest/charge-settings",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "update_latest_charging_session_charge_settings": (
        _WireCase(
            id="update_latest_charging_session_charge_settings",
            fixture_name="update_latest_charging_session_charge_settings.json",
            call=lambda c: c.async_update_latest_charging_session_charge_settings(
                _VEHICLE_ID,
                departure_time_override=_DEPARTURE,
                target_battery_level=80,
                direct=False,
            ),
            request_method="PUT",
            url=f"{EV_V2_BASE_URL}/vehicles/{_VEHICLE_ID}/charging-sessions/latest/charge-settings",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
            expected_json={
                "departureTimeOverride": _DEPARTURE.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "targetBatteryLevel": 80,
                "direct": False,
            },
        ),
    ),
    "charging_sessions": (
        _WireCase(
            id="charging_sessions_last_page",
            fixture_name="charging_sessions_last_page.json",
            call=lambda c: c.async_get_charging_sessions(
                _CAN, date(2026, 7, 8), date(2026, 10, 6), page_number=1
            ),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/customer-accounts/{_CAN}/charging-sessions",
            expected_params={
                "startDate": "2026-07-08",
                "endDate": "2026-10-06",
                "pageSize": "20",
                "pageNumber": "1",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="charging_sessions_empty",
            fixture_name="charging_sessions_empty.json",
            call=lambda c: c.async_get_charging_sessions(
                _CAN, date(2026, 7, 8), date(2026, 10, 6), page_size=50
            ),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/customer-accounts/{_CAN}/charging-sessions",
            expected_params={
                "startDate": "2026-07-08",
                "endDate": "2026-10-06",
                "pageSize": "50",
                "pageNumber": "0",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "charging_session": (
        _WireCase(
            id="charging_session_smart_off_target",
            fixture_name="charging_session_smart_off_target.json",
            call=lambda c: c.async_get_charging_session(_SESSION_ID),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/charging-sessions/{_SESSION_ID}",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="charging_session_smart_on_target",
            fixture_name="charging_session_smart_on_target.json",
            call=lambda c: c.async_get_charging_session(_SESSION_ID),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/charging-sessions/{_SESSION_ID}",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="charging_session_public",
            fixture_name="charging_session_public.json",
            call=lambda c: c.async_get_charging_session(_SESSION_ID),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/charging-sessions/{_SESSION_ID}",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "charging_sessions_summary": (
        _WireCase(
            id="charging_sessions_summary",
            fixture_name="charging_sessions_summary.json",
            call=lambda c: c.async_get_charging_sessions_summary(
                _CAN, date(2026, 1, 1), date(2026, 10, 6)
            ),
            request_method="GET",
            url=f"{EV_BASE_URL}/customer-accounts/{_CAN}/charging-sessions-summary",
            expected_params={
                "granularity": "MONTHLY",
                "startDate": "2026-01-01",
                "endDate": "2026-10-06",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="charging_sessions_summary_empty",
            fixture_name="charging_sessions_summary_empty.json",
            call=lambda c: c.async_get_charging_sessions_summary(
                _CAN, date(2026, 1, 1), date(2026, 10, 6)
            ),
            request_method="GET",
            url=f"{EV_BASE_URL}/customer-accounts/{_CAN}/charging-sessions-summary",
            expected_params={
                "granularity": "MONTHLY",
                "startDate": "2026-01-01",
                "endDate": "2026-10-06",
            },
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "epex_prices": (
        _WireCase(
            id="epex_prices",
            fixture_name="epex_24h.json",
            call=lambda c: c.async_get_epex_prices(
                datetime(2026, 5, 3, 22, 0, tzinfo=UTC),
                datetime(2026, 5, 4, 22, 0, tzinfo=UTC),
            ),
            request_method="GET",
            url=EPEX_BASE_URL,
            expected_params={
                "from": "2026-05-03T22:00:00.000Z",
                "to": "2026-05-04T22:00:00.000Z",
                "granularity": "HOURLY",
            },
            expected_user_agent=USER_AGENT_BROWSER,
        ),
    ),
    "customer_account_detail": (
        _WireCase(
            id="customer_account_detail",
            fixture_name="customer_account_detail.json",
            call=lambda c: c.async_get_customer_account(_CAN),
            request_method="GET",
            url=f"{ACCOUNTS_BASE_URL}/customer-accounts/{_CAN}",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "user_invitations": (
        _WireCase(
            id="user_invitations",
            fixture_name="user_invitations_empty.json",
            call=lambda c: c.async_get_user_invitations(),
            request_method="GET",
            url=f"{ACCOUNTS_BASE_URL}/user-invitations",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "customer_account_user_invitations": (
        _WireCase(
            id="customer_account_user_invitations",
            fixture_name="user_invitations_empty.json",
            call=lambda c: c.async_get_customer_account_user_invitations(_CAN),
            request_method="GET",
            url=f"{ACCOUNTS_BASE_URL}/customer-accounts/{_CAN}/user-invitations",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "invoices": (
        _WireCase(
            id="invoices_default_page",
            fixture_name="invoices_page.json",
            call=lambda c: c.async_get_invoices(_CAN),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/customer-accounts/{_CAN}/invoices",
            expected_params={"pageSize": "20", "pageNumber": "0"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
        _WireCase(
            id="invoices_custom_page",
            fixture_name="invoices_page.json",
            call=lambda c: c.async_get_invoices(_CAN, page_number=2, page_size=5),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/customer-accounts/{_CAN}/invoices",
            expected_params={"pageSize": "5", "pageNumber": "2"},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "invoice_document": (
        _WireCase(
            id="invoice_document_pdf",
            fixture_name=None,
            call=lambda c: c.async_get_invoice_document("700000000001"),
            request_method="GET",
            url=f"{BILLING_BASE_URL}/invoice/700000000001/document",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
            body_bytes=b"%PDF-1.4 fake invoice bytes",
            content_type="application/pdf",
            expected_bytes=b"%PDF-1.4 fake invoice bytes",
        ),
    ),
    "invoice_composition": (
        _WireCase(
            id="invoice_composition_electricity",
            fixture_name="invoice_composition_electricity.json",
            call=lambda c: c.async_get_invoice_composition(_BAN, "700000000001", "ELECTRICITY"),
            request_method="GET",
            url=_invoice_url() + "/composition",
            expected_params={"division": "ELECTRICITY"},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="invoice_composition_gas",
            fixture_name="invoice_composition_gas.json",
            call=lambda c: c.async_get_invoice_composition(_BAN, "700000000001", "GAS"),
            request_method="GET",
            url=_invoice_url() + "/composition",
            expected_params={"division": "GAS"},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="invoice_composition_division_absent",
            fixture_name="invoice_composition_division_absent.json",
            call=lambda c: c.async_get_invoice_composition(_BAN, "700000000003", "ELECTRICITY"),
            request_method="GET",
            url=_invoice_url("700000000003") + "/composition",
            expected_params={"division": "ELECTRICITY"},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
    ),
    "invoice_consumption_details": (
        _WireCase(
            id="invoice_consumption_details_dual_fuel",
            fixture_name="invoice_consumption_details_dual_fuel.json",
            call=lambda c: c.async_get_invoice_consumption_details(_BAN, "700000000001"),
            request_method="GET",
            url=_invoice_url() + "/consumption-details",
            expected_params={},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="invoice_consumption_details_correction",
            fixture_name="invoice_consumption_details_correction.json",
            call=lambda c: c.async_get_invoice_consumption_details(_BAN, "700000000002"),
            request_method="GET",
            url=_invoice_url("700000000002") + "/consumption-details",
            expected_params={},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
    ),
    "invoice_details": (
        _WireCase(
            id="invoice_details_prepayment",
            fixture_name="invoice_details_prepayment.json",
            call=lambda c: c.async_get_invoice_details(_BAN, "700000000001"),
            request_method="GET",
            url=_invoice_url() + "/invoice-details",
            expected_params={},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="invoice_details_settlement",
            fixture_name="invoice_details_settlement.json",
            call=lambda c: c.async_get_invoice_details(_BAN, "700000000002"),
            request_method="GET",
            url=_invoice_url("700000000002") + "/invoice-details",
            expected_params={},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
        _WireCase(
            id="invoice_details_services",
            fixture_name="invoice_details_services.json",
            call=lambda c: c.async_get_invoice_details(_BAN, "700000000003"),
            request_method="GET",
            url=_invoice_url("700000000003") + "/invoice-details",
            expected_params={},
            expected_user_agent=USER_AGENT_BROWSER,
        ),
    ),
    "charging_sessions_export": (
        _WireCase(
            id="charging_sessions_export_xlsx",
            fixture_name=None,
            call=lambda c: c.async_export_charging_sessions(
                _CAN, date(2026, 10, 1), date(2026, 11, 7)
            ),
            request_method="GET",
            url=f"{EV_BASE_URL}/customer-accounts/{_CAN}/charging-sessions/export",
            expected_params={"start": "2026-10-01", "end": "2026-11-07"},
            expected_user_agent=USER_AGENT_NATIVE,
            body_bytes=b"PK\x03\x04 fake xlsx bytes",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            expected_bytes=b"PK\x03\x04 fake xlsx bytes",
        ),
        _WireCase(
            id="charging_sessions_export_csv",
            fixture_name=None,
            call=lambda c: c.async_export_charging_sessions(
                _CAN, date(2026, 10, 1), date(2026, 11, 7), csv=True
            ),
            request_method="GET",
            url=f"{EV_BASE_URL}/customer-accounts/{_CAN}/charging-sessions/export",
            expected_params={"start": "2026-10-01", "end": "2026-11-07", "format": "CSV"},
            expected_user_agent=USER_AGENT_NATIVE,
            body_bytes=b"Start;End;Total (kWh)\n",
            content_type="text/csv",
            expected_bytes=b"Start;End;Total (kWh)\n",
        ),
    ),
    "asset_brands": (
        _WireCase(
            id="asset_brands",
            fixture_name="asset_brands.json",
            call=lambda c: c.async_get_asset_brands(),
            request_method="GET",
            url=f"{EV_V2_BASE_URL}/asset-brands",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "communication_preferences": (
        _WireCase(
            id="communication_preferences",
            fixture_name="communication_preferences.json",
            call=lambda c: c.async_get_communication_preferences(_CAN),
            request_method="GET",
            url=f"{COMMUNICATIONS_V2_BASE_URL}/customer-accounts/{_CAN}/communication-preferences",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "reward_balance": (
        _WireCase(
            id="reward_balance",
            fixture_name="reward_balance.json",
            call=lambda c: c.async_get_reward_balance(_CAN),
            request_method="GET",
            url=f"{REWARDS_BASE_URL}/customer-accounts/{_CAN}/reward-balance-details",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "reward_payouts": (
        _WireCase(
            id="reward_payouts_empty",
            fixture_name="reward_payouts_empty.json",
            call=lambda c: c.async_get_reward_payouts(_CAN),
            request_method="GET",
            url=f"{REWARDS_BASE_URL}/customer-accounts/{_CAN}/payouts",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
    "business_agreement_detail": (
        _WireCase(
            id="business_agreement_detail",
            fixture_name="business_agreement_detail.json",
            call=lambda c: c.async_get_business_agreement(_BAN),
            request_method="GET",
            url=f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}",
            expected_params={},
            expected_user_agent=USER_AGENT_NATIVE,
        ),
    ),
}

_WIRE_CASES["energy_contracts"] += (
    _WireCase(
        id="energy_contracts_live_all",
        fixture_name="energy_contracts_live.json",
        call=lambda c: c.async_get_energy_contracts(_BAN, include_inactive=True),
        request_method="GET",
        url=_ENERGY_CONTRACTS_URL,
        expected_params={
            "filter": "ALL_ENERGY_CONTRACTS",
            "includeActions": "true",
            "includeSapData": "true",
        },
        expected_user_agent=USER_AGENT_BROWSER,
    ),
)
_WIRE_CASES["prices"] += (
    _WireCase(
        id="prices_proportional_variants",
        fixture_name="prices_proportional_variants.json",
        call=lambda c: c.async_get_prices(_BAN),
        request_method="GET",
        url=_PRICES_URL,
        expected_params={"maxGranularity": "MONTHLY"},
        expected_user_agent=USER_AGENT_BROWSER,
    ),
)
_WIRE_CASES["service_point"] += (
    _WireCase(
        id="service_point_installation_live",
        fixture_name="service_point_installation_live.json",
        call=lambda c: c.async_get_service_point("541448860000000001"),
        request_method="GET",
        url=f"{PREMISES_BASE_URL}/service-points/541448860000000001_ID1",
        expected_params={},
        expected_user_agent=USER_AGENT_BROWSER,
    ),
)


def _register_wire_response(m: aioresponses, case: _WireCase, load_fixture: LoadFixture) -> None:
    """Mock the case's endpoint with its fixture, raw bytes, or 204 No Content when it has none."""
    if case.body_bytes is not None:
        m.add(
            _any_query(case.url),
            method=case.request_method,
            body=case.body_bytes,
            content_type=case.content_type or "application/octet-stream",
        )
        return
    if case.fixture_name is None:
        m.add(_any_query(case.url), method=case.request_method, status=HTTPStatus.NO_CONTENT)
        return
    m.add(
        _any_query(case.url),
        method=case.request_method,
        payload=load_fixture(case.fixture_name),
    )


def test_every_catalog_endpoint_has_wire_cases() -> None:
    """The wire table and the endpoint catalog cover each other exactly."""
    assert set(_WIRE_CASES) == {endpoint.name for endpoint in CATALOG}


def test_catalog_lists_every_endpoint_defined_in_the_module() -> None:
    """An Endpoint defined in _endpoints but left out of CATALOG fails here."""
    defined = [value for value in vars(_endpoints).values() if isinstance(value, Endpoint)]
    assert {id(endpoint) for endpoint in defined} == {id(endpoint) for endpoint in CATALOG}
    assert len(CATALOG) == len(defined)
    assert len({endpoint.name for endpoint in CATALOG}) == len(CATALOG)


@pytest.mark.parametrize(
    ("endpoint", "case"),
    [
        pytest.param(endpoint, case, id=case.id)
        for endpoint in CATALOG
        for case in _WIRE_CASES[endpoint.name]
    ],
)
async def test_getter_parses_payload_and_sends_expected_request(
    endpoint: Endpoint[Any, Any],
    case: _WireCase,
    load_fixture: LoadFixture,
    snapshot: SnapshotAssertion,
) -> None:
    """Every getter parses its fixture into the snapshotted model and pins its wire request."""
    with aioresponses() as m:
        _register_wire_response(m, case, load_fixture)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            result = await case.call(client)
        (((_method, request_url), calls),) = m.requests.items()
        (request,) = calls
    assert dict(request_url.query) == case.expected_params
    assert request.kwargs["json"] == case.expected_json
    assert request.kwargs["headers"]["User-Agent"] == case.expected_user_agent
    if not endpoint.optional_auth:
        assert request.kwargs["headers"]["authorization"] == f"Bearer {_TOKEN}"
    if isinstance(result, bytes):
        assert result == case.expected_bytes
    else:
        assert result == snapshot


@pytest.mark.parametrize(
    "endpoint",
    [pytest.param(endpoint, id=endpoint.name) for endpoint in CATALOG],
)
async def test_tokenless_call_matches_auth_mode(
    endpoint: Endpoint[Any, Any],
    load_fixture: LoadFixture,
) -> None:
    """Auth-required rows fail fast with no request, and the optional-auth row omits the header."""
    case = _WIRE_CASES[endpoint.name][0]
    with aioresponses() as m:
        _register_wire_response(m, case, load_fixture)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session)
            if endpoint.optional_auth:
                await case.call(client)
                (((_method, _url), calls),) = m.requests.items()
                (request,) = calls
                assert "authorization" not in request.kwargs["headers"]
            else:
                with pytest.raises(EngieBeAuthenticationError):
                    await case.call(client)
                assert not m.requests


async def test_feature_flag_401_retry_preserves_body_and_headers(
    load_fixture: LoadFixture,
) -> None:
    """The post-refresh retry re-sends the same body, Content-Type, and new token."""
    flag = FeatureFlagKey.HAPPY_HOURS_SERVICE_ENABLED
    with aioresponses() as m:
        m.post(BOOLEAN_FEATURE_FLAG_BASE_URL, status=401)
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.post(
            BOOLEAN_FEATURE_FLAG_BASE_URL,
            payload=load_fixture("feature_flags_enrolled.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session,
                access_token="expired-token",
                refresh_token="valid-refresh",
            )
            result = await client.async_get_feature_flag(_BAN, flag)
        first, retry = m.requests["POST", URL(BOOLEAN_FEATURE_FLAG_BASE_URL)]
        assert retry.kwargs["json"] == first.kwargs["json"]
        assert retry.kwargs["json"]["name"] == flag.value
        assert retry.kwargs["headers"]["Content-Type"] == "application/json"
        assert retry.kwargs["headers"]["authorization"] == "Bearer new-access"
    assert result is not None


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(case, id=case.id)
        for name in ("activate_happy_hour_service", "cancel_happy_hour_service")
        for case in _WIRE_CASES[name]
    ],
)
async def test_happy_hour_service_write_refreshes_on_401_and_sends_no_body(
    case: _WireCase,
    load_fixture: LoadFixture,
) -> None:
    """Each write call retries once with the rotated token and never sends a JSON body."""
    with aioresponses() as m:
        m.add(case.url, method=case.request_method, status=401)
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        _register_wire_response(m, case, load_fixture)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session,
                access_token="expired-token",
                refresh_token="valid-refresh",
            )
            await case.call(client)
        first, retry = m.requests[case.request_method, URL(case.url)]
    assert first.kwargs["json"] is None
    assert retry.kwargs["json"] is None
    assert "Content-Type" not in retry.kwargs["headers"]
    assert retry.kwargs["headers"]["authorization"] == "Bearer new-access"


async def test_cancel_happy_hour_service_raises_on_error_status() -> None:
    """A 409 on cancellation surfaces as a communication error with its status."""
    url = f"{BUSINESS_AGREEMENTS_BASE_URL}/business-agreements/{_BAN}/happy-hour-service"
    with aioresponses() as m:
        m.delete(url, status=409)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(EngieBeCommunicationError) as excinfo:
                await client.async_cancel_happy_hour_service(_BAN)
    assert excinfo.value.status == HTTPStatus.CONFLICT


async def test_get_prices_ban_with_spaces(load_fixture: LoadFixture) -> None:
    """Spaces in BAN are stripped before URL interpolation."""
    fixture = load_fixture("prices_sample.json")
    with aioresponses() as m:
        m.get(_any_query(_PRICES_URL), payload=fixture)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            ban_with_spaces = f"{_BAN[:4]} {_BAN[4:8]} {_BAN[8:]}"
            result = await client.async_get_prices(ban_with_spaces)
    assert result is not None


def test_ban_args_strip_spaces_on_construction() -> None:
    """BAN normalization is an Args invariant, independent of the getter path."""
    assert BanArgs(ban="123 456").ban == "123456"
    assert MonthArgs(ban="000 000 000 001", year=2026, month=1).ban == "000000000001"


def test_ban_args_reject_non_digit_ban() -> None:
    """A BAN that is not digits after space-stripping is rejected at construction."""
    with pytest.raises(ValueError, match="business agreement number must be digits"):
        BanArgs(ban="123a")
    with pytest.raises(ValueError, match="business agreement number must be digits"):
        ContractsArgs(ban="12 34b", include_inactive=False)
    with pytest.raises(ValueError, match="business agreement number must be digits"):
        MonthArgs(ban="x", year=2026, month=1)
    with pytest.raises(ValueError, match="business agreement number must be digits"):
        SolarArgs(ban="12.3", delivery_point_id=_DELIVERY_POINT_ID)
    with pytest.raises(ValueError, match="business agreement number must be digits"):
        FlagArgs(flag=FeatureFlagKey.TOU_IS_ACTIVE, ban="123-456")


async def test_client_typo_is_caught_as_engie_be_error() -> None:
    """A user typo raises inside the EngieBeError family, not a bare ValueError."""
    async with EngieBeClient(access_token=_TOKEN) as client:
        with pytest.raises(EngieBeError) as excinfo:
            await client.async_get_energy_contracts("not-a-ban")
    assert type(excinfo.value) is EngieBeInvalidArgumentsError


@pytest.mark.parametrize(
    "delivery_point_id",
    ["DP001", "../541448860000000001", "", "1/2", "541448860000000001"],
)
def test_solar_args_reject_malformed_delivery_point_id(delivery_point_id: str) -> None:
    with pytest.raises(ValueError, match="delivery point id must be digits"):
        SolarArgs(ban=_BAN, delivery_point_id=delivery_point_id)


@pytest.mark.parametrize(
    "ean",
    [
        "541448860000000001",
        "541448860000000001_id1",
        " 541448860000000001_ID1",
        "",
        "123_ID1",
        "5414488600000000011_ID1",
    ],
)
def test_prices_args_reject_malformed_ean(ean: str) -> None:
    with pytest.raises(ValueError, match="ean must be 18 digits"):
        PricesArgs(ban=_BAN, ean=ean)


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda c: c.async_get_prices(_BAN, ean=bare_ean(_EAN)), id="prices"),
        pytest.param(
            lambda c: c.async_get_usage_details(
                _BAN, date(2026, 12, 1), date(2026, 12, 4), ean=bare_ean(_EAN)
            ),
            id="usage_details",
        ),
    ],
)
async def test_ean_filter_rejects_bare_ean_before_request(call: _ClientCall) -> None:
    with aioresponses() as m:
        async with EngieBeClient(access_token=_TOKEN) as client:
            with pytest.raises(EngieBeInvalidArgumentsError, match="ean must be 18 digits"):
                await call(client)
        assert not m.requests


def test_prices_args_strip_ban_and_keep_ean() -> None:
    args = PricesArgs(ban="0000 0000 0001", ean=_EAN)
    assert args.ban == "000000000001"
    assert args.ean == _EAN


def test_can_args_strip_spaces_and_reject_non_digits() -> None:
    assert CanArgs(can="1500 000 001").can == _CAN
    with pytest.raises(ValueError, match="customer account number must be digits"):
        CanArgs(can="15000x0001")


@pytest.mark.parametrize("vehicle_id", [0, -1, True, "10001"])
def test_vehicle_args_reject_non_positive_ids(vehicle_id: Any) -> None:
    with pytest.raises(ValueError, match="vehicle id must be a positive integer"):
        VehicleArgs(vehicle_id=vehicle_id)


def test_charging_session_args_reject_non_positive_id() -> None:
    with pytest.raises(ValueError, match="charging session id must be a positive integer"):
        ChargingSessionArgs(session_id=0)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        pytest.param(
            {"start_date": date(2026, 10, 7), "end_date": date(2026, 10, 6)},
            "start_date 2026-10-07 is after end_date 2026-10-06",
            id="reversed_range",
        ),
        pytest.param({"page_number": -1}, "page_number must not be negative", id="negative_page"),
        pytest.param({"page_size": 0}, "page_size must be at least 1", id="empty_page"),
        pytest.param({"can": "15x"}, "customer account number must be digits", id="bad_can"),
    ],
)
def test_charging_sessions_args_reject_invalid_values(kwargs: dict[str, Any], message: str) -> None:
    base: dict[str, Any] = {
        "can": _CAN,
        "start_date": date(2026, 7, 8),
        "end_date": date(2026, 10, 6),
        "page_number": 0,
        "page_size": 20,
    }
    with pytest.raises(ValueError, match=message):
        ChargingSessionsArgs(**(base | kwargs))


def test_can_date_range_args_strip_can_and_reject_reversed_range() -> None:
    args = CanDateRangeArgs(
        can="1500 000 001", start_date=date(2026, 1, 1), end_date=date(2026, 1, 1)
    )
    assert args.can == _CAN
    with pytest.raises(ValueError, match="is after end_date"):
        CanDateRangeArgs(can=_CAN, start_date=date(2026, 1, 2), end_date=date(2026, 1, 1))


def test_ean_args_reject_malformed_ean() -> None:
    """An EAN must be digits with an optional _ID<n> delivery-point suffix."""
    with pytest.raises(ValueError, match="EAN must be digits"):
        EanArgs(ean="54144886000000000A")
    with pytest.raises(ValueError, match="EAN must be digits"):
        EanArgs(ean="541448860000000001_IDx")
    with pytest.raises(ValueError, match="EAN must be digits"):
        EanArgs(ean="541448860000000001_ID")
    with pytest.raises(ValueError, match=r"EAN must be digits.*: 'abc'$"):
        EanArgs(ean="abc")
    assert EanArgs(ean="541448860000000001").ean == "541448860000000001_ID1"
    assert EanArgs(ean=_EAN).ean == _EAN


def test_month_args_reject_out_of_range_month_and_year() -> None:
    """Month and year outside the wire contract's plausible range are rejected."""
    with pytest.raises(ValueError, match="month must be between 1 and 12"):
        MonthArgs(ban=_BAN, year=2026, month=0)
    with pytest.raises(ValueError, match="month must be between 1 and 12"):
        MonthArgs(ban=_BAN, year=2026, month=13)
    with pytest.raises(ValueError, match="year must be between 2000 and 2100"):
        MonthArgs(ban=_BAN, year=1999, month=1)
    with pytest.raises(ValueError, match="year must be between 2000 and 2100"):
        MonthArgs(ban=_BAN, year=2101, month=1)


@pytest.mark.parametrize(
    ("ban", "year", "month", "message"),
    [
        pytest.param(_BAN, 2024, 0, "month must be between 1 and 12", id="month_zero"),
        pytest.param(_BAN, 2024, 13, "month must be between 1 and 12", id="month_13"),
        pytest.param(_BAN, 1999, 9, "year must be between 2000 and 2100", id="year_1999"),
        pytest.param("12a", 2024, 9, "business agreement number must be digits", id="bad_ban"),
    ],
)
async def test_get_energy_score_rejects_invalid_args_before_request(
    ban: str, year: int, month: int, message: str
) -> None:
    """The energy score getter validates its BAN, year and month without calling ENGIE."""
    with aioresponses() as m:
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(ValueError, match=message):
                await client.async_get_energy_score(ban, year, month)
        assert not m.requests


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        pytest.param({"day": 0}, "day must be between 1 and 31", id="day_zero"),
        pytest.param({"day": 32}, "day must be between 1 and 31", id="day_32"),
        pytest.param({"month": 13}, "month must be between 1 and 12", id="month_13"),
        pytest.param({"year": 1999}, "year must be between 2000 and 2100", id="year_1999"),
        pytest.param({"ban": "12a"}, "business agreement number must be digits", id="bad_ban"),
    ],
)
def test_peaks_args_reject_invalid_values(kwargs: dict[str, Any], message: str) -> None:
    """Peaks args validate the BAN, year, month and optional day at construction."""
    values: dict[str, Any] = {"ban": _BAN, "year": 2026, "month": 10, **kwargs}
    with pytest.raises(ValueError, match=message):
        PeaksArgs(**values)


def test_peaks_args_check_day_against_month_length() -> None:
    """The day must exist in the requested month, so February follows leap years."""
    with pytest.raises(ValueError, match="day must be between 1 and 28: 31"):
        PeaksArgs(ban=_BAN, year=2025, month=2, day=31)
    with pytest.raises(ValueError, match="day must be between 1 and 28: 29"):
        PeaksArgs(ban=_BAN, year=2025, month=2, day=29)
    assert PeaksArgs(ban=_BAN, year=2024, month=2, day=29).day == 29


def test_peaks_args_accept_day_bounds_and_strip_ban() -> None:
    """Days 1 and 31 are accepted, and the BAN loses its spaces."""
    assert PeaksArgs(ban="000 000 000 001", year=2026, month=10, day=1).ban == _BAN
    assert PeaksArgs(ban=_BAN, year=2026, month=10, day=31).day == 31
    assert PeaksArgs(ban=_BAN, year=2026, month=10).day is None


def test_peaks_range_args_reject_reversed_range() -> None:
    """A start after the end raises, matching every other range endpoint."""
    with pytest.raises(ValueError, match="start_date 2026-12-02 is after end_date 2026-12-01"):
        PeaksRangeArgs(
            ean=_EAN,
            ban=_BAN,
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 1),
            include_daily_peaks=True,
            include_captar=False,
        )


def test_peaks_range_args_accept_empty_range_and_clean_identifiers() -> None:
    """start == end constructs, the BAN loses its spaces and a bare EAN gains its suffix."""
    args = PeaksRangeArgs(
        ean="541448860000000001",
        ban="000 000 000 001",
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 1),
        include_daily_peaks=False,
        include_captar=True,
    )
    assert args.ban == _BAN
    assert args.ean == _EAN
    assert args.start_date == date(2026, 12, 1)
    assert args.end_date == date(2026, 12, 1)
    assert args.include_daily_peaks is False
    assert args.include_captar is True


def test_peaks_range_args_reject_malformed_ean_and_ban() -> None:
    """The inherited EAN validation and the BAN digit check both run."""
    with pytest.raises(ValueError, match="EAN must be digits"):
        PeaksRangeArgs(
            ean="not-an-ean",
            ban=_BAN,
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 2),
            include_daily_peaks=True,
            include_captar=False,
        )
    with pytest.raises(ValueError, match="business agreement number must be digits"):
        PeaksRangeArgs(
            ean=_EAN,
            ban="12a",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 2),
            include_daily_peaks=True,
            include_captar=False,
        )


def test_constructor_arguments_after_session_are_keyword_only() -> None:
    """Positional construction beyond ``session`` raises instead of silently misbinding."""
    factory: Any = EngieBeClient
    with pytest.raises(TypeError):
        factory(None, "some-token")


async def test_get_service_point_accepts_bare_ean(load_fixture: LoadFixture) -> None:
    """A bare EAN is normalized to its delivery-point suffix on the wire."""
    fixture = load_fixture("service_points_sample.json")
    with aioresponses() as m:
        m.get(_any_query(f"{PREMISES_BASE_URL}/service-points/{_EAN}"), payload=fixture)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            result = await client.async_get_service_point(bare_ean(_EAN))
        (((_method, request_url), calls),) = m.requests.items()
    assert request_url.path.endswith(f"/service-points/{_EAN}")
    assert result is not None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        pytest.param(
            {"start_date": date(2026, 1, 1), "end_date": None},
            "must be given together",
            id="start_only",
        ),
        pytest.param(
            {"start_date": None, "end_date": date(2026, 1, 1)},
            "must be given together",
            id="end_only",
        ),
        pytest.param(
            {"latest": True, "start_date": date(2026, 1, 1), "end_date": date(2026, 2, 1)},
            "cannot be combined",
            id="latest_with_range",
        ),
        pytest.param(
            {"start_date": date(2026, 2, 1), "end_date": date(2026, 1, 1)},
            "is after end_date",
            id="reversed_range",
        ),
    ],
)
def test_meter_reads_args_reject_invalid_combinations(kwargs: dict[str, Any], message: str) -> None:
    arguments: dict[str, Any] = {"latest": False, "start_date": None, "end_date": None} | kwargs
    with pytest.raises(ValueError, match=message):
        MeterReadsArgs(ban=_BAN, **arguments)


def test_meter_reads_args_strip_and_validate_ban() -> None:
    args = MeterReadsArgs(ban="0000 0000 0001", latest=True, start_date=None, end_date=None)
    assert args.ban == "000000000001"
    with pytest.raises(ValueError, match="must be digits"):
        MeterReadsArgs(ban="abc", latest=True, start_date=None, end_date=None)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        pytest.param({"ban": "12a"}, "business agreement number must be digits", id="bad_ban"),
        pytest.param(
            {"start_date": date(2026, 5, 1), "end_date": date(2026, 4, 30)},
            "start_date 2026-05-01 is after end_date 2026-04-30",
            id="reversed_range",
        ),
        pytest.param(
            {"ean": "541448860000000001"},
            "ean must be 18 digits",
            id="bare_ean",
        ),
        pytest.param({"ean": "123_ID1"}, "ean must be 18 digits", id="short_ean"),
        pytest.param(
            {"ean": "5414488600000000011_ID1"},
            "ean must be 18 digits",
            id="long_ean",
        ),
    ],
)
def test_usage_args_reject_invalid_values(kwargs: dict[str, Any], message: str) -> None:
    base: dict[str, Any] = {
        "ban": _BAN,
        "start_date": date(2026, 4, 1),
        "end_date": date(2026, 4, 30),
        "granularity": UsageGranularity.HOURLY,
        "include_simulation": False,
    }
    with pytest.raises(ValueError, match=message):
        UsageArgs(**(base | kwargs))


def test_usage_args_strip_ban_and_accept_empty_range() -> None:
    args = UsageArgs(
        ban="0000 0000 0001",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        granularity=UsageGranularity.DAILY,
        include_simulation=False,
    )
    assert args.ban == "000000000001"


def test_epex_args_reject_naive_datetimes() -> None:
    """EpexArgs enforces timezone-aware bounds regardless of construction path."""
    aware = datetime(2026, 1, 1, tzinfo=UTC)
    naive = datetime(2026, 1, 1)  # noqa: DTZ001
    with pytest.raises(ValueError, match="timezone-aware datetimes required"):
        EpexArgs(from_dt=naive, to_dt=aware, granularity=EpexGranularity.HOURLY)
    with pytest.raises(ValueError, match="timezone-aware datetimes required"):
        EpexArgs(from_dt=aware, to_dt=naive, granularity=EpexGranularity.HOURLY)


async def test_unauthenticated_call_raises_immediately() -> None:
    async with aiohttp.ClientSession() as session:
        client = EngieBeClient(session)
        with pytest.raises(EngieBeAuthenticationError):
            await client.async_get_customer_account_relations()


async def test_refresh_only_client_auto_refreshes(load_fixture: LoadFixture) -> None:
    """A client restored with only a refresh token refreshes once, then the getter succeeds."""
    with aioresponses() as m:
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.get(_any_query(_PRICES_URL), payload=load_fixture("prices_sample.json"))
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, refresh_token="stored-refresh")
            result = await client.async_get_prices(_BAN)
        token_posts = m.requests["POST", URL(_TOKEN_URL)]
        (request,) = m.requests["GET", URL(f"{_PRICES_URL}?maxGranularity=MONTHLY")]
    assert isinstance(result, PricesResponse)
    assert len(token_posts) == 1
    assert request.kwargs["headers"]["authorization"] == "Bearer new-access"
    assert client.access_token == "new-access"
    assert client.refresh_token == "new-refresh"


async def test_no_tokens_fast_fails() -> None:
    """With neither token the getter raises immediately and sends zero HTTP requests."""
    with aioresponses() as m:
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session)
            with pytest.raises(EngieBeAuthenticationError, match="Not authenticated"):
                await client.async_get_prices(_BAN)
        assert not m.requests


async def test_error_response_raises_communication_error() -> None:
    """End-to-end: a 500 from the API surfaces as EngieBeCommunicationError."""
    with aioresponses() as m:
        m.get(_any_query(_RELATIONS_URL), status=500)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(EngieBeCommunicationError):
                await client.async_get_customer_account_relations()


async def test_request_timeout_is_threaded_to_transport(
    load_fixture: LoadFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The constructor's request_timeout reaches asyncio.timeout per request."""
    captured: list[float | None] = []
    real_timeout = asyncio.timeout

    def _capturing_timeout(delay: float | None) -> asyncio.Timeout:
        captured.append(delay)
        return real_timeout(delay)

    monkeypatch.setattr(asyncio, "timeout", _capturing_timeout)
    fixture = load_fixture("customer_account_relations_sample.json")
    with aioresponses() as m:
        m.get(_any_query(_RELATIONS_URL), payload=fixture)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN, request_timeout=7.5)
            await client.async_get_customer_account_relations()
    assert captured == [7.5]


async def test_auto_refresh_on_401(load_fixture: LoadFixture) -> None:
    """Client retries with fresh token after 401."""
    with aioresponses() as m:
        m.get(_any_query(_PRICES_URL), status=401)
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.get(_any_query(_PRICES_URL), payload=load_fixture("prices_sample.json"))
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session=session,
                access_token="expired-token",
                refresh_token="valid-refresh",
            )
            result = await client.async_get_prices(_BAN)
            assert isinstance(result, PricesResponse)
            assert client.access_token == "new-access"
        first, retry = m.requests["GET", URL(f"{_PRICES_URL}?maxGranularity=MONTHLY")]
        assert first.kwargs["headers"]["authorization"] == "Bearer expired-token"
        assert retry.kwargs["headers"]["authorization"] == "Bearer new-access"


@pytest.mark.parametrize(
    "refresh_token",
    ["valid-refresh", None],
    ids=["with_refresh_token", "without_refresh_token"],
)
async def test_403_raises_communication_error_and_does_not_rotate_tokens(
    refresh_token: str | None,
) -> None:
    """403 is a permission problem, not an auth failure: no token refresh."""
    with aioresponses() as m:
        m.get(_any_query(_RELATIONS_URL), status=403)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session,
                access_token=_TOKEN,
                refresh_token=refresh_token,
            )
            with pytest.raises(EngieBeCommunicationError) as excinfo:
                await client.async_get_customer_account_relations()
        assert all(str(url) != _TOKEN_URL for _method, url in m.requests)
    assert excinfo.value.status == HTTPStatus.FORBIDDEN
    assert not isinstance(excinfo.value, EngieBeAuthenticationError)
    assert client.access_token == _TOKEN
    assert client.refresh_token == refresh_token


async def test_401_refresh_failure_chains_original_auth_error() -> None:
    """A failed refresh after a 401 keeps the triggering 401 as __cause__."""
    with aioresponses() as m:
        m.get(_any_query(_RELATIONS_URL), status=401)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token="expired-token")
            with pytest.raises(EngieBeAuthenticationError) as excinfo:
                await client.async_get_customer_account_relations()
    cause = excinfo.value.__cause__
    assert isinstance(cause, EngieBeAuthenticationError)
    assert cause.status == HTTPStatus.UNAUTHORIZED


async def test_auto_refresh_fails_on_second_401() -> None:
    """If refresh succeeds but retry still gets 401, raise."""
    with aioresponses() as m:
        m.get(_any_query(_PRICES_URL), status=401)
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.get(_any_query(_PRICES_URL), status=401)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session=session,
                access_token="expired",
                refresh_token="also-expired",
            )
            with pytest.raises(EngieBeAuthenticationError):
                await client.async_get_prices(_BAN)
        first, retry = m.requests["GET", URL(f"{_PRICES_URL}?maxGranularity=MONTHLY")]
        assert first.kwargs["headers"]["authorization"] == "Bearer expired"
        assert retry.kwargs["headers"]["authorization"] == "Bearer new-access"


def _jwt_with_exp(exp: float) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).rstrip(b"=").decode()
    return f"e30.{payload}.fakesig"


async def test_proactive_refresh_when_token_expired(load_fixture: LoadFixture) -> None:
    """An expired JWT refreshes before the data request, with no wasted 401 leg."""
    past = datetime(2020, 1, 1, tzinfo=UTC).timestamp()
    with aioresponses() as m:
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.get(_any_query(_PRICES_URL), payload=load_fixture("prices_sample.json"))
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session,
                access_token=_jwt_with_exp(past),
                refresh_token="stored-refresh",
            )
            result = await client.async_get_prices(_BAN)
        token_posts = m.requests["POST", URL(_TOKEN_URL)]
        (request,) = m.requests["GET", URL(f"{_PRICES_URL}?maxGranularity=MONTHLY")]
    assert isinstance(result, PricesResponse)
    assert len(token_posts) == 1
    assert request.kwargs["headers"]["authorization"] == "Bearer new-access"


async def test_proactive_refresh_within_skew_margin(load_fixture: LoadFixture) -> None:
    """A token expiring inside the skew margin is refreshed before use."""
    soon = (datetime.now(UTC) + timedelta(seconds=10)).timestamp()
    with aioresponses() as m:
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.get(_any_query(_PRICES_URL), payload=load_fixture("prices_sample.json"))
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session,
                access_token=_jwt_with_exp(soon),
                refresh_token="stored-refresh",
            )
            await client.async_get_prices(_BAN)
        token_posts = m.requests["POST", URL(_TOKEN_URL)]
        (request,) = m.requests["GET", URL(f"{_PRICES_URL}?maxGranularity=MONTHLY")]
    assert len(token_posts) == 1
    assert request.kwargs["headers"]["authorization"] == "Bearer new-access"


async def test_fresh_token_is_not_proactively_refreshed(load_fixture: LoadFixture) -> None:
    """A token expiring comfortably in the future is used without a refresh."""
    token = _jwt_with_exp(datetime(2100, 1, 1, tzinfo=UTC).timestamp())
    with aioresponses() as m:
        m.get(_any_query(_PRICES_URL), payload=load_fixture("prices_sample.json"))
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=token, refresh_token="stored-refresh")
            await client.async_get_prices(_BAN)
        (request,) = m.requests["GET", URL(f"{_PRICES_URL}?maxGranularity=MONTHLY")]
    assert ("POST", URL(_TOKEN_URL)) not in m.requests
    assert request.kwargs["headers"]["authorization"] == f"Bearer {token}"


async def test_opaque_token_is_not_proactively_refreshed(load_fixture: LoadFixture) -> None:
    """A non-JWT access token has unknown expiry, so it is sent unchanged."""
    with aioresponses() as m:
        m.get(_any_query(_PRICES_URL), payload=load_fixture("prices_sample.json"))
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session,
                access_token="opaque-token",
                refresh_token="stored-refresh",
            )
            await client.async_get_prices(_BAN)
        (request,) = m.requests["GET", URL(f"{_PRICES_URL}?maxGranularity=MONTHLY")]
    assert ("POST", URL(_TOKEN_URL)) not in m.requests
    assert request.kwargs["headers"]["authorization"] == "Bearer opaque-token"


def test_invoices_args_validate() -> None:
    """InvoicesArgs validates paging and strips the CAN like the other args."""
    with pytest.raises(ValueError, match="page_number must not be negative"):
        InvoicesArgs(can="123", page_number=-1)
    with pytest.raises(ValueError, match="page_size must be at least 1"):
        InvoicesArgs(can="123", page_size=0)
    assert InvoicesArgs(can="150 000 000 1").can == "1500000001"


def test_invoice_args_reject_non_digit_id() -> None:
    with pytest.raises(ValueError, match="invoice id must be digits"):
        InvoiceArgs(invoice_id="abc")
    assert InvoiceArgs(invoice_id="700 000 000 001").invoice_id == "700000000001"


def test_ban_invoice_args_clean_and_reject_non_digits() -> None:
    args = BanInvoiceArgs(ban="000 000 000 001", invoice_id="700 000 000 001")
    assert (args.ban, args.invoice_id) == ("000000000001", "700000000001")
    with pytest.raises(ValueError, match="business agreement number must be digits"):
        BanInvoiceArgs(ban="abc", invoice_id="700000000001")
    with pytest.raises(ValueError, match="invoice id must be digits"):
        BanInvoiceArgs(ban=_BAN, invoice_id="abc")


@pytest.mark.parametrize("division", ["electricity", "WATER", ""])
def test_invoice_composition_args_reject_unknown_division(division: str) -> None:
    with pytest.raises(ValueError, match="division must be ELECTRICITY or GAS"):
        InvoiceCompositionArgs(ban=_BAN, invoice_id="700000000001", division=division)


def test_invoice_composition_args_clean_identifiers() -> None:
    args = InvoiceCompositionArgs(
        ban="000 000 000 001", invoice_id="700 000 000 001", division="GAS"
    )
    assert (args.ban, args.invoice_id, args.division) == ("000000000001", "700000000001", "GAS")


async def test_invoice_composition_400_raises_not_settled_error() -> None:
    """ENGIE answers 400 for an invoice without an end date, such as a prepayment."""
    with aioresponses() as m:
        m.get(_any_query(_invoice_url() + "/composition"), status=HTTPStatus.BAD_REQUEST)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(EngieBeInvoiceNotSettledError, match="700000000001") as excinfo:
                await client.async_get_invoice_composition(_BAN, "700000000001", "GAS")
    assert excinfo.value.status == HTTPStatus.BAD_REQUEST
    assert isinstance(excinfo.value.__cause__, EngieBeCommunicationError)


async def test_invoice_composition_500_stays_generic() -> None:
    status = HTTPStatus.INTERNAL_SERVER_ERROR
    with aioresponses() as m:
        m.get(_any_query(_invoice_url() + "/composition"), status=status)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(EngieBeCommunicationError) as excinfo:
                await client.async_get_invoice_composition(_BAN, "700000000001", "GAS")
    assert not isinstance(
        excinfo.value, EngieBeInvoiceNotSettledError | EngieBeInvoiceNotFoundError
    )
    assert excinfo.value.status == status


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(
            lambda c: c.async_get_invoice_composition(_BAN, "700000000001", "GAS"),
            id="composition",
        ),
        pytest.param(
            lambda c: c.async_get_invoice_consumption_details(_BAN, "700000000001"),
            id="consumption_details",
        ),
        pytest.param(
            lambda c: c.async_get_invoice_details(_BAN, "700000000001"),
            id="invoice_details",
        ),
    ],
)
async def test_invoice_404_raises_not_found_error(
    call: Callable[[EngieBeClient], Awaitable[object]],
) -> None:
    """ENGIE answers 404 for an unknown invoice and for an invoice of another BAN."""
    with aioresponses() as m:
        m.get(re.compile(rf"^{re.escape(_invoice_url())}/.*$"), status=HTTPStatus.NOT_FOUND)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(
                EngieBeInvoiceNotFoundError,
                match=f"Invoice 700000000001 not found for business agreement {_BAN}",
            ) as excinfo:
                await call(client)
    assert excinfo.value.status == HTTPStatus.NOT_FOUND
    assert isinstance(excinfo.value.__cause__, EngieBeCommunicationError)


@pytest.mark.parametrize("status", [HTTPStatus.BAD_REQUEST, HTTPStatus.INTERNAL_SERVER_ERROR])
@pytest.mark.parametrize(
    ("path", "call"),
    [
        pytest.param(
            "consumption-details",
            lambda c: c.async_get_invoice_consumption_details(_BAN, "700000000001"),
            id="consumption_details",
        ),
        pytest.param(
            "invoice-details",
            lambda c: c.async_get_invoice_details(_BAN, "700000000001"),
            id="invoice_details",
        ),
    ],
)
async def test_invoice_400_and_500_stay_generic(
    status: HTTPStatus,
    path: str,
    call: Callable[[EngieBeClient], Awaitable[object]],
) -> None:
    """A 400 or 500 from consumption-details or invoice-details stays generic.

    An outage answers 500 too, so the status alone says nothing about the invoice.
    """
    with aioresponses() as m:
        m.get(_any_query(_invoice_url() + "/" + path), status=status)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(EngieBeCommunicationError) as excinfo:
                await call(client)
    assert not isinstance(
        excinfo.value, EngieBeInvoiceNotSettledError | EngieBeInvoiceNotFoundError
    )
    assert excinfo.value.status == status


def test_export_args_reject_reversed_range() -> None:
    with pytest.raises(ValueError, match="is after"):
        ExportArgs(can="123", start_date=date(2026, 11, 7), end_date=date(2026, 11, 1))
    args = ExportArgs(can="150 000 000 1", start_date=date(2026, 11, 1), end_date=date(2026, 11, 7))
    assert args.can == "1500000001"
    assert args.csv is False


async def test_invoice_document_401_retry_returns_bytes() -> None:
    """A 401 on a binary endpoint refreshes the token and retries once with the PDF accept."""
    with aioresponses() as m:
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        url = f"{BILLING_BASE_URL}/invoice/700000000001/document"
        m.get(_any_query(url), status=HTTPStatus.UNAUTHORIZED)
        m.get(_any_query(url), body=b"%PDF-1.4 retried", content_type="application/pdf")
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN, refresh_token="stored-refresh")
            result = await client.async_get_invoice_document("700000000001")
    assert result == b"%PDF-1.4 retried"
    gets = m.requests["GET", URL(url)]
    assert len(gets) == 2
    assert gets[0].kwargs["headers"]["authorization"] == f"Bearer {_TOKEN}"
    assert gets[0].kwargs["headers"]["Accept"] == "application/pdf"
    assert gets[1].kwargs["headers"]["authorization"] == "Bearer new-access"


_PROBE_URL = f"{PREMISES_BASE_URL}/probe"
_BINARY_OPTIONAL_ENDPOINT = Endpoint[None, bytes](
    name="synthetic_binary_optional",
    method="GET",
    url=_PROBE_URL,
    parse=lambda raw, _args: raw,
    optional_auth=True,
    binary=True,
)


async def test_binary_optional_auth_401_retries_once_without_authorization() -> None:
    """The bytes path drops a stale bearer for one retry when no refresh token exists."""
    with aioresponses() as m:
        m.get(_any_query(_PROBE_URL), status=HTTPStatus.UNAUTHORIZED)
        m.get(_any_query(_PROBE_URL), body=b"payload", content_type="application/octet-stream")
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token="stale-token")
            result = await client._call(_BINARY_OPTIONAL_ENDPOINT, None)
    gets = m.requests["GET", URL(_PROBE_URL)]
    assert result == b"payload"
    assert len(gets) == 2
    assert gets[0].kwargs["headers"]["authorization"] == "Bearer stale-token"
    assert "authorization" not in gets[1].kwargs["headers"]


async def test_binary_optional_auth_401_on_unauthenticated_retry_raises() -> None:
    """The bytes path raises the auth error when the retry also meets a 401."""
    with aioresponses() as m:
        m.get(_any_query(_PROBE_URL), status=HTTPStatus.UNAUTHORIZED)
        m.get(_any_query(_PROBE_URL), status=HTTPStatus.UNAUTHORIZED)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token="stale-token")
            with pytest.raises(EngieBeAuthenticationError):
                await client._call(_BINARY_OPTIONAL_ENDPOINT, None)
    gets = m.requests["GET", URL(_PROBE_URL)]
    assert len(gets) == 2
    assert "authorization" not in gets[1].kwargs["headers"]


async def test_binary_optional_auth_401_refreshes_and_retries_with_fresh_token() -> None:
    """The bytes path rotates a held refresh token and retries with the new bearer."""
    with aioresponses() as m:
        m.get(_any_query(_PROBE_URL), status=HTTPStatus.UNAUTHORIZED)
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.get(_any_query(_PROBE_URL), body=b"payload", content_type="application/octet-stream")
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session, access_token="stale-token", refresh_token="stored-refresh"
            )
            result = await client._call(_BINARY_OPTIONAL_ENDPOINT, None)
    gets = m.requests["GET", URL(_PROBE_URL)]
    assert result == b"payload"
    assert len(gets) == 2
    assert gets[0].kwargs["headers"]["authorization"] == "Bearer stale-token"
    assert gets[1].kwargs["headers"]["authorization"] == "Bearer new-access"


_UPDATE_URL = f"{EV_V2_BASE_URL}/vehicles/{_VEHICLE_ID}/charging-sessions/latest/charge-settings"


async def test_update_session_charge_settings_converts_to_utc_and_sends_json(
    load_fixture: LoadFixture,
) -> None:
    """A non-UTC departure is sent as UTC with a Z suffix, with a JSON content type."""
    brussels = timezone(timedelta(hours=1))
    departure = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    with aioresponses() as m:
        m.put(
            _UPDATE_URL, payload=load_fixture("update_latest_charging_session_charge_settings.json")
        )
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            await client.async_update_latest_charging_session_charge_settings(
                _VEHICLE_ID,
                departure_time_override=departure.astimezone(brussels),
                target_battery_level=100,
                direct=False,
            )
        ((_, (request,)),) = m.requests.items()
    assert request.kwargs["json"] == {
        "departureTimeOverride": departure.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "targetBatteryLevel": 100,
        "direct": False,
    }
    assert request.kwargs["headers"]["Content-Type"] == "application/json"


def test_update_session_charge_settings_requires_departure_argument() -> None:
    """The departure argument is required but nullable."""
    parameter = inspect.signature(
        EngieBeClient.async_update_latest_charging_session_charge_settings
    ).parameters["departure_time_override"]
    assert parameter.default is inspect.Parameter.empty


@pytest.mark.parametrize(
    ("direct", "fixture_name", "expected_departure"),
    [
        pytest.param(
            False,
            "update_latest_charging_session_charge_settings.json",
            datetime(2025, 8, 8, 6, 0, tzinfo=UTC),
            id="smart-charging",
        ),
        pytest.param(
            True,
            "charging_session_charge_settings_direct.json",
            None,
            id="direct-charging",
        ),
    ],
)
async def test_update_session_charge_settings_sends_null_departure(
    *,
    direct: bool,
    fixture_name: str,
    expected_departure: datetime | None,
    load_fixture: LoadFixture,
) -> None:
    """Both modes send a null departure when None is given."""
    with aioresponses() as m:
        m.put(_UPDATE_URL, payload=load_fixture(fixture_name))
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            result = await client.async_update_latest_charging_session_charge_settings(
                _VEHICLE_ID,
                departure_time_override=None,
                target_battery_level=80,
                direct=direct,
            )
        ((_, (request,)),) = m.requests.items()
    assert request.kwargs["json"] == {
        "departureTimeOverride": None,
        "targetBatteryLevel": 80,
        "direct": direct,
    }
    assert result.direct is direct
    assert result.departure_time_override == expected_departure


async def test_update_session_charge_settings_401_retry_preserves_body(
    load_fixture: LoadFixture,
) -> None:
    """The write retries once with the rotated token and the very same JSON body."""
    with aioresponses() as m:
        m.put(_UPDATE_URL, status=401)
        m.post(
            _TOKEN_URL,
            payload={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "token_type": "Bearer",
            },
        )
        m.put(
            _UPDATE_URL, payload=load_fixture("update_latest_charging_session_charge_settings.json")
        )
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(
                session, access_token="expired-token", refresh_token="valid-refresh"
            )
            await client.async_update_latest_charging_session_charge_settings(
                _VEHICLE_ID, departure_time_override=_DEPARTURE, target_battery_level=80
            )
        first, retry = m.requests["PUT", URL(_UPDATE_URL)]
    assert retry.kwargs["json"] == first.kwargs["json"]
    assert retry.kwargs["headers"]["authorization"] == "Bearer new-access"


async def test_update_session_charge_settings_raises_on_error_status() -> None:
    """The HTTP 500 ENGIE answers for an out-of-range request surfaces with its status."""
    with aioresponses() as m:
        m.put(_UPDATE_URL, status=500)
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(EngieBeCommunicationError) as excinfo:
                await client.async_update_latest_charging_session_charge_settings(
                    _VEHICLE_ID, departure_time_override=_DEPARTURE, target_battery_level=80
                )
    assert excinfo.value.status == HTTPStatus.INTERNAL_SERVER_ERROR


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        pytest.param({"vehicle_id": 0}, "vehicle id", id="vehicle-id-zero"),
        pytest.param(
            {"departure_time_override": datetime(2030, 1, 1, 7, 0)},  # noqa: DTZ001
            "timezone-aware",
            id="naive-datetime",
        ),
        pytest.param(
            {"departure_time_override": datetime.now(UTC) + timedelta(days=7, hours=1)},
            "at most 7 days",
            id="more-than-seven-days",
        ),
        pytest.param({"target_battery_level": -1}, "between 0 and 100", id="level-below-range"),
        pytest.param({"target_battery_level": 101}, "between 0 and 100", id="level-above-range"),
        pytest.param({"target_battery_level": True}, "integer", id="level-bool"),
        pytest.param({"target_battery_level": 80.5}, "integer", id="level-float"),
        pytest.param({"direct": "yes"}, "direct must be a bool", id="direct-not-bool"),
        pytest.param(
            {"direct": True},
            "departure_time_override must be None when direct is True",
            id="direct-with-departure",
        ),
    ],
)
async def test_update_session_charge_settings_rejects_invalid_args_before_request(
    kwargs: dict[str, Any], match: str
) -> None:
    """Invalid input raises ValueError and no request is sent."""
    call: dict[str, Any] = {
        "vehicle_id": _VEHICLE_ID,
        "departure_time_override": _DEPARTURE,
        "target_battery_level": 80,
        "direct": False,
    }
    call.update(kwargs)
    vehicle_id = call.pop("vehicle_id")
    with aioresponses() as m:
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            with pytest.raises(ValueError, match=match):
                await client.async_update_latest_charging_session_charge_settings(
                    vehicle_id, **call
                )
        assert not m.requests


async def test_update_session_charge_settings_accepts_just_under_seven_days(
    load_fixture: LoadFixture,
) -> None:
    """A departure a few minutes inside the 7-day limit is accepted."""
    departure = datetime.now(UTC) + timedelta(days=7) - timedelta(minutes=5)
    with aioresponses() as m:
        m.put(
            _UPDATE_URL, payload=load_fixture("update_latest_charging_session_charge_settings.json")
        )
        async with aiohttp.ClientSession() as session:
            client = EngieBeClient(session, access_token=_TOKEN)
            result = await client.async_update_latest_charging_session_charge_settings(
                _VEHICLE_ID, departure_time_override=departure, target_battery_level=80
            )
    assert result.target_battery_level == 80
