# Troubleshooting ACF Studio

Перед диагностикой откройте раздел **«Диагностика»** на главной странице или **Настройки →
«Скачать диагностику (ZIP)»**. Архив содержит `diagnostics.json`, `settings.json` (без секретов)
и `logs/acf.log`.

## Backend недоступен / пустая страница

- Убедитесь, что сервер запущен: `powershell -ExecutionPolicy Bypass -File scripts\run.ps1`
  (или `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload` из корня репозитория).
- Проверьте `http://127.0.0.1:8000/api/health` — должен вернуться JSON со `status: ok`.
- Если после обновления кода UI выглядит старым, пересоберите фронтенд: `cd web; npm run build`
  (FastAPI раздаёт `web/dist`).
- Порт 8000 занят: запустите `scripts\run.ps1 -Port 8010` (или поменяйте `ACF_PORT`). Для Google
  OAuth обновите `GOOGLE_REDIRECT_URI` в `.env` и в Google Cloud Console.

## FFmpeg не найден

Диагностика покажет `media.ffmpeg` / `media.ffprobe` со статусом «Ошибка», в мастере знакомства
появится подсказка.

1. Установите: `winget install Gyan.FFmpeg`.
2. Перезапустите терминал и backend.
3. Альтернатива: положите `ffmpeg.exe`/`ffprobe.exe` в `C:\ffmpeg\bin` или задайте
   `ACF_FFMPEG_PATH` и `ACF_FFPROBE_PATH` в `.env`.
4. Нажмите «Проверить снова».

Без FFmpeg работают только WAV-импорт через stdlib, LRC и часть анализа; импорт MP3/M4A, анализ
видео и рендер недоступны.

## Рендер не появился или упал

- Проверьте очередь на вкладке **Render** редактора: статус джобы, стадию и текст ошибки.
- Убедитесь, что у проекта есть трек с аудио, лирика (ASS генерируется из LRC) и EDL/футажи.
  Без аудио/EDL рендер завершится ошибкой в `result`/`error` джобы.
- Если `ACF_RENDER_ENCODER=nvenc`, а `render.encoder` в диагностике показывает отсутствие
  `h264_nvenc` — верните `auto` или `libx264` (в `.env` или «Настройках»).
- После рендера откройте вкладку **QA**: там отчёт, контактный лист и экспорт ZIP/Drive/Telegram.

## `QA_STRICT` блокирует экспорт

Это ожидаемое поведение: при `qa_strict=true` и статусе QA `fail` экспорт ZIP / Drive / Telegram
возвращает 422 (`qa_strict_failed`). Исправьте замечания QA во вкладках Lyrics/Style/Footage,
перерендерите или отключите `QA_STRICT` в «Настройках» / на вкладке Render.

## Google OAuth

- `google_not_configured` — не заданы `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` в `.env` или
  backend не перезапущен.
- `redirect_uri_mismatch` — Authorized redirect URI в Google Cloud должен точно совпадать с
  `GOOGLE_REDIRECT_URI` (`http://127.0.0.1:8000/auth/google/callback`).
- `invalid_state` — истекла или повторно использована сессия входа; нажмите «Войти снова».
- `access_denied` — аккаунт не добавлен в Test users (OAuth consent screen в Testing) или доступ
  отклонён.
- Testing mode ограничивает refresh token 7 днями: UI покажет «Требуется повторный вход»;
  локальные проекты и файлы в Drive сохраняются.

## Google Drive синхронизация

- Кнопка «Синхронизировать» недоступна, пока Drive не подключён (`me.drive.connected=false`).
- Конфликт ревизий: приложение сохраняет копию `project.conflict.<timestamp>.json` локально и в
  Drive и сообщает, чья версия победила.
- `reauth_required`: войдите через Google заново.
- Проверьте квоту в разделе «Хранилище».

## Ollama и промо-план

- Диагностика `llm.provider` / `llm.ollama`: при `llm_provider=none` статус «Внимание» —
  это нормально, используется детерминированный план.
- Если Ollama включена, но недоступна: проверьте, что `ollama serve` запущен и
  `ACF_OLLAMA_URL` указывает на верный адрес; модель должна быть загружена (`ollama list`).
- Ошибка валидации ответа LLM не ломает генерацию: скиллы делают до 2 попыток, затем включается
  детерминированный fallback; подробности попыток — в `tracks/<id>/promo_meta.json`.

## Telegram

- Кнопка экспорта вернёт ошибку `telegram_not_configured`, если не заданы
  `ACF_TELEGRAM_BOT_TOKEN` и `ACF_TELEGRAM_CHAT_ID`, либо бот не имеет доступа к чату.
- После изменения `.env` перезапустите backend.

## Логи и диагностика

- Файл лога: `workspace/logs/acf.log` (ротация по `ACF_LOG_MAX_BYTES` / `ACF_LOG_BACKUPS`).
- В лог пишутся метод, путь и статус HTTP-запроса (без query string и заголовков), поэтому токены
  и коды OAuth туда не попадают.
- **Настройки → «Скачать диагностику (ZIP)»** или кнопка «Скачать диагностику» в панели
  «Окружение» сохраняет архив для отправки разработчику.
- **Настройки → «Очистить кэш»** освобождает `workspace/cache` (проекты и исходники не
  затрагиваются).

## Сброс локальных настроек

Если интерфейс ведёт себя странно после смены настроек, нажмите **«Сбросить к .env»** в разделе
«Настройки» или удалите `workspace/settings.local.json` при остановленном сервере.

## Десктопное окно / PyInstaller

- Окно не открывается, но сервер жив: установите Microsoft Edge WebView2 Runtime; либо запустите
  с флагом `-Browser` (`ACF Studio.exe -Browser` / `scripts\run.ps1 -Browser`).
- Белое окно: проверьте `workspace/logs/acf.log` рядом с exe; убедитесь, что `web/dist` попал в
  сборку (при ручной сборке запускайте `scripts\build_windows.ps1`, а не только PyInstaller).
- Порт уже занят: запустите с `-Port 8010`. Если старый экземпляр уже работает, launcher откроет
  его вместо повторного запуска.
- SmartScreen предупреждает о неизвестном издателе: для MVP бандл не подписан кодовой подписью;
  проверяйте происхождение сборки.
- После переноса exe на другую машину рядом с exe можно положить `.env` и папку `workspace/`
  (будет создана автоматически). Для диагностики используйте «Настройки → Скачать диагностику».
