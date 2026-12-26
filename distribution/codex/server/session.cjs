'use strict';

const {randomBytes} = require('node:crypto');
const {performance} = require('node:perf_hooks');
const {catalog, validate, check, validText, isWayland} = require('./contract.cjs');

const IDLE = 120;
const REF_MS = 45000;
const ref = () => randomBytes(12).toString('hex');
const hasDesktop = () => process.platform !== 'linux' || (isWayland()
  ? !!process.env.DBUS_SESSION_BUS_ADDRESS && !!process.env.XDG_RUNTIME_DIR
  : !!process.env.DISPLAY?.trim());
const isWindow = value => typeof value === 'string' && /^[1-9]\d{0,9}\.[1-9]\d{0,9}$/.test(value);
const clean = value => validText(value) ? value.slice(0, 120) : undefined;
function matchesSession(reply, session) {
  const readonly = session.access === 'observe';
  return reply.stream?.window === session.id && [reply, reply.stream].every(row =>
    row.access === session.access && (!Object.hasOwn(row, 'input') || row.input === !readonly) &&
      (readonly ? row.read_only === true : row.read_only !== true));
}
const dimensions = bounds => Array.isArray(bounds) && bounds.length === 4 &&
  bounds.every(Number.isSafeInteger) && bounds[2] > 0 && bounds[3] > 0
  ? {width: bounds[2], height: bounds[3]} : {};

// Never pass back a backend token. References are short lived and scoped to
// this connection. The app applies the final independent checks before input.
class Session {
  constructor(backend, {portal = isWayland(), desktop = hasDesktop(), platform = process.platform,
    now = () => performance.now()} = {}) {
    this.backend = backend;
    this.portal = portal;
    this.now = now;
    this.desktop = desktop;
    this.portable = portal || platform !== 'win32';
    this.tools = catalog(portal, this.portable).filter(t => desktop || t.name === 'skyuse_status');
    this.windows = new Map();
    this.targets = new Map();
    this.current = null;
  }

  async call(name, args) {
    // The transport dispatches serially. Never race an input against timer cleanup.
    clearTimeout(this.timer);
    if (this.expiring) await this.expiring;
    try { return await this.execute(name, args); }
    finally { this.arm(); }
  }

  arm() {
    const s = this.current;
    if (!s || s.stopping) return;
    this.timer = setTimeout(() => {
      if (s !== this.current) return;
      if (this.now() < s.until) return this.arm();
      this.expiring = this.stop().catch(() => {
        // A failed stop never restores control. Allow only an explicit stop.
        s.blocked = true;
      }).finally(() => { this.expiring = null; });
    }, Math.max(1, Math.ceil(s.until - this.now())));
    this.timer.unref();
  }

  async execute(name, args) {
    validate(this.tools.find(t => t.name === name), args, this.portable);
    if (name === 'skyuse_status') {
      const {version} = await this.backend.ready();
      if (!this.desktop) return {version, connection: 'local', access: [],
        reason: 'desktop_context_missing', guidance: 'Allow the Linux desktop environment variables in the local client. See SkyUse plugin support.'};
      // The app's unscoped status can probe configured model services. Report
      // only our advertised modes, never a claim about live permissions.
      const start = this.tools.find(t => t.name === 'skyuse_start');
      return {version, connection: 'local', access: [...start.inputSchema.properties.access.enum]};
    }
    if (name === 'skyuse_windows') return this.find(args);
    if (name === 'skyuse_start') return this.start(args);
    const s = this.current;
    check(s && s.ref === args.session, 'unknown_session');
    if (name === 'skyuse_stop') return this.stop();
    if (this.now() >= s.until) {
      await this.stop();
      check(false, 'session_expired');
    }
    check(!s.blocked, 'session_interrupted');
    if (args.region && s.size.width) {
      const [x, y, w, h] = args.region;
      check(x + w <= s.size.width && y + h <= s.size.height);
    }
    let result;
    if (name === 'skyuse_inspect') result = await this.inspect(s, args);
    else if (name === 'skyuse_verify') result = await this.verify(s, args);
    else result = await this.input(s, name, args);
    s.until = this.now() + IDLE * 1000;
    return result;
  }

  async find({query, titles = false}) {
    check(!this.current, 'session_active');
    this.windows.clear();
    const r = await this.backend.call('skyuse_windows', {query, titles});
    check(!Object.hasOwn(r, 'error') && Array.isArray(r.windows), 'lookup_unavailable');
    const windows = [];
    for (const w of r.windows.slice(0, 8)) {
      if (!w || !isWindow(w.window)) continue;
      const window = ref();
      this.windows.set(window, {id: w.window, until: this.now() + REF_MS});
      windows.push({window, app: clean(w.app), ...(titles && {title: clean(w.title)}),
        foreground: (w.active ?? w.foreground) === true, ...dimensions(w.bounds)});
    }
    return {windows, truncated: r.windows.length > 8, system_picker: this.portal};
  }

  async start(a) {
    check(!this.current, 'session_active');
    const w = this.windows.get(a.window);
    check(w && this.now() < w.until, 'lookup_required');
    this.windows.clear();
    const r = await this.backend.call('skyuse_start', {
      window: w.id, goal: a.goal, access: a.access, idle_seconds: IDLE,
      ...(a.activate && {activate: true}), ...(a.success_label && {success_label: a.success_label}),
    });
    check(!Object.hasOwn(r, 'error') && typeof r.session === 'string' && /^[0-9a-f]{24}$/.test(r.session),
      r.code === 'control_busy' ? 'control_busy' : 'start_failed');
    const s = {token: r.session, ref: ref(), id: w.id, access: a.access,
      verify: !!a.success_label, until: this.now() + IDLE * 1000};
    this.current = s;
    if (!matchesSession(r, s)) {
      await this.stop();
      check(false, 'target_changed');
    }
    s.size = dimensions(r.stream.bounds);
    return {session: s.ref, access: s.access, idle_seconds: IDLE,
      foreground: r.stream.foreground === true, ...s.size};
  }

  async request(s, name, args) {
    const r = await this.backend.call(name, {session: s.token, ...args});
    if (Object.hasOwn(r, 'error') || r.stopped || r.interrupted || r.input_state === 'busy' ||
        !matchesSession(r, s)) {
      s.blocked = true;
      this.targets.clear();
      check(false, 'session_interrupted');
    }
    return r;
  }

  async inspect(s, {match, region, ocr}) {
    this.targets.clear();
    // On Windows an explicit false requests UIA only. Portable clients
    // keep the platform default unless they explicitly request OCR.
    const selected = ocr === true || (!this.portable && ocr === false);
    const r = await this.request(s, 'skyuse_inspect',
      {...(match && {match}), ...(region && {region}), ...(selected && {ocr})});
    check(Array.isArray(r.targets) && Number.isSafeInteger(r.count) && r.count >= r.targets.length,
      'bad_observation');
    if (!this.portable && selected && Object.hasOwn(r, 'source')) {
      check(r.source === (ocr ? 'ocr' : 'uia'), 'bad_observation');
    }
    const fallback = Object.hasOwn(r, 'fallback');
    if (fallback) {
      check(!this.portable && s.access === 'observe' && match && region && ocr === undefined &&
        r.source === 'ocr' && r.fallback === 'uia_timeout' &&
        (!Object.hasOwn(r, 'timed_out') || r.timed_out === false), 'bad_observation');
    }
    const labels = [];
    for (const row of r.targets.slice(0, 16)) {
      if (!validText(row?.label) || row.label.length > 180) continue;
      const item = {label: row.label};
      if (s.access === 'control' && !s.done && !r.truncated && r.count === 1 &&
          r.targets.length === 1 && typeof row.anchor === 'string' && /^[0-9a-f]{16}$/.test(row.anchor)) {
        item.target = ref();
        this.targets.set(item.target, {label: row.label, anchor: row.anchor, region,
          until: this.now() + REF_MS});
      }
      labels.push(item);
    }
    return {labels, matches: r.count, omitted: r.truncated === true || labels.length !== r.count,
      foreground: r.stream.foreground === true, ...(fallback && {source: 'ocr', fallback: 'uia_timeout'})};
  }

  async verify(s, {region}) {
    check(s.verify, 'success_label_required');
    this.targets.clear();
    const r = await this.request(s, 'skyuse_observe', {
      verify_goal: true, ...(region && {region}), timeout_ms: 1500,
      ...(s.after != null && {after_frame: s.after}),
    });
    const v = r.verification;
    check(!r.timed_out && Number.isSafeInteger(v?.matches) && v.matches >= 0 &&
          Number.isSafeInteger(v.frame) && v.frame >= 0 && (s.after == null || v.frame > s.after) &&
          ['ocr', 'controls'].includes(v.source), 'bad_observation');
    // 4.5 supplied only matched, matches and goal_reached. Newer evidence
    // must independently confirm the match. Do not copy backend diagnostics.
    const hasStatus = Object.hasOwn(v, 'status');
    check(!hasStatus || ['verified', 'not_observed', 'uncertain'].includes(v.status), 'bad_observation');
    const verified = v.matched === true && v.matches === 1 && r.goal_reached === true &&
      (!hasStatus || (v.status === 'verified' && v.frame > 0));
    if (verified || r.goal_reached) s.done = true;
    const result = {verified, matches: v.matches, source: v.source};
    if (hasStatus) {
      const missing = v.status === 'not_observed' && v.frame > 0 && v.matched === false &&
        v.matches === 0 && !r.goal_reached;
      result.status = verified ? 'verified' : missing ? 'not_observed' : 'uncertain';
    }
    return result;
  }

  async input(s, name, args) {
    check(s.access === 'control' && !this.portal, 'observation_only');
    check(!s.done, 'goal_complete');
    let step;
    if (name === 'skyuse_type') {
      step = {action: 'type', text: args.text};
    } else {
      const t = this.targets.get(args.target);
      check(t && this.now() < t.until, 'inspect_required');
      step = {action: name === 'skyuse_click' ? 'click' : 'wheel',
        target: t.label, anchor: t.anchor, ...(t.region && {region: t.region})};
      if (name === 'skyuse_scroll') step.ticks = args.ticks;
    }
    this.targets.clear();
    // Never replay a command, even when the app stopped after sending it.
    s.blocked = true;
    const r = await this.request(s, 'skyuse_run', {plan: [step], apply: true});
    const receipt = r.steps?.[0];
    check(r.steps?.length === 1 && receipt?.action === step.action && receipt.applied === true &&
      Number.isSafeInteger(receipt.input_frame) && receipt.input_frame >= 0 &&
      r.stream.foreground === true, 'input_unconfirmed');
    s.blocked = false;
    s.after = receipt.input_frame;
    return {applied: true, verified: false};
  }

  async stop() {
    const s = this.current;
    this.targets.clear();
    this.windows.clear();
    if (!s) return {stopped: true};
    s.blocked = true;
    s.stopping = true;
    const r = await this.backend.call('skyuse_stop', {session: s.token});
    check(!Object.hasOwn(r, 'error') && (r.stopped === true || r.active === false), 'stop_unconfirmed');
    this.current = null;
    return {stopped: true};
  }

  async close() {
    clearTimeout(this.timer);
    if (this.expiring) await this.expiring;
    try { await this.stop(); }
    finally { await this.backend.close(); }
  }
}

module.exports = {Session};
