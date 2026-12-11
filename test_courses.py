"""Course-notes flow on a throwaway course: add, list, read, check, update, publish, delete.
WordPress is faked and nothing outside a temporary folder is touched. Run: python test_courses.py"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKUPS = Path(__file__).resolve().parent / "_backups" / "notes"
before = set(BACKUPS.glob("*"))
tmp = Path(tempfile.mkdtemp(prefix="cw-courses-"))
kb = tmp / "kb"
kb.mkdir()
os.environ["KB_ROOT"] = str(kb)
os.environ.pop("KB_GIT_SYNC", None)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import courses  # noqa: E402
import repo  # noqa: E402
import rules  # noqa: E402

sent = []


def fake_wp(tool, params):
    sent.append((tool, params))
    return {"post_id": 900 + len(sent)}


courses._wp = fake_wp
repo.published_links = lambda: {"/free-notes/taken-keyword/"}
repo.terms = lambda taxonomy: [{"id": 7, "name": "C1 - Test paper"}]

# the guide itself must obey the rules it asks for
assert not rules.violations(courses.to_html((courses.HERE / "style_guide.md").read_text(encoding="utf-8")), "guide")

added = courses.add_course("Test Course", [{"title": "Learning theories", "paper_code": "C1", "unit_number": 1,
                                            "syllabus_topics": ["Behaviourism", "Constructivism"]}],
                           audience="testers", syllabus="Unit 1: learning theories", course_term_ids={"*": 5})
assert len(added["created"]) == 1, added
stub = added["created"][0]
assert courses.add_course("Test Course", [{"title": "Learning theories", "paper_code": "C1", "unit_number": 1,
                                           "syllabus_topics": ["x"]}])["skipped"]
assert courses.config("Test Course")["audience"] == "testers"
assert courses.list_courses()[0]["course"] == "Test Course"
assert courses.list_notes("Test Course", status="pending")["total"] == 1
got = courses.get_notes([stub])
assert "Behaviourism" in got["notes"][0]["content"] and "learning theories" in str(got["syllabus"])
assert "testers" in courses.style_guide("Test Course")
assert courses.check_notes(folder="Test Course")["checked"] == 0  # nothing written yet

HEAD = """---
title: Behaviourism in the classroom
paper_code: C1
syllabus_topics:
- Behaviourism
seo_title: Behaviourism: Classroom Notes
seo_description: How behaviourism explains learning, with classroom examples.
focus_keyword: behaviourism classroom
---
"""
HEAD = HEAD.replace("seo_title: Behaviourism: Classroom Notes", 'seo_title: "Behaviourism: Classroom Notes"')
BODY = ("\n# Behaviourism in the classroom\n\n**Intro:** Behaviourism के अनुसार सीखना व्यवहार में बदलाव है।\n"
        "**Points:**\n1. **Reinforcement:** अच्छा काम करने पर teacher बच्चे की तारीफ़ करता है और वह उसे दोहराता है।\n"
        "2. **Practice:** बार-बार अभ्यास करने से आदत बनती है और बच्चा बिना सोचे सही उत्तर देने लगता है।\n\n"
        "**Conclusion:** कक्षा में साफ़ नियम और तुरंत feedback से सीखना आसान होता है।\n")
note = stub.rsplit("/", 1)[0] + "/behaviourism_T1.md"

assert "<ol>" in courses.to_html(BODY)  # a list with no blank line before it still renders as a list
for bad in (BODY + "\nएक — दो\n", BODY + "\nठीक 🎯\n", BODY + "\n**Answer: ** **DSM** text\n", BODY + "\nदेखें [source 3]\n",
            BODY + "\nदेखें &mdash; यहाँ\n", BODY + "\n<ins class='adsbygoogle'></ins>\n"):
    r = courses.update_note(note, HEAD + bad)
    assert r.get("errors") and not (kb / note).exists(), (bad[-30:], r)
assert courses.update_note(note, HEAD.replace('"Behaviourism: Classroom Notes"', '"A — B"') + BODY).get("errors")
assert courses.update_note(note, HEAD.replace("seo_title", "x_title") + BODY).get("errors")
for outside in ("../x.md", "New Course/x.md", "Test Course/x.txt"):
    try:
        courses.update_note(outside, HEAD + BODY)
        raise AssertionError(outside)
    except repo.PipelineError:
        pass

assert courses.update_note(note, HEAD + BODY)["saved"]
assert "status: notes available" in (kb / note).read_text(encoding="utf-8")
assert courses.check_notes([note])["passed"] == 1

out = courses.publish_notes([note, stub])
assert out["drafts_created"] == 1, out
create = sent[0][1]
assert sent[0][0] == "create_post" and create["status"] == "draft" and "<ol>" in create["content"]
assert {(p["taxonomy"], p["term_ids"][0]) for t, p in sent if t == "assign_terms"} == {("course", 5), ("subject", 7)}
assert courses.publish_notes([note])["results"][0]["skipped"]  # never sent twice
courses.update_note(note, HEAD + BODY)  # a rewrite keeps the post id
assert "post_id: 901" in (kb / note).read_text(encoding="utf-8")

assert courses.delete_note(stub)["deleted"] and not (kb / stub).exists()

# the server commits and pushes what it writes
git = lambda *a, cwd: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                                     cwd=cwd, capture_output=True, text=True, check=True)
git("init", "--bare", "-b", "main", "remote.git", cwd=tmp)
git("init", "-b", "main", cwd=kb)
git("config", "user.name", "t", cwd=kb)
git("config", "user.email", "t@example.com", cwd=kb)
git("remote", "add", "origin", str(tmp / "remote.git"), cwd=kb)
git("add", "-A", cwd=kb)
git("commit", "-m", "start", cwd=kb)
git("push", "-u", "origin", "main", cwd=kb)
os.environ["KB_GIT_SYNC"] = "1"
assert courses.update_note(note, HEAD + BODY.replace("आसान", "सरल"))["saved"]
assert courses.sync("test") is None
assert "सरल" in subprocess.run(["git", "show", f"main:{note}"], cwd=tmp / "remote.git", capture_output=True,
                              text=True, encoding="utf-8", check=True).stdout

for folder in set(BACKUPS.glob("*")) - before:
    shutil.rmtree(folder)
shutil.rmtree(tmp, ignore_errors=True)
print("ALL OK")
