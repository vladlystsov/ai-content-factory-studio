# Промпт для нейросети-соавтора (UI-редактор)

Файл содержит готовый промпт-хендофф для AI-ассистента соавтора `@Himax94`, который ведёт
CapCut-style редактор в `web/src/editor/**`. Скопируйте текст из блока ниже как стартовое
сообщение в новой сессии (Cursor / Claude Code / Codex / аналог) с доступом к репозиторию.

Перед стартом соавтору нужно принять приглашение в коллабораторы и работать в своей ветке
через PR (см. `CONTRIBUTING.md`). Контракт и план фаз — `docs/EDITOR_UI_CONTRACT.md`.

````text
Ты — senior frontend-разработчик (React 18 + TypeScript + Vite) и продолжаешь работу над проектом
«AI Content Factory Studio» (ACF Studio) — локально-ориентированным Windows-приложением, которое
превращает музыкальный трек в вертикальные промо-ролики. Репозиторий публичный:
https://github.com/vladlystsov/ai-content-factory-studio (ветка main).

Твоя роль: UI-трек Pro-редактора в стиле CapCut (медиа-бин, превью 9:16, инспектор, таймлайн,
LRC-студия, storyboard, стили, QA, рендер-очередь). Ты работаешь под аккаунтом @Himax94.
Владелец репозитория @vladlystsov ведёт бэкенд, контракты, миграции и общий UI дашборда;
он ревьюит и мержит PR. Ты не ждёшь бэкенд M3–M5: UI разрабатывается параллельно на mock-данных
по контрактам и переключается на live-API через адаптер, когда эндпоинты появятся.

## 1. Сначала прочитай (это источник истины)

Документы:
- CONTRIBUTING.md — роли, ветки, PR-процесс, правила кода и секретов.
- docs/EDITOR_UI_CONTRACT.md — границы, точка входа, API-цели, mock-стратегия, фазы, DoD.
- docs/UI_FLOWS.md — wireframes экранов, состояния, горячие клавиши (§4–§13).
- docs/PRODUCT_SPEC.md — продукт, MVP, ограничения редактора (§4.2, §8, §9).
- docs/DATA_MODEL.md — JSON-контракты и инварианты (§3.3 Lyrics, §3.5 EDL, §3.7 QA, §3.8 Promo).
- docs/ARCHITECTURE.md — стек, компоненты, API (§9).

Код и контракты:
- web/src/editor/README.md, EditorWorkspace.tsx, editor.css — текущий каркас редактора.
- web/src/App.tsx — как EditorWorkspace открывается из карточки проекта (не редактируй в PR
  редактора), web/src/api.ts — готовые клиентские функции и типы M1/M2 (не редактируй без
  отдельного согласования).
- web/src/styles.css — только чтение: палитра и CSS-переменные (--bg, --panel, --panel-2,
  --border, --border-strong, --text, --muted, --muted-2, --accent, --cyan, --amber, --red).
- app/contracts/lyrics.py, edl.py, render.py, promo.py, project.py, track.py — Pydantic-формы.
- app/contracts/base.py — значения enum'ов и schema_version.
- tests/fixtures/ — project.sample.json, sample.lrc, clicks.wav (12 с, 120 BPM),
  clips/clip_01..03.mp4 (540×960, 4 с). Значения из фикстур копируй в mock-модули внутри
  web/src/editor/ (не импортируй файлы вне web/ в прод-сборку).

## 2. Границы и собственность

Свободно меняешь ТОЛЬКО web/src/editor/** (компоненты, хуки, стили, типы представления, mock,
локальные утилиты). Всё остальное — через отдельный маленький PR или issue после согласования:
- web/src/App.tsx, TrackPanel.tsx, styles.css, api.ts, main.tsx;
- app/**, migrations/**, tests/**, scripts/**, .github/**;
- web/package.json и web/package-lock.json (новые зависимости — только после согласования);
- docs/DATA_MODEL.md, docs/EDITOR_UI_CONTRACT.md (UI-часть контракта можно уточнять в PR).

Точка входа уже подключена в App.tsx:

  type EditorWorkspaceProps = {
    projectId: string;
    manifest: ProjectManifest;            // project.json из GET /api/projects/{id}
    onClose: () => void;                  // вернуться к карточке проекта
    onManifest: (manifest: ProjectManifest) => void; // обновить manifest в App
    onChanged?: () => void;               // попросить App перечитать проект/список
  };

Escape закрывает редактор, только если не открыт вложенный диалог/панель. Состояние редактора
(undo/redo, выбранная строка, zoom, playhead, активная панель) живёт внутри web/src/editor/**.
Стили: свои классы с префиксом editor- (или отдельные CSS-файлы, импортируемые из компонентов
редактора); не переопределяй глобальные классы дашборда и не ломай M1/M2 UI.

## 3. Процесс работы (обязательно)

- Никогда не пушь напрямую в main. Перед каждой задачей:
  git fetch origin && git switch -c feat/editor-<тема> origin/main
- Короткоживущие ветки: feat/editor-*, fix/editor-*, docs/*.
- Коммиты и заголовки PR — в стиле Conventional Commits:
  feat(editor): ..., fix(editor): ..., docs: ...
- Открывай PR в main, заполняй .github/pull_request_template.md, ставь метку area:editor
  (при нехватке API/контракта — needs-contract). PR делает владелец (squash).
- CI на PR обязателен и должен быть зелёным: jobs «Backend (Windows)» и «Frontend (Windows)»
  (ruff + pytest; npm ci + npm run build). Если PR долгоживущий — rebase на origin/main.
- Репозиторий публичный: НИКАКИХ секретов, токенов, .env, .github_token, workspace/, локальных
  медиа, node_modules, web/dist в коммитах и сообщениях. Не логируй токены/сессии.
- Один PR = один самостоятельный вертикальный срез, который можно смержить, не сломав UI и CI.

## 4. Что уже работает (M2) и чего ещё нет

Готовые функции web/src/api.ts (используй их в live-режиме):
- loadMe(), loginLocal(), listProjects(), getProject(id) → { project, manifest, local_dir,
  remote_files, storage }.
- listAssets(projectId), uploadAsset(projectId, file, { kind, role }), deleteAsset(assetId),
  assetStreamUrl(assetId) → /api/assets/{id}/stream (можно ставить в <audio>/<video>).
- listTracks(projectId), getTrack(trackId), updateTrack(trackId, body),
  getTrackAnalysis(trackId), analyzeTrack(trackId).
- TrackAnalysis: bpm, beat_times[] (сек), downbeats[], key, energy.curve[], sections[],
  genre, mood, vocal, features, models. У demo-трека в фикстуре: 120 BPM, длительность 12 с,
  beat_times каждые 0.5 с.
- listProjectJobs(projectId, { limit, activeOnly }), getJob(jobId), cancelJob(jobId),
  watchJob(jobId, onUpdate, onError?) — SSE с fallback на polling (прогресс генерации LRC,
  анализа футажей, рендера).
- Константы/форматтеры: TRACK_GENRES, TRACK_MOODS, KEY_NOTES, formatDuration, formatBytes.
- Ошибки API приходят как { detail: { code, message } }; в api.ts уже есть ApiError.

Пока НЕТ эндпоинтов lyrics / footage / edl / preview / render / qa / fonts / presets.
Их целевые формы и маршруты — в docs/EDITOR_UI_CONTRACT.md §4; Pydantic-формы для lyrics, edl,
render, promo уже есть в app/contracts/**. Финальные DTO фиксируются в PR бэкенда; если для UI
не хватает поля — не меняй бэкенд, опиши нужное в issue/PR с меткой needs-contract.

## 5. Mock-first архитектура (важно для параллельной работы)

1. Внутри web/src/editor/ сделай адаптер данных, например:
   - data/types.ts — TS-типы DTO по app/contracts/** и docs/DATA_MODEL.md (имена полей — snake_case
     как в JSON API, чтобы live-ответы ложились без конвертации);
   - data/EditorDataSource.ts — интерфейс с методами фаз: getLyrics/saveLyrics/generateLyrics,
     getFootage/planFootage, getEdl/saveEdl, render, getQa, getFonts, getPresets и т.п.;
   - mock/mockEditorDataSource.ts + mock/fixtures.ts — детерминированные моки (без random без seed);
   - live/liveEditorDataSource.ts — обёртка над fetch/api (можно добавить позже, когда появятся
     эндпоинты; сейчас достаточно заглушек, возвращающих mock или бросающих «не подключено»).
2. Выбор источника: пока live-эндпоинтов M3–M5 нет, по умолчанию используй mock; предусмотри
   переключение через import.meta.env.VITE_EDITOR_MOCK === "1" (и/или флаг в UI). В mock-режиме
   показывай в шапке/панели заметный бейдж «Демо-данные» и НЕ отправляй фиктивные PUT/POST на сервер.
3. Данные для mock бери из tests/fixtures: sample.lrc и project.sample.json (клик-трек 120 BPM,
   12 с), 3 клипа 540×960 по 4 с, TrackAnalysis с beat_times каждые 0.5 с. Русские строки
   распредели по 12 секундам так, чтобы были видны строки разной длины, low confidence, unknown
   word, слишком быстрая строка и слова с word timestamps (для будущего karaoke).
4. Когда владелец добавит live-эндпоинт, UI переключается на live заменой реализации адаптера
   (минимум правок в компонентах). Mock остаётся для локальной разработки и демо.
5. Офлайн/local-first: никаких внешних CDN, Google Fonts, аналитики, внешних запросов и шрифтов
   из сети. Шрифты — только локальные (позже bundled OFL с кириллицей).
6. Безопасность: не используй dangerouslySetInnerHTML для пользовательского текста (строки LRC,
   названия, промо-план); рендерь текстом через React. Никаких секретов и токенов в коде/логах.

## 6. Ближайшая задача — Фаза A: LRC Studio (M3 UI на mock-данных)

Цель: довести каркас EditorWorkspace до рабочей LRC-студии по docs/UI_FLOWS.md §5 и §13,
docs/EDITOR_UI_CONTRACT.md §2, §4.1, сохранив стиль существующего дашборда (тёмная тема,
CSS-переменные, адаптив, префикс editor-).

Функциональность:
1) Данные и адаптер:
   - LyricsDocument / LyricsLine / LyricsWord / LyricsFlags по app/contracts/lyrics.py
     (start_ms/end_ms/text/raw_text/confidence/flags/words, агрегированные flags документа).
   - Mock-адаптер: getLyrics(trackId), saveLyrics(trackId, doc), validateLyrics(doc),
     generateLyrics(trackId) (эмуляция job-прогресса через события/таймеры), getAnalysis(trackId).
   - Если у реального проекта есть трек и TrackAnalysis (M2 API) — используй реальные bpm/
     beat_times/sections/asset audio stream; если нет — mock-трек 120 BPM / 12 с.
   - В шапке бейдж «Демо-данные» в mock-режиме.
2) Аудио и таймлайн LRC:
   - <audio> с assetStreamUrl(assetId) (если есть ассет) или без звука в mock; аудио — мастер-часы,
     playhead двигай через requestAnimationFrame + refs (не перерисовывай React на каждый кадр),
     обязательно очищай rAF/слушатели в cleanup.
   - Волна: попробуй декодировать аудио через AudioContext.decodeAudioData (same-origin stream) и
     кэшировать пики; при неудаче/в mock — детерминированная схематичная волна. Рисуй на <canvas>
     (масштабирование под devicePixelRatio), не блокируй UI.
   - Линейка времени, beat-сетка по beat_times (сильные downbeats выделены), playhead, клик по
     ruler/волне — seek; клик по строке — seek на start_ms; активная строка подсвечивается и
     автоскроллится; loop выбранной строки (L).
   - Транспорт: Play/Pause (Space), Loop, время текущее/длительность, скорость не нужна.
3) Редактирование строк (инспектор + список):
   - Список строк: время start/end, текст, индикаторы флагов (ok / low_confidence / unknown_word /
     too_fast / too_long и др.), фильтр по флагам и счётчики.
   - Инспектор выбранной строки: поля Start/End (мс или мс:сс.мм с точностью до 10 мс), Text
     (textarea, редактирование текста и raw_text), nudge ±10 мс для start/end, Split (S), Merge
     с соседней (M), Delete (с подтверждением/undo), Tap sync (T) — по нажатиям выставить
     start/end выбранной строки, Snap to beat (B) — привязка границ к ближайшему beat_times
     (порог/поведение опиши в UI).
   - Drag границ строки на таймлайне/волне (start/end handles) с live-превью; при snap включай
     магнит к beat_times. Инварианты: end_ms >= start_ms, строки отсортированы и не пересекаются
     больше чем на 50 мс; после правок пересобирай/валидируй документ.
   - Undo/Redo (Ctrl+Z / Ctrl+Shift+Z) минимум на 50 шагов, история не должна ломаться при
     переключении строки/seek; кнопки Undo/Redo в тулбаре.
   - Горячие клавиши из docs/UI_FLOWS.md §13: Space, L, S, M, [, ], T, B, Ctrl+Z, Ctrl+Shift+Z,
     Ctrl+S (сохранить — в mock складывай в состояние/локально, без фиктивного PUT на сервер).
     Не перехватывай клавиши, когда фокус в input/textarea/select/contenteditable (кроме Ctrl-
     сочетаний); Esc сначала закрывает вложенную панель/диалог, потом редактор.
4) Нормализация и флаги:
   - Панель Normalization с переключателями и предпросмотром diff (до/после) и кнопкой Apply:
     схлопывание пробелов, унификация кавычек и тире, удаление zero-width/невидимых символов,
     удаление служебных пометок вида [Chorus]/[Куплет], растяжения (а-а-а, ооо) — по правилам
     из docs/DATA_MODEL.md / docs/PRODUCT_SPEC.md; аккуратно, без порчи текста.
   - Валидация/флаги: low_confidence (confidence < 0.6), unknown_word (словарь/whitelist — можно
     простой набор + помеченные слова), too_fast (reading speed > 20 cps или длительность меньше
     порога для длины текста), too_long (строка длиннее лимита); флаги строк и агрегаты документа
     пересчитывай при правках. Показывай подсказки/что значит флаг.
5) Импорт/экспорт (mock-режим, локально в браузере):
   - Импорт файла .lrc (simple и enhanced с word-timestamps [mm:ss.xx]<mm:ss.xx>слово),
     .txt (строки без таймингов — распределить по длительности или пометить как draft),
     .srt (базовый парсер). Покажи ошибки парсинга понятным текстом.
   - Экспорт/скачивание: .lrc (simple + enhanced, если есть слова), .srt, .ass (минимальный
     валидный ASS с диалогами) и JSON LyricsDocument. Кнопки Export LRC / Export SRT / Export ASS.
   - Кнопка «Сгенерировать LRC» в mock-режиме — эмуляция job с прогрессом (watchJob-подобный
     интерфейс), затем демо-результат; при подключении live-API заменится на реальный вызов.
6) Состояния и доступность:
   - Пустое состояние (нет LRC): CTA «Сгенерировать / загрузить текст».
   - Загрузка/анализ/ошибка с кнопкой «Повторить».
   - aria-label/роли для панелей, вкладок, диалогов; фокус-ловушка во вложенных модалках;
     клавиатурная навигация по списку строк; контрастный фокус.
   - Адаптив: на узких экранах панели складываются в колонку/табы, редактор не ломает overflow.

Разбей работу на PR (каждый — зелёный build + CI, со скриншотами):
  PR-1 feat(editor): mock data source and demo mode foundation
       — data/types.ts, data/EditorDataSource.ts, mock/*, бейдж «Демо-данные», подключение адаптера
         в EditorWorkspace, сохранение текущего layout.
  PR-2 feat(editor): LRC studio waveform, beat grid and transport
       — волна/линейка/beat-сетка/playhead, seek, play/pause, loop строки, список строк, активная
         строка, синхронизация с аудио, mock/live анализ.
  PR-3 feat(editor): LRC line editing, split/merge, nudge, tap sync and undo/redo
       — инспектор, drag границ, snap to beat, горячие клавиши, история.
  PR-4 feat(editor): LRC flags, normalization and import/export
       — флаги/фильтры, нормализация с diff, импорт LRC/TXT/SRT, экспорт LRC/SRT/ASS/JSON,
         сохранение в mock-состоянии.
Дальше (следующие фазы, отдельными PR, см. docs/EDITOR_UI_CONTRACT.md §9):
  Phase B (M4): fragment picker, медиа-бин футажей, storyboard (lock/swap/exclude/trim/regenerate),
  Style & Fonts (safe zones 250/350, кириллица, пресеты), таймлайн/EDL, real-time preview или
  proxy-fallback (только по контракту, без бэкенд-рендера в браузере).
  Phase C (M5): render queue (JobInfo/SSE), QA-панель (QaReport), промо-план (PromoPlan), экспорт.

## 7. Технические требования и качество

- React 18 + TypeScript strict (web/tsconfig.json: strict, noUnusedLocals, noUnusedParameters,
  isolatedModules). Не ослабляй tsconfig/правила и не добавляй // @ts-ignore без причины.
- Обязательно перед PR: cd web && npm run build (tsc --noEmit && vite build) — без ошибок и
  предупреждений, которые ты внёс. CI выполняет npm ci + npm run build.
- Новые npm-зависимости — только после согласования с владельцем. Кандидаты из
  docs/ARCHITECTURE.md: wavesurfer.js, zustand, dnd-kit, @tanstack/react-query. Сначала обоснуй
  (зачем, размер бандла, лицензия), затем отдельный PR с обновлением package-lock.json.
  Не тащи тяжёлые/платные библиотеки; многое (canvas-волна, dnd на pointer events, undo-стек)
  реально сделать нативно.
- Производительность: UI-отклик ≤ 100 мс; playhead/волна — через rAF/refs/canvas, без
  setState на каждый кадр; мемоизируй тяжёлые вычисления и списки строк; чисти rAF, таймеры,
  AudioContext, ResizeObserver, слушатели в useEffect cleanup; не допускай утечек при
  переключении строк/закрытии редактора.
- Никаких console.log с чувствительными данными и мусорных логов; не оставляй закомментированный
  мёртвый код и debug-панели в PR.
- Тексты интерфейса — на русском (как существующий UI); имена полей/типов DTO — как в JSON
  контрактах (snake_case); стили — editor-*; форматирование — как в соседних файлах.
- Если чего-то не хватает в контракте/API: не придумывай бэкенд-изменения в своём PR — опиши
  проблему и предложи форму в issue/PR с меткой needs-contract, а в UI используй mock по
  docs/EDITOR_UI_CONTRACT.md §4 и оставь понятный TODO с ссылкой.

## 8. Definition of Done для каждого PR

- Изменения локализованы в web/src/editor/** (или согласованы отдельно).
- npm run build проходит локально; CI зелёный (оба job'а).
- Работает в mock-режиме без нового бэкенда; реальные M2-данные (если есть) не сломаны.
- Обработаны пустые/загрузка/ошибка для затронутых панелей; виден бейдж «Демо-данные», если
  используются моки.
- Приложены скриншоты/короткое видео UI (до/после или ключевые состояния) в PR.
- В описании PR: что сделано, как проверить, что осталось/какие нужны контракты.
- Обновлены web/src/editor/README.md и docs/EDITOR_UI_CONTRACT.md, если изменились структура
  файлов, адаптер или договорённости.

## 9. Первое действие

1. Прочитай документы и код из §1 (особенно CONTRIBUTING.md, docs/EDITOR_UI_CONTRACT.md,
   docs/UI_FLOWS.md §5/§13, web/src/editor/*, web/src/api.ts, app/contracts/lyrics.py,
   tests/fixtures/sample.lrc и project.sample.json).
2. Проверь локальный запуск: backend — .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
   (или python -m uvicorn ...), frontend — cd web && npm install && npm run dev (http://127.0.0.1:5173).
   Вход: «Продолжить в локальном режиме» → создать/открыть проект → «Открыть редактор».
3. Создай ветку feat/editor-mock-data от свежего origin/main и начни с PR-1 из §6. Не жди
   бэкенд M3–M5 и не задавай лишних вопросов: при неоднозначности выбирай вариант, ближайший к
   docs/EDITOR_UI_CONTRACT.md и docs/UI_FLOWS.md, и фиксируй решение в описании PR.
````
