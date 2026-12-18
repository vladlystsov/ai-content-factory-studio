from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.analysis import (
    AnalysisError,
    ClapClassifier,
    ClassifierUnavailable,
    HeuristicClassifier,
    TrackAnalyzer,
    ZeroShotClassifier,
    available_classifiers,
    get_classifier,
)
from app.analysis.classify import (
    GENRE_ALIASES,
    GENRE_LABELS,
    MOOD_ALIASES,
    MOOD_LABELS,
    normalize_genre,
    normalize_mood,
)
from app.analysis.features import AudioFeatures
from app.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"


def _analyze_clicks(
    tmp_path: Path, classifier=None, track_id: str = "track-1"
):
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    analyzer = TrackAnalyzer(classifier=classifier)
    return analyzer.analyze(
        FIXTURES / "clicks.wav", track_id=track_id, settings=settings
    )


def test_analyzer_click_fixture_bpm_beats_and_downbeats(tmp_path: Path) -> None:
    progress: list[tuple[str, float]] = []
    analyzer = TrackAnalyzer()
    settings = Settings(workspace_root=tmp_path / "ws", env="test")

    analysis = analyzer.analyze(
        FIXTURES / "clicks.wav",
        track_id="track-1",
        settings=settings,
        progress=lambda stage, value: progress.append((stage, value)),
    )

    assert analysis.track_id == "track-1"
    assert analysis.duration_sec == pytest.approx(12.0, abs=0.01)
    assert analysis.bpm == pytest.approx(120.0, rel=0.02)
    assert len(analysis.beat_times) >= 20
    assert analysis.beat_times[0] == pytest.approx(0.13, abs=0.06)
    spacings = [
        b - a for a, b in zip(analysis.beat_times, analysis.beat_times[1:], strict=False)
    ]
    assert sum(spacings) / len(spacings) == pytest.approx(0.5, abs=0.02)
    assert analysis.downbeats
    assert set(analysis.downbeats).issubset(set(analysis.beat_times))
    # Downbeats should land every 4 beats on the accent pattern.
    beat_positions = [analysis.beat_times.index(t) for t in analysis.downbeats]
    gaps = [b - a for a, b in zip(beat_positions, beat_positions[1:], strict=False)]
    assert gaps and all(gap == 4 for gap in gaps)

    stages = [stage for stage, _ in progress]
    assert stages[0] == "decoding"
    assert stages[-1] == "done"
    assert all(0.0 <= value <= 1.0 for _, value in progress)


def test_analyzer_fixture_key_energy_sections_genre_mood_vocal(tmp_path: Path) -> None:
    analysis = _analyze_clicks(tmp_path)

    assert analysis.key is not None
    assert analysis.key.note in {
        "C",
        "C#",
        "D",
        "D#",
        "E",
        "F",
        "F#",
        "G",
        "G#",
        "A",
        "A#",
        "B",
    }
    assert analysis.key.mode in ("major", "minor")
    assert 0.0 <= analysis.key.confidence <= 1.0

    assert analysis.energy is not None
    assert analysis.energy.curve
    assert 0.0 <= analysis.energy.mean <= 1.0
    assert 0.0 <= analysis.energy.peak <= 1.0
    assert analysis.energy.curve[-1].t <= analysis.energy.curve[0].t + analysis.duration_sec + 1
    assert all(point.t <= analysis.duration_sec + 1e-6 for point in analysis.energy.curve)

    assert len(analysis.sections) >= 1
    assert analysis.sections[0].start == pytest.approx(0.0, abs=1e-6)
    for previous, current in zip(
        analysis.sections, analysis.sections[1:], strict=False
    ):
        assert previous.end == pytest.approx(current.start, abs=1e-6)
    assert analysis.sections[-1].end == pytest.approx(analysis.duration_sec, abs=1e-3)
    assert all(section.end > section.start for section in analysis.sections)

    assert analysis.genre is not None
    assert analysis.genre.label in GENRE_LABELS
    assert 0.0 < analysis.genre.confidence <= 0.95
    assert len(analysis.genre.alternatives) == 3
    assert analysis.genre.label not in [name for name, _ in analysis.genre.alternatives]

    assert analysis.mood is not None
    assert analysis.mood.label in MOOD_LABELS
    assert 0.0 < analysis.mood.confidence <= 0.95
    assert analysis.mood.label in analysis.mood.tags

    assert analysis.vocal is not None
    assert analysis.vocal.present is False
    assert 0.0 <= analysis.vocal.density <= 1.0

    assert analysis.features is not None
    assert analysis.features.percussiveness is not None
    assert 0.0 <= analysis.features.percussiveness <= 1.0
    assert analysis.models.genre == "heuristic-v1"
    assert analysis.models.mood == "heuristic-v1"
    assert analysis.models.beat and "builtin" in analysis.models.beat
    assert analysis.models.key and "builtin" in analysis.models.key
    assert analysis.models.section and "builtin" in analysis.models.section


def test_analyzer_is_deterministic(tmp_path: Path) -> None:
    first = _analyze_clicks(tmp_path / "a")
    second = _analyze_clicks(tmp_path / "b")

    assert first.model_dump(mode="json") == second.model_dump(mode="json")


def test_analyzer_rejects_missing_or_too_short_audio(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    analyzer = TrackAnalyzer()

    with pytest.raises(AnalysisError):
        analyzer.analyze(tmp_path / "missing.wav", track_id="t", settings=settings)

    short = tmp_path / "short.wav"
    import wave

    with wave.open(str(short), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1000)
    with pytest.raises(AnalysisError):
        analyzer.analyze(short, track_id="t", settings=settings)


def _features(**overrides: float) -> AudioFeatures:
    defaults: dict[str, object] = {
        "sample_rate": 16000,
        "duration_sec": 12.0,
        "hop_sec": 0.016,
        "rms_curve": (0.2, 0.3),
        "onset_env": (0.0, 0.1),
        "centroid_hz": (1500.0, 1800.0),
        "flatness": (0.2, 0.3),
        "low_energy": (0.3, 0.2),
        "mid_energy": (0.4, 0.5),
        "high_energy": (0.2, 0.3),
        "chroma": tuple([1.0 / 12.0] * 12),
        "vocal_band_ratio": 0.2,
        "spectral_centroid": 1800.0,
        "brightness": 0.5,
        "percussiveness": 0.6,
        "flatness_mean": 0.25,
        "energy_mean": 0.2,
        "energy_peak": 0.5,
    }
    defaults.update(overrides)
    return AudioFeatures(**defaults)  # type: ignore[arg-type]


def test_taxonomy_normalization_aliases_and_unknown_labels() -> None:
    assert normalize_genre("necro") == "trap"
    assert normalize_genre("Witch House") == "electronic"
    assert normalize_genre(" Hip Hop ") == "hip-hop"
    for label in GENRE_LABELS:
        assert normalize_genre(label) == label
    for alias, target in GENRE_ALIASES.items():
        assert normalize_genre(alias) == target

    assert normalize_mood("melancholic") == "sad"
    assert normalize_mood("Dreamy") == "calm"
    assert normalize_mood("hard") == "aggressive"
    for label in MOOD_LABELS:
        assert normalize_mood(label) == label
    for alias, target in MOOD_ALIASES.items():
        assert normalize_mood(alias) == target

    with pytest.raises(ValueError, match="unknown genre"):
        normalize_genre("polka")
    with pytest.raises(ValueError, match="unknown mood"):
        normalize_mood("confused")


def test_numpy_and_python_feature_extraction_agree() -> None:
    import importlib.util

    if importlib.util.find_spec("numpy") is None:  # pragma: no cover - optional dependency
        pytest.skip("numpy is not installed")
    from app.analysis.features import _extract_features_numpy, _extract_features_python
    from app.media.audio_io import load_audio_mono

    audio = load_audio_mono(
        FIXTURES / "clicks.wav", Settings(workspace_root=FIXTURES, env="test")
    )
    fast = _extract_features_numpy(audio)
    slow = _extract_features_python(audio)

    for name in (
        "spectral_centroid",
        "brightness",
        "percussiveness",
        "flatness_mean",
        "energy_mean",
        "energy_peak",
        "vocal_band_ratio",
    ):
        assert getattr(fast, name) == pytest.approx(getattr(slow, name), abs=1e-9)
    assert fast.chroma == pytest.approx(slow.chroma, abs=1e-9)
    assert len(fast.rms_curve) == len(slow.rms_curve)
    assert len(fast.onset_env) == len(slow.onset_env)


def test_heuristic_classifier_returns_valid_distributions() -> None:
    classifier = HeuristicClassifier()

    result = classifier.classify(_features(), bpm=140.0, key_mode="minor")

    assert result.classifier_id == "heuristic-v1"
    assert result.genre.label in GENRE_LABELS
    assert len(result.genre.alternatives) == 3
    total = result.genre.confidence + sum(v for _, v in result.genre.alternatives)
    assert 0.0 < total <= 1.0001 + 1e-6
    assert result.mood.label in MOOD_LABELS
    assert result.mood.tags
    assert result.genre == classifier.classify(
        _features(), bpm=140.0, key_mode="minor"
    ).genre


def test_zero_shot_classifier_uses_embedding_similarity() -> None:
    # Build orthogonal-ish text embeddings; audio embedding points at "rock"/"aggressive".
    text_calls: list[str] = []

    def embed_text(text: str) -> list[float]:
        text_calls.append(text)
        lowered = text.lower()
        if "rock" in lowered:
            return [1.0, 0.0, 0.0, 0.0]
        if "aggressive" in lowered:
            return [0.0, 1.0, 0.0, 0.0]
        return [0.0, 0.0, 1.0, 0.0]

    classifier = ZeroShotClassifier(
        embed_audio=lambda path: [0.9, 0.8, 0.05, 0.0],
        embed_text=embed_text,
        genre_prompts={"rock": "rock music", "pop": "pop music", "trap": "trap music"},
        mood_prompts={
            "aggressive": "aggressive music",
            "calm": "calm music",
            "happy": "happy music",
        },
        temperature=0.05,
    )

    first = classifier.classify_path("track.wav")
    second = classifier.classify_path("track.wav")

    assert first.classifier_id == "clap-zero-shot-v1"
    assert first.genre.label == "rock"
    assert first.genre.confidence > 0.5
    assert [name for name, _ in first.genre.alternatives] == ["pop", "trap"] or set(
        name for name, _ in first.genre.alternatives
    ) == {"pop", "trap"}
    assert first.mood.label == "aggressive"
    assert first.mood.tags[0] == "aggressive"
    # Text embeddings are computed once and cached.
    assert len(text_calls) == 6
    assert first == second
    assert len(text_calls) == 6
    with pytest.raises(RuntimeError):
        classifier.classify(_features(), bpm=120.0)


def test_zero_shot_classifier_handles_zero_vectors() -> None:
    classifier = ZeroShotClassifier(
        embed_audio=lambda path: [0.0, 0.0],
        embed_text=lambda text: [0.0, 0.0],
        genre_prompts={"a": "a", "b": "b"},
        mood_prompts={"x": "x"},
    )

    result = classifier.classify_path("x.wav")

    assert math.isclose(
        result.genre.confidence + sum(v for _, v in result.genre.alternatives),
        1.0,
        rel_tol=1e-3,
    )
    assert result.mood.label == "x"


class _BrokenClassifier:
    id = "broken-v1"

    def classify(self, features, *, bpm, key_mode=None):  # type: ignore[no-untyped-def]
        raise ClassifierUnavailable("no model")


class _ExplodingPathClassifier:
    id = "exploding-v1"

    def classify_path(self, audio_path: str):  # type: ignore[no-untyped-def]
        raise RuntimeError("boom")

    def classify(self, features, *, bpm, key_mode=None):  # type: ignore[no-untyped-def]
        raise AssertionError("should not be reached")


def test_analyzer_falls_back_to_heuristic_when_classifier_unavailable(
    tmp_path: Path,
) -> None:
    result = _analyze_clicks(tmp_path, classifier=_BrokenClassifier())

    assert result.genre is not None
    assert result.mood is not None
    assert result.models.genre == "heuristic-v1"


def test_analyzer_falls_back_when_path_classifier_crashes(tmp_path: Path) -> None:
    result = _analyze_clicks(tmp_path, classifier=_ExplodingPathClassifier())

    assert result.genre is not None
    assert result.models.genre == "heuristic-v1"


def test_analyzer_uses_zero_shot_classifier_when_available(tmp_path: Path) -> None:
    classifier = ZeroShotClassifier(
        embed_audio=lambda path: [1.0, 0.0],
        embed_text=lambda text: [1.0, 0.0] if "trap" in text or "dark" in text else [0.0, 1.0],
        genre_prompts={"trap": "trap", "rock": "rock"},
        mood_prompts={"dark": "dark", "happy": "happy"},
    )

    result = _analyze_clicks(tmp_path, classifier=classifier)

    assert result.genre is not None and result.genre.label == "trap"
    assert result.mood is not None and result.mood.label == "dark"
    assert result.models.genre == "clap-zero-shot-v1"


def test_get_classifier_resolution_and_unknown() -> None:
    assert available_classifiers() == ["heuristic", "clap"]
    assert isinstance(get_classifier(""), HeuristicClassifier)
    assert isinstance(get_classifier("heuristic"), HeuristicClassifier)
    assert isinstance(get_classifier("heuristic-v1"), HeuristicClassifier)
    assert isinstance(get_classifier("clap"), ClapClassifier)
    assert isinstance(get_classifier("clap-zero-shot-v1"), ClapClassifier)
    with pytest.raises(ValueError):
        get_classifier("mystery")


def test_clap_classifier_reports_unavailable_without_optional_deps(
    tmp_path: Path,
) -> None:
    import importlib.util

    if importlib.util.find_spec("laion_clap") is not None:  # pragma: no cover - optional
        pytest.skip("laion_clap is installed in this environment")

    classifier = ClapClassifier()
    with pytest.raises(ClassifierUnavailable, match="CLAP"):
        classifier.classify_path(str(FIXTURES / "clicks.wav"))
    with pytest.raises(ClassifierUnavailable):
        classifier.classify(_features(), bpm=120.0)
