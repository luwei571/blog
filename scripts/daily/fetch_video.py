from __future__ import annotations

import re
import urllib.parse

from common import (
    CONTENT_DIR,
    DATA_DIR,
    STATIC_DIR,
    clean_text,
    download_image,
    first_dict_value,
    get_json,
    now_local,
    save_json,
    write_front_matter,
)

VIDEO_EXTENSIONS = (".webm", ".ogv", ".mp4", ".mov", ".m4v")


def _pick_video_file(images: list) -> str | None:
    for item in images or []:
        if isinstance(item, str) and item.lower().endswith(VIDEO_EXTENSIONS):
            return item if item.startswith("File:") else f"File:{item}"
    return None


def fetch(date_str: str, force: bool = False, historical: bool = False) -> tuple[str, str]:
    post_path = CONTENT_DIR / "daily" / "video" / f"{date_str}.md"
    if post_path.exists() and not force:
        return "skipped", f"already exists: {post_path.name}"

    query = urllib.parse.urlencode(
        {
            "action": "parse",
            "format": "json",
            "page": f"Template:Motd/{date_str}",
            "prop": "images",
            "redirects": "1",
        }
    )
    parsed = get_json("https://commons.wikimedia.org/w/api.php?" + query, timeout=30, retries=2)
    page = parsed.get("parse") if isinstance(parsed, dict) else None
    images = (page or {}).get("images") or []
    file_title = _pick_video_file(images)
    if not file_title:
        return "skipped", "no video on this date (audio or missing)"

    info_query = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "prop": "imageinfo",
            "iiprop": "url|mime|size|extmetadata",
            "iiurlwidth": "960",
            "titles": file_title,
        }
    )
    commons = get_json("https://commons.wikimedia.org/w/api.php?" + info_query, timeout=30, retries=2)
    info_page = first_dict_value((commons.get("query") or {}).get("pages") or {})
    info = None
    if isinstance(info_page, dict):
        imageinfo = info_page.get("imageinfo")
        if isinstance(imageinfo, list) and imageinfo:
            info = imageinfo[0]
    if not isinstance(info, dict):
        return "warning", "video metadata unavailable"

    mime = str(info.get("mime") or "").lower()
    if not mime.startswith("video/"):
        return "skipped", f"not a video file ({mime or 'unknown mime'})"

    video_url = str(info.get("url") or "")
    if not video_url:
        return "warning", "video URL unavailable"

    # Prefer a mid-resolution transcoded derivative over the often huge original file.
    try:
        vquery = urllib.parse.urlencode(
            {
                "action": "query",
                "format": "json",
                "prop": "videoinfo",
                "viprop": "url|mime|size|derivatives",
                "titles": file_title,
            }
        )
        vdata = get_json("https://commons.wikimedia.org/w/api.php?" + vquery, timeout=30, retries=1)
        vpage = first_dict_value((vdata.get("query") or {}).get("pages") or {})
        vinfo = None
        if isinstance(vpage, dict):
            videoinfo = vpage.get("videoinfo")
            if isinstance(videoinfo, list) and videoinfo:
                vinfo = videoinfo[0]
        derivatives = vinfo.get("derivatives") if isinstance(vinfo, dict) else None
        choices = []
        for item in derivatives or []:
            if not isinstance(item, dict):
                continue
            src = str(item.get("src") or item.get("url") or "")
            typ = str(item.get("type") or "")
            if not src or not typ.lower().startswith("video/"):
                continue
            if ".m3u8" in src.lower() or "mpegurl" in typ.lower():
                continue
            try:
                height = int(item.get("height") or 0)
            except (TypeError, ValueError):
                height = 0
            choices.append((height, typ.split(";")[0].strip().lower(), src))
        if choices:
            # Highest resolution at or below 720p; fall back to the lowest available derivative.
            under = [c for c in choices if 0 < c[0] <= 720]
            if under:
                picked = max(under, key=lambda c: c[0])
            else:
                picked = min(choices, key=lambda c: c[0] or 99999)
            _, mime, video_url = picked
    except Exception as exc:  # noqa: BLE001
        print(f"[video] derivative lookup skipped: {exc}")

    title = clean_text(file_title).replace("File:", "")
    title = re.sub(r"\.(webm|ogv|mp4|mov|m4v)$", "", title, flags=re.I).replace("_", " ").strip()
    page_url = info.get("descriptionurl") or "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(file_title.replace(" ", "_"))
    extmeta = info.get("extmetadata") or {}

    def meta(name: str) -> str:
        item = extmeta.get(name)
        if isinstance(item, dict):
            return clean_text(item.get("value"))
        return ""

    credit = meta("Artist") or meta("Credit") or "Wikimedia Commons 作者"
    license_name = meta("LicenseShortName") or "见原文件页"
    license_url = meta("LicenseUrl")
    license_text = license_name + (f" ({license_url})" if license_url else "")
    description = clean_text(meta("ImageDescription"), 500)

    poster = ""
    thumb_url = str(info.get("thumburl") or "")
    if thumb_url:
        try:
            poster = download_image(
                thumb_url,
                STATIC_DIR / "daily" / "video" / date_str,
                f"poster-{date_str}",
                allowed_hosts=["upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org"],
                max_bytes=2 * 1024 * 1024,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[video] poster skipped: {exc}")

    size = info.get("size")
    size_mb = round(size / 1024 / 1024, 1) if isinstance(size, (int, float)) and size > 0 else None
    video = {
        "name": "Wikimedia Commons Media of the Day",
        "title": title,
        "file": file_title,
        "page_url": page_url,
        "video_url": video_url,
        "poster": poster,
        "mime": mime,
        "size_mb": size_mb,
        "credit": credit,
        "license": license_text,
        "description": description,
    }
    front_matter = {
        "title": f"每日视频 · {date_str}",
        "date": f"{date_str}T08:10:00+08:00",
        "type": "video",
        "categories": ["每日视频"],
        "tags": ["每日视频", "视频"],
        "description": f"今日视频来自 Wikimedia Commons Media of the Day：{title}。",
        "searchHidden": True,
        "video": video,
    }
    write_front_matter(post_path, front_matter)

    save_json(
        DATA_DIR / "daily" / "video_latest.json",
        {
            "updated_at": now_local().isoformat(timespec="seconds"),
            "date": date_str,
            "video": video,
        },
    )
    return "ok", f"1 video ({mime})"


if __name__ == "__main__":
    import sys

    date = sys.argv[1] if len(sys.argv) > 1 else now_local().strftime("%Y-%m-%d")
    print(fetch(date, force="--force" in sys.argv))