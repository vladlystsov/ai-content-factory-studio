from __future__ import annotations

from pathlib import Path

from app.lyrics.lrc import (
    LrcDocument,
    LrcLine,
    LrcWord,
    format_lrc,
    parse_lrc,
    read_lrc_file,
)


def test_parse_simple_lrc_with_metadata_and_multiple_tags() -> None:
    doc = parse_lrc(
        "[ti:Test]\n"
        "[ar:Artist]\n"
        "[00:12.00][00:30.50]Припев\n"
        "[00:14.25]Вторая строка\n"
    )

    assert doc.metadata == {"ti": "Test", "ar": "Artist"}
    assert [(line.time_ms, line.text) for line in doc.lines] == [
        (12000, "Припев"),
        (14250, "Вторая строка"),
        (30500, "Припев"),
    ]


def test_parse_offset_shifts_lines_earlier() -> None:
    doc = parse_lrc("[offset:500]\n[00:01.00]line\n")

    assert doc.lines[0].time_ms == 500


def test_offset_never_produces_negative_time() -> None:
    doc = parse_lrc("[offset:2000]\n[00:01.00]line\n")

    assert doc.lines[0].time_ms == 0


def test_parse_enhanced_word_tags() -> None:
    doc = parse_lrc("[00:10.00]<00:10.00>первая <00:10.60>строка\n[00:12.00]конец\n")

    line = doc.lines[0]
    assert line.text == "первая строка"
    assert [word.text for word in line.words] == ["первая", "строка"]
    assert line.words[0].start_ms == 10000
    assert line.words[0].end_ms == 10600
    assert line.words[1].end_ms == 12000


def test_format_roundtrip_simple_and_enhanced() -> None:
    doc = LrcDocument(
        metadata={"ti": "Track", "ar": "Artist"},
        lines=[
            LrcLine(time_ms=12000, text="первая строка"),
            LrcLine(time_ms=14250, text="вторая строка"),
        ],
    )
    text = format_lrc(doc)
    parsed = parse_lrc(text)

    assert [(line.time_ms, line.text) for line in parsed.lines] == [
        (12000, "первая строка"),
        (14250, "вторая строка"),
    ]
    assert "[ti:Track]" in text

    enhanced_doc = LrcDocument(
        lines=[
            LrcLine(
                time_ms=10000,
                text="первая строка",
                words=(
                    LrcWord(start_ms=10000, end_ms=10600, text="первая"),
                    LrcWord(start_ms=10600, end_ms=12000, text="строка"),
                ),
            ),
            LrcLine(time_ms=12000, text="конец"),
        ]
    )
    enhanced_text = format_lrc(enhanced_doc, enhanced=True)
    assert "[00:10.00]<00:10.00>первая <00:10.60>строка" in enhanced_text

    reparsed = parse_lrc(enhanced_text)
    assert [word.text for word in reparsed.lines[0].words] == ["первая", "строка"]


def test_read_lrc_file_supports_cp1251(tmp_path: Path) -> None:
    path = tmp_path / "lyrics.lrc"
    path.write_bytes("[00:01.00]Привет\n".encode("cp1251"))

    doc = read_lrc_file(path)

    assert doc.lines[0].text == "Привет"
