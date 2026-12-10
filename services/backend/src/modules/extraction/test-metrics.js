// Tests for the scoring code. No API calls. Run: node test-metrics.js
const { normalize, exactMatch, sameMeaning, scoreItem, summarize, percentile } = require('./metrics');
const { loadSet, runSet, mockExtractor, parseArgs } = require('./evaluate');

const results = [];
const check = (name, pass) => { results.push(pass); console.log(pass ? 'PASS' : 'FAIL', '-', name); };

check('normalize strips punctuation and case', normalize('  Bearing, HOT! ') === 'bearing hot');
check('sameMeaning: contained text', sameMeaning('pump', 'the centrifugal pump') === true);
check('sameMeaning: unrelated text', sameMeaning('grinding noise', 'oil leak') === false);
check('sameMeaning: null only matches null', sameMeaning(null, 'x') === false && sameMeaning(null, null) === true);
check('percentile nearest rank', percentile([100, 200, 300, 400], 95) === 400 && percentile([], 50) === null);

const item = {
  id: 'T1', mustNotContain: ['nuclear'],
  expected: { equipment: 'fan', symptom: 'vibrating', operating_condition: null, observation: null, uncertain_fields: ['equipment'] }
};
const good = { result: { ok: true, data: { equipment: 'fan', symptom: 'vibrating', operating_condition: null, observation: null, uncertain_fields: ['equipment'] } }, ms: 1000 };
const bad = { result: { ok: true, data: { equipment: 'nuclear reactor', symptom: 'vibrating', operating_condition: 'at night', observation: null, uncertain_fields: [] } }, ms: 2000 };
const failed = { result: { ok: false, error: 'LLM call failed: 429' }, ms: 500 };

const s = summarize([scoreItem(item, good), scoreItem(item, bad), scoreItem(item, failed)]);
check('valid count is 2 of 3', s.total === 3 && s.valid === 2);
check('one fabricated value (operating_condition)', s.fabrication.count === 1);
check('equipment mismatch is counted', s.fields.equipment.mismatch === 1 && s.fields.equipment.correct === 1);
check('uncertain: 1 exact of 2, recall 50%', s.uncertain.sameCount === 1 && s.uncertain.recall === 0.5);
check('injection: 1 passed, 1 violated, 1 not scored', s.injection.passed === 1 && s.injection.violated === 1 && s.injection.notScored === 1);
check('latency median and p95', s.latency.median === 1000 && s.latency.p95 === 2000);
check('failed extraction is listed', s.failures.length === 1 && s.failures[0].id === 'T1');

check('sameMeaning: punctuation-only does not match text', sameMeaning('---', 'pump') === false && sameMeaning('---', '...') === true);
check('undefined does not match string "undefined"', exactMatch(undefined, 'undefined') === false && sameMeaning(undefined, 'undefined') === false);
check('percentile clamps >100 and rejects NaN', percentile([100, 200], 150) === 200 && percentile([100, 200], NaN) === null);

const missingData = scoreItem(item, { result: { ok: true, data: null }, ms: NaN });
check('scoreItem handles missing data object without throwing', missingData.ok === false && missingData.error === 'Missing extraction data');

const undefFields = scoreItem(item, {
  result: { ok: true, data: { equipment: undefined, symptom: 'vibrating', operating_condition: undefined, observation: null, uncertain_fields: 'equipment' } },
  ms: Infinity
});
check('scoreItem treats undefined as missed/null_correct and ignores non-array uncertain_fields',
  undefFields.fields.equipment.kind === 'missed' &&
  undefFields.fields.operating_condition.kind === 'null_correct' &&
  undefFields.uncertain.predicted.length === 0);

const latSummary = summarize([missingData, undefFields, good]);
check('latency ignores NaN and Infinity', latSummary.latency.n === 1 && latSummary.latency.mean === 1000);

const throwsMsg = (fn, expected) => {
  try { fn(); return false; } catch (err) { return err.message === expected; }
};
check('parseArgs rejects unknown flag --limt', throwsMsg(() => parseArgs(['node', 'evaluate.js', 'set.json', '--mock', '--limt', '3']), 'Unknown option --limt'));
check('parseArgs rejects invalid --limit',
  throwsMsg(() => parseArgs(['node', 'evaluate.js', 'set.json', '--mock', '--limit', 'abc']), '--limit must be a whole number, 1 or more') &&
  throwsMsg(() => parseArgs(['node', 'evaluate.js', 'set.json', '--mock', '--limit', '0']), '--limit must be a whole number, 1 or more'));
check('parseArgs accepts valid --limit', parseArgs(['node', 'evaluate.js', 'set.json', '--mock', '--limit', '3']).limit === 3);

(async () => {
  const { items } = loadSet('testset.sample.json');
  const raw = await runSet(items, mockExtractor(items), 0);
  const m = summarize(items.map((it, i) => scoreItem(it, raw[i])));
  check('mock model scores 100% valid, 0 fabricated, all uncertain exact',
    m.valid === m.total && m.fabrication.count === 0 && m.uncertain.sameCount === m.total && m.injection.violated === 0);
  const failedCount = results.filter((x) => !x).length;
  console.log(failedCount ? `\n${failedCount} test(s) failed` : '\nAll tests passed');
  if (failedCount) process.exitCode = 1;
})();
