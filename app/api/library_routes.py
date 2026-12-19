from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

from fastapi import APIRouter, Query

router = APIRouter(prefix="/api/library", tags=["library"])


def _fetch_json(url: str) -> dict[str, Any]:
    req = Request(url, headers={"User-Agent": "acf-studio/1.0 (library search)"})
    with urlopen(req, timeout=20) as resp:  # noqa: S310 - fixed host
        return json.loads(resp.read().decode("utf-8"))


@router.get("/wikimedia/search")
def wikimedia_search(
    q: str = Query(min_length=2, max_length=120),
    kind: str = Query(default="video", pattern="^(video|image)$"),
    limit: int = Query(default=20, ge=1, le=40),
) -> dict[str, Any]:
    """Search Wikimedia Commons media files (no API key)."""
    # filetype filter via search keyword; namespace 6 is File:
    query = f"{q} filetype:{'video' if kind == 'video' else 'bitmap'}"
    url = (
        "https://commons.wikimedia.org/w/api.php?action=query&generator=search"
        f"&gsrsearch={quote_plus(query)}&gsrnamespace=6&gsrlimit={limit}"
        "&prop=imageinfo&iiprop=url|mime|size|extmetadata|mediatype"
        "&iiurlwidth=640&format=json&origin=*"
    )
    try:
        data = _fetch_json(url)
    except Exception as exc:
        return {"items": [], "error": f"Не удалось запросить Wikimedia Commons: {exc}"}

    pages = ((data.get("query") or {}).get("pages") or {})
    items: list[dict[str, Any]] = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = (info.get("mime") or "").lower()
        if kind == "video" and not mime.startswith("video/") and info.get("mediatype") != "VIDEO":
            continue
        if kind == "image" and not mime.startswith("image/"):
            continue
        extmeta = info.get("extmetadata") or {}
        license_name = ((extmeta.get("LicenseShortName") or {}).get("value") or "").strip()
        title = (page.get("title") or "").replace("File:", "")
        items.append(
            {
                "id": str(page.get("pageid")),
                "provider": "wikimedia",
                "kind": "video" if kind == "video" else "image",
                "title": title,
                "thumb_url": info.get("thumburl") or info.get("url"),
                "preview_url": info.get("url"),
                "source_url": info.get("descriptionurl") or info.get("url"),
                "mime": mime,
                "width": info.get("width"),
                "height": info.get("height"),
                "duration_sec": (info.get("duration") if isinstance(info.get("duration"), (int, float)) else None),
                "license": license_name,
            }
        )
    # stable order
    items.sort(key=lambda x: x.get("title", ""))
    return {"items": items, "provider": "wikimedia", "q": q, "kind": kind}
