# AI Content Factory Studio

Локально-ориентированное приложение для превращения трека в промо-ролики: анализ, LRC-студия,
футажи под бит, точный рендер и программный QA.

Репозиторий содержит:

1. **`app/`, `web/`, `skills/`, `migrations/`** — новая версия продукта (ACF Studio): FastAPI + React, контракты, скилы.
2. **`ai-content-factory/`** — текущий рабочий CLI-пайплайн (референс для переноса логики).
3. **`docs/`** — ТЗ, архитектура, модель данных, UI, roadmap и протоколы экспериментов.

## Документы

- [Product Spec](docs/PRODUCT_SPEC.md) — что делаем, для кого, экраны, MVP, критерии приёмки.
- [Install](docs/INSTALL.md) — установка на чистую машину Windows, настройки, первый запуск.
- [Troubleshooting](docs/TROUBLESHOOTING.md) — частые проблемы и их решение.
- [Architecture](docs/ARCHITECTURE.md) — стек, компоненты, потоки данных, Google Drive, безопасность.
- [Data Model](docs/DATA_MODEL.md) — БД, JSON-контракты, LRC, EDL, QA-отчёт.
- [UI Flows](docs/UI_FLOWS.md) — карта экранов, wireframes, состояния, горячие клавиши.
- [Evaluations](docs/EVALUATIONS.md) — эксперименты: alignment, жанр, real-time preview, Drive, бесплатность стека.
- [Roadmap](docs/ROADMAP.md) — этапы, оценки, зависимости.
- [Editor UI Contract](docs/EDITOR_UI_CONTRACT.md) — границы UI-трека редактора, API, mock-стратегия, фазы.
- [Editor AI Prompt](docs/EDITOR_AI_PROMPT.md) — готовый промпт для нейросети-соавтора редактора.
- [Contributing](CONTRIBUTING.md) — роли, ветки, PR-процесс, правила кода и безопасности.
- [Decisions](docs/DECISIONS.md) — принятые решения (ADR) и открытые вопросы.
- [AI Handoff Prompt](docs/AI_HANDOFF_PROMPT.md) — готовый промпт для передачи проекта другой нейросети.

## Статус

- **M0 Foundations — готово:** каркас `app/` + `web/`, контракты, LRC-парсер, beat-aligned cut builder,
  фикстуры, тесты, CI, декларативные LLM-скилы.
- **M1 Auth + Drive + Projects — готово (код и автотесты; реальный Google OAuth требует ваших credentials):**
  Google OAuth 2.0 + PKCE, зашифрованные токены, сессии, SQLite + Alembic, Google Drive (папка
  `AI Content Factory`, папка проекта, `project.json`, resumable upload, `changes`, `about.get`),
  режимы `full` и `file`, проекты с ревизиями и разрешением конфликтов, storage dashboard, локальный режим.
- **M2 Import + Analysis — реализовано (код и автотесты; E2 требует реального датасета и весов CLAP):**
  загрузка ассетов (multipart, SHA-256, dedupe, локальный кэш, ffprobe с fallback на WAV), треки,
  офлайн-анализ (BPM, beat grid, downbeats, тональность, кривая энергии, секции, жанр/настроение,
  наличие вокала, `TrackAnalysis` + версии моделей, `track_analysis.json`), очередь задач с
  SSE-прогрессом и отменой, UI карточки трека (график энергии/секций, правка BPM/key/genre/mood,
  «Переанализировать»).
- **Редактор (CapCut-style Pro mode) — параллельный UI-трек, каркас готов:** полноэкранная
  рабочая область `web/src/editor/**` открывается кнопкой «Открыть редактор» в карточке проекта
  (медиа-бин, превью 9:16, инспектор, таймлайн). Ведёт `@Himax94` в `web/src/editor/**` через PR;
  контракт и план фаз — `docs/EDITOR_UI_CONTRACT.md`, правила — `CONTRIBUTING.md`. Пока панели
  наполняются на mock-данных, по мере готовности API M3–M5 переключаются на live.
- CLI-пайплайн `ai-content-factory/` реализован и проверен на реальном треке.
- **M3 LRC Studio — готово:** импорт/экспорт LRC и ASS, редактирование строк и слов, валидация,
  LRC-студия в редакторе.
- **M4 Footage + Style + EDL — готово:** футажи, сториборд под бит, стили/шрифты, превью-прокси,
  EDL и монтаж в редакторе.
- **M5 Render + QA + Promo — готово:** FFmpeg-рендер 1080×1920 CFR (`h264_nvenc` → `libx264`),
  `render_manifest.json`, детерминированный QA (включая scene-vs-cut), контактный лист, экспорт
  ZIP / Drive / Telegram с `QA_STRICT`-гейтом, промо-план (детерминированный + опциональная
  цепочка LLM-скиллов `moment_analyst → promo_producer → plan_critic`), вкладки Render/QA/Promo
  в редакторе.
- **M6 Packaging + Onboarding — готово:** мастер первого запуска
  (аккаунт → папка → диагностика → первый проект), настройки в UI (кодер, `QA_STRICT`, LLM, язык)
  с хранением в `workspace/settings.local.json`, расширенная диагностика, кэш, файловые логи и
  экспорт диагностики ZIP, скрипты запуска `scripts\setup.ps1` / `scripts\run.ps1`, десктопное
  окно через `pywebview`/WebView2 (`scripts\run_app.py -Window`) и Windows-бандл PyInstaller
  (`scripts\build_windows.ps1`), документация `docs/INSTALL.md` и `docs/TROUBLESHOOTING.md`.
- Открытый хвост M2: **E2** (жанр/настроение) — харнесс `scripts/evaluate_genre_mood.py` готов,
  но реальный размеченный датасет 40–60 треков и веса CLAP не прогнаны; временный default —
  офлайн-эвристика `heuristic-v1`. Подробности и инструкция прогона — `docs/EVALUATIONS.md §3`.

## Быстрый старт (ACF Studio)

Требования: Windows 10/11, Python 3.11+, Node.js 20+. FFmpeg/ffprobe нужны для импорта и анализа
не-WAV аудио и видео; WAV анализируется офлайн без FFmpeg (stdlib `wave` + встроенный DSP).

```powershell
# Быстрый путь: venv + зависимости + .env + сборка фронтенда
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# Запуск локального сервера и браузера (или scripts\run.bat)
powershell -ExecutionPolicy Bypass -File scripts\run.ps1
# открыть http://127.0.0.1:8000
```

Подробная инструкция — [docs/INSTALL.md](docs/INSTALL.md), решение проблем —
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

```powershell
# Backend
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check app tests scripts migrations

# API (из корня репозитория)
uvicorn app.main:app --reload
# http://127.0.0.1:8000/api/health

# Frontend: production-сборка раздаётся FastAPI из web/dist
cd web
npm install
npm run build
# открыть http://127.0.0.1:8000

# Либо dev-режим (второй терминал): Vite проксирует /api и /auth на :8000
npm run dev
# http://127.0.0.1:5173

# Фикстуры (клик-трек 120 BPM, клипы, LRC, project.json)
python scripts/generate_fixtures.py
```

### Локальный режим (без Google)

Без настройки Google можно нажать «Продолжить в локальном режиме»: проекты создаются и открываются
локально в `workspace/<user_id>/projects/<project_id>/project.json` (папка `workspace/` в `.gitignore`).
Локальный режим отключается `ACF_LOCAL_MODE_ENABLED=false`.

### Подключение Google Drive (OAuth, Testing mode)

1. В [Google Cloud Console](https://console.cloud.google.com/) создайте проект и включите **Google Drive API**.
2. **OAuth consent screen**: тип External, режим **Testing**, добавьте свой Google-аккаунт в Test users.
3. **Credentials → Create Credentials → OAuth client ID → Web application**.
   Authorized redirect URI: `http://127.0.0.1:8000/auth/google/callback`.
4. Скопируйте `.env.example` в `.env` и заполните:
   ```dotenv
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   GOOGLE_REDIRECT_URI=http://127.0.0.1:8000/auth/google/callback
   DRIVE_SCOPE=full
   ```
5. Перезапустите backend и откройте `http://127.0.0.1:8000`, нажмите «Войти через Google».

Важно:
- В Testing mode Google обычно ограничивает refresh token 7 днями. Когда токен перестаёт обновляться,
  приложение не падает: `/api/me` и storage dashboard показывают `reauth_required`, а UI предлагает
  «Войти снова». Локальные проекты при этом сохраняются.
- `DRIVE_SCOPE=file` — ограниченный fallback (`drive.file`): приложение видит только созданные им файлы.
- Токены хранятся зашифрованными (Fernet): ключ берётся из `TOKEN_ENCRYPTION_KEY` или генерируется в
  `workspace/.token_key`. В API и логи токены не попадают; сессии — HttpOnly-cookie.
- `project.json` синхронизируется в `<DRIVE_ROOT_FOLDER>/<slug>__<project_id>/`; при каждом изменении
  растёт `revision`, предыдущая версия остаётся в `project.json.bak`, конфликт ревизий сохраняется как
  `project.conflict.<timestamp>.json` локально и в Drive.

### M1 API (кратко)

- `GET /auth/google/login` → Google consent (PKCE), `GET /auth/google/callback` → сессия + редирект.
- `POST /api/auth/local`, `POST /api/auth/logout`, `GET /api/me`, `GET /api/settings`.
- `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{id}`, `POST /api/projects/{id}/sync`.
- `POST /api/drive/refresh` — поиск новых папок проектов в Drive + `changes.list`.
- `GET /api/storage`, `GET /api/projects/{id}/storage`, `GET /api/diagnostics`, `GET /api/meta`.

### M2 API (кратко)

- `POST /api/projects/{id}/assets` — multipart-загрузка (`file`, опционально `kind`, `role`): SHA-256,
  dedupe в рамках проекта (повторный файл возвращает существующий ассет с `deduped: true`), кэш
  `workspace/cache/<sha256>`, файл проекта — в `workspace/<user>/projects/<project>/<kind>/`.
- `GET /api/projects/{id}/assets`, `DELETE /api/assets/{id}`, `GET /api/assets/{id}/stream`.
- `POST /api/projects/{id}/tracks` (`asset_id`), `GET /api/projects/{id}/tracks`, `GET /api/tracks/{id}`.
- `POST /api/tracks/{id}/analyze` — ставит задачу `analyze_track` (повторный вызов возвращает активную
  задачу; выполняется в фоне), `GET /api/tracks/{id}/analysis` — `TrackAnalysis` из БД или
  `tracks/<track_id>/track_analysis.json`.
- `PATCH /api/tracks/{id}` — ручная правка BPM, тональности, жанра, настроения и др.; обновляет БД,
  `track_analysis.json` и `project.json` (растёт `revision`).
- `GET /api/projects/{id}/jobs`, `GET /api/jobs/{id}`, `GET /api/jobs/{id}/events` (SSE),
  `POST /api/jobs/{id}/cancel`.

### M6 API (кратко)

- `GET /api/settings/effective` — действующие настройки, локальные переопределения, источники
  (`env`/`override`) и возможности (без секретов).
- `PUT /api/settings` — частичное обновление (`null` сбрасывает поле к `.env`);
  `POST /api/settings/reset` — сброс всех локальных переопределений.
- `GET /api/settings/cache`, `POST /api/settings/cache/clear` — размер и очистка `workspace/cache`.
- `GET /api/settings/logs?lines=200` — хвост `workspace/logs/acf.log`;
  `GET /api/settings/logs/export` — ZIP с логами, диагностикой и безопасными настройками.
- Расширенная `GET /api/diagnostics`: FFmpeg/ffprobe, NVIDIA, `h264_nvenc`, workspace, кэш,
  Google OAuth, ключ шифрования, Ollama/LLM, Telegram.

Переменные M2: `ACF_GENRE_CLASSIFIER=heuristic|clap`, `ACF_MAX_UPLOAD_BYTES` (по умолчанию 512 MiB),
`ACF_JOBS_INLINE=false`, `ACF_JOB_POLL_INTERVAL=0.25`. Для `clap` — опциональный
`pip install -r requirements-ml.txt` (тяжёлые `laion-clap`/`torch`, не ставятся в CI; без них
анализатор откатывается на эвристику). Харнесс E2: `scripts/evaluate_genre_mood.py --dataset ...`.
Разметка E2-датасета: откройте `tools/dataset_labeler.html` в Edge/Chrome (статическая страница без
сборки и сервера), выберите папку датасета и добавляйте треки — результат `dataset.e2.json` подаётся
в харнесс E2.

## Структура

```text
app/
  main.py                     # FastAPI app: миграции, роутеры, mounted web/dist
  config.py                   # pydantic-settings (.env, ACF_* и GOOGLE_*/DRIVE_*)
  api/
    routes.py                 # /api/health, /api/diagnostics, /api/meta
    auth_routes.py            # Google OAuth, локальный вход, /api/me, /api/settings
    project_routes.py         # проекты, sync, drive refresh, storage
    asset_routes.py           # загрузка/список/stream/удаление ассетов (M2)
    track_routes.py           # треки, анализ, ручная правка (M2)
    job_routes.py             # задачи, SSE-прогресс, отмена (M2)
    deps.py, errors.py        # DI и единый формат ошибок {code, message}
  auth/google.py, service.py  # OAuth 2.0 + PKCE, refresh, revoke, сессии
  security/crypto.py          # Fernet-шифрование токенов, ключ в workspace
  security/sessions.py        # session token, SHA-256, PKCE
  db/models.py, base.py       # SQLAlchemy 2: users, sessions, tokens, workspaces, projects, assets, tracks, jobs
  db/migrate.py               # alembic upgrade head при старте
  drive/client.py             # GoogleDriveClient (REST v3, resumable upload, changes, about)
  drive/service.py            # токены → авторизованные Drive-клиенты, reauth_required
  projects/service.py         # project.json, ревизии, конфликты, discovery, storage, mutate_manifest
  assets/service.py           # upload, SHA-256, dedupe, кэш, ffprobe, удаление (M2)
  tracks/service.py, handler.py  # треки, сохранение/переиспользование анализа, job analyze_track
  analysis/                   # офлайн-анализ: DSP/FFT, BPM, доли, тональность, секции, жанр/настроение, вокал
  jobs/queue.py, runtime.py, service.py  # JobQueue (inline/local thread), JobRuntime, статусы, SSE
  media/probe.py, audio_io.py, tools.py  # ffprobe (fallback WAV), декодирование в mono PCM, поиск FFmpeg
  contracts/                  # Pydantic-контракты всех JSON-артефактов
  lyrics/lrc.py               # simple/enhanced LRC парсер и экспорт
  media/cut_builder.py        # каты по битам + квантование к кадрам
  services/diagnostics.py     # проверка FFmpeg, GPU, кодировщика, workspace, кэша, OAuth, LLM, Telegram
  services/settings_store.py  # локальные переопределения settings.local.json
  services/logs.py            # файловый лог с ротацией и экспорт диагностики ZIP
migrations/                   # Alembic (0001_m1_init, 0002_m2_import)
alembic.ini
web/                          # React + Vite + TypeScript (Dashboard, трек-панель, onboarding, настройки)
  src/Onboarding.tsx          # мастер первого запуска (M6)
  src/SettingsPanel.tsx       # настройки, кэш, логи, экспорт диагностики (M6)
  src/editor/                 # CapCut-style Pro-редактор (UI-трек @Himax94, см. docs/EDITOR_UI_CONTRACT.md)
skills/                       # SKILL.md + schema.json + examples.json
scripts/generate_fixtures.py
scripts/setup.ps1, setup.bat  # установка на чистую машину (M6)
scripts/run.ps1, run.bat, run_app.py  # запуск локального сервера + браузер/окно (M6)
scripts/build_windows.ps1, build_windows.bat  # сборка Windows desktop-бандла (M6)
scripts/desktop_app.py        # entrypoint для PyInstaller
scripts/evaluate_genre_mood.py  # E2-харнесс: метрики жанра/настроения, ECE, латентность
requirements-ml.txt           # опциональные тяжёлые ML-зависимости (laion-clap/torch) для E2
tests/                        # pytest, in-memory фейки OAuth/Drive, фикстуры (clicks.wav, e2_smoke.json)
tools/                        # dataset_labeler.* — офлайн-страница разметки E2-датасета (без сборки/сервера)
docs/
ai-content-factory/           # legacy CLI (референс)
CONTRIBUTING.md               # роли, ветки, PR-процесс, правила кода/секретов
.github/CODEOWNERS            # владельцы путей (@Himax94 — web/src/editor/**)
.github/pull_request_template.md
.github/workflows/ci.yml      # Windows CI: backend + frontend (push main + pull_request)
```

## Текущий CLI (legacy)

```bash
cd ai-content-factory
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python main.py
```

Подробности — в `ai-content-factory/README.md`.

## Как продолжить на другом компьютере

1. Скопировать/клонировать репозиторий.
2. Прочитать `docs/PRODUCT_SPEC.md`, `docs/ROADMAP.md`, `docs/EVALUATIONS.md`.
3. Установить зависимости по быстрому старту выше.
4. Следующий шаг — M3 (LRC Studio); перед этим по возможности закрыть E2 на реальном датасете
   (`docs/EVALUATIONS.md §3`).
