// test_db03_pool_safety.mjs — DB-03 Connection-Pool Tenant Context Safety Test
// Connects strictly as least-privilege role opsense_app using pg Pool({ max: 1 }).
//
// Usage:
//   DATABASE_URL="postgresql://opsense_app:<pw>@127.0.0.1:<port>/opsense" node database/scripts/test_db03_pool_safety.mjs
//
// Verifies:
//   Phase A (sequential): Demo Org -> 65 rows, Utility Plant B -> 15 rows, empty '' -> 0 rows.
//   Phase B (200 concurrent interleaved promises on max: 1 pool):
//     - 80 Demo Org queries
//     - 80 Utility Plant B queries
//     - 20 empty/unset org context queries
//     - 20 injected mid-transaction failures (SELECT 1/0 -> catch -> ROLLBACK -> release)
//   Exits 0 ONLY if crossTenantLeaks === 0 and all 200 checks pass.

import assert from 'node:assert/strict';
import pg from 'pg';

const { Pool } = pg;

const DATABASE_URL = process.env.DATABASE_URL;
if (!DATABASE_URL) {
  console.error('ERROR: DATABASE_URL is required (must connect as opsense_app).');
  process.exit(2);
}

const DEMO_ORG_NAME = process.env.DEMO_ORG_NAME || 'Demo Org';
const PLANT_B_NAME = process.env.PLANT_B_NAME || 'Utility Plant B (RLS Tenant)';
const EXPECTED_DEMO_COUNT = Number(process.env.EXPECTED_DEMO_COUNT || 65);
const EXPECTED_PLANT_B_COUNT = Number(process.env.EXPECTED_PLANT_B_COUNT || 15);

async function withTenantQuery(pool, orgId, queryFn) {
  const client = await pool.connect();
  let discard = false;
  try {
    await client.query('BEGIN');
    await client.query("SELECT set_config('app.current_org_id', $1, true)", [orgId]);
    const result = await queryFn(client);
    await client.query('COMMIT');
    return result;
  } catch (err) {
    try {
      await client.query('ROLLBACK');
    } catch (rollbackErr) {
      discard = rollbackErr;
    }
    throw err;
  } finally {
    client.release(discard || undefined);
  }
}

async function main() {
  const pool = new Pool({
    connectionString: DATABASE_URL,
    max: 1,
    idleTimeoutMillis: 30_000,
    connectionTimeoutMillis: 10_000,
  });

  let demoOrgId;
  let plantBId;

  try {
    // Verify role safety and resolve dynamic org UUIDs via SECURITY DEFINER signup_org_id().
    const roleCheck = await pool.query(
      `SELECT current_user AS role_name, rolsuper, rolbypassrls
         FROM pg_roles
        WHERE rolname = current_user`
    );
    assert.equal(roleCheck.rowCount, 1, 'Expected current_user row in pg_roles');
    const role = roleCheck.rows[0];
    assert.equal(role.rolsuper, false, `Role ${role.role_name} must NOT be superuser`);
    assert.equal(role.rolbypassrls, false, `Role ${role.role_name} must NOT have BYPASSRLS`);

    const orgRes = await pool.query(
      `SELECT signup_org_id($1) AS demo_org_id, signup_org_id($2) AS plant_b_id`,
      [DEMO_ORG_NAME, PLANT_B_NAME]
    );
    demoOrgId = orgRes.rows[0].demo_org_id;
    plantBId = orgRes.rows[0].plant_b_id;
    assert.ok(demoOrgId, `Could not resolve org '${DEMO_ORG_NAME}'`);
    assert.ok(plantBId, `Could not resolve org '${PLANT_B_NAME}'`);
    assert.notEqual(demoOrgId, plantBId, 'Demo Org and Plant B UUIDs must differ');

    // Capture single backend PID to prove max: 1 pool truly reuses the connection.
    const pidRes = await pool.query('SELECT pg_backend_pid() AS pid');
    const initialPid = pidRes.rows[0].pid;

    // -----------------------------------------------------------------------
    // Phase A: Sequential tenant switching on max: 1 connection
    // -----------------------------------------------------------------------
    const seqDemo = await withTenantQuery(pool, demoOrgId, (c) =>
      c.query('SELECT organization_id FROM operational_case')
    );
    assert.equal(seqDemo.rowCount, EXPECTED_DEMO_COUNT, `Phase A Demo Org expected ${EXPECTED_DEMO_COUNT} rows, got ${seqDemo.rowCount}`);
    assert.ok(seqDemo.rows.every((r) => r.organization_id === demoOrgId), 'Phase A Demo Org leaked foreign org row');

    const seqPlantB = await withTenantQuery(pool, plantBId, (c) =>
      c.query('SELECT organization_id FROM operational_case')
    );
    assert.equal(seqPlantB.rowCount, EXPECTED_PLANT_B_COUNT, `Phase A Plant B expected ${EXPECTED_PLANT_B_COUNT} rows, got ${seqPlantB.rowCount}`);
    assert.ok(seqPlantB.rows.every((r) => r.organization_id === plantBId), 'Phase A Plant B leaked foreign org row');

    const seqEmpty = await withTenantQuery(pool, '', (c) =>
      c.query('SELECT organization_id FROM operational_case')
    );
    assert.equal(seqEmpty.rowCount, 0, `Phase A empty ctx expected 0 rows, got ${seqEmpty.rowCount}`);

    console.log(
      JSON.stringify({
        phase: 'A_SEQUENTIAL',
        status: 'PASS',
        role: role.role_name,
        poolMax: 1,
        demoOrgRows: seqDemo.rowCount,
        plantBRows: seqPlantB.rowCount,
        emptyCtxRows: seqEmpty.rowCount,
      })
    );

    // -----------------------------------------------------------------------
    // Phase B: 200 interleaved concurrent mixed-tenant requests + 20 failures
    // -----------------------------------------------------------------------
    const tasks = [];
    // Pattern per block of 10: 4 Demo Org, 4 Plant B, 1 Empty, 1 Injected Failure
    // Repeated 20 times => 80 Demo + 80 Plant B + 20 Empty + 20 Failure = 200 total.
    for (let block = 0; block < 20; block++) {
      tasks.push({ kind: 'demo', orgId: demoOrgId });
      tasks.push({ kind: 'plantB', orgId: plantBId });
      tasks.push({ kind: 'fail', orgId: block % 2 === 0 ? demoOrgId : plantBId });
      tasks.push({ kind: 'demo', orgId: demoOrgId });
      tasks.push({ kind: 'empty', orgId: '' });
      tasks.push({ kind: 'plantB', orgId: plantBId });
      tasks.push({ kind: 'demo', orgId: demoOrgId });
      tasks.push({ kind: 'plantB', orgId: plantBId });
      tasks.push({ kind: 'demo', orgId: demoOrgId });
      tasks.push({ kind: 'plantB', orgId: plantBId });
    }
    assert.equal(tasks.length, 200, 'Phase B must launch exactly 200 tasks');

    let demoOrgOk = 0;
    let plantBOk = 0;
    let emptyCtxOk = 0;
    let injectedRollbackOk = 0;
    let crossTenantLeaks = 0;
    let unexpectedErrors = 0;
    const seenPids = new Set([initialPid]);

    await Promise.all(
      tasks.map(async (task, idx) => {
        try {
          if (task.kind === 'fail') {
            let caughtDivZero = false;
            try {
              await withTenantQuery(pool, task.orgId, async (c) => {
                const p = await c.query('SELECT pg_backend_pid() AS pid');
                seenPids.add(p.rows[0].pid);
                await c.query('SELECT 1 / 0');
              });
            } catch (err) {
              if (err && err.code === '22012') {
                caughtDivZero = true;
              } else {
                throw err;
              }
            }
            if (caughtDivZero) {
              injectedRollbackOk++;
            } else {
              unexpectedErrors++;
            }
            return;
          }

          const res = await withTenantQuery(pool, task.orgId, async (c) => {
            const p = await c.query('SELECT pg_backend_pid() AS pid');
            seenPids.add(p.rows[0].pid);
            return c.query('SELECT organization_id FROM operational_case');
          });

          if (task.kind === 'empty') {
            if (res.rowCount !== 0) {
              crossTenantLeaks += res.rowCount;
              console.error(`LEAK at task ${idx} (empty): expected 0 rows, got ${res.rowCount}`);
            } else {
              emptyCtxOk++;
            }
          } else if (task.kind === 'demo') {
            const leaked = res.rows.filter((r) => r.organization_id !== demoOrgId).length;
            if (leaked > 0) {
              crossTenantLeaks += leaked;
              console.error(`LEAK at task ${idx} (demo): ${leaked} foreign rows`);
            } else if (res.rowCount !== EXPECTED_DEMO_COUNT) {
              unexpectedErrors++;
              console.error(`COUNT_MISMATCH at task ${idx} (demo): expected ${EXPECTED_DEMO_COUNT}, got ${res.rowCount}`);
            } else {
              demoOrgOk++;
            }
          } else if (task.kind === 'plantB') {
            const leaked = res.rows.filter((r) => r.organization_id !== plantBId).length;
            if (leaked > 0) {
              crossTenantLeaks += leaked;
              console.error(`LEAK at task ${idx} (plantB): ${leaked} foreign rows`);
            } else if (res.rowCount !== EXPECTED_PLANT_B_COUNT) {
              unexpectedErrors++;
              console.error(`COUNT_MISMATCH at task ${idx} (plantB): expected ${EXPECTED_PLANT_B_COUNT}, got ${res.rowCount}`);
            } else {
              plantBOk++;
            }
          }
        } catch (err) {
          unexpectedErrors++;
          console.error(`ERROR at task ${idx} (${task.kind}):`, err.message);
        }
      })
    );

    const summary = {
      phase: 'B_CONCURRENT_POOL_MAX_1',
      total: tasks.length,
      demoOrgOk,
      plantBOk,
      emptyCtxOk,
      injectedRollbackOk,
      crossTenantLeaks,
      unexpectedErrors,
      uniqueBackendPids: seenPids.size,
      status:
        crossTenantLeaks === 0 &&
        unexpectedErrors === 0 &&
        demoOrgOk === 80 &&
        plantBOk === 80 &&
        emptyCtxOk === 20 &&
        injectedRollbackOk === 20 &&
        seenPids.size === 1
          ? 'PASS'
          : 'FAIL',
    };

    console.log(JSON.stringify(summary));

    if (summary.status !== 'PASS') {
      process.exitCode = 1;
    }
  } finally {
    await pool.end();
  }
}

main().catch((err) => {
  console.error('FATAL:', err);
  process.exit(1);
});
