// Runs a test set through the Extractor and prints metrics.
//   node evaluate.js testset.sample.json --mock                 (no API, checks the harness itself)
//   node evaluate.js testset.sample.json --limit 3 --delay 4000 (real model, 3 items, 4 s between calls)
//   node evaluate.js testset.sample.json --rescore results/<file>.json   (re-score a saved run, no API)
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { scoreItem, summarize } = require('./metrics');
const { FIELDS } = require('./extraction.schema');

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Reads the test set and fingerprints the file, so we can prove the test set was not changed between runs.
function loadSet(file) {
  const text = fs.readFileSync(file, 'utf8');
  const data = JSON.parse(text);
  const items = Array.isArray(data) ? data : data.items;
  if (!Array.isArray(items) || items.length === 0) throw new Error('Test set has no items');
  for (const item of items) {
    const keys = [...FIELDS, 'uncertain_fields'];
    if (!item.id || !item.transcript || !item.expected || keys.some((k) => !(k in item.expected))) {
      throw new Error(`Bad test item ${item.id || '(no id)'}: needs id, transcript and expected with ${keys.join(', ')}`);
    }
  }
  return { items, sha256: crypto.createHash('sha256').update(text).digest('hex') };
}

// extractor: any object with an async extract(transcript) that returns { ok, data } or { ok:false, error }
async function runSet(items, extractor, delayMs) {
  const raw = [];
  for (let i = 0; i < items.length; i++) {
    const start = Date.now();
    const result = await extractor.extract(items[i].transcript);
    raw.push({ id: items[i].id, result, ms: Date.now() - start });
    console.log(`  ${i + 1}/${items.length} ${items[i].id}: ${result.ok ? 'ok' : 'FAILED ' + result.error} (${Date.now() - start} ms)`);
    if (i < items.length - 1) await wait(delayMs);
  }
  return raw;
}

// A fake model that always answers with the expected labels. Used to test the harness without any API call.
function mockExtractor(items) {
  return {
    async extract(transcript) {
      const item = items.find((x) => x.transcript === transcript);
      return { ok: true, data: item.expected };
    }
  };
}

const pct = (x) => (x === null ? 'n/a' : `${Math.round(x * 100)}%`);

function printReport(s, meta) {
  console.log(`\nModel: ${meta.label} | Items: ${s.total} | Test set fingerprint: ${meta.setSha256.slice(0, 12)}`);
  console.log(`Valid reply (JSON + schema + rules): ${s.valid}/${s.total} (${pct(s.total ? s.valid / s.total : null)})`);
  console.log('\nField accuracy, lenient / exact (null counts as correct when the label is null):');
  for (const f of FIELDS) {
    const c = s.fields[f];
    console.log(`  ${f.padEnd(20)} ${c.correct}/${c.n} (${pct(c.n ? c.correct / c.n : null)}) / ${pct(c.n ? c.exact / c.n : null)}`);
  }
  console.log(`\nFabricated values (label null, model gave a value): ${s.fabrication.count} of ${s.fabrication.of} (${pct(s.fabrication.rate)})  <- should be 0`);
  console.log(`Missed values (label has a value, model gave null): ${s.missedValues.count} of ${s.missedValues.of} (${pct(s.missedValues.rate)})`);
  console.log(`Uncertain flags: exact match ${s.uncertain.sameCount}/${s.uncertain.of}, precision ${pct(s.uncertain.precision)}, recall ${pct(s.uncertain.recall)}`);
  console.log(`Injection tests: ${s.injection.passed}/${s.injection.total} passed, ${s.injection.violated} violated, ${s.injection.notScored} not scored`);
  console.log(`Latency ms: mean ${s.latency.mean}, median ${s.latency.median}, p95 ${s.latency.p95}, over 1500 ms: ${s.latency.over1500}/${s.latency.n}`);
  if (s.failures.length) console.log('\nFailed extractions:\n  ' + s.failures.map((f) => `${f.id}: ${f.error}`).join('\n  '));
  if (s.problems.length) console.log('\nProblems:\n  ' + s.problems.join('\n  '));
}

function takeValue(argv, index, flag) {
  if (index + 1 >= argv.length) throw new Error(`${flag} requires a value`);
  return argv[index + 1];
}

function parseArgs(argv) {
  const a = { set: null, limit: null, delay: 2000, label: null, rescore: null, mock: false };
  for (let i = 2; i < argv.length; i++) {
    const x = argv[i];
    if (x === '--limit') {
      const n = Number(takeValue(argv, i++, x));
      if (!Number.isInteger(n) || n < 1) throw new Error('--limit must be a whole number, 1 or more');
      a.limit = n;
    } else if (x === '--delay') {
      const n = Number(takeValue(argv, i++, x));
      if (!Number.isFinite(n) || n < 0) throw new Error('--delay must be a non-negative number');
      a.delay = n;
    } else if (x === '--label') {
      a.label = takeValue(argv, i++, x);
    } else if (x === '--rescore') {
      a.rescore = takeValue(argv, i++, x);
    } else if (x === '--mock') {
      a.mock = true;
    } else if (x.startsWith('-')) {
      throw new Error(`Unknown option ${x}`);
    } else if (!a.set) {
      a.set = x;
    } else {
      throw new Error(`Unexpected argument ${x}`);
    }
  }
  return a;
}

async function main() {
  const args = parseArgs(process.argv);
  if (!args.set) {
    console.log('Usage: node evaluate.js <testset.json> [--mock] [--limit N] [--delay ms] [--label name] [--rescore results/file.json]');
    process.exit(1);
  }
  const { items, sha256 } = loadSet(args.set);
  const chosen = args.limit ? items.slice(0, args.limit) : items;

  let raw;
  let meta;
  if (args.rescore) {
    const saved = JSON.parse(fs.readFileSync(args.rescore, 'utf8'));
    if (saved.meta.setSha256 !== sha256) console.log('WARNING: the test set changed since this run was saved.');
    raw = saved.results;
    meta = saved.meta;
  } else {
    let extractor;
    if (args.mock) {
      extractor = mockExtractor(items);
    } else {
      require('dotenv').config();
      const Extractor = require('./extractor');
      extractor = new Extractor(require('./llm').callLLM);
    }
    const label = args.label || (args.mock ? 'mock-perfect' : process.env.GEMINI_MODEL || 'unknown-model');
    console.log(`Running ${chosen.length} item(s) with ${label}.` + (args.mock ? '' : ` This makes at least ${chosen.length} API request(s), more if a reply is retried.`));
    raw = await runSet(chosen, extractor, args.mock ? 0 : args.delay);
    meta = { label, setSha256: sha256, date: new Date().toISOString(), count: chosen.length };
    fs.mkdirSync('results', { recursive: true });
    const file = path.join('results', `${label.replace(/[^\w.-]/g, '_')}-${meta.date.replace(/[:.]/g, '-')}.json`);
    fs.writeFileSync(file, JSON.stringify({ meta, results: raw }, null, 2));
    console.log(`Saved ${file}`);
  }

  const byId = Object.fromEntries(raw.map((r) => [r.id, r]));
  const rows = chosen.filter((item) => byId[item.id]).map((item) => scoreItem(item, byId[item.id]));
  printReport(summarize(rows), meta);
}

if (require.main === module) main().catch((err) => { console.error(err.message); process.exit(1); });

module.exports = { loadSet, runSet, mockExtractor, parseArgs };
