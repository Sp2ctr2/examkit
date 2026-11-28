"""Per-line similarity between final render (m*.png) and original scan; lists worst lines."""
import cv2, numpy as np, json, os, sys
from geom import K, Y0, PW, PH, SH
R = os.environ['EXAM'] + '/scan/'
W = os.environ['EXAM']
meta = json.load(open(W + '/meta.json')); boxes = json.load(open(W + '/boxes.json'))
_g = np.exp(-0.5 * (np.arange(-12, 13) / 3.0) ** 2); _g /= _g.sum()
def blur(x): return np.convolve(x, _g, 'same')
O = {}; M = {}
res = []
for key, mt in meta.items():
    if mt['kind'] not in ('j', 'n', 'L') or key not in boxes: continue
    n = mt['n']
    if n not in O:
        O[n] = __import__('rowdet').apply_masks((cv2.imread(R + f'w{n}.png', 0) < 115).astype(np.float32), n)
        m = cv2.resize(cv2.imread(W + f'/m{n}.png', 0), (PW, PH))
        m = cv2.warpAffine(m, np.float32([[1, 0, 0], [0, 1 / K, Y0 - Y0 / K]]), (PW, SH), borderValue=255)
        M[n] = (m < 140).astype(np.float32)
    x0 = int(mt['l']) - 6; x1 = int(mt['r']) + 6; y = mt['y']
    a = blur(O[n][int(y - 15):int(y + 15), x0:x1].sum(0)); b = blur(M[n][int(y - 15):int(y + 15), x0:x1].sum(0))
    a -= a.mean(); b -= b.mean()
    sc = float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9))
    res.append((sc, key))
res.sort()
s = np.array([r[0] for r in res])
print('lines', len(s), 'pct', np.round(np.percentile(s, [5, 10, 25, 50]), 3))
json.dump({k: v for v, k in res}, open(W + '/score.json', 'w'))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
print([(k, round(v, 2)) for v, k in res[:N]])
