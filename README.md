# RSU Tracker for Home Assistant

[![Marketplace: custom repository](https://img.shields.io/badge/Marketplace-Custom-orange.svg?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/integrations/marketplace/)
[![Home Assistant 2025.4.0+](https://img.shields.io/badge/Home%20Assistant-2025.4.0%2B-blue.svg?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![Latest release](https://img.shields.io/github/v/release/jeanfabrice/homeassistant-rsu-tracker?include_prereleases&sort=semver&logo=github)](https://github.com/jeanfabrice/homeassistant-rsu-tracker/releases)
[![Release date](https://img.shields.io/github/release-date-pre/jeanfabrice/homeassistant-rsu-tracker?logo=github)](https://github.com/jeanfabrice/homeassistant-rsu-tracker/releases)
[![Tests](https://github.com/jeanfabrice/homeassistant-rsu-tracker/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/jeanfabrice/homeassistant-rsu-tracker/actions/workflows/tests.yml)
[![Validate](https://github.com/jeanfabrice/homeassistant-rsu-tracker/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/jeanfabrice/homeassistant-rsu-tracker/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A custom Home Assistant integration that tracks the value of your RSUs
(restricted stock units):

- the total value of your **unvested** RSUs;
- the value of the RSUs that will vest at the **next vesting date**, at the
  current share price.

Everything is configured from the UI. Grants are listed on the integration page
and added, edited and removed there; no YAML or template is needed.

## Installation (Marketplace)

RSU Tracker is a custom repository of the
[Marketplace](https://www.home-assistant.io/integrations/marketplace/):

1. Go to **Settings → Marketplace**, then **Add from link** (upper right).
   Adding a custom repository needs the Marketplace GitHub connection.
2. Enter `jeanfabrice/homeassistant-rsu-tracker` (or the repository URL) and,
   if asked, pick the type **Integration**.
3. Open **RSU Tracker** and install it. On a first install the setup flow
   opens without a restart; otherwise go to **Settings → Devices & services →
   Add integration** and pick **RSU Tracker**.

Updates appear under **Settings → Updates**. Pre-releases are offered only with
the repository's **Pre-release** switch on.

Requires Home Assistant 2025.4 or later. The integration icon is shipped in the
integration (`brand/`), which Home Assistant displays from 2026.3.

### Home Assistant 2026.10 and older (HACS)

1. In HACS, open the menu ⋮ → **Custom repositories**.
2. Add this repository URL with the type **Integration**.
3. Install **RSU Tracker**, then restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration** and pick
   **RSU Tracker**.

### Manual installation

Copy `custom_components/rsu_tracker` into the `custom_components` folder of your
Home Assistant configuration and restart.

## Configuration

### Setup

1. **Share price sensor**: an existing `sensor` entity whose state is the share
   price (for example a Yahoo Finance sensor) and the instance name. See
   [What the price sensor must provide](#what-the-price-sensor-must-provide).
   The currency is not asked: see [Currency](#currency).
2. **Vesting plan**:

   | Setting | Default | Meaning |
   |---|---|---|
   | Number of vesting periods | 16 | A grant vests `1/periods` of its total each period |
   | Months between two vestings | 3 | Quarterly vesting |

   Each grant vests on its own anniversaries: every interval after its grant
   date, on the same day of the month. A grant dated 8 June with 3 months
   vests on 8 September, 8 December, 8 March, 8 June… and a grant dated
   15 January on 15 April, 15 July… When the day does not exist in a month
   (29, 30, 31), the last day of that month is used.
3. **Enter your current grants**: the instance starts with no grant, so every
   sensor shows 0 RSU and the next vesting date is unknown until you add them.
   On **Settings → Devices & services → RSU Tracker**, click **+ Add grant**
   (upper right of the page, next to **Add service**) for each grant that is not fully vested yet, with its **grant date** (not a
   vesting date) and its **total** number of RSUs as granted (not what is left).
   See [Grants](#grants).

### What the price sensor must provide

RSU Tracker reads two things from the price sensor:

| What | Expected | If not |
|---|---|---|
| **State** | The price of **one share**, a number > 0 (for example `80.25`) | `unknown`, `unavailable`, text, `0` or a negative number make the value sensors **unavailable** (never 0) |
| **`unit_of_measurement` attribute** | The **ISO 4217 code** of the price currency (for example `USD`, `EUR`) | The currency is guessed (see [Currency](#currency)) and a **repair issue** is raised |

You can check both in **Developer tools → States**: pick the sensor, and look
at its state and at `unit_of_measurement` in the attributes.

#### Recommended: Yahoo Finance

**[Yahoo Finance](https://github.com/iprak/yahoofinance)** (Marketplace custom repository) is the
integration of choice for the price sensor
([README](https://github.com/iprak/yahoofinance#readme)):

- it works out of the box: the state is the market price and the unit is the
  currency code of the symbol (`USD` for a US share);
- it **converts the price at the source** with `target_currency` on a symbol,
  so you do not need the RSU Tracker
  [currency conversion](#currency-conversion):

  ```yaml
  yahoofinance:
    symbols:
      - symbol: MSFT
        target_currency: EUR
  ```

  The price is then multiplied by the rate of the pair `USDEUR=X`, which
  Yahoo Finance fetches itself, and the unit becomes `EUR`. RSU Tracker sees a
  EUR price and shows EUR values, with no further setting. While Yahoo Finance
  waits for that rate, its sensor is unavailable, so the RSU Tracker values are
  unavailable too, never wrong.

Two of its options change the unit in a way RSU Tracker cannot use:

- `show_currency_symbol_as_unit: true` sets the unit to a symbol such as `$`,
  which is not a currency code;
- `no_unit` removes the unit.

With either, force the currency with **Reconfigure** (see below), or a repair
issue reminds you to.

#### Template sensor

If you build the price yourself, give it the currency code as unit:

```yaml
template:
  - sensor:
      - name: "Share price"
        unit_of_measurement: "USD"
        state: "{{ states('sensor.my_source') | float(0) }}"
```

Here `float(0)` turns an unavailable source into `0`, which RSU Tracker treats
as unusable: the value sensors become unavailable rather than showing 0.

#### Repair issue "Currency of the share price is unknown"

When no currency is forced and the unit of the price sensor is not a currency
code (a symbol such as `$`, or no unit), RSU Tracker falls back to the Home
Assistant currency, which may be wrong: a USD price would be shown as EUR if
your Home Assistant currency is EUR. It then raises a warning in **Settings →
Repairs** naming the sensor, its unit and the currency assumed. The issue is
only checked while the price is usable (an unavailable sensor has no unit yet).

It disappears by itself once the sensor unit is a currency code, or once you
force the currency in the instance settings (pencil icon) → **Currency**.

### Grants

Grants are **subentries** of the instance. On **Settings → Devices & services →
RSU Tracker**:

- **+ Add grant**, at the upper right of the page next to **Add service**: date
  and total number of RSUs (**Add service** creates another RSU Tracker
  instance instead);
- each grant is listed under the instance, titled `YYYY-MM-DD — N RSU`; its ⋮
  menu lets you **edit** or **delete** it.

The sensors are recomputed after each change. Totals must be strictly positive
integers, and two grants cannot have the same date and total. Grants are stored
in the config entry, on your Home Assistant instance only.

### Settings

The pencil icon (**Reconfigure**) on the instance row changes the price sensor, the optional
currency and the plan parameters. Grants are kept.

### Currency

The currency of the price (the "source" currency) is detected, in this order:

1. the currency forced with **Reconfigure** (optional; leave it empty
   for automatic detection);
2. the unit of the price sensor (`unit_of_measurement`, for example `USD` on a
   Yahoo Finance sensor);
3. the currency of Home Assistant (**Settings → System → General**);
4. `USD`.

Only ISO 4217 codes are used: a unit such as `$` is skipped, and a repair
issue is raised (see above). Without conversion, it is the unit of the value
sensors.

### Currency conversion

**Prefer converting at the source.** With Yahoo Finance, set
`target_currency` on the symbol (see
[Recommended: Yahoo Finance](#recommended-yahoo-finance)): the price sensor is
then already in your currency and nothing needs to be set here. Other stock
integrations offer the same, such as
[Avanza Stock](https://github.com/custom-components/sensor.avanza_stock)
(`conversion_currency`).

Use the RSU Tracker conversion as a **fallback**, when your price source cannot
convert (a template sensor, an integration without this option), or if you
want to keep the price in its original currency in the attributes and the last
known rate during an outage of the rate source.

To show the values in another currency (for example EUR for a USD share
price), open the instance settings (pencil icon), section **Currency
conversion**:

- **Display currency**: ISO 4217 code, for example `EUR`. Leave it empty for
  no conversion.
- **Exchange rate sensor**: an existing sensor whose state is the exchange
  rate, provided by another integration, for example:
  - [Yahoo Finance](https://github.com/iprak/yahoofinance) (Marketplace) with the
    symbol `USDEUR=X`;
  - [Open Exchange Rates](https://www.home-assistant.io/integrations/openexchangerates)
    (free API key, USD base);
  - Currencylayer, Fixer, ExchangeRate-API…
- **Invert the rate**: the rate must convert the price currency into the
  display currency (1 USD = 0.92 EUR → `0.92`). Enable this option if your
  sensor gives the opposite direction (1 EUR = 1.09 USD → `1.09`).

Only the **state** of the rate sensor is used: a number > 0. Its unit is
ignored, and RSU Tracker cannot check that the rate matches the price
currency and the display currency: a USD price with a GBP → EUR rate gives
wrong values. Check the pair of the sensor (for example `USDEUR=X` for a USD
price shown in EUR) and the direction.

The value sensors then show `RSUs × price × rate` in the display currency.
Their attributes add the `source_currency`, the `exchange_rate` applied, the
`exchange_rate_entity` and `exchange_rate_updated`; `price` stays in the
source currency. The RSU counts are not affected.

RSU Tracker makes no network call: it only reads the rate sensor, and
recomputes whenever it changes. When the rate sensor is unavailable, the
**last known rate** is used, also after a restart (it is stored with the
instance). The values are unavailable only if no rate has ever been read.
If the display currency equals the price currency, no rate is needed.

Turning the conversion on or off changes the unit of the value sensors:
Home Assistant then asks once how to handle the long-term statistics recorded
in the previous unit.

### Entities

All entities belong to one device named after the instance.

| Entity | Unit | Notes |
|---|---|---|
| Unvested value | currency | `monetary`; attributes: `price`, `price_entity`, `rsu` |
| Next vesting value | currency | `monetary`; attributes: `price`, `price_entity`, `rsu`, `next_vesting_date` |
| Unvested RSUs | `RSU` | `state_class: measurement` |
| RSUs at next vesting | `RSU` | `state_class: measurement` |
| Next vesting date | — | `date`; `unknown` when no grant is still vesting |

Each sensor has its own icon (`mdi:cash-lock`, `mdi:cash-clock`,
`mdi:chart-timeline-variant`, `mdi:progress-clock`, `mdi:calendar-clock`).

The value sensors publish the **exact** value (RSUs × price) and are displayed
rounded to the unit by default. To show decimals, open the entity settings in
Home Assistant and change **Display precision**; the stored value, history and
statistics are not affected.

The value sensors use `state_class: total`: Home Assistant only accepts that
state class for `monetary` sensors.

The value sensors are **unavailable** (never 0) when the price is `unknown`,
`unavailable`, not a number, or ≤ 0.

The data is recomputed when the price sensor changes, every day just after
midnight (local time), when grants or settings change and at startup. There is no
polling.

### Services

- `rsu_tracker.add_grant`: `config_entry_id`, `date`, `total`.
- `rsu_tracker.remove_grant`: same fields; removes the grant with exactly
  this date and total.

```yaml
action: rsu_tracker.add_grant
data:
  config_entry_id: 0123456789abcdef0123456789abcdef
  date: "2026-06-08"
  total: 480
```

## Calculation rules

For a grant of `T` RSUs and a day `d`:

- **Elapsed periods `q`**: the number of the grant's vesting dates that are
  on or before `d`, capped at `periods`. A period counts as vested **on the
  vesting day itself**, from midnight. The vesting dates are the grant date
  plus `k × interval_months` months (`k` = 1 … `periods`). When the grant day
  exists in every month (1 to 28), this equals:

  ```
  months = (d.year - g.year) * 12 + (d.month - g.month) - (1 if d.day < g.day else 0)
  q      = min(max(months // interval_months, 0), periods)
  ```

- **Unvested RSUs**: `unvested(T, q) = ceil(T × (periods − q) / periods)`,
  computed with integers.
- **RSUs at the next vesting**: `unvested(T, q) − unvested(T, q + 1)`.
- **Future grants** (dated after today) are ignored. On its grant date a
  grant counts with `q = 0`: all its RSUs are unvested.
- **Next vesting date**: the nearest next vesting date among grants still
  vesting. If grants vest on different dates, only the grants vesting on that
  nearest date count in "RSUs at next vesting".
- **Values**: `RSUs × price`, exact (not rounded); only the display is rounded.
- **Days that do not exist in a month**: the vesting date is the last day of
  that month. A grant on 31 August vests on 30 November, then 28 or
  29 February, then 31 May. The day never drifts.

### Example (fictional data)

On 2026-11-24, with 16 quarterly periods on the 8th of March, June, September
and December:

| Grant | Total | q | Unvested | At next vesting |
|---|---:|---:|---:|---:|
| 2022-12-08 | 400 | 15 | 25 | 25 |
| 2023-12-08 | 350 | 11 | 110 | 22 |
| 2025-06-08 | 500 | 5 | 344 | 31 |
| 2026-06-08 | 480 | 1 | 450 | 30 |
| 2027-01-15 | 300 | future | 0 | 0 |

Unvested: **929** RSUs; next vesting on 2026-12-08: **108** RSUs. At a price of
80.00: **74,320** unvested and **8,640** at the next vesting. On 2026-12-08 the
unvested count drops to **821**.

## Limitations

- Values are **gross**, before tax and before any withholding
  (sell-to-cover, net settlement).
- **Rounding up (`ceil`) is an assumption** inferred from real statements, not
  confirmed by plan documents. Depending on your plan, a difference of
  ±1 RSU per grant is possible. The rule lives in one function,
  `unvested_units()` in `custom_components/rsu_tracker/vesting.py`.
- Your broker's actual vesting day can differ by a day or two from the
  theoretical date.
- The price comes from the chosen sensor; outside trading hours it is the last
  known price.
- Converted values use the rate of the chosen sensor (often a daily reference
  rate), not the rate your broker applies when it pays out.

## Checking your own grants locally

`scripts/check_local.py` runs the calculation without Home Assistant. Put your
grants in `local/grants.json` (the `local/` folder is ignored by git):

```json
{
  "grants": [
    {"date": "YYYY-MM-DD", "total": 123},
    {"date": "YYYY-MM-DD", "total": 456}
  ],
  "periods": 16,
  "interval_months": 3
}
```

| Key | Required | Content |
|---|---|---|
| `grants` | yes | One item per grant |
| `grants[].date` | yes | **Grant date**, ISO format `YYYY-MM-DD` |
| `grants[].total` | yes | **Total number of RSUs as granted**, an integer |
| `periods` | no (16) | Number of vesting periods |
| `interval_months` | no (3) | Months between two vestings |

Then run:

```bash
python3 scripts/check_local.py --date 2026-11-24 --price 80.00
```

The file defaults to `local/grants.json` (pass another path as the first
argument), `--date` defaults to today and `--price` is optional (without it,
only RSU counts are shown). The script prints, for each grant, the elapsed
periods, the unvested RSUs, the next vesting date and the RSUs vesting then,
followed by the totals.

Do not commit that file or paste its figures in an issue.

## Development

```bash
uv venv -p 3.14 .venv
uv pip install -p .venv pytest-homeassistant-custom-component ruff
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

Tests use fictional data only. `pyproject.toml` only holds the pytest and ruff settings.

### Releases

The integration version is the `version` field of `custom_components/rsu_tracker/manifest.json`. The Marketplace (HACS before Home Assistant 2026.11) offers GitHub releases and installs the content of the release tag, so the tagged `manifest.json` must carry the same version (`v1.2.3` for `1.2.3`). Without any release, it installs the default branch and shows the commit hash.

```bash
python3 scripts/release.py 1.2.3     # sets the manifest version, commits, tags v1.2.3; pushes nothing
git push origin main v1.2.3          # starts the Release workflow
```

The Release workflow (`.github/workflows/release.yml`) checks that the tag matches the tagged `manifest.json` and creates the GitHub release with generated notes (a pre-release for `-alphaN`, `-betaN` or `-rcN`). On a mismatch it fails and creates no release; the Marketplace ignores a tag without a release. Delete the tag (`git push --delete origin vX.Y.Z` and `git tag -d vX.Y.Z`), fix the manifest and tag again, or tag the next version.
