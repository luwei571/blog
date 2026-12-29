from __future__ import annotations

import json
import os
import urllib.parse
from datetime import datetime, timedelta

from common import (
    CONTENT_DIR,
    STATIC_DIR,
    clean_text,
    download_image,
    first_dict_value,
    get_json,
    request,
    write_front_matter,
)


def _apod_source(date_obj: datetime, dest_dir):
    api_key = os.environ.get("NASA_API_KEY") or "DEMO_KEY"
    candidates = [
        date_obj.strftime("%Y-%m-%d"),
        (date_obj - timedelta(days=1)).strftime("%Y-%m-%d"),
    ]
    data = None
    for d in candidates:
        url = f"https://api.nasa.gov/planetary/apod?api_key={urllib.parse.quote(api_key)}&date={d}&thumbs=true"
        try:
            data = get_json(url, timeout=15, retries=1)
            break
        except Exception:
            continue
    if not isinstance(data, dict):
        return None

    apod_date = str(data.get("date") or candidates[0])
    try:
        page_date = apod_date.replace("-", "")[2:]
        link = f"https://apod.nasa.gov/apod/ap{page_date}.html"
    except Exception:
        link = "https://apod.nasa.gov/apod/astropix.html"

    title = clean_text(data.get("title"))
    explanation = clean_text(data.get("explanation"), 420)
    media_type = str(data.get("media_type") or "").lower()
    copyright_text = clean_text(data.get("copyright"))
    base = {
        "name": "NASA APOD",
        "title": title,
        "link": link,
        "description": explanation,
    }

    if media_type == "image":
        if copyright_text:
            base.update(
                {
                    "image": "",
                    "credit": copyright_text,
                    "license": "版权归原作者所有，仅展示标题与来源链接",
                }
            )
            return base
        image_url = data.get("url") or ""
        if image_url:
            try:
                image_path = download_image(
                    image_url,
                    dest_dir,
                    f"nasa-apod-{apod_date}",
                    allowed_hosts=["nasa.gov"],
                    max_bytes=8 * 1024 * 1024,
                )
                base.update(
                    {
                        "image": image_path,
                        "credit": "NASA APOD",
                        "license": "公有领域（NASA）",
                    }
                )
                return base
            except Exception as exc:  # noqa: BLE001
                print(f"[wallpaper] NASA image skipped: {exc}")
        base.update(
            {
                "image": "",
                "credit": "NASA APOD",
                "license": "公有领域（NASA）",
            }
        )
        return base

    base.update(
        {
            "image": "",
            "credit": copyright_text or "NASA",
            "license": "NASA APOD",
            "description": (explanation + "（今日为视频/其他媒体，请前往 APOD 页面查看）").strip(),
        }
    )
    return base


def _wikimedia_source(date_obj: datetime, dest_dir):
    yyyy, mm, dd = date_obj.strftime("%Y"), date_obj.strftime("%m"), date_obj.strftime("%d")
    feed_url = f"https://api.wikimedia.org/feed/v1/wikipedia/commons/featured/{yyyy}/{mm}/{dd}"
    data = get_json(feed_url, timeout=25, retries=2)
    image = data.get("image") if isinstance(data, dict) else None
    if not isinstance(image, dict):
        return None

    title = clean_text(image.get("title")).replace("File:", "")
    if not title:
        return None

    file_page = image.get("file_page") or ""
    feed_desc = image.get("description")
    if isinstance(feed_desc, dict):
        feed_desc = feed_desc.get("text")
    description = clean_text(feed_desc, 360)
    thumb = image.get("thumbnail") or {}
    image_url = thumb.get("source") if isinstance(thumb, dict) else ""

    credit = "Wikimedia Commons 作者"
    license_name = "见原页面"
    license_url = ""
    link = file_page
    full_title = image.get("title") or f"File:{title}"

    # Commons API gives a larger thumbnail plus author/license metadata.
    try:
        query = urllib.parse.urlencode(
            {
                "action": "query",
                "format": "json",
                "prop": "imageinfo",
                "iiprop": "url|extmetadata",
                "iiurlwidth": "1600",
                "titles": full_title,
            }
        )
        commons = get_json(
            "https://commons.wikimedia.org/w/api.php?" + query,
            timeout=25,
            retries=2,
        )
        page = first_dict_value((commons.get("query") or {}).get("pages") or {})
        info = None
        if isinstance(page, dict):
            imageinfo = page.get("imageinfo")
            if isinstance(imageinfo, list) and imageinfo:
                info = imageinfo[0]
        if isinstance(info, dict):
            image_url = info.get("thumburl") or info.get("url") or image_url
            link = info.get("descriptionurl") or link
            extmeta = info.get("extmetadata") or {}

            def meta(key: str) -> str:
                item = extmeta.get(key)
                if isinstance(item, dict):
                    return clean_text(item.get("value"))
                return ""

            artist = meta("Artist") or meta("Credit")
            if artist:
                credit = artist
            license_name = meta("LicenseShortName") or license_name
            license_url = meta("LicenseUrl")
            long_desc = meta("ImageDescription")
            if long_desc:
                description = clean_text(long_desc, 360)
    except Exception as exc:  # noqa: BLE001
        print(f"[wallpaper] Wikimedia metadata fallback: {exc}")

    image_path = ""
    if image_url:
        try:
            image_path = download_image(
                image_url,
                dest_dir,
                f"wikimedia-potd-{date_obj.strftime('%Y-%m-%d')}",
                allowed_hosts=["upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org"],
                max_bytes=8 * 1024 * 1024,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[wallpaper] Wikimedia image skipped: {exc}")

    license_text = license_name + (f" ({license_url})" if license_url else "")
    return {
        "name": "Wikimedia POTD",
        "title": title,
        "image": image_path,
        "credit": credit,
        "license": license_text,
        "link": link or f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(full_title)}",
        "description": description,
    }


def _wikimedia_potd_date_source(date_obj: datetime, dest_dir):
    """Resolve Commons Picture of the Day for a specific date via Template:Potd."""
    key = date_obj.strftime("%Y-%m-%d")
    query = urllib.parse.urlencode(
        {
            "action": "parse",
            "format": "json",
            "page": f"Template:Potd/{key}",
            "prop": "images",
        }
    )
    parsed = get_json("https://commons.wikimedia.org/w/api.php?" + query, timeout=30, retries=1)
    page = parsed.get("parse") if isinstance(parsed, dict) else None
    images = (page or {}).get("images") or []
    file_title = None
    for item in images:
        if isinstance(item, str) and item.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            file_title = item if item.startswith("File:") else f"File:{item}"
            break
    if not file_title:
        return None

    info_query = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": "1600",
            "titles": file_title,
        }
    )
    commons = get_json("https://commons.wikimedia.org/w/api.php?" + info_query, timeout=30, retries=1)
    info_page = first_dict_value((commons.get("query") or {}).get("pages") or {})
    info = None
    if isinstance(info_page, dict):
        imageinfo = info_page.get("imageinfo")
        if isinstance(imageinfo, list) and imageinfo:
            info = imageinfo[0]
    if not isinstance(info, dict):
        return None

    title = clean_text(file_title).replace("File:", "")
    image_url = info.get("thumburl") or info.get("url") or ""
    link = info.get("descriptionurl") or "https://commons.wikimedia.org/wiki/File:" + urllib.parse.quote(title)
    extmeta = info.get("extmetadata") or {}

    def meta(name: str) -> str:
        item = extmeta.get(name)
        if isinstance(item, dict):
            return clean_text(item.get("value"))
        return ""

    credit = meta("Artist") or meta("Credit") or "Wikimedia Commons 作者"
    license_name = meta("LicenseShortName") or "见原页面"
    license_url = meta("LicenseUrl")
    description = clean_text(meta("ImageDescription"), 360)

    image_path = ""
    if image_url:
        try:
            image_path = download_image(
                image_url,
                dest_dir,
                f"wikimedia-potd-{key}",
                allowed_hosts=["upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org"],
                max_bytes=8 * 1024 * 1024,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[wallpaper] Wikimedia POTD image skipped: {exc}")

    license_text = license_name + (f" ({license_url})" if license_url else "")
    return {
        "name": "Wikimedia POTD",
        "title": title,
        "image": image_path,
        "credit": credit,
        "license": license_text,
        "link": link,
        "description": description,
    }


def _wikimedia_commons_source(date_obj: datetime, dest_dir):
    """Fallback when the Wikimedia featured-feed endpoint is unavailable."""
    query = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "categorymembers",
            "gcmtitle": "Category:Featured pictures on Wikimedia Commons",
            "gcmtype": "file",
            "gcmsort": "timestamp",
            "gcmdir": "desc",
            "gcmlimit": "1",
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": "1600",
        }
    )
    commons = get_json("https://commons.wikimedia.org/w/api.php?" + query, timeout=30, retries=2)
    page = first_dict_value((commons.get("query") or {}).get("pages") or {})
    if not isinstance(page, dict):
        return None
    info = None
    imageinfo = page.get("imageinfo")
    if isinstance(imageinfo, list) and imageinfo:
        info = imageinfo[0]
    if not isinstance(info, dict):
        return None

    title = clean_text(page.get("title")).replace("File:", "")
    image_url = info.get("thumburl") or info.get("url") or ""
    link = info.get("descriptionurl") or ""
    extmeta = info.get("extmetadata") or {}

    def meta(key: str) -> str:
        item = extmeta.get(key)
        if isinstance(item, dict):
            return clean_text(item.get("value"))
        return ""

    credit = meta("Artist") or meta("Credit") or "Wikimedia Commons 作者"
    license_name = meta("LicenseShortName") or "见原页面"
    license_url = meta("LicenseUrl")
    description = clean_text(meta("ImageDescription"), 360)

    image_path = ""
    if image_url:
        try:
            image_path = download_image(
                image_url,
                dest_dir,
                f"wikimedia-featured-{date_obj.strftime('%Y-%m-%d')}",
                allowed_hosts=["upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org"],
                max_bytes=8 * 1024 * 1024,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[wallpaper] Wikimedia fallback image skipped: {exc}")

    license_text = license_name + (f" ({license_url})" if license_url else "")
    return {
        "name": "Wikimedia Commons 精选图片",
        "title": title,
        "image": image_path,
        "credit": credit,
        "license": license_text,
        "link": link or "https://commons.wikimedia.org/wiki/Commons:Featured_pictures",
        "description": description or "今日 Wikimedia POTD 接口暂不可用，回退到 Commons 最新精选图片。",
    }


def _bing_source():
    try:
        data = get_json(
            "https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=1&mkt=zh-CN",
            timeout=15,
            retries=1,
        )
        image = first_dict_value(data.get("images") if isinstance(data, dict) else None)
        if not isinstance(image, dict):
            return None
        title = clean_text(image.get("title"))
        copyright_text = clean_text(image.get("copyright"))
        return {
            "name": "Bing 每日壁纸",
            "title": title,
            "image": "",
            "credit": copyright_text or "Microsoft Bing",
            "license": "版权归原作者/Microsoft 所有，仅提供官方入口",
            "link": "https://www.bing.com/",
            "description": "Bing 每日壁纸，如需查看或下载请前往 Bing 官方页面。",
        }
    except Exception:
        return None


def fetch(date_str: str, force: bool = False, historical: bool = False) -> tuple[str, str]:
    post_path = CONTENT_DIR / "daily" / "wallpaper" / f"{date_str}.md"
    if post_path.exists() and not force:
        return "skipped", f"already exists: {post_path.name}"

    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    assets_rel = f"daily/wallpaper/{date_str}"
    dest_dir = STATIC_DIR / assets_rel

    sources = []
    for getter in (_wikimedia_source, _wikimedia_potd_date_source, _apod_source):
        try:
            source = getter(date_obj, dest_dir)
            if source:
                sources.append(source)
                if source.get("image"):
                    # One actual historical image is enough; avoid waiting on slower backup APIs.
                    break
        except Exception as exc:  # noqa: BLE001
            print(f"[wallpaper] {getter.__name__} failed: {exc}")

    # The generic Commons fallback is only appropriate for today's page, not historical backfill.
    if not historical and not any(s.get("image") for s in sources):
        try:
            source = _wikimedia_commons_source(date_obj, dest_dir)
            if source:
                sources.append(source)
        except Exception as exc:  # noqa: BLE001
            print(f"[wallpaper] _wikimedia_commons_source failed: {exc}")

    bing = _bing_source()
    if bing and not historical:
        # Keep Bing as a link-only source to avoid redistributing copyrighted images.
        sources.append(bing)

    if not sources:
        return "warning", "no wallpaper source available"

    image_count = sum(1 for s in sources if s.get("image"))
    names = "、".join(s["name"] for s in sources)
    front_matter = {
        "title": f"每日壁纸 · {date_str}",
        "date": f"{date_str}T08:05:00+08:00",
        "type": "wallpaper",
        "categories": ["每日壁纸"],
        "tags": ["每日壁纸", "壁纸"],
        "description": f"今日壁纸来自 {names}。",
        "searchHidden": True,
        "sources": sources,
    }
    write_front_matter(post_path, front_matter)
    return "ok", f"{len(sources)} sources, {image_count} images"