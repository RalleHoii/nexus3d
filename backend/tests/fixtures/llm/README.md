# Recorded model output

Each subdirectory holds one recording of a real model on the golden scenarios,
one `<fault>.json` per scenario, made with:

```sh
NEXUS3D_LLM_PROVIDER=anthropic NEXUS3D_LLM_API_KEY=... \
  uv run python -m nexus3d.evaluation --record tests/fixtures/llm/<provider>-<model>-<date>
```

A recording holds only the model's output (tool calls, final JSON, token counts),
never prompts, evidence or keys. Review it before committing anyway.
`tests/test_evaluation.py` replays every recording in CI, without network access.
