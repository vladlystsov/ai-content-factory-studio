"""Minimal SFNT/WOFF font inspection without external dependencies.

The M4 skeleton needs a reliable Cyrillic check for uploaded TTF/OTF/WOFF files
before fontTools becomes a runtime dependency. We parse only the `cmap`, `name`
and `OS/2` tables; malformed fonts raise `FontValidationError`.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import PurePath

from app.footage.errors import FontValidationError

CYRILLIC_PROBES = (0x0401, 0x0410, 0x042F, 0x0430, 0x044F, 0x0451)
SUPPORTED_EXTENSIONS = {".ttf", ".otf", ".woff"}
SFNT_SIGNATURES = {b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"}


@dataclass(frozen=True)
class FontProbe:
    family: str
    style: str
    weight: int
    has_cyrillic: bool


def _u16(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise FontValidationError("Шрифт повреждён: неожиданный конец таблицы")
    return struct.unpack_from(">H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise FontValidationError("Шрифт повреждён: неожиданный конец таблицы")
    return struct.unpack_from(">I", data, offset)[0]


def _extract_tables(data: bytes) -> dict[bytes, bytes]:
    if len(data) < 12:
        raise FontValidationError("Файл шрифта слишком маленький")
    signature = data[:4]
    if signature == b"wOFF":
        if len(data) < 44:
            raise FontValidationError("WOFF-заголовок повреждён")
        num_tables = _u16(data, 12)
        tables: dict[bytes, bytes] = {}
        for index in range(num_tables):
            record = 44 + index * 20
            if record + 20 > len(data):
                raise FontValidationError("WOFF-таблица повреждена")
            tag = data[record : record + 4]
            offset = _u32(data, record + 4)
            comp_length = _u32(data, record + 8)
            orig_length = _u32(data, record + 12)
            raw = data[offset : offset + comp_length]
            if len(raw) != comp_length:
                raise FontValidationError("WOFF-таблица обрезана")
            if comp_length < orig_length:
                try:
                    raw = zlib.decompress(raw)
                except zlib.error as exc:
                    raise FontValidationError("WOFF-таблица не распаковывается") from exc
            tables[tag] = raw[:orig_length]
        return tables
    if signature == b"wOF2":
        raise FontValidationError("WOFF2 пока не поддерживается — используйте .ttf/.otf/.woff")
    if signature == b"ttcf":
        raise FontValidationError("Коллекции TTC не поддерживаются — выберите один шрифт")
    if signature not in SFNT_SIGNATURES:
        raise FontValidationError("Неизвестный формат шрифта")
    num_tables = _u16(data, 4)
    tables = {}
    for index in range(num_tables):
        record = 12 + index * 16
        if record + 16 > len(data):
            raise FontValidationError("Таблица шрифта повреждена")
        tag = data[record : record + 4]
        offset = _u32(data, record + 8)
        length = _u32(data, record + 12)
        raw = data[offset : offset + length]
        if len(raw) != length:
            raise FontValidationError("Таблица шрифта обрезана")
        tables[tag] = raw
    return tables


def _format4_covered(cmap: bytes, offset: int) -> set[int]:
    covered: set[int] = set()
    if offset + 14 > len(cmap):
        return covered
    seg_count_x2 = _u16(cmap, offset + 6)
    seg_count = seg_count_x2 // 2
    end_codes_offset = offset + 14
    start_codes_offset = end_codes_offset + seg_count * 2 + 2
    deltas_offset = start_codes_offset + seg_count * 2
    range_offsets_offset = deltas_offset + seg_count * 2
    if range_offsets_offset + seg_count * 2 > len(cmap):
        return covered
    for probe in CYRILLIC_PROBES:
        for index in range(seg_count):
            end_code = _u16(cmap, end_codes_offset + index * 2)
            start_code = _u16(cmap, start_codes_offset + index * 2)
            if not start_code <= probe <= end_code:
                continue
            delta = struct.unpack_from(">h", cmap, deltas_offset + index * 2)[0]
            range_offset_pos = range_offsets_offset + index * 2
            range_offset = _u16(cmap, range_offset_pos)
            if range_offset == 0:
                glyph = (probe + delta) & 0xFFFF
            else:
                glyph_pos = range_offset_pos + range_offset + 2 * (probe - start_code)
                if glyph_pos + 2 > len(cmap):
                    continue
                glyph = _u16(cmap, glyph_pos)
                if glyph != 0:
                    glyph = (glyph + delta) & 0xFFFF
            if glyph != 0:
                covered.add(probe)
            break
    return covered


def _format12_covered(cmap: bytes, offset: int) -> set[int]:
    covered: set[int] = set()
    if offset + 16 > len(cmap):
        return covered
    num_groups = _u32(cmap, offset + 12)
    for index in range(num_groups):
        group = offset + 16 + index * 12
        if group + 12 > len(cmap):
            break
        start = _u32(cmap, group)
        end = _u32(cmap, group + 4)
        start_glyph = _u32(cmap, group + 8)
        for probe in CYRILLIC_PROBES:
            if start <= probe <= end and start_glyph + (probe - start) != 0:
                covered.add(probe)
        if len(covered) == len(CYRILLIC_PROBES):
            break
    return covered


def _cmap_covers_cyrillic(cmap: bytes) -> bool:
    if len(cmap) < 4:
        return False
    num_tables = _u16(cmap, 2)
    covered: set[int] = set()
    for index in range(num_tables):
        record = 4 + index * 8
        if record + 8 > len(cmap):
            break
        platform_id = _u16(cmap, record)
        encoding_id = _u16(cmap, record + 2)
        subtable_offset = _u32(cmap, record + 4)
        if subtable_offset + 2 > len(cmap):
            continue
        if platform_id not in (0, 3) and encoding_id not in (0, 1, 10):
            continue
        fmt = _u16(cmap, subtable_offset)
        if fmt == 4:
            covered.update(_format4_covered(cmap, subtable_offset))
        elif fmt == 12:
            covered.update(_format12_covered(cmap, subtable_offset))
        if len(covered) == len(CYRILLIC_PROBES):
            return True
    return len(covered) == len(CYRILLIC_PROBES)


def _decode_name_record(platform_id: int, raw: bytes) -> str:
    if platform_id in (0, 3):
        try:
            return raw.decode("utf-16-be").strip("\x00 ").strip()
        except UnicodeDecodeError:
            return ""
    if platform_id == 1:
        return raw.decode("mac_roman", errors="ignore").strip()
    return ""


def _parse_names(name: bytes) -> tuple[str | None, str | None]:
    if len(name) < 6:
        return None, None
    count = _u16(name, 2)
    string_offset = _u16(name, 4)
    family: str | None = None
    subfamily: str | None = None
    for index in range(count):
        record = 6 + index * 12
        if record + 12 > len(name):
            break
        platform_id = _u16(name, record)
        name_id = _u16(name, record + 6)
        length = _u16(name, record + 8)
        offset = _u16(name, record + 10)
        if name_id not in (1, 2):
            continue
        start = string_offset + offset
        raw = name[start : start + length]
        value = _decode_name_record(platform_id, raw)
        if not value:
            continue
        if name_id == 1 and family is None:
            family = value
        elif name_id == 2 and subfamily is None:
            subfamily = value
    return family, subfamily


def inspect_font(data: bytes, *, fallback_name: str = "Font") -> FontProbe:
    tables = _extract_tables(data)
    cmap = tables.get(b"cmap")
    if not cmap:
        raise FontValidationError("В шрифте отсутствует таблица cmap")
    has_cyrillic = _cmap_covers_cyrillic(cmap)

    family: str | None = None
    style: str | None = None
    if b"name" in tables:
        family, style = _parse_names(tables[b"name"])
    weight = 400
    os2 = tables.get(b"OS/2")
    if os2 is not None and len(os2) >= 6:
        parsed_weight = _u16(os2, 4)
        if 100 <= parsed_weight <= 900:
            weight = parsed_weight
    elif style and "bold" in style.lower():
        weight = 700

    fallback_family = PurePath(fallback_name).stem or "Font"
    return FontProbe(
        family=family or fallback_family,
        style=style or "Regular",
        weight=weight,
        has_cyrillic=has_cyrillic,
    )
