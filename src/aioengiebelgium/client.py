"""The public EngieBeClient entry point."""

import asyncio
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
    INVOICE_COMPOSITION,
    INVOICE_CONSUMPTION_DETAILS,
    INVOICE_DETAILS,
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
    NoArgs,
    PeaksArgs,
    PeaksRangeArgs,
    PricesArgs,
    SolarArgs,
    UpdateSessionChargeSettingsArgs,
    UsageArgs,
    VehicleArgs,
    WireRequest,
)
from ._tokens import TokenLifecycle, _cancel_aimed_at_current_task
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
            session_provider=self._refresh_session,
            timeout=request_timeout,
            access_token=access_token,
            refresh_token=refresh_token,
            on_rotation=on_token_refresh,
        )
        self._closed = False
        self._session_released = False
        self._closings: set[asyncio.Task[None]] = set()
        self._flows: set[AuthFlow] = set()
        self._logins: set[asyncio.Task[AuthFlow]] = set()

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
        """Close the client, aborting an unfinished login flow and closing a session it created."""
        self._closed = True
        closing = asyncio.get_running_loop().create_task(self._shut_down())
        self._closings.add(closing)
        closing.add_done_callback(self._closings.discard)
        await asyncio.shield(closing)

    async def _shut_down(self) -> None:
        """Abort the login flows, finish token work, then close the session."""
        try:
            for login in tuple(self._logins):
                login.cancel()
            while self._flows:
                await self._flows.pop().async_abort()
            await self._tokens.aclose()
        finally:
            self._session_released = True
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
        """Run the credentials phase of the login and return an AuthFlow awaiting the MFA code."""
        self._raise_if_closed()
        auth = _transport.OwnedSession(
            auth_session if auth_session is not None else aiohttp.ClientSession(),
            owned=auth_session is None,
        )
        login = asyncio.get_running_loop().create_task(
            start_auth_flow(
                auth,
                client_id=self._client_id,
                username=username,
                password=password,
                mfa_method=mfa_method,
                token_adopter=self._tokens.adopt,
                on_finished=self._flows.discard,
                timeout=self._request_timeout,
            )
        )
        self._logins.add(login)
        try:
            flow = await login
        except asyncio.CancelledError as err:
            await auth.close_if_owned()
            if self._closed and not _cancel_aimed_at_current_task():
                raise EngieBeClientClosedError(_CLOSED_MESSAGE) from err
            raise
        except BaseException:
            await auth.close_if_owned()
            raise
        finally:
            self._logins.discard(login)
        if self._closed:
            await flow.async_abort()
            raise EngieBeClientClosedError(_CLOSED_MESSAGE)
        self._flows.add(flow)
        return flow

    async def async_refresh_token(self) -> tuple[str, str]:
        """Refresh tokens, returning after an on_token_refresh callback persisted the pair."""
        self._raise_if_closed()
        return await self._tokens.refresh()

    async def async_get_prices(
        self,
        business_agreement_number: str,
        *,
        ean: str | None = None,
    ) -> PricesResponse:
        """Fetch supplier energy prices, limited to one suffixed ``ean`` if given."""
        args = PricesArgs(ban=business_agreement_number, ean=ean)
        return await self._call(PRICES, args)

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
        """Fetch capacity tariff peaks over [start_date, end_date) with one item per month."""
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
        ean: str | None = None,
    ) -> UsageDetailsResponse:
        """Fetch usage for [start_date, end_date), limited to one suffixed ``ean`` if given."""
        args = UsageArgs(
            ban=business_agreement_number,
            start_date=start_date,
            end_date=end_date,
            granularity=granularity,
            include_simulation=include_simulation,
            ean=ean,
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
        """Fetch meter reads: the latest only, a date range, or the full history by default."""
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
        """Fetch the vehicles of a customer account with their capabilities and charge state."""
        return await self._call(ELECTRIC_VEHICLES, CanArgs(can=customer_account_number))

    async def async_get_vehicle_charge_settings(self, vehicle_id: int) -> VehicleChargeSettings:
        """Fetch the Smart Charge settings of a vehicle: departure times and battery levels."""
        return await self._call(VEHICLE_CHARGE_SETTINGS, VehicleArgs(vehicle_id=vehicle_id))

    async def async_get_latest_charging_session(self, vehicle_id: int) -> ChargingSessionDetails:
        """Fetch the latest charging session of a vehicle with its energy per interval."""
        return await self._call(LATEST_CHARGING_SESSION, VehicleArgs(vehicle_id=vehicle_id))

    async def async_get_latest_charging_session_charge_settings(
        self,
        vehicle_id: int,
    ) -> ChargingSessionChargeSettings:
        """Fetch the latest session's charge settings, including Smart departure when present."""
        args = VehicleArgs(vehicle_id=vehicle_id)
        return await self._call(LATEST_CHARGING_SESSION_CHARGE_SETTINGS, args)

    async def async_update_latest_charging_session_charge_settings(
        self,
        vehicle_id: int,
        *,
        departure_time_override: datetime | None,
        target_battery_level: int,
        direct: bool = False,
    ) -> ChargingSessionChargeSettings:
        """Set the latest session's target battery level, direct flag and Smart departure."""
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
        """Fetch one page of the charging sessions of a customer account in a date range."""
        args = ChargingSessionsArgs(
            can=customer_account_number,
            start_date=start_date,
            end_date=end_date,
            page_number=page_number,
            page_size=page_size,
        )
        return await self._call(CHARGING_SESSIONS, args)

    async def async_get_charging_session(self, session_id: int) -> ChargingSessionDetails:
        """Fetch one charging session with its energy per interval."""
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
        """Fetch EPEX day-ahead market prices for the [from_dt, to_dt) window."""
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
        """Fetch one page of the invoices of a customer account, oldest first."""
        args = InvoicesArgs(
            can=customer_account_number, page_number=page_number, page_size=page_size
        )
        return await self._call(INVOICES, args)

    async def async_get_invoice_document(self, invoice_id: str) -> bytes:
        """Download the PDF document of an invoice. Returns the raw PDF bytes."""
        return await self._call(INVOICE_DOCUMENT, InvoiceArgs(invoice_id=invoice_id))

    async def async_get_invoice_composition(
        self,
        business_agreement_number: str,
        invoice_id: str,
        division: str,
    ) -> InvoiceComposition:
        """Fetch the cost split of one division (ELECTRICITY or GAS) of a settlement invoice."""
        args = InvoiceCompositionArgs(
            ban=business_agreement_number, invoice_id=invoice_id, division=division
        )
        return await self._call(INVOICE_COMPOSITION, args)

    async def async_get_invoice_consumption_details(
        self,
        business_agreement_number: str,
        invoice_id: str,
    ) -> InvoiceConsumptionDetails:
        """Fetch the kWh and meter readings per EAN of a settlement invoice."""
        args = BanInvoiceArgs(ban=business_agreement_number, invoice_id=invoice_id)
        return await self._call(INVOICE_CONSUMPTION_DETAILS, args)

    async def async_get_invoice_details(
        self,
        business_agreement_number: str,
        invoice_id: str,
    ) -> InvoiceDetails:
        """Fetch the price table of an invoice."""
        args = BanInvoiceArgs(ban=business_agreement_number, invoice_id=invoice_id)
        return await self._call(INVOICE_DETAILS, args)

    async def async_export_charging_sessions(
        self,
        customer_account_number: str,
        start_date: date,
        end_date: date,
        *,
        csv: bool = False,
    ) -> bytes:
        """Export charging sessions in a date range as XLSX, or CSV when ``csv`` is true."""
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

    def _raise_if_request_refused(self) -> None:
        """Raise once closed, except for a running token callback until the session is released."""
        if self._session_released or not self._tokens.inside_delivery():
            self._raise_if_closed()

    def _ensure_session(self) -> aiohttp.ClientSession:
        self._raise_if_request_refused()
        if self._api is None:
            self._api = _transport.OwnedSession(aiohttp.ClientSession(), owned=True)
        return self._api.session

    def _refresh_session(self) -> aiohttp.ClientSession:
        """The session for a token refresh, which a close always refuses."""
        self._raise_if_closed()
        return self._ensure_session()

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
        """Make an authenticated request, refreshing proactively then on 401."""
        self._raise_if_request_refused()
        if not wire.optional_auth:
            await self._tokens.ensure_fresh()
        await self._tokens.wait_delivered()
        drop_auth = False
        retried = False
        while True:
            with_auth = not drop_auth and (
                not wire.optional_auth or self._tokens.access_token is not None
            )
            sent_access_token = self._tokens.access_token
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
                        await self._tokens.replace(sent_access_token)
                    except EngieBeError as refresh_err:
                        raise refresh_err from err
                retried = True
