"""OCR accuracy against a finished, built exam.

usage: EXAM=<built exam> python3 ocr_eval.py [pages..]      (SHOW=n prints the n worst lines)
Ground truth = what the exam renders: every body line in meta.json (its scan y and column box)
with the text from boxes.json.  The rows are recognised exactly the way `ek ocr` does
(ocr.ocr_strips + fix_line) and compared: character error rate overall / Hangul lines /
Latin lines, and the share of lines that came out exactly right.  Nothing is modified.
"""
import os, re, sys, json, glob
ENG = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, ENG)
E = os.environ['EXAM']
import ocr


def norm(t):
    t = (t.replace('“', '"').replace('”', '"').replace('‘', "'").replace('’', "'").replace(' ', ' ')
          .replace('…', '...'))
    t = re.sub(r'\s*\[\d점\]\s*$', '', t)
    t = re.sub(r'([①-⑳㉠-㉭ⓐ-ⓩ])\s*', r'\1', t)
    return re.sub(r'\s+', ' ', t).strip()


def lev(a, b):
    if len(a) < len(b): a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def run(pages):
    meta = json.load(open(E + '/meta.json')); bx = json.load(open(E + '/boxes.json'))
    S = {'all': [0, 0], 'hangul': [0, 0], 'latin': [0, 0], 'nospace': [0, 0]}; exact = 0; n_ = 0; worst = []
    for n in pages:
        keys = [k for k, m in meta.items() if m['n'] == n and m['kind'] in ('j', 'n', 'L') and k in bx
                and '\u200b' not in bx[k]['text'] and not re.search(r'[√∘∑∫−]', bx[k]['text'])]   # math lines are not OCR targets
        keys.sort(key=lambda k: (meta[k]['x0'] > 1000, meta[k]['y']))
        reqs = [(int(meta[k]['x0']), int(meta[k]['x1']), int(meta[k]['y'])) for k in keys]
        texts = ocr.ocr_strips(n, reqs)
        state = {'c': 0}; prev_blk = None
        for k, t in zip(keys, texts):
            blk = k.rsplit('.', 1)[0] if '.' in k.split(':')[1] else re.sub(r'\d+$', '', k)
            if blk != prev_blk: state = {'c': 0}; prev_blk = blk
            truth = norm(bx[k]['text'])
            if not truth: continue
            got = norm(ocr.fix_line(ocr.POINTS_TAIL.sub('', t) if meta[k]['kind'] == 'L' else t, state))
            e = lev(truth, got); h = sum('가' <= c <= '힣' for c in truth) / len(truth)
            for g in ('all', 'hangul' if h > 0.3 else 'latin'): S[g][0] += e; S[g][1] += len(truth)
            a_, b_ = truth.replace(' ', ''), got.replace(' ', ''); S['nospace'][0] += lev(a_, b_); S['nospace'][1] += len(a_)
            exact += e == 0; n_ += 1; worst.append((e / len(truth), k, truth, got))
    worst.sort(reverse=True)
    res = {k: round(v[0] / max(1, v[1]), 4) for k, v in S.items()}
    res.update(lines=n_, exact_lines=round(exact / max(1, n_), 3))
    return res, worst


if __name__ == '__main__':
    pages = [int(a) for a in sys.argv[1:]] or sorted({m['n'] for m in json.load(open(E + '/meta.json')).values()})
    res, worst = run(pages)
    print(json.dumps(res, ensure_ascii=False))
    for r, k, t, g in worst[:int(os.environ.get('SHOW', 8))]:
        print(f'{r:.2f} {k}\n   T: {t[:70]}\n   O: {g[:70]}')
