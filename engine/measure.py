"""Compare rendered lines with the original scan and update corr.json.
corr[key] = [dx, dy, dw, abs_width_for_n_lines]"""
import cv2, numpy as np, json, os, sys
from geom import K, Y0, PW, PH, SH
R = os.environ['EXAM'] + '/scan/'
W = os.environ['EXAM']
meta = json.load(open(W + '/meta.json'))
THR = int(os.environ.get('THR', 92))
_o = {}; _m = {}

def _orig0(n):
    o = __import__('memo').imread(R + f'w{n}.png')
    b = (o < THR).astype(np.uint8)
    # drop long rules (box borders)
    v = __import__('morph').open_line(b, 45, 0)
    h = __import__('morph').open_line(b, 90, 1)
    b = b & (1 - cv2.dilate(v | h, np.ones((5, 5), np.uint8)))
    nc, lab, st, _ = cv2.connectedComponentsWithStats(b)
    small = st[:, 4] < 5; small[0] = False; b[small[lab]] = 0
    return b

def orig(n):
    if n not in _o:
        import memo
        _o[n] = __import__('rowdet').apply_masks(memo.cached(f'measure{THR}', R + f'w{n}.png', lambda: _orig0(n)).copy(), n)
    return _o[n]

def mine(n):
    if n not in _m:
        m = cv2.imread(W + f'/m{n}.png', 0)
        m = cv2.resize(m, (PW, PH))
        # unstretch to original coords
        m = cv2.warpAffine(m, np.float32([[1, 0, 0], [0, 1 / K, Y0 - Y0 / K]]), (PW, SH), borderValue=255)
        b = (m < 140).astype(np.uint8)
        v = __import__('morph').open_line(b, 45, 0)
        h = __import__('morph').open_line(b, 90, 1)
        _m[n] = b & (1 - cv2.dilate(v | h, np.ones((3, 3), np.uint8)))
    return _m[n]

def extent(b, x0, x1, y0, y1, mincol=1):
    x0 = max(0, int(x0)); x1 = min(b.shape[1], int(x1)); y0 = max(0, int(y0)); y1 = min(b.shape[0], int(y1))
    sub = b[y0:y1, x0:x1]
    cs = np.where(sub.sum(0) >= mincol)[0]; rs = np.where(sub.sum(1) >= 1)[0]
    if len(cs) == 0 or len(rs) == 0: return None
    return dict(l=x0 + cs[0], r=x0 + cs[-1], t=y0 + rs[0], b=y0 + rs[-1], cols=x0 + cs)

def segments(cols, gap):
    segs = []; s = cols[0]; p = cols[0]
    for c in cols[1:]:
        if c - p > gap: segs.append((s, p)); s = c
        p = c
    segs.append((s, p)); return segs

import rowdet as _rdm, par as _par
_par.prefetch(orig, sorted({mt['n'] for mt in meta.values() if 'n' in mt}))      # scan side, pages in parallel threads
_par.gate()                                     # started early by fit.js: wait here until the render is done
boxes = json.load(open(W + '/boxes.json'))
corr = json.load(open(W + '/corr.json')) if os.path.exists(W + '/corr.json') else {}
_par.prefetch(mine, sorted({mt['n'] for k, mt in meta.items() if k in boxes and 'n' in mt}))   # rendered pages
raw = {}
PLACE_ = json.load(open(W + '/place.json')) if os.path.exists(W + '/place.json') else {}
def snap_clusters(vals, tol=4, minc=3):
    vals = sorted(vals); cs = []
    for v in vals:
        grp = [w for w in vals if abs(w - v) <= tol]
        if len(grp) >= minc:
            c = float(np.median(grp))
            if not any(abs(c - d) <= tol for d in cs): cs.append(c)
    return cs
upd = 0; report = []
PASS = []
_last = {}
for _i, (_k, _mt) in enumerate(meta.items()):
    if _k in boxes: _last[_mt['n']] = _i
_cur = [None]
for _i, (key, mt) in enumerate(meta.items()):
    if key not in boxes: continue
    n = mt['n']; bx = boxes[key]
    if _cur[0] is not None and _cur[0] != n and _last.get(_cur[0], -1) < _i:     # a page done: its images go (memory)
        _o.pop(_cur[0], None); _m.pop(_cur[0], None)
    _cur[0] = n
    by0 = Y0 + (bx['y0'] - Y0) / K; by1 = Y0 + (bx['y1'] - Y0) / K
    me = extent(mine(n), bx['x0'] - 3, bx['x1'] + 3, by0 - 2, by1 + 2)
    if me is None: continue
    myc = (me['t'] + me['b']) / 2
    # original band around expected center
    yc = mt['y'] + (corr.get(key, [0, 0])[1] if False else 0)
    o = orig(n)
    band0, band1 = mt['y'] - 17, mt['y'] + 17
    kind = mt['kind']
    if kind == 'P':
        oe = extent(o, mt['r'] - 160, min(mt['x1'] + 30, 1890), band0, band1, 2)
        if oe is None: continue
        seg = segments(oe['cols'], 25)[-1]
        ol, orr = seg
    else:
        lo = mt['x0'] - 25 if not mt['fx'] else mt['l'] - 15
        hi = mt['x1'] + 25
        oe = extent(o, lo, hi, band0, band1, 2)
        if oe is None: continue
        segs = segments(oe['cols'], 55)
        # left edge: first segment that overlaps our predicted left within 60px
        ol = oe['l']
        if not mt['fx']:
            cand = [s for s in segs if s[1] - s[0] > 8]
            ol = cand[0][0] if cand else oe['l']
        else:
            ol = mt['l'] + (me['l'] - bx['x0']) if False else ol
        if kind == 'L':
            # text part ends before the [N점] segment
            segs2 = segments(oe['cols'], 40)
            if len(segs2) >= 2: orr = segs2[-2][1]
            else: orr = None
        else:
            orr = segs[-1][1] if segs else oe['r']
            # ignore isolated trailing scribbles: if last segment is tiny, drop it
            while len(segs) > 1 and segs[-1][1] - segs[-1][0] < 20:
                segs = segs[:-1]; orr = segs[-1][1]
    # vertical: use ink rows in a column window shared by both
    xa, xb = max(me['l'], ol), min(me['r'], orr if orr else me['r'])
    oc = extent(o, xa, xb, band0, band1, 1)
    ocen = (oc['t'] + oc['b']) / 2 if oc else mt['y']
    PASS.append(dict(key=key, mt=mt, me=me, bx=bx, ol=ol, orr=orr, ocen=ocen, myc=myc, kind=kind))

# --- snap left/right edges to per-column clusters (removes pencil-mark noise)
from collections import defaultdict
import geom as _G
_PB = _G.page_cols()
grpL = defaultdict(list); grpR = defaultdict(list)
for p in PASS:
    side = (p['mt']['n'], _G.col_of(p['mt']['x0'] + 5, _PB.get(p['mt']['n'], _G.col_bounds())))
    if p['kind'] in ('j', 'n', 'L') and not p['mt']['fx']: grpL[side].append(p['ol'])
    if p['kind'] == 'j' and p['orr'] is not None and not p['mt']['fr']: grpR[side].append(p['orr'])
CL = {k: snap_clusters(v, 4, 3) for k, v in grpL.items()}
CR = {k: snap_clusters(v, 4, 4) for k, v in grpR.items()}
def nearest(v, cs, tol):
    if not cs: return v
    c = min(cs, key=lambda c: abs(c - v))
    return c if abs(c - v) <= tol else v
# Target edges come from the row detector (mt['l'], mt['r']); only fix glyph-side offsets.
byk = {p['key']: p for p in PASS}
# choice first lines: snap to the most common choice indent in the same column block
from collections import defaultdict, Counter
for p in PASS:
    mt = p['mt']; p['tr'] = mt['r']; p['tl'] = mt['l']
lgrp = defaultdict(list)
for p in PASS:
    if p['kind'] in ('j', 'n') and not p['mt']['fx']: lgrp[(p['mt']['n'], p['mt']['x0'])].append(p)
for g, ps in lgrp.items():
    cnt = Counter([round(p['tl'] / 2) * 2 for p in ps])
    cl = [v for v, c in cnt.items() if c >= 3]
    for p in ps:
        near = [v for v in cl if abs(v - p['tl']) <= 7]
        if near: p['tl'] = max(near, key=lambda v: (cnt[v], -abs(v - p['tl'])))
chg = defaultdict(list)
for p in PASS:
    if p['mt'].get('choice') and not p['mt']['fx']: chg[(p['mt']['n'], p['mt']['x0'])].append(p)
for g, ps in chg.items():
    cnt = Counter([round(p['tl'] / 2) * 2 for p in ps])
    best = cnt.most_common(1)[0][0]
    for p in ps:
        if abs(p['tl'] - best) <= 60: p['tl'] = best
# question-number lines ("14." etc) share the block's question indent
qg = defaultdict(list)
for p in PASS:
    if p['kind'] == 'L' and not p['mt']['fx']: qg[(p['mt']['n'], p['mt']['x0'])].append(p)
for g, ps in qg.items():
    cnt = Counter([round(p['tl'] / 2) * 2 for p in ps]); best = cnt.most_common(1)[0][0]
    for p in ps:
        if abs(p['tl'] - best) <= 25: p['tl'] = best
rgrp = defaultdict(list)
for p in PASS:
    if p['kind'] == 'j' and not p['mt']['fr']: rgrp[(p['mt']['n'], p['mt']['x0'], p['mt']['x1'])].append(p)
for g, ps in rgrp.items():
    cnt = Counter([round(p['tr'] / 3) * 3 for p in ps])
    top = [v for v, c in cnt.items() if c >= 3]
    for p in ps:
        cand = [v for v in top if v >= p['tr'] - 6 and v - p['tr'] < 30]
        if cand:
            best = max(cand, key=lambda v: cnt[v])
            p['tr'] = best
pg = defaultdict(list)
for p in PASS:
    if p['kind'] == 'P': pg[(p['mt']['n'], p['mt']['x0'])].append(p)
for g, ps in pg.items():
    cnt = Counter([round(p['orr'] / 3) * 3 for p in ps]); best = cnt.most_common(1)[0][0]
    for p in ps:
        if cnt[best] >= 2 and abs(p['orr'] - best) <= 40: p['orr'] = best
        p['orr'] = min(p['orr'], p['mt']['x1'] - 10)
offs = [p['tl'] - byk[p['mt']['parent']]['tl'] for p in PASS if p['mt'].get('parent') in byk and not p['mt']['fx']]
offs = [o for o in offs if 30 < o < 60]
OFF = float(np.median(offs)) if offs else 41
# hanging indents wider than "① " (e.g. "① 루피: …", "⑤ 홍민: …") keep their own offset,
# made uniform inside the block (median of that block's wide offsets)
blko = defaultdict(list)
for p in PASS:
    par = p['mt'].get('parent')
    if par in byk and not p['mt']['fx']: blko[p['key'].rsplit('.', 1)[0]].append(p['tl'] - byk[par]['tl'])
for p in PASS:
    par = p['mt'].get('parent')
    if par in byk and not p['mt']['fx']:
        L = blko[p['key'].rsplit('.', 1)[0]]; md = float(np.median(L))
        p['tl'] = byk[par]['tl'] + (md if (len(L) >= 2 and md >= 55) else OFF)
print('OFF', OFF)
for p in PASS:
    key, mt, me, bx, kind = p['key'], p['mt'], p['me'], p['bx'], p['kind']
    c = corr.get(key, [0, 0, 0, 0])
    while len(c) < 4: c.append(0)
    dy = p['ocen'] - p['myc']
    if kind == 'P': dx = p['orr'] - me['r']
    else: dx = p['tl'] - me['l']
    dw = 0
    if kind == 'j' and not mt['fr']:
        dw = (p['tr'] - p['tl']) - (me['r'] - me['l'])
    if abs(dx) > 90: dx = 0
    if abs(dy) > 14: dy = 0
    if abs(dw) > 260: dw = 0
    if abs(c[2] + dw) > 200: dw = 0
    if abs(c[0] + dx) > 100: dx = 0
    newc = [float(round(c[0] + 0.8*dx, 1)), float(round(c[1] + 0.7*dy, 1)), float(round(c[2] + 0.8*dw, 1)), 0.0]
    if kind == 'j':
        pr = me['r'] + (newc[0] - c[0]) + (newc[2] - c[2])
        lim = min(mt['x1'] + 2, p['tr'] + 2)
        if pr > lim: newc[2] = float(round(newc[2] - (pr - lim), 1))
    if newc != c: upd += 1
    corr[key] = newc
    report.append((key, round(float(dx), 1), round(float(dy), 1), round(float(dw), 1)))
# justified lines: right edge must be the column's justified edge
for g, ps in rgrp.items():
    cnt = Counter([round(p['tr'] / 3) * 3 for p in ps])
    cl = sorted(v for v, c in cnt.items() if c >= 4)
    for p in ps:
        cap = p['mt'].get('cr') or 9999
        up = [v for v in cl if v >= p['tr'] - 6 and v - p['tr'] < 220 and v <= cap + 3]
        if up: p['tr'] = min(up) if min(up) >= p['tr'] - 6 else p['tr']
TG = {}
for p in PASS:
    mt = p['mt']; k = p['key']
    cap = mt.get('cr') or (mt['x1'] - 3)
    me, bx = p['me'], p['bx']
    lb = me['l'] - bx['x0']; rb = bx['x1'] - me['r']
    if not (0 <= lb < 25): lb = 2
    if not (-5 < rb < 25): rb = 2
    if p['kind'] == 'P': TG[k] = dict(pr=float(min(p['orr'], cap) + rb))
    else:
        tr = p['tr'] if p['kind'] == 'j' else ((p['orr'] + 2) if (p['kind'] == 'L' and p['orr'] is not None and p['orr'] > mt['l'] + 200) else cap)
        tl = p['tl'] if not mt['fx'] else mt['l']
        if mt['fr']: tr = mt['r']
        if mt.get('cl') and tl < mt['cl']: tl = mt['cl']
        TG[k] = dict(tl=float(tl - lb), tr=float(min(tr, cap) + (0 if mt['fr'] else rb)), kind=p['kind'])
json.dump(TG, open(W + '/targets.json', 'w'))
if os.environ.get('EK_ALIGN', '1') == '1':          # B01/B02/B04: shared edges (align.py)
    import align; align.run(W)
json.dump(corr, open(W + '/corr.json', 'w'))
big = [r for r in report if abs(r[1]) > 3 or abs(r[2]) > 3 or abs(r[3]) > 4]
print('updated', upd, 'big', len(big))
if len(sys.argv) > 1: print(big[:80])
