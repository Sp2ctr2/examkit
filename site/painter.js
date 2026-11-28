/* examkit page painter: draws a laid-out exam page (section.page of exam.html) onto a canvas the way the
   browser shows it, so the page images (r*.png, m*.png) and the PDF can be made in any browser, without a
   headless Chromium.  Positions all come from the browser's own layout (per-character ranges, element
   boxes); only the painting is done here: text (fill + -webkit-text-stroke), underlines, borders (solid,
   double, collapsed table borders), outlines, backgrounds, images and KaTeX's SVG paths.
   Also the two read-outs of the build loop: chars(DSF) (raw render glyph x positions) and boxes(DSF)
   (line geometry), the same as engine/pages.js reads with Playwright.
   Usage (in the exam.html document):  EKPaint.paint(section, dsf, scale) -> canvas */
(function (G) {
  'use strict';
  const P = {};
  const cs = (el) => getComputedStyle(el);

  function zoomOf(el, stop, cache) {
    if (!el || el === stop.parentElement) return 1;
    if (cache.has(el)) return cache.get(el);
    const z = (parseFloat(cs(el).zoom) || 1) * zoomOf(el.parentElement, stop, cache);
    cache.set(el, z); return z;
  }
  function sxOf(el, stop, cache) {               // product of horizontal scales (scaleX) of el and its ancestors
    if (!el || el === stop.parentElement) return 1;
    if (cache.has(el)) return cache.get(el);
    const t = cs(el).transform; let a = 1;
    if (t && t !== 'none') { const m = t.match(/matrix\(([^,]+)/); if (m) a = parseFloat(m[1]) || 1; }
    const v = a * sxOf(el.parentElement, stop, cache); cache.set(el, v); return v;
  }
  const px = (v) => parseFloat(v) || 0;
  const visible = (c) => c && c !== 'transparent' && !/rgba\([^)]*,\s*0\)$/.test(c);

  // baseline (viewport y) of the inline box of each element holding text: a zero-size probe on its baseline
  function baselines(els) {
    const probes = [];
    for (const el of els) {
      const p = document.createElement('span');
      p.style.cssText = 'display:inline-block;width:0;height:0;vertical-align:baseline;margin:0;padding:0;border:0';
      el.appendChild(p); probes.push([el, p]);
    }
    const out = new Map();
    for (const [el, p] of probes) out.set(el, p.getBoundingClientRect().top);
    for (const [, p] of probes) p.remove();
    return out;
  }

  function drawBorders(ctx, el, r, st, collapsed, z) {
    const sides = [['Top', 'h'], ['Bottom', 'h'], ['Left', 'v'], ['Right', 'v']];
    for (const [s, o] of sides) {
      const w = px(st['border' + s + 'Width']) * z; const sty = st['border' + s + 'Style'];
      if (!w || sty === 'none' || sty === 'hidden') continue;
      ctx.fillStyle = st['border' + s + 'Color'];
      // collapsed table borders are centred on the cell edge, others lie inside the border box
      const a = collapsed ? -w / 2 : 0;
      let x0, y0, x1, y1;
      if (s === 'Top') { x0 = r.left + (collapsed ? -px(st.borderLeftWidth) * z / 2 : 0); x1 = r.right + (collapsed ? px(st.borderRightWidth) * z / 2 : 0); y0 = r.top + a; y1 = y0 + w; }
      else if (s === 'Bottom') { x0 = r.left + (collapsed ? -px(st.borderLeftWidth) * z / 2 : 0); x1 = r.right + (collapsed ? px(st.borderRightWidth) * z / 2 : 0); y1 = r.bottom - a; y0 = y1 - w; }
      else if (s === 'Left') { y0 = r.top; y1 = r.bottom; x0 = r.left + a; x1 = x0 + w; }
      else { y0 = r.top; y1 = r.bottom; x1 = r.right - a; x0 = x1 - w; }
      if (sty === 'double' && w >= 3) {
        const t = w / 3;
        if (o === 'h') { ctx.fillRect(x0, y0, x1 - x0, t); ctx.fillRect(x0, y1 - t, x1 - x0, t); }
        else { ctx.fillRect(x0, y0, t, y1 - y0); ctx.fillRect(x1 - t, y0, t, y1 - y0); }
      } else if (sty === 'dashed' || sty === 'dotted') {
        const dash = sty === 'dotted' ? w : 3 * w;
        if (o === 'h') for (let x = x0; x < x1; x += 2 * dash) ctx.fillRect(x, y0, Math.min(dash, x1 - x), y1 - y0);
        else for (let y = y0; y < y1; y += 2 * dash) ctx.fillRect(x0, y, x1 - x0, Math.min(dash, y1 - y));
      } else ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    }
  }

  // a box with rounded corners (one radius, the same solid border all round, or none): background + border.
  // false: not such a box (drawn the square way)
  function roundBox(ctx, r, st, rad, z) {
    const w = px(st.borderTopWidth) * z;
    const sides = ['Top', 'Right', 'Bottom', 'Left'];
    const same = sides.every((s) => px(st['border' + s + 'Width']) * z === w && st['border' + s + 'Style'] === st.borderTopStyle
      && st['border' + s + 'Color'] === st.borderTopColor);
    if (w > 0 && (!same || st.borderTopStyle !== 'solid')) return false;
    const R = Math.min(rad, r.width / 2, r.height / 2);
    const path = (x0, y0, x1, y1, q) => {
      ctx.beginPath(); ctx.moveTo(x0 + q, y0); ctx.lineTo(x1 - q, y0); ctx.arcTo(x1, y0, x1, y0 + q, q);
      ctx.lineTo(x1, y1 - q); ctx.arcTo(x1, y1, x1 - q, y1, q); ctx.lineTo(x0 + q, y1); ctx.arcTo(x0, y1, x0, y1 - q, q);
      ctx.lineTo(x0, y0 + q); ctx.arcTo(x0, y0, x0 + q, y0, q); ctx.closePath();
    };
    if (visible(st.backgroundColor)) { ctx.fillStyle = st.backgroundColor; path(r.left, r.top, r.right, r.bottom, R); ctx.fill(); }
    if (w > 0) {
      ctx.strokeStyle = st.borderTopColor; ctx.lineWidth = w;
      path(r.left + w / 2, r.top + w / 2, r.right - w / 2, r.bottom - w / 2, Math.max(0, R - w / 2)); ctx.stroke();
    }
    return true;
  }

  function drawSvg(ctx, svg, r) {
    const vb = svg.viewBox && svg.viewBox.baseVal;
    const W = r.width, H = r.height; if (!W || !H) return;
    let sx = 1, sy = 1, tx = 0, ty = 0;
    if (vb && vb.width && vb.height) {
      const par = (svg.getAttribute('preserveAspectRatio') || 'xMidYMid meet').split(/\s+/);
      sx = W / vb.width; sy = H / vb.height;
      if (par[0] !== 'none') {
        const s = par[1] === 'slice' ? Math.max(sx, sy) : Math.min(sx, sy); sx = sy = s;
        const al = par[0];
        const fx = /xMid/.test(al) ? 0.5 : /xMax/.test(al) ? 1 : 0, fy = /YMid/.test(al) ? 0.5 : /YMax/.test(al) ? 1 : 0;
        tx = (W - vb.width * s) * fx; ty = (H - vb.height * s) * fy;
      }
      tx -= vb.x * sx; ty -= vb.y * sy;
    }
    ctx.save();
    ctx.beginPath(); ctx.rect(r.left, r.top, W, H); ctx.clip();
    ctx.translate(r.left + tx, r.top + ty); ctx.scale(sx, sy);
    svg.querySelectorAll('path').forEach((p) => {
      const d = p.getAttribute('d'); if (!d) return;
      const st = cs(p); const f = st.fill;
      ctx.fillStyle = (!f || f === 'none') ? 'transparent' : f;
      ctx.fill(new Path2D(d));
      if (st.stroke && st.stroke !== 'none' && px(st.strokeWidth)) { ctx.strokeStyle = st.stroke; ctx.lineWidth = px(st.strokeWidth); ctx.stroke(new Path2D(d)); }
    });
    svg.querySelectorAll('line').forEach((l) => {
      const st = cs(l); ctx.strokeStyle = st.stroke; ctx.lineWidth = px(st.strokeWidth) || 1;
      ctx.beginPath(); ctx.moveTo(l.x1.baseVal.value, l.y1.baseVal.value); ctx.lineTo(l.x2.baseVal.value, l.y2.baseVal.value); ctx.stroke();
    });
    ctx.restore();
  }

  // glyph positions of a section, read before any probe is in the page
  function readText(sec) {
    const textEls = new Set(); const runs = [];
    const tw = document.createTreeWalker(sec, NodeFilter.SHOW_TEXT);
    for (let n = tw.nextNode(); n; n = tw.nextNode()) {
      const el = n.parentElement; if (!el || !n.data.trim()) continue;
      if (el.closest('svg')) continue;
      const chars = [];
      const rg = document.createRange();
      for (let i = 0; i < n.length; i++) {
        const c = n.data[i]; if (/\s/.test(c)) continue;
        let j = i + 1;                                  // keep surrogate pairs together
        if (c.charCodeAt(0) >= 0xd800 && c.charCodeAt(0) < 0xdc00 && j < n.length) j++;
        rg.setStart(n, i); rg.setEnd(n, j);
        const rc = rg.getBoundingClientRect();
        if (rc.width || rc.height) chars.push([n.data.slice(i, j), rc.left, rc.right, rc.top, rc.bottom]);
        i = j - 1;
      }
      if (chars.length) { runs.push({ n, el, chars }); textEls.add(el); }
    }
    return { runs, textEls };
  }

  /* prepare(sections): read the glyph positions and baselines of all these pages at once (the baseline
     probes go in and out once, so the page is laid out once, not again before every page); paint() then
     only draws.  release() forgets them (call it before the page changes). */
  let prepared = null;
  P.prepare = function (secs) {
    const d = secs.map(readText);
    const all = new Set(); d.forEach((x) => x.textEls.forEach((el) => all.add(el)));
    const BL = baselines(all);
    prepared = new Map(secs.map((s, i) => [s, { runs: d[i].runs, BL }]));
  };
  P.release = function () { prepared = null; };

  /* paint section `sec` -> canvas of round(width*dsf*scale) x round(height*dsf*scale) device pixels */
  P.paint = function (sec, dsf, scale) {
    scale = scale || 1;
    const R0 = sec.getBoundingClientRect();
    const k = dsf * scale;
    const cv = document.createElement('canvas');
    cv.width = Math.round(R0.width * k);
    cv.height = Math.round(R0.height * k);
    const ctx = cv.getContext('2d');
    if (!ctx) throw new Error('메모리가 부족해 쪽 그림을 만들지 못했습니다 — 다른 탭이나 앱을 닫고 다시 시도하세요');
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, cv.width, cv.height);
    // everything below is in viewport CSS px; one transform maps it to the canvas
    ctx.setTransform(k, 0, 0, k, -R0.left * k, -R0.top * k);
    const zc = new Map(), sc = new Map();

    // 1. every glyph position and baseline (read by prepare() for all pages at once, else here)
    let pre = prepared && prepared.get(sec);
    if (!pre) { const d = readText(sec); pre = { runs: d.runs, BL: baselines(d.textEls) }; }
    const runs = pre.runs, BL = pre.BL;
    const textByNode = new Map(runs.map((r) => [r.n, r]));

    // underline: declared on an element, drawn under all of its text
    function decoOf(el) {
      for (let a = el; a && a !== sec.parentElement; a = a.parentElement) {
        const st = cs(a);
        if ((st.textDecorationLine || st.textDecoration || '').includes('underline')) return { el: a, st };
        if (st.display === 'inline-block' && a !== el) break;
      }
      return null;
    }

    // text that wraps over several lines (re-typeset styles), or whose element's baseline probe sits on
    // another line (its last line holds only child elements): each glyph on the baseline of its own line.
    // The baseline lies a fixed distance below the top of a glyph box for a given font: measured once per
    // font on a probe outside the page.  Single-line elements (the original layout) keep the probe baseline.
    const elMode = new Map(), fontOff = new Map();
    function perLine(run) {
      const el = run.el;
      if (elMode.has(el)) return elMode.get(el);
      const b = BL.get(el); let lo = Infinity, hi = -Infinity, h = 0, on = false;
      for (const r of runs) {
        if (r.el !== el) continue;
        for (const c of r.chars) {
          if (c[3] < lo) lo = c[3]; if (c[3] > hi) hi = c[3]; h = Math.max(h, c[4] - c[3]);
          if (c[3] - 1 <= b && b <= c[4] + 1) on = true;
        }
      }
      const m = hi - lo > 0.5 * h || !on;
      elMode.set(el, m); return m;
    }
    function offOf(ch, st, z) {
      const key = `${st.fontStyle}|${st.fontWeight}|${st.fontSize}|${st.fontFamily}|${ch}`;
      let o = fontOff.get(key);
      if (o === undefined) {
        const d = document.createElement('div');
        d.style.cssText = 'position:absolute;left:-9999px;top:0;white-space:nowrap;line-height:normal;letter-spacing:0';
        const s = document.createElement('span');
        s.style.fontStyle = st.fontStyle; s.style.fontWeight = st.fontWeight; s.style.fontSize = st.fontSize; s.style.fontFamily = st.fontFamily;
        const t = document.createTextNode(ch); s.appendChild(t);
        const p = document.createElement('span'); p.style.cssText = 'display:inline-block;width:0;height:0;vertical-align:baseline';
        s.appendChild(p); d.appendChild(s); document.body.appendChild(d);
        const rg = document.createRange(); rg.setStart(t, 0); rg.setEnd(t, t.length);
        o = p.getBoundingClientRect().top - rg.getBoundingClientRect().top;
        d.remove(); fontOff.set(key, o);
      }
      return o * z;
    }

    function drawText(run) {
      const el = run.el, st = cs(el);
      if (st.visibility === 'hidden' || st.opacity === '0') return;
      const z = zoomOf(el, sec, zc), sx = sxOf(el, sec, sc);
      const size = px(st.fontSize) * z;
      ctx.font = `${st.fontStyle} ${st.fontWeight} ${size}px ${st.fontFamily}`;
      const sw = px(st.webkitTextStrokeWidth) * z;
      ctx.fillStyle = st.color; ctx.strokeStyle = st.webkitTextStrokeColor || st.color; ctx.lineWidth = sw;
      ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
      if (perLine(run)) {
        const o = offOf(/[\uac00-\ud7a3]/.test(run.chars[0][0]) ? '\uac00' : 'x', st, z), lines = [];
        for (const ch of run.chars) {
          const b = Math.round((ch[3] + o) * k) / k;
          let L = lines[lines.length - 1];
          if (!L || Math.abs(L.bl - b) > 0.5 * (ch[4] - ch[3])) { L = { bl: b, l: ch[1], r: ch[2] }; lines.push(L); }
          L.r = ch[2];
          ctx.save(); ctx.translate(ch[1], L.bl); if (sx !== 1) ctx.scale(sx, 1);
          ctx.fillText(ch[0], 0, 0); if (sw > 0) ctx.strokeText(ch[0], 0, 0);
          ctx.restore();
        }
        const d = decoOf(el);
        if (d) {
          const ds = d.st; const th = (px(ds.textDecorationThickness) || Math.max(1, size / 16)) * zoomOf(d.el, sec, zc);
          const off = px(ds.textUnderlineOffset) * zoomOf(d.el, sec, zc);
          ctx.fillStyle = ds.textDecorationColor || st.color;
          for (const L of lines) ctx.fillRect(L.l, L.bl + off, L.r - L.l, th);
        }
        return;
      }
      const bl = Math.round(BL.get(el) * k) / k;      // browsers put the baseline on a whole device pixel
      for (const [c, l] of run.chars) {
        ctx.save(); ctx.translate(l, bl); if (sx !== 1) ctx.scale(sx, 1);
        ctx.fillText(c, 0, 0); if (sw > 0) ctx.strokeText(c, 0, 0);
        ctx.restore();
      }
      const d = decoOf(el);
      if (d) {
        const ds = d.st; const th = (px(ds.textDecorationThickness) || Math.max(1, size / 16)) * zoomOf(d.el, sec, zc);
        const off = px(ds.textUnderlineOffset) * zoomOf(d.el, sec, zc);
        const c0 = run.chars[0], c1 = run.chars[run.chars.length - 1];
        ctx.fillStyle = ds.textDecorationColor || st.color;
        ctx.fillRect(c0[1], bl + off, c1[2] - c0[1], th);
      }
    }

    function paintEl(el, clipStack) {
      const st = cs(el);
      if (st.display === 'none') return;
      const r = el.getBoundingClientRect();
      const tag = el.tagName.toLowerCase();
      const shown = st.visibility !== 'hidden' && st.opacity !== '0';
      if (tag === 'svg') { if (shown) drawSvg(ctx, el, r); return; }
      if (shown && (r.width || r.height)) {
        const rad = px(st.borderTopLeftRadius) * zoomOf(el, sec, zc);
        if (rad > 0 && roundBox(ctx, r, st, rad, zoomOf(el, sec, zc))) { /* rounded box drawn */ }
        else {
          if (visible(st.backgroundColor)) { ctx.fillStyle = st.backgroundColor; ctx.fillRect(r.left, r.top, r.width, r.height); }
          const coll = (tag === 'td' || tag === 'th') && el.closest('table') && cs(el.closest('table')).borderCollapse === 'collapse';
          drawBorders(ctx, el, r, st, coll, zoomOf(el, sec, zc));
        }
        if (tag === 'img' && el.complete && el.naturalWidth) ctx.drawImage(el, r.left, r.top, r.width, r.height);
      }
      const clip = st.overflow === 'hidden' && el !== sec && tag !== 'td';
      if (clip) { ctx.save(); ctx.beginPath(); ctx.rect(r.left, r.top, r.width, r.height); ctx.clip(); }
      for (let c = el.firstChild; c; c = c.nextSibling) {
        if (c.nodeType === 3) { const run = textByNode.get(c); if (run) drawText(run); }
        else if (c.nodeType === 1) paintEl(c);
      }
      if (clip) ctx.restore();
      if (shown && st.outlineStyle && st.outlineStyle !== 'none' && px(st.outlineWidth)) {
        const zz = zoomOf(el, sec, zc), w = px(st.outlineWidth) * zz, o = px(st.outlineOffset) * zz;
        ctx.fillStyle = st.outlineColor;
        const fr = el.getClientRects();                // an inline box broken over lines: one outline per piece
        for (const q of (fr.length > 1 ? fr : [r])) {
          const x0 = q.left - o - w, y0 = q.top - o - w, x1 = q.right + o + w, y1 = q.bottom + o + w;
          ctx.fillRect(x0, y0, x1 - x0, w); ctx.fillRect(x0, y1 - w, x1 - x0, w);
          ctx.fillRect(x0, y0, w, y1 - y0); ctx.fillRect(x1 - w, y0, w, y1 - y0);
        }
      }
    }
    paintEl(sec);
    return cv;
  };

  /* raw render read-out: glyph x positions per line (engine/pages.js raw) */
  P.chars = function (DSF) {
    const S = DSF; const out = {};
    document.querySelectorAll('section.page').forEach((sec) => {
      const r0 = sec.getBoundingClientRect();
      sec.querySelectorAll('.ln[data-id]').forEach((el) => {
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
  };

  /* line geometry read-out (engine/pages.js render) */
  P.boxes = function (DSF) {
    const S = DSF; const out = {};
    const secs = [...document.querySelectorAll('section.page')];
    secs.forEach((sec) => {
      const r0 = sec.getBoundingClientRect();
      sec.querySelectorAll('.ln[data-id]').forEach((el) => {
        const r = el.getBoundingClientRect();
        const c = getComputedStyle(el);
        out[el.dataset.id] = { x0: (r.left - r0.left) * S, y0: (r.top - r0.top) * S, x1: (r.right - r0.left) * S, y1: (r.bottom - r0.top) * S,
          j: el.classList.contains('j'), ra: el.classList.contains('ra'), page: secs.indexOf(sec) + 1,
          ls: parseFloat(c.letterSpacing) || 0, ws: parseFloat(c.wordSpacing) || 0, fs: parseFloat(el.style.fontSize) || 0,
          tf: el.style.transform || '', role: el.dataset.r || '', text: el.textContent };
      });
      const rules = [];
      sec.querySelectorAll('.rc,.hl,.vl').forEach((el) => {
        const r = el.getBoundingClientRect();
        rules.push({ k: el.className.split(' ')[0], x0: (r.left - r0.left) * S, y0: (r.top - r0.top) * S, x1: (r.right - r0.left) * S, y1: (r.bottom - r0.top) * S,
          notop: el.style.borderTopStyle === 'none' || el.style.borderTop === 'none' });
      });
      out['__rules' + (secs.indexOf(sec) + 1)] = rules;
    });
    return out;
  };

  G.EKPaint = P;
})(typeof window !== 'undefined' ? window : globalThis);
