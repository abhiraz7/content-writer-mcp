"""Auto-detect the knowledge-base folder when KB_ROOT isn't set (or is stale).

The knowledge-base has moved/duplicated before (e.g. a leftover copy sitting
directly under Desktop while the real one lives several folders deeper), so
name-matching alone is ambiguous. This scores every "knowledge-base"-named
folder it finds under the user's Desktop / OneDrive roots and picks the one
that actually looks like the current, renamed content tree.
"""

from __future__ import annotations

import os
from pathlib import Path

# A real knowledge-base root always has these course-overview subfolders.
SIGNATURE_SUBDIRS = {
    "Bechlor of Education Course overview",
    "Diploma of Education Course overview",
}

# Renamed unit files look like BEd_ASD_C1_U1_Title.md - their presence is the
# strongest signal that a candidate folder is the current tree, not a stale copy.
RENAMED_FILE_GLOB = "**/BEd_*_U*_*.md"

SKIP_DIR_NAMES = {
    "node_modules", "venv", ".venv", "__pycache__", ".git",
    "_backups", "_staging", "$RECYCLE.BIN", "System Volume Information",
}

MAX_DEPTH = 8


def _find_candidates(base: Path) -> list[Path]:
    found = []
    base = base.resolve()
    for dirpath, dirnames, _filenames in os.walk(base):
        rel = Path(dirpath).relative_to(base)
        depth = 0 if str(rel) == "." else len(rel.parts)
        if depth >= MAX_DEPTH:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES and not d.startswith(".")]
        if os.path.basename(dirpath).lower() == "knowledge-base":
            dpath = Path(dirpath)
            if any((dpath / s).is_dir() for s in SIGNATURE_SUBDIRS):
                found.append(dpath)
                dirnames[:] = []  # don't descend into a matched kb root
    return found


def _score(kb: Path) -> tuple[int, float]:
    renamed_count = sum(1 for _ in kb.glob(RENAMED_FILE_GLOB))
    index_md = kb / "index.md"
    mtime = index_md.stat().st_mtime if index_md.is_file() else 0.0
    return (renamed_count, mtime)


def discover_kb_root() -> Path | None:
    """Search Desktop and OneDrive* roots for the best-matching knowledge-base folder.

    Returns None if nothing matching the signature is found.
    """
    home = Path.home()
    search_bases = [home / "Desktop"] + list(home.glob("OneDrive*"))

    all_found: list[Path] = []
    for base in search_bases:
        if base.is_dir():
            for c in _find_candidates(base):
                if c not in all_found:
                    all_found.append(c)

    if not all_found:
        return None
    if len(all_found) > 1:
        import sys
        print("kb_discovery: multiple knowledge-base folders found, picking the best match:", file=sys.stderr)
        for c in sorted(all_found, key=_score, reverse=True):
            renamed_count, mtime = _score(c)
            print(f"  - {c}  (renamed_files={renamed_count})", file=sys.stderr)
    return max(all_found, key=_score)
