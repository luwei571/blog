from __future__ import annotations

import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo("Asia/Shanghai")
except Exception:  # Windows Python may lack the IANA tzdata package
    TZ = timezone(timedelta(hours=8), "CST")

ROOT = Path(__file__).resolve().parents[2]
CONTENT_DIR = ROOT / "content"
DATA_DIR = ROOT / "data"
STATIC_DIR = ROOT / "static"
CONFIG_DIR = ROOT / "config"
USER_AGENT = "blog.sceau.de-daily/1.0 (https://blog.sceau.de/)"


def now_local() -> datetime:
    return datetime.now(TZ)


def today_str() -> str:
    return now_local().strftime("%Y-%m-%d")


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def clean_text(value, limit: int | None = None) -> str:
    if value is None:
        return ""
    text = str(value)
    parser = _HTMLTextExtractor()
    try:
        parser.feed(text)
        parser.close()
        text = " ".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _header_value(headers: dict, name: str) -> str:
    for key, value in (headers or {}).items():
        if str(key).lower() == name.lower():
            return str(value)
    return ""


def request(
    url: str,
    *,
    headers: dict | None = None,
    timeout: int = 20,
    retries: int = 3,
    method: str = "GET",
) -> tuple[int, dict, bytes]:
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
    }
    if headers:
        request_headers.update(headers)

    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=request_headers, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return 304, dict(exc.headers or {}), b""
            last_err = RuntimeError(f"HTTP {exc.code}: {exc.reason}")
            if exc.code in (400, 401, 403, 404, 410):
                break
        except Exception as exc:  # noqa: BLE001 - network errors vary
            last_err = exc
        if attempt < retries - 1:
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"request failed for {url}: {last_err}")


def get_json(url: str, *, headers: dict | None = None, timeout: int = 20, retries: int = 3):
    _, _, body = request(url, headers=headers, timeout=timeout, retries=retries)
    return json.loads(body.decode("utf-8", errors="replace"))


def get_text(url: str, *, headers: dict | None = None, timeout: int = 20, retries: int = 3) -> str:
    _, _, body = request(url, headers=headers, timeout=timeout, retries=retries)
    return body.decode("utf-8", errors="replace")


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data) -> None:
    ensure_dir(path.parent)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def dump_yaml(data) -> str:
    import yaml

    return yaml.safe_dump(
        data,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=200,
    )


def write_front_matter(path: Path, front_matter: dict, body: str = "") -> None:
    ensure_dir(path.parent)
    text = "---\n" + dump_yaml(front_matter).strip() + "\n---\n"
    if body.strip():
        text += "\n" + body.strip() + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def download_image(
    url: str,
    dest_dir: Path,
    stem: str,
    *,
    allowed_hosts: list[str] | None = None,
    max_bytes: int = 8 * 1024 * 1024,
    headers: dict | None = None,
) -> str:
    """Download an image to static/daily/... and return its site-relative URL."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"unsupported image URL scheme: {parsed.scheme}")
    host = (parsed.hostname or "").lower()
    if allowed_hosts:
        allowed = False
        for item in allowed_hosts:
            item = item.lower().strip(".")
            if host == item or host.endswith("." + item):
                allowed = True
                break
        if not allowed:
            raise ValueError(f"image host not allowed: {host}")

    ensure_dir(dest_dir)
    for existing in dest_dir.glob(stem + ".*"):
        if existing.is_file() and existing.stat().st_size > 0:
            rel = existing.relative_to(STATIC_DIR).as_posix()
            return "/" + rel

    request_headers = {"Accept": "image/*"}
    if headers:
        request_headers.update(headers)
    _, resp_headers, body = request(url, headers=request_headers, timeout=30, retries=2)
    content_type = _header_value(resp_headers, "Content-Type").split(";")[0].strip().lower()
    if not content_type.startswith("image/"):
        raise ValueError(f"not an image response: {content_type or 'unknown'}")
    if not body or len(body) > max_bytes:
        raise ValueError(f"image size out of range: {len(body)} bytes")

    ext_map = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/avif": ".avif",
    }
    ext = ext_map.get(content_type)
    if not ext:
        raise ValueError(f"unsupported image content type: {content_type}")
    target = dest_dir / (stem + ext)
    target.write_bytes(body)
    return "/" + target.relative_to(STATIC_DIR).as_posix()


def first_dict_value(value):
    if isinstance(value, dict):
        return next(iter(value.values()), None)
    if isinstance(value, list):
        return value[0] if value else None
    return None
