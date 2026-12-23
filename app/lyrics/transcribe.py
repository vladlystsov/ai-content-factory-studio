from __future__ import annotations

import contextlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings
from app.contracts import LyricsDocument, LyricsLine, LyricsWord
from app.llm.client import generate_json, parse_json_object


class TranscribeUnavailable(RuntimeError):
    """Raised when the requested transcriber is not available."""


@dataclass
class TranscribeInput:
    track_id: str
    audio_path: Path
    duration_sec: float
    language: str = "ru"
    sections: list[dict[str, Any]] | None = None
    text: str | None = None


class LyricsTranscriber(Protocol):
    name: str

    def transcribe(self, inp: TranscribeInput, *, settings: Settings) -> LyricsDocument: ...


def _seconds_to_ms(value: float) -> int:
    return max(0, int(round(value * 1000)))


def _whisper_repo_id(model_ref: str) -> str:
    if "/" in model_ref:
        return model_ref
    try:
        from faster_whisper.utils import _MODELS  # type: ignore

        repo = _MODELS.get(model_ref)
        if repo:
            return str(repo)
    except Exception:
        pass
    return f"Systran/faster-whisper-{model_ref}"


def _hf_cache_roots(settings: Settings) -> list[Path]:
    roots: list[Path] = [(settings.workspace_root / "models" / "faster-whisper").resolve()]
    env_cache = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    roots.append(Path(env_cache).expanduser() if env_cache else Path.home() / ".cache" / "huggingface" / "hub")
    return roots


def is_whisper_model_available(settings: Settings) -> bool:
    """Check local model files only (no imports of ML deps and no network)."""
    raw = (settings.whisper_model_path or "").strip()
    if not raw:
        return False
    local = Path(raw)
    for candidate in (
        local,
        settings.workspace_root / raw,
        settings.workspace_root / "models" / "faster-whisper" / raw,
    ):
        if candidate.is_dir() and (candidate / "model.bin").is_file():
            return True
    cache_key = "models--" + _whisper_repo_id(raw).replace("/", "--")
    for root in _hf_cache_roots(settings):
        snapshots = root / cache_key / "snapshots"
        if snapshots.is_dir() and any((snap / "model.bin").is_file() for snap in snapshots.iterdir()):
            return True
    return False


def _split_long_lines(lines: list[LyricsLine], *, max_chars: int = 42, max_words: int = 7) -> list[LyricsLine]:
    """Split overly long lyric lines into display-friendly chunks."""
    if not lines:
        return lines
    out: list[LyricsLine] = []
    for line in lines:
        text = " ".join((line.text or "").split()).strip()
        if not text:
            out.append(line)
            continue
        words = [w for w in (line.words or []) if (w.text or "").strip()]
        # Prefer word-timed splitting when word timings exist.
        if len(words) > 1:
            chunks: list[list[LyricsWord]] = []
            cur: list[LyricsWord] = []
            cur_chars = 0
            for w in words:
                token = str(w.text or "").strip()
                if not token:
                    continue
                next_chars = cur_chars + (1 if cur else 0) + len(token)
                if cur and (len(cur) >= max_words or next_chars > max_chars):
                    chunks.append(cur)
                    cur = [w]
                    cur_chars = len(token)
                else:
                    cur.append(w)
                    cur_chars = next_chars
            if cur:
                chunks.append(cur)
            if len(chunks) <= 1:
                out.append(line.model_copy(update={"text": text, "raw_text": line.raw_text or text}))
                continue
            for chunk in chunks:
                chunk_text = " ".join(str(w.text or "").strip() for w in chunk).strip()
                start = int(chunk[0].start_ms)
                end = int(chunk[-1].end_ms)
                if end <= start:
                    end = start + 200
                out.append(
                    line.model_copy(
                        update={
                            "text": chunk_text,
                            "raw_text": chunk_text,
                            "start_ms": start,
                            "end_ms": end,
                            "words": [w.model_copy(update={"index": i}) for i, w in enumerate(chunk)],
                        }
                    )
                )
            continue

        # Fallback: split by whitespace proportionally.
        tokens = text.split()
        if len(text) <= max_chars and len(tokens) <= max_words:
            out.append(line.model_copy(update={"text": text, "raw_text": line.raw_text or text}))
            continue
        chunks_text: list[str] = []
        cur_tokens: list[str] = []
        cur_chars = 0
        for token in tokens:
            next_chars = cur_chars + (1 if cur_tokens else 0) + len(token)
            if cur_tokens and (len(cur_tokens) >= max_words or next_chars > max_chars):
                chunks_text.append(" ".join(cur_tokens))
                cur_tokens = [token]
                cur_chars = len(token)
            else:
                cur_tokens.append(token)
                cur_chars = next_chars
        if cur_tokens:
            chunks_text.append(" ".join(cur_tokens))
        if len(chunks_text) <= 1:
            out.append(line.model_copy(update={"text": text, "raw_text": line.raw_text or text}))
            continue
        total = max(1, sum(len(c) for c in chunks_text))
        start = int(line.start_ms)
        end = int(line.end_ms)
        span = max(len(chunks_text) * 200, end - start)
        cursor = start
        for i, chunk_text in enumerate(chunks_text):
            if i == len(chunks_text) - 1:
                chunk_end = end if end > cursor else cursor + 200
            else:
                chunk_end = cursor + max(200, int(span * (len(chunk_text) / total)))
            if chunk_end <= cursor:
                chunk_end = cursor + 200
            out.append(
                line.model_copy(
                    update={
                        "text": chunk_text,
                        "raw_text": chunk_text,
                        "start_ms": cursor,
                        "end_ms": chunk_end,
                        "words": [],
                    }
                )
            )
            cursor = chunk_end
    return out


def _normalize_line_timings(
    lines: list[LyricsLine], *, duration_ms: int | None = None
) -> list[LyricsLine]:
    """Clamp timings so LyricsDocument validation passes (sorted, <=50ms overlap)."""
    if not lines:
        return lines
    out: list[LyricsLine] = []
    last_end = 0
    limit = max(0, int(duration_ms)) if duration_ms is not None else None
    for idx, line in enumerate(lines):
        start = int(line.start_ms)
        end = int(line.end_ms)
        if start < 0:
            start = 0
        if limit is not None:
            start = min(start, limit)
        # Allow at most 50ms overlap with previous line.
        min_start = max(0, last_end - 50)
        if start < min_start:
            start = min_start
        if limit is not None and start > limit:
            start = limit
        if end <= start:
            end = start + 200
        if limit is not None and end > limit:
            end = limit
            if end <= start:
                start = max(0, end - 200)
                if start < min_start:
                    start = min_start
                if end <= start:
                    end = start + 1
        if idx == len(lines) - 1 and limit is not None and end < limit and (limit - end) < 200:
            # keep last line end near duration when reasonable
            end = limit if limit > start else end

        words: list[LyricsWord] = []
        for wi, w in enumerate(line.words or []):
            ws = min(max(int(w.start_ms), start), end)
            we = min(max(int(w.end_ms), ws), end)
            if we < ws:
                we = ws
            words.append(w.model_copy(update={"index": wi, "start_ms": ws, "end_ms": we}))

        out.append(line.model_copy(update={"index": idx, "start_ms": start, "end_ms": end, "words": words}))
        last_end = end
    return out


def _make_document(
    *,
    inp: TranscribeInput,
    lines: list[LyricsLine],
    source: str,
    raw_text: str | None = None,
) -> LyricsDocument:
    src = source if source in {"whisper", "aligned", "manual", "imported"} else "manual"
    prepared = _split_long_lines(lines)
    duration_ms = _seconds_to_ms(inp.duration_sec) if inp.duration_sec else None
    normalized = _normalize_line_timings(prepared, duration_ms=duration_ms)
    text = raw_text if raw_text is not None else "\n".join(line.text for line in normalized)
    return LyricsDocument(
        schema_version=1,
        document_id=f"lyrics-{inp.track_id}",
        track_id=inp.track_id,
        language=inp.language or "ru",
        source=src,
        version=1,
        raw_text=text,
        normalized_text=text,
        lines=normalized,
    )


def _postcorrect_lines(lines: list[LyricsLine], *, settings: Settings, language: str) -> list[LyricsLine]:
    # B-lite: ask LLM to correct obvious ASR errors without changing timings/count.
    if not lines:
        return lines
    provider = (settings.llm_provider or "none").strip().lower()
    if provider in {"", "none", "off", "disabled"}:
        return lines
    payload = {
        "language": language,
        "lines": [{"index": line.index, "text": line.text} for line in lines[:120]],
        "instructions": [
            "Fix obvious speech-recognition spelling/grammar mistakes.",
            "Keep the same number of lines and same indexes.",
            "Do not add explanations, timestamps, or new lines.",
            "Preserve meaning; if unsure keep original word.",
        ],
    }
    try:
        result = generate_json(
            settings=settings,
            system=(
                "You correct song lyric transcription text. "
                'Return ONLY JSON object: {"lines":[{"index":0,"text":"..."}]}. '
                "Keep line count identical. No markdown."
            ),
            user=json.dumps(payload, ensure_ascii=False),
        )
        data = parse_json_object(result.text)
        items = data.get("lines")
        if not isinstance(items, list):
            return lines
        by_index: dict[int, str] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            idx = item.get("index")
            txt = item.get("text")
            if isinstance(idx, int) and isinstance(txt, str) and txt.strip():
                by_index[idx] = txt.strip()
        if len(by_index) != min(len(lines), 120):
            return lines
        out: list[LyricsLine] = []
        for line in lines:
            txt = by_index.get(line.index)
            if not txt:
                out.append(line)
                continue
            out.append(
                line.model_copy(
                    update={
                        "text": txt,
                        "raw_text": line.raw_text or line.text,
                        "flags": [*line.flags, "llm_corrected"],
                    }
                )
            )
        return out
    except Exception:
        return lines


def _align_text_to_segments(provided_lines: list[str], segments: list[dict[str, Any]], duration_sec: float) -> list[LyricsLine]:
    # Map known lyric lines onto ASR segment timestamps (hybrid C alignment).
    duration_ms = _seconds_to_ms(duration_sec)
    # Build timed anchors from segments
    anchors: list[tuple[int, int]] = []
    for seg in segments:
        start_ms = _seconds_to_ms(float(seg.get("start", 0.0) or 0.0))
        end_ms = _seconds_to_ms(float(seg.get("end", start_ms / 1000.0) or (start_ms / 1000.0)))
        if end_ms <= start_ms:
            end_ms = start_ms + 300
        start_ms = max(0, min(start_ms, duration_ms))
        end_ms = max(start_ms + 200, min(end_ms, duration_ms))
        anchors.append((start_ms, end_ms))
    if not anchors:
        # fallback even distribution
        count = len(provided_lines)
        step = max(1, duration_ms // max(1, count))
        anchors = [(i * step, min(duration_ms, (i + 1) * step)) for i in range(count)]

    # If one anchor covers whole track poorly, keep it but distribute inside.
    # Proportional mapping by cumulative text weight.
    weights = [max(1, len(line.split())) for line in provided_lines]
    total_w = sum(weights) or len(provided_lines)

    # Build a timeline of anchor ranges
    anchor_start = anchors[0][0]
    anchor_end = anchors[-1][1]
    if anchor_end <= anchor_start:
        anchor_end = duration_ms
    span = max(1, anchor_end - anchor_start)

    lines: list[LyricsLine] = []
    cursor = 0
    last_end = 0
    for idx, text in enumerate(provided_lines):
        w = weights[idx]
        start = anchor_start + int(span * (cursor / total_w))
        cursor += w
        end = anchor_start + int(span * (cursor / total_w))
        if idx == len(provided_lines) - 1:
            end = anchor_end
        if start < last_end:
            start = last_end
        if end <= start:
            end = start + 250
        if end > duration_ms:
            end = duration_ms
        if end <= start:
            start = max(0, end - 250)
        line = LyricsLine(
            index=idx,
            start_ms=start,
            end_ms=end,
            text=text,
            raw_text=text,
            confidence=0.6,
            flags=["aligned"],
            words=[LyricsWord(index=0, start_ms=start, end_ms=end, text=text, confidence=0.6)],
        )
        lines.append(line)
        last_end = end
    return lines


class DraftTranscriber:
    name = "draft"

    def transcribe(self, inp: TranscribeInput, *, settings: Settings) -> LyricsDocument:
        duration = max(5.0, float(inp.duration_sec or 30.0))
        # If user provided text, distribute lines evenly across duration (deterministic, non-overlapping).
        provided = [ln.strip() for ln in (inp.text or "").replace("\r\n", "\n").split("\n")]
        provided = [ln for ln in provided if ln]
        if provided:
            count = min(len(provided), 500)
            step = duration / max(1, count)
            lines: list[LyricsLine] = []
            for idx, text in enumerate(provided[:count]):
                start = idx * step
                end = duration if idx == count - 1 else min(duration, (idx + 1) * step)
                # keep a small gap to avoid overlap validation issues
                if idx < count - 1:
                    end = max(start + 0.2, end - 0.05)
                start_ms = _seconds_to_ms(start)
                end_ms = _seconds_to_ms(max(start + 0.2, end))
                if lines and start_ms < lines[-1].end_ms:
                    start_ms = lines[-1].end_ms
                if end_ms <= start_ms:
                    end_ms = start_ms + 200
                lines.append(LyricsLine(index=idx, start_ms=start_ms, end_ms=end_ms, text=text, raw_text=text, confidence=0.4, flags=["draft", "from_text"], words=[LyricsWord(index=0, start_ms=start_ms, end_ms=end_ms, text=text, confidence=0.4)]))
            return _make_document(inp=inp, lines=lines, source="imported", raw_text="\n".join(provided[:count]))

        sections = list(inp.sections or [])
        if not sections:
            t = 0.0
            idx = 1
            while t < duration - 0.1:
                end = min(duration, t + 4.0)
                sections.append({"label": f"part_{idx}", "start": t, "end": end})
                t = end
                idx += 1
        labels = {
            "intro": "Интро",
            "verse": "Куплет",
            "pre_chorus": "Пре-припев",
            "pre-chorus": "Пре-припев",
            "chorus": "Припев",
            "hook": "Хук",
            "bridge": "Бридж",
            "outro": "Аутро",
            "drop": "Дроп",
            "break": "Брейк",
        }
        lines: list[LyricsLine] = []
        for section in sections:
            start = float(section.get("start", 0.0) or 0.0)
            end = float(section.get("end", start + 2.0) or (start + 2.0))
            start = max(0.0, min(start, duration))
            end = max(start + 0.5, min(end, duration))
            if start >= duration - 0.1:
                continue
            raw_label = str(section.get("label", "part") or "part")
            text = labels.get(raw_label.lower().replace(" ", "_"), raw_label.replace("_", " ").capitalize()) or "..."
            start_ms = _seconds_to_ms(start)
            end_ms = _seconds_to_ms(end)
            line_index = len(lines)
            lines.append(
                LyricsLine(
                    index=line_index,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=text,
                    raw_text=text,
                    confidence=0.2,
                    flags=["draft"],
                    words=[LyricsWord(index=0, start_ms=start_ms, end_ms=end_ms, text=text, confidence=0.2)],
                )
            )
            if len(lines) >= 64:
                break
        if not lines:
            end_ms = _seconds_to_ms(min(duration, 4.0))
            lines = [LyricsLine(index=0, start_ms=0, end_ms=end_ms, text="...", raw_text="...", confidence=0.1, flags=["draft"], words=[LyricsWord(index=0, start_ms=0, end_ms=end_ms, text="...", confidence=0.1)])]
        return _make_document(inp=inp, lines=lines, source="draft")


class FasterWhisperTranscriber:
    name = "faster-whisper"

    def _load_model(self, settings: Settings):
        try:
            import av  # type: ignore
            from faster_whisper import WhisperModel  # type: ignore
        except Exception as exc:  # pragma: no cover - optional dependency
            raise TranscribeUnavailable(
                "faster-whisper не установлен. Установите пакет и укажите ACF_WHISPER_MODEL_PATH."
            ) from exc

        # Compatibility: faster-whisper 1.2.x passes metadata_errors to av.open,
        # but some PyAV builds do not accept this kwarg.
        try:
            _orig_av_open = av.open

            def _safe_av_open(*args, **kwargs):
                try:
                    return _orig_av_open(*args, **kwargs)
                except TypeError as e:
                    if "metadata_errors" in kwargs and "metadata_errors" in str(e):
                        kwargs.pop("metadata_errors", None)
                        return _orig_av_open(*args, **kwargs)
                    raise

            av.open = _safe_av_open  # type: ignore[assignment]
        except Exception:
            pass

        model_ref = (settings.whisper_model_path or "").strip()
        if not model_ref:
            raise TranscribeUnavailable(
                "Не задан ACF_WHISPER_MODEL_PATH. Укажите локальный путь/имя модели Whisper (без автозагрузки)."
            )

        device = settings.whisper_device or "cpu"
        compute_type = settings.whisper_compute_type or "int8"
        model_path = Path(model_ref)

        # If a local directory is provided, use it directly.
        if model_path.exists():
            return WhisperModel(str(model_path), device=device, compute_type=compute_type, local_files_only=True)

        # Treat as model name and use local caches only (no download during job).
        download_root = str((settings.workspace_root / "models" / "faster-whisper").resolve())
        last_exc: Exception | None = None
        # First look in the workspace cache, then in the standard Hugging Face cache.
        for cache_dir in (download_root, None):
            kwargs = {"download_root": cache_dir} if cache_dir is not None else {}
            try:
                return WhisperModel(
                    model_ref,
                    device=device,
                    compute_type=compute_type,
                    local_files_only=True,
                    **kwargs,
                )
            except Exception as exc:
                last_exc = exc
        raise TranscribeUnavailable(
            f"Локальная модель Whisper '{model_ref}' не найдена в {download_root} "
            "и в стандартном кэше Hugging Face. Скачайте/установите модель заранее "
            "(без автозагрузки в рантайме)."
        ) from last_exc

    def _transcribe_segments(self, inp: TranscribeInput, *, settings: Settings, beam_size: int = 5, temperature: float | list[float] = 0.0) -> list[dict[str, Any]]:
        model = self._load_model(settings)
        segments, _info = model.transcribe(
            str(inp.audio_path),
            language=inp.language or None,
            word_timestamps=True,
            vad_filter=True,
            beam_size=beam_size,
            temperature=temperature,
            condition_on_previous_text=True,
        )
        out: list[dict[str, Any]] = []
        for seg in segments:
            text = (getattr(seg, "text", "") or "").strip()
            if not text:
                continue
            out.append(
                {
                    "start": float(getattr(seg, "start", 0.0) or 0.0),
                    "end": float(getattr(seg, "end", 0.0) or 0.0),
                    "text": text,
                    "avg_logprob": float(getattr(seg, "avg_logprob", 0.0) or 0.0),
                    "words": [
                        {
                            "start": float(getattr(w, "start", 0.0) or 0.0),
                            "end": float(getattr(w, "end", 0.0) or 0.0),
                            "text": (getattr(w, "word", "") or "").strip(),
                            "probability": float(getattr(w, "probability", 0.0) or 0.0),
                        }
                        for w in (getattr(seg, "words", None) or [])
                        if (getattr(w, "word", "") or "").strip()
                    ],
                }
            )
            if len(out) >= 500:
                break
        return out

    def _segments_to_lines(self, raw_segments: list[dict[str, Any]]) -> list[LyricsLine]:
        lines: list[LyricsLine] = []
        for idx, seg in enumerate(raw_segments):
            text = str(seg.get("text") or "").strip()
            start_ms = _seconds_to_ms(float(seg.get("start", 0.0) or 0.0))
            end_ms = _seconds_to_ms(float(seg.get("end", start_ms / 1000.0) or (start_ms / 1000.0)))
            if end_ms < start_ms:
                end_ms = start_ms
            words: list[LyricsWord] = []
            for widx, w in enumerate(seg.get("words") or []):
                wtext = str(w.get("text") or "").strip()
                if not wtext:
                    continue
                ws = _seconds_to_ms(float(w.get("start", start_ms / 1000.0) or (start_ms / 1000.0)))
                we = _seconds_to_ms(float(w.get("end", ws / 1000.0) or (ws / 1000.0)))
                if we < ws:
                    we = ws
                ws = max(start_ms, min(ws, end_ms))
                we = max(ws, min(we, end_ms))
                wconf = max(0.0, min(1.0, float(w.get("probability", 0.0) or 0.0)))
                words.append(LyricsWord(index=widx, start_ms=ws, end_ms=we, text=wtext, confidence=wconf))
            if not words:
                seg_conf = float(seg.get("avg_logprob", 0.0) or 0.0)
                seg_conf = max(0.0, min(1.0, 1.0 + seg_conf)) if seg_conf < 0 else max(0.0, min(1.0, seg_conf))
                words = [LyricsWord(index=0, start_ms=start_ms, end_ms=end_ms, text=text, confidence=seg_conf)]
            line_conf = float(seg.get("avg_logprob", 0.0) or 0.0)
            line_conf = max(0.0, min(1.0, 1.0 + line_conf)) if line_conf < 0 else max(0.0, min(1.0, line_conf))
            lines.append(LyricsLine(index=idx, start_ms=start_ms, end_ms=end_ms, text=text, raw_text=text, confidence=line_conf, flags=[], words=words))
        return lines

    def _score_segments(self, segments: list[dict[str, Any]], *, language: str) -> float:
        if not segments:
            return -999.0
        avg_logprob = sum(float(s.get("avg_logprob", -1.0) or -1.0) for s in segments) / len(segments)
        text = " ".join(str(s.get("text") or "") for s in segments)
        words = [w for w in text.lower().split() if w.strip()]
        if not words:
            return -999.0
        unique_ratio = len(set(words)) / len(words)
        # Cyrillic ratio for ru/uk/etc
        letters = [ch for ch in text.lower() if ch.isalpha()]
        cyr = [ch for ch in letters if "а" <= ch <= "я" or ch in "ёіїєґ"]
        cyr_ratio = (len(cyr) / len(letters)) if letters else 0.0
        penalty = 0.0
        if language.lower().startswith(("ru", "uk", "bg")) and cyr_ratio < 0.5:
            penalty -= 0.5
        # repetition penalty
        if unique_ratio < 0.35:
            penalty -= 0.4
        return avg_logprob + penalty + (unique_ratio * 0.1)

    def transcribe(self, inp: TranscribeInput, *, settings: Settings) -> LyricsDocument:
        raw_segments = self._transcribe_segments(inp, settings=settings, beam_size=5, temperature=0.0)
        if not raw_segments:
            raise TranscribeUnavailable("Whisper не вернул распознанных строк. Проверьте модель/аудио.")
        lines = self._segments_to_lines(raw_segments)
        if not lines:
            raise TranscribeUnavailable("Whisper не вернул распознанных строк. Проверьте модель/аудио.")
        lines = _postcorrect_lines(lines, settings=settings, language=inp.language or "ru")
        return _make_document(inp=inp, lines=lines, source="whisper")


class NBestWhisperTranscriber(FasterWhisperTranscriber):
    name = "whisper-nbest"

    def transcribe(self, inp: TranscribeInput, *, settings: Settings) -> LyricsDocument:
        candidates: list[list[dict[str, Any]]] = []
        last_exc: Exception | None = None
        # Candidate passes: deterministic beam first, then fallback temps (gives alternative hypotheses).
        configs = [
            {"beam_size": 5, "temperature": 0.0},
            {"beam_size": 3, "temperature": [0.0, 0.2]},
            {"beam_size": 1, "temperature": [0.0, 0.4]},
        ]
        for cfg in configs:
            try:
                segs = self._transcribe_segments(inp, settings=settings, beam_size=int(cfg["beam_size"]), temperature=cfg["temperature"])
            except TranscribeUnavailable:
                # Missing model/decoder is fatal; retrying other beams cannot help.
                raise
            except Exception as exc:
                last_exc = exc
                continue
            if segs:
                candidates.append(segs)
            # Keep runtime bounded on CPU.
            if len(candidates) >= 2:
                # if top two agree strongly, stop early
                pass
        if not candidates:
            if last_exc is not None:
                raise TranscribeUnavailable(f"Whisper не смог распознать аудио: {last_exc}") from last_exc
            raise TranscribeUnavailable("Whisper не вернул распознанных строк. Проверьте модель/аудио.")

        # Pick best candidate by score.
        scored = [(self._score_segments(segs, language=inp.language or "ru"), segs) for segs in candidates]
        scored.sort(key=lambda x: x[0], reverse=True)
        best = scored[0][1]

        # Per-segment selection: when candidate count > 1, prefer segments with better avg_logprob
        # but keep timestamps from best candidate as base.
        if len(scored) > 1:
            second = scored[1][1]
            merged: list[dict[str, Any]] = []
            max_len = max(len(best), len(second))
            for i in range(max_len):
                a = best[i] if i < len(best) else None
                b = second[i] if i < len(second) else None
                if a and b:
                    sa = self._score_segments([a], language=inp.language or "ru")
                    sb = self._score_segments([b], language=inp.language or "ru")
                    chosen = dict(a if sa >= sb else b)
                    # keep timeline monotonic based on best candidate slot
                    base_start = float(a.get("start", 0.0) or 0.0)
                    base_end = float(a.get("end", base_start) or base_start)
                    chosen["start"] = base_start
                    chosen["end"] = max(base_start, base_end)
                    merged.append(chosen)
                else:
                    merged.append(dict(a or b))  # type: ignore[arg-type]
            merged.sort(key=lambda x: float(x.get("start", 0.0) or 0.0))
            best = merged

        lines = self._segments_to_lines(best)
        if not lines:
            raise TranscribeUnavailable("Whisper не вернул распознанных строк. Проверьте модель/аудио.")
        lines = _postcorrect_lines(lines, settings=settings, language=inp.language or "ru")
        return _make_document(inp=inp, lines=lines, source="whisper")


class AlignTranscriber(FasterWhisperTranscriber):
    name = "align"

    def transcribe(self, inp: TranscribeInput, *, settings: Settings) -> LyricsDocument:
        provided = [ln.strip() for ln in (inp.text or "").replace("\r\n", "\n").split("\n")]
        provided = [ln for ln in provided if ln]
        if not provided:
            # No known text -> plain ASR fallback
            return super().transcribe(inp, settings=settings)

        try:
            segments = self._transcribe_segments(inp, settings=settings)
        except TranscribeUnavailable:
            # No whisper model available: fallback to deterministic section distribution.
            segments = []
        if not segments:
            return DraftTranscriber().transcribe(inp, settings=settings).model_copy(update={"source": "aligned"})

        lines = _align_text_to_segments(provided, segments, inp.duration_sec)
        lines = _postcorrect_lines(lines, settings=settings, language=inp.language or "ru")
        return _make_document(inp=inp, lines=lines, source="aligned", raw_text="\n".join(provided))


class VoskTranscriber:
    name = "vosk"

    def _resolve_model_path(self, settings: Settings) -> Path:
        raw = (settings.vosk_model_path or "").strip()
        candidates: list[Path] = []
        if raw:
            candidates.append(Path(raw))
            candidates.append((settings.workspace_root / raw).resolve())
        candidates.append((settings.workspace_root / "models" / "vosk" / "model").resolve())
        # common extracted folder names
        root = (settings.workspace_root / "models" / "vosk").resolve()
        if root.is_dir():
            for child in sorted(root.iterdir()):
                if child.is_dir():
                    candidates.append(child)
        for cand in candidates:
            if cand.is_dir() and (cand / "conf").exists():
                return cand
        raise TranscribeUnavailable(
            "Vosk модель не найдена. Укажите ACF_VOSK_MODEL_PATH или положите модель в workspace/models/vosk/<model>/"
        )

    def _ensure_wav16k(self, audio_path: Path, *, settings: Settings) -> Path:
        import subprocess
        import tempfile

        from app.media.tools import find_ffmpeg_tool

        # if already wav, still convert to safe format
        tmp = Path(tempfile.gettempdir()) / f"acf_vosk_{audio_path.stem}.wav"
        ffmpeg = find_ffmpeg_tool("ffmpeg", settings.ffmpeg_path)
        if ffmpeg is None:
            if audio_path.suffix.lower() == ".wav":
                return audio_path
            raise TranscribeUnavailable("FFmpeg не найден для конвертации аудио под Vosk")
        cmd = [ffmpeg, "-y", "-i", str(audio_path), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0 or not tmp.exists():
            raise TranscribeUnavailable(f"Не удалось подготовить аудио для Vosk: {(proc.stderr or proc.stdout)[-300:]}")
        return tmp

    def transcribe(self, inp: TranscribeInput, *, settings: Settings) -> LyricsDocument:
        try:
            from vosk import KaldiRecognizer, Model  # type: ignore
        except Exception as exc:  # pragma: no cover
            raise TranscribeUnavailable("Пакет vosk не установлен") from exc
        import json as _json
        import wave

        model_path = self._resolve_model_path(settings)
        wav_path = self._ensure_wav16k(inp.audio_path, settings=settings)
        try:
            with wave.open(str(wav_path), "rb") as wf:
                if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                    raise TranscribeUnavailable("Vosk ожидает mono PCM16 WAV")
                model = Model(str(model_path))
                rec = KaldiRecognizer(model, wf.getframerate())
                rec.SetWords(True)
                results: list[dict[str, Any]] = []
                while True:
                    data = wf.readframes(4000)
                    if len(data) == 0:
                        break
                    if rec.AcceptWaveform(data):
                        with contextlib.suppress(Exception):
                            results.append(_json.loads(rec.Result()))
                with contextlib.suppress(Exception):
                    results.append(_json.loads(rec.FinalResult()))
        except TranscribeUnavailable:
            raise
        except Exception as exc:
            raise TranscribeUnavailable(f"Не удалось открыть/прочитать WAV для Vosk: {exc}") from exc

        # Collect words
        words: list[dict[str, Any]] = []
        for res in results:
            for w in (res.get("result") or []):
                text = str(w.get("word") or "").strip()
                if not text:
                    continue
                start = float(w.get("start", 0.0) or 0.0)
                end = float(w.get("end", start) or start)
                conf = float(w.get("conf", 0.0) or 0.0)
                conf = max(0.0, min(1.0, conf))
                words.append({"start": start, "end": end, "text": text, "conf": conf})

        if not words:
            # fallback to text-only result
            texts = [str(r.get("text") or "").strip() for r in results if str(r.get("text") or "").strip()]
            if not texts:
                raise TranscribeUnavailable("Vosk не вернул распознанный текст. Проверьте модель/аудио.")
            # make one line
            text = " ".join(texts)
            end_ms = _seconds_to_ms(min(inp.duration_sec, 5.0))
            line = LyricsLine(index=0, start_ms=0, end_ms=max(200, end_ms), text=text, raw_text=text, confidence=0.5, flags=["vosk"], words=[LyricsWord(index=0, start_ms=0, end_ms=max(200, end_ms), text=text, confidence=0.5)])
            return _make_document(inp=inp, lines=[line], source="aligned", raw_text=text)

        # Group words into lines by pauses / max length.
        lines_out: list[LyricsLine] = []
        cur: list[dict[str, Any]] = []
        max_gap = 0.8
        max_words = 8
        max_dur = 5.0

        def flush() -> None:
            if not cur:
                return
            start_ms = _seconds_to_ms(cur[0]["start"])
            end_ms = _seconds_to_ms(max(cur[-1]["end"], cur[0]["start"] + 0.2))
            text = " ".join(w["text"] for w in cur).strip()
            if not text:
                cur.clear()
                return
            line_words: list[LyricsWord] = []
            for wi, w in enumerate(cur):
                ws = max(start_ms, _seconds_to_ms(w["start"]))
                we = max(ws, _seconds_to_ms(w["end"]))
                we = min(max(we, ws + 50), max(end_ms, ws + 50))
                line_words.append(LyricsWord(index=wi, start_ms=ws, end_ms=we, text=w["text"], confidence=w["conf"]))
            conf = sum(w["conf"] for w in cur) / len(cur)
            lines_out.append(LyricsLine(index=len(lines_out), start_ms=start_ms, end_ms=max(end_ms, start_ms + 200), text=text, raw_text=text, confidence=max(0.0, min(1.0, conf)), flags=["vosk"], words=line_words))
            cur.clear()

        for w in words:
            if cur:
                gap = float(w["start"]) - float(cur[-1]["end"])
                dur = float(w["end"]) - float(cur[0]["start"])
                if gap >= max_gap or len(cur) >= max_words or dur >= max_dur:
                    flush()
            cur.append(w)
        flush()

        if not lines_out:
            raise TranscribeUnavailable("Vosk не смог сформировать строки")
        return _make_document(inp=inp, lines=lines_out, source="aligned", raw_text="\n".join(line.text for line in lines_out))


def get_transcriber(name: str | None, settings: Settings) -> LyricsTranscriber:
    selected = (name or settings.lyrics_transcriber or "draft").strip().lower()
    if selected in {"", "none", "off", "disabled"}:
        raise TranscribeUnavailable("Распознавание текста отключено (ACF_LYRICS_TRANSCRIBER=none).")
    if selected == "draft":
        return DraftTranscriber()
    if selected in {"faster-whisper", "faster_whisper", "whisper"}:
        return FasterWhisperTranscriber()
    if selected in {"align", "whisper-align", "hybrid-align"}:
        return AlignTranscriber()
    if selected in {"whisper-nbest", "nbest", "pure-b"}:
        return NBestWhisperTranscriber()
    if selected in {"vosk", "kaldi", "phonetic-lexicon"}:
        return VoskTranscriber()
    raise TranscribeUnavailable(f"Неизвестный провайдер распознавания: {selected}")
