'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { PassThrough, Readable } = require('node:stream');
const { serve, dispatch } = require('../distribution/codex/server/index.cjs');
const { Session } = require('../distribution/codex/server/session.cjs');

const req = (id, method, params) => JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n';
const init = req(1, 'initialize', { protocolVersion: '2025-11-25' });
const status = { name: 'skyuse_status' };
async function run(chunks) {
  const events = [];
  const s = new Session({
    async ready() { events.push('status'); return { version: '4.5.0' }; },
    async close() { events.push('closed'); },
  }, { desktop: true, portal: false });
  const out = new PassThrough();
  let wire = '';
  out.setEncoding('utf8');
  out.on('data', chunk => { wire += chunk; });
  await serve(s, Readable.from(chunks.map(x => Buffer.from(x))), out);
  return { events, rows: wire.trimEnd().split('\n').map(line => JSON.parse(line)) };
}

test('stdio requires initialization and never executes unacknowledged calls', async () => {
  const { events, rows } = await run([req(0, 'tools/call', status), init.slice(0, 7), init.slice(7),
    req(undefined, 'notifications/initialized'), req(undefined, 'tools/call', status),
    init, req(null, 'tools/call', status), req(1.5, 'tools/call', status),
    req(3, 'tools/call', status).trim().slice(0, -1) + ',"result":{}}\n',
    req('正常', 'tools/call', status), req(4, 'tools/list'), req(5, 'resources/list'),
    req(6, 'tools/call', {name: 'skyuse_run'}), req(7, 'tools/call', status).trim()]);
  assert.deepEqual(events, ['status', 'closed']);
  assert.deepEqual(rows.map(r => r.id), [0, 1, 1, null, null, 3, '正常', 4, 5, 6]);
  assert.deepEqual(rows.map(r => r.error?.code || 0),
    [-32002, 0, -32600, -32600, -32600, -32600, 0, 0, -32601, -32602]);
  assert.equal(rows[1].result.protocolVersion, '2025-11-25');
  assert.equal(rows[1].result.serverInfo.name, 'skyuse');
  assert.equal(rows[1].result.serverInfo.version, require('../distribution/codex/plugin.json').version);
  assert.equal(rows[7].result.tools.length, 9);
  assert.equal(JSON.parse(rows[6].result.content[0].text).version, '4.5.0');
});

test('bad UTF-8, invalid packets and oversized requests do not swallow the next complete line', async () => {
  const { rows, events } = await run([init, Buffer.from([0xC0, 0xAD, 10]), 'null\n{\n[]\n',
    'x'.repeat(65000), 'y'.repeat(1000), req(3, 'tools/call', status), req(4, 'ping')]);
  assert.deepEqual(rows.map(r => r.error?.code || 0), [0, -32700, -32600, -32700, -32600, -32600, 0]);
  assert.deepEqual(events, ['closed']);
});

test('a headless client advertises only status and gives a useful setup hint', async () => {
  const s = new Session({ async ready() { return { version: '4.5.0' }; } }, { desktop: false });
  assert.deepEqual(s.tools.map(t => t.name), ['skyuse_status']);
  const info = await s.call(status.name, {});
  assert.deepEqual(info.access, []);
  assert.equal(info.reason, 'desktop_context_missing');
  await assert.rejects(s.call('skyuse_windows', { query: 'Practice' }), /unknown_tool/);
});

test('Wayland stop and connection errors direct the user to the sharing indicator', async () => {
  const s = new Session({
    async call() { return {error:'private data'}; },
    async ready() { throw Object.assign(new Error('private data'), {code:'backend_timeout'}); },
  }, {desktop:true, portal:true});
  const hello = await dispatch(s, JSON.parse(init));
  assert.match(hello.result.instructions, /system sharing indicator/);
  const stop = s.tools.find(t => t.name === 'skyuse_stop');
  assert.match(stop.description, /system sharing indicator/);
  s.current = {ref:'a'.repeat(24), token:'b'.repeat(24)};
  for (const params of [{name:stop.name, arguments:{session:s.current.ref}}, status]) {
    const reply = await dispatch(s, {method:'tools/call', params});
    assert.equal(reply.result.isError, true);
    const message = reply.result.content[0].text;
    assert.match(message, /system sharing indicator/);
    assert.doesNotMatch(message, /private data|use Esc|press Esc|b{24}/i);
  }
});

test('backend diagnostics are bounded and never echo request values, paths or stack traces', async () => {
  let code = 'backend_missing';
  const s = new Session({ ready() { throw Object.assign(new Error('private data'), {code}); } });
  for (const [actual, expected] of [['backend_missing', 'backend_missing'], ['toString', 'backend_unavailable'],
    ['private data', 'backend_unavailable']]) {
    code = actual;
    const r = await dispatch(s, { method: 'tools/call', params: status });
    assert.equal(r.result.isError, true);
    assert.equal(JSON.parse(r.result.content[0].text).error, expected);
    assert.doesNotMatch(JSON.stringify(r), /private data|\.cjs/);
  }
  const bad = await dispatch(s, { method: 'tools/call', params:
    { ...status, arguments: JSON.parse('{"__proto__":"private data"}') } });
  assert.equal(JSON.parse(bad.result.content[0].text).error, 'invalid_arguments');
  assert.doesNotMatch(JSON.stringify(bad), /private data/);
});

test('inactivity retires a session and clears labels even without a new client request', async () => {
  const events = [];
  const s = new Session({
    async call(name, args) {
      events.push([name, args.session]);
      return {stopped: true};
    },
    async close() { events.push('closed'); },
  }, { desktop: true, now: () => 120000 });
  s.current = { token: 'a'.repeat(24), until: 120000 };
  s.targets.set('temporary', { label: 'visible text' });
  s.arm();
  await new Promise(resolve => setTimeout(resolve, 12));
  assert.equal(s.targets.size, 0);
  assert.equal(s.current, null);
  await s.close();
  assert.deepEqual(events, [['skyuse_stop', 'a'.repeat(24)], 'closed']);
});
