/* one OCR model runner (onnxruntime-web, single thread); the page keeps a few of these and hands each the
   next line as soon as it is free (web/local.js), so the model reads on several cores at once.
   in:  {type:'init', model}  -> {type:'ready', error?}   (loads the model: right when the runner starts)
        {type:'run', items:[{x: ArrayBuffer of float32 [1,c,48,w], w, c}]}   c = 1: one channel, given to
        the model three times (the engine's line images are grey: its three channels are the same)
   out: {type:'done', out:[{idx, conf, t, top, topp, kidx, kp}]}  (what ppocr.reduce() keeps per line)        */
import { cachingFetch } from './cache.js?v=893cc3bc11';

self.fetch = cachingFetch;                        // the runtime's wasm and the model: from the cache
const ORT = 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/';
let ort = null, sess = null, EP = 'wasm', TEST = null;
/* ep 'webgpu': the model on the graphics chip (several times faster where there is one).  Before it is used,
   it reads a reference line whose reading (computed with the CPU model when the site was built) must come
   out exactly the same; otherwise the runner reports 'gpu-mismatch' and the page uses CPU runners. */
function session(url) {
  if (!sess) {
    sess = (async () => {
      ort = ort || await import(ORT + (EP === 'webgpu' ? 'ort.webgpu.min.mjs' : 'ort.wasm.min.mjs'));
      ort.env.wasm.wasmPaths = ORT; ort.env.wasm.numThreads = 1; ort.env.logLevel = 'error';
      const r = await fetch(url); if (!r.ok) throw new Error('OCR model: ' + r.status);
      const body = /\.gz(\?|$)/.test(url) ? new Response(r.body.pipeThrough(new DecompressionStream('gzip'))) : r;
      const s = await ort.InferenceSession.create(new Uint8Array(await body.arrayBuffer()), { executionProviders: [EP], logSeverityLevel: 3 });
      if (EP === 'webgpu') await selfTest(s);
      return s;
    })();
    sess.catch(() => { sess = null; });
  }
  return sess;
}
async function selfTest(s) {
  const t = await (await fetch(TEST)).json();
  const g = Uint8Array.from(atob(t.gray), (c) => c.charCodeAt(0)); const n = g.length;
  const x = new Float32Array(3 * n);
  for (let i = 0; i < n; i++) { const v = Math.fround((Math.fround(g[i] / 255) - 0.5) / 0.5); x[i] = x[n + i] = x[2 * n + i] = v; }
  const run = async () => { const r = await s.run({ [s.inputNames[0]]: new ort.Tensor('float32', x, [1, 3, 48, t.w]) });
    const o = r[s.outputNames[0]]; const [, T, C] = o.dims; return reduce(await o.getData(), T, C).idx; };
  await run();                                         // the first run compiles the GPU programs
  const t0 = performance.now(); const got = await run(); const ms = performance.now() - t0;
  if (got.length !== t.idx.length || got.some((v, i) => v !== t.idx[i])) throw new Error('gpu-mismatch');
  if (ms > 250) throw new Error('gpu-slow ' + Math.round(ms) + 'ms');   // software GPU: the CPU is faster
}

function reduce(d, T, C) {
  const idx = new Int32Array(T), conf = new Float32Array(T); let best = 0, bv = -1;
  for (let k = 0; k < T; k++) {
    let m = -1, mi = 0; const o = k * C;
    for (let c = 0; c < C; c++) { const v = d[o + c]; if (v > m) { m = v; mi = c; } }
    idx[k] = mi; conf[k] = m;
    const nb = 1 - d[o]; if (nb > bv) { bv = nb; best = k; }
  }
  const row = d.subarray(best * C, best * C + C); const top = [];
  for (let c = 1; c < C; c++) {                           // the 6 best non-blank classes at that step
    const v = row[c];
    if (top.length < 6 || v > top[top.length - 1][1]) {
      top.push([c, v]); top.sort((a, b) => b[1] - a[1] || a[0] - b[0]); if (top.length > 6) top.pop();
    }
  }
  // the KS best classes of every step, best first (the alternatives a reading is corrected from)
  const KS = 4, kidx = new Int32Array(T * KS), kp = new Float32Array(T * KS);
  for (let k = 0; k < T; k++) {
    const o = k * C, bi = kidx.subarray(k * KS, k * KS + KS), bp = kp.subarray(k * KS, k * KS + KS);
    bp.fill(-1);
    for (let c = 0; c < C; c++) {
      const v = d[o + c];
      if (v <= bp[KS - 1]) continue;
      let j = KS - 1;
      while (j > 0 && v > bp[j - 1]) { bp[j] = bp[j - 1]; bi[j] = bi[j - 1]; j--; }
      bp[j] = v; bi[j] = c;
    }
  }
  return { idx, conf, t: best, top: Int32Array.from(top.map((q) => q[0])), topp: Float32Array.from(top.map((q) => q[1])), kidx, kp };
}

function input(it) {
  const x = new Float32Array(it.x);
  if ((it.c || 3) === 3) return x;
  const n = x.length, y = new Float32Array(3 * n); y.set(x, 0); y.set(x, n); y.set(x, 2 * n);
  return y;
}

let model = null;
onmessage = async (e) => {
  const m = e.data;
  if (m.type === 'init') {
    model = m.model; EP = m.ep || 'wasm'; TEST = m.test || null;
    session(model).then(() => postMessage({ type: 'ready' }), (err) => postMessage({ type: 'ready', error: String(err && err.message || err) }));
    return;
  }
  if (m.type !== 'run') return;
  try {
    const s = await session(m.model || model);
    const name = s.inputNames[0], oname = s.outputNames[0]; const out = []; const tr = [];
    for (const it of m.items) {
      const r = await s.run({ [name]: new ort.Tensor('float32', input(it), [1, 3, 48, it.w]) });
      const t = r[oname]; const [, T, C] = t.dims;
      const o = reduce(t.data || await t.getData(), T, C); out.push(o); tr.push(o.idx.buffer, o.conf.buffer, o.top.buffer, o.topp.buffer, o.kidx.buffer, o.kp.buffer);
      if (t.dispose) t.dispose();
    }
    postMessage({ type: 'done', out }, tr);
  } catch (err) { postMessage({ type: 'done', error: String(err && err.message || err) }); }
};
