const fs = require('fs');
const path = require('path');
const net = require('net');
const crypto = require('crypto');
const { spawn, spawnSync } = require('child_process');

const isWin = process.platform === 'win32';
const root = __dirname;
const dbDir = path.join(root, 'database');
const aiDir = path.join(root, 'services', 'ai-engine');
const retrievalDir = path.join(root, 'services', 'AI_Retrieval');
const backendDir = path.join(root, 'services', 'backend');
const webDir = path.join(root, 'apps', 'web');
const uploadsDir = path.join(backendDir, 'var', 'uploads');
const DEFAULT_DB_URL = 'postgresql://opsense_app:opsense_app_dev@127.0.0.1:5432/opsense';

// 1. Ensure shared upload directory and all .env files exist
fs.mkdirSync(uploadsDir, { recursive: true });
for (const dir of [dbDir, backendDir, aiDir, retrievalDir, webDir]) {
  const envFile = path.join(dir, '.env');
  const exampleFile = path.join(dir, '.env.example');
  if (!fs.existsSync(envFile) && fs.existsSync(exampleFile)) {
    fs.copyFileSync(exampleFile, envFile);
    console.log(`[SETUP] Created ${path.relative(root, envFile)} from .env.example`);
  }
}

// 2. Auto-heal fresh services/backend/.env safely without overwriting custom developer setups
function healBackendEnv() {
  const envPath = path.join(backendDir, '.env');
  if (!fs.existsSync(envPath)) return;
  let content = fs.readFileSync(envPath, 'utf8');
  let changed = false;

  if (/^JWT_SECRET=\s*$/m.test(content)) {
    const secret = crypto.randomBytes(32).toString('hex');
    content = content.replace(/^JWT_SECRET=\s*$/m, `JWT_SECRET=${secret}`);
    changed = true;
    console.log('[SETUP] Generated 64-char JWT_SECRET in services/backend/.env');
  }
  if (/^DATABASE_URL=.*CHANGE_ME/m.test(content)) {
    content = content.replace(/^DATABASE_URL=.*CHANGE_ME.*$/m, `DATABASE_URL=${DEFAULT_DB_URL}`);
    changed = true;
    console.log('[SETUP] Updated placeholder DATABASE_URL in services/backend/.env');
  }
  if (changed) fs.writeFileSync(envPath, content, 'utf8');
}
healBackendEnv();

function healRetrievalEnv() {
  const envPath = path.join(retrievalDir, '.env');
  if (!fs.existsSync(envPath)) return;
  let content = fs.readFileSync(envPath, 'utf8');
  if (!content.includes('CHANGE_ME')) return;

  content = content
    .replace(/^POSTGRES_PASSWORD=.*CHANGE_ME.*$/m, 'POSTGRES_PASSWORD=postgres')
    .replace(/^OPSENSE_APP_PASSWORD=.*CHANGE_ME.*$/m, 'OPSENSE_APP_PASSWORD=opsense_app_dev')
    .replace(/^DB_HOST=localhost\s*$/m, 'DB_HOST=127.0.0.1')
    .replace(/^DB_PORT=\s*$/m, 'DB_PORT=5432')
    .replace(/^POSTGRES_DB=\s*$/m, 'POSTGRES_DB=opsense')
    .replace(/^OPSENSE_APP_USER=\s*$/m, 'OPSENSE_APP_USER=opsense_app')
    .replace(/^OPSENSE_ORG_ID=\s*$/m, 'OPSENSE_ORG_ID=b2a7dce7-b449-4381-ba3b-b520f2c88c2e');
  fs.writeFileSync(envPath, content, 'utf8');
  console.log('[SETUP] Updated placeholder passwords in services/AI_Retrieval/.env with Docker defaults');
}
healRetrievalEnv();

// 3. Auto-install missing Node.js and Python dependencies
for (const dir of [backendDir, webDir]) {
  if (!fs.existsSync(path.join(dir, 'node_modules'))) {
    console.log(`[SETUP] Installing npm packages in ${path.relative(root, dir)}...`);
    const res = spawnSync('npm', ['install'], { cwd: dir, stdio: 'inherit', shell: true });
    if (res.status !== 0) {
      console.error(`[ERROR] npm install failed in ${path.relative(root, dir)}.`);
      process.exit(1);
    }
  }
}

const sysPython = isWin ? 'python' : 'python3';
const venvDir = path.join(aiDir, '.venv');
const venvPython = isWin
  ? path.join(venvDir, 'Scripts', 'python.exe')
  : path.join(venvDir, 'bin', 'python');

const hasSysWhisper = spawnSync(sysPython, ['-c', 'import faster_whisper'], { stdio: 'ignore' }).status === 0;
if (!fs.existsSync(venvPython) && !hasSysWhisper && spawnSync(sysPython, ['--version'], { stdio: 'ignore' }).status === 0) {
  console.log('[SETUP] Creating Python virtual environment in services/ai-engine/.venv...');
  if (spawnSync(sysPython, ['-m', 'venv', '.venv'], { cwd: aiDir, stdio: 'inherit' }).status === 0) {
    const reqFile = path.join(aiDir, 'requirements.txt');
    const pipArgs = fs.existsSync(reqFile)
      ? ['-m', 'pip', 'install', '-r', reqFile]
      : ['-m', 'pip', 'install', 'faster-whisper', 'python-dotenv'];
    if (spawnSync(venvPython, pipArgs, { cwd: aiDir, stdio: 'inherit' }).status !== 0) {
      fs.rmSync(venvDir, { recursive: true, force: true });
    }
  }
}
const pythonExe = fs.existsSync(venvPython) ? venvPython : sysPython;
const retrievalVenvPython = isWin
  ? path.join(retrievalDir, '.venv', 'Scripts', 'python.exe')
  : path.join(retrievalDir, '.venv', 'bin', 'python');
const retrievalPython = fs.existsSync(retrievalVenvPython) ? retrievalVenvPython : pythonExe;

// 4. Parse DATABASE_URL safely via URL API
function parseDbConfig() {
  const envPath = path.join(backendDir, '.env');
  const urlMatch = fs.existsSync(envPath)
    ? fs.readFileSync(envPath, 'utf8').match(/^DATABASE_URL=(.+)$/m)
    : null;
  const url = urlMatch ? urlMatch[1].trim() : DEFAULT_DB_URL;
  try {
    const parsed = new URL(url);
    return {
      url,
      host: parsed.hostname || '127.0.0.1',
      port: parsed.port ? Number(parsed.port) : 5432,
      dbName: parsed.pathname.replace(/^\//, '') || 'opsense',
      user: decodeURIComponent(parsed.username || 'opsense_app'),
      password: decodeURIComponent(parsed.password || 'opsense_app_dev'),
    };
  } catch (err) {
    console.error(`[ERROR] Invalid DATABASE_URL in services/backend/.env: ${err.message}`);
    process.exit(1);
  }
}

function checkPort(host, port) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host, port });
    socket.setTimeout(2000);
    socket.on('connect', () => { socket.destroy(); resolve(true); });
    socket.on('error', () => { socket.destroy(); resolve(false); });
    socket.on('timeout', () => { socket.destroy(); resolve(false); });
  });
}

function isOpsenseDbRunning() {
  const res = spawnSync('docker', ['inspect', '-f', '{{.State.Running}}', 'opsense-db'], { encoding: 'utf8' });
  return res.status === 0 && (res.stdout || '').trim() === 'true';
}

function opsenseDbHostPortMatches(port) {
  if (!isOpsenseDbRunning()) return false;
  const p = spawnSync('docker', ['port', 'opsense-db', '5432'], { encoding: 'utf8' });
  return p.status === 0 && (p.stdout || '').includes(`:${port}`);
}

async function checkPostgresReady(db) {
  if (!(await checkPort(db.host, db.port))) return false;
  try {
    const { Client } = require(path.join(backendDir, 'node_modules', 'pg'));
    const client = new Client({ connectionString: db.url, connectionTimeoutMillis: 2000 });
    await client.connect();
    await client.query('SELECT 1');
    await client.end().catch(() => {});
    return true;
  } catch (err) {
    // Valid 5-char PG errors (e.g. 28P01 auth, 3D000 missing db) other than 57P03 mean Postgres IS awake.
    return typeof err?.code === 'string' && /^[0-9A-Z]{5}$/.test(err.code) && err.code !== '57P03';
  }
}

async function ensurePostgres(db) {
  if (await checkPort(db.host, db.port)) {
    if (db.port === 5432 && !isOpsenseDbRunning()) {
      console.warn('[WARN] Port 5432 is already accepting connections, but Docker container "opsense-db" is NOT running.');
      console.warn('       A local Windows/macOS PostgreSQL service may be occupying port 5432.');
      console.warn('       Stop your local PostgreSQL service if you intended to use Docker opsense-db.');
    }
    if (await checkPostgresReady(db)) return true;
  } else {
    console.log(`[SETUP] PostgreSQL not ready at ${db.host}:${db.port}. Starting Docker opsense-db...`);
    if (spawnSync('docker', ['start', 'opsense-db'], { stdio: 'inherit' }).status !== 0) {
      spawnSync('docker', ['compose', '-f', 'docker-compose.yml', 'up', '-d'], { cwd: dbDir, stdio: 'inherit' });
    }
  }

  for (let i = 0; i < 20; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    if (await checkPostgresReady(db)) return true;
  }
  return false;
}

function isLocalDbHost(host) {
  const normalized = String(host || '').trim().toLowerCase();
  return (
    normalized === 'localhost' ||
    normalized === '127.0.0.1' ||
    normalized === '::1' ||
    normalized === '[::1]' ||
    normalized === 'opsense-db'
  );
}

function applyMigrationsIfNeeded(db) {
  if (!isLocalDbHost(db.host)) {
    console.warn(`[WARN] Refusing to auto-migrate, auto-seed, or ALTER ROLE on non-local DB host "${db.host}".`);
    return;
  }
  const useDocker = opsenseDbHostPortMatches(db.port) || (db.port === 5432 && isOpsenseDbRunning());
  if (!useDocker && spawnSync('psql', ['--version'], { stdio: 'ignore' }).status !== 0) {
    console.warn('[WARN] Docker opsense-db is not active for this target and local psql was not found; skipping auto-migrations.');
    return;
  }

  const runPsql = (args, input, capture = false) => {
    const baseArgs = useDocker
      ? ['exec', '-i', 'opsense-db', 'psql', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', ...args]
      : ['-w', '-v', 'ON_ERROR_STOP=1', '-h', db.host, '-p', String(db.port), '-U', 'postgres', ...args];
    const cmd = useDocker ? 'docker' : 'psql';
    return spawnSync(cmd, baseArgs, {
      input,
      encoding: 'utf8',
      stdio: capture ? ['pipe', 'pipe', 'pipe'] : [input !== undefined ? 'pipe' : 'ignore', 'inherit', 'inherit'],
    });
  };

  const escapedDb = db.dbName.replace(/'/g, "''");
  const dbCheck = runPsql(['-d', 'postgres', '-tAc', `SELECT 1 FROM pg_database WHERE datname = '${escapedDb}'`], undefined, true);
  if (dbCheck.status !== 0) {
    throw new Error(dbCheck.stderr || 'Failed to inspect PostgreSQL databases.');
  }
  if ((dbCheck.stdout || '').trim() !== '1') {
    console.log(`[SETUP] Creating database "${db.dbName}"...`);
    const created = runPsql(['-d', 'postgres', '-c', `CREATE DATABASE "${db.dbName.replace(/"/g, '""')}";`]);
    if (created.status !== 0) throw new Error(`Failed to create database ${db.dbName}.`);
  }

  const trackSql = 'CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW());';
  if (runPsql(['-d', db.dbName, '-c', trackSql]).status !== 0) {
    throw new Error('Failed to ensure schema_migrations tracking table.');
  }

  const revokeMigrationsSql = `DO $$
BEGIN
  IF to_regclass('public.schema_migrations') IS NOT NULL
     AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'opsense_app') THEN
    EXECUTE 'REVOKE SELECT ON TABLE public.schema_migrations FROM opsense_app';
  END IF;
END $$;`;
  if (runPsql(['-d', db.dbName, '-c', revokeMigrationsSql]).status !== 0) {
    throw new Error('Failed to revoke SELECT on schema_migrations from opsense_app.');
  }

  const migDir = path.join(dbDir, 'migrations');
  const migrationFiles = fs
    .readdirSync(migDir)
    .filter((f) => f.endsWith('.sql') && !f.endsWith('.down.sql'))
    .sort();

  const seenPrefixes = new Map();
  for (const file of migrationFiles) {
    const match = file.match(/^(\d+)_/);
    if (!match) continue;
    const prefix = match[1];
    if (seenPrefixes.has(prefix)) {
      throw new Error(`Duplicate migration numeric prefix '${prefix}': '${seenPrefixes.get(prefix)}' and '${file}'.`);
    }
    seenPrefixes.set(prefix, file);
  }

  for (const file of migrationFiles) {
    const escapedFile = file.replace(/'/g, "''");
    const applied = runPsql(
      ['-d', db.dbName, '-tAc', `SELECT 1 FROM schema_migrations WHERE filename = '${escapedFile}'`],
      undefined,
      true,
    );
    if (applied.status === 0 && (applied.stdout || '').trim() === '1') continue;

    console.log(`[SETUP] Applying migration ${file}...`);
    const sqlText = fs.readFileSync(path.join(migDir, file), 'utf8');
    const hasOwnTxn = /^\s*BEGIN\s*;/im.test(sqlText) && /^\s*COMMIT\s*;/im.test(sqlText);
    const migArgs = hasOwnTxn ? ['-d', db.dbName] : ['--single-transaction', '-d', db.dbName];
    const res = runPsql(migArgs, sqlText);
    if (res.status !== 0) throw new Error(`Migration ${file} failed.`);

    const rec = runPsql([
      '-d',
      db.dbName,
      '-c',
      `INSERT INTO schema_migrations (filename) VALUES ('${escapedFile}') ON CONFLICT (filename) DO NOTHING;`,
    ]);
    if (rec.status !== 0) throw new Error(`Failed to record migration ${file}.`);
  }

  // Re-apply least-privilege revoke after migrations (in case 007 ran GRANT SELECT ON ALL TABLES).
  if (runPsql(['-d', db.dbName, '-c', revokeMigrationsSql]).status !== 0) {
    throw new Error('Failed to re-apply REVOKE SELECT on schema_migrations from opsense_app.');
  }

  const roleCheck = runPsql(['-d', 'postgres', '-tAc', "SELECT 1 FROM pg_roles WHERE rolname = 'opsense_app'"], undefined, true);
  if (roleCheck.status === 0 && (roleCheck.stdout || '').trim() === '1') {
    const escapedPass = db.password.replace(/'/g, "''");
    const syncRole = runPsql(['-d', db.dbName, '-c', `ALTER ROLE opsense_app WITH PASSWORD '${escapedPass}';`]);
    if (syncRole.status !== 0) throw new Error('Failed to sync opsense_app role password.');
  }

  const seedFile = path.join(dbDir, 'seeds', '010_seed_reference_from_m06.sql');
  const eqCount = runPsql(['-d', db.dbName, '-tAc', 'SELECT COUNT(*)::int FROM equipment_class'], undefined, true);
  if (fs.existsSync(seedFile) && eqCount.status === 0 && (eqCount.stdout || '').trim() === '0') {
    console.log('[SETUP] Seeding baseline equipment taxonomy (010_seed_reference_from_m06.sql)...');
    runPsql(['-d', db.dbName], fs.readFileSync(seedFile, 'utf8'));
  }

  const assetSeedFile = path.join(dbDir, 'seeds', '020_seed_asset_hierarchy.sql');
  const assetCount = runPsql(['-d', db.dbName, '-tAc', 'SELECT COUNT(*)::int FROM asset_node'], undefined, true);
  if (fs.existsSync(assetSeedFile) && assetCount.status === 0 && (assetCount.stdout || '').trim() === '0') {
    console.log('[SETUP] Seeding asset hierarchy (020_seed_asset_hierarchy.sql)...');
    const res = runPsql(['-d', db.dbName], fs.readFileSync(assetSeedFile, 'utf8'));
    if (res.status !== 0) throw new Error('Failed to apply 020_seed_asset_hierarchy.sql.');
  }

  const kbV2Seed = path.join(dbDir, 'seed_data', '030_seed_kb_v2_adapted.sql');
  const caseCount = runPsql(['-d', db.dbName, '-tAc', 'SELECT COUNT(*)::int FROM operational_case'], undefined, true);
  if (fs.existsSync(kbV2Seed) && caseCount.status === 0 && (caseCount.stdout || '').trim() === '0') {
    console.log('[SETUP] Fresh database detected (0 operational cases). Seeding KB v2 dataset (80 cases / 560 steps)...');
    const res = runPsql(['-d', db.dbName], fs.readFileSync(kbV2Seed, 'utf8'));
    if (res.status !== 0) throw new Error('Failed to apply 030_seed_kb_v2_adapted.sql.');
  }
}

async function main() {
  const db = parseDbConfig();
  const isLocalDb = isLocalDbHost(db.host);
  console.log(`[INFO] Active DATABASE_URL: postgresql://${db.user}:***@${db.host}:${db.port}/${db.dbName}`);

  if (!isLocalDb) {
    console.warn(`[WARN] Non-local / hosted DATABASE_URL host detected ("${db.host}").`);
    console.warn('       Skipping Docker opsense-db startup, auto-migrations, auto-seeding, and ALTER ROLE opsense_app WITH PASSWORD.');
    console.warn('       Manage hosted schemas explicitly via database/scripts/migrate.sh and database/scripts/seed.sh.');
    if (!(await checkPostgresReady(db))) {
      console.error(`[ERROR] Remote PostgreSQL is NOT reachable at ${db.host}:${db.port} (${db.dbName}).`);
      process.exit(1);
    }
    console.log(`[OK] Remote PostgreSQL is reachable at ${db.host}:${db.port} (${db.dbName})`);
  } else {
    if (!(await ensurePostgres(db))) {
      console.error(`[ERROR] PostgreSQL is NOT reachable at ${db.host}:${db.port}.`);
      console.error('        Start Docker Desktop (for opsense-db) or start local PostgreSQL and retry.');
      process.exit(1);
    }
    console.log(`[OK] PostgreSQL is reachable at ${db.host}:${db.port} (${db.dbName})`);

    try {
      applyMigrationsIfNeeded(db);
    } catch (err) {
      console.error(`[ERROR] Database initialization failed: ${err.message}`);
      process.exit(1);
    }
  }

  console.log('\nStarting Operational Sense services...');
  console.log('  - AI Engine : http://127.0.0.1:8000/health');
  console.log('  - Retrieval : http://127.0.0.1:8001/health');
  console.log('  - Backend   : http://127.0.0.1:3000/health');
  console.log('  - DB Viewer : http://127.0.0.1:4000');
  console.log('  - Frontend  : http://localhost:5173');
  console.log('Press Ctrl+C to stop all services.\n');

  const env = { ...process.env, TRANSCRIPTION_AUDIO_ROOT: uploadsDir, HF_HUB_DISABLE_XET: '1' };
  const retrievalEnv = {
    ...env,
    DB_HOST: db.host,
    DB_PORT: String(db.port),
    POSTGRES_DB: db.dbName,
    OPSENSE_APP_USER: db.user,
    OPSENSE_APP_PASSWORD: db.password,
  };
  const backendProc = spawn('npm', ['run', 'dev'], { cwd: backendDir, env, stdio: 'inherit', shell: true });
  let backendExited = false;
  let backendExitCode = null;
  backendProc.on('exit', (code) => {
    backendExited = true;
    backendExitCode = code;
  });

  const children = [
    spawn(pythonExe, ['-m', 'app.transcription.server'], { cwd: aiDir, env, stdio: 'inherit' }),
    spawn(retrievalPython, ['-m', 'retrieval.server'], { cwd: retrievalDir, env: retrievalEnv, stdio: 'inherit' }),
    backendProc,
    ...(isLocalDb ? [spawn('node', ['scripts/db-viewer.js'], { cwd: backendDir, env, stdio: 'inherit' })] : []),
  ];

  const shutdown = (exitCode = 0) => {
    console.log('\nStopping all Operational Sense services...');
    for (const child of children) {
      if (child.pid && !child.killed) {
        if (isWin) spawnSync('taskkill', ['/T', '/F', '/PID', String(child.pid)], { stdio: 'ignore' });
        else child.kill('SIGTERM');
      }
    }
    process.exit(exitCode);
  };

  process.on('SIGINT', () => shutdown(0));
  process.on('SIGTERM', () => shutdown(0));

  // Wait for backend /health/ready before starting Vite so open browser tabs don't hit ECONNREFUSED
  let backendReady = false;
  for (let i = 0; i < 40 && !backendExited; i++) {
    try {
      const r = await fetch('http://127.0.0.1:3000/health/ready');
      if (r.ok) { backendReady = true; break; }
    } catch {}
    await new Promise((r) => setTimeout(r, 500));
  }

  if (!backendReady) {
    const reason = backendExited
      ? `Backend exited early with code ${backendExitCode ?? 'unknown'}.`
      : 'Backend did not become ready on http://127.0.0.1:3000/health/ready within 20s.';
    console.error(`[ERROR] ${reason} Check the database / backend error above.`);
    shutdown(1);
    return;
  }

  children.push(spawn('npm', ['run', 'dev'], { cwd: webDir, env, stdio: 'inherit', shell: true }));
}

main();
