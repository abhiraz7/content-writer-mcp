#!/usr/bin/env python3
"""
clean_notes.py - strip ads and mechanical AI-writing "signs" from notes, in one pass.

Works on .html / .htm / .md / .txt files, or directly on live WordPress notes.
Local output never overwrites the input unless --in-place is given.

Removes / fixes:
  - ads written into the note: <ins class="adsbygoogle"> units, their wrapper
    boxes, adsbygoogle <script> tags and "Advertisement / Sponsored / विज्ञापन" labels
  - leaked instructions: the "FINAL CHECKS" validation table, and excerpts such
    as "includes the focus keyword once."
  - literal markdown bold (**x**) left in HTML
  - emoji (checkmarks and arrows stay; the green/red tick emoji become plain ticks)
  - citation tokens like [reference:12] or [source 4] (numbered footnotes stay)
  - em dashes (en dashes stay: minus signs and ranges): 1 per clause -> ": ", 2+ -> ", ",
    between digits -> "-" (disable with --keep-dashes)
  - stray tokens: a bare "html" line at the top, literal "**H1**", code fences
  - invisible characters (Hindi joiners are kept), double spaces, space before punctuation
  - elements left empty by the removals above
  - optional: --unbold removes decorative bold, keeping headings and table headers
<style>, <script>, <pre>, <code> and <textarea> contents are never edited.

Usage, local files:
  python clean_notes.py notes.html                  # writes notes.clean.html
  python clean_notes.py a.md b.html -o out_dir      # several files
  python clean_notes.py notes_folder -r             # whole folder, recursive
  python clean_notes.py notes.txt --in-place --dry-run

Usage, live WordPress notes:
  python clean_notes.py --site https://examnotespdf.in            # preview only
  python clean_notes.py --site https://examnotespdf.in --apply    # update the site
--apply needs WP_USERNAME and WP_APP_PASSWORD environment variables. Originals
and cleaned copies are saved under --work-dir before anything is written.

Usage, live notes over SSH using the deployment folder's wpcli.ps1 and
wpcli-evalfile.ps1 (no WordPress password; reads the stored content):
  python clean_notes.py --deploy ..\\path\\to\\deployment --only 713           # preview
  python clean_notes.py --deploy ..\\path\\to\\deployment --only 713 --apply
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

EXTS = {".html", ".htm", ".md", ".markdown", ".txt"}

_PICTO = (
    "\U0001F000-\U0001FAFF"   # pictographs, emoticons, cards, enclosed
    "☀-✒✕✖✙-➿"   # symbols and dingbats, minus checks/crosses
    "⬀-⯿"           # stars and heavy arrows
)
# joiners and variation selectors are only removed when they trail an emoji:
# on their own they change how Devanagari conjuncts render
EMOJI_RE = re.compile("(?:[" + _PICTO + "][️‍⃣]*)+|[️⃣]")
ZERO_WIDTH_RE = re.compile("[​⁠﻿­]")
CITATION_RE = re.compile(r"\s*\[(?:reference|citation|cite|source|ref)s?[:\s]\s*[\w\-, ]+\]", re.I)
DASH_RE = re.compile(r"\s*[\u2014\u2015]\s*")  # em dash and horizontal bar only
SENT_END = "।.!?"


def strip_emoji(t, stats):
    t = t.replace("✅", "✓").replace("❌", "✗")  # keep right/wrong meaning
    def drop(m):
        before, after = m.string[m.start() - 1:m.start()], m.string[m.end():m.end() + 1]
        glued = before and after and not (before.isspace() or after.isspace() or before == ">" or after == "<")
        return " " if glued else ""

    out, n = EMOJI_RE.subn(drop, t)
    stats["emoji"] += n
    return out


def strip_citations(t, stats):
    out, n = CITATION_RE.subn("", t)
    stats["citations"] += n
    return out


def strip_stray(t, stats):
    s = t
    # whole document wrapped in a code fence
    m = re.match(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n```\s*$", s, re.S)
    if m:
        s = m.group(1)
        stats["stray"] += 1
    s, n = re.subn(r"\A\s*html\s*\n", "", s, flags=re.I)
    stats["stray"] += n
    s, n = re.subn(r"\*\*H1\*\*\s*", "", s)
    stats["stray"] += n
    return s


INLINE_CLOSE_RE = re.compile(r"</(?:strong|b|em|i|a|span|u|mark)\s*>$", re.I)
INLINE_OPEN_RE = re.compile(r"^<(?:strong|b|em|i|a|span|u|mark)\b", re.I)


def normalize_dashes(t, stats):
    """Clause-wise: tag boundaries and sentence punctuation end a clause.
    One dash in a clause -> ': ' ; two or more -> ', '. Never removes
    punctuation that was already there."""
    t = re.sub(r"&(?:mdash|#8212|#x2014);", "—", t, flags=re.I)
    t, k = re.subn(r"(?<=\d)[\u2014\u2015](?=[₹$]?\d)", "-", t)
    stats["dashes"] += k
    # an element holding only a dash is an "empty value" marker
    t, k = re.subn(r"(<(?:td|th|span|p)\b[^>]*>)\s*[—–―]\s*(?=</)", r"\1-", t)
    stats["dashes"] += k

    def attr(m):
        value, n = DASH_RE.subn(": ", m.group(3))
        stats["dashes"] += n
        return m.group(1) + m.group(2) + value + m.group(2)

    t = re.sub(r"""(\s(?:alt|title|aria-label)=)(["'])(.*?)\2""", attr, t, flags=re.S)

    parts = re.split(r"(<[^>]+>|[" + SENT_END + r"]+|\n)", t)
    out = []
    buf = []

    def flush(nxt):
        clause = "".join(buf)
        buf.clear()
        if not clause:
            return
        prev = out[-1] if out else ""
        # dash right after "<strong>Term</strong>" separates term and meaning
        m = re.match(r"^\s*[\u2014\u2015]\s*", clause)
        if m:
            rest = clause[m.end():]
            sep = ""
            if INLINE_CLOSE_RE.search(prev):
                # a second dash makes it a parenthetical pair: commas, not colons
                pair = DASH_RE.search(rest)
                sep = ", " if pair else ": "
                if pair:
                    rest, extra = DASH_RE.subn(", ", rest)
                    stats["dashes"] += extra
            # "<strong>Answer —</strong>" / "</strong> —<em>" keep their separator
            clause = sep + rest
            stats["dashes"] += 1
        m = re.search(r"\s*[\u2014\u2015]\s*$", clause)
        if m:
            if INLINE_CLOSE_RE.match(nxt):      # "<strong>Answer —</strong>"
                sep = ":"
            else:
                sep = ": " if INLINE_OPEN_RE.match(nxt) else ""
            clause = clause[:m.start()] + sep
            stats["dashes"] += 1
        n = len(DASH_RE.findall(clause))
        if n:
            clause = DASH_RE.sub(": " if n == 1 else ", ", clause)
            stats["dashes"] += n
        out.append(clause)

    for p in parts:
        if p == "":
            continue
        if p == "\n" or p.startswith("<") or all(c in SENT_END for c in p):
            flush(p)
            out.append(p)
        else:
            buf.append(p)
    flush("")
    return "".join(out)


AD_WORDS_RE = re.compile(r"advertisements?|sponsored|विज्ञापन|प्रायोजित", re.I)
AD_SCRIPT_RE = re.compile(r"<script\b(?:(?!</script>).)*?adsbygoogle(?:(?!</script>).)*?</script>\s*", re.I | re.S)
AD_INS_RE = re.compile(r"<ins\b[^>]*adsbygoogle[^>]*>.*?</ins>\s*", re.I | re.S)
BLOCK_TAG_RE = re.compile(r"<(/?)(div|p|section|aside|figure)\b[^>]*>", re.I)


def block_spans(t):
    """(start, end) of every matched block element."""
    stack, spans = [], []
    for m in BLOCK_TAG_RE.finditer(t):
        name = m.group(2).lower()
        if not m.group(1):
            stack.append((name, m.start()))
            continue
        for i in range(len(stack) - 1, -1, -1):
            if stack[i][0] == name:
                spans.append((stack[i][1], m.end()))
                del stack[i:]
                break
    return spans


def is_ad_block(html):
    """True only when the block holds nothing but advertising."""
    signal = ("adsbygoogle" in html or AD_WORDS_RE.search(html)
              or re.search(r'class="[^"]*\bad-(?:wrap|slot|box|label|container)', html))
    if not signal or re.search(r"<(?:img|iframe|video|input|button|table|h[1-6]|a)\b", html, re.I):
        return False
    text = re.sub(r"<(script|style|ins)\b.*?</\1>|<!--.*?-->|<[^>]+>", " ", html, flags=re.S | re.I)
    text = re.sub(r"&[a-z#0-9]+;", " ", AD_WORDS_RE.sub(" ", text), flags=re.I)
    return not re.search(r"[A-Za-z0-9ऀ-ॣ०-ॿ]", text)


AD_PLACEHOLDER_RE = re.compile(r"\bAd Slot \d|\[Sponsored content|\(Sponsored Content\)|Paste your Google AdSense", re.I)


def strip_ad_placeholders(t, stats):
    """Boxes holding unfilled ad text, e.g. "Ad Slot 2" or "(Sponsored Content)"."""
    pos = 0
    while True:
        m = AD_PLACEHOLDER_RE.search(t, pos)
        if not m:
            return t
        small = [(a, b) for a, b in block_spans(t)
                 if a <= m.start() and b >= m.end()
                 and not re.search(r"<(?:h[1-3]|table|img)\b", t[a:b], re.I)
                 and len(re.sub(r"<!--.*?-->|<[^>]+>|\s+", "", t[a:b], flags=re.S)) <= 250]
        if not small:
            pos = m.end()
            continue
        a, b = min(small, key=lambda x: x[0])
        t = t[:a] + t[b:]
        stats["ads"] += 1
        pos = a


def strip_ads(t, stats):
    t = strip_ad_placeholders(t, stats)
    last_end = -1
    cut = []
    for a, b in sorted(block_spans(t), key=lambda x: (x[0], -x[1])):
        if a >= last_end and is_ad_block(t[a:b]):
            cut.append((a, b))
            last_end = b
    for a, b in reversed(cut):
        t = t[:a] + t[b:]
    stats["ads"] += len(cut)
    for rx in (AD_SCRIPT_RE, AD_INS_RE):
        t, n = rx.subn("", t)
        stats["ads"] += n
    return t


LEAK_HEADING_RE = re.compile(r"<h([1-6])\b[^>]*>(?:(?!</h\1>).)*?FINAL CHECKS(?:(?!</h\1>).)*?</h\1>", re.I | re.S)
LEAK_EXCERPT_RE = re.compile(r"(?:contains?|includes?|begins? with|starts? with)\s+the\s+focus\s+keyword", re.I)


def strip_leaks(t, stats):
    """Remove the prompt's own validation table when it was published."""
    while True:
        h = LEAK_HEADING_RE.search(t)
        if not h:
            return t
        around = [s for s in block_spans(t) if s[0] <= h.start() and s[1] >= h.end()]
        a, b = max(around, key=lambda s: s[0]) if around else (h.start(), h.end())
        # only drop the whole card when the heading opens it
        if len(re.sub(r"<[^>]+>|\s", "", t[a:h.start()])) > 20:
            a, b = h.start(), h.end()
            table = re.match(r"\s*<table\b.*?</table>", t[b:], re.S | re.I)
            if table:
                b += table.end()
        t = t[:a] + t[b:]
        stats["leaks"] += 1


def unbold(t, is_html, stats):
    if is_html:
        # keep bold inside headings / th
        protected = []

        def hold(m):
            protected.append(m.group(0))
            return f"\x00{len(protected)-1}\x00"
        t = re.sub(r"<(h[1-6]|th)\b.*?</\1>", hold, t, flags=re.S | re.I)
        t, n = re.subn(r"</?(?:strong|b)\b[^>]*>", "", t, flags=re.I)
        stats["bold"] += n // 2
        t = re.sub(r"\x00(\d+)\x00", lambda m: protected[int(m.group(1))], t)
    else:
        lines = []
        for ln in t.split("\n"):
            if ln.lstrip().startswith("#"):
                lines.append(ln)
                continue
            ln, n = re.subn(r"\*\*([^*]+)\*\*|__([^_]+)__", lambda m: m.group(1) or m.group(2), ln)
            stats["bold"] += n
            lines.append(ln)
        t = "\n".join(lines)
    return t


def tidy(t, is_html):
    t = ZERO_WIDTH_RE.sub("", t)
    t = t.replace(" ", " ") if not is_html else t
    t = re.sub(r"(?<=\S)[ \t]{2,}", " ", t)               # collapse inner runs, keep indentation
    t = re.sub(r"(?<=\S)[ \t]+([।.,!?;:])(?=\s|<|$)", r"\1", t)  # space before punctuation
    t = re.sub(r"(<(?:h[1-6]|p|li|td|th|strong|b)\b[^>]*>)[ \t]+", r"\1", t)  # leading space in tags
    if is_html:
        t = re.sub(r"<(p|li|span|div)(\s[^>]*)?>\s*</\1>", "", t, flags=re.I)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip() + "\n"


RAW_BLOCK_RE = re.compile(r"<(style|script|pre|code|textarea)\b[^>]*>.*?</\1>", re.S | re.I)
EMPTY_EL_RE = re.compile(r"<(p|li|span|div)\b[^>]*>\s*</\1>", re.I)


def clean(text, ext, keep_dashes=False, do_unbold=False, keep_emoji=False, keep_citations=False,
          keep_ads=False):
    stats = dict(ads=0, leaks=0, emoji=0, citations=0, dashes=0, stray=0, bold=0)
    is_html = ext in {".html", ".htm"}
    t = strip_stray(text, stats)
    if is_html:
        if not keep_ads:
            t = strip_ads(t, stats)
        t = strip_leaks(t, stats)

    held = []

    def hold(m):
        held.append(m.group(0))
        return f"\x01{len(held)-1}\x01"

    if is_html:
        t = RAW_BLOCK_RE.sub(hold, t)
        t = EMPTY_EL_RE.sub(hold, t)  # elements that were empty on purpose stay
        t, n = re.subn(r"\*\*(?!\s)([^*<>\n]+?)(?<!\s)\*\*", r"\1", t)
        stats["stray"] += n
    if not keep_citations:
        t = strip_citations(t, stats)
    if not keep_emoji:
        t = strip_emoji(t, stats)
    if not keep_dashes:
        t = normalize_dashes(t, stats)
    if do_unbold:
        t = unbold(t, is_html, stats)
    t = tidy(t, is_html)
    while "\x01" in t:
        t = re.sub(r"\x01(\d+)\x01", lambda m: held[int(m.group(1))], t)
    return t, stats


def summarize(stats):
    return ", ".join(f"{k}={v}" for k, v in stats.items() if v) or "nothing to change"


# ---------------------------------------------------------------- live WordPress

def wp_request(url, auth=None, data=None):
    headers = {"User-Agent": "notes-cleaner", "Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Basic " + auth
    body = json.dumps(data).encode("utf-8") if data is not None else None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=120) as r:
                return json.load(r), r.headers
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            time.sleep(30)


# ------------------------------------------------- live notes via deployment scripts

def run_script(folder, name, *args, with_errors=False):
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path(folder) / name), *args]
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
    out = r.stdout.decode("utf-8", "replace")
    if r.returncode:
        raise RuntimeError(f"{name} failed: {(r.stderr.decode('utf-8', 'replace') or out)[:500]}")
    if with_errors:
        out += "\n[server messages] " + r.stderr.decode("utf-8", "replace")
    return out


SEO_FIELDS = ("rank_math_title", "rank_math_description")


def ssh_list(a, fields, extra=""):
    ids = f" --post__in={','.join(map(str, a.only))}" if a.only else ""
    out = run_script(a.deploy, "wpcli.ps1", "-Command",
                     f"post list --post_type={a.post_type} --post_status=publish --posts_per_page=-1{ids}{extra}"
                     f" --fields={fields} --format=json")
    # the JSON is plain ASCII with newlines escaped, so console wrapping is safe to undo
    flat = "".join(out.splitlines())
    return json.loads(flat[flat.index("["):flat.rindex("]") + 1])


def ssh_fetch(a):
    rows = ssh_list(a, "ID,post_name,post_title,post_excerpt,post_content")
    seo = {}
    for key in SEO_FIELDS:  # ask only for posts that have the field, or wp-cli rejects it
        for r in ssh_list(a, "ID," + key, f" --meta_key={key}"):
            seo.setdefault(int(r["ID"]), {})[key] = r.get(key) or ""
    return [{"id": int(r["ID"]), "slug": r["post_name"], "title": {"raw": r["post_title"]},
             "excerpt": {"raw": r["post_excerpt"]}, "content": {"raw": r["post_content"]},
             "seo": seo.get(int(r["ID"]), {})} for r in rows]


UPDATE_PHP = """<?php
if (!defined('WP_CLI')) { exit; }
$chunks = array();
%s
$d = json_decode(base64_decode(implode('', $chunks)), true);
$p = get_post($d['id']);
if (!$p || $p->post_type !== $d['type']) {
    echo 'ENPCLEAN missing';
} elseif (md5($p->post_content) !== $d['md5']) {
    echo 'ENPCLEAN note changed since it was read';
} else {
    kses_remove_filters(); // keep the note's existing markup as it is
    $r = $d['fields'] ? wp_update_post(wp_slash(array('ID' => $d['id']) + $d['fields']), true) : $d['id'];
    if (!is_wp_error($r)) {
        foreach ($d['seo'] as $key => $value) {
            if ($value === '') { delete_post_meta($d['id'], $key); }
            else { update_post_meta($d['id'], $key, wp_slash($value)); }
        }
    }
    echo is_wp_error($r) ? 'ENPCLEAN ' . $r->get_error_message() : 'ENPCLEAN ok';
}
"""


def ssh_update(a, post, changes):
    data = {"id": post["id"], "type": a.post_type,
            "md5": hashlib.md5(post["content"]["raw"].encode("utf-8")).hexdigest(),
            "fields": {"post_" + k: v for k, v in changes.items() if k != "seo"},
            "seo": changes.get("seo", {})}
    b64 = base64.b64encode(json.dumps(data).encode("utf-8")).decode()
    # one very long line makes wp eval-file do nothing, so send short ones
    php = UPDATE_PHP % "\n".join(f"$chunks[] = '{b64[i:i + 2000]}';" for i in range(0, len(b64), 2000))
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "update.php"
        local.write_text(php, encoding="ascii", newline="\n")
        out = run_script(a.deploy, "wpcli-evalfile.ps1", "-Local", str(local), with_errors=True)
    if "ENPCLEAN ok" not in out:
        raise RuntimeError("no confirmation from the server: " + out.strip()[-900:])


def clean_post(post, a, key):
    """Return (changed fields, stats) for one post. key is 'raw' or 'rendered'."""
    opts = (a.keep_dashes, a.unbold, a.keep_emoji, a.keep_citations, a.keep_ads)
    changes = {}
    new, stats = clean(post["content"][key], ".html", *opts)
    if any(stats.values()):
        changes["content"] = new
    for field in ("title", "excerpt"):
        old = (post.get(field) or {}).get(key) or ""
        if field == "excerpt" and LEAK_EXCERPT_RE.search(old):
            changes[field] = ""
            stats["leaks"] += 1
            continue
        # public (rendered) excerpts are generated from content: nothing to save
        if not old or (field == "excerpt" and key == "rendered"):
            continue
        fixed, s = clean(old, ".html", *opts)
        if s["dashes"] or s["emoji"] or s["stray"]:
            changes[field] = fixed.strip()
            for k in s:
                stats[k] += s[k]
    # SEO title/description (only fetched in --deploy mode); a leaked one is cleared
    # so the SEO plugin falls back to its default template
    for field, old in (post.get("seo") or {}).items():
        if LEAK_EXCERPT_RE.search(old):
            changes.setdefault("seo", {})[field] = ""
            stats["leaks"] += 1
        elif not a.keep_dashes and DASH_RE.search(old):
            changes.setdefault("seo", {})[field] = normalize_dashes(old, stats).strip()
    return changes, stats


def run_site(a):
    base = (a.site or "").rstrip("/") + "/wp-json/wp/v2/" + a.post_type
    auth = None
    if a.apply and not a.deploy:
        user, pw = os.environ.get("WP_USERNAME"), os.environ.get("WP_APP_PASSWORD")
        if not (user and pw):
            sys.exit("--apply needs WP_USERNAME and WP_APP_PASSWORD environment variables")
        if not base.startswith("https://"):
            sys.exit("--apply requires an https site")
        auth = base64.b64encode(f"{user}:{pw}".encode()).decode()
    # raw (editable) content needs a login; the preview uses the public rendered copy
    key = "raw" if a.apply or a.deploy else "rendered"
    query = "per_page=50&status=publish&_fields=id,slug,link,title,excerpt,content"
    if a.apply:
        query += "&context=edit"
    posts, page, pages = [], 1, 1
    if a.deploy:
        posts, pages = ssh_fetch(a), 0
    while page <= pages:
        batch, headers = wp_request(f"{base}?{query}&page={page}", auth)
        pages = int(headers.get("X-WP-TotalPages", 1))
        posts += batch
        page += 1
    if a.only:
        posts = [p for p in posts if p["id"] in a.only]

    work = Path(a.work_dir) / time.strftime("%Y%m%d-%H%M%S")
    (work / "original").mkdir(parents=True, exist_ok=True)
    (work / "cleaned").mkdir(exist_ok=True)
    totals, changed, failed = {}, 0, 0
    for post in posts:
        changes, stats = clean_post(post, a, key)
        if not changes:
            continue
        changed += 1
        for k, v in stats.items():
            totals[k] = totals.get(k, 0) + v
        name = f"{post['id']}-{post['slug'][:60]}"
        (work / "original" / f"{name}.json").write_text(json.dumps(post, ensure_ascii=False), encoding="utf-8")
        (work / "cleaned" / f"{name}.json").write_text(json.dumps(changes, ensure_ascii=False), encoding="utf-8")
        print(f"{post['id']} {post['slug'][:50]}: {summarize(stats)}")
        if a.apply:
            try:
                if a.deploy:
                    ssh_update(a, post, changes)
                else:
                    wp_request(f"{base}/{post['id']}", auth, changes)
                    time.sleep(1)
            except Exception as e:  # keep going; the original is already saved
                failed += 1
                print(f"  FAILED to update {post['id']}: {e}", file=sys.stderr)
    verb = "updated" if a.apply else "would change (preview only)"
    print(f"\n{changed - failed} of {len(posts)} notes {verb}; {failed} failed. Totals: {summarize(totals)}")
    print(f"Originals and cleaned copies: {work}")
    if failed:
        sys.exit(1)


def collect(paths, recursive):
    files = []
    for p in map(Path, paths):
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            files += [f for f in it if f.is_file() and f.suffix.lower() in EXTS
                      and ".clean." not in f.name]
        elif p.is_file():
            files.append(p)
        else:
            print(f"skip (not found): {p}", file=sys.stderr)
    return files


def main():
    ap = argparse.ArgumentParser(description="Remove ads and AI-writing signs from notes.")
    ap.add_argument("paths", nargs="*", help="files or folders")
    ap.add_argument("-r", "--recursive", action="store_true")
    ap.add_argument("-o", "--out-dir", help="write outputs here (same filename)")
    ap.add_argument("--in-place", action="store_true", help="overwrite the input (a .bak copy is kept)")
    ap.add_argument("--dry-run", action="store_true", help="report counts only, write nothing")
    ap.add_argument("--keep-dashes", action="store_true")
    ap.add_argument("--keep-emoji", action="store_true")
    ap.add_argument("--keep-citations", action="store_true")
    ap.add_argument("--keep-ads", action="store_true")
    ap.add_argument("--unbold", action="store_true", help="remove decorative bold outside headings")
    ap.add_argument("--site", help="clean live notes on this WordPress site")
    ap.add_argument("--deploy", help="folder holding wpcli.ps1 and wpcli-evalfile.ps1 (edits production)")
    ap.add_argument("--post-type", default="free_notes")
    ap.add_argument("--apply", action="store_true", help="with --site: write the changes to WordPress")
    ap.add_argument("--only", type=int, nargs="+", help="with --site: only these post IDs")
    ap.add_argument("--work-dir", default="clean_runs", help="with --site: where backups go")
    a = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")

    if a.site or a.deploy:
        return run_site(a)
    if a.apply:
        ap.error("--apply only works with --site or --deploy")
    files = collect(a.paths, a.recursive)
    if not files:
        sys.exit("no files to process")
    for f in files:
        raw = f.read_text(encoding="utf-8", errors="replace")
        out, s = clean(raw, f.suffix.lower(), a.keep_dashes, a.unbold, a.keep_emoji,
                       a.keep_citations, a.keep_ads)
        summary = summarize(s)
        if a.dry_run:
            print(f"[dry] {f}: {summary}")
            continue
        if a.in_place:
            f.with_name(f.name + ".bak").write_text(raw, encoding="utf-8")
            dest = f
        else:
            d = Path(a.out_dir) if a.out_dir else f.parent
            d.mkdir(parents=True, exist_ok=True)
            dest = d / (f.name if a.out_dir else f"{f.stem}.clean{f.suffix}")
        dest.write_text(out, encoding="utf-8", newline="\n")
        print(f"{f} -> {dest}: {summary}")


if __name__ == "__main__":
    main()
