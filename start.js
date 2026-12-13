const fs = require('fs');
const path = require('path');
const net = require('net');
const { spawn, spawnSync } = require('child_process');

const isWin = process.platform === 'win32';
const root = __dirname;
const aiDir = path.join(root, 'services', 'ai-engine');
const backendDir = path.join(root, 'services', 'backend');
const webDir = path.join(root, 'apps', 'web');
const uploadsDir = path.join(backendDir, 'var', 'uploads');

// 1. Ensure shared upload folder and .env files exist
fs.mkdirSync(uploadsDir, { recursive: true });
for (const dir of [backendDir, aiDir, webDir]) {
  const envFile = path.join(dir, '.env');
  const exampleFile = path.join(dir, '.env.example');
  if (!fs.existsSync(envFile) && fs.existsSync(exampleFile)) {
    fs.copyFileSync(exampleFile, envFile);
    console.log(`[SETUP] Created ${path.relative(root, envFile)} from .env.example`);
  }
}

// 2. Auto-install missing Node.js and Python dependencies
for (const dir of [backendDir, webDir]) {
  if (!fs.existsSync(path.join(dir, 'node_modules'))) {
    console.log(`[SETUP] Installing npm packages in ${path.relative(root, dir)}...`);
    spawnSync('npm', ['install'], { cwd: dir, stdio: 'inherit', shell: true });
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

// 3. Check PostgreSQL and auto-initialize opsense DB if missing
function parseDbConfig() {
  const envPath = path.join(backendDir, '.env');
  const urlMatch = fs.existsSync(envPath)
    ? fs.readFileSync(envPath, 'utf8').match(/^DATABASE_URL=(.+)$/m)
    : null;
  const url = urlMatch ? urlMatch[1].trim() : 'postgresql://opsense_app:CHANGE_ME@127.0.0.1:5432/opsense';
  const parts = url.match(/:([^@]+)@([^:/]+):(\d+)\//);
  return {
    url,
    password: parts ? parts[1] : 'CHANGE_ME',
    host: parts ? parts[2] : '127.0.0.1',
    port: parts ? Number(parts[3]) : 5432,
  };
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

function initDatabaseIfNeeded(db) {
  if (spawnSync('psql', ['--version'], { stdio: 'ignore' }).status !== 0) return;
  const list = spawnSync('psql', ['-w', '-h', db.host, '-p', String(db.port), '-U', 'postgres', '-lqt'], { encoding: 'utf8' });
  if (list.status !== 0 || (list.stdout || '').split('\n').some((l) => l.trim().startsWith('opsense'))) return;

  console.log('[SETUP] Creating and initializing opsense database...');
  const psql = (args, input) => spawnSync('psql', ['-w', '-v', 'ON_ERROR_STOP=1', '-h', db.host, '-p', String(db.port), '-U', 'postgres', ...args], { input, stdio: input ? ['pipe', 'inherit', 'inherit'] : 'inherit' });
  psql(['-c', 'CREATE DATABASE opsense;']);
  const migDir = path.join(root, 'database', 'migrations');
  for (const f of fs.readdirSync(migDir).filter((f) => f.endsWith('.sql')).sort()) {
    psql(['-d', 'opsense', '-f', path.join(migDir, f)]);
  }
  psql(['-d', 'opsense', '-c', `ALTER ROLE opsense_app WITH PASSWORD '${db.password.replace(/'/g, "''")}';`]);
  const seedDir = path.join(root, 'database', 'seeds');
  if (fs.existsSync(seedDir)) {
    for (const f of fs.readdirSync(seedDir).filter((f) => f.endsWith('.sql')).sort()) {
      psql(['-d', 'opsense', '-f', path.join(seedDir, f)]);
    }
  }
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
    // PG error codes like 3D000 (missing db) mean Postgres itself IS awake; 57P03 means still starting up.
    return typeof err?.code === 'string' && /^[0-9A-Z]{5}$/.test(err.code) && err.code !== '57P03';
  }
}

async function ensurePostgres(db) {
  if (await checkPostgresReady(db)) return true;

  console.log(`[SETUP] PostgreSQL not ready at ${db.host}:${db.port}. Starting Docker opsense-db...`);
  if (spawnSync('docker', ['start', 'opsense-db'], { stdio: 'inherit' }).status !== 0) {
    spawnSync('docker', ['compose', '-f', path.join(root, 'database', 'docker-compose.yml'), 'up', '-d'], { stdio: 'inherit' });
  }
  for (let i = 0; i < 20; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    if (await checkPostgresReady(db)) return true;
  }
  return false;
}

async function main() {
  const db = parseDbConfig();
  if (await ensurePostgres(db)) {
    console.log(`[OK] PostgreSQL is reachable at ${db.host}:${db.port}`);
    initDatabaseIfNeeded(db);
  } else {
    console.warn(`[WARN] PostgreSQL is NOT reachable at ${db.host}:${db.port}.`);
    console.warn('       Start Docker Desktop (opsense-db) or local PostgreSQL before using API routes.');
  }

  console.log('\nStarting Operational Sense services...');
  console.log('  - AI Engine : http://127.0.0.1:8000/health');
  console.log('  - Backend   : http://127.0.0.1:3000/health');
  console.log('  - DB Viewer : http://127.0.0.1:4000');
  console.log('  - Frontend  : http://localhost:5173');
  console.log('Press Ctrl+C to stop all services.\n');

  const env = { ...process.env, TRANSCRIPTION_AUDIO_ROOT: uploadsDir, HF_HUB_DISABLE_XET: '1' };
  const backendProc = spawn('npm', ['run', 'dev'], { cwd: backendDir, env, stdio: 'inherit', shell: true });
  let backendExited = false;
  backendProc.on('exit', (code) => {
    backendExited = true;
    if (code) console.error(`[ERROR] Backend exited with code ${code}.`);
  });

  const children = [
    spawn(pythonExe, ['-m', 'app.transcription.server'], { cwd: aiDir, env, stdio: 'inherit' }),
    backendProc,
    spawn('node', ['scripts/db-viewer.js'], { cwd: backendDir, env, stdio: 'inherit' }),
  ];

  // Wait for backend /health/ready before starting Vite so open browser tabs don't hit ECONNREFUSED
  let backendReady = false;
  for (let i = 0; i < 40 && !backendExited; i++) {
    try {
      const r = await fetch('http://127.0.0.1:3000/health/ready');
      if (r.ok) { backendReady = true; break; }
    } catch {}
    await new Promise((r) => setTimeout(r, 500));
  }
  if (backendReady) {
    children.push(spawn('npm', ['run', 'dev'], { cwd: webDir, env, stdio: 'inherit', shell: true }));
  } else {
    console.error('[ERROR] Backend did not become ready on port 3000.');
  }

  const shutdown = () => {
    console.log('\nStopping all Operational Sense services...');
    for (const child of children) {
      if (child.pid && !child.killed) {
        if (isWin) spawnSync('taskkill', ['/T', '/F', '/PID', String(child.pid)], { stdio: 'ignore' });
        else child.kill('SIGTERM');
      }
    }
    process.exit(0);
  };

  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}

main();
