# AI Content Factory (Music Promo Pipeline)

Локальный Python-пайплайн для автоматической генерации вертикальных промо-роликов (9:16, 1080x1920) и AI-рекомендаций по продвижению музыкальных треков.

## Что делает пайплайн

- Следит за облачной папкой (Яндекс Диск / Google Drive) и находит новые аудиофайлы.
- Выбирает лучший 15–20 секундный фрагмент (по энергии/громкости).
- Определяет BPM, биты и строит нарезку видео по ритму.
- Транскрибирует вокал через `faster-whisper` (для демо и релизов).
- Генерирует промо-план через LLM (Ollama или Groq): хук, текст поста, идея досъемки, стратегия.
- Рендерит 2 вертикальных ролика с субтитрами (`.ass`) и отправляет результат в Telegram.

## Структура проекта

```text
ai-content-factory/
├── .env.example
├── requirements.txt
├── main.py
├── config.py
├── db.py
├── watcher.py
├── audio_analyzer.py
├── subtitle_gen.py
├── video_editor.py
├── ai_promoter.py
├── notifier.py
└── test_pipeline.py
```

## Структура папок в облаке (создается автоматически)

Внутри `BASE_SYNC_DIR`:

- `00_Video_Pool/` — исходники видео артиста (`.mp4`, `.mov`, ...)
- `01_Beats/` — биты/инструменталы
- `02_First_Vocal/` — демки/фристайлы/первые дубли
- `03_Releases/` — готовые релизы
- `04_Output/` — результаты (подпапка на каждый трек)

## Требования

- Python 3.10+ (рекомендуется 3.11)
- FFmpeg + ffprobe в `PATH`
- Для локальной LLM: Ollama
- Для транскрибации на GPU: NVIDIA GPU + CUDA-совместимый PyTorch/ctranslate2 (для `faster-whisper`)
- Для рендера на GPU: NVIDIA NVENC (`h264_nvenc`) в сборке FFmpeg (есть автоматический фоллбэк на `libx264`)

## Установка

### 1) Python-зависимости

```bash
cd ai-content-factory
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

> Примечание: `faster-whisper` и `librosa` могут подтянуть тяжелые зависимости. На Windows для GPU-варианта убедитесь, что установлен совместимый CUDA/драйвер.

### 2) FFmpeg

Установите FFmpeg и убедитесь, что команды доступны:

```bash
ffmpeg -version
ffprobe -version
```

Windows (варианты):
- `winget install Gyan.FFmpeg` (или пакет из официального сайта FFmpeg)
- добавить папку `bin` в `PATH`

### 3) Ollama (если используете локальную LLM)

1. Установите Ollama: https://ollama.com
2. Скачайте модель (пример):

```bash
ollama pull qwen2.5:14b
```

3. Убедитесь, что сервер запущен (по умолчанию `http://localhost:11434`).

Альтернатива: Groq API (бесплатный tier) — укажите `LLM_PROVIDER=groq` и `GROQ_API_KEY` в `.env`.

### 4) Настройка `.env`

Скопируйте шаблон и заполните:

```bash
copy .env.example .env   # Windows
# cp .env.example .env   # Linux/macOS
```

Минимально важно указать:
- `BASE_SYNC_DIR` — путь к синхронизируемой папке
- `LLM_PROVIDER` (`ollama` или `groq`)
- при необходимости `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`

## Запуск

```bash
python main.py
```

При старте пайплайн:
1. Создаст нужные папки внутри `BASE_SYNC_DIR` (если их нет).
2. Просканирует `01_Beats`, `02_First_Vocal`, `03_Releases` на новые файлы.
3. Запустит наблюдение за папками и будет обрабатывать новые файлы автоматически.

## Как проверить работоспособность (без реальных медиа)

В проекте есть тестовый генератор:

```bash
# Быстрый smoke-тест оркестрации (без ffmpeg/LLM/whisper, с моками)
python test_pipeline.py --mode smoke

# Только сгенерировать тестовые wav/mp4 в папку
python test_pipeline.py --mode generate-only --base-dir ./_test_data

# Полный прогон (нужны ffmpeg + зависимости + настроенный LLM)
python test_pipeline.py --mode full --base-dir ./_test_data
```

## Результат обработки

Для каждого трека создается папка:

```text
04_Output/<track_name>_<timestamp>/
├── variant_1.mp4
├── variant_2.mp4
├── subtitles.ass
└── promo_plan.md
```

`promo_plan.md` содержит BPM, распознанный текст, хук, готовый текст поста, идею досъемки и стратегию продвижения.

## Примечания

- Пайплайн не обрабатывает один и тот же файл повторно (дедуп по хэшу в SQLite).
- Для облачных загрузок есть защита: файл обрабатывается только после стабилизации размера.
- Если NVENC/CUDA/Whisper GPU недоступны, код пытается использовать безопасные фоллбэки (CPU/`libx264`) там, где это возможно.
- Для реального продакшена рекомендуется запускать на машине с FFmpeg и доступом к выбранной LLM.
