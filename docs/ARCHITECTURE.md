# AI Content Factory Studio — Architecture

Версия: 0.2  
Связанные документы: `PRODUCT_SPEC.md`, `DATA_MODEL.md`, `ROADMAP.md`, `DECISIONS.md`

---

## 1. Общая схема

```text
+-----------------------------+
|  React UI (Vite + TS)       |
|  Dashboard / Editor / QA    |
+--------------+--------------+
               | HTTP / SSE / WebSocket
+--------------v--------------+
|  FastAPI                    |
|  Auth, Projects, Assets,    |
|  Lyrics, EDL, Jobs, QA      |
+------+--------------+-------+
       |              |
       |              +-----------------------------+
       |                                            |
+------v-------+                            +-------v--------+
| SQLite/PG    |                            | Local cache    |
| metadata,    |                            | media, proxies |
| jobs, EDL    |                            +-------+--------+
+--------------+                                    |
                                                    | sync
+-----------------------------+              +------v--------+
| Worker pool                 |              | Google Drive  |
| ffmpeg, librosa, whisper,   |<------------>| project files |
| alignment, CLAP, QA, LLM    |              +---------------+
+-----------------------------+
```

**Ключевая идея:** локальный «редакционный» слой (БД + кэш + воркеры) и облачный «слой переносимости» (Google Drive). Drive не используется как диск для случайного доступа к медиа — только для хранения, синхронизации и переноса проектов.

---

## 2. Стек

### Frontend
- **React 18 + TypeScript + Vite**
- **Tailwind CSS + shadcn/ui** — быстрый, консистентный UI.
- **Zustand** — локальное состояние редактора.
- **TanStack Query** — запросы/кэш серверных данных.
- **wavesurfer.js** — аудиоволна.
- **dnd-kit** — drag&drop в storyboard/таймлайне.
- **Canvas/WebGL** — таймлайн, оверлеи, real-time preview.
- **HTMLVideoElement pool + WebAudio clock** — real-time preview: 2–3 прокси-клипа, аудио как мастер-часы.
- **requestVideoFrameCallback** — синхронизация кадров, где поддерживается; fallback на `requestAnimationFrame`.
- **Proxy-рендер** — резервный режим, если real-time не проходит по FPS/drift.

### Backend
- **Python 3.11+**
- **FastAPI + Pydantic v2** — API и контракты.
- **SQLAlchemy 2 + Alembic** — БД и миграции.
- **Uvicorn** — ASGI.
- **httpx** — Google OAuth 2.0 + PKCE (собственный минимальный клиент) и Google Drive API v3.
- **SSE** (или WebSocket) — прогресс задач.

### Media / AI
- **FFmpeg / ffprobe** — рендер, probe, scene detection, OCR-кадры.
- **librosa, soundfile, numpy, scipy** — аудиоанализ.
- **faster-whisper** — транскрибация.
- **stable-ts / WhisperX** — forced alignment; выбор по результатам E1 (`docs/EVALUATIONS.md`).
- **CLAP** (LAION) или лёгкие ONNX-классификаторы — жанр/настроение; выбор по результатам E2.
- **Demucs** (опционально) — выделение вокала.
- **fonttools** — проверка кириллицы/глифов.
- **Tesseract** (опционально) — OCR QA.
- **Ollama / Groq / OpenAI-compatible** — LLM и vision.

### Jobs
- **MVP (single-user):** `ProcessPoolExecutor` + таблица `jobs` + SSE.
- **Cloud (multi-user):** Redis + Dramatiq/Celery/RQ, отдельные worker-контейнеры.
- Абстракция `JobQueue` с двумя реализациями: `LocalJobQueue`, `RedisJobQueue`.

### Desktop shell
- **Windows MVP:** локальный сервер + браузер (Edge/Chrome).
- **Упаковка после стабилизации:** `pywebview` — Python-бэкенд + нативное окно + React.
- **Tauri/Electron** — не обязательны для Windows MVP; рассмотреть при кросс-платформенности.

---

## 3. Компоненты

### 3.1 API-слой (`app/api/`)
Отвечает за:
- аутентификацию и сессии;
- CRUD проектов/ассетов/треков/шрифтов/пресетов;
- запуск задач (анализ, LRC, рендер, QA);
- выдачу прогресса и результатов;
- синхронизацию с Drive.

Не выполняет тяжёлые вычисления в request-handler — только ставит задачи.

### 3.2 Доменный слой (`app/domain/`)
- `ProjectService`
- `AssetService`
- `TrackService`
- `LyricsService`
- `FootageService`
- `RenderService`
- `QaService`
- `SyncService`
- `StorageService`

Доменные сервисы не знают про HTTP; их можно тестировать отдельно.

### 3.3 Воркеры (`app/workers/`)
- `analyze_track` — BPM/доли/секции/жанр.
- `generate_lrc` — Whisper/alignment → LRC.
- `plan_footage` — анализ пула + подбор.
- `render_variant` — EDL → FFmpeg.
- `run_qa` — детерминированные проверки + OCR/vision.
- `generate_promo` — LLM-скилы.
- `sync_drive` — upload/download.

Каждый воркер:
- читает задачу из БД;
- пишет прогресс;
- сохраняет артефакты;
- логирует;
- умеет отменяться.

### 3.4 Хранилище
- **Local workspace:** `workspace/<user_id>/projects/<project_id>/...`
- **Cache:** `cache/<sha256>` — контент-адресуемый кэш.
- **Proxies:** `cache/proxies/<asset_id>/<height>p.mp4`.
- **Drive:** `AI Content Factory/<project_slug>__<project_id>/...`

Правила:
- оригиналы хранятся в Drive;
- локально — рабочая копия + прокси;
- рендеры — локально, затем sync в Drive;
- LRU-эвикция кэша по лимиту.

### 3.5 База данных
- **MVP:** SQLite (WAL) — просто, переносимо, достаточно для одного пользователя.
- **Cloud:** PostgreSQL.
- JSON-поля для `analysis_json`, `edl_json`, `qa_json`, `settings_json`.
- Версионирование схемы через Alembic.

---

## 4. Поток данных

### 4.1 Импорт и анализ
```text
UI upload -> API -> local file + hash -> asset record
        -> job analyze_track
        -> librosa/CLAP -> track_analysis.json
        -> UI updates
```

### 4.2 LRC
```text
job generate_lrc
  -> (optional) Demucs vocals
  -> faster-whisper word timestamps
  -> (if user text) forced alignment
  -> line segmentation + beat snapping
  -> lyrics.json + lyrics.lrc
  -> UI editor
```

### 4.3 Фрагмент и субтитры
```text
fragment = query lyrics.lines where end > start and start < end
subtitle_events = chunk(fragment.lines, max_words=4)
ass = build_ass(subtitle_events, style, hook)
```

### 4.4 EDL и рендер
```text
auto_plan -> EDL (segments, cuts, footage, style)
user edits EDL
render_variant -> ffmpeg filter graph -> variant.mp4
                -> render_manifest.json
                -> qa_report.json
```

### 4.5 QA
```text
render_variant
  -> media probe
  -> scene detection
  -> compare scene times vs cuts
  -> subtitle parse/OCR
  -> audio loudness/silence
  -> visual black/freeze
  -> (optional) vision LLM
  -> qa_report.json -> UI
```

---

## 5. Google OAuth и Drive

> **Реализовано в M1** (`app/auth/`, `app/drive/`, `app/projects/`, `app/api/auth_routes.py`, `app/api/project_routes.py`):
> Authorization Code + PKCE (S256) на `httpx` без Authlib; `state` + `code_verifier` хранятся в таблице
> `oauth_states` и одноразовы; сессия — HttpOnly-cookie `acf_session` (`SameSite=Lax`), в БД только SHA-256
> токена; access/refresh token шифруются Fernet (`TOKEN_ENCRYPTION_KEY` или `workspace/.token_key`).
> `DriveClient` (Protocol) реализован `GoogleDriveClient` (multipart + resumable upload, changes, about)
> и in-memory фейком в тестах; режим `DRIVE_SCOPE=full|file` определяет scopes.
> Папка проекта в Drive: `<DRIVE_ROOT_FOLDER>/<slug>__<project_id>/project.json`.
> Синхронизация `project.json`: локальный манифест — источник истины; при расхождении ревизий
> (`revision`) сохраняется `project.json.bak` и `project.conflict.<timestamp>.json` (локально и в Drive),
> побеждает версия с большим `(revision, updated_at)`. Повторный вход при истёкшем refresh token:
> `oauth_tokens.reauth_required`, UI показывает баннер «Войти снова», `/api/me` отдаёт `drive.reauth_required`.
> Схема БД — Alembic (`migrations/`), `alembic upgrade head` выполняется при старте приложения.

### 5.1 OAuth
- **Web:** Authorization Code + PKCE, redirect URI приложения.
- **Desktop:** loopback redirect `http://127.0.0.1:<port>/auth/callback`.
- **Scopes, личный режим (MVP):**
  - `openid`
  - `email`
  - `profile`
  - `https://www.googleapis.com/auth/drive` — полное управление папкой проектов.
- **Scopes, ограниченный режим (fallback):**
  - `https://www.googleapis.com/auth/drive.file` — только файлы, созданные приложением или открытые через Picker.
- **Конфиг:** `DRIVE_SCOPE=full|file`; `DriveClient` — единый интерфейс.
- **Refresh token:** хранится зашифрованным (Fernet/OS keychain), не во фронтенде.
- **Logout:** удалить сессию, отозвать токен, очистить кэш токена.

### 5.2 Выбор scope
**Личный режим (MVP):** полный `drive` scope, OAuth consent screen в **Testing mode**, свой Google-аккаунт как test user. Это бесплатно и не требует verification, пока приложением пользуется только владелец. Важно: в Testing mode Google обычно ограничивает refresh token 7 днями — приложение должно уметь попросить повторный вход; в E4 проверяем также Production без verification и fallback `drive.file`.

Почему полный scope:
- приложение видит файлы, которые пользователь положил в папку вручную;
- можно управлять деревом папок и считать честный размер;
- проще импорт/экспорт без Google Picker;
- соответствует сценарию «папка проектов в Drive».

Ограничения и риски:
- полный `drive` — restricted scope; для публичного релиза потребуется verification и, вероятно, CASA security assessment;
- лимиты API и квоты Google действуют и в Testing mode;
- storage 15 GB бесплатно; платить нужно только при превышении квоты.

**Ограниченный режим:** `drive.file` + папка, созданная приложением, или Google Picker. Используется, если полный scope недоступен или пользователь не хочет его давать.

### 5.3 Структура папок Drive
```text
AI Content Factory/
  <project_slug>__<project_id>/
    project.json
    project.json.bak
    audio/
      source.mp3
    video_pool/
      clip_001.mp4
    fonts/
      font.ttf
    lyrics/
      lyrics.json
      lyrics.lrc
      lyrics_raw.txt
    renders/
      <job_id>/
        variant_1.mp4
        variant_2.mp4
        promo_plan.md
        qa_report.json
        render_manifest.json
    thumbnails/
      ...
```

`project.json` — источник истины для переносимости. БД — индекс/кэш.

### 5.4 Синхронизация
- `sync_items` — очередь операций: upload, download, delete, rename.
- Хэш (SHA-256) для дедупликации.
- Resumable upload для больших файлов.
- `changes.list` с `startPageToken` для отслеживания изменений (polling).
- Webhooks (`files.watch`) — только для cloud-режима с публичным HTTPS.
- Конфликты:
  - сравнение `revision`/`updated_at` в `project.json`;
  - резервная копия `project.json.bak`;
  - при расхождении — диалог «локальная/облачная/объединить».
- Офлайн: операции накапливаются, синхронизация при появлении сети.

### 5.5 Учёт хранилища
- `about.get(fields="storageQuota")` — общая квота Drive.
- Размер проекта — сумма размеров ассетов/рендеров из БД + проверка Drive metadata.
- Локальный кэш — размер папки `cache`.
- Дубликаты — по хэшу.
- UI: общая шкала, проекты, кэш, крупнейшие файлы, рекомендации по очистке.

### 5.6 Бесплатность стека
- Локальные вычисления: Python, FFmpeg, faster-whisper, alignment, CLAP/ONNX, Ollama — бесплатно.
- Облако: Google Drive API бесплатен в рамках квот; storage — 15 GB на бесплатном тарифе.
- LLM: локальный Ollama по умолчанию; Groq/OpenAI-compatible — опционально, если у пользователя есть ключ.
- Публичный релиз с полным `drive` scope может потребовать verification/CASA — это не влияет на личный MVP.
- Аудит лицензий — `docs/EVALUATIONS.md`, E5.

---

## 6. Медиа-пайплайн

### 6.1 Анализ трека
- `librosa.beat.beat_track` + onset envelope + downbeat heuristic (целевой ориентир).
- **M2 (реализовано офлайн, без тяжёлых зависимостей):** собственный stdlib-DSP в `app/analysis/`
  (radix-2 FFT, onset/энергия по окнам, автокорреляция темпа с лог-гауссовым приором, comb-фаза и
  least-squares подгонка битов, downbeat по 4-дольному акценту, key по Krumhansl, эвристические
  секции и vocal presence). WAV декодируется stdlib `wave`; для остальных форматов — FFmpeg.
- Жанр/настроение: интерфейс классификатора (`heuristic-v1` по умолчанию; `ClapClassifier` —
  zero-shot через ленивый импорт `laion-clap`/`torch`, fallback на эвристику). Выбор модели — по E2
  (`docs/EVALUATIONS.md`). В M2 E2-харнесс готов, но реальный датасет/веса не прогнаны.
- Jobs: `JobQueue` (`LocalJobQueue` — фоновый daemon-thread, `InlineJobQueue` — для тестов),
  `JobRuntime` с прогрессом/стадиями/кооперативной отменой, SSE `GET /api/jobs/{id}/events`.

### 6.2 LRC
- Whisper large-v3, `word_timestamps=True`.
- Для известного текста — forced alignment (`stable-ts` или `WhisperX`; выбор по E1).
- Постобработка:
  - объединение слов в строки по паузам/пунктуации/длине;
  - привязка старта строки к ближайшему onset/биту;
  - ограничения: 0.8–4.0 с, ≤ 42 символа, ≤ 2 строки;
  - confidence и флаги.
- Экспорт: simple LRC, enhanced LRC, ASS, SRT.

### 6.3 Футажи
- Shot detection: FFmpeg `scdet`/`select=gt(scene,...)`.
- Motion: optical flow / frame diff.
- Яркость/цвет: signalstats, палитра.
- Лица: OpenCV/MediaPipe (опционально).
- Стабильность: motion variance.
- Скоринг: mood/energy/BPM ↔ motion/brightness/color; diversity.

### 6.4 Рендер
- EDL → FFmpeg `filter_complex` или сегменты с точным числом кадров.
- CFR, `-frames:v`, `-force_key_frames` на катах.
- `h264_nvenc` → fallback `libx264`/`libopenh264`.
- Аудио: trim, fade in/out, loudnorm (EBU R128).
- ASS burn-in.
- `render_manifest.json`.

### 6.5 QA
- Media probe.
- Scene detection vs cuts.
- Audio onsets vs cuts.
- ASS parser + reading speed + coverage.
- OCR (Tesseract) — опционально.
- Black/freeze/crop/signalstats.
- LLM vision — опционально.

### 6.6 Real-time preview (spike)
Цель — показывать изменения EDL/стиля/футажей без полного рендера.

```text
EDL + proxy clips (540p) + audio proxy
        |
        v
React canvas compositor
  - pool of 2-3 <video> elements (current/next)
  - WebAudio master clock
  - subtitle layer (DOM) from same subtitle events as final render
  - cuts driven by audio currentTime, not setTimeout
        |
        v
Preview 9:16 in browser
```

Правила:
- Превью использует **те же** `subtitle_events` и `cuts`, что и финальный рендер; иначе «в превью было нормально» превращается в баг.
- Аудио — мастер-часы; видео подстраивается под аудио, а не наоборот.
- Следующий клип предзагружается и ставится на паузу в начале.
- Если FPS < 24 или drift > 1 кадра — включается proxy-рендер (низкое разрешение, быстрый кодек).
- Прототип и метрики — E3 (`docs/EVALUATIONS.md`).

---

## 7. Безопасность и приватность

- OAuth-токены шифруются; ключ — OS keychain или env/KMS.
- Сессия: HttpOnly, Secure, SameSite=Lax; CSRF-токен.
- Никаких секретов в JS/логах.
- Валидация загрузок: MIME, расширение, размер, ffprobe.
- FFmpeg вызывается списком аргументов, без `shell=True`.
- Защита от path traversal: все пути внутри workspace.
- Rate limiting на auth/upload.
- CORS/CSP.
- Аудит удалений/перезаписей.
- Удаление аккаунта: локальные данные, токены, опционально Drive-папка.
- Согласие на scopes; политика конфиденциальности.

---

## 8. Развёртывание

### 8.1 Local-first (Windows MVP)
```text
npm run build        # frontend
uvicorn app.main:app # backend
# открыть http://127.0.0.1:8000 в Edge/Chrome
```
Опционально:
- `pywebview` — нативное окно;
- `PyInstaller` — сборка;
- `Tauri` — не обязателен для Windows MVP.

### 8.2 Cloud (Phase C)
- Docker Compose: `api`, `worker`, `postgres`, `redis`, `nginx`.
- GPU-worker отдельно.
- Object storage (S3) или Drive.
- HTTPS, домен, OAuth redirect.
- Миграции Alembic.

---

## 9. API (набросок)

### Auth
- `GET /auth/google/login`
- `GET /auth/google/callback`
- `POST /auth/logout`
- `GET /api/me`

### Projects
- `GET /api/projects`
- `POST /api/projects`
- `GET /api/projects/{id}`
- `PATCH /api/projects/{id}`
- `DELETE /api/projects/{id}`
- `POST /api/projects/{id}/sync`
- `GET /api/projects/{id}/storage`

### Assets
- `POST /api/projects/{id}/assets` (multipart/resumable)
- `GET /api/projects/{id}/assets`
- `DELETE /api/assets/{id}`
- `GET /api/assets/{id}/stream`
- `POST /api/assets/{id}/proxy`

### Tracks
- `POST /api/projects/{id}/tracks`
- `POST /api/tracks/{id}/analyze`
- `GET /api/tracks/{id}/analysis`
- `PATCH /api/tracks/{id}`

### Lyrics
- `POST /api/tracks/{id}/lyrics/generate`
- `GET /api/tracks/{id}/lyrics`
- `PUT /api/tracks/{id}/lyrics`
- `POST /api/tracks/{id}/lyrics/import`
- `GET /api/tracks/{id}/lyrics/export?format=lrc|ass|srt`
- `POST /api/tracks/{id}/lyrics/validate`

### Footage
- `GET /api/projects/{id}/footage`
- `POST /api/projects/{id}/footage/analyze`
- `POST /api/tracks/{id}/footage/plan`
- `POST /api/tracks/{id}/footage/plan/regenerate`

### EDL / Render
- `GET /api/tracks/{id}/edl`
- `PUT /api/tracks/{id}/edl`
- `POST /api/tracks/{id}/render`
- `POST /api/tracks/{id}/preview/proxy` — fallback proxy-рендер
- `GET /api/tracks/{id}/preview/data` — cuts/subtitles/proxy URLs для real-time
- `GET /api/jobs/{id}`
- `GET /api/jobs/{id}/events` (SSE)
- `POST /api/jobs/{id}/cancel`
- `GET /api/renders/{id}/qa`

### Fonts / Presets
- `GET /api/fonts`
- `POST /api/fonts`
- `GET /api/presets`
- `POST /api/presets`

### Settings / Diagnostics
- `GET /api/settings`
- `PATCH /api/settings`
- `GET /api/diagnostics`

---

## 10. Тестирование

- **Unit:** LRC parser/generator, normalizer, cut builder, EDL compiler, QA parser, sync hashing.
- **Contract:** Pydantic schemas, LLM JSON, Drive API mocks.
- **Integration:** синтетический клик-трек + клипы → анализ → LRC → EDL → рендер → QA.
- **E2E:** Playwright: логин (mock), создание проекта, импорт, LRC-правка, рендер, QA.
- **Golden:** фиксированный seed → manifest/QA метрики.
- **Performance:** 3-мин трек, 2 варианта, GPU/CPU.
- **Preview:** проверка A/V drift и FPS на целевом ноутбуке.
- **Platform:** CI и E2E — Windows 10/11 (MVP). Кросс-платформенность — после MVP.

---

## 11. Риски и меры

| Риск | Мера |
|---|---|
| Google verification для `drive` scope | личный MVP в Testing mode; публичный релиз — отдельный этап; fallback `drive.file` |
| Drive API latency/quotas | локальный кэш, очередь, retry, resumable |
| Качество Whisper на русском | LRC-редактор, forced alignment, пользовательский текст |
| Alignment/жанр: неверный выбор | сравнительные эксперименты E1/E2 до интеграции |
| Real-time preview не тянет | критерии E3; fallback proxy-рендер |
| Лицензии моделей (Essentia AGPL и др.) | аудит кода и весов; CLAP/ONNX с permissive-лицензиями |
| FFmpeg GPL из-за libx264 | системный FFmpeg или LGPL-сборка + hardware/openh264 |
| GPU недоступен | CPU fallback, proxy-рендер |
| Scope creep (полный NLE) | MVP = промо-редактор, не универсальный NLE |
| Шрифты | только OFL + подтверждение лицензии при загрузке |
| Токены | keychain/Fernet, не в localStorage |
| Огромные медиа | прокси, LRU-кэш, retention |

---

## 12. Лицензионный аудит (проверить перед релизом)

- FFmpeg: LGPL/GPL в зависимости от сборки; `libx264` — GPL.
- faster-whisper / Whisper: MIT.
- librosa: ISC.
- stable-ts: проверить (MIT).
- WhisperX: BSD-2-Clause.
- CLAP: код MIT; лицензия весов — проверить model card.
- Demucs: MIT.
- Tesseract: Apache 2.0.
- Шрифты: OFL/Apache; хранить лицензии.
- Essentia: AGPL — избегать для проприетарного продукта.
- Google Drive API: условия использования.

---

## 13. Что переиспользуем из текущего CLI

- `audio_analyzer.py` → `app/media/audio_analyzer.py` (рефакторинг, без глобального состояния).
- `subtitle_gen.py` → `app/media/subtitles.py` (стили из UI).
- `video_editor.py` → `app/media/renderer.py` (EDL → FFmpeg, точные кадры).
- `ai_promoter.py` → `app/ai/skills.py` + `skills/`.
- `db.py` → `app/db/` (SQLAlchemy).
- `watcher.py` → `app/sync/local_watcher.py` (опционально, для гибридного режима).
- `test_pipeline.py` → `tests/fixtures/` + integration-тесты.
