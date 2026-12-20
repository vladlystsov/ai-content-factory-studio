import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { watchJob, type JobInfo, type ProjectManifest } from "../api";
import type { EditorDataSource } from "./adapter/editorDataSource";
import {
  errorText,
  renderJobResult,
  type RenderJobResult,
  type RenderReportResponse,
  type RenderRequest,
} from "./editorApi";

export type UseRenderQueueOptions = {
  dataSource: EditorDataSource;
  projectId: string;
  trackId: string | null;
  onManifest?: (manifest: ProjectManifest) => void;
  onChanged?: () => void;
};

function isActiveJob(job: JobInfo): boolean {
  return job.status === "queued" || job.status === "running";
}

function isTerminalJob(job: JobInfo): boolean {
  return job.status === "done" || job.status === "failed" || job.status === "cancelled";
}

function manifestFromJob(job: JobInfo): ProjectManifest | null {
  const result = job.result;
  if (!result || typeof result !== "object") return null;
  const raw = (result as { manifest?: unknown }).manifest;
  if (!raw || typeof raw !== "object") return null;
  return raw as ProjectManifest;
}

export function useRenderQueue({
  dataSource,
  projectId,
  trackId,
  onManifest,
  onChanged,
}: UseRenderQueueOptions) {
  const [jobs, setJobs] = useState<JobInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [selectedVariant, setSelectedVariant] = useState(1);

  const [report, setReport] = useState<RenderReportResponse | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState<string | null>(null);
  const [reportReload, setReportReload] = useState(0);

  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const startingRef = useRef(false);

  const [formVariants, setFormVariants] = useState(1);
  const [formSeed, setFormSeed] = useState("");
  const [formStrict, setFormStrict] = useState(false);
  const [formOutputMode, setFormOutputMode] = useState<"video_audio" | "audio_only" | "both">("video_audio");

  const watchedRef = useRef(new Map<string, () => void>());
  const onManifestRef = useRef(onManifest);
  const onChangedRef = useRef(onChanged);
  onManifestRef.current = onManifest;
  onChangedRef.current = onChanged;

  const refresh = useCallback(() => setReloadToken((value) => value + 1), []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    void dataSource
      .listRenderJobs(projectId)
      .then((list) => {
        if (cancelled) return;
        setJobs(list);
        setSelectedJobId((current) => {
          if (current && list.some((job) => job.id === current)) return current;
          return list[0]?.id ?? null;
        });
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(errorText(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [dataSource, projectId, reloadToken]);

  // Watch active render jobs through the existing SSE/polling helper.
  useEffect(() => {
    if (dataSource.mock) return;
    const active = jobs.filter(isActiveJob);
    const activeIds = new Set(active.map((job) => job.id));
    for (const [id, stop] of watchedRef.current) {
      if (!activeIds.has(id)) {
        stop();
        watchedRef.current.delete(id);
      }
    }
    for (const job of active) {
      if (watchedRef.current.has(job.id)) continue;
      const stop = watchJob(
        job.id,
        (update) => {
          setJobs((current) =>
            current.map((item) => (item.id === update.id ? update : item)),
          );
          if (isTerminalJob(update)) {
            const stopFn = watchedRef.current.get(update.id);
            stopFn?.();
            watchedRef.current.delete(update.id);
            const manifest = manifestFromJob(update);
            if (manifest) onManifestRef.current?.(manifest);
            if (update.status === "done") {
              setReportReload((value) => value + 1);
              setActionNotice(
                renderJobResult(update)?.status === "failed"
                  ? "Рендер завершён, но QA_STRICT заблокировал результат"
                  : "Рендер завершён",
              );
              onChangedRef.current?.();
            } else if (update.status === "failed") {
              setActionError(update.error || "Рендер завершился с ошибкой");
            } else if (update.status === "cancelled") {
              setActionNotice("Рендер отменён");
            }
          }
        },
        (err) => setActionError(errorText(err)),
      );
      watchedRef.current.set(job.id, stop);
    }
  }, [jobs, dataSource]);

  useEffect(
    () => () => {
      for (const stop of watchedRef.current.values()) stop();
      watchedRef.current.clear();
    },
    [],
  );

  const selectedJob = useMemo(
    () => jobs.find((job) => job.id === selectedJobId) ?? null,
    [jobs, selectedJobId],
  );
  const selectedResult: RenderJobResult | null = useMemo(
    () => (selectedJob ? renderJobResult(selectedJob) : null),
    [selectedJob],
  );

  const canLoadReport = Boolean(selectedJob && selectedJob.status === "done");

  useEffect(() => {
    if (!selectedJobId || !canLoadReport) {
      setReport(null);
      setReportLoading(false);
      setReportError(null);
      return;
    }
    let cancelled = false;
    setReportLoading(true);
    setReportError(null);
    void dataSource
      .getRenderQa(selectedJobId, selectedVariant)
      .then((result) => {
        if (cancelled) return;
        setReport(result);
        setReportError(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setReport(null);
        setReportError(errorText(err));
      })
      .finally(() => {
        if (!cancelled) setReportLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [dataSource, selectedJobId, selectedVariant, canLoadReport, reportReload, reloadToken]);

  const selectJob = useCallback((jobId: string, variant?: number) => {
    setSelectedJobId(jobId);
    setSelectedVariant(variant ?? 1);
  }, []);

  const selectVariant = useCallback((variant: number) => {
    setSelectedVariant(Math.max(1, Math.trunc(variant)));
  }, []);

  const reloadReport = useCallback(() => setReportReload((value) => value + 1), []);

  const startRender = useCallback(async (): Promise<JobInfo | null> => {
    if (!trackId) {
      setActionError("Нет активного трека — создайте или выберите трек");
      return null;
    }
    if (startingRef.current) return null;
    let seed: number | null = null;
    const trimmedSeed = formSeed.trim();
    if (trimmedSeed) {
      const parsed = Number(trimmedSeed);
      if (!Number.isInteger(parsed)) {
        setActionError("Seed должен быть целым числом");
        return null;
      }
      seed = parsed;
    }
    const request: RenderRequest = {
      variants: formVariants,
      seed,
      qa_strict: formStrict,
      output_mode: formOutputMode,
    };
    startingRef.current = true;
    setStarting(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const job = await dataSource.startRender(trackId, request);
      setJobs((current) => [job, ...current.filter((item) => item.id !== job.id)]);
      setSelectedJobId(job.id);
      setSelectedVariant(1);
      const manifest = manifestFromJob(job);
      if (manifest) onManifestRef.current?.(manifest);
      if (job.status === "done") {
        setActionNotice(
          renderJobResult(job)?.status === "failed"
            ? "Рендер завершён, но QA_STRICT заблокировал результат"
            : "Рендер завершён",
        );
        setReportReload((value) => value + 1);
        onChangedRef.current?.();
      } else if (job.status === "failed") {
        setActionError(job.error || "Рендер завершился с ошибкой");
      } else if (job.status === "cancelled") {
        setActionNotice("Рендер отменён");
      } else {
        setActionNotice("Рендер поставлен в очередь");
      }
      return job;
    } catch (err) {
      setActionError(errorText(err));
      return null;
    } finally {
      startingRef.current = false;
      setStarting(false);
    }
  }, [dataSource, trackId, formVariants, formSeed, formStrict, formOutputMode]);

  const cancel = useCallback(
    async (jobId: string) => {
      setActionError(null);
      try {
        const updated = await dataSource.cancelJob(jobId);
        setJobs((current) =>
          current.map((item) => (item.id === updated.id ? updated : item)),
        );
        if (isTerminalJob(updated)) {
          const stop = watchedRef.current.get(updated.id);
          stop?.();
          watchedRef.current.delete(updated.id);
        }
        if (updated.status === "cancelled") setActionNotice("Рендер отменён");
      } catch (err) {
        setActionError(errorText(err));
      }
    },
    [dataSource],
  );

  return {
    jobs,
    loading,
    error,
    refresh,
    selectedJobId,
    selectedJob,
    selectedResult,
    selectedVariant,
    selectJob,
    selectVariant,
    report,
    reportLoading,
    reportError,
    reloadReport,
    actionError,
    actionNotice,
    starting,
    formVariants,
    setFormVariants,
    formSeed,
    setFormSeed,
    formStrict,
    setFormStrict,
    formOutputMode,
    setFormOutputMode,
    startRender,
    cancelJob: cancel,
  };
}

export type RenderQueueController = ReturnType<typeof useRenderQueue>;
