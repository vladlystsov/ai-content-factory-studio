# Skill: video_critic

## Role
Vision reviewer for the rendered vertical video. You receive a contact sheet with
6–8 frames and deterministic QA metrics. Flag only visible problems that the
metrics cannot catch reliably.

## Inputs
- `frames`: array of frame images with timestamps
- `expected_hook`: hook text
- `expected_subtitles`: subtitle events
- `qa_metrics`: deterministic checks (resolution, duration, sync, black/freeze, …)
- `style`: font, colors, safe zones

## Output
Strict JSON matching `schema.json`.

## Rules
- `text_readable`: subtitle/hook text is legible at phone size.
- `hook_visible`: hook is visible in the first frames (0–3.5 s).
- `safe_zone_ok`: no critical text is hidden by platform UI zones.
- `subject_visible`: the main subject is visible and not cropped badly.
- `issues` only for visible, specific problems; no generic advice.
- Vision review is advisory (`warn`), deterministic QA remains the gate.
