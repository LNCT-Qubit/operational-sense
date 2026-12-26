// This suite provisions synthetic data in the fresh database created by run-postgres.sh.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const path = require('node:path');
const { spawn, execFile } = require('node:child_process');
const runFile = require('node:util').promisify(execFile);
const { once } = require('node:events');
const { createInterface } = require('node:readline');
const { mkdtempSync, promises: fs } = require('node:fs');
const { tmpdir } = require('node:os');
const { Pool } = require('pg');
const bcrypt = require('bcryptjs');
const { withTenant } = require('../src/database/tenant.ts');
const { assertAppRoleSafe } = require('../src/database/pool.ts');

test('authenticated Sprint 3 flow on isolated PostgreSQL/pgvector', {timeout: 600000}, async t => {
  const admin = new Pool({connectionString:process.env.SPRINT3_FIXTURE_DB});
  const pool = new Pool({connectionString:process.env.SPRINT3_DB, max:1});
  t.after(async () => { await Promise.all([pool.end(), admin.end()]); });
  const org = randomUUID(), other = randomUUID(), sharedToken = randomUUID();
  const aiDir = path.resolve(__dirname, '../../AI_Retrieval');
  const python = process.env.SPRINT3_PYTHON || path.resolve(__dirname, '../../ai-engine/.venv/bin/python');
  const tmp = mkdtempSync(path.join(tmpdir(),'opsense-api-'));
  const captureWav = process.env.SPRINT3_CAPTURE_WAV;
  const captureEnv = {};
  if (captureWav) {
    // Explicit opt-in for the live Sprint 2 provider. Pass only its settings to the API process.
    const settings = require('dotenv').config({path:path.resolve(__dirname,'../.env'),processEnv:{},quiet:true}).parsed || {};
    for (const key of ['GEMINI_API_KEY','GEMINI_MODEL']) {
      captureEnv[key] = process.env[key] || settings[key];
      assert.ok(captureEnv[key], key+' required for live capture');
    }
  }
  const env = {...process.env, PYTHON_DOTENV_DISABLED:'1', TRANSCRIBER_INTERNAL_TOKEN: sharedToken, OMP_NUM_THREADS:'1', OPENBLAS_NUM_THREADS:'1'};
  delete env.GEMINI_API_KEY;
  delete env.GOOGLE_API_KEY;
  delete env.SPRINT3_FIXTURE_DB;
  delete env.POSTGRES_PASSWORD;
  delete env.SPRINT3_DB;
  const ai = spawn(python, [path.join(__dirname, 'fixture-ai.py')], {env:{...env,TRANSCRIPTION_AUDIO_ROOT:tmp}, stdio:['ignore','pipe','inherit']});
  t.after(() => ai.kill());
  const [aiPort] = await Promise.race([once(createInterface({input:ai.stdout}), 'line'), once(ai,'exit').then(() => {throw Error('AI startup failed');})]);
  const socket = require('node:net').createServer().listen(0,'127.0.0.1');
  await once(socket,'listening');
  const port = socket.address().port;
  await new Promise(ok=>socket.close(ok));
  const base = 'http://127.0.0.1:' + port;
  const aiBase = 'http://127.0.0.1:' + aiPort;
  const api = spawn(process.execPath,[path.resolve(__dirname,'../dist/src/server.js')], {
    cwd: tmp, env:{...env, ...captureEnv, PORT:String(port), DATABASE_URL:process.env.SPRINT3_DB, RETRIEVAL_URL:aiBase,TRANSCRIBER_URL:aiBase,UPLOAD_DIR:tmp,
      RETRIEVAL_TIMEOUT_MS:'120000', JWT_SECRET:randomUUID()+randomUUID(), AUTO_PROCESS:'false', LOG_LEVEL:'error'},
    stdio:['ignore','ignore','inherit']});
t.after(async () => {
    if (api.exitCode === null && api.signalCode === null) {
        const exited = once(api, 'exit');
        api.kill();
        await exited;
    }

    await fs.rm(tmp, {
        recursive: true,
        force: true,
        maxRetries: 10,
        retryDelay: 500
    });
});
  let ready = false;
  for (let i=0; i<100 && api.exitCode === null; i++) {
    try { ready = (await fetch(base+'/health/ready')).ok; } catch {}
    if (ready) break;
    await new Promise(ok=>setTimeout(ok,100));
  }
  assert.ok(ready,'backend readiness');
  const request = async (route, token, body, method, extraHeaders) => {
    const response = await fetch(base+'/api/v1'+route, { method: method || (body === undefined ? 'GET':'POST'),
      headers:{'Content-Type':'application/json', ...(token ? {Authorization:'Bearer '+token}:{}), ...extraHeaders},
      ...(body === undefined ? {}:{body:JSON.stringify(body)}) });
    return {status:response.status, data:await response.json()};
  };
  const expect = async (pending, status=200) => {
    const {status:actual,data} = await pending;
    assert.equal(actual,status, actual === status ? '' : JSON.stringify(data.error || {}));
    return data;
  };
  await admin.query("INSERT INTO organization(organization_id,name) VALUES ($1,$2), ($3,$4)",[org,'Test '+org,other,'Test '+other]);
  await admin.query("INSERT INTO equipment_class(equipment_class_id,class_name) VALUES ('EQ-PUMP','Test pump'),('EQ-MOTOR','Test motor')");
  const sub = (await admin.query("INSERT INTO subsystem(subsystem_name) VALUES ('Bearing') RETURNING subsystem_id")).rows[0];
  const subsystem = Number(sub.subsystem_id);
  await admin.query("INSERT INTO class_subsystem(equipment_class_id,subsystem_id) VALUES ('EQ-PUMP',$1)",[subsystem]);
  const password = randomUUID();
  const hash = await bcrypt.hash(password,10);
  async function login(tenant,role) {
    const email = randomUUID()+'@example.test';
    await admin.query("INSERT INTO app_user(organization_id,full_name,email,role,password_hash) VALUES ($1,'Test User',$2,$3,$4)",[tenant,email,role,hash]);
    return (await expect(request('/auth/login',null,{email,password}))).access_token;
  }
  const tech=await login(org,'TECHNICIAN'), supervisor=await login(org,'SUPERVISOR'), external=await login(other,'SUPERVISOR');
  const engineer=await login(org,'RELIABILITY_ENGINEER');
  const q = {query:'bearing temperature',equipment_class_id:'EQ-PUMP',subsystem_id:subsystem};
  const search = (input=q, token=tech) => expect(request('/retrieval/search',token,input));
  const decide = (id,action,body={},token=action==='revoke'?engineer:supervisor) => request('/cases/'+id+'/'+action,token,body);
  const detail = async id => (await expect(request('/cases/'+id+'/review',supervisor))).case;
  const cite = (id,token=tech) => request('/retrieval/cases/'+id+'/citation',token);
  if (captureWav) {
    await t.test('real voice capture, transcription and extraction persist under the authenticated tenant',async()=>{
      const uploaded=await fetch(base+'/api/v1/recordings',{method:'POST',body:await fs.readFile(captureWav),
        headers:{Authorization:'Bearer '+tech,'Content-Type':'audio/wav','Idempotency-Key':randomUUID()}});
      assert.equal(uploaded.status,201);
      const {recording}=await uploaded.json();
      const route='/recordings/'+recording.id;
      const state=await expect(request(route+'/process?wait=true',tech,{}));
      assert.equal(state.recording.status,'EXTRACTED',state.recording.failure?.code);
      assert.ok(state.transcription.transcript.trim());
      const {draft}=await expect(request(route+'/draft',tech));
      assert.ok(draft.id);
      await expect(request(route+'/draft',external),404);
    });
    return;
  }
  async function capture(ref,subsystemId,token=tech) {
    return (await expect(request('/cases',token,{caseReference:ref,equipmentClassId:'EQ-PUMP',subsystemId,
      isSynthetic:true,symptomText:'bearing temperature',rootCauseConfirmation:'Observed test evidence',correctiveActionText:'restricted instruction'}),201)).case.case_id;
  }
  const index = async (id,tenant=org) => {
    if (process.env.SPRINT3_REAL_MODEL === '1') {
      // Use the actual document embedding pipeline and its provenance. Never label fixture vectors as model output.
      const db = new URL(process.env.SPRINT3_DB);
      await runFile(python,['-m','retrieval.embed_cases'],{cwd:aiDir,env:{...env,DB_HOST:db.hostname,
        DB_PORT:db.port,POSTGRES_DB:db.pathname.slice(1),OPSENSE_APP_USER:db.username,OPSENSE_APP_PASSWORD:db.password,
        OPSENSE_ORG_ID:tenant},timeout:240000});
      return;
    }
    await withTenant(pool,tenant, db=>db.query(`INSERT INTO historical_case(case_id,organization_id,equipment_class_id,
      subsystem_id,status,embedding,embedding_model,embedding_dimension,embedding_text_sha256,embedding_text_version)
      SELECT case_id,organization_id,equipment_class_id,subsystem_id,'VERIFIED',$2::vector,'analytic-fixture',384,
      'analytic-fixture','symptom-side-v2' FROM operational_case WHERE case_id=$1`,
    [id,JSON.stringify([1,...Array(383).fill(0)])]));
  };
  const verify = async id => {
    await expect(decide(id,'submit',{},tech));
    const evidenceRef = (await detail(id)).evidence[0].evidenceRef;
    await expect(decide(id,'verify',{evidenceRef,outcome:'Temperature returned to baseline.',reviewDurationSeconds:37}));
    await index(id);
  };
  if (process.env.SPRINT3_REAL_MODEL === '1') {
    await t.test('real E5 ingestion, strict and context search, signed citation and revoke', async()=>{
      const strictIds=[];
      for (const ref of ['E5-A','E5-B','E5-C','E5-D']) strictIds.push(await capture(ref,subsystem));
      const contextId=await capture('E5-CONTEXT',null);
      for (const id of [...strictIds,contextId]) {
        await expect(decide(id,'submit',{},tech));
        const evidenceRef=(await detail(id)).evidence[0].evidenceRef;
        await expect(decide(id,'verify',{evidenceRef,outcome:'Recorded comparison result'}));
      }
      await index(strictIds[0]);
      const indexed=await withTenant(pool,org,db=>db.query(`SELECT embedding_model, vector_dims(embedding) AS dimension,
        embedding_text_version FROM historical_case ORDER BY case_id`));
      assert.equal(indexed.rowCount,5);
      assert.ok(indexed.rows.every(r=>r.embedding_model==='intfloat/multilingual-e5-small' &&
        r.dimension===384 && r.embedding_text_version==='symptom-side-v2'));
      let hits=await search();
      while (strictIds.length) {
        const expected=strictIds.slice(0,3);
        assert.deepEqual(hits.strict_results.map(h=>h.case_id),expected);
        assert.deepEqual(hits.context_results.map(h=>h.case_id),expected.length===3?[]:[contextId]);
        const url=hits.strict_results[0].citation_url.slice('/api/v1'.length);
        const citation=(await expect(request(url,tech))).citation;
        assert.equal(citation.outcome,'Recorded comparison result');
        assert.equal(citation.verification.evidenceRef,citation.evidence[0].evidenceRef);
        const withdrawn=strictIds.shift();
        await expect(decide(withdrawn,'revoke',{reason:'Withdraw synthetic example'}));
        await expect(request(url,tech),404);
        const legacy=await expect(request('/cases?q=temperature',tech));
        assert.ok(legacy.items.length && legacy.items.every(h=>h.case_id!==withdrawn));
        hits=await search();
      }
      const after=await search();
      assert.deepEqual(after.strict_results,[]);
      assert.deepEqual(after.context_results.map(h=>h.case_id),[contextId]);
    });
    return;
  }
  await t.test('real app role, empty transaction scope, pool reuse, tenant-negative reads and writes',async()=>{
    await assertAppRoleSafe(pool,{info(){}});
    await assert.rejects(assertAppRoleSafe(admin,{info(){}}),/SUPERUSER/);
    assert.equal((await pool.query('SELECT * FROM organization')).rowCount,0);
    assert.deepEqual((await withTenant(pool,org,db=>db.query('SELECT organization_id FROM organization'))).rows,[{organization_id:org}]);
    assert.equal((await pool.query('SELECT * FROM organization')).rowCount,0);
    await assert.rejects(withTenant(pool,org,db=>db.query("INSERT INTO operational_case(organization_id,case_reference,equipment_class_id,symptom_text) VALUES ($1,'X','EQ-PUMP','test')",[other])),e=>e.code==='42501');
    assert.equal((await pool.query('SELECT * FROM organization')).rowCount,0);
  });
  await t.test('authorization, invalid input, empty responses and internal AI authentication',async()=>{
    await expect(request('/retrieval/search',null,q),401);
    await expect(request('/retrieval/search',tech,{...q,organization_id:other}),400);
    for(const input of [{query:' '},{...q,subsystem_id:99999},{...q,equipment_class_id:null},{...q,equipment_class_id:'EQ-MOTOR'}])
      await expect(request('/retrieval/search',tech,input),400);
    assert.equal((await search()).strict_status,'NO_RESULTS');
    assert.equal((await expect(request('/cases/review-queue',supervisor))).total,0);
    await expect(request('/cases/review-queue',tech),403);
    assert.equal((await fetch(aiBase+'/internal/retrieval/rank',{method:'POST',body:'{}'})).status,401);
  });
  await t.test('Sprint 2 technician enrollment, login, recording upload and offline retry',async()=>{
    const account={email:randomUUID()+'@example.test',name:'Fixture technician',password:randomUUID()+'A1'};
    await expect(request('/auth/signup',null,{...account,role:'supervisor'}),400);
    await expect(request('/auth/signup',null,{...account,role:'technician'}),201);
    const session=await expect(request('/auth/login',null,{email:account.email,password:account.password}));
    assert.equal(session.user.role,'TECHNICIAN');
    const wav=Buffer.alloc(46); // one signed 16-bit PCM sample
    wav.write('RIFF'); wav.writeUInt32LE(38,4); wav.write('WAVEfmt ',8); wav.writeUInt32LE(16,16);
    wav.writeUInt16LE(1,20); wav.writeUInt16LE(1,22); wav.writeUInt32LE(8000,24); wav.writeUInt32LE(16000,28);
    wav.writeUInt16LE(2,32); wav.writeUInt16LE(16,34); wav.write('data',36); wav.writeUInt32LE(2,40);
    const headers={Authorization:'Bearer '+session.access_token,'Idempotency-Key':randomUUID(),'Content-Type':'audio/wav'};
    const send=()=>fetch(base+'/api/v1/recordings',{method:'POST',headers,body:wav});
    const first=await send(); assert.equal(first.status,201);
    const {recording}=await first.json(); assert.equal(recording.status,'RECEIVED');
    const again=await send(); assert.equal(again.status,200);
    const duplicate=await again.json(); assert.equal(duplicate.duplicate,true); assert.equal(duplicate.recording.id,recording.id);
    const saved=await fetch(base+'/api/v1/recordings/'+recording.id+'/audio',{headers:{Authorization:headers.Authorization}});
    assert.equal(saved.status,200); assert.deepEqual(Buffer.from(await saved.arrayBuffer()),wav);
    await expect(request('/recordings/'+recording.id+'/audio',external),404);
  });
  await t.test('saved technician draft promotes to an evidence-reviewable case with paired taxonomy', async()=>{
    const {draft} = await expect(request('/drafts',tech,{clientDraftId:randomUUID(),captureMode:'text',
      equipment:'EQ-PUMP',subsystem:'Bearing',symptom:'Captured noise',observation:'External gauge reading logged'}),201);
    const decision=await expect(request('/drafts/'+draft.id+'/decision',supervisor,{decision:'APPROVED'}));
    const promoted=await detail(decision.draft.case_id);
    assert.equal(promoted.case_status,'SUBMITTED'); assert.equal(promoted.subsystem_id,subsystem);
    await expect(cite(promoted.case_id),404);
    const field=promoted.evidence.find(e=>e.label==='Recorded observation');
    assert.equal(field.description,'External gauge reading logged');
    await expect(decide(promoted.case_id,'reject',{reason:'Check the gauge again'}));
    await expect(decide(promoted.case_id,'reopen',{},tech));
    await expect(decide(promoted.case_id,'resubmit',{},tech));
    await expect(decide(promoted.case_id,'verify',{evidenceRef:field.evidenceRef}));
    await expect(decide(promoted.case_id,'revoke',{reason:'End of capture regression'}));
  });
  const id=await capture('STRICT-A',subsystem), relaxed=await capture('RELAXED',null);
  await t.test('specific evidence, row locks, audit, legacy write protections and citation redaction',async()=>{
    await admin.query(`INSERT INTO troubleshooting_step(case_id,step_number,tier,check_measurement,supervisor_approval_required)
      VALUES ($1,1,1,'Observe external gauge',false),($1,2,3,'restricted step',true)`,[id]);
    await admin.query("INSERT INTO media_evidence(case_id,organization_id,media_type,storage_uri) VALUES ($1,$2,'photo','private-fixture-uri')",[id,org]);
    await expect(decide(id,'verify',{evidenceRef:'x'}),409);
    await expect(decide(id,'submit',{},tech));
    await expect(decide(id,'verify',{}),400);
    const pending=await expect(request('/cases/review-queue',supervisor));
    assert.deepEqual(pending.items.map(row=>row.case_id),[id]);
    assert.equal((await expect(request('/cases/review-queue',external))).total,0);
    await expect(request('/cases/'+id+'/review',external),404);
    const review=await detail(id);
    const evidenceRef=review.evidence.find(e=>e.kind==='FIELD').evidenceRef;
    assert.ok(review.evidence.some(e=>e.kind==='MEDIA'));
    assert.ok(!JSON.stringify(review).includes('private-fixture-uri'));
    await expect(decide(id,'verify',{evidenceRef:evidenceRef.replace(id,relaxed)}),400);
    await expect(decide(id,'verify',{evidenceRef},tech),403);
    await expect(decide(id,'verify',{evidenceRef},external),404);
    const decisions=await Promise.all([decide(id,'verify',{evidenceRef,reviewDurationSeconds:4,outcome:'Recorded outcome'}),
      decide(id,'verify',{evidenceRef,reviewDurationSeconds:4,outcome:'Recorded outcome'})]);
    assert.deepEqual(decisions.map(r=>r.status).sort(),[200,409]);
    const reviewed=await detail(id);
    assert.equal(reviewed.verification_duration_seconds,4);
    assert.deepEqual(reviewed.history.map(h=>h.action),['SUBMITTED','VERIFIED']);
    await expect(request('/cases/'+id,supervisor,{caseStatus:'VERIFIED'},'PATCH'),409);
    await expect(request('/cases/'+id,supervisor,{symptomText:'changed'},'PATCH'),409);
    await expect(request('/cases/'+id,supervisor,undefined,'DELETE'),409);
    assert.equal((await expect(request('/cases/'+id,tech))).case.corrective_action_text,null);
    const citation=(await expect(cite(id))).citation;
    assert.equal(citation.verification.evidenceRef,evidenceRef);
    assert.equal(citation.outcome,'Recorded outcome');
    assert.equal(citation.model_label,'Model not recorded');
    assert.ok(citation.steps.every(step=>step.check_measurement===null));
    assert.equal(citation.steps[1].access,'APPROVAL_REQUIRED');
    await expect(cite(id,external),404);
    await index(id);
  });
  await t.test('strict 1, 2, 3+, separate NULL-subsystem context, missing equipment and citation link',async()=>{
    await verify(relaxed);
    const one=await search();
    assert.deepEqual(one.strict_results.map(h=>h.case_id),[id]);
    assert.deepEqual(one.context_results.map(h=>h.case_id),[relaxed]);
    assert.equal(one.context_results[0].informational_only,true);
    const strictLink=one.strict_results[0].citation_url.slice(7);
    await expect(request(strictLink,external),400);
    await expect(request(strictLink,supervisor),400);
    await expect(request(strictLink+'&context=forged',tech),400);
    const guessed=await expect(request('/retrieval/cases/'+id+'/citation?equipment_class_id=EQ-PUMP&subsystem_id='+subsystem,tech));
    assert.equal(guessed.citation.steps[0].access,'INFORMATIONAL');
    const opened=(await expect(request(strictLink,tech))).citation;
    assert.equal(opened.steps[0].check_measurement,'Observe external gauge');
    assert.ok(!JSON.stringify(opened).includes('restricted step'));
    for (const [value,status,kind] of [[{query:q.query},'EQUIPMENT_NOT_CONFIRMED','BACKGROUND'],
      [{query:q.query,equipment_class_id:'EQ-PUMP'},'SUBSYSTEM_NOT_CONFIRMED','RELAXED']]) {
      const hits=await search(value);
      assert.equal(hits.strict_status,status); assert.equal(hits.strict_results.length,0); assert.equal(hits.context_kind,kind);
    }
    await verify(await capture('STRICT-B',subsystem));
    assert.equal((await search()).strict_results.length,2);
    for(const ref of ['STRICT-D','STRICT-C']) await verify(await capture(ref,subsystem));
    const top=await search();
    assert.deepEqual(top.strict_results.map(h=>h.case_reference),['STRICT-A','STRICT-B','STRICT-C']);
    assert.equal(top.context_kind,'NONE'); assert.deepEqual(top.context_results,[]);
    const isolated=await expect(request('/retrieval/search',external,q,'POST',{'X-Organization-Id':org}));
    assert.equal(isolated.strict_results.length,0);
  });
  await t.test('revocation and stale index, rejected and legacy unproven history',async()=>{
    await expect(decide(id,'revoke',{reason:'Evidence withdrawn.'},supervisor),403);
    await expect(decide(id,'revoke',{reason:'Evidence withdrawn.'}));
    await expect(decide(id,'revoke',{reason:'Repeated'}),409);
    await expect(cite(id),404);
    const row=(await withTenant(pool,org,db=>db.query('SELECT status, embedding IS NULL AS withdrawn FROM historical_case WHERE case_id=$1',[id]))).rows[0];
    assert.deepEqual(row,{status:'REVOKED',withdrawn:true});
    const legacy=await expect(request('/cases?q=temperature',tech));
    assert.ok(legacy.items.length && legacy.items.every(hit=>hit.case_status==='VERIFIED' && hit.case_id!==id));
    const history=(await detail(id)).history;
    assert.equal(history.at(-1).reason,'Evidence withdrawn.');
    const bad=await capture('REJECTED',subsystem);
    await expect(decide(bad,'submit',{},tech)); await expect(decide(bad,'reject',{reason:' '}),400);
    await expect(decide(bad,'reject',{reason:'Missing supporting measurement'}));
    // Simulate an out-of-date index while the source is rejected or revoked.
    await admin.query("UPDATE historical_case h SET status='VERIFIED',embedding=src.embedding FROM historical_case src WHERE h.case_id=$1 AND src.case_id=$2",[id,relaxed]);
    assert.ok(!(await search()).strict_results.some(h=>h.case_id===id));
    await expect(cite(bad),404);
    // Migration 018 prohibits direct REJECTED -> VERIFIED transitions.
await assert.rejects(
  admin.query(
    "UPDATE operational_case SET case_status='VERIFIED',retrieval_eligibility='eligible' WHERE case_id=$1",
    [bad]
  ),
  /Illegal case_status transition from REJECTED to VERIFIED/
);

// The rejected case must remain excluded from retrieval and citation.
const rejectedState = await admin.query(
  "SELECT case_status, retrieval_eligibility FROM operational_case WHERE case_id=$1",
  [bad]
);

assert.equal(rejectedState.rows[0].case_status, 'REJECTED');
assert.equal(rejectedState.rows[0].retrieval_eligibility, 'excluded');

await expect(cite(bad),404);
  });

  await t.test('all six lifecycle endpoints preserve state, history and tenant authorization across review cycles',async()=>{
    const caseId=await capture('LIFECYCLE',subsystem);
    const otherTech=await login(org,'TECHNICIAN');
    const externalTech=await login(other,'TECHNICIAN');
    const step = async (action, status, body = {}, token) => {
  const response = await expect(decide(caseId, action, body, token));

  assert.equal(response.caseId, caseId);
  assert.equal(response.status, status);
  assert.equal(typeof response.approvalCount, 'number');
  assert.equal(typeof response.requiredApprovals, 'number');
  assert.equal(typeof response.reviewCycle, 'number');
};
    await expect(decide(caseId,'resubmit',{},tech),409);
    await step('submit','SUBMITTED',{},tech);
    await step('reject','REJECTED',{reason:'Repeat measurement'});
    await expect(decide(caseId,'reopen',{},otherTech),403);
    await expect(decide(caseId,'reopen',{},externalTech),404);
    await expect(decide(caseId,'reopen',{reason:'Unexpected field'},tech),400);
    await step('reopen','DRAFT',{},tech);
    await expect(decide(caseId,'reopen',{},tech),409);
    await expect(decide(caseId,'submit',{},tech),409);
    await expect(decide(caseId,'resubmit',{},supervisor),403);
    await expect(decide(caseId,'resubmit',{},externalTech),404);
    const retries=await Promise.all([decide(caseId,'resubmit',{},tech),decide(caseId,'resubmit',{},tech)]);
    assert.deepEqual(retries.map(result=>result.status).sort(),[200,409]);
    const successfulRetry = retries.find(result => result.status === 200);

assert.equal(successfulRetry.data.caseId, caseId);
assert.equal(successfulRetry.data.status, 'SUBMITTED');
assert.equal(successfulRetry.data.approvalCount, 0);
assert.equal(successfulRetry.data.requiredApprovals, 1);
assert.equal(successfulRetry.data.reviewCycle, 2);
    const queue=await expect(request('/cases/review-queue',supervisor));
    assert.ok(queue.items.some(item=>item.case_id===caseId));
    const evidenceRef=(await detail(caseId)).evidence[0].evidenceRef;
    await step('verify','VERIFIED',{evidenceRef,note:'Gauge checked',outcome:'Stable',reviewDurationSeconds:19});
    const {citation}=await expect(cite(caseId));
    assert.equal(citation.verification.evidenceRef,evidenceRef);
    await step('revoke','REVOKED',{reason:'Reading withdrawn'});
    await expect(cite(caseId),404);
    const reviewed=await detail(caseId);
    assert.equal(reviewed.verification_duration_seconds,19);
    assert.deepEqual(reviewed.history.map(event=>event.action),['SUBMITTED','REJECTED','REOPENED','RESUBMITTED','VERIFIED','REVOKED']);
    assert.equal(reviewed.history[1].reason,'Repeat measurement');
    assert.equal(reviewed.history[2].actor_id,reviewed.history[0].actor_id);
    assert.equal(reviewed.history[4].note,'Gauge checked');
    assert.equal(reviewed.history[4].outcome,'Stable');
    assert.equal(reviewed.history[5].reason,'Reading withdrawn');

    const legacy=await admin.query(`INSERT INTO operational_case
  (organization_id,case_reference,equipment_class_id,symptom_text,case_status,retrieval_eligibility)
  VALUES ($1,'LEGACY-REJECTED','EQ-PUMP','Legacy fixture','REJECTED','excluded')
 RETURNING case_id`,[org]);

    await expect(decide(legacy.rows[0].case_id,'reopen',{},tech),403);
  });
  await t.test('model labels reflect stored designation and real A3 model comparisons',async()=>{
    const model=(await admin.query("INSERT INTO equipment_model(equipment_class_id,model_designation) VALUES ('EQ-PUMP','Pump A-17') RETURNING equipment_model_id")).rows[0];
    const modelCase=await capture('MODEL-A',subsystem);
    await expect(request('/cases/'+modelCase,supervisor,{equipmentModelId:model.equipment_model_id},'PATCH'));
    await verify(modelCase);
    for (const [designation,flag] of [[null,'NOT_COMPARED'],['Pump B-18','DIFFERENT'],['pump a-17','SAME']]) {
      const hit=(await search({...q,model_designation:designation})).strict_results.find(row=>row.case_id===modelCase);
      assert.ok(hit); assert.equal(hit.model_label,'Pump A-17'); assert.equal(hit.model_match,flag);
    }
    assert.equal((await expect(cite(modelCase))).citation.model_designation,'Pump A-17');
  });
  await t.test('public API reports an unavailable ranking service without returning fabricated history',async()=>{
    const exited=once(ai,'exit');
    ai.kill();
    await exited;
    const failure=await expect(request('/retrieval/search',tech,q),503);
    assert.equal(failure.error.code,'RETRIEVAL_UNAVAILABLE');
    assert.equal(failure.strict_results,undefined);
  });
});
