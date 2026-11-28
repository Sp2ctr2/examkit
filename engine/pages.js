// Render exam.html in Chromium (Playwright): page images + line geometry.  Shared by raw.js, render.js
// and fit.js (the build loop, which keeps one browser for all of its renders).
//   raw(browser, E)              r{i}.png + chars.json  (exam.html#raw: letter/word spacing 0, glyph positions)
//   render(browser, E, nums, pdf) m{n}.png + boxes.json (+ PDF)
// Every render gets fresh browser contexts (own renderers: nothing cached from an earlier render).
// Chromium captures one page image at a time per tab, so the pages are captured by a few copies of the
// page side by side (EK_RENDER_TABS, default 2 with 4+ CPUs; 1 = one tab), the PDF by one more.
const { chromium } = require('./pw.js');
const fs = require('fs'), path = require('path'), url = require('url'), os = require('os');

function tabs(E) {
  const n = (fs.readFileSync(path.join(E, 'exam.html'), 'utf8').match(/<section class="page">/g) || []).length;
  const want = parseInt(process.env.EK_RENDER_TABS || '', 10) || (process.env.EK_LOWMEM === '1' ? 1 : os.cpus().length >= 4 ? 2 : 1);
  return Math.max(1, Math.min(want, n));
}

// --disable-dev-shm-usage: Docker gives /dev/shm only 64 MB; EK_CHROME_ARGS adds flags (EK_LOWMEM=1: small servers)
const LOWMEM = process.env.EK_LOWMEM === '1';
const ARGS = ['--disable-dev-shm-usage', ...(LOWMEM ? ['--renderer-process-limit=1', '--disable-site-isolation-trials',
  '--disable-features=site-per-process,IsolateOrigins', '--disable-gpu', '--js-flags=--max-old-space-size=192'] : []),
  ...(process.env.EK_CHROME_ARGS || '').split(/\s+/).filter(Boolean)];
// EK_PAINT=1: page images drawn by web/painter.js (as the in-browser version makes them) instead of screenshots
// (file:// pictures must count as same-origin, or the canvas cannot be read back)
const PAINT = process.env.EK_PAINT === '1';
if (PAINT) ARGS.push('--allow-file-access-from-files');
const launch = () => chromium.launch({ executablePath: require('./chrome.js'), args: ARGS });

async function open(browser, E, hash) {
  const GEO = JSON.parse(fs.readFileSync(E + '/geom.json'));
  const ctx = await browser.newContext({ viewport: { width: Math.ceil(GEO.css[0]), height: Math.ceil(GEO.css[1]) }, deviceScaleFactor: GEO.dsf });
  const p = await ctx.newPage();
  await p.goto(url.pathToFileURL(path.join(E, 'exam.html')).href + (hash || ''));
  await p.waitForSelector('body[data-ready]');            // fonts loaded, line fitting done
  if (PAINT) await p.addScriptTag({ path: path.join(__dirname, '..', 'web', 'painter.js') });
  // settled = pictures cut from the scan decoded + two frames drawn (replaces a fixed 300 ms pause, which
  // was a guess, also on a busy machine); the screenshots themselves wait for the fonts as well
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode().catch(() => {})))
    .then(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))));
  return { ctx, p, GEO };
}

// k copies of the page; page images: copy j captures pages j, j+k, j+2k, ... (files written meanwhile)
async function views(browser, E, hash) {
  return Promise.all([...Array(tabs(E))].map(() => open(browser, E, hash)));
}
async function shots(vs, file) {
  const writes = [];
  await Promise.all(vs.map(async (v, j) => {
    const secs = await v.p.$$('section.page');
    for (let i = j; i < secs.length; i += vs.length) {
      const buf = PAINT ? Buffer.from((await v.p.evaluate(([k, dsf]) => EKPaint.paint(document.querySelectorAll('section.page')[k], dsf, 1)
        .toDataURL('image/png'), [i, v.GEO.dsf])).split(',')[1], 'base64') : await secs[i].screenshot();
      writes.push(fs.promises.writeFile(file(i), buf));
    }
  }));
  await Promise.all(writes);
}
const closeAll = (vs) => Promise.all(vs.map((v) => v.ctx.close()));

async function raw(browser, E) {
  const vs = await views(browser, E, '#raw'), { p, GEO } = vs[0];
  await shots(vs, (i) => E + `/r${i + 1}.png`);
  const d = await p.evaluate((DSF) => {
    const S = DSF; const out = {};
    document.querySelectorAll('section.page').forEach(sec => {
      const r0 = sec.getBoundingClientRect();
      sec.querySelectorAll('.ln[data-id]').forEach(el => {
        const ch = [];
        const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        let node = tw.nextNode();
        while (node) {
          for (let i = 0; i < node.length; i++) {
            const range = document.createRange();
            range.setStart(node, i); range.setEnd(node, i + 1);
            const rc = range.getBoundingClientRect();
            ch.push([node.data[i], (rc.left - r0.left) * S, (rc.right - r0.left) * S]);
          }
          node = tw.nextNode();
        }
        const R = el.getBoundingClientRect();
        out[el.dataset.id] = { ch: ch, y0: (R.top - r0.top) * S, y1: (R.bottom - r0.top) * S, fs: parseFloat(el.style.fontSize) };
      });
    });
    return out;
  }, GEO.dsf);
  fs.writeFileSync(E + '/chars.json', JSON.stringify(d));
  await closeAll(vs);
}

async function render(browser, E, numsArg, pdf) {
  // the PDF is printed from a second copy of the page while the first one is captured
  const printing = pdf ? (async () => {
    const o = await open(browser, E, '');
    await o.p.pdf({ path: pdf, printBackground: true, preferCSSPageSize: true });
    await o.ctx.close();
  })() : null;
  if (printing) printing.catch(() => {});                  // awaited below
  const vs = await views(browser, E, ''), { p, GEO } = vs[0];
  const nums = (numsArg || '').split(',').filter(Boolean);
  await shots(vs, (i) => E + `/m${nums[i] || String(i + 1)}.png`);
  const boxes = await p.evaluate((DSF) => {
    const S = DSF; const out = {};
    document.querySelectorAll('section.page').forEach((sec) => {
      const r0 = sec.getBoundingClientRect();
      sec.querySelectorAll('.ln[data-id]').forEach(el => {
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        out[el.dataset.id] = { x0: (r.left - r0.left) * S, y0: (r.top - r0.top) * S, x1: (r.right - r0.left) * S, y1: (r.bottom - r0.top) * S,
          j: el.classList.contains('j'), ra: el.classList.contains('ra'), page: [...document.querySelectorAll('section.page')].indexOf(sec) + 1,
          ls: parseFloat(cs.letterSpacing) || 0, ws: parseFloat(cs.wordSpacing) || 0, fs: parseFloat(el.style.fontSize) || 0,
          tf: el.style.transform || '', role: el.dataset.r || '', text: el.textContent };
      });
      const rules = [];
      sec.querySelectorAll('.rc,.hl,.vl').forEach(el => { const r = el.getBoundingClientRect();
        rules.push({ k: el.className.split(' ')[0], x0: (r.left - r0.left) * S, y0: (r.top - r0.top) * S, x1: (r.right - r0.left) * S, y1: (r.bottom - r0.top) * S, notop: el.style.borderTopStyle === 'none' || el.style.borderTop === 'none' }); });
      out['__rules' + ([...document.querySelectorAll('section.page')].indexOf(sec) + 1)] = rules;
    });
    return out;
  }, GEO.dsf);
  fs.writeFileSync(E + '/boxes.json', JSON.stringify(boxes));
  await closeAll(vs);
  if (printing) await printing;
}

module.exports = { launch, raw, render };
