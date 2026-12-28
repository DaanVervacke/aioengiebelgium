# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Before 1.0, breaking changes ship as minor bumps.

## [0.19.1] - 2026-12-28

### Maintenance

- Bump types-pyyaml
- Bump the dev-dependencies group with 3 updates
- Bump release-drafter/release-drafter

## [0.19.0] - 2026-12-28

### Bug Fixes

- Keep every rotated token pair when a call or a close is cancelled
- Hold requests until the newest token pair is saved
- Let a token callback use the client during a close and with eager tasks
- Refuse a token refresh from a callback once a close has begun
- Stop a login on close and report a captcha served with an error status
- Raise library errors for unreadable pages and redirected files
- Fire transitions when time passes over unchanged data
- Report both edges between two windows and order checks across clock changes
- Treat back-to-back happy hours as one
- Return no average or price for incomplete or unusable numbers

### Documentation

- Document the ean filters and the drafts contract filter
- State the 18-digit rule for the ean filters
- Document the invoice composition and consumption details
- Document the invoice details and the invoice not found error
- List the invoice details and the not found error
- Save the rotated tokens in the EPEX examples
- State how requests and a close wait for the token callback
- State that a token callback can make requests during a close
- State when a token callback can no longer make requests
- State the SMS an email login sends and the passkey outcome
- Describe the redirect error and the masked debug logs
- List invoice numbers among the masked log values
- Describe previous_now and how often to check
- Describe a jump between two windows
- Describe overlapping and back-to-back windows
- Describe how unusable numbers are parsed
- Note the HTTP 500 for some older prepayments
- Correct the login session, simulation and invoice notes
- Leave the prepayment note to the API reference
- Match the pull request template to the fixture rules

### Features

- Add an optional ean filter to async_get_prices
- Add an optional ean filter to async_get_usage_details
- Add async_get_invoice_consumption_details
- Add async_get_invoice_composition
- Add async_get_invoice_details and raise EngieBeInvoiceNotFoundError on 404

### Maintenance

- Test each python version in CI and gate the release tag

## [0.18.3] - 2026-12-23

### Bug Fixes

- Align charging departure settings with the app
- Add docutils>=0.23.1 floor to docs group

### Maintenance

- Bump ruff
- Bump astral-sh/attest-action

## [0.18.2] - 2026-12-15

### Bug Fixes

- Raise a dedicated error when the login page carries a captcha
- Cover the remaining auth pages with the captcha check
- Finish the captcha coverage and word it for the whole flow
- Check every page the login flow touches for a captcha

## [0.18.1] - 2026-12-14

### Documentation

- State the shielding contract of _wait_for_delivery

### Maintenance

- Bump astral-sh/setup-uv
- Bump syrupy
- Bump types-pyyaml

## [0.18.0] - 2026-12-13

### Bug Fixes

- Sort meter reads chronologically and pin the order in tests

### Documentation

- State the verified usage-details, meter-reads and epex range facts
- State the meter-reads sort contract and trim the readme usage row
- Collapse every docstring to one line

### Features

- Add the rule-evaluation surface for triggers and conditions

## [0.17.0] - 2026-12-12

### Documentation

- Publish the drafter release flow
- Restore the unreleased compare link
- State the minor-bump labels of the release drafter

### Features

- Add async_get_peaks, the peaks v2 range endpoint

## [0.16.0] - 2026-12-06

### Bug Fixes

- Refuse token work and drain queued rotations on close
- Wait for the token delivery on every concurrent refresh
- Abort a live login flow on client close

### Documentation

- Apply the writing rules to the new docstrings
- State the rotation wait only for the rotating call
- Note the epex window, the wire id types and the flow cleanup

### Features

- Split login flow failures into EngieBeAuthFlowError
- Raise EngieBeInvalidArgumentsError for rejected arguments

### Maintenance

- Remove the dead zero-fallback coercers

## [0.15.0] - 2026-12-06

### Bug Fixes

- Parse the month report electricity blocks from the dual fuel keys (#33)
- Retry an optional-auth request without the authorization header (#40)
- Reject an EPEX window whose from_dt is after its to_dt (#41)
- Keep comm preferences entries with an empty categories list (#42)
- Keep comm preferences categories and items without an id (#43)
- Keep invoice documents and billing periods without their ids (#44)
- Count dropped EPEX duplicate slots as skipped entries (#45)
- Count a malformed charging session in skipped entries (#46)
- Key the service point energy-type map by the payload EAN (#47)
- Reuse the MFA error page inputs on a corrected retry (#48)
- Wait for a pending token delivery on close (#49)
- Reject a repeat MFA submit after the login flow finished (#51)
- Simplify the refresh concurrency guard to the changed-token check (#52)
- Count skipped energy sharing entries and parse raw mappings once (#53)
- Derive the app scheme from one constant (#54)
- Parse refundBlocked through one boolean coercion helper (#55)
- Relax the uv_build upper version bound (#68)

### Documentation

- Add module docstrings and plain has_tou wording (#56)

### Features

- Align the EPEX granularity enum with the wire strings (#34)
- Rename the service points response after its metering items (#35)
- Parse the month report year month into a date (#36)
- Merge the simulated flow models into one type (#37)
- Derive the usage flat sums from the breakdown (#38)
- Keep missing numeric wire values as none (#39)

### Maintenance

- Bump soupsieve from 3.0.4 to 4.0 (#29)
- Bump ruff (#30)
- Bump types-pyyaml (#31)
- Bump release-drafter/release-drafter (#64)
- Bump the dev-dependencies group with 2 updates (#65)
- Bump syrupy from 6.1.1 to 7.0.1 (#66)
- Bump types-pyyaml (#67)
- Bump astral-sh/setup-uv (#69)
- Bump the dev-dependencies group with 3 updates (#70)
- Bump types-pyyaml (#71)

## [0.14.0] - 2026-11-10

### Bug Fixes

- Set asyncio_default_fixture_loop_scope to function

### Documentation

- Drop semicolon from charge settings table cell

### Features

- Add async_update_latest_charging_session_charge_settings (#27)

### Maintenance

- Bump astral-sh/setup-uv (#23)
- Bump the dev-dependencies group with 3 updates
- Bump pytest-asyncio from 1.4.1 to 1.4.1.post1
- Bump types-pyyaml
- Bump the dev-dependencies group with 3 updates (#24)
- Verify pr labels on fork pull requests (#28)

## [0.13.0] - 2026-11-07

### Bug Fixes

- Wake at the next period start while no price period covers today

## [0.12.0] - 2026-11-07

### Bug Fixes

- Keep the next transition when no price slot matches the current schedule slot

## [0.11.0] - 2026-11-07

### Bug Fixes

- Treat a price period rollover as the next transition in the time-of-use price join

## [0.10.0] - 2026-11-07

### Features

- Add time-of-use price join and canonicalizer

## [0.9.0] - 2026-11-07

### Features

- Add Smart App 5.1.0 endpoints and fields

### Maintenance

- Bump the actions group with 3 updates (#22)

## [0.8.2] - 2026-10-26

### Bug Fixes

- Require aiohttp 3.14.4 or newer for security fixes

### Maintenance

- Bump release-drafter/release-drafter
- Refresh lockfile to fix aiohttp and certifi advisories
- Bump the actions group across 1 directory with 4 updates (#17)

## [0.8.1] - 2026-10-10

### Maintenance

- Allow uv 0.13

## [0.8.0] - 2026-10-10

### Bug Fixes

- Read HH:MM:SS schedule times and check EANs before the suffix
- Correct login, token refresh and closed client error handling

### Documentation

- Match the docs, docstrings and contributor guides to the code

## [0.7.0] - 2026-10-10

### Bug Fixes

- Validate the BAN and date range of usage details requests
- Count entries dropped from nested lists in skipped_entries
- Close the login session when authentication is cancelled
- Validate the delivery point id of solar surplus requests
- Require the _ID suffix on solar surplus delivery point ids

### Documentation

- Correct and complete the README API reference
- Correct and complete the Sphinx documentation
- Document the nested skip count and the remaining argument checks
- List every argument check and match the contributor guides to CI

### Features

- Close an unfinished login flow on async with exit

### Maintenance

- Build the Sphinx documentation in CI

## [0.6.0] - 2026-10-06

### Features

- Add smart charge service getter
- Add electric vehicles getter
- Add vehicle charge settings getter
- Add latest charging session getters
- Add charging session history getters

### Maintenance

- Remove comments and stray punctuation from the repo

## [0.5.0] - 2026-10-05

### Features

- Add service points and meter reads getters
- Add gas costs, electricity netto and yearly granularity to usage details
- Add replaced peak and day filter to monthly peaks
- Add combined schedule to time-of-use schedules
- Add green level and gas month report fields
- Add monthly billed budget getter
- Add billing period usage getter
- Add budget billing plan details getter
- Add happy hour eligibility and service status getters
- Add happy hour service activation and cancellation
- Add energy score getter

### Maintenance

- Refresh the changelog version links
- Align the changelog tooling with the library family
- Bump the feature flag app version to 5.0.0.1168

## [0.4.5] - 2026-10-04

### Bug Fixes

- Trim EPEX slots to one observed step around gaps

## [0.4.4] - 2026-10-04

### Bug Fixes

- Round EPEX EUR/kWh prices to six decimals

## [0.4.3] - 2026-10-02

### Maintenance

- Complete the uv toolchain migration
- Migrate the release drafter config and label workflows
- Manage the changelog with git-cliff

## [0.4.2] - 2026-09-30

### Documentation

- Replace the MkDocs site with a Sphinx API reference generated from docstrings via autodoc. The guides move to reStructuredText, and the reference now covers every exported model, enum, exception, and helper.
- Link the hosted documentation from the README.

## [0.4.1] - 2026-09-30

### Documentation

- Add a MkDocs documentation site under `documentation/` with a Read the Docs build configuration in `.readthedocs.yaml`. The site covers the quickstart, the MFA login flow, the token-rotation contract, the tokenless EPEX endpoint, and the full client API.

## [0.4.0] - 2026-09-30

### Breaking changes

- `EngieBeClient` constructor arguments after `session` are now keyword-only.
- `async_get_feature_flag` now takes `(business_agreement_number, flag)`, ban-first like the other getters.
- `async_get_service_point` accepts both bare and suffixed EANs. A bare EAN is normalized with its delivery-point suffix before the request.
- `EpexPayload.market_date`, `SolarSurplusDay.forecast_date`, and `FinancialTransaction.due_date` are now `date` values instead of strings.
- `MonthReportHistoryEntry.year_month` is now the month's start `date` instead of a `YYYY-MM` string.
- `AccountBalance.earliest_due_date` consumes the typed `due_date` field and returns midnight in the given timezone.
- `version` and `PackageNotFoundError` are no longer leaked into the package namespace. Only `__version__` is exported.

### Added

- `EngieBeTimeoutError` (subclass of `EngieBeCommunicationError`), raised instead of the generic communication error when a request exceeds its timeout.
- `EngieBeClientClosedError` (subclass of `EngieBeError`), raised by the closed-client guard instead of the base error.
- `skipped_entries` on `PricesResponse`, `EnergyContractsResponse`, `CustomerAccountRelations`, `MonthlyPeaks`, `HappyHourEvent`, `HappyHourMonthReport`, `UsageDetailsResponse`, `SolarSurplusForecasts`, `TouSchedulesResponse`, and `EpexPayload`: the number of malformed entries that lenient parsing dropped. A non-zero count signals a truncated response.

### Documentation

- Add community files: `CONTRIBUTING.md`, `SECURITY.md`, issue templates, a pull request template, and the `dependencies` label for Dependabot pull requests.
- Document the full client API in the README: constructor, token state, authentication, all 13 data getters, and the exception taxonomy.
- Document the token-rotation contract and the tokenless EPEX day-ahead endpoint.
- Add CI, PyPI version, Python versions, and MIT license badges plus an unofficial-API disclaimer.

### Maintenance

- Pin the remaining unpinned auth and parser branches with tests: primary-form state extraction, the non-callback resume guard, and the defensive hidden-input, grid-meter, and token-error fallbacks. Add wire tests for a custom `client_id` and unmatched-request refusal.
- Release Drafter now resolves `breaking-change` labels as a minor version bump, matching pre-1.0 semver convention.
- The CI gate installs the built wheel into a clean virtual environment and imports `EngieBeClient` from outside the repository.
- The source distribution now includes the LICENSE file.
- The auth-flow form harvester html-unescapes hidden-input values and accepts single-quoted `value` attributes.
- Request arguments are validated at the endpoint-args layer: BANs must be digits after space-stripping, EANs must be digits with an optional `_ID<n>` delivery-point suffix, and months must be 1-12 with years 2000-2100.
- The auth-flow state fallback is scoped to the harvested form instead of any `?state=` occurrence in the page.

### Fixed

- The auth flow reads a redirect's continuation state from the `Location` header first, falling back to the body. Auth0 now serves anchor-less redirect stubs that body scraping alone cannot parse.

### Security

- The MFA resume guard requires the callback URI with a query separator instead of a bare prefix match.
- Removed a live OAuth token capture from the local, gitignored captures directory.

## [0.3.0] - 2026-09-19

### Breaking changes

- `PricePeriod.valid_from` and `valid_to` are now `date | None` values instead of strings. Use `PricePeriod.contains()` to test whether a date is covered by a period.

### Added

- `PricePeriod.contains()` helper to test whether a date falls within a period. Price period boundaries accept both ISO dates and datetimes.

## [0.2.0] - 2026-09-15

### Maintenance

- Switch release tooling to Release Drafter: add `.github/release-drafter.yml` config and `.github/workflows/release-drafter.yml` workflow. Update `release.yml` to trigger on `release: published` (with `workflow_dispatch` fallback for an existing tag).

## [0.1.4] - 2026-09-15

### Added

- `EngieBeClient.subject` property exposing the JWT `sub` claim of the access token, for use as a stable account identifier by integrations.

## [0.1.3] - 2026-08-25

### Changed

- Submit all hidden inputs from each Auth0 form, not just `state`. Required
  by HA ADR-0004.
- Report the `js-available`, `webauthn-available` and
  `webauthn-platform-available` flags as Auth0 renders them, instead of
  hard-coding `true`.

### Removed

- Passkey-enrollment abort path. Auth0 skips it now that we report WebAuthn
  support honestly.

## [0.1.2] - 2026-08-23

### Added

- Support for multiple grid meters per EAN.
- Helper methods on `TouScheduleItem` to pick the primary meter and check for time-of-use.
- Cost indicator (1 cheapest, 5 dearest) on every slot.
- Slot code for accounts without a network time-of-use split.
- Feature flag for the supplier time-of-use gate.
- Optimal slot is derived from cost when the API does not send one.

### Changed

- Time-of-use schedules come from the billing endpoint the ENGIE app uses.
- Direction-prefixed slot codes are recognised (`S_TOU1_OFFTAKE_PEAK` reads as `peak`).
- `HIGH_LOAD_HOURS` and `LOW_LOAD_HOURS` map to `peak` and `offpeak`.
- Slot times accept both `HH:MM` and `HH:MM:SS`.

### Removed

- Old time-of-use feature flag. The ENGIE app no longer uses it.

## [0.1.1] - 2026-08-12

### Added

- New `ServicePoint` fields, including market details and metering configuration.

### Fixed

- Service point parsing now matches the real API response.
- `async_get_service_point` expects the EAN with its delivery-point suffix (e.g. `_ID1`).

### Security

- Raised the aiohttp floor to 3.14.3.

## [0.1.0] - 2026-08-02

### Added

- Initial release.

[Unreleased]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.19.1...HEAD
[0.19.1]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.19.0...v0.19.1
[0.19.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.18.3...v0.19.0
[0.18.3]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.18.2...v0.18.3
[0.18.2]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.8.2...v0.9.0
[0.8.2]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.4.5...v0.5.0
[0.4.5]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.1.4...v0.2.0
[0.1.4]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/DaanVervacke/aioengiebelgium/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/DaanVervacke/aioengiebelgium/releases/tag/v0.1.0
