# AI Content Factory Studio — Data Model

Версия: 0.2  
Связанные документы: `PRODUCT_SPEC.md`, `ARCHITECTURE.md`, `ROADMAP.md`

---

## 1. Принципы

1. **`project.json` — источник истины для переносимости.** БД — индекс и кэш.
2. **Все артефакты версионируются.** LRC, EDL, analysis, QA, manifest.
3. **Никаких абсолютных путей в облаке.** Только относительные пути + `drive_file_id`.
4. **Хэши для дедупликации.** SHA-256 для файлов, стабильные ID для сущностей.
5. **JSON-схемы валидируются Pydantic.** Обратная совместимость через `schema_version`.

---

## 2. Реляционная модель (MVP, SQLite/Postgres)

### 2.1 users
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| google_sub | TEXT UNIQUE | `sub` из Google ID token |
| email | TEXT | |
| name | TEXT | |
| picture_url | TEXT | |
| locale | TEXT | ru/en |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |
| deleted_at | TIMESTAMP NULL | soft delete |

### 2.2 sessions
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK | |
| token_hash | TEXT UNIQUE | хэш сессионного токена |
| expires_at | TIMESTAMP | |
| created_at | TIMESTAMP | |
| user_agent | TEXT | |
| ip | TEXT | |

### 2.3 oauth_tokens
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK | |
| provider | TEXT | `google` |
| access_token_enc | BLOB | зашифровано |
| refresh_token_enc | BLOB | зашифровано |
| scopes | TEXT | JSON/space-separated |
| expires_at | TIMESTAMP | |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

### 2.4 workspaces
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK | |
| name | TEXT | |
| drive_root_id | TEXT | ID папки `AI Content Factory` |
| settings_json | JSON | |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

### 2.5 projects
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| workspace_id | UUID FK | |
| name | TEXT | |
| slug | TEXT | для папки |
| drive_folder_id | TEXT | |
| manifest_revision | INTEGER | |
| status | TEXT | draft/analyzing/ready/rendering/done/error |
| settings_json | JSON | fps, resolution, style defaults |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |
| deleted_at | TIMESTAMP NULL | |

### 2.6 project_members (P2)
| Поле | Тип | Примечание |
|---|---|---|
| project_id | UUID FK | |
| user_id | UUID FK | |
| role | TEXT | owner/editor/viewer |

### 2.7 assets
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| project_id | UUID FK | |
| kind | TEXT | audio/video/image/font/render |
| role | TEXT | source/pool/font/output |
| original_name | TEXT | |
| local_path | TEXT | относительно workspace |
| drive_file_id | TEXT NULL | |
| sha256 | TEXT | |
| size_bytes | INTEGER | |
| mime | TEXT | |
| duration_sec | REAL NULL | |
| width | INTEGER NULL | |
| height | INTEGER NULL | |
| fps | REAL NULL | |
| status | TEXT | pending/ready/missing/error |
| meta_json | JSON | |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

Индексы: `(project_id, kind)`, `(sha256)`.

### 2.8 tracks
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| project_id | UUID FK | |
| asset_id | UUID FK | аудио |
| title | TEXT | |
| artist | TEXT | |
| category | TEXT | beats/first_vocal/releases |
| bpm | REAL NULL | |
| key_note | TEXT NULL | |
| key_mode | TEXT NULL | major/minor |
| genre | TEXT NULL | |
| mood | TEXT NULL | |
| language | TEXT NULL | |
| duration_sec | REAL | |
| analysis_json | JSON | полный `TrackAnalysis` |
| analysis_path | TEXT NULL | путь к `tracks/<track_id>/track_analysis.json` (M2) |
| analysis_revision | INTEGER | растёт при каждом анализе/правке (M2) |
| analysis_version | TEXT | модель/версия |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

### 2.9 lyrics_documents
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| track_id | UUID FK | |
| source | TEXT | whisper/aligned/manual/imported |
| language | TEXT | |
| raw_text | TEXT | исходный текст |
| normalized_text | TEXT | после правил |
| lrc_text | TEXT | экспорт |
| status | TEXT | draft/ready/error |
| version | INTEGER | |
| confidence | REAL | |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

### 2.10 lyrics_lines
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| document_id | UUID FK | |
| index | INTEGER | порядок |
| start_ms | INTEGER | |
| end_ms | INTEGER | |
| text | TEXT | display-текст |
| raw_text | TEXT | исходный |
| confidence | REAL | |
| flags_json | JSON | low_confidence/unknown_word/too_fast/... |
| created_at | TIMESTAMP | |

### 2.11 lyrics_words
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| line_id | UUID FK | |
| index | INTEGER | |
| start_ms | INTEGER | |
| end_ms | INTEGER | |
| text | TEXT | |
| confidence | REAL | |

### 2.12 footage_assets
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| project_id | UUID FK | |
| asset_id | UUID FK | |
| analysis_json | JSON | `FootageAnalysis` |
| tags_json | JSON | |
| favorite | BOOLEAN | |
| excluded | BOOLEAN | |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

### 2.13 fonts
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| asset_id | UUID FK NULL | |
| family | TEXT | |
| style | TEXT | |
| weight | INTEGER | |
| has_cyrillic | BOOLEAN | |
| license | TEXT | OFL/Apache/custom |
| source | TEXT | bundled/user |
| path | TEXT | |
| created_at | TIMESTAMP | |

### 2.14 style_presets
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| project_id | UUID FK NULL | NULL = глобальный |
| name | TEXT | |
| kind | TEXT | hook/lyrics/caption |
| config_json | JSON | `SubtitleStyle` |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

### 2.15 edit_decisions (EDL)
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| track_id | UUID FK | |
| version | INTEGER | |
| edl_json | JSON | `EditDecisionList` |
| seed | INTEGER | |
| created_by | TEXT | auto/user |
| created_at | TIMESTAMP | |

### 2.16 render_jobs
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| project_id | UUID FK | |
| track_id | UUID FK | |
| edl_id | UUID FK | |
| status | TEXT | queued/running/done/failed/cancelled |
| progress | REAL | 0..1 |
| stage | TEXT | |
| variants | INTEGER | |
| encoder | TEXT | |
| manifest_json | JSON | |
| error | TEXT NULL | |
| created_at | TIMESTAMP | |
| started_at | TIMESTAMP NULL | |
| finished_at | TIMESTAMP NULL | |

### 2.17 render_variants
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| job_id | UUID FK | |
| index | INTEGER | 1..N |
| asset_id | UUID FK | mp4 |
| duration_sec | REAL | |
| size_bytes | INTEGER | |
| qa_status | TEXT | pass/warn/fail |
| qa_json | JSON | |
| created_at | TIMESTAMP | |

### 2.18 qa_reports
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| variant_id | UUID FK | |
| status | TEXT | |
| score | REAL | |
| report_json | JSON | `QaReport` |
| created_at | TIMESTAMP | |

### 2.19 promo_plans
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| track_id | UUID FK | |
| provider | TEXT | ollama/groq |
| model | TEXT | |
| plan_json | JSON | `PromoPlan` |
| status | TEXT | draft/validated/failed |
| created_at | TIMESTAMP | |

### 2.20 sync_items
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| project_id | UUID FK | |
| asset_id | UUID FK NULL | |
| direction | TEXT | upload/download |
| operation | TEXT | create/update/delete |
| state | TEXT | pending/running/done/failed |
| attempts | INTEGER | |
| last_error | TEXT NULL | |
| updated_at | TIMESTAMP | |

### 2.21 storage_usage
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK | |
| project_id | UUID FK NULL | |
| local_bytes | INTEGER | |
| drive_bytes | INTEGER | |
| cache_bytes | INTEGER | |
| updated_at | TIMESTAMP | |

### 2.22 jobs (общая очередь)
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| type | TEXT | analyze_track/generate_lrc/render/qa/sync |
| project_id | UUID FK | |
| payload_json | JSON | |
| status | TEXT | queued/running/done/failed/cancelled |
| progress | REAL | |
| stage | TEXT | |
| result_json | JSON NULL | |
| error | TEXT NULL | |
| cancel_requested | BOOLEAN | кооперативная отмена (M2) |
| created_at | TIMESTAMP | |
| started_at | TIMESTAMP NULL | |
| finished_at | TIMESTAMP NULL | |

### 2.23 audit_log
| Поле | Тип | Примечание |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK | |
| project_id | UUID FK NULL | |
| action | TEXT | delete/overwrite/export/... |
| entity | TEXT | |
| entity_id | TEXT | |
| meta_json | JSON | |
| created_at | TIMESTAMP | |

---

## 3. JSON-контракты

### 3.1 ProjectManifest (`project.json`)

```json
{
  "schema_version": 1,
  "project_id": "8f0c2f8e-...",
  "name": "Track Promo",
  "slug": "track-promo",
  "revision": 12,
  "device_id": "laptop-01",
  "updated_at": "2026-12-17T12:00:00Z",
  "settings": {
    "fps": 30,
    "resolution": [1080, 1920],
    "default_style_id": "hook-dark-01"
  },
  "track": {
    "asset_id": "a1",
    "title": "Track",
    "bpm": 120.0,
    "key": "A minor",
    "genre": "trap",
    "mood": "dark",
    "duration_sec": 180.0
  },
  "analysis": {
    "track_id": "t1",
    "path": "tracks/t1/track_analysis.json",
    "version": 1,
    "analysis_version": "builtin-1+heuristic-v1"
  },
  "assets": [
    {
      "id": "a1",
      "kind": "audio",
      "path": "audio/source.mp3",
      "sha256": "...",
      "size_bytes": 4673886,
      "drive_file_id": "..."
    }
  ],
  "lyrics": {
    "document_id": "l1",
    "path": "lyrics/t1/lyrics.json",
    "lrc_path": "lyrics/t1/lyrics.lrc",
    "version": 3
  },
  "edl": {
    "id": "e1",
    "path": "edl/edl_v3.json",
    "version": 3
  },
  "renders": [
    {
      "job_id": "r1",
      "path": "renders/r1",
      "qa_status": "pass"
    }
  ]
}
```

Правила:
- `revision` увеличивается при каждом изменении.
- `device_id` — для разрешения конфликтов.
- `project.json.bak` — предыдущая ревизия.
- При конфликте создаётся `project.conflict.<timestamp>.json`.

### 3.2 TrackAnalysis

```json
{
  "schema_version": 1,
  "track_id": "t1",
  "duration_sec": 180.0,
  "bpm": 120.0,
  "beat_times": [0.12, 0.62, 1.12],
  "downbeats": [0.12, 2.12],
  "key": {"note": "A", "mode": "minor", "confidence": 0.72},
  "energy": {
    "mean": 0.42,
    "curve": [{"t": 0.0, "v": 0.3}],
    "peak": 0.91
  },
  "sections": [
    {"start": 0.0, "end": 12.0, "label": "intro", "confidence": 0.8},
    {"start": 12.0, "end": 42.0, "label": "verse", "confidence": 0.7},
    {"start": 42.0, "end": 72.0, "label": "chorus", "confidence": 0.85}
  ],
  "genre": {"label": "trap", "confidence": 0.66, "alternatives": [["hip-hop", 0.2]]},
  "mood": {"label": "dark", "confidence": 0.61, "tags": ["dark", "energetic"]},
  "vocal": {"present": true, "density": 0.7},
  "features": {
    "spectral_centroid": 2100.0,
    "percussiveness": 0.8,
    "brightness": 0.55
  },
  "models": {
    "beat": "librosa-0.10",
    "genre": "clap-zero-shot-v1"
  }
}
```

### 3.3 LyricsDocument (`lyrics.json`)

```json
{
  "schema_version": 1,
  "document_id": "l1",
  "track_id": "t1",
  "language": "ru",
  "source": "aligned",
  "version": 3,
  "raw_text": "...",
  "normalized_text": "...",
  "lines": [
    {
      "index": 0,
      "start_ms": 12000,
      "end_ms": 14500,
      "text": "первая строка",
      "raw_text": "первая строка",
      "confidence": 0.92,
      "flags": [],
      "words": [
        {"index": 0, "start_ms": 12000, "end_ms": 12600, "text": "первая", "confidence": 0.95},
        {"index": 1, "start_ms": 12600, "end_ms": 14500, "text": "строка", "confidence": 0.9}
      ]
    }
  ],
  "flags": {
    "low_confidence_lines": [],
    "unknown_words": [],
    "too_fast_lines": [],
    "too_long_lines": [],
    "overlapping_lines": [],
    "empty_lines": [],
    "approximate_lines": []
  }
}
```

MVP-хранение LRC — файловое: `lyrics/<track_id>/lyrics.json` (источник истины),
`lyrics/<track_id>/lyrics.lrc` (производный interchange), бэкапы
`lyrics/<track_id>/lyrics.v<N>.json`; `project.json -> lyrics` хранит `LyricsRef` активного
трека. Таблицы `2.9–2.11` остаются целевой схемой для будущей миграции в БД.

### 3.4 LRC

Simple:
```text
[ti:Track]
[ar:Artist]
[00:12.00]первая строка
[00:14.50]вторая строка
```

Enhanced:
```text
[00:12.00]<00:12.00>первая <00:12.60>строка
```

Правила:
- Время `mm:ss.xx` или `mm:ss.xxx`.
- Поддержка нескольких таймкодов в строке.
- UTF-8 (BOM опционально); импорт cp1251.
- `offset` тег учитывается при импорте.
- Экспорт: simple + enhanced (по настройке).

### 3.5 EditDecisionList (EDL)

```json
{
  "schema_version": 1,
  "edl_id": "e1",
  "track_id": "t1",
  "fps": 30,
  "resolution": [1080, 1920],
  "duration_sec": 18.0,
  "fragment": {"start": 62.0, "end": 80.0},
  "audio": {
    "asset_id": "a1",
    "in": 62.0,
    "out": 80.0,
    "fade_in": 0.2,
    "fade_out": 0.5,
    "loudness_lufs": -14.0
  },
  "video_tracks": [
    {
      "segments": [
        {
          "asset_id": "v1",
          "in": 4.2,
          "out": 6.2,
          "timeline_start": 0.0,
          "timeline_end": 2.0,
          "speed": 1.0,
          "zoom": [1.0, 1.04],
          "transition": "cut"
        }
      ]
    }
  ],
  "subtitles": {
    "style_id": "hook-dark-01",
    "hook": {"text": "Первый дубль", "start": 0.0, "end": 3.5},
    "events": [
      {"start": 3.5, "end": 5.2, "text": "первая строка"}
    ]
  },
  "overlays": []
}
```

Правила:
- `timeline_start/end` — точные, в секундах; компилятор переводит в кадры.
- Каты должны совпадать с `cut_timestamps`.
- `seed` хранится в `edit_decisions`.

### 3.6 RenderManifest

```json
{
  "schema_version": 1,
  "job_id": "r1",
  "variant": 1,
  "fps": 30,
  "resolution": [1080, 1920],
  "duration_frames": 540,
  "duration_sec": 18.0,
  "encoder": "h264_nvenc",
  "cuts_frames": [0, 60, 120, 180, 240, 300, 360, 420, 480, 540],
  "cuts_sec": [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0],
  "segments": [
    {
      "index": 1,
      "asset_id": "v1",
      "in": 4.2,
      "out": 6.2,
      "frames": 60,
      "timeline_start_frame": 0,
      "timeline_end_frame": 60
    }
  ],
  "audio": {"asset_id": "a1", "in": 62.0, "out": 80.0},
  "subtitles": {"ass_sha256": "..."},
  "models": {"whisper": "large-v3", "alignment": "stable-ts"}
}
```

### 3.7 QaReport

```json
{
  "schema_version": 1,
  "job_id": "r1",
  "variant": 1,
  "status": "pass",
  "score": 0.94,
  "checks": [
    {
      "id": "media.resolution",
      "status": "pass",
      "metric": [1080, 1920],
      "expected": [1080, 1920]
    },
    {
      "id": "media.duration",
      "status": "pass",
      "metric_sec": 18.0,
      "expected_sec": 18.0,
      "tolerance_sec": 0.034
    },
    {
      "id": "sync.scene_cut",
      "status": "pass",
      "metric": {"max_error_ms": 33, "mean_error_ms": 12, "matched": 9, "expected": 9},
      "threshold": {"max_error_ms": 100, "mean_error_ms": 50}
    },
    {
      "id": "subs.reading_speed",
      "status": "warn",
      "metric": {"max_cps": 16.2, "events": 24},
      "threshold": {"max_cps": 15.0}
    },
    {
      "id": "audio.loudness",
      "status": "pass",
      "metric_lufs": -14.2,
      "expected_lufs": -14.0
    }
  ],
  "llm_review": {
    "status": "pass",
    "issues": [],
    "notes": "Текст читается, хук виден, субъект в кадре."
  },
  "artifacts": {
    "contact_sheet": "renders/r1/contact_sheet.jpg"
  }
}
```

### 3.8 PromoPlan

```json
{
  "schema_version": 1,
  "track_id": "t1",
  "video_hook": "Первый дубль, без правок",
  "post_caption": "Текст поста...\n\n#tag1 #tag2",
  "filming_idea": "Снять 10 секунд...",
  "promo_strategy": ["шаг 1", "шаг 2", "шаг 3"],
  "moment_analysis": {
    "section": "chorus",
    "mood": "dark",
    "energy": 0.8,
    "hook_line": "первая строка"
  },
  "validation": {
    "schema": "pass",
    "rules": "pass",
    "critic": "pass"
  }
}
```

Рядом с планом хранится sidecar `tracks/<track_id>/promo_meta.json` с метаданными
генерации: `source` (`ollama|deterministic`), `provider`, `model`, `platform`, `skills`
(`moment_analyst`, `promo_producer`, `plan_critic` — `source`, `provider`, `model`,
`attempts`, `revisions`, `error?`), `validation`, `created_at`. API `GET/POST promo`
возвращает его в поле `meta`.

---

## 4. Версионирование и миграции

- `schema_version` в каждом JSON.
- Миграции БД — Alembic.
- Миграции JSON — функции `upgrade_v1_to_v2` в `app/contracts/migrations.py`.
- При открытии старого проекта — автоматический апгрейд с бэкапом.
- `project.json.bak` хранится минимум 1 предыдущую ревизию.

---

## 5. Инварианты

1. `lyrics_lines` не пересекаются больше чем на 50 мс (кроме намеренных оверлеев).
2. `cut_timestamps` строго возрастают; первый = 0; последний = `duration`.
3. Сумма `frames` сегментов = `duration_frames`.
4. Каждый `asset.sha256` уникален в проекте (дедуп).
5. `project.json` не содержит абсолютных путей.
6. Все `drive_file_id` принадлежат папке проекта.
7. `render_manifest` воспроизводим при том же EDL + seed + версиях моделей.
