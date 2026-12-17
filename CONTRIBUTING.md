# Contributing / Как работать с репозиторием

Репозиторий: `vladlystsov/ai-content-factory-studio` (private), основная ветка — `main`.

## 1. Роли и зоны ответственности

| Участник | Роль | Зона |
|---|---|---|
| `@vladlystsov` | owner / maintainer | бэкенд `app/**`, `migrations/**`, `tests/**`, контракты, общий фронтенд (`App.tsx`, `api.ts`, `styles.css`, `TrackPanel.tsx`), ревью и merge в `main` |
| `@Himax94` | collaborator (write) | редактор в стиле CapCut: `web/src/editor/**`, `docs/EDITOR_UI_CONTRACT.md` (UI-часть), PR по UI-треку |

Границы и контракт редактора: [`docs/EDITOR_UI_CONTRACT.md`](docs/EDITOR_UI_CONTRACT.md).
Владельцы путей также закреплены в [`.github/CODEOWNERS`](.github/CODEOWNERS).

Если для задачи редактора нужен общий файл (`web/src/api.ts`, `web/src/App.tsx`,
`web/src/styles.css`) или новый эндпоинт — не смешивайте это с большой UI-правкой: либо
отдельный маленький PR, либо комментарий в PR/issue, чтобы владелец добавил контракт.

## 2. Ветки

- `main` всегда зелёный и готов к запуску. **Напрямую в `main` не пушим** — только через Pull Request.
- Ветка на задачу — от свежего `origin/main`, короткоживущая:

```powershell
git fetch origin
git switch -c feat/editor-lrc-studio origin/main

# ... коммиты ...

git push -u origin feat/editor-lrc-studio
```

Именование:

| Префикс | Назначение | Пример |
|---|---|---|
| `feat/editor-*` | новая функциональность редактора | `feat/editor-lrc-studio` |
| `fix/editor-*` | исправление в редакторе | `fix/editor-lrc-drag` |
| `feat/backend-*`, `fix/backend-*` | бэкенд/API | `feat/backend-lyrics-api` |
| `docs/*` | документация | `docs/editor-contract` |

Перед PR подтяните изменения из `main` (squash-история линейная):

```powershell
git fetch origin
git rebase origin/main
git push --force-with-lease
```

## 3. Pull Request

1. Откройте PR в `main` (можно сразу Draft, если работа ещё идёт).
2. Заполните шаблон `.github/pull_request_template.md`: что сделано, как проверить, скриншоты
   для UI, чек-лист.
3. Дождитесь зелёного CI — обязательны оба job'а:
   - **Backend (Windows)** — `ruff` + `pytest`;
   - **Frontend (Windows)** — `npm ci` + `npm run build` (`tsc --noEmit` + Vite).
4. Ревью: PR редактора смотрит `@vladlystsov` (интеграция/контракты), PR общего UI и бэкенда
   по возможности смотрит `@Himax94` (не блокирующе).
5. Merge — **Squash and merge**, автор PR не мержит сам; ветка после merge удаляется
   автоматически. Если PR долгоживущий, используйте кнопку **Update branch** или rebase.
6. Заголовок PR — в стиле Conventional Commits: `feat(editor): LRC studio waveform`,
   `fix(api): ...`, `docs: ...`.

> **Ограничение GitHub-плана:** репозиторий приватный на GitHub Free, поэтому включить
> branch protection / rulesets (обязательные проверки и ревью) технически нельзя — API
> возвращает `403 Upgrade to GitHub Pro`. Поэтому дисциплина поддерживается правилами выше:
> только PR, только зелёный CI, merge делает владелец. При переходе на GitHub Pro стоит включить
> protection для `main`: require PR + checks `Backend (Windows)` и `Frontend (Windows)`.

В настройках репозитория уже включены: squash-only merge, автоудаление head-ветки после merge,
кнопка «Update branch». Метки для PR/issue: `area:editor`, `area:backend`, `area:docs`,
`area:shared`, `needs-contract`.

## 4. Локальная разработка

Требования: Windows 10/11, Python 3.11+, Node.js 20+. FFmpeg/ffprobe нужны для не-WAV медиа;
WAV анализируется без FFmpeg.

```powershell
# backend (из корня)
python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
# http://127.0.0.1:8000/api/health

# frontend (второй терминал)
cd web
npm install
npm run dev
# http://127.0.0.1:5173 — Vite проксирует /api и /auth на :8000
```

Вход без Google: «Продолжить в локальном режиме» → создать/открыть проект → «Открыть редактор».
Переменные окружения — в `.env.example`; реальный `.env` создавайте локально и не коммитьте.

Проверки перед PR:

```powershell
# frontend
cd web
npm run build

# backend (если меняли Python/миграции/тесты)
cd ..
.\.venv\Scripts\python.exe -m ruff check app tests scripts migrations
.\.venv\Scripts\python.exe -m pytest
```

## 5. Правила кода и безопасности

- **Секреты:** не коммитить `.env`, `.github_token`, `workspace/`, ключи и токены; токены не
  попадают во фронтенд, логи и сообщения об ошибках. В PR не вставлять вывод секретных команд.
- **Контракты — источник истины:** JSON-поля и версии (`schema_version`) менять только вместе с
  `app/contracts/**`, `docs/DATA_MODEL.md` и тестами. Новые поля — обратно совместимо.
- **БД:** любое изменение схемы — новая Alembic-миграция (существующие не редактировать);
  `tests/test_migrations.py` должен проходить.
- **API-ошибки:** формат `{"detail": {"code": "...", "message": "..."}}`; DI — через
  `Annotated[..., Depends(...)]`; ruff `E,F,I,UP,B,SIM`.
- **Тесты:** без сети и без тяжёлых моделей; ML-зависимости — лениво/опционально
  (`requirements-ml.txt`), чтобы базовые тесты и CI оставались зелёными.
- **Frontend:** TypeScript strict, без `any` без причины; компоненты — функциями и хуками;
  стили редактора — в `web/src/editor/editor.css` или собственных CSS-файлах с префиксом
  `editor-`; не ломать дашборд и `TrackPanel` (M1/M2).
- **Зависимости:** новые npm/pip-пакеты — сначала согласовать (особенно тяжёлые и с
  неразрешительной лицензией); обновлять lock-файл в том же PR.
- **Сборка:** `web/dist` и `node_modules` в git не попадают (см. `.gitignore`).
- **Язык интерфейса:** русский (как текущий UI); код, типы и имена API — по существующим
  соглашениям.

## 6. Полезные ссылки

- [`README.md`](README.md) — быстрый старт и структура.
- [`docs/EDITOR_UI_CONTRACT.md`](docs/EDITOR_UI_CONTRACT.md) — контракт редактора, API, фазы.
- [`docs/UI_FLOWS.md`](docs/UI_FLOWS.md) — экраны, wireframes, горячие клавиши.
- [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) — JSON-контракты и инварианты.
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — этапы и acceptance.
