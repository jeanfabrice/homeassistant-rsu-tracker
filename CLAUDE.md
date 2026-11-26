# CLAUDE.md — Home Assistant "RSU Tracker" integration

## Goal

Build a **custom Home Assistant integration** (`custom_components/rsu_tracker/`), installable through the Home Assistant **Marketplace** (built in from 2026.11, formerly HACS) as a custom repository, that tracks the USD value of RSUs (restricted stock units):

- the total value of **unvested** RSUs;
- the value of the RSUs that will vest at the **next vesting date**, at the current share price.

Everything is configured from the Home Assistant UI: adding a grant never requires editing YAML or a template.

This integration replaces an existing YAML/Jinja implementation (a trigger-based template sensor reading a to-do list). The business rules below are the reference.

## Language and conventions

- Code, identifiers, comments, file names, commit messages: **English**.
- UI strings: `fr` and `en` translations (`translations/fr.json`, `translations/en.json`, plus `strings.json` where needed).
- Typed, async Python formatted with `ruff`. Follow Home Assistant integration conventions (config entries, `DeviceInfo`, `unique_id`, `has_entity_name`).
- Domain: `rsu_tracker`. Display name: "RSU Tracker".

## Business rules (implement exactly)

### Vesting plan

- A grant has a **date** and a **total number of RSUs** `T`.
- Vesting is quarterly: **1/16 of the grant** per quarter (6.25 %). A grant is therefore fully vested after **16 quarters**.
- Vesting dates fall on the **grant anniversaries**: the same day of the month as the grant date, every `interval_months` months (a grant dated 8 June vests on 8 September, 8 December, 8 March, 8 June…). There is no separate vesting day or calendar setting: grants dated on the 8th of March, June, September or December all vest on those dates.
- Make `periods` (16) and `interval_months` (3) configurable in the integration settings, with these defaults, so the integration works for other plans too.

### Elapsed quarters `q`

For a day `d` (today) and a grant date `g`:

```
months = (d.year - g.year) * 12 + (d.month - g.month) - (1 if d.day < g.day else 0)
q      = min(max(months // interval_months, 0), periods)
```

A quarter counts as vested **on the vesting day itself, at midnight** (not the next day).

Beware of day-of-month values that do not exist (a grant on the 31st, a 30-day month): pick an explicit rule, document it and test it.

### Unvested RSUs of a grant

```
unvested(T, q) = ceil(T * (periods - q) / periods)
```

Rounding is **always up** (`ceil`). It was inferred from real figures and is not confirmed by the plan itself: keep it easy to find and to change in the code, and flag it in the README.

Use integer arithmetic or `fractions.Fraction`, not floats, to avoid rounding errors on exact cases (for example exactly `450`).

### Future grants

A grant whose date is **strictly later** than today is **ignored** (neither in unvested nor in the next vesting). On its date it enters the calculation with `q = 0`, so all of its RSUs are unvested.

### Next vesting

For each active grant (`q < periods`):

```
vesting_next(T, q) = unvested(T, q) - unvested(T, q + 1)
```

- Number of RSUs at the next vesting: the sum over active grants.
- **Next vesting date**: the nearest of the dates `g + (q + 1) * interval_months months` among active grants. With no active grant, the state is `unknown`.
- In the user's plan all grants vest on the same calendar dates. If several dates differ (another plan), the "next cycle" is the nearest date, and only the grants vesting on that date count.

### Values

```
value = number_of_RSUs * price
```

- The price is read from **an existing sensor** chosen by the user during setup (an entity in the `sensor` domain, for example `sensor.yahoofinance_msft`). Its state must be the price of one share; its `unit_of_measurement` should be the ISO 4217 code of the price currency. The README documents these expectations (section "What the price sensor must provide", with Yahoo Finance options and a template example).
- Repair issue `price_currency_unknown` (issue ID `price_currency_unknown_<entry_id>`, severity warning, not fixable): raised when no currency is forced and the unit of the price sensor is not an ISO 4217 code (symbol such as `$`, or no unit), so the currency falls back to the Home Assistant currency. Only evaluated while the price is usable. Deleted as soon as the unit is a currency code or a currency is forced, and when the entry is removed.
- If the price is `unknown`, `unavailable`, non-numeric or ≤ 0, the value sensors become `unavailable`. Never display 0.
- Value rounding: the state is the **exact** value (no rounding, no integration setting). The value sensors set `suggested_display_precision: 0` so Home Assistant **displays** them rounded to the unit by default; users change the precision in the entity settings. Do not add a decimals option to the setup or reconfigure flows.
- Currency: **not asked at setup**, it is detected. In order: a currency forced with the reconfigure flow (optional field, empty = automatic), the `unit_of_measurement` of the price sensor (state attribute, then its entity registry entry), the currency of the Home Assistant configuration, then `USD`. Only valid ISO 4217 codes are used (a unit such as `$` is skipped). This is the **source** currency (the price currency); without conversion it is the unit of the value sensors.
- Recommended price source: **Yahoo Finance** (`iprak/yahoofinance`, Marketplace custom repository), which converts the price at the source with `target_currency` on a symbol (unit becomes the target currency; the sensor is unavailable while the rate is missing). The README presents it as the integration of choice, links to its README, and presents converting at the source as the preferred way; the RSU Tracker conversion below is a **fallback** for sources that cannot convert.
- Currency conversion (optional, reconfigure flow, collapsible section `conversion`): a **display currency** (`target_currency`, ISO 4217; empty = no conversion), an **exchange rate sensor** (`rate_entity`, `sensor` domain, required when a display currency is set) and **invert the rate** (`rate_invert`, default false).
  - The rate comes **only from an existing Home Assistant sensor** (Yahoo Finance `USDEUR=X`, Open Exchange Rates, etc.): no network call in this integration, `iot_class` stays `calculated`.
  - `rate` converts source → display currency (`value = RSUs × price × rate`); with `rate_invert`, `rate = 1 / sensor state`. Rate states are parsed like prices (unknown, unavailable, non-numeric, ≤ 0 are rejected).
  - When the rate sensor is unusable, the **last known rate** is used, kept across restarts in `helpers.storage` (`rsu_tracker.<entry_id>.rate`), only if it was read for the same source currency, display currency, sensor and direction. With no rate ever read, the value sensors are unavailable. The store is deleted with the entry.
  - Display currency equal to the source currency: no conversion, no rate needed.
  - The value sensors switch their unit to the display currency; their attributes add `source_currency`, `exchange_rate`, `exchange_rate_entity`, `exchange_rate_updated`; `price` stays in the source currency. RSU counts are never converted.

## Integration requirements

### Setup (config flow)

1. Choice of the **price sensor** (entity selector, `sensor` domain).
2. Instance name (no currency: see "Values").
3. Plan parameters: `periods` (default: 16), `interval_months` (default: 3). Nothing else: vesting dates come from each grant date.

### Grants (config subentries)

Each grant is a **config subentry** of type `grant` (Home Assistant 2025.4+), so Home Assistant lists them natively on the integration page:

- add a grant (date, number of RSUs): subentry flow `user` step;
- edit a grant: subentry `reconfigure` step;
- delete a grant: native subentry deletion;
- list existing grants: native subentry list, titled `YYYY-MM-DD — N RSU`.

Subentry data is `{date, total}`, unique ID `YYYY-MM-DD|total`. Any subentry change fires the update listener, which reloads the entry. No personal data may ever appear in the repository.

### Settings (reconfigure flow)

Settings are changed with the config flow's `reconfigure` step (price sensor, optional forced currency, optional currency conversion, plan parameters), which updates the entry data. There is no options flow.

Validate input: strictly positive integer total, valid date, no exact duplicate (same date and same total).

### Entities

A "RSU Tracker" device grouping:

| Entity | Type | Unit / class |
|---|---|---|
| Unvested RSU value | `sensor` | currency, `monetary` |
| Next vesting value | `sensor` | currency, `monetary` |
| Unvested RSUs (count) | `sensor` | `RSU` |
| RSUs at next vesting (count) | `sensor` | `RSU` |
| Next vesting date | `sensor` | `date` |

Each value sensor exposes the price used as an attribute. Use `state_class: measurement` on the RSU count sensors and `state_class: total` on the monetary sensors (Home Assistant rejects `measurement` for the `monetary` device class).

Icons are MDI icons declared in `icons.json` (entity translation keys and services), not in Python.

### Updates

No network polling. Recompute:

- on every state change of the price sensor and of the exchange rate sensor (`async_track_state_change_event`);
- every day shortly after midnight, Home Assistant local time (`async_track_time_change`), so elapsed quarters advance;
- whenever a grant subentry is added, edited or removed, or the entry is reconfigured;
- at startup.

The calculation logic must live in a module with **no Home Assistant dependency** (`vesting.py`) so it can be unit tested.

### Services

- `rsu_tracker.add_grant` (fields: `date`, `total`, target config entry)
- `rsu_tracker.remove_grant` (same fields)

Declare the services in `services.yaml` with descriptions and translations.

### Repository layout

```
custom_components/rsu_tracker/
  __init__.py
  manifest.json        # config_flow: true, iot_class: calculated, version, documentation, issue_tracker, codeowners
  config_flow.py       # setup and reconfigure flows, grant subentry flow
  const.py
  coordinator.py       # recompute, settings, grants read from subentries
  grants.py            # grant input validation, no Home Assistant dependency
  vesting.py           # pure logic, no Home Assistant dependency
  sensor.py
  services.py
  services.yaml
  icons.json           # MDI icons of entities and services
  brand/icon.png       # integration icon (required by the Marketplace)
  strings.json
  translations/fr.json
  translations/en.json
hacs.json              # still the Marketplace repository file (name kept)
README.md              # badges, Marketplace installation (HACS for HA <= 2026.10), configuration, calculation rules, limitations
                       # the Home Assistant badge must match "homeassistant" in hacs.json
tests/
.github/workflows/     # hassfest, Marketplace validation (hacs/action), tests, release
scripts/release.py     # sets the manifest version, commits and tags; pushes nothing
CLAUDE.md
```

Before finalizing `manifest.json` and `hacs.json`, **check the current Marketplace (contributors.home-assistant.io/marketplace) and Home Assistant documentation** for the fields and requirements in force for a custom repository. Do not rely on memory.

## Tests

### Pure logic (`vesting.py`) — top priority

Write the tests **before** the integration. Use `pytest`. The repository tests use only the **fictional data** below, never personal data.

Reference date: **2026-11-24**. Plan: 16 periods, 3-month interval.

| Grant | Date | Total | q | Unvested | Unvested after the next quarter | Vested at the next quarter |
|---|---|---|---|---|---|---|
| A | 2022-12-08 | 400 | 15 | 25 (exact case) | 0 | 25 |
| B | 2023-12-08 | 350 | 11 | 110 (109.375 → 110) | 88 (87.5 → 88) | 22 |
| C | 2025-06-08 | 500 | 5 | 344 (343.75 → 344) | 313 (312.5 → 313) | 31 |
| D | 2026-06-08 | 480 | 1 | 450 (exact case) | 420 | 30 |
| E | 2027-01-15 | 300 | future grant: ignored | 0 | 0 | 0 |

Expected results on 2026-11-24:

- **Unvested RSUs**: 25 + 110 + 344 + 450 = **929**
- **RSUs at the next vesting (2026-12-08)**: 25 + 22 + 31 + 30 = **108**
- At a price of 80.00: unvested value **74,320**, next vesting value **8,640**
- After 2026-12-08: unvested = 0 + 88 + 313 + 420 = **821**

Edge cases to cover:

- the day before vesting (2026-12-07: A is still at `q = 15`) and the vesting day (2026-12-08: `q = 16`, A fully vested);
- a grant dated today (`q = 0`, all RSUs unvested);
- a fully vested grant (0 unvested, 0 at the next vesting);
- grant day 29, 30 or 31 on shorter months;
- year rollover;
- an empty grant list;
- price `unknown`, `unavailable`, 0, negative, non-numeric;
- non-standard `periods` and `interval_months`.

### Integration

Use `pytest-homeassistant-custom-component` to test the config flow, the grant subentry flows, the reconfigure flow, entity creation, updates when the price changes, and the services.

## Verification with the user's real data

The user will check **locally and without committing anything** that their real grants reproduce their statements. Never ask for those figures, and never write them into the repository, a test, an example or a commit message. Add any local data file to `.gitignore`.

## Limitations to document in the README

- Values are **gross**, before tax and before any withholding (sell-to-cover, net settlement).
- `ceil` rounding is an assumption: a difference of ±1 RSU per grant is possible depending on the plan.
- The broker's actual vesting day can differ by a day or two from the theoretical date.
- The price comes from the chosen sensor (outside trading hours: the last known price).
- Converted values use the rate of the chosen sensor (often a daily reference rate), not the rate the broker applies at payout.

## Working method

1. Set up the repository layout and `vesting.py` with its unit tests. Make them pass.
2. Config flow, grant subentry flow, reconfigure flow, sensors.
3. Services, translations, README, GitHub workflows.
4. Publish or push nothing without an explicit request. Make small, coherent commits.
5. Until the first public release, do not write migration code (`async_migrate_entry`, `MINOR_VERSION` bumps) for changes to the stored data: the user deletes and recreates their local instance instead. From the first release on, every change to the stored data needs a migration and its test.
6. Versioning: `manifest.json` is the only version source (`pyproject.toml` only holds pytest and ruff settings). The Marketplace installs the content of the GitHub release tag (a tag without a published release is ignored), so the tag must point to a commit whose `manifest.json` has the same version: prepare releases with `scripts/release.py`, never bump the manifest after tagging. The Release workflow only checks the match and creates the release; it never pushes to `main`.
7. At each step, say what was tested and what was not. Testing in a real Home Assistant is not possible from this machine: say so clearly and list what the user must verify at home.
