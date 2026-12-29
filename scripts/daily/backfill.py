from __future__ import annotations

import argparse
import os
import sys
import traceback
from datetime import datetime, timedelta

from common import DATA_DIR, TZ, now_local, save_json
from fetch_markets import fetch as fetch_markets
from fetch_releases import fetch as fetch_releases
from fetch_today import fetch as fetch_today
from fetch_video import fetch as fetch_video
from fetch_wallpaper import fetch as fetch_wallpaper

MODULES = {
    "wallpaper": fetch_wallpaper,
    "video": fetch_video,
    "today": fetch_today,
    "releases": fetch_releases,
    "markets": fetch_markets,
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill historical daily content")
    parser.add_argument("--days", type=int, default=int(os.environ.get("DAILY_BACKFILL_DAYS", "7")))
    parser.add_argument("--end-date", default=os.environ.get("DAILY_DATE", ""), help="last kept date (exclusive)")
    parser.add_argument("--only", default=os.environ.get("DAILY_ONLY", ""), help="comma-separated modules")
    parser.add_argument(
        "--force",
        action="store_true",
        default=str(os.environ.get("DAILY_FORCE", "")).lower() in ("1", "true", "yes"),
    )
    args = parser.parse_args()

    end_date = (args.end_date or "").strip()
    if end_date:
        try:
            end = datetime.strptime(end_date, "%Y-%m-%d").date()
        except ValueError:
            print(f"invalid --end-date: {end_date}", file=sys.stderr)
            return 2
    else:
        end = now_local().date()

    if args.days < 1:
        print("--days must be >= 1", file=sys.stderr)
        return 2

    if args.only.strip():
        selected = [name.strip() for name in args.only.split(",") if name.strip()]
        unknown = [name for name in selected if name not in MODULES]
        if unknown:
            print(f"unknown module(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
    else:
        selected = list(MODULES.keys())

    dates = [(end - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(args.days, 0, -1)]
    print(f"[backfill] dates={dates[0]}..{dates[-1]} days={len(dates)} modules={','.join(selected)} tz={TZ}")

    results = {}
    for date_str in dates:
        results[date_str] = {}
        for name in selected:
            try:
                state, message = MODULES[name](date_str, args.force, historical=True)
            except Exception as exc:  # noqa: BLE001
                state, message = "error", str(exc)
                traceback.print_exc()
            results[date_str][name] = {"status": state, "message": message}
            print(f"[backfill] {date_str} {name}: {state} - {message}")

    save_json(
        DATA_DIR / "daily" / "backfill_status.json",
        {
            "updated_at": now_local().isoformat(timespec="seconds"),
            "end_date": end.strftime("%Y-%m-%d"),
            "days": args.days,
            "results": results,
        },
    )
    errors = sum(1 for d in results.values() for m in d.values() if m["status"] == "error")
    print(f"[backfill] done: {errors} error(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())