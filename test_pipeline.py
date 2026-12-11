"""End-to-end check in dry-run mode: nothing is sent to GitHub. Run: python test_pipeline.py
Needs node, the question-factory checkout next to this folder, and network access to the site."""

import json
import os
import shutil
import sys
from pathlib import Path

os.environ["QF_DRY_RUN"] = "1"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import notes  # noqa: E402
import questions  # noqa: E402
import repo  # noqa: E402
import rules  # noqa: E402
import topics  # noqa: E402

HERE = Path(__file__).resolve().parent

# the vendored cleaner must match the one in website/tools
original = HERE.parent / "website/tools/humanizer-toolkit/clean_notes.py"
if original.exists():
    assert original.read_bytes() == (HERE / "clean_notes.py").read_bytes(), \
        "clean_notes.py differs from website/tools - copy it over"

assert not rules.violations("<p>सामान्य पाठ: एक उदाहरण।</p>", "x")
for bad in ("<p>a — b</p>", "<p>**bold**</p>", "<p>ok 🎯</p>", "<p>x [source 4]</p>",
            '<ins class="adsbygoogle"></ins>', "<p>a​b</p>"):
    assert rules.violations(bad, "x"), bad

exams = topics.listing()["exams"]
assert len(exams) >= 5
for e in exams:
    key, src = topics.source(e["exam"])
    assert notes.exam_term(key, src), key
    assert topics.listing(key, limit=3)["topics"], key
print("exams:", ", ".join(e["exam"] for e in exams))

# --- notes ---
first = topics.listing("ctet-paper-1", only_missing_notes=True)["topics"] or topics.listing("ctet-paper-1")["topics"]
brief = notes.brief("ctet-paper-1", first[0]["topic"], first[0]["subject"])
assert "HOUSE RULES" in brief and "submit_note" in brief
assert "{{" not in brief and "adsbygoogle\" id" not in brief and "AD SLOTS" not in brief
print("note brief:", len(brief), "characters for", first[0]["topic"])

link = sorted(repo.published_links())[0]
para = "यह विषय कक्षा में बच्चों के सीखने से जुड़ा है। " * 3
body = (f'<p>Growth Development CTET Notes 2026 {para}</p><img src="https://via.placeholder.com/1200x675" '
        f'alt="Growth Development CTET Notes 2026 chart"><h2 id="basics">Basics</h2>'
        f'<h3 style="color:#000">Point</h3><p>{para} <a href="https://examnotespdf.in{link}">और पढ़ें</a> '
        f'<a href="#basics">ऊपर</a></p>')
seo = {"focusKeyword": "Growth Development CTET Notes 2026",
       "seoTitle": "Growth Development CTET Notes 2026: Stages",
       "slug": "growth-development-ctet-notes-2026-dry-run",
       "metaDescription": ("Growth Development CTET Notes 2026 explains the stages of development, key "
                           "principles and classroom examples that primary teachers meet in Paper 1."),
       "h1": "वृद्धि और विकास: CTET के लिए नोट्स", "imageAltText": "Growth chart", "imagePrompt": "notebook"}
errors, warnings = notes.check(seo, body, 70)
assert not errors, errors
broken, _ = notes.check(seo, body + '<p><a href="/made-up-note/">x</a></p><div>', 70)
assert any("does not exist" in e for e in broken) and any("never closed" in e for e in broken), broken

shutil.rmtree(HERE / "_outbox", ignore_errors=True)
result = notes.submit("ctet-paper-1", first[0]["topic"], first[0]["subject"], seo, body)
assert result["submitted"], result
saved = json.loads((HERE / "_outbox" / result["file"]).read_text(encoding="utf-8"))
assert saved["examType"] and saved["seo"]["slug"] and saved["bodyHtml"]
assert topics.listing("ctet-paper-1", limit=100)["topics"]
print("note submitted (dry run):", result["file"], "| exam:", saved["examType"], "| subject:", saved["subject"])

# --- questions ---
subject = "Child Development & Pedagogy"
topic = topics.listing("ctet-paper-1", subject)["topics"][0]["topic"]
qbrief = questions.brief("ctet-paper-1", subject, topic, 8)
assert "check_questions" in qbrief and "CSV RULES" not in qbrief and "cognitive_level" in qbrief
assert questions.brief("ctet-paper-1", subject, "", 8).count("  * ") > 3


def question(i):
    row = {"question_en": f"Dry run question number {i} about child growth?",
           "question_hi": f"बाल विकास पर परीक्षण प्रश्न {i}?", "correct": str(i % 4 + 1),
           "explanation_en": "Because it is so.", "explanation_hi": "क्योंकि ऐसा ही है।",
           "exam_type_year": "made up", "cognitive_level": "1"}
    for n in range(1, 5):
        row[f"option{n}_en"], row[f"option{n}_hi"] = f"choice {n}", f"विकल्प {n}"
    return row


batch = [question(i) for i in range(8)]
assert not questions.check("ctet-paper-1", subject, [{**batch[0], "correct": "5"}], topic)["passed"]
checked = questions.check("ctet-paper-1", subject, batch, topic)
assert checked["passed"], checked
assert "correct" not in json.dumps(checked["questions"])
rows = questions.batches[checked["batch_id"]]["rows"]
for original_row, row in zip(batch, rows):  # shuffling keeps the right option marked
    assert row[f"option{row['correct']}_en"] == original_row[f"option{original_row['correct']}_en"]
    assert row["exam_type_year"] == "" and row["exam"] == "CTET" and row["subject"] == "PEDAGOGY"
assert not questions.submit(checked["batch_id"], {})["submitted"]
done = questions.submit(checked["batch_id"], {n: r["correct"] for n, r in enumerate(rows, 1)}, drop=[8])
assert done["submitted"] and done["questions"] == 7, done
header = (HERE / "_outbox" / done["file"]).read_text(encoding="utf-8").splitlines()[0]
assert header == ",".join(questions.COLUMNS)
page = (repo.qf_dir() / "question-factory/index.html").read_text(encoding="utf-8")
assert "const HEADER = [" + ",".join(f'"{c}"' for c in questions.COLUMNS) + "];" in page, \
    "CSV columns differ from question-factory"
print("questions submitted (dry run):", done["file"])

hindi = next(r for r in topics.listing("bpsc-tre-4")["topics"] if r["subject"] == "हिंदी")
long_batch = questions.check("bpsc-tre-4", "हिंदी", [question(i) for i in range(100, 105)], hindi["topic"])
assert long_batch["passed"], long_batch
answers = {n: r["correct"] for n, r in enumerate(questions.batches[long_batch["batch_id"]]["rows"], 1)}
filed = questions.submit(long_batch["batch_id"], answers)
assert len(filed["file"].rsplit("/", 1)[1].encode("utf-8")) <= 255, filed

shutil.rmtree(HERE / "_outbox")
print("ALL OK")
