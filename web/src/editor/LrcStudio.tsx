import { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  assetStreamUrl,
  formatDuration,
  listTracks,
  type ProjectManifest,
} from "../api";
import {
  exportTrackLyrics,
  getJob,
  getLyricsTranscribers,
  getTrackLyrics,
  importTrackLyrics,
  saveTrackLyrics,
  transcribeTrackLyrics,
  validateTrackLyrics,
  type LyricsBundle,
  type LyricsDocument,
  type LyricsIssue,
  type LyricsTranscriberInfo,
} from "./lyricsApi";

export type LrcStudioProps = {
  projectId: string;
  manifest: ProjectManifest;
  onManifest: (manifest: ProjectManifest) => void;
  onChanged?: () => void;
  pendingTimelineNotice?: string | null;
  onRollbackPendingTimeline?: () => void;
};

const EMPTY_FLAGS = {
  low_confidence_lines: [],
  unknown_words: [],
  too_fast_lines: [],
  too_long_lines: [],
  overlapping_lines: [],
  empty_lines: [],
  approximate_lines: [],
};

function errorText(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}

function newDocumentId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `local-${Date.now()}`;
}

function formatMs(ms: number): string {
  const safe = Math.max(0, Math.round(ms));
  const minutes = Math.floor(safe / 60_000);
  const seconds = Math.floor((safe % 60_000) / 1000);
  const tenths = Math.floor((safe % 1000) / 100);
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}.${tenths}`;
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function LrcStudio({ projectId, manifest, onManifest, onChanged, pendingTimelineNotice, onRollbackPendingTimeline }: LrcStudioProps) {
  const [trackId, setTrackId] = useState<string | null>(null);
  const [resolving, setResolving] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [doc, setDoc] = useState<LyricsDocument | null>(null);
  const [lrc, setLrc] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [importing, setImporting] = useState(false);
  const [validating, setValidating] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [transcribers, setTranscribers] = useState<LyricsTranscriberInfo[]>([{ id: "draft", label: "Draft (тайминг по секциям)", available: true }]);
  const [transcriber, setTranscriber] = useState<string>("draft");

  const [shiftMs, setShiftMs] = useState(0);
  const [findText, setFindText] = useState("");
  const [replaceText, setReplaceText] = useState("");

  useEffect(() => {
    let cancelled = false;
    void getLyricsTranscribers().then((res) => {
      if (cancelled) return;
      if (res.items?.length) setTranscribers(res.items);
      if (res.default) setTranscriber(res.default);
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, []);
  const [issues, setIssues] = useState<LyricsIssue[]>([]);

  const [selected, setSelected] = useState(0);
  const [exportFormat, setExportFormat] = useState<"lrc" | "srt" | "ass">("lrc");
  const [enhanced, setEnhanced] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [currentMs, setCurrentMs] = useState(0);
  const [loopLine, setLoopLine] = useState(false);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const autoSaveTimerRef = useRef<number | null>(null);
  const saveChainRef = useRef<Promise<unknown>>(Promise.resolve());
  const editRevRef = useRef(0);
  const savedRevRef = useRef(0);
  const docEpochRef = useRef(0);
  const trackIdRef = useRef<string | null>(null);
  const docRef = useRef<LyricsDocument | null>(null);
  useEffect(() => { docRef.current = doc; }, [doc]);
  useEffect(() => { trackIdRef.current = trackId; }, [trackId]);
  useEffect(() => () => {
    if (autoSaveTimerRef.current) window.clearTimeout(autoSaveTimerRef.current);
  }, []);

  // Resolve the active track (manifest only carries asset_id/analysis.track_id).
  useEffect(() => {
    let cancelled = false;
    setResolving(true);
    void listTracks(projectId)
      .then((data) => {
        if (cancelled) return;
        const active =
          data.active_track_id ??
          manifest.analysis?.track_id ??
          data.tracks[0]?.id ??
          null;
        setTrackId(active);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(errorText(err));
      })
      .finally(() => {
        if (!cancelled) setResolving(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, manifest.analysis?.track_id, manifest.track?.asset_id]);

  // Load the saved lyrics for the active track.
  useEffect(() => {
    let cancelled = false;
    if (autoSaveTimerRef.current) {
      window.clearTimeout(autoSaveTimerRef.current);
      autoSaveTimerRef.current = null;
    }
    docEpochRef.current += 1;
    editRevRef.current = 0;
    savedRevRef.current = 0;
    docRef.current = null;
    setDoc(null);
    setLrc("");
    setIssues([]);
    setDirty(false);
    setError(null);
    setNotice(null);
    setSelected(0);
    setCurrentMs(0);
    if (!trackId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    void getTrackLyrics(trackId)
      .then((bundle) => {
        if (cancelled) return;
        applyLoadedBundle(bundle);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.code === "lyrics_not_found") {
          setNotice("Текст ещё не сохранён — импортируйте файл или создайте текст вручную.");
        } else {
          setError(errorText(err));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // applyLoadedBundle only uses stable setters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trackId, reloadToken]);

  function applyLoadedBundle(bundle: LyricsBundle): void {
    if (autoSaveTimerRef.current) {
      window.clearTimeout(autoSaveTimerRef.current);
      autoSaveTimerRef.current = null;
    }
    docEpochRef.current += 1;
    editRevRef.current = 0;
    savedRevRef.current = 0;
    docRef.current = bundle.lyrics;
    setDoc(bundle.lyrics);
    setLrc(bundle.lrc);
    setIssues([]);
    setDirty(false);
    setError(null);
  }

  function scheduleSave(track: string, delayMs: number): void {
    if (autoSaveTimerRef.current) window.clearTimeout(autoSaveTimerRef.current);
    autoSaveTimerRef.current = window.setTimeout(() => {
      autoSaveTimerRef.current = null;
      const current = docRef.current;
      if (!current || trackIdRef.current !== track) return;
      const epoch = docEpochRef.current;
      void enqueueSave(track, current, editRevRef.current, epoch);
    }, delayMs);
  }

  function enqueueSave(
    track: string,
    snapshot: LyricsDocument,
    rev: number,
    epoch: number,
  ): Promise<LyricsBundle | null> {
    const task = saveChainRef.current
      .catch(() => undefined)
      .then(async (): Promise<LyricsBundle | null> => {
        if (trackIdRef.current !== track || docEpochRef.current !== epoch) return null;
        if (rev <= savedRevRef.current) return null;
        setSaving(true);
        try {
          const bundle = await saveTrackLyrics(track, snapshot);
          if (trackIdRef.current !== track || docEpochRef.current !== epoch) return bundle;
          savedRevRef.current = rev;
          setLrc(bundle.lrc);
          setIssues([]);
          setError(null);
          if (rev === editRevRef.current) {
            docRef.current = bundle.lyrics;
            setDoc(bundle.lyrics);
            setDirty(false);
          } else {
            setDirty(true);
          }
          setNotice(`Изменения сохранены и применены к таймлайну · v${bundle.lyrics.version}`);
          onManifest(bundle.manifest);
          onChanged?.();
          return bundle;
        } catch (err) {
          if (trackIdRef.current === track && docEpochRef.current === epoch) {
            setDirty(true);
            setError(errorText(err));
          }
          return null;
        } finally {
          if (saveChainRef.current === task) setSaving(false);
        }
      });
    saveChainRef.current = task;
    return task;
  }

  function updateDoc(
    mutator: (current: LyricsDocument) => LyricsDocument,
    options?: { delayMs?: number },
  ): void {
    const current = docRef.current;
    if (!current || !trackId) return;
    const next = mutator(current);
    docRef.current = next;
    setDoc(next);
    editRevRef.current += 1;
    setDirty(true);
    setNotice(null);
    setError(null);
    scheduleSave(trackId, options?.delayMs ?? 150);
  }

  function editLineText(lineIndex: number, text: string): void {
    updateDoc((current) => ({
      ...current,
      lines: current.lines.map((line, idx) =>
        idx === lineIndex ? { ...line, text, raw_text: text, words: [] } : line,
      ),
    }));
  }

  function shiftFromSelected(deltaMs: number): void {
    updateDoc((current) => ({
      ...current,
      lines: current.lines.map((line, idx) => {
        if (idx < selected) return line;
        const start = Math.max(0, line.start_ms + deltaMs);
        const end = Math.max(start + 200, line.end_ms + deltaMs);
        return { ...line, start_ms: start, end_ms: end, words: (line.words || []).map((w) => ({
          ...w,
          start_ms: Math.max(start, w.start_ms + deltaMs),
          end_ms: Math.max(start, Math.min(end, w.end_ms + deltaMs)),
        })) };
      }),
    }));
  }

  function replaceInLyrics(): void {
    const needle = findText;
    if (!needle) return;
    updateDoc((current) => ({
      ...current,
      lines: current.lines.map((line) => {
        const text = line.text.split(needle).join(replaceText);
        return { ...line, text, raw_text: (line.raw_text || line.text).split(needle).join(replaceText) };
      }),
    }));
  }

  function nudgeLine(lineIndex: number, deltaMs: number): void {
    updateDoc((current) => ({
      ...current,
      lines: current.lines.map((line, idx) => {
        if (idx !== lineIndex) return line;
        const nextStart = Math.max(0, line.start_ms + deltaMs);
        const applied = nextStart - line.start_ms;
        const nextEnd = Math.max(nextStart + 1, line.end_ms + applied);
        return {
          ...line,
          start_ms: nextStart,
          end_ms: nextEnd,
          words: line.words.map((word) => ({
            ...word,
            start_ms: Math.max(nextStart, Math.min(nextEnd, word.start_ms + applied)),
            end_ms: Math.max(nextStart, Math.min(nextEnd, word.end_ms + applied)),
          })),
        };
      }),
    }));
  }

  function setLineTiming(lineIndex: number, field: "start_ms" | "end_ms", valueMs: number): void {
    updateDoc((current) => ({
      ...current,
      lines: current.lines.map((line, idx) => {
        if (idx !== lineIndex) return line;
        const nextStart = field === "start_ms" ? Math.max(0, valueMs) : line.start_ms;
        let nextEnd = field === "end_ms" ? Math.max(0, valueMs) : line.end_ms;
        if (nextEnd <= nextStart) nextEnd = nextStart + 200;
        return { ...line, start_ms: nextStart, end_ms: nextEnd, words: [] };
      }),
    }));
  }

  function insertLine(afterIndex: number): void {
    updateDoc((current) => {
      const prev = current.lines[afterIndex];
      const next = current.lines[afterIndex + 1];
      const start = prev ? prev.end_ms : 0;
      const end = next ? Math.max(start + 200, Math.min(next.start_ms, start + 2000)) : start + 2000;
      const line = {
        index: 0,
        start_ms: start,
        end_ms: Math.max(start + 200, end),
        text: "Новая строка",
        raw_text: "Новая строка",
        confidence: 1,
        flags: [],
        words: [],
      };
      const lines = [...current.lines];
      lines.splice(afterIndex + 1, 0, line as any);
      return { ...current, lines: lines.map((l, i) => ({ ...l, index: i })) };
    }, { delayMs: 0 });
  }



  function seekToLine(lineIndex: number): void {
    if (!doc) return;
    const line = doc.lines[lineIndex];
    if (!line) return;
    setSelected(lineIndex);
    setCurrentMs(line.start_ms);
    const audio = audioRef.current;
    if (audio) {
      try {
        audio.currentTime = line.start_ms / 1000;
      } catch {
        // metadata may not be loaded yet
      }
    }
  }

  function togglePlay(): void {
    const audio = audioRef.current;
    if (!audio) return;
    if (audio.paused) {
      void audio.play().catch((err) => setError(errorText(err)));
    } else {
      audio.pause();
    }
  }

  function handleTimeUpdate(): void {
    const audio = audioRef.current;
    if (!audio || !doc) return;
    let ms = Math.round(audio.currentTime * 1000);
    const selectedLine = doc.lines[selected];
    if (loopLine && selectedLine && ms >= selectedLine.end_ms) {
      const target = selectedLine.start_ms / 1000;
      try {
        audio.currentTime = target;
      } catch {
        // ignore
      }
      ms = selectedLine.start_ms;
    }
    setCurrentMs(ms);
  }

  async function handleSave(): Promise<LyricsBundle | null> {
    if (!trackId || !docRef.current) return null;
    if (autoSaveTimerRef.current) {
      window.clearTimeout(autoSaveTimerRef.current);
      autoSaveTimerRef.current = null;
    }
    const current = docRef.current;
    const rev = editRevRef.current;
    if (rev <= savedRevRef.current) return null;
    return enqueueSave(trackId, current, rev, docEpochRef.current);
  }

  async function handleValidate(): Promise<void> {
    const current = docRef.current;
    if (!trackId || !current || validating) return;
    setValidating(true);
    setError(null);
    try {
      const result = await validateTrackLyrics(trackId, current);
      setIssues(result.issues);
      const next = { ...current, flags: result.flags };
      docRef.current = next;
      setDoc((prev) => (prev ? { ...prev, flags: result.flags } : prev));
      setNotice(
        result.issues.length === 0
          ? "Проверка пройдена: замечаний нет."
          : `Проверка: ${result.issues.length} замечани${result.issues.length === 1 ? "е" : "й"}.`,
      );
    } catch (err) {
      setError(errorText(err));
    } finally {
      setValidating(false);
    }
  }

  async function handleImport(file: File): Promise<void> {
    if (!trackId || importing) return;
    setImporting(true);
    setError(null);
    setNotice(null);
    try {
      const bundle = await importTrackLyrics(trackId, file);
      applyLoadedBundle(bundle);
      setNotice(`Импортировано и применено к таймлайну · v${bundle.lyrics.version}`);
      onManifest(bundle.manifest);
      onChanged?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setImporting(false);
    }
  }

  async function handleExport(): Promise<void> {
    if (!trackId || !docRef.current || exporting) return;
    setExporting(true);
    setError(null);
    try {
      if (editRevRef.current > savedRevRef.current) {
        const bundle = await handleSave();
        if (!bundle && editRevRef.current > savedRevRef.current) return;
      }
      const { blob, filename } = await exportTrackLyrics(trackId, exportFormat, enhanced);
      downloadBlob(blob, filename);
      setNotice(`Экспортировано: ${filename}`);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setExporting(false);
    }
  }

  async function handleTranscribe(): Promise<void> {
    if (!trackId) return;
    if (doc && doc.lines.length > 0) {
      const ok = window.confirm("Перезаписать текущие тайминги/текст результатом распознавания? Текущая версия сохранится в истории файла.");
      if (!ok) return;
    }
    setTranscribing(true);
    setError(null);
    setNotice(`Запуск (${transcriber})...`);
    try {
      const text = (doc?.raw_text || lines.map((l) => l.text).join("\n") || "").trim();
      const started = await transcribeTrackLyrics(trackId, { provider: transcriber, text: text || undefined });
      const jobId = started.job_id || started.job.id;
      for (let i = 0; i < 120; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        const res = await getJob(jobId);
        const job = res.job;
        if (job.status === "done") {
          setReloadToken((v) => v + 1);
          setNotice("Готово: тайминги/LRC обновлены.");
          return;
        }
        if (job.status === "failed" || job.status === "cancelled") {
          throw new Error(job.error || `Задача завершилась со статусом ${job.status}`);
        }
        setNotice(`Распознавание: ${job.stage || job.status} (${Math.round((job.progress || 0) * 100)}%)`);
      }
      throw new Error("Таймаут ожидания задачи распознавания");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось распознать текст");
      setNotice(null);
    } finally {
      setTranscribing(false);
    }
  }

  function createBlankDocument(): void {
    if (!trackId) return;
    if (autoSaveTimerRef.current) {
      window.clearTimeout(autoSaveTimerRef.current);
      autoSaveTimerRef.current = null;
    }
    const text = "Новая строка";
    const next: LyricsDocument = {
      schema_version: 1,
      document_id: newDocumentId(),
      track_id: trackId,
      language: manifest.track?.language || "ru",
      source: "manual",
      version: 1,
      raw_text: text,
      normalized_text: text,
      lines: [
        {
          index: 0,
          start_ms: 0,
          end_ms: 3000,
          text,
          raw_text: text,
          confidence: 1,
          flags: [],
          words: [],
        },
      ],
      flags: EMPTY_FLAGS,
    };
    docEpochRef.current += 1;
    editRevRef.current += 1;
    docRef.current = next;
    setDoc(next);
    setLrc("");
    setIssues([]);
    setSelected(0);
    setDirty(true);
    setNotice("Создаём текст и применяем к таймлайну…");
    void enqueueSave(trackId, next, editRevRef.current, docEpochRef.current).then((bundle) => {
      if (bundle) setNotice("Текст создан, сохранён и применён к таймлайну.");
    });
  }

  // Editor hotkeys: Ctrl+S save, [ / ] nudge selected line.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const editable =
        !!target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      const mod = event.ctrlKey || event.metaKey;
      if (mod && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void handleSave();
        return;
      }
      if (editable || !doc) return;
      if (event.key === "[" || event.key === "]") {
        event.preventDefault();
        nudgeLine(selected, event.key === "[" ? -10 : 10);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  useEffect(() => {
    setPlaying(false);
  }, [trackId]);

  const activeIndex = useMemo(() => {
    if (!doc) return -1;
    return doc.lines.findIndex((line) => currentMs >= line.start_ms && currentMs < line.end_ms);
  }, [doc, currentMs]);

  const audioSrc = manifest.track ? assetStreamUrl(manifest.track.asset_id) : undefined;
  const flags = doc?.flags;
  const lines = doc?.lines ?? [];

  return (
    <div className="editor-lrc" aria-label="LRC Studio">
      <audio
        ref={audioRef}
        src={audioSrc}
        preload="metadata"
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
        onTimeUpdate={handleTimeUpdate}
      />
      <input
        ref={fileInputRef}
        type="file"
        accept=".lrc,.srt,.txt,.text"
        className="editor-file-input"
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) void handleImport(file);
        }}
      />

      <div className="editor-lrc-head">
        <div>
          <div className="editor-section-title">LRC Studio</div>
          <div className="editor-lrc-meta">
            {doc
              ? `v${doc.version} · ${doc.source} · ${lines.length} строк${dirty ? " · не сохранено" : ""}`
              : trackId
                ? loading
                  ? "Загрузка…"
                  : "Нет текста"
                : "Нет трека"}
          </div>
        </div>
        <div className="editor-lrc-actions">
          <select className="editor-chip-btn" value={transcriber} onChange={(e) => setTranscriber(e.target.value)} disabled={transcribing || !trackId} title="Провайдер распознавания/тайминга">
            {transcribers.map((t) => (
              <option key={t.id} value={t.id}>{t.label}{t.available ? "" : " (не настроен)"}</option>
            ))}
          </select>
          <button type="button" className="editor-chip-btn" disabled={transcribing || !trackId} onClick={() => void handleTranscribe()}>
            {transcribing ? "Распознаём…" : "Распознать/тайминг"}
          </button>
          <button
            type="button"
            className="editor-chip-btn"
            disabled={!trackId || importing}
            onClick={() => fileInputRef.current?.click()}
          >
            Импорт
          </button>
          {dirty && (
            <button
              type="button"
              className="editor-chip-btn editor-chip-primary"
              disabled={saving}
              onClick={() => void handleSave()}
              title="Повторить сохранение"
            >
              {saving ? "Сохраняем…" : "Повторить сохранение"}
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="editor-lrc-error" role="alert">
          <span>{error}</span>
          {trackId && (
            <button
              type="button"
              className="editor-chip-btn"
              onClick={() => setReloadToken((value) => value + 1)}
            >
              Повторить
            </button>
          )}
        </div>
      )}

      {resolving ? (
        <div className="editor-placeholder-muted">Ищем активный трек…</div>
      ) : !trackId ? (
        <div className="editor-placeholder-muted">
          В проекте пока нет трека. Загрузите аудио и создайте трек во вкладке «Track», затем
          вернитесь в LRC Studio.
        </div>
      ) : loading ? (
        <div className="editor-placeholder-muted">Загружаем текст…</div>
      ) : !doc ? (
        <div className="editor-lrc-empty">
                    {notice && <div className="editor-lrc-notice">{notice}</div>}
          {pendingTimelineNotice && (
            <div className="editor-lrc-notice" style={{display:"flex", gap:8, alignItems:"center", flexWrap:"wrap"}}>
              <span>{pendingTimelineNotice}</span>
              <button type="button" className="editor-chip-btn" onClick={onRollbackPendingTimeline}>Откатить назад</button>
            </div>
          )}
          <p className="editor-placeholder-muted">
            Сохранённого LRC ещё нет. Импортируйте <code>.lrc</code>, <code>.srt</code> или{" "}
            <code>.txt</code>, либо начните с пустого текста.
          </p>
          <div className="editor-lrc-empty-actions">
            <button
              type="button"
              className="editor-chip-btn editor-chip-primary"
              disabled={importing}
              onClick={() => fileInputRef.current?.click()}
            >
              {importing ? "Импортируем…" : "Импортировать файл"}
            </button>
            <button type="button" className="editor-chip-btn" onClick={createBlankDocument}>
              Создать текст
            </button>

            <button type="button" className="editor-chip-btn" disabled={transcribing || !trackId} onClick={() => void handleTranscribe()}>
              {transcribing ? "Распознаём…" : "Распознать/тайминг (draft)"}
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="editor-lrc-transport">
            <button type="button" className="editor-chip-btn" onClick={togglePlay} disabled={!audioSrc}>
              {playing ? "⏸ Пауза" : "▶ Play"}
            </button>
            <span className="editor-lrc-time">
              {formatMs(currentMs)} / {formatDuration(manifest.track?.duration_sec)}
            </span>
            <button
              type="button"
              className={`editor-chip-btn${loopLine ? " editor-chip-active" : ""}`}
              onClick={() => setLoopLine((value) => !value)}
              title="L — повтор выбранной строки"
            >
              Loop
            </button>
          </div>

          <div className="editor-lrc-tools editor-lrc-tools-compact">
            <label className="editor-lrc-shift">
              <span>Сдвиг от выбранной</span>
              <input type="number" step="50" value={shiftMs} onChange={(e)=>setShiftMs(Number(e.target.value||0))} />
              <span className="editor-lrc-ms-unit">мс</span>
            </label>
            <button type="button" className="editor-chip-btn" onClick={()=>shiftFromSelected(shiftMs)}>Сдвинуть</button>
            <input className="editor-lrc-find" type="text" placeholder="Найти" value={findText} onChange={(e)=>setFindText(e.target.value)} />
            <input className="editor-lrc-find" type="text" placeholder="Заменить" value={replaceText} onChange={(e)=>setReplaceText(e.target.value)} />
            <button type="button" className="editor-chip-btn" onClick={replaceInLyrics} disabled={!findText}>Заменить</button>
          </div>
          {notice && <div className="editor-lrc-notice">{notice}</div>}
          {pendingTimelineNotice && (
            <div className="editor-lrc-notice" style={{display:"flex", gap:8, alignItems:"center", flexWrap:"wrap"}}>
              <span>{pendingTimelineNotice}</span>
              <button type="button" className="editor-chip-btn" onClick={onRollbackPendingTimeline}>Откатить назад</button>
            </div>
          )}

          <div className="editor-lrc-lines" role="list" aria-label="Строки текста">
            {lines.map((line, index) => {
              const lineFlags = line.flags ?? [];
              const isSelected = index === selected;
              const isActive = index === activeIndex;
              return (
                <div
                  key={`${line.index}-${index}`}
                  role="listitem"
                  className={`editor-lrc-line${isSelected ? " editor-lrc-line-selected" : ""}${
                    isActive ? " editor-lrc-line-active" : ""
                  }`}
                >
                  <div className="editor-lrc-line-head">
                    <div className="editor-lrc-line-times editor-lrc-line-times-compact">
                      <button
                        type="button"
                        className="editor-lrc-time-btn"
                        title="Перейти к строке"
                        onClick={() => seekToLine(index)}
                      >
                        {formatMs(line.start_ms)}→{formatMs(line.end_ms)}
                      </button>
                      <label className="editor-lrc-ms">
                        <span>с</span>
                        <input
                          type="number"
                          step="10"
                          min={0}
                          value={line.start_ms}
                          title="Начало (мс)"
                          onFocus={() => setSelected(index)}
                          onChange={(e) => setLineTiming(index, "start_ms", Number(e.target.value || 0))}
                        />
                      </label>
                      <label className="editor-lrc-ms">
                        <span>по</span>
                        <input
                          type="number"
                          step="10"
                          min={0}
                          value={line.end_ms}
                          title="Конец (мс)"
                          onFocus={() => setSelected(index)}
                          onChange={(e) => setLineTiming(index, "end_ms", Number(e.target.value || 0))}
                        />
                      </label>
                    </div>

                    <div className="editor-lrc-line-btns">
                      <button
                        type="button"
                        className="editor-chip-btn"
                        title="Сдвинуть строку на 10 мс назад ([)"
                        onClick={() => nudgeLine(index, -10)}
                      >
                        −10
                      </button>
                      <button
                        type="button"
                        className="editor-chip-btn"
                        title="Сдвинуть строку на 10 мс вперёд (])"
                        onClick={() => nudgeLine(index, 10)}
                      >
                        +10
                      </button>
                      <button
                        type="button"
                        className="editor-chip-btn"
                        title="Вставить строку ниже"
                        onClick={() => insertLine(index)}
                      >
                        +
                      </button>
                    </div>
                  </div>
                  <input
                    type="text"
                    className="editor-lrc-input"
                    value={line.text}
                    aria-label={`Текст строки ${index + 1}`}
                    onFocus={() => setSelected(index)}
                    onChange={(event) => editLineText(index, event.target.value)}
                  />
                  {(lineFlags.length > 0 || line.confidence < 0.5) && (
                    <div className="editor-lrc-line-flags">
                      {line.confidence < 0.5 && <span>confidence {line.confidence.toFixed(2)}</span>}
                      {lineFlags.map((flag) => (
                        <span key={flag}>{flag}</span>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
            <button
              type="button"
              className="editor-chip-btn editor-lrc-add"
              onClick={() =>
                updateDoc((current) => {
                  const last = current.lines[current.lines.length - 1];
                  const start = last ? last.end_ms + 200 : 0;
                  const nextIndex = current.lines.length;
                  return {
                    ...current,
                    lines: [
                      ...current.lines,
                      {
                        index: nextIndex,
                        start_ms: start,
                        end_ms: start + 3000,
                        text: "Новая строка",
                        raw_text: "Новая строка",
                        confidence: 1,
                        flags: [],
                        words: [],
                      },
                    ],
                  };
                }, { delayMs: 0 })
              }
            >
              + Строка
            </button>
          </div>

          {issues.length > 0 && (
            <div className="editor-lrc-issues" role="status">
              {issues.map((issue) => (
                <div key={`${issue.code}-${issue.line}-${issue.message}`}>
                  <strong>Строка {issue.line + 1}:</strong> {issue.message}
                </div>
              ))}
            </div>
          )}

          {flags && (
            <div className="editor-lrc-flags">
              <span>fast: {flags.too_fast_lines.length}</span>
              <span>long: {flags.too_long_lines.length}</span>
              <span>low: {flags.low_confidence_lines.length}</span>
              <span>approx: {flags.approximate_lines.length}</span>
            </div>
          )}

          <div className="editor-lrc-footer">
            <button
              type="button"
              className="editor-chip-btn"
              disabled={validating || saving}
              onClick={() => void handleValidate()}
            >
              {validating ? "Проверяем…" : "Проверить"}
            </button>
            <div className="editor-lrc-export">
              <select
                className="editor-lrc-select"
                value={exportFormat}
                aria-label="Формат экспорта"
                onChange={(event) => setExportFormat(event.target.value as "lrc" | "srt" | "ass")}
              >
                <option value="lrc">.lrc</option>
                <option value="srt">.srt</option>
                <option value="ass">.ass</option>
              </select>
              {exportFormat === "lrc" && (
                <label className="editor-lrc-check">
                  <input
                    type="checkbox"
                    checked={enhanced}
                    onChange={(event) => setEnhanced(event.target.checked)}
                  />
                  enhanced
                </label>
              )}
              <button
                type="button"
                className="editor-chip-btn"
                disabled={exporting || saving}
                onClick={() => void handleExport()}
              >
                {exporting ? "…" : "Экспорт"}
              </button>
            </div>
          </div>
          {lrc && <div className="editor-lrc-path">Файл: lyrics/{trackId}/lyrics.lrc</div>}
        </>
      )}
    </div>
  );
}
