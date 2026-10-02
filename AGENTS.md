# AGENTS.md — read this first

Shared memory file for every coding agent working in this repo.

## Team
Team Sol 48 — Devang, Samruddhi, Archisa. NASA Space Apps Challenge 2026.

## Timeline
Build window is **Nov 14–15, 2026**. Until then this repo is scaffolding only.

## Directory ownership
Agents must not edit outside their owner's folders.

| Folder      | Purpose                                   | Owner     |
|-------------|-------------------------------------------|-----------|
| `data/`     | Data pipeline scripts                     | Devang    |
| `engine/`   | Scoring engine                            | Devang    |
| `frontend/` | Interactive map UI                        | Samruddhi |
| `features/` | Satellite features                        | Archisa   |
| `docs/`     | Decision log, demo script, submission checklist | Archisa |
| `assets/`   | Tiny sample files ONLY — never commit large data | Shared |
| `prds/`     | Per-person PRD docs                       | Each person edits their own |

## Shared data contract
The engine emits `sites.json`; the frontend consumes it. Each site:

```json
{
  "site_id": "string",
  "score": 0-100,
  "layers": {"terrain": 0, "climate": 0, "science": 0, "solar": 0, "protection": 0},
  "vetoed": false,
  "veto_reason": "string",
  "evidence": {}
}
```

Types: `site_id` string; `score` number 0–100; `layers` has exactly the keys
`terrain`, `climate`, `science`, `solar`, `protection`; `vetoed` bool;
`veto_reason` string; `evidence` object. Do not change this schema without a
human-approved entry in the Decision log.

## Workflow rules
- `main` must always be in a working state.
- Short-lived branches only (under ~4 hours).
- Agents open PRs; **only humans merge**.
- No force-push to `main`. No rebasing `main`.

## Decision log
<!-- Append-only. Newest at the bottom. Format: YYYY-MM-DD — decision — who -->

## Handoff notes
<!-- Append-only. Newest at the bottom. Format: YYYY-MM-DD — agent/person — state, next step -->
