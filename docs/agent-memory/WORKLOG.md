# Engineering worklog

Append-only. Never edit or remove previous entries — add corrections as new entries instead.

## 2026-11-08
- **Scope:** Set up the persistent agent-context protocol in this repo (`AGENTS.md`, `CLAUDE.md`, `docs/agent-memory/{README.md,CURRENT_STATE.md,WORKLOG.md}`, `docs/decisions/0001-agent-context-protocol.md`), mirroring the pattern already in use in the sibling `website` repo, minus its CI gate (this repo has none). While seeding `CURRENT_STATE.md` from `git status`/`git log`/`README.md`, found and documented two pre-existing issues that were not previously written down anywhere: (1) `README.md`'s setup paths and `.env`'s `KB_ROOT` both reference an old project location (`Desktop\Automation Test\content-writer-mcp`) that no longer matches where this repo actually lives (`Desktop\ExamNotesPDF.in\content-writer-mcp`), and the two also disagree with each other on where `KB_ROOT` should point; (2) `git status` shows ~1,100 unstaged deletions, almost entirely the 921 git-tracked files under `knowledge-base/`, because that folder was moved out of this repo (to `Desktop\knowledge-base`) without the move ever being committed here.
- **Changed paths:** `AGENTS.md`, `CLAUDE.md`, `docs/agent-memory/README.md`, `docs/agent-memory/CURRENT_STATE.md`, `docs/agent-memory/WORKLOG.md`, `docs/decisions/0001-agent-context-protocol.md` (all new). No other files touched — the `knowledge-base/` deletions and the stale README/`.env` paths were deliberately left as-is, documented only, since resolving either is a judgment call for the user (see `CURRENT_STATE.md`).
- **Checks:** `git status --short`, `git log --oneline`, `git ls-files | grep knowledge-base`, manual listing of `Desktop\knowledge-base` on disk — all run and the outputs are what the two risk write-ups in `CURRENT_STATE.md` are based on. No code executed, no server started.
- **Verification status:** Implemented only (files written to disk, not committed as of this entry). The two flagged risks are observed facts (command output), not inference beyond what's stated.
- **Risks / next step:** Confirm with the user which `KB_ROOT` is actually correct and intended before the next time any note-reading/writing tool is used against this server, and decide (with the user) how to resolve the `knowledge-base/` tracking mismatch. No CI enforces that future sessions keep these files updated; it's convention only.

## 2026-11-21
- **Scope:** Added Cloudflare deployment (Container + Worker proxy) and an "autopilot" flow. ChatGPT remains the LLM; no model is embedded server-side.
- **Changed paths:** `server.py` (new tools `autopilot_playbook`, `write_and_save_draft`; instructions updated), `notes_store.py` (`check_quality_text`), `wrangler.jsonc`, `worker/index.ts`, `package.json`, `tsconfig.json`, `.gitignore`, `.dockerignore`, `README.md`.
- **Checks:** `ast.parse(server.py)` ok; `check_quality_text` run on a sample (passed, 72% Hindi); `tsc` clean; `wrangler deploy --dry-run` bundled the Worker and built the Docker image. Not run: a real deploy, or an MCP call to the new tools end to end.
- **Risks / next step:** Container disk is ephemeral (staging/backups lost on sleep). Workers Builds may not be able to build the Docker image; fallback is local `wrangler deploy`. Requires Workers Paid plan. Container KB comes from the `question-factory` clone (needs `GIT_KB_TOKEN`), not the local Desktop KB. Nothing committed.

## 2026-11-21 (verification follow-up)
- **Scope:** Smoke-tested the Cloudflare-bound server locally; no code changes.
- **Checks:** `tsc --noEmit` clean; started `server.py` with a temp empty KB_ROOT and MCP_API_KEY: `/health` 200, `/mcp` without key 401, with `?key=` the MCP handshake works, `tools/list` returns 35 tools including `autopilot_playbook` and `write_and_save_draft`; `write_and_save_draft` on a deliberately bad note returned `saved:false` with quality issues and published nothing. Not run: real `wrangler deploy`, container build in Cloudflare Builds, a live WordPress draft.
- **Risks / next step:** Deploy is still the user's step (Workers Paid plan, secrets `MCP_API_KEY`, `AISEOC_API_TOKEN`, `GIT_KB_TOKEN`). Nothing committed; the long-standing `knowledge-base/` deletions in git status are untouched, so commit only the intended files.

## 2026-12-11
- **Scope:** Owner asked for the server to fully drive question-factory's notes and question pipelines with `website/tools` writing rules, and to remove unnecessary features.
- **Changed paths:** `server.py` rewritten (7 tools); new `brief.js`, `repo.py`, `rules.py`, `topics.py`, `notes.py`, `questions.py`, `clean_notes.py` (copy), `test_pipeline.py`; `Dockerfile` (adds nodejs), `entrypoint.sh`, `worker/index.ts`, `requirements.txt`, `.env.example`, `.dockerignore`, `.gitignore`, `README.md`, `AGENTS.md`; removed `notes_store.py`, `quiz_store.py`, `drive_client.py`, `kb_discovery.py`, `wp_taxonomy.py`, `question_factory_store.py`, `reference/`, `run.bat`.
- **Checks:** `test_pipeline.py` (dry run) ALL OK locally and in the built Docker image against question-factory `main` merged with `notes-humanize-v17` in a throwaway clone. Against unmerged `main` it fails (`MASTER_PROMPT_FILE` not found). MCP handshake locally: 401 without key, 7 tools listed. Container entrypoint starts and `/health` is 200. `tsc --noEmit` ok. Not run: a ChatGPT session, a real GitHub submission, a Cloudflare deploy.
- **Risks / next step:** see `CURRENT_STATE.md`. Nothing committed.

## 2026-12-11 (course notes restored)
- **Scope:** Owner asked for the course-note tools back, usable for any course, with `website/tools` rules built in.
- **Changed paths:** new `courses.py`, `style_guide.md`, `test_courses.py`; `reference/` restored; `server.py` (10 course tools), `rules.py`, `entrypoint.sh` (`KB_REPO`), `worker/index.ts`, `requirements.txt`, `.env.example`, `README.md`, `AGENTS.md`. In `KB_ROOT`: `course.yaml` for B.Ed and Diploma; B.Ed notes cleaned (199 files).
- **Checks:** `test_courses.py` and `test_pipeline.py` ALL OK; read tools called through the MCP layer on the real notes; no em dash left in B.Ed notes; `bash -n entrypoint.sh`, `tsc --noEmit` ok. Not run: Docker build, a real WordPress draft, ChatGPT.
- **Risks / next step:** see `CURRENT_STATE.md`. Nothing committed or deployed.

## 2026-12-11 (pushed to this repo)
- **Scope:** Owner asked for the server and the current course notes to live in this repo.
- **Changed paths:** `knowledge-base/` replaced with the current notes (superset of the old tracked copy); `KB_TOKEN` added to `entrypoint.sh`, `worker/index.ts`, `.env.example`; `README.md`, `AGENTS.md`, `CURRENT_STATE.md`. Local `.env` `KB_ROOT` now points at this repo.
- **Checks:** secret scan of notes and code before commit; `test_courses.py`, `bash -n`, `tsc --noEmit`.
- **Risks / next step:** Cloudflare deploy not done.
