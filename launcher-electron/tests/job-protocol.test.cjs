const assert = require('node:assert/strict');
const test = require('node:test');
const { parseJobReport, parseJobView } = require('../dist/job-protocol');

const view = () => ({ kind: 'rebuild', title: 'Rebuilding', step: 'lift', fraction: 0.25,
  steps: [{ id: 'tools_update', title: 'Update Build Tools', state: 'done', fraction: 1 },
    { id: 'lift', title: 'Translate the Code', state: 'running', fraction: 0.5, detail: '5 of 10 functions' },
    { id: 'swap', title: 'Swap In the New Build', state: 'waiting', fraction: 0 }],
  eta: 90, lines: ['one', 'two'], error: '' });

test('accepts a job view with steps, an ETA and a log tail', () => {
  assert.deepEqual(parseJobView(view()), view());
  assert.equal(parseJobView({ ...view(), eta: null }).eta, null);
  assert.equal(parseJobView({ ...view(), step: '', steps: [], lines: [] }).steps.length, 0);
});

test('keeps only the fields of a job view and ignores the rest of the frame', () => {
  const parsed = parseJobView({ ...view(), event: 'job_progress', sequence: 7, path: '/home/player' });
  assert.deepEqual(Object.keys(parsed).sort(), ['error', 'eta', 'fraction', 'kind', 'lines', 'step', 'steps', 'title']);
});

test('rejects steps, lines and strings beyond their bounds', () => {
  const step = (id, extra = {}) => ({ id, title: 'T', state: 'waiting', fraction: 0, ...extra });
  const bad = [
    null, [], { ...view(), steps: Array.from({ length: 25 }, (_, n) => step('s' + 'a'.repeat(n % 3))) },
    { ...view(), lines: Array.from({ length: 7 }, () => 'x') },
    { ...view(), lines: ['x'.repeat(201)] }, { ...view(), error: 'x'.repeat(201) }, { ...view(), title: 'x'.repeat(81) },
    { ...view(), lines: ['a\nb'] }, { ...view(), lines: ['a\u001b[31m'] }, { ...view(), title: 'a b' },
    { ...view(), steps: [step('Bad Id')] }, { ...view(), steps: [step('ok', { state: 'paused' })] },
    { ...view(), steps: [step('ok', { fraction: 1.5 })] }, { ...view(), steps: [step('ok', { detail: 'x'.repeat(121) })] },
    { ...view(), fraction: Number.NaN }, { ...view(), fraction: -0.1 }, { ...view(), eta: 0 }, { ...view(), eta: 1.5 },
    { ...view(), eta: 10_000_000 }, { ...view(), eta: '90' }, { ...view(), kind: 'Rebuild!' }, { ...view(), step: 'x y' },
    { ...view(), steps: 'none' }, { ...view(), lines: 'none' },
  ];
  for (const value of bad) assert.throws(() => parseJobView(value), /Invalid job view/);
});

test('accepts a report text only when it is a bounded string without NUL', () => {
  assert.equal(parseJobReport({ text: 'NX2Saria 1.0 (release), linux\nJob: rebuild' }), 'NX2Saria 1.0 (release), linux\nJob: rebuild');
  for (const value of [null, {}, { text: '' }, { text: 7 }, { text: 'a\0b' }, { text: 'x'.repeat(32_001) }, []]) {
    assert.throws(() => parseJobReport(value), /Invalid job report/);
  }
});
