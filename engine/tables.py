"""Ruled tables on a straightened page -> grid(...) calls with regular cells and centred labels.

Exam pages carry small ruled tables: the 학년 · 반 · 번호 · 성명 row at the top, 채점 기준 / 배점 tables, score
boxes.  Here a table is a set of long horizontal rules plus vertical rules that run from the top rule to
the bottom rule.  Cell edges are made regular the way they were typeset: cells whose widths agree within
6 % get exactly one width (label cells one, blank cells another), equal row heights likewise; the text in
each cell is read and centred in it.

    python3 tables.py <page>        (EXAM=<exam dir>): prints the grid/label lines for p{n}.py
"""
import os, sys, cv2, numpy as np

ENG = os.path.dirname(os.path.abspath(__file__))


def _lines(mask, axis, minfrac, span):
    """positions of rules along `axis` that cover >= minfrac of `span` pixels"""
    prof = mask.sum(axis=1 - axis) if axis == 0 else mask.sum(axis=0)
    idx = np.where(prof >= minfrac * span)[0]
    out = []
    for i in idx:
        if out and i - out[-1][-1] <= 3: out[-1].append(i)
        else: out.append([i])
    return [int(round(np.mean(g))) for g in out]


def regular(edges, rel=0.06):
    """cell edges -> edges with near-equal cells made equal (clusters of widths within rel)"""
    if len(edges) < 3: return list(edges)
    w = [b - a for a, b in zip(edges, edges[1:])]
    order = sorted(range(len(w)), key=lambda i: w[i]); groups = []
    for i in order:
        if groups and w[i] - w[groups[-1][0]] <= rel * w[groups[-1][0]]: groups[-1].append(i)
        else: groups.append([i])
    nw = list(w)
    for g in groups:
        if len(g) >= 2:
            med = float(np.median([w[i] for i in g]))
            for i in g: nw[i] = med
    total = edges[-1] - edges[0]; res = total - sum(nw)
    big = max(range(len(nw)), key=lambda i: nw[i] if len([g for g in groups if i in g][0]) == 1 else -1)
    nw[big] += res                                           # the odd one (e.g. the 성명 blank) absorbs rounding
    out = [edges[0]]
    for x in nw: out.append(out[-1] + x)
    return [round(v, 1) for v in out[:-1]] + [edges[-1]]


def find(o, frame=None, min_cells=2):
    """grey page -> [dict(x0, x1, ys, xs)] ruled tables (xs = inner column rules)"""
    H, W = o.shape
    bl = (o < 185).astype(np.uint8)
    h = cv2.morphologyEx(bl, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (60, 1)))
    v = cv2.morphologyEx(bl, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 26)))
    both = cv2.dilate(h | v, np.ones((5, 5), np.uint8))
    nc, lab, st, _ = cv2.connectedComponentsWithStats(both)
    out = []
    for i in range(1, nc):
        x, y, w, hh, a = st[i]
        if w < 150 or hh < 36 or w > 0.9 * W or hh > 0.5 * H: continue
        m = lab[y:y + hh, x:x + w] == i
        hs = h[y:y + hh, x:x + w] & m; vs = v[y:y + hh, x:x + w] & m
        ys = _lines(hs, 0, 0.8, w)
        if len(ys) < 2: continue
        top, bot = ys[0], ys[-1]
        band = vs[top + 3:bot - 2]
        if band.shape[0] < 20: continue
        xs = _lines(band, 1, 0.85, band.shape[0])
        if len(xs) < 2: continue
        x0, x1 = xs[0], xs[-1]
        if abs(x0) > 12 or abs(x1 - (w - 1)) > 12: continue   # needs both outer sides
        inner = xs[1:-1]
        if len(inner) + 1 < min_cells: continue
        out.append(dict(x0=int(x + x0), x1=int(x + x1), ys=[int(y + v_) for v_ in ys], xs=[int(x + v_) for v_ in inner]))
    return out


def cells_text(o, t):
    """read each cell (PP-OCR when installed) -> [(cx, cy, text, size)]"""
    try:
        sys.path.insert(0, ENG); import ppocr
        if not ppocr.available(): return []
    except Exception: return []
    edges = [t['x0']] + t['xs'] + [t['x1']]; out = []
    for ya, yb in zip(t['ys'], t['ys'][1:]):
        for xa, xb in zip(edges, edges[1:]):
            c = o[ya + 5:yb - 4, xa + 5:xb - 4]
            if c.size == 0: continue
            ink = c < 140
            if ink.mean() < 0.004: continue
            rows = np.where(ink.any(1))[0]; cols = np.where(ink.any(0))[0]
            crop = c[max(0, rows[0] - 3):rows[-1] + 4, max(0, cols[0] - 3):cols[-1] + 4]
            txt, conf, _ = ppocr.recognise(cv2.copyMakeBorder(crop, 6, 6, 10, 10, cv2.BORDER_CONSTANT, value=255))
            txt = txt.strip()
            if txt and conf > 0.6:
                size = int(round((rows[-1] - rows[0] + 1) * 1.15 / 2)) * 2
                out.append(((xa + xb) / 2, (ya + yb) / 2, txt, max(20, min(48, size))))
    return out


def code(o, tables, regularize=True):
    """python lines for p{n}.py"""
    L = []
    for t in tables:
        edges = [t['x0']] + t['xs'] + [t['x1']]
        e2 = regular(edges) if regularize else edges
        ys = regular(t['ys']) if regularize else t['ys']
        L.append(f"    s += grid({t['x0']}, {t['x1']}, [{', '.join(f'{v:g}' for v in ys)}], cols=[{', '.join(f'{v:g}' for v in e2[1:-1])}], head=False)")
        tt = dict(t, xs=[int(round(v)) for v in e2[1:-1]], ys=[int(round(v)) for v in ys])
        cells = cells_text(o, tt)
        if not cells: continue
        size = int(np.median([c[3] for c in cells]) / 2) * 2          # one type size for the whole table
        for cx, cy, txt, _ in cells:                                   # one baseline per row: the row's centre
            L.append(f"    s += label({cx:.0f}, {cy - size * 0.55:.0f}, {txt!r}, {size}, center=True)")
    return L


if __name__ == '__main__':
    E = os.environ['EXAM']; n = int(sys.argv[1])
    o = cv2.imread(E + f'/scan/w{n}.png', 0)
    for ln in code(o, find(o)): print(ln)
