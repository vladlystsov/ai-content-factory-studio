# Установка ACF Studio (Windows MVP)

Пошаговая инструкция для чистой машины Windows 10/11. После установки приложение запускается
локально в браузере (Edge/Chrome) по адресу `http://127.0.0.1:8000`.

## 1. Требования

- Windows 10/11 x64.
- **Python 3.11+** (рекомендуется 3.12): <https://www.python.org/downloads/windows/> — при установке
  отметьте «Add python.exe to PATH».
- **Node.js 20+** (нужен для сборки фронтенда): <https://nodejs.org/>.
- **FFmpeg и ffprobe** — для импорта не-WAV аудио, анализа видео и рендера:
  ```powershell
  winget install Gyan.FFmpeg
  ```
  Либо положите `ffmpeg.exe` / `ffprobe.exe` в `C:\ffmpeg\bin` или укажите пути в `.env`
  (`ACF_FFMPEG_PATH`, `ACF_FFPROBE_PATH`). После установки перезапустите терминал.
- Опционально: NVIDIA GPU + драйвер (ускорение `h264_nvenc`; без него используется CPU `libx264`).
- Опционально: [Ollama](https://ollama.com/) для LLM-генерации промо-планов.
- Опционально: Google Cloud OAuth credentials для синхронизации с Google Drive.

## 2. Быстрая установка

Из корня репозитория:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

Скрипт создаёт `.venv`, устанавливает Python-зависимости, копирует `.env.example` в `.env` (если
`.env` ещё нет), ставит npm-зависимости и собирает `web/dist`.

Затем проверьте `.env` (минимально можно ничего не менять — приложение запустится в локальном
режиме без Google) и запустите:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run.ps1
```

или двойным кликом по `scripts\run.bat`. Сервер поднимется на `127.0.0.1:8000`, браузер откроется
автоматически. Остановить — `Ctrl+C` в окне терминала.

Полезные флаги `scripts\run.ps1` / `scripts\run_app.py`:

- `-NoBrowser` — не открывать браузер;
- `-Reload` — авто-перезагрузка backend при разработке;
- `-Port 8010` — другой порт (не забудьте поправить `GOOGLE_REDIRECT_URI`);
- `-Window` — открыть в отдельном окне приложения (pywebview/WebView2) вместо вкладки браузера.

Режим окна (без отдельной вкладки браузера):

```powershell
.\.venv\Scripts\python.exe scripts\run_app.py -Window
```

Для режима окна нужен WebView2 Runtime (обычно уже установлен в Windows 10/11 вместе с Microsoft Edge).
Если pywebview/WebView2 недоступен, приложение автоматически откроет обычный браузер.

## 3. Ручная установка

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

cd web
npm install --no-audit --no-fund
npm run build
cd ..

copy .env.example .env
.\.venv\Scripts\python.exe scripts\run_app.py
```

Проверка без запуска сервера:

```powershell
.\.venv\Scripts\python.exe -m ruff check app tests scripts migrations
.\.venv\Scripts\python.exe -m pytest -q
```

## 4. Первый запуск (onboarding)

1. Откройте `http://127.0.0.1:8000`.
2. Нажмите **«Войти через Google»** (если настроен OAuth) или **«Продолжить в локальном режиме»**.
3. Мастер знакомства проведёт по шагам:
   - **Старт** — что умеет приложение;
   - **Аккаунт** — вход и статус Google Drive;
   - **Папка** — где лежат проекты (`workspace/`), папка синхронизации в Drive;
   - **Диагностика** — проверка FFmpeg, кодировщика, диска, OAuth, LLM и Telegram; кнопка
     «Проверить снова» и подсказки, чего не хватает;
   - **Первый проект** — создание проекта.
4. Мастер можно пропустить, а позже открыть снова: **Настройки → Пройти знакомство заново**.

## 5. Настройки в интерфейсе

Раздел **«Настройки»** на главной странице позволяет менять без перезапуска:

| Параметр | Значения | Назначение |
|---|---|---|
| Видеокодер | `auto`, `nvenc`, `libx264` | `auto` пробует NVENC и откатывается на CPU |
| `QA_STRICT` | вкл/выкл | блокировать экспорт ZIP/Drive/Telegram при QA `fail` |
| LLM-провайдер | `none`, `ollama`, `groq` | генерация промо-плана; `groq` зарезервирован |
| LLM-модель | строка | например, `qwen2.5:3b` |
| Ollama URL | URL | по умолчанию `http://127.0.0.1:11434` |
| Язык промо-текстов | `auto`, `ru`, `en` | язык текстов, которые генерирует LLM |

Локальные переопределения хранятся в `workspace/settings.local.json` (не коммитится) и по
умолчанию имеют приоритет над `.env`. Кнопка **«Сбросить к .env»** удаляет переопределения.
Секреты (Google Client Secret, Telegram Bot Token, Groq API key) задаются только в `.env`.

Там же доступны:

- **Кэш и диск** — размер `workspace/cache` и безопасная очистка кэша;
- **Логи и диагностика** — просмотр `workspace/logs/acf.log` и скачивание ZIP с логами,
  диагностикой и безопасными настройками (без секретов);
- **Знакомство** — повторный запуск мастера.

## 6. Переменные `.env`

Основные (полный список — в `.env.example`):

- `ACF_WORKSPACE_ROOT=workspace` — рабочая папка (проекты, БД, кэш, логи, `.token_key`).
- `ACF_HOST=127.0.0.1`, `ACF_PORT=8000` — адрес локального сервера.
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `DRIVE_SCOPE=full|file`,
  `DRIVE_ROOT_FOLDER=AI Content Factory` — Google OAuth и Drive.
- `ACF_LOCAL_MODE_ENABLED=true` — разрешить вход без Google.
- `ACF_RENDER_ENCODER=auto`, `ACF_QA_STRICT=false` — рендер и QA-гейт.
- `ACF_LLM_PROVIDER=none|ollama`, `ACF_LLM_MODEL=...`, `ACF_OLLAMA_URL=...`,
  `ACF_CONTENT_LANGUAGE=auto|ru|en`.
- `ACF_TELEGRAM_BOT_TOKEN`, `ACF_TELEGRAM_CHAT_ID` — экспорт в Telegram.
- `ACF_LOG_LEVEL=INFO`, `ACF_LOG_MAX_BYTES`, `ACF_LOG_BACKUPS` — ротация `workspace/logs/acf.log`.

## 7. Google Drive (опционально)

1. В [Google Cloud Console](https://console.cloud.google.com/) создайте проект и включите
   **Google Drive API**.
2. OAuth consent screen: External + Testing, добавьте свой аккаунт в Test users.
3. Credentials → OAuth client ID → Web application; Authorized redirect URI:
   `http://127.0.0.1:8000/auth/google/callback`.
4. Заполните `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` в `.env`, перезапустите приложение.
5. Войдите через Google. В Testing mode refresh token живёт 7 дней; при истечении UI предложит
   «Войти снова», локальные проекты не теряются.

## 8. Ollama (опционально)

```powershell
ollama pull qwen2.5:3b
ollama serve
```

В `.env`: `ACF_LLM_PROVIDER=ollama`, `ACF_LLM_MODEL=qwen2.5:3b` (или выберите в «Настройках»).
Если Ollama недоступна или вернула некорректный JSON, промо-план строится детерминированно, а
метаданные попыток сохраняются в `promo_meta.json`.

## 9. Telegram (опционально)

Создайте бота через @BotFather, укажите `ACF_TELEGRAM_BOT_TOKEN` и `ACF_TELEGRAM_CHAT_ID` в
`.env`, перезапустите сервер. Кнопка «В Telegram» появится в QA-панели редактора.

## 10. Десктопная сборка Windows (PyInstaller + pywebview)

Для сборки локального desktop-бандла (без установки Python/Node у конечного пользователя):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

Скрипт собирает `web/dist`, ставит `requirements-desktop.txt` (`pywebview`, `pyinstaller`) и
создаёт папку `dist\ACF Studio\` с `ACF Studio.exe`.

Запуск собранного приложения:

```powershell
& "dist\ACF Studio\ACF Studio.exe"
```

Полезные флаги: `-Port 8010`, `-NoBrowser` (только сервер), `-Browser` (принудительно открыть
вкладку браузера вместо окна). Рабочая папка по умолчанию — `workspace/` рядом с exe; `.env`
кладётся рядом с exe (можно скопировать из `.env.example` из репозитория).

Ограничения MVP-бандла:
- FFmpeg не входит в поставку (см. раздел 1).
- Сборка не подписана кодовой подписью (SmartScreen может показать предупреждение).
- Для окна приложения нужен WebView2 Runtime (обычно уже есть в Windows 10/11).

## 11. Лицензии

- Код проекта распространяется по лицензии репозитория.
- Основные Python-зависимости: FastAPI, Uvicorn, Pydantic, SQLAlchemy, Alembic, httpx,
  cryptography, python-multipart (в основном MIT/BSD/Apache-2.0).
- Frontend: React, React DOM, Vite, TypeScript (MIT/BSD/Apache-2.0).
- Десктопная упаковка: pywebview (BSD-3-Clause), PyInstaller (GPL-2.0 with exception for bundled apps;
  уточняйте условия перед коммерческим распространением бандла).
- FFmpeg — отдельный исполняемый файл, не входит в поставку; лицензия зависит от сборки
  (LGPL 2.1+ или GPL 2+ для сборок с `--enable-gpl`). Устанавливайте FFmpeg самостоятельно с
  соблюдением его лицензии.
- Опциональные ML-зависимости из `requirements-ml.txt` (laion-clap, torch и др.) имеют собственные
  лицензии; они не входят в базовую установку.

Подробности по проблемам — в [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
