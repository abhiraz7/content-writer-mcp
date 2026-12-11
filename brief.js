// Builds writing briefs with question-factory's OWN browser code, so this server and the
// notes-factory / question-factory pages never drift apart. Nothing is copied: the shared/
// scripts and the named functions inside each index.html are loaded from the checkout in QF_DIR.
// Usage: node brief.js <catalog|note|question>   (JSON arguments on stdin, JSON result on stdout)
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const QF = process.env.QF_DIR;
const read = rel => fs.readFileSync(path.join(QF, rel), 'utf8').replace(/\r\n/g, '\n');
const readJson = (rel, fallback) => { try { return JSON.parse(read(rel)); } catch (e) { return fallback; } };

/* Source text of one top-level function or const in a page. Relies on the pages' style:
   a declaration starts at column 0 and closes with "}", "};" or "];" at column 0. */
function grab(html, name) {
  const start = html.match(new RegExp(`^(?:async )?(?:function ${name}\\(|(?:const|let|var) ${name}\\b).*$`, 'm'));
  if (!start) throw new Error(`"${name}" not found - question-factory changed, update brief.js`);
  const first = start[0];
  const oneLine = first.startsWith('const') ? /;\s*(\/\/.*)?$/.test(first) : /\}\s*$/.test(first);
  if (oneLine) return first;
  const rest = html.slice(start.index);
  const end = rest.match(/^[\]}];?[ \t]*$/m);
  return rest.slice(0, end.index + end[0].length);
}

function context(shared, extra = {}) {
  const ctx = vm.createContext({ console, fetch, URL, setTimeout, ...extra });
  ctx.window = Object.assign(ctx, extra.window || {});
  for (const name of shared) vm.runInContext(read(`shared/${name}.js`), ctx, { filename: name });
  return ctx;
}

function load(ctx, html, names) {
  // "const" would stay private to the script, so declare with "var" to reach it from here
  vm.runInContext(names.map(n => grab(html, n).replace(/^(const|let) /, 'var ')).join('\n'), ctx);
}

function catalog() {
  const ctx = context(['topic-bank-sources']);
  const notes = read('notes-factory/index.html');
  const quiz = read('question-factory/index.html');
  load(ctx, notes, ['SUBJECT_LABEL_WP_ALIASES', 'MASTER_PROMPT_FILE']);
  load(ctx, quiz, ['EXAM_SLUG_EXCEPTIONS']);
  return {
    sources: ctx.TopicBankSources.TOPIC_BANK_SOURCES,
    subjectAliases: ctx.SUBJECT_LABEL_WP_ALIASES,
    examSlugExceptions: ctx.EXAM_SLUG_EXCEPTIONS,
  };
}

async function note({ topic, examType, subject }) {
  const ctx = context(['flavour-engine', 'editorial-intelligence', 'prompt-assembler', 'bm25']);
  const dir = path.join(QF, 'Automation/content-memory');
  const memory = fs.readdirSync(dir).filter(f => f.endsWith('.json')).sort().slice(-30)
    .map(f => readJson(`Automation/content-memory/${f}`, null)).filter(Boolean);
  ctx.loadRecentContentMemory = async () => memory;
  ctx.loadLearnedState = async () => readJson('generated/editorial/learned-state.json', { byExamSubject: {} });

  const html = read('notes-factory/index.html');
  load(ctx, html, ['MASTER_PROMPT_FILE', 'getTeachingLevel', 'TEACHING_LEVEL_DETAIL', 'getTeachingLevelDetail',
    'FLAVOUR_ENGINE_FALLBACK_TEXT', 'buildFlavourBlock', 'OPENING_STYLE_FALLBACK_TEXT', 'buildEditorialVarietyBlock',
    'EDITORIAL_SIGNATURE_FALLBACK_TEXT', 'buildEditorialSignatureBlock', 'excerptFor', 'buildInternalLinksBlock']);

  let m = read(ctx.MASTER_PROMPT_FILE)
    .replace(/^## AD SLOTS[\s\S]*?(?=^## )/m, '') // older prompt versions still ask for ads
    .replaceAll('{{TEACHING_LEVEL}}', ctx.getTeachingLevel(examType))
    .replace('{{TEACHING_LEVEL_DETAIL}}', () => ctx.getTeachingLevelDetail(examType));
  for (const [slot, build] of [
    ['{{FLAVOUR_ENGINE_BLOCK}}', ctx.buildFlavourBlock],
    ['{{EDITORIAL_VARIETY_BLOCK}}', ctx.buildEditorialVarietyBlock],
    ['{{EDITORIAL_SIGNATURE_BLOCK}}', ctx.buildEditorialSignatureBlock],
  ]) {
    const block = await build(topic, examType, subject);
    m = m.replace(slot, () => block);
  }
  const links = await ctx.buildInternalLinksBlock(topic, subject, examType);
  m = m.replace('{{EVIDENCE_BLOCK}}', '').replace('{{INTERNAL_LINKS_BLOCK}}', () => links);
  const levelKey = ctx.PromptAssembler.levelKeyFromLabel(ctx.getTeachingLevel(examType));
  m = ctx.PromptAssembler.assembleRuntimePrompt(m, { tool: 'notes', subject, levelKey }).prompt;
  return { prompt: m, promptFile: ctx.MASTER_PROMPT_FILE };
}

function question({ sourceKey, subjectLabel, subjectName, topic, topics, count, examTerms, mix }) {
  const ctx = context(['topic-bank-sources', 'question-types']);
  const source = ctx.TopicBankSources.TOPIC_BANK_SOURCES[sourceKey];
  const preset = (source.questionPresetMap || {})[subjectLabel];
  const fields = {
    subject: subjectName, subtopic: topic || '', count: String(count),
    language: preset === 'english' ? 'en' : preset === 'hindi' ? 'hi' : 'both',
    questionMix: mix || ctx.QuestionTypes.coverageTextForSubject(subjectName) || '',
    topicBankSubject: subjectLabel,
  };
  Object.assign(ctx, {
    document: { getElementById: id => ({ value: fields[id] || '' }) },
    quizPromptSubject: subjectName, trendDocText: '', trendDocLoadedFor: '',
    topicBankRows: topics.map(t => ({ subjectLabel, topic: t })), topicBankLoadedSource: sourceKey,
    questionExamTaxonomyReady: examTerms.length > 0, questionExamTerms: examTerms,
    questionExamTermNames: examTerms.map(t => t.name),
  });
  const html = read('question-factory/index.html');
  load(ctx, html, ['TOPIC_BANK_SOURCES', 'EXAM_SLUG_EXCEPTIONS', 'cqpSlugifyKey', 'scopedExamTypeYearTerms',
    'langRules', 'formatRules', 'buildPrompt']);
  return { prompt: ctx.buildPrompt(), language: fields.language };
}

(async () => {
  const args = JSON.parse(fs.readFileSync(0, 'utf8') || '{}');
  const out = await { catalog, note, question }[process.argv[2]](args);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { process.stderr.write(e.message); process.exit(1); });
