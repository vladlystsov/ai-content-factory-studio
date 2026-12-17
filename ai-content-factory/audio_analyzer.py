from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np

from config import TrackCategory

logger = logging.getLogger(__name__)


@dataclass
class WordTimestamp:
    word: str
    start: float  # seconds, relative to fragment start
    end: float    # seconds, relative to fragment start


@dataclass
class TranscriptSegment:
    start: float  # relative to fragment start
    end: float
    text: str
    words: list[WordTimestamp] = field(default_factory=list)


@dataclass
class AnalysisResult:
    source_path: Path
    category: TrackCategory
    duration_seconds: float
    sample_rate: int

    # Selected fragment
    fragment_start: float
    fragment_end: float
    fragment_duration: float

    # Rhythm
    bpm: float
    beat_times: list[float]  # relative to fragment start
    cut_timestamps: list[float]  # relative to fragment start, starts at 0, ends at fragment_duration

    # Tonal / mood hints
    key_mode: str  # "major" | "minor" | "unknown"
    key_note: str  # e.g. "C", "F#"
    energy_score: float

    # Transcription (may be empty for beats)
    transcript_text: str
    transcript_segments: list[TranscriptSegment] = field(default_factory=list)


_WHISPER_MODEL_CACHE: dict[tuple[str, str, str], Any] = {}


def analyze_audio(
    path: Path,
    category: TrackCategory,
    *,
    target_seconds: int = 18,
    min_seconds: int = 15,
    max_seconds: int = 20,
    whisper_model: str = "large-v3",
    whisper_device: str = "auto",
    whisper_compute_type: str = "float16",
) -> AnalysisResult:
    """
    Analyze an audio file: pick best fragment, detect beats/cuts, transcribe if needed.
    """
    import librosa

    logger.info("Loading audio: %s", path)
    y, sr = librosa.load(str(path), sr=None, mono=True)
    duration = float(librosa.get_duration(y=y, sr=sr))
    if duration <= 0:
        raise ValueError(f"Audio has zero duration: {path}")

    fragment_start, fragment_end = _select_best_fragment(
        y, sr, duration, target_seconds=target_seconds, min_seconds=min_seconds, max_seconds=max_seconds
    )
    fragment_duration = fragment_end - fragment_start
    logger.info(
        "Selected fragment: %.2fs - %.2fs (%.2fs) of %.2fs",
        fragment_start,
        fragment_end,
        fragment_duration,
        duration,
    )

    start_sample = int(fragment_start * sr)
    end_sample = int(fragment_end * sr)
    y_frag = y[start_sample:end_sample]

    bpm, beat_times = _detect_beats(y_frag, sr)
    cut_timestamps = _build_cut_timestamps(beat_times, fragment_duration, bpm)
    key_note, key_mode = _detect_key_mode(y_frag, sr)
    energy_score = float(np.sqrt(np.mean(y_frag ** 2))) if len(y_frag) else 0.0

    transcript_text = ""
    transcript_segments: list[TranscriptSegment] = []
    if category in (TrackCategory.FIRST_VOCAL, TrackCategory.RELEASES):
        # Prefer explicit lyrics file if present next to the audio.
        lyrics_text = _load_sidecar_lyrics(path)
        if lyrics_text:
            logger.info("Using sidecar lyrics text file for %s", path.name)
            transcript_text = lyrics_text
            # Single segment spanning the fragment; subtitle generator will chunk it evenly.
            transcript_segments = [TranscriptSegment(start=0.0, end=fragment_duration, text=lyrics_text, words=[])]
        else:
            try:
                transcript_text, transcript_segments = _transcribe_fragment(
                    path,
                    fragment_start,
                    fragment_end,
                    model_name=whisper_model,
                    device=whisper_device,
                    compute_type=whisper_compute_type,
                )
            except Exception:
                logger.exception("Transcription failed for %s; continuing without transcript", path)
    else:
        # For beats, optionally skip. We could try to detect voice tags, but keep it simple.
        logger.info("Skipping transcription for beats category")

    return AnalysisResult(
        source_path=path,
        category=category,
        duration_seconds=duration,
        sample_rate=sr,
        fragment_start=fragment_start,
        fragment_end=fragment_end,
        fragment_duration=fragment_duration,
        bpm=bpm,
        beat_times=beat_times,
        cut_timestamps=cut_timestamps,
        key_note=key_note,
        key_mode=key_mode,
        energy_score=energy_score,
        transcript_text=transcript_text,
        transcript_segments=transcript_segments,
    )


def _select_best_fragment(
    y: np.ndarray,
    sr: int,
    duration: float,
    *,
    target_seconds: int,
    min_seconds: int,
    max_seconds: int,
) -> tuple[float, float]:
    """Select the loudest/most energetic window of ~target_seconds."""
    # Clamp target to available duration
    if duration <= target_seconds:
        return 0.0, duration

    window_seconds = min(target_seconds, duration)
    window_samples = int(window_seconds * sr)
    if window_samples <= 0 or len(y) == 0:
        return 0.0, min(duration, float(target_seconds))

    hop_seconds = 0.5
    hop_samples = max(1, int(hop_seconds * sr))

    # Compute RMS over sliding windows efficiently using cumulative sum of squares.
    y2 = y.astype(np.float64) ** 2
    cumsum = np.concatenate([[0.0], np.cumsum(y2)])

    min_start_seconds = 3.0 if duration > 30.0 else 0.0
    min_start_sample = int(min_start_seconds * sr)
    max_start_sample = max(min_start_sample, len(y) - window_samples)

    best_start = min_start_sample
    best_score = -1.0

    for start in range(min_start_sample, max_start_sample + 1, hop_samples):
        end = start + window_samples
        window_sum = cumsum[end] - cumsum[start]
        mean_sq = window_sum / max(1, window_samples)
        score = float(np.sqrt(mean_sq))
        if score > best_score:
            best_score = score
            best_start = start

    # Refine: try to align start to a nearby beat-like onset? Not required; keep simple.
    start_sec = best_start / sr
    end_sec = start_sec + window_seconds
    if end_sec > duration:
        end_sec = duration
        start_sec = max(0.0, end_sec - window_seconds)
    # Respect the "don't take first 3 seconds" rule when possible
    if duration > 30.0 and start_sec < 3.0:
        start_sec = 3.0
        end_sec = min(duration, start_sec + window_seconds)
    return float(start_sec), float(end_sec)


def _detect_beats(y_frag: np.ndarray, sr: int) -> tuple[float, list[float]]:
    """Detect BPM and beat timestamps within the fragment. Returns (bpm, beat_times_rel)."""
    import librosa

    if len(y_frag) < sr * 0.5:
        # Too short to detect beats reliably
        return 120.0, [0.0]

    try:
        tempo, beat_frames = librosa.beat.beat_track(y=y_frag, sr=sr, units="frames")
        beat_times = librosa.frames_to_time(beat_frames, sr=sr)
        # librosa may return tempo as array/scalar depending on version
        if isinstance(tempo, (np.ndarray, list)):
            bpm = float(tempo[0]) if len(tempo) else 120.0
        else:
            bpm = float(tempo)
        if not np.isfinite(bpm) or bpm <= 0:
            bpm = 120.0
        # Normalize to reasonable range
        if bpm < 60:
            bpm *= 2
        elif bpm > 200:
            bpm /= 2
        beat_list = [float(t) for t in beat_times if np.isfinite(t)]
        if not beat_list:
            beat_list = _fallback_beats_from_bpm(bpm, len(y_frag) / sr)
        return bpm, beat_list
    except Exception:
        logger.exception("Beat detection failed; using fallback")
        return 120.0, _fallback_beats_from_bpm(120.0, len(y_frag) / sr)


def _fallback_beats_from_bpm(bpm: float, duration: float) -> list[float]:
    interval = 60.0 / max(bpm, 1.0)
    t = 0.0
    out: list[float] = []
    while t < duration:
        out.append(round(t, 4))
        t += interval
    return out or [0.0]


def _build_cut_timestamps(beat_times: list[float], fragment_duration: float, bpm: float) -> list[float]:
    """
    Build cut points every 2 or 4 beats so each segment is ~1.2-2.5 seconds.
    Returns timestamps relative to fragment start, starting at 0.0 and ending at fragment_duration.
    """
    if fragment_duration <= 0:
        return [0.0]

    beat_interval = 60.0 / max(bpm, 1.0)
    # Choose beats_per_cut so that segment length is in [1.2, 2.5]
    candidates = [4, 2, 8, 1]
    beats_per_cut = 4
    best_diff = float("inf")
    for n in candidates:
        seg = n * beat_interval
        if 1.2 <= seg <= 2.5:
            beats_per_cut = n
            best_diff = 0
            break
        diff = min(abs(seg - 1.2), abs(seg - 2.5))
        if diff < best_diff:
            best_diff = diff
            beats_per_cut = n

    # Prefer 4 beats when it fits (more natural for music), else 2.
    seg_len_target = beats_per_cut * beat_interval
    if not (1.2 <= seg_len_target <= 2.5):
        # fallback: pick closest of 2 or 4
        beats_per_cut = 2 if abs(2 * beat_interval - 1.8) <= abs(4 * beat_interval - 1.8) else 4
        seg_len_target = beats_per_cut * beat_interval
        # clamp to reasonable bounds
        seg_len_target = max(1.2, min(2.5, seg_len_target))

    # Use actual beat times if available, else synthetic grid.
    cuts: list[float] = [0.0]
    if len(beat_times) >= 2:
        # Snap cuts to every Nth beat, but ensure we cover the full fragment.
        # Find first beat >= 0
        usable = [t for t in beat_times if 0.0 <= t < fragment_duration]
        if not usable:
            usable = [0.0]
        # Start from 0, then take every beats_per_cut beat after the first beat near 0
        idx = 0
        # Align: use beat grid starting at first beat
        first = usable[0]
        if first > 0.5:
            # include 0 as start
            cuts = [0.0]
        else:
            cuts = [round(first, 4)]
            idx = 0
        next_idx = idx + beats_per_cut
        while next_idx < len(usable):
            t = float(usable[next_idx])
            if t - cuts[-1] >= 1.0:  # avoid too-short segments
                cuts.append(round(t, 4))
            next_idx += beats_per_cut
        # Fill remaining tail with fixed interval if needed
        last = cuts[-1]
        while fragment_duration - last > seg_len_target * 1.2:
            last = round(last + seg_len_target, 4)
            if last < fragment_duration:
                cuts.append(last)
            else:
                break
    else:
        # No beats: use fixed grid
        t = 0.0
        while t < fragment_duration:
            cuts.append(round(t, 4))
            t += seg_len_target
        cuts = sorted(set(cuts))

    # Ensure last cut is fragment_duration
    if cuts[-1] < fragment_duration - 0.3:
        cuts.append(round(fragment_duration, 4))
    else:
        cuts[-1] = round(fragment_duration, 4)

    # Remove duplicates and ensure monotonic
    cleaned: list[float] = []
    for t in cuts:
        if not cleaned or t > cleaned[-1] + 0.05:
            cleaned.append(round(min(t, fragment_duration), 4))
    if not cleaned:
        cleaned = [0.0, round(fragment_duration, 4)]
    if cleaned[0] != 0.0:
        cleaned.insert(0, 0.0)
    if cleaned[-1] != round(fragment_duration, 4):
        cleaned.append(round(fragment_duration, 4))
    return cleaned


def _detect_key_mode(y_frag: np.ndarray, sr: int) -> tuple[str, str]:
    """
    Rough major/minor detection using chroma_cqt.
    Returns (key_note, mode) where mode is 'major'|'minor'|'unknown'.
    """
    import librosa

    if len(y_frag) < sr:
        return ("unknown", "unknown")
    try:
        chroma = librosa.feature.chroma_cqt(y=y_frag, sr=sr)
        chroma_mean = np.mean(chroma, axis=1)
        if chroma_mean.shape[0] != 12:
            return ("unknown", "unknown")
        note_names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
        # Krumhansl-Schmuckler-like simple profiles
        major_profile = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
        minor_profile = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
        # Normalize
        if np.std(chroma_mean) < 1e-6:
            return ("unknown", "unknown")
        chroma_norm = (chroma_mean - np.mean(chroma_mean)) / np.std(chroma_mean)

        best_score = -999.0
        best_note = "unknown"
        best_mode = "unknown"
        for i in range(12):
            maj = np.roll(major_profile, i)
            minr = np.roll(minor_profile, i)
            maj = (maj - np.mean(maj)) / np.std(maj)
            minr = (minr - np.mean(minr)) / np.std(minr)
            score_maj = float(np.dot(chroma_norm, maj))
            score_min = float(np.dot(chroma_norm, minr))
            if score_maj > best_score:
                best_score = score_maj
                best_note = note_names[i]
                best_mode = "major"
            if score_min > best_score:
                best_score = score_min
                best_note = note_names[i]
                best_mode = "minor"
        return (best_note, best_mode)
    except Exception:
        logger.exception("Key detection failed")
        return ("unknown", "unknown")


def _get_whisper_model(model_name: str, device: str, compute_type: str):
    from faster_whisper import WhisperModel

    resolved_device = device
    resolved_compute = compute_type
    if device == "auto":
        # Try CUDA first, fall back to CPU.
        try:
            import ctranslate2  # type: ignore

            cuda_count = getattr(ctranslate2, "get_cuda_device_count", lambda: 0)()
            if cuda_count and cuda_count > 0:
                resolved_device = "cuda"
            else:
                resolved_device = "cpu"
        except Exception:
            resolved_device = "cpu"

    if resolved_device == "cpu" and compute_type == "float16":
        resolved_compute = "int8"

    key = (model_name, resolved_device, resolved_compute)
    if key in _WHISPER_MODEL_CACHE:
        return _WHISPER_MODEL_CACHE[key]

    logger.info("Loading faster-whisper model=%s device=%s compute=%s", model_name, resolved_device, resolved_compute)
    try:
        model = WhisperModel(model_name, device=resolved_device, compute_type=resolved_compute)
    except Exception as e:
        # Fallback to CPU int8 if CUDA fails
        if resolved_device != "cpu":
            logger.warning("Failed to load whisper on %s (%s). Falling back to CPU int8.", resolved_device, e)
            model = WhisperModel(model_name, device="cpu", compute_type="int8")
            key = (model_name, "cpu", "int8")
        else:
            raise
    _WHISPER_MODEL_CACHE[key] = model
    return model


def _load_sidecar_lyrics(audio_path: Path) -> str:
    """
    Load lyrics from a sidecar .txt file if present.
    Looks for: same-stem .txt, then a single .txt in the same folder.
    """
    candidates: list[Path] = []
    same_stem = audio_path.with_suffix(".txt")
    if same_stem.exists():
        candidates.append(same_stem)
    else:
        txts = sorted([p for p in audio_path.parent.glob("*.txt") if p.is_file()])
        # Prefer txt that shares tokens with audio name
        audio_tokens = {t.lower() for t in audio_path.stem.replace("_", " ").replace("-", " ").split() if len(t) > 2}
        scored: list[tuple[int, Path]] = []
        for p in txts:
            name_tokens = {t.lower() for t in p.stem.replace("_", " ").replace("-", " ").split() if len(t) > 2}
            score = len(audio_tokens & name_tokens)
            scored.append((score, p))
        scored.sort(key=lambda x: (-x[0], x[1].name))
        if scored:
            # If there's a clear match or only one txt, use it
            if len(scored) == 1 or scored[0][0] > 0:
                candidates.append(scored[0][1])

    for p in candidates:
        for enc in ("utf-8-sig", "utf-8", "cp1251"):
            try:
                text = p.read_text(encoding=enc).strip()
                if text:
                    # Basic sanity: avoid accidentally loading huge unrelated files
                    if len(text) > 20000:
                        text = text[:20000]
                    return text
            except Exception:
                continue
    return ""


def _transcribe_fragment(
    path: Path,
    fragment_start: float,
    fragment_end: float,
    *,
    model_name: str,
    device: str,
    compute_type: str,
) -> tuple[str, list[TranscriptSegment]]:
    """Transcribe only the selected fragment using faster-whisper."""
    import tempfile

    import soundfile as sf
    import librosa

    model = _get_whisper_model(model_name, device, compute_type)

    # Extract fragment to a temp wav for reliable timestamps (0-based) and compatibility.
    y, sr = librosa.load(str(path), sr=16000, mono=True, offset=fragment_start, duration=max(0.1, fragment_end - fragment_start))
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        sf.write(str(tmp_path), y, sr)

        segments_iter, _info = model.transcribe(
            str(tmp_path),
            language=None,  # auto-detect
            word_timestamps=True,
            vad_filter=True,
        )

        segments: list[TranscriptSegment] = []
        texts: list[str] = []
        for seg in segments_iter:
            rel_start = max(0.0, float(seg.start))
            rel_end = max(rel_start, float(seg.end))
            text = (seg.text or "").strip()
            words: list[WordTimestamp] = []
            if seg.words:
                for w in seg.words:
                    w_start = max(0.0, float(w.start))
                    w_end = max(w_start, float(w.end))
                    word_text = (w.word or "").strip()
                    if word_text:
                        words.append(WordTimestamp(word=word_text, start=w_start, end=w_end))
            if text:
                texts.append(text)
                segments.append(TranscriptSegment(start=rel_start, end=rel_end, text=text, words=words))

        full_text = " ".join(texts).strip()
        logger.info("Transcription complete: %d segments, %d chars", len(segments), len(full_text))
        return full_text, segments
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
