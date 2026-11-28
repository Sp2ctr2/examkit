"""Synthetic 'phone photo' of a page, for self-tests.

photograph(page_bgr, seed) -> (photo_bgr, pencil_boxes)
  * pencil marks (circles, ticks, scribbles, numbers) drawn on the page first; their
    page-pixel boxes are returned so a test can mask them like a human would
  * paper curl (smooth displacement), perspective, darker textured background,
    uneven lighting, blur, sensor noise, JPEG.
align_error(a, b) -> per-patch residual shift (px) between two page images
"""
import cv2, numpy as np


def pencil(img, rng, n=12):
    """pencil marks in empty paper areas (a mark over printed text would be masked together with it)"""
    H, W = img.shape[:2]; boxes = []
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    occ = cv2.dilate((g < 200).astype(np.uint8), np.ones((15, 15), np.uint8))
    for _ in range(n):
        for _try in range(200):
            x = int(rng.uniform(0.1, 0.85) * W); y = int(rng.uniform(0.08, 0.9) * H)
            if not occ[max(0, y - 45):y + 30, max(0, x - 40):x + 230].any(): break
        c = int(rng.uniform(60, 110)); col = (c, c, c + 8); t = int(rng.integers(2, 4))
        k = rng.integers(0, 4)
        if k == 0:
            r = int(rng.uniform(18, 30)); cv2.ellipse(img, (x, y), (r + 6, r), rng.uniform(0, 30), 20, 340, col, t)
            boxes.append((x - r - 12, y - r - 8, x + r + 12, y + r + 8))
        elif k == 1:
            p = np.array([[x, y], [x + 14, y + 18], [x + 44, y - 26]], np.int32); cv2.polylines(img, [p], False, col, t)
            boxes.append((x - 6, y - 32, x + 50, y + 24))
        elif k == 2:
            xs = np.linspace(x, x + rng.uniform(80, 220), 30); ys = y + 10 * np.sin(np.linspace(0, rng.uniform(6, 14), 30))
            cv2.polylines(img, [np.stack([xs, ys], 1).astype(np.int32)], False, col, t)
            boxes.append((x - 6, y - 16, int(xs[-1]) + 6, y + 16))
        else:
            s = f'<{rng.integers(1, 6)}>'
            cv2.putText(img, s, (x, y), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.6, col, t)
            boxes.append((x - 6, y - 40, x + 110, y + 14))
    return boxes


def photograph(page, seed=0, hand=True, curl=10.0, out_long=3000, tilt=0.05):
    rng = np.random.default_rng(seed)
    page = page.copy(); H, W = page.shape[:2]
    boxes = pencil(page, rng) if hand else []
    # paper curl: smooth vertical + horizontal displacement
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    a1, a2 = rng.uniform(0.5, 1.0) * curl, rng.uniform(0.3, 0.7) * curl
    dy = a1 * np.sin(np.pi * xx / W + rng.uniform(0, 1)) * np.sin(np.pi * yy / H)
    dx = a2 * np.sin(2 * np.pi * yy / H + rng.uniform(0, 3)) * np.sin(np.pi * xx / W)
    page = cv2.remap(page, xx + dx, yy + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    # canvas + perspective
    s = out_long / (H * 1.22); CH, CW = int(H * s * 1.22), int(W * s * 1.3)
    bg = np.empty((CH, CW, 3), np.float32); base = np.array([rng.uniform(80, 120), rng.uniform(110, 140), rng.uniform(140, 170)])
    tex = cv2.GaussianBlur(rng.normal(0, 18, (CH // 8, CW // 8)).astype(np.float32), (0, 0), 3)
    bg[:] = base; bg += cv2.resize(tex, (CW, CH))[..., None]
    pw, ph = W * s, H * s; ox, oy = (CW - pw) / 2, (CH - ph) / 2
    dst = np.float32([[ox, oy], [ox + pw, oy], [ox + pw, oy + ph], [ox, oy + ph]])
    dst += rng.uniform(-tilt, tilt, (4, 2)).astype(np.float32) * np.float32([pw, ph])
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [W, 0], [W, H], [0, H]]), dst)
    warped = cv2.warpPerspective(page, M, (CW, CH), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.full((H, W), 255, np.uint8), M, (CW, CH))
    mask = cv2.GaussianBlur(mask, (0, 0), 1.0)[..., None] / 255.0
    img = bg * (1 - mask) + warped.astype(np.float32) * mask
    # lighting gradient + soft shadow, blur, noise, jpeg
    gy, gx = np.mgrid[0:CH, 0:CW].astype(np.float32)
    light = 0.82 + 0.18 * (gx / CW * rng.uniform(0.3, 1) + gy / CH * rng.uniform(0, 0.6))
    img *= light[..., None]
    img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.7, 1.1))
    img += rng.normal(0, 3.5, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR), boxes


def strip_rules(g):
    """remove long horizontal / vertical rules (box borders, dividers): text-only image"""
    b = (g < 160).astype(np.uint8)
    v = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 60)))
    h = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (90, 1)))
    out = g.copy(); out[cv2.dilate(v | h, np.ones((5, 5), np.uint8)) > 0] = 255
    return out


def align_error(a, b, step=220, win=180, text_only=False):
    """median / p95 residual shift (px) between grey images a (truth) and b (recovered)"""
    if text_only: a, b = strip_rules(a), strip_rules(b)
    H, W = a.shape; out = []
    for y in range(step, H - step, step):
        for x in range(step, W - step, step):
            pa = a[y - win // 2:y + win // 2, x - win // 2:x + win // 2].astype(np.float32)
            pb = b[y - win // 2:y + win // 2, x - win // 2:x + win // 2].astype(np.float32)
            if pa.std() < 12 or pb.std() < 12: continue
            (sx, sy), r = cv2.phaseCorrelate(pa, pb)
            if r > 0.15: out.append(np.hypot(sx, sy))
    if not out: return None
    out = np.array(out); return float(np.median(out)), float(np.percentile(out, 95)), len(out)
