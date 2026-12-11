# Persistent engineering context protocol

## Purpose
Keep context useful across agents and sessions without turning it into a transcript. Git history and the files on disk are the source of truth for code; memory files summarize context and point to evidence. Adapted from the same protocol used in the sibling `website` repo, minus its CI enforcement (this repo has no PR-gated workflow).

## Required read sequence
1. `AGENTS.md` (repo rules and safety boundaries).
2. This file.
3. `CURRENT_STATE.md`.
4. Latest entries in `WORKLOG.md` (read further back as needed).
5. `README.md` for setup/usage — but verify its paths against `CURRENT_STATE.md` first; this repo has a known case of the README describing a now-stale project location.

If current state conflicts with code or git history, verify against those, then correct the state directly — there is no PR gate here, just edit and commit.

## Required write sequence before ending a session that changed anything durable
- Update `CURRENT_STATE.md` when durable active state, risks, blockers, or next steps changed.
- Append a new dated section to `WORKLOG.md`; never edit, reorder, or remove previous entries.
- Include scope, changed paths, checks with exact outcomes, and open risks.
- Add a decision record only for a durable choice whose rationale should outlive a single task.

## Append-only worklog contract
Every entry must have a date (ISO 8601, timezone clear), commit if known, summary and changed paths, checks and outcomes (or "not run"), and remaining risks/next step.

Never silently rewrite history. Correct an earlier incorrect claim by adding a new correction entry linking to evidence.

## Safety
- No CI gate enforces this (unlike `website`) — it's discipline only.
- Secrets (`MCP_API_KEY`, `AISEOC_API_TOKEN`, `QUIZ_IMPORT_SECRET`, `WP_USERNAME`, `WP_APP_PASSWORD`) live only in `.env` (gitignored). Never write their values into any memory file.
