"""Results computed from one file (a scan), kept across runs while the file is unchanged.

Only in the browser: there every step runs in one Python, so e.g. the ink map of a scan that all.py
needs six times per build is computed once.  Natively each step is a new process and this does nothing.
cached(tag, path, fn) -> fn() or the earlier result for the same file (same mtime and size).  Callers
must not modify the result in place (copy first).  At most LIMIT bytes are kept, least recently used
dropped first."""
import os, sys

LIMIT = 160 << 20


def cached(tag, path, fn):
    ek = sys.modules.get('_ekweb')
    if ek is None: return fn()
    M = ek.__dict__.setdefault('MEMO', {})
    try: st = os.stat(path)
    except OSError: return fn()
    key = (tag, path)
    hit = M.get(key)
    if hit is not None and hit[0] == (st.st_mtime_ns, st.st_size):
        M[key] = M.pop(key)                      # most recently used last
        return hit[1]
    v = fn()
    M.pop(key, None); M[key] = ((st.st_mtime_ns, st.st_size), v)
    limit = int(os.environ.get('EK_MEMO_MB', LIMIT >> 20)) << 20      # phones: smaller (set by web/worker.js)
    size = lambda x: getattr(x, 'nbytes', 0) if not isinstance(x, tuple) else sum(getattr(y, 'nbytes', 0) for y in x)
    total = sum(size(e[1]) for e in M.values())
    while total > limit and len(M) > 1:
        k0 = next(iter(M)); total -= size(M.pop(k0)[1])
    return v


def imread(path, flags=0):
    """cv2.imread(path, flags) (default grey), decoded once while the file is unchanged (browser); the
    result is shared: do not modify it in place"""
    import cv2
    return cached(f'imread{flags}', path, lambda: cv2.imread(path, flags))
