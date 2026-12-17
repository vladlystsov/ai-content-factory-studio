# AI Content Factory Studio

Локально-ориентированное приложение для превращения трека в промо-ролики: анализ, LRC-студия,
футажи под бит, точный рендер и программный QA.

Репозиторий содержит два слоя:

1. **`app/`, `web/`, `skills/`** — новая версия продукта (ACF Studio): FastAPI + React, контракты, скилы.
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

## Статус

- **M0 Foundations — в работе:** каркас `app/` + `web/`, контракты, LRC-парсер, beat-aligned cut builder,
  фикстуры, тесты, CI, декларативные LLM-скилы.
- CLI-пайплайн `ai-content-factory/` реализован и проверен на реальном треке.
- Следующий milestone: **M1** — Google OAuth (полный Drive в личном режиме), проекты, `project.json`.

## Быстрый старт (ACF Studio)

Требования: Windows 10/11, Python 3.11+, Node.js 20+, FFmpeg (для media-задач).

```powershell
# Backend
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check app tests scripts

# API (из корня репозитория)
uvicorn app.main:app --reload
# http://127.0.0.1:8000/api/health

# Frontend (второй терминал)
cd web
npm install
npm run dev
# http://127.0.0.1:5173

# Production-сборка фронтенда (раздаётся FastAPI из web/dist)
npm run build

# Фикстуры (клик-трек 120 BPM, клипы, LRC, project.json)
python scripts/generate_fixtures.py
```

## Структура

```text
app/
  main.py                 # FastAPI app + mounted web/dist
  config.py               # pydantic-settings
  api/routes.py           # /api/health, /api/diagnostics, /api/meta
  contracts/              # Pydantic-контракты всех JSON-артефактов
  lyrics/lrc.py           # simple/enhanced LRC парсер и экспорт
  media/cut_builder.py    # каты по битам + квантование к кадрам
  services/diagnostics.py # проверка FFmpeg, GPU, workspace
web/                      # React + Vite + TypeScript (Dashboard M0)
skills/                   # SKILL.md + schema.json + examples.json
scripts/generate_fixtures.py
tests/                    # pytest + tests/fixtures
docs/
ai-content-factory/       # legacy CLI (референс)
.github/workflows/ci.yml  # Windows CI: backend + frontend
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
4. Следующий шаг — M1: OAuth + Drive + проекты.
