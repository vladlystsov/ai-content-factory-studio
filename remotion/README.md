# ACF Motion (Remotion MVP)

Параметрический Remotion-проект для ACF Studio.

## Идея
- Вход: `MotionRenderInput` JSON (из `GET /api/tracks/{track_id}/motion/input`).
- Рендер: детерминированные шаблоны (title/lyrics/outro), без генерации сырого TSX в рантайме.
- Выход: mp4 (полный ролик) или webm с альфой (overlay для композита в FFmpeg).

## Быстрый старт
```bash
npm install
npm run studio
```

Рендер с входом:
```bash
npx remotion render src/index.ts ACFMotion out/motion.mp4 --props=../motion_input.json
```
