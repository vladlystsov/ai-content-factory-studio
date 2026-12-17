# AI Content Factory Studio

Локально-ориентированное приложение для превращения трека в промо-ролики: анализ, LRC-студия,
футажи под бит, точный рендер и программный QA.

Репозиторий содержит:

1. **`app/`, `web/`, `skills/`, `migrations/`** — новая версия продукта (ACF Studio): FastAPI + React, контракты, скилы.
2. **`ai-content-factory/`** — текущий рабочий CLI-пайплайн (референс для переноса логики).
3. **`docs/`** — ТЗ, архитектура, модель данных, UI, roadmap и протоколы экспериментов.

## Документы

- [Product Spec](docs/PRODUCT_SPEC.md) — что делаем, для кого, экраны, MVP, критерии приёмки.
- [Architecture](docs/ARCHITECTURE.md) — стек, компоненты, потоки данных, Google Drive, безопасность.
- [Data Model](docs/DATA_MODEL.md) — БД, JSON-контракты, LRC, EDL, QA-отчёт.
- [UI Flows](docs/UI_FLOWS.md) — карта экранов, wireframes, состояния, горячие клавиши.
- [Evaluations](docs/EVALUATIONS.md) — эксперименты: alignment, жанр, real-time preview, Drive, бесплатность стека.
- [Roadmap](docs/ROADMAP.md) — этапы, оценки, зависимости.
- [Decisions](docs/DECISIONS.md) — принятые решения (ADR) и открытые вопросы.
- [AI Handoff Prompt](docs/AI_HANDOFF_PROMPT.md) — готовый промпт для передачи проекта другой нейросети.

## Статус

- **M0 Foundations — готово:** каркас `app/` + `web/`, контракты, LRC-парсер, beat-aligned cut builder,
  фикстуры, тесты, CI, декларативные LLM-скилы.
- **M1 Auth + Drive + Projects — готово (код и автотесты; реальный Google OAuth требует ваших credentials):**
  Google OAuth 2.0 + PKCE, зашифрованные токены, сессии, SQLite + Alembic, Google Drive (папка
  `AI Content Factory`, папка проекта, `project.json`, resumable upload, `changes`, `about.get`),
  режимы `full` и `file`, проекты с ревизиями и разрешением конфликтов, storage dashboard, локальный режим.
- CLI-пайплайн `ai-content-factory/` реализован и проверен на реальном треке.
- Следующий milestone: **M2** — импорт аудио/видео, анализ трека (BPM, доли, секции, жанр/настроение).

## Быстрый старт (ACF Studio)

Требования: Windows 10/11, Python 3.11+, Node.js 20+, FFmpeg (для media-задач).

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

## Структура

```text
app/
  main.py                     # FastAPI app: миграции, роутеры, mounted web/dist
  config.py                   # pydantic-settings (.env, ACF_* и GOOGLE_*/DRIVE_*)
  api/
    routes.py                 # /api/health, /api/diagnostics, /api/meta
    auth_routes.py            # Google OAuth, локальный вход, /api/me, /api/settings
    project_routes.py         # проекты, sync, drive refresh, storage
    deps.py, errors.py        # DI и единый формат ошибок {code, message}
  auth/google.py, service.py  # OAuth 2.0 + PKCE, refresh, revoke, сессии
  security/crypto.py          # Fernet-шифрование токенов, ключ в workspace
  security/sessions.py        # session token, SHA-256, PKCE
  db/models.py, base.py       # SQLAlchemy 2: users, sessions, oauth_tokens, oauth_states, workspaces, projects
  db/migrate.py               # alembic upgrade head при старте
  drive/client.py             # GoogleDriveClient (REST v3, resumable upload, changes, about)
  drive/service.py            # токены → авторизованные Drive-клиенты, reauth_required
  projects/service.py         # project.json, ревизии, конфликты, discovery, storage
  contracts/                  # Pydantic-контракты всех JSON-артефактов
  lyrics/lrc.py               # simple/enhanced LRC парсер и экспорт
  media/cut_builder.py        # каты по битам + квантование к кадрам
  services/diagnostics.py     # проверка FFmpeg, GPU, workspace, Google OAuth, ключа
migrations/                   # Alembic (0001_m1_init)
alembic.ini
web/                          # React + Vite + TypeScript (Dashboard M1)
skills/                       # SKILL.md + schema.json + examples.json
scripts/generate_fixtures.py
tests/                        # pytest, in-memory фейки OAuth/Drive, tests/fixtures
docs/
ai-content-factory/           # legacy CLI (референс)
.github/workflows/ci.yml      # Windows CI: backend + frontend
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
4. Следующий шаг — M2: импорт и анализ трека.
