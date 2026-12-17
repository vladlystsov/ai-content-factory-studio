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

## Пока нет API для M3–M5

Бэкенд для LRC, футажей, EDL, рендера и QA ещё не реализован. Чтобы не блокироваться:

1. Держите mock-данные и адаптер внутри `web/src/editor/` (например, `mock/` и
   `data/`), типы — по контрактам из `docs/EDITOR_UI_CONTRACT.md` и `docs/DATA_MODEL.md`.
2. В mock-режиме показывайте в UI пометку «Демо-данные», чтобы моки не уехали в прод.
3. Когда эндпоинт появится, замените mock на вызов из `web/src/api.ts` (или добавьте
   функцию в `api.ts` отдельным PR).

## Карта файлов

```text
web/src/editor/
  EditorWorkspace.tsx  # точка входа (props: projectId, manifest, onClose, onManifest, onChanged?)
  editor.css           # стили редактора (.editor-*)
  README.md            # эта памятка
```
