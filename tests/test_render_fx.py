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
    # Subtitles must be burned before FX so effects affect text too.
    assert text.index("ass=filename=") < text.index("vfx0")
    assert text.index("vfx2") < text.index("copy[vout]")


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


def test_filter_composites_lower_tracks_above_and_fx_after_subtitles() -> None:
    edl = EditDecisionList(
        edl_id="e1",
        track_id="t1",
        fps=30,
        duration_sec=10.0,
        fragment=Fragment(start=0.0, end=10.0),
        audio=AudioTrack(asset_id="a1", **{"in": 0.0, "out": 10.0}),
        video_tracks=[
            VideoTrack(
                name="main",
                segments=[VideoSegment(asset_id="v1", timeline_start=0.0, timeline_end=10.0, **{"in": 0.0, "out": 10.0})],
            ),
            VideoTrack(
                name="overlay-top",
                segments=[VideoSegment(asset_id="v2", timeline_start=1.0, timeline_end=3.0, **{"in": 0.0, "out": 2.0})],
            ),
        ],
        overlays=[{"type": "effect", "name": "Blur", "start": 0.0, "end": 10.0, "opacity": 0.2}],
    )
    service = object.__new__(RenderService)
    text = service._build_filter_complex(
        edl=edl,
        source_labels={"v1": "1:v", "v2": "2:v"},
        ass_path=Path("variant_1.ass"),
    )
    # Base is composed first, then lower/extra video track is overlaid above it.
    assert text.index("[vbase]") < text.index("[vov0]")
    assert "overlay=x='(W-w)/2+(" in text
    # Subtitles are burned before FX so blur affects text and video together.
    ass_idx = text.index("ass=filename='variant_1.ass'[vsub]")
    blur_idx = text.index("boxblur=luma_radius=")
    assert ass_idx < blur_idx
    assert blur_idx < text.index("copy[vout]")
