"""Korean syllable n-gram model: picks between the recogniser's own alternatives for a syllable it was
unsure of (문향/문항, 디를/다를, 비랍니다/바랍니다) — never a syllable the model did not offer.

Data: kolm.npz (made by kolm_build.py) = counts of Hangul syllables, syllable pairs and triples (word
boundaries included) in Korean Wikipedia text — CC BY-SA 4.0, https://ko.wikipedia.org (statistics of the
text, same licence).  ~1.6 MB, loaded once (numpy only: works in the browser).
"""
import os, numpy as np

_M = {}
P = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kolm.npz')


def available():
    return os.path.exists(P)


def _load():
    if _M: return _M
    z = np.load(P)
    syl = str(z['syl']); V = len(syl)
    _M.update(idx={c: i for i, c in enumerate(syl)}, V=V, uni=z['uni'].astype(np.float64) / 8,
              bk=z['bk'].astype(np.int64), bv=z['bv'].astype(np.float64) / 8,
              tk=z['tk'].astype(np.int64), tv=z['tv'].astype(np.float64) / 8, N=float(np.log2(float(z['total'][0]))))
    return _M


def _get(keys, vals, k):
    i = int(np.searchsorted(keys, k))
    return vals[i] if i < len(keys) and keys[i] == k else None


def logp(s, pad=True):
    """log2 probability of a syllable string (non-Hangul = word boundary), stupid back-off; pad=False: the
    string is a piece of running text (no word boundary assumed at its ends)"""
    M = _load(); idx = M['idx']; V = M['V']
    ids = [idx.get(c, -1) if '가' <= c <= '힣' else idx.get(' ', -2) for c in ((' ' + s + ' ') if pad else s)]
    ids = [-3, -3] + ids if not pad else ids
    tot = 0.0
    for k in range(2, len(ids)):
        a, b, c = ids[k - 2], ids[k - 1], ids[k]
        if c < 0: tot += -16.0; continue                       # a syllable never seen
        lp = None
        if a >= 0 and b >= 0:
            t = _get(M['tk'], M['tv'], (a * V + b) * V + c); ab = _get(M['bk'], M['bv'], a * V + b)
            if t is not None and ab is not None: lp = t - ab
        if lp is None and b >= 0:
            t = _get(M['bk'], M['bv'], b * V + c)
            if t is not None: lp = t - M['uni'][b] - 1.3
        if lp is None: lp = M['uni'][c] - M['N'] - 2.6
        tot += lp
    return tot


def pair(a, b):
    """log2 count of the syllable pair ab (None: never seen)"""
    M = _load(); i, j = M['idx'].get(a), M['idx'].get(b)
    if i is None or j is None: return None
    return _get(M['bk'], M['bv'], i * M['V'] + j)
