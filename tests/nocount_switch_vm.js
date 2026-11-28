'use strict';
// nocount_switch_vm.js <page.html> [<page.html> ...]
// Claude Code, Sun 2026-11-22 - the "don't count me" switch. Reads each page's OWN counter block (the inert Cloudflare tag
// and the switch script right after it, on one line), runs the switch text in a fake browser (Node's vm module: a fake
// document, location, history, localStorage and URLSearchParams) and checks what it does:
//   unflagged -> it adds ONE module script carrying the tag's own address and token attribute, nothing else, and leaves the address alone;
//   ?nocount=1 -> sets the flag, adds nothing, and takes ?nocount out of the address bar (other words and the #fragment stay), so a
//                 copied address cannot flag whoever opens it; a stored flag -> adds nothing; ?nocount=0 -> clears it and counts again;
//   storage refused -> counts, except on a ?nocount=1 load; no URLSearchParams -> counts; no tag in the page -> adds nothing;
//   history refused or missing -> the same decisions are made.
// Nothing here touches a network. Exit 0 = every page passed every scenario; 1 = something failed; 2 = a page has no block.
// The unit tests of the store and Stamp Stories repos run this file (tests/nocount_switch_vm.js is a byte copy).
const fs = require('fs');
const vm = require('vm');

const BLOCK = /<script type='text\/plain' src='([^'<>]+)' data-cf-beacon='([^'<>]+)'><\/script><script>([^<]*)<\/script>/;
const FLAG = 'stampede_nocount';

function makeEnv(opt, inert) {
  const store = new Map();
  if (opt.stored != null) store.set(FLAG, opt.stored);
  const appended = [];
  const asked = [];
  const replaced = [];
  const tagEl = opt.noTag ? null : { getAttribute: (n) => (n === 'src' ? inert.src : n === 'data-cf-beacon' ? inert.attr : null) };
  const document = {
    querySelector: (q) => { asked.push(q); return q === 'script[data-cf-beacon]' ? tagEl : null; },
    createElement: (n) => ({ localName: n, attrs: {}, setAttribute(k, v) { this.attrs[k] = String(v); } }),
    head: { appendChild: (el) => { appended.push(el); return el; } },
  };
  const win = {};
  const ls = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => { store.set(k, String(v)); }, removeItem: (k) => { store.delete(k); } };
  if (opt.throwsStorage) Object.defineProperty(win, 'localStorage', { get() { throw new Error('SecurityError'); } });
  else win.localStorage = ls;
  const history = opt.noHistory ? undefined : { replaceState: (a, b, c) => { replaced.push([a, b, c]); if (opt.throwsHistory) throw new Error('SecurityError'); } };
  const sandbox = { document, window: win, location: { search: opt.search || '', pathname: '/p.html', hash: opt.hash || '' }, URLSearchParams: opt.noParams ? undefined : URLSearchParams, history };
  return { sandbox, store, appended, asked, replaced };
}

// [name, options, expected number of scripts added, expected stored flag after (undefined = not checked), address bar:
//  null = replaceState must not be called, a string = it is called once with that address, undefined = not checked]
const SCENARIOS = [
  ['plain load, no flag', {}, 1, null, null],
  ['?nocount=1 sets the flag, adds nothing, cleans the address', { search: '?nocount=1' }, 0, '1', '/p.html'],
  ['stored flag, plain load, adds nothing, address untouched', { stored: '1' }, 0, '1', null],
  ['stored flag, ?nocount=0 clears it, counts, cleans the address', { stored: '1', search: '?nocount=0' }, 1, null, '/p.html'],
  ['?nocount=0 with no flag counts', { search: '?nocount=0' }, 1, null, '/p.html'],
  ['flag among other words: they stay in the address', { search: '?x=1&nocount=1&y=2' }, 0, '1', '/p.html?x=1&y=2'],
  ['the #fragment stays in the address', { search: '?nocount=1', hash: '#top' }, 0, '1', '/p.html#top'],
  ['other words only: no flag, counts, address untouched', { search: '?a=b' }, 1, null, null],
  ['?nocount=7 on an unflagged browser counts, cleans the address', { search: '?nocount=7' }, 1, null, '/p.html'],
  ['?nocount=7 on a flagged browser stays off', { stored: '1', search: '?nocount=7' }, 0, '1', '/p.html'],
  ['an other flag value (0) is no flag', { stored: '0' }, 1, '0', null],
  ['storage refused: plain load counts', { throwsStorage: true }, 1, undefined, null],
  ['storage refused: ?nocount=1 is not counted on this load', { throwsStorage: true, search: '?nocount=1' }, 0, undefined, '/p.html'],
  ['history refused: ?nocount=1 still flags and counts nothing', { throwsHistory: true, search: '?nocount=1' }, 0, '1', '/p.html'],
  ['history refused: ?nocount=0 still counts', { throwsHistory: true, stored: '1', search: '?nocount=0' }, 1, null, '/p.html'],
  ['no history object: ?nocount=1 still flags and counts nothing', { noHistory: true, search: '?nocount=1' }, 0, '1', undefined],
  ['no URLSearchParams: ?nocount=1 is ignored, counts', { noParams: true, search: '?nocount=1' }, 1, null, null],
  ['no URLSearchParams: a stored flag still holds', { noParams: true, stored: '1' }, 0, '1', null],
  ['no tag in the page: adds nothing, no error', { noTag: true }, 0, null, null],
];

function checkPage(file) {
  const text = fs.readFileSync(file, 'utf8');
  const m = BLOCK.exec(text);
  if (!m) return { file, status: 2, problems: ['no counter block (inert tag + switch script on one line) found'] };
  const inert = { src: m[1], attr: m[2] };
  const code = m[3];
  const problems = [];
  let n = 0;
  for (const [name, opt, wantAdded, wantFlag, wantUrl] of SCENARIOS) {
    n++;
    const env = makeEnv(opt, inert);
    try {
      vm.runInNewContext(code, env.sandbox, { timeout: 2000 });
    } catch (e) {
      problems.push(`${name}: the switch threw ${e && e.message}`);
      continue;
    }
    if (env.appended.length !== wantAdded) problems.push(`${name}: added ${env.appended.length} script(s), expected ${wantAdded}`);
    if (wantAdded === 1 && env.appended.length === 1) {
      const el = env.appended[0];
      if (el.localName !== 'script') problems.push(`${name}: added a ${el.localName}, expected a script`);
      if (el.type !== 'module') problems.push(`${name}: type is ${el.type}, expected module`);
      if (el.src !== inert.src) problems.push(`${name}: src is ${el.src}, expected the tag's own ${inert.src}`);
      if (el.attrs['data-cf-beacon'] !== inert.attr) problems.push(`${name}: data-cf-beacon is ${el.attrs['data-cf-beacon']}, expected the tag's own ${inert.attr}`);
      if (Object.keys(el.attrs).length !== 1) problems.push(`${name}: extra attributes ${Object.keys(el.attrs)}`);
    }
    if (wantFlag !== undefined && !opt.throwsStorage) {
      const got = env.store.has(FLAG) ? env.store.get(FLAG) : null;
      if (got !== wantFlag) problems.push(`${name}: flag is ${JSON.stringify(got)}, expected ${JSON.stringify(wantFlag)}`);
    }
    if (wantUrl === null && env.replaced.length) problems.push(`${name}: it rewrote the address bar (${JSON.stringify(env.replaced)}) but should not have`);
    if (typeof wantUrl === 'string') {
      if (env.replaced.length !== 1) problems.push(`${name}: replaceState called ${env.replaced.length} time(s), expected once with ${wantUrl}`);
      else if (env.replaced[0][2] !== wantUrl || env.replaced[0][0] !== null || env.replaced[0][1] !== '') problems.push(`${name}: replaceState got ${JSON.stringify(env.replaced[0])}, expected (null, '', ${JSON.stringify(wantUrl)})`);
    }
    if (!opt.noTag && !env.asked.includes('script[data-cf-beacon]') && wantAdded === 1) problems.push(`${name}: it never looked for the inert tag`);
  }
  return { file, status: problems.length ? 1 : 0, problems, scenarios: n };
}

const files = process.argv.slice(2);
if (!files.length) { console.error('usage: node nocount_switch_vm.js <page.html> [...]'); process.exit(2); }
let worst = 0;
for (const f of files) {
  const r = checkPage(f);
  worst = Math.max(worst, r.status);
  console.log(`${r.status === 0 ? 'PASS' : 'FAIL'} ${f}${r.scenarios ? ` (${r.scenarios} scenarios)` : ''}`);
  for (const p of r.problems) console.log('   - ' + p);
}
process.exit(worst);
