from __future__ import annotations

from dataclasses import dataclass

from app.contracts import EditDecisionList
from app.contracts.style import SubtitleStyle


def _ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_color(hex_color: str, alpha: str = "00") -> str:
    color = hex_color.lstrip("#")
    if len(color) != 6:
        color = "FFFFFF"
    r = color[0:2]
    g = color[2:4]
    b = color[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()


def _escape_text(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\n", "\\N")
        .strip()
    )


@dataclass(frozen=True)
class AssBuildResult:
    text: str
    event_count: int


def build_ass(
    edl: EditDecisionList,
    *,
    style: SubtitleStyle | None = None,
    play_res: tuple[int, int] | None = None,
) -> AssBuildResult:
    st = style or SubtitleStyle()
    width, height = play_res or edl.resolution
    margin_v = max(20, int(st.safe_bottom))
    margin_lr = 80
    alignment = 2  # bottom-center
    primary = _ass_color(st.color, "00")
    outline = _ass_color(st.outline_color, "00")
    back = "&H80000000"
    bold = -1 if st.font_size >= 56 else 0
    border = max(0, int(round(st.outline_width)))
    shadow = max(0, int(round(st.shadow)))
    font_size = max(20, int(round(st.font_size)))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{st.font_family},{font_size},{primary},{primary},{outline},{back},{bold},0,0,0,100,100,{st.letter_spacing},0,1,{border},{shadow},{alignment},{margin_lr},{margin_lr},{margin_v},1
Style: Hook,{st.font_family},{max(font_size + 8, font_size)},{primary},{primary},{outline},{back},-1,0,0,0,100,100,{st.letter_spacing},0,1,{max(border + 1, border)},{shadow},{alignment},{margin_lr},{margin_lr},{max(margin_v + 220, margin_v)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines: list[str] = [header.rstrip()]
    count = 0
    if edl.subtitles.hook is not None:
        hook = edl.subtitles.hook
        lines.append(
            f"Dialogue: 0,{_ass_time(hook.start)},{_ass_time(hook.end)},Hook,,0,0,0,,{_escape_text(hook.text)}"
        )
        count += 1
    for event in edl.subtitles.events:
        text = _escape_text(event.text)
        if not text:
            continue
        lines.append(
            f"Dialogue: 0,{_ass_time(event.start)},{_ass_time(event.end)},Default,,0,0,0,,{text}"
        )
        count += 1
    return AssBuildResult(text="\n".join(lines) + "\n", event_count=count)
