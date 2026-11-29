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
    Also fills MARKS (per line: the style of every character, see _pp_line) next to CONF.
    Browser: a line read with every model answer known is remembered by its image, so the next model
    round does not work it out again (the result depends on the band and the settings only)"""
    import ppocr
    res = []
    for b0 in bands:
        if ppocr.WEB:
            import hashlib, _ekweb
            L_ = _ekweb.__dict__.setdefault('OCRLINE', {})
            g_ = np.ascontiguousarray(b0)
            lk = hashlib.sha1(g_.tobytes() + repr((g_.shape, g_.dtype.str, STRETCH, CIRCLED, PUNCT, RESPACE, RULES, RINGS, UNDER, BOLD, REREAD, LM, LM_W, LM_TOP, LM_MIN, LM_QUOTE, LM_MARGIN)).encode()).hexdigest()
            if lk in L_: res.append(L_[lk][0]); CONF.append(L_[lk][1]); MARKS.append(L_[lk][2]); WEIGHTS.append(L_[lk][3]); LMCH.append(L_[lk][4]); continue
            m0 = ppocr.misses()
        nw, nl = len(WEIGHTS), len(LMCH); text, conf, marks = _pp_line(b0, ppocr)
        if len(WEIGHTS) == nw: WEIGHTS.append([])          # (a line with no words)
        if len(LMCH) == nl: LMCH.append([])
        res.append(text); CONF.append(conf); MARKS.append(marks)
        if ppocr.WEB and ppocr.misses() == m0:
            if len(L_) > 20000: L_.clear()
            L_[lk] = (text, conf, marks, WEIGHTS[-1], LMCH[-1])
    return res


MARKS = []                      # per line of the last ocr_strips call: style of each character (MK)
RULES = os.environ.get('OCR_RULES', '1') == '1'          # box side rules taken out before reading (no 'I'/'|')
RINGS = os.environ.get('OCR_RINGS', '1') == '1'          # circled characters: the inside read on its own
UNDER = os.environ.get('OCR_UNDER', '1') == '1'          # printed underlines -> __..__


def _pp_line(b, ppocr):
    """one band -> (text, confidence %, marks): marks = one style string per character of text ('u':
    underlined in print, 'x' in a box, '' plain); confidence -1: nothing printed in the band (rules,
    erased marks, specks only)"""
    b = drop_edge_fragments(b)
    if RULES: b = drop_rules(b)
    cols = np.where((b < 140).sum(0) > 0)[0]
    if not len(cols) or not printed(b): return '', -1.0, ''
    b = b[:, max(0, cols[0] - 12):cols[-1] + 13]        # recognise only the inked extent (wide blanks confuse CTC)
    rg = ring_glyphs(b) if RINGS else []
    pad = cv2.copyMakeBorder(b, 6, 6, 10, 10, cv2.BORDER_CONSTANT, value=255)
    m0 = ppocr.misses()
    text, conf, ch = ppocr.recognise(pad, alts=True)
    alt = {q[0] - 10: q[3] for q in ch}; ch = [q[:3] for q in ch]
    rr = read_rings(rg, ppocr)                          # same model round as the line itself
    if ppocr.misses() > m0: return '', 0.0, ''          # browser: not read yet, everything below depends on it (next round)
    lat = sum(c.isascii() and c.isalpha() for c in text); han = sum('가' <= c <= '힣' for c in text)
    ul = underlines(b, han >= lat) if UNDER else []
    if STRETCH > 1 and lat >= 6 and lat > 2 * han:      # Latin line: CTC merges doubled letters (tell -> tel)
        p2 = cv2.resize(pad, None, fx=STRETCH, fy=1, interpolation=cv2.INTER_CUBIC)
        t2, c2, ch2 = ppocr.recognise(p2)
        if ppocr.misses() > m0: return '', 0.0, ''
        if t2.strip(): text, conf, ch = t2, c2, [(x / STRETCH, c_, p_) for x, c_, p_ in ch2]
    ch = [(x - 10, c, p) for x, c, p in ch]
    if REREAD and han > lat:
        ch = reread(b, ch, alt, ppocr)
        if ppocr.misses() > m0: return '', 0.0, ''
    if rr: ch = place_rings(ch, rg, rr)
    elif CIRCLED: ch = circled_marks(b, ch)
    ch = arrows(b, ch)
    ch = corner_brackets(b, ch)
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
    if not rr and circled_at_start(b) and not re.match(r'^([①-⑳㉠-㉭ⓐ-ⓩ]|\d+\.)', text):
        text = ' ' + re.sub(r'^(?:[@©®Ⓒⓒ0O][\w)]{0,2}|\(?\d\)?|[(\[{]\S{0,2})\s+', '', text)
    if not text.strip(): return '', -1.0, ''             # nothing readable: not text (a box corner, a speck)
    LMCH.append([])
    if LM and han > lat: text = lm_fix(text, char_x(text, ch), alt)
    marks = ''
    if ul:
        xs = char_x(text, ch)
        v = sorted(q[0] for q in ch if q[1].strip()); tol = 0.4 * float(np.median(np.diff(v))) if len(v) > 2 else 4
        marks = _fill_marks(text, [next((k for a, z, k in ul if a - tol <= x <= z + tol), '') if x is not None and
                                   not CIRCLED_RE.match(c) else '' for x, c in zip(xs, text)])   # ⓐ__..__: the mark outside
    WEIGHTS.append(word_weights(b, text, char_x(text, ch)) if BOLD else [])
    return text, conf * 100, marks


BOLD = os.environ.get('OCR_BOLD', '1') == '1'     # bold words (emphasis like 않은 / 부정행위로); whole lines are not reliable on photos
BOLD_LINE = os.environ.get('OCR_BOLD_LINE', '0') == '1'
BOLD_P = float(os.environ.get('OCR_BOLD_P', 0.85))     # bold: the classifier at least this sure
BOLD_GAP = float(os.environ.get('OCR_BOLD_GAP', 2.0))   # .. and this many log-odds above the line's median word
# logistic regression on bold_feats, fitted to synthetic words (regular / bold Myeongjo, Gothic, Noto, Tinos,
# Arimo; blurred, noised, rescaled like photographed print)
BOLD_W = np.array([40.1419, 3.1717, -27.7303, 8.2761, -0.6686, 19.3124, -1.3588, -0.3944, -9.108], np.float32)
WEIGHTS = []                    # per line: [(first char, last char + 1, stroke width, script)] of its words


def word_weights(b, text, xs):
    """probability of bold for every word of a line (bold_feats + BOLD_W)"""
    v = sorted(x for x in xs if x is not None); gap = float(np.median(np.diff(v))) if len(v) > 2 else 10.0
    ink = (b < 150).astype(np.uint8)                       # underlines, box and blank lines are not letters
    hl = cv2.morphologyEx(cv2.dilate(ink, np.ones((3, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, max(16, int(0.9 * b.shape[0]))), np.uint8))
    g = b.copy(); g[cv2.dilate(hl, np.ones((5, 3), np.uint8)) > 0] = 255
    out = []
    for m in re.finditer(r'\S+', text):
        p = [xs[k] for k in range(m.start(), m.end()) if xs[k] is not None]
        if len(p) < 2 or sum(c.isalpha() for c in m.group()) < 2: continue        # ①, ※, a lone letter: too little
        a, z = int(max(0, min(p) - 0.5 * gap)), int(max(p) + 0.5 * gap) + 1
        han = sum('가' <= c <= '힣' for c in m.group()) >= sum(c.isascii() and c.isalpha() for c in m.group())
        f = bold_feats(g[:, a:z], han)
        if f is not None: out.append((m.start(), m.end(), float(1 / (1 + np.exp(-float(f @ BOLD_W)))), 'k' if han else 'l'))
    return out


def bold_feats(g, han):
    """features of one word's grey crop (white paper, dark print) for the bold classifier (BOLD_W):
    stroke width from ink mass / edge length and from the distance transform, ink cover, darkness — the
    widths relative to the letters' height, so the size does not matter"""
    g = g.astype(np.float32); bg = float(np.percentile(g, 95))
    d = np.clip(bg - g, 0, None)
    prof = (d > 0.35 * bg).sum(1)
    if prof.max() < 2: return None
    on = np.where(prof >= 0.15 * prof.max())[0]; em = float(on[-1] - on[0] + 1)
    if em < 8: return None
    gy, gx = np.gradient(d); e = np.hypot(gx, gy).sum()
    dd = d.copy(); dd[dd < 0.25 * bg] = 0
    sw1 = 2 * dd.sum() / max(1.0, e) / em
    ink = (g < bg - 0.45 * (bg - float(np.percentile(g, 2)))).astype(np.uint8)
    body = ink[on[0]:on[-1] + 1]; cols = np.where(body.any(0))[0]
    cover = float(body[:, cols[0]:cols[-1] + 1].mean()) if len(cols) else 0.0
    dt = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    sw2 = 2 * float(np.mean(dt[ink > 0])) / em if ink.any() else 0.0
    dark = (bg - float(np.percentile(g, 3))) / max(1.0, bg)
    return np.array([sw1, cover, sw2, dark, float(han), sw1 * han, cover * han, sw2 * han, 1.0], np.float32)


def _boldable(w):
    """a word worth marking bold: two or more Hangul syllables, or a Latin word of four letters or more
    (short words and lone signs give the stroke-width classifier too little ink)"""
    return len(re.findall(r'[가-힣]', w)) >= 2 or len(re.findall(r'[A-Za-z]', w)) >= 4


def bold_marks(text, weights, med, marks):
    """'b' on the words the classifier is sure are bold and its neighbours are not, or on the whole line
    when nearly all its words are"""
    if not weights: return marks
    m = list(marks) if marks else [''] * len(text)
    ps = np.array([w for _, _, w, _ in weights]); mid = float(np.median(ps))
    if BOLD_LINE and len(ps) >= 2 and mid >= BOLD_P and (ps >= 0.6).mean() >= 0.75: spans = [(0, len(text))]
    else:                                               # clearly heavier than the line's other words (log-odds)
        lg = lambda p: float(np.log(max(p, 1e-4) / max(1 - p, 1e-4))); lm = lg(mid)
        spans = [(i0, i1) for i0, i1, w, _ in weights if w >= BOLD_P and lg(w) - lm >= BOLD_GAP and len(ps) >= 3 and _boldable(text[i0:i1])]
    if not spans: return marks
    for i0, i1 in spans:
        for k in range(i0, min(i1, len(text))):
            if not text[k].isspace() and 'b' not in m[k]: m[k] += 'b'
    return _fill_marks(text, m)


LM = os.environ.get('OCR_LM', '1') == '1' and __import__('kolm').available()
LM_W = float(os.environ.get('OCR_LM_W', 5.0))         # weight of the recogniser's own log probability
LM_TOP = float(os.environ.get('OCR_LM_TOP', 0.85))   # unsure: its best syllable below this
LM_MIN = float(os.environ.get('OCR_LM_MIN', 0.05))   # alternatives at least this likely
LM_QUOTE = os.environ.get('OCR_LM_QUOTE', '1') == '1'
LM_MARGIN = float(os.environ.get('OCR_LM_MARGIN', 3.0))   # bits the change must win by (at most 2 per line)


LMCH = []                       # per line: the n-gram corrections made [(char index, syllable read)]


def keep_own_words(texts, changes):
    """corrections undone where the syllable pair as read occurs elsewhere on the page as well: the exam's
    own words (dialect: 히여, 허게; names) are not misreadings"""
    from collections import Counter
    orig = []
    for t, ch in zip(texts, changes):
        t = list(t)
        for i, c in ch: t[i] = c
        orig.append(''.join(t))
    cnt = Counter(a + b for t in orig for a, b in zip(t, t[1:]) if '가' <= a <= '힣' and '가' <= b <= '힣')
    out = []
    for t, o, ch in zip(texts, orig, changes):
        t = list(t)
        for i, c in ch:
            if any(cnt[p] >= 2 for p in (o[i - 1:i + 1] if i else '', o[i:i + 2]) if len(p) == 2): t[i] = c
        out.append(''.join(t))
    return out


REREAD = os.environ.get('OCR_REREAD', '1') == '1'
REREAD_TOP = float(os.environ.get('OCR_REREAD_TOP', 0.9))
RR_PAD = int(os.environ.get('OCR_RR_PAD', 2))


def reread(b, ch, alt, ppocr):
    """Hangul syllables read with doubt (best below REREAD_TOP, another syllable offered): each cut out on
    its own and read again (all of a line's in one model call, side by side); the syllable both readings
    find likeliest wins (ㅓ/ㅕ, ㅏ/ㅣ, 놈/높: one stroke more or less)"""
    xs = [q[0] for q in ch if q[1].strip()]
    if len(xs) < 3: return ch
    gap = float(np.median(np.diff(xs)))
    doubt = [k for k, q in enumerate(ch) if '가' <= q[1] <= '힣' and (a := alt.get(q[0])) and a[0][1] < REREAD_TOP
             and sum('가' <= h <= '힣' and p_ >= 0.05 for h, p_ in a) >= 2]
    if not doubt: return ch
    rows = (b < 140).sum(1); on = np.where(rows >= 0.1 * rows.max())[0]
    y0, y1 = max(0, on[0] - RR_PAD), min(b.shape[0], on[-1] + 1 + RR_PAD)        # the letters' rows: more pixels per stroke
    bb = b[y0:y1]; h = bb.shape[0]; tiles, spans, x = [], [], 0
    for k in doubt:
        cx = ch[k][0]; a, z = int(max(0, cx - 0.55 * gap)), int(min(b.shape[1], cx + 0.55 * gap))
        t = np.full((h, (z - a) + int(gap)), 255, np.uint8); t[:, int(gap) // 2:int(gap) // 2 + z - a] = bb[:, a:z]
        tiles.append(t); spans.append((x + int(gap) // 2, x + int(gap) // 2 + z - a)); x += t.shape[1]
    got = ppocr.glyphs(np.hstack(tiles), spans)
    out = list(ch)
    for k, g in zip(doubt, got):
        a = dict(alt[ch[k][0]]); gd = dict(g)
        if not gd: continue
        best = max((c for c in a if '가' <= c <= '힣'), key=lambda c: np.log(a[c]) + np.log(gd.get(c, 0.01)))
        if best != ch[k][1]:
            out[k] = (ch[k][0], best, ch[k][2])
            alt[ch[k][0]] = sorted(a.items(), key=lambda q: -(q[1] if q[0] != best else 1.0))
    return out


def lm_fix(text, xs, alt):
    """Korean syllables the recogniser was unsure of: among the syllables it offered at that place, the
    one the syllable n-gram model (kolm.py) finds most likely in its context (3 either side) together with
    the recogniser's own probability (문향 -> 문항, 디를 -> 다를, 비랍니다 -> 바랍니다), only when it wins clearly,
    at most twice a line, and not in quoted speech"""
    import kolm
    if LM_QUOTE and re.search(r'["“”]', text): return text                # speech: dialect and sounds the statistics do not know
    t = list(text); n = 0
    for i, c in enumerate(t):
        a = alt.get(xs[i]) if xs[i] is not None else None
        if not a or not ('가' <= c <= '힣'): continue
        cands = [(h, q) for h, q in a if '가' <= h <= '힣' and q >= LM_MIN]
        if len(cands) < 2 or cands[0][1] >= LM_TOP or c not in dict(cands): continue
        lo, hi = max(0, i - 3), min(len(t), i + 4)
        sc = lambda h, q: kolm.logp(''.join(t[lo:i] + [h] + t[i + 1:hi]), False) + LM_W * float(np.log2(q))
        best = max(cands, key=lambda hq: sc(*hq))
        if best[0] != c and sc(*best) - sc(c, dict(cands)[c]) >= LM_MARGIN:
            t[i] = best[0]; n += 1; LMCH[-1].append((i, c))
            if n >= 2: break
    return ''.join(t)


def corner_brackets(b, ch):
    """「 」 (title marks) read as [ ]: the recogniser has no corner brackets; a bracket with a bar at only
    one end is a corner bracket (「: bar at the top, stroke on the left; 」: bar at the bottom)"""
    if not any(q[1] in '[]' for q in ch): return ch
    ink = (b < 150).astype(np.uint8)
    rows = ink.sum(1)
    if rows.max() < 3: return ch
    on = np.where(rows >= 0.15 * rows.max())[0]; em = on[-1] - on[0] + 1
    nc, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    out = []
    for q in ch:
        if q[1] not in '[]': out.append(q); continue
        x = int(round(q[0])); a, z = max(0, x - int(0.2 * em)), x + int(0.2 * em) + 1
        ids = [i for i in range(1, nc) if st[i, 0] < z and st[i, 0] + st[i, 2] > a and st[i, 3] >= 0.45 * em and st[i, 2] <= 0.4 * em]
        if not ids: out.append(q); continue
        i = max(ids, key=lambda i: st[i, 3]); x0, y0, w, h = st[i, :4]
        m = lab[y0:y0 + h, x0:x0 + w] == i; k = max(2, h // 6)
        tb, bb = m[:k].any(0).mean() >= 0.6, m[-k:].any(0).mean() >= 0.6
        c = '「' if tb and not bb and q[1] == '[' else '」' if bb and not tb and q[1] == ']' else q[1]
        out.append((q[0], c, q[2]))
    op = None; fixed = []                                   # a closer follows its opener: 「..」, [..]
    for q in out:
        c = q[1]
        if c in '[「': op = c
        elif c in ']」': c = '」' if op == '「' else ']'; op = None
        fixed.append((q[0], c, q[2]))
    out = fixed
    t = ''.join(q[1] for q in out)
    if re.search(r'[「\[]\s*\d\s*점\s*[」\]]', t):                  # [3점] keeps its square brackets
        out = [(q[0], {'「': '[', '」': ']'}.get(q[1], q[1]), q[2]) for q in out]
    return out


def arrows(b, ch):
    """→ ← ↔ the recogniser read as nothing (small thin arrows between words, as in 'A → B'): a long thin
    horizontal stroke at mid-height, alone in its columns, thicker at an end (the head), where no character
    was read"""
    ink = (b < 150).astype(np.uint8)
    rows = ink.sum(1)
    if rows.max() < 3: return ch
    on = np.where(rows >= 0.15 * rows.max())[0]; top, base = int(on[0]), int(on[-1]); em = base - top + 1
    if em < 10: return ch
    joined = cv2.morphologyEx((b < 185).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))   # head + shaft
    nc, lab, st, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    for i in range(1, nc):
        x, y, w, h, a = st[i]
        if not (w >= 0.6 * em and h <= 0.6 * em and w >= 2.5 * h and top + 0.25 * em <= y + h / 2 <= top + 0.8 * em): continue
        if any(x - 2 <= q[0] <= x + w + 2 and q[1].strip() for q in ch): continue      # read as something already
        col = ((lab[:, x:x + w] == i) & (ink[:, x:x + w] > 0)).sum(0); k = max(2, w // 5)
        l, r, mid = col[:k].max(), col[-k:].max(), np.median(col[k:-k]) if w > 2 * k else 1
        if mid > 3: continue                                                       # not a thin shaft
        c = '↔' if l >= mid + 3 and r >= mid + 3 else '→' if r >= mid + 3 else '←' if l >= mid + 3 else None
        if c: ch = sorted(ch + [(x + w / 2, c, 0.9)], key=lambda q: q[0])
    return ch


def printed(b):
    """anything left in the band that can be print: not only long straight lines (rules, blanks)"""
    ink = (b < 140).astype(np.uint8)
    h = b.shape[0]
    hl = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, max(12, int(0.8 * h))), np.uint8))
    rest = (ink & ~cv2.dilate(hl, np.ones((5, 3), np.uint8)).astype(bool)).astype(np.uint8)
    nc, lab, st, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    return any(st[i, 4] >= 12 and st[i, 3] >= 0.2 * h for i in range(1, nc))


def drop_rules(b):
    """box side rules cut into the band (read as I, |, l, II): straight vertical strokes running from the
    band's top or bottom edge over most of its height — every letter of the row ends inside the band"""
    h = b.shape[0]
    if h < 16: return b
    ink = (b < 170).astype(np.uint8)
    v = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(8, int(0.6 * h)), 1), np.uint8))
    if not v.any(): return b
    nc, lab, st, _ = cv2.connectedComponentsWithStats(v, connectivity=8)
    _, lab0, st0, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    kill = np.zeros_like(ink)
    for i in range(1, nc):
        x, y, w, hh, a = st[i]
        if w > max(6, 0.25 * hh) or hh < 0.7 * h or not (y <= 1 or y + hh >= h - 1): continue
        j = lab0[y + hh // 2, x + int(np.argmax(v[y + hh // 2, x:x + w]))]   # the ink it belongs to: a line alone,
        if hh >= 0.95 * h or st0[j, 2] <= max(6, 0.3 * h): kill[lab == i] = 1   # not the stroke of a letter (ㅐ ㅖ)
    if not kill.any(): return b
    kill = cv2.dilate(kill, np.ones((1, 3), np.uint8))
    out = b.copy(); out[kill > 0] = 255
    return out


def underlines(b, hangul=True, dbg=False):
    """printed underlines and boxes around words -> [(x0, x1, 'u' | 'x')] (band px): long thin horizontal
    strokes (slightly wavy in photos) whose top is level with or below the bottoms of the letters, with
    letters above most of their length; 'x' when a second such line runs above the same letters (a word in a
    box).  Not: the bottom strokes of two Hangul letters in a row (higher), a blank to write in (no letters
    above), a box rule (runs on past the text)"""
    h, w = b.shape
    ink = (b < 150).astype(np.uint8)
    if ink.sum() < 20: return []
    k = max(16, int(0.9 * h))
    hl = cv2.morphologyEx(cv2.dilate(ink, np.ones((3, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, k), np.uint8)) & ink
    if not hl.any(): return []
    txt = (ink & ~cv2.dilate(hl, np.ones((3, 1), np.uint8)).astype(bool)).astype(np.uint8)
    rows = txt.sum(1); tcols = np.where(txt.any(0))[0]
    if len(tcols) < 8: return []
    top = int(np.where(rows >= 0.15 * rows.max())[0][0])
    low = h - 1 - txt[::-1, tcols].argmax(0)                 # lowest ink of every inked column
    base = float(np.percentile(low, 85 if hangul else 50))  # the letters' bottom line (Latin: not the descenders)
    em = max(8.0, base - top + 1)
    light = (b < 185).astype(np.uint8)                      # the faint ends of a line
    nc, lab, st, _ = cv2.connectedComponentsWithStats(hl, connectivity=8)
    segs = []
    for i in range(1, nc):
        x, y, ww, hh, a = st[i]
        if ww < k or hh > 0.35 * h: continue
        m = lab[:, x:x + ww] == i
        tops = m.argmax(0)[m.any(0)]
        x0_ = _trace(light, int(x), int(m[:, 0].argmax()), -1); x1_ = _trace(light, int(x + ww - 1), int(m[:, -1].argmax()), 1)
        segs.append([x0_, x1_ + 1, float(np.median(tops))])
    segs.sort()
    merged = []
    for s in segs:                                      # pieces of one wavy line
        if merged and s[0] - merged[-1][1] <= max(6, 0.5 * em) and abs(s[2] - merged[-1][2]) <= max(4, 0.2 * em):
            p = merged[-1]; n0, n1 = p[1] - p[0], s[1] - s[0]
            merged[-1] = [p[0], max(p[1], s[1]), (p[2] * n0 + s[2] * n1) / (n0 + n1)]
        else: merged.append(s)
    out = []
    if dbg: print('  base', base, 'em', em, 'top', top, 'tcols', tcols[0], tcols[-1], 'merged', merged)
    for x0, x1, yt in merged:
        d = yt - base
        if d < (-0.1 if hangul else -0.15) * em or (d < -1 and x1 - x0 < 3 * em) or d > 0.6 * em: continue
        if x0 < tcols[0] - 0.8 * em or x1 > tcols[-1] + 0.8 * em: continue       # runs past the text: a rule
        if txt[top:int(base) + 1, x0:x1].any(0).mean() < 0.4: continue            # a blank to fill in
        roof = [s for s in merged if s[2] < top + 0.25 * em and min(x1, s[1]) - max(x0, s[0]) >= 0.8 * (x1 - x0)
                and s[1] - s[0] <= 1.6 * (x1 - x0) + em]
        if roof: x0, x1 = min(x0, roof[0][0]), max(x1, roof[0][1])
        out.append((x0, x1, 'x' if roof else 'u'))
    return out


SHRINK = float(os.environ.get('OCR_SHRINK', 0.86))


def _trace(ink, x, y, step, gap=3):
    """follow a thin line from column x (row y) while it goes on, over breaks of up to gap px (the opening
    cuts off its wavy, faint ends); its row follows the line where only the line is inked"""
    h, w = ink.shape
    end, miss = x, 0
    while 0 <= x + step < w and miss <= gap:
        x += step
        col = ink[max(0, y - 2):y + 3, x]
        if not col.any(): miss += 1; continue
        miss = 0; end = x
        if col.sum() <= 3: y = max(0, y - 2) + int(np.round(np.mean(np.where(col)[0])))
    return end


def ring_glyphs(b):
    """circled characters of the band (①, ⓐ, ㉠, Ⓐ ...) -> [(x0, x1, ring height, inside, hough)]: inside = the
    glyph in the ring, ring removed, tight crop on white, found by Hough.  Found by the ring's inner edge (a round hole at
    text size with something in it: the ring itself often touches the next letter, a tilde or an underline),
    and, for rings too thin to be whole, as circles of inked outline standing free (Hough)"""
    rows = (b < 140).sum(1)
    if rows.max() < 3: return []
    on = np.where(rows >= 0.15 * rows.max())[0]; xh = on[-1] - on[0] + 1
    out = []
    for thr in (170, 140):                              # thin rings in photos are only whole at the lighter level
        cs, hier = cv2.findContours((b < thr).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        if hier is not None: out = _rings(b, cs, hier, xh, out)
    on = np.where(rows >= 0.05 * rows.max())[0]; ext = on[-1] - on[0] + 1        # ascenders to descenders
    cs = cv2.HoughCircles(cv2.GaussianBlur(b, (3, 3), 0.8), cv2.HOUGH_GRADIENT, dp=1, minDist=max(4, int(0.6 * ext)),
                          param1=120, param2=12, minRadius=max(4, int(0.38 * ext)), maxRadius=max(5, int(0.6 * ext)))
    for cx, cy, r in (cs[0] if cs is not None else []):
        if any(cx - r < q[1] and q[0] < cx + r for q in out): continue
        on_, off = _circle_ink(b, cx, cy, r)
        if on_ < 0.85 or off > 0.15: continue
        g = _inside(b, int(cx - r), int(cy - r), int(2 * r), int(2 * r), lambda m: cv2.circle(m, (int(round(cx)), int(round(cy))), int(0.78 * r), 1, -1))
        if g is not None: out.append((int(cx - r - 1), int(cx + r + 1), int(2 * r + 2), g, True))
    return sorted(out, key=lambda r: r[0])


def _circle_ink(b, cx, cy, r):
    """share of a circle's outline (within 1 px) that is inked, and of the circle 4 px outside it"""
    h, w = b.shape
    t = np.linspace(0, 2 * np.pi, 72, endpoint=False); best = 0.0
    for rr in (r - 1, r, r + 1):
        xs = np.round(cx + rr * np.cos(t)).astype(int); ys = np.round(cy + rr * np.sin(t)).astype(int)
        on = np.zeros(len(t), bool)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                on |= b[np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)] < 175
        best = max(best, float(on.mean()))
    xo = np.clip(np.round(cx + (r + 4) * np.cos(t)).astype(int), 0, w - 1); yo = np.clip(np.round(cy + (r + 4) * np.sin(t)).astype(int), 0, h - 1)
    return best, float((b[yo, xo] < 175).mean())


def _inside(b, x, y, w, hh, draw):
    """the glyph inside a ring (mask drawn by draw(mask)) -> tight crop on white, or None: empty (o, O, 0, ㅇ),
    a speck, or off-centre (what is left of the walls of ㅁ / ㅇ: a character sits in the middle of its ring)"""
    m = np.zeros(b.shape, np.uint8); draw(m)
    x, y = max(0, x), max(0, y)
    inner = np.where(m > 0, b, 255).astype(np.uint8)[y:y + hh, x:x + w]
    if not inner.size or (inner < 140).mean() < 0.04: return None
    ys, xs = np.where(inner < 150)
    g = inner[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    if g.shape[0] < 0.3 * hh: return None
    if abs((xs.min() + xs.max()) / 2 - w / 2) > 0.2 * w or abs((ys.min() + ys.max()) / 2 - hh / 2) > 0.2 * hh: return None
    return np.where(g > 190, 255, g).astype(np.uint8)


def _rings(b, cs, hier, xh, out):
    for k, c in enumerate(cs):
        if hier[0][k][3] == -1: continue                                   # holes only
        hull = cv2.convexHull(c)                                           # (the letter may touch the ring)
        x, y, w, hh = cv2.boundingRect(hull)
        if not (max(7, 0.6 * xh) <= hh <= 1.2 * xh and 0.75 <= w / hh <= 1.3): continue
        area = cv2.contourArea(hull); per = cv2.arcLength(hull, True)
        if not (0.68 <= area / (w * hh) <= 0.84) or 4 * np.pi * area / max(1, per * per) < 0.93: continue
        hp = hull.reshape(-1, 2).astype(np.float32)                        # a circle: every point of its outline
        pts = np.vstack([np.linspace(hp[i], hp[(i + 1) % len(hp)], 6, endpoint=False) for i in range(len(hp))])
        r = np.hypot(pts[:, 0] - x - w / 2, pts[:, 1] - y - hh / 2)       # as far from the centre (not ㅁ ㅂ ㅇ)
        if r.std() > 0.09 * r.mean(): continue
        if any(x < q[1] and q[0] < x + w for q in out): continue           # a second hole of the same ring
        cx, cy = x + w / 2, y + hh / 2                                     # the ring's inside, shrunk off its edge
        small = np.round((hull.reshape(-1, 2) - (cx, cy)) * SHRINK + (cx, cy)).astype(np.int32)
        g = _inside(b, x, y, w, hh, lambda m: cv2.fillPoly(m, [small], 1))
        if g is None: continue
        t = max(1, int(round(0.08 * hh)))                                  # ring stroke around the hole
        out.append((int(x - t), int(x + w + t), int(hh + 2 * t), g, False))
    return out


def read_rings(rg, ppocr):
    """the insides of the circled characters of a line, in one model call: side by side, each centred in a
    line 1.25 ring heights high with its own height of white on either side -> per ring [(char, prob)]"""
    if not rg: return []
    H = max(int(round(1.25 * r[2])) for r in rg)
    tiles, spans, x = [], [], 0
    for x0, x1, hh, g, _ in rg:
        gh, gw = g.shape
        if gh > H: g = cv2.resize(g, (max(1, gw * H // gh), H), interpolation=cv2.INTER_AREA); gh, gw = g.shape
        gap = max(4, gh)
        t = np.full((H, gap + gw), 255, np.uint8); top = (H - gh) // 2
        t[top:top + gh, gap:] = g
        tiles.append(t); spans.append((x + gap / 2, x + gap + gw + gap / 2)); x += gap + gw
    strip = np.hstack(tiles + [np.full((H, max(4, rg[-1][3].shape[0])), 255, np.uint8)])
    return ppocr.glyphs(strip, spans)


CIRC_OF = {}
for _i, _c in enumerate('123456789'): CIRC_OF[_c] = chr(0x2460 + _i)
for _i, _c in enumerate('abcdefghijklmnopqrstuvwxyz'): CIRC_OF[_c] = chr(0x24D0 + _i); CIRC_OF[_c.upper()] = chr(0x24B6 + _i)
for _i, _c in enumerate('ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ'): CIRC_OF[_c] = chr(0x3260 + _i)
for _i, _c in enumerate('가나다라마바사아자차카타파하'): CIRC_OF[_c] = chr(0x326E + _i)
for _c in '①②③④⑤⑥⑦⑧⑨': CIRC_OF[_c] = _c


def ring_char(alts, inner_h, ring_h, ref=False):
    """what the inside was read as -> the circled character (None: unreadable).  Small x-height letters
    (c o s u v w x z) take their case from their size in the ring; a reading as 6 / 0 with a letter close
    behind is that letter (ⓑ read as 6).  ref: a reference mark in Korean text (not a choice number), where
    a Hangul consonant read as a digit or letter is that consonant (ㄱ as 7, ㄴ as L, ㄷ as C, ㄹ as 2)"""
    if not alts: return None
    c, p = alts[0]
    if ref:
        j = next((a for a, q in alts if 'ㄱ' <= a <= 'ㅎ' and q > 0.03), None) or \
            {'7': 'ㄱ', 'L': 'ㄴ', 'C': 'ㄷ', 'E': 'ㄷ', '2': 'ㄹ', 'z': 'ㄹ', 'Z': 'ㄹ', 'ㅁ': 'ㅁ', 'D': 'ㅁ', 'H': 'ㅂ', 'A': 'ㅅ'}.get(c)
        if j: return CIRC_OF.get(j)
    if c in '60' and len(alts) > 1 and alts[1][0].isascii() and alts[1][0].isalpha() and alts[1][1] > 0.1: c, p = alts[1]
    if c in 'lI|!': c = '1'                                              # a lone 1 reads as l (ⓛ is not used)
    if c.isascii() and c.isalpha() and c.lower() in 'cosuvwxz': c = c.lower() if inner_h < 0.55 * ring_h else c.upper()
    if p < 0.3: return None
    return CIRC_OF.get(c)


def place_rings(ch, rg, rr):
    """the circled characters read from their insides replace whatever the line reading made of them
    (ⓐ -> @ / ③ / ②, ⓒ -> ©, ⓑ -> b, ㉠ -> ㄱ, or nothing at all).  In a Korean line a ring after other
    text (not where a choice number stands: line start, after a wide gap) is a reference mark ㉠ ㉡ .."""
    han = sum('가' <= q[1] <= '힣' for q in ch) > sum(q[1].isascii() and q[1].isalpha() for q in ch)
    vis = [q for q in ch if q[1].strip()]
    gaps = np.diff([q[0] for q in vis]); mg = float(np.median(gaps)) if len(gaps) else 30.0
    for (x0, x1, hh, g, hough), alts in zip(rg, rr):
        if hough and not han: continue                  # free-standing circles in Latin text: o e a d .. too
        before = [q for q in vis if q[0] < x0]
        ref = han and bool(before) and (x0 - before[-1][0] < 2.5 * mg or bool(CIRCLED_RE.match(before[-1][1]))) \
            and not (alts and alts[0][0] in '12345' and alts[0][1] > 0.8)
        c = ring_char(alts, g.shape[0], hh, ref)
        if not c: continue
        w = x1 - x0; lo, hi = x0 + 0.15 * w, x1 - 0.15 * w           # what was read there (not the next letter)
        ch = [q for q in ch if not (lo <= q[0] <= hi and q[1].strip())] + [((x0 + x1) / 2, c, 0.9)]
    return sorted(ch, key=lambda q: q[0])


def char_x(text, ch):
    """x (band px) of every character of text, from the recogniser's characters ch it was made from (None:
    added later, e.g. spaces and restored punctuation)"""
    import difflib
    vis = [q for q in ch if q[1].strip()]
    a = ''.join(q[1] for q in vis)
    idx = [i for i, c in enumerate(text) if not c.isspace()]
    b_ = ''.join(text[i] for i in idx)
    xs = [None] * len(text)
    if len(a) != len(vis): return xs
    for blk in difflib.SequenceMatcher(None, a, b_, autojunk=False).get_matching_blocks():
        for k in range(blk.size): xs[idx[blk.b + k]] = vis[blk.a + k][0]
    return xs


def _fill_marks(text, m):
    """characters without a position (spaces, added punctuation) take the style shared by both neighbours"""
    m = list(m)
    for i, c in enumerate(text):
        if m[i]: continue
        l = next((m[j] for j in range(i - 1, -1, -1) if m[j] or not text[j].isspace()), '')
        r = next((m[j] for j in range(i + 1, len(text)) if not text[j].isspace()), '')
        if l and l == r: m[i] = l
    return m if any(m) else ''


def restyle(src, marks, dst):
    """marks of src carried over to dst (src edited: junk cut, numbers fixed, spaces changed)"""
    if not marks or not any(marks): return ''
    import difflib
    ia = [i for i, c in enumerate(src) if not c.isspace()]; ib = [i for i, c in enumerate(dst) if not c.isspace()]
    out = [''] * len(dst)
    sm = difflib.SequenceMatcher(None, ''.join(src[i] for i in ia), ''.join(dst[i] for i in ib), autojunk=False)
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        if tag == 'equal' or (tag == 'replace' and a1 - a0 == b1 - b0):
            for k in range(b1 - b0): out[ib[b0 + k]] = marks[ia[a0 + k]]
    return _fill_marks(dst, out)


def markup(text, marks):
    """__underlined__ / ##boxed## / **bold** runs of text from its per-character marks; a run never starts or ends on a
    space, and a space inside one has the style both its neighbours share"""
    if not marks or not any(marks): return text
    m = list(marks)
    for i in range(len(text)):
        if text[i].isspace():
            l = next((m[j] for j in range(i - 1, -1, -1) if not text[j].isspace()), '')
            r = next((m[j] for j in range(i + 1, len(text)) if not text[j].isspace()), '')
            m[i] = ''.join(c for c in l if c in r)
    out, st = [], []                                     # open marks, outermost first
    for i, c in enumerate(text + ' '):
        want = m[i] if i < len(text) else ''
        if set(want) != set(st):
            keep = 0                                       # close down to the deepest mark still wanted
            while keep < len(st) and st[keep] in want: keep += 1
            for k in reversed(st[keep:]): out.append(MK[k])
            st = st[:keep]
            for k in 'uxb':
                if k in want and k not in st: out.append(MK[k]); st.append(k)
        if i < len(text): out.append(c)
    return ''.join(out)


MK = {'u': '__', 'x': '##', 'b': '**'}
CIRCLED_RE = re.compile(r'[①-⑳㉠-㉭㉮-㉻ⓐ-ⓩⒶ-Ⓩ]')          # mark -> markup (build.py _inline), outermost first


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
PUNCT_LO = float(os.environ.get('OCR_PUNCT_LO', 0.3))     # a dot's bottom at most this far above the line's bottom (x height)
PUNCT_DARK = float(os.environ.get('OCR_PUNCT_DARK', 55))   # .. and at most this much lighter than the letters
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
        if y + chh - 1 < base - PUNCT_LO * xh or y < top + 0.5 * xh or y + chh - 1 > base + 0.3 * xh: continue
        if mn[i] > dark + PUNCT_DARK: continue                                   # lighter than print: pencil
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


def junk_line(t, conf):
    """a row that reads as no words at all: a few symbols / digits without a letter (handwritten scores,
    ticks, arrows), or two or three letters read with low confidence ('Xn', 'WT')"""
    core = re.sub(r'\s', '', t)
    if re.search(r'[가-힣]', core) or re.match(r'^(\d{1,2}\.|[①-⑳㉠-㉭ⓐ-ⓩ]|\[\d|\(\d|[(\[]?[A-Za-z가-힣]\))', core): return False
    letters = sum(c.isalpha() for c in core)
    if letters == 0: return len(core) <= 4
    return len(core) <= 3 and conf < 80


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
            tb = re.match(r'^\{(?=[^}]*\bcell=1)[^}]*\btab=([\d./]+)', l)   # {tab=..,cell=1} (ek layout: a ruled table's row):
            if tb:                                              # each cell read on its own, joined with ' ¦ '
                xs = [float(v) for v in tb.group(1).split('/') if v]
                cells = list(zip([blk[1]] + [x - 2 for x in xs], [x - 18 for x in xs] + [blk[2]]))
                where[i] = []
                for a_, c_ in cells:
                    if c_ - a_ > 8: where[i].append(len(reqs)); reqs.append((int(a_), int(c_), int(m.group(2))))
                continue
            where[i] = len(reqs); reqs.append((blk[1], blk[2], int(m.group(2))))
    CONF.clear(); MARKS.clear(); WEIGHTS.clear(); LMCH.clear(); texts = ocr_strips(n, reqs)
    if len(LMCH) == len(texts): texts = keep_own_words(texts, LMCH)
    med = {}
    for sc in 'kl':                                         # the page's usual stroke width per script
        ws = [w for L_ in WEIGHTS for *_, w, s_ in L_ if s_ == sc]
        if len(ws) >= 20: med[sc] = float(np.median(ws))
    out, blk, state, touched, filled = [], None, {'c': 0}, set(), 0
    for i, l in enumerate(L):
        if l.startswith('#'):
            parts = l[1:].split(); blk = (parts[0], *map(int, parts[1:5])); state = {'c': 0}
            out.append(l); continue
        m = PH_RE.search(l)
        if not m or blk is None: out.append(l); continue
        if isinstance(where[i], list):                          # cells: their texts joined, the lowest confidence
            ks = where[i]; cs = [re.sub(r'[\s|ㅣ]+$', '', texts[k]).strip() for k in ks]
            while cs and not cs[-1]: cs.pop()                    # empty cells at the end: no separator left dangling
            t = ' ¦ '.join(cs) if any(cs) else ''; conf = max(((len(c), CONF[k]) for k, c in zip(ks, cs) if c), default=(0, -1))[1]   # the longest cell's
            txt = re.sub(r'\s*¦\s*', ' ¦ ', fix_line(t, state)) if t else ''
            if not txt.strip(): txt = '«OCR 실패 — 직접 입력»'
            elif conf < LOWCONF: txt = f'«OCR? {txt}»'
            out.append(l[:m.start()] + txt + l[m.end():]); touched.add(blk[0]); filled += 1; continue
        t = re.sub(r'[\s|ㅣ]+$', '', texts[where[i]]).strip(); conf = CONF[where[i]]
        tail = l[m.end():]
        if tail.rstrip().endswith('»[?점]'):                    # the right-aligned [N점] is a separate label
            pm = re.search(r'[\[(]\s*(\d)\s*(?:점|정|접)\s*[\])]?\s*$|(\d)\s*점\s*[\]1l]?\s*$', t)
            if pm: tail = tail.replace('»[?점]', f'»[{pm.group(1) or pm.group(2)}점]')
            t = POINTS_TAIL.sub('', t)
        if conf < 0:                                            # nothing printed in the row: skipped (draws nothing)
            out.append('@'); touched.add(blk[0]); filled += 1; continue
        txt = fix_line(t, state) if t.strip() else ''
        if txt.strip() and junk_line(txt, conf):             # pencil marks only ('<27', '>', 'X'): skipped
            out.append('@'); touched.add(blk[0]); filled += 1; continue
        if not txt.strip(): txt = '«OCR 실패 — 직접 입력»'
        else:
            mk = MARKS[where[i]] if where[i] < len(MARKS) else ''
            if where[i] < len(WEIGHTS): mk = bold_marks(texts[where[i]], WEIGHTS[where[i]], med, mk)
            if mk: txt = markup(txt, restyle(texts[where[i]], mk, txt))
            if conf < LOWCONF or HANJA_GAP.search(txt): txt = f'«OCR? {txt}»'          # unreliable line: QA fails until retyped
        if txt.endswith('»') and tail.startswith('»'): tail = ' ' + tail       # never '»»': a draft mark, then the points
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
