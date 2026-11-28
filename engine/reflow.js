/* examkit reflow paginator (runs inside exam.html of a re-typeset style, engine/reflow.py).
   The items of the exam sit once in a hidden column of the right width (#rf-src); when the fonts are in,
   this script
     1. picks each choice list's layout from the choices' natural widths (one row of five, 3+2 / 2+2,
        two columns, one per line) and shrinks positioned diagrams that are wider than the column;
     2. measures every item and the line boxes inside it (text lines, pictures, table rows; a box's border is
        kept with its first / last line);
     3. fills columns and pages greedily: an item that fits is placed whole; a passage / text / table is
        split between two lines (at least two lines on each side, three when it would start low in a
        column) and continues in the next column — a split box simply has no bottom / top edge there; a
        question moves to the next column whole unless it is taller than a column; a group instruction
        goes along with the start of what follows it; the answer key gets a page of its own;
     4. puts header / footer (templates #rf-h1 first page, #rf-h2 even, #rf-h3 odd, #rf-ft) on every page and
        fills in the page numbers.
   Pieces of a split item are windows on a copy of it (overflow:hidden), so Chromium (PDF, screenshots)
   and web/painter.js draw exactly the same thing.  Sets body[data-ready] when done (the page contract of
   engine/pages.js and web/local.js).  No ::before/::after, no transforms: the painter draws elements. */
(function (G) {
  'use strict';
  const R = {};
  const px = (v) => parseFloat(v) || 0;
  const tick = () => new Promise((r) => setTimeout(r, 0));

  async function fontsReady() {
    for (let i = 0; i < 3; i++) {
      document.body.getBoundingClientRect();          // laid out: the fonts for these characters are asked for
      try { await document.fonts.ready; } catch (e) { /* */ }
      await tick();
      if (i && document.fonts.status === 'loaded') break;
    }
  }

  /* 1. choice layouts --------------------------------------------------------------------------- */
  function chooseChoices(box) {
    const chs = [...box.children];
    const n = chs.length; if (n < 2) return;
    const hint = box.dataset.hint || 'auto';
    if (hint === 'list') return;
    const W = box.getBoundingClientRect().width;
    const fs = px(getComputedStyle(box).fontSize);
    const gap = 0.8 * fs;
    // natural one-line width of each choice
    const saved = chs.map((c) => c.getAttribute('style'));
    chs.forEach((c) => { c.style.display = 'inline-flex'; c.style.whiteSpace = 'nowrap'; c.style.width = 'auto'; });
    box.style.display = 'block';
    const ws = chs.map((c) => c.getBoundingClientRect().width + 0.5 * fs);
    chs.forEach((c, i) => { if (saved[i] === null) c.removeAttribute('style'); else c.setAttribute('style', saved[i]); });
    box.style.display = '';
    const mx = Math.max(...ws);
    const opts = [];
    if (n <= 5) opts.push(n);
    if (n > 3) opts.push(3);
    if (n === 4 || n === 5) opts.push(2);
    if (n > 2 && n !== 4 && n !== 5) opts.push(2);
    for (const k of opts) {
      const cell = (W - (k - 1) * gap) / k;
      if (mx <= cell && k > 1) {
        if (k === 3 && n === 4) continue;
        box.classList.add('g', 'g' + k);
        if (k !== 2 && k !== 3 && k !== 5) box.style.gridTemplateColumns = `repeat(${k},1fr)`;
        return;
      }
    }
  }

  // a diagram of positioned lines: as tall as its lines reach, narrowed to the column when wider
  function fitFixed(el) {
    const r0 = el.getBoundingClientRect(), avail = el.parentElement.getBoundingClientRect().width;
    let right = r0.width, bottom = r0.height;
    el.querySelectorAll('.rf-fx').forEach((x) => { const q = x.getBoundingClientRect(); right = Math.max(right, q.right - r0.left); bottom = Math.max(bottom, q.bottom - r0.top); });
    const s = right > avail + 0.5 ? avail / right : 1;
    const sc = (v) => (px(v) * s) + 'px';
    if (s !== 1) el.querySelectorAll('.rf-fx').forEach((x) => {
      const c = getComputedStyle(x);
      x.style.left = sc(c.left); x.style.top = sc(c.top); x.style.fontSize = sc(c.fontSize);
    });
    el.style.width = (Math.min(right, avail / s) * s) + 'px';
    el.style.height = ((bottom + 4) * s) + 'px';
  }

  /* 2. measuring -------------------------------------------------------------------------------- */
  function measure(el) {
    const r = el.getBoundingClientRect();
    const it = { el, h: r.height, gap: px(getComputedStyle(el).marginTop), k: el.dataset.k || 'text', span: el.dataset.span === '1', L: null };
    if (it.k === 'q') {                                // a question may break only inside its passage / 보기 parts
      const st = el.querySelector(':scope>.rf-stem'), pa = el.querySelector(':scope>.rf-parts');
      const ch = el.querySelector(':scope>.rf-chs,:scope>.rf-ctbl,:scope>.rf-after');
      it.qa = st ? st.getBoundingClientRect().bottom - r.top : 0;
      it.qb = ch ? ch.getBoundingClientRect().top - r.top : it.h;
      it.parts = pa && pa.querySelector('.rf-box,.rf-bogi,.rf-qtext') ? pa.getBoundingClientRect().height : 0;
    }
    return it;
  }

  // merged vertical intervals [top, bottom, kind] of the item's lines (relative to its top); kind 1 = text line
  function lines(it) {
    if (it.L) return it.L;
    const el = it.el, top = el.getBoundingClientRect().top;
    const iv = [];
    const rg = document.createRange();
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = tw.nextNode(); n; n = tw.nextNode()) {
      if (!n.data.trim()) continue;
      const pe = n.parentElement;
      if (!pe || pe.closest('.rf-atom,table,.katex,svg')) continue;
      rg.selectNodeContents(n);
      for (const q of rg.getClientRects()) if (q.height > 0.5 && q.width > 0) iv.push([q.top - top, q.bottom - top, 1]);
    }
    el.querySelectorAll('.rf-atom,tr,.katex,img').forEach((a) => {
      if (a.tagName !== 'TR' && a.parentElement.closest('.rf-atom')) return;
      const q = a.getBoundingClientRect();
      if (q.height > 0.5) iv.push([q.top - top, q.bottom - top, a.tagName === 'TR' || a.classList.contains('katex') ? 1 : 2]);
    });
    // a box's top edge stays with its first line, its bottom edge with its last line
    el.querySelectorAll('.rf-box,.rf-bogi').forEach((b) => {
      const q = b.getBoundingClientRect(), cs = getComputedStyle(b);
      const lh = px(cs.lineHeight) || px(cs.fontSize) * 1.6;
      iv.push([q.top - top - 0.6 * lh, q.top - top + px(cs.paddingTop) + px(cs.borderTopWidth) + lh, 0]);
      iv.push([q.bottom - top - px(cs.paddingBottom) - px(cs.borderBottomWidth) - lh, q.bottom - top, 0]);
    });
    iv.sort((a, b) => a[0] - b[0]);
    const L = [];
    for (const v of iv) {
      const l = L[L.length - 1];
      if (l && v[0] < l[1] - 1) { l[1] = Math.max(l[1], v[1]); l[2] = Math.max(l[2], v[2]); l[3] += v[2] === 1 ? 1 : 0; }
      else L.push([v[0], v[1], v[2], v[2] === 1 ? 1 : 0]);
    }
    it.L = L;
    return L;
  }

  // the lowest cut in (a, lim] between two lines; min lines before / after (within [lo, hi] when given:
  // a question's cut lies in its parts, with two lines of them on each side)
  function cutAt(it, a, lim, minBefore, minAfter, lo, hi) {
    const L = lines(it);
    let best = null;
    for (let i = 0; i + 1 < L.length; i++) {
      const c = (L[i][1] + L[i + 1][0]) / 2;
      if (c <= a + 1 || c > lim) continue;
      if (lo !== undefined && (c < lo || c > hi)) continue;
      let before = 0, after = 0, inA = 0, inB = 0;
      for (const l of L) {
        const n = Math.max(1, l[3]);
        if (l[0] >= a - 1 && l[1] <= c) { before += n; if (lo !== undefined && l[0] >= lo - 1) inA += n; }
        else if (l[0] >= c) { after += n; if (lo !== undefined && l[1] <= hi + 1) inB += n; }
      }
      if (before < minBefore || after < minAfter) continue;
      if (lo !== undefined && (inA < 2 || inB < 2)) continue;
      if (best === null || c > best) best = c;
    }
    return best;
  }

  // height of an item's first n text lines (with what is kept with them)
  function firstLines(it, n) {
    const L = lines(it); let k = 0;
    for (let i = 0; i < L.length; i++) {
      k += Math.max(1, L[i][3]);
      if (k >= n) return i + 1 < L.length ? (L[i][1] + L[i + 1][0]) / 2 : it.h;
    }
    return it.h;
  }

  /* 3. pages ------------------------------------------------------------------------------------ */
  function Pager(cfg) {
    const out = document.getElementById('rf-out');
    const P = { pages: [], cur: null, ci: 0, y: 0 };
    const tpl = (id) => { const t = document.getElementById(id); return t ? t.content.cloneNode(true) : document.createTextNode(''); };
    P.make = function (n, span) {
      const sec = document.createElement('section'); sec.className = 'page';
      const pg = document.createElement('div'); pg.className = 'rf-pg';
      sec.appendChild(pg); out.appendChild(sec);
      const head = document.createElement('div'); head.className = 'rf-head';
      head.style.cssText = `top:${cfg.mt}px;left:${cfg.ml}px;right:${cfg.mr}px`;
      head.appendChild(tpl(n === 1 ? 'rf-h1' : (n % 2 ? 'rf-h3' : 'rf-h2')));
      const foot = document.createElement('div'); foot.className = 'rf-foot';
      foot.style.cssText = `bottom:${cfg.mb}px;left:${cfg.ml}px;right:${cfg.mr}px`;
      foot.appendChild(tpl('rf-ft'));
      pg.appendChild(head); pg.appendChild(foot);
      const sr = sec.getBoundingClientRect(), hr = head.getBoundingClientRect(), fr = foot.getBoundingClientRect();
      const top = hr.height > 1 ? hr.bottom - sr.top + cfg.headGap : cfg.mt;
      const bot = fr.height > 1 ? fr.top - sr.top - cfg.footGap : cfg.pageH - cfg.mb;
      const W = cfg.pageW - cfg.ml - cfg.mr, nc = span ? 1 : cfg.cols, cw = (W - (nc - 1) * cfg.gap) / nc;
      const cols = [];
      for (let c = 0; c < nc; c++) {
        const d = document.createElement('div'); d.className = 'rf-col rf-ctx';
        d.style.cssText = `left:${cfg.ml + c * (cw + cfg.gap)}px;top:${top}px;width:${cw}px;height:${bot - top}px`;
        pg.appendChild(d); cols.push({ el: d, h: bot - top });
      }
      if (cfg.rule && nc > 1) {
        for (let c = 1; c < nc; c++) {
          const r = document.createElement('div'); r.className = 'rf-rule';
          r.style.cssText = `left:${cfg.ml + c * (cw + cfg.gap) - cfg.gap / 2}px;top:${top - cfg.headGap}px;height:${bot - top + cfg.headGap}px`;
          pg.appendChild(r);
        }
      }
      return { sec, pg, cols, used: 0 };
    };
    P.newPage = function (span) {
      P.cur = P.make(P.pages.length + 1, span); P.pages.push(P.cur); P.ci = 0; P.y = 0;
    };
    P.col = () => P.cur.cols[P.ci];
    P.next = function () {
      P.ci++; P.y = 0;
      if (P.ci >= P.cur.cols.length) P.newPage(false);
    };
    P.place = function (it, a, b, top) {
      let node;
      if (a <= 0.5 && b >= it.h - 0.5) { node = it.el.cloneNode(true); node.style.margin = '0'; }
      else {
        node = document.createElement('div'); node.className = 'rf-win';
        node.style.height = (b - a) + 'px';
        const c = it.el.cloneNode(true); c.style.margin = '0'; c.style.marginTop = (-a) + 'px';
        node.appendChild(c);
      }
      node.style.position = 'absolute'; node.style.left = '0'; node.style.width = '100%'; node.style.top = top + 'px';
      P.col().el.appendChild(node); P.cur.used++;
    };
    return P;
  }

  function paginate(cfg) {
    const src = document.getElementById('rf-src');
    src.querySelectorAll('.rf-chs').forEach(chooseChoices);
    src.querySelectorAll('.rf-fixed').forEach(fitFixed);
    const items = [...src.querySelectorAll('.rf-flow>.rf-it, .rf-full>.rf-it')].map(measure);
    const P = Pager(cfg);
    // the height of a column on a later page (headers differ on page 1)
    const probe = P.make(2, false); const restH = probe.cols[0].h; probe.sec.remove();
    P.newPage(false);
    const free = { pass: 1, text: 1, tbl: 1, ans: 1 };
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (it.span) {                                    // the answer key: a page of its own, full width
        if (P.cur.used) P.newPage(true); else { P.cur.sec.remove(); P.pages.pop(); P.newPage(true); }
        P.place(it, 0, it.h, 0); P.y = it.h;
        if (i + 1 < items.length) P.newPage(false);
        continue;
      }
      if (it.k === 'instr' && i + 1 < items.length && P.y > 0) {   // stays with the start of what follows
        const nx = items[i + 1];
        const first = (free[nx.k] || nx.h > restH) ? firstLines(nx, 3) : nx.h;
        if (it.gap + it.h + nx.gap + first > P.col().h - P.y) P.next();
      }
      let off = 0;
      for (let guard = 0; guard < 500; guard++) {
        const g = (P.y > 0 && off === 0) ? it.gap : 0;
        const space = P.col().h - P.y - g;
        const rem = it.h - off;
        if (rem <= space + 0.5) { P.place(it, off, it.h, P.y + g); P.y += g + rem; break; }
        const tall = it.h - off > restH * 0.98;
        let cut = null;
        if (it.k === 'q' && tall && it.parts) {
          cut = cutAt(it, off, off + space, P.y > 0 ? 3 : 2, 2, it.qa, it.qb);
          if (cut === null && P.y > 0 && off === 0) { P.next(); continue; }   // the stem stays with its parts
        }
        if (cut === null && (free[it.k] || tall)) cut = cutAt(it, off, off + space, P.y > 0 ? 3 : 2, 2);
        else if (it.k === 'q' && it.parts > 0.22 * restH && space > 0.3 * restH) cut = cutAt(it, off, off + space, 3, 2, it.qa, it.qb);
        if (cut === null && P.y > 0) { P.next(); continue; }
        if (cut === null) cut = cutAt(it, off, off + space, 1, 1) || cutAt(it, off, off + space, 1, 0) || (off + space);
        P.place(it, off, cut, P.y + g); off = cut; P.next();
      }
    }
    // an empty last page (a column break at the very end) goes
    const last = P.pages[P.pages.length - 1];
    if (last && !last.used && P.pages.length > 1) { last.sec.remove(); P.pages.pop(); }
    const N = P.pages.length;
    P.pages.forEach((p, i) => {
      p.sec.querySelectorAll('.rf-pno').forEach((e) => { e.textContent = String(i + 1); });
      p.sec.querySelectorAll('.rf-ptot').forEach((e) => { e.textContent = String(N); });
    });
    src.remove();
  }

  R.run = function (cfg) {
    (async () => {
      try {
        await fontsReady();
        paginate(cfg);
        await fontsReady();                              // header / footer fonts
      } catch (e) {
        let pg = document.querySelector('section.page .rf-pg');
        if (!pg) {
          const sec = document.createElement('section'); sec.className = 'page'; pg = document.createElement('div'); pg.className = 'rf-pg';
          sec.appendChild(pg); (document.getElementById('rf-out') || document.body).appendChild(sec);
        }
        const d = document.createElement('div'); d.className = 'rf-err'; d.textContent = 'reflow: ' + (e && e.stack || e);
        pg.appendChild(d);
        const s = document.getElementById('rf-src'); if (s) s.remove();
      } finally {
        document.body.dataset.ready = '1';
      }
    })();
  };
  G.EKReflow = R;
})(typeof window !== 'undefined' ? window : globalThis);
