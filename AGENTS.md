# lean-dm: Agent Guide

This file is for coding agents and maintainers working in this repository. It describes how to work here, what is settled, and what is still open. The user-facing description lives in README.md; product and contract decisions live in decisions.md (D-01 to D-40).

## Working rules

- Work on a branch from main. Never commit to main directly; merge through a pull request.
- Keep changes focused. No drive-by formatting, import reordering, or dependency changes without approval.
- Before a commit: run the commands below, check `git status`, and stage files by explicit path.
- A product or contract choice goes into decisions.md as a new D-entry (next number: D-43).
- Pull request description: what changed and why, files touched, follow-ups, and what CI must confirm.

## Commands

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests/
ruff check dm.py model_client.py visual_director.py analyst.py arc.py campaign.py config.py ledger.py narrator_context.py steering.py storage.py style_guard.py
mypy --strict campaign.py storage.py style_guard.py
```

CI (.github/workflows/ci.yml) runs the tests, ruff, strict mypy on the three shared modules, and a Docker build. Release (release.yml) runs on tags `v*`: it tests and pushes the image to GHCR. The latest tag is v0.5.1.

Browser tests (`tests/test_web_browser.py` and the `.js` files in tests/) are skipped unless Chrome is installed.

## Architecture

- `dm.py`: Flask app, CLI, turn engine (`run_turn`, undo, retry), all `/api` routes, and application wiring.
- `model_client.py`: chat completion and streaming operations over injected transport/retry functions.
- `visual_director.py`: on-demand scene description, image generation, and picture Q&A, independent of Flask.
- `config.py`: settings schema (`FIELDS`), global and campaign scopes, validation.
- `campaign.py`: campaign paths and locks, premise composition, the character sheet, the library, the start-from-campaign seed, and the picture storage and prompt helpers. Typed for strict mypy.
- `analyst.py`: optional director's brief, OOC notes routing, prompt caps.
- `arc.py`: hidden arc planning, pacing, record pass. Debug-only exposure (D-33, D-37).
- `steering.py`: hidden narrative objective/open question plus player-perceivable live hook and progress fields.
- `ledger.py`: canon ledger operations and rendering.
- `narrator_context.py`: assembles the narrator's context and the brief field meanings.
- `storage.py`: atomic writes, JSONL append, model JSON parsing. Typed for strict mypy.
- `style_guard.py`: deterministic repetition guard. Typed for strict mypy.
- `web/`: static UI (`app.js` play screen and side panels, `config.html` settings, `now.js` Now panel). No build step.
- `styles/`: writing style presets. `docs/playtest.md`: manual playtest procedure.

## Campaign files

Each campaign folder under `campaigns/<name>/` holds: `history.jsonl` (the transcript, shown to the player and never sent to a new campaign), `character.md` and `lore.md` (fixed canon), `premise.md` (derived from the two, read by the narrator), `sheet.json` (labelled fields, with a pinned flag), `summary.md`, `ledger.json`, `briefs.jsonl`, `notes.jsonl`, `arc.json` and related arc files, `steering.json`, and `scenes/<index>/` (`scene.json` and `image.png`). The shared library lives in `campaigns/_library/` and is not a campaign.

## Settled product rules

These are decided. Do not change them without a new decision entry.

1. Only the character, the lore, and pinned sheet fields reach the model as fixed canon. Unpinned sheet fields are shown to the player and never reach the model (D-39).
2. Starting from another campaign carries over its character, lore, pinned sheet fields, and a short recent summary. It never carries over history, analyst briefs, notes, ledger, arc, or steering (D-38, D-39).
3. The visual director sees the premise (with pinned traits and appearance), the writing style, and the last three exchanges the player read, ending at the reply being illustrated. It never sees the brief, the ledger, notes, arc, steering, or unpinned sheet fields. Its picture prompt is read-only, and questions about a picture cannot change it (D-40).
4. Pictures are made only on request, off by default, and removed with the replies they belong to.
5. Arc data is hidden behind the arc debug setting (D-33, D-37). Do not add access controls or play-screen toggles for it.
6. Undo and retry roll back everything a turn wrote, including snapshots and pictures. The prompt prefix stays append-only, and a failed model call falls back without blocking play.

## Open work

These items were open at the last review. Re-check before relying on them.

1. Execute the manual playtest in docs/playtest.md, including the scripted off-arc replan scenario. No record of a completed run is in the repository.
2. Decide whether to add coverage tooling. pytest-cov is not in requirements-dev.txt, so there is no coverage baseline.
3. Widen strict mypy beyond campaign.py, storage.py and style_guard.py. Record the agreed module set and any exclusions with reasons.
4. Run a live smoke check of the Docker image (startup, /healthz, static UI, one state request). No record of one is in the repository.
5. Verify the picture call against a real image-capable model. The OpenRouter image output format is implemented but not checked against a live key; the tests use fakes.

## Known gaps (not yet tracked as issues)

- The brief's scene fields are not yet used by the visual director (needs an analyst schema change).
- No browser test covers the character sheet editor, the picture panel, or the library and start-from-campaign controls.
- No dedicated test for undoing the opening message when it un-pins the character, or for promoting an OOC note to canon.
- Library entries cannot be deleted or renamed. Sheet fields cannot be reordered. Pictures cannot be regenerated.
- The CLI cannot pick library entries or start from another campaign; those are web-only.
