from __future__ import annotations

import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime

from common import (
    CONFIG_DIR,
    CONTENT_DIR,
    DATA_DIR,
    STATIC_DIR,
    clean_text,
    download_image,
    get_json,
    get_text,
    load_json,
    now_local,
    save_json,
    write_front_matter,
)

SEEN_PATH = DATA_DIR / "daily" / "state" / "media_seen.json"
STATUS_PATH = DATA_DIR / "daily" / "videos_status.json"


class SkipSource(Exception):
    """Source has nothing new or is intentionally unavailable for this run."""


@dataclass(frozen=True)
class VideoSource:
    key: str
    name: str
    category: str
    weekdays: frozenset[int] | None
    fetcher: object
    arg: object = None


def _candidate(
    source_key: str,
    name: str,
    category: str,
    title: str,
    page_url: str,
    video_url: str = "",
    embed_url: str = "",
    poster_url: str = "",
    allowed_poster_hosts: list[str] | None = None,
    mime: str = "video/mp4",
    size_mb: float | None = None,
    credit: str = "",
    license_text: str = "",
    description: str = "",
    dedupe: str = "",
) -> dict:
    clean_title = clean_text(title) or name
    clean_desc = clean_text(description, 500)
    return {
        "source_key": source_key,
        "name": name,
        "category": category,
        "title": clean_title,
        "display_title": clean_title[:80],
        "description": clean_desc,
        "display_desc": clean_text(clean_desc, 180),
        "page_url": page_url,
        "video_url": video_url,
        "embed_url": embed_url,
        "poster_url": poster_url,
        "allowed_poster_hosts": allowed_poster_hosts,
        "mime": mime,
        "size_mb": size_mb,
        "credit": clean_text(credit) or name,
        "license": clean_text(license_text),
        "dedupe": dedupe or f"{source_key}:{page_url or video_url}",
    }


def fetch_nasa_video(date_obj: datetime, date_str: str, source: VideoSource) -> list[dict]:
    year = date_obj.year
    url = "https://images-api.nasa.gov/search?" + urllib.parse.urlencode(
        {"media_type": "video", "page_size": "20", "year_start": str(year), "year_end": str(year)}
    )
    data = get_json(url, timeout=25, retries=2)
    items = ((data.get("collection") if isinstance(data, dict) else {}) or {}).get("items") or []
    if not items:
        # fall back to the global video feed when the current year has no indexed results yet
        data = get_json("https://images-api.nasa.gov/search?media_type=video&page_size=20", timeout=25, retries=2)
        items = ((data.get("collection") if isinstance(data, dict) else {}) or {}).get("items") or []
    if not items:
        raise SkipSource("NASA 视频库本次没有结果")

    shift = date_obj.toordinal() % max(1, len(items))
    items = items[shift:] + items[:shift]
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        data_list = item.get("data") or []
        info = data_list[0] if data_list and isinstance(data_list[0], dict) else {}
        nasa_id = str(info.get("nasa_id") or "").strip()
        title = clean_text(info.get("title"))
        if not nasa_id or not title:
            continue
        collection_url = str(item.get("href") or "")
        if not collection_url:
            continue
        collection_url = collection_url.replace("http://", "https://")
        collection_url = urllib.parse.quote(collection_url, safe=":/?&=%")
        try:
            assets = get_json(collection_url, timeout=20, retries=1)
        except Exception:
            continue
        if not isinstance(assets, list):
            continue
        urls = [str(x) for x in assets if isinstance(x, str)]
        chosen = ""
        for suffix in ("~medium.mp4", "~small.mp4", "~mobile.mp4", "~preview.mp4", "~orig.mp4"):
            for candidate_url in urls:
                if candidate_url.lower().endswith(suffix) or suffix in candidate_url.lower():
                    chosen = candidate_url
                    break
            if chosen:
                break
        if not chosen:
            chosen = next((u for u in urls if u.lower().split("?")[0].endswith((".mp4", ".webm"))), "")
        if not chosen:
            continue
        video_url = chosen.replace("http://", "https://")
        video_url = urllib.parse.quote(video_url, safe=":/?&=%")
        poster_url = ""
        for link in item.get("links") or []:
            if isinstance(link, dict) and link.get("href"):
                poster_url = str(link["href"]).replace("http://", "https://")
                poster_url = urllib.parse.quote(poster_url, safe=":/?&=%")
                break
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                f"https://images.nasa.gov/details/{urllib.parse.quote(nasa_id)}",
                video_url=video_url,
                poster_url=poster_url,
                allowed_poster_hosts=["images-assets.nasa.gov", "images-api.nasa.gov"],
                mime="video/mp4",
                credit="NASA",
                license_text="公有领域（NASA，按原页面说明）",
                description=clean_text(info.get("description"), 500),
                dedupe=f"nasa:{nasa_id}",
            )
        )
        if len(out) >= 5:
            break
    if not out:
        raise SkipSource("NASA 视频条目没有可用 MP4 文件")
    return out


def fetch_archive_video(date_obj: datetime, date_str: str, source: VideoSource) -> list[dict]:
    query = "mediatype:movies AND (collection:opensource_movies OR collection:feature_films OR collection:prelinger) AND format:(MPEG4)"
    params = [
        ("q", query),
        ("fl[]", "identifier"),
        ("fl[]", "title"),
        ("fl[]", "description"),
        ("fl[]", "creator"),
        ("rows", "20"),
        ("page", str((date_obj.toordinal() % 5) + 1)),
        ("output", "json"),
    ]
    url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(params)
    data = get_json(url, timeout=25, retries=2)
    docs = ((data.get("response") if isinstance(data, dict) else {}) or {}).get("docs") or []
    if not docs:
        raise SkipSource("Internet Archive 本次没有检索结果")
    shift = date_obj.toordinal() % len(docs)
    docs = docs[shift:] + docs[:shift]

    out: list[dict] = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        identifier = str(doc.get("identifier") or "").strip()
        title = clean_text(doc.get("title"))
        if not identifier or not title:
            continue
        try:
            meta = get_json(f"https://archive.org/metadata/{urllib.parse.quote(identifier)}", timeout=25, retries=1)
        except Exception:
            continue
        files = meta.get("files") if isinstance(meta, dict) else None
        if not isinstance(files, list):
            continue
        chosen = None
        for item in files:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            fmt = str(item.get("format") or "").lower()
            low = name.lower()
            if not low.endswith((".mp4", ".webm")):
                continue
            if "mp4" in fmt or "h.264" in fmt or "mpeg4" in fmt or "webm" in fmt:
                chosen = item
                if "512kb" in low or "mp4" in low:
                    break
        if not chosen:
            continue
        file_name = str(chosen.get("name") or "")
        video_url = "https://archive.org/download/" + urllib.parse.quote(identifier) + "/" + urllib.parse.quote(file_name)
        md = meta.get("metadata") if isinstance(meta, dict) else {}
        md = md if isinstance(md, dict) else {}
        creator = clean_text(md.get("creator")) or "Internet Archive"
        license_url = clean_text(md.get("licenseurl"))
        license_text = "见 Internet Archive 条目页" + (f" ({license_url})" if license_url else "")
        desc = clean_text(md.get("description")) or clean_text(doc.get("description"))
        out.append(
            _candidate(
                source.key,
                source.name,
                source.category,
                title,
                f"https://archive.org/details/{urllib.parse.quote(identifier)}",
                video_url=video_url,
                poster_url=f"https://archive.org/services/img/{urllib.parse.quote(identifier)}",
                allowed_poster_hosts=["archive.org"],
                mime="video/webm" if file_name.lower().endswith(".webm") else "video/mp4",
                credit=creator,
                license_text=license_text,
                description=desc,
                dedupe=f"archive:{identifier}",
            )
        )
        if len(out) >= 4:
            break
    if not out:
        raise SkipSource("Internet Archive 条目没有可用 MP4/WebM 文件")
    return out


def _atom_entries(text: str) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SkipSource(f"YouTube RSS 解析失败: {exc}") from exc
    out: list[dict[str, str]] = []
    for entry in root.iter():
        if entry.tag.split("}")[-1].lower() != "entry":
            continue
        row: dict[str, str] = {}
        for child in list(entry):
            tag = child.tag.split("}")[-1].lower()
            if tag == "title" and child.text:
                row["title"] = child.text
            elif tag == "videoid" and child.text:
                row["video_id"] = child.text.strip()
            elif tag == "link":
                rel = child.attrib.get("rel", "")
                href = child.attrib.get("href", "")
                if href and (rel == "alternate" or not row.get("link")):
                    row["link"] = href
            elif tag == "published" and child.text:
                row["published"] = child.text.strip()
            elif tag == "description" and child.text:
                row["description"] = child.text
            elif tag == "thumbnail" and child.attrib.get("url") and not row.get("thumbnail"):
                row["thumbnail"] = child.attrib["url"]
            elif tag == "group":
                for sub in child:
                    stag = sub.tag.split("}")[-1].lower()
                    if stag == "thumbnail" and sub.attrib.get("url") and not row.get("thumbnail"):
                        row["thumbnail"] = sub.attrib["url"]
                    elif stag == "description" and sub.text and not row.get("description"):
                        row["description"] = sub.text
        if row.get("video_id") and row.get("title"):
            out.append(row)
    return out


def fetch_youtube(date_obj: datetime, date_str: str, source: VideoSource) -> list[dict]:
    cfg = load_json(CONFIG_DIR / "daily" / "media.json", default={}) or {}
    channels = cfg.get("youtube_channels") if isinstance(cfg, dict) else None
    if not isinstance(channels, list) or not channels:
        raise SkipSource("未配置 YouTube 频道")
    out: list[dict] = []
    for channel in channels:
        if not isinstance(channel, dict):
            continue
        channel_id = str(channel.get("id") or "").strip()
        channel_name = str(channel.get("name") or "YouTube").strip()
        if not channel_id:
            continue
        feed_url = "https://www.youtube.com/feeds/videos.xml?" + urllib.parse.urlencode({"channel_id": channel_id})
        try:
            text = get_text(
                feed_url,
                headers={"Accept": "application/atom+xml, application/xml;q=0.9, */*;q=0.8"},
                timeout=25,
                retries=2,
            )
            entries = _atom_entries(text)
        except SkipSource:
            raise
        except Exception as exc:  # noqa: BLE001
            print(f"[videos] YouTube {channel_id} skipped: {exc}")
            continue
        for entry in entries[:8]:
            video_id = entry.get("video_id") or ""
            title = clean_text(entry.get("title"))
            if not video_id or not title:
                continue
            poster = entry.get("thumbnail") or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            out.append(
                _candidate(
                    source.key,
                    source.name,
                    str(channel.get("category") or source.category),
                    f"{channel_name} · {title}",
                    entry.get("link") or f"https://www.youtube.com/watch?v={video_id}",
                    embed_url=f"https://www.youtube.com/embed/{video_id}",
                    poster_url=poster,
                    allowed_poster_hosts=["ytimg.com", "img.youtube.com", "youtube.com"],
                    mime="text/html",
                    credit=channel_name,
                    license_text="版权归频道方所有，仅嵌入官方播放器，不下载视频",
                    description=clean_text(entry.get("description"), 500),
                    dedupe=f"youtube:{video_id}",
                )
            )
            if len(out) >= 6:
                break
    if not out:
        raise SkipSource("YouTube 频道 RSS 暂不可用")
    return out


SOURCES: list[VideoSource] = [
    VideoSource("nasa_video", "NASA Image and Video Library", "影像", frozenset({0, 2, 4}), fetch_nasa_video),
    VideoSource("archive_video", "Internet Archive Movies", "影像", frozenset({1, 4}), fetch_archive_video),
    VideoSource("youtube", "YouTube 频道", "影像", frozenset({3, 5, 6}), fetch_youtube),
]


def _load_seen() -> dict:
    data = load_json(SEEN_PATH, default={})
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("videos"), dict):
        data["videos"] = {}
    return data


def _is_seen(seen: dict, source_key: str, dedupe: str) -> bool:
    return dedupe in (seen.get("videos", {}).get(source_key) or [])


def _mark_seen(seen: dict, source_key: str, dedupe: str) -> None:
    values = list(seen.get("videos", {}).get(source_key) or [])
    if dedupe not in values:
        values.append(dedupe)
    seen.setdefault("videos", {})[source_key] = values[-300:]
    save_json(SEEN_PATH, seen)


def _write_video_page(source: VideoSource, candidate: dict, date_str: str, index: int, poster_path: str) -> None:
    page_path = CONTENT_DIR / "daily" / "video" / f"{date_str}-{source.key}.md"
    minute = 30 + (index % 25)
    video = {
        "name": source.name,
        "title": candidate["title"],
        "page_url": candidate["page_url"],
        "video_url": candidate["video_url"],
        "poster": poster_path,
        "mime": candidate["mime"],
        "credit": candidate["credit"],
        "license": candidate["license"],
        "description": candidate["description"],
    }
    if candidate.get("size_mb"):
        video["size_mb"] = candidate["size_mb"]
    if candidate.get("embed_url"):
        video["embed_url"] = candidate["embed_url"]
    front_matter = {
        "title": f"{source.name} · {date_str}",
        "date": f"{date_str}T07:{minute:02d}:00+08:00",
        "type": "video",
        "categories": ["每日视频"],
        "tags": ["视频", source.category],
        "description": f"今日视频来自 {source.name}：{candidate['display_title']}。",
        "searchHidden": True,
        "video": video,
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
        page_path = CONTENT_DIR / "daily" / "video" / f"{date_str}-{source.key}.md"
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
            print(f"[videos] {source.key} fetch failed: {exc}")
            continue

        dest_dir = STATIC_DIR / "daily" / "video" / date_str
        chosen = None
        last_error = ""
        for candidate in candidates:
            if not force and _is_seen(seen, source.key, candidate["dedupe"]):
                continue
            poster_path = ""
            if candidate.get("poster_url"):
                try:
                    poster_path = download_image(
                        candidate["poster_url"],
                        dest_dir,
                        f"{source.key}-{date_str}",
                        allowed_hosts=candidate.get("allowed_poster_hosts"),
                        max_bytes=4 * 1024 * 1024,
                    )
                except Exception as exc:  # noqa: BLE001
                    last_error = str(exc)
                    print(f"[videos] {source.key} poster skipped: {exc}")
            chosen = (candidate, poster_path)
            break

        if not chosen:
            message = "没有新的未发布视频" if not last_error else f"封面下载失败: {last_error}"
            results[source.key] = {"status": "skipped", "message": message}
            skipped += 1
            continue

        candidate, poster_path = chosen
        try:
            _write_video_page(source, candidate, date_str, index, poster_path)
            if not force:
                _mark_seen(seen, source.key, candidate["dedupe"])
            results[source.key] = {"status": "ok", "message": f"{candidate['title'][:80]} -> {candidate['page_url']}"}
            ok_count += 1
            print(f"[videos] {source.key}: ok - {candidate['title'][:80]}")
        except Exception as exc:  # noqa: BLE001
            results[source.key] = {"status": "error", "message": str(exc)}
            errors += 1
            print(f"[videos] {source.key} write failed: {exc}")

    save_json(
        STATUS_PATH,
        {
            "updated_at": now_local().isoformat(timespec="seconds"),
            "date": date_str,
            "sources": results,
        },
    )

    if ok_count:
        return "ok", f"{ok_count} video(s), {skipped} skipped, {errors} error(s)"
    if errors:
        return "warning", f"0 videos, {skipped} skipped, {errors} error(s)"
    return "skipped", f"0 videos, {skipped} skipped"


if __name__ == "__main__":
    import sys

    day = sys.argv[1] if len(sys.argv) > 1 else now_local().strftime("%Y-%m-%d")
    print(fetch(day, force="--force" in sys.argv))