# Editor UI Contract (CapCut-style Pro mode)

Версия: 0.1 (2026-12-17)  
Связанные документы: `PRODUCT_SPEC.md`, `UI_FLOWS.md`, `DATA_MODEL.md`, `ARCHITECTURE.md`, `ROADMAP.md`

Рабочий документ параллельного UI-трека. **Владелец UI:** `@Himax94`. **Интеграция, контракты,
бэкенд:** `@vladlystsov`. Изменения контракта — через PR с ревью обоих.

---

## 1. Границы и зона ответственности

| Зона | Пути | Кто ведёт | Как менять |
|---|---|---|---|
| Редактор (UI) | `web/src/editor/**` | `@Himax94` | свободно, PR в `main` |
| Общий UI / вход | `web/src/App.tsx`, `web/src/TrackPanel.tsx`, `web/src/styles.css`, `web/src/api.ts` | `@vladlystsov` | только по согласованию, отдельным маленьким PR |
| Бэкенд и контракты | `app/**`, `migrations/**`, `tests/**`, `docs/DATA_MODEL.md` | `@vladlystsov` | PR с ревью |
| Документация редактора | `docs/EDITOR_UI_CONTRACT.md`, `web/src/editor/README.md` | оба | через PR |

Правило: PR редактора не должен трогать файлы вне `web/src/editor/**` (и, при необходимости,
точечно `docs/EDITOR_UI_CONTRACT.md`). Если нужен общий тип или эндпоинт — отдельный PR или
комментарий в PR, чтобы не было конфликтов в `App.tsx` / `api.ts` / `styles.css`.

### Точка входа

`web/src/editor/EditorWorkspace.tsx` экспортирует `EditorWorkspace`. Сейчас `App.tsx` открывает
его полноэкранным оверлеем по кнопке «Открыть редактор» в карточке проекта.

```ts
export type EditorWorkspaceProps = {
  projectId: string;
  manifest: ProjectManifest;          // project.json (полный объект из /api/projects/{id})
  onClose: () => void;                // закрыть редактор, вернуться к карточке проекта
  onManifest: (manifest: ProjectManifest) => void; // обновить манифест в App после мутации
  onChanged?: () => void;             // попросить App перечитать проект/список после сохранения
};
```

- `onClose` также вызывается по `Escape` (не перехватывайте `Escape`, когда открыт вложенный диалог).
- После `PATCH/PUT` проекта, меняющего `manifest`, вызывайте `onManifest(updated)`; после
  изменений, влияющих на список/файлы/рендеры — `onChanged?.()`.
- Внутреннее состояние редактора (undo/redo, выбранная строка, zoom, playhead) живёт в
  `web/src/editor/**`; его формат — на усмотрение UI-трека.

---

## 2. Что строим

Полноэкранный Pro-редактор в стиле CapCut (см. `PRODUCT_SPEC.md §4.2, §8`, `UI_FLOWS.md §4–§10`):

```text
+----------------------------------------------------------------------+
| Top bar: ← К проекту | проект, sync/revision | действия (Render/Export)|
+----------+-----------------------------------------+-----------------+
| Media    | Preview 9:16                            | Inspector       |
| bin      |  - safe zones top 250 / bottom 350      | Track / Lyrics  |
| audio    |  - hook + субтитры из subtitle_events   | Style / Footage |
| video    |  - play / loop / время                  | QA              |
| fonts    |                                         |                 |
+----------+-----------------------------------------+-----------------+
| Timeline: ruler | audio waveform + beat grid | cuts | subs | video    |
+----------------------------------------------------------------------+
```

Фазы (детали и acceptance — в `ROADMAP.md`):

| Фаза | Milestone | Что в UI | Данные |
|---|---|---|---|
| A | M3 | **LRC Studio**: волна, бит-сетка, список строк, активная строка, drag границ, split/merge, nudge ±10 мс, tap sync, snap to beat, undo/redo, loop, флаги, нормализация, импорт/экспорт `.lrc/.txt/.srt/.ass` | `TrackAnalysis` (BPM, `beat_times`), `LyricsDocument`, `LyricsFlags` |
| B | M4 | Fragment picker, storyboard футажей, медиа-бин, Style & Fonts, таймлайн/EDL, real-time preview (E3) или proxy-fallback | `AssetItem`/`AssetRef`, `EditDecisionList`, `FootageItem`, `FontItem`, `StylePreset` |
| C | M5 | Render queue, QA panel, промо-план, экспорт (Drive/Telegram/скачивание) | `JobInfo` + SSE, `RenderManifest`, `QaReport`, `PromoPlan` |

MVP-ограничение: это промо-редактор под вертикальные ролики, не универсальный NLE
(`PRODUCT_SPEC.md §9`). Не добавляйте многодорожечный композитинг, маски, сложные переходы.

Обязательные взаимодействия из `UI_FLOWS.md §5, §13`:

| Клавиша | Действие |
|---|---|
| `Space` | play / pause |
| `L` | loop выбранной строки |
| `S` | split строки |
| `M` | merge строк |
| `[` / `]` | nudge ±10 мс |
| `T` | tap sync |
| `B` | toggle snap to beat |
| `Ctrl+Z` / `Ctrl+Shift+Z` | undo / redo |
| `Ctrl+S` | сохранить LRC/EDL |
| `Ctrl+Enter` | render |
| `Esc` | закрыть вложенную панель / выйти из редактора |

Горячие клавиши не должны срабатывать, когда фокус в `input`/`textarea`/`select` (кроме
сочетаний с `Ctrl`).

---

## 3. Что уже есть в API (M2, можно использовать сейчас)

Базовый URL — тот же origin, ошибки в формате `{"detail": {"code", "message"}}`.
Готовые функции и типы — в `web/src/api.ts` (общий файл, менять только через согласование):

- `loadMe()`, `loginLocal()`, `listProjects()`, `getProject(id)` → `ProjectDetail`:
  `{ project, manifest, local_dir, remote_files, storage }`.
- `ProjectManifest`: `schema_version`, `project_id`, `name`, `slug`, `revision`, `device_id`,
  `updated_at`, `status`, `settings { fps, resolution, default_style_id }`, `track`, `analysis`,
  `assets[]`. В Pydantic-контракте (`app/contracts/project.py`) уже есть поля `lyrics`, `edl`,
  `renders`, но в TS-типе `ProjectManifest` они появятся вместе с M3/M4-эндпоинтами.
- `listAssets(projectId)`, `uploadAsset(projectId, file, { kind, role })`, `deleteAsset(assetId)`,
  `assetStreamUrl(assetId)` → `/api/assets/{id}/stream` (можно ставить в `<audio>/<video>`).
- `listTracks(projectId)`, `getTrack(trackId)`, `createTrack(...)`, `updateTrack(trackId, body)`,
  `getTrackAnalysis(trackId)`, `analyzeTrack(trackId)` → `{ job, job_id }`.
- `TrackAnalysis`: `bpm`, `beat_times[]`, `downbeats[]`, `key`, `energy.curve[]`, `sections[]`,
  `genre`, `mood`, `vocal`, `features`, `models`.
- `listProjectJobs(projectId, { limit, activeOnly })`, `getJob(jobId)`, `cancelJob(jobId)`,
  `watchJob(jobId, onUpdate, onError?)` — SSE с fallback на polling (используйте для прогресса
  генерации LRC, анализа футажей, рендера).
- `formatDuration()`, `formatBytes()`, `TRACK_GENRES`, `TRACK_MOODS`, `KEY_NOTES`.

Чего **пока нет**: эндпоинтов lyrics/footage/edl/render/preview/fonts/presets/qa. Их нужно
мокать (см. §6) до реализации на бэкенде.

---

## 4. Планируемый API (контракт-цель)

Маршруты — из `ARCHITECTURE.md §9`. **Финальные DTO фиксируются в PR бэкенда**; до этого
моки должны следовать формам ниже, чтобы переключение на live-API было без переписывания UI.

### 4.1 Lyrics (M3)

| Метод и путь | Назначение | Ответ (цель) |
|---|---|---|
| `POST /api/tracks/{id}/lyrics/generate` | генерация LRC (Whisper / alignment по тексту) | `{ job: JobInfo, job_id }`, результат — через `watchJob` и `GET lyrics` |
| `GET /api/tracks/{id}/lyrics` | текущий документ | `{ lyrics: LyricsDocument, lrc: string \| null }` |
| `PUT /api/tracks/{id}/lyrics` | сохранить правки редактора | body: `LyricsDocument`; ответ как у `GET` |
| `POST /api/tracks/{id}/lyrics/import` | импорт `.lrc` / `.txt` / `.srt` (multipart `file`, `mode?`) | `{ lyrics: LyricsDocument, lrc: string \| null }` |
| `GET /api/tracks/{id}/lyrics/export?format=lrc\|ass\|srt` | экспорт файла | текст/файл с `Content-Disposition` |
| `POST /api/tracks/{id}/lyrics/validate` | нормализация и флаги | `{ flags: LyricsFlags, issues: [...] }` (body — `LyricsDocument` или `{ lyrics }`) |

`LyricsDocument` (`app/contracts/lyrics.py`, пример — `DATA_MODEL.md §3.3`):

```json
{
  "schema_version": 1,
  "document_id": "l1",
  "track_id": "t1",
  "language": "ru",
  "source": "aligned",
  "version": 3,
  "raw_text": "первая строка\nвторая строка",
  "normalized_text": "первая строка\nвторая строка",
  "lines": [
    {
      "index": 0,
      "start_ms": 12000,
      "end_ms": 14500,
      "text": "первая строка",
      "raw_text": "первая строка",
      "confidence": 0.92,
      "flags": [],
      "words": [
        {"index": 0, "start_ms": 12000, "end_ms": 12600, "text": "первая", "confidence": 0.95},
        {"index": 1, "start_ms": 12600, "end_ms": 14500, "text": "строка", "confidence": 0.9}
      ]
    }
  ],
  "flags": {
    "low_confidence_lines": [],
    "unknown_words": [],
    "too_fast_lines": []
  }
}
```

Инварианты (валидируются Pydantic): `end_ms >= start_ms`; слова отсортированы по `index` и
лежат внутри строки; строки отсортированы по `start_ms` и не пересекаются более чем на 50 мс.
`source`: `whisper | aligned | manual | imported`. `language` по умолчанию `"ru"`.
В `lines[].flags` — строковые коды проблем (`low_confidence`, `unknown_word`, `too_fast`,
`too_long`, ...), в `flags` документа — агрегированные списки для фильтра.

### 4.2 Footage / Storyboard (M4, контракт ещё не создан)

| Метод и путь | Назначение | Ответ (предложение) |
|---|---|---|
| `GET /api/projects/{id}/footage` | пул футажей с анализом | `{ footage: FootageItem[] }` |
| `POST /api/projects/{id}/footage/analyze` | анализ загруженных видео | `{ job: JobInfo, job_id }` |
| `POST /api/tracks/{id}/footage/plan` | авто-план / storyboard | `{ job: JobInfo, job_id }` → затем `GET edl` |
| `POST /api/tracks/{id}/footage/plan/regenerate` | перегенерировать вариант | `{ job: JobInfo, job_id }` |

Предложение `FootageItem`: `{ asset_id, name, stream_url, thumb_url, duration_sec, width,
height, fps, analysis: { motion, brightness, color, faces, stability, tags }, favorite,
excluded, locked }`. Форма добавлена в `app/contracts/footage.py`.

### 4.3 EDL / Preview / Render / QA (M4–M5)

| Метод и путь | Назначение | Ответ (цель) |
|---|---|---|
| `GET /api/tracks/{id}/edl` | текущий EDL | `{ edl: EditDecisionList }` |
| `PUT /api/tracks/{id}/edl` | сохранить EDL из таймлайна/storyboard | body: `EditDecisionList`; `{ edl, manifest }` |
| `GET /api/tracks/{id}/preview/data` | данные для real-time preview | `{ edl, subtitle_events, proxy_urls, audio_url }` |
| `POST /api/tracks/{id}/preview/proxy` | fallback proxy-рендер | `{ job: JobInfo, job_id }` |
| `GET /api/assets/{id}/proxy` | streaming 540p proxy (fallback — исходный файл) | `video/mp4` или исходный MIME |
| `POST /api/tracks/{id}/render` | рендер N вариантов | body: `{ variants?: 1..5, seed?: number, qa_strict?: boolean }`; `{ job, job_id }` (результат джобы: `{ job_id, track_id, status, qa_strict, variants[], manifest, sync }`) |
| `GET /api/renders/{job}/qa?variant=N` | QA-отчёт варианта | `{ job_id, variant, manifest: RenderManifest, qa: QaReport, video_url }` |
| `GET /api/renders/{job}/file?variant=N` | mp4 варианта | `video/mp4` |
| `GET /api/renders/{job}/contact-sheet?variant=N` | контактный лист 3×2 | `image/jpeg` |
| `GET /api/renders/{job}/export?variant=N&strict=` | ZIP-бандл (mp4, manifest, QA, ASS, contact sheet, promo_plan) | `application/zip`; при `QA_STRICT` и QA `fail` — 422 `render_validation` |
| `POST /api/renders/{job}/export/drive?variant=N&strict=` | выгрузка бандла в Google Drive | `{ job_id, variant, drive_folder_id, uploaded[] }` |
| `POST /api/renders/{job}/export/telegram?variant=N&strict=` | отправка mp4 в Telegram | body: `{ chat_id?: string }`; `{ job_id, variant, ok, chat_id, message_id }` |
| `GET /api/tracks/{id}/promo` | сохранённый промо-план | `{ promo: PromoPlan, path, manifest, meta }`; 404 `promo_not_found` |
| `POST /api/tracks/{id}/promo/generate` | сгенерировать промо-план | body: `{ platform?: "reels" \| "shorts" \| "tiktok" }`; `{ promo, path, manifest, sync, meta }` |

`meta` промо-плана (`promo_meta.json`, sidecar рядом с `promo_plan.json`): `schema_version`,
`track_id`, `platform`, `source` (`ollama|deterministic`), `provider`, `model`, `skills`
(`moment_analyst`, `promo_producer`, `plan_critic`: `source`, `provider`, `model`, `attempts`,
`revisions`, `error?`), `validation`, `created_at`.

`EditDecisionList` (`app/contracts/edl.py`, пример — `DATA_MODEL.md §3.5`): ключевые поля —
`edl_id`, `track_id`, `fps`, `resolution` (вертикальное), `duration_sec` (= длине `fragment`
±0.01), `fragment { start, end }`, `audio { asset_id, "in", "out", fade_in, fade_out,
loudness_lufs }`, `video_tracks[0].segments[]` (в JSON поля `in`/`out` — алиасы `in_sec`/`out_sec`),
`subtitles { style_id, hook?, events[] }`, `overlays`, `seed?`. Главная дорожка начинается с 0 и
покрывает весь `duration_sec`; сегменты идут без пересечений; события субтитров не пересекаются
более чем на 50 мс.

`QaReport` (`app/contracts/render.py`, пример — `DATA_MODEL.md §3.7`): `job_id`, `variant`,
`status` (`pass|warn|fail`), `score` 0..1, `checks[{ id, status, metric, expected, threshold,
message? }]`, `llm_review`, `artifacts`. Статус отчёта согласован с проверками: `pass` не
содержит `warn/fail`, `warn` — не содержит `fail`, `fail` — содержит хотя бы один `fail`.

`PromoPlan` (`app/contracts/promo.py`, пример — `DATA_MODEL.md §3.8`): `video_hook`,
`post_caption`, `filming_idea`, `promo_strategy[]`, `moment_analysis`, `validation`.

### 4.4 Fonts / Presets (M4, контракт реализован в `app/contracts/style.py`)

| Метод и путь | Ответ (цель) |
|---|---|
| `GET /api/fonts` | `{ fonts: FontItem[] }`; `FontItem`: `{ id, family, style, weight, has_cyrillic, license, source, url }` |
| `POST /api/fonts` | загрузка шрифта (multipart), проверка кириллицы и формата |
| `GET /api/fonts/{id}/file` | скачивание пользовательского шрифта по `url` |
| `GET /api/presets` | `{ presets: StylePreset[] }`; `StylePreset`: `{ id, name, kind: "hook" \| "lyrics" \| "caption", config: SubtitleStyle }` |
| `POST /api/presets` | создание пресета |

`SubtitleStyle` (`app/contracts/style.py`): `font_family`, `font_size`, `color`, `outline_color`,
`outline_width`, `shadow`, `box`, `letter_spacing`, `safe_top` (по умолчанию 250),
`safe_bottom` (350), `animation`, `karaoke`.

---

## 5. Единые источники правды

- Полные JSON-примеры: `docs/DATA_MODEL.md §3`.
- Pydantic-контракты: `app/contracts/{lyrics,edl,project,render,promo,track}.py`.
- Фикстуры для наполнения моков: `tests/fixtures/` (`project.sample.json`, `sample.lrc`,
  `clicks.wav` — 12 с, 120 BPM, `clips/clip_0{1,2,3}.mp4` — 540×960, 4 с).
- Визуальные паттерны: `docs/UI_FLOWS.md §4–§10`, палитра — CSS-переменные из
  `web/src/styles.css` (`--bg`, `--panel`, `--panel-2`, `--border`, `--text`, `--muted`,
  `--accent`, `--cyan`, `--amber`, `--red`). В редакторе используйте свои классы `editor-*`
  (или CSS-модули) и не переопределяйте глобальные классы дашборда.

---

## 6. Mock-first: как работать параллельно с бэкендом

Пока эндпоинтов M3–M5 нет, UI не должен ждать бэкенд:

1. **Адаптер данных** внутри `web/src/editor/` (рекомендуется `data/`):
   `EditorDataSource` с методами под фазы (lyrics, footage, edl, render, qa, fonts, presets).
2. Две реализации: `mockEditorDataSource` (из `web/src/editor/mock/`) и `liveEditorDataSource`
   (вызовы `fetch`/функций из `../api`). Выбор — через `import.meta.env.VITE_EDITOR_MOCK === "1"`
   (плюс тип `vite-env.d.ts` при необходимости; можно добавить `web/src/editor/vite-env.d.ts`).
3. В mock-режиме показывайте в шапке/панели бейдж **«Демо-данные»** и не отправляйте
   фиктивные `PUT` на сервер.
4. Моки строятся по формам из §4 и `tests/fixtures/`; держите их в одном месте, чтобы после
   появления live-API удалить/переключить без правок компонентов.
5. Когда бэкенд-эндпоинт готов, владелец пишет в PR/issue; UI переключает адаптер на live,
   mock остаётся только для локальной разработки/демо.

Безопасность: токены и сессии — только HttpOnly-cookie, в коде редактора нет ключей/секретов,
не логируйте ответы с токенами, не используйте `dangerouslySetInnerHTML` для пользовательского
текста (Lyrics, названия, промо-план).

---

## 7. Нефункциональные требования к UI-треку

- **Отзывчивость:** UI-отклик ≤ 100 мс (`PRODUCT_SPEC.md NFR-03`); тяжёлые вычисления — в
  бэкенд-джобах, прогресс через `watchJob`; для волны/таймлайна — Canvas или оптимизированный
  SVG, слушатели/rAF чистятся в `useEffect` cleanup.
- **Производительность:** списки строк и storyboard не должны тормозить на сотнях элементов;
  длинные списки — виртуализация или постраничный рендер.
- **Доступность:** клавиатурная навигация, `aria-label`/роли для диалогов и панелей, контраст;
  фокус-ловушка в модалках редактора.
- **Состояния:** пустые/загрузка/ошибка для каждой панели (`UI_FLOWS.md §12`): нет LRC — CTA
  «Сгенерировать / загрузить текст»; нет футажей — «Загрузить видео»; ошибка — «Повторить».
- **Язык:** строки интерфейса — на русском (как текущий UI); английские имена полей/типов — как в
  контрактах.
- **Зависимости:** новые npm-пакеты — только после согласования (кандидаты из
  `ARCHITECTURE.md`: `wavesurfer.js`, `zustand`, `dnd-kit`, `@tanstack/react-query`); без
  тяжёлых/платных библиотек, `package-lock.json` обновляется в том же PR.
- **Сборка:** `npm run build` (строгий `tsc --noEmit` + Vite) обязателен; CI должен быть зелёным.

---

## 8. Definition of Done для PR редактора

- [ ] Изменения локализованы в `web/src/editor/**` (или согласованы отдельно).
- [ ] `npm run build` проходит локально; CI зелёный.
- [ ] Работает в mock-режиме без нового бэкенда (или использует готовые M2-эндпоинты).
- [ ] Пустые/ошибочные состояния и загрузка обработаны.
- [ ] Клавиатурные сокращения не конфликтуют с вводом текста.
- [ ] Приложены скриншот/видео UI (до/после) для визуальных изменений.
- [ ] Нет секретов, `console.log` с чувствительными данными и закомментированного мёртвого кода.
- [ ] Обновлены `web/src/editor/README.md` / `docs/EDITOR_UI_CONTRACT.md`, если изменилась
  структура или контракт.

---

## 9. Порядок PR (предложение)

1. `feat/editor-shell` — каркас, layout, mock-адаптер, переключатель «Демо-данные».
2. `feat/editor-lrc-studio` — волна + бит-сетка, список строк, активная строка, seek/play/loop.
3. `feat/editor-lrc-edit` — drag границ, split/merge, nudge, tap sync, snap, undo/redo.
4. `feat/editor-lrc-flags` — флаги, нормализация, импорт/экспорт, сохранение.
5. `feat/editor-timeline-edl` — таймлайн с катами/субтитрами/видео, fragment picker.
6. `feat/editor-storyboard` — пул футажей, storyboard, style/fonts инспектор.
7. `feat/editor-preview` — real-time preview или proxy-fallback (по E3).
8. `feat/editor-qa-render` — очередь рендеров, QA-панель, промо-план, экспорт.

Каждый PR — самостоятельный вертикальный срез, который можно смержить в `main` не ломая
остальной UI и CI. Ветки — от свежего `origin/main`, короткоживущие (см. `CONTRIBUTING.md`).
