// End-to-end UI test in real browsers.   usage: ek uitest [chromium firefox webkit]
// 1. builds a synthetic scanned-PDF exam with `ek selftest pdfscan` (gives a PDF + reviewed text)
// 2. starts `ek ui` on a temporary work folder
// 3. per browser: new exam -> upload PDF -> ★ 자동 (stops for review) -> paste reviewed text/layout in
//    the editor -> preview -> settings (answers, points, essay, answer page) -> build -> QA PASS ->
//    outputs (2 pages); fails on any page error / console error.  Screenshots in <work>/shots.
const { spawn, spawnSync } = require('child_process');
const fs = require('fs'), path = require('path'), os = require('os');
const KIT = path.dirname(__dirname);
const pw = require('./pw.js');
const EK = path.join(KIT, 'ek');
const ek = (args, opts) => process.platform === 'win32' ? [process.env.EK_BASH || 'bash', [EK.split(path.sep).join('/'), ...args], opts] : [EK, args, opts];
const want = process.argv.slice(2).length ? process.argv.slice(2) : ['chromium', 'firefox', 'webkit'];
const work = process.env.EK_UITEST_DIR ? (fs.mkdirSync(process.env.EK_UITEST_DIR, { recursive: true }), process.env.EK_UITEST_DIR) : fs.mkdtempSync(path.join(os.tmpdir(), 'examkit_uitest_'));
const port = 8800 + Math.floor(Math.random() * 100);

function log(...a) { console.log(...a); }
(async () => {
  log('[uitest] preparing synthetic exam …');
  const st = spawnSync(...ek(['selftest', 'pdfscan'], { env: { ...process.env, SELFTEST_DIR: path.join(work, 'st') }, encoding: 'utf8' }));
  const ST = path.join(work, 'st', 'pdfscan', 'run');
  if (!fs.existsSync(path.join(ST, 'src', '01.pdf'))) { log(st.stdout, st.stderr); throw new Error('selftest did not produce the sample PDF'); }
  const root = path.join(work, 'ui'); fs.mkdirSync(root); fs.mkdirSync(path.join(work, 'shots'));
  const srvLog = fs.openSync(path.join(work, 'server.log'), 'w');
  const srv = spawn(...ek(['ui', root, '--port', String(port)], { stdio: ['ignore', srvLog, srvLog] }));
  // wait until the UI server answers (cold Python start can take a while on CI machines)
  let up = false;
  for (let i = 0; i < 120 && !up; i++) {
    try { const r = await fetch(`http://127.0.0.1:${port}/api/profiles`); up = r.ok; } catch (e) { /* not yet */ }
    if (!up) await new Promise((r) => setTimeout(r, 500));
  }
  if (!up) { srv.kill(); throw new Error('UI server did not start: ' + (() => { try { return fs.readFileSync(path.join(work, 'server.log'), 'utf8'); } catch (e) { return ''; } })()); }
  const results = {};
  try {
    for (const br of want) {
      let b;
      try {
        b = br === 'chromium' ? await pw.chromium.launch({ executablePath: require('./chrome.js') }) : await pw[br].launch();
      } catch (e) { results[br] = 'SKIP (browser not installed: ' + e.message.split('\n')[0].slice(0, 80) + ')'; continue; }
      const p = await b.newPage({ viewport: { width: 1600, height: 960 } });
      const errs = [];
      p.on('pageerror', (e) => errs.push(e.message));
      p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errs.push(m.text()); });
      p.on('response', (r) => { if (r.status() >= 400) errs.push(`HTTP ${r.status()} ${decodeURIComponent(r.url()).replace(/^https?:\/\/[^/]+/, '')}`); });
      const pending = new Set();
      p.on('request', (r) => pending.add(r.url())); p.on('requestfinished', (r) => pending.delete(r.url())); p.on('requestfailed', (r) => pending.delete(r.url()));
      const shot = (n) => p.screenshot({ path: path.join(work, 'shots', `${br}-${n}.png`) });
      const waitJob = async (ms) => {
        await p.waitForTimeout(900);
        await p.waitForFunction(() => document.querySelector('#log').dataset.state !== 'run', null, { timeout: ms });
        await p.waitForTimeout(1500); return p.textContent('#logTitle');
      };
      try {
        await p.goto(`http://127.0.0.1:${port}/`, { waitUntil: 'domcontentloaded' });
        await p.waitForSelector('#examList li', { timeout: 60000 }); await p.waitForTimeout(500);
        await p.click('#newExamBtn');
        await p.click('#newAdv summary');                     // folder name: under its disclosure
        await p.fill('#newForm input[name=name]', 'uitest-' + br);
        await p.fill('#newForm input[name=title]', 'UI 테스트 ' + br);
        await p.selectOption('#newProfile', 'scan-a4');
        await p.click('#newForm button[value=ok]'); await p.waitForTimeout(1200);
        await p.setInputFiles('#fileSrc', path.join(ST, 'src', '01.pdf')); await p.waitForTimeout(1500); await shot(1);
        await p.click('#pipeline .step.auto');
        const a = await waitJob(300000); if (!/검수 필요|완료/.test(a)) throw new Error('auto: ' + a);
        await p.click('[data-tab=edit]'); await p.waitForTimeout(1500);
        const setCode = (t, m) => p.evaluate(([t_, m_]) => window.ekEditor.set(t_, m_, true), [t, m]);
        await setCode(fs.readFileSync(path.join(ST, 'c', 'p1.txt'), 'utf8'), 'text'); await p.click('#saveBtn'); await p.waitForTimeout(800);
        await p.click('#fileSeg [data-f=page]'); await p.waitForTimeout(800);
        await setCode(fs.readFileSync(path.join(ST, 'p1.py'), 'utf8'), 'page'); await p.click('#saveBtn'); await p.waitForTimeout(800);
        await p.click('#fileSeg [data-f=text]'); await p.waitForTimeout(800);
        await p.click('#previewBtn'); const q = await waitJob(120000); if (!/완료/.test(q)) throw new Error('preview: ' + q);
        await p.click('#viewMode [data-v=overlay]'); await p.waitForTimeout(1200); await shot(2);
        await p.click('[data-tab=cfg]'); await p.waitForTimeout(1000);
        await p.fill('#qCount', '4');
        const key = [[2, 3], [4, 4], [2, 3], [3, 2]];
        for (const [i, [a, pt]] of key.entries()) {
          await p.click(`#akey .aq[data-i="${i}"] .ch[data-c="${a}"]`); await p.fill(`#akey .aq[data-i="${i}"] input`, String(pt));
        }
        await p.selectOption('#cfgStyle', 'circle');
        await p.fill('#cfgForm [name=essay]', '## 서술형 1\n(1) $x=2$ 또는 $x=3$');
        await p.fill('#cfgForm [name=essay_points]', '88'); await p.check('#cfgForm [name=answerpage]');
        await p.click('#cfgForm button[type=submit]'); await p.waitForTimeout(1500);
        await p.click('#stepsBtn'); await p.click('#stepsMenu [data-step=build]'); const bl = await waitJob(400000); if (!/완료/.test(bl)) throw new Error('build: ' + bl);
        await p.click('[data-tab=qa]'); await p.waitForTimeout(1200); await shot(3);
        const head = (await p.textContent('#qaHead')).trim(); if (!head.includes('통과')) throw new Error('QA: ' + head);
        await p.click('[data-tab=out]'); await p.waitForTimeout(1500); await shot(4);
        const n = await p.$$eval('#jpgThumbs .pcard', (x) => x.length); if (n !== 2) throw new Error('expected 2 output pages, got ' + n);
        if (errs.length) throw new Error('browser errors: ' + errs.join(' | '));
        results[br] = 'PASS';
      } catch (e) {
        const toast = await p.textContent('#toast').catch(() => '');
        const logt = await p.textContent('#logBody').catch(() => '');
        results[br] = 'FAIL ' + e.message.split('\n')[0] + (pending.size ? ` | pending: ${[...pending].slice(0, 5).join(', ')}` : '') + (toast ? ` | 화면 알림: ${toast}` : '') + (errs.length ? ` | ${errs.join(' | ')}` : '')
          + (logt ? `\n--- job log ---\n${logt.slice(-1500)}` : '');
        await shot('fail');
      }
      await b.close();
    }
  } finally { srv.kill(); }
  for (const [k, v] of Object.entries(results)) log(`  ${k.padEnd(9)} ${v}`);
  if (Object.values(results).some((v) => v.startsWith('FAIL'))) {
    try { log('--- server log ---\n' + fs.readFileSync(path.join(work, 'server.log'), 'utf8').slice(-3000)); } catch (e) { /* */ }
  }
  const ok = Object.values(results).some((v) => v === 'PASS') && !Object.values(results).some((v) => v.startsWith('FAIL'));
  log(`UITEST ${ok ? 'PASS' : 'FAIL'}  (screenshots: ${path.join(work, 'shots')})`);
  process.exit(ok ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(1); });
