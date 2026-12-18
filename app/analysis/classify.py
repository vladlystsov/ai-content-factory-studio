from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from app.analysis.dsp import clamp
from app.analysis.features import AudioFeatures
from app.contracts.track import GenreInfo, MoodInfo

GENRE_LABELS = ["trap", "hip-hop", "drill", "r&b", "pop", "rock", "electronic", "lo-fi"]
MOOD_LABELS = ["dark", "energetic", "calm", "happy", "sad", "aggressive", "neutral"]

# Canonical alias maps shared by the classifier, E2 harness and dataset labeler
# (keep MOOD_ALIASES/GENRE_ALIASES in sync with tools/dataset_labeler.js).
GENRE_ALIASES: dict[str, str] = {
    "necro": "trap",
    "witch house": "electronic",
    "witch-house": "electronic",
    "witchhouse": "electronic",
    "hip hop": "hip-hop",
    "hiphop": "hip-hop",
    "rnb": "r&b",
    "r'n'b": "r&b",
    "lofi": "lo-fi",
    "lo fi": "lo-fi",
}
MOOD_ALIASES: dict[str, str] = {
    "melancholic": "sad",
    "melancholy": "sad",
    "dreamy": "calm",
    "atmospheric": "calm",
    "ambient": "calm",
    "chill": "calm",
    "chilled": "calm",
    "melodic": "calm",
    "romantic": "calm",
    "epic": "energetic",
    "uplifting": "happy",
    "cheerful": "happy",
    "bright": "happy",
    "hard": "aggressive",
    "hard-hitting": "aggressive",
    "angry": "aggressive",
    "intense": "aggressive",
    "moody": "dark",
    "tense": "dark",
}


def _normalize_taxonomy_key(value: str) -> str:
    return " ".join(str(value or "").strip().lower().replace("_", " ").split())


def normalize_genre(value: str) -> str:
    """Map a raw genre label to the canonical GENRE_LABELS taxonomy."""
    key = _normalize_taxonomy_key(value)
    key = GENRE_ALIASES.get(key, key)
    if key not in GENRE_LABELS:
        raise ValueError(
            f"unknown genre label {value!r}; expected one of {GENRE_LABELS} "
            f"(aliases: {sorted(GENRE_ALIASES)})"
        )
    return key


def normalize_mood(value: str) -> str:
    """Map a raw mood label to the canonical MOOD_LABELS taxonomy."""
    key = _normalize_taxonomy_key(value)
    key = MOOD_ALIASES.get(key, key)
    if key not in MOOD_LABELS:
        raise ValueError(
            f"unknown mood label {value!r}; expected one of {MOOD_LABELS} "
            f"(aliases: {sorted(MOOD_ALIASES)})"
        )
    return key

GENRE_PROMPTS: dict[str, str] = {
    "trap": "a trap hip hop song with 808 bass, hi-hat rolls and dark atmosphere",
    "hip-hop": "a classic hip hop beat with boom bap drums and sampled soul",
    "drill": "a UK drill beat with sliding 808 bass and dark minor melody",
    "r&b": "a smooth r&b song with slow groove, warm chords and soulful vocals",
    "pop": "a catchy pop song with bright synths, drum machine and melodic hook",
    "rock": "a rock song with electric guitars, live drums and distorted energy",
    "electronic": "an electronic dance track with synthesizers, four on the floor beat",
    "lo-fi": "a lo-fi hip hop chill beat with vinyl crackle and mellow keys",
}
MOOD_PROMPTS: dict[str, str] = {
    "dark": "dark, moody and tense music",
    "energetic": "energetic, driving and uplifting fast music",
    "calm": "calm, relaxed and peaceful ambient music",
    "happy": "happy, cheerful and bright music",
    "sad": "sad, melancholic and emotional music",
    "aggressive": "aggressive, intense and hard-hitting music",
    "neutral": "neutral background music without strong emotion",
}


class ClassifierUnavailable(RuntimeError):
    """Raised when an optional classifier (e.g. CLAP) cannot be loaded."""


@dataclass(frozen=True)
class ClassificationResult:
    genre: GenreInfo
    mood: MoodInfo
    classifier_id: str


class GenreMoodClassifier(Protocol):
    id: str

    def classify(
        self, features: AudioFeatures, *, bpm: float, key_mode: str | None = None
    ) -> ClassificationResult: ...


def _gauss(value: float, center: float, width: float) -> float:
    return math.exp(-0.5 * ((value - center) / width) ** 2)


def _softmax(scores: dict[str, float], temperature: float) -> dict[str, float]:
    if not scores:
        return {}
    top = max(scores.values())
    exps = {label: math.exp((score - top) / temperature) for label, score in scores.items()}
    total = sum(exps.values())
    return {label: value / total for label, value in exps.items()}


class HeuristicClassifier:
    """Deterministic, dependency-free baseline classifier (permissive, no model weights).

    Used as the temporary default until E2 selects a specialized model; confidences are
    deliberately conservative so the UI hints at manual correction.
    """

    id = "heuristic-v1"

    def classify(
        self, features: AudioFeatures, *, bpm: float, key_mode: str | None = None
    ) -> ClassificationResult:
        perc = features.percussiveness
        bright = features.brightness
        bpm_factor = bpm if bpm > 0 else 120.0

        genre_scores = {
            "trap": _gauss(bpm_factor, 140.0, 18.0) * (0.5 + perc) * (1.1 - 0.5 * bright),
            "drill": _gauss(bpm_factor, 145.0, 10.0) * (0.4 + perc) * (1.1 - 0.5 * bright),
            "hip-hop": _gauss(bpm_factor, 92.0, 14.0) * (0.6 + perc),
            "r&b": _gauss(bpm_factor, 82.0, 18.0) * (1.1 - perc) * 0.9,
            "pop": _gauss(bpm_factor, 112.0, 20.0) * (0.6 + 0.5 * bright),
            "rock": _gauss(bpm_factor, 125.0, 30.0) * (0.4 + 0.9 * bright) * (0.5 + 0.6 * perc),
            "electronic": _gauss(bpm_factor, 128.0, 28.0)
            * (0.5 + 0.5 * perc)
            * (0.5 + bright),
            "lo-fi": _gauss(bpm_factor, 85.0, 20.0) * (1.1 - bright) * (1.05 - perc),
        }
        genre_scores = {label: score + 0.03 for label, score in genre_scores.items()}
        genre_probs = _softmax(genre_scores, temperature=0.25)
        ranked = sorted(genre_probs.items(), key=lambda item: item[1], reverse=True)
        genre_top_label, genre_top_prob = ranked[0]
        genre = GenreInfo(
            label=genre_top_label,
            confidence=round(clamp(genre_top_prob, 0.05, 0.95), 4),
            alternatives=[
                (label, round(clamp(prob, 0.0, 1.0), 4)) for label, prob in ranked[1:4]
            ],
        )

        energy_factor = clamp(features.energy_mean * 5.0)
        bpm_energy = clamp((bpm_factor - 85.0) / 60.0)
        mood_scores = {
            "energetic": 0.15 + 0.45 * perc + 0.4 * bpm_energy,
            "dark": 0.15 + 0.55 * (1.0 - bright) + (0.15 if key_mode == "minor" else 0.0),
            "calm": 0.1 + 0.5 * (1.0 - perc) + 0.3 * (1.0 - energy_factor),
            "happy": 0.1
            + 0.4 * bright
            + (0.25 if key_mode == "major" else 0.0)
            + 0.15 * energy_factor,
            "sad": 0.1
            + 0.35 * (1.0 - bright)
            + (0.25 if key_mode == "minor" else 0.0)
            + 0.2 * (1.0 - energy_factor),
            "aggressive": 0.1 + 0.45 * perc + 0.35 * bright,
            "neutral": 0.3,
        }
        mood_probs = _softmax(mood_scores, temperature=0.3)
        mood_ranked = sorted(mood_probs.items(), key=lambda item: item[1], reverse=True)
        mood_top_label, mood_top_prob = mood_ranked[0]
        threshold = max(0.15, mood_top_prob * 0.55)
        tags = [label for label, prob in mood_ranked[:3] if prob >= threshold]
        if mood_top_label not in tags:
            tags.insert(0, mood_top_label)
        mood = MoodInfo(
            label=mood_top_label,
            confidence=round(clamp(mood_top_prob, 0.05, 0.95), 4),
            tags=tags,
        )
        return ClassificationResult(genre=genre, mood=mood, classifier_id=self.id)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    return dot / (norm_a * norm_b)


class ZeroShotClassifier:
    """CLAP-style zero-shot classifier over precomputed text embeddings.

    Decoupled from the heavy model so it can be unit-tested with fake embedders.
    """

    def __init__(
        self,
        *,
        embed_audio: Callable[[str], list[float]],
        embed_text: Callable[[str], list[float]],
        classifier_id: str = "clap-zero-shot-v1",
        genre_prompts: dict[str, str] | None = None,
        mood_prompts: dict[str, str] | None = None,
        temperature: float = 0.07,
    ) -> None:
        self._embed_audio = embed_audio
        self._embed_text = embed_text
        self.id = classifier_id
        self._temperature = temperature
        self._genre_prompts = dict(genre_prompts or GENRE_PROMPTS)
        self._mood_prompts = dict(mood_prompts or MOOD_PROMPTS)
        self._genre_text_embeddings: dict[str, list[float]] | None = None
        self._mood_text_embeddings: dict[str, list[float]] | None = None

    def _text_embeddings(self) -> tuple[dict[str, list[float]], dict[str, list[float]]]:
        if self._genre_text_embeddings is None:
            self._genre_text_embeddings = {
                label: list(self._embed_text(prompt))
                for label, prompt in self._genre_prompts.items()
            }
        if self._mood_text_embeddings is None:
            self._mood_text_embeddings = {
                label: list(self._embed_text(prompt))
                for label, prompt in self._mood_prompts.items()
            }
        return self._genre_text_embeddings, self._mood_text_embeddings

    def classify_path(self, audio_path: str) -> ClassificationResult:
        audio_embedding = list(self._embed_audio(audio_path))
        genre_text, mood_text = self._text_embeddings()

        def probs(text_embeddings: dict[str, list[float]]) -> dict[str, float]:
            raw = {
                label: _cosine(audio_embedding, embedding)
                for label, embedding in text_embeddings.items()
            }
            return _softmax(raw, temperature=self._temperature)

        genre_probs = probs(genre_text)
        ranked = sorted(genre_probs.items(), key=lambda item: item[1], reverse=True)
        genre_top_label, genre_top_prob = ranked[0]
        genre = GenreInfo(
            label=genre_top_label,
            confidence=round(clamp(genre_top_prob), 4),
            alternatives=[(label, round(prob, 4)) for label, prob in ranked[1:4]],
        )

        mood_probs = probs(mood_text)
        mood_ranked = sorted(mood_probs.items(), key=lambda item: item[1], reverse=True)
        mood_top_label, mood_top_prob = mood_ranked[0]
        threshold = max(0.15, mood_top_prob * 0.55)
        tags = [label for label, prob in mood_ranked[:3] if prob >= threshold]
        if mood_top_label not in tags:
            tags.insert(0, mood_top_label)
        mood = MoodInfo(
            label=mood_top_label,
            confidence=round(clamp(mood_top_prob), 4),
            tags=tags,
        )
        return ClassificationResult(genre=genre, mood=mood, classifier_id=self.id)

    def classify(
        self, features: AudioFeatures, *, bpm: float, key_mode: str | None = None
    ) -> ClassificationResult:
        raise RuntimeError(
            "ZeroShotClassifier requires an audio path; use classify_path()"
        )


class ClapClassifier:
    """Optional LAION CLAP zero-shot adapter (requires `laion-clap` + `torch`, not bundled)."""

    id = "clap-zero-shot-v1"

    def __init__(self) -> None:
        self._inner: ZeroShotClassifier | None = None

    def _ensure_loaded(self) -> ZeroShotClassifier:
        if self._inner is not None:
            return self._inner
        try:
            import laion_clap  # type: ignore[import-not-found]
            import numpy as np  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on optional packages
            raise ClassifierUnavailable(
                "CLAP не установлен (опциональные зависимости: laion-clap, torch, torchvision)"
            ) from exc
        try:  # pragma: no cover - requires model weights
            model = laion_clap.CLAP_Module(enable_fusion=False)
            model.load_ckpt()
        except Exception as exc:  # pragma: no cover
            raise ClassifierUnavailable(f"Не удалось загрузить веса CLAP: {exc}") from exc

        def embed_audio(path: str) -> list[float]:  # pragma: no cover
            # laion-clap crops long audio to a random 10s window with numpy's global RNG.
            # Seed it so repeated E2 runs and repeated analysis of the same file are reproducible.
            np.random.seed(0)
            embeddings: Any = model.get_audio_embedding_from_filelist(x=[path], use_tensor=False)
            return [float(v) for v in embeddings[0]]

        def embed_text(text: str) -> list[float]:  # pragma: no cover
            embeddings: Any = model.get_text_embedding([text], use_tensor=False)
            return [float(v) for v in embeddings[0]]

        self._inner = ZeroShotClassifier(
            embed_audio=embed_audio, embed_text=embed_text, classifier_id=self.id
        )
        return self._inner

    def classify(
        self, features: AudioFeatures, *, bpm: float, key_mode: str | None = None
    ) -> ClassificationResult:
        raise ClassifierUnavailable(
            "CLAP требует аудиофайл: используйте classify_path()"
        )

    def classify_path(self, audio_path: str) -> ClassificationResult:
        return self._ensure_loaded().classify_path(audio_path)


def available_classifiers() -> list[str]:
    return ["heuristic", "clap"]


def get_classifier(name: str) -> GenreMoodClassifier:
    normalized = (name or "").strip().lower()
    if normalized in ("", "heuristic", "heuristic-v1"):
        return HeuristicClassifier()
    if normalized in ("clap", "clap-zeroshot", "clap-zero-shot", "clap-zero-shot-v1"):
        return ClapClassifier()
    raise ValueError(f"unknown classifier: {name}")
