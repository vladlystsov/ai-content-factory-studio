import { useCallback, useEffect, useMemo, useState } from "react";
import { uploadAsset, type ProjectManifest } from "../api";
import {
  assetLibraryCatalog,
  downloadLibraryAsset,
  errorText,
  libraryAssetFileUrl,
  type AssetLibraryCatalog,
  type AssetLibraryCategory,
  type AssetLibraryItem,
} from "./editorApi";

type AssetLibraryPanelProps = {
  projectId: string;
  categories: AssetLibraryCategory[];
  title: string;
  onImported: (manifest: ProjectManifest | null, message: string) => void;
};

function formatBytes(value: number): string {
  if (!value || value <= 0) return "";
  if (value < 1024) return `${value} Б`;
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} КБ`;
  return `${(value / (1024 * 1024)).toFixed(1)} МБ`;
}

function formatDuration(value: number): string {
  const safe = Math.max(0, value);
  if (safe < 60) return `${safe.toFixed(1)} с`;
  const m = Math.floor(safe / 60);
  const s = Math.round(safe % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function AssetLibraryPanel({
  projectId,
  categories,
  title,
  onImported,
}: AssetLibraryPanelProps) {
  const [catalog, setCatalog] = useState<AssetLibraryCatalog | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<"download" | "import" | null>(null);

  const load = useCallback(async (refresh: boolean) => {
    setLoading(true);
    setError(null);
    try {
      const data = await assetLibraryCatalog(refresh);
      setCatalog(data);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(false);
  }, [load]);

  const items = useMemo(
    () => (catalog?.assets ?? []).filter((item) => categories.includes(item.category)),
    [catalog, categories],
  );

  async function handleDownload(item: AssetLibraryItem): Promise<void> {
    if (busyId) return;
    setBusyId(item.id);
    setBusyAction("download");
    setError(null);
    setNotice(null);
    try {
      const result = await downloadLibraryAsset(item.id);
      setCatalog((prev) =>
        prev
          ? {
              ...prev,
              assets: prev.assets.map((asset) =>
                asset.id === item.id ? { ...asset, cached: true } : asset,
              ),
            }
          : prev,
      );
      setNotice(
        result.downloaded
          ? `Скачано и проверено по SHA-256: ${item.name}`
          : `Уже в кэше: ${item.name}`,
      );
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyId(null);
      setBusyAction(null);
    }
  }

  async function handleImport(item: AssetLibraryItem): Promise<void> {
    if (busyId) return;
    setBusyId(item.id);
    setBusyAction("import");
    setError(null);
    setNotice(null);
    try {
      const response = await fetch(libraryAssetFileUrl(item.id), { credentials: "same-origin" });
      if (!response.ok) {
        throw new Error(`Не удалось прочитать файл из кэша (${response.status})`);
      }
      const blob = await response.blob();
      const filename = item.file.split("/").pop() || item.id;
      const file = new File([blob], filename, {
        type: blob.type || "application/octet-stream",
      });
      const result = await uploadAsset(projectId, file);
      const message = result.deduped
        ? `${filename} уже был в проекте`
        : `Добавлено в проект: ${filename}`;
      setNotice(message);
      onImported(result.manifest ?? null, message);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyId(null);
      setBusyAction(null);
    }
  }

  return (
    <div className="editor-import-box editor-asset-lib">
      <div className="editor-section-title editor-section-title-row">
        <span>{title}</span>
        <button
          type="button"
          className="editor-chip-btn"
          disabled={loading}
          onClick={() => void load(true)}
        >
          {loading ? "..." : "Обновить"}
        </button>
      </div>

      {error && (
        <div className="editor-lrc-error editor-spaced" role="alert">
          {error}
        </div>
      )}
      {notice && <div className="editor-lrc-notice editor-spaced">{notice}</div>}

      {!catalog && loading && (
        <div className="editor-placeholder-muted editor-spaced">Загрузка каталога библиотеки...</div>
      )}

      {catalog && !catalog.configured && (
        <div className="editor-placeholder-muted" style={{ fontSize: 11 }}>
          Каталог манифеста не подключён. Это отдельный каталог по JSON-манифесту, API-ключ не нужен: укажите ACF_ASSET_MANIFEST_URL в .env (URL на JSON) и перезапустите backend. Freesound/Jamendo ищутся в блоке внешнего аудио.
        </div>
      )}

      {catalog?.configured && (
        <>
          <div className="editor-asset-lib-meta" style={{ marginBottom: 6 }}>
            <span>{catalog.name || "Библиотека"}</span>
            <span>{catalog.source === "remote" ? "из сети" : "из кэша"}</span>
            {catalog.stale ? <span>устаревший кэш</span> : null}
            {catalog.skipped > 0 ? <span>пропущено: {catalog.skipped}</span> : null}
          </div>
          {items.length === 0 ? (
            <div className="editor-placeholder-muted" style={{ fontSize: 11 }}>
              В манифесте нет ассетов для этого раздела.
            </div>
          ) : (
            <div className="editor-asset-lib-list">
              {items.map((item) => (
                <div key={item.id} className="editor-asset-lib-card">
                  <div className="editor-asset-lib-body">
                    <div className="editor-asset-lib-name" title={item.name}>
                      {item.name}
                    </div>
                    <div className="editor-asset-lib-meta">
                      <span>{item.license}</span>
                      {item.author ? <span>{item.author}</span> : null}
                      {typeof item.duration_sec === "number" && item.duration_sec > 0 ? (
                        <span>{formatDuration(item.duration_sec)}</span>
                      ) : null}
                      {item.bytes > 0 ? <span>{formatBytes(item.bytes)}</span> : null}
                    </div>
                    {item.description ? (
                      <div className="editor-asset-lib-desc">{item.description}</div>
                    ) : null}
                  </div>
                  <div className="editor-asset-lib-actions">
                    {item.cached ? (
                      <>
                        <span className="editor-badge editor-badge-cached">в кэше</span>
                        <button
                          type="button"
                          className="editor-chip-btn"
                          disabled={busyId !== null}
                          onClick={() => void handleImport(item)}
                        >
                          {busyId === item.id && busyAction === "import" ? "..." : "В проект"}
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="editor-chip-btn"
                        disabled={busyId !== null}
                        onClick={() => void handleDownload(item)}
                      >
                        {busyId === item.id && busyAction === "download" ? "Проверка..." : "Скачать"}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
