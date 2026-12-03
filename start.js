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
  if (fs.existsSync(envPath)) {
    const match = fs.readFileSync(envPath, 'utf8').match(/^DATABASE_URL=.*?:([^@]+)@([^:/]+):(\d+)\//m);
    if (match) return { password: match[1], host: match[2], port: Number(match[3]) };
  }
  return { password: 'CHANGE_ME', host: '127.0.0.1', port: 5432 };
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
  const list = spawnSync('psql', ['-h', db.host, '-p', String(db.port), '-U', 'postgres', '-lqt'], { encoding: 'utf8' });
  if (list.status !== 0 || (list.stdout || '').split('\n').some((l) => l.trim().startsWith('opsense'))) return;

  console.log('[SETUP] Creating and initializing opsense database...');
  const psql = (args, input) => spawnSync('psql', ['-v', 'ON_ERROR_STOP=1', '-h', db.host, '-p', String(db.port), '-U', 'postgres', ...args], { input, stdio: input ? ['pipe', 'inherit', 'inherit'] : 'inherit' });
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

async function main() {
  const db = parseDbConfig();
  if (await checkPort(db.host, db.port)) {
    console.log(`[OK] PostgreSQL is reachable at ${db.host}:${db.port}`);
    initDatabaseIfNeeded(db);
  } else {
    console.warn(`[WARN] PostgreSQL is NOT reachable at ${db.host}:${db.port}.`);
    console.warn('       Windows: Start-Service postgresql*');
    console.warn('       macOS:   brew services start postgresql@16');
  }

  console.log('\nStarting Operational Sense services...');
  console.log('  - AI Engine : http://127.0.0.1:8000/health');
  console.log('  - Backend   : http://127.0.0.1:3000/health');
  console.log('  - Frontend  : http://localhost:5173');
  console.log('Press Ctrl+C to stop all services.\n');

  const env = { ...process.env, TRANSCRIPTION_AUDIO_ROOT: uploadsDir, HF_HUB_DISABLE_XET: '1' };
  const children = [
    spawn(pythonExe, ['-m', 'app.transcription.server'], { cwd: aiDir, env, stdio: 'inherit' }),
    spawn('npm', ['run', 'dev'], { cwd: backendDir, env, stdio: 'inherit', shell: true }),
    spawn('npm', ['run', 'dev'], { cwd: webDir, env, stdio: 'inherit', shell: true }),
  ];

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
