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

Чего **пока нет**: эндпоинтов генерации LRC (Whisper/alignment, `/generate` возвращает 501),
футажей, EDL, рендера и QA. Для них держите mock-данные и адаптер внутри `web/src/editor/`
(например, `mock/` и `data/`), а в UI показывайте пометку «Демо-данные», чтобы моки не
уехали в прод.

## Карта файлов

```text
web/src/editor/
  EditorWorkspace.tsx  # точка входа (props: projectId, manifest, onClose, onManifest, onChanged?)
  LrcStudio.tsx        # M3 LRC Studio (строки, play/seek, импорт/экспорт, флаги)
  lyricsApi.ts         # типы и вызовы /api/tracks/{id}/lyrics*
  editor.css           # стили редактора (.editor-*)
  README.md            # эта памятка
```
