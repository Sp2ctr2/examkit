/* one OCR model runner (onnxruntime-web, single thread); the page keeps a few of these and splits the
   lines between them (web/local.js), so the model reads on several cores at once.
   in:  {type:'run', id, items:[{x: ArrayBuffer of float32 [1,3,48,w], w}]}
   out: {type:'done', id, out:[{idx, conf, t, top, topp}]}  (what ppocr.reduce() keeps per line)        */
import * as ort from 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/ort.wasm.min.mjs';

const ORT = 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/';
ort.env.wasm.wasmPaths = ORT; ort.env.wasm.numThreads = 1; ort.env.logLevel = 'error';
let sess = null;
async function session(url) {
  if (!sess) {
    const model = await (await fetch(url)).arrayBuffer();
    sess = await ort.InferenceSession.create(model, { executionProviders: ['wasm'], logSeverityLevel: 3 });
  }
  return sess;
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
  return { idx, conf, t: best, top: Int32Array.from(top.map((q) => q[0])), topp: Float32Array.from(top.map((q) => q[1])) };
}

onmessage = async (e) => {
  const m = e.data;
  if (m.type !== 'run') return;
  try {
    const s = await session(m.model);
    const name = s.inputNames[0], oname = s.outputNames[0]; const out = [];
    for (const it of m.items) {
      const r = await s.run({ [name]: new ort.Tensor('float32', new Float32Array(it.x), [1, 3, 48, it.w]) });
      const t = r[oname]; const [, T, C] = t.dims;
      out.push(reduce(t.data, T, C));
    }
    postMessage({ type: 'done', id: m.id, out });
  } catch (err) { postMessage({ type: 'done', id: m.id, error: String(err && err.message || err) }); }
};
