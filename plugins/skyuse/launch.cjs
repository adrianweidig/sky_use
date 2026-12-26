'use strict';
// Claude Code's catalog and the desktop bundle both attach to the same installation.
// Never execute a shell, download a runtime or start a model on first connection.
const { spawn } = require('node:child_process');
const { statSync } = require('node:fs');
const { homedir } = require('node:os');
const { isAbsolute, join } = require('node:path');
const win = process.platform === 'win32';
const base = win ? process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local')
  : process.platform === 'darwin' ? join(homedir(), 'Library', 'Application Support')
  : process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share');

function missing() {
  console.error('Install SkyUse on this computer first. https://adrianweidig.github.io/sky_use/#install');
  process.exitCode = 1;
}

function launch() {
  if (!isAbsolute(base)) return missing();
  const home = join(base, 'SkyUse');
  const python = join(home, 'pipeline-venv', win ? 'Scripts/python.exe' : 'bin/python');
  const server = join(home, 'scripts', 'skytools.py');
  try {
    if (!statSync(python).isFile() || !statSync(server).isFile()) return missing();
  } catch {
    return missing();
  }
  const task = spawn(python, ['-I', '-B', '-X', 'utf8', server], {
    cwd: home, windowsHide: true, shell: false, stdio: 'inherit'
  });
  task.once('error', missing);
  for (const signal of ['SIGINT', 'SIGTERM']) {
    process.once(signal, () => task.kill(signal));
  }
  task.once('exit', (code) => { process.exitCode = code ?? 1; });
}

launch();
