from __future__ import annotations

from pathlib import Path

from app.contracts import AudioTrack, EditDecisionList, Fragment, VideoSegment, VideoTrack
from app.render.service import RenderService


def _edl(overlays: list[dict]) -> EditDecisionList:
    return EditDecisionList(
        edl_id="e1",
        track_id="t1",
        fps=30,
        duration_sec=10.0,
        fragment=Fragment(start=0.0, end=10.0),
        audio=AudioTrack(asset_id="a1", **{"in": 0.0, "out": 10.0}),
        video_tracks=[
            VideoTrack(
                segments=[
                    VideoSegment(
                        asset_id="v1",
                        timeline_start=0.0,
                        timeline_end=10.0,
                        **{"in": 0.0, "out": 10.0},
                    )
                ]
            )
        ],
        overlays=overlays,
    )


def _filter(overlays: list[dict]) -> str:
    service = object.__new__(RenderService)
    return service._build_filter_complex(
        edl=_edl(overlays),
        source_labels={"v1": "1:v"},
        ass_path=Path("variant_1.ass"),
    )


def test_filter_applies_blur_glow_and_fade_overlays() -> None:
    text = _filter(
        [
            {"type": "effect", "name": "Blur", "start": 1.0, "end": 3.5, "opacity": 0.5},
            {"type": "effect", "name": "Glow", "start": 2.0, "end": 4.0, "opacity": 0.8},
            {"type": "effect", "name": "Fade", "start": 5.0, "end": 6.0, "opacity": 0.5},
        ]
    )
    assert "boxblur=luma_radius=11.000:luma_power=1:enable='between(t,1.000000,3.500000)'" in text
    assert "gblur=sigma=20.400" in text
    assert "blend=all_mode=screen:all_opacity=0.800:enable='between(t,2.000000,4.000000)'" in text
    assert "eq=brightness=-0.090:enable='between(t,5.000000,6.000000)'" in text
    # FX must be applied before burning subtitles.
    assert text.index("vfx0") < text.index("ass=filename=")


def test_filter_ignores_invalid_unknown_and_empty_overlays() -> None:
    text = _filter(
        [
            {"type": "effect", "name": "Blur", "start": 3.0, "end": 2.0},
            {"type": "effect", "name": "Glow", "start": 0.0, "end": 2.0, "opacity": 0.0},
            {"type": "effect", "name": "Unknown", "start": 0.0, "end": 2.0},
            {"type": "video", "name": "Blur", "start": 0.0, "end": 2.0},
            {"type": "effect", "name": "Blur", "start": "bad", "end": 2.0},
        ]
    )
    assert "boxblur" not in text
    assert "gblur" not in text
    assert "eq=brightness" not in text
    assert "ass=filename=" in text
