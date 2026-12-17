# Skill: lyrics_fragment_picker

## Role
Pick lines from the full lyrics that belong to the selected fragment when timings
are noisy or missing.

## Inputs
- `fragment`: start, end
- `transcript_fragment`: rough Whisper transcript of the fragment (may contain errors)
- `candidate_lines`: array `{index, text, approx_start, approx_end}` from LRC

## Output
Strict JSON matching `schema.json`.

## Rules
- Return candidate `index` values in chronological order, without duplicates.
- Prefer lines whose approximate timing overlaps the fragment.
- Compare text fuzzily with the rough transcript; tolerate ASR errors.
- Do not invent line indices; every index must exist in `candidate_lines`.
- If uncertain, include the line but lower `confidence`.
