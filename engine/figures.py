"""Pictures on a straightened exam page (photos, cartoons, comic strips, chat screenshots) -> boxes.

Text is a stack of short ink runs: in any narrow vertical slab of a text column the ink comes in runs of
one line height separated by the blank between lines.  A picture is not: shading, outlines and photo
grain make long uninterrupted vertical runs.  So
  1. cores: in 24 px slabs, vertical runs of non-white (grey < 200, ruled lines removed) longer than
     ~2.3 line heights, joined into regions; a core is kept when it is dense and holds some dark ink
     (light pencil scribbles and the grey page edge are not pictures);
  2. growth: a core takes in the connected non-white strokes it touches (a cartoon's outline, a photo's
     light background), not text lines beside it;
  3. frames: a core inside printed rules grows to the frame, and frames of the same height next to it
     join (comic strips); pictures closer than a few pixels merge.
find() -> [(x0, y0, x1, y1)], scan coordinates.
"""
import cv2, numpy as np


def nonwhite(o, lines):
    return ((o < 200) & (lines == 0)).astype(np.uint8)


def cores(nw, o, x0, x1, y0, y1, run=75, slab=24, step=12):
    """dense regions of long vertical non-white runs inside [x0,x1]x[y0,y1] -> list of boxes"""
    sub = nw[y0:y1, x0:x1]
    H, W = sub.shape
    if H < run or W < slab: return []
    cs = np.cumsum(np.pad(sub, ((0, 0), (1, 0))).astype(np.int32), axis=1)
    mark = np.zeros((H, W), np.uint8)
    for x in range(0, W - slab + 1, step):
        p = (cs[:, x + slab] - cs[:, x]) >= 2
        d = np.diff(np.concatenate([[0], p.astype(np.int8), [0]]))
        st = np.where(d == 1)[0]; en = np.where(d == -1)[0]
        for a, b in zip(st, en):
            if b - a >= run: mark[a:b, x:x + slab] = 1
    nc, lab, stt, _ = cv2.connectedComponentsWithStats(mark)
    out = []
    for i in range(1, nc):
        x, y, w, h, a = stt[i]
        if w < 48 or h < run: continue
        dens = float(sub[y:y + h, x:x + w].mean()); dark = float((o[y0 + y:y0 + y + h, x0 + x:x0 + x + w] < 110).mean())
        if dens < 0.3 or dark < 0.11: continue                          # pencil / pen writing: thin, lighter
        out.append([x0 + x, y0 + y, x0 + x + w, y0 + y + h])
    return out


def _grow(B, comps, lim, tall, pic=None):
    """grow box B by the components touching it that belong to the picture: mostly inside it, tall and
    dense strokes (outlines), or dense pieces right above / below it (a photo's sky, the audience)"""
    for _ in range(6):
        changed = False
        for (x, y, w, h) in comps:
            cx0, cy0, cx1, cy1 = x, y, x + w, y + h
            if cx1 < B[0] - 8 or cx0 > B[2] + 8 or cy1 < B[1] - 8 or cy0 > B[3] + 8: continue
            if cx0 >= B[0] and cy0 >= B[1] and cx1 <= B[2] and cy1 <= B[3]: continue
            ix = max(0, min(cx1, B[2]) - max(cx0, B[0])); iy = max(0, min(cy1, B[3]) - max(cy0, B[1]))
            inside = ix * iy / max(1, w * h)
            fill = float(pic[cy0:cy1, cx0:cx1].mean()) if pic is not None else 1.0
            area = (max(B[2], cx1) - min(B[0], cx0)) * (max(B[3], cy1) - min(B[1], cy0))
            under = ix >= 0.8 * w and fill > 0.4                       # a dense piece in line with it
            if inside > 0.6 or under or (h > tall and fill > 0.22 and area < 3.5 * (B[2] - B[0]) * (B[3] - B[1])):
                nb = [max(lim[0], min(B[0], cx0)), max(lim[1], min(B[1], cy0)), min(lim[2], max(B[2], cx1)), min(lim[3], max(B[3], cy1))]
                if nb != B: B = nb; changed = True
        if not changed: break
    return B


def _limits(B, H, V, lim):
    """the box between the long rules around a picture core (a box's top / bottom / sides)"""
    x0, y0, x1, y1 = lim
    for L in H:
        if L['x1'] - L['x0'] < 0.6 * (lim[2] - lim[0]) or L['x1'] < B[0] or L['x0'] > B[2]: continue    # box rules, not a photo's edges
        if L['y'] <= B[1] - 4: y0 = max(y0, L['y'] + 5)
        elif L['y'] >= B[3] + 4: y1 = min(y1, L['y'] - 5)
    for S in V:
        if S['y1'] - S['y0'] < 500 or S['y1'] < B[1] or S['y0'] > B[3]: continue
        if S['x'] <= B[0] - 4: x0 = max(x0, S['x'] + 5)
        elif S['x'] >= B[2] + 4: x1 = min(x1, S['x'] - 5)
    return (x0, y0, x1, y1)


def _sideways(B, pic, lim, slab=24):
    """extend a picture left / right over strips of the same height that hold long vertical strokes
    (the next panels of a comic strip); text beside a picture has none"""
    h = B[3] - B[1]
    need = 0.45 * h
    def longrun(xa, xb):
        col = pic[B[1]:B[3], max(0, xa):xb].any(1)
        if not col.any(): return 0
        d = np.diff(np.concatenate([[0], col.astype(np.int8), [0]]))
        st = np.where(d == 1)[0]; en = np.where(d == -1)[0]
        return int((en - st).max())
    x = B[2]; miss = 0
    while x + slab <= lim[2]:
        if longrun(x, x + slab) >= need: B[2] = x + slab; miss = 0
        else:
            miss += 1
            if miss > 2: break
        x += slab
    x = B[0]; miss = 0
    while x - slab >= lim[0]:
        if longrun(x - slab, x) >= need: B[0] = x - slab; miss = 0
        else:
            miss += 1
            if miss > 2: break
        x -= slab
    return B


def _framed(B, H, V, lim):
    """a picture with rules of its own height beside it (comic panels, a screenshot's frame) reaches to the
    farthest of them; a box's sides (much taller than the picture) do not count"""
    h = B[3] - B[1]
    S = [s_ for s_ in V if s_['y1'] - s_['y0'] >= 0.6 * h and lim[0] - 15 <= s_['x'] <= lim[2] + 15
         and min(s_['y1'], B[3]) - max(s_['y0'], B[1]) >= 0.7 * (s_['y1'] - s_['y0'])]
    if not S: return B
    ys0 = [s_['y0'] for s_ in S]; ys1 = [s_['y1'] for s_ in S]
    x0 = min([B[0]] + [s_['x'] for s_ in S]); x1 = max([B[2]] + [s_['x'] for s_ in S])
    return [max(lim[0], x0 - 3), max(lim[1], min([B[1]] + ys0)), min(lim[2], x1 + 3), min(lim[3], max([B[3]] + ys1))]


def find(o, lines, H, V, cols, y0, y1, line_h=30, boxes=()):
    """o: grey scan; lines: ruled-line mask; H/V: merged rule segments (layout.rules); cols: [(x0, x1)];
    y0..y1: body range -> picture boxes"""
    nw = nonwhite(o, lines)
    run = int(max(60, 2.3 * line_h))
    # pictures grow over their own short rules too (comic panel frames, drawing strokes), not over box /
    # column rules (long)
    nc, lab, st, _ = cv2.connectedComponentsWithStats(lines)
    short = np.zeros(nc, bool); short[1:] = (st[1:, 2] < 320) & (st[1:, 3] < 320)
    rules = np.zeros_like(lines)                      # long rules, also where they are broken into short pieces
    for L in H:
        if L['x1'] - L['x0'] >= 300: cv2.line(rules, (int(L['x0']), int(L['y'])), (int(L['x1']), int(L['y'])), 1, 9)
    for S in V:
        if S['y1'] - S['y0'] >= 300: cv2.line(rules, (int(S['x']), int(S['y0'])), (int(S['x']), int(S['y1'])), 1, 9)
    pic = ((nw | (short[lab] & (o < 200))) & (rules == 0)).astype(np.uint8)
    found = []
    for (cx0, cx1) in cols:
        C = cores(nw, o, cx0, cx1, y0, y1, run)
        if not C: continue
        sub = cv2.dilate(pic[y0:y1, cx0:cx1], np.ones((7, 7), np.uint8))
        nc, lab, st, _ = cv2.connectedComponentsWithStats(sub)
        comps = [(int(st[i][0]) + cx0, int(st[i][1]) + y0, int(st[i][2]), int(st[i][3])) for i in range(1, nc) if st[i][4] > 30]
        lim = (cx0, y0, cx1, y1)
        for B in C:
            lm = _limits(B, H, V, lim)
            cx, cy = (B[0] + B[2]) / 2, (B[1] + B[3]) / 2
            for (bx0, by0, bx1, by1) in boxes:          # a picture inside a box (〈보기〉) stays inside it
                if bx0 < cx < bx1 and by0 < cy < by1 and (bx1 - bx0) * (by1 - by0) > 3 * (B[2] - B[0]) * (B[3] - B[1]):
                    lm = (max(lm[0], bx0 + 5), max(lm[1], by0 + 5), min(lm[2], bx1 - 5), min(lm[3], by1 - 5))
                    B = [max(B[0], lm[0]), max(B[1], lm[1]), min(B[2], lm[2]), min(B[3], lm[3])]
            B = _grow(list(B), comps, lm, tall=int(1.9 * line_h), pic=pic)
            B = _sideways(B, pic, lm)
            B = _framed(B, H, V, lm)
            B = [max(cx0 - 12, B[0]), max(y0, B[1]), min(cx1 + 12, B[2]), min(y1, B[3])]
            found.append(B)
    # merge overlapping / touching pictures
    found.sort(key=lambda b: (b[1], b[0]))
    merged = True
    while merged:
        merged = False
        for i in range(len(found)):
            for j in range(i + 1, len(found)):
                a, b = found[i], found[j]
                if a[0] - 12 <= b[2] and b[0] - 12 <= a[2] and a[1] - 12 <= b[3] and b[1] - 12 <= a[3]:
                    found[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]; del found[j]; merged = True; break
            if merged: break
    out = []
    for b0 in found:
        for b in _split(b0, pic):
            w, h = b[2] - b[0], b[3] - b[1]
            if w < 70 or h < 70: continue
            dens = float(pic[b[1]:b[3], b[0]:b[2]].mean())
            if dens < 0.22: continue                               # mostly white: text, scribbles
            c = o[b[1]:b[3], b[0]:b[2]]
            shade = float(cv2.erode(((c >= 110) & (c <= 215)).astype(np.uint8), np.ones((5, 5), np.uint8)).mean())
            if shade < 0.015 or (w * h < 40000 and shade < 0.025): continue   # strokes on white (handwriting), no grey areas
            out.append(tuple(int(v) for v in b))
    return out


def _split(b, pic, gap=18):
    """a picture box cut at white bands >= gap px running across it (two photos side by side), trimmed"""
    x0, y0, x1, y1 = b
    sub = pic[y0:y1, x0:x1]
    if sub.size == 0: return []
    for axis in (0, 1):
        d = sub.mean(axis)
        prof = d > (max(0.003, 0.12 * float(np.median(d))) if axis == 0 else 0.003)   # a pale band between two photos side by side counts as a gap
        idx = np.where(prof)[0]
        if not len(idx): return []
        runs = np.split(idx, np.where(np.diff(idx) > gap)[0] + 1)
        if len(runs) > 1:
            out = []
            for r in runs:
                nb = [x0 + r[0], y0, x0 + r[-1] + 1, y1] if axis == 0 else [x0, y0 + r[0], x1, y0 + r[-1] + 1]
                out += _split(nb, pic, gap)
            return out
    ys = np.where(sub.any(1))[0]; xs = np.where(sub.any(0))[0]
    return [[x0 + xs[0], y0 + ys[0], x0 + xs[-1] + 1, y0 + ys[-1] + 1]]
