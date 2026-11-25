"""Check your own grants locally, without Home Assistant.

Put your grants in ``local/grants.json`` (ignored by git), for example::

    {
      "grants": [{"date": "YYYY-MM-DD", "total": 123}],
      "periods": 16,
      "interval_months": 3,
      "schedule": "calendar",
      "vesting_day": 8,
      "first_month": 3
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

ROOT = Path(__file__).resolve().parent.parent
VESTING = ROOT / "custom_components" / "rsu_tracker" / "vesting.py"


def _load_vesting():
    # Load vesting.py directly so Home Assistant is not needed.
    spec = importlib.util.spec_from_file_location("rsu_vesting", VESTING)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", nargs="?", default=ROOT / "local" / "grants.json")
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--price")
    args = parser.parse_args()

    v = _load_vesting()
    config = json.loads(Path(args.file).read_text())
    plan = v.Plan(
        **{
            key: config[key]
            for key in (
                "periods",
                "interval_months",
                "schedule",
                "vesting_day",
                "first_month",
            )
            if key in config
        }
    )
    grants = [
        v.Grant(date.fromisoformat(g["date"]), int(g["total"]))
        for g in config["grants"]
    ]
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
