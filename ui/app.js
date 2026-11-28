'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const J = (m, o) => ({ method: m, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(o) });
const enc = encodeURIComponent;
const store = {
  get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } },
};
const CIRC = '①②③④⑤⑥⑦⑧⑨';
const PHONE = matchMedia('(max-width: 767px)');           // bottom tab bar, sheets
const WIDE = matchMedia('(min-width: 1100px)');           // exam list beside the work (else a drawer)
const onMq = (mq, f) => (mq.addEventListener ? mq.addEventListener('change', f) : mq.addListener(f));
const sv = (w, d, extra = '') => `<svg width="${w}" height="${w}" viewBox="0 0 16 16" aria-hidden="true" ${extra}>${d}</svg>`;
const st = 'fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"';
const IC = {
  plus: sv(14, `<path d="M8 3v10M3 8h10" ${st}/>`),
  more: sv(16, '<circle cx="3.5" cy="8" r="1.2" fill="currentColor"/><circle cx="8" cy="8" r="1.2" fill="currentColor"/><circle cx="12.5" cy="8" r="1.2" fill="currentColor"/>'),
  check: sv(14, `<path d="m3.5 8.5 3 3 6-7" ${st}/>`),
  x: sv(14, `<path d="m4 4 8 8M12 4l-8 8" ${st}/>`),
  warn: sv(16, `<path d="M8 2.5 14 13H2z" ${st}/><path d="M8 6.5v3" ${st}/><circle cx="8" cy="11.25" r=".8" fill="currentColor"/>`),
  info: sv(16, `<circle cx="8" cy="8" r="5.75" ${st}/><path d="M8 7.25v3.5" ${st}/><circle cx="8" cy="5.1" r=".8" fill="currentColor"/>`),
  upload: sv(28, '<path d="M8 10.5V3M5 5.75 8 2.75l3 3M3 9.5v2.75c0 .7.55 1.25 1.25 1.25h7.5c.7 0 1.25-.55 1.25-1.25V9.5" fill="none" stroke="currentColor" stroke-width="1" stroke-linecap="round" stroke-linejoin="round"/>'),
  down: sv(14, `<path d="M8 2.75v7.5M5 7.5l3 3 3-3M3 13.25h10" ${st}/>`),
};

/* ================================================================ data access
   Hosted preview: window.EK_DEMO carries a snapshot of a real work folder (made by `ek uidemo`).
   Reads come from the snapshot, text edits stay in the page, processing runs only in `ek ui`. */
/* window.EK_API: address of an examkit server when this page is served elsewhere (e.g. GitHub Pages);
   then the page talks to that server and signs in with a token (works where third-party cookies are blocked) */
const API = (window.EK_API || '').replace(/\/$/, '');
const DEMO = API ? null : window.EK_DEMO || null;
const tok = { get: () => { try { return localStorage.getItem('ek.tok') || ''; } catch (e) { return ''; } },
  set: (v) => { try { v ? localStorage.setItem('ek.tok', v) : localStorage.removeItem('ek.tok'); } catch (e) { /* */ } } };
const authH = (h = {}) => (tok.get() ? { ...h, Authorization: 'Bearer ' + tok.get() } : h);
const tq = () => (tok.get() ? '&tok=' + encodeURIComponent(tok.get()) : '');
class Local extends Error {}
const LOCAL_ONLY = '미리보기 전용 · ek ui에서 실행';
async function api(path, opt = {}) {
  if (DEMO) return demoApi(path, opt);
  const r = await fetch(API + '/api/' + path, { ...opt, headers: authH(opt.headers || {}) });
  const ct = r.headers.get('content-type') || '';
  const body = ct.includes('json') ? await r.json() : await r.text();
  if (r.status === 401 && body && body.login) { showLogin(); throw new Local('로그인 필요'); }
  if (!r.ok) throw new Error((body && body.error) || r.statusText);
  return body;
}
const demoMem = {};
async function demoGet(p) {
  if (demoMem[p]) return JSON.parse(JSON.stringify(demoMem[p]));
  const f = DEMO.map[p]; if (!f) throw new Error('미리보기에 없음');
  return (await fetch(DEMO.base + f)).json();
}
async function demoApi(path, opt) {
  const m = (opt.method || 'GET').toUpperCase(); const [p0, qs] = path.split('?'); const p = decodeURIComponent(p0);
  const q = new URLSearchParams(qs || '');
  if (p === 'jobs') return [];
  const ms = p.match(/^exams\/([^/]+)\/(search|replace)$/);
  if (ms) {
    const info = await demoGet(`exams/${ms[1]}`); const out = []; let count = 0;
    const needle = m === 'GET' ? q.get('q') : JSON.parse(opt.body).q; const rep = m === 'GET' ? null : JSON.parse(opt.body).r || '';
    for (const n of [...new Set([...info.pages, ...info.pyfiles])].sort((a, b) => a - b)) {
      const tp = `exams/${ms[1]}/text/${n}`; let t; try { t = await demoGet(tp); } catch (e) { continue; }
      const L = t.text.split('\n');
      L.forEach((l, i) => {
        if (l.startsWith('#') || !needle) return;
        let k = l.indexOf(needle);
        while (k >= 0) { out.push({ n, line: i, col: k, text: l.slice(0, 300) }); count++; k = l.indexOf(needle, k + needle.length); }
        if (rep !== null) L[i] = l.split(needle).join(rep);
      });
      if (rep !== null) demoMem[tp] = { n, text: L.join('\n'), blocks: parseBlocks(L.join('\n')) };
    }
    return m === 'GET' ? out : { count };
  }
  if (m === 'GET') return demoGet(p.endsWith('/guides') ? p + '/' + q.get('n') : p);
  const body = opt.body ? JSON.parse(opt.body) : {};
  const mt = p.match(/^exams\/([^/]+)\/(text|page)\/(\d+)$/);
  if (m === 'PUT' && mt) {
    const r = { n: +mt[3], text: body.text, blocks: mt[2] === 'text' ? parseBlocks(body.text) : [] };
    demoMem[p] = r;
    if (mt[2] === 'text') demoMem[`exams/${mt[1]}/blocks`] = { ...(await demoGet(`exams/${mt[1]}/blocks`)), [mt[3]]: r.blocks };
    return r;
  }
  const mr = p.match(/^exams\/([^/]+)\/review$/);
  if (mr) {
    const tp = `exams/${mr[1]}/text/${body.n}`; const cur = await demoGet(tp);
    const text = cur.text.split('\n').map((l) => (l.startsWith('#' + body.block + ' ') ? l.replace(/\s+ocr=1\b/, '') : l)).join('\n');
    return demoApi(tp, J('PUT', { text }));
  }
  throw new Local(LOCAL_ONLY);
}
function parseBlocks(src) {
  const blocks = []; let cur = null;
  src.split('\n').forEach((line, i) => {
    if (line.startsWith('#')) {
      const p = line.slice(1).split(/\s+/); const box = p.slice(1, 5).map(Number);
      if (box.length < 4 || box.some(isNaN)) return;
      const opts = Object.fromEntries(p.slice(5).filter((x) => x.includes('=')).map((x) => [x.split('=')[0], x.slice(x.indexOf('=') + 1)]));
      cur = { name: p[0], box, opts, line: i, n: 0, ocr: opts.ocr === '1', todo: 0 }; blocks.push(cur);
    } else if (cur && line.trim() && !line.startsWith('%')) {
      cur.n++; cur.todo += line.includes('«row') + line.includes('«OCR') + line.includes('[?점]');
    }
  });
  return blocks;
}

/* ================================================================ state */
const S = { exams: [], cur: null, info: null, cfg: null, tab: 'src', page: 1, view: 'scan', zoom: 'fit', file: 'text', blocks: [], allBlocks: {},
  geom: null, dirty: false, sel: null, job: null, jobLog: '', bust: Date.now(), profiles: [], tool: 'view', pyText: '', sources: [], outSel: 0,
  srcView: 'scan', swipe: 50, filter: '', edMode: 'view', waiters: {}, chain: null };
const STEPS = [
  { step: 'warp', label: '펴기', done: (i) => i.pages.length > 0 },
  { step: 'dewarp', label: '물결 보정', done: (i) => i.dewarped },
  { step: 'layout', label: '레이아웃 찾기', done: (i) => i.pyfiles.length > 0 },
  { step: 'ocr', label: '글자 인식', done: (i) => i.pyfiles.length > 0 && !i.todo.rows },
  { step: 'tidy', label: '정리·정렬', done: () => false },
  { step: 'quick', label: '미리보기', done: (i) => i.rendered.length > 0 },
  { step: 'build', label: 'PDF 만들기', done: (i) => !!i.pdf && i.qa.startsWith('QA PASS') },
];
const EXTRA = [{ step: 'qa', label: 'QA 다시 실행' }, { step: 'check', label: '줄별 대조 시트' }, { step: 'fontfit', label: '글꼴 맞추기' }];
const LABEL = { auto: '자동 처리', rewarp: '다시 펴기', qa: 'QA', check: '대조 시트', fontfit: '글꼴 맞추기', grid: '좌표 격자' };
const stepLabel = (s) => (STEPS.find((x) => x.step === s) || {}).label || LABEL[s] || s;
const ex = (rest = '') => `exams/${enc(S.cur)}${rest}`;
const allPages = () => (S.info ? [...new Set([...S.info.pages, ...S.info.pyfiles])].sort((a, b) => a - b) : []);
const ar = () => (S.geom ? `${S.geom.PW}/${S.geom.SH}` : '.707');
const running = () => !!(S.job && S.job.running);

function img(kind, n, w) {
  if (DEMO) {
    const k = DEMO.clean === false && kind === 'scanraw' ? 'scanc' : kind === 'scanraw' ? 'scanc' : kind;
    const t = w <= 400 ? 's' : 'l';
    return DEMO.base + (DEMO.map[`img/${S.cur}/${k}/${n}/${t}`] || DEMO.map[`img/${S.cur}/${k}/${n}/${t === 's' ? 'l' : 's'}`] || '');
  }
  return `${API}/api/exams/${enc(S.cur)}/img?kind=${enc(kind)}&n=${n}&w=${w}&t=${S.bust}${tq()}`;
}
const scanKind = () => ($('#cleanScan').checked ? 'scanc' : 'scanraw');
const fileUrl = (p, dl) => `${API}/api/exams/${enc(S.cur)}/file?path=${enc(p)}${dl ? '&dl=1' : ''}&t=${S.bust}${tq()}`;
const zipUrl = () => `${API}/api/${ex('/zip')}?t=${S.bust}${tq()}`;

/* ================================================================ formats (profiles) by what a teacher sees on the paper */
function fmtInfo(name) {
  if (name === 'auto') return { t: '자동 감지', g: 0, m: '' };
  const p = S.profiles.find((x) => x.name === name); const d = (p && p.desc) || name;
  const frame = /테두리/.test(d) && !/테두리 없음/.test(d);
  const pm = d.match(/(A4|B4|A3|B5|US Letter|Letter)\s*(\d단)?/) || [];
  const base = [pm[1] ? pm[1].replace('US ', '') : '', pm[2] || ''].filter(Boolean).join(' ');
  if (/스캔본/.test(d)) return { t: '스캔본/PDF' + (base ? ' · ' + base : ''), g: 4, m: '기울기만 보정' };
  const c = d.indexOf(':');
  if (c > 0 && !/^(A4|B4|A3|B5|US|Letter)/.test(d)) return { t: d.slice(0, c).trim(), g: 1, m: [base, frame ? '테두리' : ''].filter(Boolean).join(' · ') };
  return { t: (base || name) + (frame ? ' · 테두리' : ''), g: frame ? 2 : 3, m: '' };
}
const FMT_G = ['', '학교 양식', '테두리 있음', '테두리 없음', '스캔본 · PDF'];
function fmtList() {
  const rank = (t) => (/B4/.test(t) ? 0 : /A4/.test(t) ? 1 : /A3|B5/.test(t) ? 2 : 3);
  return S.profiles.filter((p) => p.name !== 'auto').map((p) => ({ name: p.name, ...fmtInfo(p.name) }))
    .sort((a, b) => a.g - b.g || rank(a.t) - rank(b.t) || a.t.localeCompare(b.t, 'ko'));
}
function fmtOptions(cur, withAuto) {
  const L = fmtList(); let h = withAuto ? `<option value="auto">${esc(fmtInfo('auto').t)}</option>` : '';
  for (let g = 1; g < FMT_G.length; g++) {
    const it = L.filter((x) => x.g === g); if (!it.length) continue;
    h += `<optgroup label="${FMT_G[g]}">${it.map((x) => `<option value="${esc(x.name)}">${esc(x.t)}</option>`).join('')}</optgroup>`;
  }
  if (cur && cur !== 'auto' && !L.some((x) => x.name === cur)) h += `<option value="${esc(cur)}">${esc(cur)}</option>`;
  return h;
}
const profileDesc = (name) => S.profiles.find((p) => p.name === name)?.desc || '';

/* ================================================================ ui helpers */
function dockH() {
  if (!PHONE.matches || $('#emptyState').classList.contains('on')) return 12;
  return ($('#tabs').offsetHeight || 0) + ($('#mact').hidden ? 0 : $('#mact').offsetHeight);
}
function toast(msg, o = {}) {
  const t = $('#toast'); $('#toastText').textContent = msg; t.className = 'toast on' + (o.bad ? ' bad' : '');
  document.body.style.setProperty('--dock', dockH() + 'px');
  const a = $('#toastAct'); a.hidden = !o.action;
  if (o.action) { a.textContent = o.action.label; a.onclick = () => { t.className = 'toast'; o.action.fn(); }; }
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.className = 'toast'), o.action ? 6500 : o.bad ? 5200 : 2400);
}
const fail = (e) => toast(e.message, { bad: !(e instanceof Local) });
function ask({ title, text = '', value = null, ok = '확인', danger = false }) {
  const d = $('#askDlg'); $('#askTitle').textContent = title; $('#askText').textContent = text; $('#askText').hidden = !text;
  const inp = $('#askInput'); inp.hidden = value === null; if (value !== null) inp.value = value;
  const b = $('#askOk'); b.textContent = ok; b.className = 'btn ' + (danger ? 'primary danger-fill' : 'primary');
  d.returnValue = ''; closeMenus(); d.showModal(); if (value !== null && !PHONE.matches) { inp.focus(); inp.select(); }
  return new Promise((res) => d.addEventListener('close', () => res(d.returnValue === 'ok' ? (value === null ? true : inp.value.trim()) : null), { once: true }));
}
function lightbox(src) {
  const d = Object.assign(document.createElement('div'), { className: 'lightbox' });
  d.innerHTML = `<img src="${esc(src)}" alt="">`; d.onclick = () => d.remove(); document.body.append(d);
}
/* scrim behind sheets: exam list drawer, phone menus, view options, job log */
function syncScrim() {
  const b = document.body.classList;
  const menu = $$('.menu-pop').some((m) => !m.hidden && !m.closest('.find')) || !!$('.ctxmenu');
  const on = (!WIDE.matches && b.contains('side-open'))
    || (PHONE.matches && (menu || b.contains('vopts') || $('#log').classList.contains('open') || !$('#findPop').hidden));
  $('#scrim').hidden = !on;
}
function menuToggle(btn, pop) {
  btn.addEventListener('click', (e) => {
    e.stopPropagation(); const open = pop.hidden; closeMenus(); pop.hidden = !open; btn.setAttribute('aria-expanded', String(open)); syncScrim();
  });
}
function closeMenus() {
  $$('.menu-pop').forEach((m) => { if (!m.closest('.find')) m.hidden = true; });
  $$('[aria-haspopup]').forEach((b) => b.setAttribute('aria-expanded', 'false'));
  $('.ctxmenu')?.remove();
  syncScrim();
}
document.addEventListener('click', (e) => {
  if (!e.target.closest('.menu') && !e.target.closest('.ctxmenu')) closeMenus();
  if (!e.target.closest('.find') && !$('#findPop').hidden) { $('#findPop').hidden = true; syncScrim(); }
});
function ctxMenu(x, y, items) {
  closeMenus();
  const m = Object.assign(document.createElement('div'), { className: 'menu-pop ctxmenu' });
  m.innerHTML = items.map((it, k) => (it === '-' ? '<hr>' : `<button class="mi ${it.danger ? 'danger' : ''}" data-k="${k}">${esc(it.label)}</button>`)).join('');
  document.body.append(m);
  m.style.left = Math.max(8, Math.min(x, innerWidth - m.offsetWidth - 8)) + 'px'; m.style.top = Math.max(8, Math.min(y, innerHeight - m.offsetHeight - 8)) + 'px';
  $$('.mi', m).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); m.remove(); syncScrim(); items[+b.dataset.k].fn(); }));
  syncScrim();
}
$('#scrim').addEventListener('click', () => { closeMenus(); closeSide(); setVopts(false); if (PHONE.matches) setLog(false); $('#findPop').hidden = true; syncScrim(); });

/* theme */
function setTheme(t) {
  store.set('ek.theme', t);
  if (t === 'system') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
  $$('#themeSeg button').forEach((b) => b.classList.toggle('on', b.dataset.th === t));
}
$$('#themeSeg button').forEach((b) => (b.onclick = (e) => { e.stopPropagation(); setTheme(b.dataset.th); }));
setTheme(store.get('ek.theme') || 'system');
menuToggle($('#prefsBtn'), $('#prefsMenu'));
$('#shortcutsBtn').onclick = () => { closeMenus(); $('#keysDlg').showModal(); };
$('#logBtn').onclick = () => { closeMenus(); setLog(true); };

/* ================================================================ editor (CodeMirror when present) */
function defineMode() {
  CodeMirror.defineMode('examkit', () => ({
    startState: () => ({ hdr: false }),
    token(st, s) {
      if (st.sol()) {
        s.hdr = false;
        if (st.match(/^#\S+/)) { s.hdr = true; return 'header'; }
        if (st.peek() === '%') { st.skipToEnd(); return 'comment'; }
        if (st.match(/^\{[^}]*\}/)) return 'meta';
        if (st.match(/^@\w+/)) return 'keyword';
      }
      if (s.hdr) {
        if (st.eatSpace()) return null;
        if (st.match(/^-?\d+(\.\d+)?(?=\s|$)/)) return 'number';
        if (st.match(/^\w+=\S*/)) return 'attribute';
        st.next(); return null;
      }
      if (st.match(/^«[^»]*»?/) || st.match(/^\[\?점\]/)) return 'error';
      if (st.match(/^\$[^$]*\$/)) return 'string';
      if (st.match(/^\*\*[^*]+\*\*/)) return 'strong';
      if (st.match(/^__[^_]+__/)) return 'link';
      if (st.match(/^\^\^[^^]+\^\^/)) return 'builtin';
      if (st.match(/^»?\[\d+(\.\d+)?점\]/)) return 'keyword';
      if (!st.match(/^[^«$*_^»\[]+/)) st.next();
      return null;
    },
  }));
}
const ED = (() => {
  const ta = $('#code'); let cm = null, quiet = false; const subs = [];
  if (window.CodeMirror) {
    defineMode();
    cm = CodeMirror.fromTextArea(ta, { lineNumbers: true, theme: 'ek', mode: 'examkit', tabSize: 4, indentUnit: 4, lineWrapping: PHONE.matches,
      extraKeys: { 'Ctrl-S': () => save().catch(fail), 'Cmd-S': () => save().catch(fail), 'Ctrl-Enter': () => preview(), 'Cmd-Enter': () => preview() } });
    cm.on('change', () => { if (!quiet) subs.forEach((f) => f()); });
  } else ta.addEventListener('input', () => subs.forEach((f) => f()));
  let hl = null;
  return {
    get: () => (cm ? cm.getValue() : ta.value),
    set(t, mode, user) {
      quiet = !user;
      if (cm) { cm.setOption('mode', mode === 'page' ? 'python' : 'examkit'); cm.setValue(t); if (!user) cm.clearHistory(); } else ta.value = t;
      quiet = false; if (user) subs.forEach((f) => f());
    },
    onChange: (f) => subs.push(f),
    onCursor: (f) => (cm ? cm.on('cursorActivity', f) : ta.addEventListener('click', f)),
    line: () => (cm ? cm.getCursor().line : ta.value.slice(0, ta.selectionStart).split('\n').length - 1),
    select(ln, col = 0, len = null) {
      if (cm) {
        if (hl !== null) cm.removeLineClass(hl, 'background', 'hl-line');
        hl = ln; cm.addLineClass(ln, 'background', 'hl-line');
        const end = len === null ? { line: ln, ch: cm.getLine(ln).length } : { line: ln, ch: col + len };
        cm.setSelection({ line: ln, ch: col }, end); cm.scrollIntoView({ line: ln, ch: 0 }, 120); if (!PHONE.matches) cm.focus();
      } else {
        const L = ta.value.split('\n'); const pos = L.slice(0, ln).join('\n').length + (ln ? 1 : 0);
        ta.focus(); ta.setSelectionRange(pos + col, pos + (len === null ? L[ln].length : col + len));
        ta.scrollTop = Math.max(0, ln * parseFloat(getComputedStyle(ta).lineHeight) - 60);
      }
    },
    wrap: (on) => cm && cm.setOption('lineWrapping', on),
    refresh: () => cm && cm.refresh(),
  };
})();
window.ekEditor = ED;

/* ================================================================ exams */
async function loadExams(select) {
  const r = await api('exams'); S.exams = r.exams;
  $('#rootInfo').textContent = r.root;
  if (select) S.cur = select;
  if (!S.cur && S.exams.length) S.cur = store.get('ek.cur') || S.exams[0].name;
  if (S.cur && !S.exams.find((e) => e.name === S.cur)) S.cur = S.exams[0]?.name || null;
  renderExamList();
  $('#emptyState').classList.toggle('on', !S.cur);
  if (S.cur) await selectExam(S.cur, true);
  else { S.info = null; renderHead(); renderPipeline(); renderNotice(); renderMact(); }
}
function statusParts(e) {
  const c = [];
  if (e.running.length) c.push('<span>처리 중</span>');
  if (e.qa) c.push(e.qa.startsWith('QA PASS') ? '<span>QA 통과</span>' : '<span class="bad-t">QA 실패</span>');
  if (e.todo.ocr) c.push(`<span class="warn-t">검수 ${e.todo.ocr}</span>`);
  if (e.todo.rows + e.todo.ocrfail) c.push(`<span class="warn-t">미입력 ${e.todo.rows + e.todo.ocrfail}</span>`);
  return c;
}
const countPart = (e) => (e.pages.length ? `${e.pages.length}쪽` : e.src.length ? `사진 ${e.src.length}` : '비어 있음');
function renderExamList() {
  const f = S.filter.trim().toLowerCase();
  const list = S.exams.filter((e) => !f || (e.title + ' ' + e.name).toLowerCase().includes(f));
  $('#examList').innerHTML = list.map((e) => `
    <li data-n="${esc(e.name)}" class="${e.name === S.cur ? 'on' : ''}" title="${esc(e.name)}">
      <span class="nm">${esc(e.title || e.name)}</span>
      <span class="meta">${[countPart(e), ...statusParts(e)].join(' · ')}</span>
      <button class="more" aria-label="시험 메뉴" title="메뉴">${IC.more}</button>
    </li>`).join('') || `<li class="empty-li">${S.exams.length ? '결과 없음' : '시험 없음'}</li>`;
  $$('#examList li[data-n]').forEach((li) => {
    li.onclick = () => { closeSide(); selectExam(li.dataset.n).catch(fail); };
    const menu = (x, y) => examMenu(li.dataset.n, x, y);
    li.querySelector('.more').onclick = (e) => { e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect(); menu(r.left, r.bottom + 4); };
    li.oncontextmenu = (e) => { e.preventDefault(); menu(e.clientX, e.clientY); };
  });
}
$('#examSearch').oninput = (e) => { S.filter = e.target.value; renderExamList(); };
function examMenu(name, x, y) {
  const e = S.exams.find((q) => q.name === name);
  ctxMenu(x, y, [
    { label: '제목 바꾸기', fn: () => renameExam(name, e.title) },
    { label: '복제', fn: () => dupExam(name) },
    '-',
    { label: '삭제', danger: true, fn: () => delExam(name, e.title) },
  ]);
}
async function renameExam(name, title) {
  const t = await ask({ title: '제목 바꾸기', value: title || name, ok: '바꾸기' }); if (!t) return;
  try { const c = await api(`exams/${enc(name)}/config`); c.title = t; await api(`exams/${enc(name)}/config`, J('PUT', c)); await loadExams(S.cur); toast('제목 변경됨'); } catch (err) { fail(err); }
}
async function dupExam(name) {
  try { const r = await api(`exams/${enc(name)}/duplicate`, J('POST', {})); await loadExams(r.name); toast('복제됨'); } catch (err) { fail(err); }
}
async function delExam(name, title) {
  const txt = `${title || name} · ${window.EKLocal ? '이 기기에서 영구 삭제' : '휴지통(.trash)으로 이동'}`;
  if (!(await ask({ title: '시험 삭제', text: txt, ok: '삭제', danger: true }))) return;
  try { await api(`exams/${enc(name)}`, { method: 'DELETE' }); if (S.cur === name) S.cur = null; await loadExams(); toast('삭제됨'); } catch (err) { fail(err); }
}
async function selectExam(name, keep) {
  if (S.dirty && name !== S.cur && !(await ask({ title: '저장 안 된 편집', text: '버리고 이동', ok: '버리기', danger: true }))) return;
  if (name !== S.cur) S.dirty = false;
  S.cur = name; store.set('ek.cur', name);
  [S.info, S.geom, S.sources, S.allBlocks, S.cfg] = await Promise.all([
    api(ex()), api(ex('/geom')).catch(() => null), api(ex('/sources')).catch(() => []), api(ex('/blocks')).catch(() => ({})), api(ex('/config')).catch(() => null)]);
  if (!keep || !allPages().includes(S.page)) S.page = S.info.pages[0] || S.info.pyfiles[0] || 1;
  $('#emptyState').classList.remove('on');
  renderExamList(); renderHead(); renderPipeline(); renderNotice(); await renderTab();
}
function renderHead() {
  const i = S.info;
  if (!i) { $('#examHead').innerHTML = ''; $('#examsBtnT').textContent = S.exams.length ? '시험 선택' : 'examkit'; $('#qaCount').hidden = true; return; }
  const meta = [countPart(i), ...statusParts(i)].join(' · ');
  $('#examHead').innerHTML = `<button class="t" id="titleBtn" title="제목 바꾸기">${esc(i.title || i.name)}</button>`
    + `<button class="chip" id="fmtChip" title="${esc(profileDesc(i.profile))}">${esc(fmtInfo(i.profile).t)}</button><span class="m">${meta}</span>`;
  $('#examsBtnT').textContent = i.title || i.name;
  $('#titleBtn').onclick = () => (DEMO ? fail(new Local(LOCAL_ONLY)) : renameExam(i.name, i.title));
  $('#fmtChip').onclick = () => (DEMO ? fail(new Local(LOCAL_ONLY)) : openFmt({}));
  const todo = i.todo.ocr + i.todo.rows + i.todo.ocrfail;
  $('#qaCount').hidden = !todo; $('#qaCount').textContent = todo;
}
function renderPipeline() {
  const i = S.info; const run = running();
  $('#stepsMenu').innerHTML = STEPS.map((s) => {
    const done = i && s.done(i);
    return `<button class="step" role="menuitem" data-step="${s.step}" ${!i || run ? 'disabled' : ''}>${s.label}<span class="s">${done ? IC.check : ''}</span></button>`;
  }).join('') + '<hr>' + EXTRA.map((s) => `<button class="step" role="menuitem" data-step="${s.step}" ${!i || run ? 'disabled' : ''}>${s.label}</button>`).join('');
  $('#autoBtn').disabled = !i || !!run || !i.src.length; $('#stepsBtn').disabled = !i; $('#exportBtn').disabled = !i;
  $$('#stepsMenu .step').forEach((b) => (b.onclick = () => { closeMenus(); runStep(b.dataset.step); }));
  const pdf = i && i.pdf;
  $('#exportMenu').innerHTML = DEMO ? `<div class="menu-h">${LOCAL_ONLY}</div>` : `
    <a class="mi" ${pdf ? `href="${esc(fileUrl(pdf, 1))}"` : 'aria-disabled="true"'}>PDF 내려받기</a>
    <a class="mi" ${pdf ? `href="${esc(fileUrl(pdf))}" target="_blank" rel="noopener"` : 'aria-disabled="true"'}>PDF 열기</a>
    <a class="mi" ${pdf ? `href="${esc(zipUrl())}"` : 'aria-disabled="true"'}>PDF + 쪽 이미지 (ZIP)</a>
    ${pdf ? '' : '<hr><div class="menu-h">PDF 없음</div>'}`;
  renderMact();
}
menuToggle($('#stepsBtn'), $('#stepsMenu'));
menuToggle($('#exportBtn'), $('#exportMenu'));
$('#autoBtn').onclick = () => runStep('auto');

/* ================================================================ phone: bottom action row (primary action of the tab) */
function renderMact() {
  const ph = PHONE.matches; const m = $('#mact'); const auto = $('#autoBtn'); const i = S.info;
  if (ph && auto.parentElement !== m) m.append(auto);
  else if (!ph && auto.parentElement === m) $('#pipeline').insertBefore(auto, $('#prefsWrap'));
  m.hidden = !ph || !i || $('#emptyState').classList.contains('on');
  m.classList.toggle('running', running() && S.job.exam === S.cur);
  auto.classList.toggle('m-hide', ph && (S.tab !== 'src' || !i || !i.src.length));
  if (m.hidden) { $('#mactBtns').innerHTML = ''; return; }
  const t = S.tab; let h = '';
  if (t === 'src') h = `<label class="btn ${i.src.length ? '' : 'primary'}" for="fileSrc">${IC.plus}업로드</label>`;
  else if (t === 'edit') h = `<span class="savestate ${S.dirty ? 'dirty' : ''}" id="mSave">${S.dirty ? '저장 안 됨' : '저장됨'}</span><button class="btn" data-px="#saveBtn">저장</button><button class="btn primary" data-px="#previewBtn">미리보기</button>`;
  else if (t === 'qa') h = DEMO ? '' : '<button class="btn primary" data-run="build">PDF 만들기</button>';
  else if (t === 'out' && !i.pdf) h = '';
  else if (t === 'out') h = DEMO ? '' : `<a class="btn fit" href="${esc(zipUrl())}">ZIP</a><a class="btn" href="${esc(fileUrl(i.pdf))}" target="_blank" rel="noopener">열기</a><a class="btn primary" href="${esc(fileUrl(i.pdf, 1))}">${IC.down}PDF 받기</a>`;
  else if (t === 'cfg') h = '<button class="btn primary" data-px="#cfgSubmit">저장</button>';
  $('#mactBtns').innerHTML = h;
  m.hidden = !h && t !== 'src' && !m.classList.contains('running');
  $$('#mactBtns [data-px]').forEach((b) => (b.onclick = () => { const x = b.dataset.px === '#cfgSubmit' ? $('#cfgForm button[type=submit]') : $(b.dataset.px); x && x.click(); }));
  $$('#mactBtns [data-run]').forEach((b) => (b.disabled = running(), b.onclick = () => runStep(b.dataset.run)));
}
function place() {
  const ph = PHONE.matches;
  if (ph && $('#job').parentElement !== $('#mact')) $('#mact').prepend($('#job'));
  else if (!ph && $('#job').parentElement !== $('#bar')) $('#bar').insertBefore($('#job'), $('#pipeline'));
  ED.wrap(ph);
  if (!ph) { document.body.classList.remove('vopts'); if ($('#log').classList.contains('open')) setLog(true); }
  renderMact(); syncScrim();
  if (S.tab === 'edit' && S.cur) requestAnimationFrame(() => drawStage());
}
onMq(PHONE, place);
onMq(WIDE, () => { closeSide(); syncScrim(); });

/* ================================================================ jobs */
async function runStep(step, args = [], exam = S.cur) {
  if (!exam) return null;
  try {
    if (S.upP) { toast('업로드 후 시작'); await S.upP; }
    if (S.dirty && exam === S.cur) await save();
    const j = await api(`exams/${enc(exam)}/run`, J('POST', { step, args }));
    S.job = j; S.jobLog = ''; showJob(j); renderPipeline(); renderNotice(); poll(j.id, 0);
    if (window.EKLocal) store.set('ek.resume', JSON.stringify({ exam, step, args, t: Date.now() }));   // see boot: resume
    return j;
  } catch (e) { fail(e); return null; }
}
const runWait = (step, args, exam) => runStep(step, args, exam).then((j) => (j ? new Promise((res) => { S.waiters[j.id] = res; }) : null));
async function poll(id, since) {
  let j;
  try { j = await api(`jobs/${id}?since=${since}`); } catch (e) { return; }
  const body = $('#logBody'); if (since === 0) { body.textContent = ''; S.jobLog = ''; }
  body.textContent += j.log; body.scrollTop = body.scrollHeight; S.jobLog += j.log;
  // 자동 처리 reads text page by page: a finished page can be opened while the next ones are read
  const done = [...j.log.matchAll(/글자 인식 완료: (\d+)쪽/g)].map((m) => +m[1]);
  if (done.length && j.running) {
    if (!S.dirty && j.exam === S.cur) { S.bust = Date.now(); loadExams(S.cur).catch(() => {}); }
    const n = done[0];
    if (!S.pageToast || S.pageToast !== j.id) {
      S.pageToast = j.id;
      toast(`${n}쪽 검수 가능`, { action: { label: '열기', fn: () => { goTab('edit'); if (typeof gotoPage === 'function') gotoPage(n); } } });
    }
  }
  S.job = j; showJob(j);
  if (j.running) return setTimeout(() => poll(id, j.size), 600);
  try { const r = JSON.parse(store.get('ek.resume') || 'null'); if (r && r.exam === j.exam && r.step === j.step) localStorage.removeItem('ek.resume'); } catch (e) { /* */ }
  renderPipeline();
  applyLog(j.exam, j.step, S.jobLog);
  const t = stepLabel(j.step); const wait = S.waiters[id]; delete S.waiters[id];
  const quiet = S.chain && j.code === 0 && j.step !== 'auto';
  const n = noteGet(j.exam); const fix = (n.corners || []).length || n.frame;
  if (quiet) { /* next step of the chain follows */ }
  else if (j.code === 0) toast(`${t} 완료`, j.step === 'build' || j.step === 'auto' ? { action: { label: '결과 보기', fn: () => goTab('out') } } : {});
  else if (j.code === 2) toast(fix ? '확인 필요' : '검수 필요', fix ? { action: { label: '원본', fn: () => goTab('src') } } : { action: { label: '검수', fn: () => goTab('qa') } });
  else if (j.code === 3) toast('펴기 실패 쪽 있음', { bad: true, action: { label: '원본', fn: () => goTab('src') } });
  else if (j.code !== null) toast(`${t} 실패`, { bad: true, action: { label: '기록', fn: () => setLog(true) } });
  S.bust = Date.now();
  await loadExams(S.cur);
  if (wait) wait(j.code);
}
/* stage of a running 자동 처리, from its log */
function jobStage(j) {
  if (j.step !== 'auto' && j.step !== 'warp') return '';
  const log = S.jobLog; const pages = new Set(log.split('\n').map((l) => (l.match(WARP_LINE) || [])[1]).filter(Boolean));
  const done = [...log.matchAll(/^\((\w+)\.py [\d.]+s\)/gm)].map((m) => m[1]);
  if (/^PDF:/m.test(log)) return 'QA';
  const last = done[done.length - 1];
  if (!last) return pages.size ? `펴기 ${pages.size}/${Math.max(pages.size, S.sources.length)}` : '';
  return { warp: '물결 보정', dewarp: '레이아웃', layout: '글자 인식', ocr: '정리' }[last] || '';
}
/* while a job runs in this browser the screen stays on (a phone that sleeps stops the page) */
let wakeLock = null;
async function keepAwake(on) {
  try {
    if (on && !wakeLock && navigator.wakeLock && document.visibilityState === 'visible') {
      wakeLock = await navigator.wakeLock.request('screen'); wakeLock.addEventListener('release', () => { wakeLock = null; });
    } else if (!on && wakeLock) { await wakeLock.release(); wakeLock = null; }
  } catch (e) { wakeLock = null; }
}
document.addEventListener('visibilitychange', () => { if (S.job && S.job.running) keepAwake(true); });
function showJob(j) {
  if (window.EKLocal) keepAwake(!!j.running);
  const st = j.running ? 'run' : j.code === 0 ? 'ok' : j.code === 2 ? 'review' : 'bad';
  $('#log').dataset.state = st;
  const word = j.running ? '실행 중' : j.code === 0 ? '완료' : j.code === 2 ? '검수 필요' : `실패 (${j.code})`;
  const sec = Math.round((j.end || Date.now() / 1000) - j.start);
  const mmss = `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
  $('#logTitle').textContent = `${stepLabel(j.step)} ${word}`;
  $('#logMeta').textContent = `${mmss} · ${j.cmd}`;
  $('#job').hidden = !j.running;
  const sg = j.running ? jobStage(j) : '';
  $('#jobText').textContent = [S.chain && j.step !== 'auto' ? S.chain : '', stepLabel(j.step), sg, mmss].filter(Boolean).join(' · ');
  $('#mact').classList.toggle('running', !!j.running && j.exam === S.cur);
}
setInterval(() => { if (running() && !document.hidden) showJob(S.job); }, 1000);     // the clock runs between polls
$('#jobStop').onclick = async () => {
  if (!S.job) return;
  S.chain = null;
  try { await api(`jobs/${S.job.id}/stop`, { method: 'POST' }); toast('중지됨'); } catch (e) { fail(e); }
};
function setLog(on) {
  $('#log').classList.toggle('open', on); $('#logHead').setAttribute('aria-expanded', String(on));
  if (on) loadHistory();
  syncScrim();
  if (S.tab === 'edit' && S.cur && !PHONE.matches) requestAnimationFrame(() => drawStage());
}
$('#logHead').onclick = () => setLog(!$('#log').classList.contains('open'));
async function loadHistory() {
  if (!S.cur) return;
  const jobs = await api(`jobs?exam=${enc(S.cur)}`).catch(() => []);
  $('#logHist').innerHTML = jobs.map((j) => {
    const sec = Math.round((j.end || Date.now() / 1000) - j.start);
    return `<li data-id="${j.id}" class="${S.job && S.job.id === j.id ? 'on' : ''}"><span>${esc(stepLabel(j.step))}</span><span class="c ${j.running ? '' : j.code === 0 ? '' : j.code === 2 ? 'warn-t' : 'bad-t'}">${j.running ? '실행 중' : j.code === 0 ? sec + '초' : j.code === 2 ? '검수' : '실패'}</span></li>`;
  }).join('') || '<li class="c">기록 없음</li>';
  $$('#logHist li[data-id]').forEach((li) => (li.onclick = async () => {
    const j = await api(`jobs/${li.dataset.id}?since=0`); $('#logBody').textContent = j.log;
    $$('#logHist li').forEach((x) => x.classList.toggle('on', x === li));
  }));
}

/* ================================================================ notices from the job log
   warp writes one line per page; pages it could not straighten properly and the hint for a bordered format
   become a compact list of fixes (corner tool per page, format switch + re-run); the engine's automatic
   format choice ("양식 자동 선택: ...") is shown too.  Kept per exam in this browser until fixed or dismissed. */
const noteKey = (exam) => 'ek.note.' + (S.me && S.me.user ? S.me.user + '/' : '') + exam;
function noteGet(exam = S.cur) { try { return JSON.parse(store.get(noteKey(exam)) || 'null') || {}; } catch (e) { return {}; } }
function noteSet(n, exam = S.cur) { store.set(noteKey(exam), JSON.stringify(n)); if (exam === S.cur) renderNotice(); }
const WARP_LINE = /^page (\d+):\s*(.*(?:\bok\b|deskew|tracking failed|cannot read|못 찾음).*)$/;   // one line per straightened page
function parseLog(log, exam) {
  const r = { pages: new Set(), corners: new Set(), frame: false, detected: '' };
  const pdfPage = (n) => exam === S.cur && /\.pdf/i.test((S.sources.find((s) => s.n === n) || {}).path || '');
  for (const ln of log.split('\n')) {
    let m = ln.match(WARP_LINE);
    if (m) {
      const n = +m[1], t = m[2]; r.pages.add(n);
      if (/인쇄 테두리가 보임/.test(t)) r.frame = true;
      if (/인쇄 테두리 못 찾음|edge tracking failed|cannot read/.test(t)) r.corners.add(n);
      else if (/가장자리 못 찾음/.test(t) && (/테두리가 보임/.test(t) || !pdfPage(n))) r.corners.add(n);
      continue;
    }
    m = ln.match(/양식 자동 선택\s*[:：]\s*(.*)$/); if (m) r.detected = m[1].trim();
  }
  return r;
}
function applyLog(exam, step, log) {
  if (!exam) return;
  const r = parseLog(log, exam);
  if (!r.pages.size && !r.detected) return;
  const n = noteGet(exam); const c = new Set(n.corners || []);
  r.pages.forEach((p) => c.delete(p)); r.corners.forEach((p) => c.add(p));
  n.corners = [...c].sort((a, b) => a - b);
  if (step !== 'rewarp' && r.pages.size) n.frame = r.frame;
  if (r.detected) n.detected = r.detected;
  n.hide = false; noteSet(n, exam);
}
function detectedLabel(n) {
  const d = S.cfg && S.cfg.profile_detected;
  if (d && d.profile) return fmtInfo(d.profile).t;
  const hit = S.profiles.map((p) => p.name).filter((nm) => (n.detected || '').includes(nm)).sort((a, b) => b.length - a.length)[0];
  return hit ? fmtInfo(hit).t : (n.detected || '').slice(0, 40);
}
function renderNotice() {
  const el = $('#notice');
  if (!S.cur || !S.info || DEMO) { el.hidden = true; return; }
  const n = noteGet(); const have = new Set(S.sources.map((s) => s.n));
  const pages = (n.corners || []).filter((p) => !have.size || have.has(p));
  const run = running() ? 'disabled' : '';
  const rows = [];
  if (n.frame) rows.push(`<div class="nrow">${IC.warn}<span class="nt">테두리 양식 추천</span><span class="nd">현재 ${esc(fmtInfo(S.info.profile).t)}</span><div class="na"><button class="btn sm primary" data-nfmt ${run}>양식 바꾸기</button></div></div>`);
  const cap = PHONE.matches ? 4 : 8;
  if (pages.length) rows.push(`<div class="nrow">${IC.warn}<span class="nt">모서리 지정 필요</span><div class="na">${pages.slice(0, cap).map((p) => `<button class="btn sm" data-ncorner="${p}" ${run}>${p}쪽</button>`).join('')}${pages.length > cap ? `<button class="btn sm ghost" data-nsrc>+${pages.length - cap}</button>` : ''}</div></div>`);
  if (n.detected && !n.frame) rows.push(`<div class="nrow info">${IC.info}<span class="nt">양식 자동 선택</span><span class="nd">${esc(detectedLabel(n))}</span><div class="na"><button class="btn sm ghost" data-nfmt ${run}>변경</button></div></div>`);
  el.hidden = !rows.length || !!n.hide;
  if (el.hidden) { el.innerHTML = ''; return; }
  el.innerHTML = rows.join('');
  el.querySelector('.nrow .na').insertAdjacentHTML('beforeend', `<button class="icon-btn nx" data-nx aria-label="닫기" title="닫기">${IC.x}</button>`);
  $$('[data-ncorner]', el).forEach((b) => (b.onclick = () => { goTab('src'); openCorners(+b.dataset.ncorner).catch(fail); }));
  $$('[data-nfmt]', el).forEach((b) => (b.onclick = () => openFmt({ frame: !!n.frame })));
  $$('[data-nsrc]', el).forEach((b) => (b.onclick = () => goTab('src')));
  $('[data-nx]', el).onclick = () => { const x = noteGet(); x.hide = true; noteSet(x); };
}

/* ================================================================ format: choose, save, straighten again */
function openFmt(o) {
  if (!S.info) return;
  const cur = S.info.profile; const L = fmtList(); const d = $('#fmtDlg');
  let pick = cur;
  if (o.frame) {
    const school = ((S.cfg && S.cfg.school) || '').replace(/\s/g, '');
    const sch = school && L.find((x) => x.g === 1 && x.t.replace(/\s/g, '').includes(school.slice(0, 4)));
    pick = sch ? sch.name : (L.find((x) => x.g === 2 && /B4 2단/.test(x.t)) || L.find((x) => x.g <= 2) || {}).name || cur;
  }
  let h = ''; let g0 = -1;
  for (const x of L) {
    if (x.g !== g0) { h += `<div class="fmt-g">${FMT_G[x.g]}</div>`; g0 = x.g; }
    h += `<label class="fmt-o" title="${esc(profileDesc(x.name))}"><input type="radio" name="fmt" value="${esc(x.name)}" ${x.name === pick ? 'checked autofocus' : ''}><span class="fl">${esc(x.t)}</span>${x.name === cur ? '<span class="fm">현재</span>' : x.m ? `<span class="fm">${esc(x.m)}</span>` : ''}</label>`;
  }
  $('#fmtList').innerHTML = h;
  const redo = S.info.pages.length > 0;
  $('#fmtNote').hidden = !redo; $('#fmtOk').textContent = redo ? '바꾸고 다시 처리' : '바꾸기';
  d.returnValue = ''; closeMenus(); d.showModal();
  requestAnimationFrame(() => $('#fmtList input:checked')?.closest('.fmt-o')?.scrollIntoView({ block: 'nearest' }));
  d.addEventListener('close', () => {
    if (d.returnValue !== 'ok') return;
    const v = ($('#fmtList input:checked') || {}).value;
    if (v && (v !== cur || redo)) changeFormat(v, redo);
  }, { once: true });
}
async function changeFormat(v, redo) {
  const exam = S.cur;
  try {
    const c = await api(ex('/config')); c.profile = v; await api(ex('/config'), J('PUT', c));
    const n = noteGet(exam); n.frame = false; n.detected = ''; noteSet(n, exam);
    await loadExams(exam); toast(`양식 · ${fmtInfo(v).t}`);
    if (redo) await rerunAll(exam);
  } catch (e) { fail(e); }
}
/* new format = new page geometry: straighten all pages again, find the layout again, then 자동 처리 */
async function rerunAll(exam = S.cur) {
  const g = await api(`exams/${enc(exam)}/geom`).catch(() => null);
  const seq = [['warp', []], ...(g && g.anchor === 'scan' ? [] : [['dewarp', []]]), ['layout', ['--force']], ['auto', []]];
  S.chain = '다시 처리';
  try {
    for (const [s, a] of seq) {
      const code = await runWait(s, a, exam);
      if (code === null || !S.chain || (s !== 'auto' && code !== 0)) break;
    }
  } finally { S.chain = null; }
}

/* ================================================================ tabs */
function goTab(t) { S.tab = t; store.set('ek.tab', t); renderTab().catch(fail); }
async function renderTab() {
  $$('#tabs button').forEach((b) => { b.classList.toggle('on', b.dataset.tab === S.tab); b.setAttribute('aria-selected', String(b.dataset.tab === S.tab)); });
  $$('.panel').forEach((p) => p.classList.toggle('on', p.id === 'tab-' + S.tab));
  if (S.tab !== 'edit') setVopts(false);
  renderMact();
  if (!S.cur || !S.info) return;
  if (S.tab === 'src') renderSrc();
  if (S.tab === 'edit') await renderEdit();
  if (S.tab === 'qa') await renderQA();
  if (S.tab === 'out') await renderOut();
  if (S.tab === 'cfg') await renderCfg();
}
$$('#tabs button').forEach((b) => (b.onclick = () => goTab(b.dataset.tab)));

/* ================================================================ exam list: column (wide), drawer (tablet), sheet (phone) */
function openSide() { document.body.classList.add('side-open'); syncScrim(); }
function closeSide() { document.body.classList.remove('side-open'); syncScrim(); }
function setSide(open) {
  if (!WIDE.matches) return open ? openSide() : closeSide();
  document.body.classList.toggle('noside', !open); store.set('ek.side', open ? '1' : '0');
  if (S.tab === 'edit' && S.cur) requestAnimationFrame(() => drawStage());
}
const sideShown = () => (WIDE.matches ? !document.body.classList.contains('noside') : document.body.classList.contains('side-open'));
$('#sideBtn').onclick = () => setSide(!sideShown());
$('#examsBtn').onclick = openSide;
$('#sideClose').onclick = closeSide;
document.body.classList.toggle('noside', store.get('ek.side') === '0');

/* ================================================================ source */
function renderSrc() {
  const i = S.info;
  const srcN = S.sources.length ? S.sources.map((s) => s.n) : i.pages;
  const tried = i.pages.length > 0;
  const flag = new Set(noteGet().corners || []);
  $$('#srcView button').forEach((b) => b.classList.toggle('on', b.dataset.s === S.srcView));
  $('#srcView').hidden = !tried; $('#tab-src .toolbar').hidden = !i.src.length;
  $('#pageGrid').innerHTML = srcN.map((n) => {
    const s = S.sources.find((x) => x.n === n) || {};
    const fname = (s.path || '').replace(/^src\//, '').replace(/^\.pdf\//, '');
    const straight = i.pages.includes(n);
    const showScan = S.srcView === 'scan' && straight;
    const sar = showScan ? ar() : s.w ? `${s.w}/${s.h}` : '.75';
    const im = showScan ? `<img loading="lazy" src="${esc(img('scanc', n, 360))}" alt="">`
      : S.srcView === 'photo' || !tried ? (s.w ? `<img loading="lazy" src="${esc(img('srcpage', n, 360))}" alt="">` : '<div class="ph">PDF</div>')
        : `<div class="ph bad">펴기 실패<button class="btn sm" data-corner="${n}">모서리 지정</button></div>`;
    return `<div class="pcard ${flag.has(n) ? 'flag' : ''}" data-n="${n}" style="--ar:${sar}">
      <div class="im" data-full="${esc(showScan ? img('scanc', n, 1600) : s.w ? img('srcpage', n, 1600) : '')}">${im}</div>
      <div class="cap"><b>${n}쪽</b><span class="f" title="${esc(fname)}">${esc(fname)}</span>${flag.has(n) ? '<span class="tag warn">모서리</span>' : ''}<button class="pm" data-pm="${n}" aria-label="${n}쪽 메뉴">${IC.more}</button></div>
      <div class="acts">${straight ? `<button data-edit="${n}">편집</button>` : ''}<button data-corner="${n}">모서리</button></div></div>`;
  }).join('') + (i.src.length ? '' : `<label class="dropzone" for="fileSrc">${IC.upload}<b>사진 · PDF 추가</b><span class="sub">JPG · PNG · HEIC · PDF</span></label>`);
  $$('#pageGrid .im').forEach((t) => (t.onclick = (e) => { if (!e.target.closest('button')) t.dataset.full && lightbox(t.dataset.full); }));
  $$('#pageGrid [data-corner]').forEach((a) => (a.onclick = (e) => { e.stopPropagation(); openCorners(+a.dataset.corner).catch(fail); }));
  $$('#pageGrid [data-edit]').forEach((a) => (a.onclick = (e) => { e.stopPropagation(); S.page = +a.dataset.edit; goTab('edit'); }));
  $$('#pageGrid [data-pm]').forEach((a) => (a.onclick = (e) => {
    e.stopPropagation(); const n = +a.dataset.pm; const r = a.getBoundingClientRect(); const full = a.closest('.pcard').querySelector('.im').dataset.full;
    ctxMenu(r.left, r.bottom + 4, [
      ...(i.pages.includes(n) ? [{ label: '편집', fn: () => { S.page = n; goTab('edit'); } }] : []),
      { label: '모서리 지정', fn: () => openCorners(n).catch(fail) },
      ...(full ? [{ label: '크게 보기', fn: () => lightbox(full) }] : []),
    ]);
  }));
}
$$('#srcView button').forEach((b) => (b.onclick = () => { S.srcView = b.dataset.s; renderSrc(); }));
function upload(files) {
  /* one upload at a time; 자동 처리 / 실행 started meanwhile waits for it (S.upP) */
  const p = (S.upP || Promise.resolve()).then(() => upload1(files));
  S.upP = p.finally(() => { if (S.upP === q) S.upP = null; }); const q = S.upP;
  return p;
}
async function upload1(files) {
  if (!files.length) return;
  if (!S.cur) return toast('시험 먼저 선택', { bad: true });
  if (DEMO) return fail(new Local(LOCAL_ONLY));
  let n = 0, i = 0;
  for (let f of files) {
    toast(`업로드 ${++i}/${files.length}`);
    try {
      if (window.EKLocal) f = await window.EKLocal.prepareFile(f);      // in-browser engine: HEIC -> JPEG, huge photos scaled
      const r = await fetch(`${API}/api/exams/${enc(S.cur)}/upload`, { method: 'POST', headers: authH({ 'X-Filename': enc(f.name) }), body: f });
      if (!r.ok) throw new Error((await r.json()).error);
      n++;
    } catch (e) { toast(`${f.name} · ${e.message}`, { bad: true }); }
  }
  S.bust = Date.now(); await loadExams(S.cur);
  if (n) toast(`업로드 완료 · ${n}개`, running() ? {} : { action: { label: '자동 처리', fn: () => runStep('auto') } });
}
$('#fileSrc').onchange = (e) => { upload([...e.target.files]); e.target.value = ''; };
let dragN = 0;
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
window.addEventListener('dragenter', (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragN++; $('#dropCover').hidden = !S.cur; });
window.addEventListener('dragover', (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener('dragleave', (e) => { if (!hasFiles(e)) return; dragN = Math.max(0, dragN - 1); if (!dragN) $('#dropCover').hidden = true; });
window.addEventListener('drop', (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragN = 0; $('#dropCover').hidden = true; upload([...e.dataTransfer.files]); });

/* ================================================================ edit */
const needsReview = (n) => (S.allBlocks[n] || []).some((b) => b.ocr || b.todo);
async function renderEdit() {
  const pages = allPages();
  $('#film').innerHTML = pages.map((n) => `<button data-p="${n}" class="${n === S.page ? 'on' : ''}" title="${n}쪽">
      ${S.info.pages.includes(n) ? `<img loading="lazy" src="${esc(img('scanc', n, 160))}" alt="" style="--ar:${ar()}">` : '<img alt="" style="--ar:' + ar() + '">'}
      <span>${n}${needsReview(n) ? ' <span class="rv">검수</span>' : ''}</span></button>`).join('');
  $$('#film button').forEach((b) => (b.onclick = () => gotoPage(+b.dataset.p)));
  $('#film button.on')?.scrollIntoView({ block: 'nearest' });
  const k = pages.indexOf(S.page);
  $('#pgNo').textContent = pages.length ? `${k + 1} / ${pages.length}` : '—'; $('#pgNo').title = `${S.page}쪽`;
  $('#pgPrev').disabled = k <= 0; $('#pgNext').disabled = k < 0 || k >= pages.length - 1;
  $('#cleanCtl').hidden = !!DEMO;
  setEdMode(S.edMode, true);
  S.guides = $('#showGuides').checked ? await api(ex(`/guides?n=${S.page}`)).catch(() => null) : null;
  await loadFile(); drawStage(true);
}
async function gotoPage(n, line) {
  if (n !== S.page && S.dirty && !(await ask({ title: '저장 안 된 편집', text: `${S.page}쪽`, ok: '저장' }))) { S.dirty = false; }
  else if (n !== S.page && S.dirty) await save();
  S.dirty = false; S.page = n; S.sel = null;
  if (line !== undefined && PHONE.matches) S.edMode = 'text';
  if (S.tab !== 'edit') { S.tab = 'edit'; await renderTab(); } else await renderEdit();
  if (line !== undefined) ED.select(line.line, line.col, line.len);
}
const stepPage = (d) => { const p = allPages(); const k = p.indexOf(S.page) + d; if (k >= 0 && k < p.length) gotoPage(p[k]); };
$('#pgPrev').onclick = () => stepPage(-1);
$('#pgNext').onclick = () => stepPage(1);
function setEdMode(m, quiet) {
  S.edMode = m; $('#edit').dataset.m = m; segPick('#edMode', 'm', m);
  if (m === 'text') { setVopts(false); requestAnimationFrame(ED.refresh); } else if (!quiet) requestAnimationFrame(() => drawStage());
}
$$('#edMode button').forEach((b) => (b.onclick = () => setEdMode(b.dataset.m)));
function setVopts(on) { document.body.classList.toggle('vopts', !!on && PHONE.matches); syncScrim(); }
$('#showBtn').onclick = (e) => { e.stopPropagation(); setVopts(!document.body.classList.contains('vopts')); };
async function loadFile() {
  const [t, p] = await Promise.all([api(ex(`/text/${S.page}`)).catch(() => ({ text: '', blocks: [] })), api(ex(`/page/${S.page}`)).catch(() => ({ text: '' }))]);
  ED.set(S.file === 'text' ? t.text : p.text, S.file); S.dirty = false; setSaved();
  S.blocks = t.blocks; S.pyText = p.text;
  renderBlocks(); requestAnimationFrame(ED.refresh);
}
function renderBlocks() {
  $('#blockList').innerHTML = S.blocks.map((b, k) => `<span class="blk ${b.ocr ? 'ocr' : ''} ${S.sel === k ? 'on' : ''}" data-k="${k}" title="x ${b.box[0]}–${b.box[1]} · y ${b.box[2]}–${b.box[3]}${b.opts.font ? ' · ' + b.opts.font : ''}">
      <b>${esc(b.name)}</b>${b.n}줄${b.todo ? ` <span class="todo">미입력 ${b.todo}</span>` : ''}
      ${b.ocr ? `<button class="rv" data-b="${esc(b.name)}" title="원본과 대조 완료">검수 완료</button>` : ''}</span>`).join('');
  $$('.blk').forEach((el) => (el.onclick = (e) => { if (e.target.classList.contains('rv')) return; selectBlock(+el.dataset.k, true); }));
  $$('.blk .rv').forEach((b) => (b.onclick = async () => {
    try {
      if (S.dirty) await save();
      const r = await api(ex('/review'), J('POST', { n: S.page, block: b.dataset.b }));
      if (S.file === 'text') ED.set(r.text, 'text');
      S.blocks = r.blocks; S.allBlocks[S.page] = r.blocks; renderBlocks(); drawStage(); toast(`${b.dataset.b} 검수 완료`);
      if (!DEMO) S.info = await api(ex()); else S.info.todo.ocr = Math.max(0, S.info.todo.ocr - 1);
      renderHead(); renderExamList(); renderEdit().catch(fail);
    } catch (e) { fail(e); }
  }));
}
function selectBlock(k, scroll) {
  S.sel = k; renderBlocks(); drawStage();
  if (scroll && S.file === 'text') ED.select(S.blocks[k].line);
  if (scroll && !(PHONE.matches && S.edMode === 'text')) { const r = $('#stage rect.sel'); if (r) r.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' }); }
}
ED.onCursor(() => {
  if (S.file !== 'text') return;
  const ln = ED.line(); let k = -1; S.blocks.forEach((b, i) => { if (b.line <= ln) k = i; });
  if (k >= 0 && k !== S.sel) { S.sel = k; renderBlocks(); drawStage(); }
});
ED.onChange(() => { S.dirty = true; setSaved(); });

/* viewer */
const ZSTEPS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 2.5, 3, 4];
const vpad = () => (PHONE.matches ? 16 : 32);
function viewW() {
  const vw = $('#viewer'); const split = S.view === 'split';
  const PW = S.geom?.PW || 1980, SH = S.geom?.SH || 2800;
  const fitW = split ? (vw.clientWidth - vpad() - 12) / 2 : vw.clientWidth - vpad();
  const fitH = (vw.clientHeight - 84) * PW / SH;
  if (S.zoom === 'page') return Math.max(120, Math.min(fitW, fitH));
  return Math.max(120, fitW * (S.zoom === 'fit' ? 1 : S.zoom));
}
function zoomTo(z, anchor) {
  const vw = $('#viewer'); const before = viewW();
  const ax = anchor ? anchor.x : vw.clientWidth / 2, ay = anchor ? anchor.y : vw.clientHeight / 2;
  const cx = vw.scrollLeft + ax, cy = vw.scrollTop + ay;
  S.zoom = z; drawStage();
  const k = viewW() / before; vw.scrollLeft = cx * k - ax; vw.scrollTop = cy * k - ay;
}
const curZ = () => { const vw = $('#viewer'); const split = S.view === 'split'; return viewW() / ((split ? (vw.clientWidth - vpad() - 12) / 2 : vw.clientWidth - vpad())); };
function zoomStep(dir) { const z = curZ(); const nz = dir > 0 ? ZSTEPS.find((s) => s > z + 0.01) || 4 : [...ZSTEPS].reverse().find((s) => s < z - 0.01) || 0.5; zoomTo(nz); }
$$('#zoomBar [data-zoom]').forEach((b) => (b.onclick = () => { const z = b.dataset.zoom; if (z === '+') zoomStep(1); else if (z === '-') zoomStep(-1); else zoomTo(z); }));
$('#viewer').addEventListener('wheel', (e) => {
  if (!(e.ctrlKey || e.metaKey)) return;
  e.preventDefault(); const r = $('#viewer').getBoundingClientRect();
  zoomTo(Math.min(4, Math.max(0.3, curZ() * (e.deltaY < 0 ? 1.12 : 1 / 1.12))), { x: e.clientX - r.left, y: e.clientY - r.top });
}, { passive: false });
/* two-finger pinch on touch screens: the stage follows the fingers (CSS transform), the zoom is applied on release */
(function pinch() {
  const vw = $('#viewer'); let g = null;
  const mid = (t) => ({ x: (t[0].clientX + t[1].clientX) / 2, y: (t[0].clientY + t[1].clientY) / 2, d: Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY) || 1 });
  vw.addEventListener('touchstart', (e) => {
    if (e.touches.length !== 2 || !S.info || !S.info.pages.includes(S.page)) return;
    const m = mid(e.touches); const sr = $('#stage').getBoundingClientRect(); const vr = vw.getBoundingClientRect();
    g = { ...m, z: curZ(), k: 1, dx: 0, dy: 0, ax: m.x - vr.left, ay: m.y - vr.top };
    $('#stage').style.transformOrigin = `${m.x - sr.left}px ${m.y - sr.top}px`;
  }, { passive: true });
  vw.addEventListener('touchmove', (e) => {
    if (!g || e.touches.length !== 2) return;
    e.preventDefault();
    const m = mid(e.touches); g.k = Math.max(0.3 / g.z, Math.min(4 / g.z, m.d / g.d)); g.dx = m.x - g.x; g.dy = m.y - g.y;
    $('#stage').style.transform = `translate(${g.dx}px,${g.dy}px) scale(${g.k})`;
  }, { passive: false });
  const end = () => {
    if (!g) return; const x = g; g = null; $('#stage').style.transform = '';
    if (Math.abs(x.k - 1) > 0.02) zoomTo(x.z * x.k, { x: x.ax, y: x.ay });
    vw.scrollLeft -= x.dx; vw.scrollTop -= x.dy;
  };
  vw.addEventListener('touchend', (e) => { if (e.touches.length < 2) end(); });
  vw.addEventListener('touchcancel', end);
  vw.addEventListener('gesturestart', (e) => e.preventDefault());
})();
function drawStage(resetScroll) {
  const i = S.info; const n = S.page; const st = $('#stage'); const vw = $('#viewer');
  $('.work .legend')?.remove();
  if (!i || !i.pages.includes(n)) { st.style.width = 'auto'; st.innerHTML = '<div class="nodata">펴기 전</div>'; return; }
  const PW = S.geom?.PW || 1980, SH = S.geom?.SH || 2800;
  const split = S.view === 'split';
  $('.edit').classList.toggle('wide', split);
  const w = Math.round(viewW());
  $('#zoomVal').textContent = Math.round(curZ() * 100) + '%';
  $$('#zoomBar .zb').forEach((b) => b.classList.toggle('on', b.dataset.zoom === S.zoom));
  const rendered = i.rendered.includes(n);
  const q = Math.min(2000, Math.ceil(w * (window.devicePixelRatio || 1) / 200) * 200);   // steps: a little zoom reuses the image
  const show = $('#showBlocks').checked; const sk = scanKind();
  const marks = () => {
    let s = '';
    for (const m of S.pyText.matchAll(/mask\(\s*\d+\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/g)) s += `<rect class="mk" x="${m[1]}" y="${m[2]}" width="${m[3] - m[1]}" height="${m[4] - m[2]}"></rect>`;
    for (const m of S.pyText.matchAll(/(?:rect|bogi)\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/g)) s += `<rect class="bx" x="${m[1]}" y="${m[2]}" width="${m[3] - m[1]}" height="${m[4] - m[2]}"></rect>`;
    return s;
  };
  const gd = () => (!$('#showGuides').checked || !S.guides ? '' : [...S.guides.left.map((x) => `<line class="gd" x1="${x}" x2="${x}" y1="0" y2="${SH}"></line>`),
    ...S.guides.right.map((x) => `<line class="gd r" x1="${x}" x2="${x}" y1="0" y2="${SH}"></line>`),
    ...S.guides.tabs.map((x) => `<line class="gd t" x1="${x}" x2="${x}" y1="0" y2="${SH}"></line>`)].join(''));
  const svg = () => `<svg viewBox="0 0 ${PW} ${SH}" preserveAspectRatio="none">${gd()}${show ? marks() + S.blocks.map((b, k) => {
    const [x0, x1, y0, y1] = b.box;
    return `<rect class="${b.ocr ? 'ocr' : ''} ${S.sel === k ? 'sel' : ''}" data-k="${k}" x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}"></rect>
      <text class="${b.ocr ? 'ocr' : ''}" x="${x0 + 8}" y="${y0 + 30}">${esc(b.name)}</text>`;
  }).join('') : ''}</svg>`;
  const pg = (kind, label, withSvg, top) => `<div class="pg ${withSvg ? 'left' : ''}" style="width:${w}px;aspect-ratio:${PW}/${SH}">${label ? `<span class="lbl">${label}</span>` : ''}
      <img src="${esc(img(kind, n, q))}" alt="">${top || ''}${withSvg ? svg() : ''}</div>`;
  const norender = '<div class="nodata">미리보기 없음</div>';
  if (S.view === 'scan') st.innerHTML = pg(sk, '', true);
  else if (S.view === 'render') st.innerHTML = rendered ? pg('render', '', true) : pg(sk, '', true, norender);
  else if (S.view === 'overlay') st.innerHTML = pg(sk, '', true, rendered ? `<img class="top" src="${esc(img('render', n, q))}" style="opacity:${$('#opacity').value / 100}" alt="">` : norender);
  else if (S.view === 'swipe') st.innerHTML = pg(sk, '', true, rendered ? `<img class="swipe" src="${esc(img('render', n, q))}" style="clip-path:inset(0 0 0 ${S.swipe}%)" alt=""><div class="handle" style="left:${S.swipe}%"><span class="l">원본</span><span class="r">결과</span></div>` : norender);
  else if (S.view === 'diff') {
    st.innerHTML = rendered ? pg('diff', '', true) : pg(sk, '', true, norender);
    if (rendered) $('.work').insertAdjacentHTML('beforeend', '<div class="legend"><span><i style="background:#b04a4a"></i>원본에만</span><span><i style="background:#3f4a5a"></i>결과에만</span></div>');
  } else st.innerHTML = `<div class="split">${pg(sk, '원본', true)}${rendered ? pg('render', '결과', false) : pg(sk, '결과 없음', false, norender)}</div>`;
  st.style.width = (split ? w * 2 + 12 : w) + 'px';
  $('#opacityCtl').hidden = S.view !== 'overlay';
  $$('#stage rect[data-k]').forEach((r) => (r.onclick = () => { if (!moved) selectBlock(+r.dataset.k, true); }));
  st.classList.toggle('drawing', S.tool !== 'view');
  if (resetScroll) vw.scrollTop = 0;
  wireDraw(PW, SH); wireSwipe();
}
function wireSwipe() {
  const h = $('#stage .handle'); if (!h) return;
  h.onpointerdown = (e) => {
    e.preventDefault(); e.stopPropagation(); const pgEl = h.parentElement;
    const mv = (ev) => {
      const r = pgEl.getBoundingClientRect(); S.swipe = Math.max(0, Math.min(100, (ev.clientX - r.left) / r.width * 100));
      h.style.left = S.swipe + '%'; pgEl.querySelector('img.swipe').style.clipPath = `inset(0 0 0 ${S.swipe}%)`;
    };
    const up = () => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); };
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
  };
}
/* pan: drag with the select tool (or hold Space); touch screens scroll natively */
let moved = false, spaceDown = false;
$('#viewer').addEventListener('mousedown', (e) => {
  if (e.button !== 0 && e.button !== 1) return;
  if (e.target.closest('.handle') || e.target.closest('.zoombar')) return;
  if (S.tool !== 'view' && !spaceDown && e.button === 0) return;
  const vw = $('#viewer'); const sx = e.clientX, sy = e.clientY, l0 = vw.scrollLeft, t0 = vw.scrollTop; moved = false;
  const mv = (ev) => {
    if (!moved && Math.hypot(ev.clientX - sx, ev.clientY - sy) < 4) return;
    moved = true; vw.classList.add('panning'); vw.scrollLeft = l0 - (ev.clientX - sx); vw.scrollTop = t0 - (ev.clientY - sy);
  };
  const up = () => { window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up); vw.classList.remove('panning'); setTimeout(() => (moved = false), 0); };
  window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
});
function wireDraw(PW, SH) {
  const pgEl = $('#stage .pg.left'); if (!pgEl) return;
  const toScan = (e) => { const r = pgEl.getBoundingClientRect(); return [Math.round((e.clientX - r.left) / r.width * PW), Math.round((e.clientY - r.top) / r.height * SH)]; };
  pgEl.onpointermove = (e) => { if (e.pointerType === 'mouse') { const [x, y] = toScan(e); $('#coord').textContent = `${x}, ${y}`; } };
  pgEl.onpointerleave = () => ($('#coord').textContent = '');
  pgEl.onpointerdown = (e) => {
    if (S.tool === 'view' || spaceDown || e.button !== 0 || !e.isPrimary) return;
    e.preventDefault(); e.stopPropagation(); const a = toScan(e); const svg = pgEl.querySelector('svg');
    try { pgEl.setPointerCapture(e.pointerId); } catch (err) { /* */ }
    const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect'); r.setAttribute('class', 'draw'); svg.append(r);
    const move = (ev) => { const b = toScan(ev); r.setAttribute('x', Math.min(a[0], b[0])); r.setAttribute('y', Math.min(a[1], b[1]));
      r.setAttribute('width', Math.abs(b[0] - a[0])); r.setAttribute('height', Math.abs(b[1] - a[1])); };
    const up = async (ev) => {
      pgEl.removeEventListener('pointermove', move); pgEl.removeEventListener('pointerup', up); pgEl.removeEventListener('pointercancel', up);
      const b = toScan(ev); const box = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
      if (ev.type === 'pointercancel' || box[2] - box[0] < 8 || box[3] - box[1] < 8) { r.remove(); return; }
      try {
        if (S.dirty) await save();
        await api(ex('/insert'), J('POST', { n: S.page, kind: S.tool, box }));
        toast({ mask: '가림 추가됨', rect: '박스 추가됨', block: '블록 추가됨' }[S.tool]);
        await loadFile(); drawStage();
      } catch (err) { r.remove(); fail(err); }
    };
    pgEl.addEventListener('pointermove', move); pgEl.addEventListener('pointerup', up); pgEl.addEventListener('pointercancel', up);
  };
}
const segPick = (sel, attr, val) => $$(sel + ' button').forEach((x) => x.classList.toggle('on', x.dataset[attr] === val));
function setView(v) { S.view = v; segPick('#viewMode', 'v', v); drawStage(); }
function setTool(t) {
  S.tool = t; segPick('#toolSeg', 't', t);
  if (t !== 'view' && !['scan', 'overlay'].includes(S.view)) { S.view = 'scan'; segPick('#viewMode', 'v', 'scan'); }
  drawStage();
  if (t !== 'view' && PHONE.matches) setVopts(false);
}
$$('#toolSeg button').forEach((b) => (b.onclick = () => setTool(b.dataset.t)));
$$('#viewMode button').forEach((b) => (b.onclick = () => setView(b.dataset.v)));
$$('#fileSeg button').forEach((b) => (b.onclick = async () => {
  try { if (S.dirty) await save(); } catch (e) { return fail(e); }
  S.file = b.dataset.f; segPick('#fileSeg', 'f', S.file); await loadFile().catch(fail);
}));
$('#opacity').oninput = () => { const t = $('#stage img.top'); if (t) t.style.opacity = $('#opacity').value / 100; };
$('#showBlocks').onchange = () => drawStage();
$('#showGuides').onchange = async () => { if ($('#showGuides').checked) S.guides = await api(ex(`/guides?n=${S.page}`)).catch(() => null); drawStage(); };
$('#cleanScan').onchange = () => drawStage();
let rz; window.addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { if (S.tab === 'edit' && S.cur) drawStage(); }, 120); });
function setSaved() {
  const s = $('#saveState'); s.textContent = S.dirty ? '저장 안 됨' : '저장됨'; s.classList.toggle('dirty', S.dirty);
  const m = $('#mSave'); if (m) { m.textContent = s.textContent; m.classList.toggle('dirty', S.dirty); }
}
async function save() {
  if (!S.cur || S.tab !== 'edit' && !S.dirty) return;
  const r = await api(ex(`/${S.file}/${S.page}`), J('PUT', { text: ED.get() }));
  S.dirty = false; setSaved();
  if (S.file === 'text') { S.blocks = r.blocks; S.allBlocks[S.page] = r.blocks; renderBlocks(); drawStage(); }
  else { S.pyText = ED.get(); drawStage(); }
  toast('저장됨');
}
async function preview() {
  try { await save(); setView('overlay'); if (PHONE.matches) setEdMode('view'); runStep('quick'); } catch (e) { fail(e); }
}
$('#saveBtn').onclick = () => save().catch(fail);
$('#previewBtn').onclick = preview;

/* find & replace across pages */
let findT;
$('#findQ').addEventListener('focus', () => { if ($('#findQ').value) { $('#findPop').hidden = false; syncScrim(); } });
$('#findQ').addEventListener('input', () => { clearTimeout(findT); findT = setTimeout(runFind, 220); });
$('#findQ').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); $('#findList li[data-n]')?.click(); } if (e.key === 'Escape') { $('#findPop').hidden = true; syncScrim(); e.target.blur(); } });
async function runFind() {
  const qv = $('#findQ').value; const pop = $('#findPop');
  if (!qv) { pop.hidden = true; syncScrim(); return; }
  if (S.dirty) await save().catch(fail);
  const res = await api(ex(`/search?q=${enc(qv)}`)).catch((e) => (fail(e), []));
  pop.hidden = false; syncScrim();
  $('#findList').innerHTML = res.slice(0, 200).map((r) => {
    const a = Math.max(0, r.col - 24); const t = r.text.slice(a, r.col) + '\u0000' + r.text.slice(r.col, r.col + qv.length) + '\u0001' + r.text.slice(r.col + qv.length, r.col + qv.length + 50);
    return `<li data-n="${r.n}" data-l="${r.line}" data-c="${r.col}"><span class="w">${r.n}쪽 ${r.line + 1}줄</span><span class="t">${esc(t).replace('\u0000', '<mark>').replace('\u0001', '</mark>')}</span></li>`;
  }).join('') || '<li class="none">결과 없음</li>';
  $('#replaceAll').textContent = res.length ? `${res.length}곳 바꾸기` : '모두 바꾸기';
  $$('#findList li[data-n]').forEach((li) => (li.onclick = async () => {
    if (S.file !== 'text') { S.file = 'text'; segPick('#fileSeg', 'f', 'text'); }
    pop.hidden = true; syncScrim(); await gotoPage(+li.dataset.n, { line: +li.dataset.l, col: +li.dataset.c, len: qv.length });
  }));
}
$('#replaceAll').onclick = async () => {
  const qv = $('#findQ').value; const rv = $('#findR').value; if (!qv) return;
  if (!(await ask({ title: '모두 바꾸기', text: `"${qv}" → "${rv}" · 모든 쪽 본문`, ok: '바꾸기' }))) return;
  try {
    if (S.dirty) await save();
    const r = await api(ex('/replace'), J('POST', { q: qv, r: rv })); toast(`${r.count}곳 바꿈`);
    S.allBlocks = await api(ex('/blocks')).catch(() => S.allBlocks); await loadFile(); runFind();
  } catch (e) { fail(e); }
};

/* ================================================================ QA */
async function renderQA() {
  const r = await api(ex('/qa'));
  const h = $('#qaHead');
  if (!r.head) h.innerHTML = `<span class="v dim">QA 전</span>${DEMO ? '' : '<button class="btn primary" id="qaBuild">PDF 만들기</button>'}`;
  else {
    const ok = r.head.startsWith('QA PASS'); const m = r.head.match(/fail (\d+), warn (\d+)/);
    h.innerHTML = `<span class="v ${ok ? '' : 'bad-t'}">${ok ? IC.check.replace('width="14" height="14"', 'width="20" height="20"') : ''}${ok ? 'QA 통과' : 'QA 실패'}</span><span class="d">실패 ${m ? m[1] : '?'} · 경고 ${m ? m[2] : '?'}</span>${DEMO ? '' : '<button class="btn" id="qaBuild">PDF 다시 만들기</button>'}`;
  }
  $('#qaBuild')?.addEventListener('click', () => runStep('build'));
  if ($('#qaBuild')) $('#qaBuild').disabled = running();
  const todo = [];
  for (const [n, blocks] of Object.entries(S.allBlocks)) for (const b of blocks) {
    if (b.ocr) todo.push([+n, b.name, '인식 초안', b.line]);
    if (b.todo) todo.push([+n, b.name, `빈 줄 ${b.todo}`, b.line]);
  }
  todo.sort((a, b) => a[0] - b[0]);
  $('#todoWrap').hidden = !todo.length;
  $('#todoList').innerHTML = todo.map(([n, b, msg, ln]) => `<tr><td class="k">${n}쪽 <span class="mono">${esc(b)}</span></td><td>${esc(msg)}</td><td class="go"><button class="link" data-go="${n}|${ln}|${esc(b)}">열기</button></td></tr>`).join('');
  $$('#todoList [data-go]').forEach((x) => (x.onclick = async () => {
    const [n, ln, b] = x.dataset.go.split('|'); S.file = 'text'; segPick('#fileSeg', 'f', 'text');
    await gotoPage(+n, { line: +ln }); const k = S.blocks.findIndex((q) => q.name === b); if (k >= 0) selectBlock(k, false);
  }));
  $('#qaWrap').hidden = !r.items.length;
  $('#qaItems').innerHTML = r.items.map((x) => `<tr><td class="lv ${esc(x.level)}">${esc(x.level)}</td><td>${esc(x.text)}</td></tr>`).join('');
  $('#qaLinesTitle').hidden = !r.lines;
  $('#qaLines').innerHTML = r.lines ? `<img src="${esc(img('qa_lines', 1, 1400))}" alt="차이 큰 줄">` : '';
  $('#fontfit').innerHTML = r.fontfit ? fontfitTable(r.fontfit) : '';
  renderTidy(r.tidy);
  $('#sheetTitle').hidden = !r.sheets.length;
  $('#sheets').innerHTML = r.sheets.map((f) => `<div class="pcard" style="--ar:auto"><div class="im" data-full="${esc(img('sheet:' + f, 1, 1800))}" style="aspect-ratio:auto"><img src="${esc(img('sheet:' + f, 1, 640))}" alt=""></div><div class="cap"><span class="f">${esc(f)}</span></div></div>`).join('');
  $$('#sheets .im').forEach((t) => (t.onclick = () => lightbox(t.dataset.full)));
}
function renderTidy(t) {
  $('#tidyWrap').hidden = !t;
  if (!t) return;
  $('#tidySum').textContent = `규칙 ${t.rules.length} · 고침 ${t.fixes.length} · 확인 ${t.warnings.length}`;
  const rows = [...t.warnings.map((w) => ({ ...w, lv: '확인' })), ...t.fixes.map((f) => ({ ...f, lv: '고침' }))].slice(0, 300);
  $('#tidyList').innerHTML = rows.map((x) => `<tr><td class="lv ${x.lv === '확인' ? 'WARN' : ''}">${x.lv}</td><td class="k">${x.page ? x.page + '쪽' : '전체'}</td>
      <td class="k">${esc(x.title)}</td><td>${x.lv === '확인' ? esc(x.note) : `<span class="mono">${esc(x.before.slice(0, 80))}</span> → <span class="mono">${esc(x.after.slice(0, 80))}</span>${x.note ? ` <span class="sub">${esc(x.note)}</span>` : ''}`}</td>
      <td class="go">${x.page && x.line ? `<button class="link" data-tl="${x.page}|${x.line - 1}">열기</button>` : ''}</td></tr>`).join('')
    || '<tr><td class="sub">없음</td></tr>';
  $$('#tidyList [data-tl]').forEach((b) => (b.onclick = () => { const [n, l] = b.dataset.tl.split('|'); S.file = 'text'; segPick('#fileSeg', 'f', 'text'); gotoPage(+n, { line: +l }); }));
}
function fontfitTable(ff) {
  const fonts = Object.keys(ff.overall).sort((a, b) => ff.overall[b] - ff.overall[a]);
  const norm = (v) => (v === 'body' ? 'batang' : v);
  const rows = Object.entries(ff.blocks).map(([blk, v]) => {
    const chg = v.best !== norm(v.now);
    return `<tr class="${chg ? 'chg' : ''}"><td>${esc(blk)}</td><td>${v.lines}</td>${fonts.map((f) => `<td class="${f === v.best ? 'best' : ''}">${(v.scores[f] ?? 0).toFixed(3)}</td>`).join('')}<td>${esc(norm(v.now))}</td><td>${chg ? esc(v.best) : '유지'}</td></tr>`;
  }).join('');
  return `<h3>글꼴 맞추기</h3><div class="ffwrap"><table class="tbl ff"><tr><th>블록</th><th>줄</th>${fonts.map((f) => `<th>${esc(f)}</th>`).join('')}<th>현재</th><th>제안</th></tr>${rows}</table></div>`;
}

/* ================================================================ output */
async function renderOut() {
  const r = await api(ex('/outputs'));
  const pdf = r.pdf[r.pdf.length - 1];
  $('#outBar').hidden = !pdf;
  $('#outBar').innerHTML = pdf ? `<span class="outname">${esc(pdf.replace(/^out\//, ''))}</span><span class="sub">${r.jpg.length}쪽</span><span class="grow"></span>
      ${DEMO ? '' : `<a class="btn" href="${esc(fileUrl(pdf))}" target="_blank" rel="noopener">열기</a><a class="btn" href="${esc(zipUrl())}">ZIP</a><a class="btn primary" href="${esc(fileUrl(pdf, 1))}">${IC.down}PDF 내려받기</a>`}` : '';
  if (S.outSel >= r.jpg.length) S.outSel = 0;
  $('#jpgThumbs').hidden = !r.jpg.length;
  const show = () => {
    const f = r.jpg[S.outSel];
    $('#outView').innerHTML = f ? `<img src="${esc(img('out:' + f, 1, 1500))}" alt="${esc(f)}">`
      : `<div class="out-empty"><b>PDF 없음</b>${DEMO ? '' : `<button class="btn primary" id="outBuild" ${running() ? 'disabled' : ''}>PDF 만들기</button>`}</div>`;
    $('#outBuild')?.addEventListener('click', () => runStep('build'));
    $$('#jpgThumbs .pcard').forEach((t, k) => t.classList.toggle('on', k === S.outSel));
  };
  $('#jpgThumbs').innerHTML = r.jpg.map((f, k) => `<div class="pcard" data-k="${k}" style="--ar:.707"><div class="im"><img loading="lazy" src="${esc(img('out:' + f, 1, 300))}" alt=""></div>
      <div class="cap"><b>${esc(f.replace(/^.*-(\d+)\.jpg$/, (m, d) => +d + '쪽'))}</b></div></div>`).join('');
  $$('#jpgThumbs .pcard').forEach((t) => (t.onclick = () => { S.outSel = +t.dataset.k; show(); }));
  show();
}

/* ================================================================ settings */
const ansSet = (a) => {
  if (a === undefined || a === null || a === '') return [];
  if (typeof a === 'number') return [a];
  return [...String(a)].map((c) => (CIRC.includes(c) ? CIRC.indexOf(c) + 1 : /\d/.test(c) ? +c : 0)).filter(Boolean);
};
const ansVal = (set) => (set.length === 0 ? '' : set.length === 1 ? set[0] : set.sort((a, b) => a - b).map((k) => CIRC[k - 1]).join(','));
function renderKey() {
  const N = Math.max(0, +$('#qCount').value || 0); const A = S.key.a, P = S.key.p;
  const style = $('#cfgStyle').value;
  $('#akey').innerHTML = Array.from({ length: N }, (_, i) => `<div class="aq" data-i="${i}"><span class="no">${i + 1}</span>
      ${[1, 2, 3, 4, 5].map((c) => `<button type="button" class="ch ${(A[i] || []).includes(c) ? 'on' : ''}" data-c="${c}" aria-label="${i + 1}번 ${c}">${style === 'circle' ? CIRC[c - 1] : c}</button>`).join('')}
      <input type="number" min="0" step="0.1" inputmode="decimal" value="${P[i] ?? ''}" aria-label="${i + 1}번 배점"><span class="pt">점</span></div>`).join('') || '<div class="none">문항 없음</div>';
  $$('#akey .aq').forEach((row) => {
    const i = +row.dataset.i;
    $$('.ch', row).forEach((b) => (b.onclick = () => {
      const s = new Set(A[i] || []); const c = +b.dataset.c; s.has(c) ? s.delete(c) : s.add(c); A[i] = [...s]; b.classList.toggle('on', s.has(c)); sumKey();
    }));
    $('input', row).oninput = (e) => { P[i] = e.target.value === '' ? null : +e.target.value; sumKey(); };
  });
  sumKey();
}
function sumKey() {
  const N = +$('#qCount').value || 0;
  const mc = S.key.p.slice(0, N).reduce((s, v) => s + (+v || 0), 0); const es = +$('#cfgEssayPts').value || 0;
  const tot = Math.round((mc + es) * 10) / 10; const unans = S.key.a.slice(0, N).filter((x) => !x || !x.length).length + Math.max(0, N - S.key.a.length);
  $('#pointSum').innerHTML = `선택형 <b>${Math.round(mc * 10) / 10}</b> + 서술형 <b>${es}</b> = <b class="${tot === 100 ? '' : 'warn-t'}">${tot}점</b>${unans ? ` · 정답 빈 문항 ${unans}` : ''}`;
}
$('#qCount').oninput = renderKey; $('#cfgStyle').onchange = renderKey; $('#cfgEssayPts').oninput = sumKey;
async function renderCfg() {
  const c = await api(ex('/config')); S.cfg = c;
  const f = $('#cfgForm');
  $('#cfgProfile').innerHTML = fmtOptions(c.profile, c.profile === 'auto');
  f.title.value = c.title || ''; f.school.value = c.school || ''; f.profile.value = c.profile || 'cnu-b4';
  $('#cfgProfile').title = profileDesc(c.profile);
  $('#profileAuto').hidden = !(c.profile_detected && c.profile_detected.profile === c.profile);
  if (c.profile_detected && c.profile_detected.reason) $('#profileAuto').title = c.profile_detected.reason;
  $('#profileRerun').hidden = true;
  $('#cfgStyle').value = c.answer_style || 'digit';
  S.key = { a: (c.answers || []).map(ansSet), p: (c.points || []).slice() };
  $('#qCount').value = Math.max((c.answers || []).length, (c.points || []).length);
  f.essay.value = (c.essay || []).map((e) => '## ' + e.title + '\n' + e.lines.join('\n')).join('\n');
  f.essay_points.value = c.essay_points ?? ''; f.answerpage.checked = !!S.info.answerpage;
  $('#cfgRaw').value = prettyJSON(c); renderKey();
}
$('#cfgProfile').onchange = (e) => {
  const v = e.target.value; e.target.title = profileDesc(v);
  $('#profileAuto').hidden = !(S.cfg && S.cfg.profile_detected && S.cfg.profile_detected.profile === v);
  $('#profileRerun').hidden = !(S.info && S.info.pages.length && S.cfg && v !== S.cfg.profile);
};
async function saveCfg() {
  const f = $('#cfgForm'); const c = { ...S.cfg }; const N = +$('#qCount').value || 0;
  c.title = f.title.value; c.school = f.school.value; c.profile = f.profile.value; c.answer_style = $('#cfgStyle').value;
  c.answers = Array.from({ length: N }, (_, i) => ansVal(S.key.a[i] || []));
  const pts = Array.from({ length: N }, (_, i) => S.key.p[i]); c.points = pts.every((v) => v === null || v === undefined || v === '') ? [] : pts.map((v) => +v || 0);
  c.essay = []; for (const ln of f.essay.value.split('\n')) { if (ln.startsWith('## ')) c.essay.push({ title: ln.slice(3).trim(), lines: [] }); else if (ln.trim() && c.essay.length) c.essay[c.essay.length - 1].lines.push(ln.replace(/\s+$/, '')); }
  c.essay_points = f.essay_points.value === '' ? 0 : +f.essay_points.value;
  const changed = S.cfg && c.profile !== S.cfg.profile;
  if (f.answerpage.checked !== !!S.info.answerpage) await api(ex('/answerpage'), J('POST', { on: f.answerpage.checked }));
  await api(ex('/config'), J('PUT', c)); $('#cfgState').textContent = '저장됨 ' + new Date().toLocaleTimeString();
  if (changed) { const n = noteGet(); n.frame = false; n.detected = ''; noteSet(n); }
  return changed;
}
$('#cfgForm').onsubmit = async (e) => {
  e.preventDefault();
  try {
    const changed = await saveCfg(); const exam = S.cur; await loadExams(exam);
    toast('설정 저장됨', changed && S.info && S.info.pages.length ? { action: { label: '다시 처리', fn: () => rerunAll(exam) } } : {});
  } catch (err) { fail(err); }
};
$('#profileRerun').onclick = async () => {
  try { await saveCfg(); const exam = S.cur; await loadExams(exam); await rerunAll(exam); } catch (err) { fail(err); }
};
$('#cfgRawSave').onclick = async () => {
  let c; try { c = JSON.parse($('#cfgRaw').value); } catch (e) { return toast('JSON 오류 · ' + e.message, { bad: true }); }
  try { await api(ex('/config'), J('PUT', c)); toast('저장됨'); await loadExams(S.cur); } catch (e) { fail(e); }
};
function prettyJSON(o) {
  return JSON.stringify(o, null, 2).replace(/\[\s*([^\[\]{}]*?)\s*\]/gs, (m, inner) => '[' + inner.split(/,\s*/).join(', ') + ']');
}

/* ================================================================ corners: 4 points on the photo (touch: drag with a magnifier) */
async function openCorners(n) {
  if (DEMO) return fail(new Local(LOCAL_ONLY));
  const src = S.sources.find((s) => s.n === n);
  if (!src || !src.w) return toast('원본 이미지 없음 · PDF는 펴기 먼저', { bad: true });
  let pts = [];
  const names = ['왼쪽 위', '오른쪽 위', '오른쪽 아래', '왼쪽 아래'];
  const anchor = S.geom?.anchor === 'paper' ? '종이' : '테두리';
  $('#cornerTitle').textContent = `${n}쪽 모서리`;
  const stage = $('#cornerStage'); const big = img('srcpage', n, 1600);
  stage.innerHTML = `<div class="wrap"><img src="${esc(big)}" alt=""><svg viewBox="0 0 ${src.w} ${src.h}" preserveAspectRatio="none"></svg></div><div class="loupe" hidden></div>`;
  const svg = stage.querySelector('svg'); const wrap = stage.querySelector('.wrap'); const lp = stage.querySelector('.loupe');
  const per = () => src.w / (wrap.clientWidth || src.w);                   // source px per screen px
  const draw = () => {
    const rr = 8 * per();
    svg.innerHTML = (pts.length > 1 ? `<polygon points="${pts.map((p) => p.join(',')).join(' ')}"></polygon>` : '')
      + pts.map((p, k) => `<circle data-k="${k}" cx="${p[0]}" cy="${p[1]}" r="${rr}"></circle><text x="${p[0] + rr * 1.5}" y="${p[1] - rr * 1.3}" style="font-size:${rr * 2.1}px">${k + 1}</text>`).join('');
    $('#cornerHint').textContent = pts.length < 4 ? `${anchor} ${names[pts.length]} · ${pts.length + 1}/4` : '끌어서 조정';
    $('#cornerSave').disabled = pts.length !== 4;
  };
  const toSrc = (e) => { const r = wrap.getBoundingClientRect(); return [Math.max(0, Math.min(src.w, (e.clientX - r.left) / r.width * src.w)), Math.max(0, Math.min(src.h, (e.clientY - r.top) / r.height * src.h))]; };
  const hit = (e) => { const q = toSrc(e); let k = -1, bd = (e.pointerType === 'mouse' ? 14 : 30) * per(); pts.forEach((p, i) => { const d = Math.hypot(p[0] - q[0], p[1] - q[1]); if (d < bd) { bd = d; k = i; } }); return k; };
  const loupe = (e) => {
    if (e.pointerType === 'mouse') return;
    const r = wrap.getBoundingClientRect(); const Z = 3, R = 66; const x = e.clientX - r.left, y = e.clientY - r.top;
    lp.hidden = false; lp.style.backgroundImage = `url("${big}")`; lp.style.backgroundSize = `${r.width * Z}px ${r.height * Z}px`;
    lp.style.backgroundPosition = `${R - x * Z}px ${R - y * Z}px`; lp.classList.toggle('r', e.clientX < innerWidth / 2);
  };
  let drag = -1;
  wrap.onpointerdown = (e) => {
    e.preventDefault(); const k = hit(e);
    if (k >= 0) drag = k; else if (pts.length < 4) { pts.push(toSrc(e)); drag = pts.length - 1; draw(); } else return;
    try { wrap.setPointerCapture(e.pointerId); } catch (err) { /* */ }
    loupe(e);
  };
  wrap.onpointermove = (e) => { if (drag < 0) return; pts[drag] = toSrc(e); draw(); loupe(e); };
  wrap.onpointerup = wrap.onpointercancel = () => { drag = -1; lp.hidden = true; };
  $('#cornerReset').onclick = () => { pts = []; draw(); };
  $('#cornerCancel').onclick = () => $('#cornerDlg').close();
  $('#cornerAuto').onclick = async () => {
    try { await api(ex('/corners'), J('PUT', { n, pts: null })); $('#cornerDlg').close(); runStep('rewarp', [n]); } catch (e) { fail(e); }
  };
  $('#cornerSave').onclick = async () => {
    try { await api(ex('/corners'), J('PUT', { n, pts: pts.map((p) => p.map((v) => Math.round(v * 10) / 10)) })); $('#cornerDlg').close(); runStep('rewarp', [n]); } catch (e) { fail(e); }
  };
  $('#cornerSave').disabled = true; $('#cornerHint').textContent = '';
  closeMenus(); $('#cornerDlg').showModal();                       // open at once; the saved points follow
  const im = wrap.querySelector('img'); im.onload = draw;
  try { const all = await api(ex('/corners')); pts = (all[String(n)] || []).map((p) => p.slice()); } catch (e) { fail(e); }
  draw();
}

/* ================================================================ new exam */
function openNew() {
  if (DEMO) return fail(new Local(LOCAL_ONLY));
  const d = $('#newDlg'); const f = $('#newForm'); f.reset(); f.name.dataset.auto = '1'; $('#newAdv').open = false;
  const last = store.get('ek.profile'); const def = last === 'auto' || S.profiles.some((p) => p.name === last) ? last : 'auto';
  $('#newProfile').innerHTML = fmtOptions(def, true); $('#newProfile').value = def; $('#newProfile').title = profileDesc(def);
  closeSide(); closeMenus(); d.showModal();
  if (PHONE.matches) $('#newTitle').blur();
}
const slug = (t) => t.trim().replace(/[^\w가-힣 .()\-]/g, '').replace(/\s+/g, '-').replace(/^[^\w가-힣]+/, '').slice(0, 60);
$('#newTitle').addEventListener('input', (e) => {
  const nm = $('#newName'); if (nm.dataset.auto !== '1') return;
  nm.value = slug(e.target.value);
});
$('#newName').addEventListener('input', (e) => (e.target.dataset.auto = '0'));
$('#newProfile').onchange = (e) => ($('#newProfile').title = profileDesc(e.target.value));
$('#newExamBtn').onclick = openNew; $('#emptyNew').onclick = openNew;
$('#newDlg').addEventListener('close', async () => {
  if ($('#newDlg').returnValue !== 'ok') return;
  const f = $('#newForm'); const title = f.title.value.trim();
  const have = new Set(S.exams.map((e) => e.name));
  let base = slug(f.name.value) || slug(title) || 'exam', name = base, k = 2;
  while (have.has(name)) name = `${base}-${k++}`;
  const profile = f.profile.value;
  try {
    let e;
    try { e = await api('exams', J('POST', { name, title, profile })); }
    catch (err) {                                   // an engine without format detection: start from the plain A4 format
      if (profile !== 'auto' || !/unknown profile|profile/i.test(err.message)) throw err;
      const half = await api(`exams/${enc(name)}/config`).catch(() => null);   // `ek new` may have made the folder already
      if (half) { await api(`exams/${enc(name)}/config`, J('PUT', { ...half, profile: 'a4-2col', title })); e = { name }; }
      else e = await api('exams', J('POST', { name, title, profile: 'a4-2col' }));
    }
    store.set('ek.profile', profile);              // the next new exam starts with the same format
    S.tab = 'src'; await loadExams(e.name); toast('시험 생성됨');
  } catch (err) { fail(err); }
});

/* ================================================================ engine in this browser: sample, backup */
async function trySample() {
  try {
    const have = new Set((await api('exams')).exams.map((x) => x.name));
    let name = '샘플-시험', k = 2; while (have.has(name)) name = `샘플-시험-${k++}`;
    await api('exams', J('POST', { name, title: '샘플 시험', profile: 'a4-2col' }));
    S.tab = 'src'; await loadExams(name);
    const b = await (await fetch('sample.jpg')).blob();
    await upload([new File([b], 'sample.jpg', { type: 'image/jpeg' })]);
    await runStep('auto');
  } catch (e) { fail(e); }
}
$('#emptySample').onclick = trySample;
$('#backupBtn').addEventListener('click', (e) => { if (!S.exams || !S.exams.length) { e.preventDefault(); toast('백업할 시험 없음'); } });
$('#restoreBtn').onclick = () => $('#restoreFile').click();
$('#restoreFile').onchange = async (e) => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  try {
    const r = await api('restore', { method: 'POST', body: f });
    await loadExams(r.added[0] || S.cur); toast(r.added.length ? `복원됨 · ${r.added.length}개` : '복원할 시험 없음');
  } catch (err) { fail(err); }
};
async function storeInfo() {
  try {
    const q = await navigator.storage.estimate();
    $('#storeInfo').textContent = `이 기기에 저장 · ${(q.usage / 1e6).toFixed(0)} MB`;
  } catch (e) { /* not available */ }
}

/* ================================================================ keyboard */
const typing = (e) => e.target.closest('input, textarea, select, .CodeMirror, [contenteditable]');
document.addEventListener('keydown', (e) => {
  const mod = e.ctrlKey || e.metaKey;
  if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); if (S.tab === 'edit') save().catch(fail); return; }
  if (mod && e.key === 'Enter' && S.tab === 'edit') { e.preventDefault(); preview(); return; }
  if (mod && e.shiftKey && e.key.toLowerCase() === 'f') { e.preventDefault(); if (S.tab !== 'edit') goTab('edit'); if (PHONE.matches) setEdMode('text'); setTimeout(() => $('#findQ').focus(), 50); return; }
  if (e.key === 'Escape') { closeMenus(); closeSide(); setVopts(false); if (PHONE.matches && $('#log').classList.contains('open')) setLog(false); }
  if (typing(e) || mod || e.altKey || document.querySelector('dialog[open]')) return;
  if (e.key === '?') { $('#keysDlg').showModal(); return; }
  if (e.key === '[') { setSide(!sideShown()); return; }
  if (S.tab !== 'edit') return;
  const pages = allPages(); const k = pages.indexOf(S.page);
  if ((e.key === 'ArrowRight' || e.key === 'PageDown') && k < pages.length - 1) { e.preventDefault(); gotoPage(pages[k + 1]); }
  else if ((e.key === 'ArrowLeft' || e.key === 'PageUp') && k > 0) { e.preventDefault(); gotoPage(pages[k - 1]); }
  else if (/^[1-6]$/.test(e.key)) setView(['scan', 'render', 'overlay', 'swipe', 'split', 'diff'][+e.key - 1]);
  else if (e.key === '+' || e.key === '=') zoomStep(1);
  else if (e.key === '-') zoomStep(-1);
  else if (e.key === '0') zoomTo('page');
  else if (e.key === ' ' && !spaceDown) { e.preventDefault(); spaceDown = true; $('#viewer').classList.add('pan'); }
});
document.addEventListener('keyup', (e) => { if (e.key === ' ') { spaceDown = false; $('#viewer').classList.remove('pan'); } });
window.addEventListener('beforeunload', (e) => { if (S.dirty && !DEMO) { e.preventDefault(); e.returnValue = ''; } });

/* ================================================================ accounts (ek ui --users) */
let signupMode = false;
function showLogin() {
  $('#loginView').hidden = false; setTimeout(() => $('#lgUser').focus(), 30);
}
function setSignup(on) {
  signupMode = on; $('#loginTitle').textContent = on ? '계정 만들기' : '로그인';
  $('#lgBtn').textContent = on ? '계정 만들기' : '로그인'; $('#lgSwitch').textContent = on ? '로그인으로' : '계정 만들기';
  $('#lgPw').autocomplete = on ? 'new-password' : 'current-password'; $('#lgErr').textContent = '';
}
$('#lgSwitch').onclick = () => setSignup(!signupMode);
$('#loginForm').onsubmit = async (e) => {
  e.preventDefault();
  const user = $('#lgUser').value.trim(), password = $('#lgPw').value;
  if (!user || !password) { $('#lgErr').textContent = '이름 · 비밀번호 필요'; return; }
  if (signupMode && password.length < 6) { $('#lgErr').textContent = '비밀번호 6자 이상'; return; }
  try {
    const r = await fetch(API + '/api/' + (signupMode ? 'signup' : 'login'), J('POST', { user, password }));
    const b = await r.json();
    if (!r.ok) { $('#lgErr').textContent = b.error || '로그인 실패'; return; }
    tok.set(b.token || '');
    location.reload();
  } catch (err) { $('#lgErr').textContent = err.message; }
};
$('#logoutBtn').onclick = async () => { await fetch(API + '/api/logout', { method: 'POST', headers: authH() }).catch(() => {}); tok.set(''); location.reload(); };

/* ================================================================ boot */
(async function boot() {
  place();
  if (window.EKLocal && !DEMO) {                          // engine in this browser (no server): start it first
    try { await window.EKLocal.start(); } catch (e) { return; }
    $('#localBox').hidden = false; $('#emptySample').hidden = false; $('#emptyNote').hidden = false; $('#rootInfo').hidden = true;
    storeInfo(); setInterval(storeInfo, 60000);
  } else if (!DEMO) $('#localBox').hidden = false;
  S.me = DEMO ? { users: false } : await api('me').catch(() => ({ users: false }));
  if (S.me.users) {
    if (!S.me.signup) $('#lgSwitch').hidden = true;
    if (!S.me.user) return showLogin();
    $('#userBox').hidden = false; $('#userName').textContent = S.me.user + ' 님';
    const k = 'ek.cur.' + S.me.user; const g = store.get; store.get = (key) => g(key === 'ek.cur' ? k : key);
    const st_ = store.set; store.set = (key, v) => st_(key === 'ek.cur' ? k : key, v);
  }
  S.profiles = await api('profiles');
  S.tab = store.get('ek.tab') || (DEMO && DEMO.tab) || 'src';
  const qs = new URLSearchParams(DEMO ? '' : location.search);
  if (DEMO && DEMO.exam) S.cur = DEMO.exam;
  if (qs.get('exam')) S.cur = qs.get('exam');
  if (qs.get('tab')) S.tab = qs.get('tab');
  if (qs.get('page')) S.page = +qs.get('page');
  if (qs.get('view')) S.view = qs.get('view');
  if (DEMO && DEMO.view && !store.get('ek.tab')) S.view = DEMO.view;
  segPick('#viewMode', 'v', S.view);
  await loadExams(S.cur);
  const jobs = await api('jobs'); const live = jobs.find((j) => j.running && j.exam === S.cur);
  if (live) { S.job = live; showJob(live); renderPipeline(); poll(live.id, 0); }
  // the phone closed the page during a job (it does that to pages in the background): start it again;
  // steps skip what is already done (straightened pages, layout drafts)
  else if (window.EKLocal) {
    let r = null; try { r = JSON.parse(store.get('ek.resume') || 'null'); } catch (e) { /* */ }
    if (r && Date.now() - r.t < 12 * 3600e3 && S.exams.some((x) => x.name === r.exam) && !jobs.some((j) => j.running)) {
      if (r.exam !== S.cur) await loadExams(r.exam);
      toast('중단된 작업 이어서 진행'); runStep(r.step, r.args || [], r.exam);
    } else localStorage.removeItem('ek.resume');
  }
})().catch(fail);
