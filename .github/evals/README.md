# Evals

Behavior evals for this project. Read `docs/eval-policy.md` (installed
by `dom`) for the contract.

Plain unit tests live in `test/`. The two are not interchangeable.

## Layout

```
.github/evals/
├── ai/        — LLM behavior (hallucination, refusal, citation)
├── tools/     — MCP tool output contracts
├── skills/    — Skill/orchestration rules
├── voice/     — Persona / voice conformance
├── ui/        — Page/route contracts (Playwright + pages.yml)
├── fixtures/  — JSON inputs replayed by evals
└── run_all.py — YOUR project-local runner (installed empty, never overwritten)
```

`skills/` also holds the universal evals dom ships and overwrites on
every update — those are wired into the gate directly, not into
`run_all.py`.

## Running

```bash
.github/skills/eval-enforcement/scripts/check-policy.sh   # the ship gate
python .github/evals/run_all.py                           # project-local suites only
python .github/evals/run_all.py --only ai                 # one bucket
```

The gate is the thing that decides whether you can ship: it runs the
universal evals, the skip-safe ones, and `run_all.py` on top.

## Adding a new eval

See `docs/eval-policy.md` for the contract. The short version:

1. Pick the bucket.
2. Write `.github/evals/<bucket>/test_<name>.py`.
3. Register it in `run_all.py`.
4. Skip cleanly when the oracle is missing; exit 1 only on real regressions.

The `dom-eval-enforcer` agent (`.github/agents/dom-eval-enforcer.md`)
will gate ships on this — consult it before declaring an agent / tool
/ skill / voice / LLM-surface change done.
