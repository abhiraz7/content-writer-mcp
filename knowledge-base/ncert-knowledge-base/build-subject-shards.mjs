// One-off/manual-trigger script: splits the combined NCERT BM25 index
// (index.json, ~17MB across every subject) into one small per-subject
// shard under by-subject-index/<Subject>.json. The combined index is too
// large to fetch into a mobile browser on every prompt build; these shards
// are what notes-factory/index.html actually fetches at runtime.
//
// Does NOT re-tokenize anything — index.json's docs already carry correct
// termFreq/docLen per doc (built once by build-index.mjs), so this just
// regroups them by subject and recomputes df/avgDocLen/docCount scoped to
// each subject's own doc subset (a doc frequency computed over the whole
// corpus would rank chapters wrong once they're searched in isolation).
//
// Re-run manually whenever index.json is rebuilt:
//   node build-subject-shards.mjs

import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const INDEX_PATH = join(__dirname, 'index.json');
const OUT_DIR = join(__dirname, 'by-subject-index');

function main() {
  const index = JSON.parse(readFileSync(INDEX_PATH, 'utf8'));
  const bySubject = new Map();
  for (const doc of index.docs) {
    const subject = doc.subject || 'Unknown';
    if (!bySubject.has(subject)) bySubject.set(subject, []);
    bySubject.get(subject).push(doc);
  }

  mkdirSync(OUT_DIR, { recursive: true });

  for (const [subject, docs] of bySubject) {
    const df = {};
    let totalLen = 0;
    for (const doc of docs) {
      for (const term of Object.keys(doc.termFreq)) df[term] = (df[term] || 0) + 1;
      totalLen += doc.docLen;
    }
    const shard = {
      docs,
      df,
      avgDocLen: docs.length ? totalLen / docs.length : 0,
      docCount: docs.length,
    };
    const outPath = join(OUT_DIR, `${subject}.json`);
    writeFileSync(outPath, JSON.stringify(shard));
    console.log(`${subject}: ${docs.length} chapter(s), ${Object.keys(df).length} unique term(s) -> ${outPath}`);
  }
}

main();
