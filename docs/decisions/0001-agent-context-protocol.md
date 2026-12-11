# ADR 0001: Repository-local persistent agent context

- **Status:** Accepted.
- **Date:** 2026-11-08
- **Decision:** Mirror the `website` repo's agent-context protocol here: `AGENTS.md` as the canonical entry point, `CLAUDE.md` deferring to it, a replaceable `CURRENT_STATE.md` snapshot, an append-only `WORKLOG.md`, and decision records in `docs/decisions/`.
- **Rationale:** `README.md` already documents setup/usage well, but it is a how-to, not a "what's actually true right now" snapshot — and in this repo's case the how-to has already drifted from reality (see the path-drift risk in `CURRENT_STATE.md`). A separately maintained current-state file makes that kind of drift visible and correctable without rewriting the user-facing README.
- **Difference from `website`:** No GitHub Actions guard, no staging/production deploy states — this is a local/self-hosted MCP server. `website`'s PR/merge/deploy status vocabulary doesn't apply; this repo distinguishes "implemented," "staged (local, not yet applied)," and "applied/published to WordPress" instead, matching its own stage → apply/publish workflow.
- **Limitations:** Nothing enforces that an agent actually reads or updates these files. Git log and the code/`.env` on disk remain the real source of truth if memory ever disagrees with them.
