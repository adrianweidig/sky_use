'use strict';

const assert = require('node:assert/strict');
const cp = require('node:child_process');
const fs = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const test = require('node:test');
const { Backend } = require('../distribution/codex/server/backend.cjs');

// Only this synthetic Node program runs. It receives real newline-framed stdio.
function fakeApp() {
  const config = JSON.parse(process.argv[1]);
  let initialized = false;
  const input = require('node:readline').createInterface({ input: process.stdin });
  input.on('line', line => {
    const { jsonrpc, id, method, params } = JSON.parse(line);
    const send = result => process.stdout.write(JSON.stringify({ jsonrpc, id, result }) + '\n');
    if (method === 'initialize') {
      if (config.silent) return;
      return send({ protocolVersion: params.protocolVersion,
        serverInfo: { name: 'skyuse', version: '4.5.0', ...config } });
    }
    if (method === 'notifications/initialized' && id === undefined) {
      initialized = true;
      return;
    }
    if (!initialized || method !== 'tools/call') process.exit(2);
    const { name, arguments: args } = params;
    const text = value => ({ type: 'text', text: JSON.stringify(value) });
    switch (args.scenario) {
      case 'exit': return process.exit(3);
      case 'silent': return;
      case 'large': return process.stdout.write(Buffer.alloc(2 * 1024 * 1024 + 1, 65));
      case 'wrong-id': return process.stdout.write(JSON.stringify({ jsonrpc, id: id + 1, result: {} }) + '\n');
      case 'rpc': return process.stdout.write(JSON.stringify({ jsonrpc, id, error: { message: 'private' } }) + '\n');
      case 'invalid': return send({ content: [{ type: 'text', text: 'private' }] });
      case 'array': return send({ content: [text([])] });
      case 'image': return send({ content: [{ type: 'image', data: 'private' }] });
      case 'error': return send({ isError: true, content: [text({ error: 'stopped', applied: false })] });
      case 'flag': return send({ isError: true, content: [text({ code: 'stopped' })] });
    }
    process.stderr.write('private\n');
    process.stdout.write('{"jsonrpc":"2.0","method":"notifications/message","params":{"data":"private"}}\n');
    const content = [{ type: 'image', data: 'private' }, text({ name, args }), text({ log: 'private' })];
    const reply = Buffer.from(JSON.stringify({ jsonrpc, id, result: { content } }) + '\r\n');
    const split = reply.indexOf('ü') + 1 || 6;
    process.stdout.write(reply.subarray(0, split));
    setImmediate(() => process.stdout.write(reply.subarray(split)));
  });
}

async function profile(config, check, options) {
  const win = process.platform === 'win32';
  const root = fs.mkdtempSync(join(tmpdir(), 'SkyUse offline '));
  const env = ['LOCALAPPDATA', 'HOME', 'USERPROFILE', 'XDG_DATA_HOME'].map(key => [key, process.env[key]]);
  const spawn = cp.spawn;
  const backend = new Backend(options);
  const home = process.platform === 'darwin'
    ? join(root, 'Library', 'Application Support', 'SkyUse') : join(root, 'SkyUse');
  const bin = join(home, 'pipeline-venv', win ? 'Scripts' : 'bin');
  const python = join(bin, win ? 'python.exe' : 'python');
  const entry = join(home, 'scripts', 'skytools.py');
  const starts = [], wire = [];
  try {
    for (const [key] of env) process.env[key] = root;
    fs.mkdirSync(bin, { recursive: true });
    fs.mkdirSync(join(home, 'scripts'));
    fs.writeFileSync(python, '', { mode: 0o700 });
    fs.writeFileSync(entry, '(' + fakeApp.toString() + ')()');
    cp.spawn = (executable, argv, options) => {
      starts.push({ executable, argv, options });
      const child = spawn(process.execPath, ['-e', fs.readFileSync(entry, 'utf8'), JSON.stringify(config)],
        { cwd: home, windowsHide: true, stdio: options.stdio, env: {} });
      const write = child.stdin.write.bind(child.stdin);
      child.stdin.write = (data, ...rest) => {
        wire.push(JSON.parse(data));
        return write(data, ...rest);
      };
      return child;
    };
    await check(backend, { root, home, python, entry, starts, wire });
  } finally {
    await backend.close();
    cp.spawn = spawn;
    for (const [key, value] of env) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(root, { recursive: true, force: true });
  }
}

const rejects = (promise, code) => assert.rejects(promise, { code, message: code });

test('lazy fixed launch and reusable readiness without tool or model queries', async () => {
  await profile({ version: '4.12.3' }, async (app, { starts, wire, python, entry, home }) => {
    for (const name of ['skyuse_apps', 'skyuse_pipeline', 'skydive_run', 'freefall_act', 'tools/call']) {
      await rejects(app.call(name, {}), 'backend_invalid_request');
    }
    await rejects(app.call('skyuse_run', { text: 'ü'.repeat(31_000) }), 'backend_invalid_request');
    assert.equal(starts.length, 0);
    const ready = app.ready();
    await rejects(app.call('skyuse_status', {}), 'backend_busy');
    assert.deepEqual(await ready, { version: '4.12.3' });
    assert.deepEqual(await app.ready(), { version: '4.12.3' });
    assert.deepEqual(starts, [{ executable: python, argv: ['-I', '-B', '-X', 'utf8', entry],
      options: { cwd: home, windowsHide: true, shell: false, stdio: ['pipe', 'pipe', 'ignore'] } }]);
    assert.deepEqual(wire.map(m => m.method), ['initialize', 'notifications/initialized']);
    await app.call('skyuse_windows', {});
    assert.equal(starts.length, 1);
    assert.equal(wire.length, 3);
  });
});

test('first call starts one worker, preserves JSON and discards other content', async () => {
  await profile({}, async (app, { starts, wire }) => {
    for (const verb of ['status', 'windows', 'start', 'inspect', 'observe', 'run', 'stop']) {
      const name = 'skyuse_' + verb;
      const args = { text: 'Prüfung\n"test"' };
      assert.deepEqual(await app.call(name, args), { name, args });
    }
    assert.deepEqual(await app.call('skyuse_run', { scenario: 'error' }), { error: 'stopped', applied: false });
    assert.deepEqual(await app.call('skyuse_run', { scenario: 'flag' }), { code: 'stopped', error: 'backend_tool_error' });
    assert.equal(starts.length, 1);
    assert.equal(wire.length, 11);
    await Promise.all([app.close(), app.close()]);
    await rejects(app.ready(), 'backend_closed');
  });
});

test('missing files and untrusted identity or version fail before a tool call', async () => {
  await profile({}, async (app, { starts }) => {
    process.env.LOCALAPPDATA = process.env.HOME = process.env.XDG_DATA_HOME = 'relative';
    await rejects(app.ready(), 'backend_missing');
    assert.equal(starts.length, 0);
  });
  await profile({}, async (app, { entry, starts }) => {
    fs.unlinkSync(entry);
    await rejects(app.ready(), 'backend_missing');
    assert.equal(starts.length, 0);
  });
  for (const config of [{ name: 'private' }, { version: '4.4.99' }, { version: '5.0.0' }, { version: '4.5.0-dev' }]) {
    await profile(config, async (app, { wire }) => {
      await rejects(app.call('skyuse_run', {}), 'backend_incompatible');
      assert.deepEqual(wire.map(m => m.method), ['initialize']);
    });
  }
});

test('a lost or malformed reply cannot disclose details, replay an action or relaunch', async () => {
  for (const scenario of ['exit', 'large', 'wrong-id', 'rpc', 'invalid', 'array', 'image']) {
    await profile({}, async (app, { starts, wire }) => {
      const code = scenario === 'exit' ? 'backend_lost' : 'backend_protocol';
      await rejects(app.call('skyuse_run', { scenario }), code);
      await rejects(app.call('skyuse_run', {}), code);
      assert.equal(starts.length, 1);
      assert.equal(wire.filter(m => m.method === 'tools/call').length, 1);
    });
  }
});

test('startup and individual calls have a deadline, close cancels a pending call', async () => {
  for (const startup of [true, false]) {
    await profile({ silent: startup }, async app => {
      if (!startup) await app.ready();
      const set = global.setTimeout;
      try {
        global.setTimeout = (fn, delay, ...args) => set(fn, delay === 30_000 ? 60 : delay, ...args);
        await rejects(app.call('skyuse_run', { scenario: 'silent' }), 'backend_timeout');
      } finally {
        global.setTimeout = set;
      }
    });
  }
  await profile({}, async app => {
    await app.ready();
    const pending = rejects(app.call('skyuse_run', { scenario: 'silent' }), 'backend_closed');
    await Promise.all([pending, app.close(), app.close()]);
  });
});

test('only Wayland window selection extends the tool deadline, never the handshake or later requests', async () => {
  for (const portal of [false, true]) {
    await profile({}, async app => {
      const delays = [];
      const set = global.setTimeout;
      try {
        global.setTimeout = (fn, delay, ...args) => {
          if (delay >= 30_000) delays.push(delay);
          return set(fn, delay, ...args);
        };
        for (const name of ['skyuse_start', 'skyuse_inspect', 'skyuse_observe', 'skyuse_stop']) {
          await app.call(name);
        }
      } finally {
        global.setTimeout = set;
      }
      assert.deepEqual(delays, [30_000, portal ? 125_000 : 30_000, 30_000, 30_000, 30_000]);
    }, {portal});
  }
});
