# content-writer-mcp

An MCP server that gives ChatGPT batch read/write access to the exam-prep notes at
`Desktop\knowledge-base` — so you can ask ChatGPT (in one conversation) to pull a batch
of old notes + their current RCI-2024 syllabus, research and rewrite them (mixed
English+Hindi), and save the results back, with a staged-diff-then-apply safety step
instead of silent overwrites.

## How it fits together

```
ChatGPT (Developer Mode / custom connector)
    |  HTTPS, X-Api-Key header
    v
ngrok tunnel  --->  this server (localhost:8420)  --->  Desktop\knowledge-base\**\*.md
```

ChatGPT can only call a **remote HTTPS** MCP server, not a local process — so this
server runs on your machine and ngrok gives it a temporary public URL. The server never
overwrites a live note directly: `propose_updates` writes to a local `_staging/` folder
and shows a diff; `apply_updates` is a separate step that copies staged content into the
live file, after backing up whatever was there to `_backups/`.

## Tools it exposes

| Tool | Purpose |
|---|---|
| `get_style_guide` | House rules (bilingual style, how to map to syllabus_topics, workflow). Call first. |
| `list_notes` | Browse/filter notes by category, specialisation, status, paper_code, free-text query. |
| `get_notes` | **Batch** fetch: full content for several notes at once, plus their syllabus file auto-attached. |
| `get_reference_file` | Fetch any file by path (e.g. a syllabus doc) directly. |
| `propose_updates` | **Batch** stage new content for one or more notes; returns a diff against the live file. Does not touch live files. |
| `list_staged_updates` | See what's staged and waiting. |
| `apply_updates` | Promote staged content to the live file(s), backing up what was there first. |
| `discard_staged_update` | Drop a staged draft you don't want. |
| `publish_to_wordpress` | Push a note (staged or live) to examnotespdf.in as a WordPress draft/post via the AI SEO Connector plugin. |
| `check_wordpress_connection` | Verify `AISEOC_API_TOKEN`/`AISEOC_BASE_URL` are configured and working. |
| `get_quiz_style_guide` | House rules for bilingual quiz-question generation (separate workflow - see below). |
| `list_quiz_topics` | Public, no-auth: existing quiz topics already on the site, so new questions reuse the same topic names. |
| `extract_pdf_text` | Pull text out of a PDF under `PDF_ROOT`, as source material for quiz questions. |
| `stage_quiz_batch` | Validate + duplicate-check a batch of quiz questions for one topic; stages locally, touches nothing on WordPress. |
| `list_staged_quiz_batches` | See what's staged and waiting. |
| `import_quiz_batch` | Import a staged batch into WordPress as draft questions via the Quiz App plugin. |
| `discard_staged_quiz_batch` | Drop a staged quiz batch you don't want. |
| `check_quiz_import_connection` | Verify `QUIZ_IMPORT_SECRET`/`WP_USERNAME`/`WP_APP_PASSWORD` are configured and accepted. |

## 1. One-time setup

Already done for you in this folder: a `venv/` with dependencies installed, and a `.env`
with `KB_ROOT` pointed at `Desktop\knowledge-base` and a random `MCP_API_KEY` generated.
If you ever need to redo it:

```powershell
cd "C:\Users\Abhinav\OneDrive - Vtechys private limited\Desktop\Automation Test\content-writer-mcp"
py -m venv venv
./venv/Scripts/python -m pip install -r requirements.txt
```

Check your API key (you'll need it for step 3):

```powershell
Get-Content .env
```

## 2. Run the server

```powershell
cd "C:\Users\Abhinav\OneDrive - Vtechys private limited\Desktop\Automation Test\content-writer-mcp"
./venv/Scripts/python server.py
```

You should see `Listening = http://127.0.0.1:8420/mcp`. Leave this window open — closing
it stops the server (and disconnects ChatGPT).

## 3. Expose it with ngrok

Install ngrok once (https://ngrok.com/download — or `winget install ngrok.ngrok`), then
sign in (`ngrok config add-authtoken <token>`, from your ngrok dashboard). In a **second**
terminal, with the server from step 2 still running:

```powershell
ngrok http 8420
```

ngrok prints a `Forwarding` line like `https://abcd1234.ngrok-free.app -> http://localhost:8420`.
That `https://...ngrok-free.app` URL is what you give ChatGPT. **On the free plan this
URL changes every time you restart ngrok** — you'll need to update the connector URL in
ChatGPT when that happens (or get a static domain from ngrok's paid tier).

## 4. Add it as a ChatGPT connector

In ChatGPT: Settings → Developer (the page in your earlier screenshot, same place GitHub
and WordPress.com are listed) → add a new connector:

- **URL**: `https://<your-ngrok-subdomain>.ngrok-free.app/mcp` (note the `/mcp` at the end)
- **Authentication**: API Key
- **Header name**: `X-Api-Key`
- **Header value**: the `MCP_API_KEY` value from your `.env`

Save, then enable it in a chat. Ask it to call `get_style_guide` as a quick test — if you
get the writing-guidelines text back, the connection works end to end.

## 5. Example session (in ChatGPT, once connected)

```
Use the content-writer tools. Call get_style_guide first. Then list_notes for
category "Bechlor", specialisation "ASD", status "pending", limit 5. Pull those with
get_notes, research each unit's syllabus_topics properly, and draft updated notes in
mixed English+Hindi per the style guide. Then propose_updates for all of them and show
me the diffs before applying anything.
```

Review what it proposed, then:

```
Apply the updates for <the paths you're happy with>.
```

That's the batch loop: `list_notes` → `get_notes` (batch) → ChatGPT researches and
drafts → `propose_updates` (batch, staged + diffed) → you review → `apply_updates`.

## 6. Publishing to WordPress

`publish_to_wordpress` pushes a note straight to `examnotespdf.in` as a WordPress post,
via the **AI SEO Connector** plugin already installed on that site (its own MCP-style
tool API at `/wp-json/aiseoc/v1/tool`) - no GitHub, no browser tool, no copy-paste.

One-time setup:

1. In WordPress: **Settings → AI SEO Connector → API Token** - copy (or generate) the
   Bearer token. Make sure the **Content** tool group is enabled there.
2. Put it in this project's `.env`:
   ```
   AISEOC_API_TOKEN=<the token>
   ```
   (`AISEOC_BASE_URL` already defaults to `https://examnotespdf.in/wp-json/aiseoc/v1`.)
3. Restart `server.py` so it picks up the new `.env` values.

Then in ChatGPT:

```
Call check_wordpress_connection to confirm the connection works. Then
publish_to_wordpress for path "<note path>" with status "draft".
```

It reads the **staged** version of the note if one is pending (from `propose_updates`),
otherwise the live file - converts the markdown body to HTML, and creates (or, with
`post_id`, updates) a WordPress post. Defaults to `status="draft"` so nothing goes live
without you reviewing it in wp-admin first; pass `status="publish"` only once you're
sure. `seo_title`/`seo_description`/`focus_keyword` are optional and map to Rank Math's
SEO fields.

This tool never touches local knowledge-base files - it only reads them, and only
talks to WordPress. `check_wordpress_connection` is a read-only diagnostic for telling
a config problem from a one-off network error.

## 7. Generating bilingual quiz questions

A separate workflow from the notes engine above - generates multiple-choice quiz
questions (English+Hindi) and imports them into the site's **Custom Quiz App** plugin
(`/wp-json/quiz/v1/import`), not the knowledge-base notes tree.

One-time setup - the import endpoint requires **two independent secrets**, both
already set up as GitHub Actions secrets on the `github-notesfactory` repo for the
`publish-questions.yml` workflow. Copy the same three values from there
(**Settings → Secrets and variables → Actions**) into this project's `.env`, rather
than generating new ones:

```
QUIZ_IMPORT_SECRET=<same value as the repo secret>
WP_USERNAME=<same value as the repo secret>
WP_APP_PASSWORD=<same value as the repo secret>
```

(`QUIZ_IMPORT_BASE_URL` already defaults to `https://examnotespdf.in/wp-json/quiz/v1`.)
Restart `server.py` after editing `.env`, then run `check_quiz_import_connection` to
confirm both secrets are accepted.

Typical flow in ChatGPT:

```
Call get_quiz_style_guide, then list_quiz_topics. Draft 20 bilingual quiz questions
for topic "CTET - Pedagogy" from [a PDF / the ASD knowledge-base notes / general
research]. Call stage_quiz_batch and show me the validation and duplicate results.
```

Review what's flagged, fix anything real, then:

```
Import the staged batch at <staged_path>.
```

Rows always land as **drafts** - review them in **wp-admin → Quiz App → Preview**
before publishing (publishing itself stays a manual admin-page action; this tool
never auto-publishes). `stage_quiz_batch`'s duplicate check is text-similarity based
(exact + fuzzy match against a local per-topic history, auto-seeded from the site's
own published questions on first use) - advisory, not a guarantee against every kind
of repeat.

`extract_pdf_text` reads a PDF anywhere under `PDF_ROOT` (defaults to the user's
Desktop folder) - it extracts real text only, it does not OCR scanned/image-only PDFs.

## Cloud deployment — no ngrok needed

Steps 2-4 above (local `server.py` + ngrok) are the local-dev path and still work. For a
permanent server that doesn't need your machine on or ngrok's URL re-pasted into ChatGPT
after every restart, `Dockerfile` and `entrypoint.sh` build a small always-on container
that runs on any host offering a persistent volume - no platform-specific config is
checked into this repo (there used to be a Fly.io one; it's been removed), so add
whichever deploy config your chosen host needs when you pick it.

- **`KB_ROOT` is different in that container.** `entrypoint.sh` clones
  `github.com/bugignore/question-factory` onto the persistent volume at container start
  and sets `KB_ROOT` to its `Automation/knowledge-base` subtree - the same exam-notes
  content as local dev, just fetched fresh instead of read off your Desktop. `_backups/`,
  `_staging/`, and the quiz equivalents get symlinked onto that same volume so they
  survive redeploys (the rest of `/app` is rebuilt from the image every deploy).
- **`apply_updates`/`delete_note` push back - but only if that actually works.**
  `notes_store.py`'s `_git_sync_push` commits each changed note straight to
  `question-factory` (pull-rebase-push, scoped to just that one file) whenever `KB_ROOT`
  is itself a git checkout with the file already tracked. `Automation/knowledge-base/`
  has been `.gitignore`d in that repo since 2026-09-12 ("local research notes, never
  meant to be committed"), so a clean clone has nothing to `git add` and this silently
  no-ops - same as local dev against a plain folder. Verify this before relying on it
  rather than assuming it behaves like an older deployment might have.
- **Secrets move from `.env` to whatever secret store your host provides**:
  `MCP_API_KEY`, `MCP_HOST=0.0.0.0`, `MCP_ALLOWED_HOST=<your-public-hostname>`,
  `AISEOC_API_TOKEN`, `QUIZ_IMPORT_SECRET`, `WP_USERNAME`, `WP_APP_PASSWORD`, and one new
  one: `GIT_KB_TOKEN` - a fine-grained PAT on the **`bugignore`** account scoped to just
  the `question-factory` repo (contents: read/write), used by `entrypoint.sh` to
  clone/pull/push it. Don't reuse any token that's ever sat exposed anywhere else - mint
  a fresh one for this.

## Security notes

- The `X-Api-Key` header is the actual access control on this server — treat the value
  in `.env` like a password. Don't commit `.env` (it's gitignored) or paste the key
  anywhere public.
- `AISEOC_API_TOKEN` is a second, equally sensitive secret — it can create/edit/delete
  posts on the live site. Same rules: `.env` only, never committed, never pasted
  publicly. `publish_to_wordpress` defaults to `status="draft"` specifically so a bad
  draft never goes live by accident — treat `status="publish"` as a deliberate action.
- DNS-rebinding host/origin checks are off by default, since the ngrok hostname changes
  per run and can't be pinned in advance for local dev - the `X-Api-Key` header is the
  real access boundary there. Set `MCP_ALLOWED_HOST` to your deployment's fixed public
  hostname to re-enable host/origin pinning once the server has one - running with a
  permanent public URL and no host pin would NOT be an appropriate tradeoff the way it is
  for a temporary tunnel.
- Nothing is overwritten in place by `propose_updates`. `apply_updates` backs up the
  previous live version to `_backups/<path>/<timestamp>.md` before writing, so any
  applied change is reversible by hand.
- `_staging/` and `_backups/` live inside this project folder, not inside
  `knowledge-base`, so they never show up in `list_notes` results.
- `_staging_quiz/`, `_imported_quiz/`, and `_quiz_index/` are the quiz workflow's
  equivalents - staged batches, an audit trail of imported ones, and the local
  per-topic duplicate-detection history, respectively. None of them are sent
  anywhere except `_staging_quiz/`'s contents via `import_quiz_batch`.

## Stopping everything

Ctrl+C in both the `server.py` and `ngrok` terminal windows. The ngrok URL stops working
immediately; the ChatGPT connector will just fail to connect until you start a new tunnel
and update its URL.
