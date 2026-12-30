from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from common import CONTENT_DIR, DATA_DIR, ROOT, STATIC_DIR, TZ, now_local, save_json

TARGET_YEAR_DEFAULT = 2026
STATE_PATH = DATA_DIR / "daily" / "auto_backfill.json"
MAX_ATTEMPTS = 2
STATIC_PAUSE_BYTES = 900 * 1024 * 1024
COMPRESS_MIN_BYTES = 1_000_000
MAX_IMAGE_EDGE = 1920
JPEG_QUALITY = 82
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def month_start(year: int, month: int) -> date:
    return date(year, month, 1)


def next_month_start(year: int, month: int) -> date:
    if month == 12:
        return date(year + 1, 1, 1)
    return date(year, month + 1, 1)


def today_local() -> date:
    return now_local().date()


def eligible_dates(year: int, month: int, today: date) -> list[date]:
    start = month_start(year, month)
    end = min(next_month_start(year, month), today + timedelta(days=1))
    dates: list[date] = []
    cursor = start
    while cursor < end:
        dates.append(cursor)
        cursor += timedelta(days=1)
    return dates


def has_content(kind: str, day: date) -> bool:
    folder = CONTENT_DIR / "daily" / kind
    if not folder.exists():
        return False
    return any(folder.glob(f"{day.isoformat()}*.md"))


def missing_for_month(year: int, month: int, today: date) -> dict:
    dates = eligible_dates(year, month, today)
    missing_wallpaper = [d.isoformat() for d in dates if not has_content("wallpaper", d)]
    missing_video = [d.isoformat() for d in dates if not has_content("video", d)]
    return {
        "missing_wallpaper": missing_wallpaper,
        "missing_video": missing_video,
        "missing_dates": sorted(set(missing_wallpaper) | set(missing_video)),
    }


def static_bytes() -> int:
    root = STATIC_DIR / "daily"
    if not root.exists():
        return 0
    total = 0
    for path in root.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass
    return total


def load_state(year: int, today: date) -> dict:
    state = None
    if STATE_PATH.exists():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            state = None
    if not isinstance(state, dict) or state.get("target_year") != year:
        state = {
            "updated_at": now_local().isoformat(timespec="seconds"),
            "target_year": year,
            "max_attempts": MAX_ATTEMPTS,
            "last_attempt_at": None,
            "last_month": None,
            "months": {},
        }

    months = state.get("months")
    if not isinstance(months, dict):
        months = {}
        state["months"] = months

    for month in range(1, 13):
        key = month_key(year, month)
        info = months.get(key)
        if not isinstance(info, dict):
            info = {"status": "pending", "attempts": 0, "last_attempt_at": None}

        missing = missing_for_month(year, month, today)
        info["missing_wallpaper"] = missing["missing_wallpaper"]
        info["missing_video"] = missing["missing_video"]
        info["missing_dates"] = missing["missing_dates"]

        start = month_start(year, month)
        if start > today:
            info["status"] = "waiting"
        elif not missing["missing_dates"]:
            if info.get("status") != "done_with_gaps":
                info["status"] = "done"
        elif info.get("status") != "done_with_gaps":
            info["status"] = "pending"

        info.setdefault("attempts", 0)
        info.setdefault("last_attempt_at", None)
        months[key] = info

    state["max_attempts"] = MAX_ATTEMPTS
    state["total_static_bytes"] = static_bytes()
    return state


def same_day_guard(state: dict) -> bool:
    last = state.get("last_attempt_at")
    if not last:
        return False
    try:
        dt = datetime.fromisoformat(str(last))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt.astimezone(TZ).date() == today_local()
    except Exception:
        return False


def compress_images(files: list[Path]) -> tuple[int, int]:
    """Compress newly downloaded images over 1 MB in place. Returns (count, bytes_saved)."""
    if not files:
        return 0, 0
    try:
        from PIL import Image, ImageOps
    except Exception as exc:  # noqa: BLE001
        print(f"[auto_backfill] Pillow unavailable, skip compression: {exc}")
        return 0, 0

    count = 0
    saved = 0
    for path in sorted(files):
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size <= COMPRESS_MIN_BYTES:
            continue

        tmp = path.with_name(path.stem + ".compress.tmp" + path.suffix)
        try:
            with Image.open(path) as image:
                if getattr(image, "is_animated", False):
                    continue
                fmt = (image.format or "").upper()
                image = ImageOps.exif_transpose(image)
                if fmt == "JPEG":
                    image = image.convert("RGB")
                image.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)

                if fmt == "JPEG":
                    image.save(tmp, format="JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
                elif fmt == "PNG":
                    image.save(tmp, format="PNG", optimize=True)
                elif fmt == "WEBP":
                    image.save(tmp, format="WEBP", quality=JPEG_QUALITY, method=4)
                else:
                    continue

            new_size = tmp.stat().st_size
            if new_size < size:
                tmp.replace(path)
                count += 1
                saved += size - new_size
                print(
                    f"[auto_backfill] compressed {path.relative_to(ROOT).as_posix()}: "
                    f"{size / 1024 / 1024:.2f}MB -> {new_size / 1024 / 1024:.2f}MB"
                )
            else:
                tmp.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[auto_backfill] compression skipped for {path.name}: {exc}")
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return count, saved


def run_month(year: int, month: int, today: date) -> tuple[int, dict]:
    start = month_start(year, month)
    end_exclusive = min(next_month_start(year, month), today + timedelta(days=1))
    days = (end_exclusive - start).days
    if days < 1:
        return 0, {"skipped": f"{month_key(year, month)} has no elapsed days yet"}

    before = {p for p in (STATIC_DIR / "daily").rglob("*") if p.is_file()} if (STATIC_DIR / "daily").exists() else set()
    env = os.environ.copy()
    env["DAILY_DATE"] = end_exclusive.isoformat()
    env["DAILY_BACKFILL_DAYS"] = str(days)
    env["DAILY_FORCE"] = "false"
    env["DAILY_ONLY"] = ""

    cmd = [
        sys.executable,
        str(ROOT / "scripts" / "daily" / "backfill.py"),
        "--end-date",
        end_exclusive.isoformat(),
        "--days",
        str(days),
    ]
    print(
        f"[auto_backfill] run {month_key(year, month)}: "
        f"dates={start.isoformat()}..{(end_exclusive - timedelta(days=1)).isoformat()} days={days}"
    )
    print("[auto_backfill] command: " + " ".join(cmd))

    returncode = 0
    error = None
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env, timeout=60 * 60, check=False)
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        returncode = 124
        error = "backfill timed out after 60 minutes"
        print(f"[auto_backfill] {error}")
    except Exception as exc:  # noqa: BLE001
        returncode = 1
        error = str(exc)
        print(f"[auto_backfill] failed to run backfill: {error}")

    after = {p for p in (STATIC_DIR / "daily").rglob("*") if p.is_file()} if (STATIC_DIR / "daily").exists() else set()
    new_files = list(after - before)
    compressed_count, compressed_saved = compress_images(new_files)

    result = {
        "end_date": end_exclusive.isoformat(),
        "days": days,
        "returncode": returncode,
        "error": error,
        "new_files": len(new_files),
        "compressed_files": compressed_count,
        "compressed_bytes_saved": compressed_saved,
    }
    return returncode, result


def summarize(state: dict) -> str:
    parts = []
    for key in sorted(state.get("months", {})):
        info = state["months"][key]
        parts.append(
            f"{key}={info.get('status')} attempts={info.get('attempts', 0)} "
            f"missing={len(info.get('missing_dates', []))}"
        )
    return "; ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description="Automatically backfill one month of historical daily content")
    parser.add_argument("--year", type=int, default=int(os.environ.get("AUTO_BACKFILL_YEAR", TARGET_YEAR_DEFAULT)))
    parser.add_argument("--force", action="store_true", help="ignore same-day guard")
    parser.add_argument("--status-only", action="store_true", help="print progress and exit without changes")
    parser.add_argument("--dry-run", action="store_true", help="show the next month without running backfill")
    args = parser.parse_args()

    today = today_local()
    state = load_state(args.year, today)

    if args.status_only:
        print(f"[auto_backfill] year={args.year} today={today.isoformat()}")
        print(summarize(state))
        return 0

    pending = [
        key
        for key in sorted(state["months"])
        if state["months"][key].get("status") == "pending"
    ]

    if not pending:
        state["updated_at"] = now_local().isoformat(timespec="seconds")
        state["completed"] = True
        state["total_static_bytes"] = static_bytes()
        save_json(STATE_PATH, state)
        print("[auto_backfill] all 2026 months are complete or recorded with gaps; nothing to do.")
        print(summarize(state))
        return 0

    if not args.force and same_day_guard(state):
        print("[auto_backfill] already ran today (Asia/Shanghai); scheduled run will skip until tomorrow.")
        return 0

    current_size = static_bytes()
    state["total_static_bytes"] = current_size
    if current_size >= STATIC_PAUSE_BYTES:
        state["paused_reason"] = (
            f"static/daily is {current_size / 1024 / 1024:.1f}MB, "
            f"above {STATIC_PAUSE_BYTES / 1024 / 1024:.0f}MB guard"
        )
        state["updated_at"] = now_local().isoformat(timespec="seconds")
        save_json(STATE_PATH, state)
        print(f"[auto_backfill] paused: {state['paused_reason']}")
        return 0
    state.pop("paused_reason", None)

    key = pending[0]
    month = int(key.split("-")[1])
    if args.dry_run:
        start = month_start(args.year, month)
        end_exclusive = min(next_month_start(args.year, month), today + timedelta(days=1))
        print(
            f"[auto_backfill] dry-run: would backfill {key} "
            f"({start.isoformat()}..{(end_exclusive - timedelta(days=1)).isoformat()}, "
            f"days={(end_exclusive - start).days}, attempts={state['months'][key].get('attempts', 0)})"
        )
        print(summarize(state))
        return 0

    started_at = now_local()
    state["last_attempt_at"] = started_at.isoformat(timespec="seconds")
    state["last_month"] = key
    state["completed"] = False
    entry = state["months"][key]
    entry["attempts"] = int(entry.get("attempts", 0)) + 1
    entry["last_attempt_at"] = state["last_attempt_at"]
    state["updated_at"] = state["last_attempt_at"]
    save_json(STATE_PATH, state)

    print(
        f"[auto_backfill] selected {key} attempt {entry['attempts']}/{MAX_ATTEMPTS}; "
        f"static_before={current_size / 1024 / 1024:.1f}MB"
    )

    returncode, result = run_month(args.year, month, today)
    entry.update(missing_for_month(args.year, month, today))

    if not entry["missing_dates"]:
        entry["status"] = "done"
    elif entry["attempts"] >= MAX_ATTEMPTS:
        entry["status"] = "done_with_gaps"
    else:
        entry["status"] = "pending"

    state["updated_at"] = now_local().isoformat(timespec="seconds")
    state["total_static_bytes"] = static_bytes()
    state["last_result"] = {
        "month": key,
        **result,
        "missing_wallpaper": entry["missing_wallpaper"],
        "missing_video": entry["missing_video"],
        "missing_dates": entry["missing_dates"],
        "status": entry["status"],
    }
    done_states = {"done", "done_with_gaps"}
    state["completed"] = all(
        state["months"][k].get("status") in done_states for k in state["months"]
    )
    save_json(STATE_PATH, state)

    print(
        f"[auto_backfill] finished {key}: status={entry['status']} "
        f"missing={len(entry['missing_dates'])} "
        f"static_after={state['total_static_bytes'] / 1024 / 1024:.1f}MB"
    )
    print(summarize(state))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())