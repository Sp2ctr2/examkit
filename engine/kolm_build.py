"""Build engine/kolm.npz: a small Korean syllable n-gram table for ocr.py (lexicon.py) — run once, offline.

usage: python3 kolm_build.py <kowiki-...-pages-articles*.xml.bz2> [max_million_chars]

Source text: Korean Wikipedia (https://dumps.wikimedia.org/kowiki/), CC BY-SA 4.0.  The table is a
statistic of that text (counts of syllable pairs and triples), distributed under the same licence.
Only Hangul syllables and word boundaries are kept: everything else becomes a boundary.
"""
import bz2, re, sys, collections, numpy as np, os

src = sys.argv[1]; LIM = int(float(sys.argv[2] if len(sys.argv) > 2 else 60) * 1e6)
TAG = re.compile(r'<text[^>]*>(.*?)</text>', re.S)
CLEAN = [re.compile(p, re.S) for p in (r'\{\{.*?\}\}', r'\{\|.*?\|\}', r'<ref[^>]*?/>', r'<ref.*?</ref>', r'<[^>]+>', r'\[\[[^\]|]*\|', r'https?://\S+')]
uni = collections.Counter(); bi = collections.Counter(); tri = collections.Counter()
n = 0; buf = ''
with bz2.open(src, 'rt', encoding='utf-8', errors='ignore') as f:
    for chunk in iter(lambda: f.read(1 << 22), ''):
        buf += chunk
        texts = TAG.findall(buf); k = buf.rfind('</text>')
        buf = buf[k + 7:] if k >= 0 else buf[-(1 << 22):]
        for t in texts:
            if t.startswith('#'): continue                       # redirects
            for c in CLEAN: t = c.sub(' ', t)
            t = re.sub(r'[^가-힣]+', ' ', t)
            for line in t.split('  '):
                s = ' ' + line.strip() + ' '
                if len(s) < 6: continue
                uni.update(s); bi.update(map(''.join, zip(s, s[1:]))); tri.update(map(''.join, zip(s, s[1:], s[2:])))
                n += len(s)
        if n > LIM: break
print('chars', n, 'uni', len(uni), 'bi', len(bi), 'tri', len(tri))
syl = [c for c, k in uni.most_common() if k >= 3]
idx = {c: i for i, c in enumerate(syl)}
V = len(syl)


def table(cnt, order, minc):
    keys, vals = [], []
    for g, k in cnt.items():
        if k < minc or any(c not in idx for c in g): continue
        key = 0
        for c in g: key = key * V + idx[c]
        keys.append(key); vals.append(k)
    o = np.argsort(keys)
    return np.array(keys, np.uint64)[o], np.minimum(np.round(np.log2(np.array(vals, np.float64)[o]) * 8), 255).astype(np.uint8)


bk, bv = table(bi, 2, 3); tk, tv = table(tri, 3, 6)
cnt = np.array([uni[c] for c in syl], np.float64)
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kolm.npz')
np.savez_compressed(out, syl=np.array(''.join(syl)), uni=np.minimum(np.round(np.log2(cnt) * 8), 255).astype(np.uint8),
                    bk=bk.astype(np.uint32), bv=bv, tk=tk, tv=tv, total=np.array([n]))
print('V', V, 'bigrams', len(bk), 'trigrams', len(tk), out, os.path.getsize(out))
