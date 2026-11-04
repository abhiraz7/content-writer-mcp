"""Live access layer for bugignore/question-factory (the CTET/BPSC-TRE/DSSSB
content factory - a separate GitHub repo from this project, not the local
knowledge-base).

Every read and write goes straight over HTTPS to the GitHub REST Contents
API (https://docs.github.com/en/rest/repos/contents) - the same API
GitHub's own web "edit file" button uses. One call in, one commit out.
There is deliberately no local git clone anywhere in this module: no
checkout to keep in sync, no working-tree state, no dependency on local
disk. The same code runs identically here and on any always-on deployment.

Mirrors notes_store.py/quiz_store.py's separation of concerns and
AiseocError/QuizImportError's error-handling shape (server.py): every
public function here raises QFApiError on any failure - missing token,
network, auth, or a rejection from GitHub itself - and never lets an
httpx/JSON exception escape raw.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from typing import Callable

import httpx

QF_OWNER = "bugignore"
QF_REPO = "question-factory"
QF_API_BASE = f"https://api.github.com/repos/{QF_OWNER}/{QF_REPO}"

EXAM_TAXONOMY_PATH = "shared/data/exam-taxonomy.json"
TOPICS_PATH = "Automation/core/input/topics.json"
PENDING_NOTES_DIR = "pending-notes"
PUBLISHED_NOTES_DIR = "published-notes"
PENDING_QUESTIONS_DIR = "pending-questions"
PUBLISHED_QUESTIONS_DIR = "published-questions"

# Exactly question-factory/README.md's documented CSV contract (18 columns;
# subject/exam moved to the front as of 2026-11-03 so they're immediately
# visible instead of scrolled past at the end -- see that repo's HEADER /
# INTERNAL_FIELD_ORDER split in index.html) - deliberately a separate
# constant from quiz_store.py's QUIZ_CSV_COLUMNS, which is a different
# 18-column contract for a different endpoint (this project's own direct-to-WP
# quiz import, not question-factory's pending-questions/ dropzone). The two
# contracts happen to use the same column names right now (now in different
# orders) because both were updated together for the same website-side
# change, but they are independently maintained - don't assume future
# changes to one apply to the other.
QUESTION_FACTORY_CSV_COLUMNS = [
    "subject", "exam", "topic", "question_en", "question_hi",
    "option1_en", "option1_hi", "option2_en", "option2_hi",
    "option3_en", "option3_hi", "option4_en", "option4_hi",
    "correct", "explanation_en", "explanation_hi", "exam_type_year",
    "cognitive_level",
]

# Matches the shape every file in published-notes/ already carries.
NOTE_REQUIRED_SEO_FIELDS = ["focusKeyword", "seoTitle", "slug", "metaDescription", "h1"]

_SLUG_RE = re.compile(r"^[a-z0-9-]+$")
_FILENAME_SANITIZE_RE = re.compile(r"[^\w-]+", re.UNICODE)

_token_cache: str | None = None
_token_cache_at: float = 0.0
_TOKEN_CACHE_TTL = 600  # seconds; a PAT/gh-cli token doesn't rotate mid-process


class QFApiError(RuntimeError):
    """Raised for any failure talking to the GitHub Contents API for
    question-factory - missing token, network, auth, or a rejection GitHub
    itself reports."""


def _token() -> str:
    """Resolve a GitHub token: GIT_KB_TOKEN from .env if set (already
    documented there for the always-on deployment's KB clone - reused as-is
    here), else fall
    back to the locally-authenticated `gh` CLI (confirmed as a
    question-factory collaborator with push access). Cached for
    _TOKEN_CACHE_TTL so a batch of calls doesn't re-shell out to `gh`
    every time."""
    global _token_cache, _token_cache_at
    now = time.time()
    if _token_cache and (now - _token_cache_at) < _TOKEN_CACHE_TTL:
        return _token_cache

    env_token = os.environ.get("GIT_KB_TOKEN", "").strip()
    if env_token:
        _token_cache, _token_cache_at = env_token, now
        return env_token

    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True, text=True, timeout=10, check=True,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise QFApiError(
            "no GitHub token available for question-factory - set GIT_KB_TOKEN in .env "
            "(a fine-grained PAT, contents: read/write, scoped to bugignore/question-factory), "
            "or run 'gh auth login' locally."
        ) from exc

    token = result.stdout.strip()
    if not token:
        raise QFApiError("'gh auth token' returned nothing - run 'gh auth login' first.")
    _token_cache, _token_cache_at = token, now
    return token


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {_token()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _get(path: str) -> dict | list | None:
    """GET one path from the Contents API. Returns None on 404 (caller decides
    whether 'doesn't exist' is an error or a valid empty result), the parsed
    JSON body otherwise (a dict for a file, a list for a directory)."""
    try:
        resp = httpx.get(f"{QF_API_BASE}/contents/{path}", headers=_headers(), timeout=20.0)
    except httpx.TimeoutException as exc:
        raise QFApiError(f"timed out reading '{path}' from question-factory: {exc}") from exc
    except httpx.HTTPError as exc:
        raise QFApiError(f"could not reach GitHub reading '{path}': {exc}") from exc

    if resp.status_code == 404:
        return None
    if resp.status_code == 401:
        raise QFApiError("GitHub rejected the request: invalid or expired token.")
    if resp.status_code == 403:
        raise QFApiError(f"GitHub forbade reading '{path}' (rate-limited, or token lacks access).")
    if resp.status_code != 200:
        raise QFApiError(f"GitHub returned HTTP {resp.status_code} reading '{path}': {resp.text[:300]!r}")
    return resp.json()


def _put(path: str, content_bytes: bytes, message: str, sha: str | None = None) -> dict:
    """PUT one file via the Contents API - this single call *is* the commit,
    no separate add/commit/push. Pass `sha` (the file's current blob sha) to
    update an existing file; omit it to create a new one."""
    body = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "committer": {"name": "content-writer-mcp bot", "email": "content-writer-mcp@bot.local"},
    }
    if sha:
        body["sha"] = sha

    try:
        resp = httpx.put(f"{QF_API_BASE}/contents/{path}", headers=_headers(), json=body, timeout=20.0)
    except httpx.TimeoutException as exc:
        raise QFApiError(f"timed out writing '{path}' to question-factory: {exc}") from exc
    except httpx.HTTPError as exc:
        raise QFApiError(f"could not reach GitHub writing '{path}': {exc}") from exc

    if resp.status_code in (200, 201):
        return resp.json()
    if resp.status_code == 401:
        raise QFApiError("GitHub rejected the request: invalid or expired token.")
    if resp.status_code == 409:
        raise QFApiError(f"conflict writing '{path}' - it changed since last read; retry.")
    raise QFApiError(f"GitHub returned HTTP {resp.status_code} writing '{path}': {resp.text[:300]!r}")


def read_json(path: str):
    """Fetch and decode a JSON file's content. Returns None if it doesn't exist."""
    data = _get(path)
    if data is None:
        return None
    if isinstance(data, list):
        raise QFApiError(f"'{path}' is a directory, not a file")
    raw = base64.b64decode(data["content"])
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise QFApiError(f"'{path}' is not valid JSON: {exc}") from exc


def list_dir(path: str) -> list[dict]:
    """List entries in a directory (each with at least name/path/sha/size),
    skipping dotfiles like .gitkeep. Empty list if the directory doesn't exist."""
    data = _get(path)
    if data is None:
        return []
    if not isinstance(data, list):
        raise QFApiError(f"'{path}' is a file, not a directory")
    return [e for e in data if not e["name"].startswith(".")]


def create_file(path: str, content_bytes: bytes, message: str) -> dict:
    """Create a brand-new file. Every current caller is writing a new slug/
    filename, never overwriting - so this deliberately refuses if one already
    exists rather than silently clobbering it."""
    if _get(path) is not None:
        raise QFApiError(f"'{path}' already exists in question-factory - refusing to overwrite.")
    return _put(path, content_bytes, message)


def update_json_array(path: str, mutate_fn: Callable[[list], list], message: str) -> list:
    """Read-modify-write a JSON array file. Retries once on a 409 (someone
    else committed in between)."""
    last_exc: QFApiError | None = None
    for attempt in range(2):
        data = _get(path)
        if data is None or isinstance(data, list):
            raise QFApiError(f"'{path}' not found or is not a JSON file")
        current = json.loads(base64.b64decode(data["content"]))
        if not isinstance(current, list):
            raise QFApiError(f"'{path}' does not contain a JSON array")
        updated = mutate_fn(current)
        body = json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        try:
            _put(path, body, message, sha=data["sha"])
            return updated
        except QFApiError as exc:
            last_exc = exc
            if "conflict" not in str(exc).lower():
                raise
    raise last_exc  # two conflicting writes in a row - surface it rather than looping forever


# --- higher-level operations used directly by server.py's qf_* tools ---


def get_exam_taxonomy() -> dict:
    data = read_json(EXAM_TAXONOMY_PATH)
    if data is None:
        raise QFApiError(f"'{EXAM_TAXONOMY_PATH}' not found in question-factory")
    return data


def list_topics(exam: str = "", subject: str = "", status: str = "") -> list[dict]:
    rows = read_json(TOPICS_PATH) or []

    def matches(row: dict) -> bool:
        if exam and exam.strip().lower() not in str(row.get("exam", "")).lower():
            return False
        if subject and subject.strip().lower() not in str(row.get("subject", "")).lower():
            return False
        if status and str(row.get("status", "")).strip().lower() != status.strip().lower():
            return False
        return True

    return [r for r in rows if matches(r)]


def add_topic(exam: str, topic: str, subject: str, hindi_percent: int = 70) -> dict:
    """Append one pending row to the topic queue. Never edits existing rows."""
    new_row = {
        "id": f"mcp-{uuid.uuid4().hex[:10]}",
        "exam": exam,
        "topic": topic,
        "subject": subject,
        "hindiPercent": hindi_percent,
        "status": "pending",
        "slug": None,
        "error": None,
        "attempts": 0,
    }
    update_json_array(
        TOPICS_PATH,
        lambda rows: rows + [new_row],
        f"content-writer-mcp: add topic '{topic}' ({exam} / {subject})",
    )
    return new_row


def list_pending_notes() -> list[str]:
    return sorted(e["name"] for e in list_dir(PENDING_NOTES_DIR) if e["name"].endswith(".json"))


def list_published_notes(slug_contains: str = "") -> list[str]:
    names = [
        e["name"] for e in list_dir(PUBLISHED_NOTES_DIR)
        if e["name"].endswith(".json") and e["name"] != "index.json"
    ]
    if slug_contains:
        needle = slug_contains.strip().lower()
        names = [n for n in names if needle in n.lower()]
    return sorted(names)


def submit_note(
    topic: str,
    exam_type: str,
    subject: str,
    seo: dict,
    body_html: str,
    publisher_notes: str = "",
    hindi_percent: int = 70,
) -> dict:
    """Write a new pending-notes/<slug>.json. Pushing this immediately triggers
    question-factory's existing, already-reviewed pub-note.yml workflow, which
    drafts the note on WordPress within seconds."""
    missing = [f for f in NOTE_REQUIRED_SEO_FIELDS if not seo.get(f)]
    if missing:
        raise QFApiError(f"seo is missing required field(s): {', '.join(missing)}")

    slug = str(seo["slug"]).strip()
    if not _SLUG_RE.match(slug):
        raise QFApiError(f"seo.slug must be lowercase letters/digits/hyphens only, got {slug!r}")
    if not body_html.strip():
        raise QFApiError("body_html is empty")

    note = {
        "topic": topic,
        "examType": exam_type,
        "subject": subject,
        "targetYear": datetime.now(timezone.utc).year,
        "hindiPercent": hindi_percent,
        "seo": seo,
        "bodyHtml": body_html,
        "publisherNotes": publisher_notes,
        "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    path = f"{PENDING_NOTES_DIR}/{slug}.json"
    content = json.dumps(note, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    create_file(path, content, f"content-writer-mcp: submit note '{slug}'")
    return {"path": path, "slug": slug}


def list_pending_questions() -> list[str]:
    return sorted(e["name"] for e in list_dir(PENDING_QUESTIONS_DIR) if e["name"].endswith(".csv"))


def list_published_questions() -> list[str]:
    return sorted(e["name"] for e in list_dir(PUBLISHED_QUESTIONS_DIR) if e["name"].endswith(".csv"))


def _slugify_filename(name: str) -> str:
    name = name.strip()
    if name.lower().endswith(".csv"):
        name = name[: -len(".csv")]
    name = _FILENAME_SANITIZE_RE.sub("_", name)
    return name or "batch"


def submit_quiz_csv(filename: str, csv_text: str) -> dict:
    """Write a new pending-questions/<name>.csv. Pushing this immediately
    triggers question-factory's existing pub-quiz.yml workflow. This is a
    separate path from this project's own stage_quiz_batch/import_quiz_batch
    (which POST straight to the Quiz App plugin) - both stay available."""
    reader = csv.reader(io.StringIO(csv_text))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise QFApiError("csv_text is empty") from exc

    if header != QUESTION_FACTORY_CSV_COLUMNS:
        raise QFApiError(
            "CSV header doesn't match question-factory's documented contract.\n"
            f"expected: {','.join(QUESTION_FACTORY_CSV_COLUMNS)}\n"
            f"got:      {','.join(header)}"
        )

    # Mirrors question-factory/index.html's own Topic-required fix: a blank
    # topic, or a topic that just repeats the subject label, is exactly the
    # bug that put PEDAGOGY/PEDAGOGY rows in the live DB. Reject both here too,
    # since this path bypasses that browser tool entirely.
    subject_col = QUESTION_FACTORY_CSV_COLUMNS.index("subject")
    topic_col = QUESTION_FACTORY_CSV_COLUMNS.index("topic")
    row_count = 0
    for row in reader:
        row_count += 1
        if len(row) != len(QUESTION_FACTORY_CSV_COLUMNS):
            raise QFApiError(
                f"row {row_count}: {len(row)} columns (needs {len(QUESTION_FACTORY_CSV_COLUMNS)})"
            )
        topic = row[topic_col].strip()
        if not topic:
            raise QFApiError(f"row {row_count}: topic is empty - every row needs its own sub-topic")
        if topic == row[subject_col].strip():
            raise QFApiError(
                f"row {row_count}: topic equals subject (\"{topic}\") - topic must be the specific "
                "sub-topic, never a copy of the subject label"
            )
    if row_count == 0:
        raise QFApiError("csv_text has a header but no data rows")

    name = _slugify_filename(filename)
    path = f"{PENDING_QUESTIONS_DIR}/{name}.csv"
    content = csv_text.encode("utf-8")
    if not content.endswith(b"\n"):
        content += b"\n"
    create_file(path, content, f"content-writer-mcp: submit quiz batch '{name}' ({row_count} rows)")
    return {"path": path, "rows": row_count}
