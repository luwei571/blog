from __future__ import annotations

import urllib.parse
from datetime import datetime

from common import CONTENT_DIR, clean_text, get_json, write_front_matter


def _extract_items(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("events", "selected", "all", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


def _page_url(page: dict, lang: str, title: str) -> str:
    urls = page.get("content_urls")
    if isinstance(urls, dict):
        desktop = urls.get("desktop")
        if isinstance(desktop, dict) and desktop.get("page"):
            return str(desktop["page"])
        mobile = urls.get("mobile")
        if isinstance(mobile, dict) and mobile.get("page"):
            return str(mobile["page"])
    if page.get("url"):
        return str(page["url"])
    return f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"


def _year_label(year) -> str:
    try:
        y = int(year)
    except (TypeError, ValueError):
        return str(year)
    if y < 0:
        return f"公元前 {abs(y)} 年"
    return f"{y} 年"


def fetch(date_str: str, force: bool = False, historical: bool = False) -> tuple[str, str]:
    post_path = CONTENT_DIR / "daily" / "today" / f"{date_str}.md"
    if post_path.exists() and not force:
        return "skipped", f"already exists: {post_path.name}"

    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    mm, dd = date_obj.strftime("%m"), date_obj.strftime("%d")

    events = []
    source_lang = "zh"
    last_error = None
    attempts = [
        ("zh", "events"),
        ("zh", "selected"),
        ("zh", "all"),
        ("en", "events"),
        ("en", "selected"),
    ]
    for lang, kind in attempts:
        url = f"https://api.wikimedia.org/feed/v1/wikipedia/{lang}/onthisday/{kind}/{mm}/{dd}"
        try:
            payload = get_json(url, timeout=25, retries=2)
            items = _extract_items(payload)
            if items:
                events = items
                source_lang = lang
                break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue

    if not events:
        return "warning", f"Wikimedia onthisday unavailable: {last_error}"

    cleaned = []
    seen = set()
    for item in events:
        if not isinstance(item, dict):
            continue
        year = item.get("year")
        text = clean_text(item.get("text"), 320)
        if year is None or not text:
            continue
        key = (str(year), text[:80])
        if key in seen:
            continue
        seen.add(key)
        pages = item.get("pages")
        links = []
        if isinstance(pages, list):
            for page in pages[:2]:
                if not isinstance(page, dict):
                    continue
                title = clean_text(page.get("title"))
                if not title:
                    continue
                links.append(
                    {
                        "title": title,
                        "url": _page_url(page, source_lang, title),
                    }
                )
        cleaned.append(
            {
                "year": int(year) if str(year).lstrip("-").isdigit() else str(year),
                "year_label": _year_label(year),
                "text": text,
                "links": links,
            }
        )

    if not cleaned:
        return "warning", "Wikimedia onthisday returned no usable events"

    cleaned.sort(key=lambda e: (int(e["year"]) if isinstance(e["year"], int) else 0))
    if len(cleaned) > 8:
        indexes = []
        last_index = len(cleaned) - 1
        for i in range(8):
            idx = round(i * last_index / 7)
            if idx not in indexes:
                indexes.append(idx)
        selected = [cleaned[i] for i in indexes]
    else:
        selected = cleaned

    month, day = date_obj.month, date_obj.day
    front_matter = {
        "title": f"历史上的今天 · {month}月{day}日",
        "date": f"{date_str}T08:05:00+08:00",
        "type": "today",
        "categories": ["历史上的今天"],
        "tags": ["历史上的今天", "历史"],
        "description": f"{month} 月 {day} 日的历史事件，共整理 {len(selected)} 条。",
        "searchHidden": True,
        "source_lang": source_lang,
        "source_url": f"https://{source_lang}.wikipedia.org/wiki/{month}月{day}日",
        "events": selected,
    }
    write_front_matter(post_path, front_matter)
    return "ok", f"{len(selected)} events ({source_lang})"