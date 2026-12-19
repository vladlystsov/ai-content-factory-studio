from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings
from app.contracts import LyricsDocument, LyricsLine, LyricsWord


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
    return LyricsDocument(
        schema_version=1,
        document_id=f"lyrics-{inp.track_id}",
        track_id=inp.track_id,
        language=inp.language or "ru",
        source="imported" if source == "imported" else "manual",
        version=1,
        raw_text=text,
        normalized_text=text,
        lines=lines,
    )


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

    def transcribe(self, inp: TranscribeInput, *, settings: Settings) -> LyricsDocument:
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
            model = WhisperModel(str(model_path), device=device, compute_type=compute_type, local_files_only=True)
        else:
            # Treat as model name and use local cache only (no download during job).
            download_root = str((settings.workspace_root / "models" / "faster-whisper").resolve())
            try:
                model = WhisperModel(model_ref, device=device, compute_type=compute_type, download_root=download_root, local_files_only=True)
            except Exception as exc:
                raise TranscribeUnavailable(
                    f"Локальная модель Whisper '{model_ref}' не найдена в {download_root}. " 
                    "Скачайте/установите модель заранее (без автозагрузки в рантайме)."
                ) from exc
        segments, _info = model.transcribe(str(inp.audio_path), language=inp.language or None, word_timestamps=True)
        lines: list[LyricsLine] = []
        for idx, seg in enumerate(segments):
            text = (getattr(seg, "text", "") or "").strip()
            if not text:
                continue
            start_ms = _seconds_to_ms(float(getattr(seg, "start", 0.0) or 0.0))
            end_ms = _seconds_to_ms(float(getattr(seg, "end", start_ms / 1000.0) or (start_ms / 1000.0)))
            if end_ms < start_ms:
                end_ms = start_ms
            words: list[LyricsWord] = []
            for widx, w in enumerate(getattr(seg, "words", None) or []):
                wtext = (getattr(w, "word", "") or "").strip()
                if not wtext:
                    continue
                ws = _seconds_to_ms(float(getattr(w, "start", start_ms / 1000.0) or (start_ms / 1000.0)))
                we = _seconds_to_ms(float(getattr(w, "end", ws / 1000.0) or (ws / 1000.0)))
                if we < ws:
                    we = ws
                ws = max(start_ms, min(ws, end_ms))
                we = max(ws, min(we, end_ms))
                wconf = float(getattr(w, "probability", 0.0) or 0.0)
                wconf = max(0.0, min(1.0, wconf))
                words.append(LyricsWord(index=widx, start_ms=ws, end_ms=we, text=wtext, confidence=wconf))
            if not words:
                seg_conf = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
                seg_conf = max(0.0, min(1.0, 1.0 + seg_conf)) if seg_conf < 0 else max(0.0, min(1.0, seg_conf))
                words = [LyricsWord(index=0, start_ms=start_ms, end_ms=end_ms, text=text, confidence=seg_conf)]
            line_conf = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
            line_conf = max(0.0, min(1.0, 1.0 + line_conf)) if line_conf < 0 else max(0.0, min(1.0, line_conf))
            lines.append(LyricsLine(index=idx, start_ms=start_ms, end_ms=end_ms, text=text, raw_text=text, confidence=line_conf, flags=[], words=words))
            if len(lines) >= 500:
                break
        if not lines:
            raise TranscribeUnavailable("Whisper не вернул распознанных строк. Проверьте модель/аудио.")
        doc = _make_document(inp=inp, lines=lines, source="whisper")
        # preserve source in payload by rebuilding with source='whisper' (LyricsDocument validates literal)
        return doc.model_copy(update={"source": "whisper"})


def get_transcriber(name: str | None, settings: Settings) -> LyricsTranscriber:
    selected = (name or settings.lyrics_transcriber or "draft").strip().lower()
    if selected in {"", "none", "off", "disabled"}:
        raise TranscribeUnavailable("Распознавание текста отключено (ACF_LYRICS_TRANSCRIBER=none).")
    if selected == "draft":
        return DraftTranscriber()
    if selected in {"faster-whisper", "faster_whisper", "whisper"}:
        return FasterWhisperTranscriber()
    raise TranscribeUnavailable(f"Неизвестный провайдер распознавания: {selected}")
