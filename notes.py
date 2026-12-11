"""Notes pipeline: brief, then check, then pending-notes/<slug>.json (becomes a WordPress draft)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

import repo
import rules
import topics
from repo import PipelineError

SEO_KEYS = ("focusKeyword", "seoTitle", "slug", "metaDescription", "h1", "imageAltText", "imagePrompt")
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# only paths of these kinds are requested to confirm a link; anything else is treated as invented
_LINKABLE = re.compile(r"^/(exam|tools|memory-maps|free-notes|subject|course|ctet-previous-year-papers)(/|$)")


def exam_term(key: str, src: dict) -> str:
    """Exact live WordPress exam term for a syllabus source."""
    by_slug = {t["slug"]: t["name"] for t in repo.terms("exam")}
    exceptions = topics.catalog()["examSlugExceptions"]
    quiz_key = src.get("quizExamKey", "")
    slug = exceptions.get(quiz_key) or quiz_key.lower().replace("_", "-")
    name = by_slug.get(key) or by_slug.get(slug)
    if not name:
        raise PipelineError(f"no WordPress exam term for {key} - create it in WordPress first")
    return name


def subjects(src: dict, csv_subject: str) -> tuple[str, str]:
    """(notes-factory subject label, exact WordPress subject term or '' when there is none)."""
    label = (src.get("notesSubjectMap") or {}).get(csv_subject, "Auto-detect")
    if label == "Auto-detect":
        return label, ""
    names = {t["name"].lower(): t["name"] for t in repo.terms("subject")}
    for candidate in topics.catalog()["subjectAliases"].get(label, [label]):
        if candidate.lower() in names:
            return label, names[candidate.lower()]
    return label, ""


def brief(exam: str, topic: str, subject: str = "", hindi_percent: int = 70) -> str:
    key, src, csv_subject, topic = topics.find(exam, topic, subject)
    label, _ = subjects(src, csv_subject)
    exam_type = exam_term(key, src)
    built = repo.brief("note", topic=topic, examType=exam_type, subject=label)
    return f"""=== RUN THIS GENERATION WITH THESE EXACT INPUT VARIABLES ===
TOPIC: {topic}
EXAM TYPE: {exam_type}
SUBJECT: {label if label != "Auto-detect" else csv_subject}
TARGET_YEAR: 2026
LANGUAGE MIX: Hindi {hindi_percent}% + English {100 - hindi_percent}%
=== END RUN CONFIGURATION ===

{built["prompt"]}

=== SUBMISSION (replaces the "PIPELINE OUTPUT CONTRACT" and MULTI-PART DELIVERY above) ===
Do not print the note in the chat. Call submit_note once with: exam="{key}", topic="{topic}",
subject="{csv_subject}", hindi_percent={hindi_percent}, the SEO fields (focus_keyword, seo_title,
slug, meta_description, h1, image_alt, image_prompt), body_html (the complete HTML),
publisher_notes, and content_memory (flavour, concepts_taught, misconceptions_used,
examples_used, pedagogical_strategy, article_shape, question_types, sources).
image_prompt: a prompt for a clean notebook-style 16:9 study graphic with no readable words.
If submit_note returns errors, fix exactly those and call it again.

{rules.BRIEF}
"""


class _Page(HTMLParser):
    def __init__(self, body: str):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.stack: list[str] = []
        self.broken: list[str] = []
        self.text: list[str] = []
        self.paragraphs: list[list[str]] = []
        self.feed(body)
        self.close()
        if self.stack:
            self.broken.append("never closed: <" + ">, <".join(self.stack) + ">")

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, {k: v or "" for k, v in attrs}))
        if tag == "p":
            self.paragraphs.append([])
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag, {k: v or "" for k, v in attrs}))

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            at = len(self.stack) - 1 - self.stack[::-1].index(tag)
            self.broken.append(f"<{self.stack[at + 1]}> not closed before </{tag}>")
            del self.stack[at:]
        else:
            self.broken.append(f"stray </{tag}>")

    def handle_data(self, data):
        if self.stack and self.stack[-1] in ("style", "script"):
            return
        if "svg" not in self.stack:
            self.text.append(data)
        if "p" in self.stack and self.paragraphs:
            self.paragraphs[-1].append(data)


def check(seo: dict, body: str, hindi_percent: int) -> tuple[list[str], list[str]]:
    """(errors that block submission, warnings passed on to the human reviewer)."""
    errors: list[str] = []
    warnings: list[str] = []
    missing = [k for k in SEO_KEYS[:5] if not seo.get(k)]
    if missing or not body.strip():
        return [f"missing: {', '.join(missing) or 'body_html'}"], []

    errors += rules.violations(body, "body_html")
    for field in ("seoTitle", "metaDescription", "h1", "imageAltText"):
        errors += rules.violations(seo.get(field, ""), field)

    page = _Page(body)
    errors += [f"broken HTML: {b}" for b in page.broken[:5]]
    names = [t for t, _ in page.tags]
    if "script" in names:
        errors.append("remove every <script> tag")
    if "h1" in names:
        errors.append("no <h1> in body_html: the h1 field is the page heading")
    ids = [a["id"] for _, a in page.tags if "id" in a]
    if dupes := sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"duplicate ids: {', '.join(dupes)}")
    if bare := sum(1 for t, a in page.tags if t == "h3" and not a.get("style")):
        errors.append(f"{bare} <h3> without an inline style")
    if long := [p for p in page.paragraphs if len("".join(p).split()) > 120]:
        errors.append(f"{len(long)} paragraph(s) over 120 words, first starts: {''.join(long[0])[:60]!r}")
    if artifact := re.search(r"lorem ipsum|\[(?:exact keyphrase|insert[^\]]*|write here)\]|\{[A-Za-z]\w*\([^)]*\)\}",
                             body, re.I):
        errors.append(f"unfilled placeholder: {artifact[0][:60]!r}")
    if body.count("via.placeholder.com") > 1:
        errors.append("only one placeholder image is allowed")

    internal, external = [], 0
    for t, a in page.tags:
        href = a.get("href", "").strip()
        if t != "a" or not href:
            continue
        if href == "#":
            errors.append('a link has href="#"')
        elif href.startswith("#"):
            if href[1:] not in ids:
                errors.append(f"jump link {href} has no matching id")
        elif m := re.match(r"^(?:https?://(?:www\.)?examnotespdf\.in)?(/[^?#]*)", href):
            internal.append(m[1])
        elif href.startswith("http"):
            external += 1
        else:
            errors.append(f"not a full link or #anchor: {href}")
    published = repo.published_links()
    for path in sorted(set(internal)):
        if path.rstrip("/") + "/" not in published and not (_LINKABLE.match(path) and repo.page_exists(path)):
            errors.append(f"internal link does not exist, remove it: {path}")

    keyphrase = topics.norm(seo["focusKeyword"])
    slug = seo["slug"]
    if not re.fullmatch(r"[a-z0-9-]{1,74}", slug) or not set(keyphrase.split()) - {"and"} <= set(slug.split("-")):
        errors.append("slug must be lowercase-hyphenated, under 75 characters, with every keyphrase word")
    title = seo["seoTitle"]
    if len(title) > 60 or not topics.norm(title).startswith(keyphrase):
        errors.append(f"seo_title must start with the keyphrase and be 60 characters or less (is {len(title)})")
    meta = seo["metaDescription"]
    if not 120 <= len(meta) <= 160 or keyphrase not in topics.norm(meta):
        errors.append(f"meta_description needs 150-155 characters including the keyphrase (is {len(meta)})")
    elif not 150 <= len(meta) <= 155:
        warnings.append(f"meta description is {len(meta)} characters (target 150-155)")
    if hindi_percent >= 50:
        if not re.search(r"[ऀ-ॿ]", seo["h1"]):
            errors.append("h1 should be a real Hindi heading")
    elif not topics.norm(seo["h1"]).startswith(keyphrase):
        errors.append("h1 must start with the keyphrase")
    first = " ".join(" ".join(page.text).split()[:100])
    if keyphrase not in topics.norm(first):
        errors.append("the keyphrase must appear in the first 100 words of the body")

    cites = sum(1 for t, a in page.tags if t == "sup" and a.get("id", "").startswith("cite-"))
    if cites < 4:
        warnings.append(f"only {cites} inline citations")
    if len(set(internal)) < 5 or external < 2:
        warnings.append(f"{len(set(internal))} internal and {external} external links")
    alts = [topics.norm(a.get("alt", "")) for t, a in page.tags if t == "img"]
    if not any(a.startswith(keyphrase) for a in alts):
        warnings.append("no image whose alt text starts with the keyphrase")
    return errors, warnings


def submit(exam: str, topic: str, subject: str, seo: dict, body_html: str, hindi_percent: int = 70,
           publisher_notes: str = "", content_memory: dict | None = None) -> dict:
    key, src, csv_subject, topic = topics.find(exam, topic, subject)
    errors, warnings = check(seo, body_html, hindi_percent)
    path = f"pending-notes/{seo.get('slug', '')}.json"
    if not errors and f"{seo['slug']}.json" in repo.files("published-notes", ".json"):
        errors.append(f"a note with slug {seo['slug']} already exists")
    if errors:
        return {"submitted": False, "errors": errors}

    if warnings:
        publisher_notes += "\n\nPlease check: " + "; ".join(warnings)
    note = {
        "topic": topic, "examType": exam_term(key, src), "subject": subjects(src, csv_subject)[1],
        "targetYear": 2026, "hindiPercent": hindi_percent, "seo": seo, "bodyHtml": body_html,
        "publisherNotes": publisher_notes.strip(),
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if content_memory:
        note["contentMemory"] = content_memory
    repo.create(path, json.dumps(note, ensure_ascii=False, indent=2) + "\n")
    return {"submitted": True, "file": path, "warnings": warnings,
            "next": "GitHub Actions creates the WordPress draft in about a minute; confirm with pipeline_status"}
