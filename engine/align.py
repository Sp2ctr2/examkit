"""Build-time alignment rules on the measured line targets (targets.json, written by measure.py).

Every line's left/right edge is measured on the photo, so lines that were printed flush with each other
come out a pixel or three apart (warp residue, ink spread).  A typeset page has a handful of shared edges:
    B01  lines starting at the same column edge / indent share one x   (all pages, per column)
    B02  justified lines end at one right edge                         (all pages, per column)
    B04  the choices ①–⑤ of one question start at one x
(B03 / B05, one letter-spacing per choice group / per run of plain lines, are applied in the page fitting
script of build.py, which knows the rendered widths.)

    python3 align.py            (EXAM=<exam dir>; run after measure.py, idempotent)
"""
import os, sys, json
from collections import defaultdict

ENG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ENG)


def _snap(vals, tol, minn, spread):
    """value -> cluster median, for clusters (chained gaps <= tol) with >= minn members and width <= spread"""
    mp = {}; cur = []
    for v in sorted(vals) + [None]:
        if v is not None and cur and v - cur[-1] <= tol: cur.append(v); continue
        if len(cur) >= minn and cur[-1] - cur[0] <= spread:
            med = cur[len(cur) // 2]
            for u in cur: mp[u] = med
        cur = [v] if v is not None else []
    return mp


def run(W):
    tp, mp_ = W + '/targets.json', W + '/meta.json'
    if not (os.path.exists(tp) and os.path.exists(mp_)): return 0
    TG = json.load(open(tp)); Mt = json.load(open(mp_))
    os.environ.setdefault('EXAM', W)
    try:
        import geom as G
        PB = G.page_cols(); CB = G.col_bounds()
        col = lambda n, x: G.col_of(x, PB.get(n, CB))
    except Exception:
        col = lambda n, x: 0
    lines = [(k, Mt[k], TG[k]) for k in TG if k in Mt and 'tl' in TG[k]]
    moved = 0
    # B01 left edges, B02 justified right edges — per column index, over all pages
    L = defaultdict(list); R = defaultdict(list)
    for k, m, t in lines:
        if m.get('fx') or m.get('own'): continue
        c = col(m['n'], t['tl'])
        L[c].append(t['tl'])                                # edges come from every line; only ragged lines move onto them
        if t.get('kind') == 'j' and not m.get('fr'): R[c].append(t['tr'])
    Lmap = {c: _snap(v, 2.5, 3, 5) for c, v in L.items()}
    Rmap = {c: _snap(v, 2.5, 3, 5) for c, v in R.items()}
    for k, m, t in lines:
        if m.get('fx') or m.get('own'): continue
        c = col(m['n'], t['tl'])
        nl = Lmap.get(c, {}).get(t['tl'], t['tl']) if t.get('kind') == 'n' else t['tl']
        if nl != t['tl']: t['tl'] = nl; moved += 1
        if t.get('kind') == 'j' and not m.get('fr'):
            nr = Rmap.get(c, {}).get(t['tr'], t['tr'])
            if nr != t['tr']: t['tr'] = nr; moved += 1
    # B04 choices of one question start at one x: contiguous choice lines of a block
    byblk = defaultdict(list)
    for k, m, t in lines:
        if m.get('choice') and not m.get('fx'):
            pg, rest = k.split(':', 1)
            blk = rest.rsplit('.', 1)[0] if '.' in rest else rest.rstrip('0123456789')
            byblk[(pg, blk)].append((m['y'], k, t))
    for key, L_ in byblk.items():
        L_.sort()
        run_ = [L_[0]]
        for item in L_[1:] + [None]:
            if item is not None and item[0] - run_[-1][0] < 140: run_.append(item); continue
            xs = sorted(t['tl'] for _, _, t in run_)
            if len(xs) >= 2 and xs[-1] - xs[0] <= 6:
                med = xs[len(xs) // 2]
                for _, _, t in run_:
                    if t['tl'] != med: t['tl'] = med; moved += 1
            run_ = [item] if item is not None else []
    json.dump(TG, open(tp, 'w'))
    return moved


if __name__ == '__main__':
    W = os.environ.get('EXAM') or sys.argv[1]
    print('align', run(W))
