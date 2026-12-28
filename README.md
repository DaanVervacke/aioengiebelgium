# aioengiebelgium

[![Check](https://github.com/DaanVervacke/aioengiebelgium/actions/workflows/check.yml/badge.svg)](https://github.com/DaanVervacke/aioengiebelgium/actions/workflows/check.yml)
[![PyPI version](https://img.shields.io/pypi/v/aioengiebelgium.svg)](https://pypi.org/project/aioengiebelgium/)
[![Python versions](https://img.shields.io/pypi/pyversions/aioengiebelgium.svg)](https://pypi.org/project/aioengiebelgium/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Async Python client for the ENGIE Belgium consumer API. Requires Python >= 3.14.

> Unofficial and reverse-engineered: not endorsed by ENGIE, and it may break
> without notice whenever ENGIE changes their API.

## Install

```bash
uv add aioengiebelgium
```

## Documentation

The documentation is hosted at
[aioengiebelgium.readthedocs.io](https://aioengiebelgium.readthedocs.io/).

## Usage

`tokens.json` in the example below is demo storage only. Restrict the file's
permissions or use your application's secure storage for the token pair.

```python
import asyncio
import json
from pathlib import Path

from aioengiebelgium import EngieBeClient, MfaMethod

_TOKEN_FILE = Path("tokens.json")


async def persist_tokens(access_token: str, refresh_token: str) -> None:
    # Save the token pair for the next refresh.
    payload = json.dumps({"access": access_token, "refresh": refresh_token})
    await asyncio.to_thread(_TOKEN_FILE.write_text, payload)


async def first_login() -> None:
    # First run: log in with MFA. on_token_refresh saves the tokens.
    async with EngieBeClient(on_token_refresh=persist_tokens) as client:
        async with await client.async_start_authentication(
            "user@example.com",
            "password",
            mfa_method=MfaMethod.SMS,
        ) as flow:
            # Once you receive your MFA code, then:
            await flow.async_submit_mfa("123456")

        relations = await client.async_get_customer_account_relations()
        for relation in relations.accounts:
            for agreement in relation.customer_account.business_agreements:
                print(agreement.business_agreement_number)


async def next_run() -> None:
    # Later runs: reuse the saved tokens and skip the login entirely.
    raw = await asyncio.to_thread(_TOKEN_FILE.read_text)
    tokens = json.loads(raw)

    async with EngieBeClient(
        access_token=tokens["access"],
        refresh_token=tokens["refresh"],
        on_token_refresh=persist_tokens,
    ) as client:
        # A business agreement number printed by first_login().
        contracts = await client.async_get_energy_contracts("1234567890")
        print(contracts)


if _TOKEN_FILE.exists():
    asyncio.run(next_run())
else:
    asyncio.run(first_login())
```

## Token rotation

ENGIE rotates the refresh token on every refresh call, and the previous refresh
token becomes invalid immediately. If you pass an `on_token_refresh` callback, it
receives the new `(access_token, refresh_token)` pair whenever the tokens change:
after a completed login, a manual refresh, an automatic refresh before expiry, or
a refresh triggered by a 401. You must persist that pair durably. If you keep
using the old refresh token after a rotation, the next refresh fails and the user
has to log in again.

The client logs an exception raised by `on_token_refresh` and continues. It does
not re-raise it, so handle and report storage failures inside the callback. The
callback may call the client itself. Every other authenticated request waits while
the callback runs, so keep it fast and never blocking, and do not let it wait for a
lock or task that is itself waiting on a client request. Cancelling a call does not
stop its refresh: the new pair still reaches the callback.

## EPEX prices

The EPEX day-ahead endpoint rejects a call without a valid access token
with a 401. A tokenless client sends no Authorization header and surfaces
that 401 as `EngieBeAuthenticationError`, so load the stored token pair
first. The example reuses `tokens.json` from the usage section above.

```python
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aioengiebelgium import EngieBeClient

_TOKEN_FILE = Path("tokens.json")


async def persist_tokens(access_token: str, refresh_token: str) -> None:
    payload = json.dumps({"access": access_token, "refresh": refresh_token})
    await asyncio.to_thread(_TOKEN_FILE.write_text, payload)


async def main() -> None:
    raw = await asyncio.to_thread(_TOKEN_FILE.read_text)
    tokens = json.loads(raw)
    async with EngieBeClient(
        access_token=tokens["access"],
        refresh_token=tokens["refresh"],
        on_token_refresh=persist_tokens,
    ) as client:
        now = datetime.now(UTC)
        prices = await client.async_get_epex_prices(now, now + timedelta(days=1))
        print(prices)


asyncio.run(main())
```

## Rule evaluation

The library carries the rule semantics of purpose-specific triggers and
conditions, so a consumer such as the `engie_be` Home Assistant integration
only wires the typed results into Home Assistant. The pure functions live in
the [Rule evaluation](https://aioengiebelgium.readthedocs.io/en/latest/api.html)
section of the API reference: predicates answer whether a cost, happy-hour
or solar-surplus rule holds for a fetch right now, and transition functions
report what changed between two fetches.

Store the previous successful fetch and the time you checked it, and pass them
as `previous` and `previous_now`. Check again as time passes, even when the data
is the same: a price slot or happy hour that starts between two checks then
fires once. A window that both starts and ends between two checks does not fire.
A jump from one happy hour or price block to a later one fires both the end and the
start. Back-to-back happy hours count as one, so the change between them does not
fire.
A `None` baseline never fires. After a failed or partial fetch, keep the
previous baseline and its time. The supplier price functions compare two
`ActiveTouPrice` values and take no times.

## API reference

### Constructor

`EngieBeClient(session=None, *, ...)`. Every argument after `session` is
keyword-only.

| Argument | Type | Default | Notes |
| --- | --- | --- | --- |
| `session` | `aiohttp.ClientSession \| None` | `None` | Caller-owned session. The client closes only a session it created itself. |
| `client_id` | `str` | `DEFAULT_CLIENT_ID` | OAuth client id used for the Auth0 flow. |
| `access_token` | `str \| None` | `None` | Previously stored access token. Skips the login flow. |
| `refresh_token` | `str \| None` | `None` | Previously stored refresh token. Rotated on every refresh. On its own it also skips the login flow: the first authenticated request refreshes the pair. EPEX calls do not. |
| `on_token_refresh` | `Callable[[str, str], Awaitable[None]] \| None` | `None` | Async callback receiving the new `(access_token, refresh_token)` pair after each rotation. A pair superseded before delivery is skipped. Authenticated requests wait for the callback, so keep it fast. |
| `request_timeout` | `float` | `30.0` | Per-request timeout in seconds. |

Close the client with `await client.close()`, or use it as `async with
EngieBeClient(...) as client:`. The session is closed only if the client created
it. A close aborts any login the client started that has not finished. A code
submission already running on your own `auth_session` still finishes, but its tokens
are discarded. The close waits for a refresh or an `on_token_refresh` delivery in
flight and delivers a rotation recorded just before the close. The callback can still
make requests until it returns, unless it closed the client itself. Cancelling
`close()` does not stop the
shutdown. Token work started after the close raises `EngieBeClientClosedError`.

### Token state

| Member | Returns | Notes |
| --- | --- | --- |
| `access_token` | `str \| None` | Current access token, or `None` when unauthenticated. |
| `refresh_token` | `str \| None` | Current refresh token, or `None` when unauthenticated. |
| `access_token_expiry` | `datetime \| None` | Expiry from the access token's JWT `exp` claim, or `None` when unknown. |
| `subject` | `str \| None` | JWT `sub` claim of the access token, the stable account identifier. |
| `is_access_token_expired(now)` | `bool` | `True` when the expiry is known and `now` is at or past it. `now` must be timezone-aware, otherwise `EngieBeInvalidArgumentsError` is raised. |

### Authentication

| Method | Returns | Notes |
| --- | --- | --- |
| `async_start_authentication(username, password, mfa_method=MfaMethod.SMS, *, auth_session=None)` | `AuthFlow` | Runs the credentials phase of the login and returns an `AuthFlow` awaiting the MFA code. The login never uses the `session` of the constructor, because it needs its own cookies. It opens a session for each login, or uses `auth_session`, which you close yourself. |
| `AuthFlow.async_submit_mfa(code)` | `tuple[str, str]` | Submits the MFA code, finishes the login and returns `(access_token, refresh_token)`. After an `EngieBeMfaError` the flow stays open, so you can submit a new code. A submit after the flow finished, including after `async_abort()` or a client close, raises `EngieBeAuthenticationError`. |
| `AuthFlow.async_abort()` | `None` | Abandons the flow and closes the login session if the flow created it. |
| `async with flow:` | `AuthFlow` | Calls `async_abort()` when the block exits, so an unfinished flow never leaves its login session open. |
| `async_refresh_token()` | `tuple[str, str]` | Refreshes the tokens and returns `(new_access_token, new_refresh_token)`. |

Persist every rotated pair via `on_token_refresh`. See [Token rotation](#token-rotation).

### Data getters

Response models that hold lists carry `skipped_entries`, the number of
entries the parser dropped. The count includes entries dropped from nested
lists, such as the business agreements of an account, the registers of a
meter read or the energy sharing entries of a service point. A meter read
whose registers are all malformed is dropped and counts once. On `EpexPayload` the count also includes slots dropped for a
duplicate start time. A non-zero count means the response is incomplete.

| Getter | Returns | Description |
| --- | --- | --- |
| `async_get_prices(business_agreement_number, *, ean=None)` | `PricesResponse` | Supplier energy prices for a business agreement, one `EanPrices` per EAN. Pass `ean` as the 18-digit EAN with its `_ID<n>` suffix, as in `EnergyContract.service_point_number`, to get that EAN only. Any other shape, such as a bare EAN, raises `EngieBeInvalidArgumentsError`. ENGIE answers HTTP 500 for an EAN that is not on the business agreement. |
| `async_get_energy_contracts(business_agreement_number, *, include_inactive=False)` | `EnergyContractsResponse` | Energy contracts for a business agreement. |
| `async_get_service_point(ean)` | `ServicePoint` | Service point details. Accepts a bare EAN or one with its delivery-point suffix (e.g. `_ID1`). |
| `async_get_customer_account_relations()` | `CustomerAccountRelations` | Customer account relations for the authenticated user. |
| `async_get_monthly_peaks(business_agreement_number, year, month, *, day=None)` | `MonthlyPeaks` | Capacity tariff peaks for a given month, with the peak of the month and the earlier, lower peak of the same month that it replaced. Pass `day` to get only that day's daily peak. |
| `async_get_peaks(business_agreement_number, ean, start_date, end_date, *, include_daily_peaks=True, include_captar=False)` | `PeaksResponse` | Capacity tariff peaks over a date range, one `PeaksMonthItem` per calendar month intersecting it. `end_date` is exclusive (the half-open range `[start_date, end_date)`). For a start equal to the end the server has answered with both an empty response and a month item with empty daily peaks, so do not rely on either shape. Daily peaks are limited to the range, while `peak_of_the_month`, `previous_peak_of_the_month` and `captar` always cover the whole month. Pass `include_captar=True` for the running capacity-tariff average that the tariff is billed on. The server omits it before the capacity-tariff period and in its first month and has omitted it sporadically on other months, so treat `None` as no data. |
| `async_get_happy_hour_event(business_agreement_number)` | `HappyHourEvent` | Today's and tomorrow's happy hour windows. |
| `async_get_happy_hour_month_report(business_agreement_number, year, month)` | `HappyHourMonthReport` | The happy hour month report with its electricity and gas usage, cost breakdowns and the month total. |
| `async_get_usage_details(business_agreement_number, start_date, end_date, granularity=UsageGranularity.HOURLY, *, include_simulation=False, ean=None)` | `UsageDetailsResponse` | Energy usage and costs for a date range, per hour, day, month or year. `end_date` is exclusive, so a start equal to the end returns no items. Gas energy (kWh) and cost come back next to electricity when the business agreement has a gas contract. Pass `ean` as the 18-digit EAN with its `_ID<n>` suffix to get one meter only. Any other shape, such as a bare EAN, raises `EngieBeInvalidArgumentsError`. A gas EAN leaves `electricity`, `energy` and `costs` at `None`, and an electricity EAN leaves `gas` at `None`. `gas_and_electricity_cost` then holds that meter's cost only. Without `include_simulation=True`, ENGIE only covers the active contract, so a range in an earlier contract comes back empty. |
| `async_get_solar_surplus_forecasts(business_agreement_number, delivery_point_id)` | `SolarSurplusForecasts` | Solar surplus forecasts for a delivery point, given as the EAN with its `_ID<n>` suffix. Raises `EngieBeInvalidArgumentsError` for any other shape. |
| `async_get_feature_flag(business_agreement_number, flag)` | `FeatureFlag` | Query a boolean feature flag for a business agreement. |
| `async_get_tou_schedules(business_agreement_number)` | `TouSchedulesResponse` | Time-of-use tariff schedules. |
| `async_get_account_balance(business_agreement_number)` | `AccountBalance` | The billing account balance. |
| `async_get_service_points(business_agreement_number)` | `MeteringServicePointsResponse` | Service points of a business agreement, with their metering data sources (P1, P4, billing, meter reads, IMV) and how far back measured data reaches. |
| `async_get_meter_reads(business_agreement_number, *, latest=False, start_date=None, end_date=None)` | `MeterReadsResponse` | Meter register indexes. Pass `latest=True` for the most recent read, a date range for the reads in it, or nothing for the full history. Pass both dates or neither, and do not combine `latest=True` with a date range. Items come back sorted by read date, then EAN, origin and division. |
| `async_get_monthly_billed_budget(business_agreement_number)` | `MonthlyBilledBudget` | Costs so far, expected costs and the monthly payment status of the current billed budget period. ENGIE answers HTTP 500 for a contract without a monthly billed budget. |
| `async_get_billing_period_usage(business_agreement_number)` | `BillingPeriodUsage` | Cost used so far in the current billing period, the expected yearly invoice and their ratio. When ENGIE cannot compute the cost, only `used_amount_failure_reason` is set (for example `MISSING_DATA`). |
| `async_get_budget_billing_plan_details(business_agreement_number)` | `BudgetBillingPlanDetails` | The budget billing plan of the current billing period: amounts, payment slices, the amounts it can be set to, ENGIE's proposed new amount and the same details per energy contract. A business agreement without an adjustable plan returns only the flags. |
| `async_get_happy_hour_eligibility(business_agreement_number)` | `HappyHourEligibility` | Whether the business agreement can activate the happy hour service, with ENGIE's reason codes when it cannot. |
| `async_get_happy_hour_service_status(business_agreement_number)` | `HappyHourServiceStatus` | The happy hour service status (for example `ACTIVE` or `NOT_ACTIVATED`) and when it last changed. |
| `async_get_energy_score(business_agreement_number, year, month)` | `EnergyScore` | The app's energy score grade (A to E) for a month, the criteria behind it and the actions the app suggests. Some criteria track app use (monthly graph viewed, monthly question answered). A criterion that does not count for the contract is `None`. |
| `async_get_smart_charge_services(customer_account_number)` | `EvServiceInfo` | Whether the customer account is onboarded for Smart Charge and the status of its `SMART_CHARGE` service. The customer account number comes from `CustomerAccount.customer_account_number`. |
| `async_get_electric_vehicles(customer_account_number)` | `ElectricVehiclesResponse` | The vehicles of a customer account, with what ENGIE can read or control on each and the last charge state (battery level, range, plug status, charge power). Inactive vehicles are included. Check `active` on each vehicle. |
| `async_get_vehicle_charge_settings(vehicle_id)` | `VehicleChargeSettings` | The Smart Charge settings of a vehicle: departure time per weekday, target battery level, battery reserve and whether smart and solar charging are on. `vehicle_id` is `ElectricVehicle.id`. |
| `async_get_latest_charging_session(vehicle_id)` | `ChargingSessionDetails` | The latest charging session of a vehicle with the energy charged per interval. A session with status `unknown` can lack a start, an end and an end battery level. |
| `async_get_latest_charging_session_charge_settings(vehicle_id)` | `ChargingSessionChargeSettings` | The target battery level, the departure time override and the direct-charging flag of the latest charging session. |
| `async_get_charging_sessions(customer_account_number, start_date, end_date, *, page_number=0, page_size=20)` | `ChargingSessionsPage` | One page of the charging sessions in a date range, newest first, with the total number of sessions and pages. `page_number` is 0-based. |
| `async_get_charging_session(session_id)` | `ChargingSessionDetails` | One charging session with the energy charged per interval. Smart Charge sessions also carry whether they reached their target. |
| `async_get_charging_sessions_summary(customer_account_number, start_date, end_date)` | `ChargingSessionsSummary` | Charging totals per calendar month: session count, energy of `smart_charging` sessions and of `public` sessions, cost and reward. |
| `async_get_epex_prices(from_dt, to_dt, *, granularity=EpexGranularity.HOURLY)` | `EpexPayload` | EPEX day-ahead market prices. The endpoint rejects a tokenless call with a 401, so pass stored tokens. |
| `async_get_customer_account(customer_account_number)` | `CustomerAccountDetail` | Profile and contact details of a customer account. The customer account number comes from `CustomerAccount.customer_account_number`. |
| `async_get_user_invitations()` | `UserInvitationsResponse` | User invitations of the authenticated user. |
| `async_get_customer_account_user_invitations(customer_account_number)` | `UserInvitationsResponse` | User invitations scoped to one customer account. |
| `async_get_invoices(customer_account_number, *, page_number=0, page_size=20)` | `InvoicesPage` | One page of the invoices of a customer account, oldest first, with amounts, status, documents, billing periods and payment references. `page_number` is 0-based. |
| `async_get_invoice_document(invoice_id)` | `bytes` | The PDF document of an invoice as raw bytes. `invoice_id` is `Invoice.invoice_id`. |
| `async_get_invoice_composition(business_agreement_number, invoice_id, division)` | `InvoiceComposition` | The energy, green, grid and tax amounts of one division (`"ELECTRICITY"` or `"GAS"`) of a settlement invoice. Energy, green and grid are excl. VAT and tax holds the levies plus the VAT. The injection credit is left out. Raises `EngieBeInvoiceNotSettledError` for an invoice without an end date, such as a prepayment, and `EngieBeInvoiceNotFoundError` for an invoice that does not exist or belongs to another business agreement. |
| `async_get_invoice_consumption_details(business_agreement_number, invoice_id)` | `InvoiceConsumptionDetails` | The offtake kWh, period and meter readings per EAN of a settlement invoice. Injection is not subtracted from the kWh. Gas is in kWh too, but gas meter readings are in cubic metres. `InvoiceComposition.per_kwh(details)` divides the composition by these kWh for the average cost per kWh, fixed fees included, and returns `None` when a kWh total is missing. Raises `EngieBeInvoiceNotFoundError` like the composition. |
| `async_get_invoice_details(business_agreement_number, invoice_id)` | `InvoiceDetails` | The price table of an invoice in euro incl. VAT: the cost per division, products and services, prepayment, total and amount due, with the prepayments it deducted. Works for prepayments too, but ENGIE answers HTTP 500 for some older ones. Every amount already includes its discount. Raises `EngieBeInvoiceNotFoundError` like the composition. |
| `async_export_charging_sessions(customer_account_number, start_date, end_date, *, csv=False)` | `bytes` | Charging sessions in a date range as a file: XLSX bytes by default, CSV bytes with `csv=True`. |
| `async_get_asset_brands()` | `AssetBrandsResponse` | The EV catalog of vehicle and charger brands with their connectivity. |
| `async_get_communication_preferences(customer_account_number)` | `CommunicationPreferencesResponse` | Notification communication preferences as a tree of categories, items and channels. |
| `async_get_reward_balance(customer_account_number)` | `RewardBalanceDetails` | The open reward balance and the payout threshold. |
| `async_get_reward_payouts(customer_account_number)` | `RewardsPayoutsResponse` | The reward payout history of a customer account. |
| `async_get_business_agreement(business_agreement_number)` | `BusinessAgreementDetail` | The detail record of a business agreement: status, protected-customer flag and address block. |

### Service actions

These calls change the customer's ENGIE service. They were built from the ENGIE Smart App's API contract and have not been run against a live account.

| Method | Returns | Description |
| --- | --- | --- |
| `async_activate_happy_hour_service(business_agreement_number)` | `HappyHourServiceStatus` | Activates the happy hour service and returns its new status. Check `async_get_happy_hour_eligibility` first. An `EngieBeInvalidResponseError` after activation can still mean the activation worked, so confirm with `async_get_happy_hour_service_status`. |
| `async_cancel_happy_hour_service(business_agreement_number)` | `None` | Cancels the happy hour service. ENGIE returns no body. |
| `async_update_latest_charging_session_charge_settings(vehicle_id, *, departure_time_override, target_battery_level, direct=False)` | `ChargingSessionChargeSettings` | Set the target battery level, direct-charging flag and Smart departure override of the latest charging session. The required `departure_time_override` accepts a datetime or `None`. Smart Charging persists an explicit departure; `departure_time_override=None` sends JSON `null` and restores the default, discarding any earlier Smart override. Direct Charging ignores the override, so `direct=True` requires `departure_time_override=None` and responses omit it. A datetime departure must be timezone-aware and at most 7 days ahead (ENGIE answers HTTP 500 beyond that). The three fields are always sent together. |

### Exceptions

Client errors derive from `EngieBeError`, which carries an optional HTTP
`status`:

| Exception | Parent | Meaning |
| --- | --- | --- |
| `EngieBeError` | `Exception` | Base exception for all client errors. |
| `EngieBeClientClosedError` | `EngieBeError` | The client was used after `close()`. |
| `EngieBeCommunicationError` | `EngieBeError` | Communication errors: network failure, non-auth HTTP >= 400. |
| `EngieBeAuthFlowError` | `EngieBeCommunicationError` | The auth machinery could not follow the responses the server returned: an unrecognized page, a missing authorize or challenge state, a resume that did not reach the callback, an OAuth state mismatch, a callback without an authorization code, or a token response without both tokens. Server-side or transient, so retry the flow and only ask for credentials again when the error names them. |
| `EngieBeTimeoutError` | `EngieBeCommunicationError` | The request timed out. Retrying a getter is safe. After a service action, check the service status before you retry. |
| `EngieBeEpexNotPublishedError` | `EngieBeCommunicationError` | EPEX day-ahead prices are not yet published for the requested window (HTTP 404). |
| `EngieBeInvoiceNotSettledError` | `EngieBeCommunicationError` | The invoice has no end date, so it has no composition (HTTP 400). Prepayments are like this, and so is an occasional periodic invoice. |
| `EngieBeInvoiceNotFoundError` | `EngieBeCommunicationError` | The invoice does not exist or belongs to another business agreement (HTTP 404). |
| `EngieBeInvalidResponseError` | `EngieBeError` | A response below HTTP 400 that the client cannot use: a body that is not the expected JSON object, or a status outside 2xx, such as a redirect, from a call that expects a file or no body. |
| `EngieBeAuthenticationError` | `EngieBeError` | Authentication errors: bad credentials, no token held, an expired or rejected token, an ambiguous login response, or an MFA submit after the flow finished. |
| `EngieBeMfaError` | `EngieBeAuthenticationError` | MFA-related errors, such as an invalid code. |
| `EngieBeCaptchaRequiredError` | `EngieBeAuthenticationError` | A page in the login flow requested a captcha, which the client cannot solve. The IP address is likely flagged, so retry from another network. |

Catch a subclass before its parent. Invalid arguments raise
`EngieBeInvalidArgumentsError` before any request is sent:

- A business agreement or customer account number that is not all digits.
  Spaces are removed before the check.
- An EAN that is not digits with an optional `_ID<n>` suffix. A solar surplus
  delivery point id must carry the suffix. The `ean` filter of
  `async_get_prices` and `async_get_usage_details` must be 18 digits with an
  `_ID<n>` suffix.
- A month outside 1-12, a year outside 2000-2100 or a `day` outside the
  requested month.
- A `start_date` after the `end_date`, an EPEX datetime without a timezone,
  or a `from_dt` after `to_dt`.
- A `vehicle_id` or `session_id` that is not a positive integer.
- A `target_battery_level` that is not an integer from 0 to 100, a
  `direct` that is not a bool, or a `departure_time_override` that has no
  timezone, is more than 7 days ahead or is combined with `direct=True`.
- A negative `page_number` or a `page_size` below 1.
- An invoice id that is not all digits, or a `division` other than
  `"ELECTRICITY"` or `"GAS"`.
- For `InvoiceComposition.per_kwh`: consumption details of another invoice.
- For `async_get_meter_reads`: only one of the two dates, or `latest=True`
  combined with a date range.

EPEX day-ahead prices are published in the afternoon for the following day.
Requesting a window whose prices have not been published yet raises
`EngieBeEpexNotPublishedError`. Retry later.

### Enums and helpers

| Name | Values | Used by |
| --- | --- | --- |
| `MfaMethod` | `SMS`, `EMAIL` | `async_start_authentication` |
| `UsageGranularity` | `HOURLY`, `DAILY`, `MONTHLY`, `YEARLY` | `async_get_usage_details` |
| `EpexGranularity` | `HOURLY`, `QUARTER_HOURLY` | `async_get_epex_prices` |
| `FeatureFlagKey` | `HAPPY_HOURS_SERVICE_ENABLED`, `SOLAR_SURPLUS_SHOWN_DASHBOARD`, `TOU_IS_ACTIVE` | `async_get_feature_flag` |

The other exported enums (`TouSlotCode`, `SolarSurplusLevel`,
`SolarInferenceKey`, `VehicleChargeStatus`, `VehiclePolicyState`,
`ChargingSessionType`, `ChargingSessionStatus`, `ChargingSessionSource`,
`SmartChargeOutcomeState`, `ChargeSettingMode`) list the known values of model
fields. `TouSlotCode` covers the time-of-use schedules. Prices and usage
details keep the raw uppercase slot codes.

`bare_ean(ean)` strips the delivery-point suffix (`_ID1`) from an EAN.
`ean_with_delivery_point_suffix(ean)` appends it.
`canonicalise_slot_code(raw)` maps a raw time-of-use slot code to its
lowercase form, dropping any `OFFTAKE_`/`INJECTION_` prefix and mapping the
`HIGH_LOAD_HOURS`, `LOW_LOAD_HOURS` and `EN` aliases. `__version__` holds the
installed package version.

## Development

This project uses [uv](https://docs.astral.sh/uv/) and targets Python 3.14+.

```bash
uv sync
uv run python -m scripts.check
```

## License

MIT, see [LICENSE](LICENSE).
