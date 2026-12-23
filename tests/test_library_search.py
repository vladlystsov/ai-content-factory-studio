from __future__ import annotations

from pathlib import Path
from typing import Any

import app.api.library_routes as library_routes
from tests.helpers import fake_client


def _login(client) -> None:
    response = client.post("/api/auth/local")
    assert response.status_code == 200, response.text


def test_wikimedia_search_encodes_batch_titles_and_filters_kind(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []

    def fake_fetch(url: str, timeout: int = 30) -> dict[str, Any]:
        calls.append(url)
        assert " " not in url, url
        if "api.wikimedia.org/core/v1/commons/search/page" in url:
            return {
                "pages": [
                    {"key": "File:Nature_one.webm"},
                    {"key": "File:Nature_photo.jpg"},
                ]
            }
        assert "commons.wikimedia.org/w/api.php" in url
        return {
            "query": {
                "pages": {
                    "2": {
                        "pageid": 2,
                        "title": "File:Nature photo.jpg",
                        "imageinfo": [
                            {
                                "url": "https://upload.test/photo.jpg",
                                "thumburl": "https://thumb.test/photo.jpg",
                                "mime": "image/jpeg",
                                "mediatype": "BITMAP",
                                "width": 1280,
                                "height": 720,
                            }
                        ],
                    },
                    "1": {
                        "pageid": 1,
                        "title": "File:Nature one.webm",
                        "imageinfo": [
                            {
                                "url": "https://upload.test/nature.webm",
                                "thumburl": "https://thumb.test/nature.webm",
                                "mime": "video/webm",
                                "mediatype": "VIDEO",
                                "width": 1920,
                                "height": 1080,
                                "duration": "12.5",
                                "extmetadata": {
                                    "LicenseShortName": {"value": "CC0"},
                                },
                            }
                        ],
                    },
                }
            },
        }

    monkeypatch.setattr(library_routes, "_fetch_json", fake_fetch)
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        _login(client)
        response = client.get(
            "/api/library/wikimedia/search",
            params={"q": "nature calm", "kind": "video", "limit": 5},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert "error" not in body
        assert len(calls) == 2
        assert "titles=File%3ANature%20one.webm|File%3ANature%20photo.jpg" in calls[1]
        items = body["items"]
        assert [item["title"] for item in items] == ["Nature one.webm"]
        assert items[0]["kind"] == "video"
        assert items[0]["preview_url"] == "https://upload.test/nature.webm"
        assert items[0]["thumb_url"] == "https://thumb.test/nature.webm"
        assert items[0]["duration_sec"] == 12.5
        assert items[0]["license"] == "CC0"


def test_wikimedia_search_falls_back_to_commons_api(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    def fake_fetch(url: str, timeout: int = 30) -> dict[str, Any]:
        calls.append(url)
        assert " " not in url, url
        if "api.wikimedia.org/core/v1/commons/search/page" in url:
            raise OSError("gateway unavailable")
        if "list=search" in url:
            return {
                "query": {
                    "search": [
                        {"title": "File:Snowfall in city.webm"},
                    ]
                }
            }
        return {
            "query": {
                "pages": {
                    "7": {
                        "pageid": 7,
                        "title": "File:Snowfall in city.webm",
                        "imageinfo": [
                            {
                                "url": "https://upload.test/snow.webm",
                                "thumburl": "https://thumb.test/snow.webm",
                                "mime": "video/webm",
                                "mediatype": "VIDEO",
                                "width": 720,
                                "height": 1280,
                                "duration": 4,
                            }
                        ],
                    }
                }
            }
        }

    monkeypatch.setattr(library_routes, "_fetch_json", fake_fetch)
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        _login(client)
        response = client.get(
            "/api/library/wikimedia/search",
            params={"q": "snow city", "kind": "video", "limit": 5},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert "error" not in body
        assert [item["title"] for item in body["items"]] == ["Snowfall in city.webm"]
        assert len(calls) == 3
        assert "filetype%3Avideo" in calls[1] or "filetype:video" in calls[1]
