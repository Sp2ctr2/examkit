"""Straighten wavy text lines inside each column (crumpled paper).

usage: ek dewarp <dir> [pages..]
Tracks text rows across narrow vertical strips, builds a vertical displacement
field per column and remaps scan/w{n}.png + wc{n}.png in place (originals kept
as w{n}_raw.png / wc{n}_raw.png, so the step is idempotent).
Column ranges default to the two halves split at the detected divider.
"""
import cv2, numpy as np, os, sys, glob, json
import geom as G

E = os.environ['EXAM']
_g = lambda s: (lambda k: k / k.sum())(np.exp(-0.5 * (np.arange(-3 * s, 3 * s + 1) / s) ** 2))
G3 = _g(3)


def ink_of(g):
    b = (g < 120).astype(np.uint8)
    v = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 40)))
    h = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (90, 1)))
    return (b & (1 - cv2.dilate(v | h, np.ones((5, 5), np.uint8)))).astype(np.float32)


def peaks(p, minsep=26, rel=0.18):
    p = np.convolve(p, G3, 'same')
    if p.max() <= 0: return []
    thr = rel * np.percentile(p[p > 0], 90) if (p > 0).any() else 0
    idx = [i for i in range(1, len(p) - 1) if p[i] >= p[i - 1] and p[i] > p[i + 1] and p[i] > thr]
    out = []
    for i in sorted(idx, key=lambda i: -p[i]):
        if all(abs(i - j) >= minsep for j in out): out.append(i)
    return sorted(out)


def column_field(ink, cx0, cx1, y0, y1, H):
    step, half = 36, 46
    xs = list(range(cx0 + half, cx1 - half, step))
    P = [peaks(ink[y0:y1, x - half:x + half].sum(1)) for x in xs]
    P = [[y + y0 for y in pk] for pk in P]
    c = len(xs) // 2
    rows = []
    for y_start in P[c]:
        tr = {c: y_start}
        for direction in (1, -1):
            y = y_start; miss = 0; j = c + direction
            while 0 <= j < len(xs):
                cand = [q for q in P[j] if abs(q - y) <= 9]
                if cand:
                    y = min(cand, key=lambda q: abs(q - y)); tr[j] = y; miss = 0
                else:
                    miss += 1
                    if miss > 3: break
                j += direction
        if len(tr) >= max(5, len(xs) // 3): rows.append(tr)
    # displacement samples: for each row, dy(x) = y_obs(x) - y_ref
    X = np.arange(cx0, cx1)
    curves = []
    for tr in rows:
        js = sorted(tr); xx = np.array([xs[j] for j in js], float); yy = np.array([tr[j] for j in js], float)
        # smooth (moving median then mean)
        ym = np.array([np.median(yy[max(0, i - 2):i + 3]) for i in range(len(yy))])
        ref = float(np.interp(xs[c], xx, ym))
        d = np.interp(X, xx, ym - ref)          # flat extrapolation at ends
        curves.append((ref, d))
    curves.sort(key=lambda q: q[0])
    if len(curves) < 2: return None, 0
    refs = np.array([q[0] for q in curves]); D = np.stack([q[1] for q in curves])   # (rows, width)
    # dense field: for each x, interpolate along y between row references
    Yg = np.arange(H, dtype=np.float32)
    field = np.zeros((H, cx1 - cx0), np.float32)
    for k in range(cx1 - cx0):
        field[:, k] = np.interp(Yg, refs, D[:, k])
    # fade out above/below the tracked region
    field[:int(refs[0]) - 40, :] *= 0; field[int(refs[-1]) + 40:, :] *= 0
    return field, len(curves)


def dividers(g):
    """column divider x positions: a printed vertical rule near each profile divider, else the default"""
    b = (g < 150).astype(np.uint8)
    v = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 120)))
    out = []
    for d in G.DIVX_DEFAULT:
        a, c = max(0, int(d) - 90), min(g.shape[1], int(d) + 91)
        cs = v[:, a:c].sum(0)
        out.append(int(np.argmax(cs)) + a if cs.max() > 300 else int(d))
    return out


def page(n, cfg):
    """straighten the text rows of page n -> report line"""
    raw = E + f'/scan/w{n}_raw.png'; rawc = E + f'/scan/wc{n}_raw.png'
    if not os.path.exists(raw):
        os.rename(E + f'/scan/w{n}.png', raw); os.rename(E + f'/scan/wc{n}.png', rawc)
    g = cv2.imread(raw, 0); col = cv2.imread(rawc); H, W = g.shape
    ink = ink_of(g)
    dl = cfg.get('divx') or dividers(g)
    dl = [dl] if isinstance(dl, (int, float)) else list(dl)
    B = G.col_bounds(dl)
    y0 = cfg.get('y0', int(G.CONTENT[1]) + 10); y1 = cfg.get('y1', int(G.CONTENT[3]) - 7)
    pad = 7 if G.BORDER else -30                    # frameless: let the column reach into the margin
    default_cols = [(max(0, int(B[i]) + (pad if i == 0 else 8)), min(W, int(B[i + 1]) - (pad if i == len(B) - 2 else 8))) for i in range(len(B) - 1)]
    mapy = np.tile(np.arange(H, dtype=np.float32)[:, None], (1, W)); mapx = np.tile(np.arange(W, dtype=np.float32)[None, :], (H, 1))
    info = []
    for (a, c) in cfg.get('cols', default_cols):
        f, nr = column_field(ink, a, c, y0, y1, H)
        info.append(nr)
        if f is None: continue
        # taper the field to zero over 10px at column edges
        w = c - a; t = np.ones(w, np.float32); r = min(10, w // 4)
        t[:r] = np.linspace(0, 1, r); t[-r:] = np.linspace(1, 0, r)
        mapy[:, a:c] += f * t[None, :]
    cv2.imwrite(E + f'/scan/w{n}.png', cv2.remap(g, mapx, mapy, cv2.INTER_CUBIC, borderValue=255))
    cv2.imwrite(E + f'/scan/wc{n}.png', cv2.remap(col, mapx, mapy, cv2.INTER_CUBIC, borderValue=(255, 255, 255)))
    return f'page {n}: dividers {dl}, tracked rows per column {info}'


def run(n, cfg):
    print(page(n, cfg))


if __name__ == '__main__':
    import par
    cfgs = json.load(open(E + '/dewarp.json')) if os.path.exists(E + '/dewarp.json') else {}
    pages = [int(a) for a in sys.argv[1:]] or sorted(int(os.path.basename(p)[1:-4]) for p in glob.glob(E + '/scan/w[0-9]*.png') if '_raw' not in p)
    for msg in par.pmap(page, [(n, cfgs.get(str(n), {})) for n in pages], cap=4): print(msg, flush=True)   # pages in parallel
