"""Opening of a 0/1 image with a 1-pixel-thick line (cv2.morphologyEx(b, MORPH_OPEN, rect (k,1) or (1,k))),
the same result as OpenCV (same window placement and border rules), in a few passes whatever k is
(van Herk / Gil-Werman running min/max).  In the browser OpenCV's line morphology is slow (no SIMD);
natively cv2 is used.   open_line(b, k, axis): axis 1 = horizontal (k,1), axis 0 = vertical (1,k)."""
import sys
import numpy as np

WEB = sys.platform == 'emscripten'


def _run(x, k, a, op, fill):
    """op-running window [i-a, i-a+k-1] along the last axis of x (outside = fill)"""
    n = x.shape[-1]
    left, right = a, k - 1 - a
    nb = -(-(n + left + right) // k)
    pad = np.full(x.shape[:-1] + (nb * k,), fill, x.dtype)
    pad[..., left:left + n] = x
    B = pad.reshape(x.shape[:-1] + (nb, k))
    acc = np.maximum if op == 'max' else np.minimum
    pre = acc.accumulate(B, axis=-1).reshape(pad.shape)                     # from each block start
    suf = acc.accumulate(B[..., ::-1], axis=-1)[..., ::-1].reshape(pad.shape)   # to each block end
    # window [j, j+k-1] in padded coords (j = i): suffix of j's block and prefix up to j+k-1
    out = acc(suf[..., 0:n], pre[..., k - 1:k - 1 + n])
    return out


def open_line(b, k, axis):
    if not WEB:
        import cv2
        ker = (k, 1) if axis == 1 else (1, k)
        return cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, ker))
    x = b if axis == 1 else b.T
    a = k // 2
    hi = True if x.dtype == bool else (np.iinfo(x.dtype).max if x.dtype.kind in 'ui' else np.inf)
    lo = False if x.dtype == bool else (np.iinfo(x.dtype).min if x.dtype.kind in 'ui' else -np.inf)
    e = _run(x, k, a, 'min', hi)                    # erosion: outside counts as +inf (OpenCV's default border)
    d = _run(e, k, a, 'max', lo)                    # dilation: outside counts as -inf
    return np.ascontiguousarray(d if axis == 1 else d.T)
