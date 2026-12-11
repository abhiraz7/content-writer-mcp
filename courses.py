"""Course notes: markdown files with YAML frontmatter under KB_ROOT, one top-level folder per course.

A course is any folder of notes. Its optional course.yaml sets the audience, language mix,
extra writing rules and WordPress terms, so a new course needs no code change.
Every write and publish is checked against the website/tools rules (rules.py); a note that
breaks one is rejected, so nothing needs cleaning afterwards.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import httpx
import markdown
import yaml

import repo
import rules
from repo import PipelineError

HERE = Path(__file__).resolve().parent
REFERENCE = HERE / "reference"
STUB_STATUS = "pending - notes not yet written"
DONE_STATUS = "notes available"
MAX_CHARS = 100_000
MIN_WORDS = 30
MIN_HINDI_RATIO = 0.15
_FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.S)
_LIST_ITEM = re.compile(r"[ \t]*(?:[-*+]|\d+\.)[ \t]")


# ---------------------------------------------------------------- storage

def root() -> Path:
    value = os.environ.get("KB_ROOT", "").strip()
    if not value or not Path(value).is_dir():
        raise PipelineError("course notes storage is not configured: set KB_ROOT (or KB_REPO on the server)")
    return Path(value).resolve()


def _path(relative: str) -> Path:
    base = root()
    full = (base / relative).resolve()
    if base not in full.parents:
        raise PipelineError(f"'{relative}' is outside the notes folder")
    return full


def _rel(path: Path) -> str:
    return path.relative_to(root()).as_posix()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def parse(text: str) -> tuple[dict, str]:
    m = _FRONT.match(text)
    if not m:
        return {}, text
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        raise PipelineError(f"frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(fm, dict):
        raise PipelineError("frontmatter must be a list of 'key: value' lines")
    return fm, text[m.end():].lstrip("\n")


def _dump(fm: dict, body: str) -> str:
    head = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, width=1000)
    return f"---\n{head}---\n\n{body.strip()}\n"


def _set_key(text: str, key: str, value: str) -> str:
    """Set one frontmatter line without reformatting the others."""
    m = _FRONT.match(text)
    head, rest = m.group(1), text[m.end():]
    line = f"{key}: {value}"
    head, found = re.subn(rf"(?m)^{re.escape(key)}:.*$", lambda _: line, head, count=1)
    if not found:
        head += "\n" + line
    return f"---\n{head}\n---\n{rest}"


def _write(path: Path, text: str) -> None:
    """Back up whatever is there, then replace it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        _backup(path)
    path.write_text(text, encoding="utf-8", newline="\n")


def _backup(path: Path) -> str:
    rel = _rel(path)
    # flat, short folder names: the note paths are already near the Windows length limit
    folder = HERE / "_backups" / "notes" / f"{path.stem[:40]}-{hashlib.sha1(rel.encode()).hexdigest()[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f") + ".md")
    target.write_bytes(path.read_bytes())
    return target.relative_to(HERE).as_posix()


def sync(message: str) -> str | None:
    """On the server (KB_GIT_SYNC=1) commit and push the notes. A developer's checkout is never touched."""
    if os.environ.get("KB_GIT_SYNC") != "1":
        return None

    def git(*args):
        return subprocess.run(["git", "-C", str(root()), *args], capture_output=True, text=True, timeout=120)

    git("add", "-A", "--", ".")
    if git("diff", "--cached", "--quiet").returncode == 0:
        return None
    for step in (("commit", "-m", f"content-writer-mcp: {message}"), ("pull", "--rebase", "--autostash"), ("push",)):
        r = git(*step)
        if r.returncode:
            return (f"saved on the server but NOT pushed to the notes repository (git {step[0]}: "
                    f"{r.stderr.strip()[-200:]}). Tell the user: it is lost if the server restarts.")
    return None


def _refresh() -> None:
    if os.environ.get("KB_GIT_SYNC") == "1" and time.time() - _refresh.last > 60:
        subprocess.run(["git", "-C", str(root()), "pull", "--rebase", "--autostash", "-q"],
                       capture_output=True, timeout=120)
        _refresh.last = time.time()


_refresh.last = 0.0


def _notes(folder: Path):
    for p in sorted(folder.rglob("*.md")):
        if p.name.lower() not in ("index.md", "syllabus.md"):
            yield p


# ---------------------------------------------------------------- courses

def config(course: str) -> dict:
    cfg = {"audience": "", "hindi_percent": 70, "extra_rules": "", "post_type": "free_notes",
           "course_term_ids": {}}
    file = root() / course / "course.yaml"
    if course and file.is_file():
        cfg.update(yaml.safe_load(_read(file)) or {})
    return cfg


def list_courses() -> list[dict]:
    _refresh()
    out = []
    for folder in sorted(root().iterdir()):
        if not folder.is_dir() or folder.name.startswith((".", "_")):
            continue
        counts: dict[str, int] = {}
        titled = 0
        for p in _notes(folder):
            try:
                fm, _ = parse(_read(p))
            except PipelineError:
                fm = {}
            titled += bool(fm.get("title"))
            status = str(fm.get("status") or "no status")
            counts[status] = counts.get(status, 0) + 1
        if titled:
            out.append({"course": folder.name, "notes": sum(counts.values()), "by_status": counts})
    return out


def _slug(text: str, limit: int = 70) -> str:
    # keep letters, numbers and combining marks, so Hindi words stay whole
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in str(text).lower())
    return "-".join(kept.split())[:limit].strip("-")


def _folder_name(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(text)).strip(" ._")[:60]


def add_course(course: str, units: list[dict], audience: str = "", hindi_percent: int | None = None,
               syllabus: str = "", extra_rules: str = "", course_term_ids: dict | None = None) -> dict:
    """Create a course, or add units to one, as pending notes. Never overwrites a note."""
    name = _folder_name(course)
    if not name or name != course.strip():
        raise PipelineError(f"course name must be a plain folder name, for example '{name or 'D.El.Ed Year 1'}'")
    folder = root() / name
    folder.mkdir(exist_ok=True)

    cfg_file = folder / "course.yaml"
    cfg = (yaml.safe_load(_read(cfg_file)) if cfg_file.is_file() else None) or {}
    given = {"audience": audience, "hindi_percent": hindi_percent, "extra_rules": extra_rules,
             "course_term_ids": course_term_ids}
    cfg.update({k: v for k, v in given.items() if v not in (None, "", {})})
    _write(cfg_file, yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=1000))

    reference = ""
    if syllabus.strip():
        target, n = folder / "syllabus.md", 1
        while target.exists() and _read(target).strip() != syllabus.strip():
            n += 1
            target = folder / f"syllabus-{n}.md"
        target.write_text(syllabus.strip() + "\n", encoding="utf-8", newline="\n")
        reference = _rel(target)

    created, skipped = [], []
    for unit in units:
        title = str(unit.get("title", "")).strip()
        topics = [str(t).strip() for t in unit.get("syllabus_topics") or [] if str(t).strip()]
        if not title or not topics:
            skipped.append({"unit": unit, "reason": "needs 'title' and 'syllabus_topics' (a list)"})
            continue
        spec, code, number = (str(unit.get(k, "") or "").strip() for k in ("specialisation", "paper_code", "unit_number"))
        parts = [_folder_name(x) for x in (spec, code) if _folder_name(x)]
        stem = "_".join(x for x in (_slug(code, 20), f"U{number}" if number else "", _slug(title, 60)) if x)
        path = folder.joinpath(*parts, f"{stem}.md")
        if path.exists():
            skipped.append({"unit": title, "reason": f"already exists: {_rel(path)}"})
            continue
        fm = {"title": title}
        for key, value in (("specialisation", spec), ("paper_code", code), ("paper_title", unit.get("paper_title")),
                           ("unit_number", int(number) if number.isdigit() else number),
                           ("syllabus_topics", topics), ("syllabus_reference_file", reference)):
            if value:
                fm[key] = value
        fm["status"] = STUB_STATUS
        body = f"# {title}\n\n## Syllabus topics\n" + "\n".join(f"- {t}" for t in topics)
        _write(path, _dump(fm, body))
        created.append(_rel(path))

    out = {"course": name, "created": created, "skipped": skipped}
    if warning := sync(f"add {len(created)} unit(s) to {name}"):
        out["warning"] = warning
    return out


# ---------------------------------------------------------------- list, read

def list_notes(course: str = "", status: str = "", specialisation: str = "", paper_code: str = "",
               query: str = "", limit: int = 50, offset: int = 0) -> dict:
    _refresh()
    base = _path(course) if course else root()
    if not base.is_dir():
        raise PipelineError(f"no course '{course}' - see list_courses")
    found = []
    for p in _notes(base):
        text = _read(p)
        try:
            fm, _ = parse(text)
        except PipelineError:
            fm = {}
        rel = _rel(p)
        applies = f"{fm.get('specialisation', '')} {fm.get('applies_to', '')}".lower()
        if (status.lower() not in str(fm.get("status", "")).lower()
                or specialisation.lower() not in applies
                or (paper_code and paper_code.lower() != str(fm.get("paper_code", "")).lower())
                or (query and query.lower() not in f"{rel} {text}".lower())):
            continue
        found.append({"path": rel, "title": fm.get("title"), "status": fm.get("status"),
                      "specialisation": fm.get("specialisation"), "paper_code": fm.get("paper_code"),
                      "unit_number": fm.get("unit_number"), "post_id": fm.get("post_id")})
    limit = max(1, min(limit, 200))
    return {"total": len(found), "offset": offset, "notes": found[offset:offset + limit]}


def style_guide(course: str = "") -> str:
    text = (HERE / "style_guide.md").read_text(encoding="utf-8")
    cfg = config(course)
    if course:
        text += (f"\n## This course: {course}\n"
                 f"Audience: {cfg['audience'] or 'students preparing for this course'}\n"
                 f"Language: about {cfg['hindi_percent']}% Hindi (Devanagari), the rest English.\n"
                 f"{cfg['extra_rules']}\n")
    return text


def reference(path: str = "") -> dict | str:
    """The curated verified excerpts, or a syllabus file from the notes folder."""
    if not path:
        return {"files": sorted(f.name for f in REFERENCE.glob("*.md"))}
    curated = REFERENCE / Path(path).name
    if curated.is_file():
        return _read(curated)[:MAX_CHARS]
    full = _path(path)
    if not full.is_file():
        raise PipelineError(f"no reference file '{path}' - call get_reference with no path to list them")
    return _read(full)[:MAX_CHARS]


def get_notes(paths: list[str], include_syllabus: bool = True) -> dict:
    _refresh()
    notes, syllabus = [], {}
    for rel in paths[:15]:
        full = _path(rel)
        if not full.is_file():
            notes.append({"path": rel, "error": "no such note"})
            continue
        raw = _read(full)
        item = {"path": rel, "content": raw[:MAX_CHARS], "truncated": len(raw) > MAX_CHARS}
        try:
            ref = str(parse(raw)[0].get("syllabus_reference_file") or "")
        except PipelineError as exc:
            item["error"], ref = str(exc), ""
        if include_syllabus and ref and ref not in syllabus:
            course = Path(rel).parts[0]
            for candidate in (root() / ref, full.parent / ref, root() / course / ref):
                if candidate.is_file() and root() in candidate.resolve().parents:
                    syllabus[ref] = _read(candidate)[:MAX_CHARS]
                    break
        notes.append(item)
    out = {"notes": notes}
    if syllabus:
        out["syllabus"] = syllabus
    if len(paths) > 15:
        out["warning"] = "only the first 15 were returned"
    return out


# ---------------------------------------------------------------- check

def to_html(body: str) -> str:
    # python-markdown needs a blank line before a list; these notes often have none
    lines = body.split("\n")
    out = []
    for line in lines:
        if _LIST_ITEM.match(line) and out and out[-1].strip() and not _LIST_ITEM.match(out[-1]) \
                and not out[-1].startswith((" ", "\t", "#")):
            out.append("")
        out.append(line)
    html = markdown.markdown("\n".join(out), extensions=["tables", "fenced_code"])
    # the theme prints the post title as the page's H1
    return re.sub(r"<(/?)h1\b", r"<\1h2", html)


def check(rel: str, text: str, strict: bool = True) -> dict:
    """strict: also require the SEO fields (needed to save or publish)."""
    errors, warnings = [], []
    try:
        fm, body = parse(text)
    except PipelineError as exc:
        return {"path": rel, "passed": False, "errors": [str(exc)]}
    cfg = config(Path(rel).parts[0])
    title = str(fm.get("title") or "").strip()
    if not title:
        errors.append("frontmatter is missing title")
    elif re.match(r"\d+(\.\d+)+\s", title):
        errors.append(f"title starts with a syllabus number: {title!r}")
    if not fm.get("syllabus_topics"):
        errors.append("frontmatter is missing syllabus_topics")

    words = len(body.split())
    solid = len(re.sub(r"\s", "", body))
    hindi = len(re.findall(r"[ऀ-ॿ]", body)) / solid if solid else 0.0
    if words < MIN_WORDS:
        errors.append(f"only {words} words")
    if int(cfg["hindi_percent"] or 0) >= 30 and hindi < MIN_HINDI_RATIO:
        errors.append(f"Hindi is {hindi:.0%} of the text; this course needs about {cfg['hindi_percent']}% Hindi")

    for key, limit in (("seo_title", 60), ("seo_description", 155), ("focus_keyword", 80)):
        value = str(fm.get(key) or "").strip()
        if not value:
            (errors if strict else warnings).append(f"frontmatter is missing {key}")
        elif len(value) > limit:
            (errors if strict else warnings).append(f"{key} is {len(value)} characters (max {limit})")

    html = to_html(body)
    errors += rules.violations(html, "body")
    for key in ("title", "seo_title", "seo_description", "focus_keyword"):
        if fm.get(key):
            errors += rules.violations(str(fm[key]), key)
    visible = re.sub(r"<(pre|code)\b.*?</\1>", "", html, flags=re.S)
    if "**" in visible or "```" in visible:
        spot = re.search(r".{0,40}(\*\*|```).{0,40}", visible)
        errors.append(f'body: markdown that would show on the page, near "{spot.group(0) if spot else ""}"')
    if re.search(r"<(script|style|iframe|ins)\b", visible, re.I):
        errors.append("body: no script, style, iframe or ins tags in a note")
    return {"path": rel, "passed": not errors, "words": words, "hindi_ratio": round(hindi, 2),
            "errors": errors, "warnings": warnings}


def check_notes(paths: list[str] | None = None, folder: str = "") -> dict:
    _refresh()
    if folder:
        base = _path(folder)
        if not base.is_dir():
            raise PipelineError(f"no folder '{folder}'")
        paths = [_rel(p) for p in _notes(base)]
    if not paths:
        raise PipelineError("give paths or a folder")
    results = []
    for rel in paths:
        full = _path(rel)
        if not full.is_file():
            results.append({"path": rel, "passed": False, "errors": ["no such note"]})
            continue
        text = _read(full)
        if re.search(r"(?m)^status: *['\"]?(pending|not applicable)", text[:3000]):
            continue  # not written yet, or a practical paper with nothing to write
        results.append(check(rel, text, strict=False))
    failing = [{"path": r["path"], "errors": r["errors"]} for r in results if not r["passed"]]
    return {"checked": len(results), "passed": len(results) - len(failing), "failed": len(failing),
            "failing": failing[:50]}


# ---------------------------------------------------------------- update, delete

def update_note(rel: str, content: str) -> dict:
    """Check, back up, write. Nothing is written when a check fails."""
    full = _path(rel)
    parts = Path(rel).parts
    if full.suffix != ".md" or len(parts) < 2 or not (root() / parts[0]).is_dir():
        raise PipelineError("path must be <existing course>/.../<name>.md - add_course creates a new course")
    text = content.lstrip("﻿\n").replace("\r\n", "\n")
    if not _FRONT.match(text):
        return {"path": rel, "errors": ["the file must start with its --- frontmatter --- block"]}
    result = check(rel, text)
    if not result["passed"]:
        return {"path": rel, "errors": result["errors"]}
    text = _set_key(text, "status", DONE_STATUS)
    # a note already on the site keeps its post id even if the rewrite left it out
    if full.exists():
        try:
            old = parse(_read(full))[0]
        except PipelineError:
            old = {}
        if old.get("post_id") and not parse(text)[0].get("post_id"):
            text = _set_key(text, "post_id", str(old["post_id"]))
    new = not full.exists()
    _write(full, text.rstrip() + "\n")
    return {"path": rel, "saved": True, "new": new, "words": result["words"]}


def delete_note(rel: str) -> dict:
    full = _path(rel)
    if full.suffix != ".md" or not full.is_file():
        raise PipelineError(f"no such note: {rel}")
    backup = _backup(full)
    full.unlink()
    out = {"path": rel, "deleted": True, "backup": backup}
    if warning := sync(f"delete {full.name}"):
        out["warning"] = warning
    return out


# ---------------------------------------------------------------- publish (drafts only)

def _wp(tool: str, params: dict) -> dict:
    """One call to the AI SEO Connector plugin."""
    token = os.environ.get("AISEOC_API_TOKEN", "").strip()
    if not token:
        raise PipelineError("AISEOC_API_TOKEN is not set (WordPress > AI SEO Connector > API Token)")
    base = os.environ.get("AISEOC_BASE_URL", repo.SITE + "/wp-json/aiseoc/v1").rstrip("/")
    try:
        r = httpx.post(f"{base}/tool", json={"tool": tool, "params": params},
                       headers={"Authorization": f"Bearer {token}"}, timeout=60)
        body = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PipelineError(f"WordPress did not answer '{tool}': {exc}") from exc
    if not body.get("success"):
        raise PipelineError(f"WordPress refused '{tool}' (HTTP {r.status_code}): "
                            f"{body.get('error') or body.get('message')}")
    return body["result"]


def _terms_for(fm: dict, cfg: dict) -> dict[str, int]:
    found = {}
    spec = str(fm.get("specialisation") or "")
    ids = cfg.get("course_term_ids") or {}
    if course := ids.get(spec) or ids.get("*"):
        found["course"] = int(course)
    code = str(fm.get("paper_code") or "")
    if code:
        # subject terms are named "<paper code> - <title>", some prefixed with the specialisation
        def norm(s):
            return re.sub(r"[()\s]", "", s.lower())
        index = {}
        for term in repo.terms("subject"):
            if m := re.match(r"\s*([\w .()&]+?)\s*[-–]\s", term["name"]):
                index.setdefault(norm(m.group(1)), term["id"])
        short = re.search(r"\(([A-Z]{2,4})\)\s*$", spec)
        subject = (short and index.get(norm(short.group(1) + code))) or index.get(norm(code))
        if subject:
            found["subject"] = subject
    return found


def _publish(rel: str) -> dict:
    full = _path(rel)
    if not full.is_file():
        return {"path": rel, "error": "no such note"}
    text = _read(full)
    result = check(rel, text)
    if not result["passed"]:
        return {"path": rel, "errors": result["errors"]}
    fm, body = parse(text)
    if str(fm.get("status", "")).startswith("pending"):
        return {"path": rel, "error": "not written yet"}
    if fm.get("post_id"):
        return {"path": rel, "skipped": f"already sent to WordPress as post {fm['post_id']}; edit it there"}
    slug = _slug(fm.get("slug") or fm["focus_keyword"])
    if any(link.rstrip("/").endswith("/" + slug) for link in repo.published_links()):
        return {"path": rel, "skipped": f"a published note already uses the slug '{slug}'"}
    cfg = config(Path(rel).parts[0])
    post = _wp("create_post", {
        "title": fm["title"], "content": to_html(body), "status": "draft", "slug": slug, "type": cfg["post_type"],
        "meta": {"rank_math_title": fm["seo_title"], "rank_math_description": fm["seo_description"],
                 "rank_math_focus_keyword": fm["focus_keyword"]},
    })
    post_id = post.get("post_id") or post.get("id")
    _write(full, _set_key(text, "post_id", str(post_id)))
    out = {"path": rel, "post_id": post_id, "status": "draft"}
    terms = _terms_for(fm, cfg)
    for taxonomy, term_id in terms.items():
        try:
            _wp("assign_terms", {"post_id": post_id, "taxonomy": taxonomy, "term_ids": [term_id], "append": False})
        except PipelineError as exc:
            out["terms_warning"] = str(exc)
    if not terms:
        out["terms_warning"] = "no course or subject term matched: tag it in wp-admin"
    return out


def publish_notes(paths: list[str]) -> dict:
    results, failures = [], 0
    for rel in paths[:25]:
        try:
            results.append(_publish(rel))
            failures = 0
        except PipelineError as exc:
            results.append({"path": rel, "error": str(exc)})
            failures += 1
            if failures == 3:  # a bad token or a down site: stop instead of repeating it
                break
    out = {"results": results, "drafts_created": sum(1 for r in results if r.get("post_id"))}
    if len(paths) > len(results):
        out["not_attempted"] = paths[len(results):]
    if warning := sync("record post ids"):
        out["warning"] = warning
    return out
