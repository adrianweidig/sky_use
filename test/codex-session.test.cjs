'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const { catalog, RequestError } = require('../distribution/codex/server/contract.cjs');
const { Session } = require('../distribution/codex/server/session.cjs');

const TOKEN = 'a'.repeat(24);
const ANCHOR = 'b'.repeat(16);
const OTHER = 'c'.repeat(24);
const REGION = [170, 309, 260, 52];
const GOAL = 'Save the practice entry';
const LABEL = 'Save note';
const TITLE = 'Synthetic window title';
const PRIVATE = { credentials: 'synthetic-only', metadata: { tag: 'hidden' },
  preview: { image: 'unrequested image' }, title: TITLE };
const error = message => err => err instanceof RequestError && err.message === message;

// Only the app boundary is replaced. These are decoded skytools replies with
// the same access fields as session_access.report, including the nested stream.
function fixture(portal = false, platform = process.platform) {
  const calls = [], change = {};
  const id = portal ? '1.1' : '5310.42';
  const bounds = [-40, 100, 600, 480];
  const hit = { label: LABEL, anchor: ANCHOR, bounds: REGION, ...PRIVATE };
  let time = 0, access;
  const backend = {
    async ready() { return { version: '4.5.0', ...PRIVATE }; },
    async close() { calls.push(['close']); },
    async call(name, args) {
      calls.push([name, args]);
      if (name === 'skyuse_start') access = args.access;
      const role = access === 'observe' ? { access, read_only: true, input: false } : { access };
      const stream = { ...role, window: id, bounds, frames: 31, generation: 1, ...PRIVATE,
        ...(portal ? { portal_selected: true } : { foreground: true }) };
      const reply = { ...PRIVATE, ...role, stream };
      switch (name) {
        case 'skyuse_windows':
          reply.windows = [portal
            ? { window: id, app: 'Desktopportal', bounds: [0, 0, 0, 0], foreground: false }
            : { window: id, app: 'Practice', active: true, bounds, ...PRIVATE }];
          break;
        case 'skyuse_start': reply.session = TOKEN; break;
        case 'skyuse_inspect':
          Object.assign(reply, { source: platform === 'win32' && args.ocr === false ? 'uia' : 'ocr',
            count: 1, targets: [{ ...hit }], truncated: false });
          break;
        case 'skyuse_run':
          reply.steps = [{ action: args.plan[0].action, applied: true, input_frame: 30, ...PRIVATE }];
          break;
        case 'skyuse_observe':
          reply.goal_reached = true;
          reply.verification = { source: 'ocr', matched: true, matches: 1, frame: 31, ...PRIVATE };
          break;
        case 'skyuse_stop': return change.stop ? change.stop() : { stopped: true, ...PRIVATE };
        default: assert.fail('Unexpected app call ' + name);
      }
      change[name]?.(reply);
      return reply;
    },
  };
  const client = new Session(backend, { portal, desktop: true, platform, now: () => time });
  const call = (name, args = {}) => client.call('skyuse_' + name, args);
  const find = async () => (await call('windows', { query: 'Practice' })).windows[0].window;
  const start = async (options = {}) => (await call('start',
    { window: await find(), goal: GOAL, access: 'control', ...options })).session;
  const target = async session => (await call('inspect', { session, match: LABEL })).labels[0].target;
  return { calls, change, client, call, find, start, target, tick: ms => { time += ms; } };
}

test('the public contract lists only scoped tools and boolean effects', () => {
  for (const portal of [false, true]) {
    const tools = catalog(portal);
    // Verification can complete the goal, which locks out later inputs.
    const read = ['status', 'windows', 'inspect'];
    const input = portal ? [] : ['click', 'scroll', 'type'];
    const names = [...read, 'start', 'verify', 'stop', ...input].map(n => 'skyuse_' + n);
    assert.deepEqual(tools.map(t => t.name).sort(), names.sort());
    for (const { name, annotations, inputSchema } of tools) {
      const key = name.slice('skyuse_'.length);
      assert.equal(inputSchema.additionalProperties, false);
      assert.deepEqual(annotations, {
        readOnlyHint: read.includes(key),
        destructiveHint: key === 'stop' || input.includes(key),
        openWorldHint: input.includes(key),
      });
    }
  }
});

test('rejects invalid flags, references, free plans, unsafe text and unbounded regions before dispatch', async () => {
  const { call, calls } = fixture();
  for (const [name, args, code = 'invalid_arguments'] of [
    ['status', null], ['status', []], ['status', { session: OTHER }],
    ['windows', { query: 'a' }], ['windows', { query: 'Note', titles: 'false' }],
    ['start', { window: OTHER, goal: GOAL, access: 'observe', activate: true }, 'observation_only'],
    ['start', { window: OTHER, goal: GOAL, access: 'auto' }],
    ['inspect', { session: OTHER }, 'narrow_inspection'],
    ['inspect', { session: OTHER, match: LABEL, preview: true }],
    ['inspect', { session: OTHER, match: LABEL, ocr: 1 }],
    ...[[0, 0, 0, 1], [-1, 0, 1, 1], [1, 1, 1, 32769], [1, 1, 1.5, 1], [1, 2, 3]]
      .map(region => ['inspect', { session: OTHER, region }]),
    ...[false, null, TOKEN.slice(1), TOKEN.toUpperCase(), 'z'.repeat(24)].map(session => ['stop', { session }]),
    ['click', { session: OTHER, target: ANCHOR }], ['click', { session: OTHER, target: false }],
    ...[0, 13, -13, 1.5, true].map(ticks => ['scroll', { session: OTHER, target: OTHER, ticks }]),
    ...['', '  ', 'a\nb', 'a\u202eb', '\ud800', 'a'.repeat(501)].map(text => ['type', { session: OTHER, text }]),
    ['run', { plan: [], apply: true }, 'unknown_tool'], ['observe', {}, 'unknown_tool'],
  ]) await assert.rejects(call(name, args), error(code));
  assert.deepEqual(calls, []);
});

test('inspection and verification enforce platform minimums, stream bounds and the pixel limit', async () => {
  for (const [platform, portal, min] of [['win32', false, 4], ['darwin', false, 8],
    ['linux', false, 8], ['linux', true, 8]]) {
    const { call, calls, client, start, change } = fixture(portal, platform);
    change.skyuse_start = r => { r.stream.bounds = [20, 40, 8000, 8000]; };
    const session = await start({ access: 'observe', success_label: 'Saved' });
    for (const action of ['inspect', 'verify']) {
      const {region} = client.tools.find(t => t.name === 'skyuse_' + action).inputSchema.properties;
      assert.match(region.description, new RegExp('at least ' + min + ' pixels'));
      const before = calls.length;
      for (const rect of [[0, 0, min - 1, 20], [1, 1, 20, min - 1], [8001 - min, 0, min, min],
        [0, 8001 - min, min, min], [0, 0, 6000, 6001]]) {
        await assert.rejects(call(action, {session, region:rect}), error('invalid_arguments'));
      }
      assert.equal(calls.length, before);
      for (const rect of [[8000 - min, 8000 - min, min, min], [0, 0, 6000, 6000]]) {
        await call(action, {session, region:rect});
        assert.deepEqual(calls.at(-1)[1].region, rect);
      }
    }
    await client.close();
  }
});

test('portable text follows printable Unicode and ordinary spaces without limiting input to ASCII', async () => {
  for (const platform of ['darwin', 'linux']) {
    const { call, calls, client, start } = fixture(false, platform);
    const session = await start();
    for (const char of ['\u200b', '\u200d', '\u00a0', '\u2009', '\ue000', '\u00ad']) {
      await assert.rejects(call('type', {session, text:'one' + char + 'two'}), error('invalid_arguments'));
    }
    assert.equal(calls.length, 2);
    await call('type', {session, text:' Grüße  世界 '});
    assert.equal(calls.at(-1)[1].plan[0].text, ' Grüße  世界 ');
    await client.close();
  }
});

test('type, inspect, click and verify map to the app without exposing raw identifiers or extra data', async () => {
  const { call, calls, client } = fixture();
  assert.deepEqual(await call('status'), { version: '4.5.0', connection: 'local', access: ['observe', 'control'] });
  const list = await call('windows', { query: 'Practice' });
  const { window } = list.windows[0];
  assert.match(window, /^[0-9a-f]{24}$/);
  assert.deepEqual(list, { windows: [{ window, app: 'Practice', foreground: true, width: 600, height: 480 }],
    truncated: false, system_picker: false });
  const started = await call('start', { window, access: 'control', goal: GOAL, activate: true, success_label: 'Saved' });
  const { session } = started;
  assert.match(session, /^[0-9a-f]{24}$/);
  assert.notEqual(session, TOKEN);
  assert.deepEqual(started, { session, access: 'control', foreground: true, idle_seconds: 120, width: 600, height: 480 });
  const typed = await call('type', { session, text: 'Launch day' });
  assert.deepEqual(typed, { applied: true, verified: false });
  const inspected = await call('inspect', { session, match: LABEL, region: REGION, ocr: true });
  const { target } = inspected.labels[0];
  assert.match(target, /^[0-9a-f]{24}$/);
  assert.notEqual(target, TOKEN);
  assert.deepEqual(inspected, { labels: [{ label: LABEL, target }], matches: 1, omitted: false, foreground: true });
  assert.deepEqual(await call('click', { session, target }), typed);
  await assert.rejects(call('click', { session, target }), error('inspect_required'));
  const region = [400, 32, 156, 48];
  assert.deepEqual(await call('verify', { session, region }), { verified: true, matches: 1, source: 'ocr' });
  await assert.rejects(call('type', { session, text: 'Again' }), error('goal_complete'));
  assert.deepEqual(await call('stop', { session }), { stopped: true });
  await client.close();
  assert.deepEqual(calls, [
    ['skyuse_windows', { query: 'Practice', titles: false }],
    ['skyuse_start', { window: '5310.42', access: 'control', goal: GOAL, activate: true,
      success_label: 'Saved', idle_seconds: 120 }],
    ['skyuse_run', { session: TOKEN, apply: true, plan: [{ action: 'type', text: 'Launch day' }] }],
    ['skyuse_inspect', { session: TOKEN, match: LABEL, region: REGION, ocr: true }],
    ['skyuse_run', { session: TOKEN, apply: true,
      plan: [{ action: 'click', target: LABEL, region: REGION, anchor: ANCHOR }] }],
    ['skyuse_observe', { session: TOKEN, verify_goal: true, region, after_frame: 30, timeout_ms: 1500 }],
    ['skyuse_stop', { session: TOKEN }], ['close'],
  ]);
});

test('window references are short lived, replaceable and private to a connection', async () => {
  const { call, find, calls, tick } = fixture();
  const list = await call('windows', { query: 'Practice', titles: true });
  const first = list.windows[0];
  assert.equal(first.title, TITLE);
  assert.deepEqual(calls[0], ['skyuse_windows', { query: 'Practice', titles: true }]);
  const second = await find();
  const open = window => call('start', { window, access: 'observe', goal: GOAL });
  for (const value of [first.window, OTHER, await fixture().find()]) {
    await assert.rejects(open(value), error('lookup_required'));
  }
  tick(45000);
  await assert.rejects(open(second), error('lookup_required'));
  assert.equal(calls.length, 2);
});

test('EOF stops only the owned session, even after forged references or idle expiry', async () => {
  for (const expired of [false, true]) {
    const { call, start, client, tick, calls } = fixture();
    const session = await start();
    for (const forged of [OTHER, TOKEN, await fixture().start()]) {
      await assert.rejects(call('stop', { session: forged }), error('unknown_session'));
    }
    await assert.rejects(call('windows', { query: 'Practice' }), error('session_active'));
    if (expired) {
      tick(120000);
      await assert.rejects(call('type', { session, text: 'Late' }), error('session_expired'));
    }
    await client.close();
    assert.deepEqual(calls.slice(2), [['skyuse_stop', { session: TOKEN }], ['close']]);
  }
});

test('malformed startup tokens and a busy controller never cause a stop on someone else', async () => {
  for (const session of [false, undefined, 'bad', TOKEN.toUpperCase(), TOKEN + '0', TOKEN]) {
    const { start, client, calls, change } = fixture();
    change.skyuse_start = r => Object.assign(r, { session },
      session === TOKEN ? { error: TITLE, code: 'control_busy' } : {});
    await assert.rejects(start(), error(session === TOKEN ? 'control_busy' : 'start_failed'));
    await client.close();
    assert.deepEqual(calls.slice(2), [['close']]);
  }
});

test('the selected window and both access receipts must agree at start and during observation', async () => {
  for (const access of ['control', 'observe']) {
    const other = access === 'control' ? 'observe' : 'control';
    for (const corrupt of [
      r => { r.stream.window = '5311.42'; }, r => { r.access = other; },
      r => { r.stream.access = other; }, r => { delete r.access; }, r => { delete r.stream.access; },
      r => { r.read_only = access === 'control'; }, r => { r.stream.read_only = access === 'control'; },
      r => { r.input = access === 'observe'; }, r => { r.stream.input = access === 'observe'; },
    ]) {
      const { change, start, calls, client, call } = fixture();
      change.skyuse_start = corrupt;
      await assert.rejects(start({ access }), error('target_changed'));
      assert.deepEqual(calls.at(-1), ['skyuse_stop', { session: TOKEN }]);
      delete change.skyuse_start;
      const session = await start({ access });
      change.skyuse_inspect = corrupt;
      await assert.rejects(call('inspect', { session, region: REGION }), error('session_interrupted'));
      await assert.rejects(call('type', { session, text: 'Again' }), error('session_interrupted'));
      await client.close();
      assert.deepEqual(calls.slice(-2), [['skyuse_stop', { session: TOKEN }], ['close']]);
      assert.ok(!calls.some(([name]) => name === 'skyuse_run'));
    }
  }
});

test('read-only clients receive labels without targets and cannot enter input', async () => {
  const { start, call, calls } = fixture(false, 'linux');
  const session = await start({ access: 'observe', activate: false });
  assert.deepEqual(calls[1], ['skyuse_start', { access: 'observe', goal: GOAL, idle_seconds: 120, window: '5310.42' }]);
  const read = await call('inspect', { session, region: REGION, ocr: false });
  assert.deepEqual(read.labels, [{ label: LABEL }]);
  assert.deepEqual(calls.at(-1), ['skyuse_inspect', { session: TOKEN, region: REGION }]);
  await assert.rejects(call('click', { session, target: OTHER }), error('observation_only'));
  await assert.rejects(call('scroll', { session, target: OTHER, ticks: 2 }), error('observation_only'));
  await assert.rejects(call('type', { session, text: 'New' }), error('observation_only'));
  await assert.rejects(call('verify', { session }), error('success_label_required'));
  assert.equal(calls.length, 3);
});

test('inspection keeps Windows UIA, explicit OCR and automatic source selection distinct', async () => {
  for (const [platform, portal] of [['win32', false], ['darwin', false], ['linux', false], ['linux', true]]) {
    const { call, calls, client, start } = fixture(portal, platform);
    const session = await start({ access: 'observe' });
    for (const option of [{}, { ocr: false }, { ocr: true }]) {
      const read = await call('inspect', { session, region: REGION, match: LABEL, ...option });
      assert.deepEqual(read, { labels: [{ label: LABEL }], matches: 1, omitted: false, foreground: !portal });
      const forwarded = platform === 'win32' || option.ocr ? option : {};
      assert.deepEqual(calls.at(-1), ['skyuse_inspect',
        { session: TOKEN, region: REGION, match: LABEL, ...forwarded }]);
    }
    assert.equal(calls.length, 5);
    await client.close();
  }
});

test('only a scoped automatic Windows read discloses the two fixed fallback fields', async () => {
  const { call, calls, change, client, start } = fixture(false, 'win32');
  const session = await start({ access: 'observe' });
  const opts = { session, match: LABEL, region: REGION };
  change.skyuse_inspect = r => Object.assign(r, { fallback: 'uia_timeout', diagnostic: TITLE });
  assert.deepEqual(await call('inspect', opts), {
    labels: [{ label: LABEL }], matches: 1, omitted: false, foreground: true,
    source: 'ocr', fallback: 'uia_timeout',
  });
  assert.deepEqual(calls.slice(2), [['skyuse_inspect', { session: TOKEN, match: LABEL, region: REGION }]]);
  for (const args of [{ session, match: LABEL }, { session, region: REGION },
    { ...opts, ocr: true }, { ...opts, ocr: false }]) {
    await assert.rejects(call('inspect', args), error('bad_observation'));
  }
  for (const invalid of [{ source: 'uia' }, { source: null }, { source: ['ocr'] }, { timed_out: true },
    { fallback: TITLE }, { fallback: false }, { fallback: null }, { fallback: ['uia_timeout'] }]) {
    change.skyuse_inspect = r => Object.assign(r, { fallback: 'uia_timeout' }, invalid);
    await assert.rejects(call('inspect', opts), error('bad_observation'));
  }
  change.skyuse_inspect = r => Object.assign(r, { fallback: 'uia_timeout', stopped: true });
  await assert.rejects(call('inspect', opts), error('session_interrupted'));
  await assert.rejects(call('inspect', opts), error('session_interrupted'));
  await client.close();
  assert.deepEqual(calls.slice(-2), [['skyuse_stop', { session: TOKEN }], ['close']]);
});

test('unexpected inspection fallback cannot issue or preserve a control target', async () => {
  for (const [platform, portal, access] of [['win32', false, 'control'], ['darwin', false, 'observe'],
    ['linux', false, 'observe'], ['linux', true, 'observe']]) {
    const { call, calls, change, client, start, target } = fixture(portal, platform);
    const session = await start({ access });
    const opts = { session, match: LABEL, region: REGION };
    for (const fallback of ['uia_timeout', TITLE, null]) {
      delete change.skyuse_inspect;
      const previous = access === 'control' && await target(session);
      change.skyuse_inspect = r => { r.fallback = fallback; };
      await assert.rejects(call('inspect', opts), error('bad_observation'));
      if (access === 'control') {
        await assert.rejects(call('click', { session, target: previous }), error('inspect_required'));
      }
    }
    if (access === 'control') {
      for (const ocr of [true, false]) {
        change.skyuse_inspect = r => { r.source = ocr ? 'uia' : 'ocr'; };
        await assert.rejects(call('inspect', { ...opts, ocr }), error('bad_observation'));
      }
    }
    assert.ok(!calls.some(([name]) => name === 'skyuse_run'));
    await client.close();
  }
});

test('Wayland exposes only the system picker and observation without a foreground claim', async () => {
  const { call, calls, client } = fixture(true);
  assert.deepEqual((await call('status')).access, ['observe']);
  const list = await call('windows', { query: 'Practice' });
  const { window } = list.windows[0];
  assert.deepEqual(list, { windows: [{ window, app: 'Desktopportal', foreground: false }],
    truncated: false, system_picker: true });
  const options = { window, access: 'observe', goal: GOAL };
  await assert.rejects(call('start', { ...options, access: 'control' }), error('invalid_arguments'));
  await assert.rejects(call('start', { ...options, activate: false }), error('invalid_arguments'));
  const { session, foreground } = await call('start', options);
  assert.equal(foreground, false);
  assert.equal(calls[1][1].window, '1.1');
  for (const name of ['type', 'click', 'scroll']) await assert.rejects(call(name, { session }), error('unknown_tool'));
  assert.deepEqual(await call('inspect', { session, match: LABEL }), {
    labels: [{ label: LABEL }], matches: 1, omitted: false, foreground: false,
  });
  await client.close();
  assert.deepEqual(calls.map(([name]) => name), ['skyuse_windows', 'skyuse_start', 'skyuse_inspect', 'skyuse_stop', 'close']);
});

test('status reports only the offered modes, without local readiness probes or mutable schema references', async () => {
  for (const portal of [false, true]) {
    const { call, calls, client } = fixture(portal);
    const start = client.tools.find(t => t.name === 'skyuse_start');
    const info = await call('status');
    assert.deepEqual(info.access, start.inputSchema.properties.access.enum);
    info.access.push('auto');
    assert.deepEqual((await call('status')).access, portal ? ['observe'] : ['observe', 'control']);
    assert.deepEqual(calls, []);
    await client.close();
  }
});

test('only a single complete result with an anchor grants a target', async () => {
  const { start, call, change, target, calls } = fixture();
  const session = await start();
  const previous = await target(session);
  for (const [modify, matches, omitted, labels] of [
    [r => { r.targets = []; r.count = 0; }, 0, false, 0],
    [r => { r.count = 2; r.targets.push(r.targets[0]); }, 2, false, 2],
    [r => { r.truncated = true; }, 1, true, 1],
    [r => { r.count = 2; }, 2, true, 1],
    [r => { delete r.targets[0].anchor; }, 1, false, 1],
    [r => { r.targets[0].anchor = TOKEN; }, 1, false, 1],
    [r => { r.targets[0].label = 'a\nb'; }, 1, true, 0],
    [r => { r.targets[0].label = 'a'.repeat(181); }, 1, true, 0],
  ]) {
    change.skyuse_inspect = modify;
    const seen = await call('inspect', { session, match: LABEL });
    assert.deepEqual(seen, { matches, omitted, labels: Array(labels).fill({ label: LABEL }), foreground: true });
  }
  for (const count of [-1, 0, 0.5, false]) {
    change.skyuse_inspect = r => { r.count = count; };
    await assert.rejects(call('inspect', { session, match: LABEL }), error('bad_observation'));
  }
  for (const forged of [OTHER, TOKEN, previous]) {
    await assert.rejects(call('click', { session, target: forged }), error('inspect_required'));
  }
  assert.ok(!calls.some(([name]) => name === 'skyuse_run'));
});

test('target expires at 45 seconds and typing invalidates it, scroll sends one signed wheel step', async () => {
  const { call, calls, start, target, tick } = fixture();
  const session = await start();
  const scroll = target => call('scroll', { session, target, ticks: -12 });
  const expired = await target(session);
  tick(45000);
  await assert.rejects(scroll(expired), error('inspect_required'));
  const stale = await target(session);
  await call('type', { session, text: 'New' });
  await assert.rejects(scroll(stale), error('inspect_required'));
  const fresh = await target(session);
  tick(44999);
  assert.deepEqual(await scroll(fresh), { applied: true, verified: false });
  assert.deepEqual(calls.at(-1), ['skyuse_run', { session: TOKEN, apply: true,
    plan: [{ action: 'wheel', target: LABEL, anchor: ANCHOR, ticks: -12 }] }]);
  await assert.rejects(scroll(fresh), error('inspect_required'));
});

test('verification requires a newer frame, a unique match and explicit goal completion', async () => {
  const { call, start, calls, change, target } = fixture();
  const session = await start({ success_label: 'Saved' });
  await call('type', { session, text: 'Launch day' });
  const stale = await target(session);
  for (const corrupt of [
    r => { delete r.verification; }, r => { r.timed_out = true; },
    r => { r.verification.source = 'model'; }, r => { r.verification.matches = -1; },
    ...[undefined, -1, 29, 30, 30.5, Number.MAX_SAFE_INTEGER + 1].map(frame => r => { r.verification.frame = frame; }),
  ]) {
    change.skyuse_observe = corrupt;
    await assert.rejects(call('verify', { session }), error('bad_observation'));
  }
  await assert.rejects(call('click', { session, target: stale }), error('inspect_required'));
  for (const matches of [0, 2, 1]) {
    change.skyuse_observe = r => { r.verification.matches = matches; r.goal_reached = false; };
    assert.deepEqual(await call('verify', { session }), { matches, verified: false, source: 'ocr' });
  }
  change.skyuse_observe = r => { r.verification.source = 'controls'; };
  assert.deepEqual(await call('verify', { session }), { matches: 1, verified: true, source: 'controls' });
  assert.equal(await target(session), undefined);
  assert.equal(calls.filter(([name]) => name === 'skyuse_run').length, 1);
  for (const [name, args] of calls) if (name === 'skyuse_observe') assert.equal(args.after_frame, 30);
});

test('a duplicate, missing or negative match cannot verify even with a contradictory success flag', async () => {
  for (const [matches, matched] of [[2, true], [0, true], [1, false]]) {
    const { call, start, change } = fixture();
    const session = await start({ success_label: 'Saved' });
    change.skyuse_observe = r => Object.assign(r.verification, { matches, matched });
    assert.deepEqual(await call('verify', { session }), { matches, verified: false, source: 'ocr' });
    await assert.rejects(call('type', { session, text: 'Again' }), error('goal_complete'));
  }
});

test('new proof status must agree with the exact receipt, without disclosing backend reasons', async () => {
  for (const [status, matched, matches, reached, expected] of [
    ['verified', true, 1, true, 'verified'],
    ['not_observed', false, 0, undefined, 'not_observed'],
    ['uncertain', false, 1, false, 'uncertain'],
    ['uncertain', false, 2, false, 'uncertain'],
    ['uncertain', true, 1, true, 'uncertain'],
    ['not_observed', true, 1, true, 'uncertain'],
    ['verified', true, 1, false, 'uncertain'],
    ['verified', false, 1, true, 'uncertain'],
    ['verified', true, 2, true, 'uncertain'],
  ]) {
    const { start, call, client, change } = fixture();
    const session = await start({ success_label: 'Saved' });
    change.skyuse_observe = r => {
      r.goal_reached = reached;
      Object.assign(r.verification, { status, matched, matches, reason: TITLE });
    };
    assert.deepEqual(await call('verify', {session}),
      {verified:expected === 'verified', status:expected, source:'ocr', matches});
    if (reached) await assert.rejects(call('type', {session, text:'Again'}), error('goal_complete'));
    await client.close();
  }
});

test('unsupported proof statuses, stale frames and contradictory zero-frame evidence never succeed', async () => {
  const { start, call, client, change } = fixture();
  const session = await start({success_label:'Saved'});
  for (const status of [null, true, TITLE, 'success', ['verified']]) {
    change.skyuse_observe = r => { r.verification.status = status; };
    await assert.rejects(call('verify', {session}), error('bad_observation'));
  }
  change.skyuse_observe = r => Object.assign(r.verification, {status:'verified', frame:0});
  assert.deepEqual(await call('verify', {session}),
    {verified:false, matches:1, source:'ocr', status:'uncertain'});
  await client.close();
  const fresh = fixture();
  const current = await fresh.start({success_label:'Saved'});
  await fresh.call('type', {session:current, text:'Launch day'});
  fresh.change.skyuse_observe = r => Object.assign(r.verification, {status:'verified', frame:30});
  await assert.rejects(fresh.call('verify', {session:current}), error('bad_observation'));
  await fresh.client.close();
});

test('input errors, manual handoff and inconclusive receipts block blind replay', async () => {
  for (const [corrupt, expected] of [
    [r => { r.error = ''; }, error('session_interrupted')],
    [r => { r.error = TITLE; r.check_effect_before_retry = true; }, error('session_interrupted')],
    [r => { r.stopped = true; }, error('session_interrupted')],
    [r => { r.interrupted = true; }, error('session_interrupted')],
    [r => { r.input_state = 'busy'; }, error('session_interrupted')],
    [r => { r.input = false; }, error('session_interrupted')],
    [r => { r.stream.input = false; }, error('session_interrupted')],
    [r => { r.stream.foreground = false; }, error('input_unconfirmed')],
    [r => { r.steps = []; }, error('input_unconfirmed')],
    [r => { r.steps.push(r.steps[0]); }, error('input_unconfirmed')],
    [r => { r.steps[0].action = 'wheel'; }, error('input_unconfirmed')],
    [r => { r.steps[0].applied = false; }, error('input_unconfirmed')],
    [r => { delete r.steps[0].input_frame; }, error('input_unconfirmed')],
    [() => { throw new Error('backend_lost'); }, /backend_lost/],
  ]) {
    const { call, calls, start, change, client } = fixture();
    change.skyuse_run = corrupt;
    const session = await start();
    const type = () => call('type', { session, text: 'Launch day' });
    await assert.rejects(type(), expected);
    await assert.rejects(type(), error('session_interrupted'));
    await assert.rejects(call('inspect', { session, region: REGION }), error('session_interrupted'));
    await client.close();
    assert.deepEqual(calls.slice(2).map(([name]) => name), ['skyuse_run', 'skyuse_stop', 'close']);
  }
});

test('EOF still retires transport if the stop cannot be confirmed', async () => {
  const { calls, start, change, client } = fixture();
  await start({ access: 'observe' });
  change.stop = () => ({ error: TITLE, stopped: false, ...PRIVATE });
  await assert.rejects(client.close(), error('stop_unconfirmed'));
  assert.deepEqual(calls.slice(-2), [['skyuse_stop', { session: TOKEN }], ['close']]);
});
