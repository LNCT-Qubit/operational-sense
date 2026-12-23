const path = require('node:path');
require('dotenv').config({ path: path.resolve(__dirname, '..', '.env') });
const http = require('node:http');
const { Pool } = require('pg');

const HOST = '127.0.0.1';
const PORT = Number(process.env.DB_VIEWER_PORT || 4000);
const DEFAULT_ORG_NAME = process.env.SIGNUP_ORG_NAME || 'Demo Org';

const PRIORITY_TABLES = [
  'operational_case',
  'historical_case',
  'case_decision_history',
  'case_decision_evidence',
  'troubleshooting_step',
  'guided_session_step',
  'case_verification',
  'technician_draft',
  'recording',
  'transcription',
  'extraction_draft',
  'sprint4_eval_query',
  'audit_log',
];

const ORDER_COLUMNS = [
  'created_at',
  'updated_at',
  'recorded_at',
  'decided_at',
  'promoted_at',
  'embedded_at',
  'applied_at',
  'step_order',
  'step_number',
  'case_reference',
];

const ORG_CONTEXTS = {
  demo: { label: DEFAULT_ORG_NAME, lookupName: DEFAULT_ORG_NAME },
  plant_b: { label: 'Utility Plant B (RLS Tenant)', lookupName: 'Utility Plant B (RLS Tenant)' },
  none: { label: 'None (RLS Fail-Closed)', lookupName: null },
};

function parseOrgMode(raw) {
  const value = String(raw || 'demo').trim();
  if (value === 'plant_b' || value === 'Utility Plant B (RLS Tenant)') return 'plant_b';
  if (value === 'none' || value === 'None (RLS Fail-Closed)') return 'none';
  return 'demo';
}

function getSafeDbTarget() {
  const raw = process.env.DATABASE_URL || '';
  if (!raw) return 'unconfigured';
  try {
    const u = new URL(raw);
    const host = u.hostname || '127.0.0.1';
    const port = u.port || '5432';
    const db = u.pathname.replace(/^\//, '') || 'opsense';
    const role = decodeURIComponent(u.username || 'opsense_app');
    return `${host}:${port}/${db} (${role})`;
  } catch {
    return 'invalid DATABASE_URL';
  }
}

const databaseUrl = process.env.DATABASE_URL;
if (!databaseUrl || !['localhost', '127.0.0.1', '[::1]'].includes(new URL(databaseUrl).hostname)) {
  throw new Error('The unauthenticated DB viewer requires a local DATABASE_URL');
}

const pool = new Pool({ connectionString: process.env.DATABASE_URL });

function formatEmbeddingValue(val) {
  if (val === null || val === undefined) return 'NULL (not embedded)';
  if (Array.isArray(val)) {
    const preview = val.slice(0, 3).map((x) => Number(x).toFixed(4)).join(', ');
    return `vector(${val.length}) [${preview}…]`;
  }
  const str = String(val).trim();
  if (str.startsWith('[') && str.endsWith(']')) {
    const parts = str.slice(1, -1).split(',').map((s) => s.trim()).filter(Boolean);
    const preview = parts.slice(0, 3).join(', ');
    return `vector(${parts.length}) [${preview}…]`;
  }
  return str;
}

function sanitizeRow(row) {
  const out = { ...row };
  if ('password_hash' in out) {
    out.password_hash = '*** (hidden)';
  }
  if ('embedding' in out) {
    out.embedding = formatEmbeddingValue(out.embedding);
  }
  return out;
}

function sortTables(tables) {
  const rank = new Map(PRIORITY_TABLES.map((name, i) => [name, i]));
  return [...tables].sort((a, b) => {
    const ra = rank.has(a.name) ? rank.get(a.name) : Number.MAX_SAFE_INTEGER;
    const rb = rank.has(b.name) ? rank.get(b.name) : Number.MAX_SAFE_INTEGER;
    if (ra !== rb) return ra - rb;
    return a.name.localeCompare(b.name);
  });
}

async function withViewerTx(orgModeRaw, fn) {
  const orgMode = parseOrgMode(orgModeRaw);
  const ctx = ORG_CONTEXTS[orgMode];
  const client = await pool.connect();
  try {
    await client.query('BEGIN READ ONLY');
    let orgId = null;
    if (ctx.lookupName) {
      const orgRes = await client.query('SELECT signup_org_id($1) AS org_id', [ctx.lookupName]);
      orgId = orgRes.rows[0]?.org_id || null;
      if (orgId) {
        await client.query("SELECT set_config('app.current_org_id', $1, true)", [orgId]);
      } else {
        await client.query("SELECT set_config('app.current_org_id', '', true)");
      }
    } else {
      await client.query("SELECT set_config('app.current_org_id', '', true)");
    }
    const result = await fn(client, { orgMode, orgLabel: ctx.label, orgId });
    await client.query('COMMIT');
    return result;
  } catch (err) {
    await client.query('ROLLBACK').catch(() => {});
    throw err;
  } finally {
    client.release();
  }
}

async function listTables(client) {
  const res = await client.query(
    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name",
  );
  const tables = [];
  for (const row of res.rows) {
    const name = row.table_name;
    await client.query('SAVEPOINT sp');
    try {
      const countRes = await client.query(`SELECT count(*)::int AS count FROM "public"."${name.replace(/"/g, '""')}"`);
      tables.push({ name, count: countRes.rows[0].count });
      await client.query('RELEASE SAVEPOINT sp');
    } catch {
      await client.query('ROLLBACK TO SAVEPOINT sp');
    }
  }
  return sortTables(tables);
}

async function readTable(client, tableName, limit, offset) {
  const valid = await client.query(
    "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = $1 ORDER BY ordinal_position",
    [tableName],
  );
  if (valid.rows.length === 0) throw new Error(`Unknown table: ${tableName}`);

  const cols = valid.rows.map((r) => r.column_name);
  const safeName = `"public"."${tableName.replace(/"/g, '""')}"`;
  const orderCol = ORDER_COLUMNS.find((c) => cols.includes(c));
  const orderSql = orderCol ? `ORDER BY "${orderCol}" DESC NULLS LAST` : '';

  const totalRes = await client.query(`SELECT count(*)::int AS total FROM ${safeName}`);
  const rowsRes = await client.query(`SELECT * FROM ${safeName} ${orderSql} LIMIT $1 OFFSET $2`, [limit, offset]);
  const rows = rowsRes.rows.map(sanitizeRow);
  return { name: tableName, total: totalRes.rows[0].total, columns: cols, rows };
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    let raw = '';
    req.on('data', (chunk) => {
      raw += chunk;
      if (raw.length > 64 * 1024) reject(new Error('Request too large'));
    });
    req.on('end', () => {
      try {
        resolve(raw ? JSON.parse(raw) : {});
      } catch {
        reject(new Error('Invalid JSON'));
      }
    });
    req.on('error', reject);
  });
}

const PRESET_QUERIES = {
  kb_health: {
    label: 'KB v2 & Embeddings Health',
    sql: `SELECT
  c.case_status,
  c.retrieval_eligibility,
  COUNT(*)::int AS total_cases,
  COUNT(h.case_id)::int AS historical_rows,
  COUNT(h.embedding)::int AS embedded_vectors,
  MIN(h.embedding_model) AS embedding_model,
  MIN(h.embedding_dimension) AS embedding_dim
FROM operational_case c
LEFT JOIN historical_case h ON h.case_id = c.case_id
WHERE c.deleted_at IS NULL
GROUP BY c.case_status, c.retrieval_eligibility
ORDER BY c.case_status, c.retrieval_eligibility`,
  },
  quarantine: {
    label: 'Quarantine Check',
    sql: `SELECT
  c.case_reference,
  c.equipment_class_id,
  c.case_status,
  c.retrieval_eligibility,
  CASE
    WHEN c.case_status = 'VERIFIED' AND c.retrieval_eligibility = 'eligible' AND c.deleted_at IS NULL THEN 'ELIGIBLE_FOR_SEARCH'
    ELSE 'QUARANTINED'
  END AS gate_state,
  h.status AS hc_status,
  (h.embedding IS NOT NULL) AS has_vector
FROM operational_case c
LEFT JOIN historical_case h ON h.case_id = c.case_id
ORDER BY gate_state DESC, c.case_reference
LIMIT 100`,
  },
  rls_tenant: {
    label: 'RLS Cross-Tenant Check',
    sql: `SELECT
  current_user AS db_role,
  NULLIF(current_setting('app.current_org_id', true), '') AS active_rls_org_id,
  (SELECT string_agg(name, ', ') FROM organization) AS visible_orgs,
  (SELECT COUNT(*)::int FROM operational_case WHERE deleted_at IS NULL) AS visible_cases,
  (SELECT COUNT(*)::int FROM historical_case) AS visible_vectors,
  (SELECT COUNT(*)::int FROM technician_draft) AS visible_drafts,
  (SELECT COUNT(*)::int FROM guided_session_step) AS visible_guided_steps`,
  },
  anti_rubber_stamp: {
    label: 'Anti-Rubber-Stamp Audit',
    sql: `SELECT
  c.case_reference,
  c.case_status,
  v.overall_decision,
  v.reviewer,
  v.review_date,
  v.audio_transcript_reviewed,
  v.outcome_validated,
  v.safety_tier_checked,
  v.review_duration_ms,
  v.rejection_reason
FROM case_verification v
JOIN operational_case c ON c.case_id = v.case_id
ORDER BY v.verification_id DESC
LIMIT 100`,
  },
};

const HTML = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Operational Sense — DB Viewer</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #F6F3EE; color: #1F1B18; display: flex; height: 100vh; }
    aside { width: 270px; background: #231E1A; border-right: 1px solid #3A322C; display: flex; flex-direction: column; flex-shrink: 0; color: #D6CEC5; }
    aside header { padding: 14px 16px; border-bottom: 1px solid #3A322C; }
    .brand { font-weight: 700; font-size: 14px; color: #FFFFFF; letter-spacing: 0.03em; }
    aside small { display: block; font-weight: 500; color: #A89F95; margin-top: 4px; font-size: 11px; word-break: break-all; }
    .rls-box { padding: 10px 14px; border-bottom: 1px solid #3A322C; background: #2A241F; }
    .rls-box label { display: block; font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: #A89F95; margin-bottom: 5px; font-weight: 600; }
    .rls-box select { width: 100%; background: #2F2823; color: #FFFFFF; border: 1px solid #4A4038; border-radius: 6px; padding: 6px 8px; font-size: 12px; cursor: pointer; }
    .rls-meta { margin-top: 5px; font-size: 10px; color: #A89F95; font-family: ui-monospace, monospace; word-break: break-all; }
    #tables { overflow-y: auto; padding: 8px; flex: 1; }
    .tbl-btn { width: 100%; text-align: left; background: transparent; border: 0; color: #D6CEC5; padding: 7px 10px; border-radius: 6px; cursor: pointer; display: flex; justify-content: space-between; align-items: center; font-size: 12.5px; margin-bottom: 2px; }
    .tbl-btn:hover { background: #2F2823; color: #FFFFFF; }
    .tbl-btn.active { background: #C2590A; color: #FFFFFF; font-weight: 600; }
    .badge { background: rgba(0, 0, 0, .28); padding: 1px 7px; border-radius: 999px; font-size: 11px; color: #EAE4DC; }
    .tbl-btn.active .badge { background: rgba(255, 255, 255, .22); color: #FFFFFF; }
    main { flex: 1; display: flex; flex-direction: column; min-width: 0; background: #F6F3EE; }
    .toolbar { padding: 10px 16px; background: #FFFFFF; border-bottom: 1px solid #E2DBD2; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .toolbar h2 { margin: 0; font-size: 15px; margin-right: auto; color: #1F1B18; }
    .readonly-pill { background: #E6F4EC; color: #216E4E; border: 1px solid #B7DEC6; font-size: 11px; font-weight: 600; padding: 3px 8px; border-radius: 999px; }
    button.btn { background: #FFFFFF; color: #1F1B18; border: 1px solid #D5CCC1; border-radius: 6px; padding: 6px 11px; cursor: pointer; font-size: 12px; font-weight: 500; }
    button.btn:hover:not(:disabled) { background: #EFEAE2; }
    button.btn.primary { background: #C2590A; color: #FFFFFF; border-color: #C2590A; }
    button.btn.primary:hover:not(:disabled) { background: #A64A06; }
    button.btn:disabled { opacity: .45; cursor: default; }
    input.search { background: #FFFFFF; color: #1F1B18; border: 1px solid #D5CCC1; border-radius: 6px; padding: 6px 10px; font-size: 12px; width: 210px; }
    .presets-bar { padding: 8px 16px; background: #EFEAE2; border-bottom: 1px solid #E2DBD2; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .presets-bar span { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: #6B6259; }
    .preset-btn { background: #FFFFFF; color: #1F1B18; border: 1px solid #D5CCC1; border-radius: 6px; padding: 4px 10px; font-size: 11.5px; cursor: pointer; font-weight: 500; }
    .preset-btn:hover { border-color: #C2590A; color: #C2590A; }
    .sql-box { padding: 10px 16px; background: #FAF7F2; border-bottom: 1px solid #E2DBD2; display: none; gap: 8px; align-items: flex-start; }
    .sql-box.open { display: flex; }
    .sql-box textarea { flex: 1; background: #FFFFFF; color: #1F1B18; border: 1px solid #D5CCC1; border-radius: 6px; padding: 8px; font-family: ui-monospace, monospace; font-size: 12px; min-height: 70px; }
    .table-wrap { flex: 1; overflow: auto; margin: 12px 16px; background: #FFFFFF; border: 1px solid #E2DBD2; border-radius: 8px; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; }
    th, td { border-bottom: 1px solid #E2DBD2; border-right: 1px solid #EAE4DC; padding: 7px 10px; text-align: left; max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    th { position: sticky; top: 0; background: #EFEAE2; color: #1F1B18; font-weight: 600; z-index: 1; border-bottom: 1px solid #D5CCC1; }
    td { cursor: pointer; color: #1F1B18; }
    tr:hover td { background: #FAF7F2; }
    td.null { color: #8A7F74; font-style: italic; }
    td.vec { color: #216E4E; font-family: ui-monospace, monospace; font-size: 11px; }
    .status { padding: 20px; color: #6B6259; font-size: 13px; }
    .err { color: #B42318; font-weight: 500; }
    .drawer-backdrop { position: fixed; inset: 0; background: rgba(31, 27, 24, 0.38); display: none; justify-content: flex-end; z-index: 50; }
    .drawer-backdrop.open { display: flex; }
    .drawer { width: min(520px, 92vw); height: 100%; background: #FFFFFF; border-left: 1px solid #E2DBD2; display: flex; flex-direction: column; box-shadow: -6px 0 24px rgba(0,0,0,0.12); }
    .drawer-head { padding: 14px 16px; border-bottom: 1px solid #E2DBD2; background: #FAF7F2; display: flex; align-items: center; justify-content: space-between; gap: 10px; }
    .drawer-head strong { font-size: 14px; color: #1F1B18; }
    .drawer-body { padding: 16px; overflow: auto; flex: 1; }
    .drawer-meta { font-size: 11.5px; color: #6B6259; margin-bottom: 10px; }
    .drawer-pre { margin: 0; padding: 12px; background: #F6F3EE; border: 1px solid #E2DBD2; border-radius: 6px; font-family: ui-monospace, monospace; font-size: 12px; white-space: pre-wrap; word-break: break-word; color: #1F1B18; line-height: 1.45; }
  </style>
</head>
<body>
  <aside>
    <header>
      <div class="brand">OPERATIONAL SENSE DB</div>
      <small id="dbInfo">Connecting…</small>
    </header>
    <div class="rls-box">
      <label for="orgSelect">Tenant RLS Context</label>
      <select id="orgSelect" onchange="switchOrg()">
        <option value="demo">Demo Org (default)</option>
        <option value="plant_b">Utility Plant B (RLS Tenant)</option>
        <option value="none">None (RLS Fail-Closed)</option>
      </select>
      <div class="rls-meta" id="rlsInfo">org: resolving…</div>
    </div>
    <div id="tables"></div>
  </aside>
  <main>
    <div class="toolbar">
      <h2 id="title">Select a table</h2>
      <span class="readonly-pill">READ ONLY · RLS ACTIVE</span>
      <input class="search" id="filter" placeholder="Filter visible rows…" oninput="renderRows()" />
      <button class="btn" id="prevBtn" onclick="page(-1)" disabled>← Prev</button>
      <span id="pageInfo" style="font-size:12px;color:#6B6259"></span>
      <button class="btn" id="nextBtn" onclick="page(1)" disabled>Next →</button>
      <button class="btn" onclick="toggleSql()">SQL Query</button>
      <button class="btn" onclick="reload()">Refresh</button>
    </div>
    <div class="presets-bar">
      <span>Presets:</span>
      <button class="preset-btn" onclick="runPreset('kb_health')">KB v2 &amp; Embeddings Health</button>
      <button class="preset-btn" onclick="runPreset('quarantine')">Quarantine Check</button>
      <button class="preset-btn" onclick="runPreset('rls_tenant')">RLS Cross-Tenant Check</button>
      <button class="preset-btn" onclick="runPreset('anti_rubber_stamp')">Anti-Rubber-Stamp Audit</button>
    </div>
    <div class="sql-box" id="sqlBox">
      <textarea id="sqlInput" placeholder="SELECT case_reference, case_status, retrieval_eligibility FROM operational_case LIMIT 25;"></textarea>
      <button class="btn primary" onclick="runSql()">Run SELECT</button>
    </div>
    <div class="table-wrap" id="content"><div class="status">Loading tables…</div></div>
  </main>
  <div class="drawer-backdrop" id="drawerBackdrop" onclick="if (event.target === this) closeDrawer()">
    <div class="drawer">
      <div class="drawer-head">
        <strong id="drawerTitle">Cell Inspector</strong>
        <div style="display:flex;gap:6px;">
          <button class="btn" onclick="copyDrawer()">Copy</button>
          <button class="btn" onclick="closeDrawer()">Close</button>
        </div>
      </div>
      <div class="drawer-body">
        <div class="drawer-meta" id="drawerMeta"></div>
        <pre class="drawer-pre" id="drawerText"></pre>
      </div>
    </div>
  </div>
  <script>
    const PRESETS = ${JSON.stringify(PRESET_QUERIES)};
    let currentTable = '', offset = 0, limit = 100, currentData = null, lastQuerySql = '';

    function getOrg() {
      return document.getElementById('orgSelect').value || 'demo';
    }

    async function loadTables(pick) {
      const res = await fetch('/api/tables?org=' + encodeURIComponent(getOrg()));
      const data = await res.json();
      if (!res.ok) {
        document.getElementById('content').innerHTML = '<div class="status err">' + esc(data.error) + '</div>';
        return;
      }
      document.getElementById('dbInfo').textContent = data.dbTarget + ' · ' + data.tables.length + ' tables';
      document.getElementById('rlsInfo').textContent = data.orgId ? ('org_id: ' + data.orgId) : 'org_id: <unset> (fail-closed)';
      const box = document.getElementById('tables');
      box.innerHTML = '';
      for (const t of data.tables) {
        const b = document.createElement('button');
        b.className = 'tbl-btn' + (t.name === (pick || currentTable) ? ' active' : '');
        b.innerHTML = '<span>' + esc(t.name) + '</span><span class="badge">' + t.count + '</span>';
        b.onclick = () => selectTable(t.name, 0);
        box.appendChild(b);
      }
      if (!currentTable && data.tables.length) {
        const preferred = ['operational_case', 'historical_case', 'technician_draft', 'recording'].find(n => data.tables.some(t => t.name === n));
        selectTable(preferred || data.tables[0].name, 0);
      }
    }

    async function selectTable(name, newOffset) {
      currentTable = name;
      lastQuerySql = '';
      offset = Math.max(0, newOffset);
      for (const b of document.querySelectorAll('.tbl-btn')) b.classList.toggle('active', b.firstChild.textContent === name);
      const res = await fetch('/api/table?name=' + encodeURIComponent(name) + '&limit=' + limit + '&offset=' + offset + '&org=' + encodeURIComponent(getOrg()));
      const data = await res.json();
      if (!res.ok) {
        document.getElementById('content').innerHTML = '<div class="status err">' + esc(data.error) + '</div>';
        return;
      }
      currentData = { ...data, isQuery: false };
      document.getElementById('title').textContent = data.name + ' (' + data.total + ' rows)';
      document.getElementById('prevBtn').disabled = offset === 0;
      document.getElementById('nextBtn').disabled = offset + limit >= data.total;
      document.getElementById('pageInfo').textContent = data.total ? (offset + 1) + '–' + Math.min(offset + limit, data.total) + ' of ' + data.total : '0 rows';
      renderRows();
    }

    function renderRows() {
      if (!currentData) return;
      const q = document.getElementById('filter').value.trim().toLowerCase();
      const rows = q ? currentData.rows.filter(r => JSON.stringify(r).toLowerCase().includes(q)) : currentData.rows;
      if (!rows.length) {
        document.getElementById('content').innerHTML = '<div class="status">No matching rows visible under current RLS context.</div>';
        return;
      }
      currentData.visibleRows = rows;
      let html = '<table><thead><tr>' + currentData.columns.map(c => '<th>' + esc(c) + '</th>').join('') + '</tr></thead><tbody>';
      rows.forEach((r, idx) => {
        html += '<tr>' + currentData.columns.map(c => {
          const v = r[c];
          if (v === null || v === undefined) {
            return '<td class="null" data-row="' + idx + '" data-col="' + esc(c) + '">null</td>';
          }
          const text = typeof v === 'object' ? JSON.stringify(v) : String(v);
          const isVec = c === 'embedding' || text === 'NULL (not embedded)';
          const cls = text === 'NULL (not embedded)' ? ' class="null"' : (isVec ? ' class="vec"' : '');
          return '<td' + cls + ' title="' + esc(text) + '" data-row="' + idx + '" data-col="' + esc(c) + '">' + esc(text) + '</td>';
        }).join('') + '</tr>';
      });
      document.getElementById('content').innerHTML = html + '</tbody></table>';
    }

    document.getElementById('content').addEventListener('click', (e) => {
      const td = e.target.closest('td[data-col]');
      if (td) inspectCell(Number(td.dataset.row), td.dataset.col);
    });

    function inspectCell(rowIdx, colName) {
      const rows = currentData?.visibleRows || currentData?.rows || [];
      const row = rows[rowIdx];
      if (!row) return;
      const raw = row[colName];
      let formatted = 'null';
      if (raw !== null && raw !== undefined) {
        if (typeof raw === 'object') {
          formatted = JSON.stringify(raw, null, 2);
        } else {
          const str = String(raw);
          try {
            if ((str.startsWith('{') && str.endsWith('}')) || (str.startsWith('[') && str.endsWith(']'))) {
              formatted = JSON.stringify(JSON.parse(str), null, 2);
            } else {
              formatted = str;
            }
          } catch {
            formatted = str;
          }
        }
      }
      document.getElementById('drawerTitle').textContent = colName;
      document.getElementById('drawerMeta').textContent = (currentData?.name || 'Result') + ' · Row #' + (rowIdx + 1) + (row.case_reference ? ' · ' + row.case_reference : '');
      document.getElementById('drawerText').textContent = formatted;
      document.getElementById('drawerBackdrop').classList.add('open');
    }

    function closeDrawer() { document.getElementById('drawerBackdrop').classList.remove('open'); }
    function copyDrawer() { navigator.clipboard?.writeText(document.getElementById('drawerText').textContent || ''); }
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeDrawer(); });

    function page(dir) { if (currentTable) selectTable(currentTable, offset + dir * limit); }
    async function switchOrg() {
      await loadTables(currentTable);
      if (currentData?.isQuery && lastQuerySql) {
        document.getElementById('sqlInput').value = lastQuerySql;
        await runSql();
      } else if (currentTable) {
        await selectTable(currentTable, 0);
      }
    }
    function reload() { switchOrg(); }
    function toggleSql() { document.getElementById('sqlBox').classList.toggle('open'); }

    function runPreset(key) {
      const p = PRESETS[key];
      if (!p) return;
      document.getElementById('sqlBox').classList.add('open');
      document.getElementById('sqlInput').value = p.sql;
      runSql(p.label);
    }

    async function runSql(label) {
      const sql = document.getElementById('sqlInput').value.trim();
      if (!sql) return;
      lastQuerySql = sql;
      const res = await fetch('/api/query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sql, org: getOrg() }),
      });
      const data = await res.json();
      if (!res.ok) {
        document.getElementById('content').innerHTML = '<div class="status err">' + esc(data.error) + '</div>';
        return;
      }
      const titleText = label ? label : 'Query Result';
      currentData = { name: titleText, total: data.rows.length, columns: data.columns, rows: data.rows, isQuery: true };
      document.getElementById('title').textContent = titleText + ' (' + data.rows.length + ' rows)';
      document.getElementById('prevBtn').disabled = true;
      document.getElementById('nextBtn').disabled = true;
      document.getElementById('pageInfo').textContent = '';
      renderRows();
    }

    function esc(s) { return String(s).replace(/[&<>"']/g, m => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[m])); }
    loadTables();
  </script>
</body>
</html>`;

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || '/', `http://${HOST}:${PORT}`);
  const json = (code, data) => {
    res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
    res.end(JSON.stringify(data));
  };

  try {
    if (req.method === 'GET' && url.pathname === '/') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(HTML);
      return;
    }
    if (req.method === 'GET' && url.pathname === '/api/tables') {
      const orgMode = url.searchParams.get('org') || 'demo';
      const data = await withViewerTx(orgMode, async (client, ctx) => ({
        orgMode: ctx.orgMode,
        orgName: ctx.orgLabel,
        orgId: ctx.orgId,
        dbTarget: getSafeDbTarget(),
        tables: await listTables(client),
      }));
      json(200, data);
      return;
    }
    if (req.method === 'GET' && url.pathname === '/api/table') {
      const name = url.searchParams.get('name') || '';
      const orgMode = url.searchParams.get('org') || 'demo';
      const limit = Math.min(200, Math.max(1, Number(url.searchParams.get('limit') || 100)));
      const offset = Math.max(0, Number(url.searchParams.get('offset') || 0));
      const data = await withViewerTx(orgMode, (client) => readTable(client, name, limit, offset));
      json(200, data);
      return;
    }
    if (req.method === 'POST' && url.pathname === '/api/query') {
      const body = await readJsonBody(req);
      const sql = String(body.sql || '').trim().replace(/;+\s*$/, '');
      const orgMode = body.org || url.searchParams.get('org') || 'demo';
      if (!/^(select|with|explain)\b/i.test(sql) || sql.includes(';')) {
        json(400, { error: 'Only single read-only SELECT / WITH / EXPLAIN queries are allowed.' });
        return;
      }
      const result = await withViewerTx(orgMode, (client) => client.query(sql));
      const columns = result.fields.map((f) => f.name);
      const rows = result.rows.map(sanitizeRow);
      json(200, { columns, rows });
      return;
    }
    json(404, { error: 'Not found' });
  } catch (err) {
    json(500, { error: err instanceof Error ? err.message : 'Database query failed' });
  }
});

server.listen(PORT, HOST, () => {
  console.log(`DB Viewer listening on http://${HOST}:${PORT}`);
});
