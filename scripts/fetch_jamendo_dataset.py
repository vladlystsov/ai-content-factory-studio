"""Download CC-licensed audio candidates from Jamendo to balance the E2 dataset.

This script does NOT embed any API key. Provide it via --client-id or the
JAMENDO_CLIENT_ID environment variable. Do not commit keys/manifests with secrets.

It downloads audio files into a staging directory and writes a JSON manifest with
source/license/attribution metadata so tracks can be reviewed and then labeled with
`tools/dataset_labeler.html`.

Example:
  $env:JAMENDO_CLIENT_ID="..."   # local only
  python scripts/fetch_jamendo_dataset.py --out data/dataset_staging/jamendo --limit-per-bucket 5

Notes:
- Jamendo provides CC-licensed music. Verify license/attribution before using a track.
- Coverage for RU trap/drill/necro/witch-house is usually poor on Jamendo; fill those
  from your own/author-permitted sources.
- Last.fm is useful for discovery/tagging only (no audio downloads).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

API_BASE = "https://api.jamendo.com/v3.0/tracks/"
DEFAULT_AUDIOFORMAT = "mp32"  # mp3 192k
USER_AGENT = "acf-e2-dataset-fetcher/1.0"


@dataclass(frozen=True)
class Bucket:
    name: str
    target_genre: str
    target_mood: str
    params: dict[str, str]
    limit: int


# Default plan targets current E2 gaps after taxonomy normalization:
# genres drill=0, lo-fi=1; moods happy=0, neutral=1; sparse dark/aggressive/calm.
# Taxonomy = product GENRE_LABELS/MOOD_LABELS.
DEFAULT_PLAN: list[Bucket] = [
    Bucket("drill", "drill", "aggressive", {"fuzzytags": "drill+trap", "speed": "high+veryhigh"}, 10),
    Bucket("drill-dark", "drill", "dark", {"fuzzytags": "drill+dark", "speed": "medium+high"}, 6),
    Bucket("lofi-calm", "lo-fi", "calm", {"fuzzytags": "lofi+chillout", "speed": "low+medium"}, 8),
    Bucket("lofi-sad", "lo-fi", "sad", {"fuzzytags": "lofi+sad", "speed": "low+medium"}, 5),
    Bucket("lofi-neutral", "lo-fi", "neutral", {"fuzzytags": "lofi+instrumental", "speed": "low+medium"}, 4),
    Bucket("hiphop-aggressive", "hip-hop", "aggressive", {"fuzzytags": "hiphop+aggressive", "speed": "high+veryhigh"}, 6),
    Bucket("hiphop-dark", "hip-hop", "dark", {"fuzzytags": "hiphop+dark", "speed": "medium+high"}, 4),
    Bucket("rock-energetic", "rock", "energetic", {"fuzzytags": "rock+energetic", "speed": "high+veryhigh"}, 6),
    Bucket("rock-dark", "rock", "dark", {"fuzzytags": "rock+dark", "speed": "medium+high"}, 4),
    Bucket("rnb-calm", "r&b", "calm", {"fuzzytags": "rnb+soul", "speed": "low+medium"}, 6),
    Bucket("rnb-happy", "r&b", "happy", {"fuzzytags": "rnb+happy", "speed": "medium+high"}, 3),
    Bucket("pop-happy", "pop", "happy", {"fuzzytags": "pop+happy", "speed": "medium+high"}, 8),
    Bucket("pop-sad", "pop", "sad", {"fuzzytags": "pop+sad", "speed": "low+medium"}, 3),
    Bucket("electronic-dark", "electronic", "dark", {"fuzzytags": "electronic+dark", "speed": "medium+high"}, 5),
    Bucket("electronic-neutral", "electronic", "neutral", {"fuzzytags": "ambient+instrumental", "speed": "low+medium"}, 5),
]


def _is_commercial_safe(track: dict[str, Any]) -> bool:
    """Reject NC/ND licenses since the product may become commercial."""
    text = " ".join(
        str(track.get(key) or "") for key in ("license_ccurl", "license_name", "license")
    ).lower()
    if not text.strip():
        return False
    markers = ("-nc", "-nd", "noncommercial", "non-commercial", "noderiv", "no derivative")
    return not any(marker in text for marker in markers)


def _request_json(url: str, timeout: int = 30) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-chosen API URL
        return json.loads(resp.read().decode("utf-8"))


def _download(url: str, dest: Path, timeout: int = 120) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as f:  # noqa: S310
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
    tmp.replace(dest)


def _safe_name(text: str) -> str:
    keep = []
    for ch in text.lower():
        if ch.isalnum() or ch in ("-", "_"):
            keep.append(ch)
        elif ch in (" ", ".", "+"):
            keep.append("-")
    out = "".join(keep).strip("-")
    while "--" in out:
        out = out.replace("--", "-")
    return out[:80] or "track"


def fetch_bucket(
    bucket: Bucket,
    *,
    client_id: str,
    out_dir: Path,
    limit: int,
    dry_run: bool,
    include_noncommercial: bool = False,
    seen_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    params = {
        "client_id": client_id,
        "format": "json",
        "limit": str(limit),
        "audioformat": DEFAULT_AUDIOFORMAT,
        "audiodlformat": DEFAULT_AUDIOFORMAT,
        "include": "musicinfo+licenses+stats",
        "groupby": "artist_id",
        **bucket.params,
    }
    url = API_BASE + "?" + urllib.parse.urlencode(params)
    data = _request_json(url)
    headers = data.get("headers", {})
    if headers.get("status") != "success":
        raise RuntimeError(f"Jamendo API error for bucket {bucket.name}: {headers}")
    results = data.get("results", [])
    items: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for track in results:
        track_id = str(track.get("id"))
        if seen_ids is not None and track_id in seen_ids:
            continue
        if not include_noncommercial and not _is_commercial_safe(track):
            skipped.append(
                {
                    "jamendo_id": track_id,
                    "bucket": bucket.name,
                    "title": str(track.get("name") or ""),
                    "license": track.get("license_ccurl") or "",
                    "license_name": track.get("license_name") or "",
                    "reason": "non-commercial or unknown license",
                }
            )
            continue
        if seen_ids is not None:
            seen_ids.add(track_id)
        name = str(track.get("name") or "track")
        artist = str(track.get("artist_name") or "unknown")
        filename = f"jamendo_{track_id}_{_safe_name(artist)}_{_safe_name(name)}.mp3"
        dest = out_dir / bucket.name / filename
        download_url = track.get("audiodownload") or track.get("audio")
        if not download_url:
            continue
        license_url = track.get("license_ccurl") or ""
        record = {
            "source": "jamendo",
            "jamendo_id": track_id,
            "bucket": bucket.name,
            "suggested_genre": bucket.target_genre,
            "suggested_mood": bucket.target_mood,
            "title": name,
            "artist": artist,
            "duration_sec": track.get("duration"),
            "jamendo_url": track.get("shareurl") or track.get("shorturl") or "",
            "audio_download_url": download_url,
            "license": license_url,
            "license_name": track.get("license_name") or "",
            "tags": (track.get("musicinfo") or {}).get("tags") or {},
            "local_path": str(dest),
            "downloaded": False,
        }
        if dest.exists() and dest.stat().st_size > 0:
            record["downloaded"] = True
        elif not dry_run:
            _download(download_url, dest)
            record["downloaded"] = True
            time.sleep(0.2)
        items.append(record)
    return items, skipped


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Download Jamendo CC audio candidates for E2 dataset balancing.")
    p.add_argument("--client-id", default=os.environ.get("JAMENDO_CLIENT_ID"), help="Jamendo client_id (or env JAMENDO_CLIENT_ID).")
    p.add_argument("--out", default="data/dataset_staging/jamendo", help="Output directory (default: data/dataset_staging/jamendo).")
    p.add_argument("--limit-per-bucket", type=int, default=0, help="Override per-bucket limit (0 = use bucket default).")
    p.add_argument("--buckets", default="", help="Comma-separated bucket names to fetch (default: all).")
    p.add_argument(
        "--include-noncommercial",
        action="store_true",
        help="Also fetch NC/ND or unknown-license tracks (not recommended for a commercial product).",
    )
    p.add_argument("--dry-run", action="store_true", help="Only query API and write manifest, do not download audio.")
    p.add_argument("--manifest", default="", help="Manifest path (default: <out>/manifest.json).")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.client_id:
        print("ERROR: provide --client-id or set JAMENDO_CLIENT_ID env var (do not commit it).", file=sys.stderr)
        return 2
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = Path(args.manifest) if args.manifest else out_dir / "manifest.json"

    selected = DEFAULT_PLAN
    if args.buckets.strip():
        requested = [item.strip() for item in args.buckets.split(",") if item.strip()]
        known = {bucket.name for bucket in DEFAULT_PLAN}
        unknown = sorted(set(requested) - known)
        if unknown:
            print(f"ERROR: unknown buckets {unknown}; known: {sorted(known)}", file=sys.stderr)
            return 2
        selected = [bucket for bucket in DEFAULT_PLAN if bucket.name in set(requested)]

    all_items: list[dict[str, Any]] = []
    all_skipped: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for bucket in selected:
        limit = args.limit_per_bucket if args.limit_per_bucket > 0 else bucket.limit
        try:
            items, skipped = fetch_bucket(
                bucket,
                client_id=args.client_id,
                out_dir=out_dir,
                limit=limit,
                dry_run=args.dry_run,
                include_noncommercial=args.include_noncommercial,
                seen_ids=seen_ids,
            )
            all_items.extend(items)
            all_skipped.extend(skipped)
            print(
                f"[{bucket.name}] {len(items)} tracks (target {bucket.target_genre}/{bucket.target_mood}); "
                f"skipped licenses: {len(skipped)}"
            )
        except Exception as exc:  # noqa: BLE001 - report and continue other buckets
            errors.append({"bucket": bucket.name, "error": str(exc)})
            print(f"[{bucket.name}] ERROR: {exc}", file=sys.stderr)

    manifest = {
        "schema_version": 1,
        "source": "jamendo",
        "generated_at_unix": int(time.time()),
        "dry_run": args.dry_run,
        "include_noncommercial": args.include_noncommercial,
        "out_dir": str(out_dir),
        "buckets": [
            {"name": b.name, "target_genre": b.target_genre, "target_mood": b.target_mood, "params": b.params, "limit": b.limit}
            for b in selected
        ],
        "items": all_items,
        "skipped_licenses": all_skipped,
        "errors": errors,
        "note": "Review licenses/attribution before use. Suggested labels are hints; confirm via dataset_labeler.",
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Manifest: {manifest_path} ({len(all_items)} items, {len(all_skipped)} skipped licenses, "
        f"{len(errors)} errors)"
    )
    return 1 if errors and not all_items else 0


if __name__ == "__main__":
    raise SystemExit(main())
