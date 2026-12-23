from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote, quote_plus
from urllib.request import Request, urlopen

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from app.api.deps import AuthDep, LibraryServiceDep, SettingsDep
from app.assets.library import LibraryError

router = APIRouter(prefix="/api/library", tags=["library"])

MEDIA_TYPES = {
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}


def _media_type_for(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in MEDIA_TYPES:
        return MEDIA_TYPES[suffix]
    guessed, _encoding = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _fetch_json(url: str, timeout: int = 30) -> dict[str, Any]:
    req = Request(url, headers={"User-Agent": "acf-studio/1.0 (library search)"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed host
        return json.loads(resp.read().decode("utf-8"))


@router.get("/wikimedia/search")
def wikimedia_search(
    q: str = Query(min_length=2, max_length=120),
    kind: str = Query(default="video", pattern="^(video|image)$"),
    limit: int = Query(default=20, ge=1, le=40),
) -> dict[str, Any]:
    """Search Wikimedia Commons media files (no API key)."""
    def _run_search(query: str) -> list[str]:
        search_url = (
            "https://commons.wikimedia.org/w/api.php?action=query&list=search"
            f"&srsearch={quote_plus(query)}&srnamespace=6&srlimit={max(limit, 20)}"
            "&format=json&origin=*"
        )
        data = _fetch_json(search_url, timeout=25)
        results = ((data.get("query") or {}).get("search") or [])
        return [str(r.get("title") or "") for r in results if r.get("title")]

    filetype = "video" if kind == "video" else "bitmap"
    titles: list[str] = []
    try:
        titles = _run_search(f"{q} filetype:{filetype}")
        if not titles:
            # fallback: plain search, filter by mime below
            titles = _run_search(q)
    except Exception as exc:
        return {"items": [], "provider": "wikimedia", "q": q, "kind": kind, "error": f"Не удалось запросить Wikimedia Commons: {exc}"}

    if not titles:
        return {"items": [], "provider": "wikimedia", "q": q, "kind": kind}

    info_url = (
        "https://commons.wikimedia.org/w/api.php?action=query"
        "&titles=" + quote("|".join(titles[:max(limit, 20)]), safe="|:()'-,._ ")
        + "&prop=imageinfo&iiprop=url|mime|size|extmetadata|mediatype"
        "&iiurlwidth=640&format=json&origin=*"
    )
    try:
        data2 = _fetch_json(info_url, timeout=25)
    except Exception as exc:
        return {"items": [], "provider": "wikimedia", "q": q, "kind": kind, "error": f"Не удалось получить метаданные Wikimedia: {exc}"}

    pages = ((data2.get("query") or {}).get("pages") or {})
    order = {t: i for i, t in enumerate(titles)}
    page_list = sorted(pages.values(), key=lambda p: order.get(str(p.get("title") or ""), 10_000))
    items: list[dict[str, Any]] = []
    for page in page_list:
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = (info.get("mime") or "").lower()
        mediatype = str(info.get("mediatype") or "").upper()
        if kind == "video":
            if not (mime.startswith("video/") or mediatype == "VIDEO"):
                continue
        else:
            if not (mime.startswith("image/") or mediatype in {"BITMAP", "DRAWING"}):
                continue
        extmeta = info.get("extmetadata") or {}
        license_name = ((extmeta.get("LicenseShortName") or {}).get("value") or "").strip()
        title = (page.get("title") or "").replace("File:", "")
        duration = info.get("duration")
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
                "duration_sec": (duration if isinstance(duration, (int, float)) else None),
                "license": license_name,
            }
        )
        if len(items) >= limit:
            break
    return {"items": items, "provider": "wikimedia", "q": q, "kind": kind}

@router.get("/freesound/search")
def freesound_search(
    _auth: AuthDep,
    settings: SettingsDep,
    q: str = Query(min_length=2, max_length=120),
    limit: int = Query(default=20, ge=1, le=40),
    license: str = Query(default="any", pattern="^(any|cc0|cc-by|cc-by-nc)$"),
) -> dict[str, Any]:
    """Search Freesound SFX/music (requires ACF_FREESOUND_API_KEY)."""
    key = (settings.freesound_api_key or "").strip()
    if not key:
        return {"items": [], "provider": "freesound", "q": q, "error": "Freesound API key is not configured (ACF_FREESOUND_API_KEY)."}
    filter_map = {
        "cc0": 'license:"Creative Commons 0"',
        "cc-by": 'license:"Attribution"',
        "cc-by-nc": 'license:"Attribution Noncommercial"',
    }
    flt = filter_map.get(license)
    url = (
        "https://freesound.org/apiv2/search/text/?"
        f"query={quote_plus(q)}&page_size={limit}"
        "&fields=id,name,previews,license,username,duration,tags,download,url"
        f"&token={quote_plus(key)}"
    )
    if flt:
        url += f"&filter={quote_plus(flt)}"
    try:
        data = _fetch_json(url, timeout=30)
    except Exception as exc:
        return {"items": [], "provider": "freesound", "q": q, "error": f"Не удалось запросить Freesound: {exc}"}
    items: list[dict[str, Any]] = []
    for r in (data.get("results") or []):
        if not isinstance(r, dict):
            continue
        previews = r.get("previews") if isinstance(r.get("previews"), dict) else {}
        preview = previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3") or previews.get("preview-hq-ogg")
        items.append({
            "id": str(r.get("id")),
            "provider": "freesound",
            "kind": "audio",
            "title": r.get("name") or f"freesound-{r.get('id')}",
            "thumb_url": None,
            "preview_url": preview,
            "source_url": r.get("url") or f"https://freesound.org/people/{r.get('username','')}/sounds/{r.get('id')}/",
            "mime": "audio/mpeg" if preview else None,
            "duration_sec": r.get("duration") if isinstance(r.get("duration"), (int, float)) else None,
            "license": r.get("license"),
            "author": r.get("username"),
            "tags": r.get("tags") if isinstance(r.get("tags"), list) else [],
        })
    return {"items": items, "provider": "freesound", "q": q}


@router.get("/jamendo/search")
def jamendo_search(
    _auth: AuthDep,
    settings: SettingsDep,
    q: str = Query(min_length=2, max_length=120),
    limit: int = Query(default=20, ge=1, le=40),
) -> dict[str, Any]:
    """Search Jamendo music tracks (requires ACF_JAMENDO_CLIENT_ID)."""
    client_id = (settings.jamendo_client_id or "").strip()
    if not client_id:
        return {"items": [], "provider": "jamendo", "q": q, "error": "Jamendo client_id is not configured (ACF_JAMENDO_CLIENT_ID)."}
    url = (
        "https://api.jamendo.com/v3.0/tracks/?format=json"
        f"&limit={limit}&search={quote_plus(q)}&client_id={quote_plus(client_id)}"
        "&audioformat=mp32&imagesize=200&include=musicinfo&fullcount=true"
    )
    try:
        data = _fetch_json(url, timeout=35)
    except Exception as exc:
        return {"items": [], "provider": "jamendo", "q": q, "error": f"Не удалось запросить Jamendo: {exc}"}
    items: list[dict[str, Any]] = []
    for r in (data.get("results") or []):
        if not isinstance(r, dict):
            continue
        items.append({
            "id": str(r.get("id")),
            "provider": "jamendo",
            "kind": "audio",
            "title": r.get("name") or f"jamendo-{r.get('id')}",
            "thumb_url": r.get("album_image") or r.get("image"),
            "preview_url": r.get("audio") or r.get("audiodownload"),
            "source_url": r.get("shareurl") or r.get("shorturl"),
            "mime": "audio/mpeg",
            "duration_sec": r.get("duration") if isinstance(r.get("duration"), (int, float)) else None,
            "license": r.get("license_ccurl"),
            "author": r.get("artist_name"),
            "tags": [],
        })
    return {"items": items, "provider": "jamendo", "q": q}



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


# Concat-inspired asset library: catalog comes from a signed-by-hash manifest,
# files are never embedded in the repo and are downloaded lazily into
# `<workspace>/cache/assets/<sha256>/` only after sha256 verification.
@router.get("/assets/catalog")
def asset_library_catalog(
    _auth: AuthDep,
    service: LibraryServiceDep,
    refresh: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    return service.catalog(refresh=refresh)


@router.post("/assets/{asset_id}/download")
def asset_library_download(
    asset_id: str,
    _auth: AuthDep,
    service: LibraryServiceDep,
) -> dict[str, Any]:
    entry = service.find(asset_id)
    path, downloaded = service.ensure_downloaded(entry)
    data = entry.public_dict()
    data["cached"] = True
    size = path.stat().st_size if path.is_file() else 0
    return {
        "asset": data,
        "downloaded": downloaded,
        "bytes": size,
        "file_url": f"/api/library/assets/{quote(entry.id, safe='')}/file",
    }


@router.get("/assets/{asset_id}/file")
def asset_library_file(
    asset_id: str,
    _auth: AuthDep,
    service: LibraryServiceDep,
) -> FileResponse:
    entry = service.find(asset_id)
    path = service.cache_file(entry)
    if not service.is_cached(entry):
        raise LibraryError(
            "library_asset_not_cached",
            f"Ассет «{entry.id}» ещё не скачан в локальный кэш",
        )
    return FileResponse(
        path,
        media_type=_media_type_for(path),
        headers={
            "Content-Disposition": f'inline; filename="{path.name}"',
            "Cache-Control": "private, max-age=86400",
        },
    )
