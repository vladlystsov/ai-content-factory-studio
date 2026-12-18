import {
  ApiError,
  cancelJob,
  listProjectJobs,
  uploadAsset,
  type JobInfo,
  type ProjectManifest,
  type SyncOutcome,
} from "../../api";
import * as api from "../editorApi";
import type {
  EditDecisionList,
  EdlBundle,
  ExportDriveResponse,
  ExportTelegramResponse,
  FontItem,
  FootageItem,
  FootagePatch,
  FootagePlanRequest,
  PreviewData,
  PromoBundle,
  PromoPlan,
  RenderReportResponse,
  RenderRequest,
  StylePreset,
  StylePresetCreate,
} from "../editorApi";
import { createMockEditorDataSource } from "../mock/editorMock";

export type EdlSaveResult = Omit<EdlBundle, "manifest" | "sync"> & {
  manifest?: ProjectManifest | null;
  sync?: SyncOutcome | null;
};

export type UploadVideoResult = {
  item: FootageItem;
  manifest: ProjectManifest | null;
  deduped: boolean;
};

export type EditorDataSource = {
  mock: boolean;
  listFootage(projectId: string): Promise<FootageItem[]>;
  uploadVideo(projectId: string, file: File): Promise<UploadVideoResult>;
  patchFootage(projectId: string, assetId: string, patch: FootagePatch): Promise<FootageItem>;
  analyzeFootage(
    projectId: string,
    request?: { asset_ids?: string[]; force?: boolean },
  ): Promise<JobInfo>;
  planFootage(trackId: string, request?: FootagePlanRequest): Promise<JobInfo>;
  regeneratePlan(trackId: string, request?: FootagePlanRequest): Promise<JobInfo>;
  getEdl(trackId: string): Promise<EdlSaveResult>;
  saveEdl(trackId: string, edl: EditDecisionList): Promise<EdlSaveResult>;
  getPreviewData(trackId: string): Promise<PreviewData>;
  buildProxy(trackId: string): Promise<JobInfo>;
  listFonts(): Promise<FontItem[]>;
  uploadFont(file: File): Promise<FontItem>;
  listPresets(): Promise<StylePreset[]>;
  createPreset(payload: StylePresetCreate): Promise<StylePreset>;
  listRenderJobs(projectId: string): Promise<JobInfo[]>;
  startRender(trackId: string, request?: RenderRequest): Promise<JobInfo>;
  cancelJob(jobId: string): Promise<JobInfo>;
  getRenderQa(jobId: string, variant: number): Promise<RenderReportResponse>;
  renderFileUrl(jobId: string, variant: number): string;
  contactSheetUrl(jobId: string, variant: number): string;
  exportRenderZipUrl(jobId: string, variant: number, strict?: boolean): string | null;
  exportRenderDrive(
    jobId: string,
    variant: number,
    strict?: boolean,
  ): Promise<ExportDriveResponse>;
  exportRenderTelegram(
    jobId: string,
    variant: number,
    options?: { strict?: boolean; chatId?: string | null },
  ): Promise<ExportTelegramResponse>;
  getPromo(trackId: string): Promise<PromoPlan | null>;
  generatePromo(trackId: string, platform?: string): Promise<PromoBundle>;
};

const liveEditorDataSource: EditorDataSource = {
  mock: false,
  listFootage: async (projectId) => (await api.listFootage(projectId)).footage,
  uploadVideo: async (projectId, file) => {
    const result = await uploadAsset(projectId, file, { kind: "video" });
    return {
      item: {
        asset_id: result.asset.id,
        name: result.asset.original_name,
        stream_url: `/api/assets/${encodeURIComponent(result.asset.id)}/stream`,
        thumb_url: `/api/assets/${encodeURIComponent(result.asset.id)}/stream`,
        duration_sec: result.asset.duration_sec ?? 0,
        width: result.asset.width,
        height: result.asset.height,
        fps: result.asset.fps,
        analysis: null,
        analyzed: false,
        favorite: false,
        excluded: false,
        locked: false,
      },
      manifest: result.manifest ?? null,
      deduped: result.deduped,
    };
  },
  patchFootage: async (projectId, assetId, patch) =>
    (await api.patchFootage(projectId, assetId, patch)).footage,
  analyzeFootage: (projectId, request) => api.analyzeFootage(projectId, request),
  planFootage: (trackId, request) => api.planFootage(trackId, request),
  regeneratePlan: (trackId, request) => api.regenerateFootagePlan(trackId, request),
  getEdl: (trackId) => api.getTrackEdl(trackId),
  saveEdl: (trackId, edl) => api.saveTrackEdl(trackId, edl),
  getPreviewData: (trackId) => api.getPreviewData(trackId),
  buildProxy: (trackId) => api.buildPreviewProxy(trackId),
  listFonts: async () => (await api.listFonts()).fonts,
  uploadFont: async (file) => (await api.uploadFont(file)).font,
  listPresets: async () => (await api.listPresets()).presets,
  createPreset: async (payload) => (await api.createPreset(payload)).preset,
  listRenderJobs: async (projectId) => {
    const jobs = await listProjectJobs(projectId, { limit: 50 });
    return jobs.filter((job) => job.type === "render_video");
  },
  startRender: (trackId, request) => api.startRender(trackId, request ?? {}),
  cancelJob: (jobId) => cancelJob(jobId),
  getRenderQa: (jobId, variant) => api.getRenderQa(jobId, variant),
  renderFileUrl: (jobId, variant) => api.renderFileUrl(jobId, variant),
  contactSheetUrl: (jobId, variant) => api.renderContactSheetUrl(jobId, variant),
  exportRenderZipUrl: (jobId, variant, strict) =>
    api.renderExportUrl(jobId, variant, strict),
  exportRenderDrive: (jobId, variant, strict) =>
    api.exportRenderDrive(jobId, variant, strict),
  exportRenderTelegram: (jobId, variant, options) =>
    api.exportRenderTelegram(jobId, variant, options),
  getPromo: async (trackId) => {
    try {
      return (await api.getPromo(trackId)).promo;
    } catch (err) {
      if (err instanceof ApiError && err.code === "promo_not_found") return null;
      throw err;
    }
  },
  generatePromo: (trackId, platform) => api.generatePromo(trackId, platform),
};

export function getEditorDataSource(): EditorDataSource {
  const env = (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env;
  if (env?.VITE_EDITOR_MOCK === "1") {
    return createMockEditorDataSource();
  }
  return liveEditorDataSource;
}
