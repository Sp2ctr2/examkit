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
const LOCAL_ONLY = '미리보기 페이지에서는 실행되지 않습니다. 내 컴퓨터에서 ek ui 로 실행하세요.';
async function api(path, opt = {}) {
  if (DEMO) return demoApi(path, opt);
  const r = await fetch(API + '/api/' + path, { ...opt, headers: authH(opt.headers || {}) });
  const ct = r.headers.get('content-type') || '';
  const body = ct.includes('json') ? await r.json() : await r.text();
  if (r.status === 401 && body && body.login) { showLogin(); throw new Local('로그인이 필요합니다'); }
  if (!r.ok) throw new Error((body && body.error) || r.statusText);
  return body;
}
const demoMem = {};
async function demoGet(p) {
  if (demoMem[p]) return JSON.parse(JSON.stringify(demoMem[p]));
  const f = DEMO.map[p]; if (!f) throw new Error('미리보기에 없는 자료입니다');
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
const S = { exams: [], cur: null, info: null, tab: 'src', page: 1, view: 'scan', zoom: 'fit', file: 'text', blocks: [], allBlocks: {},
  geom: null, dirty: false, sel: null, job: null, bust: Date.now(), profiles: [], tool: 'view', pyText: '', sources: [], outSel: 0,
  srcView: 'scan', swipe: 50, filter: '' };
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

/* ================================================================ ui helpers */
function toast(msg, o = {}) {
  const t = $('#toast'); $('#toastText').textContent = msg; t.className = 'toast on' + (o.bad ? ' bad' : '');
  const a = $('#toastAct'); a.hidden = !o.action;
  if (o.action) { a.textContent = o.action.label; a.onclick = () => { t.className = 'toast'; o.action.fn(); }; }
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.className = 'toast'), o.action ? 6500 : o.bad ? 5200 : 2400);
}
const fail = (e) => toast(e.message, { bad: !(e instanceof Local) });
function ask({ title, text = '', value = null, ok = '확인', danger = false }) {
  const d = $('#askDlg'); $('#askTitle').textContent = title; $('#askText').textContent = text; $('#askText').hidden = !text;
  const inp = $('#askInput'); inp.hidden = value === null; if (value !== null) inp.value = value;
  const b = $('#askOk'); b.textContent = ok; b.className = 'btn ' + (danger ? 'primary danger-fill' : 'primary');
  d.returnValue = ''; d.showModal(); if (value !== null) { inp.focus(); inp.select(); }
  return new Promise((res) => d.addEventListener('close', () => res(d.returnValue === 'ok' ? (value === null ? true : inp.value.trim()) : null), { once: true }));
}
function lightbox(src) {
  const d = Object.assign(document.createElement('div'), { className: 'lightbox' });
  d.innerHTML = `<img src="${esc(src)}" alt="">`; d.onclick = () => d.remove(); document.body.append(d);
}
function menuToggle(btn, pop) {
  btn.addEventListener('click', (e) => {
    e.stopPropagation(); const open = pop.hidden; closeMenus(); pop.hidden = !open; btn.setAttribute('aria-expanded', String(open));
  });
}
function closeMenus() {
  $$('.menu-pop').forEach((m) => { if (!m.closest('.find')) m.hidden = true; });
  $$('[aria-haspopup]').forEach((b) => b.setAttribute('aria-expanded', 'false'));
  $('.ctxmenu')?.remove();
}
document.addEventListener('click', (e) => {
  if (!e.target.closest('.menu') && !e.target.closest('.ctxmenu')) closeMenus();
  if (!e.target.closest('.find')) $('#findPop').hidden = true;
});
function ctxMenu(x, y, items) {
  closeMenus();
  const m = Object.assign(document.createElement('div'), { className: 'menu-pop ctxmenu' });
  m.innerHTML = items.map((it, k) => (it === '-' ? '<hr>' : `<button class="mi ${it.danger ? 'danger' : ''}" data-k="${k}">${esc(it.label)}</button>`)).join('');
  document.body.append(m);
  m.style.left = Math.min(x, innerWidth - m.offsetWidth - 8) + 'px'; m.style.top = Math.min(y, innerHeight - m.offsetHeight - 8) + 'px';
  $$('.mi', m).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); m.remove(); items[+b.dataset.k].fn(); }));
}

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
    cm = CodeMirror.fromTextArea(ta, { lineNumbers: true, theme: 'ek', mode: 'examkit', tabSize: 4, indentUnit: 4, lineWrapping: false,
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
        cm.setSelection({ line: ln, ch: col }, end); cm.scrollIntoView({ line: ln, ch: 0 }, 120); cm.focus();
      } else {
        const L = ta.value.split('\n'); const pos = L.slice(0, ln).join('\n').length + (ln ? 1 : 0);
        ta.focus(); ta.setSelectionRange(pos + col, pos + (len === null ? L[ln].length : col + len));
        ta.scrollTop = Math.max(0, ln * parseFloat(getComputedStyle(ta).lineHeight) - 60);
      }
    },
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
  else { S.info = null; $('#examHead').innerHTML = ''; renderPipeline(); }
}
function statusParts(e) {
  const c = [];
  if (e.running.length) c.push('<span>처리 중</span>');
  if (e.qa) c.push(e.qa.startsWith('QA PASS') ? '<span class="ok-t">QA 통과</span>' : '<span class="bad-t">QA 실패</span>');
  if (e.todo.ocr) c.push(`<span class="warn-t">검수 ${e.todo.ocr}</span>`);
  if (e.todo.rows + e.todo.ocrfail) c.push(`<span class="warn-t">미입력 ${e.todo.rows + e.todo.ocrfail}</span>`);
  return c;
}
function renderExamList() {
  const f = S.filter.trim().toLowerCase();
  const list = S.exams.filter((e) => !f || (e.title + ' ' + e.name).toLowerCase().includes(f));
  $('#examList').innerHTML = list.map((e) => `
    <li data-n="${esc(e.name)}" class="${e.name === S.cur ? 'on' : ''}" title="${esc(e.name)}">
      <span class="nm">${esc(e.title || e.name)}</span>
      <span class="meta">${[`${e.pages.length || e.src.length}쪽`, ...statusParts(e)].join(' · ')}</span>
      <button class="more" aria-label="시험 메뉴" title="메뉴">⋯</button>
    </li>`).join('') || `<li class="empty-li">${S.exams.length ? '검색 결과가 없습니다' : '아직 시험이 없습니다'}</li>`;
  $$('#examList li[data-n]').forEach((li) => {
    li.onclick = () => selectExam(li.dataset.n).catch(fail);
    const menu = (x, y) => examMenu(li.dataset.n, x, y);
    li.querySelector('.more').onclick = (e) => { e.stopPropagation(); const r = e.target.getBoundingClientRect(); menu(r.left, r.bottom + 4); };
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
  try { const c = await api(`exams/${enc(name)}/config`); c.title = t; await api(`exams/${enc(name)}/config`, J('PUT', c)); await loadExams(S.cur); toast('제목을 바꿨습니다'); } catch (err) { fail(err); }
}
async function dupExam(name) {
  try { const r = await api(`exams/${enc(name)}/duplicate`, J('POST', {})); await loadExams(r.name); toast('복제했습니다'); } catch (err) { fail(err); }
}
async function delExam(name, title) {
  const txt = window.EKLocal ? `"${title || name}"을(를) 이 기기에서 완전히 지웁니다. 필요하면 먼저 메뉴의 전체 백업을 받으세요.`
    : `"${title || name}"을(를) 휴지통(.trash 폴더)으로 옮깁니다.`;
  if (!(await ask({ title: '시험 삭제', text: txt, ok: '삭제', danger: true }))) return;
  try { await api(`exams/${enc(name)}`, { method: 'DELETE' }); if (S.cur === name) S.cur = null; await loadExams(); toast('삭제했습니다'); } catch (err) { fail(err); }
}
async function selectExam(name, keep) {
  if (S.dirty && name !== S.cur && !(await ask({ title: '저장하지 않은 편집', text: '버리고 다른 시험으로 이동할까요?', ok: '버리기', danger: true }))) return;
  if (name !== S.cur) S.dirty = false;
  S.cur = name; store.set('ek.cur', name);
  [S.info, S.geom, S.sources, S.allBlocks] = await Promise.all([
    api(ex()), api(ex('/geom')).catch(() => null), api(ex('/sources')).catch(() => []), api(ex('/blocks')).catch(() => ({}))]);
  if (!keep || !allPages().includes(S.page)) S.page = S.info.pages[0] || S.info.pyfiles[0] || 1;
  $('#emptyState').classList.remove('on');
  renderExamList(); renderHead(); renderPipeline(); await renderTab();
}
function renderHead() {
  const i = S.info; if (!i) return;
  const p = S.profiles.find((x) => x.name === i.profile);
  const meta = [i.profile, i.pages.length ? `${i.pages.length}쪽` : '', ...statusParts(i)].filter(Boolean).join(' · ');
  $('#examHead').innerHTML = `<button class="t" id="titleBtn" title="제목 바꾸기">${esc(i.title || i.name)}</button><span class="m" title="${esc(p?.desc || '')}">${meta}</span>`;
  $('#titleBtn').onclick = () => (DEMO ? fail(new Local(LOCAL_ONLY)) : renameExam(i.name, i.title));
  const todo = i.todo.ocr + i.todo.rows + i.todo.ocrfail;
  $('[data-tab=edit]').innerHTML = '편집' + (todo ? `<span class="n">${todo}</span>` : '');
}
function renderPipeline() {
  const i = S.info; const run = S.job && S.job.running;
  $('#stepsMenu').innerHTML = STEPS.map((s) => {
    const done = i && s.done(i);
    return `<button class="step" role="menuitem" data-step="${s.step}" ${!i || run ? 'disabled' : ''}>${s.label}<span class="s ${done ? 'done' : ''}">${done ? '완료' : ''}</span></button>`;
  }).join('') + '<hr>' + EXTRA.map((s) => `<button class="step" role="menuitem" data-step="${s.step}" ${!i || run ? 'disabled' : ''}>${s.label}</button>`).join('');
  $('#autoBtn').disabled = !i || !!run; $('#stepsBtn').disabled = !i; $('#exportBtn').disabled = !i;
  $$('#stepsMenu .step').forEach((b) => (b.onclick = () => { closeMenus(); runStep(b.dataset.step); }));
  const pdf = i && i.pdf;
  $('#exportMenu').innerHTML = DEMO ? `<div class="menu-h">${LOCAL_ONLY}</div>` : `
    <a class="mi" ${pdf ? `href="${esc(fileUrl(pdf, 1))}"` : 'aria-disabled="true"'}>PDF 내려받기</a>
    <a class="mi" ${pdf ? `href="${esc(fileUrl(pdf))}" target="_blank" rel="noopener"` : 'aria-disabled="true"'}>PDF 새 창에서 열기</a>
    <a class="mi" ${pdf ? `href="${API}/api/${ex('/zip')}?t=${S.bust}${tq()}"` : 'aria-disabled="true"'}>PDF와 쪽 이미지 (ZIP)</a>
    ${pdf ? '' : '<div class="menu-h">PDF를 만들면 내려받을 수 있습니다</div>'}`;
}
menuToggle($('#stepsBtn'), $('#stepsMenu'));
menuToggle($('#exportBtn'), $('#exportMenu'));
$('#autoBtn').onclick = () => runStep('auto');

/* ================================================================ jobs */
async function runStep(step, args = []) {
  if (!S.cur) return;
  try {
    if (S.upP) { toast('업로드가 끝나면 시작합니다'); await S.upP; }
    if (S.dirty) await save();
    const j = await api(ex('/run'), J('POST', { step, args }));
    S.job = j; showJob(j); renderPipeline(); poll(j.id, 0);
  } catch (e) { fail(e); }
}
async function poll(id, since) {
  let j;
  try { j = await api(`jobs/${id}?since=${since}`); } catch (e) { return; }
  const body = $('#logBody'); if (since === 0) body.textContent = '';
  body.textContent += j.log; body.scrollTop = body.scrollHeight;
  S.job = j; showJob(j);
  if (j.running) return setTimeout(() => poll(id, j.size), 600);
  renderPipeline();
  const t = stepLabel(j.step);
  if (j.code === 0) toast(`${t} 완료`, j.step === 'build' || j.step === 'auto' ? { action: { label: '결과 보기', fn: () => goTab('out') } } : {});
  else if (j.code === 2) toast('검수할 곳이 있습니다', { action: { label: '검수하기', fn: () => goTab('qa') } });
  else if (j.code === 3) toast('일부 쪽을 펴지 못했습니다', { bad: true, action: { label: '원본 보기', fn: () => goTab('src') } });
  else if (j.code !== null) toast(`${t} 실패`, { bad: true, action: { label: '기록 보기', fn: () => setLog(true) } });
  S.bust = Date.now();
  await loadExams(S.cur);
}
function showJob(j) {
  const st = j.running ? 'run' : j.code === 0 ? 'ok' : j.code === 2 ? 'review' : 'bad';
  $('#log').dataset.state = st;
  const word = j.running ? '실행 중' : j.code === 0 ? '완료' : j.code === 2 ? '검수 필요' : `실패 (${j.code})`;
  const sec = Math.round((j.end || Date.now() / 1000) - j.start);
  const mmss = `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
  $('#logTitle').textContent = `${stepLabel(j.step)} ${word}`;
  $('#logMeta').textContent = `${mmss} · ${j.cmd}`;
  $('#job').hidden = !j.running;
  $('#jobText').textContent = `${stepLabel(j.step)} · ${mmss}`;
}
$('#jobStop').onclick = async () => {
  if (!S.job) return;
  try { await api(`jobs/${S.job.id}/stop`, { method: 'POST' }); toast('중지했습니다'); } catch (e) { fail(e); }
};
function setLog(on) {
  $('#log').classList.toggle('open', on); $('#logHead').setAttribute('aria-expanded', String(on));
  $('#logToggle').textContent = on ? '접기' : '펼치기';
  if (on) loadHistory();
  if (S.tab === 'edit' && S.cur) requestAnimationFrame(drawStage);
}
$('#logHead').onclick = () => setLog(!$('#log').classList.contains('open'));
async function loadHistory() {
  if (!S.cur) return;
  const jobs = await api(`jobs?exam=${enc(S.cur)}`).catch(() => []);
  $('#logHist').innerHTML = jobs.map((j) => {
    const sec = Math.round((j.end || Date.now() / 1000) - j.start);
    return `<li data-id="${j.id}" class="${S.job && S.job.id === j.id ? 'on' : ''}"><span>${esc(stepLabel(j.step))}</span><span class="c ${j.running ? '' : j.code === 0 ? 'ok-t' : j.code === 2 ? 'warn-t' : 'bad-t'}">${j.running ? '실행 중' : j.code === 0 ? sec + '초' : j.code === 2 ? '검수' : '실패'}</span></li>`;
  }).join('') || '<li class="c">기록이 없습니다</li>';
  $$('#logHist li[data-id]').forEach((li) => (li.onclick = async () => {
    const j = await api(`jobs/${li.dataset.id}?since=0`); $('#logBody').textContent = j.log;
    $$('#logHist li').forEach((x) => x.classList.toggle('on', x === li));
  }));
}

/* ================================================================ tabs */
function goTab(t) { S.tab = t; store.set('ek.tab', t); renderTab().catch(fail); }
async function renderTab() {
  $$('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === S.tab));
  $$('.panel').forEach((p) => p.classList.toggle('on', p.id === 'tab-' + S.tab));
  if (!S.cur || !S.info) return;
  if (S.tab === 'src') renderSrc();
  if (S.tab === 'edit') await renderEdit();
  if (S.tab === 'qa') await renderQA();
  if (S.tab === 'out') await renderOut();
  if (S.tab === 'cfg') await renderCfg();
}
$$('#tabs button').forEach((b) => (b.onclick = () => goTab(b.dataset.tab)));

/* ================================================================ source */
function renderSrc() {
  const i = S.info;
  const srcN = S.sources.length ? S.sources.map((s) => s.n) : i.pages;
  const tried = i.pages.length > 0;
  $$('#srcView button').forEach((b) => b.classList.toggle('on', b.dataset.s === S.srcView));
  $('#pageGrid').innerHTML = srcN.map((n) => {
    const s = S.sources.find((x) => x.n === n) || {};
    const fname = (s.path || '').replace(/^src\//, '').replace(/^\.pdf\//, '');
    const straight = i.pages.includes(n);
    const showScan = S.srcView === 'scan' && straight;
    const sar = showScan ? ar() : s.w ? `${s.w}/${s.h}` : '.75';
    const im = showScan ? `<img loading="lazy" src="${esc(img('scanc', n, 360))}" alt="">`
      : S.srcView === 'photo' || !tried ? (s.w ? `<img loading="lazy" src="${esc(img('srcpage', n, 360))}" alt="">` : '<div class="ph">PDF</div>')
        : '<div class="ph bad">펴지 못했습니다<br>모서리를 지정하세요</div>';
    return `<div class="pcard" data-n="${n}" style="--ar:${sar}">
      <div class="im" data-full="${esc(showScan ? img('scanc', n, 1600) : s.w ? img('srcpage', n, 1600) : '')}">${im}</div>
      <div class="cap"><b>${n}쪽</b><span class="f" title="${esc(fname)}">${esc(fname)}</span></div>
      <div class="acts">${straight ? `<button data-edit="${n}">편집</button>` : ''}<button data-corner="${n}">모서리</button></div></div>`;
  }).join('') + (i.src.length ? '' : '<div class="empty-grid">사진이나 PDF를 끌어다 놓으세요</div>');
  $$('#pageGrid .im').forEach((t) => (t.onclick = () => t.dataset.full && lightbox(t.dataset.full)));
  $$('#pageGrid [data-corner]').forEach((a) => (a.onclick = (e) => { e.stopPropagation(); openCorners(+a.dataset.corner).catch(fail); }));
  $$('#pageGrid [data-edit]').forEach((a) => (a.onclick = (e) => { e.stopPropagation(); S.page = +a.dataset.edit; goTab('edit'); }));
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
  if (!S.cur) return toast('먼저 시험을 만들거나 고르세요', { bad: true });
  if (DEMO) return fail(new Local(LOCAL_ONLY));
  let n = 0, i = 0;
  for (let f of files) {
    toast(`올리는 중 ${++i}/${files.length} · ${f.name}`);
    try {
      if (window.EKLocal) f = await window.EKLocal.prepareFile(f);      // in-browser engine: HEIC -> JPEG, huge photos scaled
      const r = await fetch(`${API}/api/exams/${enc(S.cur)}/upload`, { method: 'POST', headers: authH({ 'X-Filename': enc(f.name) }), body: f });
      if (!r.ok) throw new Error((await r.json()).error);
      n++;
    } catch (e) { toast(`${f.name}: ${e.message}`, { bad: true }); }
  }
  S.bust = Date.now(); await loadExams(S.cur);
  if (n) toast(`${n}개 파일을 추가했습니다`, { action: { label: '자동 처리', fn: () => runStep('auto') } });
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
  $('#cleanCtl').hidden = !!DEMO;
  S.guides = $('#showGuides').checked ? await api(ex(`/guides?n=${S.page}`)).catch(() => null) : null;
  await loadFile(); drawStage(true);
}
async function gotoPage(n, line) {
  if (n !== S.page && S.dirty && !(await ask({ title: '저장하지 않은 편집', text: '저장할까요?', ok: '저장' }))) { S.dirty = false; }
  else if (n !== S.page && S.dirty) await save();
  S.dirty = false; S.page = n; S.sel = null;
  if (S.tab !== 'edit') { S.tab = 'edit'; await renderTab(); } else await renderEdit();
  if (line !== undefined) ED.select(line.line, line.col, line.len);
}
async function loadFile() {
  const [t, p] = await Promise.all([api(ex(`/text/${S.page}`)).catch(() => ({ text: '', blocks: [] })), api(ex(`/page/${S.page}`)).catch(() => ({ text: '' }))]);
  ED.set(S.file === 'text' ? t.text : p.text, S.file); S.dirty = false; setSaved();
  S.blocks = t.blocks; S.pyText = p.text;
  renderBlocks(); requestAnimationFrame(ED.refresh);
}
function renderBlocks() {
  $('#blockList').innerHTML = S.blocks.map((b, k) => `<span class="blk ${b.ocr ? 'ocr' : ''} ${S.sel === k ? 'on' : ''}" data-k="${k}" title="x ${b.box[0]}–${b.box[1]} · y ${b.box[2]}–${b.box[3]}${b.opts.font ? ' · ' + b.opts.font : ''}">
      <b>${esc(b.name)}</b>${b.n}줄${b.todo ? ` <span class="todo">미입력 ${b.todo}</span>` : ''}
      ${b.ocr ? `<button class="rv" data-b="${esc(b.name)}" title="원본과 대조를 마쳤으면 누르세요">검수 완료</button>` : ''}</span>`).join('');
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
  if (scroll) { const r = $('#stage rect.sel'); if (r) r.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' }); }
}
ED.onCursor(() => {
  if (S.file !== 'text') return;
  const ln = ED.line(); let k = -1; S.blocks.forEach((b, i) => { if (b.line <= ln) k = i; });
  if (k >= 0 && k !== S.sel) { S.sel = k; renderBlocks(); drawStage(); }
});
ED.onChange(() => { S.dirty = true; setSaved(); });

/* viewer */
const ZSTEPS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 2.5, 3, 4];
function viewW() {
  const vw = $('#viewer'); const split = S.view === 'split';
  const PW = S.geom?.PW || 1980, SH = S.geom?.SH || 2800;
  const fitW = split ? (vw.clientWidth - 44) / 2 : vw.clientWidth - 32;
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
const curZ = () => { const vw = $('#viewer'); const split = S.view === 'split'; return viewW() / ((split ? (vw.clientWidth - 44) / 2 : vw.clientWidth - 32)); };
function zoomStep(dir) { const z = curZ(); const nz = dir > 0 ? ZSTEPS.find((s) => s > z + 0.01) || 4 : [...ZSTEPS].reverse().find((s) => s < z - 0.01) || 0.5; zoomTo(nz); }
$$('#zoomBar [data-zoom]').forEach((b) => (b.onclick = () => { const z = b.dataset.zoom; if (z === '+') zoomStep(1); else if (z === '-') zoomStep(-1); else zoomTo(z); }));
$('#viewer').addEventListener('wheel', (e) => {
  if (!(e.ctrlKey || e.metaKey)) return;
  e.preventDefault(); const r = $('#viewer').getBoundingClientRect();
  zoomTo(Math.min(4, Math.max(0.3, curZ() * (e.deltaY < 0 ? 1.12 : 1 / 1.12))), { x: e.clientX - r.left, y: e.clientY - r.top });
}, { passive: false });
function drawStage(resetScroll) {
  const i = S.info; const n = S.page; const st = $('#stage'); const vw = $('#viewer');
  $('.work .legend')?.remove();
  if (!i || !i.pages.includes(n)) { st.style.width = 'auto'; st.innerHTML = '<div class="nodata">이 쪽은 아직 펴지 않았습니다</div>'; return; }
  const PW = S.geom?.PW || 1980, SH = S.geom?.SH || 2800;
  const split = S.view === 'split';
  $('.edit').classList.toggle('wide', split);
  const w = Math.round(viewW());
  $('#zoomVal').textContent = Math.round(curZ() * 100) + '%';
  $$('#zoomBar .zb').forEach((b) => b.classList.toggle('on', b.dataset.zoom === S.zoom));
  const rendered = i.rendered.includes(n);
  const q = Math.min(2000, Math.round(w * (window.devicePixelRatio || 1)));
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
  const norender = '<div class="nodata">미리보기를 아직 만들지 않았습니다</div>';
  if (S.view === 'scan') st.innerHTML = pg(sk, '', true);
  else if (S.view === 'render') st.innerHTML = rendered ? pg('render', '', true) : pg(sk, '', true, norender);
  else if (S.view === 'overlay') st.innerHTML = pg(sk, '', true, rendered ? `<img class="top" src="${esc(img('render', n, q))}" style="opacity:${$('#opacity').value / 100}" alt="">` : norender);
  else if (S.view === 'swipe') st.innerHTML = pg(sk, '', true, rendered ? `<img class="swipe" src="${esc(img('render', n, q))}" style="clip-path:inset(0 0 0 ${S.swipe}%)" alt=""><div class="handle" style="left:${S.swipe}%"><span class="l">원본</span><span class="r">결과</span></div>` : norender);
  else if (S.view === 'diff') {
    st.innerHTML = rendered ? pg('diff', '', true) : pg(sk, '', true, norender);
    if (rendered) $('.work').insertAdjacentHTML('beforeend', '<div class="legend"><span><i style="background:#b04a4a"></i>원본에만 있음</span><span><i style="background:#3f4a5a"></i>결과에만 있음</span></div>');
  } else st.innerHTML = `<div class="split">${pg(sk, '원본', true)}${rendered ? pg('render', '결과', false) : pg(sk, '결과 없음', false, norender)}</div>`;
  st.style.width = (split ? w * 2 + 12 : w) + 'px';
  $('#opacityCtl').hidden = S.view !== 'overlay';
  $$('#stage rect[data-k]').forEach((r) => (r.onclick = (e) => { if (!moved) selectBlock(+r.dataset.k, true); }));
  st.classList.toggle('drawing', S.tool !== 'view');
  if (resetScroll) vw.scrollTop = 0;
  wireDraw(PW, SH); wireSwipe();
}
function wireSwipe() {
  const h = $('#stage .handle'); if (!h) return;
  h.style.touchAction = 'none';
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
/* pan: drag with the select tool (or hold Space) */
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
  pgEl.onmousemove = (e) => { const [x, y] = toScan(e); $('#coord').textContent = `${x}, ${y}`; };
  pgEl.onmouseleave = () => ($('#coord').textContent = '');
  pgEl.onmousedown = (e) => {
    if (S.tool === 'view' || spaceDown || e.button !== 0) return;
    e.preventDefault(); e.stopPropagation(); const a = toScan(e); const svg = pgEl.querySelector('svg');
    const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect'); r.setAttribute('class', 'draw'); svg.append(r);
    const move = (ev) => { const b = toScan(ev); r.setAttribute('x', Math.min(a[0], b[0])); r.setAttribute('y', Math.min(a[1], b[1]));
      r.setAttribute('width', Math.abs(b[0] - a[0])); r.setAttribute('height', Math.abs(b[1] - a[1])); };
    const up = async (ev) => {
      window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up);
      const b = toScan(ev); const box = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
      if (box[2] - box[0] < 8 || box[3] - box[1] < 8) { r.remove(); return; }
      try {
        if (S.dirty) await save();
        const res = await api(ex('/insert'), J('POST', { n: S.page, kind: S.tool, box }));
        toast({ mask: '손글씨 가림 추가', rect: '박스 추가', block: '텍스트 블록 추가' }[S.tool] + ' · ' + res.msg);
        await loadFile(); drawStage();
      } catch (err) { r.remove(); fail(err); }
    };
    window.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
  };
}
const segPick = (sel, attr, val) => $$(sel + ' button').forEach((x) => x.classList.toggle('on', x.dataset[attr] === val));
function setView(v) { S.view = v; segPick('#viewMode', 'v', v); drawStage(); }
function setTool(t) {
  S.tool = t; segPick('#toolSeg', 't', t);
  if (t !== 'view' && !['scan', 'overlay'].includes(S.view)) { S.view = 'scan'; segPick('#viewMode', 'v', 'scan'); }
  drawStage();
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
function setSaved() { const s = $('#saveState'); s.textContent = S.dirty ? '저장 안 됨' : '저장됨'; s.classList.toggle('dirty', S.dirty); }
async function save() {
  if (!S.cur || S.tab !== 'edit' && !S.dirty) return;
  const r = await api(ex(`/${S.file}/${S.page}`), J('PUT', { text: ED.get() }));
  S.dirty = false; setSaved();
  if (S.file === 'text') { S.blocks = r.blocks; S.allBlocks[S.page] = r.blocks; renderBlocks(); drawStage(); }
  else { S.pyText = ED.get(); drawStage(); }
  toast('저장했습니다');
}
async function preview() {
  try { await save(); setView('overlay'); runStep('quick'); } catch (e) { fail(e); }
}
$('#saveBtn').onclick = () => save().catch(fail);
$('#previewBtn').onclick = preview;

/* find & replace across pages */
let findT;
$('#findQ').addEventListener('focus', () => { if ($('#findQ').value) $('#findPop').hidden = false; });
$('#findQ').addEventListener('input', () => { clearTimeout(findT); findT = setTimeout(runFind, 220); });
$('#findQ').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); $('#findList li[data-n]')?.click(); } if (e.key === 'Escape') { $('#findPop').hidden = true; e.target.blur(); } });
async function runFind() {
  const qv = $('#findQ').value; const pop = $('#findPop');
  if (!qv) { pop.hidden = true; return; }
  if (S.dirty) await save().catch(fail);
  const res = await api(ex(`/search?q=${enc(qv)}`)).catch((e) => (fail(e), []));
  pop.hidden = false;
  $('#findList').innerHTML = res.slice(0, 200).map((r) => {
    const a = Math.max(0, r.col - 24); const t = r.text.slice(a, r.col) + '\u0000' + r.text.slice(r.col, r.col + qv.length) + '\u0001' + r.text.slice(r.col + qv.length, r.col + qv.length + 50);
    return `<li data-n="${r.n}" data-l="${r.line}" data-c="${r.col}"><span class="w">${r.n}쪽 ${r.line + 1}줄</span><span class="t">${esc(t).replace('\u0000', '<mark>').replace('\u0001', '</mark>')}</span></li>`;
  }).join('') || '<li class="none">찾은 내용이 없습니다</li>';
  $('#replaceAll').textContent = res.length ? `${res.length}곳 모두 바꾸기` : '모두 바꾸기';
  $$('#findList li[data-n]').forEach((li) => (li.onclick = async () => {
    if (S.file !== 'text') { S.file = 'text'; segPick('#fileSeg', 'f', 'text'); }
    pop.hidden = true; await gotoPage(+li.dataset.n, { line: +li.dataset.l, col: +li.dataset.c, len: qv.length });
  }));
}
$('#replaceAll').onclick = async () => {
  const qv = $('#findQ').value; const rv = $('#findR').value; if (!qv) return;
  if (!(await ask({ title: '모두 바꾸기', text: `"${qv}" → "${rv}" (모든 쪽 본문)`, ok: '바꾸기' }))) return;
  try {
    if (S.dirty) await save();
    const r = await api(ex('/replace'), J('POST', { q: qv, r: rv })); toast(`${r.count}곳을 바꿨습니다`);
    S.allBlocks = await api(ex('/blocks')).catch(() => S.allBlocks); await loadFile(); runFind();
  } catch (e) { fail(e); }
};

/* ================================================================ QA */
async function renderQA() {
  const r = await api(ex('/qa'));
  const h = $('#qaHead');
  if (!r.head) h.innerHTML = '<span class="v" style="color:var(--text-3)">QA 전</span><span class="d">PDF를 만들면 원본과 줄 단위로 대조합니다</span>';
  else {
    const ok = r.head.startsWith('QA PASS'); const m = r.head.match(/fail (\d+), warn (\d+)/);
    h.innerHTML = `<span class="v ${ok ? 'ok-t' : 'bad-t'}">${ok ? 'QA 통과' : 'QA 실패'}</span><span class="d">실패 ${m ? m[1] : '?'} · 경고 ${m ? m[2] : '?'}</span>`;
  }
  const todo = [];
  for (const [n, blocks] of Object.entries(S.allBlocks)) for (const b of blocks) {
    if (b.ocr) todo.push([+n, b.name, '글자 인식 초안', b.line]);
    if (b.todo) todo.push([+n, b.name, `채우지 않은 줄 ${b.todo}개`, b.line]);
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
  $('#qaLines').innerHTML = r.lines ? `<img src="${esc(img('qa_lines', 1, 1400))}" alt="원본과 가장 다른 줄">` : '';
  $('#fontfit').innerHTML = r.fontfit ? fontfitTable(r.fontfit) : '';
  renderTidy(r.tidy);
  $('#sheetTitle').hidden = !r.sheets.length;
  $('#sheets').innerHTML = r.sheets.map((f) => `<div class="pcard" style="--ar:auto"><div class="im" data-full="${esc(img('sheet:' + f, 1, 1800))}" style="aspect-ratio:auto"><img src="${esc(img('sheet:' + f, 1, 640))}" alt=""></div><div class="cap"><span class="f">${esc(f)}</span></div></div>`).join('');
  $$('#sheets .im').forEach((t) => (t.onclick = () => lightbox(t.dataset.full)));
}
function renderTidy(t) {
  $('#tidyWrap').hidden = !t;
  if (!t) return;
  $('#tidySum').textContent = `규칙 ${t.rules.length}개 · 고침 ${t.fixes.length} · 확인 ${t.warnings.length}`;
  const rows = [...t.warnings.map((w) => ({ ...w, lv: '확인' })), ...t.fixes.map((f) => ({ ...f, lv: '고침' }))].slice(0, 300);
  $('#tidyList').innerHTML = rows.map((x) => `<tr><td class="lv ${x.lv === '확인' ? 'WARN' : ''}">${x.lv}</td><td class="k">${x.page ? x.page + '쪽' : '전체'}</td>
      <td class="k">${esc(x.title)}</td><td>${x.lv === '확인' ? esc(x.note) : `<span class="mono">${esc(x.before.slice(0, 80))}</span> → <span class="mono">${esc(x.after.slice(0, 80))}</span>${x.note ? ` <span class="sub">${esc(x.note)}</span>` : ''}`}</td>
      <td class="go">${x.page && x.line ? `<button class="link" data-tl="${x.page}|${x.line - 1}">열기</button>` : ''}</td></tr>`).join('')
    || '<tr><td class="sub">고칠 곳이 없습니다</td></tr>';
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
  $('#outBar').innerHTML = pdf ? `<span class="outname">${esc(pdf.replace(/^out\//, ''))}</span><span class="sub">${r.jpg.length}쪽</span><span class="grow"></span>
      ${DEMO ? '' : `<a class="btn" href="${esc(fileUrl(pdf))}" target="_blank" rel="noopener">새 창에서 열기</a><a class="btn" href="${API}/api/${ex('/zip')}?t=${S.bust}${tq()}">ZIP</a><a class="btn primary" href="${esc(fileUrl(pdf, 1))}">PDF 내려받기</a>`}`
    : '<span class="sub">아직 PDF가 없습니다</span><span class="grow"></span><button class="btn primary" id="outBuild">PDF 만들기</button>';
  $('#outBuild')?.addEventListener('click', () => runStep('build'));
  if (S.outSel >= r.jpg.length) S.outSel = 0;
  const show = () => {
    const f = r.jpg[S.outSel];
    $('#outView').innerHTML = f ? `<img src="${esc(img('out:' + f, 1, 1500))}" alt="${esc(f)}">` : '';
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
      <input type="number" min="0" step="0.1" value="${P[i] ?? ''}" aria-label="${i + 1}번 배점"><span class="pt">점</span></div>`).join('') || '<div class="none">문항 수를 입력하세요</div>';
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
  $('#pointSum').innerHTML = `선택형 <b>${Math.round(mc * 10) / 10}점</b> + 서술형 <b>${es}점</b> = <b class="${tot === 100 ? '' : 'warn-t'}">${tot}점</b>${unans ? ` · 정답 비어 있음 ${unans}문항` : ''}`;
}
$('#qCount').oninput = renderKey; $('#cfgStyle').onchange = renderKey; $('#cfgEssayPts').oninput = sumKey;
async function renderCfg() {
  const c = await api(ex('/config')); S.cfg = c;
  const f = $('#cfgForm');
  $('#cfgProfile').innerHTML = S.profiles.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join('');
  f.title.value = c.title || ''; f.school.value = c.school || ''; f.profile.value = c.profile || 'cnu-b4';
  $('#cfgStyle').value = c.answer_style || 'digit';
  S.key = { a: (c.answers || []).map(ansSet), p: (c.points || []).slice() };
  $('#qCount').value = Math.max((c.answers || []).length, (c.points || []).length);
  f.essay.value = (c.essay || []).map((e) => '## ' + e.title + '\n' + e.lines.join('\n')).join('\n');
  f.essay_points.value = c.essay_points ?? ''; f.answerpage.checked = !!S.info.answerpage;
  $('#profileDesc').textContent = S.profiles.find((p) => p.name === f.profile.value)?.desc || '';
  $('#cfgRaw').value = prettyJSON(c); renderKey();
}
$('#cfgProfile').onchange = (e) => ($('#profileDesc').textContent = S.profiles.find((p) => p.name === e.target.value)?.desc || '');
$('#cfgForm').onsubmit = async (e) => {
  e.preventDefault(); const f = e.target; const c = { ...S.cfg }; const N = +$('#qCount').value || 0;
  c.title = f.title.value; c.school = f.school.value; c.profile = f.profile.value; c.answer_style = $('#cfgStyle').value;
  c.answers = Array.from({ length: N }, (_, i) => ansVal(S.key.a[i] || []));
  const pts = Array.from({ length: N }, (_, i) => S.key.p[i]); c.points = pts.every((v) => v === null || v === undefined || v === '') ? [] : pts.map((v) => +v || 0);
  c.essay = []; for (const ln of f.essay.value.split('\n')) { if (ln.startsWith('## ')) c.essay.push({ title: ln.slice(3).trim(), lines: [] }); else if (ln.trim() && c.essay.length) c.essay[c.essay.length - 1].lines.push(ln.replace(/\s+$/, '')); }
  c.essay_points = f.essay_points.value === '' ? 0 : +f.essay_points.value;
  try {
    if (f.answerpage.checked !== !!S.info.answerpage) await api(ex('/answerpage'), J('POST', { on: f.answerpage.checked }));
    await api(ex('/config'), J('PUT', c)); $('#cfgState').textContent = '저장됨 ' + new Date().toLocaleTimeString();
    toast('설정을 저장했습니다'); await loadExams(S.cur);
  } catch (err) { fail(err); }
};
$('#cfgRawSave').onclick = async () => {
  let c; try { c = JSON.parse($('#cfgRaw').value); } catch (e) { return toast('JSON 문법 오류: ' + e.message, { bad: true }); }
  try { await api(ex('/config'), J('PUT', c)); toast('config.json 저장'); await loadExams(S.cur); } catch (e) { fail(e); }
};
function prettyJSON(o) {
  return JSON.stringify(o, null, 2).replace(/\[\s*([^\[\]{}]*?)\s*\]/gs, (m, inner) => '[' + inner.split(/,\s*/).join(', ') + ']');
}

/* ================================================================ corners */
async function openCorners(n) {
  if (DEMO) return fail(new Local(LOCAL_ONLY));
  const src = S.sources.find((s) => s.n === n);
  if (!src || !src.w) return toast('원본 이미지를 찾을 수 없습니다. PDF는 먼저 펴기를 한 번 실행하세요', { bad: true });
  const all = await api(ex('/corners'));
  let pts = (all[String(n)] || []).map((p) => p.slice());
  const names = ['왼쪽 위', '오른쪽 위', '오른쪽 아래', '왼쪽 아래'];
  const anchor = S.geom?.anchor === 'paper' ? '종이' : '인쇄된 테두리';
  $('#cornerTitle').textContent = `${n}쪽 모서리`;
  const stage = $('#cornerStage');
  stage.innerHTML = `<div class="wrap"><img src="${esc(img('srcpage', n, 1600))}" alt=""><svg viewBox="0 0 ${src.w} ${src.h}" preserveAspectRatio="none"></svg></div>`;
  const svg = stage.querySelector('svg'); const wrap = stage.querySelector('.wrap');
  const draw = () => {
    const rr = Math.max(src.w, src.h) / 150;
    svg.innerHTML = (pts.length > 1 ? `<polygon points="${pts.map((p) => p.join(',')).join(' ')}"></polygon>` : '')
      + pts.map((p, k) => `<circle data-k="${k}" cx="${p[0]}" cy="${p[1]}" r="${rr}"></circle><text x="${p[0] + rr * 1.4}" y="${p[1] - rr * 1.2}" style="font-size:${rr * 2.2}px">${k + 1}</text>`).join('');
    $('#cornerHint').textContent = pts.length < 4 ? `${anchor}의 ${names[pts.length]} (${pts.length}/4)` : '점을 끌어서 맞추세요';
    $('#cornerSave').disabled = pts.length !== 4;
  };
  const toSrc = (e) => { const r = wrap.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * src.w, (e.clientY - r.top) / r.height * src.h]; };
  let drag = -1;
  wrap.onmousedown = (e) => {
    const k = e.target.dataset?.k; e.preventDefault();
    if (k !== undefined) { drag = +k; return; }
    if (pts.length < 4) { pts.push(toSrc(e)); draw(); }
  };
  window.onmousemove = (e) => { if (drag >= 0) { pts[drag] = toSrc(e); draw(); } };
  window.onmouseup = () => (drag = -1);
  $('#cornerReset').onclick = () => { pts = []; draw(); };
  $('#cornerCancel').onclick = () => $('#cornerDlg').close();
  $('#cornerAuto').onclick = async () => {
    try { await api(ex('/corners'), J('PUT', { n, pts: null })); $('#cornerDlg').close(); runStep('rewarp', [n]); } catch (e) { fail(e); }
  };
  $('#cornerSave').onclick = async () => {
    try { await api(ex('/corners'), J('PUT', { n, pts })); $('#cornerDlg').close(); runStep('rewarp', [n]); } catch (e) { fail(e); }
  };
  draw(); $('#cornerDlg').showModal();
}
$('#cornerDlg').addEventListener('close', () => { window.onmousemove = null; window.onmouseup = null; });

/* ================================================================ new exam */
function openNew() {
  if (DEMO) return fail(new Local(LOCAL_ONLY));
  const d = $('#newDlg'); const f = $('#newForm'); f.reset(); f.name.dataset.auto = '1';
  const last = store.get('ek.profile'); const def = S.profiles.some((p) => p.name === last) ? last : 'a4-2col';
  const label = (p) => (p.desc || p.name).split(/[:(—]/)[0].trim().slice(0, 40);
  $('#newProfile').innerHTML = S.profiles.map((p) => `<option value="${esc(p.name)}" ${p.name === def ? 'selected' : ''}>${esc(label(p))} · ${esc(p.name)}</option>`).join('');
  $('#newProfileDesc').textContent = S.profiles.find((p) => p.name === def)?.desc || '';
  d.showModal();
}
$('#newTitle').addEventListener('input', (e) => {
  const nm = $('#newName'); if (nm.dataset.auto !== '1') return;
  nm.value = e.target.value.trim().replace(/[^\w가-힣 .()\-]/g, '').replace(/\s+/g, '-').slice(0, 60);
});
$('#newName').addEventListener('input', (e) => (e.target.dataset.auto = '0'));
$('#newProfile').onchange = (e) => ($('#newProfileDesc').textContent = S.profiles.find((p) => p.name === e.target.value)?.desc || '');
$('#newExamBtn').onclick = openNew; $('#emptyNew').onclick = openNew;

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
$('#backupBtn').addEventListener('click', (e) => { if (!S.exams || !S.exams.length) { e.preventDefault(); toast('백업할 시험이 없습니다'); } });
$('#restoreBtn').onclick = () => $('#restoreFile').click();
$('#restoreFile').onchange = async (e) => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  try {
    const r = await api('restore', { method: 'POST', body: f });
    await loadExams(r.added[0] || S.cur); toast(r.added.length ? `${r.added.length}개 시험을 복원했습니다` : '복원할 시험이 없습니다');
  } catch (err) { fail(err); }
};
async function storeInfo() {
  try {
    const q = await navigator.storage.estimate();
    $('#storeInfo').textContent = `이 기기의 브라우저에 저장 · ${(q.usage / 1e6).toFixed(0)} MB 사용`;
  } catch (e) { /* not available */ }
}
$('#newDlg').addEventListener('close', async () => {
  if ($('#newDlg').returnValue !== 'ok') return;
  const f = $('#newForm');
  try {
    const e = await api('exams', J('POST', { name: f.name.value.trim(), title: f.title.value.trim(), profile: f.profile.value }));
    store.set('ek.profile', f.profile.value);                 // the next new exam starts with the same format
    S.tab = 'src'; await loadExams(e.name); toast('새 시험을 만들었습니다. 사진이나 PDF를 끌어다 놓으세요');
  } catch (err) { fail(err); }
});

function setSide(open) {
  document.body.classList.toggle('noside', !open); store.set('ek.side', open ? '1' : '0');
  if (S.tab === 'edit' && S.cur) requestAnimationFrame(() => drawStage());
}
$('#sideBtn').onclick = () => setSide(document.body.classList.contains('noside'));
setSide(store.get('ek.side') !== '0');

/* ================================================================ keyboard */
const typing = (e) => e.target.closest('input, textarea, select, .CodeMirror, [contenteditable]');
document.addEventListener('keydown', (e) => {
  const mod = e.ctrlKey || e.metaKey;
  if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); if (S.tab === 'edit') save().catch(fail); return; }
  if (mod && e.key === 'Enter' && S.tab === 'edit') { e.preventDefault(); preview(); return; }
  if (mod && e.shiftKey && e.key.toLowerCase() === 'f') { e.preventDefault(); if (S.tab !== 'edit') goTab('edit'); setTimeout(() => $('#findQ').focus(), 50); return; }
  if (e.key === 'Escape') closeMenus();
  if (typing(e) || mod || e.altKey || document.querySelector('dialog[open]')) return;
  if (e.key === '?') { $('#keysDlg').showModal(); return; }
  if (e.key === '[') { setSide(document.body.classList.contains('noside')); return; }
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
  if (!user || !password) { $('#lgErr').textContent = '이름과 비밀번호를 입력하세요'; return; }
  if (signupMode && password.length < 6) { $('#lgErr').textContent = '비밀번호는 6자 이상'; return; }
  try {
    const r = await fetch(API + '/api/' + (signupMode ? 'signup' : 'login'), J('POST', { user, password }));
    const b = await r.json();
    if (!r.ok) { $('#lgErr').textContent = b.error || '실패했습니다'; return; }
    tok.set(b.token || '');
    location.reload();
  } catch (err) { $('#lgErr').textContent = err.message; }
};
$('#logoutBtn').onclick = async () => { await fetch(API + '/api/logout', { method: 'POST', headers: authH() }).catch(() => {}); tok.set(''); location.reload(); };

/* ================================================================ boot */
(async function boot() {
  if (window.EKLocal && !DEMO) {                          // engine in this browser (no server): start it first
    try { await window.EKLocal.start(); } catch (e) { return; }
    $('#localBox').hidden = false; $('#emptySample').hidden = false; $('#emptyNote').hidden = false;
    storeInfo(); setInterval(storeInfo, 60000);
  } else if (!DEMO) $('#localBox').hidden = false;
  S.me = DEMO ? { users: false } : await api('me').catch(() => ({ users: false }));
  if (S.me.users) {
    if (!S.me.signup) $('#lgSwitch').hidden = true;
    if (!S.me.user) return showLogin();
    $('#userBox').hidden = false; $('#userName').textContent = S.me.user + ' 님';
    const k = 'ek.cur.' + S.me.user; const g = store.get; store.get = (key) => g(key === 'ek.cur' ? k : key);
    const st = store.set; store.set = (key, v) => st(key === 'ek.cur' ? k : key, v);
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
})().catch(fail);
