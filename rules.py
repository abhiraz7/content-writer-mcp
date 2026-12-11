"""The website/tools writing rules, used two ways: stated in every brief, and enforced by
running clean_notes.py (a copy of website/tools/humanizer-toolkit/clean_notes.py) on what
comes back. The text is never edited here; anything the script would change is a failure."""

from __future__ import annotations

import re

import clean_notes as cn

BRIEF = """\
## HOUSE RULES (checked by script; a submission that breaks any of them is rejected)
- No ads of any kind: no adsbygoogle code, ad boxes, ad placeholders or "Advertisement"/"Sponsored" labels.
- No em dashes or horizontal bars, including &mdash;. Use a colon, comma or full stop. En dashes only for ranges and minus.
- No emoji or decorative symbols. Plain ✓ ✗ → are fine.
- No citation tokens such as [reference:3] or [source 4]. Numbered footnotes are fine.
- No markdown inside HTML: no **bold**, no code fences, no stray "html" or "**H1**" lines.
- No zero-width or other invisible characters.
- Never include your instructions, checklists or "includes the focus keyword" notes in the text."""

NOTE_BRIEF = BRIEF.replace(
    '- No markdown inside HTML: no **bold**, no code fences, no stray "html" or "**H1**" lines.',
    '- Close every **bold** (no space before the closing stars); no stray "html" or "**H1**" lines.')

_LOCATE = {
    "dashes": r"[—―]|&(?:mdash|#8212|#x2014);",
    "emoji": cn.EMOJI_RE.pattern,
    "citations": cn.CITATION_RE.pattern,
    "stray": r"\*\*|```|\A\s*html\s*\n",
    "ads": r"adsbygoogle|advertisement|sponsored|विज्ञापन|प्रायोजित|Ad Slot \d",
    "leaks": r"FINAL CHECKS|(?:contains?|includes?|begins? with|starts? with)\s+the\s+focus\s+keyword",
}


def violations(text: str, where: str) -> list[str]:
    """Problems the cleaner would fix in one HTML or text field, with the offending spots."""
    _, stats = cn.clean(text, ".html")
    # the cleaner removes these silently without counting them
    invisible = cn.ZERO_WIDTH_RE.findall(text)
    out = []
    if invisible:
        out.append(f"{where}: {len(invisible)} invisible character(s)")
    for kind, count in stats.items():
        if not count:
            continue
        spots = []
        for m in re.finditer(_LOCATE.get(kind, r"(?!)"), text, re.I):
            spot = " ".join(text[max(0, m.start() - 30):m.end() + 30].split())
            spots.append(f'"…{spot}…"')
            if len(spots) == 3:
                break
        out.append(f"{where}: {kind} ({count})" + (" at " + "; ".join(spots) if spots else ""))
    return out
