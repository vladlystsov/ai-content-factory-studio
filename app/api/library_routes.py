from __future__ import annotations

import json
import re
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


CURATED_FONTS = [
    "Roboto", "Montserrat", "Oswald", "Bebas Neue", "Inter", "Rubik",
    "PT Sans", "PT Serif", "Playfair Display", "Cormorant Garamond",
    "Lobster", "Comfortaa", "Manrope", "Raleway", "Ubuntu",
]


@router.get("/fonts/catalog")
def fonts_catalog() -> dict[str, Any]:
    return {"items": [{"family": name} for name in CURATED_FONTS]}


@router.get("/fonts/resolve")
def font_resolve(family: str = Query(min_length=1, max_length=80)) -> dict[str, Any]:
    """Resolve a Google Fonts family to downloadable font file URLs (no API key)."""
    fam = family.strip()
    css_url = f"https://fonts.googleapis.com/css2?family={quote_plus(fam)}:wght@400;700&display=swap"
    req = Request(css_url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(req, timeout=20) as resp:  # noqa: S310 - fixed host
            css = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return {"family": fam, "variants": [], "error": f"Не удалось получить шрифт: {exc}"}

    # extract url(...) and weight
    variants: list[dict[str, Any]] = []
    blocks = re.split(r"@font-face\s*\{", css)
    for block in blocks[1:]:
        weight_m = re.search(r"font-weight:\s*(\d+)", block)
        style_m = re.search(r"font-style:\s*(\w+)", block)
        url_m = re.search(r"url\((https://[^)]+)\)", block)
        if not url_m:
            continue
        url = url_m.group(1)
        weight = int(weight_m.group(1)) if weight_m else 400
        style = style_m.group(1) if style_m else "normal"
        name = f"{fam}-{weight}{'-' + style if style != 'normal' else ''}.ttf"
        variants.append({"name": name, "weight": weight, "style": style, "url": url, "format": "ttf"})
    # de-dup by url
    seen = set()
    uniq = []
    for v in variants:
        if v["url"] in seen:
            continue
        seen.add(v["url"])
        uniq.append(v)
    return {"family": fam, "variants": uniq, "preview_css_url": css_url}
