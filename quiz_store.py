"""Filesystem + validation layer for bilingual quiz-question generation.

Mirrors notes_store.py's separation of concerns: everything here is pure
filesystem/validation logic with relative paths, no network calls except the
one free, no-auth GET used to seed the local dedup index from what's already
published on the site. The actual authenticated import POST lives in
server.py (same place _aiseoc_call lives), not here.

Column list and required-field list below are copied verbatim from the
WordPress plugin's own importer (custom-quiz/includes/csv-import-core.php)
so client-side validation can never silently drift from what the server
actually enforces.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx

from notes_store import PathEscapesRoot, _safe_path  # reuse the one path-traversal guard

QUIZ_CSV_COLUMNS = [
    "topic", "question_en", "question_hi",
    "option1_en", "option1_hi", "option2_en", "option2_hi",
    "option3_en", "option3_hi", "option4_en", "option4_hi",
    "correct", "explanation_en", "explanation_hi", "exam_type_year",
    "cognitive_level",
]

# Exactly what custom-quiz's cqp_run_csv_import() requires - see $required there.
QUIZ_REQUIRED_FIELDS = [
    "topic", "question_en", "option1_en", "option2_en", "option3_en", "option4_en", "correct",
]

# cognitive_level is optional (defaults to 1 server-side if blank) but not
# free-form - 1=Recall, 2=Conceptual, 3=Case-study. Matches the validation
# cqp_run_csv_import() does server-side, so a bad value is caught here first.
QUIZ_COGNITIVE_LEVELS = {1, 2, 3}

QUIZ_HI_FIELDS = ["question_hi", "option1_hi", "option2_hi", "option3_hi", "option4_hi"]

MAX_QUIZ_BATCH_ROWS = 300  # sane review size per stage/import call, not a rate limit (one CSV = one POST)
_DUPLICATE_RATIO = 0.85  # difflib.SequenceMatcher ratio above which two questions count as "likely the same"

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)


class QuizBatchNotFound(ValueError):
    pass


def slugify_topic(topic: str) -> str:
    slug = _SLUG_RE.sub("-", topic.strip().lower()).strip("-")
    return slug or "untitled"


def normalize_question(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace - for exact-dup matching
    and as the base string for the fuzzy ratio check."""
    text = _PUNCT_RE.sub(" ", text.lower())
    return _WHITESPACE_RE.sub(" ", text).strip()


@dataclass
class QuizRowResult:
    index: int
    passed: bool
    issues: list[str] = field(default_factory=list)   # hard failures - WordPress would also reject these
    warnings: list[str] = field(default_factory=list)  # soft - e.g. missing Hindi fields


@dataclass
class QuizDuplicateResult:
    index: int
    is_duplicate: bool
    reason: str | None = None


def validate_quiz_rows(rows: list[dict]) -> list[QuizRowResult]:
    """Replicates cqp_run_csv_import()'s own row checks locally, so bad rows are
    caught before the HTTP round-trip, plus one check the PHP side doesn't do:
    flag missing Hindi fields as a (soft) quality warning, since bilingual content
    is the whole point of this site's quiz."""
    out = []
    for i, row in enumerate(rows):
        issues: list[str] = []
        warnings: list[str] = []

        for field_name in QUIZ_REQUIRED_FIELDS:
            if field_name == "correct":
                continue
            if not str(row.get(field_name, "")).strip():
                issues.append(f"missing required field '{field_name}'")

        correct_raw = str(row.get("correct", "")).strip()
        if not correct_raw or not re.fullmatch(r"-?\d+", correct_raw):
            issues.append(f"'correct' is not a number ({correct_raw!r})")
        else:
            correct_val = int(correct_raw)
            if correct_val < 1 or correct_val > 4:
                issues.append(
                    f"'correct' value {correct_val} is out of range (must be 1, 2, 3, or 4 - "
                    "1-indexed, matching option1..option4)"
                )

        for hi_field in QUIZ_HI_FIELDS:
            if not str(row.get(hi_field, "")).strip():
                warnings.append(f"missing '{hi_field}' - bilingual quality gate expects this filled in")

        cognitive_raw = str(row.get("cognitive_level", "")).strip()
        if not cognitive_raw:
            warnings.append(
                "missing 'cognitive_level' - defaults to 1 (Recall) server-side; classify it "
                "(1=Recall, 2=Conceptual, 3=Case-study) per get_quiz_style_guide instead of leaving it blank"
            )
        elif not re.fullmatch(r"\d+", cognitive_raw) or int(cognitive_raw) not in QUIZ_COGNITIVE_LEVELS:
            issues.append(f"'cognitive_level' value {cognitive_raw!r} is invalid (must be 1, 2, or 3, or left blank)")

        out.append(QuizRowResult(index=i, passed=not issues, issues=issues, warnings=warnings))
    return out


def build_csv_text(rows: list[dict]) -> str:
    """Build the raw CSV text to send to /wp-json/quiz/v1/import, in the exact
    column order the plugin's exporter/importer both use."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(QUIZ_CSV_COLUMNS)
    for row in rows:
        writer.writerow([str(row.get(col, "")) for col in QUIZ_CSV_COLUMNS])
    return buf.getvalue()


class QuizStore:
    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.staging_root = project_root / "_staging_quiz"
        self.imported_root = project_root / "_imported_quiz"
        self.index_root = project_root / "_quiz_index"
        self.staging_root.mkdir(parents=True, exist_ok=True)
        self.imported_root.mkdir(parents=True, exist_ok=True)
        self.index_root.mkdir(parents=True, exist_ok=True)

    # ---------- dedup index ----------

    def _index_path(self, topic: str) -> Path:
        return self.index_root / f"{slugify_topic(topic)}.json"

    def has_index(self, topic: str) -> bool:
        return self._index_path(topic).is_file()

    def _load_index(self, topic: str) -> list[dict]:
        p = self._index_path(topic)
        if not p.is_file():
            return []
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return []

    def _save_index(self, topic: str, entries: list[dict]) -> None:
        self._index_path(topic).write_text(
            json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def check_quiz_duplicates(self, topic: str, rows: list[dict]) -> list[QuizDuplicateResult]:
        """Exact-match + fuzzy (difflib ratio) check against the local dedup index
        for this topic, AND against earlier rows in this same batch. Advisory only
        - the caller decides whether to drop or rewrite a flagged row."""
        existing = self._load_index(topic)
        existing_normalized = [(e.get("normalized", ""), e.get("question_en", "")) for e in existing]

        out: list[QuizDuplicateResult] = []
        seen_in_batch: list[tuple[str, str]] = []
        for i, row in enumerate(rows):
            q_en = str(row.get("question_en", ""))
            norm = normalize_question(q_en)

            result = None
            for existing_norm, existing_text in existing_normalized:
                if not existing_norm:
                    continue
                if norm == existing_norm:
                    result = QuizDuplicateResult(i, True, f"exact match of an already-indexed question: {existing_text[:100]!r}")
                    break
                ratio = _fuzzy_ratio(norm, existing_norm)
                if ratio >= _DUPLICATE_RATIO:
                    result = QuizDuplicateResult(i, True, f"very similar (ratio {ratio:.2f}) to an already-indexed question: {existing_text[:100]!r}")
                    break

            if result is None:
                for batch_norm, batch_text in seen_in_batch:
                    if norm == batch_norm or _fuzzy_ratio(norm, batch_norm) >= _DUPLICATE_RATIO:
                        result = QuizDuplicateResult(i, True, f"duplicates another row earlier in this same batch: {batch_text[:100]!r}")
                        break

            if result is None:
                result = QuizDuplicateResult(i, False)

            out.append(result)
            seen_in_batch.append((norm, q_en))
        return out

    def seed_quiz_index_from_site(self, base_url: str, topic: str, max_pages: int = 20) -> dict:
        """Pull every published question for `topic` from the public, no-auth
        GET /questions endpoint and fold it into the local dedup index - a free
        way to dedupe against what's already live, without needing a new
        plugin endpoint. Advisory/best-effort: network failures are swallowed
        and reported, never raised."""
        existing = self._load_index(topic)
        known_normalized = {e.get("normalized", "") for e in existing}
        added = 0
        page = 1
        try:
            while page <= max_pages:
                resp = httpx.get(
                    f"{base_url.rstrip('/')}/questions",
                    params={"topic": topic, "count": 100, "page": page},
                    timeout=20.0,
                )
                if resp.status_code == 404:
                    break
                resp.raise_for_status()
                body = resp.json()
                questions = body.get("questions", []) if isinstance(body, dict) else []
                if not questions:
                    break
                for q in questions:
                    q_en = (q.get("en") or {}).get("question", "")
                    if not q_en:
                        continue
                    norm = normalize_question(q_en)
                    if norm in known_normalized:
                        continue
                    known_normalized.add(norm)
                    existing.append({"question_en": q_en, "normalized": norm})
                    added += 1
                total_pages = body.get("total_pages", 1)
                if page >= total_pages:
                    break
                page += 1
        except (httpx.HTTPError, ValueError) as exc:
            self._save_index(topic, existing)
            return {"seeded": added, "error": f"stopped early: {exc}"}

        self._save_index(topic, existing)
        return {"seeded": added}

    def record_imported(self, rows: list[dict]) -> None:
        """Append every row's question_en to its topic's dedup index. Best-effort:
        the WordPress response only reports counts + per-line errors, not which
        exact rows landed, so this records the whole submitted batch rather than
        trying to reconstruct the successful subset - acceptable since dedup here
        is advisory, not a ledger of what's actually live."""
        by_topic: dict[str, list[dict]] = {}
        for row in rows:
            by_topic.setdefault(str(row.get("topic", "")), []).append(row)

        for topic, topic_rows in by_topic.items():
            if not topic:
                continue
            existing = self._load_index(topic)
            known = {e.get("normalized", "") for e in existing}
            for row in topic_rows:
                q_en = str(row.get("question_en", ""))
                norm = normalize_question(q_en)
                if not norm or norm in known:
                    continue
                known.add(norm)
                existing.append({"question_en": q_en, "normalized": norm})
            self._save_index(topic, existing)

    # ---------- staging ----------

    def stage_batch(self, topic: str, rows: list[dict]) -> dict:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        rel_path = f"{slugify_topic(topic)}/{ts}.csv"
        full = self.staging_root / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        for row in rows:
            row.setdefault("topic", topic)
        full.write_text(build_csv_text(rows), encoding="utf-8")
        return {"staged_path": rel_path, "row_count": len(rows)}

    def list_staged(self) -> list[dict]:
        out = []
        for p in sorted(self.staging_root.rglob("*.csv")):
            rel = p.relative_to(self.staging_root).as_posix()
            out.append({
                "path": rel,
                "staged_at": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(),
            })
        return out

    def get_staged_csv(self, rel_path: str) -> str:
        full = _safe_path(self.staging_root, rel_path)
        if not full.is_file():
            raise QuizBatchNotFound(f"no staged quiz batch at: {rel_path}. Call stage_quiz_batch first.")
        return full.read_text(encoding="utf-8")

    def get_staged_rows(self, rel_path: str) -> list[dict]:
        text = self.get_staged_csv(rel_path)
        reader = csv.DictReader(io.StringIO(text))
        return list(reader)

    def discard_staged(self, rel_path: str) -> None:
        full = _safe_path(self.staging_root, rel_path)
        if full.is_file():
            full.unlink()

    def move_to_imported(self, rel_path: str) -> str:
        src = _safe_path(self.staging_root, rel_path)
        dest = self.imported_root / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        src.unlink()
        return str(dest.relative_to(self.imported_root.parent).as_posix())

    # ---------- PDF ----------

    def extract_pdf_text(self, pdf_root: Path, rel_or_abs_path: str, max_pages: int) -> dict:
        try:
            full = _safe_path(pdf_root, rel_or_abs_path)
        except PathEscapesRoot as exc:
            return {"error": str(exc)}
        if not full.is_file():
            return {"error": f"no such PDF: {rel_or_abs_path} (looked under PDF_ROOT={pdf_root})"}

        import pypdf  # local import: only needed by this one tool

        try:
            reader = pypdf.PdfReader(str(full))
        except Exception as exc:  # pypdf raises various exceptions on malformed/encrypted PDFs
            return {"error": f"could not open PDF: {exc}"}

        pages_to_read = min(len(reader.pages), max_pages)
        chunks = []
        for i in range(pages_to_read):
            try:
                chunks.append(reader.pages[i].extract_text() or "")
            except Exception as exc:
                chunks.append(f"[page {i + 1}: could not extract text - {exc}]")
        text = "\n\n".join(chunks).strip()

        if len(text) < 20:
            return {
                "path": rel_or_abs_path,
                "pages_read": pages_to_read,
                "total_pages": len(reader.pages),
                "text": "",
                "warning": "no extractable text found - this is likely a scanned/image-only PDF, "
                           "which this tool cannot OCR.",
            }
        return {
            "path": rel_or_abs_path,
            "pages_read": pages_to_read,
            "total_pages": len(reader.pages),
            "truncated": pages_to_read < len(reader.pages),
            "text": text,
        }


def _fuzzy_ratio(a: str, b: str) -> float:
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio()
