"""The topic bank: the same syllabus CSVs both factory pages use, with progress derived from
what is already in question-factory, so a batch can stop and resume at any point."""

from __future__ import annotations

import csv
import io
import json
import re

import repo
from repo import PipelineError


def catalog() -> dict:
    repo.refresh()
    return repo.brief("catalog")


def norm(s: str) -> str:
    return " ".join(re.sub(r"[^\wऀ-ॿ]+", " ", str(s).lower().replace("&", " and ")).split())


def source(exam: str) -> tuple[str, dict]:
    sources = catalog()["sources"]
    for key, s in sources.items():
        if exam == key or norm(exam) == norm(s["label"]):
            return key, s
    raise PipelineError(f"unknown exam '{exam}'. Use one of: {', '.join(sources)}")


def rows(src: dict) -> list[dict]:
    text = (repo.qf_dir() / src["csvPath"]).read_text(encoding="utf-8-sig")
    found = []
    for row in csv.DictReader(io.StringIO(text)):
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        if row.get("topic"):
            found.append({"subject": row.get("subject", ""), "topic": row["topic"]})
    return found


def find(exam: str, topic: str, subject: str = "") -> tuple[str, dict, str, str]:
    """(source key, source, CSV subject, CSV topic) for one syllabus topic."""
    key, src = source(exam)
    matches = [r for r in rows(src) if norm(r["topic"]) == norm(topic)
               and (not subject or norm(r["subject"]) == norm(subject))]
    if not matches:
        raise PipelineError(f"'{topic}' is not in the {key} syllabus - copy the topic exactly from list_topics")
    return key, src, matches[0]["subject"], matches[0]["topic"]


def _family(exam: str) -> tuple[str, str]:
    words = norm(exam).split()
    paper = re.search(r"\bpaper (ii|i|2|1)\b", norm(exam))
    return (words[0] if words else "", {"i": "1", "ii": "2"}.get(paper[1], paper[1]) if paper else "")


def _same_exam(a: str, b: str) -> bool:
    (fa, pa), (fb, pb) = _family(a), _family(b)
    return fa == fb and (not pa or not pb or pa == pb)


def _notes(folder: str, src: dict) -> set[str]:
    found = set()
    for content in repo.files(folder, ".json").values():
        try:
            note = json.loads(content)
        except ValueError:
            continue
        if any(_same_exam(e, src["label"]) for e in str(note.get("examType", "")).split("/")):
            found.add(norm(note.get("topic", "")))
    return found


def _question_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for folder in ("published-questions", "pending-questions"):
        for content in repo.files(folder, ".csv").values():
            for row in csv.DictReader(io.StringIO(content)):
                t = norm(row.get("topic") or "")
                counts[t] = counts.get(t, 0) + 1
    return counts


def listing(exam: str = "", subject: str = "", only_missing_notes: bool = False, limit: int = 40) -> dict:
    if not exam:
        return {"exams": [{"exam": k, "label": s["label"], "subjects": sorted({r["subject"] for r in rows(s)})}
                          for k, s in catalog()["sources"].items()]}
    key, src = source(exam)
    done, pending = _notes("published-notes", src), _notes("pending-notes", src)
    counts = _question_counts()
    out = []
    for r in rows(src):
        if subject and norm(r["subject"]) != norm(subject):
            continue
        t = norm(r["topic"])
        note = "drafted" if t in done else "pending" if t in pending else "missing"
        if only_missing_notes and note != "missing":
            continue
        out.append({**r, "note": note, "questions": counts.get(t, 0)})
    return {"exam": key, "total": len(out), "topics": out[:max(1, limit)]}
