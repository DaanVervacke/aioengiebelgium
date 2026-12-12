"""The public EngieBeClient entry point."""

import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import Self

import aiohttp

from . import _transport
from ._auth import AuthFlow, start_auth_flow
from ._endpoints import (
    ACCOUNT_BALANCE,
    ACTIVATE_HAPPY_HOUR_SERVICE,
    ASSET_BRANDS,
    BILLING_PERIOD_USAGE,
    BUDGET_BILLING_PLAN,
    BUSINESS_AGREEMENT_DETAIL,
    CANCEL_HAPPY_HOUR_SERVICE,
    CHARGING_SESSION,
    CHARGING_SESSIONS,
    CHARGING_SESSIONS_EXPORT,
    CHARGING_SESSIONS_SUMMARY,
    COMMUNICATION_PREFERENCES,
    CUSTOMER_ACCOUNT_DETAIL,
    CUSTOMER_ACCOUNT_RELATIONS,
    CUSTOMER_ACCOUNT_USER_INVITATIONS,
    ELECTRIC_VEHICLES,
    ENERGY_CONTRACTS,
    ENERGY_SCORE,
    EPEX_PRICES,
    FEATURE_FLAG,
    HAPPY_HOUR_ELIGIBILITY,
    HAPPY_HOUR_EVENT,
    HAPPY_HOUR_MONTH_REPORT,
    HAPPY_HOUR_SERVICE_STATUS,
    INVOICE_DOCUMENT,
    INVOICES,
    LATEST_CHARGING_SESSION,
    LATEST_CHARGING_SESSION_CHARGE_SETTINGS,
    METER_READS,
    MONTHLY_BILLED_BUDGET,
    MONTHLY_PEAKS,
    PEAKS_V2,
    PRICES,
    REWARD_BALANCE,
    REWARD_PAYOUTS,
    SERVICE_POINT,
    SERVICE_POINTS,
    SMART_CHARGE_SERVICES,
    SOLAR_SURPLUS_FORECASTS,
    TOU_SCHEDULES,
    UPDATE_LATEST_CHARGING_SESSION_CHARGE_SETTINGS,
    USAGE_DETAILS,
    USER_INVITATIONS,
    VEHICLE_CHARGE_SETTINGS,
    BanArgs,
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
    InvoicesArgs,
    MeterReadsArgs,
    MonthArgs,
    NoArgs,
    PeaksArgs,
    PeaksRangeArgs,
    SolarArgs,
    UpdateSessionChargeSettingsArgs,
    UsageArgs,
    VehicleArgs,
    WireRequest,
)
from ._tokens import TokenLifecycle
from ._transport import DEFAULT_TIMEOUT
from .const import (
    DEFAULT_CLIENT_ID,
    EpexGranularity,
    FeatureFlagKey,
    MfaMethod,
    UsageGranularity,
)
from .exceptions import (
    _CLOSED_MESSAGE,
    EngieBeAuthenticationError,
    EngieBeClientClosedError,
    EngieBeCommunicationError,
    EngieBeError,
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
)

_LOGGER = logging.getLogger(__name__)


class EngieBeClient:
    """ENGIE Belgium API client with OAuth2/PKCE + MFA authentication."""

    def __init__(
        self,
        session: aiohttp.ClientSession | None = None,
        *,
        client_id: str = DEFAULT_CLIENT_ID,
        access_token: str | None = None,
        refresh_token: str | None = None,
        on_token_refresh: Callable[[str, str], Awaitable[None]] | None = None,
        request_timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._api = _transport.OwnedSession(session, owned=False) if session is not None else None
        self._client_id = client_id
        self._request_timeout = request_timeout
        self._tokens = TokenLifecycle(
            client_id=client_id,
            session_provider=self._ensure_session,
            timeout=request_timeout,
            access_token=access_token,
            refresh_token=refresh_token,
            on_rotation=on_token_refresh,
        )
        self._closed = False
        self._flows: set[AuthFlow] = set()

    @property
    def access_token(self) -> str | None:
        """The current access token, or None when unauthenticated."""
        return self._tokens.access_token

    @property
    def refresh_token(self) -> str | None:
        """The current refresh token, or None when unauthenticated."""
        return self._tokens.refresh_token

    @property
    def access_token_expiry(self) -> datetime | None:
        """Expiry of the access token from its JWT ``exp`` claim, or None when unknown."""
        return self._tokens.expiry

    @property
    def subject(self) -> str | None:
        """JWT ``sub`` claim of the access token, or None when unauthenticated or unparseable."""
        return self._tokens.subject

    def is_access_token_expired(self, now: datetime) -> bool:
        """Return True when the token's expiry is known and ``now`` is at or past it."""
        return self._tokens.is_expired(now)

    async def close(self) -> None:
        """Close the client.

        Aborts any login flow this client started that has not finished,
        waits for an in-flight on_token_refresh delivery and
        delivers a rotation recorded before the close, then closes the
        session only if this client created it. New token work after the
        close raises EngieBeClientClosedError.
        """
        self._closed = True
        while self._flows:
            await self._flows.pop().async_abort()
        await self._tokens.aclose()
        if self._api is not None:
            await self._api.close_if_owned()

    async def __aenter__(self) -> Self:
        self._raise_if_closed()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def async_start_authentication(
        self,
        username: str,
        password: str,
        mfa_method: MfaMethod = MfaMethod.SMS,
        *,
        auth_session: aiohttp.ClientSession | None = None,
    ) -> AuthFlow:
        """Run the credentials phase of the login and return an AuthFlow awaiting the MFA code.

        The client tracks the flow until it finishes. Closing the client
        aborts a flow that has not finished.
        """
        self._raise_if_closed()
        auth = _transport.OwnedSession(
            auth_session if auth_session is not None else aiohttp.ClientSession(),
            owned=auth_session is None,
        )
        try:
            flow = await start_auth_flow(
                auth,
                client_id=self._client_id,
                username=username,
                password=password,
                mfa_method=mfa_method,
                token_adopter=self._tokens.adopt,
                on_finished=self._flows.discard,
                timeout=self._request_timeout,
            )
        except BaseException:
            await auth.close_if_owned()
            raise
        if self._closed:
            await flow.async_abort()
            raise EngieBeClientClosedError(_CLOSED_MESSAGE)
        self._flows.add(flow)
        return flow

    async def async_refresh_token(self) -> tuple[str, str]:
        """Refresh tokens. Returns (new_access_token, new_refresh_token).

        With an on_token_refresh callback set, a call that rotated returns
        only after the callback persisted the newest pair, so keep the
        callback fast.
        """
        self._raise_if_closed()
        return await self._tokens.refresh()

    async def async_get_prices(self, business_agreement_number: str) -> PricesResponse:
        """Fetch supplier energy prices for a business agreement."""
        return await self._call(PRICES, BanArgs(ban=business_agreement_number))

    async def async_get_energy_contracts(
        self,
        business_agreement_number: str,
        *,
        include_inactive: bool = False,
    ) -> EnergyContractsResponse:
        """Fetch energy contracts for a business agreement."""
        args = ContractsArgs(ban=business_agreement_number, include_inactive=include_inactive)
        return await self._call(ENERGY_CONTRACTS, args)

    async def async_get_service_point(self, ean: str) -> ServicePoint:
        """Fetch service point details for an EAN, bare or with delivery-point suffix."""
        return await self._call(SERVICE_POINT, EanArgs(ean=ean))

    async def async_get_customer_account_relations(self) -> CustomerAccountRelations:
        """Fetch customer account relations for the authenticated user."""
        return await self._call(CUSTOMER_ACCOUNT_RELATIONS, NoArgs())

    async def async_get_monthly_peaks(
        self,
        business_agreement_number: str,
        year: int,
        month: int,
        *,
        day: int | None = None,
    ) -> MonthlyPeaks:
        """Fetch capacity tariff peaks for a month, with daily peaks limited to ``day`` if given."""
        args = PeaksArgs(ban=business_agreement_number, year=year, month=month, day=day)
        return await self._call(MONTHLY_PEAKS, args)

    async def async_get_peaks(
        self,
        business_agreement_number: str,
        ean: str,
        start_date: date,
        end_date: date,
        *,
        include_daily_peaks: bool = True,
        include_captar: bool = False,
    ) -> PeaksResponse:
        """Fetch capacity tariff peaks over a date range.

        ``end_date`` is exclusive: the half-open range [start_date, end_date).
        One ``PeaksMonthItem`` per calendar month intersecting the range. Daily
        peaks are limited to the range, while ``peak_of_the_month``,
        ``previous_peak_of_the_month`` and ``captar`` always cover the whole
        month. ``captar`` is only sent when ``include_captar`` is True. The
        server omits it before the capacity-tariff period and in its first
        month, and has omitted it sporadically on other months too, so treat
        ``None`` as no data.
        """
        args = PeaksRangeArgs(
            ban=business_agreement_number,
            ean=ean,
            start_date=start_date,
            end_date=end_date,
            include_daily_peaks=include_daily_peaks,
            include_captar=include_captar,
        )
        return await self._call(PEAKS_V2, args)

    async def async_get_happy_hour_event(
        self,
        business_agreement_number: str,
    ) -> HappyHourEvent:
        """Fetch today's and tomorrow's happy hour windows."""
        return await self._call(HAPPY_HOUR_EVENT, BanArgs(ban=business_agreement_number))

    async def async_get_happy_hour_month_report(
        self,
        business_agreement_number: str,
        year: int,
        month: int,
    ) -> HappyHourMonthReport:
        """Fetch the happy hour month report."""
        args = MonthArgs(ban=business_agreement_number, year=year, month=month)
        return await self._call(HAPPY_HOUR_MONTH_REPORT, args)

    async def async_get_usage_details(
        self,
        business_agreement_number: str,
        start_date: date,
        end_date: date,
        granularity: UsageGranularity = UsageGranularity.HOURLY,
        *,
        include_simulation: bool = False,
    ) -> UsageDetailsResponse:
        """Fetch energy usage details for a date range.

        ``end_date`` is exclusive: the half-open range
        ``[start_date, end_date)``. Items carry ``start`` and ``end`` in
        Brussels local time, with 25 or 23 items on a daylight-saving
        transition day. Gas volumes are hourly kWh and sit next to
        electricity when the business agreement has a gas contract.

        The server returns the entire requested range in one response
        with no window limit, and silently starts at the first data the
        installation ever produced, so a request reaching further back
        yields no error but fewer items. Hours of the most recent day
        arrive with ``partial_data`` set and firm up roughly a day later,
        so re-fetching a recent window returns corrections. Granularities
        agree with each other: hourly values sum to the daily value of
        the same day.
        """
        args = UsageArgs(
            ban=business_agreement_number,
            start_date=start_date,
            end_date=end_date,
            granularity=granularity,
            include_simulation=include_simulation,
        )
        return await self._call(USAGE_DETAILS, args)

    async def async_get_solar_surplus_forecasts(
        self,
        business_agreement_number: str,
        delivery_point_id: str,
    ) -> SolarSurplusForecasts:
        """Fetch solar surplus forecasts for a delivery point."""
        args = SolarArgs(ban=business_agreement_number, delivery_point_id=delivery_point_id)
        return await self._call(SOLAR_SURPLUS_FORECASTS, args)

    async def async_get_feature_flag(
        self,
        business_agreement_number: str,
        flag: FeatureFlagKey,
    ) -> FeatureFlag:
        """Query a boolean feature flag for a business agreement."""
        args = FlagArgs(flag=flag, ban=business_agreement_number)
        return await self._call(FEATURE_FLAG, args)

    async def async_get_tou_schedules(
        self,
        business_agreement_number: str,
    ) -> TouSchedulesResponse:
        """Fetch time-of-use tariff schedules."""
        return await self._call(TOU_SCHEDULES, BanArgs(ban=business_agreement_number))

    async def async_get_account_balance(
        self,
        business_agreement_number: str,
    ) -> AccountBalance:
        """Fetch the billing account balance."""
        return await self._call(ACCOUNT_BALANCE, BanArgs(ban=business_agreement_number))

    async def async_get_service_points(
        self,
        business_agreement_number: str,
    ) -> MeteringServicePointsResponse:
        """Fetch the service points of a business agreement with their metering data sources."""
        return await self._call(SERVICE_POINTS, BanArgs(ban=business_agreement_number))

    async def async_get_meter_reads(
        self,
        business_agreement_number: str,
        *,
        latest: bool = False,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> MeterReadsResponse:
        """Fetch meter reads: the latest only, a date range, or the full history by default.

        The server returns items in no particular order, so they come back
        sorted by read date, EAN, origin and division, with a missing origin
        or division sorting first. Register indexes are
        absolute meter counters. Electricity is split over the
        high-load and low-load registers, gas comes in cubic meters.
        The full history reaches back to the first data of the
        installation.
        """
        args = MeterReadsArgs(
            ban=business_agreement_number,
            latest=latest,
            start_date=start_date,
            end_date=end_date,
        )
        return await self._call(METER_READS, args)

    async def async_get_monthly_billed_budget(
        self,
        business_agreement_number: str,
    ) -> MonthlyBilledBudget:
        """Fetch the costs and monthly payments of the current billed budget period."""
        return await self._call(MONTHLY_BILLED_BUDGET, BanArgs(ban=business_agreement_number))

    async def async_get_billing_period_usage(
        self,
        business_agreement_number: str,
    ) -> BillingPeriodUsage:
        """Fetch the cost used so far in the billing period against the expected yearly invoice."""
        return await self._call(BILLING_PERIOD_USAGE, BanArgs(ban=business_agreement_number))

    async def async_get_budget_billing_plan_details(
        self,
        business_agreement_number: str,
    ) -> BudgetBillingPlanDetails:
        """Fetch the budget billing plan of the billing period with its limits and proposal."""
        return await self._call(BUDGET_BILLING_PLAN, BanArgs(ban=business_agreement_number))

    async def async_get_happy_hour_eligibility(
        self,
        business_agreement_number: str,
    ) -> HappyHourEligibility:
        """Fetch whether the business agreement can activate the happy hour service."""
        return await self._call(HAPPY_HOUR_ELIGIBILITY, BanArgs(ban=business_agreement_number))

    async def async_get_happy_hour_service_status(
        self,
        business_agreement_number: str,
    ) -> HappyHourServiceStatus:
        """Fetch the status of the happy hour service."""
        return await self._call(HAPPY_HOUR_SERVICE_STATUS, BanArgs(ban=business_agreement_number))

    async def async_activate_happy_hour_service(
        self,
        business_agreement_number: str,
    ) -> HappyHourServiceStatus:
        """Activate the happy hour service. This changes the customer's ENGIE service."""
        return await self._call(ACTIVATE_HAPPY_HOUR_SERVICE, BanArgs(ban=business_agreement_number))

    async def async_cancel_happy_hour_service(self, business_agreement_number: str) -> None:
        """Cancel the happy hour service. This changes the customer's ENGIE service."""
        await self._call(CANCEL_HAPPY_HOUR_SERVICE, BanArgs(ban=business_agreement_number))

    async def async_get_energy_score(
        self,
        business_agreement_number: str,
        year: int,
        month: int,
    ) -> EnergyScore:
        """Fetch the energy score grade for a month with the criteria behind it."""
        args = MonthArgs(ban=business_agreement_number, year=year, month=month)
        return await self._call(ENERGY_SCORE, args)

    async def async_get_smart_charge_services(
        self,
        customer_account_number: str,
    ) -> EvServiceInfo:
        """Fetch the Smart Charge onboarding state and service status of a customer account."""
        return await self._call(SMART_CHARGE_SERVICES, CanArgs(can=customer_account_number))

    async def async_get_electric_vehicles(
        self,
        customer_account_number: str,
    ) -> ElectricVehiclesResponse:
        """Fetch the vehicles of a customer account with their capabilities and charge state.

        Inactive vehicles are included. Check ``active`` on each vehicle.
        """
        return await self._call(ELECTRIC_VEHICLES, CanArgs(can=customer_account_number))

    async def async_get_vehicle_charge_settings(self, vehicle_id: int) -> VehicleChargeSettings:
        """Fetch the Smart Charge settings of a vehicle: departure times and battery levels.

        The wire API sends vehicle and charging session ids as integers, so
        ``vehicle_id`` is an int, unlike the string ids of the billing side.
        """
        return await self._call(VEHICLE_CHARGE_SETTINGS, VehicleArgs(vehicle_id=vehicle_id))

    async def async_get_latest_charging_session(self, vehicle_id: int) -> ChargingSessionDetails:
        """Fetch the latest charging session of a vehicle with its energy per interval.

        ``vehicle_id`` is an int: the wire API numbers vehicles and charging
        sessions, while the billing side uses string ids.
        """
        return await self._call(LATEST_CHARGING_SESSION, VehicleArgs(vehicle_id=vehicle_id))

    async def async_get_latest_charging_session_charge_settings(
        self,
        vehicle_id: int,
    ) -> ChargingSessionChargeSettings:
        """Fetch the target battery level and departure time of the latest charging session.

        ``vehicle_id`` is an int: the wire API numbers vehicles and charging
        sessions, while the billing side uses string ids.
        """
        args = VehicleArgs(vehicle_id=vehicle_id)
        return await self._call(LATEST_CHARGING_SESSION_CHARGE_SETTINGS, args)

    async def async_update_latest_charging_session_charge_settings(
        self,
        vehicle_id: int,
        *,
        departure_time_override: datetime,
        target_battery_level: int,
        direct: bool = False,
    ) -> ChargingSessionChargeSettings:
        """Set the departure time, target battery level and direct flag of the latest session.

        This changes the customer's ENGIE Smart Charge settings. ``departure_time_override``
        must be timezone-aware and at most 7 days ahead, as ENGIE rejects anything later
        with an HTTP 500. ``target_battery_level`` is a percentage from 0 to 100. The
        three values are always sent together, so read the current settings first to
        keep one of them unchanged.
        """
        args = UpdateSessionChargeSettingsArgs(
            vehicle_id=vehicle_id,
            departure_time_override=departure_time_override,
            target_battery_level=target_battery_level,
            direct=direct,
        )
        return await self._call(UPDATE_LATEST_CHARGING_SESSION_CHARGE_SETTINGS, args)

    async def async_get_charging_sessions(
        self,
        customer_account_number: str,
        start_date: date,
        end_date: date,
        *,
        page_number: int = 0,
        page_size: int = 20,
    ) -> ChargingSessionsPage:
        """Fetch one page of the charging sessions of a customer account in a date range.

        ``page_number`` is 0-based. The page metadata holds the total number of
        sessions and pages. The app sends ``page_size`` 20.
        """
        args = ChargingSessionsArgs(
            can=customer_account_number,
            start_date=start_date,
            end_date=end_date,
            page_number=page_number,
            page_size=page_size,
        )
        return await self._call(CHARGING_SESSIONS, args)

    async def async_get_charging_session(self, session_id: int) -> ChargingSessionDetails:
        """Fetch one charging session with its energy per interval.

        ``session_id`` is an int: the wire API numbers charging sessions,
        unlike the string ids of the billing side.
        """
        return await self._call(CHARGING_SESSION, ChargingSessionArgs(session_id=session_id))

    async def async_get_charging_sessions_summary(
        self,
        customer_account_number: str,
        start_date: date,
        end_date: date,
    ) -> ChargingSessionsSummary:
        """Fetch the charging totals of a customer account per calendar month."""
        args = CanDateRangeArgs(
            can=customer_account_number, start_date=start_date, end_date=end_date
        )
        return await self._call(CHARGING_SESSIONS_SUMMARY, args)

    async def async_get_epex_prices(
        self,
        from_dt: datetime,
        to_dt: datetime,
        *,
        granularity: EpexGranularity = EpexGranularity.HOURLY,
    ) -> EpexPayload:
        """Fetch EPEX day-ahead market prices.

        The window is spelled ``from_dt`` and ``to_dt`` because the market
        quotes datetimes, not calendar dates. Day-ahead prices appear in
        the afternoon before the delivery day, so a window without them
        raises EngieBeEpexNotPublishedError. The endpoint also serves
        years of history, so the same call works for backfilling.
        """
        args = EpexArgs(from_dt=from_dt, to_dt=to_dt, granularity=granularity)
        return await self._call(EPEX_PRICES, args)

    async def async_get_customer_account(
        self,
        customer_account_number: str,
    ) -> CustomerAccountDetail:
        """Fetch the profile and contact details of a customer account."""
        return await self._call(CUSTOMER_ACCOUNT_DETAIL, CanArgs(can=customer_account_number))

    async def async_get_user_invitations(self) -> UserInvitationsResponse:
        """Fetch the user invitations of the authenticated user."""
        return await self._call(USER_INVITATIONS, NoArgs())

    async def async_get_customer_account_user_invitations(
        self,
        customer_account_number: str,
    ) -> UserInvitationsResponse:
        """Fetch the user invitations of a customer account."""
        args = CanArgs(can=customer_account_number)
        return await self._call(CUSTOMER_ACCOUNT_USER_INVITATIONS, args)

    async def async_get_invoices(
        self,
        customer_account_number: str,
        *,
        page_number: int = 0,
        page_size: int = 20,
    ) -> InvoicesPage:
        """Fetch one page of the invoices of a customer account, oldest first.

        ``page_number`` is 0-based. The page metadata holds the total number
        of invoices and pages.
        """
        args = InvoicesArgs(
            can=customer_account_number, page_number=page_number, page_size=page_size
        )
        return await self._call(INVOICES, args)

    async def async_get_invoice_document(self, invoice_id: str) -> bytes:
        """Download the PDF document of an invoice. Returns the raw PDF bytes.

        ``invoice_id`` is a digit string. The wire API types each resource
        id its own way: vehicle and charging session ids are integers,
        while ids on the billing side are digit strings.
        """
        return await self._call(INVOICE_DOCUMENT, InvoiceArgs(invoice_id=invoice_id))

    async def async_export_charging_sessions(
        self,
        customer_account_number: str,
        start_date: date,
        end_date: date,
        *,
        csv: bool = False,
    ) -> bytes:
        """Export the charging sessions of a customer account in a date range.

        Returns XLSX bytes by default, CSV bytes when ``csv`` is true.
        """
        args = ExportArgs(
            can=customer_account_number,
            start_date=start_date,
            end_date=end_date,
            csv=csv,
        )
        return await self._call(CHARGING_SESSIONS_EXPORT, args)

    async def async_get_asset_brands(self) -> AssetBrandsResponse:
        """Fetch the EV catalog of vehicle and charger brands."""
        return await self._call(ASSET_BRANDS, NoArgs())

    async def async_get_communication_preferences(
        self,
        customer_account_number: str,
    ) -> CommunicationPreferencesResponse:
        """Fetch the notification communication preferences of a customer account."""
        args = CanArgs(can=customer_account_number)
        return await self._call(COMMUNICATION_PREFERENCES, args)

    async def async_get_reward_balance(
        self,
        customer_account_number: str,
    ) -> RewardBalanceDetails:
        """Fetch the open reward balance and payout threshold of a customer account."""
        return await self._call(REWARD_BALANCE, CanArgs(can=customer_account_number))

    async def async_get_reward_payouts(
        self,
        customer_account_number: str,
    ) -> RewardsPayoutsResponse:
        """Fetch the reward payout history of a customer account."""
        return await self._call(REWARD_PAYOUTS, CanArgs(can=customer_account_number))

    async def async_get_business_agreement(
        self,
        business_agreement_number: str,
    ) -> BusinessAgreementDetail:
        """Fetch the detail record of a business agreement, with its addresses."""
        return await self._call(BUSINESS_AGREEMENT_DETAIL, BanArgs(ban=business_agreement_number))

    def _raise_if_closed(self) -> None:
        if self._closed:
            raise EngieBeClientClosedError(_CLOSED_MESSAGE)

    def _ensure_session(self) -> aiohttp.ClientSession:
        self._raise_if_closed()
        if self._api is None:
            self._api = _transport.OwnedSession(aiohttp.ClientSession(), owned=True)
        return self._api.session

    def _build_headers(
        self,
        user_agent: str,
        extra: dict[str, str] | None,
        accept: str | None,
        *,
        with_auth: bool,
    ) -> dict[str, str]:
        headers = {
            "User-Agent": user_agent,
            "Accept": accept or "application/json, application/problem+json",
        }
        if with_auth:
            headers["authorization"] = self._tokens.bearer()
        if extra:
            headers.update(extra)
        return headers

    async def _call[ArgsT, ModelT](self, endpoint: Endpoint[ArgsT, ModelT], args: ArgsT) -> ModelT:
        wire = endpoint.build(args)
        if endpoint.binary:
            raw_bytes = await self._request_authenticated(
                endpoint,
                args,
                wire,
                lambda headers: _transport.request_bytes(
                    self._ensure_session(),
                    method=wire.method,
                    url=wire.url,
                    headers=headers,
                    params=wire.params,
                    timeout=self._request_timeout,
                ),
            )
            return endpoint.parse(raw_bytes, args)
        raw = await self._request_authenticated(
            endpoint,
            args,
            wire,
            lambda headers: _transport.request_json(
                self._ensure_session(),
                method=wire.method,
                url=wire.url,
                headers=headers,
                params=wire.params,
                json_body=wire.json_body,
                timeout=self._request_timeout,
                expect_body=wire.expect_body,
            ),
        )
        return endpoint.parse(raw, args)

    async def _request_authenticated[ArgsT, ModelT, ResultT](
        self,
        endpoint: Endpoint[ArgsT, ModelT],
        args: ArgsT,
        wire: WireRequest,
        perform: Callable[[dict[str, str]], Awaitable[ResultT]],
    ) -> ResultT:
        """Make an authenticated request, refreshing proactively then on 401.

        Optional-auth endpoints skip the proactive refresh and send no token
        when none is held. When their held token meets a 401 and no refresh
        token exists, they retry once with no Authorization header. Only
        errors of the request itself go through endpoint.raise_error, never
        refresh errors.
        """
        self._raise_if_closed()
        if not wire.optional_auth:
            await self._tokens.ensure_fresh()
        drop_auth = False
        retried = False
        while True:
            with_auth = not drop_auth and (
                not wire.optional_auth or self._tokens.access_token is not None
            )
            headers = self._build_headers(
                wire.user_agent, wire.extra_headers, wire.accept, with_auth=with_auth
            )
            try:
                return await perform(headers)
            except EngieBeCommunicationError as err:
                endpoint.raise_error(err, args)
            except EngieBeAuthenticationError as err:
                if retried or not with_auth:
                    raise
                if wire.optional_auth and self._tokens.refresh_token is None:
                    _LOGGER.debug("request unauthorized (401): retrying without authorization")
                    drop_auth = True
                else:
                    _LOGGER.debug("request unauthorized (401): refreshing tokens and retrying")
                    try:
                        await self.async_refresh_token()
                    except EngieBeError as refresh_err:
                        raise refresh_err from err
                retried = True
