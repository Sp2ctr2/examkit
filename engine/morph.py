"""Opening of a 0/1 image with a 1-pixel-thick line (cv2.morphologyEx(b, MORPH_OPEN, rect (k,1) or (1,k))),
the same result as OpenCV (same window placement and border rules), in a few passes whatever k is
(van Herk / Gil-Werman running min/max).  In the browser OpenCV's line morphology is slow (no SIMD);
natively cv2 is used.   open_line(b, k, axis): axis 1 = horizontal (k,1), axis 0 = vertical (1,k).
A 0/1 image is packed 8 pixels to a byte across the line direction first (np.packbits): the running
min / max become bitwise AND / OR on 8x less data, bit for bit the same result."""
import sys
import numpy as np

WEB = sys.platform == 'emscripten'


def _run(x, k, a, op, fill, axis=-1):
    """op-running window [i-a, i-a+k-1] along `axis` (0 or -1) of 2-D x (outside = fill)"""
    if axis == 0:
        n = x.shape[0]; left, right = a, k - 1 - a
        nb = -(-(n + left + right) // k)
        pad = np.full((nb * k,) + x.shape[1:], fill, x.dtype)
        pad[left:left + n] = x
        B = pad.reshape((nb, k) + x.shape[1:])
        pre = op.accumulate(B, axis=1).reshape(pad.shape)
        suf = op.accumulate(B[:, ::-1], axis=1)[:, ::-1].reshape(pad.shape)
        return op(suf[0:n], pre[k - 1:k - 1 + n])
    n = x.shape[-1]
    left, right = a, k - 1 - a
    nb = -(-(n + left + right) // k)
    pad = np.full(x.shape[:-1] + (nb * k,), fill, x.dtype)
    pad[..., left:left + n] = x
    B = pad.reshape(x.shape[:-1] + (nb, k))
    pre = op.accumulate(B, axis=-1).reshape(pad.shape)                     # from each block start
    suf = op.accumulate(B[..., ::-1], axis=-1)[..., ::-1].reshape(pad.shape)   # to each block end
    # window [j, j+k-1] in padded coords (j = i): suffix of j's block and prefix up to j+k-1
    return op(suf[..., 0:n], pre[..., k - 1:k - 1 + n])


_GK = {}


def gauss8(img, sigma):
    """cv2.GaussianBlur(img, (0, 0), sigma) of a grey uint8 image, exactly.  OpenCV blurs 8-bit images in
    fixed point with an integer kernel (8 fractional bits, summing to 256 per direction); the same integer
    sums in float32 by cv2.sepFilter2D (all below 2^24: exact in any order) are faster in the browser.
    The kernel is read from OpenCV itself (the response to one bright pixel)."""
    import cv2
    if not WEB or img.dtype != np.uint8 or img.ndim != 2: return cv2.GaussianBlur(img, (0, 0), sigma)
    k = _GK.get(sigma)
    if k is None:
        n = int(round(sigma * 6 + 1)) | 1                 # OpenCV's kernel size for 8-bit images
        imp = np.zeros((1, 3 * n), np.uint8); imp[0, 3 * n // 2] = 255
        r = cv2.GaussianBlur(imp, (0, 0), sigma)[0].astype(np.float32)
        c = r[3 * n // 2 - n // 2:3 * n // 2 + n // 2 + 1]
        k = _GK[sigma] = c if c.sum() == 256 and c.max() <= 128 and r.sum() == 256 else False
    if k is False: return cv2.GaussianBlur(img, (0, 0), sigma)
    v = cv2.sepFilter2D(img, cv2.CV_32F, k, k, borderType=cv2.BORDER_REFLECT_101)
    return np.floor((v + 32768.0) * (1.0 / 65536)).astype(np.uint8)


def open_line(b, k, axis):
    if not WEB:
        import cv2
        ker = (k, 1) if axis == 1 else (1, k)
        return cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, ker))
    a = k // 2
    if b.ndim == 2 and (b.dtype == bool or (b.dtype == np.uint8 and b.size and b.max() <= 1)):
        # 0/1: 8 pixels per byte across the line, erosion = AND (outside counts as set, as OpenCV's erosion
        # border), dilation = OR; the line runs along axis 0 (vertical) or 1 (horizontal) of the packed array
        pa = 1 - axis
        P = np.packbits(b, axis=pa)
        ra = 0 if axis == 0 else -1
        d = _run(_run(P, k, a, np.bitwise_and, 0xFF, ra), k, a, np.bitwise_or, 0, ra)
        d = np.unpackbits(d, axis=pa, count=b.shape[pa])
        return d.astype(bool) if b.dtype == bool else d
    x = b if axis == 1 else b.T
    hi = True if x.dtype == bool else (np.iinfo(x.dtype).max if x.dtype.kind in 'ui' else np.inf)
    lo = False if x.dtype == bool else (np.iinfo(x.dtype).min if x.dtype.kind in 'ui' else -np.inf)
    e = _run(x, k, a, np.minimum, hi)                   # erosion: outside counts as +inf (OpenCV's default border)
    d = _run(e, k, a, np.maximum, lo)                   # dilation: outside counts as -inf
    return np.ascontiguousarray(d if axis == 1 else d.T)
