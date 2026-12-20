import { useEffect, useMemo, useState } from "react";
import { transcribeTrackLyrics } from "./editor/lyricsApi";
import {
  ApiError,
  analyzeTrack,
  createTrack,
  generateLyricsDraft,
  getJob,
  getRenderReport,
  listTracks,
  planFootage,
  renderFileUrl,
  startRender,
  updateProject,
  uploadAsset,
  type JobInfo,
  type TrackItem,
} from "./api";

type StyleOption = { id: string; name: string };

type StepState = "idle" | "running" | "done" | "error";

type Step = {
  id: string;
  label: string;
  state: StepState;
  detail?: string;
};

const PREVIEW_SECONDS = 20;

function errText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Неизвестная ошибка";
}

async function waitJob(jobId: string, onProgress?: (job: JobInfo) => void): Promise<JobInfo> {
  for (;;) {
    const job = await getJob(jobId);
    onProgress?.(job);
    if (job.status === "done") return job;
    if (job.status === "failed" || job.status === "canceled") {
      const msg = typeof job.error === "string" && job.error ? job.error : `Задача ${job.status}`;
      throw new Error(msg);
    }
    await new Promise((r) => setTimeout(r, 1200));
  }
}

function setStep(steps: Step[], id: string, patch: Partial<Step>): Step[] {
  return steps.map((s) => (s.id === id ? { ...s, ...patch } : s));
}

export function QuickCreatePanel({
  projectId,
  onOpenEditor,
}: {
  projectId: string;
  onOpenEditor?: (trackId: string) => void;
}) {
  const [tracks, setTracks] = useState<TrackItem[]>([]);
  const [trackId, setTrackId] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [loadingTracks, setLoadingTracks] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [steps, setSteps] = useState<Step[]>([]);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [messageKind, setMessageKind] = useState<"ok" | "error">("ok");
  const [startMode, setStartMode] = useState<"start" | "chorus">("start");
  const [backgroundMode, setBackgroundMode] = useState<"auto" | "mood" | "footage">("mood");
  const [styles, setStyles] = useState<StyleOption[]>([]);
  const [styleId, setStyleId] = useState<string>("clean");

  const refreshTracks = async () => {
    setLoadingTracks(true);
    try {
      const res = await listTracks(projectId);
      const items = res.tracks ?? [];
      setTracks(items);
      if (!trackId && items.length > 0) setTrackId(items[0].id);
    } catch {
      // ignore; TrackPanel shows details
    } finally {
      setLoadingTracks(false);
    }
  };

  useEffect(() => {
    void refreshTracks();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/styles");
        if (!res.ok) return;
        const body = (await res.json()) as { items?: Array<{ id: string; name: string }> };
        const items = (body.items ?? []).map((x) => ({ id: x.id, name: x.name }));
        if (items.length > 0) {
          setStyles(items);
          setStyleId((cur) => (items.some((i) => i.id === cur) ? cur : items[0].id));
        }
      } catch {
        // ignore
      }
    })();
  }, []);

  useEffect(() => {
    if (!trackId && tracks.length > 0) setTrackId(tracks[0].id);
  }, [tracks, trackId]);

  const selected = useMemo(() => tracks.find((t) => t.id === trackId) ?? null, [tracks, trackId]);

  const handleUpload = async (file: File | null) => {
    if (!file || uploading || busy) return;
    setUploading(true);
    setMessage(null);
    try {
      const result = await uploadAsset(projectId, file);
      if (result.asset.kind !== "audio") {
        setMessageKind("error");
        setMessage("Загружен файл, но это не аудио. Выберите аудиофайл для быстрого ролика.");
        await refreshTracks();
        return;
      }
      const existing = tracks.find((t) => t.asset_id === result.asset.id);
      let targetId = existing?.id ?? null;
      if (!existing) {
        const created = await createTrack(projectId, { asset_id: result.asset.id });
        targetId = created.track.id;
      }
      await refreshTracks();
      if (targetId) setTrackId(targetId);
      setMessageKind("ok");
      setMessage(`Трек загружен: ${result.asset.original_name}. Можно нажать «Сгенерировать превью».`);
    } catch (err) {
      setMessageKind("error");
      setMessage(errText(err));
    } finally {
      setUploading(false);
    }
  };

  const runFull = async () => {
    if (!selected || busy) return;
    setBusy(true);
    setMessage(null);
    setMessageKind("ok");
    setVideoUrl(null);
    const initial: Step[] = [
      { id: "analyze", label: "Анализ трека", state: "idle" },
      { id: "lyrics", label: "Субтитры/тайминг", state: "idle" },
      { id: "plan", label: "Подбор фона и монтаж", state: "idle" },
      { id: "render", label: "Рендер полного ролика", state: "idle" },
    ];
    setSteps(initial);
    try {
      if (backgroundMode !== "footage") {
        try {
          const diag = await (await fetch("/api/diagnostics")).json() as { checks?: Array<{ id: string; status: string }> };
          const ff = (diag.checks ?? []).find((c) => c.id === "ffmpeg" || c.id === "ffmpeg_path" || c.id === "media.ffmpeg");
          if (ff && ff.status !== "ok") {
            throw new Error("FFmpeg недоступен (нужен для рендера/mood-фона). Откройте Диагностику и установите FFmpeg.");
          }
        } catch (e) {
          if (e instanceof Error && e.message.includes("FFmpeg недоступен")) throw e;
        }
      }
      try { await updateProject(projectId, { settings: { default_style_id: styleId } as any }); } catch { /* non-fatal */ }
      let next = initial;
      const needsAnalysis = !selected.bpm || !selected.duration_sec;
      if (needsAnalysis) {
        next = setStep(next, "analyze", { state: "running", detail: "Запускаем анализ..." });
        setSteps([...next]);
        const started = await analyzeTrack(selected.id, { activate: true });
        await waitJob(started.job.id, (j) => {
          setSteps((cur) => setStep(cur, "analyze", { state: "running", detail: j.stage || j.status }));
        });
        next = setStep(next, "analyze", { state: "done", detail: "Готово" });
        setSteps([...next]);
      } else {
        next = setStep(next, "analyze", { state: "done", detail: "Уже есть" });
        setSteps([...next]);
      }

      next = setStep(next, "lyrics", { state: "running", detail: "Распознаём/таймим текст..." });
      setSteps([...next]);
      try {
        try {
          const started = await transcribeTrackLyrics(selected.id, { durationLimitSec: PREVIEW_SECONDS });
          const jobId = (started as any).job_id || (started as any).job?.id;
          if (jobId) {
            await waitJob(jobId, (j) => { setSteps((cur) => setStep(cur, "lyrics", { state: "running", detail: j.stage || j.status })); });
          }
          next = setStep(next, "lyrics", { state: "done", detail: "Субтитры готовы (ASR)" });
        } catch {
          await generateLyricsDraft(selected.id);
          next = setStep(next, "lyrics", { state: "done", detail: "Черновик субтитров" });
        }
      }
      catch (err) { next = setStep(next, "lyrics", { state: "error", detail: `Пропуск: ${errText(err)}` }); }
      setSteps([...next]);next = setStep(next, "plan", { state: "running", detail: "Собираем план..." });
      setSteps([...next]);
      const planned = await planFootage(selected.id, { variant: 1, keep_locked: false, allow_fallback_background: backgroundMode !== "footage", background_mode: backgroundMode, start_mode: "start" });
      await waitJob(planned.job.id, (j) => { setSteps((cur) => setStep(cur, "plan", { state: "running", detail: j.stage || j.status })); });
      next = setStep(next, "plan", { state: "done", detail: "План готов" });
      setSteps([...next]);

      next = setStep(next, "render", { state: "running", detail: "Рендерим полный ролик..." });
      setSteps([...next]);
      const render = await startRender(selected.id, { variants: 1, qa_strict: false });
      const renderJob = await waitJob(render.job.id, (j) => {
        const pct = typeof j.progress === "number" ? ` ${Math.round(j.progress * 100)}%` : "";
        setSteps((cur) => setStep(cur, "render", { state: "running", detail: `${j.stage || j.status}${pct}` }));
      });
      next = setStep(next, "render", { state: "done", detail: "Готово" });
      setSteps([...next]);
      const report = await getRenderReport(renderJob.id, 1).catch(() => null);
      setVideoUrl(report?.video_url || renderFileUrl(renderJob.id, 1));
      setMessageKind("ok");
      setMessage("Полный ролик готов.");
    } catch (err) {
      const text = errText(err);
      setMessageKind("error");
      setMessage(text);
      setSteps((cur) => { const running = cur.find((s) => s.state === "running"); return running ? setStep(cur, running.id, { state: "error", detail: text }) : cur; });
    } finally {
      setBusy(false);
    }
  };

  const run = async () => {
    if (!selected || busy) return;
    setBusy(true);
    setMessage(null);
    setMessageKind("ok");
    setVideoUrl(null);
    const initial: Step[] = [
      { id: "analyze", label: "Анализ трека", state: "idle" },
      { id: "lyrics", label: "Субтитры/тайминг", state: "idle" },
      { id: "plan", label: "Подбор фона и монтаж", state: "idle" },
      { id: "render", label: "Рендер короткого превью", state: "idle" },
    ];
    setSteps(initial);

    try {
      if (backgroundMode !== "footage") {
        try {
          const diag = await (await fetch("/api/diagnostics")).json() as { checks?: Array<{ id: string; status: string }> };
          const ff = (diag.checks ?? []).find((c) => c.id === "ffmpeg" || c.id === "ffmpeg_path" || c.id === "media.ffmpeg");
          if (ff && ff.status !== "ok") {
            throw new Error("FFmpeg недоступен (нужен для рендера/mood-фона). Откройте Диагностику и установите FFmpeg.");
          }
        } catch (e) {
          if (e instanceof Error && e.message.includes("FFmpeg недоступен")) throw e;
          // diagnostics unavailable - continue, backend will report
        }
      }
      try { await updateProject(projectId, { settings: { default_style_id: styleId } as any }); } catch { /* non-fatal */ }
      // 1. Analyze (skip if already has bpm/duration)
      let next = initial;
      const needsAnalysis = !selected.bpm || !selected.duration_sec;
      if (needsAnalysis) {
        next = setStep(next, "analyze", { state: "running", detail: "Запускаем анализ..." });
        setSteps([...next]);
        const started = await analyzeTrack(selected.id, { activate: true });
        const job = await waitJob(started.job.id, (j) => {
          setSteps((cur) => setStep(cur, "analyze", { state: "running", detail: j.stage || j.status }));
        });
        next = setStep(next, "analyze", { state: "done", detail: "Готово" });
        setSteps([...next]);
        void job;
      } else {
        next = setStep(next, "analyze", { state: "done", detail: "Уже есть" });
        setSteps([...next]);
      }

      // 2. Lyrics draft
      next = setStep(next, "lyrics", { state: "running", detail: "Распознаём/таймим текст..." });
      setSteps([...next]);
      try {
        try {
          const started = await transcribeTrackLyrics(selected.id, {});
          const jobId = (started as any).job_id || (started as any).job?.id;
          if (jobId) {
            await waitJob(jobId, (j) => { setSteps((cur) => setStep(cur, "lyrics", { state: "running", detail: j.stage || j.status })); });
          }
          next = setStep(next, "lyrics", { state: "done", detail: "Субтитры готовы (ASR)" });
        } catch {
          await generateLyricsDraft(selected.id);
          next = setStep(next, "lyrics", { state: "done", detail: "Черновик субтитров" });
        }
      }
      catch (err) { next = setStep(next, "lyrics", { state: "error", detail: `Пропуск: ${errText(err)}` }); }
      setSteps([...next]);next = setStep(next, "plan", { state: "running", detail: "Собираем план..." });
      setSteps([...next]);
      const planned = await planFootage(selected.id, {
        variant: 1,
        keep_locked: false,
        duration_limit_sec: PREVIEW_SECONDS,
        start_mode: startMode,
        allow_fallback_background: backgroundMode !== "footage",
        background_mode: backgroundMode,
      });
      const planJob = await waitJob(planned.job.id, (j) => {
        setSteps((cur) => setStep(cur, "plan", { state: "running", detail: j.stage || j.status }));
      });
      next = setStep(next, "plan", { state: "done", detail: "План готов" });
      setSteps([...next]);
      void planJob;

      // 4. Render
      next = setStep(next, "render", { state: "running", detail: "Рендерим превью..." });
      setSteps([...next]);
      const render = await startRender(selected.id, { variants: 1, qa_strict: false });
      const renderJob = await waitJob(render.job.id, (j) => {
        const pct = typeof j.progress === "number" ? ` ${Math.round(j.progress * 100)}%` : "";
        setSteps((cur) => setStep(cur, "render", { state: "running", detail: `${j.stage || j.status}${pct}` }));
      });
      next = setStep(next, "render", { state: "done", detail: "Готово" });
      setSteps([...next]);

      const report = await getRenderReport(renderJob.id, 1).catch(() => null);
      if (report?.video_url) {
        setVideoUrl(report.video_url);
      } else {
        setVideoUrl(renderFileUrl(renderJob.id, 1));
      }
      setMessageKind("ok");
      setMessage("Превью готово. Можно открыть редактор и донастроить детали или собрать полный ролик.");
    } catch (err) {
      const text = errText(err);
      setMessageKind("error");
      setMessage(text);
      setSteps((cur) => {
        const running = cur.find((s) => s.state === "running");
        if (!running) return cur;
        return setStep(cur, running.id, { state: "error", detail: text });
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel quick-panel">
      <div className="panel-head">
        <h2>Быстрый ролик</h2>
        <span className="panel-meta">короткое превью {PREVIEW_SECONDS} сек</span>
      </div>
      <div className="quick-flow" aria-label="Шаги сборки">
        {["Трек", "Текст", "Фон", "Стиль", "Результат"].map((label, i) => (
          <span key={label} className={"quick-flow-step" + (videoUrl && i === 4 ? " is-done" : i === 0 ? " is-active" : "")}>
            <span className="quick-flow-num">{i + 1}</span>{label}
          </span>
        ))}
      </div>

      <div className="quick-upload-row">
        <label className={"btn btn-ghost btn-sm" + (uploading ? " disabled" : "")}>
          {uploading ? "Загружаем..." : "Загрузить трек"}
          <input
            type="file"
            accept="audio/*,.wav,.mp3,.m4a,.aac,.flac,.ogg"
            hidden
            disabled={uploading || busy}
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              e.target.value = "";
              void handleUpload(f);
            }}
          />
        </label>
        <span className="quick-upload-hint">или выберите уже загруженный трек ниже</span>
      </div>

      {tracks.length === 0 ? (
        <div className="empty">Треков пока нет — загрузите аудио выше, затем нажмите «Сгенерировать превью».</div>
      ) : (
        <>
          <p className="quick-lead">
            Выберите трек, нажмите «Сгенерировать» — сервис сам подготовит черновик субтитров,
            подберёт фон под настроение и соберёт короткое вертикальное превью. После этого можно
            настроить всё по шагам в редакторе.
          </p>

          <div className="quick-controls">
            <label className="field quick-track-field">
              <span>Трек</span>
              <select value={trackId} onChange={(e) => setTrackId(e.target.value)} disabled={busy}>
                {tracks.map((t) => (
                  <option key={t.id} value={t.id}>
                    {(t.title || "Без названия") + (t.artist ? ` — ${t.artist}` : "")}
                  </option>
                ))}
              </select>
            </label>
            <label className="field quick-mode-field">
              <span>Начало превью</span>
              <select value={startMode} onChange={(e) => setStartMode(e.target.value as "start" | "chorus")} disabled={busy}>
                <option value="start">С начала</option>
                <option value="chorus">С припева/хука</option>
              </select>
            </label>
            <label className="field quick-mode-field">
              <span>Стиль</span>
              <select value={styleId} onChange={(e) => setStyleId(e.target.value)} disabled={busy}>
                {(styles.length ? styles : [{id:"clean",name:"Clean"}]).map((st) => (
                  <option key={st.id} value={st.id}>{st.name}</option>
                ))}
              </select>
            </label>
            <label className="field quick-mode-field">
              <span>Фон</span>
              <select value={backgroundMode} onChange={(e) => setBackgroundMode(e.target.value as "auto" | "mood" | "footage")} disabled={busy}>
                <option value="auto">Авто (футажи или mood-фон)</option>
                <option value="mood">Только mood-фон</option>
                <option value="footage">Только загруженные футажи</option>
              </select>
            </label>
            <button className="btn btn-primary" type="button" onClick={() => void run()} disabled={busy || !trackId}>
              {busy ? "Генерируем..." : "Сгенерировать превью"}
            </button>
            <button className="btn btn-ghost" type="button" onClick={() => void runFull()} disabled={busy || !trackId}>
              Собрать полный ролик
            </button>
            <button className="btn btn-ghost" type="button" onClick={() => void refreshTracks()} disabled={busy || loadingTracks}>
              {loadingTracks ? "Обновляем..." : "Обновить треки"}
            </button>
            {selected && onOpenEditor && (
              <button className="btn btn-ghost" type="button" onClick={() => onOpenEditor(selected.id)} disabled={busy}>
                Открыть редактор
              </button>
            )}
          </div>

          <div className="quick-hints">
            <span>Нет футажей — будет mood-фон (нужен FFmpeg).</span>
            <span>Нет лирики — будет черновик по секциям.</span>
            {selected && onOpenEditor && (
              <button type="button" className="link-button" onClick={() => onOpenEditor(selected.id)}>Настроить текст/фон/стиль в редакторе →</button>
            )}
          </div>

          {steps.length > 0 && (
            <ol className="quick-steps">
              {steps.map((step) => (
                <li key={step.id} className={`quick-step quick-step-${step.state}`}>
                  <span className={`quick-dot quick-dot-${step.state}`} aria-hidden="true" />
                  <div className="quick-step-main">
                    <div className="quick-step-label">{step.label}</div>
                    {step.detail && <div className="quick-step-detail">{step.detail}</div>}
                  </div>
                </li>
              ))}
            </ol>
          )}

          {message && <div className={`alert ${messageKind === "ok" ? "alert-ok" : "alert-error"}`}>{message}</div>}

          {videoUrl && (
            <div className="quick-result">
              <video className="quick-video" src={videoUrl} controls playsInline />
              <div className="quick-result-actions">
                <a className="btn btn-ghost" href={videoUrl} download>
                  Скачать MP4
                </a>
                {selected && onOpenEditor && (
                  <button className="btn btn-primary" type="button" onClick={() => onOpenEditor(selected.id)}>
                    Настроить в редакторе
                  </button>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
