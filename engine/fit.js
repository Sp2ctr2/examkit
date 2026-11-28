// The fitting loop of `ek build`, in one Node process that keeps one Chromium for all renders
// (the shell loop started a browser per render):
//   all.py → raw render (r*.png, chars.json) → opt2.py → render → measure.py → 3 × (all.py → render → measure.py)
//   → all.py → final render + PDF (argv[2])
// Same steps, same order, same files; only the waiting is shorter:
//   * the first render shows the same exam.html as the raw render, so it runs while opt2.py fits the spacing;
//   * opt2.py, measure.py and all.py are started one step early (EK_GO): they read the scans while the
//     render / the previous measure.py is still running, then wait for "go" before reading that step's output.
// Prints what the shell loop printed: all.py's "[p…" lines (first and last run), opt2.py's summary line
// and the last line of each measure.py.   env: EXAM, EK_PY (python), PYTHONPATH (set by ek)
const { spawn } = require('child_process');
const fs = require('fs'), path = require('path');
const pages = require('./pages.js');
const E = process.env.EXAM, ENG = __dirname, PY = process.env.EK_PY || 'python3';
const PDF = process.argv[2];
// EK_LOWMEM=1 (a 512 MB server): no step starts early — one python step or one render at a time
const LOWMEM = process.env.EK_LOWMEM === '1';
// a re-typeset style (config.json "style", styles/styles.json): nothing is fitted to the scan — all.py
// (doc.json -> exam.html in the style), then the final render + PDF
const REFLOW = (() => {
  try {
    const s = JSON.parse(fs.readFileSync(path.join(E, 'config.json'), 'utf8')).style || 'original';
    const S = JSON.parse(fs.readFileSync(path.join(ENG, '..', 'styles', 'styles.json'), 'utf8'));
    return !!(S[s] && S[s].reflow);
  } catch (e) { return false; }
})();

class Fail extends Error { constructor(code) { super('exit ' + code); this.code = code; } }
const kids = new Set();                         // running python steps (stopped if the build fails)

// start an engine python script; out: 'inherit' | 'pipe' (stdout captured) | file descriptor.
// early: it prepares, then waits on stdin until go().  -> { go(): Promise<{code, out}> }
function py(script, out, early) {
  if (early && LOWMEM) { let r; return { go() { r = r || py(script, out, false); return r.go(); } }; }
  const env = { ...process.env }; delete env.EK_GO;
  if (early) env.EK_GO = '1';
  const c = spawn(PY, [path.join(ENG, script)], { stdio: [early ? 'pipe' : 'ignore', out, out === 'pipe' ? 'inherit' : out], env });
  kids.add(c); c.on('exit', () => kids.delete(c));
  const buf = [];
  if (out === 'pipe') c.stdout.on('data', (d) => buf.push(d));
  if (early) c.stdin.on('error', () => {});     // it may already have failed
  const done = new Promise((resolve, reject) => {
    c.on('error', reject);
    c.on('close', (code) => resolve({ code: code === null ? 1 : code, out: Buffer.concat(buf).toString() }));
  });
  done.catch(() => {});
  return { go() { if (early) c.stdin.end('go\n'); return done; } };
}

// all.py > all.log 2>&1   (failure: show the log, stop);  go(show): show = grep '^\[p' all.log
function allpy(early) {
  if (early && LOWMEM) { let r; return { go(show) { r = r || allpy(false); return r.go(show); } }; }
  const log = path.join(E, 'all.log');
  const fd = fs.openSync(log, 'w');
  let r;
  try { r = py('all.py', fd, early); } finally { fs.closeSync(fd); }      // the child has its own copy
  return { async go(show) {
    const res = await r.go();
    const txt = fs.readFileSync(log, 'utf8');
    if (res.code) { process.stdout.write(txt); throw new Fail(1); }
    if (show) for (const l of txt.split('\n').slice(0, txt.endsWith('\n') ? -1 : undefined)) if (l.startsWith('[p') || l.startsWith('[reflow]')) process.stdout.write(l + '\n');
  } };
}

// measure.py | tail -1   (its exit status is not checked, as in the shell loop)
function measure() {
  const r = py('measure.py', 'pipe', true);
  return { async go() {
    const s = (await r.go()).out, ls = s.split('\n');
    if (s.endsWith('\n')) ls.pop();
    if (ls.length) process.stdout.write(ls[ls.length - 1] + (s.endsWith('\n') ? '\n' : ''));
  } };
}

(async () => {
  const launching = pages.launch();
  launching.catch(() => {});                    // reported where it is awaited
  let browser;
  try {
    if (REFLOW) {
      await allpy(false).go(true);
      browser = await launching;
      if (PDF) fs.mkdirSync(path.dirname(PDF), { recursive: true });
      await pages.render(browser, E, '', PDF);
      return;
    }
    await allpy(false).go(true);
    const fitting = py('opt2.py', 'inherit', true);          // reads the scans while the raw render runs
    browser = await launching;
    await pages.raw(browser, E);
    const opt = fitting.go();
    if (LOWMEM) await opt;
    let m = measure();
    await pages.render(browser, E);
    const o = await opt;
    if (o.code) throw new Fail(o.code);
    for (let i = 0; i < 4; i++) {
      const a = allpy(true);                    // reads the scans while measure.py runs
      await m.go();
      await a.go(i === 3);
      if (i === 3) break;
      m = measure();                            // reads the scans while the page renders
      await pages.render(browser, E);
    }
    if (PDF) fs.mkdirSync(path.dirname(PDF), { recursive: true });
    await pages.render(browser, E, '', PDF);
  } catch (e) {
    if (!(e instanceof Fail)) console.error(e);
    process.exitCode = e instanceof Fail ? e.code : 1;
    for (const c of kids) { try { c.kill(); } catch (_) { /* gone */ } }
  } finally {
    if (!browser) browser = await launching.catch(() => null);
    if (browser) await browser.close().catch(() => {});
  }
})();
