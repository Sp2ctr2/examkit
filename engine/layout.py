"""Automatic page analysis -> draft p{n}.py + c/p{n}.txt.

usage (via ek):  ek layout <dir> [pages..] [--force]
Detects on scan/w{n}.png:
  * column divider (x, top y)              -> frame(divx=, divider_top=)
  * page-1 title box (read with the OCR model) -> header(title, subject, date) + config.json "meta"
  * ruled boxes from their side rules: closed, open at the column top/bottom (continued from / on the
    previous / next column: top=False / bot=False), 〈보기〉 boxes (title gap in the top rule)
                                           -> rect(...) / bogi(...); ruled tables -> grid(...)
  * pictures (figures.py)                  -> img(...): excluded from the text rows, rows beside a picture
                                              are justified to their own right edge ({r=..})
  * answer blanks (a long rule inside a text line, "When ____(A)____") -> blank(...) + label(...), the rule
    and its label are masked so the line keeps only its text
  * text rows, split into blocks: boxes, pictures, big vertical gaps, a question's stem (ends with the
    right-aligned [N점]), a run of choices, an instruction line ("[2-3] 다음 글을 …", own block)
  * per row: short line -> {n},  right-aligned '[N점]' -> '»[?점]'
Every block's rows are exactly the rows `ek build` re-detects in it (same rowdet call, same masks, block
option split=1 when lines touch), so drafted lines and built rows always agree.
The text file gets one placeholder line per row ("«row i y=Y»"), filled by `ek ocr`.
Existing files are not overwritten unless --force.
"""
import cv2, numpy as np, os, sys, json, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rowdet
from rowdet import rows
import geom as G

E = os.environ['EXAM']
FRAME = tuple(int(v) for v in G.CONTENT)
THR, MINH = 6, 11                          # build.place() defaults (thr=, minh= block options)


def load(n):
    o = __import__('memo').imread(E + f'/scan/w{n}.png')        # shared (browser): not modified below
    b = (o < 120).astype(np.uint8)
    bl = (o < 185).astype(np.uint8)          # ruled lines are often faint grey
    v = __import__('morph').open_line(bl, 80, 0)
    h = __import__('morph').open_line(bl, 90, 1)
    return o, b, v, h


# ------------------------------------------------------------------ ruled lines
def hsegs(h, x0=0, x1=None, maxgap=380, strict=False):
    """horizontal rules (clipped to x0..x1), collinear pieces joined across gaps < maxgap -> [dict(y, x0, x1, gaps)]"""
    x1 = h.shape[1] if x1 is None else x1
    hh = np.zeros_like(h); hh[:, max(0, x0):x1] = h[:, max(0, x0):x1]
    nc, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(hh, np.ones((3, 9), np.uint8)))
    segs = sorted((int(st[i][1] + st[i][3] // 2), int(st[i][0]), int(st[i][0] + st[i][2]), int(st[i][3])) for i in range(1, nc) if st[i][2] > 90)
    lines = []

    def doubled(L, right):
        """another rule runs alongside L's end, 6..20 px above or below (a blank over a curled box rule)"""
        ye, xe = (L['yr'], L['x1']) if right else (L['yl'], L['x0'])
        for y2, a2, c2, _ in segs:
            if 6 <= abs(y2 - ye) <= 20 and min(c2, xe + (0 if right else 150)) - max(a2, xe - (150 if right else 0)) >= 60: return True
        return False
    for y, a, c, th in sorted(segs, key=lambda q: q[1]):            # left to right: a piece continues a line
        best = None                                                 # whose near end is at its height
        for L in lines:
            if a > L['x1']:
                g, dy = a - L['x1'], abs(L['yr'] - y)
            elif c < L['x0']:
                g, dy = L['x0'] - c, abs(L['yl'] - y)
            else:
                g, dy = 0, abs(L['y'] - y)
                if dy > 6: continue
            long_ = c - a >= 150 and L['x1'] - L['x0'] >= 150           # two long halves of one rule (a title gap between)
            if g >= maxgap or dy > (9 if g < 60 else 10 if long_ else 6): continue
            if strict and g >= 60 and doubled(L, a > L['x1']): continue           # two rules side by side there: which goes on is unclear
            if best is None or (dy, g) < best[0]: best = ((dy, g), L)
        if best is None:
            lines.append(dict(y=y, x0=a, x1=c, gaps=[], th=th, yl=y, yr=y, n=c - a)); continue
        L = best[1]
        if a > L['x1']: L['gaps'].append((L['x1'], a)); L['yr'] = y
        if c < L['x0']: L['gaps'].append((c, L['x0'])); L['yl'] = y
        L['y'] = int(round((L['y'] * L['n'] + y * (c - a)) / (L['n'] + c - a))); L['n'] += c - a
        L['x0'] = min(L['x0'], a); L['x1'] = max(L['x1'], c); L['th'] = max(L['th'], th)
    for L in lines: L['gaps'] = sorted(L['gaps'])
    return sorted(lines, key=lambda L: L['y'])


def vsegs(v, excl=(), minlen=50):
    """vertical rules (not the frame / dividers in excl) -> [dict(x, y0, y1)], pieces joined across gaps < 40"""
    vv = v.copy()
    for X in excl: vv[:, max(0, int(X) - 7):int(X) + 8] = 0
    nc, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(vv, np.ones((9, 3), np.uint8)))
    segs = sorted((int(st[i][0] + st[i][2] // 2), int(st[i][1]), int(st[i][1] + st[i][3])) for i in range(1, nc)
                  if st[i][3] >= minlen and st[i][2] < 40)
    out = []
    for x, a, c in sorted(segs, key=lambda s: (s[0], s[1])):
        for S in out:
            gap = max(a - S['y1'], S['y0'] - c)
            if abs(S['x'] - x) <= 12 and gap < 60:          # curled sides drift a little
                S['y0'] = min(S['y0'], a); S['y1'] = max(S['y1'], c); break
        else: out.append(dict(x=x, y0=a, y1=c))
    return [S for S in out if S['y1'] - S['y0'] >= 60]


def divider(v):
    """divider x list (printed vertical rules near the profile's default dividers) and top y"""
    xs, tops = [], []
    for d in G.DIVX_DEFAULT:
        a, c = max(0, int(d) - 90), min(v.shape[1], int(d) + 91)
        cs = v[:, a:c].sum(0)
        if cs.max() > 300:
            x = int(np.argmax(cs)) + a
            xs.append(x); tops.append(div_top(v, x))
        else:
            xs.append(int(d)); tops.append(FRAME[1])
    return xs, (min(tops) if tops else FRAME[1])


def div_top(v, x):
    """top of the divider at x: follow it up from the bottom across breaks < 130 px (handwriting crossing it,
    a faint stretch); a divider that reaches the frame top -> FRAME[1]"""
    col = v[:, max(0, x - 7):x + 8].max(1) > 0
    ys = np.where(col)[0]; ys = ys[(ys > FRAME[1] - 10) & (ys < FRAME[3] + 8)]
    if not len(ys): return FRAME[1]
    runs = np.split(ys, np.where(np.diff(ys) > 130)[0] + 1)
    longest = max(runs, key=len)
    top = int(longest.min())
    return FRAME[1] if top < FRAME[1] + 60 else top


def header_box(H):
    """page 1: the title box spanning the page under the frame top -> (top y, bottom y, rules) or None"""
    W = FRAME[2] - FRAME[0]
    full = [L for L in H if L['x1'] - L['x0'] >= 0.8 * W and FRAME[1] + 15 < L['y'] < 700]
    if len(full) < 2: return None
    return full[0]['y'], full[-1]['y'], full, H


# ------------------------------------------------------------------ boxes
def col_rects(H, V, x0, x1, ytop, ybot, o=None):
    """boxes in column [x0, x1] from pairs of side rules of the same height; top / bottom rule found ->
    closed edge (a title gap in the top rule -> 〈보기〉), none at the column top / bottom -> open edge"""
    W = x1 - x0
    Vc = [S for S in V if x0 - 15 <= S['x'] <= x1 + 15 and S['y1'] > ytop - 20 and S['y0'] < FRAME[3]]
    H = [T for T in H if FRAME[1] - 5 <= T['y'] <= FRAME[3] + 5]
    # a side joined across a small break may run on into the next box: cut it at box corners (a wide rule
    # ending at the side)
    def underlined(T):
        """text sits right on the rule (an underline under a line of text, not a box's corner rule)"""
        if o is None: return False
        return (o[int(T['y']) - 8:int(T['y']) - 2, int(T['x0']) + 20:int(T['x1']) - 20] < 130).any(0).mean() > 0.3
    cut = []
    for S in Vc:
        xs = [S2['x'] for S2 in Vc]
        ys = sorted(T['y'] for T in H if T['x1'] - T['x0'] >= 0.45 * W and S['y0'] + 30 < T['y'] < S['y1'] - 30
                    and (abs(T['x0'] - S['x']) < 22 or abs(T['x1'] - S['x']) < 22)
                    and any(abs(T['x0'] - x) < 22 for x in xs) and any(abs(T['x1'] - x) < 22 for x in xs)
                    and not underlined(T))
        a_ = S['y0']
        for y in ys + [S['y1']]:
            if y - a_ >= 60: cut.append(dict(x=S['x'], y0=a_, y1=y))
            a_ = y
    Vc = [S for S in cut if S['y1'] > ytop + 30]
    H = [T for T in H if ytop <= FRAME[1] + 20 or T['y'] > ytop + 2]          # not the title box's bottom rule

    def title_in(gp, y):
        """a title is set in the gap of the rule (〈 보 기 〉), centred on the rule's line and in the box's
        middle: ink above and below the line over part of the gap"""
        if o is None: return True
        c = (gp[0] + gp[1]) / 2
        if not x0 + 0.25 * W < c < x1 - 0.25 * W: return False
        m = (o[int(y) - 16:int(y) + 16, int(gp[0]) + 4:int(gp[1]) - 4] < 140).any(0)
        faint = (o[int(y) - 2:int(y) + 3, int(gp[0]) + 4:int(gp[1]) - 4] < 205).any(0).mean()   # a pale stretch of the rule
        return 0.15 < m.mean() < 0.95 and faint < 0.6
    def edge(y, xa, xc):
        cand = []
        for T in H:
            if abs(T['y'] - y) > 16: continue
            cov = (min(T['x1'], xc) - max(T['x0'], xa) - sum(max(0, min(g1, xc) - max(g0, xa)) for g0, g1 in T['gaps'])) / max(1, xc - xa)
            if cov > 0.45: cand.append((abs(T['y'] - y), T, cov))
        return min(cand, key=lambda c: c[0]) if cand else None
    pairs = []
    for L in Vc:
        for R in Vc:
            w = R['x'] - L['x']
            if w < 0.45 * W: continue
            ya, yb = min(L['y0'], R['y0']), max(L['y1'], R['y1'])
            ov = min(L['y1'], R['y1']) - max(L['y0'], R['y0'])
            if ov < 55: continue
            te, be = edge(ya, L['x'], R['x']), edge(yb, L['x'], R['x'])
            if te is None:                                           # sides starting apart / above their rule
                c_ = [T for T in H if ya - 16 <= T['y'] <= max(L['y0'], R['y0'], ya + 30) + 16 and edge(T['y'], L['x'], R['x']) and edge(T['y'], L['x'], R['x'])[2] > 0.6]
                if c_: te = edge(c_[0]['y'], L['x'], R['x']); ya = te[1]['y']
            if be is None:
                c_ = [T for T in H if min(L['y1'], R['y1'], yb - 30) - 16 <= T['y'] <= yb + 16 and edge(T['y'], L['x'], R['x']) and edge(T['y'], L['x'], R['x'])[2] > 0.6]
                if c_: be = edge(c_[-1]['y'], L['x'], R['x']); yb = be[1]['y']
            if ov < (0.35 if te and be else 0.6) * (yb - ya): continue
            if abs(L['y0'] - R['y0']) > 30 and te is None: continue     # a side cut short (faint, curled): the rule decides
            if abs(L['y1'] - R['y1']) > 30 and be is None: continue
            pairs.append((w, L, R, ya, yb, te, be))
    pairs.sort(key=lambda p: -p[0] * (p[4] - p[3]))
    used, out = set(), []
    for w, L, R, ya, yb, te, be in pairs:
        if id(L) in used or id(R) in used: continue
        xa, xc = L['x'], R['x']
        top_open = te is None and ya < ytop + 40
        bot_open = be is None and yb > FRAME[3] - 40
        B = dict(x0=int(xa), x1=int(xc), y0=int(te[1]['y'] if te else (FRAME[1] if top_open else ya)),
                 y1=int(be[1]['y'] if be else (FRAME[3] if bot_open else yb)), top=not top_open, bot=not bot_open,
                 bogi=False, tx=None, gap=None)
        if te:
            g = [gp for gp in te[1]['gaps'] if 80 < gp[1] - gp[0] < 380 and xa + 20 < gp[0] and gp[1] < xc - 20 and title_in(gp, te[1]['y'])]
            if g: B.update(bogi=True, tx=int(sum(g[0]) / 2), gap=int(g[0][1] - g[0][0] + 10))
        if B['y1'] - B['y0'] < 60: continue
        used.add(id(L)); used.add(id(R)); out.append(B)
    # boxes whose sides are faint or broken: a top and a bottom rule of the same extent and some side
    # evidence; a top rule with a title gap (〈보기〉) needs no sides
    def side_ev(x, ya, yb):
        cov = np.zeros(max(1, int(yb - ya)), bool)
        for S in Vc:
            if abs(S['x'] - x) <= 15:
                cov[max(0, int(S['y0'] - ya)):max(0, int(S['y1'] - ya))] = True
        return float(cov.mean())
    Hb = [T for T in H if T['x1'] - T['x0'] >= 0.35 * W and ytop + 12 < T['y'] < FRAME[3] - 12]
    Hc = [T for T in Hb if T['x1'] - T['x0'] >= 0.45 * W]
    for T in Hc:
        tg = [gp for gp in T['gaps'] if 80 < gp[1] - gp[0] < 380 and T['x0'] + 20 < gp[0] and gp[1] < T['x1'] - 20
              and title_in(gp, T['y'])]
        short = None
        for Bt in Hb + [None]:                          # the next wide rule below only: a box holds no other
            if Bt is None or Bt['y'] - T['y'] > 1600 or (Bt['y'] - T['y'] > 12 and (Bt['x1'] - Bt['x0'] < 0.45 * W and not tg)):
                if Bt is not None and Bt['y'] - T['y'] <= 1600: continue
                if tg and short is not None:            # 〈보기〉 whose bottom rule is faint: the partial rule
                    out.append(dict(x0=int(T['x0']), x1=int(T['x1']), y0=int(T['y']), y1=int(short['y']), top=True, bot=True,
                                    bogi=True, tx=int(sum(tg[0]) / 2), gap=int(tg[0][1] - tg[0][0] + 10)))
                break
            if Bt['y'] - T['y'] <= 12: continue
            if Bt['y'] - T['y'] < 55: break
            ov = min(T['x1'], Bt['x1']) - max(T['x0'], Bt['x0'])
            if ov < 0.7 * (T['x1'] - T['x0']):
                if ov > 0.6 * (Bt['x1'] - Bt['x0']):           # a shorter rule inside (an answer blank)
                    if short is None and tg: short = Bt
                    continue
                break
            xa, xc = (T['x0'], T['x1']) if tg else (min(T['x0'], Bt['x0']), max(T['x1'], Bt['x1']))
            if not tg and (abs(T['x0'] - Bt['x0']) > 60 or abs(T['x1'] - Bt['x1']) > 60): break
            if any(min(xc, o_['x1']) - max(xa, o_['x0']) > 0 and min(Bt['y'], o_['y1']) - max(T['y'], o_['y0']) > 15 for o_ in out): break
            if not tg and max(side_ev(xa, T['y'], Bt['y']), side_ev(xc, T['y'], Bt['y'])) < 0.4: break
            B = dict(x0=int(xa), x1=int(xc), y0=int(T['y']), y1=int(Bt['y']), top=True, bot=True, bogi=bool(tg),
                     tx=int(sum(tg[0]) / 2) if tg else None, gap=int(tg[0][1] - tg[0][0] + 10) if tg else None)
            out.append(B); break
    # boxes inside a bigger one (tables, nested frames) are not boxes of their own
    keep = []
    for b_ in sorted(out, key=lambda q: -(q['x1'] - q['x0']) * (q['y1'] - q['y0'])):
        if any(k['x0'] - 8 <= b_['x0'] and b_['x1'] <= k['x1'] + 8 and k['y0'] - 8 <= b_['y0'] and b_['y1'] <= k['y1'] + 8 for k in keep): continue
        keep.append(b_)
    for b_ in keep:                     # a title set on the top rule where the rule is too faint to show a gap
        if b_['top'] and not b_['bogi'] and o is not None and not (ytop > FRAME[1] + 20 and b_['y0'] < ytop + 60):   # (the notice box under the title box)
            t_ = next((t for t in (title_on_rule(o, b_['y0'] + d, b_['x0'], b_['x1']) for d in (0, 3, 6)) if t), None)
            if t_: b_.update(bogi=True, tx=t_[0], gap=t_[1])
    return sorted(keep, key=lambda q: q['y0'])


def title_on_rule(o, y, xa, xc):
    """glyphs centred on a box's top rule in its middle (〈 보 기 〉) -> (centre x, gap width) or None"""
    W = xc - xa; a0 = int(xa + 0.25 * W); c0 = int(xc - 0.25 * W)
    band = o[max(0, int(y) - 16):int(y) + 17, a0:c0] < 140
    if not band.size: return None
    above = band[:12].any(0); below = band[-12:].any(0); mid = band.any(0)
    if mid.mean() > 0.8: return None                                   # the rule itself runs through
    sg = segs_1d(above & below, 30, 3)                                 # glyphs across the rule, not text under it
    if not sg: return None
    lo, hi = sg[0][0], sg[-1][1]
    if not 40 <= hi - lo <= 300 or len(sg) > 6: return None
    cx = a0 + (lo + hi) / 2
    if abs(cx - (xa + xc) / 2) > 0.2 * W: return None
    return int(cx), int(hi - lo + 60)


# ------------------------------------------------------------------ row helpers
def segs_1d(arr, mingap=12, minlen=1):
    idx = np.where(arr)[0]
    if not len(idx): return []
    out = []; s = p = idx[0]
    for i in idx[1:]:
        if i - p > mingap: out.append((s, p)); s = i
        p = i
    out.append((s, p))
    return [(a, c) for a, c in out if c - a >= minlen]


def bracketed(o, r, xa, xb):
    """the ink xa..xb of a row is set in brackets ([3점], (2점)): tall strokes at both ends"""
    c = o[int(r['top']):int(r['bot']) + 1, xa:xb] < 150
    if c.shape[1] < 12: return False
    return c[:, :6].any(1).mean() >= 0.6 and c[:, -6:].any(1).mean() >= 0.6


def row_kind(o, r, colr, pts_x=None):
    """'n' if line ends well before the column edge; 'pt' if a separated short segment sits at the right"""
    band = (o[int(r['top']):int(r['bot']) + 1, int(r['l']) - 2:colr + 6] < 115).sum(0) > 0
    sg = segs_1d(band, 22, 2)
    if len(sg) >= 2:
        last = sg[-1]; prev = sg[-2]
        w = last[1] - last[0]; gap = last[0] - prev[1]
        xa, xb = int(r['l']) - 2 + last[0], int(r['l']) - 2 + last[1] + 1
        if 50 < w < 110 and gap > 18 and xb > colr - 40 and bracketed(o, r, xa, xb):
            return 'pt', int(r['l']) - 2 + prev[1]
    if r['r'] < colr - 45: return 'n', None
    return 'j', None


def first_glyph(o, r):
    """ink bbox (x0, y0, x1, y1) of the first glyph of a row (components within 4 px joined), or None"""
    a, b = int(r['top']), int(r['bot']) + 1; l = int(r['l'])
    crop = (o[a:b, l:l + 60] < 140).astype(np.uint8)
    if not crop.any(): return None
    cols = crop.sum(0) > 0
    sg = segs_1d(cols, 4, 0)
    if not sg: return None
    c0, c1 = sg[0]
    rs = np.where(crop[:, c0:c1 + 1].sum(1) > 0)[0]
    return l + c0, a + rs[0], l + c1 + 1, a + rs[-1] + 1, crop[rs[0]:rs[-1] + 1, c0:c1 + 1]


def circled_start(o, r):
    """the row begins with a circled numeral (①..⑤): a round outline with a hole and a number inside
    (not ㅇ / o), as ocr.circled_at_start judges a line band"""
    a_, b_ = max(0, int(r['top']) - 6), int(r['bot']) + 7
    band = cv2.morphologyEx((o[a_:b_, max(0, int(r["l"]) - 2):int(r["l"]) + 2 * (b_ - a_)] < 185).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))   # thin grey rings: lenient
    cols = np.where(band.any(0))[0]
    if not len(cols): return False
    h = band.shape[0]; x0 = cols[0]
    sub = np.ascontiguousarray(band[:, x0:x0 + int(h * 1.1)])
    cs, hier = cv2.findContours(sub, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None: return False
    for k, c in enumerate(cs):
        if hier[0][k][3] != -1: continue
        x, y, w, hh = cv2.boundingRect(c)
        if x > 3 or not (0.45 * h <= hh <= 0.95 * h) or not (0.8 <= w / max(1, hh) <= 1.25): continue
        area = cv2.contourArea(c); per = cv2.arcLength(c, True)
        circ = 4 * np.pi * area / max(1, per * per)
        core = sub[y + int(0.28 * hh):y + int(0.72 * hh), x + int(0.28 * w):x + int(0.72 * w)]
        if circ > 0.72 and hier[0][k][2] != -1 and core.size and core.mean() > 0.12: return True
    return False


def block_tabs(o, B):
    """per row of a block: the x of the later choice cells (choices side by side).  A cell whose number is
    struck through (pencil) still starts where the same cell starts in the block's other rows"""
    out = [[] for _ in B['rows']]
    if B['box'] is not None: return out
    segs, found = [], []
    for r, t in zip(B['rows'], B['tags']):
        a, b = int(r['top']), int(r['bot']) + 1
        cols = (o[a:b, int(r['l']):int(r['r']) + 1] < 140).any(0)
        ss = [int(r['l']) + int(s0) for s0, _ in segs_1d(cols, 40, 0)[1:]]
        segs.append(ss); found.append([x for x in ss if circled_start(o, dict(r, l=x))])
    rows_with = [k for k, f in enumerate(found) if f]
    good = [k for k in rows_with if len(found[k]) >= 2 or B['tags'][k].get('circ')]
    if not good and len(rows_with) < 2: return out
    known = sorted(x for k in rows_with for x in found[k])
    for k, ss in enumerate(segs):
        if B['tags'][k].get('kind') == 'pt': continue
        tb = [x for x in ss if any(abs(x - y) <= 25 for y in known)]
        if len(found[k]) >= 2:                          # evenly spaced cells: a struck-through number in between
            st_ = float(np.median(np.diff(found[k])))
            x0_ = int(B['rows'][k]['l'])
            tb = sorted(set(tb) | {x for x in ss if st_ > 60 and abs((x - x0_) / st_ - round((x - x0_) / st_)) * st_ <= 25})
        if tb: out[k] = tb
    return out


def choice_tabs(o, r):
    """a row of several choices side by side ('① culture shock   ② generation gap') -> the x where each
    choice after the first starts (a circled numeral after a wide blank), else []"""
    a, b = int(r['top']), int(r['bot']) + 1
    cols = (o[a:b, int(r['l']):int(r['r']) + 1] < 140).any(0)
    out = []
    for s0, _ in segs_1d(cols, 40, 0)[1:]:
        x = int(r['l']) + int(s0)
        if circled_start(o, dict(r, l=x)): out.append(x)
    return out


def bracket_start(o, r):
    """the row begins with '[': a tall thin glyph, a vertical stroke on its left, bars at top and bottom"""
    g = first_glyph(o, r)
    if g is None: return False
    x0, y0, x1, y1, m = g
    w, h = x1 - x0, y1 - y0; rh = r['bot'] - r['top']
    if h < 0.7 * rh or w > 0.45 * h or w < 4: return False
    lc = m[:, :max(2, w // 3)].any(1).mean(); top = m[:max(2, h // 8)].any(0).mean(); bot = m[-max(2, h // 8):].any(0).mean()
    mid = m[h // 3:2 * h // 3, w // 2 + 1:].any() if w > 3 else False
    return lc > 0.85 and top > 0.6 and bot > 0.6 and not mid


def latin_share(o, rs):
    """share of rows that look Latin: ink concentrated in an x-height band (Hangul fills the line height)"""
    if not rs: return 0.0
    k = 0
    for r in rs:
        a, b = int(r['top']), int(r['bot']) + 1
        p = (o[a:b, int(r['l']):int(r['r']) + 1] < 120).sum(1).astype(float)
        if p.sum() <= 0 or len(p) < 8: continue
        pk = int(np.argmax(np.convolve(p, np.ones(3) / 3, 'same')))
        mid = p[max(0, int(len(p) * 0.35)):int(len(p) * 0.85)].sum() / p.sum()
        hi = p[:int(len(p) * 0.3)].sum() / p.sum()
        if mid > 0.62 and hi < 0.22: k += 1
    return k / len(rs)


def row_dark(o, I, r):
    """share of a row's ink that is printed black (< 60): pencil is lighter"""
    a, b = int(r['top']), int(r['bot']) + 1
    m = I[a:b, int(r['l']):int(r['r']) + 1] > 0
    px = o[a:b, int(r['l']):int(r['r']) + 1][m]
    return float((px < 60).mean()) if len(px) else 0.0, int(len(px))


# ------------------------------------------------------------------ answer blanks
def isolated_dot(o, x, y):
    """the ink at (x, y) is a full stop: a compact blob with clear paper around it (not a piece of a stroke)"""
    m = (o[y - 9:y + 9, x - 6:x + 14] < 150).astype(np.uint8)
    if not m.any(): return False
    nc, lab, st, cen = cv2.connectedComponentsWithStats(m)
    i = 1 + int(np.argmin([(cx - 6 - 3) ** 2 + (cy - 9) ** 2 for cx, cy in cen[1:]]))    # the blob found at (x, y)
    bx, by, bw, bh, a = st[i]
    return bw <= 10 and bh <= 10 and bx > 0 and by > 0 and bx + bw < m.shape[1] and by + bh < m.shape[0]


LABEL_OK = re.compile(r'[.,?!:;]|\(?[A-Ea-e가-하ㄱ-ㅎ①-⑩㉠-㉭ⓐ-ⓩ]\)\.?|\(?[A-E]\)|[\[(]\d{1,2}점[\])]\.?')   # punctuation, (A), (2점)


def trace_rule(o, x, y, xmax, step=4):
    """follow a thin rule to the right from (x, y), allowing it to drift a pixel or two per step -> its end
    (x, y); stops at a gap or at anything glyph-tall (a letter, a dot above)"""
    cy = int(y); x = int(x); H_, W_ = o.shape[:2]
    while x + step < min(xmax, W_) and 6 < cy < H_ - 6:
        win = o[cy - 4:cy + 5, x:x + step] < 130
        rr = np.where(win.any(1))[0]
        if not len(rr) or rr[-1] - rr[0] > 5: break              # nothing there (end) or taller than a rule (a glyph)
        if (o[cy - 14:cy - 5, x:x + step] < 130).any(): break     # ink just above: a letter or the full stop
        cy = cy - 4 + int(round(rr.mean())); x += step
    return x, cy


def find_blanks(o, H, cols, boxes, ytop, exclude, V=()):
    """long rules inside text lines that are not box/table edges or text underlines -> answer blanks:
    dict(x0, x1, y, label=(x0, y0, x1, y1) of the text set above the rule or None, dot=(x, y) or None)"""
    out = []
    for L in H:
        if L['y'] < ytop or L['y'] > FRAME[3] - 10: continue
        if any(abs(L['y'] - b['y0']) < 12 or abs(L['y'] - b['y1']) < 12 for b in boxes
               if min(L['x1'], b['x1']) - max(L['x0'], b['x0']) > 0.6 * (L['x1'] - L['x0'])
               and (L['x1'] - L['x0'] > 0.6 * (b['x1'] - b['x0']) or abs(L['y'] - (b['y0'] if abs(L['y'] - b['y0']) < 12 else b['y1'])) < 5)):
            continue                                                    # a box edge (not a shorter blank just inside it)
        if any(min(L['x1'], e[2]) - max(L['x0'], e[0]) > 0 and e[1] - 10 <= L['y'] <= e[3] + 10 for e in exclude): continue   # in a picture / table
        for (a, c) in cols:
            if L['x0'] >= a - 20 and L['x1'] <= c + 20: break
        else: continue
        if L['th'] > 9: continue                                        # a thick bar, not a printed blank
        pieces = [(L['x0'], L['x1'])]
        y = L['y']
        whole = (o[y - 30:y - 4, L['x0'] + 3:L['x1'] - 3] < 130).any(0).mean() if L['x1'] - L['x0'] > 10 else 1
        if whole > 0.55 and L['gaps']:                  # a blank joined to the underline next to it: cut where text above starts
            cuts = [L['x0']] + [v for g in L['gaps'] if g[1] - g[0] >= 20 for v in g] + [L['x1']]
            ps = list(zip(cuts[::2], cuts[1::2]))
            cv = [(o[y - 30:y - 4, p0 + 3:p1 - 3] < 130).any(0).mean() if p1 - p0 > 10 else 1 for p0, p1 in ps]
            if any(v >= 0.8 for v in cv): pieces = [p_ for p_, v in zip(ps, cv) if v <= 0.35]
        for (x0, x1) in pieces:
            if not 70 <= x1 - x0 <= 0.97 * (c - a): continue
            y = L['y']
            above = (o[y - 30:y - 4, x0 + 3:x1 - 3] < 130)
            cov = above.any(0).mean()
            if cov > 0.55: continue                                      # underlined words
            if any((abs(S['x'] - x0) < 25 or abs(S['x'] - x1) < 25) and (abs(S['y1'] - y) < 25 or abs(S['y0'] - y) < 25) for S in V):
                continue                                                 # a box's rule meeting its side (box not found)
            lab = None
            if above.any():
                ys, xs = np.where(above)
                lab = (x0 + 3 + int(xs.min()), y - 30 + int(ys.min()), x0 + 3 + int(xs.max()) + 1, y - 30 + int(ys.max()) + 1)
                if (lab[2] - lab[0]) > 0.6 * (x1 - x0): continue
            yb = y                                      # the blank's own line
            bx = x1 - 6                                 # where what follows the rule is looked for
            if x1 == L['x1']:                           # a rule that drifts (photo curl) goes on past where it was cut: follow it
                xt, yt = trace_rule(o, x1, y, min(c + 20, x1 + 200))
                if xt > x1 + 8: x1, y, bx = xt, yt, xt + 1          # it went on: its traced end is exact
            # a full stop right after the rule (on the rule's line)
            # what follows the rule on its line: a full stop, or a short word / label ending the line
            dot = tail = None
            xe = min(c + 20, x1 + 260)
            band = o[y - 30:y + 2, bx:xe] < 130
            sg = segs_1d(band.any(0), 18, 0)
            if sg and sg[0][0] <= 36:
                s0, s1 = sg[0]
                ys = np.where(band[:, s0:s1 + 1].any(1))[0]
                if s1 - s0 < 10 and ys[0] >= 14:
                    if isolated_dot(o, bx + int(s0), y - 30 + int(ys.mean())): dot = (bx + int(s0), y - 30 + int(ys.mean()))
                elif s1 - s0 < 170 and (len(sg) == 1 or sg[1][0] - s1 > 40) and bx + s1 > xe - 300:
                    tail = (bx + int(s0), y - 30 + int(ys[0]), bx + int(s1) + 1, y - 30 + int(ys[-1]) + 1)
            if dot is None:                             # a full stop printed just above the rule's end
                rr = np.where((o[y - 8:y + 9, x1 - 60:x1 - 25] < 130).mean(1) > 0.5)[0]
                top = y - 8 + int(rr[0]) if len(rr) else y - 1
                e = o[top - 12:top - 1, x1 - 22:x1 + 8] < 130; f = o[top - 12:top - 2, x1 - 70:x1 - 24] < 130
                if 3 <= e.sum() <= 40 and not f.any():
                    ys_, xs_ = np.where(e)
                    if xs_.max() - xs_.min() < 10:
                        cx_, cy_ = x1 - 22 + int(xs_.min()), top - 12 + int(ys_.mean())
                        if isolated_dot(o, cx_, cy_): dot = (cx_, cy_); tail = None
            out.append(dict(x0=int(x0), x1=int(x1), y=int(yb), label=lab, dot=dot, tail=tail))
    return out


def read_lines(o, boxes_):
    """read short text crops with the OCR model (header, blank labels) -> [str] ('' when not read yet)"""
    try:
        import ppocr
        if not ppocr.available(): return [''] * len(boxes_)
    except Exception: return [''] * len(boxes_)
    bands = []
    for (x0, y0, x1, y1) in boxes_:
        bands.append(np.ascontiguousarray(o[max(0, y0 - 6):y1 + 6, max(0, x0 - 8):x1 + 8]))
    try:
        import ocr as _o
        return [t.replace('', '①') for t in _o.pp_lines(bands)]
    except Exception:
        out = []
        for b in bands:
            t, _, _ = ppocr.recognise(cv2.copyMakeBorder(b, 6, 6, 10, 10, cv2.BORDER_CONSTANT, value=255)); out.append(t)
        return out


# ------------------------------------------------------------------ header (page 1)
def read_header(o, hdr):
    """title box -> dict(title, subject, date) read with the OCR model (None while not read: browser rounds)"""
    y0, y1, full, H = hdr
    W = FRAME[2] - FRAME[0]
    seps = [L['y'] for L in H if y0 + 60 < L['y'] < y1 - 30 and L['x1'] - L['x0'] >= 0.3 * W]
    ysep = max(seps) if seps else None
    tr = rows(1, FRAME[0] + 40, FRAME[2] - 40, y0 + 6, (ysep or y1) - 6, split=True)
    tr = [r for r in tr if r['bot'] - r['top'] > 14]
    boxes_ = [(r['l'], int(r['top']), r['r'], int(r['bot'])) for r in tr[:2]]
    dr = []
    if ysep is not None:
        dr = [r for r in rows(1, FRAME[0] + 50, int(FRAME[0] + 0.36 * (FRAME[2] - FRAME[0])), ysep + 6, y1 - 6, split=True) if r['bot'] - r['top'] > 10]
        boxes_ += [(r['l'], int(r['top']), r['r'], int(r['bot'])) for r in dr[:1]]
    if not boxes_: return None
    import ppocr
    m0 = ppocr.misses() if hasattr(ppocr, 'misses') else 0
    txt = read_lines(o, boxes_)
    if ppocr.WEB and ppocr.misses() > m0: return None
    txt = [re.sub(r'\s+', ' ', t).strip() for t in txt]
    tit = txt[0] if len(tr) >= 1 else ''
    sub = txt[1] if len(tr) >= 2 else ''
    date = txt[len(tr[:2])] if dr else ''
    # the school's name in the footer (right half, under the frame)
    school = ''
    fr = [r for r in rows(1, int(FRAME[0] + 0.5 * (FRAME[2] - FRAME[0])), FRAME[2] - 140, FRAME[3] + 15, min(o.shape[0] - 12, FRAME[3] + 140), split=True)
          if r['bot'] - r['top'] > 12]
    if fr:
        r = max(fr, key=lambda q: q['r'] - q['l'])
        t = re.sub(r'\s+', '', read_lines(o, [(r['l'], int(r['top']), r['r'], int(r['bot']))])[0])
        if ppocr.WEB and ppocr.misses() > m0: return None
        if re.fullmatch(r'[가-힣]{2,20}학교', t): school = t
    return dict(title=tit, subject=sub, date=date, school=school)


def tidy_head(h):
    """OCR'd header strings -> the strings header() draws and the config meta"""
    t, s, d = h.get('title', ''), h.get('subject', ''), h.get('date', '')
    t = re.sub(r'(\d{4})\s*학\s*년\s*도', r'\1학년도', t)
    s = re.sub(r'^\s*과\s*목\s*', '과목 ', s)
    if s.count('(') > s.count(')'): s = s.rstrip() + ')'                # the model drops a closing bracket at the line end
    if t.count('(') > t.count(')'): t = re.sub(r'\((\s*\d\s*)(?=학년)', r'(\1)', t)
    d = re.sub(r'\s*시\s*행\s*$', ' 시행', d)
    meta = dict(exam_title=t, subject='', date='', grade='', school='', term='')
    m = re.search(r'\(\s*([^()]+?)\s*\)?\s*$', s); meta['subject'] = m.group(1).strip() if m else re.sub(r'^과목\s*', '', s).strip()
    m = re.search(r'(\d{4})\s*년\D*?(\d{1,2})\s*월\D*?(\d{1,2})\s*일', d)
    if m: meta['date'] = f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'
    m = re.search(r'\(\s*(\d)\s*\)\s*학년', t) or re.search(r'(?<!\d)(\d)\s*학년(?!도)', t); meta['grade'] = m.group(1) if m else ''
    m = re.search(r'(\d)\s*학기\s*(.*)$', t); meta['term'] = (f'{m.group(1)}학기 ' + m.group(2)).strip() if m else ''
    meta['school'] = h.get('school', '')
    return t, s, d, meta


# ------------------------------------------------------------------ analysis
def stroke_masks(I, exclude, ytop, tall=50, band=8):
    """ink components taller than a printed line (no printed glyph is) -> small rectangles over the parts of
    them that lie where there is little other ink (between lines), merged band by band"""
    nc, lab, st, _ = cv2.connectedComponentsWithStats(I, connectivity=8)
    out = []
    for i in range(1, nc):
        x, y, w, h, a = (int(v) for v in st[i])
        if h < tall or h > 700 or y < ytop or a < 60: continue
        if a > 0.35 * w * h: continue                                   # a solid blob (picture piece), not a stroke
        if any(e[0] - 10 <= x and x + w <= e[2] + 10 and e[1] - 10 <= y and y + h <= e[3] + 10 for e in exclude): continue
        sub = lab[y:y + h, x:x + w] == i
        cur = None
        for yy in range(0, h, band):
            m = sub[yy:yy + band]
            xs = np.where(m.any(0))[0]
            if not len(xs): cur = None; continue
            r0 = (x + int(xs[0]) - 2, y + yy, x + int(xs[-1]) + 3, y + min(h, yy + band))
            other = I[r0[1]:r0[3], max(0, r0[0]):r0[2]].astype(bool).sum() - int(m.sum())
            if other > 0.15 * (r0[2] - r0[0]) * (r0[3] - r0[1]): cur = None; continue   # printed text there: keep
            if cur is not None and abs(cur[0] - r0[0]) < 12 and abs(cur[2] - r0[2]) < 12:
                cur[0] = min(cur[0], r0[0]); cur[2] = max(cur[2], r0[2]); cur[3] = r0[3]
            else:
                cur = list(r0); out.append(cur)
    return [tuple(m) for m in out]


def block_rows(n, B, split):
    """the rows `ek build` will detect in block B (build.place: rows(n, x0, x1, y0, y1, thr, minh))"""
    return rows(n, B['x0'], B['x1'], B['y0'], B['y1'], THR, MINH, split=split)


def analyse(n):
    o, b, v, h = load(n)
    divx, _ = divider(v)
    Bd = [FRAME[0]] + divx + [FRAME[2]]
    cols = [(Bd[i] + 8, Bd[i + 1] - (6 if i + 1 < len(Bd) - 1 else 8)) for i in range(len(Bd) - 1)]
    if not G.BORDER: cols = [(max(0, a - 30) if i == 0 else a, min(G.PW, c + 30) if i == len(cols) - 1 else c) for i, (a, c) in enumerate(cols)]
    Hall = hsegs(h)
    hdr = header_box(Hall) if n == 1 else None
    tops = [div_top(v, x) for x in divx] if divx else [FRAME[1]]
    dtop = min(tops)
    if hdr: dtop = hdr[1] + 8 if dtop < hdr[1] + 300 else dtop          # the divider starts under the title box
    elif n != 1: dtop = FRAME[1]                                          # breaks (handwriting, a faint stretch) are no top
    ytop = (hdr[1] + 8) if hdr else FRAME[1] + 10
    page = dict(n=n, divx=divx, divider_top=int(dtop), cols=[], header=hdr, figs=[], blanks=[], tables=[], masks=[], labels=[])
    V = vsegs(v, excl=(FRAME[0], FRAME[2], *divx))
    colH = [hsegs(h, a - 15, c + 15, strict=True) for a, c in cols]
    allrects = [col_rects(Hc, V, a, c, ytop, FRAME[3], o) for Hc, (a, c) in zip(colH, cols)]
    # pictures
    import figures
    lines = cv2.dilate(h | v, np.ones((5, 5), np.uint8))
    try:
        figs = figures.find(o, lines, Hall, V, cols, ytop, FRAME[3] - 10,
                            boxes=[(B['x0'], B['y0'], B['x1'], B['y1']) for R in allrects for B in R if B['bogi'] and B['y1'] - B['y0'] > 150])
    except Exception as e:
        print('figures:', e); figs = []
    figs = [f for f in figs if not (hdr and f[1] < hdr[1])]
    page['figs'] = figs
    masks = [(f[0] - 6, f[1] - 6, f[2] + 6, f[3] + 6) for f in figs]          # what img(..., pad=6) masks
    # ruled tables (not inside pictures, not the title box)
    tabs = []
    if os.environ.get('EK_TABLES', '1') == '1':
        try:
            import tables as _T
            for t in _T.find(o):
                tb = (t['x0'], t['ys'][0], t['x1'], t['ys'][-1])
                if hdr and tb[1] < hdr[1] + 10: continue
                if any(f[0] - 10 <= tb[0] and tb[2] <= f[2] + 10 and f[1] - 10 <= tb[1] and tb[3] <= f[3] + 10 for f in figs): continue
                if len(t.get('xs', [])) > 6 or len(t['ys']) < 3: continue
                tabs.append(t)
        except Exception as e: print('tables:', e)
    page['tables'] = tabs
    tb_boxes = [(t['x0'], t['ys'][0], t['x1'], t['ys'][-1]) for t in tabs]
    rects = []
    for ci, R in enumerate(allrects):
        for B in R:
            if any(max(0, min(B['x1'], f[2]) - max(B['x0'], f[0])) * max(0, min(B['y1'], f[3]) - max(B['y0'], f[1]))
                   > 0.3 * (B['x1'] - B['x0']) * (B['y1'] - B['y0']) for f in figs): continue          # rules of a picture
            if any(max(0, min(B['x1'], t[2]) - max(B['x0'], t[0])) * max(0, min(B['y1'], t[3]) - max(B['y0'], t[1]))
                   > 0.3 * (B['x1'] - B['x0']) * (B['y1'] - B['y0']) for t in tb_boxes): continue      # a table's rules
            B['col'] = ci; rects.append(B)
            if B['bogi']:                                                   # the title is drawn by bogi()
                masks.append((B['tx'] - B['gap'] // 2, B['y0'] - 24, B['tx'] + B['gap'] // 2, B['y0'] + 20))
    page['rects'] = rects
    # answer blanks
    bl = find_blanks(o, [T for Hc in colH for T in Hc], cols, rects + [dict(x0=t[0], x1=t[2], y0=t[1], y1=t[3]) for t in tb_boxes], ytop, figs + tb_boxes, V)
    page['blanks'] = bl
    tails = [B for B in bl if B.get('tail')]                 # text after a blank: kept as a label only if it reads as one
    if tails:
        for B, t in zip(tails, read_lines(o, [B['tail'] for B in tails])):
            t = re.sub(r'\s+', '', t)
            if LABEL_OK.fullmatch(t): B['tail_text'] = t
            else: B['tail'] = None                             # stays in the line (not masked)
    for B in bl:
        x1m = (B['dot'][0] + 8) if B['dot'] else (B['tail'][2] + 4) if B.get('tail') else B['x1'] + 3
        y0m = min(B['y'] - 33, B['label'][1] - 3) if B['label'] else B['y'] - 33
        masks.append((B['x0'] - 3, y0m, x1m, B['y'] + 6))
    # handwriting strokes taller than a printed line (circles, arrows, ticks across lines): masked in thin
    # bands where they cross the blank between lines, so the printed rows separate again
    I = rowdet.ink(n)
    masks += stroke_masks(I, figs + tb_boxes, ytop)
    rowdet.MASKS[n] = [list(m) for m in masks]
    # rows per column, junk rows (pencil, the continuation label) masked
    for ci, (x0, x1) in enumerate(cols):
        rs = rows(n, x0, x1, ytop, FRAME[3] - 12, split=True)
        for r in rs:
            dk, npx = row_dark(o, I, r)
            hgt = r['bot'] - r['top']
            if (dk < 0.06 and hgt < 22) or npx < 40 or (dk < 0.02 and npx < 1500) or r['r'] - r['l'] < 14:
                masks.append((r['l'] - 4, int(r['top']) - 2, r['r'] + 4, int(r['bot']) + 2))
        if ci == len(cols) - 1 and rs:
            r = rs[-1]
            if r['y'] > FRAME[3] - 110 and r['r'] - r['l'] < 0.6 * (x1 - x0) and r['r'] > x1 - 80:      # [뒷면 계속]: frame() draws it
                masks.append((r['l'] - 6, int(r['top']) - 4, x1 + 6, int(r['bot']) + 4))
    rowdet.MASKS[n] = [list(m) for m in masks]
    page['masks'] = masks
    for ci, (x0, x1) in enumerate(cols):
        rs = rows(n, x0, x1, ytop, FRAME[3] - 12, split=True)
        bx = [B for B in rects if B['col'] == ci]
        page['cols'].append(dict(x0=x0, x1=x1, boxes=bx, loose=[], blocks=blocks_of(n, o, rs, bx, figs, x0, x1, ci, len(cols), hdr)))
    return page, o


def blocks_of(n, o, rs, bx, figs, x0, x1, ci, ncols, hdr):
    """rows of one column -> blocks (dict(x0, x1, y0, y1, rows, box, kinds, opts, name))"""
    if not rs: return []
    med_h = float(np.median([r['bot'] - r['top'] for r in rs]))
    gaps = [b['top'] - a['bot'] for a, b in zip(rs, rs[1:])]
    med_gap = float(np.median([g for g in gaps if g > 0] or [15]))

    def inside(r):
        for k, B in enumerate(bx):
            if B['y0'] - 4 <= r['y'] <= B['y1'] + 4 and B['x0'] - 10 <= r['l'] < B['x1'] - 40: return k     # (pencil past the side: clipped)
        return None
    colr = int(np.percentile([r['r'] for r in rs if inside(r) is None] or [x1], 85))
    tag = []
    for r in rs:
        k = inside(r)
        fig = next((f for f in figs if f[1] - 10 <= r['y'] <= f[3] + 10 and f[0] > r['l'] and f[0] < x1 + 10), None)
        tag.append(dict(box=k, fig=fig, circ=circled_start(o, r) if k is None else False,
                        brk=bracket_start(o, r) if k is None and r['l'] < x0 + 60 else False))
    # instruction lines: '[' at the column's left edge, a line of its own (short, not a choice)
    blocks = []; cur = None
    for i, (r, t) in enumerate(zip(rs, tag)):
        prev = rs[i - 1] if i else None; pt = tag[i - 1] if i else None
        gap = (r['top'] - prev['bot']) if prev else 0
        new = cur is None or t['box'] != cur['box']
        if not new and t['box'] is None and gap > 1:                   # touching rows: one block (no blank row to cut at)
            if gap > max(28, 2.2 * med_gap): new = True                    # a blank band: next question / part
            elif t['brk'] or (pt and pt['brk']): new = True                # instruction line: own block
            elif t['circ'] and not cur.get('choice'): new = True           # first choice of a group
            elif cur.get('choice') and not t['circ'] and r['l'] < cur['cl0'] - 8: new = True   # back at the margin
            elif pt and pt.get('kind') == 'pt' and not t['circ']: new = True   # after a stem's [N점] line
            elif (t['fig'] is None) != (pt['fig'] is None) and cur.get('choice') is None: new = True
        if new:
            cur = dict(box=t['box'], rows=[], tags=[], choice=t['circ'] or None, cl0=r['l'], instr=t['brk'] and t['box'] is None)
            blocks.append(cur)
        k, _ = row_kind(o, r, colr if t['box'] is None else int(bx[t['box']]['x1'] - 20))
        t['kind'] = k
        cur['rows'].append(r); cur['tags'].append(t)
    # geometry, options
    for bi, B in enumerate(blocks):
        if B['box'] is not None:
            X = bx[B['box']]
            B['x0'], B['x1'] = X['x0'] + 4, X['x1'] - 4; B['cr'] = X['x1'] - 10; B['cl'] = X['x0'] + 10
            B['edge'] = int(np.percentile([r['r'] for r in B['rows']], 85))
            B['sq'] = latin_share(o, B['rows']) > 0.6
        else:
            B['x0'], B['x1'] = x0, x1; B['cr'] = None; B['cl'] = None; B['edge'] = colr; B['sq'] = False
    for bi, B in enumerate(blocks):
        a, c = B['rows'][0], B['rows'][-1]
        lo = blocks[bi - 1]['rows'][-1]['bot'] if bi else -1e9
        hi = blocks[bi + 1]['rows'][0]['top'] if bi + 1 < len(blocks) else 1e9
        B['y0'] = int(max(a['top'] - 14, (lo + a['top']) / 2 + 1 if lo > -1e9 else -1e9))
        B['y1'] = int(min(c['bot'] + 14, (c['bot'] + hi) / 2 - 1 if hi < 1e9 else 1e9))
        if B['box'] is not None:                                          # inside the box rules
            X = bx[B['box']]; B['y0'] = max(B['y0'], X['y0'] - 6); B['y1'] = min(B['y1'], X['y1'] + 6)   # (rules are not ink)
        B['y0'] = min(B['y0'], int(a['top']) - 2); B['y1'] = max(B['y1'], int(c['bot']) + 2)      # a row cut by the range is lost
    for B in blocks:
        # the rows build will see: plain, else split (lines touching), whichever gives the drafted rows
        want = [r['y'] for r in B['rows']]
        best = None
        for sp in (False, True):
            got = block_rows(n, B, sp)
            score = (len(got) != len(want), sum(min(abs(g['y'] - w) for w in want) for g in got) if want else 0)
            if best is None or score < best[0]: best = (score, sp, got)
        B['split'] = best[1]
        final = best[2]
        # map the final rows to the drafted rows' tags (nearest)
        tags = []
        for r in final:
            j = int(np.argmin([abs(r['y'] - w) for w in want])) if want else None
            tags.append(dict(B['tags'][j]) if j is not None else dict(box=B['box'], fig=None, circ=False, brk=False))
        B['rows'], B['tags'] = final, tags
    return [B for B in blocks if B['rows']]


import glob as _g
TOTAL = int(os.environ.get('EK_TOTAL') or 0) or len([p for p in _g.glob(E + '/scan/w[0-9]*.png') if '_raw' not in p])   # EK_TOTAL: pages laid out one by one (browser)
def CONT(n):
    if n >= TOTAL: return None
    return '뒷면 계속' if n % 2 else '다음 장 계속'


def emit(page, o, force=False):
    n = page['n']
    py = E + f'/p{n}.py'; tx = E + f'/c/p{n}.txt'
    os.makedirs(E + '/c', exist_ok=True)
    meta = None
    dt = page['divider_top']
    L = ['# auto-generated by `ek layout` — check against grid image, then fill c/p%d.txt' % n,
         'from build import *', 'def page():',
         f'    s = frame({n}, {TOTAL}{f", divider_top={dt}" if dt > FRAME[1] + 30 else ""}, cont={CONT(n)!r}, divx={page["divx"]})']
    hdr = page.get('header')
    if hdr and G.PROFILE_NAME == 'cnu-b4':
        h = read_header(o, hdr)
        if h:
            t, s, d, meta = tidy_head(h)
            L.append(f'    s += header({t or "2026학년도 ( )학년 학기 차 지필평가"!r}, {s or "과목 ( )"!r}, {d or "년 ( )월 ( )일 시행"!r})')
        else:
            L.append('    s += header("", "", "")')
    elif hdr:
        y0, y1, full, _ = hdr
        L.append(f'    s += rect({FRAME[0] + 35}, {y0}, {FRAME[2] - 35}, {y1}, 3, track=False)')
    for c in page['cols']:
        for B in c['boxes']:
            if B['bogi']:
                L.append(f"    s += bogi({B['x0']}, {B['y0']}, {B['x1']}, {B['y1']}, gap={B['gap']}, tx={B['tx']})")
            else:
                L.append(f"    s += rect({B['x0']}, {B['y0']}, {B['x1']}, {B['y1']}, 2.5{'' if B['top'] else ', top=False'}{'' if B['bot'] else ', bot=False'})")
    for k, f in enumerate(page['figs']):
        L.append(f"    s += img({n}, {f[0]}, {f[1]}, {f[2]}, {f[3]}, name='p{n}_fig{k + 1}.png')")
    for t in page['tables']:
        try:
            import tables as _T
            L += [ln for ln in _T.code(o, [t]) if 'label(' not in ln]       # the cell text stays in the blocks
        except Exception as e: print('tables:', e)
    # blanks: the rule, its label, a full stop after it
    labs = [B['label'] for B in page['blanks'] if B['label']]
    txt = read_lines(o, labs) if labs else []
    li = 0
    for B in page['blanks']:
        s = f"    s += blank({B['x0']}, {B['x1']}, {B['y']})"
        if B['label']:
            lb = B['label']; t = re.sub(r'\s+', '', txt[li]) if li < len(txt) else ''; li += 1
            if t and LABEL_OK.fullmatch(t): s += f" + label({(lb[0] + lb[2]) // 2}, {(lb[1] + lb[3]) // 2}, {t!r}, 30, center=True)"
        if B['dot']: s += f" + label({B['dot'][0]}, {B['dot'][1] - 4}, '.', 30)"
        if B.get('tail'):
            tl = B['tail']; t = B.get('tail_text', '')
            if t: s += f" + label({tl[0]}, {(tl[1] + tl[3]) // 2}, {t!r}, 30)"
        L.append(s)
    fig_m = {(f[0] - 6, f[1] - 6, f[2] + 6, f[3] + 6) for f in page['figs']}
    other = [m for m in page['masks'] if tuple(m) not in fig_m]
    if len(other) > 8:                                                     # handwriting: one line
        L.append(f'    for m in {[[int(v) for v in m[:4]] for m in other]}: s += mask({n}, *m)')
    else:
        for m in other: L.append(f'    s += mask({n}, {int(m[0])}, {int(m[1])}, {int(m[2])}, {int(m[3])})')
    L.append(f'    s += place_all({n}, W + "/c/p{n}.txt")')
    L.append('    return s')
    T = ['% auto-generated skeleton: replace each «…» with the line text (keep line order)']
    names = {}
    first = True
    for ci, c in enumerate(page['cols']):
        cn = 'LMR'[ci] if len(page['cols']) == 3 else ('L' if ci == 0 else 'R') if len(page['cols']) == 2 else 'C'
        for B in c['blocks']:
            notice = n == 1 and first and B['box'] is not None and ci == 0 and B['rows'][0]['top'] < page['divider_top'] + 120
            first = False
            if notice: name = 'N'
            else:
                names[cn] = names.get(cn, 0) + 1; name = f'{cn}{names[cn]}'
            opts = ''
            if B['cr']: opts += f" cr={B['cr']}"
            if B['cl']: opts += f" cl={B['cl']}"
            if B.get('sq'): opts += ' sq=1'
            if B.get('split'): opts += ' split=1'
            T.append(f"#{name} {B['x0']} {B['x1']} {B['y0']} {B['y1']}{opts}")
            btabs = block_tabs(o, B)
            figR = [r for r, t in zip(B['rows'], B['tags']) if t.get('fig') and r['r'] > t['fig'][0] - 70]
            Rfig = int(np.median([r['r'] for r in figR])) if figR else None
            for i, (r, t) in enumerate(zip(B['rows'], B['tags'])):
                kind, _ = row_kind(o, r, B['edge'])
                ph = f"«row {i} y={int(r['y'])}»"
                fl = []
                if t.get('fig') and Rfig and r['r'] > t['fig'][0] - 70 and kind == 'n': kind = 'jr'
                if kind == 'n': fl.append('n')
                if kind == 'jr': fl.append(f'r={Rfig}')
                istab = not btabs[i]
                tabs = btabs[i] or [int(x) + 10 for tb_ in page['tables'] if tb_['ys'][0] <= r['y'] <= tb_['ys'][-1]
                                    and tb_['x0'] - 15 <= r['l'] and B['x0'] < tb_['x1'] - 20 and tb_['x0'] < B['x1'] - 20
                                    for x in tb_.get('xs', []) if r['l'] + 20 < x
                                    and (o[int(r['top']) + 2:int(r['bot']) - 1, x + 8:tb_['x1'] - 8] < 130).sum() > 15]   # a ruled table: one cell per column
                cell = [int(x) - 10 for tb_ in page['tables'] if tb_['ys'][0] <= r['y'] <= tb_['ys'][-1] and tb_['x0'] - 15 <= r['l']
                        for x in tb_.get('xs', []) if r['r'] < x < r['r'] + 60 and r['r'] > x - 45]
                if cell and not tabs and kind != 'pt':          # a line of a table cell ending at the column rule: justified to it
                    fl = [f'r={cell[0]}']; kind = 'jr'
                if tabs:
                    kind = 'n'                                         # '① a  ② b': one cell per choice (tidy puts the ' ¦ ')
                    fl = ['n', 'tab=' + '/'.join(str(x) for x in tabs)] + (['cell=1'] if istab else [])
                if B.get('instr') and len(B['rows']) == 1:
                    if 'n' not in fl: fl.insert(0, 'n')
                    fl += ['own=1']
                    if row_bold(o, r, page): fl += ['font=gothic']; ph = f'**{ph}**'
                pre = '{' + ','.join(fl) + '}' if fl else ''
                if kind == 'pt': T.append(f"{pre}{ph}»[?점]")
                else: T.append(pre + ph)
    for path, lines in ((py, L), (tx, T)):
        if os.path.exists(path) and not force:
            print('exists, skipped (use --force):', path); continue
        open(path, 'w').write('\n'.join(lines) + '\n'); print('wrote', path)
    return meta


def row_bold(o, r, page):
    """the row's strokes are clearly heavier than the page's text (bold heading)"""
    def dens(rr):
        a, b = int(rr['top']), int(rr['bot']) + 1
        m = o[a:b, int(rr['l']):int(rr['r']) + 1] < 120
        cols_ = m.any(0).sum()
        return m.sum() / max(1, cols_ * (b - a))
    allr = [q for c in page['cols'] for B in c['blocks'] for q in B['rows']]
    ref = float(np.median([dens(q) for q in allr])) if allr else 0
    return ref > 0 and dens(r) > 1.18 * ref


def one(n, force=False):
    """analyse page n and write its drafts -> (report text, masks of the page, header meta or None)"""
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pg, o = analyse(n)
        print(f'page {n}: divx={pg["divx"]} top={pg["divider_top"]} figs={len(pg["figs"])} blanks={len(pg["blanks"])}',
              [(len(c['boxes']), len(c['blocks']), sum(len(b['rows']) for b in c['blocks'])) for c in pg['cols']])
        meta = emit(pg, o, force)
    return buf.getvalue(), [[int(v) for v in m] for m in pg['masks']], meta


def save_side(results):
    """masks.json (rows / OCR see the masks before the first build) and config.json meta"""
    mp = E + '/masks.json'
    try: M = json.load(open(mp)) if os.path.exists(mp) else {}
    except Exception: M = {}
    for n, masks, meta in results:
        M[str(n)] = masks
    json.dump(M, open(mp, 'w'))
    metas = [m for _, _, m in results if m]
    if metas:
        cp = E + '/config.json'
        try: cfg = json.load(open(cp, encoding='utf-8'))
        except Exception: cfg = {}
        mt = dict(cfg.get('meta') or {}); mt.update({k: v for k, v in metas[0].items() if v})
        if not mt.get('school'): mt['school'] = cfg.get('school') or G.PROFILE.get('school', '')
        cfg['meta'] = mt
        # the template's placeholder title / school (nobody typed one): what the paper says
        import re as _re
        if mt.get('school') and (not cfg.get('school') or 'OO' in cfg.get('school', '')): cfg['school'] = mt['school']
        if (not cfg.get('title') or 'OO' in cfg['title']) and mt.get('exam_title'):
            t = _re.sub(r'\(\s*(\d+)\s*\)', r'\1', f"{mt['exam_title']} {mt.get('subject', '')}")
            cfg['title'] = _re.sub(r'\s+', ' ', t).strip()
        json.dump(cfg, open(cp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--force']; force = '--force' in sys.argv
    import glob, par
    pages = [int(a) for a in args] or sorted(int(os.path.basename(p)[1:-4]) for p in glob.glob(E + '/scan/w[0-9]*.png') if '_raw' not in p)
    res = []
    for n, (txt, masks, meta) in zip(pages, par.pmap(one, [(n, force) for n in pages], cap=4)):    # pages in parallel
        print(txt, end='', flush=True); res.append((n, masks, meta))
    import ppocr
    if not (ppocr.WEB and ppocr.misses()): save_side(res)
