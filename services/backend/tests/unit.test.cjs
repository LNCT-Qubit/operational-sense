const { test } = require('node:test');
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { HttpRankingClient } = require('../src/modules/retrieval/retrieval.client.ts');
const { ReviewService } = require('../src/modules/review/review.service.ts');
const { validateSignup } = require('../src/modules/users/signup.validation.ts');
const { withTenant } = require('../src/database/tenant.ts');

const ai = new HttpRankingClient({ baseUrl: 'http://localhost', timeoutMs: 300, internalToken: randomUUID() });
const isUnavailable = error => error.status === 503 && error.code === 'RETRIEVAL_UNAVAILABLE';
test('unavailable, timeout, invalid JSON and bad AI status use the same safe envelope', async t => {
  for (const reply of [new Error('private connection details'), new DOMException('deadline', 'TimeoutError'),
    new Response('invalid'), new Response('private', { status: 500 })]) {
    t.mock.method(global, 'fetch', async () => { if (reply instanceof Error) throw reply; return reply; });
    await assert.rejects(ai.embed('noise'), e => isUnavailable(e) && !e.message.includes('private'));
    t.mock.restoreAll();
  }
});
test('embedding transport enforces a real deadline on an unresponsive service', async t => {
  const server = require('node:http').createServer(() => {});
  await new Promise((ok, fail) => server.once('error', fail).listen(0, '127.0.0.1', ok));
  t.after(() => { server.closeAllConnections(); server.close(); });
  const client = new HttpRankingClient({ baseUrl: 'http://127.0.0.1:' + server.address().port, timeoutMs: 50, internalToken: randomUUID() });
  await assert.rejects(client.embed('noise'), isUnavailable);
});
test('invalid vector, missing provenance and wrong lane membership fail closed', async t => {
  for (const payload of [null, {}, { vector: [], model: 'missing' }, { vector: Array(384).fill(0), model:'example', text_version:'v' }]) {
    t.mock.method(global, 'fetch', async () => Response.json(payload));
    await assert.rejects(ai.embed('noise'), isUnavailable);
    t.mock.restoreAll();
  }
  const candidate = { case_id: randomUUID(), case_reference: 'TEST', similarity: 0.9, model_designation: null };
  for (const strict of [[], [{case_id: randomUUID(), model_match:'SAME'}],
    [{case_id:candidate.case_id,model_match:'invalid'}]]) {
    t.mock.method(global, 'fetch', async () => Response.json({ strict, context: [] }));
    await assert.rejects(ai.rank({ query:'noise' }, [candidate], []), isUnavailable);
    t.mock.restoreAll();
  }
});
test('missing tenant and unauthorized decision fail before checkout', async () => {
  await assert.rejects(withTenant({}, '', () => {}), /organization UUID/);
  const service = new ReviewService({});
  for (const role of ['TECHNICIAN', 'RELIABILITY_ENGINEER', 'ADMIN'])
    assert.throws(() => service.decide({role}, randomUUID(), 'verify', {}), e => e.status === 403);
});
test('public signup cannot provision a supervisor', () => {
  const account = { name:'Review User', email:'review@example.test', password:randomUUID() };
  assert.throws(() => validateSignup({...account, role:'supervisor'}), e => e.status === 400);
  assert.equal(validateSignup({...account, role:'technician'}).role, 'TECHNICIAN');
});
