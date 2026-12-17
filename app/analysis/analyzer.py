from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from app.analysis.beats import BeatGrid, detect_beats
from app.analysis.classify import (
    ClassificationResult,
    ClassifierUnavailable,
    GenreMoodClassifier,
    HeuristicClassifier,
)
from app.analysis.features import extract_features
from app.analysis.key_detect import detect_key
from app.analysis.sections import build_energy_info, detect_sections
from app.analysis.vocals import detect_vocals
from app.config import Settings
from app.contracts.track import (
    FeaturesInfo,
    ModelsInfo,
    TrackAnalysis,
)
from app.media.audio_io import AudioDecodeError, load_audio_mono

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, float], None]


class AnalysisError(RuntimeError):
    """Raised when a track cannot be analyzed (decode failure, silence, etc.)."""


class TrackAnalyzer:
    """Offline track analyzer: BPM/beats, key, energy, sections, genre/mood, vocals.

    Uses only the Python standard library; models are pluggable via `classifier`.
    """

    version = "builtin-1"

    def __init__(self, classifier: GenreMoodClassifier | None = None) -> None:
        self.classifier: GenreMoodClassifier = classifier or HeuristicClassifier()

    def _classify(
        self,
        *,
        features,
        bpm: float,
        key_mode: str | None,
        audio_path: Path,
    ) -> ClassificationResult:
        classifier = self.classifier
        if hasattr(classifier, "classify_path"):
            try:
                return classifier.classify_path(str(audio_path))  # type: ignore[attr-defined]
            except ClassifierUnavailable as exc:
                logger.warning("classifier %s unavailable: %s; falling back", classifier.id, exc)
            except Exception:
                logger.exception("classifier %s failed; falling back to heuristic", classifier.id)
                return HeuristicClassifier().classify(features, bpm=bpm, key_mode=key_mode)
        try:
            return classifier.classify(features, bpm=bpm, key_mode=key_mode)
        except ClassifierUnavailable as exc:
            logger.warning("classifier %s unavailable: %s; falling back", classifier.id, exc)
            return HeuristicClassifier().classify(features, bpm=bpm, key_mode=key_mode)
        except Exception:
            logger.exception("classifier %s failed; falling back to heuristic", classifier.id)
            return HeuristicClassifier().classify(features, bpm=bpm, key_mode=key_mode)

    def analyze(
        self,
        audio_path: Path,
        *,
        track_id: str,
        settings: Settings,
        progress: ProgressCallback | None = None,
    ) -> TrackAnalysis:
        def report(stage: str, value: float) -> None:
            if progress is not None:
                progress(stage, value)

        report("decoding", 0.05)
        try:
            audio = load_audio_mono(audio_path, settings)
        except AudioDecodeError as exc:
            raise AnalysisError(str(exc)) from exc

        if audio.duration_sec < 0.5:
            raise AnalysisError("трек слишком короткий для анализа (менее 0.5 с)")

        report("features", 0.15)
        features = extract_features(audio)

        report("beats", 0.35)
        grid: BeatGrid = detect_beats(features)

        report("key", 0.55)
        key = detect_key(features)

        report("sections", 0.65)
        energy = build_energy_info(features)
        sections = detect_sections(features, grid)

        report("vocals", 0.75)
        vocal = detect_vocals(features)

        report("classify", 0.82)
        classification = self._classify(
            features=features,
            bpm=grid.bpm,
            key_mode=key.mode if key is not None else None,
            audio_path=audio_path,
        )

        report("finalizing", 0.95)
        duration = round(audio.duration_sec, 4)
        beat_times = [t for t in grid.beat_times if 0 <= t <= duration]
        downbeats = [t for t in grid.downbeats if 0 <= t <= duration]
        models = ModelsInfo(
            beat=f"builtin-beats-v1 ({self.version})",
            key=f"builtin-chroma-v1 ({self.version})",
            section=f"builtin-energy-v1 ({self.version})",
            genre=classification.classifier_id,
            mood=classification.classifier_id,
        )
        analysis = TrackAnalysis(
            track_id=track_id,
            duration_sec=duration,
            bpm=grid.bpm,
            beat_times=beat_times,
            downbeats=downbeats,
            key=key,
            energy=energy,
            sections=sections,
            genre=classification.genre,
            mood=classification.mood,
            vocal=vocal,
            features=FeaturesInfo(
                spectral_centroid=round(features.spectral_centroid, 2),
                percussiveness=round(features.percussiveness, 4),
                brightness=round(features.brightness, 4),
            ),
            models=models,
        )
        report("done", 1.0)
        return analysis
