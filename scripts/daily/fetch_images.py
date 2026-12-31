from __future__ import annotations

import html
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta

from common import (
    CONTENT_DIR,
    DATA_DIR,
    STATIC_DIR,
    clean_text,
    download_image,
    first_dict_value,
    get_json,
    get_text,
    load_json,
    now_local,
    save_json,
    write_front_matter,
)

SEEN_PATH = DATA_DIR / "daily" / "state" / "media_seen.json"
STATUS_PATH = DATA_DIR / "daily" / "images_status.json"

META_LICENSE_BY = "CC BY 4.0"
MET_LICENSE = "CC0 1.0（The Met Open Access）"
AIC_LICENSE = "CC0 1.0（Art Institute of Chicago）"
CMA_LICENSE = "CC0 1.0（Cleveland Museum of Art）"
SMITHSONIAN_LICENSE = "CC0 1.0（Smithsonian Open Access）"


class SkipSource(Exception):
    """Source has nothing new or is intentionally unavailable for this run."""


@dataclass(frozen=True)
class ImageSource:
    key: str
    name: str
    category: str
    weekdays: frozenset[int] | None
    fetcher: object
    arg: object = None


def _meta_map(page: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for tag in re.findall(r"<meta\b[^>]*>", page or "", flags=re.I):
        attrs = {k.lower(): html.unescape(v) for k, v in re.findall(r'([\w:-]+)=["\']([^"\']*)["\']', tag)}
        key = attrs.get("property") or attrs.get("name")
        content = attrs.get("content")
        if key and content and key not in result:
            result[key.lower()] = content
    return result


def _rss_items(text: str) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SkipSource(f"RSS 解析失败: {exc}") from exc
    items: list[dict[str, str]] = []
    for item in root.iter():
        if item.tag.split("}")[-1].lower() != "item":
            continue
        row: dict[str, str] = {}
        for child in list(item):
            tag = child.tag.split("}")[-1].lower()
            if tag in ("title", "link", "description", "pubdate", "guid"):
                row[tag] = child.text or ""
        if row.get("title"):
            items.append(row)
    return items


def _candidate(
    source_key: str,
    name: str,
    category: str,
    title: str,
    image_url: str,
    link: str,
    credit: str,
    license_text: str,
    description: str,
    allowed_hosts: list[str] | None,
    dedupe: str,
    headers: dict | None = None,
) -> dict:
    clean_title = clean_text(title) or f"{name} 图片"
    clean_desc = clean_text(description, 420)
    return {
        "source_key": source_key,
        "name": name,
        "category": category,
        "title": clean_title,
        "display_title": clean_title[:80],
        "description": clean_desc,
        "display_desc": clean_text(clean_desc, 180),
        "image_url": image_url,
        "link": link,
        "credit": clean_text(credit) or name,
        "license": clean_text(license_text),
        "allowed_hosts": allowed_hosts,
        "dedupe": dedupe,
        "headers": headers or {},
    }


def _fetch_rss(date_obj: datetime, date_str: str, source: ImageSource, *, feed_url: str, credit: str, license_text: str, allowed_hosts: list[str]) -> list[dict]:
    text = get_text(
        feed_url,
        headers={"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"},
        timeout=25,
        retries=2,
    )
    rows: list[dict] = []
    for item in _rss_items(text)[:10]:
        desc = item.get("description", "")
        match = re.search(r'<img[^>]+src=["\']([^"\']+)', desc, flags=re.I)
        if not match:
            continue
        image_url = html.unescape(match.group(1)).strip()
        # RSS descriptions embed tiny news thumbnails; switch to the ~1200px screen version.
        if source.key == "hubble":
            image_url = image_url.replace("/archives/images/news/", "/archives/images/screen/")
        elif source.key == "eso":
            image_url = image_url.replace("/images/news/", "/images/screen/")
        link = (item.get("link") or item.get("guid") or "").strip()
        title = clean_text(item.get("title"))
        if image_url.startswith("//"):
            image_url = "https:" + image_url
        elif image_url.startswith("http://"):
            image_url = "https://" + image_url[len("http://"):]
        if link.startswith("//"):
            link = "https:" + link
        if not image_url or not link or not title:
            continue
        rows.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                link,
                credit,
                license_text,
                desc,
                allowed_hosts,
                f"{source.key}:{link}",
            )
        )
        if len(rows) >= 6:
            break
    if not rows:
        raise SkipSource("RSS 中没有可用图片")
    return rows


def fetch_apod(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    api_key = os.environ.get("NASA_API_KEY") or "DEMO_KEY"
    for offset in (0, 1):
        day = (date_obj - timedelta(days=offset)).strftime("%Y-%m-%d")
        url = "https://api.nasa.gov/planetary/apod?" + urllib.parse.urlencode(
            {"api_key": api_key, "date": day, "thumbs": "true"}
        )
        try:
            data = get_json(url, timeout=25, retries=1)
        except Exception:
            continue
        if not isinstance(data, dict) or str(data.get("media_type") or "").lower() != "image":
            continue
        if clean_text(data.get("copyright")):
            continue
        image_url = str(data.get("hdurl") or data.get("url") or "").strip()
        if not image_url or not re.search(r"\.(jpe?g|png|webp)(\?|$)", image_url, flags=re.I):
            continue
        title = clean_text(data.get("title")) or "NASA APOD"
        description = clean_text(data.get("explanation"), 420)
        page = f"https://apod.nasa.gov/apod/ap{day[2:].replace('-', '')}.html"
        return [
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                page,
                "NASA APOD",
                "公有领域（NASA；仅使用无版权标注图片）",
                description,
                ["nasa.gov", "apod.nasa.gov"],
                f"apod:{day}",
            )
        ]
    raise SkipSource("APOD 今日为视频、版权图片或接口不可用")


def fetch_earth(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    listing_url = "https://science.nasa.gov/earth/earth-observatory/image-of-the-day/"
    listing = get_text(listing_url, timeout=25, retries=2)
    match = re.search(
        r'<a\s+href="(https://science\.nasa\.gov/earth/earth-observatory/[^"]+)"[^>]*class="[^"]*hds-content-card[^"]*"',
        listing,
        flags=re.I,
    )
    if not match:
        match = re.search(
            r'<a\s+href="(https://science\.nasa\.gov/earth/earth-observatory/[^"/]+/)"[^>]*>',
            listing,
            flags=re.I,
        )
    if not match:
        raise SkipSource("NASA Earth Observatory 未找到今日图片")
    item_url = html.unescape(match.group(1))
    item_html = get_text(item_url, timeout=25, retries=2)
    meta = _meta_map(item_html)
    title = meta.get("og:title", "").split(" - NASA Science")[0].strip()
    description = meta.get("og:description", "")
    image_url = html.unescape(meta.get("og:image", "")).strip()
    if not image_url:
        raise SkipSource("NASA Earth Observatory 缺少主图")
    if "_th.jpg" in image_url:
        image_url = image_url.split("?")[0].replace("_th.jpg", "_lrg.jpg")
    return [
        _candidate(
            source.key,
            source.name,
            source.category,
            title or "NASA Earth Observatory Image of the Day",
            image_url,
            item_url,
            "NASA Earth Observatory",
            "公有领域（NASA Earth Observatory，按原页面说明）",
            description,
            ["assets.science.nasa.gov", "science.nasa.gov"],
            f"earth:{item_url}",
        )
    ]


def fetch_hubble(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    return _fetch_rss(
        date_obj,
        date_str,
        source,
        feed_url="https://esahubble.org/images/feed/",
        credit="ESA/Hubble",
        license_text=META_LICENSE_BY,
        allowed_hosts=["cdn.esahubble.org", "esahubble.org"],
    )


def fetch_eso(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    return _fetch_rss(
        date_obj,
        date_str,
        source,
        feed_url="https://www.eso.org/public/images/potw/feed/",
        credit="ESO",
        license_text=META_LICENSE_BY,
        allowed_hosts=["cdn.eso.org", "eso.org"],
    )


def _met_queries() -> list[str]:
    return ["painting", "landscape", "portrait", "sculpture", "decorative arts", "photograph"]


def fetch_met(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    query = _met_queries()[date_obj.toordinal() % len(_met_queries())]
    base_offset = (date_obj.toordinal() * 17) % 200
    offsets = [base_offset, 0, 40, 80, 120, 20]
    rows: list[dict] = []
    for offset in offsets:
        search_url = "https://collectionapi.metmuseum.org/public/collection/v1.1/search?" + urllib.parse.urlencode(
            {"hasImages": "true", "isPublicDomain": "true", "q": query, "limit": "12", "offset": offset}
        )
        data = get_json(
            search_url,
            headers={"Accept": "application/json", "User-Agent": "blog.sceau.de-daily/1.0 (https://blog.sceau.de/)"},
            timeout=25,
            retries=2,
        )
        ids = data.get("objectIDs") if isinstance(data, dict) else None
        for oid in (ids or [])[:10]:
            try:
                obj = get_json(f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}", timeout=20, retries=1)
            except Exception:
                continue
            if not isinstance(obj, dict) or not obj.get("isPublicDomain"):
                continue
            image_url = str(obj.get("primaryImageSmall") or obj.get("primaryImage") or "").strip()
            if not image_url:
                continue
            title = clean_text(obj.get("title")) or f"The Met #{oid}"
            artist = clean_text(obj.get("artistDisplayName")) or "佚名"
            date = clean_text(obj.get("objectDate"))
            medium = clean_text(obj.get("medium"))
            desc = "，".join(x for x in [artist, date, medium] if x)
            rows.append(
                _candidate(
                    source.key,
                    source.name,
                    source.category,
                    title,
                    image_url,
                    str(obj.get("objectURL") or f"https://www.metmuseum.org/art/collection/search/{oid}"),
                    artist,
                    MET_LICENSE,
                    desc,
                    ["images.metmuseum.org", "www.metmuseum.org"],
                    f"met:{oid}",
                )
            )
            if len(rows) >= 4:
                break
        if rows:
            break
    if not rows:
        raise SkipSource("The Met 本次检索没有可用公有领域图片")
    return rows


def fetch_aic(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    queries = ["painting", "portrait", "landscape", "sculpture", "print", "textile"]
    query = queries[date_obj.toordinal() % len(queries)]
    page = (date_obj.toordinal() % 20) + 1
    search_url = "https://api.artic.edu/api/v1/artworks/search?" + urllib.parse.urlencode(
        {
            "q": query,
            "query[term][is_public_domain]": "true",
            "limit": "20",
            "page": str(page),
            "fields": "id,title,image_id,artist_display,date_display,department_title,is_public_domain",
        }
    )
    data = get_json(
        search_url,
        headers={
            "Accept": "application/json",
            "AIC-User-Agent": "Pianke daily image bot (https://blog.sceau.de/)",
            "User-Agent": "blog.sceau.de-daily/1.0 (https://blog.sceau.de/)",
        },
        timeout=25,
        retries=2,
    )
    rows: list[dict] = []
    for obj in (data.get("data") if isinstance(data, dict) else None) or []:
        if not isinstance(obj, dict) or not obj.get("image_id"):
            continue
        if obj.get("is_public_domain") is False:
            continue
        image_url = f"https://www.artic.edu/iiif/2/{obj['image_id']}/full/1200,/0/default.jpg"
        artist = clean_text(str(obj.get("artist_display") or "").split("\n")[0])
        desc = "，".join(x for x in [artist, clean_text(obj.get("date_display")), clean_text(obj.get("department_title"))] if x)
        rows.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                clean_text(obj.get("title")) or f"AIC #{obj.get('id')}",
                image_url,
                f"https://www.artic.edu/artworks/{obj.get('id')}",
                artist or "Art Institute of Chicago",
                AIC_LICENSE,
                desc,
                ["www.artic.edu", "api.artic.edu", "artic.edu"],
                f"aic:{obj.get('id')}",
                headers={
                    "Referer": "https://www.artic.edu/",
                    "AIC-User-Agent": "Pianke daily image bot (https://blog.sceau.de/)",
                },
            )
        )
        if len(rows) >= 4:
            break
    if not rows:
        raise SkipSource("Art Institute of Chicago 本次没有可用公有领域图片")
    return rows


def fetch_cma(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    skip = (date_obj.toordinal() * 19) % 300
    url = "https://openaccess-api.clevelandart.org/api/artworks/?" + urllib.parse.urlencode(
        {"cc0": "1", "has_image": "1", "limit": "20", "skip": skip}
    )
    data = get_json(url, timeout=25, retries=2)
    rows: list[dict] = []
    for obj in (data.get("data") if isinstance(data, dict) else None) or []:
        if not isinstance(obj, dict):
            continue
        images = obj.get("images") or {}
        web = images.get("web") or {}
        printable = images.get("print") or {}
        image_url = str(web.get("url") or "").strip()
        try:
            print_size = int(printable.get("filesize") or 0)
        except Exception:
            print_size = 0
        if printable.get("url") and 0 < print_size <= 600_000:
            image_url = str(printable.get("url"))
        if not image_url:
            continue
        title = clean_text(obj.get("title")) or f"CMA #{obj.get('id')}"
        creators = obj.get("creators") or []
        artist = clean_text(creators[0].get("description")) if creators and isinstance(creators[0], dict) else "Cleveland Museum of Art"
        culture = obj.get("culture")
        if isinstance(culture, list):
            culture = "、".join(str(x) for x in culture if x)
        desc = "，".join(x for x in [artist, clean_text(obj.get("creation_date")), clean_text(culture)] if x)
        rows.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                str(obj.get("url") or f"https://clevelandart.org/art/{obj.get('id')}"),
                artist,
                CMA_LICENSE,
                desc,
                ["openaccess-cdn.clevelandart.org", "clevelandart.org"],
                f"cma:{obj.get('id')}",
            )
        )
        if len(rows) >= 4:
            break
    if not rows:
        raise SkipSource("Cleveland Museum of Art 本次没有可用 CC0 图片")
    return rows


def fetch_smithsonian(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    api_key = os.environ.get("SMITHSONIAN_API_KEY") or "DEMO_KEY"
    terms = ["painting", "portrait", "landscape", "sculpture", "decorative art", "photograph"]
    term = terms[date_obj.toordinal() % len(terms)]
    start = (date_obj.toordinal() * 23) % 200
    query = f'CC0 AND online_media_type:"Images" AND {term}'
    url = "https://api.si.edu/openaccess/api/v1.0/search?" + urllib.parse.urlencode(
        {"q": query, "api_key": api_key, "rows": "20", "start": str(start)}
    )
    data = get_json(url, timeout=25, retries=2)
    rows = ((data.get("response") if isinstance(data, dict) else {}) or {}).get("rows") or []
    out: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        content = row.get("content") or {}
        dnr = content.get("descriptiveNonRepeating") or {}
        media = ((dnr.get("online_media") or {}).get("media") or []) if isinstance(dnr, dict) else []
        image_url = ""
        for item in media:
            if not isinstance(item, dict):
                continue
            if str(item.get("type") or "").lower() != "images":
                continue
            src = str(item.get("content") or "").strip()
            if not src:
                continue
            if src.startswith("http://"):
                src = "https://" + src[len("http://"):]
            if "ids.si.edu" in src and "max=" not in src:
                src += ("&" if "?" in src else "?") + "max=1600"
            image_url = src
            break
        if not image_url:
            continue
        title = clean_text(row.get("title") or dnr.get("title", {}).get("content"))
        freetext = content.get("freetext") or {}
        names = freetext.get("name") or []
        artist = ""
        for n in names:
            if isinstance(n, dict) and str(n.get("label") or "").lower() == "artist":
                artist = clean_text(n.get("content"))
                break
        physical = freetext.get("physicalDescription") or []
        medium = "，".join(clean_text(p.get("content")) for p in physical if isinstance(p, dict) and p.get("content"))
        desc = "，".join(x for x in [artist or "Smithsonian", medium] if x)
        link = str(dnr.get("record_link") or dnr.get("guid") or "")
        if not link:
            continue
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title or "Smithsonian Open Access",
                image_url,
                link,
                artist or str(dnr.get("data_source") or "Smithsonian"),
                SMITHSONIAN_LICENSE,
                desc,
                ["ids.si.edu", "si.edu"],
                f"smithsonian:{row.get('id') or link}",
            )
        )
        if len(out) >= 4:
            break
    if not out:
        raise SkipSource("Smithsonian Open Access 本次没有可用 CC0 图片")
    return out


def fetch_commons_category(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    category = str(source.arg or "")
    headers = {"User-Agent": "blog.sceau.de-daily/1.0 (https://blog.sceau.de/)"}

    def query_pages(cat: str) -> list[dict]:
        collected: list[dict] = []
        continuation = ""
        # Pull several pages so historical backfill has fresh candidates
        # instead of exhausting the newest 30 files after a few dates.
        for _ in range(3):
            params = {
                "action": "query",
                "format": "json",
                "generator": "categorymembers",
                "gcmtitle": cat,
                "gcmtype": "file",
                "gcmsort": "timestamp",
                "gcmdir": "desc",
                "gcmlimit": "50",
                "prop": "imageinfo",
                "iiprop": "url|mime|extmetadata",
                "iiurlwidth": "1600",
            }
            if continuation:
                params["gcmcontinue"] = continuation
            data = get_json(
                "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params),
                headers=headers,
                timeout=30,
                retries=2,
            )
            if not isinstance(data, dict):
                break
            pages = list(((data.get("query") or {}).get("pages") or {}).values())
            collected.extend(pages)
            continuation = str((data.get("continue") or {}).get("gcmcontinue") or "")
            if not continuation or not pages:
                break
        return collected

    pages = query_pages(category)
    if not pages:
        # Some featured-picture categories only contain subcategories.
        sub_data = get_json(
            "https://commons.wikimedia.org/w/api.php?"
            + urllib.parse.urlencode(
                {
                    "action": "query",
                    "format": "json",
                    "list": "categorymembers",
                    "cmtitle": category,
                    "cmtype": "subcat",
                    "cmlimit": "50",
                }
            ),
            headers=headers,
            timeout=30,
            retries=2,
        )
        subcats = [
            m.get("title")
            for m in ((sub_data.get("query") if isinstance(sub_data, dict) else {}) or {}).get("categorymembers", [])
            if isinstance(m, dict) and str(m.get("title") or "").startswith("Category:")
        ]
        if subcats:
            start = date_obj.toordinal() % len(subcats)
            for sub in (subcats[start:] + subcats[:start])[:6]:
                pages = query_pages(sub)
                if pages:
                    break
    if not pages and source.key == "commons_city":
        for alt in (
            "Category:Featured pictures of cities",
            "Category:Featured pictures of cityscapes",
            "Category:Featured pictures of streets",
            "Category:Featured pictures of architecture",
        ):
            pages = query_pages(alt)
            if pages:
                break
    if not pages:
        raise SkipSource(f"Commons 分类没有图片: {category}")
    # Rotate starts so different dates sample different files.
    shift = date_obj.toordinal() % max(1, len(pages))
    pages = pages[shift:] + pages[:shift]

    out: list[dict] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        info = first_dict_value(page.get("imageinfo"))
        if not isinstance(info, dict):
            continue
        mime = str(info.get("mime") or "").lower()
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        image_url = str(info.get("thumburl") or info.get("url") or "").strip()
        if not image_url:
            continue
        extmeta = info.get("extmetadata") or {}

        def meta(name: str) -> str:
            item = extmeta.get(name)
            return clean_text(item.get("value")) if isinstance(item, dict) else ""

        title = clean_text(page.get("title") or "").replace("File:", "") or "Wikimedia Commons"
        title = re.sub(r"\.(jpe?g|png|webp|gif|tiff?)$", "", title, flags=re.I)
        title = re.sub(r"\s*\(\d{5,}\)\s*$", "", title).strip() or "Wikimedia Commons"
        credit = meta("Artist") or meta("Credit") or "Wikimedia Commons 作者"
        license_name = meta("LicenseShortName") or "见原页面"
        license_url = meta("LicenseUrl")
        license_text = license_name + (f" ({license_url})" if license_url else "")
        desc = meta("ImageDescription")
        link = str(info.get("descriptionurl") or "")
        if not link:
            continue
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                link,
                credit,
                license_text,
                desc,
                ["upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org"],
                f"commons:{link}",
            )
        )
        if len(out) >= 5:
            break
    if not out:
        raise SkipSource(f"Commons 分类没有可下载的位图: {category}")
    return out


def fetch_loc(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    terms = ["city", "street", "architecture", "bridge", "buildings"]
    term = terms[date_obj.toordinal() % len(terms)]
    url = "https://www.loc.gov/photos/?" + urllib.parse.urlencode({"q": term, "fo": "json", "c": "20"})
    data = get_json(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "blog.sceau.de-daily/1.0 (https://blog.sceau.de/)",
        },
        timeout=25,
        retries=2,
    )
    results = (data.get("results") if isinstance(data, dict) else None) or []
    if not results:
        raise SkipSource("Library of Congress 本次没有检索结果")
    shift = date_obj.toordinal() % len(results)
    results = results[shift:] + results[:shift]
    out: list[dict] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        urls = item.get("image_url") or []
        if isinstance(urls, str):
            urls = [urls]
        image_url = ""
        for u in reversed(urls):
            if isinstance(u, str) and re.search(r"\.(jpe?g|png)([?#]|$)", u, flags=re.I):
                image_url = u.split("#", 1)[0]
                break
        if not image_url:
            continue
        if image_url.startswith("//"):
            image_url = "https:" + image_url
        elif image_url.startswith("http://"):
            image_url = "https://" + image_url[len("http://"):]
        title = clean_text(item.get("title"))
        if not title:
            continue
        item_id = str(item.get("id") or "")
        page = f"https://www.loc.gov/item/{item_id}/" if item_id else "https://www.loc.gov/photos/"
        desc = item.get("description")
        if isinstance(desc, list):
            desc = " ".join(str(x) for x in desc)
        desc = clean_text(desc) or clean_text(item.get("partof"))
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                page,
                "Library of Congress",
                "公有领域（Library of Congress，按原条目页说明）",
                desc,
                ["tile.loc.gov", "cdn.loc.gov", "www.loc.gov", "loc.gov"],
                f"loc:{item_id or image_url}",
            )
        )
        if len(out) >= 4:
            break
    if not out:
        raise SkipSource("Library of Congress 结果中没有可用图片")
    return out


def _first(value):
    if isinstance(value, list):
        return value[0] if value else ""
    return value or ""


def fetch_nypl(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    token = os.environ.get("NYPL_API_TOKEN", "").strip()
    if not token:
        raise SkipSource("未配置 NYPL_API_TOKEN")
    terms = ["city", "street", "building", "bridge"]
    term = terms[date_obj.toordinal() % len(terms)]
    url = "https://api.repo.nypl.org/api/v2/items/search?" + urllib.parse.urlencode(
        {"q": term, "publicDomainOnly": "true", "page": str((date_obj.toordinal() % 10) + 1), "per_page": "20"}
    )
    data = get_json(
        url,
        headers={"Accept": "application/json", "Authorization": f"Token token={token}"},
        timeout=25,
        retries=2,
    )
    response = (data.get("nyplAPI") or {}).get("response") if isinstance(data, dict) else {}
    results = (response or {}).get("result") or []
    if isinstance(results, dict):
        results = [results]
    out: list[dict] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        links = item.get("imageLinks") or {}
        if isinstance(links, dict):
            link_list = links.get("imageLink") or []
        elif isinstance(links, list):
            link_list = links
        else:
            link_list = []
        if isinstance(link_list, dict):
            link_list = [link_list]
        image_url = ""
        for link in link_list:
            raw = link.get("imageLink") if isinstance(link, dict) else link
            if isinstance(raw, str) and raw.startswith("http"):
                image_url = raw.replace("http://", "https://")
                break
        if not image_url:
            continue
        uuid = str(item.get("uuid") or "")
        if not uuid:
            continue
        title = clean_text(item.get("title")) or "NYPL Digital Collections"
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                f"https://digitalcollections.nypl.org/items/{uuid}",
                "New York Public Library",
                "公共领域（NYPL Digital Collections，按原条目页说明）",
                clean_text(item.get("description")),
                ["images.nypl.org", "digitalcollections.nypl.org"],
                f"nypl:{uuid}",
            )
        )
        if len(out) >= 4:
            break
    if not out:
        raise SkipSource("NYPL 本次没有可用公共领域图片")
    return out


def fetch_europeana(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    key = os.environ.get("EUROPEANA_API_KEY") or "api2demo"
    terms = ["painting", "portrait", "landscape", "sculpture", "drawing"]
    term = terms[date_obj.toordinal() % len(terms)]
    url = "https://api.europeana.eu/record/v2/search.json?" + urllib.parse.urlencode(
        {
            "wskey": key,
            "query": term,
            "media": "true",
            "reusability": "open",
            "qf": "TYPE:IMAGE",
            "rows": "20",
            "profile": "rich",
        }
    )
    data = get_json(url, timeout=25, retries=2)
    items = (data.get("items") if isinstance(data, dict) else None) or []
    shift = date_obj.toordinal() % max(1, len(items))
    items = items[shift:] + items[:shift]
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        image_url = str(_first(item.get("edmIsShownBy")) or _first(item.get("edmPreview")) or "").strip()
        if not image_url:
            continue
        title = clean_text(_first(item.get("title"))) or "Europeana"
        link = str(item.get("guid") or _first(item.get("edmIsShownAt")) or "").strip()
        if not link:
            continue
        creator = clean_text(_first(item.get("dcCreator"))) or clean_text(_first(item.get("dataProvider"))) or "Europeana"
        license_url = clean_text(_first(item.get("rights")))
        license_text = "开放复用（Europeana，按原页许可）" + (f" {license_url}" if license_url else "")
        desc = clean_text(_first(item.get("dcDescription")))
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                link,
                creator,
                license_text,
                desc,
                None,
                f"europeana:{item.get('id') or link}",
            )
        )
        if len(out) >= 4:
            break
    if not out:
        raise SkipSource("Europeana 本次没有可用开放图片")
    return out


def fetch_openverse(date_obj: datetime, date_str: str, source: ImageSource) -> list[dict]:
    terms = ["nature", "landscape", "animal", "plant", "architecture", "city"]
    term = terms[date_obj.toordinal() % len(terms)]
    url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(
        {"q": term, "license": "cc0,pdm,by,by-sa", "page_size": "20"}
    )
    data = get_json(url, headers={"Accept": "application/json"}, timeout=25, retries=2)
    results = (data.get("results") if isinstance(data, dict) else None) or []
    shift = date_obj.toordinal() % max(1, len(results))
    results = results[shift:] + results[:shift]
    out: list[dict] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        image_url = str(item.get("url") or item.get("thumbnail") or "").strip()
        if not image_url:
            continue
        title = clean_text(item.get("title")) or term
        link = str(item.get("foreign_landing_url") or item.get("detail_url") or "").strip()
        if not link:
            continue
        creator = clean_text(item.get("creator")) or clean_text(item.get("source")) or "Openverse"
        lic = clean_text(item.get("license")) or "cc"
        version = clean_text(item.get("license_version"))
        license_url = clean_text(item.get("license_url"))
        license_text = f"CC {lic.upper()} {version}".strip() + (f" ({license_url})" if license_url else "")
        desc = clean_text(item.get("title"))
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                image_url,
                link,
                creator,
                license_text,
                desc,
                None,
                f"openverse:{item.get('id') or link}",
            )
        )
        if len(out) >= 4:
            break
    if not out:
        raise SkipSource("Openverse 本次没有可用图片")
    return out


SOURCES: list[ImageSource] = [
    ImageSource("apod", "NASA APOD", "太空", None, fetch_apod),
    ImageSource("earth", "NASA Earth Observatory", "自然", None, fetch_earth),
    ImageSource("hubble", "ESA/Hubble", "太空", None, fetch_hubble),
    ImageSource("eso", "ESO Picture of the Week", "太空", None, fetch_eso),
    ImageSource("met", "The Met Open Access", "艺术", frozenset({0, 3, 5}), fetch_met),
    ImageSource("aic", "Art Institute of Chicago", "艺术", frozenset({1, 4}), fetch_aic),
    ImageSource("cma", "Cleveland Museum of Art", "艺术", frozenset({2, 6}), fetch_cma),
    ImageSource("smithsonian", "Smithsonian Open Access", "艺术", frozenset({1, 5}), fetch_smithsonian),
    ImageSource(
        "commons_animal",
        "Wikimedia Commons 动物精选",
        "动物",
        frozenset({0, 3, 6}),
        fetch_commons_category,
        "Category:Featured pictures of animals",
    ),
    ImageSource(
        "commons_plant",
        "Wikimedia Commons 植物精选",
        "植物",
        frozenset({1, 4}),
        fetch_commons_category,
        "Category:Featured pictures of plants",
    ),
    ImageSource(
        "commons_city",
        "Wikimedia Commons 城市精选",
        "城市",
        frozenset({2, 5}),
        fetch_commons_category,
        "Category:Featured pictures of places",
    ),
    ImageSource(
        "commons_architecture",
        "Wikimedia Commons 建筑精选",
        "建筑",
        frozenset({0, 2, 5}),
        fetch_commons_category,
        "Category:Featured pictures of architecture",
    ),
    ImageSource("loc", "Library of Congress", "城市", frozenset({4}), fetch_loc),
    ImageSource("nypl", "NYPL Digital Collections", "城市", frozenset({6}), fetch_nypl),
    ImageSource("europeana", "Europeana", "艺术", frozenset({2}), fetch_europeana),
    ImageSource("openverse", "Openverse", "自然", frozenset({5}), fetch_openverse),
]


def _load_seen() -> dict:
    data = load_json(SEEN_PATH, default={})
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("images"), dict):
        data["images"] = {}
    return data


def _is_seen(seen: dict, source_key: str, dedupe: str) -> bool:
    return dedupe in (seen.get("images", {}).get(source_key) or [])


def _mark_seen(seen: dict, source_key: str, dedupe: str) -> None:
    values = list(seen.get("images", {}).get(source_key) or [])
    if dedupe not in values:
        values.append(dedupe)
    seen.setdefault("images", {})[source_key] = values[-300:]
    save_json(SEEN_PATH, seen)


def _write_image_page(source: ImageSource, candidate: dict, date_str: str, index: int, image_path: str) -> None:
    page_path = CONTENT_DIR / "daily" / "wallpaper" / f"{date_str}-{source.key}.md"
    minute = 30 + (index % 25)
    front_matter = {
        "title": f"{source.name} · {date_str}",
        "date": f"{date_str}T07:{minute:02d}:00+08:00",
        "type": "wallpaper",
        "categories": ["每日图片"],
        "tags": ["图片", source.category],
        "description": f"今日图片来自 {source.name}。",
        "searchHidden": True,
        "sources": [
            {
                "name": source.name,
                "title": candidate["title"],
                "image": image_path,
                "credit": candidate["credit"],
                "license": candidate["license"],
                "link": candidate["link"],
                "description": candidate["description"],
            }
        ],
        "display_title": candidate["display_title"],
        "display_category": source.category,
        "display_desc": candidate["display_desc"],
    }
    write_front_matter(page_path, front_matter)


def fetch(date_str: str, force: bool = False, historical: bool = False) -> tuple[str, str]:
    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    seen = _load_seen()
    results: dict[str, dict] = {}
    ok_count = 0
    skipped = 0
    errors = 0

    for index, source in enumerate(SOURCES):
        if source.weekdays is not None and date_obj.weekday() not in source.weekdays:
            continue
        page_path = CONTENT_DIR / "daily" / "wallpaper" / f"{date_str}-{source.key}.md"
        if page_path.exists() and not force:
            results[source.key] = {"status": "skipped", "message": "already exists"}
            skipped += 1
            continue
        try:
            candidates = source.fetcher(date_obj, date_str, source)
        except SkipSource as exc:
            results[source.key] = {"status": "skipped", "message": str(exc)}
            skipped += 1
            continue
        except Exception as exc:  # noqa: BLE001
            results[source.key] = {"status": "error", "message": str(exc)}
            errors += 1
            print(f"[images] {source.key} fetch failed: {exc}")
            continue

        dest_dir = STATIC_DIR / "daily" / "wallpaper" / date_str
        chosen = None
        last_error = ""
        for candidate in candidates:
            if not force and _is_seen(seen, source.key, candidate["dedupe"]):
                continue
            try:
                image_path = download_image(
                    candidate["image_url"],
                    dest_dir,
                    f"{source.key}-{date_str}",
                    allowed_hosts=candidate.get("allowed_hosts"),
                    max_bytes=12 * 1024 * 1024,
                    headers=candidate.get("headers") or None,
                )
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                print(f"[images] {source.key} image skipped: {exc}")
                continue
            chosen = (candidate, image_path)
            break

        if not chosen:
            message = "没有新的未发布图片" if not last_error else f"图片下载失败: {last_error}"
            results[source.key] = {"status": "skipped", "message": message}
            skipped += 1
            continue

        candidate, image_path = chosen
        try:
            _write_image_page(source, candidate, date_str, index, image_path)
            if not force:
                _mark_seen(seen, source.key, candidate["dedupe"])
            results[source.key] = {"status": "ok", "message": f"{candidate['title'][:80]} -> {image_path}"}
            ok_count += 1
            print(f"[images] {source.key}: ok - {candidate['title'][:80]}")
        except Exception as exc:  # noqa: BLE001
            results[source.key] = {"status": "error", "message": str(exc)}
            errors += 1
            print(f"[images] {source.key} write failed: {exc}")

    save_json(
        STATUS_PATH,
        {
            "updated_at": now_local().isoformat(timespec="seconds"),
            "date": date_str,
            "sources": results,
        },
    )

    if ok_count:
        return "ok", f"{ok_count} image(s), {skipped} skipped, {errors} error(s)"
    if errors:
        return "warning", f"0 images, {skipped} skipped, {errors} error(s)"
    return "skipped", f"0 images, {skipped} skipped"


if __name__ == "__main__":
    import sys

    day = sys.argv[1] if len(sys.argv) > 1 else now_local().strftime("%Y-%m-%d")
    print(fetch(day, force="--force" in sys.argv))