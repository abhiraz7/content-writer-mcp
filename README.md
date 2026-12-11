# content-writer-mcp

An MCP server that lets ChatGPT write content for examnotespdf.in: course notes (B.Ed, D.Ed
or any course you add) and question-factory's exam notes and questions. ChatGPT writes; the
server briefs it and checks the result. Everything reaches WordPress as a **draft**; review and
publishing happen there.

## Course notes

```
add_course -> list_notes (pending) -> get_style_guide + get_notes -> update_notes -> publish_notes -> draft
```

Notes are markdown files with frontmatter under `KB_ROOT`, one folder per course. Ask ChatGPT
things like "add a course D.El.Ed Year 1 with this syllabus" or "write the pending VI units of
the B.Ed course". A course's `course.yaml` sets its audience, Hindi share, extra rules and
WordPress course terms.

`update_notes` refuses a file that breaks a `website/tools` rule, so notes need no cleanup
afterwards. It also keeps a backup of whatever it replaces. `publish_notes` creates drafts,
records the `post_id` in the note and never sends a note twice.

| Tool | Does |
|---|---|
| `list_courses`, `list_notes`, `get_notes`, `get_reference` | list and read |
| `add_course` | new course or new units, as pending files |
| `get_style_guide`, `check_notes` | writing rules and checks |
| `update_notes`, `delete_note` | save (checked, backed up) and remove |
| `publish_notes` | WordPress drafts |

## Exam notes and questions

```
list_topics -> get_note_brief     -> (ChatGPT writes) -> submit_note      -> pending-notes/     -> draft
list_topics -> get_question_brief -> (ChatGPT writes) -> check_questions  -> submit_questions   -> drafts
```

Ask ChatGPT things like "write the next 5 missing CTET Paper 1 notes" or "make 20 questions
on Inclusive Education for CTET Paper 1". `pipeline_status` shows files that have not imported.

## Where the rules come from

| What | Source |
|---|---|
| Exams and topics | the syllabus CSVs in question-factory, via `shared/topic-bank-sources.js` |
| Note and question prompts | question-factory's own browser code, run by `brief.js`; the prompt file is the one `notes-factory/index.html` names |
| Writing rules | `clean_notes.py`, a copy of `website/tools/humanizer-toolkit/clean_notes.py`, used only to check |
| Note and CSV checks | `notes.py`, `questions.py` |

If `website/tools` changes its script, copy it here; `test_pipeline.py` fails until you do.
Renaming a function in either factory page breaks `brief.js` with a message naming it.

## Run locally

```powershell
./venv/Scripts/python -m pip install -r requirements.txt
$env:QF_DRY_RUN = "1"          # write submissions to ./_outbox instead of GitHub
./venv/Scripts/python server.py
./venv/Scripts/python test_pipeline.py
./venv/Scripts/python test_courses.py
```

Needs Node 18+ and a question-factory checkout next to this folder (or `QF_DIR`). See `.env.example`.

## Deploy to Cloudflare

`wrangler.jsonc` and `worker/index.ts` run the Dockerfile as a Cloudflare Container
(Workers Paid plan). The container clones question-factory's `main` and pulls it as you work.

1. Merge the prompt changes into question-factory's `main` first.
2. Set the secrets:
   - `MCP_API_KEY`: the connector's password.
   - `GIT_KB_TOKEN`: GitHub token with Contents read and write on `bugignore/question-factory`.
   - `AISEOC_API_TOKEN`: for `publish_notes`.
   - `KB_REPO`: `abhiraz7/content-writer-mcp` (its `knowledge-base/` folder holds the notes).
   - `KB_TOKEN`: token with Contents read and write on `KB_REPO`. A fine-grained token covers
     one owner only, so it is a second token. Without `KB_REPO` the course tools are off.

   The server commits and pushes every note change to `KB_REPO`. If Cloudflare builds this repo
   on push, set the build watch paths to exclude `knowledge-base/*`, or each saved note starts
   a new deploy and restarts the server. Pull before editing notes on your computer.
3. `npm install && npx wrangler deploy` (Docker running), or connect the GitHub repo in
   the Cloudflare dashboard.
4. ChatGPT connector URL: `https://content-writer-mcp.<subdomain>.workers.dev/mcp?key=<MCP_API_KEY>`
   (authentication: none). Refresh the connector's tool list after a deploy.

## Safety

- Nothing here publishes a live page: everything ends in WordPress drafts.
- Exam-note and question submissions never overwrite an existing file. Course notes are backed
  up before they are replaced or deleted.
- The only WordPress credential is the AI SEO Connector token used by `publish_notes`.
- The `?key=` value is the only access control. Treat it as a password.
