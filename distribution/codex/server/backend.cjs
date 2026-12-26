'use strict';

const childProcess = require('node:child_process');
const { lstatSync, statSync } = require('node:fs');
const { homedir } = require('node:os');
const { isAbsolute, join } = require('node:path');
const { TextDecoder } = require('node:util');
const { isWayland } = require('./contract.cjs');

const TOOLS = new Set(['skyuse_status', 'skyuse_windows', 'skyuse_start', 'skyuse_inspect',
  'skyuse_observe', 'skyuse_run', 'skyuse_stop']);
const PROTOCOL = '2025-11-25';
const TIMEOUT = 30_000;
const PICKER_TIMEOUT = 125_000; // The Wayland portal allows 110 seconds for the user to select a window.
const MAX_LINE = 2 * 1024 * 1024;
const decoder = new TextDecoder('utf-8', { fatal: true });

function failure(code) {
  return Object.assign(new Error(code), { code });
}

function object(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function launch() {
  const win = process.platform === 'win32';
  const base = win ? process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local')
    : process.platform === 'darwin' ? join(homedir(), 'Library', 'Application Support')
    : process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share');
  if (!isAbsolute(base) || (win && !/^[a-z]:[\\/]/i.test(base)) || base.split(/[\\/]/).includes('..')) {
    throw failure('backend_missing');
  }
  const home = join(base, 'SkyUse');
  const env = join(home, 'pipeline-venv');
  const bin = join(env, win ? 'Scripts' : 'bin');
  const scripts = join(home, 'scripts');
  const python = join(bin, win ? 'python.exe' : 'python');
  const entry = join(scripts, 'skytools.py');
  // POSIX virtual environments normally link their interpreter to the system Python.
  if (![home, env, bin, scripts].every(dir => lstatSync(dir).isDirectory()) ||
      !lstatSync(entry).isFile() || !(win ? lstatSync : statSync)(python).isFile()) {
    throw failure('backend_missing');
  }
  return childProcess.spawn(python, ['-I', '-B', '-X', 'utf8', entry], {
    cwd: home, windowsHide: true, shell: false, stdio: ['pipe', 'pipe', 'ignore']
  });
}

function decode(result) {
  if (!object(result) || !Array.isArray(result.content) ||
      ('isError' in result && typeof result.isError !== 'boolean')) throw failure('backend_protocol');
  const first = result.content.find(item => item?.type === 'text');
  if (typeof first?.text !== 'string') throw failure('backend_protocol');
  const data = JSON.parse(first.text);
  if (!object(data)) throw failure('backend_protocol');
  if (result.isError && !Object.hasOwn(data, 'error')) data.error = 'backend_tool_error';
  return data;
}

// One serial request at a time. A broken connection permanently retires this
// instance, even when it is unknown whether a desktop operation took effect.
class Backend {
  #portal;
  #child;
  #version;
  #pending;
  #busy = false;
  #sequence = 1;
  #terminal;
  #closing;
  #line;
  #used = 0;

  constructor({ portal = isWayland() } = {}) {
    this.#portal = portal;
  }

  async ready() {
    return this.#dispatch();
  }

  async call(name, args = {}) {
    if (!TOOLS.has(name) || !object(args)) throw failure('backend_invalid_request');
    const id = ++this.#sequence;
    let line;
    try {
      line = JSON.stringify({ jsonrpc: '2.0', id, method: 'tools/call', params: { name, arguments: args } }) + '\n';
    } catch {
      throw failure('backend_invalid_request');
    }
    if (Buffer.byteLength(line) > 60_000) throw failure('backend_invalid_request');
    const timeout = this.#portal && name === 'skyuse_start' ? PICKER_TIMEOUT : TIMEOUT;
    return this.#dispatch(id, line, timeout);
  }

  async #dispatch(id, line, timeout) {
    if (this.#terminal) throw failure(this.#terminal);
    if (this.#busy) throw failure('backend_busy');
    this.#busy = true;
    try {
      if (!this.#child) await this.#start();
      if (this.#terminal) throw failure(this.#terminal);
      if (!line) return { version: this.#version };
      return decode(await this.#request(id, line, timeout));
    } catch {
      this.#finish('backend_protocol');
      throw failure(this.#terminal);
    } finally {
      this.#busy = false;
    }
  }

  async #start() {
    try {
      this.#child = launch();
    } catch {
      this.#finish('backend_missing');
      return;
    }
    const child = this.#child;
    this.#line = Buffer.allocUnsafe(MAX_LINE);
    const lost = () => this.#finish('backend_lost');
    child.on('error', () => this.#finish(child.pid ? 'backend_lost' : 'backend_missing'));
    child.once('close', lost);
    child.stdin.on('error', lost);
    child.stdout.on('error', lost);
    child.stdout.once('end', lost);
    child.stdout.on('data', chunk => this.#consume(chunk));
    const hello = await this.#request(1, JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'initialize',
      params: { protocolVersion: PROTOCOL, capabilities: {}, clientInfo: { name: 'skyuse-codex', version: '1.0.0' } }
    }) + '\n');
    const info = hello?.serverInfo;
    const version = info?.version;
    if (hello?.protocolVersion !== PROTOCOL || info?.name !== 'skyuse' ||
        typeof version !== 'string' || !/^4\.(?:[5-9]|[1-9]\d{1,8})\.(?:0|[1-9]\d{0,8})$/.test(version)) {
      this.#finish('backend_incompatible');
      return;
    }
    if (this.#terminal) return;
    this.#version = version;
    child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
  }

  #request(id, line, timeout = TIMEOUT) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => this.#finish('backend_timeout'), timeout);
      this.#pending = { id, resolve, reject, timer };
      this.#child.stdin.write(line);
    });
  }

  #consume(chunk) {
    let start = 0;
    try {
      while (start < chunk.length && !this.#terminal) {
        const end = chunk.indexOf(10, start);
        const until = end < 0 ? chunk.length : end;
        if (this.#used + until - start > MAX_LINE) return this.#finish('backend_protocol');
        this.#used += chunk.copy(this.#line, this.#used, start, until);
        if (end < 0) return;
        const msg = JSON.parse(decoder.decode(this.#line.subarray(0, this.#used)));
        this.#used = 0;
        start = end + 1;
        if (!object(msg) || msg.jsonrpc !== '2.0') return this.#finish('backend_protocol');
        if (!('id' in msg) && typeof msg.method === 'string' && msg.method.startsWith('notifications/')) continue;
        const pending = this.#pending;
        if (!pending || msg.id !== pending.id || 'method' in msg || !('result' in msg) || 'error' in msg) {
          return this.#finish('backend_protocol');
        }
        clearTimeout(pending.timer);
        this.#pending = undefined;
        pending.resolve(msg.result);
      }
    } catch {
      this.#finish('backend_protocol');
    }
  }

  #finish(code) {
    if (this.#terminal) return;
    this.#terminal = code;
    this.#line = undefined;
    if (this.#pending) {
      clearTimeout(this.#pending.timer);
      this.#pending.reject(failure(code));
      this.#pending = undefined;
    }
    const child = this.#child;
    if (!child?.pid || child.exitCode !== null || child.signalCode !== null) return;
    this.#closing = new Promise(resolve => {
      // EOF gives the app time to release its own resources. Never signal
      // another app instance or request a global desktop stop.
      const timer = setTimeout(() => {
        child.stdin.destroy();
        child.stdout.destroy();
        child.kill('SIGKILL');
      }, 1000);
      child.once('close', () => { clearTimeout(timer); resolve(); });
      child.stdin.end();
    });
  }

  async close() {
    this.#finish('backend_closed');
    await this.#closing;
  }
}

module.exports = { Backend };
