# ACF Studio — LLM Skills

Declarative skills used by the AI layer. Each skill is a folder:

```text
skills/<name>/
  SKILL.md       # role, inputs, rules, constraints
  schema.json    # JSON Schema for the expected model output
  examples.json  # few-shot examples (input + expected output)
```

## Rules

1. **AI proposes, deterministic code verifies.** Skills never compute BPM, beat
   timings, cut frames, loudness or subtitle timings — these come from the
   deterministic pipeline and are passed in as context.
2. Every response is validated against `schema.json` (Pydantic) before use.
3. On validation failure the runner retries once or twice with the validation
   error included, then fails the step.
4. Raw responses are logged for debugging, with secrets stripped.
5. Skill outputs must not contain markdown fences around JSON.

## Skills

| Skill | Purpose | Milestone |
|---|---|---|
| `moment_analyst` | Describe the atmosphere/hook of the selected fragment | M5 |
| `lyrics_fragment_picker` | Pick lines that belong to the fragment when timings are weak | M3 |
| `promo_producer` | Generate video hook, post caption, filming idea, 3-step strategy | M5 |
| `plan_critic` | Validate promo plan against rules and tone | M5 |
| `video_critic` | Vision review of contact-sheet frames | M5 |
