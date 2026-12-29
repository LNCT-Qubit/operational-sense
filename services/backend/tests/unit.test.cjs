const { test } = require('node:test');
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { HttpRetrievalClient, RetrievalUnavailableError } = require('../src/modules/search/retrieval.client.ts');
const { CaseService } = require('../src/modules/cases/case.service.ts');
const { validateSignup } = require('../src/modules/users/signup.validation.ts');
const { withTenant } = require('../src/database/tenant.ts');

const ai = new HttpRetrievalClient({ baseUrl: 'http://localhost', timeoutMs: 300, internalToken: randomUUID() });
const isUnavailable = error => error instanceof RetrievalUnavailableError;
test('unavailable, timeout, invalid JSON and bad AI status raise a retrieval error without leaking response details', async t => {
  for (const reply of [new Error('private connection details'), new DOMException('deadline', 'TimeoutError'),
    new Response('invalid'), new Response('private', { status: 500 })]) {
    t.mock.method(global, 'fetch', async () => { if (reply instanceof Error) throw reply; return reply; });
    await assert.rejects(ai.embedCase({ organizationId: randomUUID(), caseId: randomUUID() }), e => isUnavailable(e) && !e.message.includes('private'));
    t.mock.restoreAll();
  }
});
test('embedding transport enforces a real deadline on an unresponsive service', async t => {
  const server = require('node:http').createServer(() => {});
  await new Promise((ok, fail) => server.once('error', fail).listen(0, '127.0.0.1', ok));
  t.after(() => { server.closeAllConnections(); server.close(); });
  const client = new HttpRetrievalClient({ baseUrl: 'http://127.0.0.1:' + server.address().port, timeoutMs: 50, internalToken: randomUUID() });
  await assert.rejects(client.embedCase({ organizationId: randomUUID(), caseId: randomUUID() }), isUnavailable);
});
test('retrieval transport preserves strict and relaxed labels', async t => {
  const strictId = randomUUID(), relaxedId = randomUUID();
  t.mock.method(global, 'fetch', async () => Response.json({
    matches: [{ case_id: strictId, relaxed: false }, { case_id: relaxedId, relaxed: true }],
    relaxed: true,
  }));
  const result = await ai.searchSimilar({
    organization_id: randomUUID(), equipment_class_id: 'EQ-PUMP', subsystem_id: 1,
    query: 'bearing noise', top_k: 3, include_relaxed: true,
  });
  assert.deepEqual(result.matches.map(hit => [hit.case_id, hit.relaxed]), [[strictId, false], [relaxedId, true]]);
});
test('tenant context and Domain 4 reviewer roles guard case decisions', async t => {
  await assert.rejects(withTenant({}, '', () => {}), /organization UUID/);
  const decideCase = t.mock.fn(async () => null);
  const service = new CaseService({ decideCase });
  const organizationId = randomUUID(), userId = randomUUID(), caseId = randomUUID();
  const verifyInput = {
    comment: null,
    evidence: [{ kind: 'media', id: randomUUID() }],
    checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
  };
  const reasonInput = { comment: 'Evidence requires another review.', evidence: [] };
  const decisions = [
    ['verify', 'APPROVED', verifyInput],
    ['reject', 'REJECTED', reasonInput],
    ['revoke', 'REVOKED', reasonInput],
  ];

  for (const [method, decision, input] of decisions) {
    decideCase.mock.resetCalls();
    await assert.rejects(
      service[method]({ organizationId, userId, role: 'TECHNICIAN' }, caseId, input),
      { status: 403, code: 'FORBIDDEN' },
    );
    assert.equal(decideCase.mock.callCount(), 0);

    for (const role of ['SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN']) {
      await assert.rejects(
        service[method]({ organizationId, userId, role }, caseId, input),
        { status: 404, code: 'CASE_NOT_FOUND' },
      );
      assert.deepEqual(decideCase.mock.calls.at(-1).arguments, [organizationId, userId, role, caseId, decision, input]);
    }
  }
});
test('public signup accepts technician and supervisor roles only', () => {
  const account = { name: 'Review User', email: 'review@example.test', password: 'ValidPassword1' };
  assert.equal(validateSignup({ ...account, role: 'technician' }).role, 'TECHNICIAN');
  assert.equal(validateSignup({ ...account, role: ' SuPeRvIsOr ' }).role, 'SUPERVISOR');
  for (const role of ['admin', 'reliability_engineer', '', undefined]) {
    assert.throws(() => validateSignup({ ...account, role }), { status: 400, code: 'VALIDATION_ERROR' });
  }
});
