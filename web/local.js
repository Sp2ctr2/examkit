/* examkit without a server: the page side.
   - starts the engine worker (web/worker.js: Python engine in the browser) and a service worker (web/sw.js)
     that hands the UI's /api/... requests (also <img> and download links) to it;
   - renders for the engine: lays exam.html out in a hidden frame, lets its line fitting run, and draws the
     pages with web/painter.js -> PNG page images, line geometry, the PDF (page images, about 300 dpi)
     and the page JPGs;
   - prepares photos before they are stored: iPhone HEIC -> JPEG, very large photos scaled down.
   window.EKLocal.start() resolves when the engine is ready (a small progress screen meanwhile). */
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

  /* ------------------------------------------------------------ service worker: /api -> engine worker */
  async function serviceWorker() {
    if (!('serviceWorker' in navigator)) throw new Error('이 브라우저는 지원되지 않습니다 (Service Worker 없음)');
    navigator.serviceWorker.onmessage = (e) => {
      const m = e.data;
      if (m && m.type === 'ek-api' && e.ports[0]) worker.postMessage({ ...m, type: 'api' }, [e.ports[0], ...(m.body ? [m.body] : [])]);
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

  /* ------------------------------------------------------------ renders */
  const until = async (f, ms) => { const t = Date.now(); while (!f()) { if (Date.now() - t > ms) throw new Error('render timeout'); await new Promise((r) => setTimeout(r, 25)); } };
  const bytes = (cv, type, q) => new Promise((res, rej) => cv.toBlob((b) => (b ? b.arrayBuffer().then((a) => res(new Uint8Array(a)), rej) : rej(new Error('canvas'))), type, q));

  async function render(req) {
    painterSrc = painterSrc || await (await fetch(here + 'painter.js')).text();
    const urls = []; const fu = {};
    for (const [k, v] of Object.entries(req.files || {})) { const u = URL.createObjectURL(new Blob([v])); urls.push(u); fu[k] = u; }
    let html = req.html.replace(/ek-file:([^"'\s)]+)/g, (m, k) => fu[k] || m);
    html = html.replace('</head>', (req.raw ? '<script>window.EK_RAW=1<\/script>' : '') + '<script>' + painterSrc + '<\/script></head>');
    const [cw, ch] = req.css;
    // in the viewport (1 px of it): frames out of view may not be laid out / have their fonts loaded
    const wrap = document.createElement('div');
    wrap.style.cssText = 'position:fixed;right:0;bottom:0;width:1px;height:1px;overflow:hidden;pointer-events:none;opacity:0.01';
    const f = document.createElement('iframe');
    f.style.cssText = `width:${Math.ceil(cw)}px;height:${Math.ceil(ch)}px;border:0;display:block;background:#fff`;
    f.setAttribute('aria-hidden', 'true'); f.tabIndex = -1;
    wrap.appendChild(f); document.body.appendChild(wrap);
    const u = URL.createObjectURL(new Blob([html], { type: 'text/html' })); urls.push(u);
    try {
      await new Promise((res, rej) => { f.onload = res; f.onerror = () => rej(new Error('frame')); f.src = u; });
      const win = f.contentWindow, doc = f.contentDocument;
      await until(() => doc.body && doc.body.dataset.ready, 90000);
      await Promise.all([...doc.images].map((i) => i.decode().catch(() => {})));
      const P = win.EKPaint, secs = [...doc.querySelectorAll('section.page')];
      const pages = [];
      for (const s of secs) { const cv = P.paint(s, req.dsf, 1); pages.push(await bytes(cv, 'image/png')); cv.width = cv.height = 0; }
      const json = JSON.stringify(req.raw ? P.chars(req.dsf) : P.boxes(req.dsf));
      let pdf = null, jpgs = null;
      if (req.pdf) {
        const [pw, ph] = req.paper; const W = cw * req.dsf, H = ch * req.dsf;
        const sP = Math.min(1.5, Math.sqrt(16e6 / (W * H)));          // ~300 dpi, under phone canvas limits
        const sJ = (pw / 25.4 * 100) / W;                               // page JPGs at 100 dpi (as pdf2img)
        const imgs = []; jpgs = [];
        for (const s of secs) {
          let cv = P.paint(s, req.dsf, sP); imgs.push({ jpeg: await bytes(cv, 'image/jpeg', 0.92), w: cv.width, h: cv.height }); cv.width = cv.height = 0;
          cv = P.paint(s, req.dsf, sJ); jpgs.push(await bytes(cv, 'image/jpeg', 0.8)); cv.width = cv.height = 0;
        }
        pdf = makePdf(imgs, pw, ph, req.title);
      }
      return { pages, json, pdf, jpgs };
    } finally {
      wrap.remove(); urls.forEach((x) => URL.revokeObjectURL(x));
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

  /* ------------------------------------------------------------ OCR: several model runners in parallel */
  let pool = null, oid = 0; const owait = new Map();
  // phones / tablets: one model worker (memory: the engine itself may already hold several hundred MB)
  const MOBILE = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/.test(navigator.userAgent));
  let poolMax = MOBILE ? 1 : Math.max(1, Math.min(6, (navigator.hardwareConcurrency || 4) - 1));
  if (navigator.deviceMemory && navigator.deviceMemory <= 4) poolMax = Math.min(poolMax, 2);
  let idleTimer = 0;
  function dropPool() { if (pool) pool.forEach((w) => w.terminate()); pool = null; }
  function ocrPool() {
    if (pool) return pool;
    const n = poolMax;
    pool = Array.from({ length: n }, () => {
      const w = new Worker(here + 'ocrworker.js', { type: 'module' });
      w.onmessage = (e) => { const r = owait.get(e.data.id); owait.delete(e.data.id); if (r) (e.data.error ? r.no(new Error(e.data.error)) : r.ok(e.data.out)); };
      w.onerror = (e) => { for (const [id, r] of owait) if (r.w === w) { owait.delete(id); r.no(new Error(e.message || 'OCR')); } };
      return w;
    });
    return pool;
  }
  // lines [{x: ArrayBuffer float32 [1,3,48,w], w}] -> per line the reduced model output, in order
  // the model workers are let go after 25 s without work: their memory goes back to the engine
  async function infer(items) {
    clearTimeout(idleTimer);
    try {
      return await infer1(items);
    } catch (e) {
      if (!/memory|backend|abort/i.test(String(e && e.message))) throw e;
      dropPool(); poolMax = 1;                                   // out of memory: one worker, try again
      await new Promise((r) => setTimeout(r, 300));
      return await infer1(items);
    } finally { clearTimeout(idleTimer); idleTimer = setTimeout(dropPool, 25000); }
  }
  async function infer1(items) {
    const P = ocrPool(); const parts = P.map(() => ({ idx: [], cost: 0 }));
    items.map((_, i) => i).sort((a, b) => items[b].w - items[a].w).forEach((i) => {
      const p = parts.reduce((a, b) => (a.cost <= b.cost ? a : b)); p.idx.push(i); p.cost += items[i].w;
    });
    const res = new Array(items.length);
    await Promise.all(parts.map((p, k) => (p.idx.length ? new Promise((ok, no) => {
      const id = ++oid; owait.set(id, { ok, no, w: P[k] });
      P[k].postMessage({ type: 'run', id, model: here + 'model/rec.onnx', items: p.idx.map((i) => items[i]) });   // copied: kept for a retry
    }).then((out) => p.idx.forEach((i, j) => { res[i] = out[j]; })) : null)));
    return res;
  }

  /* ------------------------------------------------------------ photos */
  async function prepareFile(f) {
    const heic = /\.(heic|heif)$/i.test(f.name) || /heic|heif/i.test(f.type);
    if (!heic && !/^image\/(jpeg|png|webp)$/i.test(f.type)) return f;
    if (!heic && f.size < 6e6) {
      // ordinary photos are kept as they are unless they are very large (memory in the browser engine)
      try { const b = await createImageBitmap(f); const big = Math.max(b.width, b.height) > 4200; b.close && b.close(); if (!big) return f; }
      catch (e) { return f; }
    }
    let bmp;
    try { bmp = await createImageBitmap(f, { imageOrientation: 'from-image' }); }
    catch (e) { if (heic) throw new Error('HEIC 사진을 열 수 없습니다 — 사진 앱에서 JPG로 보내 주세요'); return f; }
    const s = Math.min(1, 4000 / Math.max(bmp.width, bmp.height));
    const cv = document.createElement('canvas'); cv.width = Math.round(bmp.width * s); cv.height = Math.round(bmp.height * s);
    cv.getContext('2d').drawImage(bmp, 0, 0, cv.width, cv.height); bmp.close && bmp.close();
    const b = await new Promise((res) => cv.toBlob(res, 'image/jpeg', 0.92));
    return new File([b], f.name.replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' });
  }

  /* ------------------------------------------------------------ start */
  let started = null;
  function start() {
    if (started) return started;
    const ui = splash();
    started = (async () => {
      try {
        worker = new Worker(here + 'worker.js', { type: 'module' });
        const ready = new Promise((res, rej) => {
          worker.onmessage = async (e) => {
            const m = e.data;
            if (m.type === 'progress') ui.set(m.text, m.pct);
            else if (m.type === 'ready') res();
            else if (m.type === 'failed') rej(new Error(m.error));
            else if (m.type === 'infer') {
              infer(m.items).then((out) => {
                const tr = []; out.forEach((o) => tr.push(o.idx.buffer, o.conf.buffer, o.top.buffer, o.topp.buffer));
                worker.postMessage({ type: 'inferred', id: m.id, out }, tr);
              }, (err) => worker.postMessage({ type: 'inferred', id: m.id, error: String(err && err.message || err) }));
            }
            else if (m.type === 'render') {
              try {
                const r = await render(m.req);
                const tr = [...r.pages.map((b) => b.buffer), ...(r.pdf ? [r.pdf.buffer] : []), ...(r.jpgs || []).map((b) => b.buffer)];
                worker.postMessage({ type: 'rendered', id: m.id, result: r }, tr);
              } catch (err) { worker.postMessage({ type: 'rendered', id: m.id, error: String(err && err.message || err) }); }
            }
          };
          worker.onerror = (e) => rej(new Error(e.message || '엔진을 시작하지 못했습니다'));
        });
        await serviceWorker();
        worker.postMessage({ type: 'init', base: here });
        await ready;
        try { navigator.storage && navigator.storage.persist && navigator.storage.persist(); } catch (e) { /* */ }
        ui.done();
      } catch (e) { ui.fail('시작하지 못했습니다: ' + (e && e.message || e)); throw e; }
    })();
    return started;
  }

  window.EKLocal = { start, prepareFile, render, makePdf };
})();
