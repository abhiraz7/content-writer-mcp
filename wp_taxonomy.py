"""Maps a note's frontmatter (specialisation + paper_code) to the WordPress
`course` and `subject` taxonomy term ids on examnotespdf.in, so publish_to_wordpress
can tag free_notes posts automatically instead of requiring the caller to know
term ids.

Term names/ids on both taxonomies use inconsistent spacing/case around paper
codes (e.g. "B6(e)" vs "B6 (E)", "ASD C1 -" vs "A1 -" for Common papers), so
matching is done on a normalised code (lowercase, no spaces, no parens) rather
than exact string equality.
"""

from __future__ import annotations

import re
import time

SPEC_SHORT = {
    "Autism Spectrum Disorder (ASD)": "ASD",
    "Hearing Impairment (HI)": "HI",
    "Intellectual Disability (ID)": "ID",
    "Multiple Disabilities (MD)": "MD",
    "Specific Learning Disability (SLD)": "SLD",
    "Visual Impairment (VI)": "VI",
    "Common (all B.Ed specialisations)": "Common",
}

# "course" taxonomy term ids for the B.Ed.Spl.Ed. branch - stable, rarely changes.
# Common papers (A/B/D/G series) apply to the whole degree, so they're tagged
# with the parent "B.Ed.Spl.Ed." course term rather than a specific specialisation.
COURSE_TERM_BY_SHORT = {
    "Common": 184,  # B.Ed.Spl.Ed.
    "ASD": 185,      # B.Ed.Spl.Ed.(ASD)
    "HI": 186,       # B.Ed.Spl.Ed.(HI)
    "SLD": 188,      # B.Ed.Spl.Ed.(SLD)
    "ID": 187,       # B.Ed.Spl.Ed.(ID)
    "MD": 189,       # B.Ed.Spl.Ed.(MD)
    "VI": 190,       # B.Ed.Spl.Ed.(VI)
}


def _normalize_code(s: str) -> str:
    """'B6 (E)' / 'B6(e)' / 'A5 (e)' all -> 'b6e' / 'b6e' / 'a5e'."""
    s = s.lower()
    s = re.sub(r"[()\s]", "", s)
    return s


_subject_cache: dict[str, int] | None = None
_subject_cache_at: float = 0.0
_SUBJECT_CACHE_TTL = 600  # seconds; terms rarely change but this is a long-lived process


def _build_subject_index(aiseoc_call) -> dict[str, int]:
    """normalized-code-prefix -> term_id, built from the live 'subject' taxonomy terms."""
    result = aiseoc_call("get_taxonomies", {})
    subject_terms = result.get("subject", {}).get("terms", [])
    index: dict[str, int] = {}
    for term in subject_terms:
        name = term.get("name", "")
        m = re.match(r"^\s*([\w .()&]+?)\s*-\s", name)
        if not m:
            continue
        prefix = _normalize_code(m.group(1))
        # don't overwrite a more specific (specialisation-prefixed) key with a generic one
        index.setdefault(prefix, term["id"])
    return index


def _get_subject_index(aiseoc_call) -> dict[str, int]:
    global _subject_cache, _subject_cache_at
    now = time.time()
    if _subject_cache is None or (now - _subject_cache_at) > _SUBJECT_CACHE_TTL:
        _subject_cache = _build_subject_index(aiseoc_call)
        _subject_cache_at = now
    return _subject_cache


def resolve_course_term_id(specialisation: str) -> int | None:
    short = SPEC_SHORT.get(specialisation)
    if short is None:
        return None
    return COURSE_TERM_BY_SHORT.get(short)


def resolve_subject_term_id(aiseoc_call, specialisation: str, paper_code: str) -> int | None:
    if not paper_code:
        return None
    short = SPEC_SHORT.get(specialisation)
    index = _get_subject_index(aiseoc_call)

    if short and short != "Common":
        key = _normalize_code(short + paper_code)
        if key in index:
            return index[key]

    # Common papers (and a fallback if the specialisation-prefixed key wasn't found)
    key = _normalize_code(paper_code)
    return index.get(key)
