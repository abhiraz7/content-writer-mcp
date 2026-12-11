"""Content-writer MCP server: runs question-factory's notes and question pipelines from a chat client.

The connected client writes the content. This server hands it the brief, checks the result
and drops it into question-factory, whose GitHub Actions create WordPress drafts.
Nothing here can publish a live page.

Local run: python server.py   (set QF_DRY_RUN=1 to write to ./_outbox instead of GitHub)
"""

from __future__ import annotations

import functools
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

load_dotenv()

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402

import courses  # noqa: E402
import notes  # noqa: E402
import questions  # noqa: E402
import repo  # noqa: E402
import rules  # noqa: E402
import topics  # noqa: E402

API_KEY = os.environ.get("MCP_API_KEY")
HOST = os.environ.get("MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("MCP_PORT", "8420"))
ALLOWED_HOST = os.environ.get("MCP_ALLOWED_HOST")
MAX_TRIES = 3

mcp = MCPServer(
    name="content-writer",
    instructions=(
        "Writes exam notes and quiz questions for examnotespdf.in. You write the content; these tools "
        "brief you, check it and send it to WordPress as drafts, which the user reviews there. Work "
        "without asking for approval between items.\n"
        "Course notes (B.Ed, D.Ed or any course): list_courses, get_style_guide for that course, "
        "list_notes, get_notes, update_notes, publish_notes. A new course or unit: add_course.\n"
        "Exam notes (CTET, BPSC TRE, DSSSB): list_topics, then for each topic get_note_brief, write it, "
        "submit_note.\n"
        "Questions: list_topics, then get_question_brief, write them, check_questions, solve them "
        "again blind, submit_questions.\n"
        "On errors, fix exactly what is listed and retry. After 3 failures on one item, skip it and "
        "tell the user why. For a batch, finish each item before starting the next; the list tools show "
        "what is already done, so a stopped batch can resume."
    ),
)

_failures: dict[str, int] = {}


def _tool(fn):
    """Register a tool; known failures come back as {"error"} rather than a stack trace."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except repo.PipelineError as exc:
            return {"error": str(exc)}

    return mcp.tool()(wrapped)


def _count(item: str, result: dict) -> dict:
    """Stop a retry loop: after MAX_TRIES failed checks, tell the model to move on."""
    if result.get("submitted") or result.get("passed") or result.get("saved"):
        _failures.pop(item, None)
    elif "errors" in result:
        _failures[item] = _failures.get(item, 0) + 1
        if _failures[item] >= MAX_TRIES:
            _failures.pop(item)
            result["next"] = "Failed 3 times. Stop retrying this item, report the errors to the user, go on."
    return result


@_tool
def list_courses() -> list[dict]:
    """Every course with how many notes are written and pending."""
    return courses.list_courses()


@_tool
def add_course(course: str, units: list[dict], audience: str = "", hindi_percent: int | None = None,
               syllabus: str = "", extra_rules: str = "", course_term_ids: dict | None = None) -> dict:
    """Add a new course, or more units to an existing one, as pending notes. Existing notes are
    never overwritten. units = [{"title", "syllabus_topics": [..], and optionally "specialisation",
    "paper_code", "paper_title", "unit_number"}]. syllabus is the syllabus text to write from.
    course_term_ids maps a specialisation (or "*") to a WordPress course term id."""
    return courses.add_course(course, units, audience, hindi_percent, syllabus, extra_rules, course_term_ids)


@_tool
def list_notes(course: str = "", status: str = "", specialisation: str = "", paper_code: str = "",
               query: str = "", limit: int = 50, offset: int = 0) -> dict:
    """Course note files, filtered. status "pending" gives the unwritten units."""
    return courses.list_notes(course, status, specialisation, paper_code, query, limit, offset)


@_tool
def get_style_guide(course: str = "") -> str:
    """How to write course notes, with the course's own audience and rules. Read it before writing."""
    return courses.style_guide(course) + "\n" + rules.NOTE_BRIEF


@_tool
def get_notes(paths: list[str], include_syllabus: bool = True) -> dict:
    """Full text of up to 15 notes, with the syllabus files they point to."""
    return courses.get_notes(paths, include_syllabus)


@_tool
def get_reference(path: str = "") -> dict | str:
    """Verified legal and clinical excerpts. No path lists them; check before searching the web."""
    return courses.reference(path)


@_tool
def check_notes(paths: list[str] | None = None, folder: str = "") -> dict:
    """Check saved notes (given paths, or every written note under a folder) against the rules."""
    return courses.check_notes(paths, folder)


@_tool
def update_notes(updates: list[dict]) -> dict:
    """Create or replace note files. updates = [{"path", "content": the whole file with frontmatter}].
    A file that breaks a rule is not written; its errors are returned. Replaced files are backed up."""
    results = []
    for u in updates:
        path = str(u.get("path") or "")
        try:
            results.append(_count(f"course:{path}", courses.update_note(path, str(u.get("content") or ""))))
        except repo.PipelineError as exc:
            results.append({"path": path, "error": str(exc)})
    saved = sum(1 for r in results if r.get("saved"))
    out = {"saved": saved, "results": results}
    if warning := courses.sync(f"update {saved} note(s)"):
        out["warning"] = warning
    return out


@_tool
def delete_note(path: str) -> dict:
    """Delete one note (a backup is kept). Only for a unit file whose content now lives in sub-topic files."""
    return courses.delete_note(path)


@_tool
def publish_notes(paths: list[str]) -> dict:
    """Send up to 25 written notes to WordPress as drafts, with SEO fields and course/subject terms.
    Notes already sent are skipped. Nothing goes live."""
    return courses.publish_notes(paths)


@_tool
def list_topics(exam: str = "", subject: str = "", only_missing_notes: bool = False, limit: int = 40) -> dict:
    """The syllabus topic bank with progress. Call with no exam to see the exams and their subjects."""
    return topics.listing(exam, subject, only_missing_notes, limit)


@_tool
def get_note_brief(exam: str, topic: str, subject: str = "", hindi_percent: int = 70) -> str:
    """The full writing brief for one note. Follow it, then call submit_note."""
    return notes.brief(exam, topic, subject, hindi_percent)


@_tool
def submit_note(exam: str, topic: str, subject: str, focus_keyword: str, seo_title: str, slug: str,
                meta_description: str, h1: str, body_html: str, image_alt: str = "", image_prompt: str = "",
                publisher_notes: str = "", content_memory: dict | None = None, hindi_percent: int = 70) -> dict:
    """Check a finished note and send it to WordPress as a draft. Returns errors to fix instead
    if any check fails."""
    seo = {"focusKeyword": focus_keyword, "seoTitle": seo_title, "slug": slug,
           "metaDescription": meta_description, "h1": h1, "imageAltText": image_alt, "imagePrompt": image_prompt}
    return _count(f"note:{exam}:{topic}", notes.submit(exam, topic, subject, seo, body_html, hindi_percent,
                                                       publisher_notes, content_memory))


@_tool
def get_question_brief(exam: str, subject: str, topic: str = "", count: int = 15, mix: str = "") -> str:
    """The question-writing brief (5 to 50 questions). Leave topic empty to spread across the
    subject's syllabus topics. mix optionally overrides the question styles."""
    return questions.brief(exam, subject, topic, count, mix)


@_tool
def check_questions(exam: str, subject: str, questions_list: list[dict], topic: str = "") -> dict:
    """Validate and shuffle a batch. Returns the questions without answers for a blind re-solve."""
    return _count(f"quiz:{exam}:{subject}:{topic}", questions.check(exam, subject, questions_list, topic))


@_tool
def submit_questions(batch_id: str, answers: dict, drop: list[int] | None = None) -> dict:
    """Send a checked batch as drafts. answers = {question number: option number} from your blind
    re-solve; drop = numbers of ambiguous questions to leave out."""
    return questions.submit(batch_id, answers, drop)


@_tool
def pipeline_status() -> dict:
    """Files still waiting for GitHub Actions. One that stays here for more than a few minutes
    failed to import; its reason is in the repository's Actions tab."""
    repo._last_pull = 0
    repo.refresh()
    waiting = {folder: sorted(f.name for f in (repo.qf_dir() / folder).glob(f"*{suffix}"))
               for folder, suffix in (("pending-notes", ".json"), ("pending-questions", ".csv"))}
    return {"waiting": waiting, "dry_run": repo.dry_run()}


class ApiKeyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, api_key: str):
        super().__init__(app)
        self.api_key = api_key

    async def dispatch(self, request: Request, call_next):
        # health checks carry no headers and learn nothing beyond "process is up"
        if request.url.path == "/health":
            return await call_next(request)
        # ChatGPT cannot send custom headers, so the key is also accepted as ?key=
        key = request.headers.get("x-api-key") or request.query_params.get("key")
        if key != self.api_key:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


async def _health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def build_app():
    # host/origin pinning only once there is a fixed public hostname (it breaks tunnels otherwise)
    if ALLOWED_HOST:
        security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=[ALLOWED_HOST],
                                             allowed_origins=[f"https://{ALLOWED_HOST}"])
    else:
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = mcp.streamable_http_app(host=HOST, json_response=True, transport_security=security)
    app.add_route("/health", _health, methods=["GET"])
    if API_KEY:
        app.add_middleware(ApiKeyMiddleware, api_key=API_KEY)
    else:
        print("WARNING: MCP_API_KEY is not set - server is unauthenticated.", file=sys.stderr)
    return app


if __name__ == "__main__":
    import uvicorn

    print(f"question-factory = {repo.qf_dir()}{' (DRY RUN)' if repo.dry_run() else ''}")
    print(f"Listening        = http://{HOST}:{PORT}/mcp")
    uvicorn.run(build_app(), host=HOST, port=PORT)
