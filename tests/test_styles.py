from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from tests.helpers import fake_client


def _login(client: Any) -> str:
    login = client.post("/api/auth/local")
    assert login.status_code == 200, login.text
    return login.json()["user"]["id"]


def _cmap_table(*, cyrillic: bool) -> bytes:
    start, end = (0x0401, 0x0451) if cyrillic else (0x0041, 0x005A)
    seg_count = 1
    subtable = struct.pack(
        ">HHHHHHH",
        4,  # format
        24,  # length
        0,  # language
        seg_count * 2,
        2,  # searchRange
        0,  # entrySelector
        0,  # rangeShift
    )
    subtable += struct.pack(">H", end)
    subtable += struct.pack(">H", 0)  # reservedPad
    subtable += struct.pack(">H", start)
    subtable += struct.pack(">H", 1)  # idDelta (glyph = code + 1, never 0)
    subtable += struct.pack(">H", 0)  # idRangeOffset
    header = struct.pack(">HHHH", 0, 1, 3, 1)
    header += struct.pack(">I", 12)
    return header + subtable


def _name_table(family: str, subfamily: str = "Regular") -> bytes:
    records: list[bytes] = []
    strings = b""
    for name_id, text in ((1, family), (2, subfamily)):
        raw = text.encode("utf-16-be")
        records.append(
            struct.pack(">HHHHHH", 3, 1, 0x0409, name_id, len(raw), len(strings))
        )
        strings += raw
    string_offset = 6 + 12 * len(records)
    return struct.pack(">HHH", 0, len(records), string_offset) + b"".join(records) + strings


def _font_bytes(*, cyrillic: bool, family: str = "Test Sans", weight: int = 600) -> bytes:
    os2 = struct.pack(">HhH", 4, 500, weight) + b"\x00" * 12
    tables = {
        b"cmap": _cmap_table(cyrillic=cyrillic),
        b"name": _name_table(family),
        b"OS/2": os2,
    }
    num_tables = len(tables)
    offset = 12 + 16 * num_tables
    directory = struct.pack(">IHHHH", 0x00010000, num_tables, 0, 0, 0)
    payload = b""
    for tag, data in tables.items():
        directory += struct.pack(">4sIII", tag, 0, offset + len(payload), len(data))
        payload += data
        padding = (-len(data)) % 4
        payload += b"\x00" * padding
    return directory + payload


def _upload_font(
    client: Any, filename: str, data: bytes, content_type: str = "font/ttf"
) -> Any:
    return client.post("/api/fonts", files={"file": (filename, data, content_type)})


def test_bundled_fonts_and_presets(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        _login(client)
        fonts_response = client.get("/api/fonts")
        assert fonts_response.status_code == 200, fonts_response.text
        fonts = fonts_response.json()["fonts"]
        assert [font["id"] for font in fonts] == [
            "bundled-inter",
            "bundled-pt-sans",
            "bundled-montserrat",
            "bundled-noto-sans",
        ]
        for font in fonts:
            assert font["source"] == "bundled"
            assert font["has_cyrillic"] is True
            assert font["license"] == "OFL-1.1"
            assert font["url"] is None

        presets_response = client.get("/api/presets")
        assert presets_response.status_code == 200, presets_response.text
        presets = presets_response.json()["presets"]
        assert [preset["id"] for preset in presets] == [
            "hook-dark-01",
            "lyrics-clean-01",
            "lyrics-karaoke-01",
            "caption-pill-01",
        ]
        assert all(preset["builtin"] is True for preset in presets)
        hook = presets[0]["config"]
        assert hook["safe_top"] == 250
        assert hook["safe_bottom"] == 350
        assert hook["color"] == "#FFFFFF"
        assert hook["animation"] == "pop"
        karaoke = next(preset for preset in presets if preset["id"] == "lyrics-karaoke-01")
        assert karaoke["config"]["karaoke"] is True


def test_font_upload_cyrillic_check_download_and_errors(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        user_id = _login(client)
        data = _font_bytes(cyrillic=True, family="Test Sans", weight=600)
        uploaded = _upload_font(client, "TestSans.ttf", data)
        assert uploaded.status_code == 201, uploaded.text
        font = uploaded.json()["font"]
        assert font["family"] == "Test Sans"
        assert font["style"] == "Regular"
        assert font["weight"] == 600
        assert font["has_cyrillic"] is True
        assert font["source"] == "user"
        assert font["license"] == "user-uploaded"
        assert font["url"] == f"/api/fonts/{font['id']}/file"

        listed = client.get("/api/fonts").json()["fonts"]
        assert font["id"] in [item["id"] for item in listed]
        stored = tmp_path / "ws" / user_id / "fonts" / f"{font['id']}__TestSans.ttf"
        assert stored.is_file()

        downloaded = client.get(font["url"])
        assert downloaded.status_code == 200
        assert downloaded.content == data
        assert downloaded.headers["content-type"].startswith("font/")

        latin_only = _upload_font(
            client, "LatinOnly.ttf", _font_bytes(cyrillic=False, family="Latin Only")
        )
        assert latin_only.status_code == 201, latin_only.text
        assert latin_only.json()["font"]["family"] == "Latin Only"
        assert latin_only.json()["font"]["has_cyrillic"] is False

        for filename, payload, expected_code in [
            ("font.woff2", b"wOF2" + b"\x00" * 60, "invalid_font"),
            ("garbage.ttf", b"not a real font file", "invalid_font"),
            ("empty.ttf", b"", "invalid_font"),
            ("font.txt", b"hello", "invalid_font"),
        ]:
            response = _upload_font(client, filename, payload)
            assert response.status_code == 400, (filename, response.text)
            assert response.json()["detail"]["code"] == expected_code

        toon = _upload_font(client, "truncated.otf", b"OTTO" + b"\x00" * 8)
        assert toon.status_code == 400
        assert toon.json()["detail"]["code"] == "invalid_font"

        missing = client.get("/api/fonts/nope/file")
        assert missing.status_code == 404
        assert missing.json()["detail"]["code"] == "font_not_found"
        bad_id = client.get("/api/fonts/bad.id/file")
        assert bad_id.status_code == 404
        assert bad_id.json()["detail"]["code"] == "font_not_found"


def test_preset_creation_and_validation(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        _login(client)
        payload = {
            "name": "Мой стиль",
            "kind": "lyrics",
            "config": {
                "font_family": "PT Sans",
                "font_size": 48,
                "color": "#ffcc00",
                "outline_color": "#000000",
                "outline_width": 5,
                "shadow": 2,
                "box": False,
                "letter_spacing": 1.5,
                "safe_top": 260,
                "safe_bottom": 360,
                "animation": "pop",
                "karaoke": True,
            },
        }
        created = client.post("/api/presets", json=payload)
        assert created.status_code == 201, created.text
        preset = created.json()["preset"]
        assert preset["id"].startswith("preset-")
        assert preset["name"] == "Мой стиль"
        assert preset["kind"] == "lyrics"
        assert preset["builtin"] is False
        assert preset["config"]["color"] == "#FFCC00"
        assert preset["config"]["karaoke"] is True
        assert preset["config"]["font_size"] == 48

        presets = client.get("/api/presets").json()["presets"]
        assert preset["id"] in [item["id"] for item in presets]
        assert len(presets) == 5
        presets_file = tmp_path / "ws"
        assert list(presets_file.glob("*/style_presets.json"))

        blank_name = client.post(
            "/api/presets", json={"name": "   ", "kind": "hook"}
        )
        assert blank_name.status_code == 400
        assert blank_name.json()["detail"]["code"] == "invalid_style"

        bad_color = client.post(
            "/api/presets",
            json={"name": "Bad", "kind": "hook", "config": {"color": "#fff"}},
        )
        assert bad_color.status_code == 422
        bad_kind = client.post(
            "/api/presets", json={"name": "Bad", "kind": "title"}
        )
        assert bad_kind.status_code == 422
        bad_zones = client.post(
            "/api/presets",
            json={"name": "Bad", "kind": "hook", "config": {"safe_top": 1800}},
        )
        assert bad_zones.status_code == 422
        bad_animation = client.post(
            "/api/presets",
            json={"name": "Bad", "kind": "hook", "config": {"animation": "spin"}},
        )
        assert bad_animation.status_code == 422
