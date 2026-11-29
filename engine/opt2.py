"""Find, per line, letter-spacing, word-spacing and absolute left x that make the
rendered glyph columns coincide with the original scan's glyph columns.
Uses raw (ls=0, ws=0) render r*.png + chars.json. Writes place.json.

Speed: the template of each candidate spacing is built with one bincount (exact: the glyph
profiles are integer pixel counts) and the best shift is one argmax, scans are read in threads
and the lines are fitted in parallel processes — results are identical to the plain loops."""
import cv2, numpy as np, json, os, sys
from geom import K, Y0, PW, PH, SH
R = os.environ['EXAM'] + '/scan/'
W = os.environ['EXAM']
SIG = 2.5
_g = np.exp(-0.5 * (np.arange(-10, 11) / SIG) ** 2); _g /= _g.sum()
def blur(x): return np.convolve(x, _g, 'same')
O = {}; RW = {}
def _orig0(n):
    o = __import__('memo').imread(R + f'w{n}.png'); b = (o < 115).astype(np.uint8)
    v = __import__('morph').open_line(b, 45, 0)
    h = __import__('morph').open_line(b, 120, 1)
    return b & (1 - cv2.dilate(v | h, np.ones((5, 5), np.uint8)))
def orig(n):
    if n not in O:
        import memo
        O[n] = __import__('rowdet').apply_masks(memo.cached('opt2', R + f'w{n}.png', lambda: _orig0(n)).copy(), n)   # 0/1 uint8
    return O[n]
def raw(n):
    if n not in RW:
        m = cv2.resize(cv2.imread(W + f'/r{n}.png', 0), (PW, PH)); b = (m < 140).astype(np.uint8)
        h = __import__('morph').open_line(b, 120, 1)
        RW[n] = b & (1 - cv2.dilate(h, np.ones((5, 5), np.uint8)))          # 0/1 uint8 (sums taken as float32)
    return RW[n]


def evaluate(tpl, base, idx, spb, ls, ws, ob, no, lo, hi):
    """similarity of the glyph template laid out with spacing (ls, ws) against the scan profile ob,
    best over shifts [lo, hi] -> (score, shift)"""
    lens, vals, sid, within = tpl
    pos = base + idx * ls + spb * ws
    if (np.diff(pos) < -40).any(): return (-9, 0)
    pos = pos - min(0, pos.min())
    L = int(np.ceil((pos + lens).max()) + 2)
    if len(ob) < L: return (-9, 0)                          # longer than the scan window: rejected before any work
    p = np.rint(pos).astype(np.intp)                        # == int(round(.)) per glyph (half to even); intp: 32-bit in the browser
    # glyph columns are integer pixel counts -> the sum is exact in any order (== the per-glyph += loop)
    tp = np.bincount(p[sid] + within, weights=vals, minlength=L).astype(np.float32)
    tp = blur(tp)
    nt = np.sqrt((tp * tp).sum()) + 1e-9
    if len(ob) < L: return (-9, 0)
    full = np.correlate(ob, tp, 'valid')
    a, b = max(0, lo), min(len(full) - 1, hi)
    if b < a: return (-9, 0)
    sc = full[a:b + 1] / (nt * no)
    j = int(np.argmax(sc))                                  # first maximum == strict '>' scan
    return (float(sc[j]), a + j) if sc[j] > -9 else (-9, 0)


def fit(job):
    """grid search of one line: job = (key, slices, base, idx, spb, ob, lo, hi, nsp, lsmin) -> (key, best)"""
    key, slices, base, idx, spb, ob, lo, hi, nsp, lsmin = job
    lens = np.array([len(sl) for sl in slices], np.intp)
    vals = np.concatenate(slices) if len(slices) else np.zeros(0, np.float32)
    sid = np.repeat(np.arange(len(slices)), lens)
    within = np.arange(len(vals)) - np.repeat(np.cumsum(lens) - lens, lens)
    tpl = (lens, vals, sid, within)
    no = np.sqrt((ob * ob).sum()) + 1e-9
    best = (-9, 0, 0, 0)
    ls_c = np.arange(lsmin, 8.01, 0.5); ws_c = np.arange(-2, 40.1, 2.0) if nsp else np.array([0.0])
    for ls in ls_c:
        for ws in ws_c:
            sc, s = evaluate(tpl, base, idx, spb, ls, ws, ob, no, lo, hi)
            if sc > best[0]: best = (sc, ls, ws, s)
    _, bl, bw, _ = best
    for ls in np.arange(bl - 0.5, bl + 0.51, 0.125):
        for ws in (np.arange(bw - 2, bw + 2.01, 0.5) if nsp else [0.0]):
            sc, s = evaluate(tpl, base, idx, spb, ls, ws, ob, no, lo, hi)
            if sc > best[0]: best = (sc, ls, ws, s)
    return key, best


def evaluate_many(tpl, base, idx, spb, LS, WS, ob, no, lo, hi):
    """evaluate() for many spacings at once -> (scores, shifts) arrays (-9 / 0 where rejected).
    Browser only: there numpy has no BLAS, so its dot products (np.correlate, np.convolve) and the matrix
    product below all add up term by term in index order -> exactly the same numbers as evaluate().
    Templates are zero-padded to a common length (adding exact zeros at the end of a sum changes
    nothing); sums of squares are taken over each template's own length (pairwise summation)."""
    lens, vals, sid, within = tpl
    n = len(LS); SC = np.full(n, -9.0); SH_ = np.zeros(n, np.intp)
    pos = base[None, :] + idx[None, :] * LS[:, None] + spb[None, :] * WS[:, None]
    ok = ~(np.diff(pos, axis=1) < -40).any(1)
    pos = pos - np.minimum(0, pos.min(1))[:, None]
    L = (np.ceil((pos + lens[None, :]).max(1)) + 2).astype(np.intp)
    a = max(0, lo); b = np.minimum(len(ob) - L, hi)          # valid shifts a..b (np.correlate 'valid' has len(ob)-L+1)
    ok &= (len(ob) >= L) & (b >= a)
    rows = np.nonzero(ok)[0]
    if not len(rows): return SC, SH_
    rows = rows[np.argsort(L[rows], kind='stable')]               # similar lengths together: less zero padding
    obp = np.zeros(len(ob) + int(L.max()) + hi + 2); obp[:len(ob)] = ob
    for c0 in range(0, len(rows), 48):
        rr = rows[c0:c0 + 48]; Lr = L[rr]; br = b[rr]; nr = len(rr); Lm = int(Lr.max())
        p = np.rint(pos[rr]).astype(np.intp)
        at = (p[:, sid] + within[None, :]) + (np.arange(nr) * Lm)[:, None]
        tp = np.bincount(at.ravel(), weights=np.tile(vals, nr), minlength=nr * Lm).reshape(nr, Lm).astype(np.float32)
        # blur == np.convolve(tp, _g, 'same') per row: the 21 terms added in order onto a zero-padded copy
        A = np.zeros((nr, Lm + 20)); A[:, 10:10 + Lm] = tp
        tb = np.zeros((nr, Lm)); tmp = np.empty((nr, Lm))
        for k in range(len(_g)):
            np.multiply(A[:, k:k + Lm], _g[k], out=tmp); tb += tmp
        tb[np.arange(Lm)[None, :] >= Lr[:, None]] = 0.0          # each template ends at its own length
        nt = np.empty(nr)
        for l_ in np.unique(Lr):
            r_ = np.nonzero(Lr == l_)[0]; t_ = tb[r_, :l_]
            nt[r_] = np.sqrt((t_ * t_).sum(1)) + 1e-9
        ns = int(br.max()) - a + 1
        F = np.dot(tb, np.lib.stride_tricks.as_strided(obp[a:], (Lm, ns), (obp.strides[0], obp.strides[0])))   # term by term (no BLAS)
        for i in range(nr):
            sc = F[i, :br[i] - a + 1] / (nt[i] * no)
            j = int(np.argmax(sc))
            if sc[j] > -9: SC[rr[i]] = float(sc[j]); SH_[rr[i]] = a + j
    return SC, SH_


def fit_fast(job):
    """fit() with each grid evaluated at once (evaluate_many): the same result, browser only"""
    key, slices, base, idx, spb, ob, lo, hi, nsp, lsmin = job
    lens = np.array([len(sl) for sl in slices], np.intp)
    vals = np.concatenate(slices) if len(slices) else np.zeros(0, np.float32)
    sid = np.repeat(np.arange(len(slices)), lens)
    within = np.arange(len(vals)) - np.repeat(np.cumsum(lens) - lens, lens)
    tpl = (lens, vals, sid, within)
    no = np.sqrt((ob * ob).sum()) + 1e-9
    best = (-9, 0, 0, 0)

    def grid(ls_c, ws_c, best):
        LS = np.repeat(ls_c, len(ws_c)); WS = np.tile(ws_c, len(ls_c))       # ls outer, ws inner (fit's loop order)
        sc, s = evaluate_many(tpl, base, idx, spb, LS, WS, ob, no, lo, hi)
        j = int(np.argmax(sc))                                  # the first of the best == strict '>' in loop order
        return (float(sc[j]), LS[j], WS[j], int(s[j])) if sc[j] > best[0] else best
    best = grid(np.arange(lsmin, 8.01, 0.5), np.arange(-2, 40.1, 2.0) if nsp else np.array([0.0]), best)
    _, bl, bw, _ = best
    best = grid(np.arange(bl - 0.5, bl + 0.51, 0.125), np.arange(bw - 2, bw + 2.01, 0.5) if nsp else np.array([0.0]), best)
    return key, best


FAST = sys.platform == 'emscripten' and os.environ.get('OPT2_FAST', '1') == '1'     # numpy without BLAS: exact


def fit_cached(job):
    """fit(), remembered by its exact inputs in the browser (one Python for all steps): a rebuild after a
    few edits only fits the lines that changed.  Natively (a new process per step) = fit()."""
    ek = sys.modules.get('_ekweb')
    if ek is None: return fit(job)
    import hashlib
    key, slices, base, idx, spb, ob, lo, hi, nsp, lsmin = job
    h = hashlib.sha1()
    for a in (*slices, base, idx, spb, ob): h.update(np.ascontiguousarray(a).tobytes()); h.update(b'|')
    h.update(repr((lo, hi, nsp, lsmin, [len(s) for s in slices])).encode())
    C = ek.__dict__.setdefault('OPT2', {}); k = h.hexdigest()
    if k not in C:
        if len(C) > 20000: C.clear()
        C[k] = (fit_fast if FAST else fit)(job)[1]
    return key, C[k]


def _workers(njobs):
    import par
    return max(1, min(par.workers(8), njobs // 8))


def make_jobs(meta):
    """(keys, jobs): one grid search per line, with everything it needs"""
    import par
    par.prefetch(orig, sorted({mt['n'] for mt in meta.values() if 'n' in mt and mt.get('kind') in ('j', 'n', 'L')}))  # scans, in threads
    par.gate()                          # started early by fit.js: wait here until the raw render is done
    chars = json.load(open(W + '/chars.json'))
    TGT_ = json.load(open(W + '/targets.json')) if os.path.exists(W + '/targets.json') else {}
    keys = [k for k in meta if k in chars and meta[k]['kind'] in ('j', 'n', 'L')]
    if len(sys.argv) > 1: keys = [k for k in keys if k.startswith(sys.argv[1])]
    keys = [k for k in keys if len(chars[k]['ch']) >= 3]
    par.prefetch(raw, sorted({meta[k]['n'] for k in keys}))                 # raw renders, in threads
    lsmin = float(os.environ.get('OPT2_LSMIN', -0.5))
    jobs = []
    last = {meta[k]['n']: i for i, k in enumerate(keys)}      # a page's images are dropped after its last line (memory)
    for i, key in enumerate(keys):
        mt = meta[key]; n = mt['n']; cd = chars[key]; ch = cd['ch']
        rw = raw(n); y0, y1 = int(cd['y0']), int(cd['y1'])
        prof = rw[y0:y1, :].sum(0, dtype=np.float32)
        lefts = np.array([c[1] for c in ch]); rights = np.array([c[2] for c in ch])
        isp = np.array([c[0] in ' \u00a0' for c in ch]); spb = np.concatenate([[0], np.cumsum(isp)[:-1]])
        idx = np.arange(len(ch)); base = lefts - lefts[0]
        slices = []
        for i in range(len(ch)):
            a = int(round(lefts[i])); b = int(round(rights[i])) if i == len(ch) - 1 else int(round(lefts[i + 1]))
            slices.append(prof[a:max(b, a + 1)].copy())
        # original window: the whole row extent inside the column (+margin)
        y = mt['y']; wl = int(mt['x0']) - 30; wr = int(mt['x1']) + 30
        if mt['kind'] == 'L': wr = int(TGT_.get(key + 'p', {}).get('pr', mt['r'] + 60) - 84)
        ob = blur(orig(n)[int(y - 15):int(y + 15), max(0, wl):min(PW, wr)].sum(0, dtype=np.float32))
        exp = int(mt['l']) - max(0, wl)
        jobs.append((key, slices, base, idx, spb, ob, exp - 40, exp + 40, int(isp.sum()), lsmin))
        if last[n] == i: O.pop(n, None); RW.pop(n, None)
    return keys, jobs


def main():
    meta = json.load(open(W + '/meta.json'))
    keys, jobs = make_jobs(meta)
    nw = _workers(len(jobs)); res = None
    if nw > 1:
        try:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            ctx = mp.get_context('fork') if sys.platform.startswith('linux') else None     # spawn on macOS / Windows
            with ProcessPoolExecutor(nw, mp_context=ctx) as ex: res = dict(ex.map(fit, jobs, chunksize=max(1, len(jobs) // (nw * 6))))
        except (OSError, ImportError, RuntimeError, NotImplementedError) as e:       # no process pool here: plain loop
            print('opt2: parallel fit unavailable (%s) — single process' % e, file=sys.stderr); res = None
    if res is None: res = dict(map(fit_cached, jobs))
    wls = {j[0]: max(0, int(meta[j[0]]['x0']) - 30) for j in jobs}
    out = {}
    for key in keys:
        sc, ls, ws, s = res[key]
        out[key] = dict(x=float(wls[key] + s), ls=float(round(ls, 3)), ws=float(round(ws, 3)), sc=round(float(sc), 3))
    old = json.load(open(W + '/place.json')) if os.path.exists(W + '/place.json') and len(sys.argv) > 1 else {}
    old.update(out)
    json.dump(old, open(W + '/place.json', 'w'))
    s = np.array([v['sc'] for v in out.values()])
    print('lines', len(s), 'score pct', np.round(np.percentile(s, [5, 10, 25, 50]), 3))


if __name__ == '__main__':
    main()
