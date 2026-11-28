/* examkit engine worker: Python (Pyodide) + numpy + OpenCV running engine/webrt.py, KaTeX for math and
   onnxruntime-web for the OCR model.  Exams live in /work, kept in this browser's IndexedDB.
   Messages from the page:   {type:'init', base}            -> 'progress'..., 'ready' | 'failed'
                             {type:'api', method, path, headers, body} + a port -> the answer on the port
                             {type:'rendered', id, result|error}  (answer to our 'render' request)
   Messages to the page:     {type:'render', id, req}  (lay out exam.html and draw it: web/local.js)   */
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/pyodide.mjs';
import katex from 'https://cdn.jsdelivr.net/npm/katex@0.19.1/dist/katex.mjs';
import { createStore } from './store.js';

const ORT = 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/';
let py = null, rt = null, base = '', readyResolve, readyReject;
const ready = new Promise((res, rej) => { readyResolve = res; readyReject = rej; });
const say = (text, pct) => postMessage({ type: 'progress', text, pct });
self.katex = katex;

/* ---------------------------------------------------------------- persistence (IndexedDB: web/store.js) */
let store = null;
self.ekPersist = () => { if (store) store.persistSoon(); };

/* ---------------------------------------------------------------- page renders */
let rid = 0; const waiting = new Map();
self.ekRender = (req) => new Promise((resolve, reject) => {
  const id = ++rid; waiting.set(id, { resolve, reject });
  const files = {}; const tr = [];
  for (const [k, v] of Object.entries(req.files || {})) { const c = new Uint8Array(v); files[k] = c; tr.push(c.buffer); }
  postMessage({ type: 'render', id, req: { ...req, files } }, tr);
});

/* ---------------------------------------------------------------- OCR model (onnxruntime-web) */
let ort = null, sess = null;
async function session() {
  if (sess) return sess;
  say('글자 인식 모델 준비 중', null);
  ort = ort || await import(ORT + 'ort.wasm.min.mjs');
  ort.env.wasm.wasmPaths = ORT; ort.env.wasm.numThreads = 1; ort.env.logLevel = 'error';
  const model = await (await fetch(base + 'model/rec.onnx')).arrayBuffer();
  sess = await ort.InferenceSession.create(model, { executionProviders: ['wasm'], logSeverityLevel: 3 });
  return sess;
}
// lines: float32 inputs (bytes) of shape [1,3,48,w] -> per line the numbers ppocr.reduce() keeps
self.ekInfer = async (arrays, widths) => {
  const s = await session(); const out = [];
  const name = s.inputNames[0], oname = s.outputNames[0];
  const A = arrays.toJs ? arrays.toJs() : arrays, W = widths.toJs ? widths.toJs() : widths;
  for (let i = 0; i < A.length; i++) {
    const b = A[i]; const f = new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
    const r = await s.run({ [name]: new ort.Tensor('float32', f, [1, 3, 48, W[i]]) });
    const t = r[oname]; const [, T, C] = t.dims; const d = t.data;
    const idx = new Int32Array(T), conf = new Float32Array(T); let best = 0, bv = -1;
    for (let k = 0; k < T; k++) {
      let m = -1, mi = 0; const o = k * C;
      for (let c = 0; c < C; c++) { const v = d[o + c]; if (v > m) { m = v; mi = c; } }
      idx[k] = mi; conf[k] = m;
      const nb = 1 - d[o]; if (nb > bv) { bv = nb; best = k; }
    }
    const row = d.subarray(best * C, best * C + C); const top = [];
    for (let c = 1; c < C; c++) {                         // 6 best non-blank classes at that step
      const v = row[c];
      if (top.length < 6 || v > top[top.length - 1][1]) {
        top.push([c, v]); top.sort((a, b) => b[1] - a[1] || a[0] - b[0]); if (top.length > 6) top.pop();
      }
    }
    out.push({ idx: new Uint8Array(idx.buffer), conf: new Uint8Array(conf.buffer), t: best,
      top: new Uint8Array(Int32Array.from(top.map((q) => q[0])).buffer), topp: new Uint8Array(Float32Array.from(top.map((q) => q[1])).buffer) });
  }
  return out;
};

self.ekEnsure = async (pkg) => { say('PDF 도구 준비 중', null); await py.loadPackage(pkg); };

/* ---------------------------------------------------------------- start */
async function init(b) {
  base = b;
  say('엔진 내려받는 중 (처음 한 번만, 약 30 MB)', 5);
  py = await loadPyodide({ indexURL: 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/' });
  say('수치·영상 처리 모듈 준비 중', 35);
  await py.loadPackage(['numpy', 'opencv-python', 'pyyaml', 'pillow'], { messageCallback: () => {} });
  say('examkit 엔진 준비 중', 75);
  const zip = await (await fetch(base + 'engine.zip')).arrayBuffer();
  py.unpackArchive(zip, 'zip', { extractDir: '/kit' });
  say('저장된 시험 불러오는 중', 88);
  store = createStore(py.FS, '/work');
  await store.load();
  py.runPython("import sys; sys.path.insert(0, '/kit/engine'); import webrt; webrt.init()");
  rt = py.pyimport('webrt');
  store.setBusy(() => { const b = rt.busy(); if (b && b.toJs) { const a = b.toJs(); b.destroy(); return a; } return Array.from(b || []); });
  say('준비 완료', 100);
  readyResolve();
  postMessage({ type: 'ready' });
}

const jsonResp = (status, o) => ({ status, headers: { 'Content-Type': 'application/json; charset=utf-8' }, body: new TextEncoder().encode(JSON.stringify(o)).buffer });
async function api(m, port) {
  let resp;
  try {
    await ready;
    const path = m.path.split('?')[0];
    const ex = path.match(/^\/api\/exams\/([^/]+)/);
    if (ex) await store.ensureExam(decodeURIComponent(ex[1]));      // its photos and scans, from IndexedDB
    if (path === '/api/backup' && m.method === 'GET') {
      const blob = await store.backup(); const d = new Date();
      const fn = `examkit-백업-${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}.zip`;
      port.postMessage({ status: 200, headers: { 'Content-Type': 'application/zip', 'Content-Disposition': "attachment; filename*=UTF-8''" + encodeURIComponent(fn) }, body: blob });
      return;
    }
    if (path === '/api/restore' && m.method === 'POST') {
      resp = jsonResp(200, { ok: true, added: await store.restore(m.body) });
      port.postMessage(resp, [resp.body]); return;
    }
    const r = rt.handle(m.method, m.path, py.toPy(m.headers || {}), m.body ? new Uint8Array(m.body) : null);
    const o = r.toJs ? r.toJs({ dict_converter: Object.fromEntries }) : r;
    if (r.destroy) r.destroy();
    const body = new Uint8Array(o.body).slice();
    resp = { status: o.status, headers: Object.fromEntries(o.headers instanceof Map ? o.headers : Object.entries(o.headers)), body: body.buffer };
  } catch (e) {
    resp = { status: 500, headers: { 'Content-Type': 'application/json' }, body: new TextEncoder().encode(JSON.stringify({ error: String(e && e.message || e) })).buffer };
  }
  port.postMessage(resp, [resp.body]);
}

onmessage = (e) => {
  const m = e.data;
  if (m.type === 'init') init(m.base).catch((err) => { postMessage({ type: 'failed', error: String(err && err.message || err) }); readyReject(err); });
  else if (m.type === 'api') api(m, e.ports[0]);
  else if (m.type === 'rendered') {
    const w = waiting.get(m.id); waiting.delete(m.id);
    if (w) (m.error ? w.reject(new Error(m.error)) : w.resolve(m.result));
  }
};
