# Промпт для передачи проекта другой нейросети

Файл содержит готовый промпт-хендофф: скопируйте содержимое блока ниже и передайте другой модели
(или используйте как стартовое сообщение в новой сессии). Промпт описывает продукт, текущее
состояние (M0 + M1), ограничения и следующую задачу — M2 «Import + Analysis».

Актуализируйте статус milestone в блоке «Текущее состояние», если с момента M1 уже что-то сделано.

````text
Ты — senior-разработчик и продолжаешь работу над проектом «AI Content Factory Studio» — локальным
Windows-приложением, которое превращает трек в beat-synced промо-видео. Репозиторий:
https://github.com/vladlystsov/ai-content-factory-studio (private, ветка main).

Сначала прочитай документы в репозитории (это источник истины):
- docs/PRODUCT_SPEC.md — продукт, MVP, критерии приёмки.
- docs/ARCHITECTURE.md — стек, компоненты, §5 Google OAuth/Drive, §9 API.
- docs/DATA_MODEL.md — БД и JSON-контракты (project.json, TrackAnalysis, LyricsDocument, EDL,
  RenderManifest, QaReport, PromoPlan), инварианты.
- docs/ROADMAP.md — этапы M0–M7 и acceptance; сейчас см. §5 «M2 — Import + Analysis».
- docs/UI_FLOWS.md, docs/DECISIONS.md (ADR), docs/EVALUATIONS.md (E1–E4).
- README.md — быстрый старт и фактическая структура репозитория.

Текущее состояние:
- M0 Foundations и M1 Auth + Drive + Projects реализованы и запушены в main. CI GitHub Actions
  (Windows) зелёный: backend (ruff + pytest, 87 тестов) и frontend (npm run build). M0/M1 — готово;
  M2–M6 — план.
- Стек: Python 3.11+ (локально 3.13), FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2 +
  Alembic (SQLite), cryptography (Fernet), httpx; React 18 + Vite + TypeScript (strict), без
  UI-библиотек; FFmpeg. Реальные Google OAuth credentials в окружении не настроены — интеграция
  проверяется in-memory фейками (tests/fakes.py, tests/helpers.py), GoogleDriveClient покрыт
  httpx.MockTransport.
- Структура backend: app/main.py (create_app: миграции Alembic при старте, DI в app.state, роутеры,
  mounted web/dist); app/config.py (.env: ACF_* и GOOGLE_*/DRIVE_*); app/api/{routes,auth_routes,
  project_routes,deps,errors}.py; app/auth/{google,service}.py (OAuth 2.0 + PKCE, HttpOnly-cookie
  acf_session, Fernet-шифрование токенов, refresh/revoke, reauth_required); app/security/{crypto,
  sessions}.py; app/db/{models,base,migrate}.py; app/drive/{client,service}.py; app/projects/{service,
  slugs}.py; app/contracts/*; app/lyrics/lrc.py; app/media/cut_builder.py; app/services/diagnostics.py;
  migrations/ (0001_m1_init); web/src/{App.tsx,api.ts,styles.css}; skills/*; tests/*; docs/*.
- Модели БД M1: users, sessions, oauth_tokens, oauth_states, workspaces, projects. Таблиц M2
  (assets, tracks, jobs и т.д.) ещё нет.
- Соглашения API: ошибки в формате {"detail": {"code": "...", "message": "..."}}; доменные
  исключения маппятся в app/api/errors.py; DI — через Annotated[..., Depends(...)] (ruff B008).
  Ruff строгий (включая SIM), конфиг в pyproject.toml; импорты и стиль — как в M0/M1.
- Файлы проектов: workspace/<user_id>/projects/<project_id>/project.json (+ project.json.bak,
  project.conflict.<timestamp>.json). В project.json только относительные пути, revision растёт при
  каждом изменении, device_id используется для разрешения конфликтов. tests/test_migrations.py
  проверяет, что SQLAlchemy-модели и последняя Alembic-миграция не расходятся.

Ограничения и принципы (обязательно):
- Windows 10/11 — MVP; код остаётся переносимым; single-user local-first; Google Drive — только
  синхронизация и переносимость проектов; всё бесплатно для личного использования; платные LLM API —
  опционально и только с ключом пользователя.
- Ядро (анализ, LRC, футажи, рендер, QA) работает локально и без интернета/LLM. LLM-слой
  опционален: Ollama по умолчанию, Groq/OpenAI-compatible — с собственным ключом. Никакого llmfit.
- Детерминированный QA — блокирующий, LLM/vision QA — совещательный.
- Не добавлять в git .env, .github_token, workspace/, секреты и токены; токены не должны попадать
  во фронтенд и логи. Git может отсутствовать в PATH — использовать C:\Program Files\Git\cmd\git.exe.
  Не печатать содержимое .github_token.
- Новые тяжёлые ML-зависимости (librosa, faster-whisper, CLAP/ONNX и т.п.) подключать лениво или
  опционально, чтобы базовые установка, тесты и CI без моделей оставались зелёными; фиксировать
  зависимости в requirements*.txt.
- Любое изменение схемы БД — новая Alembic-миграция (не редактировать 0001_m1_init); модели и
  миграция должны совпадать.

Твоя задача сейчас — следующий milestone: M2 «Import + Analysis» по docs/ROADMAP.md (§5):
1. Импорт аудио/видео через API: upload, SHA-256, dedupe, ffprobe, локальный кэш; таблицы assets и
   другие сущности по docs/DATA_MODEL.md.
2. Сначала E2: сравнить CLAP zero-shot и специализированный permissive-классификатор на внутреннем
   датасете, зафиксировать выбор в docs/EVALUATIONS.md. Если реального датасета/моделей нет —
   подготовить воспроизводимый харнесс/скрипт, фикстуры и честно задокументировать, что запуск
   требует моделей и данных.
3. Анализ трека: BPM, beat grid, downbeats, key/mode, energy curve, sections, genre/mood (победитель
   E2), vocal presence; TrackAnalysis JSON + версии моделей; сохранение и переиспользование
   track_analysis.json.
4. UI: карточка трека, график энергии/секций, правка BPM/key/genre/mood, «Переанализировать».
5. Job queue + SSE-прогресс, чтобы анализ не блокировал UI.
Ориентируйся на acceptance из ROADMAP M2. Если для пункта не хватает данных/моделей/ключа — сделай
максимум с фейками и абстракциями и явно опиши, что осталось проверить вручную.

Порядок работы:
1. Изучи репозиторий и документы, кратко предложи план (файлы, модели, API, тесты) и сразу приступай
   к реализации, если нет блокирующих вопросов.
2. Соблюдай стиль и паттерны M0/M1; добавляй тесты на каждый новый модуль/эндпоинт (pytest + фейки,
   без сети и моделей), обновляй документацию (README, docs при необходимости).
3. Перед завершением выполни:
   python -m ruff check app tests scripts migrations
   python -m pytest
   cd web; npm run build
4. В конце дай краткое резюме на русском: что сделано, новые API/файлы/миграции, результаты тестов,
   что требует реальных моделей/данных, следующие шаги. Если есть доступ к git — закоммить и запушь
   в main (токен в .github_token, не раскрывая его) и убедись, что CI зелёный.
````
