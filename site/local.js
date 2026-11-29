/* examkit without a server: the page side.
   - starts the engine worker (web/worker.js: Python engine in the browser) as soon as this script runs, and
     a service worker (web/sw.js) that hands the UI's /api/... requests (also <img> and download links) to
     it and keeps the app's files cached;
   - renders for the engine: lays exam.html out in a hidden frame (kept between the renders of a build),
     lets its line fitting run, and draws the pages with web/painter.js -> page images (PNG), line geometry,
     the PDF (page images, about 300 dpi) and the page JPGs, encoded by web/imgworker.js meanwhile;
   - runs the OCR model for the engine on a few cores (web/ocrworker.js);
   - prepares photos before they are stored: iPhone HEIC -> JPEG, very large photos scaled down.
   window.EKLocal.start() resolves when the engine is ready (a small progress screen meanwhile); EKLocal.full
   when it can also do image work (numpy / OpenCV, loaded after that). */
(function () {
  'use strict';
  const here = new URL('.', location.href).href;
  let worker = null, painterSrc = null;

  /* ------------------------------------------------------------ progress screen */
  function splash() {
    const d = document.createElement('div');
    d.id = 'ekSplash';
    d.innerHTML = '<div class="eks-card"><svg class="eks-mark" width="36" height="36" viewBox="0 0 18 18" aria-hidden="true"><rect x="3.5" y="1.5" width="11" height="15" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.1"/><path d="M6.5 6h5M6.5 9h5M6.5 12h3" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>'
      + '<div class="eks-brand">examkit</div><div class="eks-bar"><i></i></div><div class="eks-t">준비 중</div>'
      + '<div class="eks-n"><svg width="12" height="12" viewBox="0 0 16 16" aria-hidden="true"><rect x="3.5" y="7" width="9" height="6.5" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>이 기기 안에서만 처리 · 저장</div></div>';
    const st = document.createElement('style');
    st.textContent = '#ekSplash{position:fixed;inset:0;z-index:100;display:grid;place-items:center;background:var(--bg,#fafafa);color:var(--text,#0a0a0b);font:13px/1.5 var(--font,system-ui,sans-serif);padding:24px;-webkit-font-smoothing:antialiased}'
      + '.eks-card{width:min(240px,80vw);display:flex;flex-direction:column;align-items:center;gap:10px;text-align:center}'
      + '.eks-mark{color:var(--text,#0a0a0b);margin-bottom:2px}.eks-brand{font-weight:700;font-size:16px;letter-spacing:-.02em;margin-bottom:10px}'
      + '.eks-bar{width:100%;height:2px;background:var(--line-2,#dedee2);border-radius:2px;overflow:hidden}.eks-bar i{display:block;height:100%;width:3%;background:var(--text,#0a0a0b);border-radius:2px;transition:width .4s ease}'
      + '.eks-t{color:var(--text-2,#52525b);font-size:12.5px;font-variant-numeric:tabular-nums;min-height:19px}'
      + '.eks-n{position:fixed;left:0;right:0;bottom:calc(24px + env(safe-area-inset-bottom,0px));display:flex;align-items:center;justify-content:center;gap:6px;color:var(--text-3,#7d7d86);font-size:12px}'
      + '#ekSplash.err .eks-t{color:var(--bad,#ad3f39)}#ekSplash.err .eks-bar{display:none}';
    document.head.appendChild(st); document.body.appendChild(d);
    return {
      set(t, p) { d.querySelector('.eks-t').textContent = t; if (p != null) d.querySelector('.eks-bar i').style.width = Math.max(3, p) + '%'; },
      fail(t) { d.classList.add('err'); this.set(t); },
      done() { d.remove(); st.remove(); },
    };
  }

  const ASSETS = {"worker.js": "worker.js?v=f66205e03b", "ocrworker.js": "ocrworker.js?v=5e746750e8", "imgworker.js": "imgworker.js?v=b28b18b623", "painter.js": "painter.js?v=c5a8335b4a", "cache.js": "cache.js?v=893cc3bc11", "engine.zip": "engine.zip?v=c74412c029", "model/rec.onnx": "model/rec.onnx?v=92f0b7785e", "model/rec.onnx.gz": "model/rec.onnx.gz?v=5a0cb3ef40", "model/gputest.json": "model/gputest.json?v=785f61f716", "engine-pyc.zip": "engine-pyc.zip?v=bf17c2dff9"};   // file -> file?v=<content hash> (engine/webbuild.py)
  const A = (f) => here + (ASSETS[f] || f);
  const mobile = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/.test(navigator.userAgent));
  const cores = navigator.hardwareConcurrency || 4;
  const lowMem = navigator.deviceMemory && navigator.deviceMemory <= 4;

  /* ------------------------------------------------------------ service worker: /api -> engine worker */
  async function serviceWorker() {
    if (!('serviceWorker' in navigator)) throw new Error('이 브라우저는 지원되지 않습니다 (Service Worker 없음)');
    navigator.serviceWorker.onmessage = (e) => {
      const m = e.data;
      if (!m || m.type !== 'ek-api' || !e.ports[0]) return;
      if (m.method === 'POST' && m.body && /\/run$/.test(m.path.split('?')[0])) {   // a job that reads text: OCR ready meanwhile
        try { if (/^(auto|layout|ocr)$/.test(JSON.parse(new TextDecoder().decode(m.body)).step)) warm(); } catch (err) { /* */ }
      }
      worker.postMessage({ ...m, type: 'api' }, [e.ports[0], ...(m.body ? [m.body] : [])]);
    };
    const reg = await navigator.serviceWorker.register(here + 'sw.js', { scope: here });
    if (!navigator.serviceWorker.controller) {
      await new Promise((res) => {
        navigator.serviceWorker.addEventListener('controllerchange', res, { once: true });
        const sw = reg.installing || reg.waiting || reg.active;
        if (sw && sw.state === 'activated') sw.postMessage({ type: 'claim' });
        setTimeout(res, 8000);
      });
    }
    if (!navigator.serviceWorker.controller) { location.reload(); await new Promise(() => {}); }
  }

  /* ------------------------------------------------------------ renders
     One frame is kept between the renders of a build: the next render replaces its pages and runs its line
     fitting again, so fonts and pictures stay loaded (a new frame when the page head changes).  Pages are
     drawn one after another; their pixels go to a few encoder workers (web/imgworker.js), which make the
     PNGs (grey, the same pixel values) and JPEGs while the next page is drawn.                          */
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (f, ms) => { const t = Date.now(); while (!f()) { if (Date.now() - t > ms) throw new Error('render timeout'); await sleep(8); } };
  const bytes = (cv, type, q) => new Promise((res, rej) => cv.toBlob((b) => (b ? b.arrayBuffer().then((a) => res(new Uint8Array(a)), rej) : rej(new Error('canvas'))), type, q));
  const CAN_ENC = typeof CompressionStream !== 'undefined' && typeof OffscreenCanvas !== 'undefined' && 'convertToBlob' in OffscreenCanvas.prototype
    && typeof createImageBitmap !== 'undefined';

  let encs = null, encTimer = 0, eid = 0; const ewait = new Map();
  function encoders() {
    clearTimeout(encTimer); encTimer = setTimeout(() => { if (encs && !ewait.size) { encs.forEach((w) => w.terminate()); encs = null; } }, 30000);
    if (encs) return encs;
    encs = Array.from({ length: Math.max(1, Math.min(mobile || lowMem ? 2 : 4, cores - 1)) }, () => {
      const w = new Worker(A('imgworker.js')); w.n = 0;
      w.onmessage = (e) => { w.n--; const r = ewait.get(e.data.id); ewait.delete(e.data.id); if (r) (e.data.error ? r.no(new Error(e.data.error)) : r.ok(e.data)); };
      w.onerror = (e) => { for (const [id, r] of ewait) if (r.w === w) { ewait.delete(id); r.no(new Error(e.message || 'encoder')); } };
      return w;
    });
    return encs;
  }
  function encode(msg, tr) {
    const E = encoders(); const w = E.reduce((a, b) => (a.n <= b.n ? a : b)); w.n++;
    return new Promise((ok, no) => { const id = ++eid; ewait.set(id, { ok, no, w }); w.postMessage({ ...msg, id }, tr); });
  }

  const F = { frame: null, wrap: null, key: '', timer: 0 };
  const blobs = new Map();                       // file name + content -> blob URL, for the frame's lifetime
  function fileUrl(k, v) {
    let h = 0x811c9dc5; for (let i = 0; i < v.length; i++) h = Math.imul(h ^ v[i], 16777619);
    const key = k + ':' + v.length + ':' + (h >>> 0);
    let u = blobs.get(key); if (!u) { u = URL.createObjectURL(new Blob([v])); blobs.set(key, u); }
    return u;
  }
  function dropFrame() {
    clearTimeout(F.timer);
    if (F.wrap) F.wrap.remove();
    F.frame = F.wrap = null; F.key = '';
    for (const u of blobs.values()) URL.revokeObjectURL(u);
    blobs.clear();
  }
  async function newFrame(html, key, cw, ch, raw) {
    if (F.wrap) F.wrap.remove();
    html = html.replace('</head>', `<script>window.EK_RAW=${raw ? 1 : 0}<\/script><script>${painterSrc}<\/script></head>`);
    // in the viewport (1 px of it): frames out of view may not be laid out / have their fonts loaded
    const wrap = document.createElement('div');
    wrap.style.cssText = 'position:fixed;right:0;bottom:0;width:1px;height:1px;overflow:hidden;pointer-events:none;opacity:0.01';
    const f = document.createElement('iframe');
    f.style.cssText = `width:${Math.ceil(cw)}px;height:${Math.ceil(ch)}px;border:0;display:block;background:#fff`;
    f.setAttribute('aria-hidden', 'true'); f.tabIndex = -1;
    wrap.appendChild(f); document.body.appendChild(wrap);
    Object.assign(F, { frame: f, wrap, key });
    const u = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    try { await new Promise((res, rej) => { f.onload = res; f.onerror = () => rej(new Error('frame')); f.src = u; }); }
    finally { URL.revokeObjectURL(u); }
    await until(() => f.contentDocument.body && f.contentDocument.body.dataset.ready, 90000);
    return f.contentDocument;
  }
  // the same head (styles, fonts): put the new pages into the frame and run its line fitting again
  async function reuseFrame(body, raw) {
    const win = F.frame.contentWindow, doc = F.frame.contentDocument;
    const s = body.lastIndexOf('<script>'), e = body.lastIndexOf('</script>');
    if (s < 0 || e < s) return null;
    win.EK_RAW = raw ? 1 : 0;
    delete doc.body.dataset.ready;
    doc.body.innerHTML = body.slice(0, s);
    doc.body.getBoundingClientRect();              // laid out now: fonts for new characters start loading
    const sc = doc.createElement('script'); sc.textContent = body.slice(s + 8, e); doc.body.appendChild(sc);
    await until(() => doc.body.dataset.ready, 90000);
    return doc.fonts.status === 'loaded' ? doc : null;
  }

  const stats = [];                              // the last renders' times (ms), for measurements
  async function render(req) {
    const T = { t0: performance.now(), pages: 0, reused: false }; const lap = (k) => { T[k] = Math.round(performance.now() - T.t0); };
    const acc = (k, t) => { T[k] = Math.round((T[k] || 0) + performance.now() - t); };
    painterSrc = painterSrc || await (await fetch(A('painter.js'))).text();
    clearTimeout(F.timer);
    const [cw, ch] = req.css;
    const b0 = req.html.indexOf('<body>');
    const key = `${Math.ceil(cw)}x${Math.ceil(ch)}|` + req.html.slice(0, b0);   // pictures are in the body
    const reuse = F.frame && F.key === key && b0 > 0 && !window.EK_NOREUSE;
    if (!reuse) dropFrame();
    const fu = {};
    for (const [k, v] of Object.entries(req.files || {})) fu[k] = fileUrl(k, v);
    const html = req.html.replace(/ek-file:([^"'\s)]+)/g, (m, k) => fu[k] || m);
    let doc = null;
    try {
      doc = reuse ? await reuseFrame(html.slice(html.indexOf('<body>') + 6), req.raw) : null;
      T.reused = !!doc;
      if (!doc) doc = await newFrame(html, key, cw, ch, req.raw);
    } catch (err) { dropFrame(); throw err; }    // (a frame that did not finish is not used again)
    lap('laid');
    try {
      const win = doc.defaultView;
      await Promise.all([...doc.images].map((i) => i.decode().catch(() => {})));
      const P = win.EKPaint, secs = [...doc.querySelectorAll('section.page')];
      const enc = CAN_ENC && !window.EK_NOENC;
      const n = secs.length, pages = new Array(n);
      let pdf = null, jpgs = null, imgs = null, sP = 1, sJ = 1;
      if (req.pdf) {
        const [pw] = req.paper; const W = cw * req.dsf, H = ch * req.dsf;
        sP = Math.min(1.5, Math.sqrt(16e6 / (W * H)));           // ~300 dpi, under phone canvas limits
        sJ = (pw / 25.4 * 100) / W;                               // page JPGs at 100 dpi (as pdf2img)
        imgs = new Array(n); jpgs = new Array(n);
      }
      let t1 = performance.now(); const json = JSON.stringify(req.raw ? P.chars(req.dsf) : P.boxes(req.dsf)); acc('json', t1);
      t1 = performance.now(); if (P.prepare) P.prepare(secs); acc('prep', t1);   // one layout for all pages
      const live = new Set(), lim = enc ? encoders().length + (mobile || lowMem ? 0 : 1) : 0;   // pages' pixels in flight
      const add = (p) => { live.add(p); p.then(() => live.delete(p), () => live.delete(p)); };
      for (let i = 0; i < n; i++) {
        t1 = performance.now(); const cv = P.paint(secs[i], req.dsf, 1); acc('paint', t1);
        if (enc) {
          const r = secs[i].getBoundingClientRect();
          const jw = req.pdf ? [Math.round(r.width * req.dsf * sJ), Math.round(r.height * req.dsf * sJ)] : null;
          t1 = performance.now(); const im = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height); acc('read', t1);
          add(encode({ kind: 'png', w: cv.width, h: cv.height, px: im.data.buffer, jpg: jw }, [im.data.buffer]).then((o) => { pages[i] = o.png; if (jw) jpgs[i] = o.jpg; }));
        } else pages[i] = await bytes(cv, 'image/png');
        cv.width = cv.height = 0;
        if (req.pdf) {
          t1 = performance.now(); let c2 = P.paint(secs[i], req.dsf, sP); acc('paint', t1);
          if (enc) {
            t1 = performance.now(); const bm = await createImageBitmap(c2); acc('read', t1);
            add(encode({ kind: 'jpeg', w: c2.width, h: c2.height, bm, q: 0.92 }, [bm]).then((o) => { imgs[i] = o; }));
          } else {
            imgs[i] = { jpeg: await bytes(c2, 'image/jpeg', 0.92), w: c2.width, h: c2.height }; c2.width = c2.height = 0;
            c2 = P.paint(secs[i], req.dsf, sJ); jpgs[i] = await bytes(c2, 'image/jpeg', 0.8);
          }
          c2.width = c2.height = 0;
        }
        t1 = performance.now(); while (live.size > lim) await Promise.race(live); acc('wait', t1);   // a few pages' pixels at a time
      }
      lap('drawn');
      if (P.release) P.release();
      while (live.size) await Promise.race(live);
      if (req.pdf) pdf = makePdf(imgs, req.paper[0], req.paper[1], req.title);
      lap('done'); T.pages = n; T.raw = !!req.raw; T.pdf = !!req.pdf; delete T.t0;
      stats.push(T); if (stats.length > 50) stats.shift();
      return { pages, json, pdf, jpgs };
    } catch (err) { dropFrame(); throw err; }
    finally {
      // the frame is kept for the next render of this build; a phone lets it go after the last one
      if (F.frame) F.timer = setTimeout(dropFrame, req.pdf && (mobile || lowMem) ? 0 : mobile ? 15000 : 60000);
    }
  }

  /* PDF of page images (JPEG): one image per page, page size = paper size */
  function makePdf(imgs, pwMM, phMM, title) {
    const enc = new TextEncoder(); const parts = []; const offs = []; let len = 0;
    const put = (x) => { const b = typeof x === 'string' ? enc.encode(x) : x; parts.push(b); len += b.length; };
    const obj = (i, body) => { offs[i] = len; put(`${i} 0 obj\n`); body(); put('\nendobj\n'); };
    const W = (pwMM / 25.4 * 72).toFixed(2), H = (phMM / 25.4 * 72).toFixed(2);
    const n = imgs.length; const kids = imgs.map((_, i) => `${4 + i * 3} 0 R`).join(' ');
    put('%PDF-1.4\n%\xe2\xe3\xcf\xd3\n');
    obj(1, () => put('<< /Type /Catalog /Pages 2 0 R >>'));
    obj(2, () => put(`<< /Type /Pages /Kids [${kids}] /Count ${n} >>`));
    const t = (title || 'exam').replace(/[\\()]/g, '');
    obj(3, () => put(`<< /Producer (examkit) /Title <FEFF${[...t].map((c) => c.charCodeAt(0).toString(16).padStart(4, '0')).join('')}> >>`));
    imgs.forEach((im, i) => {
      const p = 4 + i * 3;
      const cs = `q ${W} 0 0 ${H} 0 0 cm /Im0 Do Q`;
      obj(p, () => put(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${W} ${H}] /Resources << /XObject << /Im0 ${p + 2} 0 R >> >> /Contents ${p + 1} 0 R >>`));
      obj(p + 1, () => { put(`<< /Length ${cs.length} >>\nstream\n`); put(cs); put('\nendstream'); });
      obj(p + 2, () => { put(`<< /Type /XObject /Subtype /Image /Width ${im.w} /Height ${im.h} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${im.jpeg.length} >>\nstream\n`); put(im.jpeg); put('\nendstream'); });
    });
    const x = len; const N = 4 + n * 3;
    put(`xref\n0 ${N}\n0000000000 65535 f \n`);
    for (let i = 1; i < N; i++) put(String(offs[i]).padStart(10, '0') + ' 00000 n \n');
    put(`trailer\n<< /Size ${N} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${x}\n%%EOF\n`);
    const out = new Uint8Array(len); let o = 0; for (const b of parts) { out.set(b, o); o += b.length; }
    return out;
  }

  /* ------------------------------------------------------------ OCR: several model runners in parallel
     (web/ocrworker.js, one core each; fewer on phones, for memory).  All requests share one queue, widest
     line first, and a runner takes the next line as soon as it is free.  Runners start when a job that
     reads text starts (they load the model meanwhile) and stop after a while without work.             */
  // phones: one runner — the engine itself may already hold several hundred MB (iPhone: out of memory with 2)
  const OCR_N = Math.max(1, Math.min(mobile ? 1 : lowMem ? 2 : 6, cores - 1));
  const RECYCLE = 250;                                         // phones: lines a runner reads before a fresh one takes over
  // the model, compressed where the runners can unpack it (8 instead of 13 MB to download)
  const MODEL = typeof DecompressionStream !== 'undefined' && ASSETS['model/rec.onnx.gz'] ? A('model/rec.onnx.gz') : A('model/rec.onnx');
  let pool = null, poolTimer = 0, poolReady = null; const queue = [];
  // a graphics chip (WebGPU): one runner on it, checked against a reference line first (web/ocrworker.js)
  let GPU = false;
  (async () => { try { GPU = !!(navigator.gpu && ASSETS['model/gputest.json'] && await navigator.gpu.requestAdapter()); } catch (e) { GPU = false; } })();
  let ups = [];
  function runner(ep) {
    const w = new Worker(A('ocrworker.js'), { type: 'module' }); w.job = null; w.ep = ep;
    ups.push(new Promise((res) => { w.up = res; }));
    w.onmessage = (e) => {
      const m = e.data;
      if (m.type === 'ready') {
        if (m.error && w.ep === 'webgpu') { retire(w); pump(); }   // no usable graphics chip: CPU runners only
        w.up(m.error || null); return;
      }
      const j = w.job; w.job = null;
      if (j && m.error && (w.ep === 'webgpu' || ((j.tries = (j.tries || 0) + 1) <= 3))) {
        retire(w); queue.unshift(j);              // GPU unusable / out of memory: a fresh runner reads the line again
      } else if (j) (m.error ? j.no(new Error(m.error)) : j.ok(m.out[0]));
      if (!m.error && mobile && (w.lines = (w.lines || 0) + 1) >= RECYCLE && !w.dead) retire(w);   // phones: a fresh runner now and then (its memory only grows)
      pump();
    };
    w.onerror = (e) => {                       // a runner that stopped: its line goes to another (a fresh) one
      const j = w.job; w.job = null; retire(w); w.up(e.message || 'OCR');
      if (j) { if ((j.tries = (j.tries || 0) + 1) <= 3) queue.unshift(j); else j.no(new Error('OCR 모델을 실행하지 못했습니다' + (e.message ? ': ' + e.message : ''))); }
      pump();
    };
    w.postMessage({ type: 'init', model: MODEL, ep, test: ep === 'webgpu' ? A('model/gputest.json') : null });
    return w;
  }
  // a runner that cannot go on; when it was the GPU one, GPU is off; a CPU runner takes over if none is left
  function retire(w) {
    if (w.dead) return;
    w.dead = true; w.terminate();
    if (w.job) { queue.unshift(w.job); w.job = null; }          // its line goes to another runner
    if (w.ep === 'webgpu') GPU = false;
    if (pool) {                                                // dead ones out; none left: a fresh CPU runner
      const live = pool.filter((x) => !x.dead); pool.length = 0; pool.push(...live);
      if (!live.length) pool.push(runner('wasm'));
    }
  }
  function ocrPool() {
    clearTimeout(poolTimer);
    if (pool) return pool;
    ups = [];
    const eps = GPU ? ['webgpu', ...Array(mobile ? 0 : Math.max(0, OCR_N - 1)).fill('wasm')] : Array(OCR_N).fill('wasm');
    pool = eps.map(runner);
    poolReady = Promise.all(ups);
    return pool;
  }
  function pump() {
    const P = ocrPool();
    for (const w of P) {
      if (w.job || w.dead || !queue.length) continue;
      const j = queue.shift(); w.job = j;
      const x = j.it.x.slice(0);               // a copy: the line can go to another runner if this one stops
      w.postMessage({ type: 'run', items: [{ ...j.it, x }] }, [x]);
    }
    if (!queue.length && P.every((w) => !w.job)) {
      clearTimeout(poolTimer);
      poolTimer = setTimeout(() => { if (pool && !queue.length && pool.every((w) => !w.job)) { pool.forEach((w) => w.terminate()); pool = null; } }, mobile ? 20000 : 90000);
    }
    if (!P.length || P.every((w) => w.dead)) { pool = null; while (queue.length) queue.shift().no(new Error('OCR 모델을 실행하지 못했습니다')); }
  }
  // lines [{x: ArrayBuffer float32 [1,c,48,w], w, c}] -> per line the reduced model output, in order
  function infer(items) {
    const ps = items.map((it) => new Promise((ok, no) => queue.push({ it, ok, no })));
    queue.sort((a, b) => b.it.w - a.it.w);
    pump();
    return Promise.all(ps);
  }
  function warm() { ocrPool(); return poolReady; }

  // in idle time, after the engine is complete: the OCR runtime and model into the cache (not on data saver)
  let fetched = null;
  function prefetchOcr() {
    if (fetched || (navigator.connection && navigator.connection.saveData)) return fetched;
    const ORT = 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/';
    fetched = import(A('cache.js')).then((c) => Promise.all([ORT + 'ort.wasm.min.mjs', ORT + 'ort-wasm-simd-threaded.mjs', ORT + 'ort-wasm-simd-threaded.wasm', MODEL]
      .map((u) => c.prefetch(u, { priority: 'low' })))).catch(() => { fetched = null; });
    return fetched;
  }

  /* ------------------------------------------------------------ photos */
  // longest side kept of an uploaded photo: phones 3000 px (a 12 MP iPhone photo straightened at full size
  // needs more memory than Safari gives a page; 3000 px still gives the page at the scan's resolution)
  const CAP = mobile ? 3000 : 4000;
  async function prepareFile(f) {
    const heic = /\.(heic|heif)$/i.test(f.name) || /heic|heif/i.test(f.type);
    if (!heic && !/^image\/(jpeg|png|webp)$/i.test(f.type)) return f;
    if (!heic && f.size < 6e6) {
      // ordinary photos are kept as they are unless they are very large (memory in the browser engine)
      try { const b = await createImageBitmap(f); const big = Math.max(b.width, b.height) > CAP + 200; b.close && b.close(); if (!big) return f; }
      catch (e) { return f; }
    }
    let bmp;
    try { bmp = await createImageBitmap(f, { imageOrientation: 'from-image' }); }
    catch (e) { if (heic) throw new Error('HEIC 사진을 열 수 없습니다 — 사진 앱에서 JPG로 보내 주세요'); return f; }
    const s = Math.min(1, CAP / Math.max(bmp.width, bmp.height));
    const cv = document.createElement('canvas'); cv.width = Math.round(bmp.width * s); cv.height = Math.round(bmp.height * s);
    cv.getContext('2d').drawImage(bmp, 0, 0, cv.width, cv.height); bmp.close && bmp.close();
    const b = await new Promise((res) => cv.toBlob(res, 'image/jpeg', 0.92));
    cv.width = cv.height = 0;
    return new File([b], f.name.replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' });
  }

  /* ------------------------------------------------------------ start
     The engine worker starts as soon as this script runs (before the page is built), the service worker
     meanwhile; start() shows the progress screen and resolves when both are ready.                     */
  let booted = null, engineUp = null, ui = null, last = null, fullDone, fullFail;
  const full = new Promise((res, rej) => { fullDone = res; fullFail = rej; }); const timing = {};
  full.catch(() => {});
  // one engine worker: its answers to the page's requests (model runs, renders) go back to it
  function spawn() {
    const w = new Worker(A('worker.js'), { type: 'module' });
    const up = new Promise((res, rej) => {
      w.onmessage = async (e) => {
        const m = e.data;
        if (m.type === 'progress') { last = m; if (ui) ui.set(m.text, m.pct); }
        else if (m.type === 'ready') {
          Object.assign(timing, m.timing); res();
          w.onerror = () => lost(w);          // stopped later (a phone out of memory): a fresh engine, same page
        }
        else if (m.type === 'full') {
          if (m.error) fullFail(new Error(m.error)); else { Object.assign(timing, m.timing); fullDone(); setTimeout(prefetchOcr, 3000); }
        }
        else if (m.type === 'failed') rej(new Error(m.error));
        else if (m.type === 'infer') {
          infer(m.items).then((out) => {
            const tr = []; out.forEach((o) => tr.push(o.idx.buffer, o.conf.buffer, o.top.buffer, o.topp.buffer, ...(o.kidx ? [o.kidx.buffer, o.kp.buffer] : [])));
            w.postMessage({ type: 'inferred', id: m.id, out }, tr);
          }, (err) => w.postMessage({ type: 'inferred', id: m.id, error: String(err && err.message || err) }));
        }
        else if (m.type === 'render') {
          try {
            const r = await render(m.req);
            const tr = [...r.pages.map((b) => b.buffer), ...(r.pdf ? [r.pdf.buffer] : []), ...(r.jpgs || []).map((b) => b.buffer)];
            w.postMessage({ type: 'rendered', id: m.id, result: r }, tr);
          } catch (err) { w.postMessage({ type: 'rendered', id: m.id, error: String(err && err.message || err) }); }
        }
      };
      w.onerror = (e) => rej(new Error(e.message || '엔진을 시작하지 못했습니다'));
    });
    up.catch(() => {});
    w.postMessage({ type: 'init', base: here, assets: ASSETS });
    return [w, up];
  }
  function boot() {
    if (booted) return booted;
    [worker, engineUp] = spawn();
    booted = Promise.all([serviceWorker(), engineUp]);
    booted.catch(() => {});
    return booted;
  }
  // a fresh engine in this page (its memory starts empty; the saved exams and the job's progress are loaded
  // again): when the engine hands its job over (exit 75, phones) or stopped
  let restarting = null;
  function restartEngine() {
    if (restarting) return restarting;
    restarting = (async () => {
      const old = worker;
      try { old && old.terminate(); } catch (e) { /* */ }
      [worker, engineUp] = spawn();
      await engineUp;
    })();
    restarting.finally(() => { restarting = null; }).catch(() => {});
    return restarting;
  }
  function lost(w) {
    if (w !== worker) return;
    restartEngine().then(() => window.dispatchEvent(new Event('ek-engine-restarted')), () => location.reload());
  }
  try { boot(); } catch (e) { /* start() reports it */ }

  let started = null;
  function start() {
    if (started) return started;
    ui = splash(); if (last) ui.set(last.text, last.pct);
    started = (async () => {
      try {
        await boot();
        try { navigator.storage && navigator.storage.persist && navigator.storage.persist(); } catch (e) { /* */ }
        ui.done(); ui = null;
      } catch (e) { ui.fail('시작하지 못했습니다: ' + (e && e.message || e)); throw e; }
    })();
    return started;
  }

  window.EKLocal = { start, prepareFile, render, makePdf, warm, full, stats, timing, restartEngine };
})();
