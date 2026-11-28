"""OCR draft: fill the «row i y=Y» placeholders of c/p{n}.txt with Tesseract (kor+eng).

usage: ek ocr <dir> [pages..]
* one Tesseract run per page (word boxes, TSV) on the straightened scan, handwriting masks
  whitened; words are assigned to the placeholder rows of each block by position
* leading junk that OCR makes of ①..⑤ is replaced by the next circled number in the block
* every block that received OCR text gets the option  ocr=1  — QA FAILS while any block
  still has it.  Review the block (ek quick + ek check sheets) and delete 'ocr=1'.
Never trust OCR text unchecked: Korean particles, quotes, circled letters and math are
frequently wrong.
"""
import cv2, numpy as np, os, re, sys, subprocess, glob, json, html
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rowdet import rows, MASKS

E = os.environ['EXAM']
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCALE = float(os.environ.get('OCR_SCALE', 1.6))
BIN = os.environ.get('OCR_BIN', '')
CIRC = '①②③④⑤'
PH_RE = re.compile(r'«row (\d+) y=(\d+)»')


def tsv_words(n, box):
    """Tesseract words (absolute scan coords) inside one block region; handwriting masks whitened"""
    x0, x1, y0, y1 = box
    g = cv2.imread(E + f'/scan/w{n}.png', 0).copy()
    for (a, b, c, d) in MASKS.get(n, []): g[int(b):int(d), int(a):int(c)] = 255
    pad = 10; X0, Y0 = max(0, x0 - pad), max(0, y0 - pad)
    crop = g[Y0:y1 + pad, X0:x1 + pad]
    big = cv2.resize(crop, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_CUBIC)
    big = cv2.copyMakeBorder(big, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    p = E + f'/.ocr_tmp.png'; cv2.imwrite(p, big)
    out = subprocess.run(['tesseract', p, '-', '-l', 'kor+eng', '--psm', '6', 'tsv'], capture_output=True, text=True).stdout
    os.remove(p)
    words = []
    for ln in out.splitlines()[1:]:
        f = ln.split('\t')
        if len(f) < 12 or not f[11].strip() or float(f[10]) < 0: continue
        x, y, w, h = (int(v) for v in f[6:10])
        x = (x - 20) / SCALE + X0; y = (y - 20) / SCALE + Y0; w /= SCALE; h /= SCALE
        words.append(dict(x0=x, x1=x + w, yc=y + h / 2, h=h, t=f[11], conf=float(f[10])))
    return words


STRIP_H = 46; GAP = 34
INK = int(os.environ.get('OCR_INK', 105))         # printed ink is darker than this (normalised scan)
SAT = int(os.environ.get('OCR_SAT', 999))         # pen colour filter (off: tinted photos make print look coloured)
MINCONF = float(os.environ.get('OCR_MINCONF', 30))
RESPACE = os.environ.get('OCR_RESPACE', '1') == '1'
LOWCONF = float(os.environ.get('OCR_LOWCONF', 55))


def clean_ink(n):
    """scan with handwriting suppressed: masks whitened, coloured pen strokes and light pencil
    strokes (lighter than printed ink, judged per connected stroke) removed
    (kept across the OCR model rounds in the browser: memo)"""
    import memo
    tag = f'clean{INK},{SAT},{os.environ.get("OCR_RAW", "")},{MASKS.get(n, [])!r}'
    return memo.cached(tag, E + f'/scan/w{n}.png', lambda: _clean_ink(n))


def _clean_ink(n):
    g = __import__('memo').imread(E + f'/scan/w{n}.png').copy()
    col = cv2.imread(E + f'/scan/wc{n}.png') if SAT < 256 else None      # pen colour filter off: colour not needed
    for (a, b, c, d) in MASKS.get(n, []): g[int(b):int(d), int(a):int(c)] = 255
    if os.environ.get('OCR_RAW'): return g
    ink = (g < 200).astype(np.uint8)
    nc, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    mn = np.full(nc, 255.0); 
    np.minimum.at(mn, lab.ravel(), g.ravel().astype(float))
    area = np.bincount(lab.ravel(), minlength=nc)
    drop = (mn > INK) & (area > 60)                   # light stroke of pencil size (tiny print like '.' is kept)
    if col is not None and col.shape[:2] == g.shape:
        hsv = cv2.cvtColor(col, cv2.COLOR_BGR2HSV); s_ = hsv[..., 1].astype(float)
        cnt = np.bincount(lab.ravel(), minlength=nc).astype(float)
        ssum = np.bincount(lab.ravel(), weights=s_.ravel(), minlength=nc)
        drop |= (ssum / np.maximum(cnt, 1)) > SAT      # blue / red pen
    drop[0] = False
    g[drop[lab] & (ink > 0)] = 255
    return g
def ocr_strips(n, reqs, psm='6', scale=None):
    """reqs: list of (x0, x1, y) row requests -> list of recognised strings, one per row.
    Each row band is cut out (exact row from rowdet when one is near y), the bands are stacked
    with white gaps into one image and recognised in a single Tesseract run; words are mapped
    back to their band by vertical position, so a line can never land in the wrong row."""
    if not reqs: return []
    g = clean_ink(n)
    sc = scale or SCALE
    bands, W = [], 0
    for x0, x1, y in reqs:
        rr = [r for r in rows(n, max(0, x0 - 4), x1 + 4, max(0, y - 40), y + 40, split=True) if abs(r["y"] - y) < 18]
        top, bot = (rr[0]['top'] - 6, rr[0]['bot'] + 6) if rr else (y - STRIP_H // 2, y + STRIP_H // 2)
        top, bot = max(0, top), min(g.shape[0], max(bot, top + 20))
        b = g[top:bot, max(0, x0 - 6):x1 + 6]
        bands.append(b); W = max(W, b.shape[1])
    if ENGINE == 'ppocr' or (ENGINE == 'auto' and __import__('ppocr').available()):
        return pp_lines(bands)
    canvas, offs, y = [], [], 20
    for b in bands:
        pad = np.full((b.shape[0], W - b.shape[1]), 255, np.uint8)
        canvas.append(np.hstack([b, pad])); offs.append((y, y + b.shape[0])); y += b.shape[0] + GAP
        canvas.append(np.full((GAP, W), 255, np.uint8))
    img = np.vstack([np.full((20, W), 255, np.uint8)] + canvas)
    img = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
    if BIN == 'otsu': img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    elif BIN == 'soft': img = np.clip((img.astype(np.float32) - 40) * 255 / 150, 0, 255).astype(np.uint8)
    p = E + '/.ocr_tmp.png'; cv2.imwrite(p, img)
    td = os.environ.get('OCR_TESSDATA') or (os.path.join(KIT, 'vendor', 'tessdata') if os.path.exists(os.path.join(KIT, 'vendor', 'tessdata', 'kor.traineddata')) else None)

    def tess(lang):
        """hOCR -> per band: list of words (x, text, conf, width, chars[(x0, x1, ch)])"""
        cmd = ['tesseract', p, '-'] + (['--tessdata-dir', td] if td else []) + \
              ['-l', lang, '--psm', psm, '-c', 'preserve_interword_spaces=1', '-c', 'hocr_char_boxes=1', 'hocr']
        out = subprocess.run(cmd, capture_output=True, text=True).stdout
        words = [[] for _ in reqs]
        starts = [m_.start() for m_ in re.finditer(r"<span class='ocrx_word'", out)] + [len(out)]
        for a_, b_ in zip(starts, starts[1:]):
            chunk = out[a_:b_]
            hd = re.match(r"<span class='ocrx_word'[^>]*title='bbox (\d+) (\d+) (\d+) (\d+); x_wconf (\d+)'", chunk)
            if not hd: continue
            x0, y0, x1, y1, conf = (int(v) for v in hd.groups())
            chars = [(int(a) / sc, int(c) / sc, html.unescape(ch)) for a, c, ch in
                     re.findall(r"x_bboxes (\d+) \d+ (\d+) \d+; x_conf [\d.]+'>([^<]*)</span>", chunk)]
            text = ''.join(c[2] for c in chars).strip() if chars else html.unescape(re.sub(r'<[^>]+>', '', chunk)).strip()
            if not text: continue
            yc = (y0 + y1) / 2 / sc
            for i, (a, c) in enumerate(offs):
                if a - 4 <= yc <= c + 4: words[i].append((x0 / sc, text, float(conf), (x1 - x0) / sc, chars)); break
        for ws in words: ws.sort(key=lambda q: q[0])
        return words

    langs = os.environ.get('OCR_LANG', 'kor,eng').split(',')
    passes = {lg: tess(lg) for lg in langs}
    os.remove(p)
    prof = (cv2.resize(img, None, fx=1 / sc, fy=1 / sc, interpolation=cv2.INTER_AREA) < 140) if RESPACE else None
    res = []
    for i in range(len(reqs)):
        best = None
        for lg, words in passes.items():
            ws = list(words[i])
            junk = lambda w: w[2] < MINCONF and not re.search(r'[가-힣]|[A-Za-z]{3}', w[1])
            while ws and junk(ws[-1]): ws.pop()                         # stray marks at the line ends
            while ws and junk(ws[0]) and not re.match(r'^[①②③④⑤\d(\[]', ws[0][1]): ws.pop(0)
            score = sum(c * w for _, _, c, w, _ in ws) / max(1e-6, sum(w for *_, w, _ in ws)) if ws else -1
            if best is None or score > best[0]: best = (score, lg, ws)
        ws = best[2]; text = ' '.join(t for _, t, _, _, _ in ws)
        if RESPACE and ws and sum('가' <= ch <= '힣' for ch in text) > 0.5 * len(text.replace(' ', '')):
            text = respace(ws, prof[offs[i][0]:offs[i][1]]) or text
        if circled_at_start(bands[i]) and not re.match(r'^\s*([①-⑳㉠-㉭ⓐ-ⓩ]|\d+\.)', text):
            text = '\ue200' + ' ' + re.sub(r'^\s*(?:[@©®Ⓒⓒ0O][\w)]{0,2}|\(?\d\)?|[(\[{]\S{0,2})\s+', '', text)   # misread circle -> placeholder ①, renumbered in fix_line
        res.append(text); CONF.append(best[0])
    return res


CONF = []                       # mean confidence of the lines returned by the last ocr_strips call


def circled_at_start(band):
    """True if the first glyph of the band is a circled numeral (round outline with a hole)"""
    b = (band < 140).astype(np.uint8)
    cols = np.where(b.any(0))[0]
    if not len(cols): return False
    h = band.shape[0]; x0 = cols[0]
    sub = b[:, x0:x0 + int(h * 1.1)]
    cs, hier = cv2.findContours(sub, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None: return False
    for k, c in enumerate(cs):
        if hier[0][k][3] != -1: continue                     # outer contours only
        x, y, w, hh = cv2.boundingRect(c)
        if x > 3 or not (0.45 * h <= hh <= 0.95 * h) or not (0.8 <= w / max(1, hh) <= 1.25): continue
        area = cv2.contourArea(c); per = cv2.arcLength(c, True)
        circ = 4 * np.pi * area / max(1, per * per)
        has_hole = hier[0][k][2] != -1
        core = sub[y + int(0.28 * hh):y + int(0.72 * hh), x + int(0.28 * w):x + int(0.72 * w)]
        if circ > 0.72 and has_hole and core.size and core.mean() > 0.12: return True   # a digit inside (not ㅇ / o)
    return False


def respace(ws, band):
    """Korean word spacing from the print itself: a space wherever the blank run between two
    recognised characters is clearly wider than the letter spacing of that line"""
    ch = [c for w in ws for c in w[4] if c[2].strip()]
    if len(ch) < 4: return None
    ink = band.any(0)
    widths = sorted(c[1] - c[0] for c in ch); cw = widths[len(widths) // 2]
    blanks = []
    for a, b in zip(ch, ch[1:]):
        lo, hi = int(round((a[0] + a[1]) / 2)), int(round((b[0] + b[1]) / 2))
        seg = ink[max(0, lo):max(0, hi)]
        run = mx = 0
        for v in seg:
            run = 0 if v else run + 1; mx = max(mx, run)
        blanks.append(mx)
    thr = max(0.3 * cw, 3.0)
    small = sorted(b for b in blanks if b < thr)
    if small: thr = max(thr, 2.2 * small[len(small) // 2] + 2)
    out = ch[0][2]
    for (a, b), bl in zip(zip(ch, ch[1:]), blanks):
        out += (' ' if bl >= thr else '') + b[2]
    return out


ENGINE = os.environ.get('OCR_ENGINE', 'auto')        # auto: PP-OCR when installed, else Tesseract
JUNK = set('×xXoO0/\\|>~^`_=+*ㅣㅇ')                 # pencil marks (not punctuation)


def drop_edge_fragments(b):
    """descenders of the line above / ascenders of the line below cut into the band: ink components that
    touch the top or bottom edge and stay in the outer third are not part of this line"""
    h = b.shape[0]
    if h < 12: return b
    ink = (b < 160).astype(np.uint8)
    nc, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    out = b
    for i in range(1, nc):
        x, y, w, hh, a = st[i]
        top = y == 0 and y + hh <= h * 0.34
        bot = y + hh >= h and y >= h * 0.66
        if top or bot:
            if out is b: out = b.copy()
            out[lab == i] = 255
    return out


def pp_lines(bands):
    """PP-OCRv5 per band: text + per-character x/confidence; isolated stray marks at the line ends
    (pencil ticks, X, O, slashes) are cut off where a gap is much wider than the line's normal gaps.
    Browser: a line read with every model answer known is remembered by its image, so the next model
    round does not work it out again (the result depends on the band and the settings only)"""
    import ppocr
    res = []
    for b0 in bands:
        if ppocr.WEB:
            import hashlib, _ekweb
            L_ = _ekweb.__dict__.setdefault('OCRLINE', {})
            g_ = np.ascontiguousarray(b0)
            lk = hashlib.sha1(g_.tobytes() + repr((g_.shape, g_.dtype.str, STRETCH, CIRCLED, PUNCT, RESPACE)).encode()).hexdigest()
            if lk in L_: res.append(L_[lk][0]); CONF.append(L_[lk][1]); continue
            m0 = ppocr.misses()
        text, conf = _pp_line(b0, ppocr)
        res.append(text); CONF.append(conf)
        if ppocr.WEB and ppocr.misses() == m0:
            if len(L_) > 20000: L_.clear()
            L_[lk] = (text, conf)
    return res


def _pp_line(b, ppocr):
    """one band -> (text, confidence %)"""
    b = drop_edge_fragments(b)
    cols = np.where((b < 140).sum(0) > 0)[0]
    if len(cols):                                   # recognise only the inked extent (wide blanks confuse CTC)
        b = b[:, max(0, cols[0] - 12):cols[-1] + 13]
    pad = cv2.copyMakeBorder(b, 6, 6, 10, 10, cv2.BORDER_CONSTANT, value=255)
    m0 = ppocr.misses()
    text, conf, ch = ppocr.recognise(pad)
    if ppocr.misses() > m0: return '', 0.0            # browser: not read yet, everything below depends on it (next round)
    lat = sum(c.isascii() and c.isalpha() for c in text); han = sum('가' <= c <= '힣' for c in text)
    if STRETCH > 1 and lat >= 6 and lat > 2 * han:      # Latin line: CTC merges doubled letters (tell -> tel)
        p2 = cv2.resize(pad, None, fx=STRETCH, fy=1, interpolation=cv2.INTER_CUBIC)
        t2, c2, ch2 = ppocr.recognise(p2)
        if ppocr.misses() > m0: return '', 0.0
        if t2.strip(): text, conf, ch = t2, c2, [(x / STRETCH, c_, p_) for x, c_, p_ in ch2]
    ch = [(x - 10, c, p) for x, c, p in ch]
    if CIRCLED: ch = circled_marks(b, ch)
    if PUNCT: ch = punct_marks(b, ch)
    vis = [q for q in ch if q[1].strip()]
    if len(vis) >= 4:
        xs = [q[0] for q in vis]; gaps = np.diff(xs); mg = float(np.median(gaps)) if len(gaps) else 0
        def stray(i, nb):        # char i is a lone mark separated from its neighbour nb by a wide gap
            return vis[i][1] in JUNK and abs(vis[i][0] - vis[nb][0]) > 2.2 * mg
        while len(vis) > 3 and stray(-1, -2): vis.pop()
        while len(vis) > 3 and stray(0, 1) and not re.match(r'[\d(\[]', vis[0][1]): vis.pop(0)
        lo, hi = vis[0][0], vis[-1][0]
        text = ''.join(c for x, c, p in ch if lo <= x <= hi)
        conf = float(np.mean([p for *_, p in vis]))
    text = re.sub(r'\s+', ' ', text).strip()
    text = strip_tails(text)
    if RESPACE and len(vis) >= 4 and sum('가' <= c <= '힣' for c in text) > 0.5 * len(text.replace(' ', '')):
        text = pp_respace([q for q in ch if q[1].strip() and vis[0][0] <= q[0] <= vis[-1][0]], b) or text
    text = strip_tails(text)
    if PUNCT: text = tail_period(b, [q for q in ch if q[1].strip()], text)
    if circled_at_start(b) and not re.match(r'^([①-⑳㉠-㉭ⓐ-ⓩ]|\d+\.)', text):
        text = '\ue200 ' + re.sub(r'^(?:[@©®Ⓒⓒ0O][\w)]{0,2}|\(?\d\)?|[(\[{]\S{0,2})\s+', '', text)
    return text, conf * 100


CIRCLED = os.environ.get('OCR_CIRCLED', '0') == '1'      # experimental: exam fonts vary too much
CIRC_SET = '①②③④⑤⑥⑦⑧⑨' + '㉠㉡㉢㉣㉤㉥㉦㉧㉨' + 'ⓐⓑⓒⓓⓔⓕⓖ' + '㉮㉯㉰㉱㉲㉳'
_TPL = {}


def ring_inside(gray, ink=None):
    """grey crop holding one circled glyph -> its inside with the ring removed (None if no ring)"""
    ink = (gray < 140).astype(np.uint8) if ink is None else ink
    cs, hier = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None: return None
    outer = [k for k in range(len(cs)) if hier[0][k][3] == -1 and hier[0][k][2] != -1]
    if not outer: return None
    k = max(outer, key=lambda k_: cv2.contourArea(cs[k_]))
    kids = []; j = hier[0][k][2]
    while j != -1: kids.append(j); j = hier[0][j][0]
    hole = max(kids, key=lambda j_: cv2.contourArea(cs[j_]))
    m = np.zeros(gray.shape, np.uint8); cv2.drawContours(m, [cs[hole]], -1, 1, -1)
    m = cv2.erode(m, np.ones((3, 3), np.uint8))
    return np.where(m > 0, gray, 255).astype(np.uint8)


def _shape(inner):
    """ring-free inside -> tight ink box, square-padded, 24x24, ink=1, blurred, unit norm"""
    ys, xs = np.where(inner < 150)
    if len(xs) < 4: return None
    g = inner[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = g.shape; S_ = max(h, w)
    g = cv2.copyMakeBorder(g, (S_ - h) // 2, S_ - h - (S_ - h) // 2, (S_ - w) // 2, S_ - w - (S_ - w) // 2, cv2.BORDER_CONSTANT, value=255)
    g = cv2.resize(g, (24, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    g = cv2.GaussianBlur(np.clip((255 - g) / 200, 0, 1), (3, 3), 0.8)
    g -= g.mean(); return g / (np.linalg.norm(g) + 1e-6)


def circ_templates():
    """the insides of circled numbers / Hangul / Latin letters rendered in the bundled 바탕 and 돋움 faces"""
    if _TPL: return _TPL
    from PIL import Image, ImageDraw, ImageFont
    import glob as _g
    fonts = _g.glob(os.path.join(KIT, 'vendor', 'hanb', 'fonts', '*.woff')) + _g.glob(os.path.join(KIT, 'vendor', 'hdot', 'fonts', '*.woff'))
    for f in fonts:
        for size in (40, 64):
            try: ft = ImageFont.truetype(f, size)
            except Exception: continue
            for c in CIRC_SET:
                im = Image.new('L', (size * 2, size * 2), 255); ImageDraw.Draw(im).text((size // 3, size // 4), c, font=ft, fill=0)
                a = np.array(im); inner = ring_inside(a)
                v = _shape(inner) if inner is not None else None
                if v is not None: _TPL.setdefault(c, []).append(v)
    return _TPL


JAMO = 'ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ'
SYL = '가나다라마바사아자차카타파하'


def _circ_map(t):
    if t in '123456789': return '①②③④⑤⑥⑦⑧⑨'[int(t) - 1]
    if t in JAMO: return chr(0x3260 + JAMO.index(t))
    if t in SYL: return chr(0x326E + SYL.index(t))
    if t.lower() in 'abcdefghij': return chr(0x24D0 + 'abcdefghij'.index(t.lower()))
    return None


def _circ_char(inner, ref_ctx):
    """circled character from the ring-free inside, by shape against the rendered templates.
    Context breaks near-ties: right after a choice number or before a particle it is a reference mark
    (㉠ ⓐ), otherwise a choice number"""
    T = circ_templates(); v = _shape(inner)
    if not T or v is None: return None
    sc = sorted(((max(float((v * t).sum()) for t in ts), c) for c, ts in T.items()), reverse=True)
    (s1, c1) = sc[0]
    if s1 < 0.45: return None
    if ref_ctx and c1 in '①②③④⑤⑥⑦⑧⑨':
        alt = next(((s, c) for s, c in sc[1:] if c not in '①②③④⑤⑥⑦⑧⑨'), None)
        if alt and alt[0] > s1 - 0.08: c1 = alt[1]
    elif not ref_ctx and c1 not in '①②③④⑤⑥⑦⑧⑨':
        alt = next(((s, c) for s, c in sc[1:] if c in '①②③④⑤⑥⑦⑧⑨'), None)
        if alt and alt[0] > s1 - 0.03: c1 = alt[1]
    return c1


def circled_marks(band, ch):
    """circled characters the recogniser misreads or drops (㉣ -> ②, ⓐ -> @/©, ① lost): every round outline
    with a hole and something inside, at text size; the inside (ring removed) is read on its own and the
    circled character replaces whatever was read at that spot"""
    if not circ_templates(): return ch
    ink = (band < 140).astype(np.uint8)
    rows = ink.sum(1)
    if rows.max() < 3: return ch
    on = np.where(rows >= 0.15 * rows.max())[0]; xh = on[-1] - on[0] + 1
    cs, hier = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None: return ch
    for k, c in enumerate(cs):
        if hier[0][k][3] != -1 or hier[0][k][2] == -1: continue           # outer contour with a hole
        x, y, w, hh = cv2.boundingRect(c)
        if not (0.6 * xh <= hh <= 1.3 * xh and 0.8 <= w / max(1, hh) <= 1.25 and hh >= 12): continue
        area = cv2.contourArea(c); per = cv2.arcLength(c, True)
        if 4 * np.pi * area / max(1, per * per) < 0.72: continue
        kids = []; j = hier[0][k][2]
        while j != -1: kids.append(j); j = hier[0][j][0]
        hole = max(kids, key=lambda j_: cv2.contourArea(cs[j_]))
        if cv2.contourArea(cs[hole]) < 0.3 * area: continue                # a thick blob, not a ring
        m = np.zeros(band.shape, np.uint8); cv2.drawContours(m, [cs[hole]], -1, 1, -1)
        m = cv2.erode(m, np.ones((3, 3), np.uint8))
        inner = np.where(m > 0, band, 255).astype(np.uint8)[y:y + hh, x:x + w]
        inner = cv2.resize(inner, None, fx=64 / hh, fy=64 / hh, interpolation=cv2.INTER_CUBIC)
        if (inner < 140).mean() < 0.04: continue                           # empty ring: ㅇ, o, 0, O
        lo, hi = x - 0.15 * w, x + 1.15 * w
        before = [q for q in ch if q[0] < lo and q[1].strip()]; after = [q for q in ch if q[0] > hi and q[1].strip()]
        ref_ctx = bool(before and before[-1][1] in '①②③④⑤⑥⑦⑧⑨' and before[-1][0] > lo - 2 * w) or \
            bool(after and after[0][1] in '은는이가을를의에과와도로만' and after[0][0] < hi + w)
        best = _circ_char(inner, ref_ctx)
        if not best: continue
        ch = [q for q in ch if not (lo <= q[0] <= hi and q[1].strip())] + [(x + w / 2, best, 0.9)]
    return sorted(ch, key=lambda q: q[0])


PUNCT = os.environ.get('OCR_PUNCT', '1') == '1'
STRETCH = float(os.environ.get('OCR_STRETCH', 1.4))       # Latin-dominant lines read this much wider
PMARK = set('.,…·:;!?。、')


def punct_marks(band, ch):
    """periods / commas / dot leaders the recogniser dropped (it often loses a '.' or ',' at a word end,
    and CTC merges '......' into one or two dots): small dark blobs sitting on the text baseline, alone in
    their columns, with no punctuation read next to them, are put back (a run of them as that many dots)"""
    h, w = band.shape
    thr = int(np.clip(float(np.percentile(band, 1.5)) + 95, 140, 185))   # light print: punctuation is faint too
    ink = (band < thr).astype(np.uint8)
    rows = ink.sum(1)
    if rows.max() < 3: return ch
    on = np.where(rows >= 0.15 * rows.max())[0]
    top, base = int(on[0]), int(on[-1]); xh = base - top + 1
    if xh < 10: return ch
    nc, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    mn = np.full(nc, 255.0); np.minimum.at(mn, lab.ravel(), band.ravel().astype(float))
    _, lab2, st2, _ = cv2.connectedComponentsWithStats((band < 200).astype(np.uint8), connectivity=8)   # faint joins
    colink = ink[top:base + 1].any(0)
    letters = [i for i in range(1, nc) if st[i, 3] >= 0.4 * xh]
    if len(letters) < 3: return ch
    dark = float(np.median(mn[letters]))
    cand, mids = [], []
    for i in range(1, nc):
        x, y, cw, chh, a = st[i]
        cy = y + chh / 2
        if (a >= 3 and cw <= 0.25 * xh and chh <= 0.25 * xh and top + 0.3 * xh <= cy <= top + 0.75 * xh
                and mn[i] <= dark + 70):                                 # centred dots: '⋯⋯' style leaders
            x0, x1 = max(0, x - 1), min(w, x + cw + 1); win = lab[top:base + 1, x0:x1]
            j = lab2[int(cy), x + cw // 2] or lab2[lab == i][0]
            if not ((win != i) & (win > 0)).any() and st2[j, 2] <= 0.3 * xh and st2[j, 3] <= 0.3 * xh:
                mids.append(x + cw / 2)
        if not (a >= max(4, (0.07 * xh) ** 2) and cw <= 0.3 * xh and chh <= 0.45 * xh and cw >= 0.06 * xh): continue
        if y + chh - 1 < base - 0.18 * xh or y < top + 0.5 * xh or y + chh - 1 > base + 0.3 * xh: continue
        if mn[i] > dark + 35: continue                                   # lighter than print: pencil
        j = lab2[y + chh // 2, x + cw // 2] or lab2[lab == i][0]
        if st2[j, 2] > 0.35 * xh or st2[j, 3] > 0.5 * xh: continue        # a broken-off piece of a letter stroke
        x0, x1 = max(0, x - 1), min(w, x + cw + 1)
        r0 = max(top, y - int(0.55 * xh)); win = lab[r0:base + 1, x0:x1]
        if ((win != i) & (win > 0)).any(): continue                     # ink just above it: part of i ! ? : ; 응
        comma = chh >= 1.35 * cw or y + chh - 1 > base + 0.1 * xh
        left = np.where(colink[:max(0, x - 1)])[0]; right = np.where(colink[x + cw + 1:])[0]
        lgap = x - 1 - left[-1] if len(left) else 1e9; rgap = right[0] if len(right) else 1e9
        cand.append((x + cw / 2, ',' if comma else '.', lgap, rgap))
    runs, cur = [], []
    for x in sorted(mids):
        if cur and x - cur[-1] > 0.7 * xh: runs.append(cur); cur = []
        cur.append(x)
    runs.append(cur)
    for r in runs:
        if len(r) >= 3 and np.ptp(np.diff(r)) <= 0.25 * xh:             # evenly spaced: a dot leader
            lo, hi = r[0] - 0.3 * xh, r[-1] + 0.3 * xh
            ch = [q for q in ch if not (q[1] in '.…·⋯ㆍ-~' and lo <= q[0] <= hi)] + [(x, '.', 0.9) for x in r]
    ch = sorted(ch, key=lambda q: q[0])
    if not cand: return ch
    cand.sort()
    groups, cur = [], [cand[0]]
    for c in cand[1:]:
        if c[1] == '.' and cur[-1][1] == '.' and c[0] - cur[-1][0] <= 0.6 * xh: cur.append(c)
        else: groups.append(cur); cur = [c]
    groups.append(cur)
    near = lambda x, r: [q for q in ch if q[1] in PMARK and abs(q[0] - x) <= r]
    for g in groups:
        if len(g) >= 2:                                                   # dot leader: exactly that many dots
            lo, hi = g[0][0] - 0.3 * xh, g[-1][0] + 0.3 * xh
            ch = [q for q in ch if not (q[1] in '.…·' and lo <= q[0] <= hi)] + [(q[0], '.', 0.9) for q in g]
        elif g[0][2] <= 0.35 * xh and g[0][3] >= 0.15 * xh and not near(g[0][0], 0.45 * xh):
            ch = ch + [(g[0][0], g[0][1], 0.9)]          # hugs the letter before it, word gap (or line end) after
    return sorted(ch, key=lambda q: q[0])


def tail_period(band, vis, text):
    """a sentence ending (…다 / …요 / …군) at the end of the line whose period is covered by a pencil mark
    (O / X / ✓ drawn right over it): printed ink sits on the baseline right after the last letter"""
    if not vis or not re.search(r'[다요군네지죠까]$', text): return text
    h, w = band.shape
    ink = band < 150
    rows = ink.sum(1)
    if rows.max() < 3: return text
    on = np.where(rows >= 0.15 * rows.max())[0]; top, base = on[0], on[-1]; xh = base - top + 1
    x = int(vis[-1][0] + 0.45 * xh)                     # just right of the last letter's centre + half width
    seg = ink[max(0, base - int(0.3 * xh)):base + 2, x:x + int(0.45 * xh)]
    return text + '.' if seg.size and seg.any() else text


DECOR = re.compile(r'\s*[\[(]?\s*(뒷\s*면|다음\s*장|다음\s*쪽|뒤\s*쪽|앞\s*면)\s*(에\s*)?계속\s*[\])]?\s*$')


def strip_tails(t):
    """page decorations ([뒷면 계속] …) and pencil junk after the end of a sentence, junk before the text"""
    t = DECOR.sub('', t)
    t = re.sub(r'([.?!])\s*[^\w가-힣\s"”’」』)\]]{1,3}$|([.?!])\s*[A-Za-z×]{1,2}[.,]?$', lambda m_: m_.group(1) or m_.group(2), t)  # '.C' '.×.' marks
    # after sentence-final punctuation: a short tail without real words is a mark ("/ k", "N", "X()", "0 / 1")
    m = re.match(r'^(.*[.?!"”’」』\])])(\s+\S.{0,5})$', t)
    if m and not re.search(r'[가-힣]|[A-Za-z]{3}', m.group(2)): t = m.group(1)
    # leading 1-2 char Latin/digit junk glued in front of Korean text ("D 있다", "AD D<제1수>")
    m = re.match(r'^((?:[A-Za-z0-9]{1,2}\s+){1,2})([가-힣<「『(\[])', t)
    if m and not re.match(r'^\d+\s*\.', t): t = t[len(m.group(1)):]
    return t.strip()


def pp_respace(chars, band):
    """word spacing from the print: blank-column run between neighbouring character centres
    (CTC positions) compared with the line's normal letter gap.  Underlines and box rules run through the
    gaps between words, so long horizontal strokes are taken out first"""
    b = (band < 140).astype(np.uint8)
    rule = cv2.morphologyEx(b, cv2.MORPH_OPEN, np.ones((1, max(8, int(1.2 * band.shape[0]))), np.uint8))
    b = b & ~cv2.dilate(rule, np.ones((3, 1), np.uint8)).astype(bool)
    rows = b.sum(1)                                    # only the line's own rows: strokes of the lines above /
    if rows.max() > 0:                                 # below reaching into the band would fill the gaps
        on = rows >= 0.15 * rows.max(); best = (0, 0, len(rows)); i = 0
        while i < len(on):
            if on[i]:
                j = i
                while j < len(on) and on[j]: j += 1
                if j - i > best[0]: best = (j - i, i, j)
                i = j
            else: i += 1
        b = b[max(0, best[1] - 1):best[2] + 1]
    ink = b.any(0)
    chars = [q for q in chars if q[1] not in '|']      # box rules read as '|' are not letters
    blanks = []
    for a, b in zip(chars, chars[1:]):
        lo, hi = int(round(a[0])), int(round(b[0]))
        run = mx = 0
        for v in ink[max(0, lo):max(0, hi)]:
            run = 0 if v else run + 1; mx = max(mx, run)
        blanks.append(mx)
    if not blanks: return None
    h = band.shape[0]
    v = np.array(sorted(blanks), float); best = None
    for i in range(1, len(v)):                         # Otsu split of the blank widths: letter gaps | word gaps
        lo, hi = v[:i], v[i:]
        sep = len(lo) * len(hi) * (hi.mean() - lo.mean()) ** 2
        if best is None or sep > best[0]: best = (sep, (v[i - 1] + v[i]) / 2, lo.mean(), hi.mean(), len(hi) / len(v))
    fixed = max(0.22 * h, 2.2 * float(np.median(v)) + 2)
    if best and best[3] - best[2] >= 3 and best[3] >= 2 * best[2] + 2 and best[4] <= 0.55 and best[3] >= 0.1 * h:
        thr = min(fixed, max(best[1], 0.08 * h))
    else: thr = fixed                                    # no clear two-cluster split: only clearly wide blanks
    out = chars[0][1]
    for (a, b), bl in zip(zip(chars, chars[1:]), blanks):
        out += (' ' if bl >= thr else '') + b[1]
    return out


def join_syllables(t):
    """Tesseract often splits Korean into single syllables ('진 행 한 다'): when most Hangul tokens are
    single syllables, glue runs of 3+ of them (a missing space is quicker to fix than many extra ones)"""
    tok = t.split(' ')
    core = lambda w: re.sub(r'[^가-힣]', '', w)
    hk = [w for w in tok if core(w)]
    if not hk or sum(len(core(w)) == 1 for w in hk) / len(hk) < 0.5: return t
    out, run = [], []
    for w in tok + ['']:
        if len(core(w)) == 1 and re.fullmatch(r'[가-힣][.,?!]?', w): run.append(w); continue
        if run: out += [''.join(run)] if len(run) >= 3 else run; run = []
        if w: out.append(w)
    return ' '.join(out)


POINTS_TAIL = re.compile(r'\s*(?:[\[(（]\s*\d\s*(?:점|정|접|4|2)?\s*[\])）1l|]?|\d\s*점\s*[\]1l|]?)\s*$')


def clean_tokens(t):
    """stray marks at the line start, Latin garbage inside Korean lines (-> □ for the reviewer)"""
    tok = t.split()
    keep_start = re.compile(r'^(\d{1,2}\.|[①②③④⑤㉠-㉤ⓐ-ⓔㄱ-ㅎ]|\(|\[|[가-힣A-Za-z0-9“‘"\'「『<〈*※→-])')
    while tok and not keep_start.match(tok[0]) and len(tok[0]) <= 3: tok.pop(0)
    hangul = sum('가' <= c <= '힣' for c in t)
    latin = sum(c.isascii() and c.isalpha() for c in t)
    if hangul > 2 * max(1, latin):                       # Korean line: isolated Latin clusters are misreads
        out = []
        for w in tok:
            core = re.sub(r'[^A-Za-z]', '', w)
            if core and len(core) >= 2 and not re.search(r'[가-힣]', w) and not re.fullmatch(r'[A-Z]{1,3}|AI|[a-z]+[.,]?', w) \
                    and (core.isupper() or re.search(r'[A-Z].*[a-z]|[a-z].*[A-Z]', core)):
                out.append('□')
            else: out.append(w)
        tok = out
    t = ' '.join(tok)
    return re.sub(r'(□\s*){2,}', '□ ', t).strip()


CIRC_JAMO = dict(zip('ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ', '㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩㉪㉫㉬㉭'))


def circ_jamo(t):
    """the recogniser has no ㉠-㉭ and reads the circled reference mark as its bare consonant ('ㄴ신뢰할'):
    a lone consonant glued to the word after it is never ordinary text (<보기> items are 'ㄱ.', 'ㄱ, ㄴ')"""
    # 'ㄱ과 ㄴ은' (a bare particle after it) can be either <보기> letters or circled marks: left as read
    return re.sub(r'(?<![가-힣ㄱ-ㅎㅏ-ㅣ])([ㄱ-ㅎ])(?=[가-힣])(?!(?:과|와|은|는|이|가|을|를|에|의|도|만|로|으로|에서|이나|나)(?:[^가-힣]|$))',
                  lambda m: CIRC_JAMO.get(m.group(1), m.group(1)), t)


HANJA_GAP = re.compile(r'[가-힣]\(\s*\)|[가-힣]\[\s*\]')     # 도()의: the Hanja in the brackets was dropped


def fix_line(t, state):
    t = t.replace('|', '').replace('  ', ' ').strip()
    t = circ_jamo(t)
    t = clean_tokens(t)
    t = join_syllables(t)
    t = re.sub(r'\s+([,.?!])', r'\1', t)
    m = re.match(r'^(\d{1,2})\s*\.\s*(.*)$', t)
    if m: state['c'] = 0; return f'{m.group(1)}. {m.group(2)}'
    m = re.match(r'^([①②③④⑤])\s*(.*)$', t)
    if m:                                           # read correctly: trust it, keep the counter in step
        state['c'] = min(CIRC.index(m.group(1)) + 1, 4); return f'{m.group(1)} {m.group(2)}'
    m = re.match(r'^(\ue200|[@©®Ⓒⓒ0O]{1,2})\s*(.*)$', t)
    if m and state.get('choices', True):            # circle seen but digit unreadable: next in sequence
        i = state['c']; state['c'] = min(i + 1, 4)
        return f'{CIRC[i]} {m.group(2)}'
    return t


def fill(n):
    path = E + f'/c/p{n}.txt'
    if not os.path.exists(path): print(f'p{n}: no c/p{n}.txt (run ek layout first)'); return
    L = open(path, encoding='utf-8').read().split('\n')
    if not any(PH_RE.search(l) for l in L): print(f'p{n}: no «row» placeholders'); return
    # pass 1: collect all placeholder rows of the page, recognise them in one stacked run
    reqs, where, blk = [], {}, None
    for i, l in enumerate(L):
        if l.startswith('#'):
            parts = l[1:].split(); blk = (parts[0], *map(int, parts[1:5])); continue
        m = PH_RE.search(l)
        if m and blk is not None:
            where[i] = len(reqs); reqs.append((blk[1], blk[2], int(m.group(2))))
    CONF.clear(); texts = ocr_strips(n, reqs)
    out, blk, state, touched, filled = [], None, {'c': 0}, set(), 0
    for i, l in enumerate(L):
        if l.startswith('#'):
            parts = l[1:].split(); blk = (parts[0], *map(int, parts[1:5])); state = {'c': 0}
            out.append(l); continue
        m = PH_RE.search(l)
        if not m or blk is None: out.append(l); continue
        t = re.sub(r'[\s|ㅣ]+$', '', texts[where[i]]).strip(); conf = CONF[where[i]]
        tail = l[m.end():]
        if tail.rstrip().endswith('»[?점]'):                    # the right-aligned [N점] is a separate label
            pm = re.search(r'[\[(]\s*(\d)\s*(?:점|정|접)\s*[\])]?\s*$|(\d)\s*점\s*[\]1l]?\s*$', t)
            if pm: tail = tail.replace('»[?점]', f'»[{pm.group(1) or pm.group(2)}점]')
            t = POINTS_TAIL.sub('', t)
        txt = fix_line(t, state) if t.strip() else ''
        if not txt.strip(): txt = '«OCR 실패 — 직접 입력»'
        if t.strip() and (conf < LOWCONF or HANJA_GAP.search(txt)): txt = f'«OCR? {txt}»'          # unreliable line: QA fails until retyped
        out.append(l[:m.start()] + txt + tail); touched.add(blk[0]); filled += 1
    out = [(l + ' ocr=1') if l.startswith('#') and l[1:].split()[0] in touched and 'ocr=1' not in l else l for l in out]
    open(path, 'w', encoding='utf-8').write('\n'.join(out))
    print(f'p{n}: {filled} rows drafted by OCR in {len(touched)} blocks (marked ocr=1 — review, then remove)')


if __name__ == '__main__':
    pp = ENGINE == 'ppocr' or (ENGINE == 'auto' and __import__('ppocr').available())
    if not pp and subprocess.run(['which', 'tesseract'], capture_output=True).returncode:
        raise SystemExit('no OCR engine: run `ek setup` (PP-OCR model or tesseract)')
    pages = [int(a) for a in sys.argv[1:]] or sorted(int(re.findall(r'p(\d+)\.txt', p)[0]) for p in glob.glob(E + '/c/p*.txt'))
    for n in pages: fill(n)
