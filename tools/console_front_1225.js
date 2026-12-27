// 指揮艙前端測試（12/25 的六條）：由 test_console_front_1225.py 用 node 執行，stdin 給 {tree, script, only}。
// 假的 DOM 抄自 test_console_server.py 的 DOM_JS；帳號、關卡都是假的，不連伺服器。
const vm = require('vm'), fs = require('fs');
const IN = JSON.parse(fs.readFileSync(0, 'utf8'));
const VOID = new Set('input img br meta link hr circle path use line rect polyline'.split(' '));
class El {
  constructor(tag, attrs, parent) {
    this.tagName = tag.toUpperCase(); this.attrs = attrs; this.parent = parent; this.children = []; this.dataset = {}; this.L = {};
    this.style = new Proxy({setProperty() {}}, {get: (o, k) => o[k] ?? ''});
    this.hidden = 'hidden' in attrs; this.disabled = 'disabled' in attrs; this.checked = 'checked' in attrs; this.id = attrs.id || '';
    this._html = ''; this._text = ''; this._value = attrs.value ?? ''; this.clientWidth = this.clientHeight = 300; this.width = 552; this.height = 1200;
    for (const k in attrs) if (k.startsWith('data-')) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = attrs[k];
    const cls = new Set((attrs.class || '').split(/\s+/).filter(Boolean)); this.cls = cls;
    this.classList = {add: (...c) => c.forEach(x => cls.add(x)), remove: (...c) => c.forEach(x => cls.delete(x)), contains: c => cls.has(c),
      toggle: (c, on) => { on = on === undefined ? !cls.has(c) : !!on; on ? cls.add(c) : cls.delete(c); return on; }};
  }
  get className() { return [...this.cls].join(' '); } set className(v) { this.cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach(x => this.cls.add(x)); }
  get innerHTML() { return this._html; }
  set innerHTML(h) {
    this._html = String(h); this._text = this._html.replace(/<[^>]*>/g, ''); this.children = [];
    let at = this;
    for (const m of this._html.matchAll(/<(\/?)([a-zA-Z][\w-]*)((?:"[^"]*"|[^">])*?)(\/?)>([^<]*)/g)) {
      const tag = m[2].toLowerCase();
      if (m[1]) { let e = at; while (e !== this && e.tagName !== tag.toUpperCase()) e = e.parent; if (e !== this) at = e.parent; continue; }
      const attrs = {}; for (const x of m[3].matchAll(/([\w-]+)(?:="([^"]*)")?/g)) attrs[x[1]] = x[2] ?? '';
      const e = new El(tag, attrs, at); e._text = m[5]; at.children.push(e); if (!m[4] && !VOID.has(tag)) at = e;
    }
    if (this.tagName === 'SELECT') this._value = this.options.length ? this.options[0]._value : '';
  }
  get textContent() { return this._text; } set textContent(t) { this._text = this._html = String(t); this.children = []; }
  get options() { return this.querySelectorAll('option'); }
  get value() { return this._value; }
  set value(v) { v = String(v); this._value = this.tagName !== 'SELECT' || this.options.some(o => o._value === v) ? v : ''; }
  get parentElement() { return this.parent || null; }
  appendChild(c) { c.remove(); c.parent = this; this.children.push(c); return c; } append(...c) { c.forEach(x => typeof x === 'object' && this.appendChild(x)); } remove() { if (this.parent) { this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; } } insertBefore(c) { return this.appendChild(c); }
  prepend(...c) { this.append(...c); } before() {} after() {} replaceWith() {} insertAdjacentHTML() {}
  replaceChildren(...c) { this.children = []; this.append(...c); }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k] ?? null; } removeAttribute(k) { delete this.attrs[k]; } hasAttribute(k) { return k in this.attrs; }
  addEventListener(t, f) { (this.L[t] = this.L[t] || []).push(f); } removeEventListener() {}
  fire(t, x) { const e = {target: this, type: t, ...x, stopPropagation() {}, preventDefault() {}}; if (typeof this['on' + t] === 'function') this['on' + t](e); (this.L[t] || []).forEach(f => f(e)); }
  click() { if (!this.disabled) this.fire('click'); }
  setPointerCapture() {} focus() {} blur() { if (doc.activeElement === this) doc.activeElement = null; } close() { this.open = false; } showModal() { this.open = true; } contains() { return false; } scrollIntoView() {}
  getBoundingClientRect() { return {left: 0, top: 0, right: 300, bottom: 300, width: 300, height: 300}; }
  getContext() { return new Proxy({}, {get: (o, k) => k in o ? o[k] : k === 'measureText' ? () => ({width: 10}) : () => ({addColorStop() {}}), set: (o, k, v) => { o[k] = v; return true; }}); }
  walk() { return this.children.flatMap(c => [c, ...c.walk()]); }
  one(sel) {            // 一段沒有空格的選擇器
    for (const m of sel.matchAll(/:not\(([^)]*)\)|:checked|:disabled|\[([\w-]+)(?:="([^"]*)")?\]|#([\w-]+)|\.([\w-]+)|^([\w-]+)|:[\w-]+(?:\([^)]*\))?/g)) {
      const [a, not, at, av, id, c, tag] = m;
      if (not !== undefined) { if (this.one(not)) return false; } else if (a === ':checked') { if (!this.checked) return false; } else if (a === ':disabled') { if (!this.disabled) return false; }
      else if (at) { if (!(at in this.attrs) || (av !== undefined && this.attrs[at] !== av)) return false; } else if (id) { if (this.id !== id) return false; }
      else if (c) { if (!this.cls.has(c)) return false; } else if (tag) { if (this.tagName !== tag.toUpperCase()) return false; }
    }
    return true;
  }
  matches(sel) {
    return sel.split(',').some(s => { const p = s.trim().split(/\s*>\s*|\s+/); if (!this.one(p.pop())) return false; let e = this.parent; while (p.length && e) { if (e.one(p[p.length - 1])) p.pop(); e = e.parent; } return !p.length; });
  }
  closest(sel) { let e = this; while (e && !e.matches(sel)) e = e.parent; return e || null; }
  querySelectorAll(sel) { return this.walk().filter(e => e.matches(sel)); } querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const build = (n, p) => { const e = new El(n[0], n[1], p); e.children = n[2].map(c => build(c, e)); if (e.tagName === 'SELECT' && e.children.length) e._value = e.children[0]._value; return e; };
const root = build(IN.tree, null), find = id => root.walk().find(e => e.id === id) || null;
const D = root.matches('html') ? root : root.querySelector('html'), doc = new El('#document', {}, null);
Object.assign(doc, {documentElement: D, body: root.querySelector('body'), activeElement: null, createElement: t => new El(t, {}, null), createElementNS: (n, t) => new El(t, {}, null),
  getElementById: find, querySelector: s => root.querySelector(s), querySelectorAll: s => root.querySelectorAll(s), visibilityState: 'visible'});

const A = ['1 測試甲/T01 (100000001)', '1 測試甲/T02 (100000002)', '2 測試乙/T03 (100000003)', '2 測試乙/T04 (100000004)'], nm = p => p.split('/')[1].split(' ')[0];
const ALL = ['iphone8', 'iphonexs', 'main16pm', 'ipad'], clone = o => JSON.parse(JSON.stringify(o));
let skip = [];                       // 伺服器端存的「不刷」名單
const battle = {coop: {}, keep_phone_save: [], event: {running: false, stopping: false, stages: [], max: 50}, boards: {iphone8: 111}, in_use: {}, usb: {}, link: {},
  accounts: A.map((p, i) => ({path: p, name: nm(p), rank: 90 - i, busy: ''}))};
const bond = {running: false, paused: false, mode: 'auto', ss_mode: 'stage1', today: '2026-01-01', done: 0, failed: 0, training: {accounts: [], devices: {}}, hero: {accounts: []}, last: {}, attention: [],
  devices: ALL.map(n => ({name: n, label: n, control: 'Mac', connected: true})), in_use: {}, acc_in_use: {}, acc_by_device: {}, smalls: A.map((p, i) => ({path: p, name: nm(p), tier: 'A', rank: 90 - i, orbs: null}))};
const bondNow = () => ({...clone(bond), pool: A.map(p => ({path: p, name: nm(p), eligible: true, picked: !skip.includes(p), why: ''})), accounts: A.filter(p => !skip.includes(p)).map(p => ({path: p, name: nm(p), status: 'todo'}))});
const stage = {id: 'event:demo', name: '測試關', notes: '', group: 'event', src_group: '活動冒險', scenario: 'farm', engine: 'event', ended: false, devices: ALL, caps: {keys: []}, guide: null,
  unified: {aim: 'route', items: {chest: true, hp10: false}, route: {focus: 'balance', kinds: ['', '', '', ''], skills: [[], [], [], []]}}};
const GET = {'/api/stages': () => [stage], '/api/config': () => ({stage: 'x', paused: false}), '/api/telemetry': () => ({storage: {board_mtime: 222}, lines: []}), '/api/physics': () => ({screen: [552, 1200], bounds: [0, 1, 0, 1], ball_r: 28}),
  '/api/battle/state': () => clone(battle), '/api/bond/state': bondNow, '/api/live/status': () => ({available: false}), '/api/analyze': () => ({holes: [], blocks: []}), '/api/phones': () => ({phones: {}}), '/api/stats': () => ({}), '/api/assist/running': () => ({running: false}), '/api/assist/state': () => ({status: 'IDLE'})};
const LS = {}, CALLS = [], timers = [], net = {down: false, hold: null};
const json = o => ({ok: true, status: 200, headers: {get: () => null}, json: async () => clone(o), blob: async () => ({})});
const fetch = async (url, o) => {
  const u = url.split('?')[0], body = o && o.method === 'POST' ? JSON.parse(o.body || '{}') : null; CALLS.push([url, body]);
  if (net.down) throw new TypeError('Failed to fetch');
  const r = net.hold && await net.hold(u, body); if (r) return json(r);
  if (body) return json({ok: true, unified: clone(stage.unified)});
  if (GET[u]) return json(GET[u]());
  throw new TypeError('測試沒有這個網址 ' + u);
};
class Opt extends El { constructor(t, v) { super('option', {value: v === undefined ? t : v}, null); this.textContent = t; } }
class Img extends El { constructor() { super('img', {}, null); this.complete = true; this.naturalWidth = 552; this.naturalHeight = 1200; } }
let clock = 1e12;
class FakeDate extends Date { constructor(...a) { super(...(a.length ? a : [clock])); } static now() { return clock; } }
const ctx = {document: doc, console, fetch, Date: FakeDate, localStorage: {getItem: k => k in LS ? LS[k] : null, setItem: (k, v) => { LS[k] = String(v); }, removeItem: k => { delete LS[k]; }},
  setTimeout: (f, ms) => timers.push([f, ms]), clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame: () => 0, cancelAnimationFrame() {}, Image: Img, Option: Opt, devicePixelRatio: 1, innerWidth: 1280, innerHeight: 900,
  getComputedStyle: () => new Proxy({}, {get: (o, k) => k === 'getPropertyValue' ? () => '' : ''}), matchMedia: () => ({matches: false, addEventListener() {}}), URL: {createObjectURL: () => '', revokeObjectURL() {}}, AbortSignal: {timeout: () => null},
  ResizeObserver: class { observe() {} }, createImageBitmap: async () => ({}), addEventListener() {}, location: {reload() {}}, confirm: () => true, alert() {}, navigator: {}, performance: {now: () => 0}};
ctx.window = ctx; vm.createContext(ctx);
const errs = []; process.on('unhandledRejection', e => errs.push(String(e && e.stack || e)));
const run = code => vm.runInContext(code, ctx), tickQ = async () => { for (let i = 0; i < 40; i++) await new Promise(r => setImmediate(r)); };
const $ = find, q = s => root.querySelector(s), txt = id => ($(id) || {textContent: ''}).textContent;
const bad = [], check = (n, ok, x) => { if (!ok) bad.push(n + (x === undefined ? '' : '：' + JSON.stringify(x))); };
const poll3 = async () => { await run('poll()'); await run('batPoll()'); await run('bdPoll()'); await tickQ(); };
const tile = p => $('bdAccounts').querySelectorAll('.bd-acc[data-p]').find(t => t.dataset.p === p), offs = () => A.filter(p => tile(p).classList.contains('skip')).map(nm);
const tap = p => { const e = {clientX: 5, clientY: 5, button: 0, pointerId: 1, target: tile(p)}; $('bdAccounts').fire('pointerdown', e); $('bdAccounts').fire('pointerup', e); };
const gate = () => { let go; const p = new Promise(r => { go = r; }); return {p, go}; };
const T = {
  async stop() {
    battle.event = {...battle.event, running: true, status: {stage: 'demo', device: 'iphone8', state: 'COMBAT', shots: 1, slot: 1, deg: 45, labels: 1, t: 1}}; bond.running = true; bond.training.running = true; await poll3();
    check('先確認執行中', txt('pill') === '執行中' && txt('bdPill') === '執行中', [txt('pill'), txt('bdPill')]);
    net.down = true;
    const said = (n, id) => { const t = txt(id); check(n + '要寫沒有送出', t.includes('停止沒有送出') && !t.includes('停止中'), t); };
    run('toggleRun()'); await tickQ(); said('頂部停止', 'toast'); check('頂部停止可再按', !$('runBtn').disabled);
    run('bdStop()'); await tickQ(); said('羈絆停止', 'bdMsg'); check('羈絆停止可再按', !$('bdStop').disabled && txt('bdStop') === '停止', txt('bdStop'));
    timers.length = 0; run('trStop()'); await tickQ(); timers.splice(0).forEach(([f]) => f()); await tickQ(); said('訓練停止', 'trMsg');
    run('togglePause()'); await tickQ(); check('暫停要說不確定有沒有送出（再按一次可能變成繼續）', txt('toast').includes('不確定有沒有送出'), txt('toast'));
    check('沒有漏接的錯誤', !errs.length, errs);
  },
  async offline() {
    const off = () => [!!$('netAlert') && $('netAlert').classList.contains('show'), root.querySelector('body').classList.contains('net-off')];
    await poll3(); clock += 60000; await poll3(); check('連得上、隔很久才輪詢：不提示', !off()[0], off());
    net.down = true; clock += 1000; await poll3(); check('剛斷線先不提示', !off()[0], off());
    for (let i = 0; i < 7; i++) { clock += 1000; await poll3(); }
    check('連續失敗要提示', off()[0] && off()[1] && txt('netText') === '連不上指揮艙，畫面是 8 秒前的', [off(), txt('netText')]);
    net.down = false; await run('poll()'); check('恢復就清掉', !off()[0] && !off()[1], off());
    // 沒有丟例外、只是一直等不到回應，也要提示
    net.hold = () => new Promise(() => {}); run('poll()'); await tickQ(); clock += 7000; run("typeof paintNet === 'function' && paintNet()"); check('一直沒回應也要提示', off()[0], off());
  },
  async semi() {
    battle.event = {...battle.event, running: true, status: {stage: 'demo', device: 'iphone8', state: 'AWAIT', shots: 1, slot: 1, labels: 1, t: 1, semi: {turn: 1001, cands: [{id: 'a', deg: 45, label: '甲'}]}}}; await run('batPoll()');
    net.down = true; run("semiSend('fire')"); await tickQ(); check('失敗後要能再按', !$('semiFire').disabled); check('要說連不上', txt('toast').includes('連不上指揮艙'), txt('toast'));
    net.down = false; const g = gate(); net.hold = u => u === '/api/semi/decide' ? g.p.then(() => ({ok: true})) : null; run("semiSend('fire')"); await tickQ(); check('送出中要鎖住', $('semiFire').disabled); g.go(); await tickQ();
    const sent = CALLS.filter(c => c[0] === '/api/semi/decide').map(c => c[1].turn); check('重送帶同一個回合編號', JSON.stringify(sent) === '[1001,1001]', sent); check('送完解鎖', !$('semiFire').disabled);
  },
  async skip() {
    run("setPage('daily')"); await run('bdPoll()'); check('一開始都在刷', offs().length === 0, offs());
    const g = [], old = bondNow(); net.hold = async (u, b) => { if (u === '/api/bond/opts') { const w = gate(); g.push(w); await w.p; if (w.no) return {ok: false, msg: '測試：不能改'}; skip = b.skip; return {ok: true}; } return null; };
    const late = gate(), h0 = net.hold; net.hold = async (u, b) => u === '/api/bond/state' ? late.p.then(() => old) : h0(u, b); run('bdPoll()'); await tickQ(); net.hold = h0;      // 點之前就送出的輪詢
    tap(A[0]); await tickQ(); check('點了立刻變', offs().join() === 'T01', offs());
    tap(A[1]); await tickQ(); check('第二個也立刻變、第一個還在', offs().join() === 'T01,T02', offs()); check('依序送：前一份沒回應前不送第二份', g.length === 1, g.length);
    await run('bdPoll()'); check('途中的輪詢不會變回去', offs().join() === 'T01,T02', offs());
    g[0].go(); await tickQ(); if (g[1]) g[1].go(); await tickQ(); check('最後兩個都存到', skip.map(nm).join() === 'T01,T02', skip); late.go(); await tickQ(); check('舊的輪詢晚回來不變回去', offs().join() === 'T01,T02', offs());
    skip = [A[2]]; await run('bdPoll()'); check('存完就照伺服器的', offs().join() === 'T03', offs());
    tap(A[2]); await tickQ(); check('加回來的立刻變待刷', offs().length === 0 && tile(A[2]).classList.contains('todo'), offs()); const w = g[g.length - 1]; w.no = true; w.go(); await tickQ();
    check('被拒絕要還原並說原因', offs().join() === 'T03' && txt('taskMsg') === '測試：不能改', [offs(), txt('taskMsg')]);
    net.down = true; tap(A[3]); await tickQ(); check('連不上要還原並說原因', offs().join() === 'T03' && txt('taskMsg').includes('連不上'), [offs(), txt('taskMsg')]); check('沒有漏接的錯誤', !errs.length, errs);
  },
  async device() {
    const acc = d => q('#bdDev-' + d + ' .acc').textContent, k = '訓練冒險', look = () => ALL.map(acc).join();
    bond.devices.forEach(d => { if (d.name.startsWith('iphone')) d.account = A[3]; });      // 上次刷羈絆的帳號
    bond.in_use = {iphone8: k, iphonexs: k, ipad: k}; bond.acc_in_use = {[A[0]]: k, [A[1]]: k}; bond.acc_by_device = {iphone8: A[0], iphonexs: A[1]};
    await run('bdPoll()'); check('各顯示自己的帳號、iPad 留空', look() === 'T01,T02,,', look());
    delete bond.acc_by_device.iphonexs; await run('bdPoll()'); check('沒有紀錄就留空', look() === 'T01,,,', look());
    delete bond.acc_by_device; await run('bdPoll()'); check('舊後端分不出來就留空', look() === ',,,', look());
    bond.in_use = {iphone8: k, ipad: k}; bond.acc_in_use = {[A[0]]: k}; await run('bdPoll()'); check('舊後端只有一台對得上才顯示', look() === 'T01,T04,,', look());
  },
  async picker() {
    const s = $('batAcc'), o = p => s.options.find(x => x._value === p); battle.accounts[2].busy = '刷羈絆'; await run('batPoll()'); s.value = A[1]; s.fire('change');
    battle.accounts[2].busy = ''; battle.accounts[3].busy = '訓練冒險'; battle.accounts[0].rank = 123; doc.activeElement = s; await run('batPoll()'); check('正在選時先不重建', !o(A[3]).disabled);
    s.fire('change'); await run('batPoll()'); check('忙碌跟著變', !o(A[2]).disabled && o(A[3]).disabled && o(A[3]).textContent.includes('訓練冒險中'), s.options.map(x => x.textContent));
    check('階級最高跟著變', s.options[0].textContent.includes('123'), s.options[0].textContent); check('已選的帳號不變', s.value === A[1], s.value);
    battle.accounts[1].busy = '刷羈絆'; await run('batPoll()'); check('已選的變忙也不換', s.value === A[1] && o(A[1]).disabled, s.value);
  },
  async rebuild() {
    let writes = 0; const box = $('smAccs'), d = Object.getOwnPropertyDescriptor(El.prototype, 'innerHTML');
    const first = () => [$('evTogs').children[0], $('routeKinds').children[0], $('skillSlots').children[0]], same = (a, b) => a.map((x, i) => x === b[i]).join();
    await poll3(); Object.defineProperty(box, 'innerHTML', {get() { return d.get.call(this); }, set(v) { writes++; d.set.call(this, v); }}); const a = first(); await poll3(); await poll3();
    check('沒變：開關、球號、能力是同一個按鈕', same(a, first()) === 'true,true,true', same(a, first())); check('沒變：小帳膠囊不重寫', writes === 0, writes);
    bond.smalls[0].rank = 99; await run('bdPoll()'); check('階級變了膠囊要重寫', writes === 1 && box.innerHTML.includes('Lv 99'), writes);
    const m = run('selMeta()'), last = () => CALLS.filter(c => c[0] === '/api/stage_aim').pop()[1]; stage.unified.items = m.unified.items = {chest: false, hp10: true}; stage.unified.route = m.unified.route = {focus: 'balance', kinds: ['pierce', '', '', ''], skills: [['zz'], [], [], []]};
    await run('batPoll()'); check('內容變了要重建', same(a, first()) === 'false,false,false', same(a, first()));
    $('evTogs').children[0].click(); await tickQ(); check('新按鈕送新值：道具', JSON.stringify(last().items) === '{"chest":true,"hp10":true}', last());
    $('routeKinds').children[1].click(); await tickQ(); check('新按鈕送新值：球號', JSON.stringify(last().route.kinds) === '["pierce","pierce","",""]', last());
    $('skillSlots').children[0].children[1].children[0].click(); await tickQ(); check('新按鈕送新值：能力', last().route.skills[0][0] === 'zz' && last().route.skills[0].length === 2, last());
    run('cfg.allow_stamina_cans = false'); await run('batPoll()'); check('體力罐關掉要重畫', !$('evTogs').children[2].classList.contains('on'));
    battle.event = {...battle.event, running: true, status: {stage: 'demo', device: 'iphone8', state: 'COMBAT', shots: 1, slot: 1, deg: 4, t: 1}}; await run('batPoll()'); check('開始跑要鎖住', $('evTogs').children[0].disabled && $('routeKinds').children[0].disabled && $('skillSlots').children[0].children[1].children[0].disabled);
  },
  async pause() {
    const t = 1e9, hm = new Date(t * 1000).toTimeString().slice(0, 5); bond.running = true; await run('bdPoll()'); const line = () => txt('bdPill') + '|' + (txt('bdCountMini').includes('自動停止') ? txt('bdCountMini') : ''); check('沒暫停', line() === '執行中|', line());
    bond.paused = true; bond.pause_until = t; await run('bdPoll()'); check('暫停時寫幾點自動停止', txt('bdPill') === '暫停中' && txt('bdCountMini').includes(`${hm} 自動停止`) && $('bdCountMini').innerHTML.includes('關掉小帳'), [line(), hm]);
    bond.pause_until = null; await run('bdPoll()'); check('沒有時間（舊腳本）照舊', line() === '暫停中|', line());
    bond.running = false; bond.pause_until = t; await run('bdPoll()'); check('停了就是待機', line() === '待機|', line());
    const said = async (running, r) => { net.hold = u => u.startsWith('/api/assist/s') ? r : null; run(`coRunning = ${running}`); await run('coRunToggle()'); return txt('toast'); };
    check('代打還在收尾要說清楚', (await said(true, {ok: true, forced: true})).includes('正在收尾'), txt('toast')); check('代打收完', (await said(true, {ok: true, forced: false})).includes('手機已釋放'), txt('toast'));
    check('收尾中按開始要說原因', (await said(false, {ok: false, msg: '還在收尾'})) === '還在收尾', txt('toast'));
  },
  async board() {
    const src = () => String(run('img').src || '').split('?')[0]; run("setTab('run')"); await poll3(); check('戰鬥頁是活動畫面', src() === '/api/event/board.png', src());
    run("setTab('assist')"); await run('batPoll()'); await run('poll()'); await tickQ(); check('只算路線要換成決策圖', src() === '/api/board.png', src());
    check('偵測也是同一張', CALLS.some(c => c[0] === '/api/analyze?src=board'), CALLS.map(c => c[0]).slice(-5)); await run('batPoll()'); check('再輪詢也不換回去', src() === '/api/board.png', src());
    run("setTab('run')"); await run('batPoll()'); await run('poll()'); check('切回戰鬥頁換回來', src() === '/api/event/board.png', src());
  },
};
(async () => {
  Object.assign(LS, {ms_page: 'battle', ms_scen: 'farm', ms_bat_dev: 'iphone8', ms_stage_farm: 'event:demo', ms_bd_board: 'bond', ms_bat_acc: 'best'});
  run(IN.script); await tickQ(); CALLS.length = 0; timers.length = 0;
  check('頁面載得起來', run('batStage') === 'event:demo' && run('batDev') === 'iphone8' && !!$('batAcc').options.length, run('[batStage, batDev]')); check('載入沒有錯誤', !errs.length, errs);
  await T[IN.only]();
  process.stdout.write(JSON.stringify(bad)); process.exit(0);
})().catch(e => { console.error(e); process.exit(2); });
