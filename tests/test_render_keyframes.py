from __future__ import annotations

from pathlib import Path

from app.contracts import AudioTrack, EditDecisionList, Fragment, Keyframe, VideoSegment, VideoTrack
from app.render.service import RenderService


def _segment(*, asset_id: str = "v1", start: float, end: float, keyframes: list[Keyframe]) -> VideoSegment:
    return VideoSegment(
        asset_id=asset_id,
        timeline_start=start,
        timeline_end=end,
        keyframes=keyframes,
        **{"in": 0.0, "out": end - start},
    )


def _edl(tracks: list[VideoTrack]) -> EditDecisionList:
    return EditDecisionList(
        edl_id="e1",
        track_id="t1",
        fps=30,
        duration_sec=10.0,
        fragment=Fragment(start=0.0, end=10.0),
        audio=AudioTrack(asset_id="a1", **{"in": 0.0, "out": 10.0}),
        video_tracks=tracks,
    )


def test_filter_applies_video_transform_and_opacity_keyframes() -> None:
    track = VideoTrack(
        segments=[
            _segment(
                start=0.0,
                end=4.0,
                keyframes=[
                    Keyframe(time=0.0, opacity=1.0, scale=1.0, pos_x=0.0, pos_y=0.0, rotation=0.0),
                    Keyframe(time=4.0, opacity=0.2, scale=1.5, pos_x=40.0, pos_y=-10.0, rotation=90.0),
                ],
            ),
            _segment(
                start=4.0,
                end=10.0,
                keyframes=[],
            ),
        ]
    )
    service = object.__new__(RenderService)
    text = service._build_filter_complex(
        edl=_edl([track]),
        source_labels={"v1": "1:v"},
        ass_path=Path("variant_1.ass"),
    )
    assert "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*(if(lt(T,4),(1+(-0.8)*(T-0)/4),0.2))'" in text
    assert "scale=w='max(2,iw*(if(lt(t,4),(1+(0.5)*(t-0)/4),1.5)))':h='max(2,ih*(if(lt(t,4),(1+(0.5)*(t-0)/4),1.5)))':eval=frame" in text
    assert "rotate='(if(lt(t,4),(0+(90)*(t-0)/4),90))*0.017453292519943295'" in text
    assert "overlay=x='(W-w)/2+(if(lt(t,4),(0+(40)*(t-0)/4),40))':y='(H-h)/2+(if(lt(t,4),(0+(-10)*(t-0)/4),-10))'" in text


def test_overlay_track_keyframe_uses_segment_local_time() -> None:
    base = VideoTrack(
        name="main",
        segments=[_segment(start=0.0, end=10.0, keyframes=[])],
    )
    overlay = VideoTrack(
        name="overlay",
        segments=[
            _segment(
                asset_id="v2",
                start=5.0,
                end=8.0,
                keyframes=[
                    Keyframe(time=0.0, opacity=0.0, pos_x=0.0),
                    Keyframe(time=3.0, opacity=1.0, pos_x=30.0),
                ],
            )
        ],
    )
    service = object.__new__(RenderService)
    text = service._build_filter_complex(
        edl=_edl([base, overlay]),
        source_labels={"v1": "1:v", "v2": "2:v"},
        ass_path=Path("variant_1.ass"),
    )
    assert "alpha(X,Y)*(if(lt(T,3),(0+(1)*(T-0)/3),1))" in text
    assert "overlay=x='(W-w)/2+(if(lt((t-5.000000),3),(0+(30)*((t-5.000000)-0)/3),30))'" in text
    assert "enable='between(t,5.000000,8.000000)'" in text


def test_piecewise_linear_expr_holds_first_and_last_values() -> None:
    expr = RenderService._piecewise_linear_expr([(1.0, 2.0), (3.0, 6.0)], time_var="t")
    assert expr == "if(lt(t,1),2,if(lt(t,3),(2+(4)*(t-1)/2),6))"
