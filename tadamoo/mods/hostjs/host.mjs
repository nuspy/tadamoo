// The mod host: one Node process per conversation (and one for the server). It loads the mods a conversation has on, keeps their hooks in one chain, and
// runs it. The last link of every event and of every call on `$` is a request to the Python side, which does the real work with its own permissions.
// Lines of JSON on stdin and stdout, both ways, one request or answer to a line: {id, method, params} asks, {id, result|error} answers, {method, params} tells.
import vm from 'node:vm';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { stripTypeScriptTypes } from 'node:module';

const HOOK_TIMEOUT_MS = Number(process.env.TADAMOO_MOD_HOOK_MS || 120000);
const SOURCE_SUFFIXES = ['.ts', '.tsx', '.jsx', '.js', '.mjs', '.cjs', '.mts', '.cts'];
const TYPED = new Set(['.ts', '.mts', '.cts']);
const NEEDS_TRANSPILE = new Set(['.tsx', '.jsx']);

let mods = [];                                  // the mods loaded, in the order the person has them: the first is the outermost of every chain
const waiting = new Map();
let nextId = 1;

const send = message => process.stdout.write(JSON.stringify(message) + '\n');
const ask = (method, params) => new Promise((resolve, reject) => {
  const id = nextId++;
  waiting.set(id, { resolve, reject });
  send({ id, method, params });
});
const tell = (method, params) => send({ method, params });

// ---- matching -----------------------------------------------------------------------------------------------------------------------------

function patternSelects(pattern, name) {
  if (Array.isArray(pattern)) return pattern.some(p => patternSelects(p, name));
  if (typeof pattern !== 'string') return false;
  if (pattern.startsWith('!')) return !patternSelects(pattern.slice(1), name);
  if (pattern === '*') return true;
  if (pattern.endsWith('.*')) return name.startsWith(pattern.slice(0, -1));
  return pattern === name;
}

// A leaf is `===` or a RegExp tested on the value as a string; an array is any-of; an object is a partial of an object.
function matchesValue(wanted, value) {
  if (wanted instanceof RegExp || (wanted && typeof wanted === 'object' && wanted.constructor && wanted.constructor.name === 'RegExp')) return typeof value === 'string' && wanted.test(value);
  if (Array.isArray(wanted)) return wanted.some(w => matchesValue(w, value));
  if (wanted && typeof wanted === 'object') return value && typeof value === 'object' && Object.entries(wanted).every(([k, w]) => matchesValue(w, value[k]));
  return wanted === value;
}
const matches = (matcher, input) => matcher === undefined || matchesValue(matcher, input);

// ---- a mod's environment --------------------------------------------------------------------------------------------------------------------

function deepFreeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(value[key]);
  }
  return value;
}
const plain = value => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));

// What a module may use besides the language itself: the web's own helpers, and the two names JSX compiles to. No require, no process, no timers, no fetch.
function globalsFor(mod) {
  return {
    URL, URLSearchParams, TextEncoder, TextDecoder, AbortController, AbortSignal, structuredClone, atob, btoa,
    h: (type, props, ...children) => ({ component: type, props: props || {}, children: children.flat(Infinity) }),
    Fragment: Symbol.for('tadamoo.fragment'),
    console: { log: (...a) => log(mod, 'console', a.map(String).join(' ')), error: (...a) => log(mod, 'console', a.map(String).join(' ')), warn: (...a) => log(mod, 'console', a.map(String).join(' ')) },
  };
}

function log(mod, event, line) { tell('log', { plugin: mod.name, event, line: String(line).slice(0, 400) }); }

function resolveFile(mod, from, specifier) {
  const base = path.resolve(path.dirname(from), specifier);
  const inside = file => path.relative(mod.dir, file) && !path.relative(mod.dir, file).startsWith('..') && !path.isAbsolute(path.relative(mod.dir, file));
  const swapped = { '.js': ['.ts', '.tsx'], '.mjs': ['.mts'], '.cjs': ['.cts'], '.jsx': ['.tsx'] }[path.extname(base)] || [];      // TypeScript's own way: ./x.js names x.ts
  const stem = base.slice(0, base.length - path.extname(base).length);
  const candidates = [base, ...SOURCE_SUFFIXES.map(s => base + s), ...swapped.map(s => stem + s), ...SOURCE_SUFFIXES.map(s => path.join(base, 'index' + s))];
  const found = candidates.find(f => inside(f) && fs.existsSync(f) && fs.statSync(f).isFile() && SOURCE_SUFFIXES.includes(path.extname(f)));
  if (!found) throw new Error(`${specifier} is not a file of the mod`);
  return found;
}

function sourceOf(file) {
  const suffix = path.extname(file);
  const text = fs.readFileSync(file, 'utf8');
  if (NEEDS_TRANSPILE.has(suffix)) throw new Error(`${path.basename(file)} needs the transpiler (esbuild), which is not installed`);
  return TYPED.has(suffix) ? stripTypeScriptTypes(text) : text;
}

async function loadModule(mod, context) {
  const modules = new Map();
  const make = file => {
    if (modules.has(file)) return modules.get(file);
    const m = new vm.SourceTextModule(sourceOf(file), { context, identifier: file });
    modules.set(file, m);
    return m;
  };
  const linker = async (specifier, referencing) => {
    if (specifier === 'claude-code') {
      const names = Object.keys(RUNTIME);
      return new vm.SyntheticModule(names, function () { for (const k of names) this.setExport(k, RUNTIME[k]); }, { context });
    }
    if (specifier.startsWith('claude-code/')) return new vm.SyntheticModule([], () => {}, { context });          // the test kit is not here
    if (!specifier.startsWith('.')) throw new Error(`${specifier}: a mod imports only its own files`);
    return make(resolveFile(mod, referencing.identifier, specifier));          // Node links what it returns, and what that imports, with this same linker
  };
  const entry = make(mod.entry);
  await entry.link(linker);
  await entry.evaluate();
  return entry.namespace;
}

// The arguments of a call on `$` as the object its event carries, by the call's own name; one not listed here takes its first argument as it is.
const SHAPES = {
  'ui.toast': (text, options) => ({ text, ...(options && options.timeoutMs !== undefined ? { timeoutMs: options.timeoutMs } : {}) }),
  'ui.status': text => ({ text }),
  'ui.log': (text, to) => ({ text, to: to ?? 'transcript' }),
  'ui.notice': (text, toolUseId) => ({ tool_use_id: toolUseId, text }),
  'fs.read': (path, options) => ({ path, as: (options && options.as) || 'text' }),
  'fs.write': (path, text) => ({ path, text }),
  'fs.list': path => ({ path: path ?? '' }),
  'fs.exists': path => ({ path }),
  'fs.stat': (path, options) => ({ path, resolve: !!(options && options.resolve) }),
  'store.get': key => ({ key }),
  'store.set': (key, value) => ({ key, value }),
  'store.delete': key => ({ key }),
  'clock.sleep': ms => ({ ms }),
  'clock.after': (ms, fn) => ({ ms }),
  'http.fetch': (url, init) => ({ url, ...(init ? { init } : {}) }),
  'process.run': (argv, init) => ({ argv: [...argv], ...(init ? { init } : {}) }),
  'env.get': name => ({ name }),
  'env.set': (name, value) => ({ name, ...(value !== undefined ? { value } : {}) }),
};
const shaped = (name, args) => (SHAPES[name] ? SHAPES[name](...args) : args.length ? args[0] : {});

// ---- state, panes and the drawing ------------------------------------------------------------------------------------------------------------

const states = new Map();                       // `plugin:key` -> { value, version }; it outlives a reload, as the session's does
const panes = new Map();                        // id -> { id, title }: the panes the mods opened
let handlers = new Map();                       // key -> the function a drawn element calls when it is pressed or changed
let drawn = new Map();                          // slot -> the JSON last sent for it
let drawing = null;
const stateKey = ({ plugin, key }) => `${plugin}:${key}`;

const ELEMENTS = new Proxy({}, { get: (_, name) => (typeof name === 'string' ? name : undefined) });          // `$.ui.resolve(e)`: each element is its own name

async function readSource($, source) {
  if (source && source.__atom) {
    const got = await $.state.get({ plugin: source.ref.plugin, key: source.ref.key });
    return got && got.value !== undefined ? got.value : source.initial;
  }
  if (source && source.__derive) return source.fn(...(await Promise.all(source.sources.map(x => readSource($, x)))));
  if (source && source.__member) return readSource($, { __atom: true, ref: { plugin: source.family.ref.plugin, key: `${source.family.ref.key}:${source.key}` }, initial: source.family.initial });
  return source;
}

const RUNTIME = {
  atom: (ref, initial, options = {}) => ({ __atom: true, ref, initial, options }),
  derive: (sources, fn) => ({ __derive: true, sources, fn }),
  memberOf: (family, e) => ({ __member: true, family, key: e && e.requestId }),
  read: ($, source) => readSource($, source),
  update: async ($, atom, fn) => {
    for (let attempt = 0; attempt < 6; attempt++) {
      const current = await $.state.get({ plugin: atom.ref.plugin, key: atom.ref.key });
      const value = fn(current && current.value !== undefined ? current.value : atom.initial);
      const done = await $.state.set({ plugin: atom.ref.plugin, key: atom.ref.key, value, ifVersion: current ? current.version : 0 });
      if (done && done.isSet) return value;
    }
    throw new Error(`${atom.ref.plugin}:${atom.ref.key} kept changing while it was updated`);
  },
  tier: () => {},
};

// The calls that need no one outside: the clock, the state and the panes.
const LOCAL = {
  'clock.now': () => Date.now(),
  'clock.sleep': ({ ms }) => new Promise(resolve => setTimeout(() => resolve(undefined), Math.max(0, Math.min(Number(ms) || 0, 600000)))),
  'state.get': a => { const v = states.get(stateKey(a)); return v ? { value: v.value, version: v.version } : { value: undefined, version: 0 }; },
  'state.set': a => {
    const k = stateKey(a), have = states.get(k) || { value: undefined, version: 0 };
    if (a.ifVersion !== undefined && a.ifVersion !== have.version) return { isSet: false, version: have.version };
    states.set(k, { value: a.value, version: have.version + 1 });
    scheduleDraw();
    return { isSet: true, version: have.version + 1 };
  },
  'ui.open': a => { panes.set(a.id, { id: a.id, title: a.title || a.id }); scheduleDraw(); return { isPlaced: true }; },
  'ui.close': a => { panes.delete(a.id); drawn.delete(`pane:${a.id}`); tell('tree', { slot: `pane:${a.id}`, tree: null }); return undefined; },
  'ui.panes': () => [...panes.values()],
  'ui.invalidate': () => { scheduleDraw(); return undefined; },
};

// A drawn tree as JSON: an element is { component, props, children }, a function in its props becomes a key the page sends back when the element is pressed.
function serialize(node) {
  if (node === null || node === undefined || typeof node === 'boolean') return [];
  if (typeof node === 'string' || typeof node === 'number') return [node];
  if (Array.isArray(node)) return node.flatMap(serialize);
  if (typeof node === 'object' && 'component' in node) {
    const children = (node.children || []).flatMap(serialize);
    if (typeof node.component === 'symbol') return children;                       // a fragment is its children
    const props = {};
    for (const [k, v] of Object.entries(node.props || {})) {
      if (typeof v === 'function') { const key = `h${handlers.size + 1}`; handlers.set(key, v); props[k] = { $handler: key }; }
      else if (v !== undefined && typeof v !== 'symbol') props[k] = v;
    }
    return [{ component: String(node.component), props, children }];
  }
  return [];
}

function scheduleDraw() {
  if (drawing) return;
  drawing = setTimeout(() => { drawing = null; draw().catch(() => {}); }, 40);
}

async function draw() {
  if (!hooksFor('ui.render').length) return;
  handlers = new Map();
  const slots = [{ slot: 'band', e: { component: 'AbovePrompt', surface: 'desktop', requestId: 'band', viewport: { rows: 24, cols: 100 }, props: {} } },
                 ...[...panes.values()].map(p => ({ slot: `pane:${p.id}`, title: p.title, e: { component: 'Pane', surface: 'desktop', requestId: p.id, viewport: { rows: 24, cols: 100 }, props: {} } }))];
  for (const { slot, title, e } of slots) {
    let tree = null;
    try {
      const got = await dispatch('ui.render', e);
      const out = serialize(got && typeof got === 'object' && 'component' in got ? got : got && got.tree);
      tree = out.length ? out[0] : null;
    } catch (error) { continue; }
    const text = JSON.stringify([title, tree]);
    if (drawn.get(slot) === text) continue;
    drawn.set(slot, text);
    tell('tree', { slot, title: title || '', tree });
  }
}

// $.noun.method(args) is an event of that name: hooks may stand on it, and the last link asks the Python side.
function dollarFor(mod) {
  const call = (name, args) => dispatch(name, shaped(name, args), mod);
  const node = segments => new Proxy(function () {}, {
    get(_, key) {
      if (typeof key !== 'string') return undefined;
      return node([...segments, key]);
    },
    apply(_, __, args) {
      const name = segments.join('.');
      if (name === 'ui.resolve') return ELEMENTS;
      if (name === 'clock.after' || name === 'clock.every') {                      // a timer of the mod: dropped when the mods are loaded again
        const fn = args[1], once = name === 'clock.after';
        const id = (once ? setTimeout : setInterval)(() => { try { Promise.resolve(fn()).catch(() => {}); } catch (error) { /* a timer that throws is not the host's */ } }, Math.max(1, Number(args[0]) || 1));
        mod.timers.add(id);
        return { cancel: () => { clearTimeout(id); clearInterval(id); mod.timers.delete(id); } };
      }
      return call(name, args);
    },
  });
  return new Proxy({ plugin: Object.freeze({ name: mod.name, version: mod.version, dir: mod.dir, root: mod.dir }) }, {
    get(target, key) {
      if (key in target) return target[key];
      return typeof key === 'string' ? node([key]) : undefined;
    },
  });
}

function registrationApi(mod) {
  const registrations = [];
  const on = (pattern, second, third) => {
    const hasMatcher = third !== undefined;
    const matcher = hasMatcher ? second : undefined;
    const hook = hasMatcher ? third : second;
    if (typeof hook !== 'function') throw new Error('on(event, matcher?, hook): the hook is a function');
    const key = JSON.stringify([pattern, matcher, String(hook)], (_, v) => (v instanceof RegExp ? `re:${v}` : v));
    if (registrations.some(r => r.key === key)) throw new Error(`${pattern} is hooked twice the same way`);
    const registration = { mod, pattern, matcher, hook, key, catcher: null };
    registrations.push(registration);
    return { catch(handler) { registration.catcher = handler; return this; } };
  };
  return { on, registrations };
}

// ---- the chain ------------------------------------------------------------------------------------------------------------------------------

function hooksFor(name) {
  return mods.flatMap(mod => mod.registrations.filter(r => patternSelects(r.pattern, name)));
}

async function core(name, input, caller) {
  if (LOCAL[name]) return LOCAL[name](input);
  return ask('core', { event: name, input: plain(input), plugin: caller ? caller.name : '' });
}

function withTimeout(promise, what) {
  let timer;
  const limit = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`${what} took longer than ${HOOK_TIMEOUT_MS} ms`)), HOOK_TIMEOUT_MS); });
  return Promise.race([promise, limit]).finally(() => clearTimeout(timer));
}

async function dispatch(name, input, caller = null) {
  const hooks = hooksFor(name);
  const step = async (i, e) => {
    while (i < hooks.length && !matches(hooks[i].matcher, e)) i++;
    if (i >= hooks.length) return core(name, e, caller);
    const registration = hooks[i];
    const seen = { called: false, promise: undefined };
    const next = value => {
      seen.called = true;
      seen.promise = step(i + 1, value === undefined ? e : value);
      return seen.promise;
    };
    Object.defineProperties(next, { event: { value: name }, called: { get: () => seen.called } });
    try {
      const frozen = deepFreeze(structuredClone(e));
      const result = await withTimeout(Promise.resolve(registration.hook(dollarFor(registration.mod), frozen, next)), `${registration.mod.name}: ${name} hook`);
      if (result !== undefined) return result;
      return seen.called ? seen.promise : step(i + 1, e);          // a hook that returns nothing leaves the answer to what is beneath
    } catch (error) {
      log(registration.mod, name, `hook skipped: ${error && error.message ? error.message : error}`);
      if (registration.catcher) {
        let replay;
        const caught = value => { if (seen.called) return seen.promise; replay = replay || step(i + 1, value === undefined ? e : value); return replay; };
        Object.defineProperties(caught, { event: { value: name }, called: { get: () => seen.called }, error: { value: { message: String(error && error.message || error) } } });
        try {
          const answered = await withTimeout(Promise.resolve(registration.catcher(dollarFor(registration.mod), deepFreeze(structuredClone(e)), caught)), `${registration.mod.name}: ${name} catch`);
          if (answered !== undefined) return answered;
        } catch (second) {
          log(registration.mod, name, `its catch failed: ${second && second.message ? second.message : second}`);
        }
      }
      return seen.called ? seen.promise : step(i + 1, e);
    }
  };
  return step(0, input);
}

// ---- what the Python side asks ------------------------------------------------------------------------------------------------------------

const methods = {
  async load({ mods: specs = [] }) {
    mods.forEach(old => old.timers && old.timers.forEach(id => { clearTimeout(id); clearInterval(id); }));
    mods = [];
    const report = [];
    for (const spec of specs) {
      const mod = { ...spec, registrations: [], timers: new Set() };
      try {
        const context = vm.createContext(globalsFor(mod));
        const namespace = await loadModule(mod, context);
        if (typeof namespace.register !== 'function') throw new Error('the module does not export register(on, options)');
        const api = registrationApi(mod);
        mod.registrations = api.registrations;
        await namespace.register(api.on, deepFreeze(structuredClone(spec.options || {})));
        mods.push(mod);
        report.push({ id: spec.id, name: spec.name, loaded: true, hooks: api.registrations.map(r => ({ pattern: r.pattern, matcher: r.matcher === undefined ? null : JSON.parse(JSON.stringify(r.matcher, (_, v) => (v instanceof RegExp ? { $re: v.source, flags: v.flags } : v))) })) });
      } catch (error) {
        report.push({ id: spec.id, name: spec.name, loaded: false, error: String(error && error.message || error) });
        log(mod, 'load', `did not load: ${error && error.message ? error.message : error}`);
      }
    }
    scheduleDraw();
    return report;
  },
  async press({ key, value }) {
    const handler = handlers.get(key);
    if (!handler) throw new Error(`nothing here answers ${key}`);
    await handler(value);
    scheduleDraw();
    return true;
  },
  async draw() { drawn = new Map(); await draw(); return true; },
  async emit({ event, input }) { return plain(await dispatch(event, input === undefined ? {} : input)); },
  async ping() { return 'pong'; },
  async shutdown() { setTimeout(() => process.exit(0), 20); return true; },
};

async function onRequest(message) {
  try {
    const fn = methods[message.method];
    if (!fn) throw new Error(`no method ${message.method}`);
    const result = await fn(message.params || {});
    if (message.id !== undefined) send({ id: message.id, result: result === undefined ? null : result });
  } catch (error) {
    if (message.id !== undefined) send({ id: message.id, error: { message: String(error && error.message || error) } });
  }
}

readline.createInterface({ input: process.stdin }).on('line', line => {
  let message;
  try { message = JSON.parse(line); } catch (error) { return; }
  if (message.method) { onRequest(message); return; }
  const pending = waiting.get(message.id);
  if (!pending) return;
  waiting.delete(message.id);
  if (message.error) pending.reject(Object.assign(new Error(message.error.message || 'failed'), { code: message.error.code }));
  else pending.resolve(message.result);
}).on('close', () => process.exit(0));
