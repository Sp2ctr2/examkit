"""Automatic page analysis -> draft p{n}.py + c/p{n}.txt.

usage (via ek):  ek layout <dir> [pages..] [--force]
Detects on scan/w{n}.png:
  * column divider (x, top y)          -> frame(divx=, divider_top=)
  * ruled boxes inside each column      -> rect(...) / bogi(...) (title gap in top edge)
    box top that coincides with the page frame -> rect(..., top=False)
  * text rows, split into blocks by box membership  -> '#Bk x0 x1 y0 y1 cr= cl=' blocks
  * per row: short line -> {n},  right-aligned '[N점]' -> '»[?점]',  centered -> comment
The text file gets one placeholder line per detected row ("…row 12…") to be replaced
by the transcribed text.  Existing files are not overwritten unless --force.
"""
import cv2, numpy as np, os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rowdet import rows
import geom as G

E = os.environ['EXAM']
FRAME = tuple(int(v) for v in G.CONTENT)


def load(n):
    o = cv2.imread(E + f'/scan/w{n}.png', 0)
    b = (o < 120).astype(np.uint8)
    bl = (o < 185).astype(np.uint8)          # ruled lines are often faint grey
    v = cv2.morphologyEx(bl, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 80)))
    h = cv2.morphologyEx(bl, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (90, 1)))
    return o, b, v, h


def divider(v):
    """divider x list (printed vertical rules near the profile's default dividers) and top y"""
    xs, tops = [], []
    for d in G.DIVX_DEFAULT:
        a, c = max(0, int(d) - 90), min(v.shape[1], int(d) + 91)
        cs = v[:, a:c].sum(0)
        if cs.max() > 300:
            x = int(np.argmax(cs)) + a
            # top of the divider: follow the line upward allowing a few px of residual slant
            col = v[:, x - 7:x + 8].max(1) > 0
            ys = np.where(col)[0]; ys = ys[(ys > FRAME[1] - 10) & (ys < FRAME[3] + 8)]
            top = FRAME[1]
            if len(ys):
                runs = np.split(ys, np.where(np.diff(ys) > 40)[0] + 1)        # gaps > 40px end the line
                longest = max(runs, key=len); top = int(longest.min())
            xs.append(x); tops.append(top)
        else:
            xs.append(int(d)); tops.append(FRAME[1])
    return xs, (min(tops) if tops else FRAME[1])


def segs_1d(arr, mingap=12, minlen=1):
    idx = np.where(arr)[0]
    if not len(idx): return []
    out = []; s = p = idx[0]
    for i in idx[1:]:
        if i - p > mingap: out.append((s, p)); s = i
        p = i
    out.append((s, p))
    return [(a, c) for a, c in out if c - a >= minlen]


def boxes(v, h, x0, x1, divx, strict=True):
    """boxes in column [x0,x1] from horizontal top/bottom rules (+ side evidence)."""
    vv = v.copy(); hh = h.copy()
    for X in (FRAME[0], FRAME[2], *divx): vv[:, max(0, X - 6):X + 7] = 0
    hh[:, :x0] = 0; hh[:, x1:] = 0
    nc, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(hh, np.ones((3, 9), np.uint8)))
    segs = [(st[i][1] + st[i][3] // 2, st[i][0], st[i][0] + st[i][2]) for i in range(1, nc) if st[i][2] > 90]
    segs.sort()
    # merge segments on the same y (allow a title gap up to 330px)
    lines = []
    for y, a, c in segs:
        for L_ in lines:
            if abs(L_['y'] - y) <= 6 and (a - L_['x1'] < 330 and L_['x0'] - c < 330):
                if a > L_['x1']: L_['gaps'].append((L_['x1'], a))
                if c < L_['x0']: L_['gaps'].append((c, L_['x0']))
                L_['x0'] = min(L_['x0'], a); L_['x1'] = max(L_['x1'], c); break
        else:
            lines.append(dict(y=y, x0=a, x1=c, gaps=[]))
    W_col = x1 - x0
    lines = [L_ for L_ in lines if L_['x1'] - L_['x0'] > 0.35 * W_col]
    # the page frame's top/bottom act as box tops/bottoms too
    lines.append(dict(y=FRAME[1], x0=x0, x1=x1, gaps=[], frame=True))
    lines.append(dict(y=FRAME[3], x0=x0, x1=x1, gaps=[], frame=True))
    lines.sort(key=lambda L_: L_['y'])
    def side_ev(x, ya, yb):
        if yb - ya < 20: return 0
        col = vv[ya + 5:yb - 5, max(0, x - 6):x + 7].max(1)
        return float(col.mean())
    out = []; used = set()
    for i, T in enumerate(lines):
        if T.get('frame') and i != 0: continue
        for j in range(i + 1, len(lines)):
            Bt = lines[j]
            xa = T['x0'] if not T.get('frame') else Bt['x0']; xc = T['x1'] if not T.get('frame') else Bt['x1']
            if Bt.get('frame'): xa, xc = T['x0'], T['x1']
            if T.get('frame') and Bt.get('frame'): continue
            if abs(Bt['x0'] - xa) > 30 or abs(Bt['x1'] - xc) > 30:
                if not (T.get('frame') or Bt.get('frame')): continue
            if strict and (xa < FRAME[0] + 15 or xc > FRAME[2] - 15): continue
            if Bt.get('frame'): continue                      # boxes don't end on the page frame
            if strict and any(abs(xa - d) < 12 or abs(xc - d) < 12 for d in divx): continue
            evl, evr = side_ev(int(xa), T['y'], Bt['y']), side_ev(int(xc), T['y'], Bt['y'])
            ev = max(evl, evr)
            if strict and T.get('frame') and min(evl, evr) < 0.5: continue
            if ev < 0.35 or Bt['y'] - T['y'] < 60: continue
            if xc - xa < (0.55 if strict else 0.35) * (x1 - x0): continue
            if j in used and not Bt.get('frame'): continue
            g = [gp for gp in T['gaps'] if 80 < gp[1] - gp[0] < 330]
            out.append(dict(x0=int(xa), x1=int(xc), y0=int(T['y']), y1=int(Bt['y']), bogi=bool(g),
                            tx=int(sum(g[0]) / 2) if g else None, gap=int(g[0][1] - g[0][0] + 10) if g else None,
                            top_frame=bool(T.get('frame'))))
            used.add(j); break
    # drop boxes nested inside a bigger one (tables etc. are drawn by hand)
    keep = []
    for b_ in sorted(out, key=lambda q: -(q['x1'] - q['x0']) * (q['y1'] - q['y0'])):
        if any(k['x0'] - 8 <= b_['x0'] and b_['x1'] <= k['x1'] + 8 and k['y0'] - 8 <= b_['y0'] and b_['y1'] <= k['y1'] + 8 for k in keep): continue
        keep.append(b_)
    return sorted(keep, key=lambda q: q['y0'])


def row_kind(o, r, colr, pts_x):
    """'n' if line ends well before the column edge; 'pt' if a separated short segment sits at the right"""
    band = (o[int(r['top']):int(r['bot']) + 1, int(r['l']) - 2:colr + 6] < 115).sum(0) > 0
    sg = segs_1d(band, 22, 2)
    flags = []
    if len(sg) >= 2:
        last = sg[-1]; prev = sg[-2]
        w = last[1] - last[0]; gap = last[0] - prev[1]
        if 50 < w < 110 and gap > 45 and int(r['l']) - 2 + last[1] > colr - 40:
            return 'pt', int(r['l']) - 2 + prev[1]
    if r['r'] < colr - 45: return 'n', None
    return 'j', None


def analyse(n):
    o, b, v, h = load(n)
    divx, dtop = divider(v)
    Bd = [FRAME[0]] + divx + [FRAME[2]]
    cols = [(Bd[i] + (8 if i else 8), Bd[i + 1] - (6 if i + 1 < len(Bd) - 1 else 8)) for i in range(len(Bd) - 1)]
    if not G.BORDER: cols = [(max(0, a - 30) if i == 0 else a, min(G.PW, c + 30) if i == len(cols) - 1 else c) for i, (a, c) in enumerate(cols)]
    page = dict(n=n, divx=divx, divider_top=dtop, cols=[])
    for ci, (x0, x1) in enumerate(cols):
        bx = boxes(v, h, x0 - 10, x1 + 10, divx)
        loose = [q for q in boxes(v, h, x0 - 10, x1 + 10, divx, strict=False) if not any(abs(q['y0'] - k['y0']) < 15 and abs(q['x0'] - k['x0']) < 15 for k in bx)]
        rs = rows(n, x0, x1, FRAME[1] + 10, FRAME[3] - 12, split=True)     # drafts: merged lines split
        # header area on page 1: skip rows above divider top
        if n == 1: rs = [r for r in rs if r['y'] > dtop + 5]
        blocks = []
        def inside(r):
            for k, B in enumerate(bx):
                if B['y0'] - 4 <= r['y'] <= B['y1'] + 4 and B['x0'] - 10 <= r['l'] and r['r'] <= B['x1'] + 10: return k
            return None
        cur = None
        for r in rs:
            k = inside(r)
            if cur is None or cur['box'] != k:
                cur = dict(box=k, rows=[]); blocks.append(cur)
            cur['rows'].append(r)
        colr = int(np.percentile([r['r'] for r in rs], 85)) if rs else x1
        for B in blocks:
            if B['box'] is not None:
                X = bx[B['box']]; B['x0'], B['x1'] = X['x0'] + 4, X['x1'] - 4; B['cr'] = X['x1'] - 10; B['cl'] = X['x0'] + 10
                B['edge'] = int(np.percentile([r['r'] for r in B['rows']], 85))
            else:
                B['x0'], B['x1'] = x0, x1; B['cr'] = None; B['cl'] = None; B['edge'] = colr
            B['y0'] = int(B['rows'][0]['top'] - 14); B['y1'] = int(B['rows'][-1]['bot'] + 14)
        page['cols'].append(dict(x0=x0, x1=x1, boxes=bx, loose=loose, blocks=blocks))
    return page, o


import glob as _g
TOTAL = len([p for p in _g.glob(E + '/scan/w[0-9]*.png') if '_raw' not in p])
def CONT(n):
    if n >= TOTAL: return None
    return '뒷면 계속' if n % 2 else '다음 장 계속'


def emit(page, o, force=False):
    n = page['n']
    py = E + f'/p{n}.py'; tx = E + f'/c/p{n}.txt'
    os.makedirs(E + '/c', exist_ok=True)
    L = ['# auto-generated by `ek layout` — check against grid image, then fill c/p%d.txt' % n,
         'from build import *', 'def page():',
         f'    s = frame({n}, {TOTAL}, divider_top={page["divider_top"]}, cont={CONT(n)!r}, divx={page["divx"]})']
    if n == 1 and page['divider_top'] > 200 and G.PROFILE_NAME == 'cnu-b4':
        L.append('    s += header("2026학년도 ( 3 )학년 2학기 2차 지필평가", "과목 ( 과목 )", "2026년 ( 11 )월 ( 26 )일 시행")')
    for c in page['cols']:
        for B in c['boxes']:
            top_on_frame = B.get('top_frame') or B['y0'] < FRAME[1] + 12
            if B['bogi']:
                L.append(f"    s += bogi({B['x0']}, {B['y0']}, {B['x1']}, {B['y1']}, gap={B['gap']}, tx={B['tx']})")
            else:
                L.append(f"    s += rect({B['x0']}, {B['y0']}, {B['x1']}, {B['y1']}, 2.5{', top=False' if top_on_frame else ''})")
    for c in page['cols']:
        for B in c['loose']:
            L.append(f"    # candidate (verify on grid image): {'bogi' if B['bogi'] else 'rect'}({B['x0']}, {B['y0']}, {B['x1']}, {B['y1']}{', gap=%d, tx=%d' % (B['gap'], B['tx']) if B['bogi'] else ''}{', 2.5, top=False' if B.get('top_frame') and not B['bogi'] else ''})")
    if G.PROFILE_NAME != 'cnu-b4' and os.environ.get('EK_TABLES', '1') == '1':     # ruled tables -> grid (tables.py)
        try:
            import tables as _T
            blks = [B for c in page['cols'] for B in c['blocks']]
            for t in _T.find(o):
                covered = any(B['x0'] < t['x1'] and t['x0'] < B['x1'] and B['y0'] < t['ys'][-1] and t['ys'][0] < B['y1'] for B in blks)
                L += [ln for ln in _T.code(o, [t]) if not (covered and 'label(' in ln)]   # text already in a block: lines only
        except Exception as e: print('tables:', e)
    L.append(f'    s += place_all({n}, W + "/c/p{n}.txt")')
    L.append('    return s')
    T = ['% auto-generated skeleton: replace each «…» with the line text (keep line order)']
    bi = 0
    for ci, c in enumerate(page['cols']):
        for B in c['blocks']:
            name = 'LMR'[ci] if len(page['cols']) == 3 else ('L' if ci == 0 else 'R') if len(page['cols']) == 2 else 'C'
            opts = ''
            if B['cr']: opts += f" cr={B['cr']}"
            if B['cl']: opts += f" cl={B['cl']}"
            T.append(f"#{name}{bi} {B['x0']} {B['x1']} {B['y0']} {B['y1']}{opts}")
            for i, r in enumerate(B['rows']):
                kind, ptx = row_kind(o, r, B['edge'], None)
                if kind == 'pt': T.append(f"«row {i} y={int(r['y'])}»»[?점]")
                elif kind == 'n': T.append(f"{{n}}«row {i} y={int(r['y'])}»")
                else: T.append(f"«row {i} y={int(r['y'])}»")
            bi += 1
    for path, lines in ((py, L), (tx, T)):
        if os.path.exists(path) and not force:
            print('exists, skipped (use --force):', path); continue
        open(path, 'w').write('\n'.join(lines) + '\n'); print('wrote', path)


def one(n, force=False):
    """analyse page n and write its drafts -> the report text"""
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pg, o = analyse(n)
        print(f'page {n}: divx={pg["divx"]} top={pg["divider_top"]}',
              [(len(c['boxes']), len(c['blocks']), sum(len(b['rows']) for b in c['blocks'])) for c in pg['cols']])
        emit(pg, o, force)
    return buf.getvalue()


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--force']; force = '--force' in sys.argv
    import glob, par
    pages = [int(a) for a in args] or sorted(int(os.path.basename(p)[1:-4]) for p in glob.glob(E + '/scan/w[0-9]*.png') if '_raw' not in p)
    for txt in par.pmap(one, [(n, force) for n in pages], cap=4): print(txt, end='', flush=True)    # pages in parallel
