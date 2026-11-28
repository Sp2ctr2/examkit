"""Which page-format profile fits the uploaded photos / scans / PDF best.

usage: python3 detect.py [--auto]      (ek detect <dir>;  `ek auto` runs it with --auto before straightening)
  --auto   only when config.json has "profile_auto": true (an exam created with profile "auto")
Writes config.json: profile, profile_detected {profile, reason, scores, ...}, profile_auto false, and prints
one line "양식 자동 선택: <label> — <reason>".

A few source pages (at most SAMPLE, read at reduced size) are looked at:
  frame   a printed outer border (warp's own detectors), that holds the page's text
  flat    a scanner / PDF page (no background around the sheet, evenly lit) or a photo
  cols    vertical divider rules inside the frame / sheet, else a white gutter through the text
  paper   PDF page size when it is a standard one; else the sheet's aspect (US Letter vs A/B series);
          for framed pages the text height relative to the frame width (B4 sheets print the same point
          sizes as A4 on wider paper: the text is smaller relative to the page)
  footer  the ink under the frame against each framed profile's footer elements (cnu-b4: copyright
          lines, page number, school name, stamp box)
Every profile gets a score from these; the best one is chosen.  When unsure the generic profile with
the right frame / columns wins (a school's own profile needs its footer to match clearly).
"""
import os, sys, json, glob, re
import numpy as np, cv2

SAMPLE = 4                 # pages looked at
WC = 1000                  # canonical width of the frame / sheet (px)
PDF_DPI = 220              # warp.sources() renders PDF pages at this resolution
STD = {'A4': (210, 297), 'B4': (257, 364), 'A3': (297, 420), 'B5': (182, 257), 'Letter': (215.9, 279.4),
       'Legal': (215.9, 355.6), '8절': (272, 394)}


def _profiles(kit):
    import geom
    out = {}
    for f in sorted(glob.glob(os.path.join(kit, 'profiles', '*.json'))):
        name = os.path.basename(f)[:-5]
        try: out[name] = geom.load_profile(name)
        except Exception: pass
        if out.get(name, {}).get('pick') is False: out.pop(name)       # e.g. 'pdf': set by pdftext.py, never picked from photos
    return out


def label(name, P=None):
    import geom
    P = P or geom.load_profile(name)
    return P.get('label') or name


# ------------------------------------------------------------------ one page
def _read(path):
    """colour image and its scale: big photos are decoded at half size (JPEG decodes that directly, much
    faster; frames, sheets, rules and text rows are all still clear at ~1300 px)"""
    col = cv2.imread(path, cv2.IMREAD_REDUCED_COLOR_2)
    if col is not None and max(col.shape[:2]) >= 1100: return col, 0.5
    return cv2.imread(path), 1.0


def _normalise(g, f):
    """warp.normalise for an image at scale f of the original (the same background window on the page)"""
    k = max(3, int(round(25 * f)) | 1)
    bg = __import__('morph').gauss8(cv2.dilate(g, np.ones((k, k), np.uint8)), 15 * f)    # == cv2.GaussianBlur
    return np.clip(g.astype(np.float32) / np.maximum(bg, 1) * 255, 0, 255).astype(np.uint8)


def _quad_aspect(Q):
    Q = np.asarray(Q, float)
    w = (np.linalg.norm(Q[1] - Q[0]) + np.linalg.norm(Q[2] - Q[3])) / 2
    h = (np.linalg.norm(Q[3] - Q[0]) + np.linalg.norm(Q[2] - Q[1])) / 2
    return h / max(w, 1)


def _true_aspect(Q, W, H):
    """height / width of the rectangle that a W x H photo shows as quad Q (TL, TR, BR, BL), perspective
    removed (principal point at the image centre: Zhang & He, whiteboard scanning).  A photo with an
    inconsistent quad gets a typical phone focal length."""
    m1, m2, m4, m3 = [np.array([x - W / 2, y - H / 2, 1.0]) for x, y in np.asarray(Q, float)]
    k2 = np.dot(np.cross(m1, m4), m3) / np.dot(np.cross(m2, m4), m3)
    k3 = np.dot(np.cross(m1, m4), m2) / np.dot(np.cross(m3, m4), m2)
    n2 = k2 * m2 - m1; n3 = k3 * m3 - m1
    L = max(W, H)
    f2 = -(n2[0] * n3[0] + n2[1] * n3[1]) / (n2[2] * n3[2]) if abs(n2[2] * n3[2]) > 1e-12 else 0
    if not (0.4 * L) ** 2 < f2 < (4 * L) ** 2: f2 = (0.8 * L) ** 2
    wh = np.sqrt((n2[0] ** 2 + n2[1] ** 2 + f2 * n2[2] ** 2) / max(1e-9, n3[0] ** 2 + n3[1] ** 2 + f2 * n3[2] ** 2))
    return float(1 / max(wh, 1e-6))


def _skew(b):
    """row angle (degrees, 0.1 steps) of the ink in b (0/1): the angle whose row profile is sharpest"""
    b = cv2.GaussianBlur(b.astype(np.float32), (0, 0), 1.0)   # smooth: no angle (0 deg: no resampling) is favoured
    h, w = b.shape
    def score(a): return cv2.warpAffine(b, cv2.getRotationMatrix2D((w / 2, h / 2), a, 1), (w, h)).sum(1).var()
    a0 = max(np.arange(-4, 4.01, 0.5), key=score)
    return round(float(max(np.arange(a0 - 0.4, a0 + 0.41, 0.1), key=score)), 1)


def _runs(mask):
    """(start, end) of runs of True"""
    m = np.concatenate([[0], mask.astype(np.int8), [0]])
    d = np.diff(m); return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def _frame_lines(nr, gr, lo=0.005):
    """printed frame in an image roughly aligned with the page (rectified to the sheet, or a close photo):
    long straight rules near the four edges, slant allowed (perspective) -> quad TL, TR, BR, BL or None.
    nr: normalised grey, gr: plain grey (a frame has paper outside it, the sheet's own edge has the desk).
    For pages where warp's own detectors miss a thin frame."""
    H, W = nr.shape
    mo = __import__('morph')
    bl = (nr < 185).astype(np.uint8)
    v = mo.open_line(cv2.morphologyEx(bl, cv2.MORPH_CLOSE, np.ones((7, 1), np.uint8)), max(9, int(0.025 * H)), 0)
    h = mo.open_line(cv2.morphologyEx(bl, cv2.MORPH_CLOSE, np.ones((1, 7), np.uint8)), max(9, int(0.025 * W)), 1)
    v = cv2.dilate(v, np.ones((1, 9), np.uint8)); h = cv2.dilate(h, np.ones((9, 1), np.uint8))
    NB = 16

    def side(m, vertical, a_lo, a_hi, outer_low):
        """fit x = f(y) (vertical) / y = f(x): the outermost rule seen in most bands along the side"""
        n_al, n_ac = (H, W) if vertical else (W, H)
        lo_i, hi_i = int(a_lo * n_ac), int(a_hi * n_ac)
        pts = []
        for i in range(NB):
            b0, b1 = int((0.04 + 0.92 * i / NB) * n_al), int((0.04 + 0.92 * (i + 1) / NB) * n_al)
            prof = (m[b0:b1, lo_i:hi_i] if vertical else m[lo_i:hi_i, b0:b1].T).mean(0)
            rs = [lo_i + (r0 + r1) / 2 for r0, r1 in _runs(prof > 0.5)]
            rs = rs[:3] if outer_low else rs[-3:]
            pts += [((b0 + b1) / 2, x, i) for x in rs]
        if len(pts) < 2: return []
        P = np.array(pts, float); tol = max(2.0, 0.005 * n_ac); lines = []
        for j in range(len(P)):
            for k in range(j + 1, len(P)):
                if P[j, 2] == P[k, 2]: continue
                sl = (P[k, 1] - P[j, 1]) / (P[k, 0] - P[j, 0])
                if abs(sl) > 0.12: continue
                inl = np.abs(P[:, 1] - (P[j, 1] + sl * (P[:, 0] - P[j, 0]))) < tol
                sup = len(set(P[inl, 2]))
                if sup < 0.6 * NB: continue
                f = np.polyfit(P[inl, 0], P[inl, 1], 1)
                if not any(abs(np.polyval(f, n_al / 2) - np.polyval(g_, n_al / 2)) < tol for g_, _ in lines): lines.append((f, sup))
        # a rule seen along (nearly) the whole side; the outermost of those first
        top = max((sup for _, sup in lines), default=0)
        lines = sorted((f for f, sup in lines if sup >= top - 2), key=lambda f: np.polyval(f, n_al / 2), reverse=not outer_low)
        return lines

    def paper_out(f, vertical, sign):
        """grey just outside the line (sign: -1 = towards lower coordinates) vs just inside"""
        t = np.linspace(0.1, 0.9, 30) * (H if vertical else W)
        o = sign * 0.02 * (W if vertical else H)
        def at(dd):
            c = np.polyval(f, t) + dd
            xs, ys = (c, t) if vertical else (t, c)
            ok = (xs >= 0) & (xs < W) & (ys >= 0) & (ys < H)
            return np.median(gr[ys[ok].astype(int), xs[ok].astype(int)]) if ok.sum() > 10 else 0.0
        return at(o) >= 0.8 * max(1.0, at(-o))

    def pick(lines, vertical, sign):
        return next((f for f in lines if paper_out(f, vertical, sign)), None)
    L = pick(side(v, True, lo, 0.2, True), True, -1); R = pick(side(v, True, 0.8, 1 - lo, False), True, 1)
    T = pick(side(h, False, lo, 0.2, True), False, -1); B = pick(side(h, False, 0.72, 1 - lo, False), False, 1)
    if any(f is None for f in (L, R, T, B)): return None
    def X(fh, fv):
        x = W / 2
        for _ in range(20): y = np.polyval(fh, x); x = np.polyval(fv, y)
        return [x, y]
    Q = np.float32([X(T, L), X(T, R), X(B, R), X(B, L)])
    return Q if cv2.contourArea(Q) > 0.45 * H * W else None


def _columns(b, bl, x0, y0, x1, y1):
    """column count from vertical rules (dividers) or white gutters inside [x0,x1]x[y0,y1]
    (b: ink map, bl: ink incl. faint grey, for printed rules) -> (cols, how, positions as fractions of the width)"""
    Wd = x1 - x0; Hd = y1 - y0
    if Wd < 100 or Hd < 100: return None, '', []
    sub = b[y0:y1, x0:x1]
    # vertical strokes longer than a text line, spread sideways so a curved / slanted rule (photo of a
    # bent sheet) stays in one band; share of the height they cover per x
    vl = cv2.morphologyEx(bl[y0:y1, x0:x1], cv2.MORPH_CLOSE, np.ones((7, 1), np.uint8))
    v = __import__('morph').open_line(vl, max(15, int(0.03 * Hd)), 0)
    k = max(3, int(0.008 * Wd)) * 2 + 1
    cov = cv2.dilate(v, np.ones((1, k), np.uint8)).mean(0)
    us = []
    for a, c in _runs(cov > 0.3):
        u = (a + c) / 2 / Wd
        if 0.05 < u < 0.95 and c - a < 0.06 * Wd: us.append(float(u))
    def near(t, tol=0.07): return any(abs(u - t) < tol for u in us)
    if near(1 / 3) and near(2 / 3): return 3, 'rules', us
    if near(0.5, 0.09): return 2, 'rules', us
    # white gutters through the text (no printed rules): the body band, header and footer left out
    yb0, yb1 = int(0.15 * Hd), int(0.92 * Hd)
    band = sub[yb0:yb1]
    if band.sum() < 2000: return None, '', us
    rowsink = band.any(1)
    prof = band[rowsink].mean(0) if rowsink.any() else band.mean(0)    # share of text rows with ink, per x
    prof = np.convolve(prof, np.ones(5) / 5, 'same')
    gaps = [(a, c) for a, c in _runs(prof < 0.012) if c - a >= 0.012 * Wd and 0.08 < (a + c) / 2 / Wd < 0.92]
    if len(gaps) > 4: return None, '', us                # sparse page: no reliable gutters
    w = int(0.06 * Wd)
    gu = [float((a + c) / 2 / Wd) for a, c in gaps          # text on both sides of the gutter
          if prof[max(0, a - w):a].mean() > 0.06 and prof[c:c + w].mean() > 0.06]
    def gnear(t, tol): return any(abs(u - t) < tol for u in gu)
    if gnear(1 / 3, 0.06) and gnear(2 / 3, 0.06): return 3, 'gutters', gu
    if gnear(0.5, 0.08): return 2, 'gutters', gu
    # one column: text rows run across the middle of the text area
    rows = [(a, c) for a, c in _runs(band.sum(1) > max(3, 0.01 * Wd)) if c - a >= 3]
    if len(rows) >= 6:
        mid = band[:, int(0.46 * Wd):int(0.54 * Wd)]
        cross = sum(mid[a:c].any() for a, c in rows) / len(rows)
        if cross >= 0.25: return 1, 'text', gu
    return None, '', gu


def _text_height(b, x0, y0, x1, y1, divs):
    """typical text row height (px) inside the columns of [x0,x1]x[y0,y1] (long rules removed)"""
    Wd = x1 - x0
    sub = b[y0:y1, x0:x1].copy()
    sub &= ~__import__('morph').open_line(sub, max(30, int(0.08 * Wd)), 1)
    sub &= ~__import__('morph').open_line(sub, 40, 0)
    edges = [0.0] + sorted(divs) + [1.0]
    hs = []
    for a, c in zip(edges[:-1], edges[1:]):
        xa, xc = int((a + 0.02) * Wd), int((c - 0.02) * Wd)
        if xc - xa < 60: continue
        strip = sub[:, xa:xc]
        cnt = strip.sum(1)
        rows = cnt > max(3, 0.02 * (xc - xa))
        for s, e in _runs(rows):
            h = e - s
            if 0.006 * Wd <= h <= 0.035 * Wd and cnt[s:e].max() > 0.08 * (xc - xa): hs.append(h)
    if len(hs) < 8: return None, len(hs)
    hs = np.sort(np.array(hs, float))
    q = hs[len(hs) // 4: max(len(hs) // 4 + 1, 3 * len(hs) // 4)]     # middle half: sub-pixel typical height
    return float(q.mean()), len(hs)


def _shrink(imgs, Q, width):
    """images and quad scaled so that the quad is about `width` px wide (never enlarged)"""
    w = (np.linalg.norm(Q[1] - Q[0]) + np.linalg.norm(Q[2] - Q[3])) / 2
    s = min(1.0, width / max(w, 1))
    if s > 0.95: return imgs, Q
    return [cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) for im in imgs], np.float32(Q * s)


def analyse(path, pdf_page=False):
    """features of one source page"""
    import warp
    col, fs = _read(path)
    if col is None: return None
    g = cv2.cvtColor(col, cv2.COLOR_BGR2GRAY); H, W = g.shape
    out = dict(path=os.path.basename(path))
    if pdf_page:
        mm = (W / fs / PDF_DPI * 25.4, H / fs / PDF_DPI * 25.4)     # the page rendered at PDF_DPI
        for k, (pw, ph) in STD.items():
            if abs(mm[0] - pw) < 0.02 * pw and abs(mm[1] - ph) < 0.02 * ph: out['pdf_paper'] = k
        out['pdf_mm'] = [round(mm[0]), round(mm[1])]
    norm = _normalise(g, fs)
    # sheet and lighting: a flat scan has no background around the sheet and evenly bright paper
    pm = warp.paper_mask(g)
    loose = False
    if pm is None:
        pm = warp.paper_mask(g, loose=True); loose = pm is not None
    sheet = float((pm > 0).mean()) if pm is not None else 1.0
    s8 = 800 / max(H, W)
    gs = cv2.resize(g, None, fx=s8, fy=s8, interpolation=cv2.INTER_AREA)
    bg = cv2.GaussianBlur(cv2.dilate(gs, np.ones((7, 7), np.uint8)), (0, 0), 4)
    pms = cv2.resize(pm, (gs.shape[1], gs.shape[0]), interpolation=cv2.INTER_NEAREST) if pm is not None else None
    # paper brightness: the bright level of each cell of a 10 x 10 grid (text and small pictures do not
    # count; the sheet only, or the middle when no sheet edge is seen: scanner margins left out)
    h8, w8 = gs.shape
    if pms is not None and sheet < 0.97:
        x, y, w, h = cv2.boundingRect(pms); y0_, y1_, x0_, x1_ = y + h // 30, y + h - h // 30, x + w // 30, x + w - w // 30
    else: y0_, y1_, x0_, x1_ = h8 // 30, h8 - h8 // 30, w8 // 30, w8 - w8 // 30
    cells = []
    for i in range(10):
        for j in range(10):
            ya, yb = y0_ + (y1_ - y0_) * i // 10, y0_ + (y1_ - y0_) * (i + 1) // 10
            xa, xb = x0_ + (x1_ - x0_) * j // 10, x0_ + (x1_ - x0_) * (j + 1) // 10
            c = gs[ya:yb, xa:xb]
            if pms is not None and sheet < 0.97: c = c[pms[ya:yb, xa:xb] > 0]
            if c.size > 20: cells.append(float(np.percentile(c, 90)))
    p10, p50, p90 = (float(v) for v in np.percentile(cells, (10, 50, 90)))
    out.update(sheet=round(sheet, 3), light=[round(p10), round(p50), round(p90)])
    # a scanner (or a scanning app) gives white, evenly lit paper filling the image; a photo has a
    # background around the sheet, light falling off, or grey paper (the camera's exposure)
    flat = sheet >= 0.96 and p90 - p10 <= 20 and (p50 >= 236 or pdf_page and p50 >= 170)
    out['flat'] = bool(flat)
    M_, B_ = 60, 260                                  # canonical margin around the frame, room under it for the footer
    bs = (cv2.resize(norm, (gs.shape[1], gs.shape[0]), interpolation=cv2.INTER_AREA) < 150).astype(np.uint8)
    paper = pm if pm is not None else np.full_like(g, 255)          # the sheet (or the whole photo)
    # where text is counted: the sheet without its own edge (or the photo without its border)
    shm = (pms > 0).astype(np.uint8) if pms is not None else np.ones_like(bs)
    shm = cv2.erode(shm, np.ones((9, 9), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)

    def frame_ok(Q):
        """a frame quad (source px) that holds the page's text and has paper outside it -> canonical
        (normalised image with the frame WC px wide at (M_, M_), box) or None"""
        area = cv2.contourArea(Q)
        fm = np.zeros_like(bs); cv2.fillPoly(fm, [np.int32(np.round(Q * s8))], 1)
        fm = cv2.dilate(fm, np.ones((5, 5), np.uint8))
        share = float((bs & shm & fm).sum()) / max(1.0, float((bs & shm).sum()))
        out['frame_share'] = round(share, 3)
        if area < 0.25 * H * W or share < 0.8: return None
        if pm is not None and sheet < 0.97 and area < 0.55 * sheet * H * W: return None
        (ns, gq, pq), Qs = _shrink([norm, g, paper], Q, 1.1 * WC)
        asp = float(np.clip(_quad_aspect(Qs), 1.25, 1.65)); Hc = int(WC * asp)
        dst = np.float32([[M_, M_], [M_ + WC, M_], [M_ + WC, M_ + Hc], [M_, M_ + Hc]])
        Hm = cv2.getPerspectiveTransform(Qs, dst)
        # paper on both sides of the frame lines (not the sheet's own edge against the desk)
        gr = cv2.warpPerspective(gq, Hm, (WC + 2 * M_, Hc + M_ + B_), flags=cv2.INTER_LINEAR, borderValue=0)
        a, c = 8, 24
        sides = [(gr[M_ - c:M_ - a, M_:M_ + WC], gr[M_ + a:M_ + c, M_:M_ + WC]),
                 (gr[M_ + Hc + a:M_ + Hc + c, M_:M_ + WC], gr[M_ + Hc - c:M_ + Hc - a, M_:M_ + WC]),
                 (gr[M_:M_ + Hc, M_ - c:M_ - a], gr[M_:M_ + Hc, M_ + a:M_ + c]),
                 (gr[M_:M_ + Hc, M_ + WC + a:M_ + WC + c], gr[M_:M_ + Hc, M_ + WC - c:M_ + WC - a])]
        rat = [float(np.percentile(o, 70)) / max(1.0, float(np.percentile(i, 70))) for o, i in sides]
        out['frame_out'] = [round(r, 2) for r in rat]
        if sum(r < 0.8 for r in rat) >= 2: return None
        out['frame_aspect'] = round(asp, 3)
        size = (WC + 2 * M_, Hc + M_ + B_)
        nr_ = cv2.warpPerspective(ns, Hm, size, flags=cv2.INTER_LINEAR, borderValue=255)
        pr_ = cv2.warpPerspective(pq, Hm, size, flags=cv2.INTER_NEAREST, borderValue=0)
        return nr_, (M_, M_, M_ + WC, M_ + Hc), cv2.erode(pr_, np.ones((9, 9), np.uint8)) > 127

    # the sheet: its corners (a photo with the desk around it) -> the sheet rectified WC px wide
    SQ = None
    if pm is not None and sheet < 0.97:
        SQ = np.float32(warp.paper_corners(pm))
        if cv2.contourArea(SQ) < 0.2 * H * W: SQ = None
    if SQ is not None:
        (ns, gq), Qs = _shrink([norm, g], SQ, 1.1 * WC)
        asp = float(np.clip(_true_aspect(SQ, W, H), 1.1, 1.8)); Hc = int(WC * asp)
        if not loose: out['sheet_aspect'] = round(asp, 3); out['quad_aspect'] = round(_quad_aspect(SQ), 3)
        dst = np.float32([[0, 0], [WC, 0], [WC, Hc], [0, Hc]])
        Hs = cv2.getPerspectiveTransform(SQ, dst)                  # source px -> sheet px
        Hq = cv2.getPerspectiveTransform(Qs, dst)
        sn = cv2.warpPerspective(ns, Hq, (WC, Hc), flags=cv2.INTER_LINEAR, borderValue=255)
        sg = cv2.warpPerspective(gq, Hq, (WC, Hc), flags=cv2.INTER_LINEAR, borderValue=0)
    # printed frame: warp's own detectors, else long rules near the sheet's (or the photo's) edges
    res = None
    C = warp.frame_corners_hough(g, norm) or warp.frame_corners_robust(g, norm)
    if C is not None: res = frame_ok(np.float32(C))
    if res is None:
        if SQ is not None: L = _frame_lines(sn, sg, lo=0.012); Hb = Hs
        else:
            sc = min(1.0, 1.1 * WC / W)
            L = _frame_lines(cv2.resize(norm, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA),
                             cv2.resize(g, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA))
            Hb = np.diag([sc, sc, 1.0])
        if L is not None:
            Cs = cv2.perspectiveTransform(L.reshape(-1, 1, 2).astype(np.float64), np.linalg.inv(Hb)).reshape(-1, 2)
            res = frame_ok(np.float32(Cs))
            if res is not None: out['frame_how'] = 'lines'
    out['frame'] = res is not None
    if res is not None: nr, box, onpaper = res
    else:
        # canonical image without a frame: the sheet, or the deskewed flat page, WC px wide
        if SQ is not None: nr = sn
        else:
            if pm is not None and 0.5 < sheet < 0.97:         # dark scanner margins: the sheet only
                x, y, w, h = cv2.boundingRect(pm); norm = norm[y:y + h, x:x + w]
            s = 1.1 * WC / norm.shape[1]
            ns = cv2.resize(norm, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 0.95 else norm
            h_, w_ = ns.shape
            a = _skew(cv2.resize((ns < 150).astype(np.uint8) * 255, None, fx=0.7, fy=0.7, interpolation=cv2.INTER_AREA) > 60)
            ns = cv2.warpAffine(ns, cv2.getRotationMatrix2D((w_ / 2, h_ / 2), a, 1), (w_, h_), borderMode=cv2.BORDER_REPLICATE)
            out['sheet_aspect'] = round(h_ / w_, 3)
            nr = cv2.resize(ns, (WC, int(round(WC * h_ / w_))), interpolation=cv2.INTER_AREA)
        Hc = nr.shape[0]
        br = (nr < 150).astype(np.uint8)
        # text area = ink bounding box (rows / columns with some ink), page edges left out
        m = 0.02
        rs = br[:, int(m * WC):int((1 - m) * WC)].sum(1) > 2; cs = br[int(m * Hc):int((1 - m) * Hc)].sum(0) > 2
        ys, xs = np.where(rs)[0], np.where(cs)[0]
        if len(ys) < 10 or len(xs) < 10: return out
        box = (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1)
    br = (nr < 150).astype(np.uint8)
    cols, how, divs = _columns(br, (nr < 185).astype(np.uint8), *box)
    out.update(cols=cols, cols_how=how, divs=[round(u, 3) for u in divs])
    if cols and how == 'rules': dv = divs
    elif cols == 2: dv = [0.5]
    elif cols == 3: dv = [1 / 3, 2 / 3]
    else: dv = []
    th, nrow = _text_height(br, *box, [u for u in dv if 0.2 < u < 0.8])
    if th is not None: out['text_h'] = round(th / (box[2] - box[0]), 5)       # relative to frame / text width
    out['rows'] = nrow
    if res is not None:
        out['footer_ink'] = _footer_ink(br & onpaper, box)
    return out


def _footer_ink(br, box):
    """ink under the frame (canonical px, frame bottom at y=0, frame left at x=0), long rules removed;
    stored downsampled 2x as a list of (x, y) points"""
    x0, y0, x1, y1 = box
    z = br[y1 + 3:y1 + 120, max(0, x0 - 20):x1 + 20].copy()
    z &= ~__import__('morph').open_line(z, int(0.15 * (x1 - x0)), 1)
    nc, lab, st, _ = cv2.connectedComponentsWithStats(z)
    keep = np.zeros(nc, bool); keep[1:] = st[1:, 4] >= 3
    z = keep[lab]
    ys, xs = np.where(z)
    return dict(dx=x0 - max(0, x0 - 20), y=(y1 + 3) - y1, pts=np.stack([xs, ys], 1)[::2].tolist(), w=x1 - x0)


# ------------------------------------------------------------------ footer of a framed profile
def _footer_boxes(P):
    """footer elements of profile P as boxes in scan px relative to the frame's bottom-left corner"""
    fx0, fy0, fx1, fy1 = P.get('scan_frame') or (P.get('border') or {}).get('rect') or (0, 0, 1980, 2800)
    out = []
    for el in P.get('footer', []):
        t = el.get('t', 'text'); size = el.get('size', 30)
        txt = re.sub(r'\{(n|total)\}', '8', el.get('text', '')); txt = re.sub(r'\{\w+\}', '가나다라마바사아자차', txt)
        if t == 'text':
            w = el.get('w') or len(txt) * size * 0.85
            b = (el['x'], el['y'] - 0.6 * size, el['x'] + w, el['y'] + 0.6 * size)
        elif t == 'center':
            cx = (el.get('x0', 0) + el.get('x1', 1980)) / 2; w = len(txt) * size * 0.6
            b = (cx - w / 2, el['y'] - 0.6 * size, cx + w / 2, el['y'] + 0.6 * size)
        elif t == 'right':
            w = len(txt) * size * 0.85
            b = (el['x'] - w, el['y'] - 0.6 * size, el['x'], el['y'] + 0.6 * size)
        elif t == 'stamp': b = (el['x'], el['y'], el['x'] + 138, el['y'] + el['h'])
        elif t == 'hline': b = (el['x0'], el['y'] - 4, el['x1'], el['y'] + 4)
        elif t == 'rect': b = tuple(el['rect'])
        else: continue
        out.append((t, (b[0] - fx0, b[1] - fy1, b[2] - fx0, b[3] - fy1), fx1 - fx0))
    return out


def footer_match(pages, P):
    """how well the ink under the frames matches profile P's footer: F1 of (elements with ink,
    ink inside elements); None when P has no footer under its frame"""
    els = _footer_boxes(P)
    if not els: return None
    Fs = []
    for pg in pages:
        fi = pg.get('footer_ink')
        if not fi: continue
        s = fi['w'] / els[0][2]                          # scan px -> canonical px
        pts = np.array(fi['pts'], float).reshape(-1, 2)
        X = pts[:, 0] - fi['dx']; Y = pts[:, 1] + fi['y']
        zone = (Y > 6) & (Y < 150 * s)
        X, Y = X[zone], Y[zone]
        inz = [(t, b) for t, b, _ in els if b[3] * s > 6 and b[1] * s < 150 * s]
        if not inz: Fs.append(0.0); continue
        if len(X) < 15:                                  # nothing printed under the frame
            Fs.append(0.0); continue
        pad = 14 * s; hit_any = np.zeros(len(X), bool); found = 0
        for t, b in inz:
            h = (X >= b[0] * s - pad) & (X <= b[2] * s + pad) & (Y >= b[1] * s - pad) & (Y <= b[3] * s + pad)
            hit_any |= h
            area = max(1.0, (b[2] - b[0] + 2 * 14) * (b[3] - b[1] + 2 * 14) * s * s)
            if h.sum() * 2 > 0.02 * area: found += 1      # points are every 2nd ink pixel
        R = found / len(inz); Pr = hit_any.mean()
        Fs.append(0.0 if R + Pr == 0 else 2 * R * Pr / (R + Pr))
    return float(np.median(Fs)) if Fs else None              # one page with a misplaced frame does not count


# ------------------------------------------------------------------ the whole exam
def sample(paths):
    n = len(paths)
    if n <= SAMPLE: return list(range(n))
    hi = n - 1 if n > 2 else n                              # the last page is often an answer sheet / blank
    return sorted(set(int(round(i * (hi - 1) / (SAMPLE - 1))) for i in range(SAMPLE)))


def decide(pages, profiles):
    """(profile name, reason, scores, extra) from the page features"""
    pages = [p for p in pages if p]
    if not pages: return None, '페이지를 읽지 못함', {}, {}
    n = len(pages)
    fr = sum(p['frame'] for p in pages) / n
    flat = sum(p['flat'] for p in pages) / n
    cv = {}
    for p in pages:
        if p.get('cols'): cv[p['cols']] = cv.get(p['cols'], 0) + (1.5 if p.get('cols_how') == 'rules' else 1)
    cols = max(cv, key=lambda k: (cv[k], k == 2)) if cv else None
    cconf = cv[cols] / sum(cv.values()) if cols else 0
    # paper: PDF page size, else the sheet's aspect (Letter vs A/B series)
    pp = [p['pdf_paper'] for p in pages if p.get('pdf_paper')]
    paper = max(set(pp), key=pp.count) if pp else None
    def vote(p):
        """US Letter (True) / A or B series (False) / can't tell (None) from the sheet's aspect"""
        a, q = p.get('sheet_aspect'), p.get('quad_aspect')
        if not a or p.get('frame'): return None
        if q is None:                                        # flat page: the aspect as it is
            return True if 1.26 <= a <= 1.33 else False if 1.38 <= a <= 1.46 else None
        # photo: perspective removed, and the photo's own outline must not say otherwise
        if 1.24 <= a <= 1.335 and q < 1.36: return True
        if 1.37 <= a <= 1.48 or q > 1.38: return False
        return None
    letter = None
    if paper: letter = paper in ('Letter',)
    else:
        vs = [v for v in map(vote, pages) if v is not None]
        if len(vs) * 2 >= n and vs: letter = sum(vs) * 2 > len(vs)
    # A4 vs B4 for framed pages: text row height / frame width (A4 ~ 10 pt: >= 0.0172, B4: <= 0.0150)
    ths = [p['text_h'] for p in pages if p.get('frame') and p.get('text_h')]
    th = float(np.median(ths)) if ths else None
    if paper in ('B4', '8절'): b4 = 1.0
    elif paper == 'A4': b4 = -1.0
    # text rows ~0.95 em high: B4 at 10-11 pt measures 1.4-1.65 % of the frame width, A4 at 10 pt about 1.8 %;
    # A4 at 9 pt is as small as B4 at 11 pt, so only clearly larger text says A4 (framed school exams are mostly B4)
    elif th is not None: b4 = float(np.clip((0.0172 - th) / 0.0010, -1, 1)) + 0.3
    else: b4 = 0.3
    b4 = float(np.clip(b4, -1, 1))
    scores = {}; foot = {}
    for name, P in profiles.items():
        framed = bool(P.get('border')) or P.get('anchor') == 'frame'
        pc = int(P.get('columns', 2)); ppaper = P.get('paper', 'B4')
        s = 4 * ((2 * fr - 1) if framed else (1 - 2 * fr))
        if not framed: s += 1.5 * ((2 * flat - 1) if P.get('anchor') == 'scan' else (1 - 2 * flat))
        if cols: s += 3 * cconf * (1 if pc == cols else -1)
        if letter is not None: s += 2 * (1 if (ppaper == 'Letter') == letter else -1)
        if framed:
            s += 1.0 * (b4 if ppaper == 'B4' else -b4)
            fm = footer_match(pages, P) if fr >= 0.5 else None
            foot[name] = fm
            if fm is not None: s += 4 * fm
            if P.get('school'): s -= 2.5                        # a school's own format: its footer must match clearly
        scores[name] = round(s, 2)
    best = max(scores, key=lambda k: (scores[k], -len(profiles[k].get('school', '')), k == 'a4-2col'))
    # reason
    P = profiles[best]; R = []
    nf = sum(p['frame'] for p in pages)
    if nf * 2 >= n: R.append(f'인쇄 테두리 {nf}/{n}쪽')
    else: R.append('인쇄 테두리 없음' + (f' ({nf}/{n}쪽만)' if nf else ''))
    R.append('스캔/PDF' if flat >= 0.5 else '사진')
    if cols:
        hows = {p.get('cols_how') for p in pages if p.get('cols') == cols}
        R.append(f'{cols}단' + (' 구분선' if 'rules' in hows else ' (여백)' if 'gutters' in hows else ''))
    if paper: R.append(f'PDF 용지 {paper}')
    elif letter: R.append('US Letter 비율')
    if P.get('border') and th is not None and not paper: R.append(f'글자 높이 {th * 100:.2f}% → {"B4" if b4 > 0 else "A4"}')
    if foot.get(best) is not None and P.get('school'): R.append(f'하단 양식 일치 {foot[best]:.2f}')
    extra = dict(pages=len(pages), frame=round(fr, 2), flat=round(flat, 2), cols=cols, paper=paper,
                 letter=letter, text_h=None if th is None else round(th, 5),
                 footer={k: (None if v is None else round(v, 2)) for k, v in foot.items()})
    return best, ', '.join(R), scores, extra


def detect():
    """(profile, reason, scores, features) for the exam in $EXAM, or None without source pages"""
    import warp
    paths = warp.sources()
    if not paths: return None
    pdfs = {p for p in paths if os.sep + '.pdf' + os.sep in p or '/.pdf/' in p}
    idx = sample(paths)
    feats = []
    for i in idx:
        try: feats.append(analyse(paths[i], paths[i] in pdfs))
        except Exception as e:
            if os.environ.get('DETECT_DEBUG'): import traceback; traceback.print_exc()
            feats.append(None)
    profiles = _profiles(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    best, reason, scores, extra = decide(feats, profiles)
    if os.environ.get('DETECT_DEBUG'):
        for i, f in zip(idx, feats):
            print('  page', i + 1, json.dumps({k: v for k, v in (f or {}).items() if k != 'footer_ink'}, ensure_ascii=False))
        print('  ', json.dumps(extra, ensure_ascii=False))
        print('  ', sorted(scores.items(), key=lambda kv: -kv[1])[:5])
    return best, reason, scores, extra


def main():
    E = os.environ['EXAM']
    p = E + '/config.json'
    cfg = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}
    if '--auto' in sys.argv[1:] and not cfg.get('profile_auto'): return 0
    r = detect()
    if r is None:
        print('양식 자동 선택: 원본(사진/스캔/PDF)이 없어 판단 못함'); return 1
    best, reason, scores, extra = r
    cfg = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}
    if best is None:
        best = cfg.get('profile') or 'a4-2col'; reason = '판단 근거 부족 → 기본 양식 유지'
    cfg['profile'] = best
    cfg['profile_detected'] = dict(profile=best, reason=reason, scores=scores, features=extra)
    cfg['profile_auto'] = False
    # a school's own format: its school name for the footer, unless the exam already names one
    import geom
    school = geom.load_profile(best).get('school')
    tmpl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'template', 'config.json')
    placeholder = json.load(open(tmpl, encoding='utf-8')).get('school') if os.path.exists(tmpl) else None
    if school and cfg.get('school') in (None, '', placeholder): cfg['school'] = school
    json.dump(cfg, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'양식 자동 선택: {label(best)} ({best}) — {reason}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
