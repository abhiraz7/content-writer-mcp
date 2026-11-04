"""Filesystem access layer for the knowledge-base notes tree.

Everything here works with paths *relative to KB_ROOT* on the public API
(tools pass relative paths around), and resolves to real filesystem paths
internally. `_safe_path` is the one function standing between this server
and a path-traversal bug, so every read/write goes through it.
"""

from __future__ import annotations

import difflib
import logging
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

MAX_BODY_CHARS = 100_000  # per-note cap when returning content in a batch, to keep batch responses bounded.
# Sized for the ~2,000-2,500 word/question depth target (a 5-question unit runs
# 60,000-75,000 chars) - the old 20,000 cap silently truncated any fully-written note.

# --- automated quality gate (see NotesStore.check_quality) ---
_DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")
_NUMERAL_TITLE_RE = re.compile(r"^\d+\.\d+\s")
MIN_QUALITY_WORDS = 30  # below even the smallest marks-tier target (2-mark, 40-60 words) - just catches an empty/stub file
MIN_HINDI_RATIO = 0.15  # real bilingual prose clears this easily; an all-English file scores ~0.0


class PathEscapesRoot(ValueError):
    pass


class NoteNotFound(ValueError):
    pass


def _safe_path(root: Path, relative: str) -> Path:
    """Resolve `relative` under `root`, refusing anything that escapes it."""
    candidate = (root / relative).resolve()
    root_resolved = root.resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise PathEscapesRoot(f"path '{relative}' resolves outside the knowledge base root")
    return candidate


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a note into (frontmatter dict, body). Missing/broken frontmatter -> ({}, text)."""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            _, raw_yaml, body = parts
            try:
                fm = yaml.safe_load(raw_yaml) or {}
            except yaml.YAMLError as exc:
                return {"_parse_error": str(exc)}, text
            if not isinstance(fm, dict):
                return {"_parse_error": "frontmatter did not parse to a mapping"}, text
            return fm, body.lstrip("\n")
    return {}, text


@dataclass
class NoteSummary:
    path: str
    title: str | None
    status: str | None
    category: str | None
    specialisation: str | None
    paper_code: str | None
    unit_number: int | None


@dataclass
class NoteContent:
    path: str
    frontmatter: dict
    body: str
    raw: str
    truncated: bool = False
    syllabus_reference: dict | None = None  # {"path": ..., "content": ...} if frontmatter pointed at one


@dataclass
class ProposeResult:
    path: str
    staged_path: str
    is_new: bool
    diff: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class QualityResult:
    path: str
    word_count: int
    hindi_ratio: float  # fraction of non-whitespace body characters that are Devanagari
    title: str | None
    passed: bool
    issues: list[str] = field(default_factory=list)


def _git_sync_push(kb_root: Path, rel_path: str, message: str) -> None:
    """Best-effort: commit+push a single note's change back to KB_ROOT's own git remote,
    for deployments (e.g. an always-on host cloning bugignore/question-factory) where
    KB_ROOT is a real git checkout. No-op when it isn't (e.g. local dev against a plain
    folder) - detected by
    walking up from kb_root looking for a .git dir, never assumed from KB_ROOT itself since
    it's commonly a subdirectory of the actual repo root (here: Automation/knowledge-base
    inside the question-factory checkout).

    Scoped to exactly one file per call (`git add <rel_path>`, never `-A`) so this can't
    sweep in unrelated in-progress changes that happen to be sitting in the same working
    tree. Must never raise - this is a sync convenience, not a correctness requirement for
    the write it follows."""
    repo_root = kb_root
    while not (repo_root / ".git").exists():
        if repo_root.parent == repo_root:
            return
        repo_root = repo_root.parent

    try:
        full_rel = (kb_root / rel_path).resolve().relative_to(repo_root.resolve()).as_posix()

        def _run(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run(
                ["git", *args], cwd=repo_root, capture_output=True, text=True, timeout=30
            )

        _run("add", "--", full_rel)
        if _run("diff", "--cached", "--quiet").returncode == 0:
            return  # nothing staged - e.g. deleting a file git never tracked

        result = _run("commit", "-m", message)
        if result.returncode != 0:
            logger.warning("git-sync commit failed for %s: %s", rel_path, result.stderr.strip())
            return
        result = _run("pull", "--rebase", "--autostash")
        if result.returncode != 0:
            logger.warning("git-sync pull --rebase failed for %s: %s", rel_path, result.stderr.strip())
            return
        result = _run("push")
        if result.returncode != 0:
            logger.warning("git-sync push failed for %s: %s", rel_path, result.stderr.strip())
    except Exception as exc:  # noqa: BLE001 - best-effort, must never break the caller's write
        logger.warning("git-sync failed for %s: %s", rel_path, exc)


class NotesStore:
    def __init__(self, kb_root: Path, project_root: Path):
        self.kb_root = kb_root
        self.reference_root = project_root / "reference"
        self.staging_root = project_root / "_staging"
        self.backup_root = project_root / "_backups"
        self.staging_root.mkdir(parents=True, exist_ok=True)
        self.backup_root.mkdir(parents=True, exist_ok=True)

    # ---------- discovery ----------

    def _iter_md_files(self):
        for p in self.kb_root.rglob("*.md"):
            if p.name.lower() == "index.md":
                continue
            yield p

    def list_notes(
        self,
        category: str | None = None,
        specialisation: str | None = None,
        status: str | None = None,
        paper_code: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NoteSummary]:
        results: list[NoteSummary] = []
        query_lower = query.lower() if query else None
        for p in sorted(self._iter_md_files()):
            rel = p.relative_to(self.kb_root).as_posix()
            top_category = rel.split("/", 1)[0]
            if category and category.lower() not in top_category.lower():
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            fm, _ = parse_frontmatter(text)

            if specialisation:
                spec_val = str(fm.get("specialisation", ""))
                applies_to = fm.get("applies_to") or []
                haystack = spec_val + " " + " ".join(str(a) for a in applies_to)
                if specialisation.lower() not in haystack.lower():
                    continue
            if status and status.lower() not in str(fm.get("status", "")).lower():
                continue
            if paper_code and paper_code.lower() != str(fm.get("paper_code", "")).lower():
                continue
            if query_lower:
                haystack = (rel + " " + str(fm.get("title", "")) + " " + text).lower()
                if query_lower not in haystack:
                    continue

            results.append(
                NoteSummary(
                    path=rel,
                    title=fm.get("title"),
                    status=fm.get("status"),
                    category=top_category,
                    specialisation=fm.get("specialisation"),
                    paper_code=fm.get("paper_code"),
                    unit_number=fm.get("unit_number"),
                )
            )

        return results[offset : offset + limit]

    # ---------- reading ----------

    def get_notes(self, paths: list[str], include_syllabus: bool = True) -> list[NoteContent]:
        out: list[NoteContent] = []
        for rel in paths:
            full = _safe_path(self.kb_root, rel)
            if not full.is_file():
                raise NoteNotFound(f"no such note: {rel}")
            raw = full.read_text(encoding="utf-8")
            fm, body = parse_frontmatter(raw)

            truncated = False
            body_out = body
            if len(body_out) > MAX_BODY_CHARS:
                body_out = body_out[:MAX_BODY_CHARS]
                truncated = True

            syllabus_ref = None
            ref_file = fm.get("syllabus_reference_file") if include_syllabus else None
            if ref_file:
                try:
                    ref_full = _safe_path(self.kb_root, ref_file)
                    if ref_full.is_file():
                        ref_text = ref_full.read_text(encoding="utf-8")
                        if len(ref_text) > MAX_BODY_CHARS:
                            ref_text = ref_text[:MAX_BODY_CHARS] + "\n\n[...truncated...]"
                        syllabus_ref = {"path": ref_file, "content": ref_text}
                except PathEscapesRoot:
                    syllabus_ref = {"path": ref_file, "content": "[skipped: path escapes knowledge base root]"}

            out.append(
                NoteContent(
                    path=rel,
                    frontmatter=fm,
                    body=body_out,
                    raw=raw,
                    truncated=truncated,
                    syllabus_reference=syllabus_ref,
                )
            )
        return out

    # ---------- quality gate ----------

    def list_md_under(self, folder: str) -> list[str]:
        """Relative paths of every .md file under `folder` (recursive), for check_folder_quality."""
        base = _safe_path(self.kb_root, folder)
        if not base.is_dir():
            raise NoteNotFound(f"no such folder: {folder}")
        out = []
        for p in sorted(base.rglob("*.md")):
            if p.name.lower() == "index.md":
                continue
            out.append(p.relative_to(self.kb_root).as_posix())
        return out

    def check_quality(self, rel: str) -> QualityResult:
        """Automated pre-publish gate: word count, real Hindi(Devanagari) character
        ratio (catches an all-English file that merely *mentions* Hindi terms),
        leading syllabus-numeral still in the title, and required frontmatter.
        This replaces eyeballing/self-report - it measures the actual file."""
        full = _safe_path(self.kb_root, rel)
        if not full.is_file():
            raise NoteNotFound(f"no such note: {rel}")
        raw = full.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(raw)

        word_count = len(body.split())
        total_chars = len(re.sub(r"\s", "", body))
        hindi_chars = len(_DEVANAGARI_RE.findall(body))
        ratio = (hindi_chars / total_chars) if total_chars else 0.0
        title = fm.get("title")

        issues: list[str] = []
        if word_count < MIN_QUALITY_WORDS:
            issues.append(f"word count too low ({word_count} words; even the shortest marks tier should run ~40-60 words)")
        if ratio < MIN_HINDI_RATIO:
            issues.append(
                f"Hindi content too low ({ratio:.0%} Devanagari characters); "
                "this reads as English-only or near-English, not the required 70/30 Hindi-English bilingual prose"
            )
        if not title:
            issues.append("frontmatter is missing `title`")
        elif _NUMERAL_TITLE_RE.match(title.strip()):
            issues.append(f"title still has a leading syllabus numeral: {title!r}")
        if not fm.get("syllabus_topics"):
            issues.append("frontmatter is missing `syllabus_topics`")

        return QualityResult(
            path=rel,
            word_count=word_count,
            hindi_ratio=round(ratio, 3),
            title=title,
            passed=not issues,
            issues=issues,
        )

    def get_for_publish(self, rel_path: str) -> tuple[str, bool]:
        """Return (raw file text, is_staged) for publishing elsewhere - the staged
        version if one is pending, otherwise the live file. Raises NoteNotFound if
        neither exists."""
        staged_full = _safe_path(self.staging_root, rel_path)
        if staged_full.is_file():
            return staged_full.read_text(encoding="utf-8"), True
        live_full = _safe_path(self.kb_root, rel_path)
        if not live_full.is_file():
            raise NoteNotFound(f"no such note (staged or live): {rel_path}")
        return live_full.read_text(encoding="utf-8"), False

    def get_reference_file(self, rel_path: str) -> str:
        """Resolve rel_path under kb_root first (syllabus docs etc.); if not found there,
        fall back to the project's curated reference/ folder (verified legal/clinical
        source excerpts) so both kinds of reference material use the same tool."""
        full = _safe_path(self.kb_root, rel_path)
        if full.is_file():
            return full.read_text(encoding="utf-8")
        ref_full = _safe_path(self.reference_root, rel_path)
        if ref_full.is_file():
            return ref_full.read_text(encoding="utf-8")
        raise NoteNotFound(f"no such file: {rel_path}")

    def list_reference_files(self) -> list[str]:
        """List what's available in the curated reference/ folder (verified excerpts
        from government Acts, WHO/DSM criteria summaries, etc.)."""
        if not self.reference_root.is_dir():
            return []
        return sorted(
            p.relative_to(self.reference_root).as_posix()
            for p in self.reference_root.glob("*.md")
        )

    # ---------- writing (staged, never touches live files directly) ----------

    def propose_update(self, rel_path: str, content: str) -> ProposeResult:
        warnings: list[str] = []
        live_full = _safe_path(self.kb_root, rel_path)
        is_new = not live_full.is_file()
        old_text = "" if is_new else live_full.read_text(encoding="utf-8")

        new_fm, _ = parse_frontmatter(content)
        if "_parse_error" in new_fm:
            warnings.append(f"frontmatter did not parse cleanly: {new_fm['_parse_error']}")
        if not is_new:
            old_fm, _ = parse_frontmatter(old_text)
            missing_keys = set(old_fm) - set(new_fm) - {"_parse_error"}
            if missing_keys:
                warnings.append(f"these frontmatter keys existed before and are missing now: {sorted(missing_keys)}")

        staged_full = self.staging_root / rel_path
        staged_full.parent.mkdir(parents=True, exist_ok=True)
        staged_full.write_text(content, encoding="utf-8")

        diff = "\n".join(
            difflib.unified_diff(
                old_text.splitlines(),
                content.splitlines(),
                fromfile=f"live/{rel_path}" if not is_new else "/dev/null",
                tofile=f"staged/{rel_path}",
                lineterm="",
            )
        )

        return ProposeResult(
            path=rel_path,
            staged_path=str(staged_full.relative_to(self.staging_root.parent).as_posix()),
            is_new=is_new,
            diff=diff or "(no textual difference from live file)",
            warnings=warnings,
        )

    def list_staged(self) -> list[dict]:
        out = []
        for p in sorted(self.staging_root.rglob("*.md")):
            rel = p.relative_to(self.staging_root).as_posix()
            out.append({"path": rel, "staged_at": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat()})
        return out

    def apply_staged(self, rel_path: str) -> dict:
        staged_full = _safe_path(self.staging_root, rel_path)
        if not staged_full.is_file():
            raise NoteNotFound(f"no staged update for: {rel_path}. Call propose_updates first.")

        live_full = _safe_path(self.kb_root, rel_path)
        backup_path = None
        if live_full.is_file():
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_full = self.backup_root / rel_path / f"{ts}.md"
            backup_full.parent.mkdir(parents=True, exist_ok=True)
            backup_full.write_text(live_full.read_text(encoding="utf-8"), encoding="utf-8")
            backup_path = str(backup_full.relative_to(self.backup_root.parent).as_posix())

        live_full.parent.mkdir(parents=True, exist_ok=True)
        live_full.write_text(staged_full.read_text(encoding="utf-8"), encoding="utf-8")
        staged_full.unlink()

        _git_sync_push(self.kb_root, rel_path, f"Update note: {Path(rel_path).stem}")
        return {"path": rel_path, "backup_path": backup_path}

    def discard_staged(self, rel_path: str) -> None:
        staged_full = _safe_path(self.staging_root, rel_path)
        if staged_full.is_file():
            staged_full.unlink()

    def delete_note(self, rel_path: str) -> dict:
        """Delete a live knowledge-base file, backing it up first (same pattern as
        apply_staged). For cleaning up a unit-level file once it's been split into
        separate per-sub-topic files, or any other superseded note."""
        live_full = _safe_path(self.kb_root, rel_path)
        if not live_full.is_file():
            raise NoteNotFound(f"no such note: {rel_path}")

        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_full = self.backup_root / rel_path / f"{ts}.deleted.md"
        backup_full.parent.mkdir(parents=True, exist_ok=True)
        backup_full.write_text(live_full.read_text(encoding="utf-8"), encoding="utf-8")
        backup_path = str(backup_full.relative_to(self.backup_root.parent).as_posix())

        live_full.unlink()
        _git_sync_push(self.kb_root, rel_path, f"Delete note: {Path(rel_path).stem}")
        return {"path": rel_path, "backup_path": backup_path}
