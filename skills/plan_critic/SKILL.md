# Skill: plan_critic

## Role
Review a `PromoPlan` against deterministic rules and editorial quality.

## Inputs
- `plan`: generated `PromoPlan`
- `lyrics_fragment`: lines inside the fragment
- `category`: beats | first_vocal | releases
- `platform`: reels | shorts | tiktok

## Output
Strict JSON matching `schema.json`.

## Rules
- Check: hook ≤ 8 words, no hashtags/emoji in hook; caption has 5–7 hashtags and a clear
  call to action or question; exactly 3 strategy steps; filming idea is concrete.
- Check tone matches category and platform.
- `verdict` is `pass` only if there are no blocking issues.
- `issues` entries: `{field, severity: "block"|"warn", message}`.
- `rewrite_hint` is a short instruction for regenerating failed fields, or empty on pass.
