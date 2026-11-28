"""Scanner-app style clean-up of a straightened page photo (for viewing and for OCR input):
shadow / uneven light flattened, paper made white, everything outside the sheet (desk, shadow band under
the paper) cleared, ink contrast restored with its colour kept.

    python3 enhance.py in.png out.png        (also used by the UI server for the '보정' view)
"""
import sys, cv2, numpy as np


def background(ch, k):
    """paper brightness without the print: grey closing (removes dark strokes) on a reduced image"""
    s = 0.25
    sm = cv2.resize(ch, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    kk = max(3, int(k * s) | 1)
    bg = cv2.morphologyEx(sm, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kk, kk)))
    bg = cv2.medianBlur(bg, max(3, (kk * 2) | 1))
    return cv2.resize(bg, (ch.shape[1], ch.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.float32)


def _edge_cut(D):
    """rows (per column) beyond the sheet's bottom edge.  D = how unlike paper each pixel is (0 = paper).
    In the last 18 % of the page the edge is the first sharp step from paper (above) to not-paper (below);
    a gradual shadow is not a step and is never cut"""
    h, w = D.shape; k = 3; y0 = int(h * 0.82)
    up = D[y0 - k:h - 2 * k]; dn = D[y0 + k:h]
    n = min(len(up), len(dn)); up, dn = up[:n], dn[:n]
    hit = (up < 0.16) & (dn - up > 0.13)
    best = hit.argmax(0); ok = hit.any(0)
    cut = np.full(w, h)
    if ok.mean() < 0.35: return cut                     # no clear edge along most of the width: leave the page alone
    ys = np.where(ok, best + y0, -1).astype(float)
    xs = np.arange(w); good = ys >= 0
    ys = np.interp(xs, xs[good], ys[good])
    ys = cv2.medianBlur(ys.astype(np.float32).reshape(1, -1), 5).ravel() if w >= 5 else ys
    return np.clip(ys.astype(int) + 1, y0, h)


def sheet_mask(img):
    """area outside the sheet: beyond a sharp paper edge near any side of the page (desk, stacked sheets,
    the shadow band under the paper)"""
    if img.ndim == 2: img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    H, W = img.shape[:2]
    s = 700 / max(H, W); sm = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    sm = cv2.morphologyEx(sm, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))       # print removed, desk kept
    lab = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB).astype(np.float32)
    h, w = lab.shape[:2]; ref = np.median(lab[h // 4:3 * h // 4, w // 4:3 * w // 4].reshape(-1, 3), 0)
    D = np.maximum((ref[0] - lab[..., 0]) / max(ref[0], 1), np.hypot(lab[..., 1] - ref[1], lab[..., 2] - ref[2]) / 40)
    D[sm.min(2) >= 250] = 1.0                          # white fill beyond the photo
    D = cv2.GaussianBlur(D, (3, 3), 0)
    m = np.ones((h, w), bool)
    for k in range(4):                                  # bottom, right, top, left via rotation
        r = np.rot90(D, k); c = _edge_cut(r)
        cut = np.arange(r.shape[0])[:, None] >= c[None, :]
        m &= ~np.rot90(cut, -k)
    return cv2.resize(m.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST).astype(bool)


def enhance(img, text_h=40):
    """BGR (or grey) page -> cleaned page of the same size"""
    col = img.ndim == 3
    chans = cv2.split(img) if col else [img]
    k = int(text_h * 2.2)
    bgs = [background(c, k) for c in chans]
    out = [np.clip(c.astype(np.float32) / np.maximum(b, 1) * 255.0, 0, 255) for c, b in zip(chans, bgs)]
    o = cv2.merge(out) if col else out[0]
    # levels: paper -> 255, ink darkened (gamma on the dark side), colour kept
    lo = float(np.percentile(o, 0.5)); hi = 238.0
    o = np.clip((o - lo) / max(1.0, hi - lo), 0, 1) ** 1.35 * 255
    o = o.astype(np.uint8)
    m = sheet_mask(img)
    if m is not None: o[~m] = 255
    return o


if __name__ == '__main__':
    im = cv2.imread(sys.argv[1], cv2.IMREAD_UNCHANGED)
    cv2.imwrite(sys.argv[2], enhance(im))
