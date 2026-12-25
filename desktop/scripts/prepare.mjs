#!/usr/bin/env node
/**
 * Prepare everything `tauri build`/`tauri dev` needs, cross-platform:
 *   1. Build the React frontend (frontend/dist) unless SKIP_FRONTEND_BUILD=1.
 *   2. Build the Python backend sidecar with PyInstaller (onefile), unless
 *      SKIP_SIDECAR_BUILD=1 and a sidecar binary already exists.
 *   3. Copy the sidecar to src-tauri/binaries/hrpayroll-backend-<triple>[.exe]
 *      (the naming Tauri's externalBin expects).
 *
 * Python discovery: $HRPAYROLL_PYTHON, else backend/.venv, else python3/python.
 * PyInstaller is a packaging-only dep (not a backend runtime dependency),
 * pinned exactly in desktop/requirements-build.txt; it is installed into
 * that Python if missing or at a different version.
 *
 * Reproducibility guards, checked on every run:
 *   - frontend deps install with `npm ci` (lockfile-exact), never
 *     `npm install`;
 *   - the version single source is desktop/src-tauri/Cargo.toml
 *     (tauri.conf.json and desktop/package.json carry no version; Tauri
 *     falls back to Cargo.toml) and every other version carrier —
 *     backend/app/__init__.py, backend/pyproject.toml,
 *     frontend/package.json and frontend/package-lock.json — must
 *     match it exactly, or the build fails here;
 *   - every inline <script> in the built frontend/index.html must be
 *     hash-pinned in the tauri.conf.json CSP script-src (the CSP has no
 *     script 'unsafe-inline'; if the theme script changes, the build
 *     fails here instead of silently blocking it at runtime).
 */
import { execFileSync, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { chmodSync, copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const desktopDir = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const rootDir = resolve(desktopDir, '..');
const isWindows = process.platform === 'win32';
const exeSuffix = isWindows ? '.exe' : '';

function run(cmd, args, opts = {}) {
  console.log(`\n> ${cmd} ${args.join(' ')}`);
  // npm.cmd on Windows is a batch file: Node requires shell:true for those.
  const shell = isWindows && cmd.endsWith('.cmd');
  execFileSync(cmd, args, { stdio: 'inherit', shell, ...opts });
}

function hostTriple() {
  const out = execFileSync('rustc', ['-vV'], { encoding: 'utf8' });
  const match = out.match(/^host:\s*(.+)$/m);
  if (!match) throw new Error('Could not determine Rust host target triple');
  return match[1].trim();
}

function findPython() {
  const candidates = [
    process.env.HRPAYROLL_PYTHON,
    join(rootDir, 'backend', '.venv', isWindows ? 'Scripts/python.exe' : 'bin/python'),
    isWindows ? 'python' : 'python3',
    'python',
  ].filter(Boolean);
  for (const candidate of candidates) {
    const probe = spawnSync(candidate, ['--version'], { encoding: 'utf8' });
    if (probe.status === 0) return candidate;
  }
  throw new Error('No Python found. Create backend/.venv or set HRPAYROLL_PYTHON.');
}

function checkVersionSync() {
  const cargo = readFileSync(join(desktopDir, 'src-tauri', 'Cargo.toml'), 'utf8');
  const cargoVersion = cargo.match(/^version\s*=\s*"([^"]+)"/m)?.[1];
  const backendInit = readFileSync(join(rootDir, 'backend', 'app', '__init__.py'), 'utf8');
  const pyproject = readFileSync(join(rootDir, 'backend', 'pyproject.toml'), 'utf8');
  const frontendPackage = JSON.parse(
    readFileSync(join(rootDir, 'frontend', 'package.json'), 'utf8'),
  );
  const frontendLock = JSON.parse(
    readFileSync(join(rootDir, 'frontend', 'package-lock.json'), 'utf8'),
  );
  const carriers = {
    'backend/app/__init__.py': backendInit.match(
      /^__version__\s*=\s*"([^"]+)"/m,
    )?.[1],
    'backend/pyproject.toml': pyproject.match(/^version\s*=\s*"([^"]+)"/m)?.[1],
    'frontend/package.json': frontendPackage.version,
    'frontend/package-lock.json': frontendLock.version,
    'frontend/package-lock.json packages[""]': frontendLock.packages?.['']?.version,
  };
  const mismatched = Object.entries(carriers).filter(
    ([, version]) => !cargoVersion || version !== cargoVersion,
  );
  if (!cargoVersion || mismatched.length > 0) {
    const detail = mismatched
      .map(([file, version]) => `${file}=${version}`)
      .join(', ');
    throw new Error(
      `Version mismatch: src-tauri/Cargo.toml=${cargoVersion}, ${detail}. ` +
        'Cargo.toml is the single source; update every carrier together.',
    );
  }
  console.log(
    `Version ${cargoVersion} (Cargo.toml; backend + frontend carriers match)`,
  );
}

function checkCspInlineScriptHashes() {
  const conf = JSON.parse(
    readFileSync(join(desktopDir, 'src-tauri', 'tauri.conf.json'), 'utf8'),
  );
  const csp = conf.app?.security?.csp ?? '';
  const html = readFileSync(join(rootDir, 'frontend', 'dist', 'index.html'), 'utf8');
  const inlineScripts = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/g)];
  for (const [, body] of inlineScripts) {
    const hash = createHash('sha256').update(body).digest('base64');
    if (!csp.includes(`'sha256-${hash}'`)) {
      throw new Error(
        `Inline script in frontend/dist/index.html is not hash-pinned in ` +
          `the tauri.conf.json CSP. Add 'sha256-${hash}' to script-src ` +
          '(and remove the stale hash).',
      );
    }
  }
  console.log(`CSP script hashes OK (${inlineScripts.length} inline script(s))`);
}

checkVersionSync();

// 1. Frontend -------------------------------------------------------------
if (process.env.SKIP_FRONTEND_BUILD === '1') {
  console.log('SKIP_FRONTEND_BUILD=1 — using existing frontend/dist');
} else {
  const npm = isWindows ? 'npm.cmd' : 'npm';
  if (!existsSync(join(rootDir, 'frontend', 'node_modules'))) {
    run(npm, ['ci', '--no-audit', '--no-fund'], { cwd: join(rootDir, 'frontend') });
  }
  run(npm, ['run', 'build'], { cwd: join(rootDir, 'frontend') });
}
if (!existsSync(join(rootDir, 'frontend', 'dist', 'index.html'))) {
  throw new Error('frontend/dist/index.html missing after frontend build');
}
checkCspInlineScriptHashes();
rmSync(join(desktopDir,'ui'),{recursive:true,force:true});
cpSync(join(rootDir,'frontend','dist'),join(desktopDir,'ui'),{recursive:true});

// 2. Sidecar --------------------------------------------------------------
const triple = hostTriple();
const binariesDir = join(desktopDir, 'src-tauri', 'binaries');
const sidecarDest = join(binariesDir, `hrpayroll-backend-${triple}${exeSuffix}`);
mkdirSync(binariesDir, { recursive: true });

if (process.env.SKIP_SIDECAR_BUILD === '1' && existsSync(sidecarDest)) {
  console.log(`SKIP_SIDECAR_BUILD=1 — reusing ${sidecarDest}`);
} else {
  const python = findPython();
  const requirements = join(desktopDir, 'requirements-build.txt');
  const pinned = readFileSync(requirements, 'utf8').match(/^pyinstaller==([\d.]+)/im)?.[1];
  const installed = spawnSync(
    python,
    ['-c', "from importlib.metadata import version; print(version('pyinstaller'))"],
    { encoding: 'utf8' },
  );
  if (installed.status !== 0 || installed.stdout.trim() !== pinned) {
    run(python, ['-m', 'pip', 'install', '-r', requirements]);
  } else {
    console.log(`PyInstaller ${pinned} (pinned, already installed)`);
  }
  run(
    python,
    [
      '-m',
      'PyInstaller',
      '--noconfirm',
      '--clean',
      '--distpath',
      join(desktopDir, '.sidecar-dist'),
      '--workpath',
      join(desktopDir, '.pyinstaller-build'),
      join(desktopDir, 'hrpayroll-backend.spec'),
    ],
    { cwd: desktopDir },
  );
  const built = join(desktopDir, '.sidecar-dist', `hrpayroll-backend${exeSuffix}`);
  if (!existsSync(built)) throw new Error(`PyInstaller output missing: ${built}`);
  copyFileSync(built, sidecarDest);
  if (!isWindows) chmodSync(sidecarDest, 0o755);
}
console.log(`\nSidecar ready: ${sidecarDest}`);
