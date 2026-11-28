"""Straighten photos / scans of exam pages onto the profile's scan canvas.

Input : $EXAM/src/*  (jpg, jpeg, png, webp, tif, pdf — sorted by name = page order;
        a PDF contributes all of its pages)
        optional $EXAM/corners.json  {"3": [[x,y],[x,y],[x,y],[x,y]], ...}
        (TL, TR, BR, BL of the anchor — printed frame or paper sheet — in source pixels)
Output: $EXAM/scan/w{n}.png (normalised grey), wc{n}.png (colour), dbg{n}.jpg (detection)

Anchor (profile "anchor", or config "anchor"):
  frame  outermost printed border -> profile scan_frame          (curved edges are followed)
  paper  edges of the paper sheet -> whole page                  (frameless exams)
  scan   already flat (scanner / PDF): deskew + trim dark margins -> whole page
'frame' falls back to 'paper' when no printed border is found.
"""
import cv2, numpy as np, json, os, sys, glob, subprocess
import geom as G

E = os.environ['EXAM']
ANCHOR = G.CFG.get('anchor', G.ANCHOR)
PW, PH = G.PW, G.SH
manual = json.load(open(E + '/corners.json')) if os.path.exists(E + '/corners.json') else {}
os.makedirs(E + '/scan', exist_ok=True)


def sources():
    """list of image paths in page order (PDF pages rendered to src/.pdf/<name>-<k>.png)"""
    out = []
    for p in sorted(glob.glob(E + '/src/*')):
        ext = p.lower().rsplit('.', 1)[-1]
        if ext == 'pdf':
            d = E + '/src/.pdf'; os.makedirs(d, exist_ok=True)
            stem = os.path.basename(p)[:-4]
            if not glob.glob(f'{d}/{stem}-*.png'):
                __import__('pdf2img').convert(p, f'{d}/{stem}', 220, 'png')
            pages = sorted(glob.glob(f'{d}/{stem}-*.png'), key=lambda q: int(q.rsplit('-', 1)[1][:-4]))
            out += pages
        elif ext in ('jpg', 'jpeg', 'png', 'webp', 'tif', 'tiff', 'bmp'):
            out.append(p)
    return out


def normalise(g):
    bg = __import__('morph').gauss8(cv2.dilate(g, np.ones((25, 25), np.uint8)), 15)   # == cv2.GaussianBlur(.., (0, 0), 15)
    if __import__('morph').WEB:        # the same per-pixel formula, looked up for every (grey, background) pair
        return _NORM_LUT()[g, bg]
    return np.clip(g.astype(float) / np.maximum(bg, 1) * 255, 0, 255).astype(np.uint8)


def _NORM_LUT(_c=[]):
    if not _c:
        v = np.arange(256, dtype=np.uint8)
        _c.append(np.clip(v.astype(float)[:, None] / np.maximum(v, 1)[None, :] * 255, 0, 255).astype(np.uint8))
    return _c[0]


def ink_levels(w):
    """stretch faint/blurred ink so the darkest 10% of ink pixels sit near 40 (like a crisp photo);
    images that are already dark enough are returned unchanged"""
    ink = w[w < 200]
    if ink.size < 2000: return w
    p10 = float(np.percentile(ink, 10))
    if p10 <= 50: return w
    k = min(2.5, (255 - 40) / max(1.0, 255 - p10))
    return np.clip(255 - (255 - w.astype(np.float32)) * k, 0, 255).astype(np.uint8)


def order4(pts):
    pts = np.array(pts, float); s = pts.sum(1); d = pts[:, 0] - pts[:, 1]
    return [pts[np.argmin(s)], pts[np.argmax(d)], pts[np.argmax(s)], pts[np.argmin(d)]]


# ---------------------------------------------------------------- anchor detection
def frame_corners(norm):
    """outermost long ruled lines -> fitted lines -> 4 intersections (None if no frame)"""
    H, W = norm.shape
    b = (norm < 150).astype(np.uint8)
    v = __import__('morph').open_line(b, 60, 0)
    h = __import__('morph').open_line(b, 60, 1)
    v = cv2.morphologyEx(v, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 80)))
    h = cv2.morphologyEx(h, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (80, 3)))
    def comps(m, vertical):
        nc, lab, st, _ = cv2.connectedComponentsWithStats(m)
        out = []
        for i in range(1, nc):
            x, y, w, hh, a = st[i]
            if x < 8 or y < 8 or x + w > W - 8 or y + hh > H - 8: continue
            if vertical and hh > 0.45 * H and w < 0.05 * W: out.append(i)
            if not vertical and w > 0.45 * W and hh < 0.05 * H: out.append(i)
        return lab, st, out
    labv, stv, vs = comps(v, True); labh, sth, hs = comps(h, False)
    if len(vs) < 2 or len(hs) < 2: return None
    L = min(vs, key=lambda i: stv[i][0]); R = max(vs, key=lambda i: stv[i][0] + stv[i][2])
    T = min(hs, key=lambda i: sth[i][1]); B = max(hs, key=lambda i: sth[i][1] + sth[i][3])
    if stv[R][0] - stv[L][0] < 0.5 * W or sth[B][1] - sth[T][1] < 0.5 * H: return None
    def line_fit(lab, i, vertical):
        ys, xs = np.where(lab == i)
        return np.polyfit(ys, xs, 1) if vertical else np.polyfit(xs, ys, 1)
    fL, fR = line_fit(labv, L, True), line_fit(labv, R, True)
    fT, fB = line_fit(labh, T, False), line_fit(labh, B, False)
    def X(fh, fv):
        x = W / 2
        for _ in range(20): y = np.polyval(fh, x); x = np.polyval(fv, y)
        return [x, y]
    return [X(fT, fL), X(fT, fR), X(fB, fR), X(fB, fL)]


def flat_page(n, col, what):
    """the image as the page: deskew, trim dark margins, scale to the page (scan mode, and the fallback)"""
    wc, ang = flat(col); wg = ink_levels(normalise(cv2.cvtColor(wc, cv2.COLOR_BGR2GRAY)))
    for q in (f'/scan/w{n}_raw.png', f'/scan/wc{n}_raw.png'):
        if os.path.exists(E + q): os.remove(E + q)
    cv2.imwrite(E + f'/scan/w{n}.png', wg); cv2.imwrite(E + f'/scan/wc{n}.png', wc)
    return f'page {n}: {what}, deskew {ang:+.1f}°'


def paper_mask(g, loose=False, col=None):
    """largest bright region (the sheet) as a filled mask, full resolution.
    loose: second try for cluttered photos (hands, shadows, objects on the sheet's edge): a smaller sheet
    is accepted and its convex outline is used"""
    H, W = g.shape; s = 900 / max(H, W)
    sm = cv2.GaussianBlur(cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), (0, 0), 3)
    _, m = cv2.threshold(sm, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    nc, lab, st, _ = cv2.connectedComponentsWithStats(m)
    if nc < 2: return None
    i = 1 + int(np.argmax(st[1:, 4]))
    if st[i, 4] < (0.15 if loose else 0.25) * m.size: return None
    m = (lab == i).astype(np.uint8) * 255
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea)
    if loose:
        hull = cv2.convexHull(c)
        if cv2.contourArea(c) < 0.75 * cv2.contourArea(hull): return None
        x, y, w, h = cv2.boundingRect(hull)
        if w * h > 0.97 * m.size: return None          # the 'sheet' is the whole frame: no edge to follow
        c = hull
    elif cv2.contourArea(c) < 0.93 * cv2.contourArea(cv2.convexHull(c)): return None   # shadows / clutter: not a clean sheet
    m = np.zeros_like(m); cv2.drawContours(m, [c], -1, 255, -1)
    return cv2.resize(m, (W, H), interpolation=cv2.INTER_NEAREST)


def paper_corners(m):
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea); hull = cv2.convexHull(c)
    peri = cv2.arcLength(hull, True)
    for f in np.linspace(0.01, 0.12, 40):
        ap = cv2.approxPolyDP(hull, f * peri, True)
        if len(ap) == 4: return order4(ap[:, 0, :])
    return order4(cv2.boxPoints(cv2.minAreaRect(c)))


def frame_corners_hough(g, norm):
    """outer printed border from Hough segments (works on close crops and tilted/curved photos):
    per side, the outermost group of near-axis segments with enough total length -> fitted line"""
    H, W = norm.shape; s = 1400 / max(H, W)
    n2 = cv2.resize(norm, None, fx=s, fy=s, interpolation=cv2.INTER_AREA); h2, w2 = n2.shape
    b = (n2 < 160).astype(np.uint8) * 255
    g2 = cv2.resize(g, (w2, h2), interpolation=cv2.INTER_AREA)
    pm = paper_mask(g2)
    def ink_rule(f, horiz):
        """True if the fitted line is a printed rule: darker than both sides, both sides alike (paper)"""
        t = np.linspace(0.15, 0.85, 40)
        if horiz: xs = t * w2; ys = np.polyval(f, xs); off = np.array([[0, 1]])
        else: ys = t * h2; xs = np.polyval(f, ys); off = np.array([[1, 0]])
        A, B_, C_ = [], [], []
        for x, y in zip(xs, ys):
            best = None
            for d in range(-5, 6):                     # darkest point across the (possibly curved) line
                X, Y = int(round(x + d * off[0, 0])), int(round(y + d * off[0, 1]))
                if 0 <= X < w2 and 0 <= Y < h2 and (best is None or g2[Y, X] < best[0]): best = (int(g2[Y, X]), X, Y)
            if best is None: continue
            _, X, Y = best
            pa = (X - 9 * off[0, 0], Y - 9 * off[0, 1]); pb = (X + 9 * off[0, 0], Y + 9 * off[0, 1])
            if 0 <= pa[0] < w2 and 0 <= pa[1] < h2 and 0 <= pb[0] < w2 and 0 <= pb[1] < h2:
                A.append(int(g2[pa[1], pa[0]])); B_.append(int(g2[pb[1], pb[0]])); C_.append(best[0])
        if len(A) < 15: return False
        A, B_, C_ = np.median(A), np.median(B_), np.median(C_)
        if os.environ.get('WARP_DEBUG'): print('   rule?', 'H' if horiz else 'V', round(A), round(C_), round(B_))
        return abs(A - B_) < 25 and min(A, B_) - C_ > 15
    if pm is not None: b &= cv2.erode(pm, np.ones((15, 15), np.uint8))
    thick = cv2.morphologyEx(b, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))        # shadows, desk, photos
    thick = cv2.dilate(thick, np.ones((7, 7), np.uint8))
    hm = __import__('morph').open_line(b, 35, 1) & ~thick
    vm = __import__('morph').open_line(b, 35, 0) & ~thick
    hs, vs = [], []
    for m_, out, horiz in ((hm, hs, True), (vm, vs, False)):
        segs = cv2.HoughLinesP(m_, 1, np.pi / 720, 80, minLineLength=int(0.08 * min(h2, w2)), maxLineGap=25)
        if segs is None: continue
        for x1, y1, x2, y2 in segs.reshape(-1, 4).astype(float):
            L = np.hypot(x2 - x1, y2 - y1); a = abs(np.degrees(np.arctan2(y2 - y1, x2 - x1))) % 180
            if horiz and (a < 10 or a > 170): out.append((x1, y1, x2, y2, L))
            if not horiz and 80 < a < 100: out.append((x1, y1, x2, y2, L))
    def cands(S, horiz, pick_min, need, k=4):
        """outermost-first candidate lines: (fit, extent along the line, rank)"""
        if not S: return []
        key = lambda q: (q[1] + q[3]) / 2 if horiz else (q[0] + q[2]) / 2
        S = sorted(S, key=key, reverse=not pick_min); out = []; used = []
        for i in range(len(S)):
            k0 = key(S[i])
            if any(abs(k0 - u) < 0.025 * (h2 if horiz else w2) for u in used): continue
            grp = [q for q in S if abs(key(q) - k0) < 0.025 * (h2 if horiz else w2)]; used.append(k0)
            if sum(q[4] for q in grp) < need: continue
            P = np.array([[q[0], q[1]] for q in grp] + [[q[2], q[3]] for q in grp], float)
            f = np.polyfit(P[:, 0], P[:, 1], 1) if horiz else np.polyfit(P[:, 1], P[:, 0], 1)
            if not ink_rule(f, horiz): continue
            ext = (P[:, 0].min(), P[:, 0].max()) if horiz else (P[:, 1].min(), P[:, 1].max())
            out.append((f, ext, len(out)))
            if len(out) >= k: break
        return out
    Tc = cands(hs, True, True, 0.45 * w2); Bc = cands(hs, True, False, 0.45 * w2)
    Lc = cands(vs, False, True, 0.45 * h2); Rc = cands(vs, False, False, 0.45 * h2)
    if os.environ.get("WARP_DEBUG"): print("   cands", len(Tc), len(Bc), len(Lc), len(Rc))
    # a top/bottom rule hidden by handwriting, a stamp or a fold: where the left and right rules both end
    # stands in for it (a penalty keeps real printed rules first)
    SYN = 0.06
    def synth(top):
        out = []
        for Lf in Lc[:2]:
            for R in Rc[:2]:
                yl, yr = (Lf[1][0], R[1][0]) if top else (Lf[1][1], R[1][1])
                if abs(yl - yr) > 0.06 * h2: continue
                xl, xr = np.polyval(Lf[0], yl), np.polyval(R[0], yr)
                if xr - xl < 0.4 * w2: continue
                f = np.polyfit([xl, xr], [yl, yr], 1)
                out.append((f, (xl, xr), 9, True))
        return out
    if Lc and Rc:
        Tc = list(Tc) + synth(True); Bc = list(Bc) + synth(False)
    if not (Tc and Bc and Lc and Rc): return None
    best = None
    for T in Tc:
        for B in Bc:
            for Lf in Lc:
                for R in Rc:
                    ty, by = np.polyval(T[0], w2 / 2), np.polyval(B[0], w2 / 2)
                    lx, rx = np.polyval(Lf[0], h2 / 2), np.polyval(R[0], h2 / 2)
                    if by - ty < 0.4 * h2 or rx - lx < 0.4 * w2: continue
                    # closure: verticals end at top/bottom lines, horizontals end at left/right lines
                    sc = (abs(min(Lf[1][0], R[1][0]) - ty) + abs(max(Lf[1][1], R[1][1]) - by)) / h2 \
                       + (abs(min(T[1][0], B[1][0]) - lx) + abs(max(T[1][1], B[1][1]) - rx)) / w2 \
                       + 0.01 * (T[2] + B[2] + Lf[2] + R[2]) + SYN * ((len(T) > 3) + (len(B) > 3)) - 0.09 * ((len(T) > 3) + (len(B) > 3))
                    if os.environ.get('WARP_DEBUG2'): print('   combo', round(sc, 3), 'T', round(ty / s), 'B', round(by / s), 'L', round(lx / s), 'R', round(rx / s),
                                                           'ext', [round(v / s) for v in (*T[1], *B[1], *Lf[1], *R[1])])
                    if best is None or sc < best[0]: best = (sc, T[0], B[0], Lf[0], R[0])
    if os.environ.get("WARP_DEBUG"): print("   best", None if best is None else round(best[0], 3))
    CUT[0] = False
    if (best is None or best[0] > float(os.environ.get("WARP_CLOSE", 0.12))) and Lc and Rc:
        # the photo cuts the frame at the top or bottom (both side rules run to the image edge): the missing
        # rule from the frame's known height/width (profile scan_frame), parallel to the rule that is there
        r = (G.SF[3] - G.SF[1]) / max(1, G.SF[2] - G.SF[0]); cut = None
        for top in (True, False):
            for Lf in Lc[:2]:
                for Rr in Rc[:2]:
                    edge = (lambda e: e[0] < 0.03 * h2) if top else (lambda e: e[1] > 0.97 * h2)
                    if not (edge(Lf[1]) and edge(Rr[1])): continue
                    for K in ([q for q in Bc if len(q) == 3] if top else [q for q in Tc if len(q) == 3]):
                        ky = np.polyval(K[0], w2 / 2); lx, rx = np.polyval(Lf[0], ky), np.polyval(Rr[0], ky)
                        if rx - lx < 0.4 * w2: continue
                        far = (max(Lf[1][1], Rr[1][1]) if top else min(Lf[1][0], Rr[1][0]))
                        sc = abs(far - ky) / h2 + (abs(K[1][0] - lx) + abs(K[1][1] - rx)) / w2
                        if sc < 0.08 and (cut is None or sc < cut[0]):
                            other = K[0].copy(); other[-1] += (-1 if top else 1) * r * (rx - lx)
                            cut = (sc, other, K[0], Lf[0], Rr[0]) if top else (sc, K[0], other, Lf[0], Rr[0])
        if cut is not None:
            best = cut; CUT[0] = True
            if os.environ.get("WARP_DEBUG"): print("   frame cut by the photo edge: missing rule from the frame size")
    if best is None or best[0] > float(os.environ.get("WARP_CLOSE", 0.12)): return None
    _, T, B, Lf, R = best
    def X(fh, fv):
        x = w2 / 2
        for _ in range(30): y = np.polyval(fh, x); x = np.polyval(fv, y)
        return [x / s, y / s]
    C = [X(T, Lf), X(T, R), X(B, R), X(B, Lf)]
    area = cv2.contourArea(np.float32(C))
    if area < 0.3 * H * W: return None
    return C


CUT = [False]          # the last frame found had one rule outside the photo (warp then follows straight edges)


def frame_corners_robust(g, norm):
    """rectify by the paper sheet first (frame lines become axis-aligned), detect the printed
    border there, map its corners back to the photo; falls back to direct detection"""
    m = paper_mask(g)
    if m is not None:
        Cp = np.float32(paper_corners(m)); W2, H2 = 1600, int(1600 * PH / PW)
        Hp = cv2.getPerspectiveTransform(Cp, np.float32([[0, 0], [W2, 0], [W2, H2], [0, H2]]))
        r = cv2.warpPerspective(norm, Hp, (W2, H2), borderValue=255)
        c = frame_corners(r)
        if c is not None:
            return cv2.perspectiveTransform(np.float64(c).reshape(-1, 1, 2), np.linalg.inv(Hp)).reshape(-1, 2).tolist()
    return frame_corners(norm)


# ---------------------------------------------------------------- edge following + Coons patch
def track(a, bb, mask, horiz, straight_ok=False):
    """follow a line in `mask` from corner a to corner bb; returns f(coord) -> other coord"""
    n_ = max(20, int(abs((bb[0] - a[0]) if horiz else (bb[1] - a[1])) / 6))
    pos = a[1] if horiz else a[0]; pts = []; win = 28
    for t in np.linspace(0, 1, n_):
        x = a[0] + (bb[0] - a[0]) * t; y = a[1] + (bb[1] - a[1]) * t
        exp_ = (pos if pts else (y if horiz else x)) * 0.7 + (y if horiz else x) * 0.3
        if horiz:
            xi = int(x); lo = int(exp_ - win); hi = int(exp_ + win)
            col = mask[max(0, lo):max(0, hi), max(0, xi - 3):xi + 4].max(1) if hi > 0 and 0 <= xi < mask.shape[1] else np.zeros(0)
        else:
            yi = int(y); lo = int(exp_ - win); hi = int(exp_ + win)
            col = mask[max(0, yi - 3):yi + 4, max(0, lo):max(0, hi)].max(0) if hi > 0 and 0 <= yi < mask.shape[0] else np.zeros(0)
        idx = np.where(col)[0] + max(0, lo)
        if len(idx):
            runs = np.split(idx, np.where(np.diff(idx) > 2)[0] + 1)
            c = min((r.mean() for r in runs), key=lambda v: abs(v - exp_))
            if abs(c - exp_) <= win:
                pos = c; pts.append(((x if horiz else c), (c if horiz else y))); win = 14
    if len(pts) < 20:
        if not straight_ok: return None
        pts = [tuple(a), tuple(bb)]
    P_ = np.array(pts, float); k = 0 if horiz else 1
    P_ = P_[np.argsort(P_[:, k])]
    if len(P_) >= 20:
        v = P_[:, 1 - k]
        med = np.array([np.median(v[max(0, i - 6):i + 7]) for i in range(len(v))])
        P_ = P_[np.abs(v - med) < 4]
    u_, v_ = P_[:, k], P_[:, 1 - k]
    sm = np.array([np.mean(v_[max(0, i - 3):i + 4]) for i in range(len(v_))])
    def f(q, u_=u_, sm=sm):
        q = np.atleast_1d(np.asarray(q, float)); r = np.interp(q, u_, sm)
        j = min(15, len(sm) - 1)
        lo, hi = q < u_[0], q > u_[-1]
        if lo.any(): s0 = (sm[j] - sm[0]) / max(1e-6, u_[j] - u_[0]); r[lo] = sm[0] + s0 * (q[lo] - u_[0])
        if hi.any(): s1 = (sm[-1] - sm[-1 - j]) / max(1e-6, u_[-1] - u_[-1 - j]); r[hi] = sm[-1] + s1 * (q[hi] - u_[-1])
        return r
    return f


def coons(C, hmask, vmask, rect, straight_ok=False, pad=80):
    """perspective-correct straightening: homography from the 4 anchor corners first, then a
    Coons patch over the (now nearly straight) tracked edges for the residual curvature.
    Both are composed into one remap so the photo is resampled once."""
    OX, OY, X1, Y1 = rect
    tgt = np.float32([[OX + pad, OY + pad], [X1 + pad, OY + pad], [X1 + pad, Y1 + pad], [OX + pad, Y1 + pad]])
    Hm = cv2.getPerspectiveTransform(np.float32(C), tgt)
    size = (PW + 2 * pad, PH + 2 * pad)
    hr = cv2.warpPerspective(hmask, Hm, size, flags=cv2.INTER_NEAREST)
    vr = hr if vmask is hmask else cv2.warpPerspective(vmask, Hm, size, flags=cv2.INTER_NEAREST)
    c = [tuple(map(float, q)) for q in tgt]
    T = track(c[0], c[1], hr, 1, straight_ok); B = track(c[3], c[2], hr, 1, straight_ok)
    L = track(c[0], c[3], vr, 0, straight_ok); R = track(c[1], c[2], vr, 0, straight_ok)
    if any(q is None for q in (T, B, L, R)): return None
    def inter(H_, V_, x, y):
        for _ in range(30): x = V_(y)[0]; y = H_(x)[0]
        return np.array([x, y])
    TL = inter(T, L, *c[0]); TR = inter(T, R, *c[1]); BR = inter(B, R, *c[2]); BL = inter(B, L, *c[3])
    BW, BH = X1 - OX, Y1 - OY
    Hi = np.linalg.inv(Hm)
    mx = np.empty((PH, PW), np.float32); my = np.empty((PH, PW), np.float32)
    # the edge curves depend on x only (top, bottom) or y only (left, right): evaluated once per column /
    # row and broadcast; every pixel gets the same float64 operations in the same order as a per-pixel
    # evaluation.  Bands of rows: ~25 MB at a time (a 512 MB server could not straighten a phone photo)
    u = (np.arange(PW, dtype=float) - OX) / BW
    tx = TL[0] + u * (TR[0] - TL[0]); ty = T(tx)
    bx = BL[0] + u * (BR[0] - BL[0]); by = B(bx)
    u1 = 1 - u
    for r0 in range(0, PH, 192):
        r1 = min(PH, r0 + 192)
        w = ((np.arange(r0, r1, dtype=float) - OY) / BH)[:, None]; w1 = 1 - w
        ly = TL[1] + w * (BL[1] - TL[1]); lx = L(ly.ravel())[:, None]
        ry = TR[1] + w * (BR[1] - TR[1]); rx = R(ry.ravel())[:, None]
        k00, k10, k01, k11 = u1 * w1, u * w1, u1 * w, u * w
        S = np.empty((r1 - r0, PW, 2))
        S[..., 0] = w1 * tx + w * bx + u1 * lx + u * rx - (k00 * TL[0] + k10 * TR[0] + k01 * BL[0] + k11 * BR[0])
        S[..., 1] = w1 * ty + w * by + u1 * ly + u * ry - (k00 * TL[1] + k10 * TR[1] + k01 * BL[1] + k11 * BR[1])
        src = cv2.perspectiveTransform(S.reshape(-1, 1, 2), Hi).reshape(-1, 2)
        mx[r0:r1] = src[:, 0].reshape(r1 - r0, PW); my[r0:r1] = src[:, 1].reshape(r1 - r0, PW)
    Q = cv2.perspectiveTransform(np.float64([TL, TR, BR, BL]).reshape(-1, 1, 2), Hi).reshape(-1, 2)
    return mx, my, Q


# ---------------------------------------------------------------- flat scans
def deskew_angle(g):
    s = 1000 / max(g.shape); sm = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    b = (sm < 150).astype(np.float32); H, W = b.shape; best = (0, -1)
    m = paper_mask(sm)                                       # ignore dark scanner margins
    if m is not None: b *= cv2.erode(m, np.ones((15, 15), np.uint8)) / 255.0
    b -= cv2.morphologyEx(b, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))   # drop solid blobs
    for a in np.arange(-4, 4.01, 0.1):
        M = cv2.getRotationMatrix2D((W / 2, H / 2), a, 1)
        r = cv2.warpAffine(b, M, (W, H)); v = r.sum(1).var()
        if v > best[1]: best = (a, v)
    return best[0]


def flat(col):
    g = cv2.cvtColor(col, cv2.COLOR_BGR2GRAY); H, W = g.shape
    a = deskew_angle(g)
    M = cv2.getRotationMatrix2D((W / 2, H / 2), a, 1)
    col = cv2.warpAffine(col, M, (W, H), borderMode=cv2.BORDER_REPLICATE); g = cv2.cvtColor(col, cv2.COLOR_BGR2GRAY)
    m = paper_mask(g)                                   # trim dark scanner margins if any
    if m is not None and (m > 0).mean() < 0.97:
        x, y, w, h = cv2.boundingRect(m); col = col[y:y + h, x:x + w]
    return cv2.resize(col, (PW, PH), interpolation=cv2.INTER_AREA), a


def edge_band(m):
    e = cv2.morphologyEx(m, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    return cv2.dilate((e > 0).astype(np.uint8), np.ones((3, 3), np.uint8))


# ---------------------------------------------------------------- main
def page(n, path):
    """straighten source image `path` into scan page n -> (report line, ok)"""
    col = cv2.imread(path)
    if col is None: return f'page {n}: cannot read {path}', False
    g = cv2.cvtColor(col, cv2.COLOR_BGR2GRAY)
    mode = ANCHOR; note = ''
    if mode == 'scan':
        return flat_page(n, col, 'flat scan'), True
    norm = normalise(g)
    C = manual.get(str(n)); res = None
    if mode == 'frame':
        b = (norm < 150).astype(np.uint8)
        v = __import__('morph').open_line(b, 25, 0)
        h = __import__('morph').open_line(b, 25, 1)
        C0 = C or frame_corners_hough(g, norm) or frame_corners_robust(g, norm)
        if C0 is not None:
            res = coons([tuple(map(float, c)) for c in C0], h, v, G.SF, straight_ok=CUT[0] and not C)
            if res is None: note = ' (frame edge tracking failed)'
        if res is None and not C:
            mode = 'paper'; note += ' -> 인쇄 테두리 못 찾음: 원본 탭 › 모서리로 4점 지정 권장'
    if mode == 'paper':
        m = paper_mask(g)
        if m is None and not C: m = paper_mask(g, loose=True)
        if m is None and not C:          # no clear sheet edge (scan, screenshot, page filling the photo): whole image
            hint = ''
            if ANCHOR == 'paper' and frame_corners_hough(g, norm) is not None:
                hint = ' — 인쇄 테두리가 보임: 설정에서 테두리 양식(…-frame 또는 학교 양식)을 고르면 더 정확'
            return flat_page(n, col, f'종이 가장자리 못 찾음, 사진 전체 사용{hint} (원본 탭 › 모서리로 4점 지정 가능)'), True
        C0 = C or paper_corners(m)
        eb = edge_band(m) if m is not None else np.zeros_like(g)
        rect = (0, 0, PW, PH) if ANCHOR != 'frame' else (0, 0, PW, PH)
        res = coons([tuple(map(float, c)) for c in C0], eb, eb, rect, straight_ok=True)
    if res is None:
        return f'page {n}: edge tracking failed -> check corners.json', False
    mx, my, Q = res
    for q in (f'/scan/w{n}_raw.png', f'/scan/wc{n}_raw.png'):          # a new warp invalidates an old dewarp
        if os.path.exists(E + q): os.remove(E + q)
    cv2.imwrite(E + f'/scan/w{n}.png', ink_levels(cv2.remap(norm, mx, my, cv2.INTER_CUBIC, borderValue=255)))
    cv2.imwrite(E + f'/scan/wc{n}.png', cv2.remap(col, mx, my, cv2.INTER_CUBIC, borderValue=(255, 255, 255)))
    vis = col.copy()
    for q in Q: cv2.circle(vis, (int(q[0]), int(q[1])), 25, (0, 0, 255), 6)
    cv2.imwrite(E + f'/scan/dbg{n}.jpg', cv2.resize(vis, None, fx=.25, fy=.25))
    return ' '.join(map(str, [f'page {n}: {mode} ok', np.round(Q).astype(int).tolist(), '(manual)' if C else '(auto)', note])), True


if __name__ == '__main__':
    if G.CFG.get('source') == 'pdftext':      # pages of a text PDF: rendered from the PDF itself, nothing to straighten
        import pdftext; sys.exit(pdftext.main(['--scan'] + sys.argv[1:]))
    import par
    only = [int(a) for a in sys.argv[1:]]
    jobs = [(n, path) for n, path in enumerate(sources(), 1) if not only or n in only]
    FAILED = []
    # pages in parallel processes (a photo page needs ~1.2 GB while it is straightened: at most 3 at once)
    for (n, _), (msg, ok) in zip(jobs, par.pmap(page, jobs, cap=3)):
        print(msg, flush=True)
        if not ok: FAILED.append(n)
    if FAILED:
        print('FAILED pages:', FAILED, '-> mark the 4 anchor corners:  ek pts <dir> <n> out.png  then corners.json'); sys.exit(3)
