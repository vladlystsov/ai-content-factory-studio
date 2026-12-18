import { useEffect, useRef, useState } from "react";
import type { EditorDataSource } from "./adapter/editorDataSource";
import {
  DEFAULT_SUBTITLE_STYLE,
  errorText,
  type FontItem,
  type StylePreset,
  type StylePresetKind,
  type SubtitleStyle,
} from "./editorApi";

export type StylePanelProps = {
  dataSource: EditorDataSource;
  selectedPresetId: string | null;
  onSelectPreset: (preset: StylePreset | null) => void;
  refreshKey: number;
  onChanged?: () => void;
};

const KINDS: StylePresetKind[] = ["hook", "lyrics", "caption"];
const ANIMATIONS: SubtitleStyle["animation"][] = ["none", "fade", "pop", "slide"];
const HEX = /^#[0-9A-Fa-f]{6}$/;

function normalizeStyle(style: SubtitleStyle): SubtitleStyle {
  return {
    ...style,
    color: style.color.toUpperCase(),
    outline_color: style.outline_color.toUpperCase(),
  };
}

export function StylePanel({
  dataSource,
  selectedPresetId,
  onSelectPreset,
  refreshKey,
  onChanged,
}: StylePanelProps) {
  const [fonts, setFonts] = useState<FontItem[]>([]);
  const [presets, setPresets] = useState<StylePreset[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [uploadingFont, setUploadingFont] = useState(false);
  const [saving, setSaving] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  const [name, setName] = useState("Мой стиль");
  const [kind, setKind] = useState<StylePresetKind>("lyrics");
  const [draft, setDraft] = useState<SubtitleStyle>({ ...DEFAULT_SUBTITLE_STYLE });

  const fontInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    void Promise.all([dataSource.listFonts(), dataSource.listPresets()])
      .then(([fontList, presetList]) => {
        if (cancelled) return;
        setFonts(fontList);
        setPresets(presetList);
        const preset =
          presetList.find((item) => item.id === selectedPresetId) ??
          presetList[0] ??
          null;
        if (preset) {
          onSelectPreset(preset);
          setDraft(normalizeStyle(preset.config));
          setKind(preset.kind);
        }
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
    // selectedPresetId changes here should not refetch; selection handled explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataSource, refreshKey, reloadToken]);

  const selectedPreset = presets.find((preset) => preset.id === selectedPresetId) ?? null;
  const families = Array.from(new Set(fonts.map((font) => font.family)));

  function applyPreset(preset: StylePreset): void {
    onSelectPreset(preset);
    setDraft(normalizeStyle(preset.config));
    setKind(preset.kind);
    setName(preset.builtin ? `${preset.name} (копия)` : preset.name);
    setNotice(`Выбран пресет «${preset.name}»`);
  }

  function updateDraft<K extends keyof SubtitleStyle>(key: K, value: SubtitleStyle[K]): void {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  async function handleFontUpload(file: File): Promise<void> {
    if (uploadingFont) return;
    setUploadingFont(true);
    setError(null);
    setNotice(null);
    try {
      const font = await dataSource.uploadFont(file);
      setFonts((current) => [...current, font]);
      setNotice(
        font.has_cyrillic
          ? `Шрифт «${font.family}» загружен · кириллица поддерживается`
          : `Шрифт «${font.family}» загружен · нет поддержки кириллицы`,
      );
      onChanged?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setUploadingFont(false);
    }
  }

  async function handleSavePreset(): Promise<void> {
    if (saving) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Название пресета не может быть пустым");
      return;
    }
    if (!HEX.test(draft.color) || !HEX.test(draft.outline_color)) {
      setError("Цвет должен быть в формате #RRGGBB");
      return;
    }
    if (draft.safe_top + draft.safe_bottom >= 1920) {
      setError("Safe zones должны оставлять видимую область (сумма < 1920)");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const preset = await dataSource.createPreset({ name: trimmed, kind, config: draft });
      setPresets((current) => [...current, preset]);
      onSelectPreset(preset);
      setNotice(`Пресет «${preset.name}» сохранён`);
      onChanged?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  }

  const safeError = draft.safe_top + draft.safe_bottom >= 1920;

  return (
    <div className="editor-inspector-block editor-style" aria-label="Style и шрифты">
      <div className="editor-lrc-head">
        <div>
          <div className="editor-section-title">Style &amp; Fonts</div>
          <div className="editor-lrc-meta">
            {fonts.length} шрифтов · {presets.length} пресетов
            {selectedPreset ? ` · активный: ${selectedPreset.name}` : ""}
          </div>
        </div>
        <div className="editor-lrc-actions">
          <button
            type="button"
            className="editor-chip-btn"
            disabled={loading}
            onClick={() => setReloadToken((value) => value + 1)}
          >
            Обновить
          </button>
        </div>
      </div>

      {notice && <div className="editor-lrc-notice">{notice}</div>}
      {error && (
        <div className="editor-lrc-error" role="alert">
          {error}
        </div>
      )}

      <div className="editor-style-group">
        <div className="editor-section-title">Пресеты</div>
        <div className="editor-preset-list">
          {presets.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className={`editor-preset-card${preset.id === selectedPresetId ? " editor-preset-card-active" : ""}`}
              onClick={() => applyPreset(preset)}
            >
              <span className="editor-preset-swatch" style={{ background: preset.config.color }} />
              <span className="editor-preset-name">{preset.name}</span>
              <span className="editor-preset-kind">
                {preset.kind}
                {preset.builtin ? " · встроенный" : " · мой"}
              </span>
              <span className="editor-preset-meta">
                {preset.config.font_family} · {preset.config.font_size}px · {preset.config.animation}
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="editor-style-group">
        <div className="editor-section-title editor-section-title-row">
          <span>Шрифты</span>
          <span>{fonts.filter((font) => font.has_cyrillic).length} с кириллицей</span>
        </div>
        <input
          ref={fontInputRef}
          type="file"
          accept=".ttf,.otf,.woff,font/ttf,font/otf,font/woff"
          className="editor-file-input"
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void handleFontUpload(file);
          }}
        />
        <div className="editor-media-actions">
          <button
            type="button"
            className="editor-chip-btn"
            disabled={uploadingFont}
            onClick={() => fontInputRef.current?.click()}
          >
            {uploadingFont ? "Загрузка…" : "+ Шрифт"}
          </button>
        </div>
        <div className="editor-font-list">
          {fonts.map((font) => (
            <div key={font.id} className="editor-font-row">
              <div className="editor-font-info">
                <strong>{font.family}</strong>
                <span>
                  {font.style} · {font.weight}
                  {font.source === "bundled" ? ` · ${font.license}` : " · загружен"}
                </span>
              </div>
              <span
                className={`editor-font-cyr${font.has_cyrillic ? "" : " editor-font-cyr-missing"}`}
              >
                {font.has_cyrillic ? "Кириллица ✓" : "Нет кириллицы"}
              </span>
            </div>
          ))}
          {!loading && fonts.length === 0 && (
            <div className="editor-placeholder-muted">Шрифты недоступны</div>
          )}
        </div>
      </div>

      <div className="editor-style-group">
        <div className="editor-section-title">Редактор стиля</div>
        <div className="editor-style-grid">
          <label className="editor-field editor-style-field-wide">
            <span>Шрифт</span>
            <select
              className="editor-lrc-select"
              value={draft.font_family}
              onChange={(event) => updateDraft("font_family", event.target.value)}
            >
              {!families.includes(draft.font_family) && (
                <option value={draft.font_family}>{draft.font_family}</option>
              )}
              {families.map((family) => (
                <option key={family} value={family}>
                  {family}
                </option>
              ))}
            </select>
          </label>
          <label className="editor-field">
            <span>Кегль</span>
            <input
              type="number"
              min={8}
              max={256}
              className="editor-lrc-input"
              value={draft.font_size}
              onChange={(event) => updateDraft("font_size", Number(event.target.value))}
            />
          </label>
          <label className="editor-field">
            <span>Анимация</span>
            <select
              className="editor-lrc-select"
              value={draft.animation}
              onChange={(event) =>
                updateDraft("animation", event.target.value as SubtitleStyle["animation"])
              }
            >
              {ANIMATIONS.map((animation) => (
                <option key={animation} value={animation}>
                  {animation}
                </option>
              ))}
            </select>
          </label>
          <label className="editor-field">
            <span>Цвет</span>
            <input
              type="color"
              className="editor-color-input"
              value={HEX.test(draft.color) ? draft.color : "#FFFFFF"}
              onChange={(event) => updateDraft("color", event.target.value)}
            />
          </label>
          <label className="editor-field">
            <span>Обводка</span>
            <input
              type="color"
              className="editor-color-input"
              value={HEX.test(draft.outline_color) ? draft.outline_color : "#000000"}
              onChange={(event) => updateDraft("outline_color", event.target.value)}
            />
          </label>
          <label className="editor-field">
            <span>Толщина обводки</span>
            <input
              type="number"
              min={0}
              max={32}
              step={0.5}
              className="editor-lrc-input"
              value={draft.outline_width}
              onChange={(event) => updateDraft("outline_width", Number(event.target.value))}
            />
          </label>
          <label className="editor-field">
            <span>Тень</span>
            <input
              type="number"
              min={0}
              max={16}
              step={0.5}
              className="editor-lrc-input"
              value={draft.shadow}
              onChange={(event) => updateDraft("shadow", Number(event.target.value))}
            />
          </label>
          <label className="editor-field">
            <span>Трекинг</span>
            <input
              type="number"
              min={-10}
              max={40}
              step={0.5}
              className="editor-lrc-input"
              value={draft.letter_spacing}
              onChange={(event) => updateDraft("letter_spacing", Number(event.target.value))}
            />
          </label>
          <label className="editor-field">
            <span>Safe top</span>
            <input
              type="number"
              min={0}
              max={1920}
              className="editor-lrc-input"
              value={draft.safe_top}
              onChange={(event) => updateDraft("safe_top", Number(event.target.value))}
            />
          </label>
          <label className="editor-field">
            <span>Safe bottom</span>
            <input
              type="number"
              min={0}
              max={1920}
              className="editor-lrc-input"
              value={draft.safe_bottom}
              onChange={(event) => updateDraft("safe_bottom", Number(event.target.value))}
            />
          </label>
          <label className="editor-lrc-check">
            <input
              type="checkbox"
              checked={draft.box}
              onChange={(event) => updateDraft("box", event.target.checked)}
            />
            подложка
          </label>
          <label className="editor-lrc-check">
            <input
              type="checkbox"
              checked={draft.karaoke}
              onChange={(event) => updateDraft("karaoke", event.target.checked)}
            />
            караоке
          </label>
        </div>
        {safeError && (
          <div className="editor-lrc-error">Safe top + bottom должны быть меньше 1920 px.</div>
        )}

        <div className="editor-style-save">
          <input
            type="text"
            className="editor-lrc-input"
            placeholder="Название пресета"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <select
            className="editor-lrc-select"
            value={kind}
            aria-label="Тип пресета"
            onChange={(event) => setKind(event.target.value as StylePresetKind)}
          >
            {KINDS.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="editor-chip-btn editor-chip-primary"
            disabled={saving || safeError}
            onClick={() => void handleSavePreset()}
          >
            {saving ? "Сохраняем…" : "Сохранить пресет"}
          </button>
        </div>
      </div>
    </div>
  );
}
