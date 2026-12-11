# Current engineering state

_Last reviewed: 2026-12-11. Concise snapshot, not an event log._

## Project
MCP server (ChatGPT connector); see `README.md`. 17 tools: 10 course-note tools (`courses.py`, any course, markdown under `KB_ROOT`, WordPress drafts) and 7 for question-factory's exam notes and questions. Old direct quiz import and PDF extraction stay removed. A copy of the old folder is in `../content-writer-mcp-backup-2026-12-11/`.

## Course notes
- Notes live in this repo's `knowledge-base/`; `KB_ROOT` in `.env` points there. The older `Automation Test` folder is a stale copy: do not edit it.
- B.Ed notes were cleaned with `clean_notes.py` on 2026-12-11; originals in `_backups/bed-before-cleanup-2026-12-11*.zip`. Diploma and National Institutes notes have not been cleaned.
- Content gaps in B.Ed: 55 pending units; 256 notes marked available have no Hindi; 59 have no `syllabus_topics`.
- This GitHub repo is public, so everything in `knowledge-base/` is readable by anyone (owner's choice, 2026-12-11).
- On Cloudflare set `KB_REPO` to this repo and `KB_TOKEN`; exclude `knowledge-base/*` from build watch paths. Container image not rebuilt since the course tools were added.

## Blockers before the Cloudflare deploy works
- question-factory `origin/main` lacks `MASTER_PROMPT_FILE` and the v17/v18 prompts: branch `notes-humanize-v17` plus the 2026-12-11 ad removal must be merged and pushed. The merge was verified clean in a throwaway clone.
- `GIT_KB_TOKEN` with write access must be set in Cloudflare. Check which `gh` account is active: not every one can write there.

## Known gaps
- Not yet tried from ChatGPT or against a real submission; only dry run.
- The question brief omits the encrypted trend-analysis guidance that the browser tool can unlock.
- No featured-image upload: notes carry the placeholder image, swapped by hand in WordPress.
- The blind re-solve happens in the same chat, so it is weaker than the browser tool's fresh chat.
