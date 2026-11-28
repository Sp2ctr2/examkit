"""Fit ocr.BOLD_W (run once, offline): synthetic regular/bold words from the vendor fonts, degraded like photographed
print -> ocr.bold_feats -> logistic regression; prints the weights to paste into ocr.py.  usage: python3 bold_build.py [n]"""
import os, re, sys, glob, random, numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont
WT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WT + '/engine'); os.environ.setdefault('EXAM', '/tmp')
import ocr, kolm
V = WT + '/vendor'
random.seed(1); np.random.seed(1)


def faces(fam, css):
    """codepoint -> file for one font family/weight (fontsource css)"""
    m = {}
    t = open(f'{V}/{fam}/{css}', encoding='utf-8').read()
    for blk in t.split('@font-face')[1:]:
        f = re.search(r"url\(\./files/([^)]+\.woff)\)", blk); r = re.search(r'unicode-range: ([^;]+);', blk)
        if not f or not r: continue
        for part in r.group(1).split(','):
            a, _, z = part.strip()[2:].partition('-')
            for cp in range(int(a, 16), int(z or a, 16) + 1): m[cp] = f'{V}/{fam}/files/{f.group(1)}'
    return m


FAM = []   # (name, codepoint map or single file, bold)
for fam, w, bold in (('fmj', 400, 0), ('fmj', 700, 1), ('fmj', 800, 1), ('fgt', 400, 0), ('fgt', 700, 1), ('fgt', 800, 1),
                     ('fnserif', 400, 0), ('fnserif', 500, 0), ('fnserif', 700, 1), ('fnserif', 900, 1),
                     ('fnsans', 400, 0), ('fnsans', 300, 0), ('fnsans', 700, 1), ('fnsans', 900, 1),
                     ('ftinos', 400, 0), ('ftinos', 700, 1), ('farimo', 400, 0), ('farimo', 700, 1)):
    if os.path.exists(f'{V}/{fam}/{w}.css'): FAM.append((f'{fam}{w}', faces(fam, f'{w}.css'), bold))
FAM.append(('hanb', glob.glob(V + '/hanb/fonts/*.woff')[0], 0)); FAM.append(('hdot', glob.glob(V + '/hdot/fonts/*.woff')[0], 0))
syl = list(str(np.load(WT + '/engine/kolm.npz')['syl']).replace(' ', ''))[:1200]
EN = ('the and robot future world people school life change think could would every between because '
      'student teacher answer question reading writing however example therefore important different '
      'never always morning family friends people little forest wolf grandma brick house dynamite '
      'Home Helper Robot Swarm Self Driving Search Rescue Exactly Wisdom Journey').split()
_F = {}


def font(path, size):
    k = (path, size)
    if k not in _F: _F[k] = ImageFont.truetype(path, size)
    return _F[k]


def render(word, fam, size):
    """word in one font -> grey crop with photo-like degradation, or None (glyph missing)"""
    name, m, bold = fam
    S = 3; img = Image.new('L', (size * S * (len(word) + 2), size * S * 2), 255); dr = ImageDraw.Draw(img)
    x = size * S // 2
    for c in word:
        p = m if isinstance(m, str) else m.get(ord(c))
        if not p: return None
        f = font(p, size * S); dr.text((x, size * S // 3), c, font=f, fill=0); x += f.getlength(c)
    a = np.array(img)
    ys, xs = np.where(a < 128)
    if not len(xs): return None
    a = a[max(0, ys.min() - size * S // 4):ys.max() + size * S // 4, max(0, xs.min() - size * S // 4):xs.max() + size * S // 4]
    a = cv2.resize(a, None, fx=1 / S, fy=1 / S, interpolation=cv2.INTER_AREA).astype(np.float32)
    a = cv2.GaussianBlur(a, (0, 0), random.uniform(0.4, 1.3))
    bg, ink = random.uniform(195, 240), random.uniform(10, 90)
    a = ink + (bg - ink) * a / 255 + np.random.normal(0, random.uniform(2, 7), a.shape)
    if random.random() < 0.3: a = cv2.dilate(a, np.ones((2, 1), np.float32)) if random.random() < 0.5 else cv2.erode(a, np.ones((1, 2), np.float32))
    return np.clip(a, 0, 255).astype(np.uint8)


X, Y = [], []
for it in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3000):
    fam = random.choice(FAM)
    han = not (fam[0].startswith('ftinos') or fam[0].startswith('farimo')) and random.random() < 0.7
    w = ''.join(random.choice(syl) for _ in range(random.randint(2, 4))) if han else random.choice(EN)
    g = render(w, fam, random.randint(20, 34))
    if g is None: continue
    f = ocr.bold_feats(g, han)
    if f is None: continue
    X.append(f); Y.append(fam[2])
X = np.array(X); Y = np.array(Y, np.float32)
print('samples', len(Y), 'bold', Y.mean())
mu, sd = X.mean(0), X.std(0) + 1e-6; mu[-1] = 0; sd[-1] = 1
Z = (X - mu) / sd
w = np.zeros(Z.shape[1])
for _ in range(3000):
    p = 1 / (1 + np.exp(-Z @ w)); w -= 0.5 * (Z.T @ (p - Y) / len(Y) + 1e-3 * w)
p = 1 / (1 + np.exp(-Z @ w))
print('train acc', ((p > 0.5) == Y).mean(), 'P@0.8', Y[p > 0.8].mean() if (p > 0.8).any() else None, 'R@0.8', (p[Y == 1] > 0.8).mean())
# fold the normalisation into the weights: logit = X @ W
W = w / sd; W[-1] = w[-1] - (w[:-1] * mu[:-1] / sd[:-1]).sum()
print('W =', repr([round(float(v), 4) for v in W]))
