/* examkit storage in the browser: the exams in /work (Pyodide's in-memory file system) kept in IndexedDB.

   Only what is small is always in memory (texts, settings, logs: <= 96 KB per file).  The large files
   of an exam (photos, straightened scans, page images, PDFs) are read from IndexedDB when that exam is
   used (ensureExam, before every request about it); until then an empty file stands in for each, so
   listings and page counts stay right.  At most KEEP exams stay loaded; the least recently used one is
   saved and dropped back to stand-ins.  Not kept at all: raw renders (r*.png), debug pictures, caches.
   The pre-dewarp scans (scan/w*_raw.png) are kept as empty markers: a later dewarp re-straightens the
   page first (engine/webrt.py).
   Backup / restore of all exams: a ZIP made from / read into IndexedDB directly (any size).          */
const SMALL = 96 * 1024, KEEP = 2;
const SKIP = /(^|\/)(__pycache__|\.ocr_tmp[^/]*|\.fontfit_bak)(\/|$)|\/r\d+\.png$|\/scan\/dbg\d+\.jpg$/;
const MARK = /\/scan\/wc?\d+_raw\.png$/;
const rq = (r) => new Promise((res, rej) => { r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
const done = (tx) => new Promise((res, rej) => { tx.oncomplete = res; tx.onerror = () => rej(tx.error); tx.onabort = () => rej(tx.error); });

// what load() needs from IndexedDB: the index and every small file (read while Python starts)
export async function preload() {
  const r = indexedDB.open('examkit', 1);
  r.onupgradeneeded = () => { r.result.createObjectStore('data'); r.result.createObjectStore('idx'); };
  const db = await rq(r);
  const st = db.transaction('idx').objectStore('idx');
  const [keys, vals] = await Promise.all([rq(st.getAllKeys()), rq(st.getAll())]);
  const want = keys.filter((p, i) => vals[i].size > 0 && vals[i].size <= SMALL);
  const small = new Map();
  if (want.length) {
    const ds = db.transaction('data').objectStore('data');
    const got = await Promise.all(want.map((p) => rq(ds.get(p))));
    want.forEach((p, i) => { if (got[i]) small.set(p, got[i]); });
  }
  return { db, keys, vals, small };
}

export function createStore(FS, root = '/work') {
  let db = null;
  const idx = new Map();         // path -> {size, mtime} as saved (size -1: marker, no content)
  const stubs = new Map();       // path -> {size, mtime}: saved, not loaded (an empty file stands in)
  const resident = [];           // exams whose large files are loaded, most recent last
  let busy = () => [];

  const dirOf = (p) => p.slice(0, p.lastIndexOf('/'));
  const put = (p, data, mtime) => { FS.mkdirTree(dirOf(p)); FS.writeFile(p, data); FS.utime(p, mtime, mtime); };
  function walk(dir, out) {
    let names; try { names = FS.readdir(dir); } catch (e) { return out; }
    for (const n of names) {
      if (n === '.' || n === '..') continue;
      const p = dir + '/' + n; const st = FS.stat(p);
      if (FS.isDir(st.mode)) walk(p, out); else out.push([p, st]);
    }
    return out;
  }

  // pre: preload()'s reading, started before the file system was there
  async function load(pre) {
    const r = await (pre || preload());
    db = r.db; FS.mkdirTree(root);
    r.keys.forEach((p, i) => {
      const v = r.vals[i]; idx.set(p, v);
      if (v.size === -1 || v.size === 0) put(p, new Uint8Array(0), v.mtime);
      else if (v.size <= SMALL) { const d = r.small.get(p); if (d) put(p, d instanceof Uint8Array ? d : new Uint8Array(d), v.mtime); }
      else { put(p, new Uint8Array(0), v.mtime); stubs.set(p, v); }
    });
  }

  async function readInto(paths) {
    if (!paths.length) return;
    const st = db.transaction('data').objectStore('data');
    const got = await Promise.all(paths.map((p) => rq(st.get(p))));
    paths.forEach((p, i) => {
      const v = idx.get(p) || stubs.get(p); const d = got[i];
      if (d) put(p, d instanceof Uint8Array ? d : new Uint8Array(d), v.mtime);
      stubs.delete(p);
    });
  }

  async function ensureExam(name) {
    const pre = `${root}/${name}/`;
    const need = [...stubs.keys()].filter((p) => p.startsWith(pre));
    const i = resident.indexOf(name); if (i >= 0) resident.splice(i, 1); resident.push(name);
    if (need.length) await readInto(need);
    const keepers = new Set([...busy(), name]);
    while (resident.length > KEEP) {
      const old = resident.find((x) => !keepers.has(x)); if (!old) break;
      resident.splice(resident.indexOf(old), 1); await evict(old);
    }
  }
  async function ensureAll() { await readInto([...stubs.keys()]); }

  async function evict(name) {
    await persistNow();
    for (const [p, st] of walk(`${root}/${name}`, [])) {
      if (SKIP.test(p)) { FS.unlink(p); continue; }
      if (st.size <= SMALL || MARK.test(p)) continue;
      const v = idx.get(p);
      if (v && v.size === st.size && v.mtime === +st.mtime) { put(p, new Uint8Array(0), v.mtime); stubs.set(p, v); }
    }
  }

  // save what changed since the last save; forget what was deleted
  let chain = Promise.resolve(), timer = 0;
  async function persistOnce() {
    const files = walk(root, []); const seen = new Set();
    const tx = db.transaction(['data', 'idx'], 'readwrite'); const D = tx.objectStore('data'), I = tx.objectStore('idx');
    let n = 0;
    for (const [p, st] of files) {
      if (SKIP.test(p)) continue;
      seen.add(p);
      if (stubs.has(p)) continue;
      const mtime = +st.mtime, size = MARK.test(p) ? -1 : st.size;
      const v = idx.get(p);
      if (v && v.size === size && v.mtime === mtime) continue;
      if (size === -1) D.delete(p); else D.put(FS.readFile(p), p);
      I.put({ size, mtime }, p); idx.set(p, { size, mtime }); n++;
    }
    for (const p of [...idx.keys()]) if (!seen.has(p)) { D.delete(p); I.delete(p); idx.delete(p); stubs.delete(p); n++; }
    await done(tx);
    return n;
  }
  function persistNow() { chain = chain.then(persistOnce).catch((e) => console.warn('save failed', e)); return chain; }
  function persistSoon() { clearTimeout(timer); timer = setTimeout(persistNow, 600); }

  /* ---------------------------------------------------------- ZIP */
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (b) => { let c = 0xffffffff; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const dos = (ms) => { const d = new Date(ms); return [((d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1)) & 0xffff,
    (((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate()) & 0xffff]; };

  async function backup() {
    await persistNow();
    const enc = new TextEncoder(); const parts = []; const cen = []; let off = 0;
    const paths = [...idx.keys()].filter((p) => p.startsWith(root + '/') && !/\/\.trash\/|\/\.ui_job_[^/]*$/.test(p) && idx.get(p).size >= 0
      && !p.slice(root.length + 1).startsWith('.')).sort();
    for (let i = 0; i < paths.length; i += 40) {
      const chunk = paths.slice(i, i + 40); const st = db.transaction('data').objectStore('data');
      const datas = await Promise.all(chunk.map((p) => rq(st.get(p))));
      chunk.forEach((p, k) => {
        const data = datas[k] ? new Uint8Array(datas[k]) : new Uint8Array(0);
        const name = enc.encode(p.slice(root.length + 1)); const crc = crc32(data); const [tm, dt] = dos(idx.get(p).mtime);
        const h = new DataView(new ArrayBuffer(30));
        h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 0x800, true); h.setUint16(8, 0, true);
        h.setUint16(10, tm, true); h.setUint16(12, dt, true); h.setUint32(14, crc, true); h.setUint32(18, data.length, true);
        h.setUint32(22, data.length, true); h.setUint16(26, name.length, true); h.setUint16(28, 0, true);
        parts.push(h.buffer, name, data);
        const c = new DataView(new ArrayBuffer(46));
        c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, 0x800, true); c.setUint16(10, 0, true);
        c.setUint16(12, tm, true); c.setUint16(14, dt, true); c.setUint32(16, crc, true); c.setUint32(20, data.length, true); c.setUint32(24, data.length, true);
        c.setUint16(28, name.length, true); c.setUint32(42, off, true);
        cen.push(c.buffer, name);
        off += 30 + name.length + data.length;
      });
    }
    const csize = cen.reduce((s, b) => s + b.byteLength, 0);
    const e = new DataView(new ArrayBuffer(22));
    e.setUint32(0, 0x06054b50, true); e.setUint16(8, paths.length, true); e.setUint16(10, paths.length, true);
    e.setUint32(12, csize, true); e.setUint32(16, off, true);
    return new Blob([...parts, ...cen, e.buffer], { type: 'application/zip' });
  }

  async function inflate(b) {
    return new Uint8Array(await new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer());
  }

  // a backup ZIP (from here or from `ek ui`): its exams are added, never overwriting one that exists
  async function restore(buf) {
    const u = new Uint8Array(buf); const v = new DataView(u.buffer, u.byteOffset, u.byteLength); const dec = new TextDecoder();
    let e = -1; for (let i = u.length - 22; i >= Math.max(0, u.length - 65557); i--) if (v.getUint32(i, true) === 0x06054b50) { e = i; break; }
    if (e < 0) throw new Error('ZIP 파일이 아닙니다');
    const n = v.getUint16(e + 10, true); let p = v.getUint32(e + 16, true); const ents = [];
    for (let k = 0; k < n; k++) {
      const method = v.getUint16(p + 10, true), csz = v.getUint32(p + 20, true), nl = v.getUint16(p + 28, true);
      const xl = v.getUint16(p + 30, true), cl = v.getUint16(p + 32, true), lo = v.getUint32(p + 42, true);
      const name = dec.decode(u.subarray(p + 46, p + 46 + nl)); p += 46 + nl + xl + cl;
      const start = lo + 30 + v.getUint16(lo + 26, true) + v.getUint16(lo + 28, true);
      ents.push({ name, method, data: u.subarray(start, start + csz) });
    }
    const exams = [...new Set(ents.filter((x) => /^[^/]+\/config\.json$/.test(x.name)).map((x) => x.name.split('/')[0]))];
    const added = []; const now = Date.now();
    for (const ex of exams) {
      let to = ex, k = 2; while (FS.analyzePath(`${root}/${to}`).exists) to = `${ex}-${k++}`;
      const files = [];
      for (const x of ents) {
        if (!x.name.startsWith(ex + '/') || x.name.endsWith('/')) continue;
        const rel = x.name.slice(ex.length + 1);
        if (rel.split('/').includes('..')) continue;
        files.push([`${root}/${to}/${rel}`, x]);
      }
      const datas = [];
      for (const [, x] of files) datas.push(x.method === 8 ? await inflate(x.data) : x.method === 0 ? x.data.slice() : null);
      // the transaction only after the awaits above: an IndexedDB transaction ends when its task does
      const tx = db.transaction(['data', 'idx'], 'readwrite'); const D = tx.objectStore('data'), I = tx.objectStore('idx');
      files.forEach(([path], i) => {
        const d = datas[i]; if (!d || SKIP.test(path)) return;
        const meta = { size: MARK.test(path) ? -1 : d.length, mtime: now };
        if (meta.size !== -1) D.put(d, path); I.put(meta, path); idx.set(path, meta);
        if (meta.size === -1 || meta.size === 0) put(path, new Uint8Array(0), now);
        else if (meta.size <= SMALL) put(path, d, now);
        else { put(path, new Uint8Array(0), now); stubs.set(path, meta); }
      });
      await done(tx); added.push(to);
    }
    return added;
  }

  async function usage() { let s = 0; for (const v of idx.values()) s += Math.max(0, v.size); return s; }

  return { load, ensureExam, ensureAll, persistNow, persistSoon, backup, restore, usage, setBusy: (f) => { busy = f; } };
}
