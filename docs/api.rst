API reference
=============

Client
------

Every constructor argument after ``session`` is keyword-only.

=====================  ==========================================================
Argument               Meaning
=====================  ==========================================================
``session``            Caller-owned ``aiohttp.ClientSession``. The client closes
                       only a session it created itself.
``client_id``          OAuth client id for the Auth0 flow. Defaults to
                       ``DEFAULT_CLIENT_ID``.
``access_token``       Previously stored access token. Skips the login flow.
``refresh_token``      Previously stored refresh token. Rotated on every
                       refresh. On its own it also skips the login flow:
                       the first authenticated request refreshes the pair.
``on_token_refresh``   Async callback that receives each new
                       ``(access_token, refresh_token)`` pair. A pair
                       superseded before delivery is skipped.
                       Authenticated requests wait for the callback, so
                       keep it fast.
``request_timeout``    Per-request timeout in seconds. Defaults to ``30.0``.
=====================  ==========================================================

Debug logs show the path of each request with customer, agreement, invoice and EAN
numbers replaced by ``***``.

``async_activate_happy_hour_service`` and ``async_cancel_happy_hour_service``
change the customer's ENGIE service. They were built from the ENGIE Smart
App's API contract and have not been run against a live account. An
:class:`~aioengiebelgium.EngieBeInvalidResponseError` after activation can
still mean the activation worked, so confirm with
``async_get_happy_hour_service_status``.

``async_update_latest_charging_session_charge_settings`` also changes the
customer's ENGIE service (the departure time and target battery level of the
latest charging session). It has been run against a live account. The
``departure_time_override`` argument is required but nullable. Smart Charging
persists an explicit departure; ``None`` sends JSON ``null`` and restores the
default departure, discarding any earlier Smart override. Direct Charging
ignores the override, so ``direct=True`` requires
``departure_time_override=None`` and its responses omit the departure. A
datetime departure must be timezone-aware and at most 7 days ahead. ENGIE
answers HTTP 500 beyond that, so the client rejects a later one with
:exc:`~aioengiebelgium.EngieBeInvalidArgumentsError` before sending. The three
fields are always sent together, so read the current settings with
``async_get_latest_charging_session_charge_settings`` first to keep one of
them unchanged.

``async_get_charging_sessions`` and ``async_get_invoices`` page their
results: ``page_number`` is 0-based and the page metadata holds the total
number of sessions or invoices and pages.

``async_get_invoice_composition`` and ``async_get_invoice_consumption_details``
take an invoice id from ``async_get_invoices`` and the business agreement it
belongs to. They work for settlement invoices (``type_group``
``CONSUMPTION_BILL``). An invoice without an end date, such as a prepayment,
has no composition: the client raises
:exc:`~aioengiebelgium.EngieBeInvoiceNotSettledError`, and the consumption
details answer HTTP 500. The invoice list does not show which invoices lack
an end date. Pass both results to ``InvoiceComposition.per_kwh`` for the
average cost per offtake kWh:

.. code-block:: python

   composition = await client.async_get_invoice_composition(ban, invoice_id, "ELECTRICITY")
   consumption = await client.async_get_invoice_consumption_details(ban, invoice_id)
   per_kwh = composition.per_kwh(consumption)

Every component of an ``InvoiceComposition`` is ``None`` when the invoice does
not cover that division, and ``green`` is always ``None`` for gas. The
invoice amount differs from the sum of the components: it subtracts the
injection credit and any prepayments and can hold other lines. A correction
invoice can carry a negative ``consumption_total``, and ``per_kwh`` then
returns ``None``. It also returns ``None`` when an EAN of the division has no
``consumption_total`` or when ``skipped_entries`` is not zero, because the
average would come out too high. Gas ``consumption_total`` is in kWh, while gas meter
readings (``InvoiceMeterRegister.current_index``) are in cubic metres.

``async_get_invoice_details`` takes the same arguments and also works for
prepayments, but ENGIE answers HTTP 500 for some older ones. It returns the price table in euro incl. VAT. ``energy`` holds
the cost of each division, and ``total`` is the sum of those amounts and
``products_and_services``. Every ``amount`` already includes its
``discount``. ``amount_due`` is ``total`` minus ``prepayment``:

.. code-block:: python

   details = await client.async_get_invoice_details(ban, invoice_id)
   by_division = {e.division: e.cost.amount for e in details.energy}

``async_get_invoice_composition``, ``async_get_invoice_consumption_details``
and ``async_get_invoice_details`` raise
:exc:`~aioengiebelgium.EngieBeInvoiceNotFoundError` for an invoice that does
not exist or does not belong to the business agreement.

.. autoclass:: aioengiebelgium.EngieBeClient
   :members:
   :special-members: __init__

Authentication flow
-------------------

.. autoclass:: aioengiebelgium.AuthFlow
   :members:

Constants
---------

.. autodata:: aioengiebelgium.DEFAULT_CLIENT_ID

.. autodata:: aioengiebelgium.__version__

Models
------

A number on the wire that is not finite, such as ``NaN``, or that arrives as a
boolean is parsed as ``None``.

Response models that hold lists carry ``skipped_entries``, the number of
entries the parser dropped. The count includes entries dropped from
nested lists, such as the business agreements of an account, the registers
of a meter read or the energy sharing entries of a service point. A meter
read whose registers are all malformed is dropped
and counts once. On :class:`~aioengiebelgium.EpexPayload` the count also
includes slots dropped for a duplicate start time. A non-zero count means
the response is incomplete.

.. autoclass:: aioengiebelgium.AccountBalance
   :members:

.. autoclass:: aioengiebelgium.AccountRelation
   :members:

.. autoclass:: aioengiebelgium.ActiveTouPrice
   :members:

   The price fields are ``None`` when no price slot matches the current
   schedule slot, or when the matching slot carries no price on the wire.

.. autoclass:: aioengiebelgium.AssetBrand
   :members:

.. autoclass:: aioengiebelgium.AssetBrandsResponse
   :members:

.. autoclass:: aioengiebelgium.AutoProducer
   :members:

.. autoclass:: aioengiebelgium.BillingDetails
   :members:

.. autoclass:: aioengiebelgium.BillingOverview
   :members:

.. autoclass:: aioengiebelgium.BillingPeriodUsage
   :members:

.. autoclass:: aioengiebelgium.BudgetBillingPlan
   :members:

.. autoclass:: aioengiebelgium.BudgetBillingPlanContractPeriod
   :members:

.. autoclass:: aioengiebelgium.BudgetBillingPlanDetails
   :members:

.. autoclass:: aioengiebelgium.BudgetBillingPlanLimits
   :members:

.. autoclass:: aioengiebelgium.BudgetBillingPlanProposal
   :members:

.. autoclass:: aioengiebelgium.BudgetBillingPlanProposalFactor
   :members:

.. autoclass:: aioengiebelgium.BusinessAgreement
   :members:

.. autoclass:: aioengiebelgium.BusinessAgreementAddresses
   :members:

.. autoclass:: aioengiebelgium.BusinessAgreementDetail
   :members:

.. autoclass:: aioengiebelgium.Captar
   :members:

.. autoclass:: aioengiebelgium.ChargeSettingValue
   :members:

.. autoclass:: aioengiebelgium.ChargingSession
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionChargeSettings
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionConsumption
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionDetails
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionsPage
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionsSummary
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionsSummaryEntry
   :members:

.. autoclass:: aioengiebelgium.CommunicationCategory
   :members:

.. autoclass:: aioengiebelgium.CommunicationChannel
   :members:

.. autoclass:: aioengiebelgium.CommunicationPreferenceItem
   :members:

.. autoclass:: aioengiebelgium.CommunicationPreferences
   :members:

.. autoclass:: aioengiebelgium.CommunicationPreferencesResponse
   :members:

.. autoclass:: aioengiebelgium.ConsumptionAddress
   :members:

.. autoclass:: aioengiebelgium.ContactChannel
   :members:

.. autoclass:: aioengiebelgium.ContractInfo
   :members:

.. autoclass:: aioengiebelgium.CustomerAccount
   :members:

.. autoclass:: aioengiebelgium.CustomerAccountDetail
   :members:

.. autoclass:: aioengiebelgium.CustomerAccountRelations
   :members:

.. autoclass:: aioengiebelgium.DataAvailability
   :members:

.. autoclass:: aioengiebelgium.DepartureTimes
   :members:

.. autoclass:: aioengiebelgium.EanPrices
   :members:

   ``active_tou_price`` returns ``None`` when the direction has no switching
   schedule or no schedule slot covers ``now``. When no price period covers
   ``now``, or no price slot matches the current schedule slot, or the
   matching slot carries no price on the wire, the current price fields are
   ``None`` and ``next_transition`` still points at the next slot or period
   boundary. ``next_transition`` is set even when no price slot matches the
   next code, in which case the ``next_*`` price fields stay ``None``. When a
   price period ends or starts before the next slot boundary,
   ``next_transition`` is that boundary and the ``next_*`` price fields
   resolve from the period that starts there.

.. autoclass:: aioengiebelgium.ElectricityUsage
   :members:

.. autoclass:: aioengiebelgium.ElectricVehicle
   :members:

.. autoclass:: aioengiebelgium.ElectricVehiclesResponse
   :members:

.. autoclass:: aioengiebelgium.EnergyContract
   :members:

.. autoclass:: aioengiebelgium.EnergyContractsResponse
   :members:

.. autoclass:: aioengiebelgium.EnergyCostPair
   :members:

.. autoclass:: aioengiebelgium.EnergyScore
   :members:

.. autoclass:: aioengiebelgium.EnergyScoreActions
   :members:

.. autoclass:: aioengiebelgium.EnergyScoreCriteria
   :members:

.. autoclass:: aioengiebelgium.EnergyScoreDataAvailability
   :members:

.. autoclass:: aioengiebelgium.EnergyScoreDetails
   :members:

.. autoclass:: aioengiebelgium.EnergyScoreQuestionAnswer
   :members:

.. autoclass:: aioengiebelgium.EpexPayload
   :members:

.. autoclass:: aioengiebelgium.EpexSlot
   :members:

.. autoclass:: aioengiebelgium.EvService
   :members:

.. autoclass:: aioengiebelgium.EvServiceInfo
   :members:

.. autoclass:: aioengiebelgium.FeatureFlag
   :members:

.. autoclass:: aioengiebelgium.FinancialTransaction
   :members:

.. autoclass:: aioengiebelgium.GasUsage
   :members:

.. autoclass:: aioengiebelgium.HappyHourComparison
   :members:

.. autoclass:: aioengiebelgium.HappyHourEligibility
   :members:

.. autoclass:: aioengiebelgium.HappyHourEvent
   :members:

.. autoclass:: aioengiebelgium.HappyHourMonthData
   :members:

.. autoclass:: aioengiebelgium.HappyHourMonthReport
   :members:

.. autoclass:: aioengiebelgium.HappyHourServiceStatus
   :members:

.. autoclass:: aioengiebelgium.HappyHourWindow
   :members:

.. autoclass:: aioengiebelgium.Invoice
   :members:

.. autoclass:: aioengiebelgium.InvoiceBillingPeriod
   :members:

.. autoclass:: aioengiebelgium.InvoiceComposition
   :members:

.. autoclass:: aioengiebelgium.InvoiceCompositionComponent
   :members:

.. autoclass:: aioengiebelgium.InvoiceCompositionPerKwh
   :members:

.. autoclass:: aioengiebelgium.InvoiceConsumptionDetails
   :members:

.. autoclass:: aioengiebelgium.InvoiceConsumptionItem
   :members:

.. autoclass:: aioengiebelgium.InvoiceDeductedPrepayment
   :members:

.. autoclass:: aioengiebelgium.InvoiceDetails
   :members:

.. autoclass:: aioengiebelgium.InvoiceDetailsAmount
   :members:

.. autoclass:: aioengiebelgium.InvoiceDetailsEnergy
   :members:

.. autoclass:: aioengiebelgium.InvoiceDeviation
   :members:

.. autoclass:: aioengiebelgium.InvoiceDocument
   :members:

.. autoclass:: aioengiebelgium.InvoiceMeter
   :members:

.. autoclass:: aioengiebelgium.InvoiceMeterRegister
   :members:

.. autoclass:: aioengiebelgium.InvoiceRegisterConsumption
   :members:

.. autoclass:: aioengiebelgium.InvoicesPage
   :members:

.. autoclass:: aioengiebelgium.MeasuredDataWindow
   :members:

.. autoclass:: aioengiebelgium.MeteringConfiguration
   :members:

.. autoclass:: aioengiebelgium.MeteringDataSource
   :members:

.. autoclass:: aioengiebelgium.MeteringDataSources
   :members:

.. autoclass:: aioengiebelgium.MeteringServicePoint
   :members:

.. autoclass:: aioengiebelgium.MeteringServicePointsResponse
   :members:

.. autoclass:: aioengiebelgium.MeterRead
   :members:

.. autoclass:: aioengiebelgium.MeterReadsResponse
   :members:

.. autoclass:: aioengiebelgium.MeterRegisterRead
   :members:

.. autoclass:: aioengiebelgium.MonthlyBilledBudget
   :members:

.. autoclass:: aioengiebelgium.MonthlyPeaks
   :members:

.. autoclass:: aioengiebelgium.MonthReportHistoryEntry
   :members:

.. autoclass:: aioengiebelgium.PaymentSlice
   :members:

.. autoclass:: aioengiebelgium.Peak
   :members:

.. autoclass:: aioengiebelgium.PeaksMonthItem
   :members:

.. autoclass:: aioengiebelgium.PeaksResponse
   :members:

.. autoclass:: aioengiebelgium.PricePeriod
   :members:

.. autoclass:: aioengiebelgium.PriceSlot
   :members:

   ``time_of_use_slot_code`` is the raw wire code, for example
   ``S_TOU1_OFFTAKE_PEAK``: it is not lowercased and matches no
   ``TouSlotCode`` value.

.. autoclass:: aioengiebelgium.PricesResponse
   :members:

.. autoclass:: aioengiebelgium.PrimaryContact
   :members:

.. autoclass:: aioengiebelgium.ProductConfiguration
   :members:

.. autoclass:: aioengiebelgium.RewardBalanceDetails
   :members:

.. autoclass:: aioengiebelgium.RewardsPayoutsResponse
   :members:

.. autoclass:: aioengiebelgium.ServicePoint
   :members:

.. autoclass:: aioengiebelgium.ServicePointInstallation
   :members:

.. autoclass:: aioengiebelgium.ServicePointMarketDetails
   :members:

.. autoclass:: aioengiebelgium.SimulatedCost
   :members:

.. autoclass:: aioengiebelgium.SimulatedEnergy
   :members:

.. autoclass:: aioengiebelgium.SimulatedFlow
   :members:

.. autoclass:: aioengiebelgium.SmartChargeOutcome
   :members:

.. autoclass:: aioengiebelgium.SolarSurplusDay
   :members:

.. autoclass:: aioengiebelgium.SolarSurplusForecasts
   :members:

.. autoclass:: aioengiebelgium.SolarSurplusSlot
   :members:

.. autoclass:: aioengiebelgium.TimedPeak
   :members:

.. autoclass:: aioengiebelgium.TouCombinedDirectionSchedule
   :members:

.. autoclass:: aioengiebelgium.TouCombinedSchedule
   :members:

.. autoclass:: aioengiebelgium.TouCombinedSlot
   :members:

.. autoclass:: aioengiebelgium.TouDirectionSchedule
   :members:

.. autoclass:: aioengiebelgium.TouGridMeterSchedule
   :members:

.. autoclass:: aioengiebelgium.TouSchedule
   :members:

.. autoclass:: aioengiebelgium.TouScheduleItem
   :members:

.. autoclass:: aioengiebelgium.TouSchedulesResponse
   :members:

.. autoclass:: aioengiebelgium.TouSlot
   :members:

.. autoclass:: aioengiebelgium.UsageDetailsResponse
   :members:

.. autoclass:: aioengiebelgium.UsageDirectionBreakdown
   :members:

.. autoclass:: aioengiebelgium.UsageElectricityBreakdown
   :members:

.. autoclass:: aioengiebelgium.UsageItem
   :members:

.. autoclass:: aioengiebelgium.UsageTouCrossPart
   :members:

.. autoclass:: aioengiebelgium.UsageTouPart
   :members:

.. autoclass:: aioengiebelgium.UserInvitationsResponse
   :members:

.. autoclass:: aioengiebelgium.VehicleCapabilities
   :members:

.. autoclass:: aioengiebelgium.VehicleChargeSettings
   :members:

.. autoclass:: aioengiebelgium.VehicleChargeState
   :members:

Rule evaluation
---------------

Pure predicates and transition functions for the cost, happy-hour and
solar-surplus rules of a consumer such as the ``engie_be`` Home Assistant
integration. The EPEX, happy-hour and solar transition functions compare
``previous`` at ``previous_now`` with ``current`` at ``now``. Pass the previous
successful fetch and the time of that check. The same fetch can be both
``previous`` and ``current``, so a slot or window that starts as time passes
fires once. A window that both starts and ends between two checks does not
fire, so check more often than the shortest window you care about. When the
two checks fall in happy hours or price blocks that do not overlap, the end of
the first and the start of the second both fire. Overlapping ones fire nothing.
Neither do back-to-back happy hours, which count as one. Solar surplus windows have no fixed
start and end, so two checks that both meet the criterion fire nothing.

``previous=None`` means no baseline yet and never fires. ``previous_now`` may
be ``None`` only in that case. A missing ``previous_now``, or one later than
``now``, raises :exc:`~aioengiebelgium.EngieBeInvalidArgumentsError`. After a
failed or partial fetch, keep the previous baseline and its time, or pass
``None`` for both. The supplier price functions compare two ``ActiveTouPrice``
values and take no times.

Threshold crossings keep equality on the old side, so a value exactly at
the threshold never fires. A ``threshold_eur_per_kwh`` must be positive: the
predicates and transitions reject a non-positive one with
:exc:`~aioengiebelgium.EngieBeInvalidArgumentsError`. Blocks are contiguous
runs of payload slots:
each slot's end equals the next slot's start and runs break at data gaps.
Ties between equally cheap or dear blocks resolve to the earliest block.
Unknown data (a missing covering slot, price, forecast value or level)
never fires, and ``no_data`` is not a valid criterion level. The exception is
``supplier_price_transitions``: a change of time-of-use slot fires even when
the price of a slot is unknown. The ``kind``
values of the transition records are the snake_case keys the future Home
Assistant triggers will register.

Records
~~~~~~~

.. autoclass:: aioengiebelgium.EpexBlock
   :members:

.. autoclass:: aioengiebelgium.EpexTransition
   :members:

.. autoclass:: aioengiebelgium.HappyHourTransition
   :members:

.. autoclass:: aioengiebelgium.SolarSurplusTransition
   :members:

.. autoclass:: aioengiebelgium.SupplierPriceTransition
   :members:

Kinds
~~~~~

.. autoclass:: aioengiebelgium.EpexTransitionKind
   :members:

.. autoclass:: aioengiebelgium.HappyHourTransitionKind
   :members:

.. autoclass:: aioengiebelgium.SolarSurplusTransitionKind
   :members:

.. autoclass:: aioengiebelgium.SupplierPriceTransitionKind
   :members:

Predicates
~~~~~~~~~~

.. autofunction:: aioengiebelgium.epex_price_below

.. autofunction:: aioengiebelgium.epex_price_above

.. autofunction:: aioengiebelgium.epex_block

.. autofunction:: aioengiebelgium.epex_in_block

.. autofunction:: aioengiebelgium.supplier_price_below

.. autofunction:: aioengiebelgium.supplier_price_above

.. autofunction:: aioengiebelgium.solar_surplus_available

.. autofunction:: aioengiebelgium.solar_surplus_level_at_least

.. autofunction:: aioengiebelgium.solar_surplus_value_at_least

Transitions
~~~~~~~~~~~

.. autofunction:: aioengiebelgium.happy_hour_transitions

.. autofunction:: aioengiebelgium.epex_threshold_transitions

.. autofunction:: aioengiebelgium.epex_slot_transitions

.. autofunction:: aioengiebelgium.epex_block_transitions

.. autofunction:: aioengiebelgium.supplier_price_transitions

.. autofunction:: aioengiebelgium.supplier_price_threshold_transitions

.. autofunction:: aioengiebelgium.solar_surplus_level_transitions

.. autofunction:: aioengiebelgium.solar_surplus_value_transitions

.. autofunction:: aioengiebelgium.solar_surplus_window_transitions

Enums
-----

.. autoclass:: aioengiebelgium.ChargeSettingMode
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionSource
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionStatus
   :members:

.. autoclass:: aioengiebelgium.ChargingSessionType
   :members:

.. autoclass:: aioengiebelgium.EpexGranularity
   :members:

.. autoclass:: aioengiebelgium.FeatureFlagKey
   :members:

.. autoclass:: aioengiebelgium.MfaMethod
   :members:

.. autoclass:: aioengiebelgium.SmartChargeOutcomeState
   :members:

.. autoclass:: aioengiebelgium.SolarInferenceKey
   :members:

.. autoclass:: aioengiebelgium.SolarSurplusLevel
   :members:

.. autoclass:: aioengiebelgium.TouSlotCode
   :members:

.. autoclass:: aioengiebelgium.UsageGranularity
   :members:

.. autoclass:: aioengiebelgium.VehicleChargeStatus
   :members:

.. autoclass:: aioengiebelgium.VehiclePolicyState
   :members:

Exceptions
----------

Client errors derive from :class:`~aioengiebelgium.EngieBeError`. Catch a
subclass before its parent. Invalid arguments raise
:class:`~aioengiebelgium.EngieBeInvalidArgumentsError` before any request is
sent. It derives from both EngieBeError and ValueError, so either family
catches it:

- A business agreement or customer account number that is not all digits.
  Spaces are removed before the check.
- An EAN that is not digits with an optional ``_ID<n>`` suffix. A solar
  surplus delivery point id must carry the suffix. The ``ean`` filter of
  ``async_get_prices`` and ``async_get_usage_details`` must be 18 digits with
  an ``_ID<n>`` suffix.
- A month outside 1-12, a year outside 2000-2100 or a ``day`` outside the
  requested month.
- A ``start_date`` after the ``end_date``, an EPEX datetime without a
  timezone, or a ``from_dt`` after ``to_dt``.
- A ``vehicle_id`` or ``session_id`` that is not a positive integer.
- A ``departure_time_override`` other than ``None`` that is naive, further
  than 7 days ahead, or combined with ``direct=True``; a
  ``target_battery_level`` outside 0-100; or a ``direct`` that is not a bool.
- A negative ``page_number`` or a ``page_size`` below 1.
- An invoice id that is not all digits, or a ``division`` other than
  ``"ELECTRICITY"`` or ``"GAS"``.
- For ``InvoiceComposition.per_kwh``: consumption details of another invoice.
- For ``async_get_meter_reads``: only one of the two dates, or
  ``latest=True`` combined with a date range.

.. autoclass:: aioengiebelgium.EngieBeAuthenticationError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeCaptchaRequiredError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeAuthFlowError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeClientClosedError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeCommunicationError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeEpexNotPublishedError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeInvalidArgumentsError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeInvalidResponseError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeInvoiceNotFoundError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeInvoiceNotSettledError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeMfaError
   :members:
   :show-inheritance:

.. autoclass:: aioengiebelgium.EngieBeTimeoutError
   :members:
   :show-inheritance:

Helpers
-------

.. autofunction:: aioengiebelgium.bare_ean

.. autofunction:: aioengiebelgium.canonicalise_slot_code

.. autofunction:: aioengiebelgium.ean_with_delivery_point_suffix
