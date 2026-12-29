from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET

from common import (
    CONFIG_DIR,
    CONTENT_DIR,
    DATA_DIR,
    clean_text,
    load_json,
    now_local,
    request,
    save_json,
    write_front_matter,
)

ATOM_NS = "{http://www.w3.org/2005/Atom}"


def _clean_notes(value, limit: int = 700) -> str:
    text = clean_text(value, limit)
    return text or "本次发布未附更新说明，请查看 GitHub Release 页面。"


def _api_releases(repo: str, etag: str | None, token: str | None):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if etag:
        headers["If-None-Match"] = etag
    url = f"https://api.github.com/repos/{repo}/releases?per_page=10"
    status, resp_headers, body = request(url, headers=headers, timeout=25, retries=2)
    if status == 304:
        return [], etag
    data = json.loads(body.decode("utf-8", errors="replace"))
    if not isinstance(data, list):
        raise RuntimeError("unexpected GitHub Releases response")
    new_etag = None
    for key, value in resp_headers.items():
        if str(key).lower() == "etag":
            new_etag = str(value)
            break
    return data, new_etag


def _atom_releases(repo: str):
    url = f"https://github.com/{repo}/releases.atom"
    _, _, body = request(url, timeout=25, retries=2)
    root = ET.fromstring(body)
    entries = []
    for entry in root.findall(ATOM_NS + "entry")[:10]:
        rid = (entry.findtext(ATOM_NS + "id") or "").strip()
        title = clean_text(entry.findtext(ATOM_NS + "title"))
        updated = (entry.findtext(ATOM_NS + "updated") or entry.findtext(ATOM_NS + "published") or "").strip()
        link = ""
        link_node = entry.find(ATOM_NS + "link")
        if link_node is not None:
            link = link_node.attrib.get("href", "")
        content = entry.findtext(ATOM_NS + "content") or entry.findtext(ATOM_NS + "summary")
        if not rid or not title:
            continue
        entries.append(
            {
                "id": rid,
                "tag_name": title,
                "name": title,
                "html_url": link or f"https://github.com/{repo}/releases",
                "published_at": updated,
                "prerelease": False,
                "body": content or "",
                "draft": False,
            }
        )
    return entries


def _normalize_release(item: dict, cfg: dict, include_prerelease: bool):
    if item.get("draft"):
        return None
    if item.get("prerelease") and not include_prerelease:
        return None
    rid = item.get("id")
    if rid is None:
        return None
    published = str(item.get("published_at") or item.get("created_at") or "")
    tag = clean_text(item.get("tag_name") or item.get("name") or "release") or "release"
    return {
        # Use repo@tag rather than numeric API id, so Atom fallback and API runs share keys.
        "id": f"{cfg['repo']}@{tag}",
        "repo": cfg["repo"],
        "name": cfg.get("name") or cfg["repo"].split("/")[-1],
        "category": cfg.get("category") or "开源项目",
        "tag": tag,
        "title": clean_text(item.get("name") or item.get("tag_name") or "Release"),
        "published_at": published[:10],
        "url": item.get("html_url") or f"https://github.com/{cfg['repo']}/releases",
        "notes": _clean_notes(item.get("body")),
        "prerelease": bool(item.get("prerelease")),
    }


_HISTORY_RAW: dict[str, list] = {}


def _fetch_historical(date_str: str, repos: list, token: str | None) -> tuple[str, str]:
    """Build a past date's release digest from each repo's recent release history."""
    items = []
    errors = []
    for cfg in repos:
        repo = cfg.get("repo", "").strip()
        if not repo:
            continue
        if repo not in _HISTORY_RAW:
            try:
                raw, _ = _api_releases(repo, None, token)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{repo}: api failed ({exc})")
                try:
                    raw = _atom_releases(repo)
                except Exception as atom_exc:  # noqa: BLE001
                    errors.append(f"{repo}: atom failed ({atom_exc})")
                    raw = []
            _HISTORY_RAW[repo] = raw or []
        include_prerelease = bool(cfg.get("include_prerelease", False))
        for raw_item in _HISTORY_RAW[repo]:
            rel = _normalize_release(raw_item, cfg, include_prerelease)
            if rel and rel.get("published_at") == date_str:
                items.append(rel)

    if not items:
        msg = "no releases on date"
        if errors:
            msg += f"; {len(errors)} repo(s) failed"
        return "skipped", msg

    deduped = {}
    for item in items:
        deduped[(item["repo"], item["id"])] = item
    items = sorted(
        deduped.values(),
        key=lambda item: (item.get("published_at") or "", item.get("repo") or ""),
        reverse=True,
    )
    front_matter = {
        "title": f"开源项目更新追踪 · {date_str}",
        "date": f"{date_str}T08:05:00+08:00",
        "type": "releases",
        "categories": ["开源项目更新追踪"],
        "tags": ["开源项目", "GitHub Releases"],
        "description": f"当天发现 {len(items)} 条开源项目发布更新。",
        "searchHidden": True,
        "baseline": False,
        "historical": True,
        "items": items,
    }
    post_path = CONTENT_DIR / "daily" / "releases" / f"{date_str}.md"
    write_front_matter(post_path, front_matter)
    msg = f"{len(items)} releases"
    if errors:
        msg += f", {len(errors)} repo(s) failed"
    return "ok", msg


def fetch(date_str: str, force: bool = False, historical: bool = False) -> tuple[str, str]:
    post_path = CONTENT_DIR / "daily" / "releases" / f"{date_str}.md"
    if post_path.exists() and not force:
        return "skipped", f"already exists: {post_path.name}"

    config = load_json(CONFIG_DIR / "daily" / "releases.json", {}) or {}
    repos = config.get("repos") or []
    if not repos:
        return "warning", "no repositories configured"

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if historical:
        return _fetch_historical(date_str, repos, token)

    state_path = DATA_DIR / "daily" / "state" / "releases.json"
    state = load_json(state_path, {}) or {}
    state_repos = state.setdefault("repos", {})
    baseline_run = not state_repos

    new_items: list[dict] = []  # populated below from API/Atom
    latest_map: dict[str, dict] = {}
    errors: list[str] = []

    for cfg in repos:
        repo = cfg.get("repo", "").strip()
        if not repo:
            continue
        include_prerelease = bool(cfg.get("include_prerelease", False))
        old = state_repos.get(repo) if isinstance(state_repos.get(repo), dict) else {}
        seen = set(str(x) for x in (old.get("seen_ids") or []))
        initialized = bool(old.get("initialized"))
        etag = old.get("etag")

        raw_releases = None
        new_etag = None
        source = "api"
        try:
            raw_releases, new_etag = _api_releases(repo, etag, token)
        except Exception as exc:  # noqa: BLE001
            source = "atom"
            errors.append(f"{repo}: api->atom ({exc})")
            try:
                raw_releases = _atom_releases(repo)
            except Exception as atom_exc:  # noqa: BLE001
                errors.append(f"{repo}: atom failed ({atom_exc})")
                if isinstance(old.get("latest"), dict):
                    latest_map[repo] = old["latest"]
                continue

        normalized = []
        for item in raw_releases or []:
            rel = _normalize_release(item, cfg, include_prerelease)
            if rel:
                normalized.append(rel)

        if source == "api":
            # 304 means no changes; keep latest from previous state.
            if not raw_releases and etag and old.get("initialized"):
                if isinstance(old.get("latest"), dict):
                    latest_map[repo] = old["latest"]
                continue

            # On first run, keep one latest stable release per repo as a baseline.
            if not initialized:
                if normalized:
                    new_items.append(normalized[0])
                seen.update(rel["id"] for rel in normalized)
            else:
                fresh = [rel for rel in normalized if rel["id"] not in seen]
                new_items.extend(fresh)
                seen.update(rel["id"] for rel in normalized)
        else:
            # Atom fallback has no numeric release id; use its entry id as a stable key.
            if not initialized:
                if normalized:
                    new_items.append(normalized[0])
                seen.update(rel["id"] for rel in normalized)
            else:
                fresh = [rel for rel in normalized if rel["id"] not in seen]
                new_items.extend(fresh)
                seen.update(rel["id"] for rel in normalized)

        latest_rel = normalized[0] if normalized else None
        if latest_rel:
            latest = {
                "repo": repo,
                "name": latest_rel["name"],
                "category": latest_rel["category"],
                "tag": latest_rel["tag"],
                "published_at": latest_rel["published_at"],
                "url": latest_rel["url"],
            }
            latest_map[repo] = latest
            state_repos[repo] = {
                "initialized": True,
                "seen_ids": sorted(seen)[-30:],
                "etag": new_etag or etag,
                "latest": latest,
            }
        elif old:
            state_repos[repo] = old
            if isinstance(old.get("latest"), dict):
                latest_map[repo] = old["latest"]

    now = now_local()
    state["checked_at"] = now.isoformat(timespec="seconds")
    save_json(state_path, state)

    latest_repos = [latest_map[cfg["repo"]] for cfg in repos if cfg.get("repo") in latest_map]
    save_json(
        DATA_DIR / "daily" / "releases_latest.json",
        {
            "updated_at": now.isoformat(timespec="seconds"),
            "repos": latest_repos,
        },
    )

    if not new_items:
        msg = "no new releases"
        if errors:
            msg += f"; {len(errors)} repo(s) failed"
        return ("warning" if len(errors) == len(repos) else "ok"), msg

    # Deduplicate baseline/fallback entries and sort newest first.
    deduped = {}
    for item in new_items:
        deduped[(item["repo"], item["id"])] = item
    items = sorted(
        deduped.values(),
        key=lambda item: (item.get("published_at") or "", item.get("repo") or ""),
        reverse=True,
    )

    is_baseline = baseline_run
    title = f"开源项目更新追踪 · {date_str}" + ("（初始基线）" if is_baseline else "")
    description = (
        f"已开始追踪 {len(items)} 个开源项目的最新版本。"
        if is_baseline
        else f"今天发现 {len(items)} 条开源项目发布更新。"
    )
    front_matter = {
        "title": title,
        "date": f"{date_str}T08:05:00+08:00",
        "type": "releases",
        "categories": ["开源项目更新追踪"],
        "tags": ["开源项目", "GitHub Releases"],
        "description": description,
        "searchHidden": True,
        "baseline": is_baseline,
        "items": items,
    }
    write_front_matter(post_path, front_matter)
    msg = f"{len(items)} releases" + (f", {len(errors)} repo(s) fallback/failed" if errors else "")
    return "ok", msg