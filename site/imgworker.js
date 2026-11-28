/* examkit page-image encoder: the page (web/local.js) draws a rendered page and hands its pixels here, so
   the encoding runs on other cores while it draws the next page.
     {id, kind:'png', w, h, px: RGBA ArrayBuffer, jpg?: [w, h]}  -> {id, png, jpg?}
         PNG: grey (8 bit) when the page has no colour, else RGB; the same pixel values the engine reads
         with cv2.imread (which ignores alpha; the page is opaque).  jpg: also a JPEG scaled to w x h.
     {id, kind:'jpeg', w, h, px: RGBA ArrayBuffer | bm: ImageBitmap, q}  -> {id, jpeg, w, h}              */
const CRC = (() => { const t = new Int32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c; } return t; })();
function crc32(b) { let c = -1; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8); return ~c >>> 0; }
const zlib = async (u8) => new Uint8Array(await new Response(new Blob([u8]).stream().pipeThrough(new CompressionStream('deflate'))).arrayBuffer());

async function png(buf, w, h) {
  const px = new Uint32Array(buf);                 // RGBA bytes, read as little-endian 0xAABBGGRR
  let gray = true;
  for (let i = 0; i < px.length; i++) { const p = px[i]; if ((p ^ (p >>> 8)) & 0xffff) { gray = false; break; } }
  const ch = gray ? 1 : 3, stride = w * ch + 1, raw = new Uint8Array(stride * h);    // filter 0 on every row
  if (gray) { for (let y = 0, s = 0; y < h; y++) { let o = y * stride + 1; for (let x = 0; x < w; x++) raw[o++] = px[s++] & 255; } }
  else {
    const b8 = new Uint8Array(buf);
    for (let y = 0, s = 0; y < h; y++) { let o = y * stride + 1; for (let x = 0; x < w; x++, s += 4) { raw[o++] = b8[s]; raw[o++] = b8[s + 1]; raw[o++] = b8[s + 2]; } }
  }
  const idat = await zlib(raw);
  const n = idat.length, out = new Uint8Array(57 + n), dv = new DataView(out.buffer);
  out.set([137, 80, 78, 71, 13, 10, 26, 10]);
  const chunk = (o, type, len) => { dv.setUint32(o, len); for (let k = 0; k < 4; k++) out[o + 4 + k] = type.charCodeAt(k); };
  const seal = (o, len) => dv.setUint32(o + 8 + len, crc32(out.subarray(o + 4, o + 8 + len)));
  chunk(8, 'IHDR', 13); dv.setUint32(16, w); dv.setUint32(20, h); out[24] = 8; out[25] = gray ? 0 : 2; seal(8, 13);
  chunk(33, 'IDAT', n); out.set(idat, 41); seal(33, n);
  chunk(45 + n, 'IEND', 0); seal(45 + n, 0);
  return out;
}

async function jpeg(src, w, h, q, to) {             // src: RGBA ArrayBuffer or ImageBitmap; to: [w, h] to scale to
  let oc = new OffscreenCanvas(w, h); const cx = oc.getContext('2d');
  if (src instanceof ArrayBuffer) cx.putImageData(new ImageData(new Uint8ClampedArray(src), w, h), 0, 0);
  else { cx.drawImage(src, 0, 0); src.close(); }
  if (to) {
    const s = new OffscreenCanvas(to[0], to[1]); const c2 = s.getContext('2d');
    c2.imageSmoothingEnabled = true; c2.imageSmoothingQuality = 'high'; c2.drawImage(oc, 0, 0, to[0], to[1]);
    oc.width = oc.height = 0; oc = s;
  }
  const b = await oc.convertToBlob({ type: 'image/jpeg', quality: q });
  const r = { jpeg: new Uint8Array(await b.arrayBuffer()), w: oc.width, h: oc.height }; oc.width = oc.height = 0;
  return r;
}

onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.kind === 'png') {
      const out = { id: m.id, png: await png(m.px, m.w, m.h) };
      if (m.jpg) out.jpg = (await jpeg(m.px, m.w, m.h, 0.8, m.jpg)).jpeg;
      postMessage(out, [out.png.buffer, ...(out.jpg ? [out.jpg.buffer] : [])]);
    } else {
      const r = await jpeg(m.px || m.bm, m.w, m.h, m.q);
      postMessage({ id: m.id, ...r }, [r.jpeg.buffer]);
    }
  } catch (err) { postMessage({ id: m.id, error: String(err && err.message || err) }); }
};
