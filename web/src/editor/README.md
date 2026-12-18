# Editor UI (`web/src/editor/**`)

Рабочая область Pro-редактора в стиле CapCut: медиа-бин, превью 9:16, инспектор,
таймлайн, LRC-студия, storyboard, QA и рендер-очередь.

**Владелец UI-трека:** `@Himax94` (PR в `main`, ревью — `@vladlystsov`).
Полный контракт, план фаз и список API — в [`docs/EDITOR_UI_CONTRACT.md`](../../../docs/EDITOR_UI_CONTRACT.md).
Правила веток и PR — в [`CONTRIBUTING.md`](../../../CONTRIBUTING.md).

## Что здесь можно менять свободно

- Всё внутри `web/src/editor/**` (`EditorWorkspace.tsx`, `editor.css`, будущие компоненты,
  хуки, mock-данные, типы представления).
- Собственные CSS-классы с префиксом `editor-` или отдельные CSS-файлы, импортируемые из
  компонентов редактора.

## Что согласовывать с владельцем (отдельным маленьким PR)

- `web/src/App.tsx`, `web/src/api.ts`, `web/src/styles.css`, `web/src/TrackPanel.tsx` —
  общий код дашборда и M2. Точка входа редактора уже подключена в `App.tsx`.
- Изменения контрактов (`app/contracts/**`, `docs/DATA_MODEL.md`) и новые эндпоинты бэкенда.
- Новые npm-зависимости (например, `wavesurfer.js`, `zustand`, `dnd-kit` из
  `docs/ARCHITECTURE.md`) — сначала обсудить в issue/PR, затем `npm install` с обновлением
  `package-lock.json`.

## Запуск

```powershell
# терминал 1 — backend (из корня репозитория)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# терминал 2 — frontend
cd web
npm install
npm run dev   # http://127.0.0.1:5173, /api и /auth проксируются на :8000
```

Проверка перед PR:

```powershell
cd web
npm run build   # tsc --noEmit + vite build
```

Вход: «Продолжить в локальном режиме» → создать/открыть проект → «Открыть редактор (Pro)».

## M3: LRC Studio (API уже есть)

LRC-эндпоинты бэкенда (`GET/PUT /api/tracks/{id}/lyrics`, `/import`, `/export`,
`/validate`, `/generate` stub) уже доступны и подключены в `LrcStudio.tsx` через
`lyricsApi.ts` без изменений в общем `web/src/api.ts`.

В инспекторе вкладка **Lyrics** умеет: список строк, выбор/подсветку активной строки,
seek/play и loop строки, правку текста, сдвиг ±10 мс (кнопки и `[`/`]`), добавление
строки, `Ctrl+S`, проверку флагов, импорт `.lrc/.srt/.txt` и экспорт `.lrc/.srt/.ass`
(включая enhanced LRC).

Чего **пока нет**: эндпоинтов генерации LRC (Whisper/alignment, `/generate` возвращает 501).
Для них держите mock-данные и адаптер внутри `web/src/editor/` (например, `mock/` и
`adapter/`), а в UI показывайте пометку «Демо-данные», чтобы моки не уехали в прод.

## M4: Footage + Style + EDL (API уже есть)

Вкладка **Footage** в инспекторе содержит storyboard/EDL: авто-план по битам BPM и
субтитрам из LRC, пересборку с сохранением `locked`-сегментов, варианты/seed, просмотр
сцен. Медиа-бин показывает видео-пул: загрузка, анализ, флаги «в избранное / исключить /
зафиксировать». Вкладка **Style** — пресеты и шрифты: встроенные OFL-шрифты с проверкой
кириллицы, загрузка TTF/OTF/WOFF, редактор стиля (safe zones, обводка, анимация,
караоке) и сохранение своих пресетов. Превью 9:16 показывает события субтитров, а
кнопка «Собрать proxy 540p» запускает fallback-генерацию proxy и использует
`/api/assets/{id}/proxy`.

Данные идут через `EditorDataSource` (`adapter/editorDataSource.ts`): live-клиент
(`editorApi.ts`) или mock. Чтобы включить mock-режим, запустите Vite с
`VITE_EDITOR_MOCK=1`; при этом на бэкенд не отправляются запросы, а в шапке горит
бейдж «Демо-данные». Папка адаптера называется `adapter/`, а не `data/`, потому что
`data/` в корневом `.gitignore` зарезервирована под локальный датасет.

## M5: Render + QA + Promo + Export (API уже есть)

В инспекторе добавлены вкладки **Render**, **QA** и **Promo**:

- **Render** — очередь `render_video` джобов проекта (`GET /api/projects/{id}/jobs`), запуск
  рендера (`POST /api/tracks/{id}/render`: 1–5 вариантов, seed, `QA_STRICT`) и `Ctrl+Enter`.
  Активные джобы отслеживаются через `watchJob` (SSE + polling), отображаются прогресс и
  стадия; джобу можно отменить (`POST /api/jobs/{id}/cancel`). После завершения видны
  варианты с QA-статусом и score, а `manifest` из результата передаётся в `onManifest`.
- **QA** — отчёт выбранного варианта (`GET /api/renders/{job}/qa`): статус и score, счётчики
  pass/warn/fail, превью mp4, контактный лист (`GET /api/renders/{job}/contact-sheet`),
  метрики `RenderManifest`, карточки проверок с `metric`/`expected`/`threshold`/`message`,
  кнопки перехода к исправлению (Lyrics/Style/Footage) и блок **Экспорт**: скачивание ZIP
  (`GET /api/renders/{job}/export`), Google Drive (`POST .../export/drive`) и Telegram
  (`POST .../export/telegram`). Галочка `QA_STRICT` блокирует экспорт при QA-статусе `fail`
  и на клиенте, и на бэкенде (в запрос передаётся `strict`).
- **Promo** — промо-план трека (`GET /api/tracks/{id}/promo`) и генерация
  (`POST /api/tracks/{id}/promo/generate`, площадки Reels/Shorts/TikTok): хук, подпись,
  идея съёмки, стратегия, `moment_analysis` и валидация `schema/rules/critic`; тексты можно
  копировать в буфер обмена. План сохраняется в `tracks/{id}/promo_plan.json` и попадает в
  ZIP-экспорт рендера. Панель также показывает `meta` (`source`, `provider`, `model` и шаги
  `moment_analyst → promo_producer → plan_critic`): если на сервере включён Ollama, план
  проходит цепочку скиллов, проверку правил и ревизию по замечаниям критика; при ошибке LLM
  или отключённом провайдере сохраняется валидный детерминированный план, а метаданные
  попыток пишутся в `tracks/{id}/promo_meta.json`.

В mock-режиме (`VITE_EDITOR_MOCK=1`) очередь, QA-отчёты (включая SVG-контактный лист) и
промо-план генерируются локально, сетевые запросы не отправляются, ZIP/Drive/Telegram
имитируются уведомлением. `QA_STRICT` и статусы джобов доступны и в демо-режиме.

## Карта файлов

```text
web/src/editor/
  EditorWorkspace.tsx   # точка входа (props: projectId, manifest, onClose, onManifest, onChanged?)
  LrcStudio.tsx         # M3 LRC Studio (строки, play/seek, импорт/экспорт, флаги)
  lyricsApi.ts          # типы и вызовы /api/tracks/{id}/lyrics*
  MediaBin.tsx          # медиа-бин: аудио, видео-пул, анализ, флаги, шрифты
  StoryboardPanel.tsx   # storyboard/EDL: авто-план, перегенерация, сцены
  StylePanel.tsx        # Style & Fonts: пресеты, шрифты, редактор стиля
  RenderPanel.tsx       # M5 Render Queue: запуск, варианты, прогресс, отмена, QA_STRICT
  QaPanel.tsx           # M5 QA-отчёт, контактный лист, метрики проверок, экспорт
  PromoPanel.tsx        # M5 промо-план: генерация, валидация, копирование
  useRenderQueue.ts     # M5 хук очереди рендера: jobs, watchJob, отчёт QA, запуск/отмена
  editorApi.ts          # M4-M5 API-клиент: footage, EDL, preview, fonts, presets, render, QA, promo, export
  adapter/              # EditorDataSource: live-адаптер и выбор mock/live
  mock/editorMock.ts    # демо-данные для mock-режима (включая рендер, QA, промо)
  editor.css            # стили редактора (.editor-*)
  README.md             # эта памятка
```
