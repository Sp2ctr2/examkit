"""Digital PDF input: a PDF with a real text layer (수능 PDFs, exports from 한글/Word, examkit's own output)
is read directly — exact text, fonts, rules, boxes and pictures from the PDF — instead of straightening
photos and reading them with OCR.

usage: python3 pdftext.py [--auto | --check] [pages..]        (EXAM=<exam dir>; `ek auto` runs --auto first)
  --check   exit 0 when src/ holds a usable text PDF, 10 when not (then the photo/OCR path is used)
  --auto    like no option, but exit 10 (doing nothing) when src/ holds no text PDF; pages that already
            have their scan, p{n}.py and c/p{n}.txt are kept (resume)

Writes the standard exam dir:
  config.json   profile "pdf" + profile_override from the PDF itself (paper, frame, columns/divider, content
                area, body font), title and meta (exam_title, subject, session, form, school, date, term, …),
                "source": "pdftext"
  scan/w{n}.png scan/wc{n}.png   the page rendered at the profile scale (1980 px wide; grey / colour), what
                the build fits its lines to and crops pictures from (also src/.pdf/<name>-<n>.png for the UI)
  p{n}.py       frame + the PDF's boxes (rect, 〈보기〉 bogi with the title gap in its top rule, open edges
                where a box continues in the next column), rules, answer blanks, pictures (img), page furniture
                (running header, page number, copyright line) drawn where the PDF has it
  c/p{n}.txt    text blocks per column / box / question part with the PDF's exact lines: **bold** from the
                fonts, __underline__ and ##boxed## from the drawn rules, »[N점], {n} short lines, font=/size=
A page's lines are matched to the text rows the build finds in the render (as for a photo); where that
would not pair them one to one the line gets its position from the PDF ({y=..,x=..,r=..}).
Runs in the browser too (Pyodide: pymupdf, numpy, OpenCV; no processes, one page at a time).
"""
import os, sys, re, json, glob, math, shutil, time

import numpy as np

E = os.environ.get('EXAM', '')
PW = 1980
FS = 32 / 30                    # build.py: font px = size option * FS
IMG_EXT = ('jpg', 'jpeg', 'png', 'webp', 'tif', 'tiff', 'bmp', 'heic')
CIRC = '①②③④⑤⑥⑦⑧⑨⑩'
PAPERS = {'A4': (210, 297), 'B4': (257, 364), 'A3': (297, 420), 'B5': (182, 257), 'A5': (148, 210),
          'Letter': (215.9, 279.4), 'Legal': (215.9, 355.6), '8절': (272, 394), '16절': (197, 272)}
NOT_APPLICABLE = 10


def _fitz():
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    return fitz


# ------------------------------------------------------------------ sources and the text-layer test
def pdf_sources(d):
    """the PDFs of src/ when src/ holds only PDFs (photos mixed in: the photo path)"""
    srcs = sorted(p for p in glob.glob(d + '/src/*') if os.path.isfile(p))
    pdfs = [p for p in srcs if p.lower().endswith('.pdf')]
    if not pdfs or any(p.lower().rsplit('.', 1)[-1] in IMG_EXT for p in srcs): return []
    return pdfs


_GOOD = re.compile(r'[가-힣ㄱ-ㆎᄀ-ᇿ A-Za-z0-9.,?!()\[\]<>{}「」『』‘’“”·…~～:;\'"/%+\-=〈〉《》○●□■△▲▽◇◆※→←↑↓⇒①-⑳ⓐ-ⓩ㉠-㉯㈀-㈎‐-―−　-〃〈-】ⅠⅡⅢⅣⅤⅰⅱⅲⅳⅴ°√∠△×÷±≤≥≠∴∵]')


def text_layer(doc, pages=None):
    """(ok, reason): the PDF's pages carry enough real, visible text (not a scan, not an OCR layer)"""
    n = len(doc)
    idx = pages or sorted({0, n // 2, n - 1})
    good_pages = 0; notes = []
    for i in idx:
        pg = doc[i]
        try: tr = pg.get_texttrace()
        except Exception: tr = []
        vis = inv = good = 0
        for t in tr:
            cs = [chr(c[0]) for c in t['chars'] if c[0] > 32]
            if t.get('type') == 3 or (t.get('opacity') is not None and t['opacity'] == 0): inv += len(cs); continue
            vis += len(cs); good += sum(1 for c in cs if _GOOD.match(c))
        area = abs(pg.rect.width * pg.rect.height) or 1
        big_img = 0.0
        try:
            for im in pg.get_image_info():
                r = im['bbox']; big_img = max(big_img, abs((r[2] - r[0]) * (r[3] - r[1])) / area)
        except Exception: pass
        ok = vis >= 30 and good >= 0.85 * vis and inv <= 0.3 * (vis + inv) and not (big_img > 0.7 and vis < 300)
        notes.append(f'{i + 1}쪽 글자 {vis} (정상 {good}, 숨김 {inv}, 그림 {big_img:.0%})')
        good_pages += ok
    ok = good_pages >= max(1, (len(idx) + 1) // 2)
    return ok, '; '.join(notes)


def usable(d):
    """the text PDFs of exam dir d, or [] (photos, scans, OCR'd scans)"""
    pdfs = pdf_sources(d)
    if not pdfs: return []
    fitz = _fitz()
    for p in pdfs:
        try:
            doc = fitz.open(p)
            if doc.needs_pass or not len(doc) or not text_layer(doc)[0]: return []
        except Exception: return []
    return pdfs


# ------------------------------------------------------------------ fonts
def font_name(f):
    f = f or ''
    try: f = f.encode('latin-1').decode('cp949')          # 한글 font names stored in the local code page
    except Exception: pass
    return f.split('+', 1)[1] if re.match(r'^[A-Z]{6}\+', f) else f


def font_style(name, flags=0):
    """-> (sans, bold, italic, alias): alias = a build.py FONTS name when the font is one of them"""
    n = name.lower().replace(' ', '')
    sans = bool(re.search(r'고딕|돋움|굴림|그래픽|디나루|헤드라인|gothic|dotum|gulim|sans|arial|helvet|malgun|맑은|arimo|verdana|tahoma|calibri|segoe|pretendard|spoqa|square', n))
    bold = bool(flags & 16) or bool(re.search(r'bold|black|heavy|semibold|demibold|견|태|굵|extrab|[-_,]bd$|[-_,]b$', n))
    italic = bool(flags & 2) or 'italic' in n or 'oblique' in n
    alias = None
    if re.search(r'times|tinos|liberationserif|georgia|cambria|garamond|bookantiqua|palatino|minion', n): alias = 'times'
    elif re.search(r'arial|arimo|liberationsans|helvetica', n): alias = 'arial'
    elif 'nanumgothic' in n or '나눔고딕' in n: alias = 'gothic'
    elif 'nanummyeongjo' in n or '나눔명조' in n: alias = 'myeongjo'
    elif 'notoserif' in n: alias = 'noto-serif'
    elif 'notosans' in n: alias = 'noto-sans'
    elif 'dotum' in n or '돋움' in n: alias = 'dotum'
    elif sans: alias = 'gothic'
    return sans, bold, italic, alias


class Ch:
    __slots__ = ('c', 'x0', 'y0', 'x1', 'y1', 'ox', 'oy', 'size', 'font', 'sans', 'bold', 'italic', 'alias', 'color',
                 'sp', 't3', 'ul', 'bx', 'used', 'pseudo')

    def __init__(self, **k):
        self.ul = self.bx = self.used = self.pseudo = False
        for a, v in k.items(): setattr(self, a, v)

    @property
    def top(self): return self.oy - 0.78 * self.size

    @property
    def bot(self): return self.oy + 0.12 * self.size

    @property
    def xc(self): return (self.x0 + self.x1) / 2


def white_boxes(page, s):
    """white filled rectangles (seq, x0, y0, x1, y1): what is drawn before one of them under it is hidden"""
    out = []
    try: drw = page.get_drawings()
    except Exception: return out
    for i, g in enumerate(drw):
        r = g['rect']
        if g.get('fill') is not None and _white(g['fill']) and g.get('type') == 'f' and (r.x1 - r.x0) * s > 15 and (r.y1 - r.y0) * s > 15:
            out.append((g.get('seqno', i), r.x0 * s, r.y0 * s, r.x1 * s, r.y1 * s))
    return out


def page_chars(page, s, gray, whites=()):
    """visible characters of the page in scan px (space characters only mark the next character .sp)"""
    try: tr = page.get_texttrace()
    except Exception: tr = []
    # font sizes as the text matrix makes them (the trace gives the font's own size)
    sizes = {}
    try:
        for b in page.get_text('rawdict')['blocks']:
            for l in b.get('lines', ()):
                for spn in l['spans']:
                    for ch in spn['chars']: sizes[(ch['c'], round(ch['origin'][0]), round(ch['origin'][1]))] = spn['size'] * s
    except Exception: pass
    out = []; H, W = gray.shape
    sp = False; prev = None
    for spn in tr:
        if spn.get('type') == 3 or (spn.get('opacity') is not None and spn['opacity'] <= 0.05): continue   # invisible (OCR layer)
        dx, dy = spn.get('dir', (1, 0))
        if abs(dy) > 0.02 or dx < 0 or spn.get('wmode'): continue      # rotated / vertical text: not body text
        fn = font_name(spn['font']); t3 = fn.startswith('Type3')
        sans, bold, italic, alias = font_style(fn, spn.get('flags', 0))
        seq = spn.get('seqno', 0)
        bb = spn['bbox']
        if any(ws > seq and bb[0] * s >= a - 1 and bb[1] * s >= b - 1 and bb[2] * s <= c + 1 and bb[3] * s <= d + 1 for (ws, a, b, c, d) in whites):
            continue                                                   # under a white box drawn later
        col = spn.get('color') or (0, 0, 0)
        for (u, _g, org, cb) in spn['chars']:
            c = chr(u) if u > 0 else ''
            ox, oy = org[0] * s, org[1] * s
            if prev is not None and (abs(oy - prev[1]) > 0.5 * spn['size'] * s or ox < prev[0] - 2): sp = False
            if not c or c.isspace() or c in '\u00a0\u3000\u200b\ufeff': sp = True; prev = (ox, oy); continue
            x0, y0, x1, y1 = (v * s for v in cb)
            size = sizes.get((c, round(org[0]), round(org[1]))) or spn['size'] * s
            # drawn? (clipped text, white text): ink in the render
            a = int(max(0, x0 + 0.12 * (x1 - x0))); bx_ = int(min(W, x1 - 0.12 * (x1 - x0)) + 1)
            t_ = int(max(0, oy - 0.8 * size)); bt = int(min(H, oy + 0.2 * size) + 1)
            if bx_ <= a or bt <= t_ or gray[t_:bt, a:bx_].min() > 235: sp = False; prev = (ox, oy); continue
            out.append(Ch(c=c, x0=x0, y0=y0, x1=x1, y1=y1, ox=ox, oy=oy, size=size, font=fn, sans=sans, bold=bold,
                          italic=italic, alias=alias, color=col, sp=sp, t3=t3))
            sp = False; prev = (x1, oy)
    # fake bold / stroked copies: the same character drawn twice at the same place -> once (a real font first)
    out.sort(key=lambda c: c.t3)
    keep = []; seen = {}
    q = 4.0
    for c in out:
        k = (c.c, int(c.ox // q), int(c.oy // q)); dup = None
        tol = max(2.0, 0.2 * c.size)
        for dxk in (-1, 0, 1):
            for dyk in (-1, 0, 1):
                for o in seen.get((k[0], k[1] + dxk, k[2] + dyk), ()):
                    if abs(o.ox - c.ox) < tol and abs(o.oy - c.oy) < tol: dup = o
        if dup is not None:
            if not c.t3 and dup.t3: pass
            dup.sp = dup.sp or c.sp
            continue
        seen.setdefault(k, []).append(c); keep.append(c)
    # Type3 glyphs (outlined text) take the style of a real-font neighbour on their line
    real = [c for c in keep if not c.t3]
    for c in keep:
        if not c.t3 or not real: continue
        nb = min(real, key=lambda o: abs(o.oy - c.oy) * 4 + abs(o.ox - c.ox))
        if abs(nb.oy - c.oy) < 0.3 * c.size:
            c.sans, c.bold, c.italic, c.alias, c.font = nb.sans, nb.bold, nb.italic, nb.alias, nb.font
    return keep


# ------------------------------------------------------------------ vector drawings
class Seg:
    """axis-parallel rule: horizontal (o='h': y=pos, a..b = x) or vertical (o='v': x=pos, a..b = y)"""
    __slots__ = ('o', 'pos', 'a', 'b', 'w', 'color', 'seq', 'used')

    def __init__(self, o, pos, a, b, w, color, seq):
        self.o, self.pos, self.a, self.b, self.w, self.color, self.seq, self.used = o, pos, min(a, b), max(a, b), w, color, seq, False

    @property
    def len(self): return self.b - self.a

    def __repr__(self): return f'{self.o}({self.pos:.1f}: {self.a:.1f}-{self.b:.1f} w{self.w:.1f})'


def _hex(c):
    if c is None: return None
    return '#%02x%02x%02x' % tuple(int(round(max(0, min(1, v)) * 255)) for v in c[:3])


def _white(c): return c is not None and min(c[:3]) >= 0.96


def page_vectors(page, s):
    """-> (segs, shapes, fills, images): rules (Seg), other stroked/filled paths (curves, diagonals, filled
    shapes: dict(d=svg path, bbox, w, stroke, fill)), filled rectangles (shading), image boxes — all in scan
    px, without what a later white box covers"""
    segs, shapes, fills = [], [], []
    try: drw = page.get_drawings()
    except Exception: drw = []
    whites = []
    for i, g in enumerate(drw):
        seq = g.get('seqno', i); r = g['rect']
        if g.get('fill') is not None and _white(g['fill']) and g.get('type') == 'f' and (r.x1 - r.x0) * s > 15 and (r.y1 - r.y0) * s > 15:
            whites.append((seq, r.x0 * s, r.y0 * s, r.x1 * s, r.y1 * s))
    for i, g in enumerate(drw):
        seq = g.get('seqno', i); typ = g.get('type') or ''
        stroke = g.get('color') if 's' in typ else None
        fill = g.get('fill') if 'f' in typ else None
        if stroke is not None and _white(stroke): stroke = None
        if fill is not None and _white(fill): fill = None
        if stroke is None and fill is None: continue
        w = max(0.5, (g.get('width') or 0) * s) if stroke is not None else 0
        items = g['items']
        kinds = {it[0] for it in items}
        r = g['rect']; bb = (r.x0 * s, r.y0 * s, r.x1 * s, r.y1 * s)
        # thin filled rectangles are rules (Word/Chromium draw borders this way)
        if fill is not None and stroke is None and kinds <= {'re', 'qu'} and len(items) <= 4:
            done = True
            for it in items:
                rr = it[1].rect if it[0] == 'qu' else it[1]
                x0, y0, x1, y1 = rr.x0 * s, rr.y0 * s, rr.x1 * s, rr.y1 * s
                if y1 - y0 <= 4.5 and x1 - x0 > y1 - y0: segs.append(Seg('h', (y0 + y1) / 2, x0, x1, y1 - y0, _hex(fill), seq))
                elif x1 - x0 <= 4.5 and y1 - y0 > x1 - x0: segs.append(Seg('v', (x0 + x1) / 2, y0, y1, x1 - x0, _hex(fill), seq))
                else: done = False
            if done: continue
            if len(items) == 1 and items[0][0] == 're':
                fills.append(dict(bbox=bb, fill=_hex(fill), seq=seq)); continue
        diag = sum(1 for it in items if it[0] == 'l' and abs(it[1].x - it[2].x) > 0.3 and abs(it[1].y - it[2].y) > 0.3)
        if stroke is not None and fill is None and kinds <= {'l', 're', 'qu'} and not (len(items) > 6 and diag):
            rest = []
            for it in items:
                if it[0] == 'l':
                    p, q = it[1], it[2]
                    if abs(p.y - q.y) < 0.3: segs.append(Seg('h', p.y * s, p.x * s, q.x * s, w, _hex(stroke), seq))
                    elif abs(p.x - q.x) < 0.3: segs.append(Seg('v', p.x * s, p.y * s, q.y * s, w, _hex(stroke), seq))
                    else: rest.append(it)
                else:
                    rr = it[1].rect if it[0] == 'qu' else it[1]
                    x0, y0, x1, y1 = rr.x0 * s, rr.y0 * s, rr.x1 * s, rr.y1 * s
                    for sg in (Seg('h', y0, x0, x1, w, _hex(stroke), seq), Seg('h', y1, x0, x1, w, _hex(stroke), seq),
                               Seg('v', x0, y0, y1, w, _hex(stroke), seq), Seg('v', x1, y0, y1, w, _hex(stroke), seq)):
                        segs.append(sg)
            if not rest: continue
            items = rest
        shapes.append(dict(d=_svgpath(items, s), bbox=bb, w=w, stroke=_hex(stroke), fill=_hex(fill), seq=seq,
                           curve='c' in kinds or len(items) > 12))
    imgs = []
    try:
        log = page.get_bboxlog()
        for j, (kind, bb) in enumerate(log):
            if kind == 'fill-image': imgs.append(dict(bbox=tuple(v * s for v in bb), seq=j))
    except Exception:
        for im in page.get_image_info():
            imgs.append(dict(bbox=tuple(v * s for v in im['bbox']), seq=0))
    # a white box drawn later hides what lies under it
    def covered(bb, seq):
        for (ws, a, b, c, d) in whites:
            if ws > seq and bb[0] >= a - 1 and bb[1] >= b - 1 and bb[2] <= c + 1 and bb[3] <= d + 1: return True
        return False
    out = []
    for g in segs:
        for (ws, a, b, c, d) in whites:
            if ws <= g.seq: continue
            if g.o == 'h' and b - 1 <= g.pos <= d + 1:
                if a - 1 <= g.a and g.b <= c + 1: g.b = g.a
                elif a - 1 <= g.a < c: g.a = c
                elif a < g.b <= c + 1: g.b = a
            if g.o == 'v' and a - 1 <= g.pos <= c + 1:
                if b - 1 <= g.a and g.b <= d + 1: g.b = g.a
                elif b - 1 <= g.a < d: g.a = d
                elif b < g.b <= d + 1: g.b = b
        if g.b - g.a > 0.5: out.append(g)
    shapes = [sh for sh in shapes if not covered(sh['bbox'], sh['seq'])]
    imgs = [im for im in imgs if not covered(im['bbox'], im['seq']) and im['bbox'][2] - im['bbox'][0] > 4 and im['bbox'][3] - im['bbox'][1] > 4]
    fills = [f for f in fills if not covered(f['bbox'], f['seq'])]
    return merge_segs(out), shapes, fills, imgs


def _svgpath(items, s):
    d = []; last = None
    for it in items:
        k = it[0]
        if k == 'l':
            p, q = it[1], it[2]
            if last is None or abs(last[0] - p.x) > 0.01 or abs(last[1] - p.y) > 0.01: d.append(f'M{p.x * s:.1f} {p.y * s:.1f}')
            d.append(f'L{q.x * s:.1f} {q.y * s:.1f}'); last = (q.x, q.y)
        elif k == 'c':
            p, c1, c2, q = it[1], it[2], it[3], it[4]
            if last is None or abs(last[0] - p.x) > 0.01 or abs(last[1] - p.y) > 0.01: d.append(f'M{p.x * s:.1f} {p.y * s:.1f}')
            d.append(f'C{c1.x * s:.1f} {c1.y * s:.1f} {c2.x * s:.1f} {c2.y * s:.1f} {q.x * s:.1f} {q.y * s:.1f}'); last = (q.x, q.y)
        elif k == 're':
            r = it[1]; d.append(f'M{r.x0 * s:.1f} {r.y0 * s:.1f}H{r.x1 * s:.1f}V{r.y1 * s:.1f}H{r.x0 * s:.1f}Z'); last = None
        elif k == 'qu':
            q = it[1]; d.append(f'M{q.ul.x * s:.1f} {q.ul.y * s:.1f}L{q.ur.x * s:.1f} {q.ur.y * s:.1f}L{q.lr.x * s:.1f} {q.lr.y * s:.1f}L{q.ll.x * s:.1f} {q.ll.y * s:.1f}Z'); last = None
    return ''.join(d)


def merge_segs(segs):
    """collinear touching pieces of one rule -> one Seg (boxes are often drawn a line of text at a time)"""
    out = []
    for o in 'hv':
        L = sorted((g for g in segs if g.o == o), key=lambda g: (round(g.pos), g.a))
        L.sort(key=lambda g: (g.pos, g.a))
        cur = []
        for g in L:
            hit = None
            for m in cur:
                if abs(m.pos - g.pos) <= max(1.2, 0.6 * max(m.w, g.w)) and g.a <= m.b + 2.5 and g.b >= m.a - 2.5 and abs(m.w - g.w) <= 1.5:
                    hit = m; break
            if hit:
                hit.b = max(hit.b, g.b); hit.a = min(hit.a, g.a); hit.w = max(hit.w, g.w)
            else:
                cur = [m for m in cur if abs(m.pos - g.pos) <= 3]
                ng = Seg(o, g.pos, g.a, g.b, g.w, g.color, g.seq); cur.append(ng); out.append(ng)
    # pieces joined late (sorted by position, not start): merge what now overlaps
    res = []
    for g in sorted(out, key=lambda g: (g.o, g.a)):
        m = next((m for m in res if m.o == g.o and abs(m.pos - g.pos) <= max(1.2, 0.6 * max(m.w, g.w)) and g.a <= m.b + 2.5
                  and g.b >= m.a - 2.5 and abs(m.w - g.w) <= 1.5), None)
        if m: m.a = min(m.a, g.a); m.b = max(m.b, g.b)
        else: res.append(g)
    return res


# ------------------------------------------------------------------ page structure
class Box:

    def __init__(self, x0, y0, x1, y1, w, top=True, bot=True, gap=None):
        self.x0, self.y0, self.x1, self.y1, self.w, self.top, self.bot, self.gap = x0, y0, x1, y1, w, top, bot, gap
        self.title = None; self.kind = 'rect'; self.inline = False; self.col = 0; self.done = False; self.tsize = None

    def inside(self, x, y, pad=0): return self.x0 - pad <= x <= self.x1 + pad and self.y0 - pad <= y <= self.y1 + pad

    @property
    def area(self): return (self.x1 - self.x0) * (self.y1 - self.y0)

    def __repr__(self): return f'Box({self.x0:.0f},{self.y0:.0f},{self.x1:.0f},{self.y1:.0f} {self.kind}{"" if self.top else " open-top"}{"" if self.bot else " open-bot"})'


def _cover(hs, y, a, b, tol):
    """parts of [a, b] covered by horizontal rules at y -> list of (x0, x1) (merged), the rules"""
    iv = []; used = []
    for g in hs:
        if abs(g.pos - y) <= tol and g.b > a - tol and g.a < b + tol:
            iv.append((max(a, g.a), min(b, g.b))); used.append(g)
    iv.sort(); m = []
    for p, q in iv:
        if m and p <= m[-1][1] + 3: m[-1] = (m[-1][0], max(m[-1][1], q))
        else: m.append((p, q))
    return m, used


def find_boxes(segs, minw=50, minh=20):
    """rectangles from vertical rule pairs of equal span with rules along their top/bottom (a gap in the top
    rule: 〈보기〉 box; no rule along an edge: open there — the box goes on in the next column)"""
    vs = sorted((g for g in segs if g.o == 'v' and g.len >= minh), key=lambda g: g.pos)
    hs = [g for g in segs if g.o == 'h']
    boxes = []
    usedv = set()
    for i, l in enumerate(vs):
        if id(l) in usedv: continue
        best = None
        for r in vs[i + 1:]:
            if r.pos - l.pos < minw or id(r) in usedv: continue
            tol = max(4.0, 1.5 * max(l.w, r.w))
            if abs(r.a - l.a) > tol or abs(r.b - l.b) > tol: continue
            a, b = min(l.a, r.a), max(l.b, r.b)
            top, tu = _cover(hs, a, l.pos, r.pos, tol); bot, bu = _cover(hs, b, l.pos, r.pos, tol)
            span = r.pos - l.pos
            tc = sum(q - p for p, q in top) / span; bc = sum(q - p for p, q in bot) / span
            if tc < 0.15 and bc < 0.15: continue
            cand = (l, r, a, b, top, tu, bot, bu, tc, bc)
            # the outermost pair whose top and bottom rules reach both sides (a table's frame, not a cell)
            if tc > 0.9 or bc > 0.9 or (len(top) == 2 and tc > 0.4): best = cand
            elif best is None: best = cand
        if best is None: continue
        l, r, a, b, top, tu, bot, bu, tc, bc = best
        w = max(l.w, r.w)
        bx = Box(l.pos - w / 2, a, r.pos + w / 2, b, w, top=tc >= 0.15, bot=bc >= 0.15)
        if len(top) == 2 and 0.3 < tc < 0.97:                   # 〈보기〉: title in the gap of the top rule
            bx.gap = (top[0][1], top[1][0]); bx.kind = 'bogi'
        for g in (l, r): g.used = True; usedv.add(id(g))
        for g in tu + bu: g.used = True
        boxes.append(bx)
    return boxes


class Page:
    pass


def analyse(page, n, s, PH, read=True):
    """render + read one page -> Page (all in scan px)"""
    fitz = _fitz()
    import cv2
    pix = page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
    img = np.full((PH, PW, 3), 255, np.uint8)
    h, w = min(PH, rgb.shape[0]), min(PW, rgb.shape[1]); img[:h, :w] = rgb[:h, :w]
    P = Page(); P.n = n; P.s = s
    P.rgb = img; P.gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    if not read: return P
    P.chars = page_chars(page, s, P.gray, white_boxes(page, s))
    P.segs, P.shapes, P.fills, P.imgs = page_vectors(page, s)
    return P


def page_layout(P, H):
    """frame, column dividers, header / footer zones of one page"""
    segs = P.segs; W = PW
    hs = [g for g in segs if g.o == 'h']; vs = [g for g in segs if g.o == 'v']
    P.border = None
    for bx in find_boxes([g for g in segs if g.len > 0.5 * min(W, H)], minw=0.6 * W, minh=0.5 * H):
        P.border = bx; break
    # column dividers: long vertical rules in the middle part of the page
    P.divs = []
    for g in sorted(vs, key=lambda g: -g.len):
        if g.used or g.len < 0.3 * H or not (0.2 * W < g.pos < 0.8 * W): continue
        if any(abs(g.pos - d.pos) < 0.1 * W for d in P.divs): continue
        P.divs.append(g); g.used = True
    P.divs.sort(key=lambda g: g.pos)
    top = P.border.y0 if P.border else 0
    bot = P.border.y1 if P.border else H
    chars = P.chars
    body_ch = [c for c in chars if top <= c.oy <= bot]
    # header: above the dividers' top / a full-width rule near the top; footer: below the dividers
    if P.divs:
        P.head = min(d.a for d in P.divs); P.foot = max(d.b for d in P.divs)
        # a header box / rule ending where the divider starts belongs to the header
    else:
        P.head = top; P.foot = bot
        xs = [c.x0 for c in body_ch] + [c.x1 for c in body_ch]
        cw = (max(xs) - min(xs)) if xs else W
        for g in sorted(hs, key=lambda g: g.pos):
            if g.len >= 0.7 * cw and g.pos < top + 0.3 * (bot - top):
                above = [c for c in body_ch if c.oy < g.pos]
                if len(above) < 0.25 * len(body_ch): P.head = g.pos + g.w / 2
        for g in sorted(hs, key=lambda g: -g.pos):
            if g.len >= 0.7 * cw and g.pos > top + 0.8 * (bot - top):
                below = [c for c in body_ch if c.oy > g.pos]
                if len(below) < 0.15 * len(body_ch): P.foot = g.pos - g.w / 2; break
        # page-number lines at the very bottom without a rule
        rows = group_rows([c for c in body_ch if c.oy > P.head])
        if rows:
            last = rows[-1]; t = ''.join(c.c for c in last).strip()
            if re.fullmatch(r'[-–—( ]*\d+\s*([/-]\s*\d+)?[-–—) ]*|\d+\s*쪽|-\s*\d+\s*-', t) and last[0].oy > top + 0.85 * (bot - top):
                P.foot = min(c.top for c in last) - 4
    if P.border:
        P.head = max(P.head, P.border.y0); P.foot = min(P.foot, P.border.y1)
        if not P.divs: P.head = P.border.y0 if P.head <= P.border.y0 else P.head
    # a header rule/box: the full-width rule just above the body top belongs to the header
    for g in hs:
        if not g.used and abs(g.pos - P.head) < 6 and g.len > 0.5 * W: g.used = 'head'


# ------------------------------------------------------------------ rows / fragments / text
def group_rows(chars):
    """characters -> rows (lists sorted by x) by overlapping glyph bands"""
    rows = []
    for c in sorted(chars, key=lambda c: c.oy):
        best = None; bo = 0
        for r in rows[-6:]:
            t, b = r[0], r[1]
            o = min(b, c.bot) - max(t, c.top)
            f = o / max(1e-6, min(c.bot - c.top, b - t))
            if f > bo: bo, best = f, r
        if best is not None and bo >= 0.45:
            best[2].append(c); best[0] = min(best[0], c.top) if c.size >= 0.8 * best[3] else best[0]
            best[1] = max(best[1], c.bot) if c.size >= 0.8 * best[3] else best[1]
            best[3] = max(best[3], c.size)
        else: rows.append([c.top, c.bot, [c], c.size])
    out = [sorted(r[2], key=lambda c: c.x0) for r in rows]
    out.sort(key=lambda r: np.median([c.oy for c in r]))
    return out


def em(cs): return float(np.median([c.size for c in cs])) if cs else 30.0


def split_frags(row, vcuts=(), gap_em=1.4):
    """a row -> fragments at wide gaps (and at vertical rules between characters); a bracketed blank
    "(      )" stays one fragment"""
    fr = [[row[0]]]
    for a, b in zip(row, row[1:]):
        e = max(a.size, b.size); gap = b.x0 - a.x1
        cut = any(a.x1 - 1 <= x <= b.x0 + 1 for x in vcuts)
        wide = gap > gap_em * e and not (a.c in '(（[〔「『<〈' and b.c in ')）]〕」』>〉')
        if cut or wide: fr.append([b])
        else: fr[-1].append(b)
    return fr


def frag_text(fr, markup=True):
    """characters of one fragment -> text with spaces from the PDF / the gaps, and inline markup"""
    out = []; state = dict(b=False, i=False, u=False, x=False)
    mk = dict(b='**', i='//', u='__', x='##')
    order = ('x', 'u', 'b', 'i')                    # outermost first
    def want(c):
        return dict(b=bool(c.bold), i=bool(c.italic), u=bool(c.ul), x=bool(c.bx))
    prev = None; pieces = []
    for c in fr:
        sp = ''
        if prev is not None:
            e = max(prev.size, c.size); gap = c.x0 - prev.x1
            edge = bool(prev.bx) != bool(c.bx)
            if c.sp or gap > (0.75 if edge else 0.3) * e:
                k = 1 if gap < 1.0 * e else max(2, int(round(gap / (0.45 * e))))      # wide gaps: as wide
                sp = ' ' * k
        pieces.append((sp, c)); prev = c
    if not markup: return ''.join(sp + c.c for sp, c in pieces)
    s = []
    for j, (sp, c) in enumerate(pieces):
        w = want(c)
        # close what ends here (inner first), keep spaces outside the markers
        closing = [k for k in reversed(order) if state[k] and not w[k]]
        if closing:
            for k in reversed(order):
                if state[k]: s.append(mk[k]); state[k] = False
        s.append(sp)
        for k in order:
            if w[k] and not state[k]: s.append(mk[k]); state[k] = True
        s.append(_esc(c.c))
    for k in reversed(order):
        if state[k]: s.append(mk[k])
    return ''.join(s)


def _esc(ch):
    return '\\$' if ch == '$' else ch


def clean_markup(t):
    for m in ('**', '//', '__', '##'):
        t = t.replace(m + m, '')                         # empty spans
    t = re.sub(r'(\*\*|//|__|##)( +)\1', r'\2', t)      # a span closed and reopened around a space
    return t


# ------------------------------------------------------------------ underlines, boxed words, blanks
def mark_inline(P):
    """underlines (short rules under characters) and boxed words (small rectangles around a word) -> char
    flags; rules under no text -> answer blanks"""
    chars = P.chars
    for g in P.segs:
        if g.used or g.len > 14: continue
        x, y = ((g.a + g.b) / 2, g.pos) if g.o == 'h' else (g.pos, (g.a + g.b) / 2)
        if any(c.x0 - 1 <= x <= c.x1 + 1 and c.top - 1 <= y <= c.bot + 1 for c in chars if abs(c.oy - y) < 2 * c.size): g.used = 'glyph'
    hs = [g for g in P.segs if g.o == 'h' and not g.used]
    vs = [g for g in P.segs if g.o == 'v' and (not g.used or g.used is True)]
    P.blanks = []
    bych = sorted(chars, key=lambda c: c.oy)
    oys = np.array([c.oy for c in bych]) if bych else np.zeros(0)
    for g in hs:
        if g.len > 0.9 * PW: continue
        lo = np.searchsorted(oys, g.pos - 0.6 * 60); hi = np.searchsorted(oys, g.pos + 2)
        cand = [c for c in bych[lo:hi] if -0.08 * c.size <= g.pos - c.oy <= 0.45 * c.size and c.x1 > g.a and c.x0 < g.b]
        if not cand: continue
        under = [c for c in cand if g.a - 2 <= c.xc <= g.b + 2]
        cov = (min(max(c.x1 for c in under), g.b) - max(min(c.x0 for c in under), g.a)) if under else 0   # span under the rule
        e = em(under) if under else 30
        grid = sum(1 for v in vs if (abs(v.pos - g.a) < 4 or abs(v.pos - g.b) < 4) and v.a - 3 <= g.pos <= v.b + 3)
        if under and cov >= 0.45 * g.len and g.len <= cov + 1.5 * e and not grid:
            for c in under: c.ul = True
            g.used = 'ul'
    # boxed words: rectangles of the text height around characters of one row
    P.inline_boxes = []
    for bx in list(P.boxes):
        h = bx.y1 - bx.y0
        if not (P.head < (bx.y0 + bx.y1) / 2 < P.foot): continue
        inside = [c for c in chars if bx.x0 - 2 <= c.xc <= bx.x1 + 2 and bx.y0 - 2 <= (c.top + c.bot) / 2 <= bx.y1 + 2]
        if not inside: continue
        e = em(inside)
        tw = max(c.x1 for c in inside) - min(c.x0 for c in inside)
        if h <= 1.9 * e and bx.x1 - bx.x0 <= tw + 1.5 * e and len({round(c.oy / (0.5 * e)) for c in inside}) <= 2:
            for c in inside: c.bx = True
            bx.inline = True; P.inline_boxes.append(bx)
    P.boxes = [b for b in P.boxes if not b.inline]
    # answer blanks: rules on their own (not a table's / bracket's: no vertical rule at either end)
    sides = [(v.pos, v.a, v.b) for v in vs] + [(x, bx.y0, bx.y1) for bx in P.boxes for x in (bx.x0, bx.x1)]
    for g in hs:
        if g.used or not (20 < g.len < 0.6 * PW and P.head < g.pos < P.foot): continue
        if any(abs(x - g.a) < 4 and a - 3 <= g.pos <= b + 3 for x, a, b in sides) and \
           any(abs(x - g.b) < 4 and a - 3 <= g.pos <= b + 3 for x, a, b in sides): continue       # a table's rule
        # a blank inside a line of text ("because ________ ." / a label on it): underlined space in the text
        row = [c for c in bych[np.searchsorted(oys, g.pos - 60):np.searchsorted(oys, g.pos + 20)]
               if -0.35 * c.size <= g.pos - c.oy <= 0.5 * c.size and not c.pseudo]
        inside = sorted((c for c in row if g.a - 2 <= c.xc <= g.b + 2), key=lambda c: c.x0)
        left = [c for c in row if c.x1 <= g.a + 4 and c.x1 > g.a - 3 * c.size]
        right = [c for c in row if c.x0 >= g.b - 4 and c.x0 < g.b + 3 * c.size]
        if (left or inside) and (right or inside) and (left or right):
            ref = (inside or left or right)[0]; e = ref.size
            xs = [g.a] + [v for c in inside for v in (c.x0, c.x1)] + [g.b]
            for a, b in zip(xs[::2], xs[1::2]):
                if a > g.a + 1 and b < g.b - 1 and b - a < 1.2 * e: continue       # a word space under the rule
                k = int(round((b - a) / e))
                for j in range(k):
                    x0 = a + (b - a) * j / k
                    P.chars.append(Ch(c='\u3000', x0=x0, y0=ref.y0, x1=x0 + (b - a) / k, y1=ref.y1, ox=x0, oy=ref.oy, size=ref.size,
                                      font=ref.font, sans=ref.sans, bold=False, italic=False, alias=ref.alias, color=ref.color,
                                      sp=False, t3=False, ul=True, pseudo=True))
            for c in inside: c.ul = True
            g.used = 'ul'; continue
        P.blanks.append(g); g.used = 'blank'


# ------------------------------------------------------------------ figures
def find_figures(P):
    """pictures: images and clusters of curved/filled drawings (with the boxes and text around them that
    belong to the picture) -> regions cropped from the render as img()"""
    seeds = [list(im['bbox']) for im in P.imgs if P.head - 5 < (im['bbox'][1] + im['bbox'][3]) / 2 < P.foot + 5]
    for sh in P.shapes:
        x0, y0, x1, y1 = sh['bbox']
        if sh['curve'] and (x1 - x0) * (y1 - y0) > 900 and P.head < (y0 + y1) / 2 < P.foot:
            seeds.append([x0, y0, x1, y1])
    for f in P.fills:
        x0, y0, x1, y1 = f['bbox']
        if f['fill'] and min(int(f['fill'][1:3], 16), int(f['fill'][3:5], 16), int(f['fill'][5:7], 16)) < 90 and (x1 - x0) * (y1 - y0) > 400:
            seeds.append([x0, y0, x1, y1])
    # merge overlapping / touching seeds
    def merge(rs, pad):
        rs = [list(r) for r in rs]; ch = True
        while ch:
            ch = False
            for i in range(len(rs)):
                for j in range(i + 1, len(rs)):
                    a, b = rs[i], rs[j]
                    if a[0] - pad <= b[2] and b[0] - pad <= a[2] and a[1] - pad <= b[3] and b[1] - pad <= a[3]:
                        rs[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]; del rs[j]; ch = True; break
                if ch: break
        return rs
    figs = merge(seeds, 12)
    # a box mostly filled by pictures is part of the picture (a table of pictures with captions)
    for bx in list(P.boxes):
        inner = [f for f in figs if bx.x0 - 3 <= f[0] and f[2] <= bx.x1 + 3 and bx.y0 - 3 <= f[1] and f[3] <= bx.y1 + 3]
        if inner and sum((f[2] - f[0]) * (f[3] - f[1]) for f in inner) >= 0.3 * bx.area:
            figs = [f for f in figs if f not in inner] + [[bx.x0 - bx.w, bx.y0 - bx.w, bx.x1 + bx.w, bx.y1 + bx.w]]
            P.boxes.remove(bx)
    figs = merge(figs, 4)
    # labels / captions inside the drawing; rules inside it
    for f in figs:
        for c in P.chars:
            if f[0] - 2 <= c.xc <= f[2] + 2 and f[1] - 2 <= (c.top + c.bot) / 2 <= f[3] + 2: c.used = 'fig'
        for g in P.segs:
            if g.used: continue
            if g.o == 'h' and f[0] - 3 <= g.a and g.b <= f[2] + 3 and f[1] - 3 <= g.pos <= f[3] + 3: g.used = 'fig'
            if g.o == 'v' and f[1] - 3 <= g.a and g.b <= f[3] + 3 and f[0] - 3 <= g.pos <= f[2] + 3: g.used = 'fig'
        for sh in P.shapes:
            x0, y0, x1, y1 = sh['bbox']
            if f[0] - 3 <= x0 and x1 <= f[2] + 3 and f[1] - 3 <= y0 and y1 <= f[3] + 3: sh['fig'] = True
    P.figs = [[int(math.floor(f[0])) - 2, int(math.floor(f[1])) - 2, int(math.ceil(f[2])) + 2, int(math.ceil(f[3])) + 2] for f in figs]


# ------------------------------------------------------------------ meta (title, subject, …) from furniture text
META_RE = [
    ('session', re.compile(r'제\s*\d+\s*교시')),
    ('form', re.compile(r'^(홀수형|짝수형|[A-Z가-하]\s*형)$')),
    ('copyright', re.compile(r'저작권|무단\s*전재|전재와\s*복제')),
    ('date', re.compile(r'\d{4}\s*년\s*\(?\s*\d+\s*\)?\s*월\s*\(?\s*\d+\s*\)?\s*일')),
    ('school', re.compile(r'\S+(초등|중|고등)?학교$')),
    ('exam_title', re.compile(r'학년도|시험|평가|고사|모의')),
    ('subject', re.compile(r'(?<![가-힣])(국어|영어|수학|사회|과학|한국사|탐구|역사|도덕|기술|가정|정보|물리|화학|생명|지구|English|Math)(?!능력)\S*\s*(영역|과목)?|과목\s*\(?.+\)?|\([^)]*(화법|작문|언어|매체|확률|미적분|기하)[^)]*\)')),
    ('term', re.compile(r'\d\s*학기|중간고사|기말고사|\d\s*차\s*(정기|지필)')),
]


def furniture_meta(texts):
    meta = {}
    for t in texts:
        t = t.strip()
        for k, rx in META_RE:
            if k in meta: continue
            m = rx.search(t)
            if not m: continue
            if k == 'subject':
                v = t if len(t) <= 24 else m.group(0)
                v = re.sub(r'^과목\s*', '', v).strip()
                v = re.sub(r'^\((.*)\)$', r'\1', v)
                meta[k] = v; break
            if k == 'exam_title' and len(t) < 6: continue
            meta[k] = m.group(0) if k in ('session', 'date') else t
            if k == 'exam_title':
                tm = META_RE[-1][1].search(t)
                if tm and 'term' not in meta: meta['term'] = tm.group(0)
                gm = re.search(r'(?<!\d)\(?\s*([1-6])\s*\)?\s*학년(?!도)', t)
                if gm: meta.setdefault('grade', gm.group(1))
            break
    return meta


# ------------------------------------------------------------------ the exam dir
def _f(v): return f'{v:.1f}'.rstrip('0').rstrip('.')


def _q(t): return json.dumps(t, ensure_ascii=False)


# ------------------------------------------------------------------ writing one page: furniture, boxes, blocks
LABEL_RE = re.compile(r'^(\[[A-Z가-하]\]|〔[A-Z가-하]〕|<[A-Z]>|【[A-Z가-하]】)$')
PTS_RE = re.compile(r'^\[\d+(\.\d+)?점\]$')
CONT_RE = re.compile(r'^\[?\s*((뒷면|다음\s*장|다음\s*쪽|다음\s*면|뒷장)\s*(에\s*)?계속)\s*\]?$')
QNUM_RE = re.compile(r'^\**(\d{1,2})\.')
INSTR_RE = re.compile(r'^\**\[\s*\d+\s*[～~\-–]\s*\d+\s*\]')


class Row:
    """one printed line of a block"""
    def __init__(self, chars, frags):
        self.chars = chars; self.frags = frags
        self.x0 = min(c.x0 for c in chars); self.x1 = max(c.x1 for c in chars)
        self.top = min(c.top for c in chars); self.bot = max(c.bot for c in chars)
        self.em = em(chars); self.kind = 'text'
        self.yc = (self.top + self.bot) / 2; self.it = self.top; self.ib = self.bot
        self.explicit = False; self.marker = False

    @property
    def plain(self): return ''.join(frag_text(f, False) for f in self.frags)


class Blk:
    def __init__(self, rows, x0, x1, kind, cont):
        self.rows, self.x0, self.x1, self.kind, self.cont = rows, x0, x1, kind, cont
        self.y0 = self.y1 = 0; self.name = ''; self.box = None


def _dominant(vals):
    from collections import Counter
    c = Counter(vals)
    return c.most_common(1)[0][0] if c else None


class Writer:
    def __init__(self, d, prof, total, s, PH):
        self.d, self.prof, self.total, self.s, self.PH = d, prof, total, s, PH
        self.cont = None; self.extra_masks = []

    # ---- small emitters
    def color_of(self, P, x0, y0, x1, y1):
        reg = P.rgb[max(0, int(y0)):int(y1) + 1, max(0, int(x0)):int(x1) + 1].reshape(-1, 3)
        if not len(reg): return None
        g = reg.astype(int).sum(1)
        ink = reg[g < 3 * 245]
        if not len(ink): return None
        c = np.median(ink, axis=0)
        if c.max() < 90: return None
        return '#%02x%02x%02x' % tuple(int(v) for v in c)

    def svg(self, sh):
        x0, y0, x1, y1 = sh['bbox']; pad = (sh['w'] or 0) + 2
        L, T, Wd, Hd = x0 - pad, y0 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
        vb = f'{_f(L)} {_f(T)} {_f(Wd)} {_f(Hd)}'
        st = f' stroke="{sh["stroke"]}" stroke-width="{_f(sh["w"])}"' if sh['stroke'] else ' stroke="none"'
        return (f'<svg class="vec" style="position:absolute;left:{_f(L)}px;top:{_f(T)}px;width:{_f(Wd)}px;height:{_f(Hd)}px;'
                f'overflow:visible" viewBox="{vb}"><path d="{sh["d"]}" fill="{sh["fill"] or "none"}"{st}/></svg>')

    def rule(self, g):
        if g.o == 'h': return f'hline({_f(g.a)}, {_f(g.b)}, {_f(g.pos - g.w / 2)}, {_f(g.w)})'
        return f'vline({_f(g.pos - g.w / 2)}, {_f(g.a)}, {_f(g.b)}, {_f(g.w)})'

    def box(self, bx):
        w = bx.w
        if bx.kind == 'bogi' and bx.gap:
            tx = (bx.gap[0] + bx.gap[1]) / 2; gap = bx.gap[1] - bx.gap[0]
            title = bx.title or '〈 보 기 〉'
            tsz = getattr(bx, 'tsize', None) or 30
            return (f'bogi({_f(bx.x0)}, {_f(bx.y0)}, {_f(bx.x1)}, {_f(bx.y1)}, title={_q(title)}, tx={_f(tx)}, gap={_f(gap)}, '
                    f'bw={_f(w)}, size={_f(tsz)})')
        ex = '' + ('' if bx.top else ', top=False') + ('' if bx.bot else ', bot=False')
        return f'rect({_f(bx.x0)}, {_f(bx.y0)}, {_f(bx.x1)}, {_f(bx.y1)}, {_f(w)}, track=False{ex})'

    def label(self, P, fr, right_edge):
        """furniture text: at the PDF's place, width (fitted), size, weight and colour"""
        e = em(fr); size = e / FS
        sans = sum(c.sans for c in fr) * 2 > len(fr); bold = sum(c.bold for c in fr) * 2 > len(fr)
        xb = sum(bool(re.search(r'extrabold|heavy|black|견고딕|태고딕|ultra', c.font.lower().replace(' ', ''))) for c in fr) * 2 > len(fr)
        cls = ('ttl2' if xb else 'g') if sans and bold else ('ft-gothic' if sans else '')
        text = clean_markup(frag_text(fr)).replace('**', '')
        y = float(np.median([c.oy for c in fr])) - 0.36 * e
        x0, x1 = fr[0].x0, max(c.x1 for c in fr)
        col = self.color_of(P, x0, min(c.top for c in fr), x1, max(c.bot for c in fr))
        h = f'label({_f(x0)}, {_f(y)}, {_q(text)}, {_f(size)}, {_q(cls)})'
        if len(fr) > 1: h = f'fitw({h}, {_f(x1 - x0)})'
        if bold and not sans: h = f'stroke({h}, {_f(max(0.9, 0.03 * e))})'
        if col: h = f'tint({h}, {_q(col)})'
        return h

    # ---- the page
    def write_page(self, P):
        import cv2
        d, n = self.d, P.n
        prof = self.prof
        content = prof['content']
        bounds = [content[0]] + [g.pos for g in P.divs] + [content[2]]
        ncol = len(bounds) - 1
        def col_of(x):
            for i in range(ncol):
                if x < bounds[i + 1]: return i
            return ncol - 1
        head, foot = P.head, P.foot
        inbody = lambda y: head - 2 <= y <= foot + 2
        fur_ch = [c for c in P.chars if not inbody((c.top + c.bot) / 2)]
        body_ch = [c for c in P.chars if inbody((c.top + c.bot) / 2) and c.used != 'fig']
        code = []; masks = []; pre = []
        # continuation label at the foot of the page ("[뒷면 계속]")
        cont = None
        for r in group_rows(body_ch)[-3:]:
            t = frag_text(r, False).strip()
            m = CONT_RE.match(t)
            if m and r[0].oy > head + 0.75 * (foot - head):
                cont = (m.group(1), (min(c.top for c in r) + max(c.bot for c in r)) / 2, r)
                for c in r: c.used = 'cont'
                if self.cont is None:
                    e = em(r)
                    self.cont = dict(x=round(max(c.x1 for c in r), 1), size=round(e, 1), cls='gb' if r[0].sans and r[0].bold else ('g' if r[0].sans else ''),
                                     fmt='[{t}]' if t.startswith('[') else '{t}')
                    self.update_profile(cont=self.cont)
        body_ch = [c for c in body_ch if c.used != 'cont']
        # ---- page furniture: running header, page number, copyright line …
        right_edge = content[2] - 14
        for sh in P.shapes:
            cy = (sh['bbox'][1] + sh['bbox'][3]) / 2
            if not inbody(cy) and not sh.get('fig'): pre.append(_q(self.svg(sh))); sh['done'] = True
        for bx in P.boxes:
            if not inbody((bx.y0 + bx.y1) / 2): pre.append(self.box(bx)); bx.done = True
        for g in P.segs:
            if g.used == 'head' or (not g.used and not inbody(g.pos if g.o == 'h' else (g.a + g.b) / 2)):
                pre.append(self.rule(g)); g.used = 'fur'
        for im in P.imgs:
            x0, y0, x1, y1 = im['bbox']
            if not inbody((y0 + y1) / 2):
                pre.append(f'img({n}, {int(x0)}, {int(y0)}, {int(math.ceil(x1))}, {int(math.ceil(y1))})')
        for r in group_rows(fur_ch):
            for fr in split_frags(r, gap_em=1.0): pre.append(self.label(P, fr, right_edge))
        # ---- body: shading, figures, boxes, rules, blanks
        for f in P.fills:
            x0, y0, x1, y1 = f['bbox']
            if inbody((y0 + y1) / 2): code.append(f'rect({_f(x0)}, {_f(y0)}, {_f(x1)}, {_f(y1)}, 0, track=False, fill={_q(f["fill"])})')
        for fg in P.figs:
            code.append(f'img({n}, {fg[0]}, {fg[1]}, {fg[2]}, {fg[3]})'); masks.append((fg[0] - 6, fg[1] - 6, fg[2] + 6, fg[3] + 6))
        boxes = [bx for bx in P.boxes if not getattr(bx, 'done', False)]
        for g in P.segs:
            if g.used == 'blank':
                code.append(f'blank({_f(g.a)}, {_f(g.b)}, {_f(g.pos - g.w / 2)}, {_f(g.w)})')
                masks.append((g.a - 2, g.pos - g.w - 3, g.b + 2, g.pos + g.w + 3))
            elif not g.used and inbody(g.pos if g.o == 'h' else (g.a + g.b) / 2):
                code.append(self.rule(g)); g.used = 'rule'
                if (g.o == 'h' and g.len < 130) or g.o == 'v':
                    masks.append((g.a - 2, g.pos - g.w - 2, g.b + 2, g.pos + g.w + 2) if g.o == 'h' else (g.pos - g.w - 2, g.a - 2, g.pos + g.w + 2, g.b + 2))
        for sh in P.shapes:
            if sh.get('done') or sh.get('fig'): continue
            code.append(_q(self.svg(sh))); x0, y0, x1, y1 = sh['bbox']; masks.append((x0 - 3, y0 - 3, x1 + 3, y1 + 3))
        # ---- text blocks
        blocks = self.blocks(P, body_ch, boxes, bounds, col_of)
        for bx in boxes: code.insert(0, self.box(bx))
        mlines = [f'mask({n}, {int(m[0])}, {int(m[1])}, {int(math.ceil(m[2]))}, {int(math.ceil(m[3]))})' for m in masks
                  if not any(m == (fg[0] - 6, fg[1] - 6, fg[2] + 6, fg[3] + 6) for fg in P.figs)]
        txt = self.write_text(P, blocks, masks)
        # ---- p{n}.py
        fr = [f'frame({n}, {self.total}']
        if P.divs:
            fr.append(f'divx=[{", ".join(_f(g.pos - g.w / 2) for g in P.divs)}]')
            same = abs(max(g.b for g in P.divs) - (prof['border']['rect'][3] if prof.get('border') else content[3])) < 4
            if same: fr.append(f'divider_top={_f(min(g.a for g in P.divs))}')
            else:
                fr.append('divider=False')
                for g in P.divs: code.insert(0, self.rule(g))
        elif prof.get('divider'): fr.append('divider=False, divx=[]')
        if cont: fr.append(f'cont={_q(cont[0])}, cont_y={_f(cont[1])}')
        L = ['from build import *', '', '',
             'def tint(h, c):', '    return h.replace(\'style="\', f\'style="color:{c};\', 1)', '', '',
             'def fitw(h, w):', '    return h.replace(\'class="ln \', \'class="ln j \', 1).replace(\'style="\', f\'style="--w:{w};\', 1)', '', '',
             'def stroke(h, w):', '    return h.replace(\'style="\', f\'style="-webkit-text-stroke:{w}px currentColor;\', 1)', '', '',
             'def page():', f'    s = {", ".join(fr)})',
             '    # page furniture of the PDF (header, page number, copyright line)']
        L += [f'    s += {c}' for c in pre]
        L += ['    # boxes, rules, pictures']
        L += [f'    s += {c}' for c in code]
        L += [f'    s += {c}' for c in mlines]
        L += [f'    s += mask({n}, {int(m[0])}, {int(m[1])}, {int(math.ceil(m[2]))}, {int(math.ceil(m[3]))})' for m in self.extra_masks]
        L += [f'    s += place_all({n}, W + "/c/p{n}.txt")', '    return s', '']
        open(d + f'/p{n}.py', 'w', encoding='utf-8').write('\n'.join(L))
        open(d + f'/c/p{n}.txt', 'w', encoding='utf-8').write(txt)

    def update_profile(self, **kv):
        p = self.d + '/config.json'
        cfg = json.load(open(p, encoding='utf-8'))
        cfg.setdefault('profile_override', {}).update(kv); self.prof.update(kv)
        json.dump(cfg, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    # ---- body text -> blocks
    def blocks(self, P, chars, boxes, bounds, col_of):
        vlines = [g for g in P.segs if g.o == 'v' and g.used in (False, 'rule')]
        hlines = [g for g in P.segs if g.o == 'h' and g.used in (False, 'rule')]
        # rules inside a box make cells (a table): its text goes by cell
        for bx in boxes:
            inner = [o for o in boxes if o is not bx and o.x0 >= bx.x0 - 2 and o.x1 <= bx.x1 + 2 and o.y0 >= bx.y0 - 2 and o.y1 <= bx.y1 + 2]
            mine = lambda g: not any(o.x0 - 3 <= (g.pos if g.o == 'v' else (g.a + g.b) / 2) <= o.x1 + 3 and
                                     o.y0 - 3 <= (g.pos if g.o == 'h' else (g.a + g.b) / 2) <= o.y1 + 3 for o in inner)
            bx.vr = [g for g in vlines if bx.x0 + 3 < g.pos < bx.x1 - 3 and g.a >= bx.y0 - 3 and g.b <= bx.y1 + 3 and g.len > 25 and mine(g)]
            xs = [bx.x0, bx.x1] + [g.pos for g in bx.vr]
            bx.hr = [g for g in hlines if bx.y0 + 3 < g.pos < bx.y1 - 3 and g.a >= bx.x0 - 3 and g.b <= bx.x1 + 3
                     and any(abs(g.a - x) < 4 for x in xs) and any(abs(g.b - x) < 4 for x in xs) and mine(g)]
        def cell_of(bx, x, y):
            l = max([g.pos for g in bx.vr if g.pos <= x and g.a - 2 <= y <= g.b + 2], default=bx.x0)
            r = min([g.pos for g in bx.vr if g.pos >= x and g.a - 2 <= y <= g.b + 2], default=bx.x1)
            tp = max([g.pos for g in bx.hr if g.pos <= y and g.a - 2 <= x <= g.b + 2], default=bx.y0)
            bt = min([g.pos for g in bx.hr if g.pos >= y and g.a - 2 <= x <= g.b + 2], default=bx.y1)
            return None if (l, r, tp, bt) == (bx.x0, bx.x1, bx.y0, bx.y1) else (round(l, 1), round(tp, 1), round(r, 1), round(bt, 1))
        groups = {}
        for c in chars:
            cy = (c.top + c.bot) / 2; inb = None
            for bi, bx in enumerate(boxes):
                if bx.inside(c.xc, cy, 1) and (inb is None or boxes[inb].area > bx.area): inb = bi
            col = col_of(boxes[inb].x0 + 5 if inb is not None else c.xc)
            cell = cell_of(boxes[inb], c.xc, cy) if inb is not None else None
            groups.setdefault((col, inb, cell), []).append(c)
        out = []
        for (col, bi, cell), cs in groups.items():
            bx = boxes[bi] if bi is not None else None
            if bx is not None: X0, X1 = bx.x0 + bx.w + 2, bx.x1 - bx.w - 2
            else: X0, X1 = bounds[col] + (4 if col else 0), bounds[col + 1] - (4 if col < len(bounds) - 2 else 0)
            if cell: X0, X1 = cell[0] + bx.w + 2, cell[2] - bx.w - 2
            # boxes inside this one (or in this column): the blocks around them stop at their edges
            if bx is not None: obst = [o for o in boxes if o is not bx and o.x0 >= bx.x0 - 2 and o.x1 <= bx.x1 + 2 and o.y0 >= bx.y0 - 2 and o.y1 <= bx.y1 + 2]
            else: obst = [o for o in boxes if col_of(o.x0 + 5) == col]
            if cell: obst = []
            rows = []
            for r in group_rows(cs):
                ry = (min(c.top for c in r) + max(c.bot for c in r)) / 2
                cuts = [g.pos for g in vlines if g.a - 2 <= ry <= g.b + 2 and X0 < g.pos < X1]
                frs = split_frags(r, cuts)
                # a leading marker "[A]" set apart from the line it stands beside
                f0 = frs[0]; k = 0
                while k < len(f0) - 1 and f0[k].c != ']' and k < 4: k += 1
                tok = ''.join(c.c for c in f0[:k + 1])
                if k + 1 < len(f0) and LABEL_RE.match(tok) and f0[k + 1].x0 - f0[k].x1 > 0.45 * f0[k].size:
                    frs = [f0[:k + 1], f0[k + 1:]] + frs[1:]
                rows.append(Row(r, frs))
            # markers -> their own block; the lines they mark get a lane beside them
            lanes = []                                  # (y0, y1, x0, x1) restricted lanes
            mk = []
            for ro in rows:
                for fi, f in enumerate(ro.frags):
                    if LABEL_RE.match(frag_text(f, False)): mk.append((ro, fi, f))
            new_rows = []; drop = set()
            for ro, fi, f in mk:
                fx0, fx1 = f[0].x0, f[-1].x1; fy = (min(c.top for c in f) + max(c.bot for c in f)) / 2
                e = em(f)
                near = [g for g in vlines if abs(g.pos - (fx0 + fx1) / 2) < 1.6 * e and g.a - 2.5 * e <= fy <= g.b + 2.5 * e]
                if near:
                    xs = near[0].pos
                    ya = min(g.a for g in vlines if abs(g.pos - xs) < 2); yb = max(g.b for g in vlines if abs(g.pos - xs) < 2)
                else: xs = None; ya, yb = fy - e, fy + e
                others = [c for x in rows for j, g in enumerate(x.frags) if not (x is ro and j == fi) for c in g
                          if ya - e <= (c.top + c.bot) / 2 <= yb + e]
                if not others: continue                    # a marker alone in its box: an ordinary line
                left = float(np.median([c.xc for c in others])) > fx1
                if left: lanes.append((ya - 0.6 * e, yb + 0.6 * e, max(fx1, (xs or fx1)) + 3, None))
                else: lanes.append((ya - 0.6 * e, yb + 0.6 * e, None, min(fx0, (xs or fx0)) - 3))
                mrow = Row(f, [f]); mrow.marker = True; mrow.kind = 'marker'
                new_rows.append(mrow); drop.add((id(ro), fi))
            for ro in rows:
                keep = [g for j, g in enumerate(ro.frags) if (id(ro), j) not in drop]
                if len(keep) != len(ro.frags):
                    ro.frags = keep
                    if keep: Row.__init__(ro, [c for g in keep for c in g], keep)
            rows = [r for r in rows if r.frags] + new_rows
            # 〈보기〉 title row
            title_row = None
            if bx is not None and bx.kind == 'bogi' and bx.gap:
                for r in rows:
                    if abs(r.yc - bx.y0) < 0.6 * r.em and bx.gap[0] - 4 <= r.x0 and r.x1 <= bx.gap[1] + 4:
                        title_row = r; bx.title = frag_text(r.chars, False); bx.tsize = r.em; r.kind = 'bogi'; break
            rows.sort(key=lambda r: r.yc)
            def lane_of(r):
                if r.marker: return ('m', id(r))
                for i, (a, b, lx0, lx1) in enumerate(lanes):
                    if a <= r.yc <= b: return ('l', i)
                return ('n', 0)
            seq = {}
            for r in rows: seq.setdefault(lane_of(r), []).append(r)
            for key, rs in seq.items():
                if key[0] == 'm':
                    r = rs[0]; b = Blk([r], int(r.x0 - 3), int(math.ceil(r.x1 + 3)), 'marker', (col, bi)); b.box = bx; out.append(b); continue
                lx0, lx1 = X0, X1
                if key[0] == 'l':
                    a_, b_, ax0, ax1 = lanes[key[1]]
                    if ax0 is not None: lx0 = max(lx0, ax0)
                    if ax1 is not None: lx1 = min(lx1, ax1)
                lr = max([r.x1 for r in rs] + [lx1 - 1.2 * float(np.median([r.em for r in rs]))])
                for part in self.segment(rs, [y for o in obst for y in (o.y0, o.y1)]):
                    px0, px1 = lx0, lx1
                    p0, p1 = min(r.top for r in part), max(r.bot for r in part)
                    for o in obst:                       # a box beside these lines: the block stops at it
                        if o.y0 < p1 and o.y1 > p0:
                            if o.x1 <= min(r.x0 for r in part) + 2: px0 = max(px0, o.x1 + 3)
                            elif o.x0 >= max(r.x1 for r in part) - 2: px1 = min(px1, o.x0 - 3)
                    b = Blk(part, int(px0), int(math.ceil(px1)), 'bogi' if title_row in part else 'text', (col, bi)); b.box = bx
                    b.cell = cell; b.lane_r = lr; out.append(b)
        return out

    def segment(self, rows, cuts=()):
        """rows of one lane -> parts: a question, its choices, a passage, an instruction …  (cuts: y where a
        box starts / ends: never inside one part)"""
        if not rows: return []
        rows = sorted(rows, key=lambda r: r.yc)
        ems = float(np.median([r.em for r in rows]))
        gaps = [b.top - a.bot for a, b in zip(rows, rows[1:]) if b.top - a.bot > -0.2 * ems]
        g0 = float(np.median(gaps)) if gaps else 0.5 * ems
        lx = min(r.x0 for r in rows)
        for r in rows:
            t = r.plain.lstrip()
            if r.kind == 'bogi': continue
            if INSTR_RE.match(t): r.kind = 'instr'
            elif QNUM_RE.match(t) and r.x0 < lx + 1.2 * r.em and (r.chars[0].bold or r.chars[0].size > 1.04 * ems or r.x0 < lx + 0.3 * r.em):
                r.kind = 'stem'
            elif t[:1] in CIRC[:5]: r.kind = 'choice'
        parts = [[rows[0]]]; inch = rows[0].kind == 'choice'; chx = rows[0].x0
        for p, r in zip(rows, rows[1:]):
            gap = r.top - p.bot
            new = False
            if r.kind in ('stem', 'instr'): new = True
            elif p.kind == 'bogi': new = False
            elif r.kind == 'choice' and not inch: new = True
            elif inch and r.kind != 'choice' and not (r.x0 > chx + 0.3 * r.em): new = True
            elif gap > max(1.6 * g0 + 2, 0.75 * ems): new = True
            elif abs(r.em - p.em) > 0.15 * p.em: new = True
            elif any(p.bot - 2 < y < r.top + 2 for y in cuts): new = True
            if r.kind == 'choice': inch = True; chx = r.x0
            elif inch and not (r.x0 > chx + 0.3 * r.em): inch = False
            if new: parts.append([r])
            else: parts[-1].append(r)
        return parts

    # ---- the text file
    def write_text(self, P, blocks, masks):
        import rowdet
        n = P.n
        self.page_chars = P.chars
        self.extra_masks = []
        blocks.sort(key=lambda b: (b.cont[0], min(r.top for r in b.rows), b.x0))
        I = rowdet.ink(n)
        rowdet.MASKS[n] = [list(m) for m in masks]
        Im = rowdet.masked(I, n, slice(None), slice(None))
        H = Im.shape[0]
        for b in blocks:                                # each line's ink band (what the build's row finder sees)
            for r in b.rows:
                a = int(max(0, r.top - 0.35 * r.em)); c = int(min(H, r.bot + 0.45 * r.em))
                x0, x1 = int(max(b.x0, r.x0 - 2)), int(min(b.x1, r.x1 + 2))
                pr = Im[a:c, x0:x1].sum(1) if x1 > x0 else np.zeros(0)
                ys = np.where(pr > 0)[0]
                if len(ys): r.it, r.ib = a + ys[0], a + ys[-1] + 1
                else: r.it, r.ib = r.top, r.bot
                r.yc = (r.it + r.ib) / 2
        for b in blocks:                                # y ranges: around the ink, never into a neighbour
            sib = [o for o in blocks if o is not b and o.x0 < b.x1 and b.x0 < o.x1]
            t0 = min(r.it for r in b.rows); t1 = max(r.ib for r in b.rows)
            above = [max(r.ib for r in o.rows) for o in sib if max(r.ib for r in o.rows) <= t0 + 2]
            below = [min(r.it for r in o.rows) for o in sib if min(r.it for r in o.rows) >= t1 - 2]
            lim0 = max(above) if above else t0 - 30; lim1 = min(below) if below else t1 + 30
            b.y0 = int(math.floor(max(t0 - 8, (t0 + lim0) / 2)))
            b.y1 = int(math.ceil(min(t1 + 8, (t1 + lim1) / 2)))
            bx = b.box
            if bx is not None and b.kind != 'bogi':
                cy0, cy1 = (b.cell[1], b.cell[3]) if getattr(b, 'cell', None) else (bx.y0, bx.y1)
                b.y0 = max(b.y0, int(cy0 + bx.w + 1)); b.y1 = min(b.y1, int(cy1 - bx.w - 1))
        ncols = self.prof.get('columns', 1)
        cnt = {}
        for b in blocks:                                # names: per column, top to bottom
            ch = 'B' if ncols == 1 else ('LR'[min(b.cont[0], 1)] if ncols == 2 else 'LMR'[min(b.cont[0], 2)])
            cnt[ch] = cnt.get(ch, 0) + 1
            b.name = f'{ch}{cnt[ch]}' + ('m' if b.kind == 'marker' else '')
        for b in blocks: self.check(n, b)
        out = []
        for b in blocks: out += self.block_text(b)
        return '\n'.join(out) + '\n'

    def check(self, n, b):
        """pair the lines with the rows the build will find there; lines it would not find (or pair
        wrongly) get the PDF's position"""
        import rowdet
        rs = rowdet.rows(n, b.x0, b.x1, b.y0, b.y1, 6, 11)
        L = b.rows
        def close(r, l): return abs(r['y'] - l.yc) <= max(7, 0.4 * l.em)
        if len(rs) == len(L) and all(close(r, l) for r, l in zip(rs, L)): return
        i = j = 0; pair = {}
        while i < len(L) and j < len(rs):
            if close(rs[j], L[i]): pair[i] = j; i += 1; j += 1
            elif rs[j]['y'] < L[i].yc: j += 1
            else: i += 1
        for k, l in enumerate(L): l.explicit = k not in pair
        def sim():
            ex = [l for l in L if l.explicit]
            left = [r for r in rs if all(abs(r['y'] - l.yc) > 22 for l in ex)]
            need = [l for l in L if not l.explicit]
            return left, need
        left, need = sim()
        if not (len(left) == len(need) and all(close(r, l) for r, l in zip(left, need))):
            for l in L: l.explicit = True
            left, need = sim()
        for r in left:                                  # ink rows with no line (drawings): out of the match
            m = (r['l'] - 2, r['top'] - 2, r['r'] + 2, r['bot'] + 2)
            if any(m[0] <= c.xc <= m[2] and m[1] <= c.oy - 0.3 * c.size <= m[3] for c in self.page_chars): continue   # text: never hidden
            self.extra_masks.append(m); rowdet.MASKS.setdefault(n, []).append(list(m))

    def block_text(self, b):
        rows = b.rows
        chars = [c for r in rows for c in r.chars]
        e = em(chars)
        opts = []
        if abs(e / FS - 30) > 0.3: opts.append(f'size={_f(round(e / FS, 1))}')
        fams = [self.line_font(r) for r in rows if r.kind != 'bogi']
        bf = _dominant(fams) if fams else None
        if bf: opts.append(f'font={bf}')
        alltxt = ''.join(c.c for c in chars)
        if "'" in alltxt or '"' in alltxt: opts.append('sq=1')
        out = [f'#{b.name} {b.x0} {b.x1} {b.y0} {b.y1}' + ''.join(' ' + o for o in opts)]
        dq = sum(alltxt.count(q) for q in '"“”')
        lane_r = getattr(b, 'lane_r', None) or max(r.x1 for r in rows)
        for r in rows:
            fl = []
            if r.kind == 'bogi':
                out.append((f'{{y={_f(r.yc)}}}' if r.explicit else '') + '@BOGI'); continue
            if r.x1 < lane_r - 1.0 * r.em or b.kind == 'marker': fl.append('n')
            if abs(r.em - e) > 0.08 * e: fl.append(f'size={_f(round(r.em / FS, 1))}')
            lf = self.line_font(r)
            if lf != bf: fl.append(f'font={lf or "batang"}')
            frs = r.frags
            texts = [clean_markup(frag_text(f)) for f in frs]
            body = None; tabs = []
            if len(frs) >= 2 and PTS_RE.match(frag_text(frs[-1], False)):
                body = ' ¦ '.join(texts[:-1]) + '»' + frag_text(frs[-1], False)
                tabs = [f[0].x0 for f in frs[1:-1]]
            else:
                if len(frs) == 1 and re.search(r'\s\[\d+(\.\d+)?점\]$', texts[-1]):
                    # points at the line's end: set apart (right-aligned) -> », inline -> as printed
                    cs = frs[-1]; k = len(cs) - 1
                    while k > 0 and cs[k].c != '[': k -= 1
                    if k > 0 and cs[k].x0 - cs[k - 1].x1 > 1.0 * r.em:
                        body = clean_markup(frag_text(cs[:k])) + '»' + frag_text(cs[k:], False)
                if body is None:
                    body = ' ¦ '.join(texts); tabs = [f[0].x0 for f in frs[1:]]
            if tabs and ' ¦ ' in body:
                fl.append('tab=' + '/'.join(_f(x) for x in tabs)); fl += ['ls=0', 'ws=0']
                parts = frs[:-1] if '»' in body else frs
                fl.append('tw=' + '/'.join(_f((f[-1].x1 - f[0].x0) * 1.02 + 2) for f in parts))
            if r.explicit: fl += [f'y={_f(r.yc)}', f'x={_f(r.x0)}', f'r={_f(r.x1)}']
            if body[:1] in '#%@{' and not fl: body = '{}' + body
            out.append(('{' + ','.join(fl) + '}' if fl else '') + body)
        if dq % 2 and b.kind != 'marker': out.insert(1, '% qa-ignore-quotes  (원본 PDF의 따옴표 그대로)')
        return out

    def line_font(self, r):
        cs = [c for c in r.chars if not c.c.isdigit() and c.c not in '.,()[]·:;-~～']
        if not cs: cs = r.chars
        al = _dominant([c.alias for c in cs])
        if al is None: return None
        # Latin serif/sans only for mostly-Latin lines; Korean text in a Latin font keeps the body font
        if al in ('times', 'arial') and sum(c.c.isascii() for c in cs) < 0.5 * len(cs): return None
        return al


def build_profile(Ps, wpt, hpt, s):
    """profile_override from all pages: paper, frame, columns, divider, content area"""
    mm = (wpt * 25.4 / 72, hpt * 25.4 / 72)
    paper = next((k for k, v in PAPERS.items() if abs(v[0] - mm[0]) < 1.2 and abs(v[1] - mm[1]) < 1.2), None)
    o = dict(paper=paper or [round(mm[0], 3), round(mm[1], 3)], anchor='scan', scan_frame=None, K=1)
    brd = [P.border for P in Ps if P.border]
    if len(brd) >= 0.6 * len(Ps):
        b = brd[0]; o['border'] = dict(rect=[round(b.x0, 1), round(b.y0, 1), round(b.x1, 1), round(b.y1, 1)], bw=round(b.w, 2))
    else: o['border'] = None
    ncol = [len(P.divs) + 1 for P in Ps]
    cols = max(set(ncol), key=ncol.count)
    o['columns'] = cols
    divs = [P.divs for P in Ps if len(P.divs) + 1 == cols]
    if cols > 1:
        o['divx'] = [round(float(np.median([d[i].pos - d[i].w / 2 for d in divs])), 1) for i in range(cols - 1)]
        o['divider_bw'] = round(float(np.median([d[0].w for d in divs])), 2)
        o['divider'] = True
    else:
        o['divx'] = []; o['divider'] = False
    xs0 = []; xs1 = []; ys0 = []; ys1 = []
    for P in Ps:
        body = [c for c in P.chars if P.head <= c.oy <= P.foot]
        if body: xs0.append(min(c.x0 for c in body)); xs1.append(max(c.x1 for c in body))
        for bx in P.boxes: xs0.append(bx.x0); xs1.append(bx.x1)
        ys0.append(P.head); ys1.append(P.foot)
    x0 = min(xs0) if xs0 else 100; x1 = max(xs1) if xs1 else PW - 100
    o['content'] = [round(max(0, x0 - 4), 1), round(float(np.median(ys0)), 1), round(min(PW, x1 + 14), 1), round(float(max(ys1)), 1)]
    if o['border']:                                    # framed: the text area is the frame's inside
        r = o['border']['rect']; bw = o['border']['bw']
        o['content'][0] = round(r[0] + bw, 1); o['content'][2] = round(r[2] - bw, 1)
    o['footer'] = []
    o['cont'] = {}
    return o


STYLE = '''/* pdftext: weights as printed in the PDF (examkit's own look makes underlined / boxed words bold) */
u,.bx{-webkit-text-stroke:inherit}
'''


def is_examkit(doc):
    """a PDF examkit made (its fonts, Chromium's PDF writer)"""
    md = doc.metadata or {}
    if 'Skia' not in (md.get('producer') or '') and 'Chrome' not in (md.get('creator') or ''): return False
    try: fonts = {font_name(f[3]) for f in doc[0].get_fonts()}
    except Exception: return False
    return any(re.search(r'HCRBatang|HANBatang|HCRDotum|NanumGothic', f) for f in fonts)


def main(argv):
    if not E: raise SystemExit('EXAM not set')
    auto = '--auto' in argv; check = '--check' in argv; scan = '--scan' in argv
    only = [int(a) for a in argv if a.isdigit()]
    pdfs = usable(E)
    if check:
        print('text PDF' if pdfs else 'no text PDF'); return 0 if pdfs else NOT_APPLICABLE
    if not pdfs:
        if auto: return NOT_APPLICABLE
        print('src/ 에 글자가 들어 있는 PDF가 없음 (사진·스캔은 ek auto의 펴기·글자 인식으로)'); return NOT_APPLICABLE
    return run(E, pdfs, only, auto, scan)


def write_scan(d, P, stem, k):
    """the page render: scan/w{n}.png (grey) + wc{n}.png (colour), and src/.pdf/<stem>-<k>.png (the UI's 원본)"""
    import cv2
    n = P.n
    cv2.imwrite(d + f'/scan/wc{n}.png', cv2.cvtColor(P.rgb, cv2.COLOR_RGB2BGR))
    cv2.imwrite(d + f'/scan/w{n}.png', P.gray)
    for q in (f'/scan/w{n}_raw.png', f'/scan/wc{n}_raw.png'):
        if os.path.exists(d + q): os.remove(d + q)
    try:
        os.makedirs(d + '/src/.pdf', exist_ok=True)
        shutil.copyfile(d + f'/scan/wc{n}.png', d + f'/src/.pdf/{stem}-{k}.png')
    except OSError: pass


def run(d, pdfs, only=(), auto=False, scan_only=False):
    fitz = _fitz()
    import cv2
    t0 = time.time()
    docs = [fitz.open(p) for p in pdfs]
    pages = [(di, i) for di, doc in enumerate(docs) for i in range(len(doc))]
    total = len(pages)
    pg0 = docs[0][0]
    wpt, hpt = pg0.rect.width, pg0.rect.height
    s = PW / wpt
    mmw, mmh = wpt * 25.4 / 72, hpt * 25.4 / 72
    css_w = mmw / 25.4 * 96; css_h = mmh / 25.4 * 96
    PH = math.ceil(css_h * (PW / css_w) - 0.01)
    os.makedirs(d + '/scan', exist_ok=True); os.makedirs(d + '/c', exist_ok=True)
    cfgp = d + '/config.json'
    cfg = json.load(open(cfgp, encoding='utf-8')) if os.path.exists(cfgp) else {}
    todo = [n for n in range(1, total + 1) if (not only or n in only)]
    if auto:
        todo = [n for n in todo if not (os.path.exists(d + f'/scan/w{n}.png') and os.path.exists(d + f'/p{n}.py') and os.path.exists(d + f'/c/p{n}.txt'))]
        if not todo and cfg.get('source') == 'pdftext': return 0              # all pages read already
    stems = [os.path.splitext(os.path.basename(p))[0] for p in pdfs]
    if scan_only:                                     # `ek warp` on a text PDF: the renders again, text untouched
        for n, (di, i) in enumerate(pages, 1):
            if n not in todo: continue
            P = analyse(docs[di][i], n, s, PH, read=False); write_scan(d, P, stems[di], i + 1)
        print(f'PDF 쪽 {len(todo)}개를 다시 그림 (글자 레이어가 있는 PDF는 펴기 없이 그대로)'); return 0
    # pass 1: read every page (the profile needs all of them); the renders go to scan/ right away
    Ps = []
    for n, (di, i) in enumerate(pages, 1):
        P = analyse(docs[di][i], n, s, PH)
        page_layout(P, PH)
        P.boxes = find_boxes([g for g in P.segs if not g.used])
        mark_inline(P)
        find_figures(P)
        P.stem, P.k = stems[di], i + 1
        if n in todo: write_scan(d, P, P.stem, P.k)
        P.rgb = P.gray = None
        Ps.append(P)
    prof = build_profile(Ps, wpt, hpt, s)
    # config first: geom (rowdet, build) reads the paper / profile from it
    meta = {}
    for P in Ps:
        fur = [c for c in P.chars if not (P.head <= (c.top + c.bot) / 2 <= P.foot)]
        for r in group_rows(fur):
            for fr in split_frags(r, gap_em=1.0): meta_texts = frag_text(fr, markup=False); meta.update({k: v for k, v in furniture_meta([meta_texts]).items() if k not in meta})
    try:
        md = docs[0].metadata or {}
    except Exception: md = {}
    if not meta.get('exam_title') and Ps and Ps[0].chars:   # no header: the first page's largest line near the top
        P0 = Ps[0]; med = em(P0.chars)
        top = [f for r in group_rows(P0.chars) if r[0].oy < 0.25 * PH for f in split_frags(r, gap_em=1.0) if em(f) > 1.25 * med]
        if top: meta['exam_title'] = frag_text(max(top, key=lambda f: (em(f), len(f))), False).strip()
    title = ' '.join(v for v in (meta.get('exam_title'), meta.get('subject')) if v) or (md.get('title') or '').strip() \
        or os.path.splitext(os.path.basename(pdfs[0]))[0]
    if md.get('title') and len(md['title'].strip()) > len(title) and not meta.get('subject'): title = md['title'].strip()
    tmpl_title = '2026년 OO중학교 3학년 2학기 기말고사 과목'
    if not cfg.get('title') or cfg.get('title') == tmpl_title or cfg.get('source') == 'pdftext': cfg['title'] = title
    for k in ('school',):
        if meta.get(k) and (not cfg.get(k) or cfg.get(k) == 'OO중학교'): cfg[k] = meta[k]
    cfg['profile'] = 'pdf'; cfg['profile_override'] = prof
    cfg.pop('profile_auto', None)
    cfg['source'] = 'pdftext'
    own = is_examkit(docs[0])
    cfg['meta'] = dict(meta, pages=total, pdf=os.path.basename(pdfs[0]), **({'examkit': True} if own else {}))
    json.dump(cfg, open(cfgp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    css = d + '/style.css'
    if not own: open(css, 'w', encoding='utf-8').write(STYLE)
    elif os.path.exists(css) and open(css, encoding='utf-8').read().startswith('/* pdftext'): os.remove(css)
    t1 = time.time()
    # pass 2: write the pages
    WR = Writer(d, prof, total, s, PH)
    for P in Ps:
        if P.n not in todo: continue
        P.rgb = cv2.cvtColor(cv2.imread(d + f'/scan/wc{P.n}.png'), cv2.COLOR_BGR2RGB)
        WR.write_page(P)
        P.rgb = None
    print(f'PDF 원본에서 바로 읽음 ({len(todo)}/{total}쪽, 글자 레이어 사용 — 펴기·글자 인식 생략): '
          f'{sum(len(P.chars) for P in Ps)}자, {time.time() - t0:.1f}s')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
