"""Check your own grants locally, without Home Assistant.

Put your grants in ``local/grants.json`` (ignored by git), for example::

    {
      "grants": [{"date": "YYYY-MM-DD", "total": 123}],
      "periods": 16,
      "interval_months": 3
    }

Then run::

    python scripts/check_local.py [local/grants.json] [--date YYYY-MM-DD] [--price 80.00]

Never commit that file or paste its figures in an issue.
"""

from __future__ import annotations

import argparse
from datetime import date
import importlib.util
import json
from pathlib import Path
import sys
from typing import NoReturn

ROOT = Path(__file__).resolve().parent.parent
VESTING = ROOT / "custom_components" / "rsu_tracker" / "vesting.py"


def _load_vesting():
    # Load vesting.py directly so Home Assistant is not needed.
    spec = importlib.util.spec_from_file_location("rsu_vesting", VESTING)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _fail(message: str) -> NoReturn:
    sys.exit(f"error: {message}")


def _load_config(v, path: Path):
    """Read and validate the grants file; stop with a clear message if wrong."""
    if not path.is_file():
        _fail(f"{path} not found. Create it as described in the README.")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        _fail(f"{path} is not valid JSON (line {err.lineno}): {err.msg}")
    if not isinstance(config, dict) or not isinstance(config.get("grants"), list):
        _fail(f'{path} must be an object with a "grants" list')

    plan_keys = {k: config[k] for k in ("periods", "interval_months") if k in config}
    try:
        plan = v.Plan(**{k: int(value) for k, value in plan_keys.items()})
    except (TypeError, ValueError) as err:
        _fail(f"invalid plan: {err}")

    grants = []
    for number, item in enumerate(config["grants"], start=1):
        where = f"grant {number}"
        if not isinstance(item, dict) or "date" not in item or "total" not in item:
            _fail(f'{where}: expected {{"date": "YYYY-MM-DD", "total": <integer>}}')
        try:
            grant_date = date.fromisoformat(str(item["date"]))
        except ValueError:
            _fail(
                f"{where}: invalid date {item['date']!r}. Use the grant date in "
                "YYYY-MM-DD format, for example 2025-06-08 (replace the "
                "README placeholders)."
            )
        total = item["total"]
        if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
            _fail(f"{where}: total must be a positive integer, got {total!r}")
        grants.append(v.Grant(grant_date, total))
    return plan, grants


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", nargs="?", default=ROOT / "local" / "grants.json")
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--price")
    args = parser.parse_args()

    v = _load_vesting()
    plan, grants = _load_config(v, Path(args.file))
    summary = v.summarize(grants, args.date, plan)

    print(f"Date: {args.date}  plan: {plan}")
    print(f"{'grant':<12}{'total':>8}{'q':>5}{'unvested':>10}{'next':>12}{'units':>7}")
    for s in summary.grants:
        print(
            f"{s.grant.date.isoformat():<12}{s.grant.total:>8}{s.elapsed:>5}"
            f"{s.unvested:>10}{s.next_date or '-'!s:>12}{s.next_units:>7}"
        )
    print(f"Unvested RSUs: {summary.unvested}")
    print(
        f"Next vesting: {summary.next_date or 'unknown'} -> {summary.next_units} RSUs"
    )
    if args.price is not None:
        price = v.parse_price(args.price)
        if price is None:
            print("Invalid price")
            return
        print(f"Unvested value: {v.compute_value(summary.unvested, price)}")
        print(f"Next vesting value: {v.compute_value(summary.next_units, price)}")


if __name__ == "__main__":
    main()
