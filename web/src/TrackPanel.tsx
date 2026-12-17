import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from "react";
import {
  ApiError,
  JOB_TERMINAL_STATUSES,
  KEY_NOTES,
  TRACK_GENRES,
  TRACK_MOODS,
  analyzeTrack,
  assetStreamUrl,
  cancelJob,
  createTrack,
  deleteAsset,
  formatBytes,
  formatDuration,
  getTrack,
  listAssets,
  listTracks,
  updateTrack,
  uploadAsset,
  watchJob,
  type AssetItem,
  type JobInfo,
  type ProjectManifest,
  type TrackAnalysis,
  type TrackDetail,
  type TrackItem,
} from "./api";

type TrackPanelProps = {
  projectId: string;
  manifest: ProjectManifest;
  onManifest: (manifest: ProjectManifest) => void;
  onChanged: () => void;
};

const STAGE_LABELS: Record<string, string> = {
  queued: "В очереди",
  starting: "Запуск",
  preparing: "Подготовка",
  decoding: "Декодирование аудио",
  features: "Извлечение признаков",
  beats: "Поиск долей и BPM",
  key: "Определение тональности",
  sections: "Поиск секций",
  vocals: "Анализ вокала",
  classify: "Жанр и настроение",
  finalizing: "Сохранение",
  saving: "Сохранение",
  done: "Готово",
  failed: "Ошибка",
  cancelled: "Отменено",
};

const SECTION_COLORS: Record<string, string> = {
  intro: "#5fe3d0",
  verse: "#7aa2ff",
  chorus: "#c8f560",
  drop: "#ffbf5a",
  bridge: "#d29bff",
  outro: "#9aa7b5",
  full: "#7aa2ff",
};

function sectionColor(label: string): string {
  return SECTION_COLORS[label] ?? "#9aa7b5";
}

function errText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Неизвестная ошибка";
}

function jobStateText(job: JobInfo): string {
  if (job.status === "queued") return "В очереди";
  if (job.status === "running") {
    if (job.cancel_requested) return `${STAGE_LABELS[job.stage] ?? job.stage} · отменяем…`;
    return STAGE_LABELS[job.stage] ?? job.stage;
  }
  return STAGE_LABELS[job.status] ?? job.status;
}

// ---------------------------------------------------------------------- Energy + sections chart
function AnalysisChart({ analysis }: { analysis: TrackAnalysis }) {
  const W = 640;
  const H = 152;
  const pad = 10;
  const chartTop = 10;
  const chartBottom = 94;
  const plotW = W - pad * 2;
  const plotH = chartBottom - chartTop;
  const duration = Math.max(0.001, analysis.duration_sec);
  const xOf = (t: number) => pad + Math.min(1, Math.max(0, t / duration)) * plotW;
  const yOf = (v: number) => chartBottom - Math.min(1, Math.max(0, v)) * plotH;
  const curve = analysis.energy?.curve ?? [];
  const points = curve
    .map((point) => `${xOf(point.t).toFixed(1)},${yOf(point.v).toFixed(1)}`)
    .join(" ");
  const beatStride = Math.max(1, Math.ceil(analysis.beat_times.length / 180));
  const beats = analysis.beat_times.filter((_, index) => index % beatStride === 0);
  const downbeatStride = Math.max(1, Math.ceil(analysis.downbeats.length / 90));
  const downbeats = analysis.downbeats.filter((_, index) => index % downbeatStride === 0);

  return (
    <svg
      className="analysis-chart"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="График энергии и секций трека"
    >
      {analysis.sections.map((section, index) => {
        const x = xOf(section.start);
        const width = Math.max(1, xOf(section.end) - x);
        const color = sectionColor(section.label);
        return (
          <g key={`${section.start}-${index}`}>
            <rect x={x} y={chartTop} width={width} height={plotH} fill={color} opacity={0.15} />
            <rect
              x={x}
              y={chartTop}
              width={width}
              height={plotH}
              fill="none"
              stroke={color}
              strokeOpacity={0.38}
              strokeWidth={1}
            />
            {width > 42 && (
              <text
                x={x + width / 2}
                y={chartTop + 14}
                textAnchor="middle"
                fill={color}
                fontSize={10}
                fontWeight={700}
              >
                {section.label}
              </text>
            )}
          </g>
        );
      })}

      <line x1={pad} x2={pad + plotW} y1={chartBottom} y2={chartBottom} stroke="rgba(255,255,255,0.16)" />
      <line
        x1={pad}
        x2={pad + plotW}
        y1={chartTop + plotH / 2}
        y2={chartTop + plotH / 2}
        stroke="rgba(255,255,255,0.07)"
        strokeDasharray="3 4"
      />

      {beats.map((beat) => {
        const x = xOf(beat);
        return (
          <line
            key={`b-${beat.toFixed(3)}`}
            x1={x}
            x2={x}
            y1={chartBottom + 6}
            y2={chartBottom + 15}
            stroke="rgba(255,255,255,0.24)"
            strokeWidth={1}
          />
        );
      })}
      {downbeats.map((beat) => {
        const x = xOf(beat);
        return (
          <line
            key={`d-${beat.toFixed(3)}`}
            x1={x}
            x2={x}
            y1={chartBottom + 3}
            y2={chartBottom + 21}
            stroke="#5fe3d0"
            strokeWidth={1.6}
          />
        );
      })}

      {points && (
        <polyline
          points={points}
          fill="none"
          stroke="#c8f560"
          strokeWidth={2}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      )}

      <text x={pad} y={H - 8} fill="#8e9aa8" fontSize={10}>
        {formatDuration(0)}
      </text>
      <text x={pad + plotW / 2} y={H - 8} textAnchor="middle" fill="#8e9aa8" fontSize={10}>
        {formatDuration(duration / 2)}
      </text>
      <text x={pad + plotW} y={H - 8} textAnchor="end" fill="#8e9aa8" fontSize={10}>
        {formatDuration(duration)}
      </text>
    </svg>
  );
}

// ---------------------------------------------------------------------- Track panel
export function TrackPanel({ projectId, manifest, onManifest, onChanged }: TrackPanelProps) {
  const [assets, setAssets] = useState<AssetItem[]>([]);
  const [tracks, setTracks] = useState<TrackItem[]>([]);
  const [activeTrackId, setActiveTrackId] = useState<string | null>(null);
  const [selectedTrackId, setSelectedTrackId] = useState<string | null>(null);
  const [detail, setDetail] = useState<TrackDetail | null>(null);
  const [job, setJob] = useState<JobInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "error" | "info"; text: string } | null>(null);
  const [uploading, setUploading] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const [editBpm, setEditBpm] = useState("");
  const [editKeyNote, setEditKeyNote] = useState("");
  const [editKeyMode, setEditKeyMode] = useState("");
  const [editGenre, setEditGenre] = useState("");
  const [editMood, setEditMood] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  const selectedRef = useRef<string | null>(null);
  const finishedJobRef = useRef<string | null>(null);
  const onChangedRef = useRef(onChanged);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    onChangedRef.current = onChanged;
  }, [onChanged]);

  const reload = useCallback(
    async (preferTrackId?: string | null) => {
      try {
        const [assetList, trackData] = await Promise.all([
          listAssets(projectId),
          listTracks(projectId),
        ]);
        setAssets(assetList);
        setTracks(trackData.tracks);
        setActiveTrackId(trackData.active_track_id);
        const preferred = preferTrackId ?? selectedRef.current;
        const preferredExists =
          preferred !== null && trackData.tracks.some((item) => item.id === preferred);
        const nextId = preferredExists
          ? preferred
          : trackData.active_track_id ?? trackData.tracks[0]?.id ?? null;
        selectedRef.current = nextId;
        setSelectedTrackId(nextId);
        if (nextId) {
          const response = await getTrack(nextId);
          setDetail(response.track);
          setJob(response.track.active_job ?? null);
        } else {
          setDetail(null);
          setJob(null);
        }
      } catch (err) {
        setError(errText(err));
      }
    },
    [projectId],
  );

  useEffect(() => {
    selectedRef.current = null;
    finishedJobRef.current = null;
    setDetail(null);
    setJob(null);
    setSelectedTrackId(null);
    setAssets([]);
    setTracks([]);
    setActiveTrackId(null);
    setError(null);
    setNotice(null);
    setEditError(null);
    setLoading(true);
    void reload(null).finally(() => setLoading(false));
  }, [projectId, reload]);

  // SSE subscription for the active job; stops automatically on terminal events.
  const watchId = job && !JOB_TERMINAL_STATUSES.has(job.status) ? job.id : null;
  useEffect(() => {
    if (!watchId) return;
    return watchJob(
      watchId,
      (next) => setJob(next),
      (err) => setError(errText(err)),
    );
  }, [watchId]);

  const refreshAfterJob = useCallback(
    async (finished: JobInfo) => {
      if (finished.status === "done") {
        setNotice({ kind: "ok", text: "Анализ завершён и сохранён в track_analysis.json." });
      } else if (finished.status === "failed") {
        setNotice({
          kind: "error",
          text: `Ошибка анализа: ${finished.error ?? "неизвестная ошибка"}`,
        });
      } else {
        setNotice({ kind: "info", text: "Анализ отменён." });
      }
      await reload(selectedRef.current);
      onChangedRef.current();
    },
    [reload],
  );

  useEffect(() => {
    if (!job || !JOB_TERMINAL_STATUSES.has(job.status)) return;
    if (finishedJobRef.current === job.id) return;
    finishedJobRef.current = job.id;
    void refreshAfterJob(job);
  }, [job, refreshAfterJob]);

  useEffect(() => {
    if (!detail) return;
    setEditBpm(detail.bpm !== null ? String(detail.bpm) : "");
    setEditKeyNote(detail.key_note ?? "");
    setEditKeyMode(detail.key_mode ?? "");
    setEditGenre(detail.genre ?? "");
    setEditMood(detail.mood ?? "");
    setEditError(null);
  }, [detail]);

  const jobActive = job !== null && !JOB_TERMINAL_STATUSES.has(job.status);

  const selectTrack = async (trackId: string) => {
    if (trackId === selectedTrackId) return;
    selectedRef.current = trackId;
    setSelectedTrackId(trackId);
    setError(null);
    setNotice(null);
    setJob(null);
    try {
      const response = await getTrack(trackId);
      setDetail(response.track);
      setJob(response.track.active_job ?? null);
    } catch (err) {
      setError(errText(err));
    }
  };

  const handleUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] ?? null;
    event.target.value = "";
    if (!file || uploading) return;
    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      const result = await uploadAsset(projectId, file);
      onManifest(result.manifest);
      const existingTrack = tracks.find((item) => item.asset_id === result.asset.id);
      let targetId: string | null = existingTrack?.id ?? null;
      if (!existingTrack && result.asset.kind === "audio") {
        const created = await createTrack(projectId, { asset_id: result.asset.id });
        onManifest(created.manifest);
        targetId = created.track.id;
        setNotice({
          kind: "ok",
          text: `Аудио «${result.asset.original_name}» загружено, трек создан.`,
        });
      } else {
        setNotice({
          kind: "ok",
          text: result.deduped
            ? `Файл «${result.asset.original_name}» уже был в проекте — использована существующая копия.`
            : `Файл «${result.asset.original_name}» загружен.`,
        });
      }
      await reload(targetId);
      onChangedRef.current();
    } catch (err) {
      setError(errText(err));
    } finally {
      setUploading(false);
    }
  };

  const handleCreateTrack = async (asset: AssetItem) => {
    if (busyAction) return;
    setBusyAction(`create:${asset.id}`);
    setError(null);
    try {
      const created = await createTrack(projectId, { asset_id: asset.id });
      onManifest(created.manifest);
      setNotice({ kind: "ok", text: `Трек «${created.track.title}» создан.` });
      await reload(created.track.id);
      onChangedRef.current();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteAsset = async (asset: AssetItem) => {
    if (busyAction) return;
    const linked = tracks.some((item) => item.asset_id === asset.id);
    const question = linked
      ? `Удалить файл «${asset.original_name}» из проекта? Связанный трек и сохранённый анализ также будут удалены.`
      : `Удалить файл «${asset.original_name}» из проекта?`;
    if (!window.confirm(question)) return;
    setBusyAction(`delete:${asset.id}`);
    setError(null);
    try {
      await deleteAsset(asset.id);
      setNotice({ kind: "info", text: `Файл «${asset.original_name}» удалён.` });
      await reload(selectedRef.current);
      onChangedRef.current();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusyAction(null);
    }
  };

  const handleAnalyze = async () => {
    if (!detail || jobActive || busyAction) return;
    setBusyAction("analyze");
    setError(null);
    setNotice(null);
    try {
      const response = await analyzeTrack(detail.id, {});
      finishedJobRef.current = null;
      setJob(response.job);
      setTracks((prev) =>
        prev.map((item) =>
          item.id === detail.id
            ? {
                ...item,
                active_job: JOB_TERMINAL_STATUSES.has(response.job.status) ? null : response.job,
              }
            : item,
        ),
      );
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusyAction(null);
    }
  };

  const handleCancelJob = async () => {
    if (!job) return;
    try {
      const updated = await cancelJob(job.id);
      setJob(updated);
    } catch (err) {
      setError(errText(err));
    }
  };

  const submitEdit = async (event: FormEvent) => {
    event.preventDefault();
    if (!detail || savingEdit) return;
    const bpmValue = Number(editBpm.trim().replace(",", "."));
    if (!editBpm.trim() || !Number.isFinite(bpmValue) || bpmValue < 20 || bpmValue > 400) {
      setEditError("Укажите BPM в диапазоне 20–400.");
      return;
    }
    const keyCleared = editKeyNote === "" || editKeyMode === "";
    setSavingEdit(true);
    setEditError(null);
    try {
      const result = await updateTrack(detail.id, {
        bpm: bpmValue,
        key_note: keyCleared ? null : editKeyNote,
        key_mode: keyCleared ? null : (editKeyMode as "major" | "minor"),
        genre: editGenre.trim() ? editGenre.trim() : null,
        mood: editMood.trim() ? editMood.trim() : null,
      });
      setDetail(result.track);
      onManifest(result.manifest);
      setNotice({ kind: "ok", text: "Параметры трека сохранены." });
      await reload(detail.id);
      onChangedRef.current();
    } catch (err) {
      setEditError(errText(err));
    } finally {
      setSavingEdit(false);
    }
  };

  const manifestAnalysis = manifest.analysis ?? null;
  const analysis = detail?.analysis ?? null;
  const genreInfo = analysis?.genre ?? null;
  const moodInfo = analysis?.mood ?? null;
  const lowConfidence =
    (genreInfo !== null && genreInfo.confidence < 0.5) ||
    (moodInfo !== null && moodInfo.confidence < 0.5);
  const keyText =
    detail && detail.key_note && detail.key_mode ? `${detail.key_note} ${detail.key_mode}` : "—";

  return (
    <section className="track-panel" aria-label="Трек и анализ">
      <div className="track-panel-head">
        <div>
          <h3 className="subhead track-panel-title">Трек и анализ</h3>
          <p className="modal-hint">
            Загрузите аудио (WAV обрабатывается офлайн без FFmpeg; MP3/FLAC/M4A требуют FFmpeg в
            PATH). Анализ выполняется в фоне, прогресс приходит через SSE.
          </p>
        </div>
        <div>
          <input
            ref={fileInputRef}
            type="file"
            className="sr-only"
            accept=".wav,.mp3,.flac,.m4a,.aac,.ogg,audio/*"
            onChange={(event) => void handleUpload(event)}
            disabled={uploading}
          />
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
          >
            {uploading ? "Загружаем…" : "Загрузить аудио"}
          </button>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && (
        <div className={`alert alert-${notice.kind} alert-dismissible`}>
          <span>{notice.text}</span>
          <button className="alert-close" onClick={() => setNotice(null)} aria-label="Скрыть">
            ✕
          </button>
        </div>
      )}

      {loading ? (
        <div className="empty">Загружаем треки и файлы…</div>
      ) : (
        <>
          {tracks.length > 1 && (
            <div className="track-tabs" role="tablist" aria-label="Треки проекта">
              {tracks.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={item.id === selectedTrackId}
                  className={`track-tab ${item.id === selectedTrackId ? "track-tab-active" : ""}`}
                  onClick={() => void selectTrack(item.id)}
                >
                  {item.title || "Без названия"}
                  {item.id === activeTrackId && <span className="track-tab-dot" title="Активный трек" />}
                </button>
              ))}
            </div>
          )}

          {!detail ? (
            <div className="empty-state track-empty">
              <div className="empty-icon">♫</div>
              <div className="empty-title">Трека пока нет</div>
              <div className="empty-text">
                Загрузите аудиофайл — студия создаст карточку трека, определит BPM и доли, тональность,
                энергию и секции, жанр и настроение.
              </div>
            </div>
          ) : (
            <div className="track-card">
              <div className="track-card-head">
                <div className="track-card-title-wrap">
                  <div className="track-title">
                    {detail.title || "Без названия"}
                    {detail.id === activeTrackId && <span className="badge badge-synced">активный</span>}
                    {detail.artist && <span className="track-artist">{detail.artist}</span>}
                  </div>
                  <div className="track-subline">
                    {detail.category ? `категория: ${detail.category} · ` : ""}
                    {formatDuration(detail.duration_sec)}
                    {detail.analysis_revision > 0 ? ` · ревизия анализа ${detail.analysis_revision}` : ""}
                    {detail.analysis_version ? ` · ${detail.analysis_version}` : ""}
                  </div>
                </div>
                <div className="track-card-actions">
                  <button
                    type="button"
                    className={`btn ${analysis ? "btn-ghost" : "btn-primary"} btn-sm`}
                    onClick={() => void handleAnalyze()}
                    disabled={jobActive || busyAction !== null}
                  >
                    {busyAction === "analyze" && !job
                      ? "Запускаем…"
                      : jobActive
                        ? "Анализируем…"
                        : analysis
                          ? "Переанализировать"
                          : "Анализировать трек"}
                  </button>
                  {jobActive && job && (
                    <button
                      type="button"
                      className="btn btn-danger-ghost btn-sm track-cancel-btn"
                      onClick={() => void handleCancelJob()}
                      disabled={job.cancel_requested}
                    >
                      {job.cancel_requested ? "Отмена…" : "Отменить"}
                    </button>
                  )}
                </div>
              </div>

              {job && jobActive && (
                <div className="job-progress" aria-live="polite">
                  <div className="job-progress-head">
                    <span className="job-stage">{jobStateText(job)}</span>
                    <span className="job-percent">{Math.round(job.progress * 100)}%</span>
                  </div>
                  <div className="bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(job.progress * 100)}>
                    <div className="bar-fill" style={{ width: `${Math.max(2, job.progress * 100).toFixed(1)}%` }} />
                  </div>
                </div>
              )}

              <div className="track-stats">
                <div className="stat">
                  <div className="stat-label">BPM</div>
                  <div className="stat-value">
                    {detail.bpm !== null ? detail.bpm.toFixed(1) : "—"}
                  </div>
                  <div className="stat-sub">
                    {analysis ? `долей: ${analysis.beat_times.length}` : "нет анализа"}
                  </div>
                </div>
                <div className="stat">
                  <div className="stat-label">Тональность</div>
                  <div className="stat-value stat-value-sm">{keyText}</div>
                  <div className="stat-sub">
                    {analysis?.key
                      ? `уверенность ${Math.round(analysis.key.confidence * 100)}%`
                      : "нет данных"}
                  </div>
                </div>
                <div className="stat">
                  <div className="stat-label">Жанр</div>
                  <div className="stat-value stat-value-sm">
                    {genreInfo
                      ? `${genreInfo.label} · ${Math.round(genreInfo.confidence * 100)}%`
                      : detail.genre ?? "—"}
                  </div>
                  <div className="stat-sub" title={
                    genreInfo && genreInfo.alternatives.length > 0
                      ? genreInfo.alternatives.map(([name, prob]) => `${name} ${Math.round(prob * 100)}%`).join(", ")
                      : undefined
                  }>
                    {genreInfo && genreInfo.alternatives.length > 0
                      ? `альтернативы: ${genreInfo.alternatives
                          .slice(0, 2)
                          .map(([name, prob]) => `${name} ${Math.round(prob * 100)}%`)
                          .join(", ")}`
                      : "оценка эвристики"}
                  </div>
                </div>
                <div className="stat">
                  <div className="stat-label">Настроение</div>
                  <div className="stat-value stat-value-sm">
                    {moodInfo
                      ? `${moodInfo.label} · ${Math.round(moodInfo.confidence * 100)}%`
                      : detail.mood ?? "—"}
                  </div>
                  <div className="stat-sub">
                    {moodInfo && moodInfo.tags.length > 0
                      ? `теги: ${moodInfo.tags.join(", ")}`
                      : "оценка эвристики"}
                  </div>
                </div>
                <div className="stat">
                  <div className="stat-label">Вокал</div>
                  <div className="stat-value stat-value-sm">
                    {analysis?.vocal
                      ? analysis.vocal.present
                        ? `обнаружен · ${Math.round(analysis.vocal.density * 100)}%`
                        : `не обнаружен · ${Math.round(analysis.vocal.density * 100)}%`
                      : "—"}
                  </div>
                  <div className="stat-sub">эвристика по спектру</div>
                </div>
                <div className="stat">
                  <div className="stat-label">Модель анализа</div>
                  <div className="stat-value stat-value-sm">{analysis?.models.genre ?? "—"}</div>
                  <div className="stat-sub">
                    {analysis
                      ? `секций: ${analysis.sections.length} · сильных долей: ${analysis.downbeats.length}`
                      : "запустите анализ"}
                  </div>
                </div>
              </div>

              {lowConfidence && (
                <div className="alert alert-warn">
                  <span>
                    Уверенность классификатора ниже 50% (эвристическая оценка без обученной модели).
                    Проверьте жанр и настроение и при необходимости исправьте вручную.
                  </span>
                </div>
              )}

              {analysis ? (
                <>
                  <div className="analysis-head">
                    <h3 className="subhead">Энергия и секции</h3>
                    <span className="panel-meta">
                      средняя энергия {Math.round((analysis.energy?.mean ?? 0) * 100)}% · пик{" "}
                      {Math.round((analysis.energy?.peak ?? 0) * 100)}%
                    </span>
                  </div>
                  <AnalysisChart analysis={analysis} />
                  <div className="section-legend">
                    {analysis.sections.map((section, index) => (
                      <span key={`${section.start}-${index}`} className="section-legend-item">
                        <i style={{ background: sectionColor(section.label) }} />
                        {section.label} · {formatDuration(section.start)}–{formatDuration(section.end)}
                      </span>
                    ))}
                  </div>
                  {manifestAnalysis && (
                    <div className="analysis-meta">
                      <span>
                        <code>{manifestAnalysis.path}</code> · v{manifestAnalysis.version}
                        {manifestAnalysis.analysis_version
                          ? ` · ${manifestAnalysis.analysis_version}`
                          : ""}
                      </span>
                      <span>
                        модели: beat {analysis.models.beat ?? "—"} · key {analysis.models.key ?? "—"} ·
                        section {analysis.models.section ?? "—"} · genre {analysis.models.genre ?? "—"}
                      </span>
                    </div>
                  )}
                </>
              ) : (
                <div className="empty track-no-analysis">
                  Анализ ещё не выполнен. Нажмите «Анализировать трек» — BPM, доли, тональность,
                  энергия, секции, жанр, настроение и наличие вокала появятся здесь.
                </div>
              )}

              <audio
                className="track-audio"
                controls
                preload="none"
                src={assetStreamUrl(detail.asset_id)}
              />

              <form className="track-edit-form" onSubmit={(event) => void submitEdit(event)}>
                <h3 className="subhead">Ручная правка параметров</h3>
                <div className="field-row">
                  <label className="field">
                    <span>BPM</span>
                    <input
                      type="number"
                      inputMode="decimal"
                      step="0.01"
                      min="20"
                      max="400"
                      value={editBpm}
                      onChange={(event) => setEditBpm(event.target.value)}
                      placeholder="120"
                    />
                  </label>
                  <label className="field">
                    <span>Нота</span>
                    <select value={editKeyNote} onChange={(event) => setEditKeyNote(event.target.value)}>
                      <option value="">—</option>
                      {KEY_NOTES.map((note) => (
                        <option key={note} value={note}>
                          {note}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    <span>Лад</span>
                    <select value={editKeyMode} onChange={(event) => setEditKeyMode(event.target.value)}>
                      <option value="">—</option>
                      <option value="major">major</option>
                      <option value="minor">minor</option>
                    </select>
                  </label>
                </div>
                <div className="field-row">
                  <label className="field field-grow">
                    <span>Жанр</span>
                    <input
                      list="track-genre-options"
                      value={editGenre}
                      onChange={(event) => setEditGenre(event.target.value)}
                      placeholder="trap, drill, pop…"
                      maxLength={64}
                    />
                  </label>
                  <label className="field field-grow">
                    <span>Настроение</span>
                    <input
                      list="track-mood-options"
                      value={editMood}
                      onChange={(event) => setEditMood(event.target.value)}
                      placeholder="dark, energetic…"
                      maxLength={64}
                    />
                  </label>
                </div>
                <datalist id="track-genre-options">
                  {TRACK_GENRES.map((genre) => (
                    <option key={genre} value={genre} />
                  ))}
                </datalist>
                <datalist id="track-mood-options">
                  {TRACK_MOODS.map((mood) => (
                    <option key={mood} value={mood} />
                  ))}
                </datalist>
                {editError && <div className="alert alert-error">{editError}</div>}
                <div className="track-edit-actions">
                  <button
                    type="submit"
                    className="btn btn-ghost btn-sm"
                    disabled={savingEdit || jobActive}
                  >
                    {savingEdit ? "Сохраняем…" : "Сохранить параметры"}
                  </button>
                  <span className="modal-hint">
                    Правки сохраняются в БД и <code>track_analysis.json</code>; повторный анализ
                    перезапишет ручные изменения.
                  </span>
                </div>
              </form>
            </div>
          )}

          <div className="asset-section">
            <h3 className="subhead">Файлы проекта</h3>
            {assets.length === 0 ? (
              <div className="empty">Файлов пока нет — загрузите аудиофайл.</div>
            ) : (
              <ul className="asset-list">
                {assets.map((asset) => {
                  const linkedTrack = tracks.find((item) => item.asset_id === asset.id);
                  return (
                    <li key={asset.id} className="asset-row">
                      <span className="badge badge-muted">{asset.kind}</span>
                      <div className="asset-main">
                        <div className="asset-name" title={asset.path}>
                          {asset.original_name}
                        </div>
                        <div className="asset-sub">
                          {formatBytes(asset.size_bytes)}
                          {asset.duration_sec !== null ? ` · ${formatDuration(asset.duration_sec)}` : ""}
                          {` · ${asset.role}`}
                          {linkedTrack ? ` · трек «${linkedTrack.title}»` : ""}
                          {asset.kind === "audio" && asset.meta?.source !== "ffprobe" && asset.meta?.source !== "builtin"
                            ? " · метаданные без ffprobe"
                            : ""}
                        </div>
                      </div>
                      <div className="asset-actions">
                        {asset.kind === "audio" && !linkedTrack && (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => void handleCreateTrack(asset)}
                            disabled={busyAction !== null}
                          >
                            {busyAction === `create:${asset.id}` ? "Создаём…" : "Создать трек"}
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-danger-ghost btn-sm"
                          onClick={() => void handleDeleteAsset(asset)}
                          disabled={busyAction !== null || jobActive}
                        >
                          {busyAction === `delete:${asset.id}` ? "Удаляем…" : "Удалить"}
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  );
}
