from __future__ import annotations

import json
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


def _make_document(
    *,
    inp: TranscribeInput,
    lines: list[LyricsLine],
    source: str,
    raw_text: str | None = None,
) -> LyricsDocument:
    text = raw_text if raw_text is not None else "\n".join(line.text for line in lines)
    src = source if source in {"whisper", "aligned", "manual", "imported"} else "manual"
    return LyricsDocument(
        schema_version=1,
        document_id=f"lyrics-{inp.track_id}",
        track_id=inp.track_id,
        language=inp.language or "ru",
        source=src,
        version=1,
        raw_text=text,
        normalized_text=text,
        lines=lines,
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

        # Treat as model name and use local cache only (no download during job).
        download_root = str((settings.workspace_root / "models" / "faster-whisper").resolve())
        try:
            return WhisperModel(model_ref, device=device, compute_type=compute_type, download_root=download_root, local_files_only=True)
        except Exception as exc:
            raise TranscribeUnavailable(
                f"Локальная модель Whisper '{model_ref}' не найдена в {download_root}. "
                "Скачайте/установите модель заранее (без автозагрузки в рантайме)."
            ) from exc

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
        # Candidate passes: deterministic beam first, then fallback temps (gives alternative hypotheses).
        configs = [
            {"beam_size": 5, "temperature": 0.0},
            {"beam_size": 3, "temperature": [0.0, 0.2]},
            {"beam_size": 1, "temperature": [0.0, 0.4]},
        ]
        for cfg in configs:
            try:
                segs = self._transcribe_segments(inp, settings=settings, beam_size=int(cfg["beam_size"]), temperature=cfg["temperature"])
            except Exception:
                continue
            if segs:
                candidates.append(segs)
            # Keep runtime bounded on CPU.
            if len(candidates) >= 2:
                # if top two agree strongly, stop early
                pass
        if not candidates:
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
                    merged.append(a if sa >= sb else b)
                else:
                    merged.append(a or b)  # type: ignore[arg-type]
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
    raise TranscribeUnavailable(f"Неизвестный провайдер распознавания: {selected}")
