# AI Content Factory Studio — UI Flows & Wireframes

Версия: 0.2  
Связанные документы: `PRODUCT_SPEC.md`, `ARCHITECTURE.md`

---

## 1. Карта навигации

```text
Onboarding
  └─ Google login
  └─ Drive folder
  └─ Diagnostics
  └─ New project

Dashboard
  ├─ Projects
  ├─ Storage
  ├─ Recent renders
  └─ Settings

Project
  ├─ Simple mode (wizard)
  └─ Pro mode
       ├─ Track analysis
       ├─ LRC editor
       ├─ Fragment picker
       ├─ Storyboard
       ├─ Style & fonts
       ├─ Timeline / EDL
       ├─ Render queue
       └─ QA panel
```

---

## 2. Onboarding

```text
+--------------------------------------------------------------+
|  AI Content Factory Studio                                   |
|                                                              |
|  [ Войти через Google ]                                      |
|                                                              |
|  Шаг 1. Аккаунт                                              |
|  Шаг 2. Папка проектов в Google Drive                        |
|  Шаг 3. Проверка окружения                                   |
|    ✓ FFmpeg                                                  |
|    ✓ GPU / CUDA                                              |
|    ✓ Whisper large-v3                                        |
|    ⚠ Ollama не найден (можно настроить позже)                |
|                                                              |
|  [ Создать первый проект ]                                   |
+--------------------------------------------------------------+
```

Состояния:
- Google login error → объяснение и повтор.
- Нет FFmpeg → инструкция установки + кнопка «Проверить снова».
- Нет GPU → предупреждение, CPU fallback.
- Нет Drive → работа в локальном режиме (позже можно подключить).

---

## 3. Dashboard

```text
+------------------------------------------------------------------+
| ACF Studio        [ + Новый проект ]        Storage: 12.4/15 GB  |
+------------------------------------------------------------------+
| Проекты                                                          |
| +----------------+  +----------------+  +----------------+       |
| | [cover]        |  | [cover]        |  | [cover]        |       |
| | Track A        |  | Track B        |  | Track C        |       |
| | 120 BPM, trap  |  | 90 BPM, r&b    |  | draft          |       |
| | QA: pass       |  | QA: warn       |  | —              |       |
| | 2 variants     |  | 2 variants     |  |                |       |
| +----------------+  +----------------+  +----------------+       |
|                                                                  |
| Последние рендеры                                                |
| - Track A / variant_1.mp4  [pass]  [Открыть]                     |
| - Track A / variant_2.mp4  [warn]  [Открыть]                     |
|                                                                  |
| Хранилище                                                        |
| Drive: ████████░░ 12.4 / 15 GB                                   |
| Локальный кэш: 3.1 GB  [Очистить]                                |
| Дубликаты: 420 MB  [Показать]                                    |
+------------------------------------------------------------------+
```

---

## 4. Project workspace

```text
+------------------------------------------------------------------+
| Track A | Sync: ok | [Analyze] [Generate LRC] [Render] [Export]  |
+----------+---------------------------------------+---------------+
| Media    | Preview 9:16                          | Inspector     |
|          |                                       |               |
| Audio    |        +-------------------+          | [Track]       |
|  track   |        |                   |          | BPM 120       |
|          |        |   video preview   |          | Key A minor   |
| Video    |        |                   |          | Genre trap    |
|  pool    |        |   + hook text     |          | Mood dark     |
|          |        |   + subtitles     |          |               |
| Fonts    |        +-------------------+          | [Lyrics]      |
|          |                                       | 24 lines      |
|          |  [Play] [Loop] [Proxy: 540p]          | [Style]       |
|          |                                       | [Footage]     |
|          |                                       | [QA]          |
+----------+---------------------------------------+---------------+
| Timeline                                                          |
| audio  ~~~~~~|~~~~~~~|~~~~~~~|~~~~~~~|~~~~~~~|~~~~~~~|~~~~~~~      |
| beats  |    |    |    |    |    |    |    |    |    |    |         |
| cuts   ^    ^    ^    ^    ^    ^    ^    ^    ^    ^              |
| subs   [hook][ line ][ line ][ line ][ line ]                     |
| video  [ clip 1 ][ clip 2 ][ clip 3 ][ clip 4 ]                   |
+------------------------------------------------------------------+
```

Панели инспектора:
- **Track** — BPM, key, genre, mood, sections, confidence, «Переанализировать».
- **Lyrics** — список строк, флаги, переход в редактор.
- **Style** — шрифт, размер, цвет, обводка, safe zones, пресеты.
- **Footage** — storyboard, lock/swap/exclude.
- **QA** — статус, метрики, контактный лист.

---

## 5. LRC editor

```text
+------------------------------------------------------------------+
| LRC Editor   [Import] [Export LRC] [Export ASS] [Validate]       |
+------------------------------------------------------------------+
| Waveform + beat grid                                             |
| ~~~~|~~~~|~~~~|~~~~|~~~~|~~~~|~~~~|~~~~|~~~~|~~~~|~~~~|~~~~     |
|      [ line 1 ] [ line 2 ] [ line 3 ] [ line 4 ]                 |
+------------------------------------------------------------------+
| Lines                              | Inspector                  |
| 00:12.00  первая строка       [ok] | Start: 12.00  [nudge -10]  |
| 00:14.50  вторая строка      [⚠]  | End:   14.50  [nudge +10]  |
| 00:17.20  третья строка      [ok] | Text:  [..............]    |
| ...                                | [Split] [Merge] [Delete]   |
|                                    | [Tap sync] [Snap to beat]  |
|                                    |                            |
| Flags:                             | Normalization              |
| ⚠ low confidence (2)               | ✓ collapse spaces          |
| ⚠ unknown word (1)                 | ✓ unify quotes             |
| ⚠ too fast (3)                     | ✓ strip [Chorus]           |
|                                    | ⚠ stylized vowels (5)      |
|                                    | [Apply] [Preview diff]     |
+------------------------------------------------------------------+
```

Взаимодействия:
- Клик по строке → seek.
- Drag границы → изменение start/end.
- Space → play/pause; Loop → повтор строки.
- `S` → split; `M` → merge; `[`/`]` → nudge.
- `T` → tap sync.
- `Ctrl+Z` / `Ctrl+Shift+Z` → undo/redo.
- Snap to beat включается/выключается.

---

## 6. Fragment picker

```text
+------------------------------------------------------------------+
| Fragment Picker                        Target: 15–20 sec         |
+------------------------------------------------------------------+
| Candidates:                                                      |
| [1] 01:02–01:20  energy 0.91  vocal 0.8  hook "первая строка"    |
| [2] 01:45–02:03  energy 0.88  vocal 0.7  hook "вторая строка"    |
| [3] 00:30–00:48  energy 0.72  vocal 0.6  hook "..."              |
|                                                                  |
| Selected: 01:02–01:20                                            |
| Lyrics in fragment:                                              |
|  01:02.10  первая строка                                         |
|  01:04.50  вторая строка                                         |
|  ...                                                             |
|                                                                  |
| [Play candidate] [Use this] [Manual range]                       |
+------------------------------------------------------------------+
```

---

## 7. Storyboard

```text
+------------------------------------------------------------------+
| Storyboard   Variant 1   [Regenerate] [Seed: 12345]              |
+------------------------------------------------------------------+
| Cut 1 (0.0–2.0)   Cut 2 (2.0–4.0)   Cut 3 (4.0–6.0)             |
| +-------------+   +-------------+   +-------------+              |
| |  [thumb]    |   |  [thumb]    |   |  [thumb]    |              |
| | pool_1 4.2s |   | pool_2 1.0s |   | pool_1 6.4s |              |
| | motion 0.8  |   | motion 0.6  |   | motion 0.7  |              |
| | [lock][swap]|   | [lock][swap]|   | [lock][swap]|              |
| +-------------+   +-------------+   +-------------+              |
|                                                                  |
| [Auto-plan] [Shuffle] [Exclude selected] [Trim]                  |
+------------------------------------------------------------------+
```

---

## 8. Style & fonts

```text
+------------------------------------------------------------------+
| Style & Fonts                                                    |
+------------------------------------------------------------------+
| Font: [Inter ▾]  Weight: [Bold ▾]  Cyrillic: ✓                   |
| Preview: "Первый дубль"                                          |
|                                                                  |
| Size: [72]  Color: [■]  Outline: [■]  Width: [4]                 |
| Shadow: [✓]  Box: [ ]  Letter spacing: [0]                       |
|                                                                  |
| Safe zones: Top 250 / Bottom 350                                 |
| Animation: [Fade ▾]  Karaoke: [ ]                                |
|                                                                  |
| Presets: [Hook Dark] [Hook Light] [Lyrics Clean] [Caption]       |
|                                                                  |
| [Apply to hook] [Apply to lyrics] [Save preset]                  |
+------------------------------------------------------------------+
```

---

## 9. Render queue

```text
+------------------------------------------------------------------+
| Render Queue                                                     |
+------------------------------------------------------------------+
| Job r1  Track A  variant 1/2                                     |
| [██████████░░░░] 68%  Rendering segments...                      |
| [Cancel] [Logs]                                                  |
|                                                                  |
| Job r2  Track A  variant 2/2                                     |
| [queued]                                                         |
|                                                                  |
| Completed:                                                       |
| ✓ variant_1.mp4  [QA pass] [Open] [Drive] [Telegram]             |
| ⚠ variant_2.mp4  [QA warn] [Open] [Fix]                          |
+------------------------------------------------------------------+
```

---

## 10. QA panel

```text
+------------------------------------------------------------------+
| QA Report — variant_1                          Status: PASS 0.94 |
+------------------------------------------------------------------+
| ✓ media.resolution        1080x1920                              |
| ✓ media.duration          18.000s / 18.000s                      |
| ✓ sync.scene_cut          max 33ms, mean 12ms, 9/9               |
| ✓ subs.coverage           100%                                   |
| ⚠ subs.reading_speed      max 16.2 cps (limit 15)                |
| ✓ audio.loudness          -14.2 LUFS                             |
| ✓ visual.black_freeze     none                                   |
|                                                                  |
| Scene vs Cut:                                                    |
| expected  |    |    |    |    |    |    |    |    |              |
| detected  |    |    |    |    |    |    |    |    |              |
|           ^ ok   ^ ok   ^ ok   ^ +33ms                           |
|                                                                  |
| [Contact sheet] [LLM review] [Fix sync] [Re-render]              |
+------------------------------------------------------------------+
```

---

## 11. Simple mode wizard

```text
Step 1/6  Import track
Step 2/6  Analysis (BPM, genre, mood, sections)
Step 3/6  Lyrics (auto LRC + quick edit)
Step 4/6  Fragment (auto pick + preview)
Step 5/6  Look (footage + font preset)
Step 6/6  Render (2 variants + QA)
```

На каждом шаге:
- «Назад / Далее»;
- «Auto» (принять рекомендацию);
- «Pro mode» (открыть детальный редактор);
- «Пропустить» (если шаг необязателен).

---

## 12. Empty / error states

- **Нет проектов:** onboarding CTA.
- **Нет футажей:** «Загрузите видео или используйте тестовый пул».
- **Нет LRC:** «Сгенерировать автоматически / загрузить текст».
- **Нет GPU:** «Рендер на CPU будет медленнее» + настройка.
- **Ошибка Drive:** «Повторить», «Работать локально».
- **QA fail:** список проблем + «Исправить и перерендерить».
- **Конфликт синхронизации:** выбор версии + бэкап.

---

## 13. Keyboard shortcuts (Pro mode)

| Клавиша | Действие |
|---|---|
| Space | Play / pause |
| L | Loop selected line |
| S | Split line |
| M | Merge lines |
| `[` / `]` | Nudge ±10 ms |
| T | Tap sync |
| B | Toggle snap to beat |
| Ctrl+Z | Undo |
| Ctrl+Shift+Z | Redo |
| Ctrl+S | Save EDL |
| Ctrl+Enter | Render |
| Esc | Close panel |
