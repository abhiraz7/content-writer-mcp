"""Questions pipeline: brief, then check and shuffle, then a blind re-solve, then
pending-questions/<name>.csv (imported as WordPress drafts)."""

from __future__ import annotations

import csv
import io
import math
import random
import re
import uuid
from datetime import date

import repo
import rules
import topics
from repo import PipelineError

# question-factory/index.html's export order (HEADER)
COLUMNS = ["subject", "exam", "topic", "question_en", "question_hi", "option1_en", "option1_hi",
           "option2_en", "option2_hi", "option3_en", "option3_hi", "option4_en", "option4_hi",
           "correct", "explanation_en", "explanation_hi", "exam_type_year", "cognitive_level"]
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

# checked batches waiting for their blind re-solve
batches: dict[str, dict] = {}


def _subject_name(src: dict, csv_subject: str) -> tuple[str, str]:
    """(subject name for the prompt, WordPress subject key or '')."""
    alias = (src.get("quizSubjectMap") or {}).get(csv_subject, "")
    term = next((t for t in repo.terms("subject") if t["name"].lower() == alias.lower()), None) if alias else None
    return (term["name"], term["slug"].upper().replace("-", "_")) if term else (csv_subject, "")


def _syllabus(src: dict, csv_subject: str) -> list[str]:
    return [r["topic"] for r in topics.rows(src) if r["subject"] == csv_subject]


def _preset(src: dict, csv_subject: str) -> str:
    return {"english": "en", "hindi": "hi"}.get((src.get("questionPresetMap") or {}).get(csv_subject), "both")


def brief(exam: str, subject: str, topic: str = "", count: int = 15, mix: str = "") -> str:
    if topic:
        key, src, csv_subject, topic = topics.find(exam, topic, subject)
    else:
        key, src = topics.source(exam)
        csv_subject = next((r["subject"] for r in topics.rows(src)
                            if topics.norm(r["subject"]) == topics.norm(subject)), None)
        if csv_subject is None:
            raise PipelineError(f"no subject '{subject}' in {key} - see list_topics")
    count = min(50, max(5, count))
    name, _ = _subject_name(src, csv_subject)
    syllabus = [] if topic else _syllabus(src, csv_subject)
    built = repo.brief("question", sourceKey=key, subjectLabel=csv_subject, subjectName=name, topic=topic,
                       topics=syllabus, count=count, examTerms=repo.terms("exam"), mix=mix)["prompt"]
    prompt, _, csv_rules = built.partition("CSV RULES:")
    keep = [line for line in csv_rules.splitlines()
            if line.startswith(("- exam_type_year", "- cognitive_level", "  1 =", "  2 =", "  3 =", "- Explanation"))]
    topic_rule = (f'Set topic on every question to "{topic}".' if topic else
                  "Set each question's topic to the best-fitting one below, copied exactly:\n"
                  + "\n".join(f"  * {t}" for t in syllabus))
    return f"""{prompt}SUBMISSION (instead of CSV):
Do not print the questions in the chat. Call check_questions with exam="{key}", subject="{csv_subject}",
topic="{topic}", and questions: a list of objects with keys topic, question_en, question_hi,
option1_en, option1_hi, option2_en, option2_hi, option3_en, option3_hi, option4_en, option4_hi,
correct (1-4), explanation_en, explanation_hi, exam_type_year, cognitive_level (1-3).
{topic_rule}
{chr(10).join(keep)}
Do not refer to an option by its number or letter in an explanation: options are shuffled.

{rules.BRIEF}
"""


def _existing_questions() -> set[str]:
    seen = set()
    for folder in ("published-questions", "pending-questions"):
        for content in repo.files(folder, ".csv").values():
            seen |= {topics.norm(r.get("question_en") or "") for r in csv.DictReader(io.StringIO(content))}
    return seen - {""}


def check_rows(questions: list[dict], language: str, syllabus: list[str], topic: str,
               exam_terms: set[str], seen: set[str]) -> tuple[list[dict], list[str]]:
    """Normalised rows and the reasons any of them are unusable."""
    rows, errors = [], []
    allowed = {topics.norm(t): t for t in syllabus}
    for n, q in enumerate(questions, 1):
        row = {c: " ".join(str(q.get(c, "") if q.get(c) is not None else "").split()) for c in COLUMNS}
        bad = [f"{c} is blank" for c in COLUMNS[3:16] if not row[c]]
        row["topic"] = topic or allowed.get(topics.norm(row["topic"]), "")
        if not row["topic"]:
            bad.append("topic is not one of the syllabus topics")
        if row["correct"] not in "1234" or len(row["correct"]) != 1:
            bad.append("correct must be 1-4")
        if row["cognitive_level"] not in ("1", "2", "3"):
            bad.append("cognitive_level must be 1, 2 or 3")
        if len(row["question_en"]) < 10 or max(len(row["question_en"]), len(row["question_hi"])) > 1200:
            bad.append("question must be 10 to 1200 characters")
        if any(len(row[f"option{i}_{lang}"]) > 280 for i in range(1, 5) for lang in ("en", "hi")):
            bad.append("an option is over 280 characters")
        if max(len(row["explanation_en"]), len(row["explanation_hi"])) > 900:
            bad.append("an explanation is over 900 characters (website limit)")
        if language != "en" and not _DEVANAGARI.search(row["question_hi"]):
            bad.append("question_hi has no Hindi")
        if language == "en" and any(row[c] != row[c[:-3] + "_en"] for c in COLUMNS if c.endswith("_hi")):
            bad.append("English paper: every _hi field must repeat the _en text")
        if len({topics.norm(row[f"option{i}_en"]) for i in range(1, 5)}) < 4:
            bad.append("two options are identical")
        if row["exam_type_year"] not in exam_terms:
            row["exam_type_year"] = ""
        key = topics.norm(row["question_en"])
        if key in seen:
            bad.append("duplicate of an earlier question")
        seen.add(key)
        for column in COLUMNS[3:16]:
            bad += rules.violations(row[column], column)
        if bad:
            errors.append(f"question {n}: " + "; ".join(bad))
        rows.append(row)

    answers = [r["correct"] for r in rows]
    limit = math.ceil(len(rows) / 4) + 1
    if len(rows) >= 8 and (set(answers) < set("1234") or max(answers.count(a) for a in "1234") > limit):
        errors.append(f"correct answers must use all four options, none more than {limit} times")
    return rows, errors


def shuffle(row: dict, rng: random.Random) -> None:
    options = [(row[f"option{i}_en"], row[f"option{i}_hi"]) for i in range(1, 5)]
    order = rng.sample(range(4), 4)
    for place, old in enumerate(order, 1):
        row[f"option{place}_en"], row[f"option{place}_hi"] = options[old]
    row["correct"] = str(order.index(int(row["correct"]) - 1) + 1)


def check(exam: str, subject: str, questions: list[dict], topic: str = "") -> dict:
    key, src = topics.source(exam)
    csv_subject = next((r["subject"] for r in topics.rows(src)
                        if topics.norm(r["subject"]) == topics.norm(subject)), None)
    if csv_subject is None:
        raise PipelineError(f"no subject '{subject}' in {key} - see list_topics")
    if topic:
        topic = topics.find(key, topic, csv_subject)[3]
    if not questions:
        raise PipelineError("questions is empty")
    _, subject_key = _subject_name(src, csv_subject)
    rows, errors = check_rows(questions, _preset(src, csv_subject), _syllabus(src, csv_subject), topic,
                              {t["name"] for t in repo.terms("exam")}, _existing_questions())
    if errors:
        return {"passed": False, "errors": errors}

    rng = random.Random()
    for row in rows:
        shuffle(row, rng)
        # the website rejects an exam tag without a subject tag, so set both or neither
        row["subject"], row["exam"] = (subject_key, src["quizExamKey"]) if subject_key else ("", "")
    batch = uuid.uuid4().hex[:10]
    batches[batch] = {"rows": rows, "name": f"{csv_subject}_{topic or 'mixed'}_{key}"}
    return {
        "passed": True, "batch_id": batch,
        "next": "Re-solve every question from scratch without looking back at your draft, then call "
                "submit_questions with answers = {question number: option number}.",
        "questions": [{"n": n, "question": r["question_en"], "options": [r[f"option{i}_en"] for i in range(1, 5)]}
                      for n, r in enumerate(rows, 1)],
    }


def submit(batch_id: str, answers: dict, drop: list[int] | None = None) -> dict:
    batch = batches.get(batch_id)
    if not batch:
        raise PipelineError("unknown batch_id (the server may have restarted) - call check_questions again")
    dropped = {int(n) for n in drop or []}
    given = {int(k): str(v).strip() for k, v in answers.items()}
    wrong = [n for n, r in enumerate(batch["rows"], 1) if n not in dropped and given.get(n) != r["correct"]]
    if wrong:
        return {"submitted": False, "disagreement": wrong,
                "next": "Your two passes disagree (or an answer is missing) on these. Solve each again. If a "
                        "question is ambiguous, pass its number in drop. If your first draft was wrong, send a "
                        "corrected batch through check_questions."}
    rows = [r for n, r in enumerate(batch["rows"], 1) if n not in dropped]
    if not rows:
        return {"submitted": False, "errors": ["every question was dropped"]}
    out = io.StringIO()
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    name = re.sub(r"[^\wऀ-ॿ]+", "_", batch["name"]).strip("_")
    # Linux caps a file name at 255 bytes and Devanagari takes 3 per letter
    name = name.encode("utf-8")[:150].decode("utf-8", "ignore")
    path = f"pending-questions/{name}_{date.today()}_{len(rows)}q_{batch_id[:4]}.csv"
    repo.create(path, out.getvalue())
    del batches[batch_id]
    return {"submitted": True, "file": path, "questions": len(rows),
            "next": "GitHub Actions imports them as drafts in about a minute; confirm with pipeline_status"}
