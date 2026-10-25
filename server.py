"""Content-writer MCP server.

Exposes the "knowledge-base" notes tree (old scraped notes + RCI syllabus
frontmatter) as MCP tools so a connected chat client can:
  1. list_notes / get_notes   - pull a batch of old notes + their current syllabus
  2. (the client itself researches and drafts updated notes)
  3. propose_updates          - stage new content + show a diff against the live file
  4. apply_updates            - promote staged content to the live file (with backup)

Nothing is ever overwritten in place by propose_updates - staging + an explicit
apply step is the safety net, since these are live content files for a real site.

Run directly for local dev (stdio-free, HTTP only):
    python server.py
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

# Windows consoles default to a system ANSI codepage (e.g. cp1252), not UTF-8. This
# server's whole purpose is Hindi content, so any future print()/log of note text or a
# traceback containing it would otherwise crash the process. Force UTF-8 unconditionally.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import httpx
import markdown as md_convert
from dotenv import load_dotenv

load_dotenv()

from mcp.server.mcpserver import MCPServer  # noqa: E402  (after load_dotenv)
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402

from notes_store import NoteNotFound, NotesStore, PathEscapesRoot, parse_frontmatter  # noqa: E402
from kb_discovery import discover_kb_root  # noqa: E402
from wp_taxonomy import resolve_course_term_id, resolve_subject_term_id  # noqa: E402
from quiz_store import (  # noqa: E402
    MAX_QUIZ_BATCH_ROWS,
    QuizBatchNotFound,
    QuizStore,
    build_csv_text,
    validate_quiz_rows,
)

PROJECT_ROOT = Path(__file__).resolve().parent

_kb_root_env = os.environ.get("KB_ROOT")
if _kb_root_env and Path(_kb_root_env).is_dir():
    KB_ROOT = Path(_kb_root_env)
else:
    if _kb_root_env:
        print(f"KB_ROOT in .env does not exist ({_kb_root_env}) - auto-detecting instead.", file=sys.stderr)
    else:
        print("KB_ROOT not set in .env - auto-detecting.", file=sys.stderr)
    _discovered = discover_kb_root()
    if _discovered is None:
        print(
            "ERROR: could not auto-detect a knowledge-base folder under Desktop/OneDrive.\n"
            "Set KB_ROOT in .env to the right path.",
            file=sys.stderr,
        )
        sys.exit(1)
    KB_ROOT = _discovered
    print(f"KB_ROOT auto-detected: {KB_ROOT}", file=sys.stderr)

API_KEY = os.environ.get("MCP_API_KEY")
HOST = os.environ.get("MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("MCP_PORT", "8420"))
# Set this to a fixed public hostname (e.g. "foo.fly.dev") once the server has one, to
# re-enable host/origin pinning - see the comment on TransportSecuritySettings below.
ALLOWED_HOST = os.environ.get("MCP_ALLOWED_HOST")

# AI SEO Connector (examnotespdf.in's own WordPress plugin) - publishing target.
# Token comes from that plugin's settings page (Settings > AI SEO Connector > API Token).
AISEOC_BASE_URL = os.environ.get("AISEOC_BASE_URL", "https://examnotespdf.in/wp-json/aiseoc/v1").rstrip("/")
AISEOC_API_TOKEN = os.environ.get("AISEOC_API_TOKEN")

# Custom Quiz App plugin (examnotespdf.in) - bilingual quiz question import target.
# Two independent secrets are required by the plugin itself (see custom-quiz.php's
# rest_import_permission): WP_USERNAME/WP_APP_PASSWORD (Application Password Basic
# Auth for a manage_options account) AND QUIZ_IMPORT_SECRET (X-Quiz-Import-Secret
# header). Reuse the same values already set as GitHub Actions secrets for the
# publish-questions.yml workflow in github-notesfactory - don't generate new ones.
QUIZ_IMPORT_BASE_URL = os.environ.get("QUIZ_IMPORT_BASE_URL", "https://examnotespdf.in/wp-json/quiz/v1").rstrip("/")
QUIZ_IMPORT_SECRET = os.environ.get("QUIZ_IMPORT_SECRET")
WP_USERNAME = os.environ.get("WP_USERNAME")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD")

# Root PDFs may be read from (for extract_pdf_text) - defaults to the user's Desktop
# so "point me at a PDF anywhere on my Desktop" works without widening this to the
# whole filesystem. _safe_path (reused from notes_store) still blocks traversal
# outside this root.
PDF_ROOT = Path(os.environ.get("PDF_ROOT", str(Path.home() / "Desktop")))

if not KB_ROOT.is_dir():
    print(f"ERROR: KB_ROOT does not exist: {KB_ROOT}\nSet KB_ROOT in .env to the right path.", file=sys.stderr)
    sys.exit(1)

store = NotesStore(kb_root=KB_ROOT, project_root=PROJECT_ROOT)
quiz_store = QuizStore(project_root=PROJECT_ROOT)

mcp = MCPServer(
    name="content-writer",
    instructions=(
        "Tools for batch-updating a bilingual (English+Hindi) exam-prep notes knowledge base, and "
        "publishing notes to examnotespdf.in. Always call get_style_guide first in a new conversation, "
        "then list_reference_files to see what verified source material already exists (RPWD Act text, "
        "National Trust schemes, DSM-5-TR/ICD-11 criteria) before web-searching the same facts. "
        "Typical flow: list_notes to find candidates, get_notes (batch) to pull their old content + "
        "current syllabus, research and draft updated content yourself, propose_updates (batch) to "
        "stage it and see a diff, then apply_updates once the diffs look right. Never skip straight "
        "from drafting to apply_updates. Before deleting a superseded file or publishing anything, "
        "call check_note_quality or check_folder_quality and confirm it actually passes - this is a "
        "measured check, not a self-assessment, and it is mandatory, not optional. To put a note live "
        "on the site, call publish_to_wordpress (status='draft' by default) after it's staged or "
        "applied - review the draft in wp-admin before asking for status='publish'. For more than a "
        "few notes, use publish_batch (up to 25 per call) instead of calling publish_to_wordpress in "
        "a loop yourself. For bilingual quiz questions (a separate workflow from notes), call "
        "get_quiz_style_guide first, then list_quiz_topics, then stage_quiz_batch (validates + "
        "flags duplicates) before import_quiz_batch - never skip the staging step there either."
    ),
)

STYLE_GUIDE = """\
# Editorial Harness - ExamNotesPDF Notes Engine

Audience: Indian teacher-exam aspirants (B.Ed/D.Ed Special Education, RCI 2024 curriculum).

## 1. Editorial Autonomy
- Use full editorial judgement to create excellent, detailed, student-friendly exam-preparation notes.
- Optimise for learning value, syllabus coverage, clarity, depth, and readability.
- Freely restructure explanations, headings, examples, tables, and revision aids when doing so improves the content.
- Preserve correct existing material and improve it rather than rewriting from scratch unnecessarily.
- Depth and structure are chosen per sub-topic using the marks-based framework in Section 3 - not a single fixed word count applied uniformly to every answer.

## 2. Zero Self-Explanation
The published notes must contain the educational content directly, without explaining what the notes are doing or how they were prepared.

Never include:
- Introductions such as "These notes cover the five topics listed in Unit 1."
- Statements explaining that the content uses simple language, examples, tables, or revision points.
- Meta-commentary about supporting exam preparation, improving understanding, or helping students revise.
- References to the writing process, editorial decisions, AI, prompts, content generation, or the syllabus-mapping process. This means never breaking the fourth wall - no "as an AI...", "I don't have live browsing", "per my instructions", or any acknowledgement that writing rules/guidelines/a style guide are being followed. If a claim can't be verified, soften or date-stamp it in the prose itself; never announce the limitation.
- Generic statements about what the reader will learn when a direct subject introduction would be better.

Start with the subject itself. Every sentence must teach, clarify, connect, illustrate, or help the learner revise.

## 3. Answer Structure, Depth and Marks-Based Length
- Cover every applicable syllabus point and sub-point (map strictly to `syllabus_topics` in the frontmatter - every bullet listed there should be addressed in the body).
- Each syllabus_topics sub-point is written as one or more realistic exam Question/Answer blocks, not a single long essay. For each one, decide what marks weight the content genuinely deserves (2, 4-5, 6-8, 10, or 15 - use judgement based on how substantial the topic actually is, never a fixed default), then follow the matching structure and word-count target below:

  | Marks | Target length | Structure |
  |---|---|---|
  | 2 (very short) | 40-60 words | Direct definition/answer + one key point |
  | 4-5 (short) | 100-150 words | Brief intro + 3-5 explained points + example if useful |
  | 6-8 (medium) | 180-250 words | Intro + 4-6 points under headings + example/application |
  | 10 (long) | 300-400 words | Intro + organised body + example/application + short conclusion |
  | 15 (long) | 450-600 words | Intro + multiple dimensions + examples + limitations/implications + conclusion |

- Use a relevant educational/special-education example wherever the tier's structure calls for one ("example if useful", "example/application", etc. above) - a classroom scenario, a teacher planning a lesson, a learner with the condition being discussed, an IEP/assessment situation, a specific accommodation in practice. An example should explain the point, not decorate it - prefer one concrete, specific scenario over a vague "for example, students may need support." Do not invent named studies, statistics, or institutions for the example; a plausible generic classroom/learner scenario is fine and expected.
- These lengths replace the old 2,000-2,500-word-per-answer target - that was too long for the real reader (a B.Ed/D.Ed student revising on a phone, often quickly). Depth now means picking the right marks tier and genuinely earning that tier's word count with real content, not stretching a thin answer or compressing a substantial one.
- A sub-topic that genuinely supports more than one real exam angle (e.g. a short definitional question plus a separate longer explain/discuss question) should normally be written as two or three separate Question/Answer blocks, not one. Default to at least 2 blocks per file covering different angles (e.g. a definition/compare angle plus an explain/apply/suggest angle) unless the sub-topic is genuinely too narrow to support a second real question - a single-block file should be the exception you can justify, not the default. A sub-topic file's blocks should combine to roughly 600-900 words total; a file landing well under that most likely means it only got one block when it could have supported two.
- Before drafting each block, identify the directive word the question is really asking for and let it shape the answer, not just the length:

  | Directive | What the answer should do |
  |---|---|
  | Define | Give the precise meaning; add one clarifying sentence if needed. |
  | Describe | State the main features or stages in an organised order. |
  | Explain | Show what something means and how or why it works. |
  | Discuss | Cover the major aspects, with explanation and examples where useful. |
  | Compare | Present similarities and differences using common criteria (a table often helps). |
  | Differentiate | State clear points of difference; a table may help. |
  | Examine | Look closely at the parts, evidence, reasons or implications. |
  | Analyse | Break the topic into components and explain relationships or causes. |
  | Evaluate / Assess | Consider strengths, limitations and evidence, then give a reasoned judgement. |
  | Critically discuss | Explain the main view, consider limitations or alternatives, reach a balanced conclusion. |
  | Illustrate | Explain the idea and support it with a relevant example. |
  | Suggest / Recommend | Give feasible actions, linked to the problem or objective. |

- Include relevant definitions, classifications, characteristics, causes, mechanisms, examples, comparisons, functional effects, educational implications, and support needs wherever the marks tier genuinely has room for them.
- Never sacrifice the core teaching point to hit a word count in either direction - a thin 2-mark fact forced into 250 words is padding; a genuinely 15-mark-worthy topic compressed into 60 words is a missing-content gap, not concision.
- If the old note covers something the current syllabus_topics list does NOT include, you may keep it as supplementary material but don't let it replace covering the required topics.

### Preferred layout within an answer: points over prose (UPSC model-answer pattern)
Write each block the way a well-prepared student actually writes in the exam hall, within
the time and word limit for that marks tier - not a textbook chapter, not an encyclopedia
entry, not an AI-generated essay. A real exam answer is compressed and point-based because
the student is writing by hand against the clock: they lead each point with the keyword
they want the examiner to see, explain it in one or two sentences, and move on - they do
not open with throat-clearing, circle back, or pad a paragraph to sound complete. That
exam-hall economy is *why* the UPSC pattern below is points-over-prose, not a stylistic
choice layered on top - keep that student-writing-under-pressure mindset while drafting,
not just the visual shape of bold labels and lists.

Model every Question/Answer block on this exact pattern - it is the house style now, not just one option:

- `**Intro:**` as a bold label starting a short paragraph (1-3 sentences) - not a heading, just bold text followed by the sentence. States the definition/context directly.
- The body is organised into **bold category labels ending in a colon**, each its own line (e.g. `**Causes:**`, `**Characteristics:**`, `**Educational implications:**`) - these are bold text, not markdown headings (no `##`/`###` inside a single block; headings are reserved for separating multiple Q&A blocks in one file, per Section 9). Each category label is immediately followed by a numbered or bulleted list.
- Every point in that list leads with a **bold keyword or phrase**, a colon, then a one-to-two-sentence explanation: `1. **Keyword.** Explanation in clear language.` Add a concrete example inline in italics where useful: `*Eg: ...*` or `(*eg: ...*)`.
- Prefer numbered lists when points have a natural order or count (causes, steps, types); use bullets when they don't. Reach for a point almost always - a flowing, example-free prose paragraph should be rare, used only for the Intro/Conclusion or a genuinely connective sentence between two list blocks, not as the default way to present content.
- Use a 2-3 column table instead of a list specifically for a real side-by-side comparison (Compare/Differentiate directives), exactly like the worked examples use tables for "Freebies vs welfare measures" or "Systemic vs Procedural causes".
- Close with `**Conclusion:**` as a bold label starting one or two sentences that answer the question at a higher level - never a list, never a restatement of every point above.
- This pattern scales down cleanly to the shorter marks tiers in the table above: a 2-mark answer may be just `**Intro:**` + one bolded key point with no separate category label.
- For 10- and 15-mark blocks specifically, prefer the richer version of this pattern rather than one long flat bold-label list: break the body into **named `###` subheadings**, one per real theme or dimension of the answer (e.g. "### Team Teaching", "### Shadow Teaching" - a theme name, not a generic "Points" or "Discussion" label). Under each subheading, mix a connecting sentence or two that explains how this theme relates to the question with its own bold-keyword points where useful - prose and points together, not points in isolation with no sentence tying them to the bigger picture. Close a 10/15-mark block with a named "### Worked Example" subsection (a short, concrete classroom scenario walking through the idea end to end) before the Conclusion. This richer shape is the standard for 10/15-mark blocks - the flatter Intro-labels-list-Conclusion shape from the paragraph above is for the shorter tiers (2/4-5/6-8), not a shortcut to default to at every tier.
- Keep the Hindi-English mix (Section 4) inside this structure exactly as before - the bold labels/keywords and structural scaffolding (Intro/Causes/Conclusion-style labels) default to English per Section 4's existing rule on structural labels, while the explanatory sentences under each point follow the normal 70/30 Hindi-English mix.

## 4. Language and Readability
- Use natural Hindi-English suitable for Indian teacher-education and competitive-exam learners (Hinglish-style: key terms and technical vocabulary in English, explanation and connective text in Hindi/Devanagari, matching how a coaching teacher would explain it bilingually). Do not write pure English or pure Hindi unless a source note is already that way and has no English technical terms worth keeping.
- Target roughly 70% Hindi / 30% English by word count. English stays only for: (a) technical/domain terms with no natural Hindi equivalent in this field (reinforcement, prompting, DSM-5-TR, ICF), and (b) everyday words Indian teachers already commonly use in English in normal speech even when speaking Hindi (school, teacher, exam, class, student, report, etc. - words that would sound unnatural if forced into formal Hindi). Everything else - explanation, connectives, grammar, elaboration, examples - stays in Devanagari Hindi. This is a target to aim for, not a literal word-counted constraint - use judgement per sentence rather than mechanically counting words.
- Structural/section headings and common academic labels default to English, not translated Hindi - these are words the target reader already knows in English and forcing a Hindi translation makes them harder to read, not easier. Examples: "Quick Revision" not "त्वरित पुनरावृत्ति", "References" or "Sources" not "चयनित स्रोत", "Key Components" not "प्रमुख घटक", "Summary", "Exam Point", "Note". This applies to section/subsection headings and recurring structural labels specifically - the body prose under them still follows the normal 70/30 mix.
- Use Devanagari for Hindi explanations and retain standard English technical terminology where appropriate. Hindi MUST be written in Devanagari script - never romanize Hindi into Latin letters (no "hai", "karna", "isliye" etc spelled in Latin script).
- Structure follows the Section 3 "points over prose" pattern (Intro -> bold category labels -> numbered/bulleted points -> Conclusion) as the default, not an occasional option - this is the house style now. A comparison/differentiation answer uses a table instead of a list for that specific part; a 2-mark answer collapses to just Intro + one bolded point. Straight unbroken prose paragraphs should be rare - reserved for the Intro/Conclusion sentences and the rare genuinely connective sentence, not the main way content is presented.
- Prefer clear, direct sentences within each point's explanation, and short paragraphs for Intro/Conclusion.
- Avoid repetitive conclusions, formulaic transitions, robotic phrasing, unnecessary English jargon, and decorative formatting.
- Avoid AI-cliché filler words in the English portions: delve, tapestry, crucial/pivotal, holistic, seamless, game-changer, unlock, and similar. If one shows up while drafting, cut it or say the plain thing instead.
- Gloss technical/academic/Latinate terms at their first use in a block with a short everyday parenthetical - Hindi or plain English, whichever is more natural, e.g. "Aetiology (कारण, कैसे शुरू होता है)" or "Epidemiology (किसी condition के फैलाव को मापने का अध्ययन)". This is about memorability, not dumbing down - keep using the precise technical term throughout (students need the exact word for the exam), just anchor it once to an everyday phrase so it sticks. Everyday words a B.Ed student already uses daily (school, teacher, exam, class) don't need this - it's for words like aetiology, epidemiology, feature matching, prompt fading, generalisation, and similar field-specific or Latinate terms.
- Keep SENTENCE CONSTRUCTION plain, not just individual hard words - this applies even when every word in a sentence is individually simple. A sentence can still read like an HR consultancy report or policy brief if it strings together abstract nouns, even in Hindi. Compare:
  - Too formal/jargon-y (avoid this register): "Job fit केवल diagnosis पर निर्भर नहीं है; व्यक्ति की strengths, task demands, workplace culture और उचित accommodation का मेल भी महत्त्वपूर्ण है।"
  - Plain, daily-use register (write like this instead): "कोई job सिर्फ diagnosis देखकर तय नहीं होती। यह भी देखना पड़ता है कि व्यक्ति किस काम में अच्छा है, काम में क्या करना पड़ता है, और workplace उसकी जरूरत के हिसाब से कितना ढल सकता है।"
  - The second version says the same thing with everyday words a teacher would actually say out loud, not abstract HR-report nouns ("task demands", "accommodation का मेल") strung together. Prefer concrete, spoken-sounding phrasing over abstract-noun chains throughout - this is a sentence-level habit to apply everywhere, not just a glossing fix for individual hard words.

## 5. Factual and Academic Quality
- Verify technical claims where reliable references are available.
- MANDATORY verification before writing: any legal provision (RPWD Act sections/percentages, National Trust Act, tax sections), any diagnostic criterion (DSM-5-TR, ICD-11), any named scheme/scholarship/institute detail, and any statistic (prevalence, reservation %, funding amounts). Do not draft these from memory alone - these are exactly the claims a student could be marked wrong on if stale or slightly off. Check list_reference_files / get_reference_file FIRST (RPWD Act and National Trust Act provisions, ASD DSM-5-TR/ICD-11 criteria are already there, verbatim-safe to quote with the "As per Section X..." framing the curated files model). Only web search for facts not already covered in the reference folder.
- Distinguish established facts from examples, generalisations, and uncertain claims.
- Do not invent statistics, classifications, citations, legal provisions, or exam questions.
- Use terminology appropriate to the subject and current professional practice.
- For medical and disability-related topics, avoid implying that every individual with a diagnosis has the same characteristics or support needs.
- Explain important distinctions between conditions that students could otherwise confuse.
- Correct factual errors without discarding unrelated correct content.
- Write with the assertiveness of a genuine Bachelor's/Master's-level academic text, not a
  liability-averse FAQ page. State the established position directly and move on: "ASD is
  characterised by two domains per DSM-5-TR: ..." not "ASD characteristics can vary and
  there isn't one universal way to describe them, but some sources suggest...". Name the
  actual theory, mechanism, number, or criterion with confidence - that IS the content a
  B.Ed/M.Ed student needs for an exam answer, and omitting it in favour of a vague
  disclaimer is a factual gap, not caution.
- Ban the reflex hedge-then-qualify sentence as a DEFAULT move. A sentence structured as
  "X हो सकता है, लेकिन यह निश्चित नहीं कि..." / "...को ऐसा नहीं समझना चाहिए" / "यह सिद्ध नहीं
  करता कि..." should appear only where a claim is genuinely contested, individually
  variable, or actively debated in the field (e.g. Polyvagal Theory's evidence base,
  prevalence estimate methodology) - not as a tic appended to every paragraph regardless
  of whether the underlying claim is actually uncertain. If you notice you've written this
  hedge-qualify pattern more than once or twice in a sub-topic, that's a sign you're
  padding rather than teaching - go back and replace most of them with a direct, confident
  statement of the accepted position.
- Do not pad word count with generic process-checklists ("verify eligibility, check
  documents, confirm with official sources") dressed up as subject content. Spend the
  words on the actual academic substance - the real mechanism of a theory, the actual
  legal text, the specific classification criteria - not on meta-advice about how to go
  look things up.
- Avoid restating the same humanist/ethical disclaimer (respect dignity, avoid stereotypes,
  individual variation exists) in multiple sections of the same file. State it once, with
  real force, where it's most relevant to that specific sub-topic - repeating it as a
  closing reflex in every section dilutes it into a tic rather than a genuine position.

## 12. Natural Variation (avoid formulaic, templated-sounding prose)
- Rotate which marks tier, directive word, and structure (Section 3) you reach for across sub-topics and across Question/Answer blocks within a file. If every block in a unit ends up at the same marks tier with the same intro-points-conclusion shape, that is itself a sign of templating - vary it deliberately: some blocks are a short Define, some a Compare table, some a longer Discuss with a conclusion, matching what each topic actually warrants.
- Do not reuse the same transition word every time you introduce an example. "उदाहरण के लिए" repeated in every subsection is a dead giveaway of mechanical generation - vary it (मान लीजिए / जैसे / इसे इस तरह समझें / किसी स्थिति में / etc.), or just start the example without a stock phrase at all.
- Variation happens within the Section 3 points-over-prose pattern, not by abandoning it: vary which bold category labels you use, how many points sit under each, which points get a table instead of a list, and which get an inline example - not whether to use points at all. Let the actual content of each sub-topic decide these choices rather than reusing the same label set and point count every time.
- Vary sentence length and rhythm deliberately. A paragraph of five similarly-structured, similarly-long sentences in a row reads as generated regardless of language. Mix short, direct sentences with longer explanatory ones.
- Avoid the rhetorical-question-list crutch ("क्या वह...? क्या उसे...? क्या वह...?") as a default way to add depth - use it rarely, only when it's genuinely the clearest way to prompt a specific line of thinking, not as a structural filler.
- Do not mechanically close every unit with the same "advantages and limitations" + "निष्कर्ष" combo - only include a limitations section when the topic genuinely has meaningful ones worth discussing, and only write a conclusion when it synthesises something non-obvious (per rule 8's existing conclusion rule).
- These rules exist because formulaic structure makes content read as generated and undermines trust, not to game any particular AI-detection tool - detector scores are unreliable and not something to chase directly. Writing that is genuinely well-varied will also tend to score better, but that's a side effect, not the goal.

## 11. Pace and Self-Review (quality over speed - there is no time pressure on this work)
- Work on ONE unit at a time, start to finish, rather than drafting several units back-to-back in one rush. Depth and accuracy matter more than throughput.
- Each file is now one syllabus sub-point at the marks-based lengths in Section 3 (at most a few hundred words per Question/Answer block, a handful of blocks per file) - short enough to draft reliably in one pass. Still draft one sub-topic file at a time rather than rushing several at once: pick its marks tier(s) and directive word(s), write the block(s), self-review against Section 10, then propose_updates/apply_updates for that file before moving to the next.
- Before calling propose_updates for a unit, actually show your self-review: list each of the 8 Final Editorial Gate checks from section 10 with a one-line verdict for THIS specific unit (not generically), and fix anything that fails before proposing. This must be visible in your response, not silent.
- If a syllabus_topics bullet covers a topic you're not confident about, say so explicitly and search before writing, rather than producing plausible-sounding but unverified content.

## 6. Special-Education Relevance
Where relevant, connect the condition or concept to:
- Functional abilities and limitations
- Communication and information access
- Mobility, posture, sensory functioning, cognition, and self-care
- Classroom participation and environmental barriers
- Individualised educational support, accessibility, and assistive technology
- Assessment based on the learner's actual functioning, not diagnosis alone

Include these connections naturally; do not force irrelevant implications into every topic.

## 7. Useful Exam Preparation
- Include high-value comparisons, examples, memory aids, and revision summaries where they genuinely help.
- Make important differences easy to remember.
- Use realistic question framing where appropriate, but do not repeat a generic "प्रश्न-उत्तर" structure mechanically for every heading.
- Avoid unsupported claims about what is "frequently asked" or "guaranteed" to appear in an exam.
- Keep revision material complementary to the main explanation rather than repeating the entire article.

## 8. Strict Removal of Boilerplate
Do not include sections such as "About These Notes", "What You Will Learn", "Writing Format",
"Final Exam Approach", "How to Use These Notes", generic "Why This Topic Is Important" sections
that merely repeat the introduction, or generic conclusions that restate the whole article
without adding a meaningful insight. A conclusion is appropriate only when it synthesises the
actual subject matter.

## 9. Markdown Formatting
- Produce clean, standard Markdown. Use one clear H1 title and a logical H2/H3 hierarchy.
- Use valid Markdown lists, tables, bold text, and links where useful.
- Keep visual variety subtle and plain, not decorative - this content needs to generalise cleanly to any topic without a prescriptive visual template, not read like a themed landing page. Use a blockquote (`>`) for a definition or key-point that should stand out, and a table for a real comparison (conditions, theories, criteria), sparingly, only where it genuinely improves comprehension. Do NOT use emoji as section markers or bullet prefixes, colored/labelled callout boxes (no "🔵 Accommodation", "⚠️ Trap", "🧩 Memory line" style recurring decorated boxes), arrow-chain memory devices, or any other decorative device repeated as a running template across sections. Plain Markdown - headings, bold, lists, tables, blockquotes - is the full toolkit.
- Mobile-friendly by construction: most readers are on a phone. Keep tables to 2-3 columns max (a wide table with many columns forces horizontal scrolling and becomes unreadable on a narrow screen - if a comparison genuinely needs more columns, split it into multiple smaller tables or switch to a labelled list instead). Avoid nesting bullet lists more than one level deep. Keep paragraphs short (a few sentences, not a dense block) so they remain scannable on a small screen.
- When a file has more than one Question/Answer block (Section 3), separate them with a plain H2/H3 heading naming the question in a few words - no numbered "Question 1/Question 2" labels, decorative dividers, or boxed styling, just a normal heading like any other section.
- Do not include HTML, CSS, JavaScript, WordPress shortcodes, layout instructions, or decorative markup unless explicitly requested.
- Do not include tool instructions, internal comments, frontmatter explanations, or editorial notes in the published article.
- Ensure the rendered content has no broken headings, malformed tables, duplicate titles, or stray Markdown syntax.

## 10. Final Editorial Gate
Before calling propose_updates, silently check:
1. Does it begin directly with the subject?
2. Is there any self-explanation, process commentary, or boilerplate?
3. Is every syllabus point covered to an appropriate depth?
4. Are the explanations accurate, clear, and appropriately nuanced?
5. Are comparisons and examples useful rather than decorative?
6. Is there repetition that can be removed without losing substance?
7. Does the Markdown render cleanly?
8. Would this read like a knowledgeable educator wrote it for students?
9. Hindi naturalness: re-read every Hindi sentence - does a real teacher actually say this, or is it English translated word-for-word (a calque)? Rewrite anything that merely parses but doesn't sound natural.
10. Template-sameness: does this unit's structure/rhythm differ from the last unit you wrote, or does it read like the same skeleton with different nouns swapped in?
11. Length check against the marks tier (Section 3) - for EACH Question/Answer block, actually count or closely estimate its word count (heading to the next heading/Conclusion end) and compare it to that block's stated marks tier target (2: 40-60, 4-5: 100-150, 6-8: 180-250, 10: 300-400, 15: 450-600). If a block runs noticeably over its tier's upper bound, cut it down - remove a less-essential point, tighten explanations, or re-label it to a higher marks tier ONLY if the content genuinely earns that many marks. Do not let a block quietly run 50-150+ words over its stated tier; this has been the single most common failure in drafts so far - treat this check as mandatory, not optional, same as the others.
12. Every content block is an actual marks-based Question/Answer (Intro -> points -> Conclusion, with a marks tier in its heading) per Section 3 - no bare bulleted list standing in as its own section without being framed as an answer to a specific directive-word question.
13. File-level coverage: does this file have at least 2 Question/Answer blocks covering different angles, totaling roughly 600-900 words (Section 3)? A file with only one block and under ~500 words total is very likely under-covering a sub-topic that could support a second question - go back and add one before proposing, unless the sub-topic is genuinely too narrow (rare - be able to justify it if asked).
14. For any 10/15-mark block: does it use named `###` theme subheadings with connecting prose plus a Worked Example subsection (Section 3), rather than one flat Intro-labels-list-Conclusion block? And does every technical/Latinate term (aetiology, epidemiology, feature matching, etc.) get a short everyday gloss in parentheses at its first use (Section 4)?
15. Sentence-level jargon check (Section 4): re-read the Intro and Conclusion of each block specifically - do any sentences string together abstract nouns like an HR/policy report ("task demands", "accommodation का मेल", "stakeholder engagement") even though each individual word is simple? Rewrite those into something closer to how a teacher would actually say it out loud.

Fix all identified problems before proposing the draft. Do not print this checklist or describe the editorial process in the published notes.

**Editorial principle:** Maximum useful detail, minimum filler, zero self-explanation. The goal is excellent educational content, not content that talks about itself.

## 11. Automated Quality Gate (mandatory - a tool call, not a self-assessment)
The checklist above is editorial judgement; this section is a hard, measured gate on top of it,
because judgement alone has silently let all-English files and stub-length drafts through before.

- After apply_updates for a file (or a batch of files), call check_note_quality (single/small batch)
  or check_folder_quality (a whole folder) on exactly what you just wrote.
- Before calling delete_note on any superseded combined unit-level file: call check_folder_quality
  on that unit's folder and confirm every one of its new sub-topic files shows passed=true.
  Do NOT delete the old file if even one new file is still failing - fix that file first.
- Before calling publish_to_wordpress or publish_batch on anything: same rule, passed=true for
  every file being published, confirmed by the tool's actual output, not by your own estimate of
  the Hindi ratio or word count.
- If a file fails, read its `issues`, rewrite that specific file to actually fix them (don't just
  pad word count or sprinkle a few Hindi words in - the ratio is char-level, so genuinely write
  bilingual prose), then re-call the check before moving on.
- Report the check's actual passed/failed numbers in your summary to the user - never say a file
  or folder "passes" without having called check_note_quality/check_folder_quality on it in this
  session.

## One file per sub-topic, not one file per unit (website page-size rule)
A unit's WordPress page was coming out far too large (5 sub-topics x ~2,000-2,500 words
each = one 10,000+ word page). Going forward, each syllabus_topics sub-point (e.g. "2.1
Understanding ASD as per the ICF paradigm") gets its OWN file and its own WordPress post
- not bundled with the unit's other 4 sub-topics.

- You will often encounter an existing unit-level file (old schema, one file listing all
  5 syllabus_topics) that still needs this split applied. When you do: draft each
  sub-topic's content as its own complete file (frontmatter + body, syllabus_topics
  containing just that ONE sub-point), propose_updates + apply_updates each one under
  its own new path, and once all of that unit's sub-topics are done this way AND
  check_folder_quality on this unit's folder reports failed=0, call delete_note on the old
  combined unit-level file - it's now redundant, its content has been fully redistributed
  into the new files. See section 11 (Automated Quality Gate) - this check is mandatory,
  not optional, before the delete.
- Naming: take the unit-level file's name and insert `_T<n>` before a short slug of the
  sub-topic, e.g. `BEd_ASD_C1_U2_Characteristics_of_Autism_Spectrum_Disorders.md` (old,
  to be deleted) becomes `BEd_ASD_C1_U2_T1_ICF_Paradigm.md`,
  `BEd_ASD_C1_U2_T2_Neurodiversity_Paradigm.md`, ... `BEd_ASD_C1_U2_T5_Sensory_Perception_Theory.md`
  (5 new files), same folder.
- `title` for a sub-topic file is that one syllabus_topics line's subject matter, NOT
  the unit's overall title, and NEVER including the leading syllabus numeral (no "2.1 ",
  "3.4 ", etc. at the start - that numbering is internal bookkeeping, not something a
  website visitor should see as a page title). "2.1 Understanding ASD as per the ICF
  Paradigm" becomes title: "Understanding ASD as per the ICF Paradigm". The H1 heading
  in the body must match - also no leading numeral there.
- `specialisation`, `paper_code`, `unit_number` stay the same as the parent unit (this is
  what drives course/subject WordPress tagging - unaffected by the sub-topic split, no
  new taxonomy needed).
- `syllabus_topics` becomes a ONE-item list - just that sub-topic.
- Each sub-topic file gets its own `seo_title`/`seo_description`/`focus_keyword` and its
  own WordPress post when published - it's a fully independent note, not a fragment.
- Depth target for that one sub-topic's treatment is the marks-based framework in
  Section 3 (one or more short Question/Answer blocks, not a single long essay), as a
  complete, appropriately-sized page on its own.

## Workflow and frontmatter mechanics (MCP-specific)
- Preserve, don't discard: these are often old notes scraped from other sites. Keep the
  factual content and structure that's still correct - update/expand/fix rather than
  throwing everything away, unless the old content is wrong or the syllabus topic isn't
  covered by it at all.
- Frontmatter: keep it minimal. Only these keys are actually read by any tool or by you -
  drop everything else the old note had (course, area, paper_title, credits, hours,
  unit_title, syllabus_source, last_updated, updated_via are all decorative, nothing reads
  them - remove them if present):
  - `title`, `specialisation`, `paper_code`, `unit_number` - used by list_notes filtering.
  - `applies_to` - ONLY keep/add this for "Common" papers that apply to multiple
    specialisations (it's how list_notes matches them); drop it for a single-specialisation
    paper where it would just duplicate `specialisation`.
  - `syllabus_topics`, `syllabus_reference_file` - what you must cover / the syllabus source.
  - `status` - set to "notes available" once the body has real content (not just a
    syllabus outline).
  - `seo_title`, `seo_description`, `focus_keyword` - see below.
- Always add `seo_title`, `seo_description`, and `focus_keyword` to frontmatter when writing
  a note's content for the first time. publish_to_wordpress/publish_batch read these
  automatically (RankMath's title/meta-description/focus-keyword fields) - without them a
  published note gets RankMath's generic fallback instead of real SEO metadata.
  - seo_title: human-readable, under ~60 chars, e.g. "<unit topic> - B.Ed Notes".
  - seo_description: under ~155 chars, summarising what the note actually covers (not generic
    boilerplate like "notes for students").
  - focus_keyword: the 2-5 word phrase a student would actually search for this unit.
- The body's own H1 (`# Unit N: ...`) is auto-demoted to H2 at publish time, since the
  WordPress post title already renders as the page's H1 - keep writing exactly one H1 per
  note as before, no need to adjust this yourself.
- get_notes gives you the old note + (if syllabus_reference_file is set) the full current
  syllabus doc for that paper. Draft the complete new file content (frontmatter + body, as
  one string) yourself, then call propose_updates - it stages the file and returns a diff
  against what's currently live. Review the diff, then call apply_updates for the paths
  you're happy with. apply_updates keeps a timestamped backup of whatever it overwrites.
"""


QUIZ_STYLE_GUIDE = """\
# Quiz Question Generation - ExamNotesPDF Quiz App

This is a separate workflow from the notes engine above - it writes bilingual
(English+Hindi) multiple-choice quiz questions into the site's Quiz App plugin, not
the knowledge-base notes tree. Content can come from a free-text topic, a PDF
(extract_pdf_text), or the existing knowledge-base notes (get_notes/get_reference_file).

## Workflow
1. Call list_quiz_topics first. Reuse an existing topic name exactly (case/spacing
   matters - the plugin groups questions by exact topic string) unless the content
   genuinely doesn't fit any existing topic.
2. Draft rows as a list of dicts with these keys: topic, question_en, question_hi,
   option1_en, option1_hi, option2_en, option2_hi, option3_en, option3_hi, option4_en,
   option4_hi, correct, explanation_en, explanation_hi, exam_type_year, cognitive_level.
3. Call stage_quiz_batch(topic, rows). It validates every row and flags likely
   duplicates against both the local dedup history for this topic and other rows in
   the same batch. Fix anything flagged, then re-stage.
4. Call import_quiz_batch(staged_path). Rows always land as WordPress drafts - never
   published automatically. Review in wp-admin -> Quiz App -> Preview before
   publishing any of them live (publishing itself is a manual admin-page action, not
   exposed to this tool).

## Content rules
- EVERY field must be filled in both languages - question_en/question_hi,
  all four option pairs, explanation_en/explanation_hi. An English-only row defeats
  the point of a bilingual quiz site and will be flagged by stage_quiz_batch.
- `correct` is 1-indexed: 1=option1, 2=option2, 3=option3, 4=option4. Never 0-indexed.
- One row = one question. Do not bundle multiple questions into one row's fields.
- `exam_type_year` is a compact tag with no spaces, e.g. "CTET2019", "BPSC2022",
  "DSSSB2021" - exam name plus year, matching the exams this site actually serves
  (CTET, DSSSB, BPSC, UPTET, KVS, NVS, PGT, TGT, etc).
- `cognitive_level` classifies what kind of thinking the question actually tests -
  set it deliberately per question, don't default-fill it or leave it blank:
    1 = Recall - a direct fact, definition, or named provision ("Which section of
        the RPWD Act defines...").
    2 = Conceptual - understanding or applying a principle, not just naming it
        ("Why would a teacher use X strategy for a student with Y condition").
    3 = Case-study - a scenario the student must reason through ("A Grade 3 student
        shows behavior X; what is the most appropriate first response?").
  stage_quiz_batch flags a blank value as a warning (it silently defaults to 1
  server-side) and rejects anything other than 1/2/3 as a hard error.
- Do not invent facts, statistics, or legal provisions - same verification standard
  as the notes style guide (get_style_guide): check list_reference_files for
  verified source material (RPWD Act, DSM-5-TR/ICD-11, etc.) before trusting memory
  for anything a student could be marked wrong on.
- Avoid near-duplicate questions - don't just reword the same fact into a new
  question with a different wrong-answer set. stage_quiz_batch's duplicate check is
  advisory (text-similarity based, not semantic) - use your own judgement too when
  generating many questions on one sub-topic.
- Explanations should actually explain why the correct answer is correct, not just
  restate it.
"""


@mcp.tool()
def get_style_guide() -> str:
    """Writing/formatting/workflow rules for this knowledge base. Call this once at the
    start of a session, before drafting any note updates."""
    return STYLE_GUIDE


@mcp.tool()
def get_quiz_style_guide() -> str:
    """Writing/formatting/workflow rules for generating bilingual quiz questions for the
    Quiz App plugin (separate from the knowledge-base notes workflow above). Call this
    once before drafting any quiz questions."""
    return QUIZ_STYLE_GUIDE


@mcp.tool()
def list_notes(
    category: str = "",
    specialisation: str = "",
    status: str = "",
    paper_code: str = "",
    query: str = "",
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """List notes in the knowledge base, filtered. All filters are optional substring
    matches (case-insensitive) except paper_code (exact). Leave a filter blank to skip it.

    category: top-level folder, e.g. "Bechlor of Education", "Diploma of Education", "National Institutes"
    specialisation: e.g. "ASD", "Hearing Impairment", "Common"
    status: e.g. "pending" or "notes available"
    paper_code: exact paper code, e.g. "C1", "A1"
    query: free-text substring search across path, title, and body

    Returns up to `limit` results (default 50) starting at `offset`, each with:
    path, title, status, category, specialisation, paper_code, unit_number.
    Use `path` values from here as input to get_notes.
    """
    results = store.list_notes(
        category=category or None,
        specialisation=specialisation or None,
        status=status or None,
        paper_code=paper_code or None,
        query=query or None,
        limit=limit,
        offset=offset,
    )
    return [r.__dict__ for r in results]


@mcp.tool()
def get_notes(paths: list[str], include_syllabus: bool = True) -> list[dict]:
    """Batch-fetch full note content for a list of paths (as returned by list_notes).

    For each note, returns: path, frontmatter (dict), body, raw (full file text),
    truncated (bool, true if body was cut off at ~20k chars), and syllabus_reference
    ({path, content} of the file pointed to by frontmatter's syllabus_reference_file,
    fetched automatically when include_syllabus is true and that key is present).

    Pass several paths at once - this is the batch entry point. Keep batches to a
    sensible size (roughly 10-15 notes) since full content is returned for each.
    """
    try:
        notes = store.get_notes(paths, include_syllabus=include_syllabus)
    except (NoteNotFound, PathEscapesRoot) as exc:
        return [{"error": str(exc)}]
    return [n.__dict__ for n in notes]


@mcp.tool()
def check_note_quality(paths: list[str]) -> list[dict]:
    """Automated pre-publish quality gate - measures the file, it does not ask you to judge it.
    For each path, returns: word_count, hindi_ratio (fraction of body characters that are actual
    Devanagari - not "mentions Hindi words", the real character-level ratio), title, passed (bool),
    and issues (list[str], empty when passed).

    Checks: word count at least ~30 (below even the shortest 2-mark tier's 40-60 words - just
    catches an empty/stub file, not a genuinely short answer), hindi_ratio at least 0.15 (catches an all-English or near-English file - a
    properly bilingual 70/30 note clears this easily), title present with no leading syllabus
    numeral ("2.1 ..."), and syllabus_topics present in frontmatter.

    MANDATORY before delete_note on a superseded combined file, and before publish_to_wordpress
    or publish_batch on any note: call this (or check_folder_quality for a whole folder) and
    confirm passed=true for every file involved. If anything fails, rewrite that specific file
    and re-check it - never delete or publish a file that fails this check, and never treat your
    own self-review as a substitute for actually calling this tool."""
    out = []
    for p in paths:
        try:
            r = store.check_quality(p)
        except (NoteNotFound, PathEscapesRoot) as exc:
            out.append({"path": p, "error": str(exc)})
            continue
        out.append(r.__dict__)
    return out


@mcp.tool()
def check_folder_quality(folder: str) -> dict:
    """Run check_note_quality across every .md file under `folder` (recursive) in one call -
    use this to audit a whole module/paper before deleting its old combined files or publishing
    it, instead of calling check_note_quality file-by-file.

    Returns: folder, total, passed, failed, and `failing` (list of {path, issues} - only the
    files that failed, so you don't have to scroll a full per-file dump to find the problems).
    `failed == 0` is the condition to meet before delete_note/publish_to_wordpress/publish_batch
    on anything in this folder."""
    try:
        paths = store.list_md_under(folder)
    except (NoteNotFound, PathEscapesRoot) as exc:
        return {"error": str(exc)}
    results = [store.check_quality(p) for p in paths]
    failing = [{"path": r.path, "issues": r.issues} for r in results if not r.passed]
    return {
        "folder": folder,
        "total": len(results),
        "passed": sum(1 for r in results if r.passed),
        "failed": len(failing),
        "failing": failing,
    }


@mcp.tool()
def get_reference_file(path: str) -> str:
    """Fetch the raw content of a file by relative path - either a syllabus_reference_file
    value from the knowledge base, OR one of the curated files from list_reference_files
    (verified legal/clinical source excerpts - check that list before web-searching facts
    like RPWD Act provisions or diagnostic criteria that may already be covered there)."""
    try:
        return store.get_reference_file(path)
    except (NoteNotFound, PathEscapesRoot) as exc:
        return f"ERROR: {exc}"


@mcp.tool()
def list_reference_files() -> list[str]:
    """List the curated reference files available (verified excerpts from government Acts,
    WHO/DSM diagnostic criteria, etc.) - check this and pull anything relevant with
    get_reference_file BEFORE web-searching the same facts from scratch."""
    return store.list_reference_files()


@mcp.tool()
def propose_updates(updates: list[dict]) -> list[dict]:
    """Stage one or more updated notes for review. Does NOT touch the live files.

    updates: list of {"path": "<relative path>", "content": "<full new file text,
    including frontmatter>"}. `content` must be the complete file - frontmatter block
    (--- ... ---) plus body - not just the body.

    Returns, per update: path, staged_path, is_new, diff (unified diff against the
    current live file, or marked as new), warnings (e.g. frontmatter keys that existed
    on the live file but are missing from your new content).

    Show the diff to the user / review it yourself before calling apply_updates.
    """
    out = []
    for u in updates:
        path = u.get("path")
        content = u.get("content")
        if not path or content is None:
            out.append({"path": path, "error": "each update needs both 'path' and 'content'"})
            continue
        try:
            res = store.propose_update(path, content)
            out.append(res.__dict__)
        except PathEscapesRoot as exc:
            out.append({"path": path, "error": str(exc)})
    return out


@mcp.tool()
def list_staged_updates() -> list[dict]:
    """List notes currently staged (proposed but not yet applied), with when they were staged."""
    return store.list_staged()


@mcp.tool()
def apply_updates(paths: list[str]) -> list[dict]:
    """Promote staged updates to the live knowledge base files. Backs up whatever was
    live (if anything) to a timestamped copy first, so this is always reversible.
    Requires propose_updates to have been called for each path first."""
    out = []
    for p in paths:
        try:
            out.append(store.apply_staged(p))
        except (NoteNotFound, PathEscapesRoot) as exc:
            out.append({"path": p, "error": str(exc)})
    return out


@mcp.tool()
def discard_staged_update(path: str) -> dict:
    """Delete a staged proposal without applying it (e.g. after a bad draft)."""
    store.discard_staged(path)
    return {"discarded": path}


@mcp.tool()
def delete_note(path: str) -> dict:
    """Delete a LIVE knowledge-base file (not a staged one - use discard_staged_update
    for that). Backs up the content first (to _backups/<path>/<timestamp>.deleted.md),
    so this is reversible by hand. Use this to remove a unit-level file once you've
    split it into separate per-sub-topic files (see get_style_guide's one-file-per-
    sub-topic workflow) - the old combined file becomes redundant once its content
    has been redistributed into the new files, and should not be left behind as a
    duplicate. Never delete a file whose content hasn't been fully preserved elsewhere
    first."""
    try:
        return store.delete_note(path)
    except (NoteNotFound, PathEscapesRoot) as exc:
        return {"error": str(exc)}


class AiseocError(RuntimeError):
    """Raised for any failure talking to the AI SEO Connector plugin - config,
    network, auth, or a tool-level error reported by the plugin itself."""


# WordPress post statuses this tool will knowingly set. "future" (needs a date,
# use schedule_post on the plugin side) and "trash" are deliberately excluded -
# this tool is for publishing, not scheduling or deleting.
_PUBLISH_STATUSES = {"draft", "pending", "private", "publish"}


def _aiseoc_call(tool: str, params: dict) -> dict:
    """Call one tool on the AI SEO Connector plugin's /tool endpoint (the same
    dispatcher its own MCP server uses internally). Raises AiseocError on any
    failure - missing config, network/timeout, auth, or a tool-level error -
    with a message safe to hand back to the chat client."""
    if not AISEOC_API_TOKEN:
        raise AiseocError(
            "AISEOC_API_TOKEN is not set in .env - get it from AI SEO Connector's "
            "settings page on examnotespdf.in (Settings > AI SEO Connector > API Token), "
            "then restart this server."
        )

    try:
        resp = httpx.post(
            f"{AISEOC_BASE_URL}/tool",
            json={"tool": tool, "params": params},
            headers={"Authorization": f"Bearer {AISEOC_API_TOKEN}"},
            timeout=30.0,
        )
    except httpx.TimeoutException as exc:
        raise AiseocError(f"aiseoc request timed out calling '{tool}': {exc}") from exc
    except httpx.HTTPError as exc:
        raise AiseocError(f"could not reach examnotespdf.in for '{tool}': {exc}") from exc

    try:
        body = resp.json()
    except ValueError:
        raise AiseocError(
            f"aiseoc returned a non-JSON response (HTTP {resp.status_code}) for '{tool}': "
            f"{resp.text[:300]!r}"
        )

    if resp.status_code == 401:
        raise AiseocError("aiseoc rejected the request: invalid or expired AISEOC_API_TOKEN.")
    if resp.status_code == 429:
        raise AiseocError("aiseoc is rate-limiting this connection (too many failed auth attempts). Wait and retry.")
    if not body.get("success"):
        message = body.get("error") or body.get("message") or body
        raise AiseocError(f"aiseoc tool '{tool}' failed (HTTP {resp.status_code}): {message}")

    return body["result"]


def _publish_one(
    path: str,
    status: str = "draft",
    post_id: int = 0,
    post_type: str = "free_notes",
    seo_title: str = "",
    seo_description: str = "",
    focus_keyword: str = "",
) -> dict:
    """Core single-note publish logic, shared by publish_to_wordpress (one note) and
    publish_batch (many). See publish_to_wordpress's docstring for behaviour."""
    status = status.strip().lower()
    if status not in _PUBLISH_STATUSES:
        return {"error": f"status must be one of {sorted(_PUBLISH_STATUSES)}, got {status!r}"}

    try:
        raw, is_staged = store.get_for_publish(path)
    except (NoteNotFound, PathEscapesRoot) as exc:
        return {"error": str(exc)}

    fm, body = parse_frontmatter(raw)
    if "_parse_error" in fm:
        return {"error": f"note frontmatter did not parse cleanly, fix it before publishing: {fm['_parse_error']}"}
    if not body.strip():
        return {"error": "note body is empty - nothing to publish"}

    try:
        html = md_convert.markdown(body, extensions=["tables", "fenced_code"])
    except Exception as exc:  # markdown's extension parsing can throw on malformed input
        return {"error": f"failed to convert note body to HTML: {exc}"}

    # The note body's own H1 (e.g. "# Unit 1: ...") becomes an <h1> here, but WordPress
    # themes render the post title as the page's H1 too - demote the body's H1 to h2 so
    # there's exactly one H1 per page (duplicate H1s hurt SEO and confuse screen readers).
    # The style guide asks for exactly one H1 per note, so there should only be one to demote.
    html = re.sub(r"<h1(\s[^>]*)?>", r"<h2\1>", html, count=1)
    html = re.sub(r"</h1>", "</h2>", html, count=1)

    # seo_title/seo_description/focus_keyword: explicit call args win, then the note's own
    # frontmatter, so a batch run (which can't pass per-note SEO args) still gets per-note
    # SEO fields as long as the note itself carries them.
    seo_title = seo_title or fm.get("seo_title", "")
    seo_description = seo_description or fm.get("seo_description", "")
    focus_keyword = focus_keyword or fm.get("focus_keyword", "")

    meta = {}
    if seo_title:
        meta["rank_math_title"] = seo_title
    if seo_description:
        meta["rank_math_description"] = seo_description
    if focus_keyword:
        meta["rank_math_focus_keyword"] = focus_keyword
    if not (seo_title and seo_description and focus_keyword):
        missing = [n for n, v in (("seo_title", seo_title), ("seo_description", seo_description), ("focus_keyword", focus_keyword)) if not v]
        # not fatal - RankMath will fall back to its own defaults - but worth surfacing
        _seo_missing_note = f"no {', '.join(missing)} in frontmatter or call args - RankMath will use its own fallback"
    else:
        _seo_missing_note = None

    # Auto-generate a URL slug when the note doesn't carry one explicitly, so posts get
    # a real permalink (e.g. /free-notes/unit-2-characteristics-of-autism-spectrum-disorders/)
    # instead of WordPress's ugly default ?post_type=free_notes&p=123 fallback.
    slug = fm.get("slug")
    if not slug:
        slug_source = fm.get("title") or Path(path).stem
        slug = re.sub(r"[^\w\s-]", "", slug_source).strip().lower()
        slug = re.sub(r"[\s_]+", "-", slug)
        slug = re.sub(r"-+", "-", slug).strip("-")

    params: dict = {
        "title": fm.get("title") or Path(path).stem,
        "content": html,
        "status": status,
        "slug": slug,
        "type": post_type,
        "meta": meta,
    }
    if post_id:
        params["post_id"] = post_id

    try:
        result = _aiseoc_call("update_post" if post_id else "create_post", params)
    except AiseocError as exc:
        return {"error": str(exc)}

    out = {"path": path, "source": "staged" if is_staged else "live", **result}
    if _seo_missing_note:
        out["seo_warning"] = _seo_missing_note

    if post_type == "free_notes":
        specialisation = fm.get("specialisation", "")
        paper_code = fm.get("paper_code", "")
        term_ids: dict[str, int] = {}
        if specialisation:
            cid = resolve_course_term_id(specialisation)
            if cid:
                term_ids["course"] = cid
        if specialisation and paper_code:
            sid = resolve_subject_term_id(_aiseoc_call, specialisation, paper_code)
            if sid:
                term_ids["subject"] = sid

        result_post_id = out.get("post_id") or post_id
        warnings = []
        for taxonomy, term_id in term_ids.items():
            try:
                _aiseoc_call(
                    "assign_terms",
                    {"post_id": result_post_id, "taxonomy": taxonomy, "term_ids": [term_id], "append": False},
                )
            except AiseocError as exc:
                warnings.append(f"{taxonomy}: {exc}")
        if not term_ids:
            warnings.append(
                "no course/subject term matched this note's frontmatter "
                f"(specialisation={specialisation!r}, paper_code={paper_code!r}) - tag it manually in wp-admin."
            )
        if warnings:
            out["terms_warning"] = warnings

    return out


@mcp.tool()
def publish_to_wordpress(
    path: str,
    status: str = "draft",
    post_id: int = 0,
    post_type: str = "free_notes",
    seo_title: str = "",
    seo_description: str = "",
    focus_keyword: str = "",
) -> dict:
    """Publish a single note to examnotespdf.in via the AI SEO Connector plugin (its own
    MCP tool API, separate from this knowledge-base). Reads the staged version of the
    note if one is pending (from propose_updates), otherwise the live file - never
    touches local files itself, and never deletes or schedules anything.

    For more than a handful of notes, use publish_batch instead - it loops this same
    logic with pacing and a circuit breaker so one bad token doesn't fire 300 requests.

    path: relative note path, as used by get_notes/propose_updates.
    status: WordPress post status - "draft" (default, safest - review in wp-admin
        before it goes live), "publish", "pending", or "private". ("future"/"trash"
        are out of scope for this tool.)
    post_id: an existing WordPress post id to update instead of creating a new post.
        Leave 0 (default) to create a new post. Use a prior publish_to_wordpress
        result, or list_posts/get_post via the aiseoc connector if it's also wired up
        in this chat, to find the id for a note already on the site.
    post_type: WordPress post type, "free_notes" by default (the site's custom post
        type for exam-prep notes, shown at /free-notes/ and carrying the exam/subject/
        course taxonomies). Override only if you deliberately want a different type.
    seo_title / seo_description / focus_keyword: optional Rank Math SEO fields.

    The note's markdown body is converted to HTML before sending (WordPress does not
    render markdown in post content). Frontmatter's `title` becomes the post title;
    `slug` (if present) becomes the post slug.

    When post_type is "free_notes" and the note's frontmatter has `specialisation` and
    `paper_code`, this also tags the post with the matching `course` and `subject`
    taxonomy terms (e.g. specialisation "Multiple Disabilities (MD)" + paper_code "C1"
    -> course "B.Ed.Spl.Ed.(MD)", subject "MD C1 - Identification of Disability & ...").
    `exam` is deliberately left untagged - these are degree-syllabus notes, not
    exam-PYQ content. Term assignment failures are reported in the result under
    "terms_warning" rather than failing the whole publish, since the post itself
    was already created/updated successfully by that point.

    Returns {path, source ("staged"/"live"), post_id, url} on success, or {"error": ...}
    - this tool never raises; check for "error" in the result.
    """
    return _publish_one(
        path, status=status, post_id=post_id, post_type=post_type,
        seo_title=seo_title, seo_description=seo_description, focus_keyword=focus_keyword,
    )


# Hard cap per call - forces deliberate chunking for a 300-500 note run instead of
# one call that either succeeds silently at scale or fails messily partway through.
_MAX_PUBLISH_BATCH = 25


@mcp.tool()
def publish_batch(
    paths: list[str],
    status: str = "draft",
    post_type: str = "free_notes",
    stop_after_errors: int = 3,
    delay_seconds: float = 0.5,
) -> dict:
    """Publish several notes to examnotespdf.in in one call - the batch/loop version of
    publish_to_wordpress. Use this instead of calling publish_to_wordpress in a loop
    yourself; it paces requests and stops early if the connection is broken rather than
    firing every remaining request at a dead token.

    paths: note paths to publish, in order. Capped at 25 per call - for 300-500 notes,
        call this repeatedly in chunks (e.g. by specialisation/paper via list_notes),
        reviewing each chunk's results before moving to the next.
    status: same meaning as publish_to_wordpress, applied to every note in this batch.
        Stays "draft" by default for the same reason - review in wp-admin before any
        batch goes live.
    post_type: same meaning as publish_to_wordpress, applied to every note in this batch.
    stop_after_errors: if this many notes in a row fail, stop processing the rest of the
        batch (e.g. AISEOC_API_TOKEN broke mid-run) and report how far it got. Successes
        already made are not rolled back.
    delay_seconds: pause between notes, to avoid hammering the AI SEO Connector endpoint.

    Returns {results: [per-note result dicts, same shape as publish_to_wordpress],
    stopped_early: bool, processed: int, succeeded: int, failed: int}.
    """
    if not paths:
        return {"results": [], "stopped_early": False, "processed": 0, "succeeded": 0, "failed": 0}
    if len(paths) > _MAX_PUBLISH_BATCH:
        return {
            "error": (
                f"{len(paths)} paths given, max {_MAX_PUBLISH_BATCH} per call - "
                "split into smaller chunks and call publish_batch repeatedly."
            )
        }

    results = []
    consecutive_errors = 0
    stopped_early = False
    for i, path in enumerate(paths):
        if i > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)
        res = _publish_one(path, status=status, post_type=post_type)
        results.append(res)
        if "error" in res:
            consecutive_errors += 1
            if consecutive_errors >= stop_after_errors:
                stopped_early = True
                break
        else:
            consecutive_errors = 0

    succeeded = sum(1 for r in results if "error" not in r)
    return {
        "results": results,
        "stopped_early": stopped_early,
        "processed": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
    }


@mcp.tool()
def check_wordpress_connection() -> dict:
    """Verify the AI SEO Connector connection (AISEOC_BASE_URL + AISEOC_API_TOKEN) is
    configured and working, without publishing anything. Call this once if
    publish_to_wordpress fails, to tell a config problem from a one-off network error."""
    try:
        result = _aiseoc_call("get_site_info", {})
    except AiseocError as exc:
        return {"connected": False, "error": str(exc)}
    return {"connected": True, "site": result}


class QuizImportError(RuntimeError):
    """Raised for any failure talking to the Quiz App plugin's import endpoint -
    config, network, auth, or a rejection reported by the plugin itself."""


def _quiz_import_call(csv_text: str) -> dict:
    """POST one CSV batch to /wp-json/quiz/v1/import. Mirrors _aiseoc_call's
    error-handling shape: raises QuizImportError on any failure, never lets an
    httpx/network/JSON exception escape raw. Every tool that calls this catches
    QuizImportError and returns {"error": ...} instead of raising, so a bad
    secret or a network blip can never crash the MCP server process itself.

    HTTP 400 is treated as a non-fatal response (not raised) - the plugin
    returns it for a validation problem it already explains in the body (e.g.
    "Missing csv field"), which check_quiz_import_connection relies on to test
    auth without importing anything (an empty csv_text reaches the plugin's
    validation *after* its auth check, so a 400 here proves auth passed)."""
    if not (QUIZ_IMPORT_SECRET and WP_USERNAME and WP_APP_PASSWORD):
        raise QuizImportError(
            "QUIZ_IMPORT_SECRET / WP_USERNAME / WP_APP_PASSWORD are not fully set in .env - "
            "copy these from the github-notesfactory repo's Actions secrets (Settings > "
            "Secrets and variables > Actions), then restart this server."
        )

    try:
        resp = httpx.post(
            f"{QUIZ_IMPORT_BASE_URL}/import",
            json={"csv": csv_text},
            headers={"X-Quiz-Import-Secret": QUIZ_IMPORT_SECRET},
            auth=(WP_USERNAME, WP_APP_PASSWORD),
            timeout=60.0,
        )
    except httpx.TimeoutException as exc:
        raise QuizImportError(f"quiz import request timed out: {exc}") from exc
    except httpx.HTTPError as exc:
        raise QuizImportError(f"could not reach the quiz import endpoint: {exc}") from exc

    try:
        body = resp.json()
    except ValueError:
        raise QuizImportError(
            f"quiz import endpoint returned a non-JSON response (HTTP {resp.status_code}): "
            f"{resp.text[:300]!r}"
        )

    if resp.status_code in (401, 403):
        message = body.get("message") if isinstance(body, dict) else body
        raise QuizImportError(f"quiz import rejected the request (HTTP {resp.status_code}): {message}")
    if resp.status_code not in (200, 400, 422):
        raise QuizImportError(f"quiz import endpoint returned HTTP {resp.status_code}: {body}")

    return body if isinstance(body, dict) else {"raw": body}


@mcp.tool()
def list_quiz_topics() -> dict:
    """List every topic that already has published quiz questions on the site (public
    endpoint, no auth needed). Call this before drafting new questions and reuse an
    existing topic name exactly - the plugin groups questions by exact topic string,
    so near-duplicate topic names (e.g. "CTET Pedagogy" vs "CTET - Pedagogy") would
    silently fragment the same subject into two separate question pools."""
    try:
        resp = httpx.get(f"{QUIZ_IMPORT_BASE_URL}/topics", timeout=20.0)
        resp.raise_for_status()
        return {"topics": resp.json()}
    except (httpx.HTTPError, ValueError) as exc:
        return {"error": f"could not fetch quiz topics: {exc}"}


@mcp.tool()
def extract_pdf_text(path: str, max_pages: int = 50) -> dict:
    """Extract text from a PDF under PDF_ROOT (defaults to the user's Desktop folder -
    set PDF_ROOT in .env to change it), as source material for drafting quiz questions.

    path: relative to PDF_ROOT (e.g. "ExamNotesPDF/some-syllabus.pdf").
    max_pages: cap on how many pages to read (default 50) - for a longer PDF, call
        this again and note it only reads from the start; ask the user which pages
        matter if a specific section is needed.

    Returns {path, pages_read, total_pages, truncated, text} or {path, ..., text: "",
    warning: ...} if the PDF has no extractable text (a scanned/image-only PDF - this
    tool does not OCR), or {"error": ...} if the path doesn't exist or can't be opened.
    """
    return quiz_store.extract_pdf_text(PDF_ROOT, path, max_pages)


@mcp.tool()
def stage_quiz_batch(topic: str, rows: list[dict]) -> dict:
    """Validate and stage a batch of quiz questions for one topic. Does NOT touch
    WordPress - call import_quiz_batch with the returned staged_path once the rows
    look right.

    topic: the exact topic string these questions belong to (see list_quiz_topics).
    rows: each dict should have the keys from get_quiz_style_guide - question_en,
        question_hi, option1_en..option4_hi, correct (1-4), explanation_en,
        explanation_hi, exam_type_year, cognitive_level (1=Recall/2=Conceptual/
        3=Case-study). 'topic' is filled in automatically if omitted.
        Capped at 300 rows per call - for more, call this repeatedly per chunk.

    Returns {staged_path, row_count, validation: [{index, passed, issues, warnings}],
    duplicates: [{index, is_duplicate, reason}]} - duplicates are checked against both
    this topic's local history (auto-seeded from the site's live published questions
    on first use) and other rows in this same batch. Fix anything flagged (issues are
    hard failures WordPress would also reject; warnings/duplicates are advisory), then
    re-call this before import_quiz_batch.
    """
    if not rows:
        return {"error": "no rows given"}
    if len(rows) > MAX_QUIZ_BATCH_ROWS:
        return {"error": f"{len(rows)} rows given, max {MAX_QUIZ_BATCH_ROWS} per call - split into smaller chunks."}

    validation = [r.__dict__ for r in validate_quiz_rows(rows)]

    if not quiz_store.has_index(topic):
        quiz_store.seed_quiz_index_from_site(QUIZ_IMPORT_BASE_URL, topic)
    duplicates = [d.__dict__ for d in quiz_store.check_quiz_duplicates(topic, rows)]

    staged = quiz_store.stage_batch(topic, rows)
    return {**staged, "validation": validation, "duplicates": duplicates}


@mcp.tool()
def list_staged_quiz_batches() -> list[dict]:
    """List quiz batches currently staged (via stage_quiz_batch) but not yet imported."""
    return quiz_store.list_staged()


@mcp.tool()
def import_quiz_batch(staged_path: str) -> dict:
    """Import a staged quiz batch into WordPress as draft questions (never auto-
    published - review in wp-admin -> Quiz App -> Preview before publishing).
    Requires stage_quiz_batch to have been called first for this path.

    Returns {proceed, imported, skipped, errors} from the plugin's own importer, or
    {"error": ...} if the request couldn't be made at all (bad credentials, network
    failure, etc.) - this tool never raises.
    """
    try:
        rows = quiz_store.get_staged_rows(staged_path)
    except (QuizBatchNotFound, PathEscapesRoot) as exc:
        return {"error": str(exc)}

    csv_text = build_csv_text(rows)
    try:
        result = _quiz_import_call(csv_text)
    except QuizImportError as exc:
        return {"error": str(exc)}

    quiz_store.record_imported(rows)
    moved_to = quiz_store.move_to_imported(staged_path)
    return {**result, "moved_to": moved_to}


@mcp.tool()
def discard_staged_quiz_batch(staged_path: str) -> dict:
    """Delete a staged quiz batch without importing it (e.g. after validation/
    duplicate issues you've decided not to fix)."""
    try:
        quiz_store.discard_staged(staged_path)
    except PathEscapesRoot as exc:
        return {"error": str(exc)}
    return {"discarded": staged_path}


@mcp.tool()
def check_quiz_import_connection() -> dict:
    """Verify QUIZ_IMPORT_SECRET/WP_USERNAME/WP_APP_PASSWORD are configured and
    accepted by the Quiz App plugin, without importing anything. Sends an empty csv
    payload - the plugin's own auth check runs before it validates the payload, so a
    400 ("Missing csv field") response here proves auth succeeded; a 401/403 means
    the credentials are wrong."""
    try:
        _quiz_import_call("")
    except QuizImportError as exc:
        return {"connected": False, "error": str(exc)}
    return {"connected": True}


class ApiKeyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, api_key: str):
        super().__init__(app)
        self.api_key = api_key

    async def dispatch(self, request: Request, call_next):
        # Unauthenticated on purpose: Fly's health check and Docker HEALTHCHECK hit this
        # with no headers at all, and it reveals nothing beyond "process is up".
        if request.url.path == "/health":
            return await call_next(request)
        # ChatGPT's "Add custom MCP server" form only offers OAuth or no-auth - it can't
        # send a custom header. So accept the key as a ?key= query param too, in addition
        # to the X-Api-Key header (which other MCP clients, e.g. Claude, can still use).
        key = request.headers.get("x-api-key") or request.query_params.get("key")
        if key != self.api_key:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


async def _health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def build_app():
    # The SDK auto-enables DNS-rebinding host/origin checks whenever host is loopback
    # (127.0.0.1/localhost), restricting the Host header to localhost variants - which
    # breaks requests forwarded through ngrok under its own hostname. Local dev (no
    # MCP_ALLOWED_HOST set) keeps this disabled for that reason - ApiKeyMiddleware is the
    # real access boundary there. Once the server has a fixed public hostname (e.g. a Fly
    # deployment), set MCP_ALLOWED_HOST to it to re-enable host/origin pinning instead of
    # staying open to any Host header.
    # json_response=True: plain JSON per request instead of SSE. None of these tools need
    # server-push/streaming, and it avoids a class of SSE response-correlation flakiness.
    if ALLOWED_HOST:
        transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[ALLOWED_HOST],
            allowed_origins=[f"https://{ALLOWED_HOST}"],
        )
    else:
        transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = mcp.streamable_http_app(
        host=HOST,
        json_response=True,
        transport_security=transport_security,
    )
    app.add_route("/health", _health, methods=["GET"])
    if API_KEY:
        app.add_middleware(ApiKeyMiddleware, api_key=API_KEY)
    else:
        print("WARNING: MCP_API_KEY is not set - server is unauthenticated. Set it in .env.", file=sys.stderr)
    return app


if __name__ == "__main__":
    import uvicorn

    print(f"KB_ROOT   = {KB_ROOT}")
    print(f"Listening = http://{HOST}:{PORT}/mcp")
    print(f"Auth      = {'X-API-Key header required' if API_KEY else 'NONE (set MCP_API_KEY in .env)'}")
    print(f"Host pin  = {ALLOWED_HOST if ALLOWED_HOST else 'disabled (set MCP_ALLOWED_HOST to enable)'}")
    uvicorn.run(build_app(), host=HOST, port=PORT)
