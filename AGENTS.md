# Instructions for AI coding agents working in this repo

This applies to every AI coding agent: Claude Code, GitHub Copilot, ChatGPT/Codex, and other agents.

## Mandatory session start
1. Read this file and `docs/agent-memory/README.md`.
2. Read `docs/agent-memory/CURRENT_STATE.md` and the latest entries in `docs/agent-memory/WORKLOG.md`.
3. Inspect git status/log and the relevant code before editing.
4. Treat the files actually on disk as source of truth over `README.md`'s setup instructions — see the path-drift risk in `CURRENT_STATE.md` before assuming any documented path is still correct.

## Mandatory before ending a session that changed anything durable
1. Update `docs/agent-memory/CURRENT_STATE.md` if active state, risks, blockers, or next steps materially changed.
2. Append a dated entry to `docs/agent-memory/WORKLOG.md`: scope, changed paths, checks run and outcomes, remaining risks. Never rewrite or delete previous entries.
3. Add a decision record in `docs/decisions/` only for a durable choice whose rationale should outlive a single task.

## Safety
- This repo has no CI/PR gate enforcing any of the above.
- Never commit `.env` (it holds `MCP_API_KEY` and `GIT_KB_TOKEN`). Never paste these values anywhere else.
- `submit_note` / `submit_questions` write to `bugignore/question-factory`, which creates WordPress drafts. Use `QF_DRY_RUN=1` for any testing.
- `update_notes` / `delete_note` change the real course notes under `KB_ROOT`; use `test_courses.py` (temporary folder) for testing. `publish_notes` creates real WordPress drafts.
- `clean_notes.py` is a copy of `website/tools/humanizer-toolkit/clean_notes.py`; change it there, then copy.
- `knowledge-base/` is the real notes tree and this repo is public: pull before editing it, and never put secrets or personal data in it.

## Context map
- `docs/agent-memory/README.md`: context protocol.
- `docs/agent-memory/CURRENT_STATE.md`: concise current snapshot, including the known path-drift risk.
- `docs/agent-memory/WORKLOG.md`: append-only history.
- `docs/decisions/`: durable decisions.
- `README.md`: setup/usage instructions — cross-check its paths against `CURRENT_STATE.md` before following them literally.
