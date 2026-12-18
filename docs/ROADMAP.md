# AI Content Factory Studio — Roadmap

Версия: 0.2  
Связанные документы: `PRODUCT_SPEC.md`, `ARCHITECTURE.md`, `DATA_MODEL.md`, `DECISIONS.md`

---

## 1. Принцип планирования

Каждый milestone должен давать **проверяемый результат**, а не «половину всего».  
После каждого этапа есть:

- демо-сценарий;
- автотесты;
- acceptance criteria;
- обновлённая документация.

Оценки ориентировочные для одного разработчика с сильным AI-ассистом.  
Реальные сроки зависят от UI-объёма и Google OAuth verification.

---

## 2. Обзор этапов

| Milestone | Название | Результат | Оценка |
|---|---|---|---|
| M0 | Foundations | Каркас репозитория, CI, контракты, тестовые фикстуры | 3–5 дней |
| M1 | Auth + Drive + Projects | Вход, полный Drive, папка проекта, манифест, storage dashboard | 1–2 недели |
| M2 | Import + Analysis | Импорт, BPM/доли/секции, E2 + жанр/настроение, правка | 1.5–2 недели |
| M3 | LRC Studio | E1 + генерация LRC, редактор, нормализация, экспорт | 2–3 недели |
| M4 | Footage + Style + EDL | Пул, авто-план, шрифты, EDL, real-time preview + fallback | 2–3 недели |
| M5 | Render + QA + Promo | Рендер, QA, промо-план, экспорт, Telegram | 2–3 недели |
| M6 | Packaging + Onboarding | Упаковка, первый запуск, диагностика, docs | 1–2 недели |
| M7 | Cloud / Multi-user | Postgres, Redis, шаринг, квоты | после MVP |

**MVP = M0–M6.**

### Параллельный UI-трек

С M3 UI редактора (CapCut-style Pro mode) разрабатывается параллельно бэкенду: `@Himax94`
ведёт `web/src/editor/**` через короткоживущие PR в `main`, используя mock-адаптер по
контрактам `app/contracts/**` и `docs/DATA_MODEL.md`, пока эндпоинты M3–M5 ещё не готовы.
Границы, API-цели, фазы и Definition of Done — `docs/EDITOR_UI_CONTRACT.md`; процесс — `CONTRIBUTING.md`.
Бэкенд-задачи milestone'ов ниже остаются за `@vladlystsov`; после появления API UI переключается
с mock на live без переписывания компонентов.

---

## 3. M0 — Foundations

### Задачи
- Разделить репозиторий:
  ```text
  app/            # FastAPI + domain + workers
  web/            # React + Vite
  skills/         # LLM-скилы
  tests/
  docs/
  ai-content-factory/  # текущий CLI (референс)
  ```
- Вынести общие контракты в `app/contracts/` (Pydantic).
- Настроить:
  - `ruff`, `mypy`, `pytest`;
  - ESLint/Prettier для фронтенда;
  - GitHub Actions (lint, test, build).
- Создать тестовые фикстуры:
  - синтетический клик-трек (120 BPM, известные биты);
  - 2–3 цветных клипа;
  - тестовый LRC;
  - тестовый `project.json`.
- Зафиксировать `schema_version = 1` для всех JSON.
- Написать `docs/` (этот набор).
- Завести `docs/EVALUATIONS.md` и фикстуры для E1–E4.

### Acceptance
- `pytest` проходит на пустом каркасе.
- `npm run build` собирается.
- CI зелёный.
- Фикстуры генерируются командой.

---

## 4. M1 — Auth + Drive + Projects

### Задачи
- Google OAuth 2.0 + PKCE:
  - web redirect;
  - desktop loopback (если нужно).
- Модели `users`, `sessions`, `oauth_tokens`, `workspaces`, `projects`.
- Шифрование refresh token.
- Google Drive (полный `drive` scope, Testing mode):
  - создать `AI Content Factory`;
  - создать папку проекта;
  - загрузить/скачать `project.json`;
  - list/changes для файлов, добавленных вручную;
  - resumable upload;
  - `about.get` для квоты.
- `DriveClient` с режимами `full` и `file`.
- `ProjectManifest` + `revision` + `device_id`.
- Dashboard:
  - список проектов;
  - создание проекта;
  - storage bar;
  - статус синхронизации.
- Диагностика окружения (FFmpeg, GPU, диск).

### Acceptance
- Пользователь входит через Google (полный `drive` scope).
- Создаёт проект; в Drive появляется папка и `project.json`.
- Приложение видит файл, положенный в папку вручную.
- Проект открывается после перезапуска.
- Storage dashboard показывает квоту и размер проекта.
- Токены не попадают во фронтенд/логи.

---

## 5. M2 — Import + Analysis

### Задачи
- Импорт аудио/видео:
  - upload через API;
  - hash, dedupe;
  - ffprobe;
  - локальный кэш.
- **E2 (сначала):** сравнить CLAP zero-shot и специализированный permissive-классификатор на внутреннем датасете; зафиксировать выбор в `EVALUATIONS.md`.
- Анализ трека:
  - BPM, beat grid, downbeats;
  - key/mode;
  - energy curve;
  - sections;
  - genre/mood (победитель E2);
  - vocal presence.
- `TrackAnalysis` JSON + версия моделей.
- UI:
  - карточка трека;
  - график энергии/секций;
  - правка BPM/key/genre/mood;
  - «Переанализировать».
- Job queue + SSE прогресс.

### Acceptance
- Для тестового трека BPM ±2%, доли и секции отображаются.
- E2 завершён: выбранная модель top-3 ≥ 0.75, лицензия проверена.
- Жанр/настроение с confidence, редактируются.
- `track_analysis.json` сохраняется и переиспользуется.
- Анализ не блокирует UI.

### Статус (2026-12-17)
- Реализовано и покрыто тестами: upload + SHA-256 + dedupe + локальный кэш + ffprobe (с fallback на
  stdlib `wave` для WAV), `assets`/`tracks`/`jobs` (миграция `0002_m2_import`), офлайн-анализ
  (BPM, beat grid, downbeats, key/mode, energy curve, sections, genre/mood, vocal presence,
  `TrackAnalysis` + версии моделей, `track_analysis.json`), очередь задач с SSE-прогрессом и отменой,
  UI карточки трека (график энергии/секций, правка BPM/key/genre/mood, «Переанализировать»).
- Открыто: **E2** — харнесс `scripts/evaluate_genre_mood.py` готов, но реальный датасет 40–60 треков
  и веса CLAP не прогнаны; временный default — `heuristic-v1`. Детали — `docs/EVALUATIONS.md §3`.

---

## 6. M3 — LRC Studio

### Задачи
- Генерация LRC на весь трек:
  - faster-whisper large-v3;
  - word timestamps;
  - line segmentation;
  - beat snapping.
- Импорт:
  - `.lrc` (simple/enhanced);
  - `.txt` (forced alignment);
  - `.srt`.
- **E1 (сначала):** сравнить `stable-ts` и `WhisperX` + русская wav2vec2-модель; зафиксировать выбор в `EVALUATIONS.md`.
- Forced alignment:
  - выбранный по E1 инструмент;
  - русская wav2vec2-модель;
  - интерфейс `Aligner` с fallback.
- `LyricsDocument` + `LyricsLine` + `LyricsWord`.
- LRC-редактор:
  - волна, строки, активная строка;
  - drag границ, split/merge, nudge, tap sync;
  - snap to beat;
  - undo/redo;
  - loop playback.
- Нормализация:
  - пробелы, кавычки, тире, zero-width;
  - служебные пометки;
  - растяжения (`а-а-а`, `ооо`);
  - словарь + whitelist;
  - reading speed, длина строки, дубли.
- Экспорт `.lrc`, `.ass`, `.srt`.
- `LyricsFragment` для выбранного окна.

### Acceptance
- E1 завершён: MAE строк ≤ 150 мс, MAE слов ≤ 120 мс.
- LRC генерируется и редактируется.
- Экспорт валиден и импортируется обратно.
- Для фрагмента используются только строки, пересекающие его.
- Нет «сжатия» всего текста в 18 секунд.
- Флаги проблем отображаются и фильтруются.

### Статус (2026-12-17)
- UI-трек стартует параллельно: каркас `web/src/editor/**` подключён в карточке проекта, контракт
  и порядок PR — `docs/EDITOR_UI_CONTRACT.md`. LRC Studio и последующие панели разрабатываются на
  mock-данных до готовности lyrics API.

---

## 7. M4 — Footage + Style + EDL

### Задачи
- Пул футажей:
  - загрузка;
  - превью;
  - анализ (shot detection, motion, brightness, color, faces).
- Авто-план:
  - подбор под mood/energy/BPM;
  - diversity;
  - variants;
  - seed.
- Storyboard:
  - thumbnails;
  - lock/swap/exclude/trim;
  - regenerate.
- Шрифты:
  - bundled OFL;
  - upload;
  - Cyrillic check;
  - preview.
- Стили:
  - hook/lyrics/caption;
  - safe zones;
  - ASS generation.
- EDL:
  - JSON-контракт;
  - компилятор;
  - версии.
- **E3 (spike): real-time preview**
  - React Canvas + пул `<video>` + WebAudio как мастер-часы;
  - 540p-прокси-клипы;
  - субтитры из тех же `subtitle_events`, что и финальный рендер;
  - замер FPS, A/V drift, seek latency.
- Fallback: proxy-превью (низкое разрешение, быстрый рендер, кнопка «Обновить превью»).

### Acceptance
- Авто-план даёт 2 варианта без повторов (если хватает клипов).
- Пользователь меняет клип и видит обновлённый storyboard.
- Шрифт с кириллицей выбирается и применяется.
- EDL сохраняется и воспроизводится.
- E3: либо real-time ≥ 24 FPS и drift ≤ 1 кадр за 20 сек, либо решение о fallback зафиксировано в `EVALUATIONS.md`.
- Fallback proxy-превью появляется ≤ 5 сек.

---

## 8. M5 — Render + QA + Promo

### Задачи
- Рендер:
  - EDL → FFmpeg;
  - точные кадры, CFR;
  - keyframes на катах;
  - `h264_nvenc` → CPU fallback;
  - аудио fade/loudness;
  - ASS burn-in.
- `render_manifest.json`.
- QA:
  - media probe;
  - scene-vs-cut;
  - audio onsets;
  - ASS parser + reading speed;
  - black/freeze/crop/signalstats;
  - OCR (P1);
  - vision LLM (P1).
- QA panel:
  - статус;
  - метрики;
  - график;
  - контактный лист;
  - «Исправить».
- Промо-план:
  - skills framework;
  - moment analyst;
  - promo producer;
  - plan critic;
  - validation/retry.
- Экспорт:
  - Drive;
  - Telegram;
  - скачивание.
- `QA_STRICT` gate.

### Acceptance
- 2 варианта 1080×1920, H.264 + AAC, длительность ±1 кадр.
- QA scene-vs-cut: max ≤ 100 мс, mean ≤ 50 мс.
- Нет чёрных кадров/фризов; аудио без провалов.
- `render_manifest` воспроизводим.
- Промо-план валиден по схеме и правилам.
- При fail и `QA_STRICT=true` экспорт блокируется.

---

## 9. M6 — Packaging + Onboarding

### Задачи
- Упаковка (Windows MVP):
  - локальный сервер + браузер (Edge/Chrome);
  - затем `pywebview` + `PyInstaller`;
  - `Tauri` не обязателен.
- Первый запуск:
  - welcome;
  - Google login;
  - выбор папки;
  - диагностика;
  - создание проекта.
- Настройки:
  - модели;
  - FFmpeg;
  - GPU/CPU;
  - кэш;
  - язык.
- Документация:
  - установка;
  - troubleshooting;
  - лицензии.
- Логи и экспорт диагностики.

### Acceptance
- Новый пользователь проходит onboarding без чтения документации.
- Диагностика показывает, чего не хватает.
- Приложение запускается на чистой машине по инструкции.

### Реализовано (2026-12-18)
- Onboarding-мастер первого запуска в UI: старт → аккаунт/Drive → папка → диагностика с
  повторной проверкой и подсказками → первый проект; «Пропустить» и повторный запуск из настроек.
- Раздел «Настройки»: видеокодер (`auto|nvenc|libx264`), `QA_STRICT`, LLM-провайдер/модель/Ollama
  URL, язык промо-текстов; локальные переопределения в `workspace/settings.local.json`
  применяются без перезапуска, сбрасываются к `.env`; очистка кэша.
- Диагностика: FFmpeg/ffprobe, NVIDIA GPU, `h264_nvenc`, workspace, кэш, Google OAuth, ключ
  шифрования, Ollama/LLM, Telegram; экспорт ZIP с логами, диагностикой и безопасными настройками.
- Логи: `workspace/logs/acf.log` с ротацией; access-лог без query string и заголовков.
- Упаковка MVP: `scripts/setup.ps1` / `setup.bat` (чистая машина), `scripts/run.ps1` / `run.bat` /
  `run_app.py` (локальный сервер + браузер).
- Desktop slice: `app/desktop.py` + `pywebview`/WebView2 окно (`-Window`), `scripts/build_windows.ps1`
  и `packaging/acf_studio.spec` собирают Windows-бандл PyInstaller (`dist/ACF Studio/ACF Studio.exe`);
  пути к `web/dist`, `skills`, `migrations`/`alembic.ini` работают и в frozen-режиме; smoke-test
  собранного бандла на чистой копии папки прошёл (`/api/health`, UI, diagnostics, settings auth).
- Документация: `docs/INSTALL.md` (установка, окно/бандл, настройки, лицензии), `docs/TROUBLESHOOTING.md`.

---

## 10. M7 — Cloud / Multi-user (после MVP)

### Задачи
- PostgreSQL, Redis, worker-контейнеры.
- Роли: owner/editor/viewer.
- Шаринг проектов.
- Квоты и биллинг (если нужно).
- Webhooks Drive.
- Аудит и админка.
- HTTPS/домен/OAuth verification.

### Acceptance
- Два пользователя работают с разными проектами.
- Шаринг проекта работает по ролям.
- Квоты соблюдаются.

---

## 11. Зависимости между этапами

```text
M0 -> M1 -> M2 -> M3 -> M4 -> M5 -> M6
                         \-> M7 (позже)
```

- M3 зависит от M2 (анализ/доли).
- M4 зависит от M3 (фрагмент/текст).
- M5 зависит от M4 (EDL).
- M6 зависит от M5 (стабильный сценарий).

---

## 12. Что делать в первую очередь (технический долг)

1. **Cut builder + точные кадры** — без этого любой GUI будет показывать «не в бит».
2. **LRC как центральный артефакт** — без этого текст снова сожмётся.
3. **QA-каркас** — без этого ошибки ищутся глазами.
4. **Project manifest** — без этого нет переносимости.
5. **Только потом** — красивый таймлайн и продвинутый AI.

---

## 13. Риски сроков

| Риск | Влияние | Мера |
|---|---|---|
| Google OAuth verification | задержка публичного релиза | личный MVP в Testing mode с полным `drive`; `drive.file` fallback; публичный релиз — отдельный этап |
| Сложность таймлайна | +2–3 недели | начать с storyboard + real-time spike; proxy-рендер как fallback |
| Real-time preview не тянет | разочарование в UX | критерии E3; fallback proxy-рендер не блокирует MVP |
| Alignment на русском | правки текста | E1 + LRC-редактор + пользовательский текст |
| Лицензии моделей | юридические риски | аудит кода и весов; permissive-модели; E2/E5 |
| GPU-разнообразие | падения рендера | CPU fallback, диагностика |
| Scope creep | срыв MVP | фиксированный non-goals список; Windows-only MVP |
