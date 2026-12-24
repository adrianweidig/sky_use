#!/usr/bin/env node
'use strict';
const { spawnSync } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const home = require('node:os').homedir();
const win = process.platform === 'win32';
const base = win ? process.env.LOCALAPPDATA || path.join(home, 'AppData','Local') :
  process.platform === 'darwin' ? path.join(home,'Library','Application Support') :
  process.env.XDG_DATA_HOME || path.join(home,'.local','share');
if (!path.isAbsolute(base)) throw Error('SkyUse benötigt einen absoluten Datenpfad.');
const root = path.join(base, 'SkyUse');
const interpreter = path.join(root, 'pipeline-venv', win ? 'Scripts/python.exe' : 'bin/python');
const args = process.argv.slice(2);
const run = (cmd, a) => spawnSync(cmd, a, { stdio: 'inherit', windowsHide: true });
const flags = ['-I', '-B', '-X', 'utf8'];
let result;
if (args[0] === 'mcp' && fs.existsSync(interpreter)) {
  result = run(interpreter, [...flags, path.join(root,'scripts','skytools.py')]);
} else {
  const script = path.join(__dirname, '..', 'bootstrap.py');
  result = win ? run('py', ['-3', ...flags, script, ...args]) :
    run(process.env.SKYUSE_PYTHON || 'python3', [...flags, script, ...args]);
  if (win && result.error?.code === 'ENOENT') result = run('python', [...flags, script, ...args]);
}
if (result.error) console.error('Python ab 3.11 erforderlich, empfohlen 3.13.');
process.exit(result.status ?? 1);
