from __future__ import annotations

import argparse
import os
import sys
import traceback
from datetime import datetime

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
    parser = argparse.ArgumentParser(description="Fetch daily content for blog.sceau.de")
    parser.add_argument("--date", default=os.environ.get("DAILY_DATE", ""), help="YYYY-MM-DD in Asia/Shanghai")
    parser.add_argument("--only", default=os.environ.get("DAILY_ONLY", ""), help="comma-separated modules")
    parser.add_argument(
        "--force",
        action="store_true",
        default=str(os.environ.get("DAILY_FORCE", "")).lower() in ("1", "true", "yes"),
        help="overwrite existing daily content",
    )
    args = parser.parse_args()

    date_str = (args.date or "").strip() or now_local().strftime("%Y-%m-%d")
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        print(f"invalid --date: {date_str}", file=sys.stderr)
        return 2

    if args.only.strip():
        selected = [name.strip() for name in args.only.split(",") if name.strip()]
        unknown = [name for name in selected if name not in MODULES]
        if unknown:
            print(f"unknown module(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
    else:
        selected = list(MODULES.keys())

    print(f"[daily] date={date_str} modules={','.join(selected)} force={args.force} tz={TZ}")

    status = {
        "updated_at": now_local().isoformat(timespec="seconds"),
        "date": date_str,
        "modules": {},
    }
    failed = 0
    for name in selected:
        try:
            state, message = MODULES[name](date_str, args.force)
        except Exception as exc:  # noqa: BLE001
            state, message = "error", str(exc)
            traceback.print_exc()
        status["modules"][name] = {"status": state, "message": message}
        print(f"[daily] {name}: {state} - {message}")
        if state in ("error", "warning"):
            failed += 1

    # Merge previous status so a single-module manual run does not erase other modules.
    status_path = DATA_DIR / "daily" / "status.json"
    if status_path.exists():
        try:
            old = __import__("json").loads(status_path.read_text(encoding="utf-8"))
            old_modules = old.get("modules") if isinstance(old, dict) else None
            if isinstance(old_modules, dict):
                merged = dict(old_modules)
                merged.update(status["modules"])
                status["modules"] = merged
        except Exception:
            pass
    save_json(status_path, status)
    print(f"[daily] done: {failed} warning/error(s)")
    # Never fail the workflow for a single source outage; existing content stays deployable.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())