"""Which font did the original use?  usage: ek fontfit <dir> [font ...]

For every candidate font the whole exam is rendered with that font forced on all body text,
then opt2 fits letter/word spacing per line against the scan and reports the glyph-profile
correlation (place.json 'sc').  The font whose glyph shapes line up best wins, per block.
Candidates default to all registered aliases (build.FONTS).  Build intermediates are restored.
Writes fontfit.json and prints suggested `font=` options for c/p{n}.txt blocks.
"""
import os, sys, json, re, glob, shutil, subprocess
import numpy as np

E = os.environ['EXAM']; ENG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ENG)
from build import FONTS

cands = sys.argv[1:] or list(FONTS)
bak = E + '/.fontfit_bak'; os.makedirs(bak, exist_ok=True)
saved = [p for p in ['place.json', 'chars.json', 'exam.html', 'meta.json'] + [os.path.basename(q) for q in glob.glob(E + '/r[0-9]*.png')]
         if os.path.exists(E + '/' + p)]
for p in saved: shutil.copy(E + '/' + p, bak + '/' + p)


def block_of(k):
    pg, rest = k.split(':', 1)
    b = rest.rsplit('.', 1)[0] if '.' in rest else re.sub(r'\d+$', '', rest)
    return f'{pg}:{b}'


def current_fonts():
    cur = {}
    for f in glob.glob(E + '/c/p*.txt'):
        n = re.findall(r'p(\d+)\.txt', f)[0]
        for line in open(f, encoding='utf-8'):
            if line.startswith('#'):
                parts = line[1:].split(); opts = dict(p.split('=', 1) for p in parts[5:] if '=' in p)
                cur[f'{n}:{parts[0]}'] = opts.get('font', 'body')
    return cur


res = {}; per_line = {}
try:
    for f in cands:
        env = dict(os.environ, FONT_OVERRIDE=f, OPT2_LSMIN='-3', PYTHONPATH=ENG + os.pathsep + E)
        subprocess.run([sys.executable, ENG + '/all.py'], env=env, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(['node', ENG + '/raw.js'], env=env, check=True)
        subprocess.run([sys.executable, ENG + '/opt2.py'], env=env, check=True, stdout=subprocess.DEVNULL)
        P = json.load(open(E + '/place.json')); meta = json.load(open(E + '/meta.json'))
        for k, v in P.items():
            if meta.get(k, {}).get('kind') in ('n', 'j'):
                res.setdefault(block_of(k), {}).setdefault(f, []).append(v['sc'])
            if meta.get(k, {}).get('kind') in ('n', 'j', 'L'):
                per_line.setdefault(k, {})[f] = v['sc']
        print(f'  {f:11s} median line score {np.median([v["sc"] for k, v in P.items()]):.3f}', flush=True)
finally:
    for p in saved: shutil.copy(bak + '/' + p, E + '/' + p)
    shutil.rmtree(bak, ignore_errors=True)

cur = current_fonts()
MARGIN = float(os.environ.get('FONTFIT_MARGIN', 0.02))
table = {}
print('\nblock        lines  ' + ' '.join(f'{c[:9]:>9s}' for c in cands) + '   best      (now)')
for b in sorted(res, key=lambda s: (int(s.split(':')[0]), s)):
    sc = {f: float(np.median(v)) for f, v in res[b].items()}
    best = max(sc, key=sc.get); n = len(next(iter(res[b].values())))
    now = cur.get(b, '?'); nowf = 'batang' if now == 'body' else now
    if nowf in sc and sc[best] - sc[nowf] < MARGIN: best = nowf          # not clearly better: keep
    table[b] = dict(scores=sc, best=best, lines=n, now=cur.get(b, '?'))
    mark = '' if cur.get(b) in (best, None) or (cur.get(b) == 'body' and best == 'batang') else '  <-'
    print(f'{b:12s} {n:5d}  ' + ' '.join(f'{sc.get(c, 0):9.3f}' for c in cands) + f'   {best:9s} ({cur.get(b, "?")}){mark}')
# line level: lines whose glyphs clearly match another font than their block's
LM = float(os.environ.get('FONTFIT_LINE_MARGIN', 0.04))
bx = json.load(open(E + '/boxes.json')) if os.path.exists(E + '/boxes.json') else {}
line_sug = {}
for k, sc in per_line.items():
    b = block_of(k); now = cur.get(b, 'body'); nowf = 'batang' if now == 'body' else now
    if nowf not in sc: continue
    best = max(sc, key=sc.get)
    if best != nowf and sc[best] - sc[nowf] >= LM and sc[best] > 0.85:
        line_sug[k] = dict(font=best, gain=round(sc[best] - sc[nowf], 3), now=nowf, text=bx.get(k, {}).get('text', '')[:40])
if line_sug:
    print('\nlines that look like a different font (add {font=…} to the line):')
    for k in sorted(line_sug, key=lambda q: (int(q.split(':')[0]), q)):
        v = line_sug[k]; print(f"  {k:10s} {v['now']:>8s} -> {v['font']:9s} +{v['gain']:.3f}  {v['text']}")
allsc = {f: float(np.median([s for b in res for s in res[b].get(f, [])])) for f in cands}
print('\noverall:', ', '.join(f'{f} {v:.3f}' for f, v in sorted(allsc.items(), key=lambda q: -q[1])))
json.dump(dict(blocks=table, overall=allsc, lines=line_sug), open(E + '/fontfit.json', 'w'), ensure_ascii=False, indent=1)
