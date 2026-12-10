require('dotenv').config();
const http = require('node:http');
const { Pool } = require('pg');

const HOST = '127.0.0.1';
const PORT = Number(process.env.DB_VIEWER_PORT || 4000);
const ORG_NAME = process.env.SIGNUP_ORG_NAME || 'Demo Org';

const pool = new Pool({ connectionString: process.env.DATABASE_URL });

async function withViewerTx(fn) {
  const client = await pool.connect();
  try {
    await client.query('BEGIN READ ONLY');
    const orgRes = await client.query('SELECT signup_org_id($1) AS org_id', [ORG_NAME]);
    const orgId = orgRes.rows[0]?.org_id || null;
    if (orgId) {
      await client.query("SELECT set_config('app.current_org_id', $1, true)", [orgId]);
    }
    const result = await fn(client, orgId);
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
    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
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
  return tables;
}

async function readTable(client, tableName, limit, offset) {
  const valid = await client.query(
    "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = $1 ORDER BY ordinal_position",
    [tableName]
  );
  if (valid.rows.length === 0) throw new Error(`Unknown table: ${tableName}`);

  const cols = valid.rows.map((r) => r.column_name);
  const safeName = `"public"."${tableName.replace(/"/g, '""')}"`;
  const orderCol = ['created_at', 'updated_at', 'recorded_at', 'applied_at'].find((c) => cols.includes(c));
  const orderSql = orderCol ? `ORDER BY "${orderCol}" DESC NULLS LAST` : '';

  const totalRes = await client.query(`SELECT count(*)::int AS total FROM ${safeName}`);
  const rowsRes = await client.query(`SELECT * FROM ${safeName} ${orderSql} LIMIT $1 OFFSET $2`, [limit, offset]);
  const rows = rowsRes.rows.map((r) =>
    'password_hash' in r ? { ...r, password_hash: '*** (hidden)' } : r
  );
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
      try { resolve(raw ? JSON.parse(raw) : {}); } catch { reject(new Error('Invalid JSON')); }
    });
    req.on('error', reject);
  });
}

const HTML = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Operational Sense — DB Viewer</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; display: flex; height: 100vh; }
    aside { width: 250px; background: #1e293b; border-right: 1px solid #334155; display: flex; flex-direction: column; flex-shrink: 0; }
    aside header { padding: 14px 16px; border-bottom: 1px solid #334155; font-weight: 700; font-size: 14px; color: #38bdf8; }
    aside small { display: block; font-weight: 400; color: #94a3b8; margin-top: 2px; font-size: 11px; }
    #tables { overflow-y: auto; padding: 8px; flex: 1; }
    .tbl-btn { width: 100%; text-align: left; background: transparent; border: 0; color: #cbd5e1; padding: 8px 10px; border-radius: 6px; cursor: pointer; display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 2px; }
    .tbl-btn:hover { background: #334155; }
    .tbl-btn.active { background: #0284c7; color: #fff; font-weight: 600; }
    .badge { background: rgba(15,23,42,.5); padding: 1px 7px; border-radius: 999px; font-size: 11px; }
    main { flex: 1; display: flex; flex-direction: column; min-width: 0; }
    .toolbar { padding: 10px 16px; background: #1e293b; border-bottom: 1px solid #334155; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .toolbar h2 { margin: 0; font-size: 15px; margin-right: auto; }
    button.btn { background: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 6px; padding: 6px 12px; cursor: pointer; font-size: 12px; }
    button.btn:hover:not(:disabled) { background: #475569; }
    button.btn:disabled { opacity: .4; cursor: default; }
    input.search { background: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 6px 10px; font-size: 12px; width: 220px; }
    .sql-box { padding: 10px 16px; background: #162032; border-bottom: 1px solid #334155; display: none; gap: 8px; align-items: flex-start; }
    .sql-box.open { display: flex; }
    .sql-box textarea { flex: 1; background: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 8px; font-family: monospace; font-size: 12px; min-height: 54px; }
    .table-wrap { flex: 1; overflow: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; }
    th, td { border-bottom: 1px solid #1e293b; border-right: 1px solid #1e293b; padding: 7px 10px; text-align: left; max-width: 340px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    th { position: sticky; top: 0; background: #1e293b; color: #93c5fd; font-weight: 600; z-index: 1; }
    tr:hover td { background: #1e293b88; }
    td.null { color: #64748b; font-style: italic; }
    .status { padding: 16px; color: #94a3b8; font-size: 13px; }
    .err { color: #f87171; }
  </style>
</head>
<body>
  <aside>
    <header>Operational Sense DB<small id="dbInfo">Connecting…</small></header>
    <div id="tables"></div>
  </aside>
  <main>
    <div class="toolbar">
      <h2 id="title">Select a table</h2>
      <input class="search" id="filter" placeholder="Filter visible rows…" oninput="renderRows()" />
      <button class="btn" id="prevBtn" onclick="page(-1)" disabled>← Prev</button>
      <span id="pageInfo" style="font-size:12px;color:#94a3b8"></span>
      <button class="btn" id="nextBtn" onclick="page(1)" disabled>Next →</button>
      <button class="btn" onclick="toggleSql()">SQL Query</button>
      <button class="btn" onclick="reload()">Refresh</button>
    </div>
    <div class="sql-box" id="sqlBox">
      <textarea id="sqlInput" placeholder="SELECT recording_id, processing_status, created_at FROM recording ORDER BY created_at DESC LIMIT 25;"></textarea>
      <button class="btn" onclick="runSql()">Run SELECT</button>
    </div>
    <div class="table-wrap" id="content"><div class="status">Loading tables…</div></div>
  </main>
  <script>
    let currentTable = '', offset = 0, limit = 100, currentData = null;

    async function loadTables(pick) {
      const res = await fetch('/api/tables');
      const data = await res.json();
      if (!res.ok) { document.getElementById('content').innerHTML = '<div class="status err">' + esc(data.error) + '</div>'; return; }
      document.getElementById('dbInfo').textContent = data.orgName + ' (' + data.tables.length + ' tables)';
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
        const preferred = ['technician_draft', 'recording', 'transcription', 'extraction_draft', 'operational_case'].find(n => data.tables.some(t => t.name === n));
        selectTable(preferred || data.tables[0].name, 0);
      }
    }

    async function selectTable(name, newOffset) {
      currentTable = name;
      offset = Math.max(0, newOffset);
      for (const b of document.querySelectorAll('.tbl-btn')) b.classList.toggle('active', b.firstChild.textContent === name);
      const res = await fetch('/api/table?name=' + encodeURIComponent(name) + '&limit=' + limit + '&offset=' + offset);
      const data = await res.json();
      if (!res.ok) { document.getElementById('content').innerHTML = '<div class="status err">' + esc(data.error) + '</div>'; return; }
      currentData = data;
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
      if (!rows.length) { document.getElementById('content').innerHTML = '<div class="status">No matching rows.</div>'; return; }
      let html = '<table><thead><tr>' + currentData.columns.map(c => '<th>' + esc(c) + '</th>').join('') + '</tr></thead><tbody>';
      for (const r of rows) {
        html += '<tr>' + currentData.columns.map(c => {
          const v = r[c];
          if (v === null || v === undefined) return '<td class="null">null</td>';
          const text = typeof v === 'object' ? JSON.stringify(v) : String(v);
          return '<td title="' + esc(text) + '">' + esc(text) + '</td>';
        }).join('') + '</tr>';
      }
      document.getElementById('content').innerHTML = html + '</tbody></table>';
    }

    function page(dir) { if (currentTable) selectTable(currentTable, offset + dir * limit); }
    function reload() { loadTables(currentTable); if (currentTable) selectTable(currentTable, offset); }
    function toggleSql() { document.getElementById('sqlBox').classList.toggle('open'); }
    async function runSql() {
      const sql = document.getElementById('sqlInput').value.trim();
      if (!sql) return;
      const res = await fetch('/api/query', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ sql }) });
      const data = await res.json();
      if (!res.ok) { document.getElementById('content').innerHTML = '<div class="status err">' + esc(data.error) + '</div>'; return; }
      currentData = { name: 'Query Result', total: data.rows.length, columns: data.columns, rows: data.rows };
      document.getElementById('title').textContent = 'Query Result (' + data.rows.length + ' rows)';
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
      const data = await withViewerTx(async (client, orgId) => ({
        orgName: ORG_NAME,
        orgId,
        tables: await listTables(client),
      }));
      json(200, data);
      return;
    }
    if (req.method === 'GET' && url.pathname === '/api/table') {
      const name = url.searchParams.get('name') || '';
      const limit = Math.min(200, Math.max(1, Number(url.searchParams.get('limit') || 100)));
      const offset = Math.max(0, Number(url.searchParams.get('offset') || 0));
      const data = await withViewerTx((client) => readTable(client, name, limit, offset));
      json(200, data);
      return;
    }
    if (req.method === 'POST' && url.pathname === '/api/query') {
      const body = await readJsonBody(req);
      const sql = String(body.sql || '').trim();
      if (!/^(select|with|explain)\b/i.test(sql)) {
        json(400, { error: 'Only read-only SELECT / WITH / EXPLAIN queries are allowed.' });
        return;
      }
      const result = await withViewerTx((client) => client.query(sql));
      const columns = result.fields.map((f) => f.name);
      const rows = result.rows.map((r) => ('password_hash' in r ? { ...r, password_hash: '*** (hidden)' } : r));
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
