// This suite provisions synthetic data in the fresh database created by run-postgres.sh.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { createInterface } = require('node:readline');
const { mkdtempSync, promises: fs } = require('node:fs');
const { tmpdir } = require('node:os');
const { Pool } = require('pg');
const bcrypt = require('bcryptjs');
const { withTenant } = require('../src/database/tenant.ts');
const { assertAppRoleSafe } = require('../src/database/pool.ts');

const checklist = {
  audio_transcript_reviewed: true,
  outcome_validated: true,
  safety_tier_checked: true,
};

test('authenticated Sprint 3 flow on isolated PostgreSQL/pgvector', {timeout: 600000}, async t => {
  const admin = new Pool({connectionString:process.env.SPRINT3_FIXTURE_DB});
  const pool = new Pool({connectionString:process.env.SPRINT3_DB, max:1});
  t.after(async () => { await Promise.all([pool.end(), admin.end()]); });
  const org = randomUUID(), other = randomUUID(), sharedToken = randomUUID();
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
  const env = {...process.env, PYTHON_DOTENV_DISABLED:'1', TRANSCRIBER_INTERNAL_TOKEN: sharedToken,
    RETRIEVAL_INTERNAL_TOKEN: sharedToken, OMP_NUM_THREADS:'1', OPENBLAS_NUM_THREADS:'1'};
  delete env.GEMINI_API_KEY;
  delete env.GOOGLE_API_KEY;
  delete env.SPRINT3_FIXTURE_DB;
  delete env.POSTGRES_PASSWORD;
  delete env.SPRINT3_DB;
  async function startFixture(mode, service, extraEnv) {
    const python = process.env.SPRINT3_PYTHON || path.resolve(__dirname, '../../', service, '.venv/bin/python');
    const worker = spawn(python, [path.join(__dirname, 'fixture-ai.py'), mode], {
      env:{...env, ...extraEnv}, stdio:['ignore','pipe','inherit'],
    });
    t.after(() => worker.kill());
    const [port] = await Promise.race([
      once(createInterface({input:worker.stdout}), 'line'),
      once(worker,'exit').then(() => { throw Error(`${mode} fixture startup failed`); }),
    ]);
    assert.match(port,/^\d+$/);
    return { worker, base:`http://127.0.0.1:${port}` };
  }
  const retrieval = await startFixture('retrieval', 'AI_Retrieval', {SPRINT3_DB:process.env.SPRINT3_DB});
  const transcription = await startFixture('transcription', captureWav ? 'ai-engine' : 'AI_Retrieval', {
    TRANSCRIPTION_AUDIO_ROOT:tmp,
  });
  const socket = require('node:net').createServer().listen(0,'127.0.0.1');
  await once(socket,'listening');
  const port = socket.address().port;
  await new Promise(ok=>socket.close(ok));
  const base = 'http://127.0.0.1:' + port;
  const api = spawn(process.execPath,[path.resolve(__dirname,'../dist/src/server.js')], {
    cwd: tmp, env:{...env, ...captureEnv, PORT:String(port), DATABASE_URL:process.env.SPRINT3_DB, RETRIEVAL_URL:retrieval.base,TRANSCRIBER_URL:transcription.base,UPLOAD_DIR:tmp,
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
  const q = {symptom:'bearing temperature',equipment_class_id:'EQ-PUMP',subsystem_id:subsystem,top_k:3};
  const search = (input=q, token=tech) => expect(request('/search/similar',token,input));
  const searchCases = (query, token=tech) => expect(request('/search/cases?'+new URLSearchParams(query),token));
  const decide = (id,action,body={},token=action==='revoke'?engineer:supervisor) => request('/cases/'+id+'/'+action,token,body);
  const detail = async id => (await expect(request('/cases/'+id+'/review',supervisor))).case;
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
  async function addMedia(caseId, storageUri = 'fixture-photo') {
    const { rows } = await admin.query(
      `INSERT INTO media_evidence(case_id,organization_id,media_type,storage_uri)
       VALUES ($1,$2,'photo',$3) RETURNING media_id`,
      [caseId, org, storageUri],
    );
    return rows[0].media_id;
  }
  const verify = async id => {
    const mediaId = await addMedia(id);
    await expect(decide(id,'submit',{},tech));
    const result=await expect(decide(id,'verify',{
      evidence:[`media_${mediaId}`], checklist, comment:'Temperature returned to baseline.', review_duration_ms:37000,
    }));
    assert.equal(result.indexed_for_retrieval,true);
  };
  if (process.env.SPRINT3_REAL_MODEL === '1') {
    await t.test('real E5 ingestion, ranked search and revocation', async()=>{
      const strictIds=[];
      for (const ref of ['E5-A','E5-B','E5-C','E5-D']) strictIds.push(await capture(ref,subsystem));
      const contextId=await capture('E5-CONTEXT',null);
      for (const id of [...strictIds,contextId]) await verify(id);
      const indexed=await withTenant(pool,org,db=>db.query(`SELECT embedding_model, vector_dims(embedding) AS dimension,
        embedding_text_version FROM historical_case ORDER BY case_id`));
      assert.equal(indexed.rowCount,5);
      assert.ok(indexed.rows.every(r=>r.embedding_model==='intfloat/multilingual-e5-small' &&
        r.dimension===384 && r.embedding_text_version==='symptom-side-v2'));
      while (strictIds.length) {
        const hits=await search();
        assert.equal(hits.fallback_used,false);
        const expected=strictIds.slice(0,3);
        assert.deepEqual(hits.matches.slice(0,expected.length).map(h=>h.case_id),expected);
        const withdrawn=strictIds.shift();
        await expect(decide(withdrawn,'revoke',{comment:'Withdraw synthetic example'}));
        const after=await search();
        assert.ok(after.matches.every(h=>h.case_id!==withdrawn));
      }
      const after=await search();
      assert.deepEqual(after.matches.map(h=>h.case_id),[contextId]);
      assert.equal(after.matches[0].stage1_match,'relaxed');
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
  await t.test('review queue authorization',async()=>{
    assert.equal((await expect(request('/cases/review-queue',supervisor))).total,0);
    await expect(request('/cases/review-queue',tech),403);
  });
  await t.test('internal search, embedding and next-check require authentication',async()=>{
    for (const route of ['search','embed-case','next-check']) {
      const url=`${retrieval.base}/internal/retrieval/${route}`;
      const body=JSON.stringify({organization_id:org});
      const unauthenticated=await fetch(url,{method:'POST',body});
      assert.equal(unauthenticated.status,401,route);
      const authenticated=await fetch(url,{method:'POST',body,headers:{'X-Internal-Token':sharedToken}});
      assert.equal(authenticated.status,route==='next-check'?200:400,route);
    }
  });
  await t.test('retrieval authorization, invalid input and empty responses',async()=>{
    await expect(request('/search/similar',null,q),401);
    await expect(request('/search/cases?q=temperature',null),401);
    for(const input of [{...q,organization_id:other},{...q,symptom:' '},{...q,subsystem_id:0},{...q,equipment_class_id:null}])
      await expect(request('/search/similar',tech,input),400);
    await expect(request('/search/cases?q=',tech),400);
    for (const result of [await search(),await searchCases({q:'temperature'})]) {
      assert.deepEqual(result.matches,[]);
      assert.equal(result.no_evidence,true);
      assert.equal(result.fallback_used,false);
    }
  });
  await t.test('public supervisor signup and login preserve the supervisor role', async () => {
    const account = { email: randomUUID() + '@example.test', name: 'Fixture reviewer', password: randomUUID() + 'A1' };
    const signup = await expect(request('/auth/signup', null, { ...account, role: 'supervisor' }), 201);
    assert.equal(signup.user.role, 'SUPERVISOR');
    const session = await expect(request('/auth/login', null, { email: account.email, password: account.password }));
    assert.equal(session.user.id, signup.user.id);
    assert.equal(session.user.role, 'SUPERVISOR');
  });
  await t.test('Sprint 2 technician enrollment, login, recording upload and offline retry',async()=>{
    const account={email:randomUUID()+'@example.test',name:'Fixture technician',password:randomUUID()+'A1'};
    await expect(request('/auth/signup',null,{...account,role:'technician'}),201);
    const session=await expect(request('/auth/login',null,{email:account.email,password:account.password}));
    assert.equal(session.user.role,'TECHNICIAN');
    const wav=Buffer.alloc(44 + 8000 * 2 * 3); // three seconds of 16-bit PCM
    wav.write('RIFF'); wav.writeUInt32LE(wav.length - 8,4); wav.write('WAVEfmt ',8); wav.writeUInt32LE(16,16);
    wav.writeUInt16LE(1,20); wav.writeUInt16LE(1,22); wav.writeUInt32LE(8000,24); wav.writeUInt32LE(16000,28);
    wav.writeUInt16LE(2,32); wav.writeUInt16LE(16,34); wav.write('data',36); wav.writeUInt32LE(wav.length - 44,40);
    const headers={Authorization:'Bearer '+session.access_token,'Idempotency-Key':randomUUID(),'Content-Type':'audio/wav'};
    const send=()=>fetch(base+'/api/v1/recordings',{method:'POST',headers,body:wav});
    const invalid=await fetch(base+'/api/v1/recordings',{method:'POST',headers,body:wav.subarray(0,46)});
    assert.equal(invalid.status,400);
    assert.equal((await invalid.json()).error.code,'INVALID_AUDIO_DURATION');
    const first=await send(); assert.equal(first.status,201);
    const {recording}=await first.json(); assert.equal(recording.status,'RECEIVED');
    const again=await send(); assert.equal(again.status,200);
    const duplicate=await again.json(); assert.equal(duplicate.duplicate,true); assert.equal(duplicate.recording.id,recording.id);
    const saved=await fetch(base+'/api/v1/recordings/'+recording.id+'/audio',{headers:{Authorization:headers.Authorization}});
    assert.equal(saved.status,200); assert.deepEqual(Buffer.from(await saved.arrayBuffer()),wav);
    await expect(request('/recordings/'+recording.id+'/audio',external),404);
  });
  await t.test('saved technician draft verifies with linked attachment evidence and paired taxonomy', async()=>{
    const {draft} = await expect(request('/drafts',tech,{clientDraftId:randomUUID(),captureMode:'text',
      equipment:'EQ-PUMP',subsystem:'Bearing',symptom:'Captured noise',observation:'External gauge reading logged'}),201);
    const uploaded=await fetch(`${base}/api/v1/drafts/${draft.id}/attachments`, {
      method:'POST',
      headers:{Authorization:'Bearer '+tech,'Content-Type':'image/png','Idempotency-Key':randomUUID(),'X-File-Name':'gauge.png'},
      body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jrWQAAAAASUVORK5CYII=', 'base64'),
    });
    assert.equal(uploaded.status,201);
    const { attachment } = await uploaded.json();
    const decision=await expect(request('/drafts/'+draft.id+'/decision',supervisor,{
      decision:'APPROVED',
      verification_checklist:checklist,
      evidence:[{kind:'attachment', id:attachment.id}],
    }));
    assert.equal(decision.case_status,'VERIFIED');
    assert.equal(decision.approval_count,1);
    const promoted=await detail(decision.draft.case_id);
    assert.equal(promoted.case_status,'VERIFIED');
    assert.equal(promoted.subsystem_id,subsystem);
    assert.equal(promoted.decisions[0].evidence[0].attachment_id,attachment.id);
    const field=promoted.evidence.find(e=>e.label==='Recorded observation');
    assert.equal(field?.description,'External gauge reading logged');
    await expect(decide(promoted.case_id,'revoke',{comment:'End of capture regression'}));
  });
  const id=await capture('STRICT-A',subsystem), relaxed=await capture('RELAXED',null);
  const mediaId=await addMedia(id,'private-fixture-uri');
  await t.test('specific evidence, row locks, audit and lifecycle write protections',async()=>{
    await admin.query(`INSERT INTO troubleshooting_step(case_id,step_number,tier,check_measurement,supervisor_approval_required)
      VALUES ($1,1,1,'Observe external gauge',false),($1,2,3,'restricted step',true)`,[id]);
    const approval={evidence:[`media_${mediaId}`], checklist, review_duration_ms:4000, comment:'Recorded outcome'};
    await expect(decide(id,'verify',approval),409);
    await expect(decide(id,'submit',{},tech));
    await expect(decide(id,'verify',{}),400);
    const pending=await expect(request('/cases/review-queue',supervisor));
    assert.deepEqual(pending.items.map(row=>row.case_id),[id]);
    assert.equal((await expect(request('/cases/review-queue',external))).total,0);
    await expect(request('/cases/'+id+'/review',external),404);
    const review=await detail(id);
    assert.ok(review.evidence.some(e=>e.kind==='MEDIA'));
    assert.ok(!JSON.stringify(review).includes('private-fixture-uri'));
    const otherMedia=await addMedia(relaxed);
    const invalid=await expect(decide(id,'verify',{...approval,evidence:[`media_${otherMedia}`]}),400);
    assert.equal(invalid.error.code,'INVALID_REFERENCE');
    await expect(decide(id,'verify',approval,tech),403);
    await expect(decide(id,'verify',approval,external),404);
    const decisions=await Promise.all([decide(id,'verify',approval),decide(id,'verify',approval)]);
    assert.deepEqual(decisions.map(r=>r.status).sort(),[200,409]);
    assert.equal(decisions.find(result=>result.status===200).data.indexed_for_retrieval,true);
    const reviewed=await detail(id);
    assert.equal(reviewed.decisions[0].review_duration_ms,4000);
    assert.equal(reviewed.decisions[0].evidence[0].media_id,mediaId);
    assert.deepEqual(reviewed.history.map(h=>h.action),['SUBMITTED','VERIFIED']);
    const blocked=await expect(request('/cases/'+id,supervisor,{caseStatus:'VERIFIED'},'PATCH'),400);
    assert.equal(blocked.error.code,'LIFECYCLE_FIELD_NOT_PATCHABLE');
    await expect(request('/cases/'+id,supervisor,{symptomText:'changed'},'PATCH'),409);
    await expect(request('/cases/'+id,supervisor,undefined,'DELETE'),409);
    assert.equal((await expect(request('/cases/'+id,tech))).case.corrective_action_text,null);
  });
  await t.test('technician search omits restricted corrective actions',async()=>{
    const query={q:q.symptom,mode:'keyword_baseline'};
    for (const result of [await search(),await searchCases(query)]) {
      const match=result.matches.find(row=>row.case_id===id);
      assert.ok(match);
      assert.equal(match.corrective_action_text,null);
    }
    const reviewer=await searchCases(query,supervisor);
    assert.equal(reviewer.matches.find(row=>row.case_id===id)?.corrective_action_text,'restricted instruction');
  });
  await t.test('strict search ranks one, two and three verified cases and respects tenant isolation',async()=>{
    const one=await search();
    assert.equal(one.fallback_used,false);
    assert.deepEqual(one.matches.map(hit=>hit.case_id),[id]);
    await verify(await capture('STRICT-B',subsystem));
    assert.equal((await search()).matches.length,2);
    for(const ref of ['STRICT-D','STRICT-C']) await verify(await capture(ref,subsystem));
    const top=await search();
    assert.deepEqual(top.matches.map(hit=>hit.case_reference),['STRICT-A','STRICT-B','STRICT-C']);
    assert.deepEqual(top.matches.map(hit=>hit.match_rank),[1,2,3]);
    assert.ok(top.matches.every(hit=>hit.stage1_match==='strict'));
    const isolated=await expect(request('/search/similar',external,q,'POST',{'X-Organization-Id':org}));
    assert.deepEqual(isolated.matches,[]);
  });
  await t.test('hybrid search keeps strict and relaxed matches distinguishable',async()=>{
    const motor=(await admin.query("INSERT INTO class_subsystem(equipment_class_id,subsystem_id) VALUES ('EQ-MOTOR',$1) RETURNING subsystem_id",[subsystem])).rows[0];
    const motorCases=await Promise.all([subsystem,null].map(async (subsystemId,index)=>{
      const body={caseReference:`MOTOR-${index}`,equipmentClassId:'EQ-MOTOR',subsystemId,symptomText:q.symptom};
      const { case: created }=await expect(request('/cases',tech,body),201);
      await verify(created.case_id);
      return created.case_id;
    }));
    const result=await search({...q,equipment_class_id:'EQ-MOTOR',subsystem_id:Number(motor.subsystem_id)});
    assert.equal(result.fallback_used,false);
    assert.equal(result.stage1_filter_applied.relaxed,true);
    assert.deepEqual(result.matches.map(hit=>[hit.case_id,hit.stage1_match,hit.match_rank]),[
      [motorCases[0],'strict',1],[motorCases[1],'relaxed',2],
    ]);
  });
  await t.test('hybrid search falls back to context for an unmatched subsystem',async()=>{
    await verify(relaxed);
    const result=await search({...q,subsystem_id:99999});
    assert.equal(result.fallback_used,false);
    assert.equal(result.stage1_filter_applied.relaxed,true);
    assert.ok(result.matches.some(hit=>hit.case_id===relaxed));
    assert.ok(result.matches.every(hit=>hit.stage1_match==='relaxed'));
  });
  const rejected=await capture('REJECTED',subsystem);
  await t.test('reviewers can revoke and reject, and revocation clears the index',async()=>{
    const revoked=await expect(decide(id,'revoke',{comment:'Evidence withdrawn.'},supervisor));
    assert.equal(revoked.status,'REVOKED');
    await expect(decide(id,'revoke',{comment:'Already withdrawn.'}),409);
    const row=(await withTenant(pool,org,db=>db.query('SELECT status, embedding IS NULL AS withdrawn FROM historical_case WHERE case_id=$1',[id]))).rows[0];
    assert.deepEqual(row,{status:'REVOKED',withdrawn:true});
    const legacy=await expect(request('/cases?q=temperature',tech));
    assert.ok(legacy.items.length && legacy.items.every(hit=>hit.case_status==='VERIFIED' && hit.case_id!==id));
    const history=(await detail(id)).history;
    assert.equal(history.at(-1).reason,'Evidence withdrawn.');
    await expect(decide(rejected,'submit',{},tech));
    await expect(decide(rejected,'reject',{comment:' '}),400);
    const rejection=await expect(decide(rejected,'reject',{comment:'Missing supporting measurement'},engineer));
    assert.equal(rejection.status,'REJECTED');
  });
  await t.test('retrieval excludes revoked, rejected and unproven legacy cases',async()=>{
    const legacy=(await admin.query(`INSERT INTO operational_case
      (organization_id,case_reference,equipment_class_id,symptom_text,case_status,retrieval_eligibility,approval_count,verified_at)
      VALUES ($1,'LEGACY-UNPROVEN','EQ-PUMP',$2,'VERIFIED','eligible',1,NOW()) RETURNING case_id`,[org,q.symptom])).rows[0];
    // Simulate an out-of-date index for the revoked case.
    await admin.query(`UPDATE historical_case h SET status='VERIFIED',embedding=src.embedding,
      embedding_model=src.embedding_model,embedding_dimension=src.embedding_dimension,
      embedding_text_sha256=src.embedding_text_sha256,embedding_text_version=src.embedding_text_version
      FROM historical_case src WHERE h.case_id=$1 AND src.case_id=$2`,[id,relaxed]);
    const result=await search({...q,top_k:10});
    assert.equal(result.fallback_used,false);
    assert.ok(result.matches.length > 0);
    const excluded=new Set([id,rejected,legacy.case_id]);
    assert.ok(result.matches.every(hit=>!excluded.has(hit.case_id)));
  });

  await t.test('all six lifecycle endpoints preserve state, history and tenant authorization across review cycles',async()=>{
    const caseId=await capture('LIFECYCLE',subsystem);
    const lifecycleMedia=await addMedia(caseId);
    const otherTech=await login(org,'TECHNICIAN');
    const externalTech=await login(other,'TECHNICIAN');
    const step=async (action,status,body={},token) => {
      const result=await expect(decide(caseId,action,body,token));
      assert.equal(result.caseId,caseId);
      assert.equal(result.status,status);
      assert.equal(result.case.case_status,status);
    };
    await expect(decide(caseId,'resubmit',{},tech),409);
    await step('submit','SUBMITTED',{},tech);
    await step('reject','REJECTED',{comment:'Repeat measurement'});
    await expect(decide(caseId,'reopen',{},otherTech),403);
    await expect(decide(caseId,'reopen',{},externalTech),404);
    await expect(decide(caseId,'reopen',{reason:'Unexpected field'},tech),400);
    await step('reopen','DRAFT',{},tech);
    await expect(decide(caseId,'reopen',{},tech),409);
    await expect(decide(caseId,'resubmit',{},supervisor),403);
    await expect(decide(caseId,'resubmit',{},externalTech),404);
    const retries=await Promise.all([decide(caseId,'resubmit',{},tech),decide(caseId,'resubmit',{},tech)]);
    assert.deepEqual(retries.map(result=>result.status).sort(),[200,409]);
    const resubmitted=retries.find(result=>result.status===200).data;
    assert.equal(resubmitted.caseId,caseId);
    assert.equal(resubmitted.status,'SUBMITTED');
    assert.equal(resubmitted.review_cycle,2);
    const queue=await expect(request('/cases/review-queue',supervisor));
    assert.ok(queue.items.some(item=>item.case_id===caseId));
    await step('verify','VERIFIED',{
      evidence:[{kind:'media',id:lifecycleMedia,note:'Gauge checked'}],
      checklist, comment:'Stable', review_duration_ms:19000,
    });
    await step('revoke','REVOKED',{comment:'Reading withdrawn'});
    const reviewed=await detail(caseId);
    const verification=reviewed.decisions.find(decision=>decision.decision==='APPROVED');
    assert.equal(verification.review_duration_ms,19000);
    assert.equal(verification.comments,'Stable');
    assert.equal(verification.evidence[0].media_id,lifecycleMedia);
    assert.equal(verification.evidence[0].note,'Gauge checked');
    assert.deepEqual(reviewed.history.map(event=>event.action),['SUBMITTED','REJECTED','REOPENED','RESUBMITTED','VERIFIED','REVOKED']);
    assert.equal(reviewed.history[1].reason,'Repeat measurement');
    assert.equal(reviewed.history[2].actor_id,reviewed.history[0].actor_id);
    assert.equal(reviewed.history[5].reason,'Reading withdrawn');

    const reopenedCase=await capture('REOPENED-SUBMIT',subsystem);
    await expect(decide(reopenedCase,'submit',{},tech));
    await expect(decide(reopenedCase,'reject',{comment:'Needs another review'}));
    await expect(decide(reopenedCase,'reopen',{},tech));
    const submitted=await expect(decide(reopenedCase,'submit',{},tech));
    assert.equal(submitted.status,'SUBMITTED');
    assert.equal(submitted.review_cycle,2);

    const legacy=await admin.query(`INSERT INTO operational_case
      (organization_id,case_reference,equipment_class_id,symptom_text,case_status,retrieval_eligibility)
      VALUES ($1,'LEGACY-REJECTED','EQ-PUMP','Legacy fixture','REJECTED','excluded') RETURNING case_id`,[org]);
    await expect(decide(legacy.rows[0].case_id,'reopen',{},tech),403);
  });
  await t.test('search returns the stored equipment model designation',async()=>{
    const model=(await admin.query("INSERT INTO equipment_model(equipment_class_id,model_designation) VALUES ('EQ-PUMP','Pump A-17') RETURNING equipment_model_id")).rows[0];
    const modelCase=await capture('MODEL-A',subsystem);
    await expect(request('/cases/'+modelCase,tech,{equipmentModelId:model.equipment_model_id},'PATCH'));
    await verify(modelCase);
    for (const result of [await search({...q,top_k:10}),await searchCases({q:q.symptom,mode:'keyword_baseline',limit:10})]) {
      const hit=result.matches.find(row=>row.case_id===modelCase);
      assert.ok(hit);
      assert.equal(hit.model_designation,'Pump A-17');
    }
  });
  await t.test('search falls back to verified PostgreSQL results when retrieval is unavailable',async()=>{
    const exited=once(retrieval.worker,'exit');
    retrieval.worker.kill();
    await exited;
    const result=await search();
    assert.equal(result.fallback_used,true);
    assert.ok(result.matches.length > 0);
    assert.ok(result.matches.every(hit=>hit.case_id!==id && hit.case_id!==rejected));
    const baseline=await search({...q,mode:'keyword_baseline'});
    assert.deepEqual(result.matches.map(hit=>hit.case_id),baseline.matches.map(hit=>hit.case_id));
  });
});
