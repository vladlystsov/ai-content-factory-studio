from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.contracts import (
    AssetKind,
    AssetRef,
    AudioTrack,
    EditDecisionList,
    EnergyCurvePoint,
    EnergyInfo,
    Fragment,
    GenreInfo,
    Hook,
    Keyframe,
    KeyInfo,
    LyricsDocument,
    LyricsLine,
    LyricsRef,
    LyricsWord,
    MoodInfo,
    ProjectManifest,
    ProjectSettings,
    PromoPlan,
    PromoValidation,
    QaCheck,
    QaReport,
    QaStatus,
    RenderAudioRef,
    RenderManifest,
    RenderSegment,
    RenderSubtitlesRef,
    Section,
    SubtitleEvent,
    Subtitles,
    TrackAnalysis,
    TrackAnalysisRef,
    TrackSummary,
    VideoSegment,
    VideoTrack,
)


def make_project_manifest() -> ProjectManifest:
    return ProjectManifest(
        project_id="p1",
        name="Track Promo",
        slug="track-promo",
        revision=1,
        device_id="laptop-01",
        updated_at="2026-12-17T12:00:00Z",
        settings=ProjectSettings(),
        track=TrackSummary(
            asset_id="a1",
            title="Track",
            artist="Artist",
            bpm=120.0,
            key="A minor",
            genre="trap",
            mood="dark",
            duration_sec=180.0,
        ),
        assets=[
            AssetRef(
                id="a1",
                kind=AssetKind.AUDIO,
                path="audio/source.mp3",
                sha256="a" * 64,
                size_bytes=1000,
            ),
            AssetRef(
                id="v1",
                kind=AssetKind.VIDEO,
                role="pool",
                path="video_pool/clip_001.mp4",
                sha256="b" * 64,
                size_bytes=2000,
            ),
        ],
        lyrics=LyricsRef(
            document_id="l1", path="lyrics/lyrics.json", lrc_path="lyrics/lyrics.lrc", version=2
        ),
        edl={"id": "e1", "path": "edl/edl_v1.json", "version": 1},
    )


def test_project_manifest_roundtrip() -> None:
    manifest = make_project_manifest()
    payload = manifest.model_dump(mode="json")
    restored = ProjectManifest.model_validate(payload)

    assert restored == manifest
    assert restored.settings.resolution == (1080, 1920)


@pytest.mark.parametrize(
    "bad_path",
    ["/etc/passwd", "C:/Windows/system32", "..\\secret.txt", "audio/../../secret.mp3"],
)
def test_project_manifest_rejects_unsafe_paths(bad_path: str) -> None:
    data = make_project_manifest().model_dump(mode="json")
    data["assets"][0]["path"] = bad_path

    with pytest.raises(ValidationError):
        ProjectManifest.model_validate(data)


def test_project_manifest_rejects_duplicate_assets() -> None:
    manifest = make_project_manifest()
    duplicate = manifest.assets[0].model_copy(update={"path": "audio/copy.mp3"})

    with pytest.raises(ValidationError):
        ProjectManifest.model_validate(
            {**manifest.model_dump(mode="json"), "assets": [manifest.assets[0].model_dump(mode="json"), duplicate.model_dump(mode="json")]}
        )


def test_project_manifest_track_analysis_ref() -> None:
    manifest = make_project_manifest()
    data = manifest.model_dump(mode="json")
    data["analysis"] = {
        "track_id": "t1",
        "path": "tracks/t1/track_analysis.json",
        "version": 2,
        "analysis_version": "builtin-1+heuristic-v1",
    }

    restored = ProjectManifest.model_validate(data)

    assert restored.analysis == TrackAnalysisRef(
        track_id="t1",
        path="tracks/t1/track_analysis.json",
        version=2,
        analysis_version="builtin-1+heuristic-v1",
    )
    assert restored.analysis is not None

    data["analysis"]["path"] = "../outside.json"
    with pytest.raises(ValidationError):
        ProjectManifest.model_validate(data)

    with pytest.raises(ValidationError):
        TrackAnalysisRef(track_id="t1", path="tracks/t1/track_analysis.json", version=0)


def test_track_analysis_validation() -> None:
    analysis = TrackAnalysis(
        track_id="t1",
        duration_sec=180.0,
        bpm=120.0,
        beat_times=[0.13, 0.63, 1.13],
        downbeats=[0.13],
        key=KeyInfo(note="A", mode="minor", confidence=0.72),
        energy=EnergyInfo(mean=0.42, curve=[EnergyCurvePoint(t=0.0, v=0.3)], peak=0.91),
        sections=[
            Section(start=0.0, end=12.0, label="intro", confidence=0.8),
            Section(start=12.0, end=42.0, label="verse", confidence=0.7),
            Section(start=42.0, end=72.0, label="chorus", confidence=0.85),
        ],
        genre=GenreInfo(label="trap", confidence=0.66, alternatives=[("hip-hop", 0.2)]),
        mood=MoodInfo(label="dark", confidence=0.61, tags=["dark", "energetic"]),
    )

    assert analysis.bpm == 120.0

    with pytest.raises(ValidationError):
        TrackAnalysis(track_id="t1", duration_sec=10.0, bpm=120.0, beat_times=[1.0, 0.5])

    with pytest.raises(ValidationError):
        TrackAnalysis(track_id="t1", duration_sec=10.0, bpm=120.0, beat_times=[11.0])


def test_lyrics_document_validation() -> None:
    doc = LyricsDocument(
        document_id="l1",
        track_id="t1",
        source="aligned",
        lines=[
            LyricsLine(
                index=0,
                start_ms=12000,
                end_ms=14500,
                text="первая строка",
                confidence=0.92,
                words=[
                    LyricsWord(index=0, start_ms=12000, end_ms=12600, text="первая", confidence=0.95),
                    LyricsWord(index=1, start_ms=12600, end_ms=14500, text="строка", confidence=0.9),
                ],
            )
        ],
    )

    assert doc.lines[0].words[1].text == "строка"

    with pytest.raises(ValidationError):
        LyricsLine(
            index=0,
            start_ms=1000,
            end_ms=2000,
            text="x",
            words=[LyricsWord(index=0, start_ms=900, end_ms=1500, text="x")],
        )


def test_edl_validation() -> None:
    edl = EditDecisionList(
        edl_id="e1",
        track_id="t1",
        fps=30,
        duration_sec=18.0,
        fragment=Fragment(start=62.0, end=80.0),
        audio=AudioTrack(asset_id="a1", **{"in": 62.0, "out": 80.0}),
        video_tracks=[
            VideoTrack(
                segments=[
                    VideoSegment(
                        asset_id="v1",
                        timeline_start=0.0,
                        timeline_end=10.0,
                        **{"in": 0.0, "out": 10.0},
                    ),
                    VideoSegment(
                        asset_id="v2",
                        timeline_start=10.0,
                        timeline_end=18.0,
                        **{"in": 0.0, "out": 8.0},
                    ),
                ]
            )
        ],
        subtitles=Subtitles(
            style_id="hook-dark-01",
            hook=Hook(text="Первый дубль", start=0.0, end=3.5),
            events=[SubtitleEvent(start=3.5, end=5.2, text="первая строка")],
        ),
    )

    dumped = edl.model_dump(mode="json", by_alias=True)
    assert dumped["audio"]["in"] == 62.0
    assert dumped["video_tracks"][0]["segments"][0]["out"] == 10.0

    broken = edl.model_dump(mode="json", by_alias=True)
    broken["video_tracks"][0]["segments"][1]["timeline_start"] = 9.0
    with pytest.raises(ValidationError):
        EditDecisionList.model_validate(broken)


def test_video_segment_keyframes_validation() -> None:
    segment = VideoSegment(
        asset_id="v1",
        timeline_start=2.0,
        timeline_end=6.0,
        keyframes=[
            Keyframe(time=0.0, opacity=1.0, scale=1.0, pos_x=0.0),
            Keyframe(time=4.0, opacity=0.2, scale=1.5, pos_x=40.0),
        ],
        **{"in": 0.0, "out": 4.0},
    )
    assert segment.keyframes[1].scale == 1.5

    with pytest.raises(ValidationError):
        VideoSegment(
            asset_id="v1",
            timeline_start=2.0,
            timeline_end=6.0,
            keyframes=[Keyframe(time=5.0, opacity=0.5)],
            **{"in": 0.0, "out": 4.0},
        )

    with pytest.raises(ValidationError):
        VideoSegment(
            asset_id="v1",
            timeline_start=2.0,
            timeline_end=6.0,
            keyframes=[Keyframe(time=2.0, opacity=0.5), Keyframe(time=1.0, opacity=1.0)],
            **{"in": 0.0, "out": 4.0},
        )


def test_edl_rejects_subtitle_outside_duration() -> None:
    data = {
        "edl_id": "e1",
        "track_id": "t1",
        "fps": 30,
        "duration_sec": 10.0,
        "fragment": {"start": 0.0, "end": 10.0},
        "audio": {"asset_id": "a1", "in": 0.0, "out": 10.0},
        "video_tracks": [
            {
                "segments": [
                    {
                        "asset_id": "v1",
                        "in": 0.0,
                        "out": 10.0,
                        "timeline_start": 0.0,
                        "timeline_end": 10.0,
                    }
                ]
            }
        ],
        "subtitles": {"events": [{"start": 9.0, "end": 11.0, "text": "late"}]},
    }

    with pytest.raises(ValidationError):
        EditDecisionList.model_validate(data)


def test_render_manifest_and_qa_report() -> None:
    manifest = RenderManifest(
        job_id="r1",
        variant=1,
        fps=30,
        resolution=(1080, 1920),
        duration_frames=540,
        duration_sec=18.0,
        encoder="h264_nvenc",
        cuts_frames=[0, 300, 540],
        cuts_sec=[0.0, 10.0, 18.0],
        segments=[
            RenderSegment(
                index=1,
                asset_id="v1",
                frames=300,
                timeline_start_frame=0,
                timeline_end_frame=300,
                **{"in": 0.0, "out": 10.0},
            ),
            RenderSegment(
                index=2,
                asset_id="v2",
                frames=240,
                timeline_start_frame=300,
                timeline_end_frame=540,
                **{"in": 0.0, "out": 8.0},
            ),
        ],
        audio=RenderAudioRef(asset_id="a1", **{"in": 62.0, "out": 80.0}),
        subtitles=RenderSubtitlesRef(ass_sha256="c" * 64),
        models={"whisper": "large-v3", "alignment": "stable-ts"},
    )

    assert sum(segment.frames for segment in manifest.segments) == 540

    bad = manifest.model_dump(mode="json", by_alias=True)
    bad["segments"][0]["frames"] = 299
    bad["segments"][0]["timeline_end_frame"] = 299
    with pytest.raises(ValidationError):
        RenderManifest.model_validate(bad)

    report = QaReport(
        job_id="r1",
        variant=1,
        status=QaStatus.PASS,
        score=0.94,
        checks=[QaCheck(id="media.resolution", status=QaStatus.PASS, metric=[1080, 1920])],
    )
    assert report.status == QaStatus.PASS

    with pytest.raises(ValidationError):
        QaReport(
            job_id="r1",
            variant=1,
            status=QaStatus.PASS,
            score=0.5,
            checks=[QaCheck(id="sync", status=QaStatus.FAIL)],
        )


def test_promo_plan_alias_and_validation() -> None:
    plan = PromoPlan(
        track_id="t1",
        video_hook="Первый дубль",
        post_caption="Текст поста #tag",
        filming_idea="Снять 10 секунд",
        promo_strategy=["шаг 1", "шаг 2", "шаг 3"],
        validation=PromoValidation(schema="pass", rules="pass", critic="pass"),
    )

    payload = plan.model_dump(mode="json", by_alias=True)
    assert payload["validation"]["schema"] == "pass"
