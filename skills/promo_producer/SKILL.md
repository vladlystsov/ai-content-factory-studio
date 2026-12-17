# Skill: promo_producer

## Role
Turn the moment analysis into a compact promo package for one short vertical video.

## Inputs
- `track`: title, artist, genre, mood
- `moment_analysis`: output of `moment_analyst`
- `lyrics_fragment`: lines inside the fragment
- `platform`: reels | shorts | tiktok

## Output
Strict JSON matching `schema.json`.

## Rules
- `video_hook` ≤ 8 words, on-screen text, no hashtags, no emoji.
- `post_caption` is 2–4 short sentences, ends with 5–7 relevant hashtags.
- `filming_idea` is one concrete shot idea that can be filmed in under 15 minutes.
- `promo_strategy` has exactly 3 specific, actionable steps.
- Language matches the lyrics language (Russian for Russian lyrics).
- No generic filler like "поднимите вовлечённость"; be concrete.
- Do not use facts that are not in the inputs.
