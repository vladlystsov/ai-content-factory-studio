# Библиотека ассетов (manifest + SHA-256 + ленивый кэш)

Механика вдохновлена Concat: в репозиторий не попадают медиафайлы, шрифты или
карточки. Вместо этого есть внешний `manifest.json`, а файлы скачиваются по
кнопке в локальный кэш и проверяются по SHA-256. Код, шейдеры, шрифты и ассеты
Concat не копируются.

## Настройка

Укажите URL манифеста в `.env`:

```dotenv
ACF_ASSET_MANIFEST_URL=https://example.org/acf-library/manifest.json
```

Если переменная пустая, библиотека считается неподключённой: остальные разделы
редактора (локальные файлы, импорт по URL, Wikimedia Commons) работают как
раньше. Манифест кэшируется в `workspace/cache/assets/manifest.json` на 10
минут; при недоступности сети используется последняя удачная копия
(`stale: true` в ответе каталога).

## Формат манифеста

```json
{
  "version": 1,
  "name": "ACF Starter Library",
  "assets": [
    {
      "id": "sound-click-01",
      "name": "Click",
      "category": "sounds",
      "kind": "audio",
      "file": "audio/click.wav",
      "url": "audio/click.wav",
      "bytes": 1058444,
      "duration_sec": 12.0,
      "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "license": "CC0",
      "source": "https://example.org/source",
      "author": "Example Author",
      "description": "Короткий клик"
    }
  ]
}
```

Поля записи:

- `id` — уникальный идентификатор (`[A-Za-z0-9][A-Za-z0-9._:-]{0,79}`).
- `name` — отображаемое имя.
- `category` — раздел UI: `sounds`, `music`, `effects` (аудио), `fonts`
  (шрифты), `video`, `image`.
- `kind` — `audio`, `font`, `video`, `image`; может быть опущен и выводится из
  категории.
- `file` — относительный путь внутри библиотеки (без `..` и абсолютных путей).
- `url` — необязательный URL файла относительно манифеста или абсолютный
  `http(s)`. По умолчанию берётся `file`.
- `bytes` — ожидаемый размер файла; `0` означает «не проверять размер».
- `duration_sec` — длительность для аудио/видео (необязательно).
- `sha256` — 64 hex-символа, обязательная контрольная сумма файла.
- `license` — только `CC0`, `CC0-1.0`, `OFL-1.0`, `OFL-1.1`, `Apache-2.0`
  (регистр не важен). Всё остальное отбрасывается.
- `source`, `author`, `description` — метаданные для UI и атрибуции.

Записи с неизвестной категорией, недопустимой лицензией, неверным `sha256`,
несовместимым `kind` или небезопасным `file` молча пропускаются; их количество
возвращается в поле `skipped`.

## API

Все эндпоинты требуют авторизацию (сессионная cookie):

- `GET /api/library/assets/catalog?refresh=false` — каталог с флагом `cached`
  у каждого ассета.
- `POST /api/library/assets/{id}/download` — скачать файл в кэш, проверить
  размер и SHA-256. Возвращает `{asset, downloaded, bytes, file_url}`.
- `GET /api/library/assets/{id}/file` — отдать уже скачанный файл (для
  превью/импорта в проект).

Ошибки имеют формат `{"detail": {"code", "message"}}`: `library_not_configured`
(503), `library_asset_not_found` / `library_asset_not_cached` (404),
`library_manifest_unavailable` / `library_manifest_invalid` /
`library_download_failed` (502), `library_file_too_large` (413),
`library_size_mismatch` / `library_sha256_mismatch` (422).

## Кэш

```
workspace/cache/assets/
  manifest.json
  manifest.meta.json
  <sha256>/<безопасное-имя-файла>
```

Скачивание идёт во временный `.part`-файл; в целевой путь он переименовывается
только после совпадения размера и SHA-256. Повторное скачивание уже
проверенного файла не ходит в сеть. Максимальный размер одного ассета — 200 МБ,
манифеста — 1 МБ.

## UI

В редакторе каталог показывается в разделах «Аудио» (звуки, музыка, эффекты),
«Эффекты» и «Шрифты». У каждого ассета есть кнопка «Скачать»; после проверки
SHA-256 появляется кнопка «В проект», которая загружает файл из кэша в ассеты
проекта.
