"""Real-world benchmark: how well does `ek auto` read exam papers it has never seen?

usage: python3 examkit/engine/bench.py <pdf_dir> <work_dir> [--photo] [--pencil] [--pages N]
           [--page-map JSON] [--only STEM ..] [--jobs J] [--seed S] [--curl C] [--force] [--report-only]
           [--rescore] [--kit DIR] [--env K=V ..] [--tag NAME]
  --kit DIR   run another examkit tree (e.g. a frozen copy while others edit the engine); each run records
              an engine fingerprint.   --env/--tag: engine switches for an ablation, kept apart as mode#tag.
  --rescore   score finished runs again (no `ek` run) and rebuild the report.
  work_dir must be outside the examkit tree: exam content never goes into the repository.

For every PDF in <pdf_dir> and each of its first N pages (or the pages listed for it in --page-map,
a JSON file {"<pdf stem>": [3, 4, 5]}):
  1. ground truth = the PDF's own text layer (PyMuPDF rawdict: characters with boxes).  Characters are
     regrouped into *visual* lines (same baseline, same column), spaces are rebuilt from the glyph gaps
     (ligature spaces such as 'fi rst' and double-struck bold glyphs are dropped).  Pages without a
     usable text layer are skipped and listed in the report.
  2. input image: the page rendered 2970 px wide (1.5 x the 1980 px scan canvas) = "scan";
     --photo: synth.photograph() (curl, perspective, lighting, blur, noise, JPEG; 4000 px long side);
     --pencil: synth.pencil() marks (with --photo through photograph(hand=True)).
  3. one exam folder per page: `ek new <dir> <profile>`, config.json gets a profile_override (paper size
     from the PDF page, 1 or 2 columns from the text layer, divider x, content area when the text does not
     fit the profile's), image in src/, then `ek auto <dir>` (exit 2 = OCR draft waiting for review = ok).
     scan -> profile scan-a4 (anchor scan);  photo -> a4-2col / a4-1col (anchor paper: no printed frame).
  4. score: every OCR line of c/p1.txt (header lines skipped, {..} flags, «OCR? ..», »[N점] handled) is
     matched to a ground-truth line, greedy by normalised Levenshtein similarity (+ a bonus when the
     layout row and the text-layer line overlap on the page; reading order is not used).
     CER = (edits on matched lines + characters of missed GT lines) / GT characters; extra OCR lines are
     counted separately (pencil marks, text inside pictures that has no text layer, split rows).
     Character errors are classified (spaces, punctuation, circled marks, Hangul jamo, Latin case ...).
  5. <work_dir>/report.json, report.md, worst/ (crops of the 20 worst lines: scan + GT + OCR, wrong
     characters in red), examples/ (crops per frequent error category and per attributable pattern).
     Also checked: warp residual vs the rendered page (synth.align_error, before/after dewarp), boxes that
     `ek layout` drew without a printed side in the scan, empty lines written by `ek ocr`.
Results of each page are cached in <work_dir>/runs/<doc>/<mode>/pNN/result.json; later runs with other
modes add to the same report (re-run a page with --force, rebuild only the report with --report-only).
"""
import os, sys, re, json, time, glob, shutil, subprocess, argparse, traceback, unicodedata, math, zlib
from collections import Counter, defaultdict

ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG)
PW = 1980
RENDER_W = 2970                    # input render width (px): 1.5 x the scan canvas
TIMEOUT = 1200

# --------------------------------------------------------------------------- rows helper (subprocess)
if len(sys.argv) > 1 and sys.argv[1] == '--rows-helper':
    # run with EXAM=<exam dir>: re-run layout.analyse() (deterministic) to get the row boxes of every
    # line that `ek layout` wrote into c/p{n}.txt (ek ocr replaces the «row i y=..» placeholders).
    sys.path.insert(0, os.environ.get('BENCH_KIT_ENG') or ENG)
    import layout
    out = {}
    for n in [int(a) for a in sys.argv[2:]]:
        pg, _ = layout.analyse(n)
        out[n] = dict(divx=[int(v) for v in pg['divx']], divider_top=int(pg['divider_top']), frame=list(layout.FRAME),
                      cols=[dict(x0=int(c['x0']), x1=int(c['x1']),
                                 blocks=[dict(x0=int(B['x0']), x1=int(B['x1']), y0=int(B['y0']), y1=int(B['y1']),
                                              box=B['box'] is not None,
                                              rows=[dict(y=float(r['y']), top=int(r['top']), bot=int(r['bot']),
                                                         l=int(r['l']), r=int(r['r'])) for r in B['rows']])
                                         for B in c['blocks']]) for c in pg['cols']])
    print(json.dumps(out))
    sys.exit(0)

import numpy as np, cv2
os.environ.pop('EXAM', None)
sys.path.insert(0, ENG)
import synth
from geom import load_profile

try:
    import pymupdf as fitz
except ImportError:
    import fitz

# --------------------------------------------------------------------------- text normalisation
QUOTES = str.maketrans({'“': '"', '”': '"', '„': '"', '‟': '"', '″': '"', '«': '"', '»': '"',
                        '‘': "'", '’': "'", '‚': "'", '‛': "'", '′': "'", ' ': ' ', '　': ' '})
CIRCLED = '①-⑳㉠-㉻ⓐ-ⓩ❶-❿'
CIRC_RE = re.compile(f'[{CIRCLED}]')
ZW = re.compile('[​‌‍­﻿]')


def norm(t):
    t = unicodedata.normalize('NFC', t).translate(QUOTES)
    t = ZW.sub('', t).replace('…', '...').replace('\t', ' ')
    t = re.sub(f'([{CIRCLED}])\\s*', r'\1', t)              # '① 디지털' == '①디지털' (as ek ocreval)
    return re.sub(r'\s+', ' ', t).strip()


def is_hangul(c): return '가' <= c <= '힣'
def is_jamo(c): return 'ㄱ' <= c <= 'ㆎ'
def is_latin(c): return c.isascii() and c.isalpha()


def line_class(t):
    h = sum(is_hangul(c) for c in t); l = sum(is_latin(c) for c in t)
    if h + l == 0: return 'other'
    return 'hangul' if h >= 0.3 * (h + l) else 'latin'


def char_cat(c):
    if c == ' ': return 'space'
    if is_hangul(c): return 'hangul'
    if is_jamo(c): return 'jamo'
    if CIRC_RE.match(c): return 'circled'
    if '\u4e00' <= c <= '\u9fff' or '\uf900' <= c <= '\ufaff' or '\u3400' <= c <= '\u4dbf': return 'hanja'
    if is_latin(c): return 'latin'
    if c.isdigit(): return 'digit'
    cat = unicodedata.category(c)
    if cat.startswith('P') or c in '"\'': return 'punct'
    return 'symbol'


# --------------------------------------------------------------------------- Levenshtein
def lev(a, b, cap=None):
    if a == b: return 0
    if len(a) < len(b): a, b = b, a
    if not b: return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]; mn = i
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)); cur.append(v)
            if v < mn: mn = v
        if cap is not None and mn > cap: return mn
        prev = cur
    return prev[-1]


def align(a, b):
    """edit script a (truth) -> b (ocr): list of (op, ca, cb, i) with op M/S/D/I, i = index in a"""
    n, m = len(a), len(b)
    D = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1): D[i][0] = i
    for j in range(m + 1): D[0][j] = j
    for i in range(1, n + 1):
        ai = a[i - 1]; Di = D[i]; Dp = D[i - 1]
        for j in range(1, m + 1):
            Di[j] = min(Dp[j] + 1, Di[j - 1] + 1, Dp[j - 1] + (ai != b[j - 1]))
    ops = []; i, j = n, m
    while i or j:
        if i and j and D[i][j] == D[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            ops.append(('M' if a[i - 1] == b[j - 1] else 'S', a[i - 1], b[j - 1], i - 1)); i -= 1; j -= 1
        elif i and D[i][j] == D[i - 1][j] + 1:
            ops.append(('D', a[i - 1], '', i - 1)); i -= 1
        else:
            ops.append(('I', '', b[j - 1], i)); j -= 1
    return ops[::-1]


def sim_ub(a, b):
    """upper bound of 1 - lev/maxlen from the character multisets"""
    L = max(len(a), len(b))
    if not L: return 1.0
    common = sum((Counter(a) & Counter(b)).values())
    return 1 - (L - common) / L


# --------------------------------------------------------------------------- ground truth
def gt_page(page):
    """visual lines of the text layer: dict(text, bbox (pt), size, col) + page info"""
    W, H = page.rect.width, page.rect.height
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    D = page.get_text('rawdict', flags=flags)
    segs, rotated, nchar, bad = [], 0, 0, 0
    for b in D['blocks']:
        if b.get('type', 0) != 0: continue
        for l in b['lines']:
            if abs(l['dir'][1]) > 0.05 or l['dir'][0] < 0: rotated += 1; continue
            ch = []
            for sp in l['spans']:
                if sp.get('alpha', 255) == 0: continue
                for c in sp['chars']:
                    x0, y0, x1, y1 = c['bbox']
                    if x1 < 0 or x0 > W or y1 < 0 or y0 > H: continue
                    ch.append(dict(c=c['c'], x0=x0, x1=x1, y0=y0, y1=y1, s=sp['size'], oy=c['origin'][1]))
                    if c['c'].strip():
                        nchar += 1
                        if '' <= c['c'] <= '' or c['c'] == '�': bad += 1
            vis = [c for c in ch if c['c'].strip()]
            if not vis: continue
            x0 = min(c['x0'] for c in vis); x1 = max(c['x1'] for c in vis)
            y0 = min(c['y0'] for c in vis); y1 = max(c['y1'] for c in vis)
            segs.append(dict(chars=ch, x0=x0, x1=x1, y0=y0, y1=y1, size=float(np.median([c['s'] for c in vis]))))
    images = [list(im['bbox']) for im in page.get_image_info() if (im['bbox'][2] - im['bbox'][0]) * (im['bbox'][3] - im['bbox'][1]) > 400]
    info = dict(W=W, H=H, rotated=rotated, nchar=nchar, bad=bad, images=images)
    # columns: a gutter near the middle that (almost) no text segment crosses
    cols, gut, grun = 1, None, None
    if len(segs) >= 8:
        xs = np.arange(int(0.38 * W), int(0.62 * W))
        cross = np.array([sum(1 for s in segs if s['x0'] + 1 < x < s['x1'] - 1) for x in xs])
        m = cross.min()
        left = sum(1 for s in segs if (s['x0'] + s['x1']) / 2 < W / 2); right = len(segs) - left
        if m <= max(2, 0.06 * len(segs)) and min(left, right) >= 0.15 * len(segs):
            idx = np.where(cross == m)[0]
            runs = np.split(idx, np.where(np.diff(idx) > 1)[0] + 1)
            # the text-free run nearest the page centre (a short line or a picture can leave a second,
            # wider empty run beside the real gutter), longer first on a tie
            r = min(runs, key=lambda q: (max(0, xs[q[0]] - W / 2, W / 2 - xs[q[-1]]), -len(q)))
            cols, gut = 2, float(xs[r].mean()); grun = [float(xs[r][0]), float(xs[r][-1])]
    info.update(cols=cols, gutter=gut, gutter_run=grun if cols == 2 else None)
    for s in segs:
        s['col'] = 0 if cols == 1 or (s['x0'] + s['x1']) / 2 < gut else 1
    # visual lines: segments of one column whose boxes overlap vertically by >= 50 %
    segs.sort(key=lambda s: (s['col'], (s['y0'] + s['y1']) / 2, s['x0']))
    groups = []
    for s in segs:
        h = s['y1'] - s['y0']
        for g in reversed(groups[-6:]):
            if g['col'] != s['col']: continue
            ov = min(g['y1'], s['y1']) - max(g['y0'], s['y0'])
            if ov >= 0.5 * min(h, g['y1'] - g['y0']):
                g['segs'].append(s); g['y0'] = min(g['y0'], s['y0']); g['y1'] = max(g['y1'], s['y1']); break
        else:
            groups.append(dict(col=s['col'], segs=[s], y0=s['y0'], y1=s['y1']))
    lines = []
    for g in groups:
        out, prev, space = '', None, False
        for s in sorted(g['segs'], key=lambda s: s['x0']):
            for c in s['chars']:
                if not c['c'].strip():
                    # a real space starts after the previous glyph; ligature 'fi' + space overlap it
                    if prev is None or c['x0'] >= prev['x1'] - 0.2 * prev['s']: space = True
                    continue
                if prev is not None:
                    if c['c'] == prev['c'] and abs(c['x0'] - prev['x0']) < 0.15 * c['s']: continue   # double-struck bold
                    gap = c['x0'] - prev['x1']
                    if (space and gap > -0.2 * c['s']) or gap > 0.6 * c['s']: out += ' '   # tab-like jumps only: a
                    # 0.3-0.45 em gap without a space char occurs inside justified Hangul words and after ①
                out += c['c']; prev = c; space = False
        t = norm(out)
        if not t: continue
        vis = [s for s in g['segs']]
        lines.append(dict(text=t, bbox=[min(s['x0'] for s in vis), g['y0'], max(s['x1'] for s in vis), g['y1']],
                          size=round(float(np.median([s['size'] for s in vis])), 1), col=g['col']))
    return lines, info


# --------------------------------------------------------------------------- profile choice
PAPERS = {'A4': (210, 297), 'Letter': (215.9, 279.4), 'Legal': (215.9, 355.6), 'B5': (182, 257)}


def page_ph(paper_mm):
    css_w = round(paper_mm[0] / 25.4 * 96, 2); css_h = round(paper_mm[1] / 25.4 * 96, 2)
    return math.ceil(css_h * (PW / css_w) - 0.01)


def choose_profile(info, lines, mode):
    """(profile name, profile_override, notes, geometry) for a page of this shape"""
    W, H = info['W'], info['H']; asp = H / W; notes = []
    paper = None
    for name, (w, h) in PAPERS.items():
        if abs(h / w - asp) < 0.012: paper = name; break
    if paper is None:
        paper = [round(W / 72 * 25.4, 1), round(H / 72 * 25.4, 1)]; notes.append(f'no paper size with aspect {asp:.3f}: custom {paper} mm')
    if paper != 'A4':
        notes.append(f'page is {paper} ({W:.0f}x{H:.0f} pt): profile_override paper={paper}')
    elif abs(W - 595) > 20:
        notes.append(f'page is {W / 72 * 25.4:.0f}x{H / 72 * 25.4:.0f} mm (same aspect as A4): text scales to {PW / W * 72 / 72:.2f} px/pt')
    pmm = PAPERS[paper] if isinstance(paper, str) else paper
    PH = page_ph(pmm)
    base = ('scan-a4' if mode.startswith('scan') else ('a4-2col' if info['cols'] == 2 else 'a4-1col'))
    prof = load_profile(base)
    ov = {}
    if paper != 'A4': ov['paper'] = paper
    if info['cols'] == 1 and prof.get('columns', 2) != 1:
        ov['columns'] = 1; ov['divx'] = []; notes.append('1-column page: profile_override columns=1')
    sx, sy = PW / W, PH / H
    if info['cols'] == 2:
        g = info['gutter'] * sx; run = [v * sx for v in (info.get('gutter_run') or [info['gutter']] * 2)]
        # override only when the profile's divider would cut text (990 px outside the text-free gutter)
        if not run[0] - 5 <= 990 <= run[1] + 5:
            ov['divx'] = int(round(g)); notes.append(f'column gutter at x={g:.0f} px (profile 990 cuts text): divx override')
    # content area: the profile's, unless it is taller than the page or text lies outside it
    c = list(prof.get('content') or [0, 0, PW, PH])
    if lines:
        tx0 = min(l['bbox'][0] for l in lines) * sx; tx1 = max(l['bbox'][2] for l in lines) * sx
        ty0 = min(l['bbox'][1] for l in lines) * sy; ty1 = max(l['bbox'][3] for l in lines) * sy
        need = [min(c[0], max(10, int(tx0) - 25)), min(c[1], max(10, int(ty0) - 25)),
                max(c[2], min(PW - 10, int(tx1) + 25)), max(c[3], min(PH - 10, int(ty1) + 25))]
    else:
        need = c
    need[3] = min(need[3], PH - 12)
    if need != c:
        ov['content'] = need; notes.append(f'content area {c} -> {need} (text outside the profile area or page shorter)')
    return base, ov, notes, dict(PH=PH, sx=sx, sy=sy, paper=paper)


# --------------------------------------------------------------------------- input images
def render(page, width):
    z = width / page.rect.width
    pix = page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False, colorspace=fitz.csRGB)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    return cv2.cvtColor(a, cv2.COLOR_RGB2BGR)


def make_input(page, mode, seed, curl, src_dir):
    img = render(page, RENDER_W)
    boxes = []
    if mode.startswith('photo'):
        ph, boxes = synth.photograph(img, seed=seed, hand='pencil' in mode, curl=curl, out_long=4000)
        p = os.path.join(src_dir, '01.jpg'); cv2.imwrite(p, ph, [cv2.IMWRITE_JPEG_QUALITY, 95])
    else:
        if 'pencil' in mode: boxes = synth.pencil(img, np.random.default_rng(seed))
        p = os.path.join(src_dir, '01.png'); cv2.imwrite(p, img)
    k = PW / RENDER_W
    return p, [[int(v * k) for v in b] for b in boxes]


# --------------------------------------------------------------------------- examkit run + parsing
def parse_ptxt(path):
    """blocks of c/p{n}.txt.  Blank lines inside a block are kept: `ek ocr` writes one when fix_line()
    returns '' (layout never writes blank lines), and they still stand for a layout row."""
    raw_lines = open(path, encoding='utf-8').read().split('\n')
    while raw_lines and not raw_lines[-1].strip(): raw_lines.pop()
    blocks, cur = [], None
    for raw in raw_lines:
        if raw.startswith('%'): continue
        if raw.startswith('#'):
            p = raw[1:].split()
            try: cur = dict(name=p[0], x0=int(p[1]), x1=int(p[2]), y0=int(p[3]), y1=int(p[4]), opts=p[5:], lines=[])
            except (IndexError, ValueError):            # OCR text that starts with '#': still a body line
                if cur is not None: cur['lines'].append(raw); cur.setdefault('hash_lines', 0); cur['hash_lines'] += 1
                continue
            blocks.append(cur); continue
        if cur is not None: cur['lines'].append(raw)
    return blocks


def ocr_text(line):
    """c/p{n}.txt body line -> (plain text as OCR read it, flags)"""
    fl = {}
    m = re.match(r'^\{([^}]*)\}', line)
    if m: line = line[m.end():]
    if re.search(r'«row \d+ y=\d+»', line): fl['unfilled'] = 1; line = re.sub(r'«row \d+ y=\d+»', '', line)
    if '«OCR 실패' in line: fl['failed'] = 1; line = re.sub(r'«OCR 실패[^»]*»', '', line)
    m = re.search(r'«OCR\? ', line)
    if m:
        fl['lowconf'] = 1; rest = line[m.end():]; k = rest.find('»')
        line = line[:m.start()] + (rest[:k] + rest[k + 1:] if k >= 0 else rest)
    line = re.sub(r'»\s*(\[[\d?]점\])', r' \1', line).replace('»', ' ')
    return norm(line), fl


def engine_fingerprint(kit):
    import hashlib
    h = hashlib.sha1()
    for f in sorted(glob.glob(os.path.join(kit, 'engine', '*.py')) + glob.glob(os.path.join(kit, 'engine', '*.js')) +
                    glob.glob(os.path.join(kit, 'profiles', '*.json')) + [os.path.join(kit, 'ek')]):
        if os.path.basename(f) == 'bench.py': continue
        h.update(os.path.basename(f).encode()); h.update(open(f, 'rb').read())
    return h.hexdigest()[:10]


def run_ek(args_, log, timeout=TIMEOUT, extra_env=None, kit=None):
    t = time.time()
    try:
        r = subprocess.run([os.path.join(kit or KIT, 'ek')] + args_, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout,
                           env=dict(os.environ, PYTHONUTF8='1', **(extra_env or {})))
        out, code = r.stdout, r.returncode
    except subprocess.TimeoutExpired as e:
        out, code = (e.stdout or b'').decode('utf-8', 'replace') if isinstance(e.stdout, bytes) else (e.stdout or ''), 'timeout'
    log.write(f'$ ek {" ".join(args_)}\n{out}\n[exit {code}, {time.time() - t:.1f}s]\n'); log.flush()
    return code, out, time.time() - t


def rows_of(exam, kit=None):
    eng = os.path.join(kit or KIT, 'engine')
    env = dict(os.environ, EXAM=exam, PYTHONPATH=eng + os.pathsep + exam, PYTHONUTF8='1', BENCH_KIT_ENG=eng)
    r = subprocess.run([sys.executable, os.path.abspath(__file__), '--rows-helper', '1'], env=env, capture_output=True, text=True, timeout=600)
    if r.returncode: raise RuntimeError('rows helper failed:\n' + r.stderr[-3000:])
    return json.loads(r.stdout.strip().split('\n')[-1])['1']


# --------------------------------------------------------------------------- matching + scoring
def overlap(a, b):
    """(vertical overlap / smaller height, horizontal overlap / smaller width) of boxes x0,y0,x1,y1"""
    vo = min(a[3], b[3]) - max(a[1], b[1]); ho = min(a[2], b[2]) - max(a[0], b[0])
    return vo / max(1, min(a[3] - a[1], b[3] - b[1])), ho / max(1, min(a[2] - a[0], b[2] - b[0]))


def inside_frac(a, b):
    """fraction of box a that lies inside box b"""
    w = max(0, min(a[2], b[2]) - max(a[0], b[0])); h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return w * h / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def match(ocr, gt):
    """greedy 1:1 matching by similarity (+ position bonus). returns list of (oi, gi, dist)"""
    cand = []
    for oi, o in enumerate(ocr):
        for gi, g in enumerate(gt):
            v, h = overlap(o['box'], g['box'])
            spatial = v >= 0.5 and h >= 0.3
            a, b = g['text'], o['text']
            if not spatial and sim_ub(a, b) < 0.35: continue
            L = max(len(a), len(b), 1)
            d = lev(a, b, cap=None if spatial else int(0.65 * L) + 1)
            s = 1 - d / L
            if s >= 0.35 or spatial: cand.append((s + (0.3 if spatial else 0), oi, gi, d))
    cand.sort(key=lambda q: -q[0])
    uo, ug, out = set(), set(), []
    for sc, oi, gi, d in cand:
        if oi in uo or gi in ug: continue
        uo.add(oi); ug.add(gi); out.append((oi, gi, d))
    return out


def score_page(gt_lines, ocr_lines, zones, pencil, images):
    M = match(ocr_lines, gt_lines)
    mo = {oi: (gi, d) for oi, gi, d in M}; mg = {gi: (oi, d) for oi, gi, d in M}
    lines = []
    for gi, g in enumerate(gt_lines):
        rec = dict(kind='match' if gi in mg else 'missed', gt=g['text'], cls=line_class(g['text']), zone=g['zone'],
                   gbox=[int(v) for v in g['box']], size=g['size'])
        if gi in mg:
            oi, d = mg[gi]; o = ocr_lines[oi]
            rec.update(ocr=o['text'], dist=d, obox=o['box'], flags=o['flags'], block=o['block'])
            covered = [gj for gj, g2 in enumerate(gt_lines) if gj != gi and inside_frac(g2['box'], o['box']) > 0.5]
            if covered: rec['ocr_covers'] = len(covered) + 1
        else:
            rec['dist'] = len(g['text'])
            # why missed: another (matched) OCR row covers it = rows merged; else the row was never found
            hit = [o for o in ocr_lines if inside_frac(g['box'], o['box']) > 0.5 or (overlap(o['box'], g['box'])[0] >= 0.5 and overlap(o['box'], g['box'])[1] >= 0.3)]
            rec['why'] = ('header/footer zone' if g['zone'] != 'body' else
                          'merged into another OCR row' if hit else 'no layout row')
        lines.append(rec)
    for oi, o in enumerate(ocr_lines):
        if oi in mo: continue
        b = o['box']
        why = 'other'
        if any(inside_frac(b, p) > 0.3 or inside_frac(p, b) > 0.5 for p in pencil): why = 'pencil mark'
        elif any(inside_frac(b, im) > 0.5 for im in images): why = 'text in picture (no text layer)'
        elif any(inside_frac(b, g['box']) > 0.6 for g in gt_lines): why = 'split row (part of a GT line)'
        elif not o['text']: why = 'empty / OCR failed'
        lines.append(dict(kind='extra', ocr=o['text'], obox=b, flags=o['flags'], why=why, block=o['block'], zone='body'))
    return lines


def summarise(lines):
    """CER etc. over GT lines (body zone unless zone='all')"""
    S = {}
    for zone in ('body', 'all'):
        L = [l for l in lines if l['kind'] != 'extra' and (zone == 'all' or l['zone'] == 'body')]
        d = {}
        for cls in ('all', 'hangul', 'latin'):
            G = [l for l in L if cls == 'all' or l['cls'] == cls]
            n = sum(len(l['gt']) for l in G); e = sum(l['dist'] for l in G)
            m = [l for l in G if l['kind'] == 'match']
            em = sum(l['dist'] for l in m); nm = sum(len(l['gt']) for l in m)
            d[cls] = dict(lines=len(G), chars=n, cer=round(e / n, 4) if n else None,
                          cer_matched=round(em / nm, 4) if nm else None,
                          exact=round(sum(l['dist'] == 0 for l in m) / len(G), 4) if G else None,
                          missed=sum(l['kind'] == 'missed' for l in G))
        S[zone] = d
    S['extra_lines'] = sum(l['kind'] == 'extra' for l in lines)
    S['extra_chars'] = sum(len(l.get('ocr') or '') for l in lines if l['kind'] == 'extra')
    return S


def run_page(job):
    doc, pdf, pno, mode, a = job['doc'], job['pdf'], job['pno'], job['mode'], job['args']
    d = os.path.join(a['work'], 'runs', doc, mode, f'p{pno:02d}')
    res_path = os.path.join(d, 'result.json'); run_path = os.path.join(d, 'run.json')
    if os.path.exists(res_path) and not a['force'] and not a.get('rescore'): return json.load(open(res_path))
    if os.path.exists(run_path) and a.get('rescore') and not a['force']:
        R = json.load(open(run_path))
        R['errors'] = [e for e in R['errors'] if not e.startswith(SCORE_ERR)]
    else:
        R = run_ek_page(job, d)
    if not R.get('skipped') and R.get('ran'):
        try: score_run(R, fitz.open(pdf)[pno - 1])
        except Exception: R['errors'].append(SCORE_ERR + 'scoring exception:\n' + traceback.format_exc())
    json.dump(R, open(res_path, 'w'), ensure_ascii=False, indent=1)
    return R


SCORE_ERR = '[score] '


def run_ek_page(job, d):
    """input image + exam folder + `ek auto` -> run record (also saved as run.json)"""
    doc, pdf, pno, mode, a = job['doc'], job['pdf'], job['pno'], job['mode'], job['args']
    if os.path.exists(d):
        if not os.path.exists(os.path.join(d, '.bench_run')): raise SystemExit(f'refusing to clear {d}: not a bench run dir')
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, 'src')); open(os.path.join(d, '.bench_run'), 'w').close()
    log = open(os.path.join(d, 'bench.log'), 'w')
    R = dict(doc=doc, pdf=os.path.basename(pdf), page=pno, mode=mode, dir=d, ok=False, notes=[], errors=[])
    try:
        page = fitz.open(pdf)[pno - 1]
        gl, info = gt_page(page)
        R['gt_info'] = {k: v for k, v in info.items() if k != 'images'}
        if info['nchar'] < 20 or info['bad'] > 0.3 * info['nchar']:
            R['skipped'] = 'no text layer' if info['nchar'] < 20 else 'unusable text layer (private-use glyphs)'
            json.dump(R, open(os.path.join(d, 'run.json'), 'w'), ensure_ascii=False, indent=1); return R
        base, ov, notes, geo = choose_profile(info, gl, job['input_mode'])
        R.update(profile=base, override=ov, notes=notes, cols=info['cols'], geo=geo)
        seed = a['seed'] + zlib.crc32(doc.encode()) % 1000 + pno
        t0 = time.time(); src, pencil = make_input(page, job['input_mode'], seed, a['curl'], os.path.join(d, 'src')); R['t_input'] = round(time.time() - t0, 1)
        R['pencil'] = pencil
        kit = a.get('kit') or KIT; R['kit'] = kit; R['engine'] = engine_fingerprint(kit)
        code, out, _ = run_ek(['new', d, base], log, kit=kit)
        cfgp = os.path.join(d, 'config.json'); cfg = json.load(open(cfgp, encoding='utf-8'))
        cfg['title'] = f'{doc} p{pno}'
        cfg['review_first'] = True                           # measures auto up to the review point (no build)
        if ov: cfg['profile_override'] = ov
        json.dump(cfg, open(cfgp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        code, out, sec = run_ek(['auto', d], log, extra_env=a.get('env'), kit=kit)
        R['ran'] = True
        if a.get('env'): R['env'] = a['env']
        R.update(exit=code, seconds=round(sec, 1))
        R['warp_msg'] = ' | '.join(l.strip() for l in out.split('\n') if re.match(r'\s*page \d+: .*(ok|scan|fail|not found|FAILED)', l) or 'FAILED' in l)[:400]
        R['warp_done'] = os.path.exists(os.path.join(d, 'scan', 'w1.png'))
        R['layout_msg'] = ' | '.join(l.strip() for l in out.split('\n') if re.match(r'page \d+: divx', l))
        R['dewarp_msg'] = ' | '.join(l.strip() for l in out.split('\n') if 'tracked rows' in l)
        if 'Traceback' in out:
            R['errors'].append('traceback in ek auto output:\n' + out[out.index('Traceback'):][-4000:])
        if code not in (0, 2):
            R['errors'].append(f'ek auto exit {code}:\n' + out[-3000:])
        # warp accuracy: rendered page vs straightened scan (pencil areas whitened in both)
        PH = geo['PH']
        if R['warp_done']:
            truth = cv2.resize(cv2.cvtColor(render(page, PW), cv2.COLOR_BGR2GRAY), (PW, PH), interpolation=cv2.INTER_AREA)
            for key, f in (('warp', 'w1_raw.png'), ('final', 'w1.png')):
                p = os.path.join(d, 'scan', f)
                if not os.path.exists(p): continue
                sc = cv2.imread(p, 0)
                if sc is None or sc.shape != truth.shape: R['errors'].append(f'{f} has shape {None if sc is None else sc.shape}, expected {truth.shape}'); continue
                t2, s2 = truth.copy(), sc.copy()
                for x0, y0, x1, y1 in pencil:
                    t2[max(0, y0 - 10):y1 + 10, max(0, x0 - 10):x1 + 10] = 255; s2[max(0, y0 - 10):y1 + 10, max(0, x0 - 10):x1 + 10] = 255
                ae = synth.align_error(t2, s2, step=160, win=150)
                R[f'align_{key}'] = None if ae is None else [round(ae[0], 2), round(ae[1], 2), ae[2]]
            if 'align_warp' not in R and 'align_final' in R: R['align_warp'] = R['align_final']
    except Exception:
        R['errors'].append('bench exception:\n' + traceback.format_exc())
    json.dump(R, open(os.path.join(d, 'run.json'), 'w'), ensure_ascii=False, indent=1)
    return R


def check_boxes(d):
    """boxes that `ek layout` put into p1.py (rect / bogi), each with the longest unbroken vertical ink run
    on its left and right side in the scan, as a share of the box height: a printed box side is ~1, the
    ragged edge of justified text (a false box) is a few glyph heights"""
    out = []
    try:
        src = open(os.path.join(d, 'p1.py'), encoding='utf-8').read()
        g = cv2.imread(os.path.join(d, 'scan', 'w1.png'), 0)
    except OSError: return out
    if g is None: return out
    for m in re.finditer(r'^\s*s \+= (rect|bogi)\((\d+), (\d+), (\d+), (\d+)(.*)\)\s*$', src, re.M):
        kind = m.group(1); x0, y0, x1, y1 = (int(m.group(i)) for i in range(2, 6))
        runs = []
        for x in (x0, x1):
            best = 0
            for xx in range(max(0, x - 12), min(g.shape[1], x + 13), 3):        # the rule may sit a few px off
                band = (g[y0 + 4:max(y0 + 5, y1 - 4), max(0, xx - 2):xx + 3] < 150).any(1)
                cur = 0
                for v in band:
                    cur = cur + 1 if v else 0; best = max(best, cur)
            runs.append(round(best / max(1, y1 - y0 - 8), 2))
        sides = sum(r_ >= 0.6 for r_ in runs)
        out.append(dict(kind=kind, box=[x0, y0, x1, y1], top_frame='top=False' in m.group(6), side_runs=runs,
                        printed_sides=sides, suspect=sides == 0 and y1 - y0 > 120))
    return out


def score_run(R, page):
    """c/p1.txt of a finished run vs the page's text layer -> R['lines'], R['summary']"""
    d = R['dir']; geo = R['geo']; sx, sy, PH = geo['sx'], geo['sy'], geo['PH']
    gl, info = gt_page(page)
    ptxt = os.path.join(d, 'c', 'p1.txt')
    if not os.path.exists(ptxt):
        R['errors'].append(SCORE_ERR + 'no c/p1.txt (layout did not run)'); return
    blocks = parse_ptxt(ptxt)
    try:
        lay = rows_of(d, R.get('kit'))
    except Exception as e:
        lay = None; R['errors'].append(SCORE_ERR + f'rows helper: {e}')
    R['blocks'] = len(blocks)
    R['box_blocks'] = sum(1 for b in blocks if any(o.startswith('cr=') for o in b['opts']))
    R['boxes'] = check_boxes(d)
    if lay: R['divx'], R['divider_top'] = lay['divx'], lay['divider_top']
    ocr_lines = []
    lb = [B for c in lay['cols'] for B in c['blocks']] if lay else []
    if lay and len(lb) != len(blocks): R['errors'].append(SCORE_ERR + f'layout re-run gave {len(lb)} blocks, c/p1.txt has {len(blocks)}')
    for bi, b in enumerate(blocks):
        rows = lb[bi]['rows'] if bi < len(lb) and len(lb[bi]['rows']) == len(b['lines']) else None
        if rows is None and lay: R['errors'].append(SCORE_ERR + f'block {b["name"]}: {len(b["lines"])} text lines but {len(lb[bi]["rows"]) if bi < len(lb) else "?"} layout rows: boxes interpolated')
        for i, l in enumerate(b['lines']):
            t, fl = ocr_text(l)
            if not l.strip(): fl['blank_line'] = 1
            if rows: r = rows[i]; box = [r['l'], r['top'], r['r'], r['bot']]
            else:
                h = (b['y1'] - b['y0']) / max(1, len(b['lines'])); box = [b['x0'], int(b['y0'] + i * h), b['x1'], int(b['y0'] + (i + 1) * h)]
            ocr_lines.append(dict(text=t, flags=fl, box=[int(v) for v in box], block=b['name']))
    # GT in scan px + zone (what the layout searched: content area, rows above the divider top skipped on page 1)
    fr = lay['frame'] if lay else list(load_profile(R['profile']).get('content') or [0, 0, PW, PH])
    dtop = lay['divider_top'] if lay else fr[1]
    for g in gl:
        g['box'] = [g['bbox'][0] * sx, g['bbox'][1] * sy, g['bbox'][2] * sx, g['bbox'][3] * sy]
        cy = (g['box'][1] + g['box'][3]) / 2; cx = (g['box'][0] + g['box'][2]) / 2
        g['zone'] = ('header' if cy < max(fr[1] + 10, dtop + 5 if info['cols'] == 2 else 0) else
                     'footer' if cy > fr[3] - 12 else 'margin' if cx < fr[0] - 30 or cx > fr[2] + 30 else 'body')
    imgs = [[v * (sx if k % 2 == 0 else sy) for k, v in enumerate(b_)] for b_ in info['images']]
    R['lines'] = score_page(gl, ocr_lines, None, R.get('pencil', []), imgs)
    R['summary'] = summarise(R['lines'])
    R['ocr_lines'] = len(ocr_lines)
    R['lowconf_lines'] = sum(1 for o in ocr_lines if o['flags'].get('lowconf'))
    R['failed_lines'] = sum(1 for o in ocr_lines if o['flags'].get('failed') or o['flags'].get('unfilled'))
    R['blank_lines'] = sum(1 for o in ocr_lines if o['flags'].get('blank_line'))
    R['ok'] = not [e for e in R['errors'] if not e.startswith(SCORE_ERR)]


# --------------------------------------------------------------------------- error categories
def jamo(c):
    k = ord(c) - 0xAC00; return k // 588, (k % 588) // 28, k % 28


def op_category(op, g, o):
    if op == 'D':
        c = char_cat(g)
        return {'space': 'space missing', 'punct': 'punctuation missing', 'circled': 'circled mark missing/misread',
                'hangul': 'Hangul syllable missing', 'latin': 'Latin letter missing', 'digit': 'digit missing',
                'hanja': 'Hanja (漢字) missing'}.get(c, f'{c} missing')
    if op == 'I':
        c = char_cat(o)
        return {'space': 'space extra', 'punct': 'punctuation extra', 'circled': 'circled mark extra',
                'hangul': 'Hangul syllable extra', 'latin': 'Latin letter extra', 'digit': 'digit extra'}.get(c, f'{c} extra')
    cg, co = char_cat(g), char_cat(o)
    if 'circled' in (cg, co): return 'circled mark missing/misread'
    if cg == co == 'hangul':
        a, b = jamo(g), jamo(o); diff = [i for i in range(3) if a[i] != b[i]]
        if len(diff) > 1: return 'Hangul: 2-3 jamo differ'
        return ['Hangul: initial consonant differs', 'Hangul: vowel differs', 'Hangul: final consonant (받침) differs'][diff[0]]
    if cg == co == 'latin': return 'Latin: case only' if g.lower() == o.lower() else 'Latin letter confused'
    if cg == co == 'punct': return 'punctuation confused'
    if cg == co: return f'{cg} confused'
    if 'space' in (cg, co): return 'space <-> character'
    return f'{cg} -> {co}'


def line_patterns(ops):
    pats = []
    k = 0
    while k < len(ops) and ops[k][0] == 'D': k += 1
    if k >= 3: pats.append('line start cut (>=3 chars)')
    k = 0
    while k < len(ops) and ops[-1 - k][0] == 'D': k += 1
    if k >= 3: pats.append('line end cut (>=3 chars)')
    k = 0
    while k < len(ops) and ops[-1 - k][0] == 'I': k += 1
    if k >= 3: pats.append('junk appended at line end (>=3 chars)')
    return pats


# --------------------------------------------------------------------------- crops
FONT = None


def font(size=26):
    from PIL import ImageFont
    for f in (os.path.join(KIT, 'vendor', 'hdot', 'fonts', 'hcrdotum-normal.woff'), os.path.join(KIT, 'vendor', 'hanb', 'fonts', 'hanbatang-normal.woff')):
        try: return ImageFont.truetype(f, size)
        except Exception: pass
    return ImageFont.load_default()


def crop_line(rec, res, path):
    from PIL import Image, ImageDraw
    sc = cv2.imread(os.path.join(res['dir'], 'scan', 'w1.png'), 0)
    if sc is None: return False
    boxes = [b for b in (rec.get('obox'), rec.get('gbox')) if b]
    x0 = max(0, min(b[0] for b in boxes) - 14); x1 = min(sc.shape[1], max(b[2] for b in boxes) + 14)
    y0 = max(0, min(b[1] for b in boxes) - 10); y1 = min(sc.shape[0], max(b[3] for b in boxes) + 10)
    crop = cv2.cvtColor(sc[y0:y1, x0:x1], cv2.COLOR_GRAY2RGB)
    for b, col in ((rec.get('gbox'), (0, 160, 0)), (rec.get('obox'), (220, 0, 0))):
        if b: cv2.rectangle(crop, (b[0] - x0, b[1] - y0), (b[2] - x0, b[3] - y0), col, 1)
    s = min(1.0, 1600 / max(1, crop.shape[1])); crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ft = font(26); ops = align(rec['gt'], rec.get('ocr') or '') if rec.get('gt') else [('I', '', c, 0) for c in rec.get('ocr', '')]
    W = max(crop.shape[1], 120 + 22 * max(len(rec.get('gt') or ''), len(rec.get('ocr') or '')) // 1)
    W = min(W, 2400); H = crop.shape[0] + 3 * 40 + 10
    im = Image.new('RGB', (W, H), (255, 255, 255)); im.paste(Image.fromarray(crop), (0, 0))
    dr = ImageDraw.Draw(im); y = crop.shape[0] + 8
    dr.text((4, y), f"{res['doc']} {res['mode']} p{res['page']}  d={rec['dist']}/{len(rec.get('gt') or '')}  green=GT box red=OCR row", font=font(18), fill=(90, 90, 90))
    for label, side in (('GT ', 'g'), ('OCR', 'o')):
        y += 36 if label == 'GT ' else 40
        x = 4; dr.text((x, y), label + ':', font=ft, fill=(0, 0, 0)); x += 70
        for op, g, o, _ in ops:
            c = g if side == 'g' else o
            if not c: continue
            col = (0, 0, 0) if op == 'M' else (210, 0, 0)
            if c == ' ' and op != 'M': dr.rectangle([x, y + 4, x + 9, y + 28], fill=(255, 190, 190)); x += 10; continue
            dr.text((x, y), c, font=ft, fill=col); x += ft.getlength(c)
            if x > W - 20: break
    im.save(path); return True


# --------------------------------------------------------------------------- report
def mode_rank(m):
    b, _, t = m.partition('#'); o = ['scan', 'scan+pencil', 'photo', 'photo+pencil']
    return (o.index(b) if b in o else 9, t)


def agg(results):
    lines = [l for r in results for l in r.get('lines', [])]
    s = summarise(lines) if lines else None
    pages = len(results)
    warp_ok = sum(1 for r in results if r.get('warp_ok'))
    secs = [r['seconds'] for r in results if r.get('seconds') is not None]
    al = [r['align_final'][0] for r in results if r.get('align_final')]
    return dict(n_pages=pages, summary=s, warp_ok=warp_ok, sec_per_page=round(float(np.mean(secs)), 1) if secs else None,
                align_median_px=round(float(np.median(al)), 2) if al else None,
                blocks_per_page=round(float(np.mean([r.get('blocks', 0) for r in results])), 1),
                lowconf_lines=sum(r.get('lowconf_lines', 0) for r in results),
                crashes=sum(1 for r in results if r.get('errors') and not r.get('ok')))


def pct(v): return '–' if v is None else f'{100 * v:.1f}'


CIRC_NUM = '①②③④⑤⑥⑦⑧⑨'


EXP = defaultdict(list)          # pattern -> [(result, line)] examples (filled by patterns())


def patterns(res):
    """counts of specific, attributable error patterns per mode: (hits, opportunities)"""
    P = defaultdict(lambda: defaultdict(lambda: [0, 0])); EXP.clear()
    for r in res:
        m = r['mode']
        for l in r.get('lines', []):
            if l['kind'] != 'match': continue
            g, o = l['gt'], l.get('ocr') or ''
            def add(k, hit):
                P[m][k][0] += bool(hit); P[m][k][1] += 1
                if hit and len(EXP[k]) < 3 and 'flagged' not in k and 'bad line' not in k: EXP[k].append((r, l))
            mg = re.match(r'^\((\d)\)', g)
            if mg:
                add('"(N)" choice number rewritten as a circled number', o[:1] and o[0] in CIRC_NUM)
                add('"(N)" choice number -> circled number with the WRONG digit', o[:1] and o[0] in CIRC_NUM and CIRC_NUM.index(o[0]) + 1 != int(mg.group(1)))
            if re.match(r'^[ㄱ-ㅎ]\.', g): add('"ㄱ." 〈보기〉 item marker dropped/misread', not re.match(r'^[ㄱ-ㅎ]\.', o))
            if g[:1] in CIRC_NUM and g[:1]: add('leading ①-⑨ lost or wrong', o[:1] != g[:1])
            for c in re.findall('[㉠-㉭ⓐ-ⓩ]', g): add('circled reference mark (㉠ ⓐ) not reproduced', c not in o)
            hj = re.findall('[\u4e00-\u9fff]', g)
            if hj:
                P[m]['Hanja characters dropped'][0] += max(0, len(hj) - len(re.findall('[\u4e00-\u9fff]', o))); P[m]['Hanja characters dropped'][1] += len(hj)
                add('Hanja line left with an empty "()" / "[]"', re.search(r'\(\s*\)|\[\s*\]', o))
            n = g.count('하였')
            if n: P[m]['"하였" read as "하었"'][0] += min(n, o.count('하었')); P[m]['"하였" read as "하었"'][1] += n
            if '옳은' in g: add('"옳은" misread (옮은 …)', '옳은' not in o)
            if l['cls'] == 'latin':
                d = re.findall(r'\w*?([a-z])\1\w*', g)
                for w in re.findall(r'[A-Za-z]*([a-z])\1[A-Za-z]*', g): pass
                for w in re.finditer(r'[A-Za-z]*?([a-z])\1[A-Za-z]*', g):
                    add('Latin word with a double letter (ll, tt, ff ...) misread', w.group(0) not in o)
            ops = None
            if ' ' in g:
                ops = align(g, o)
                miss = sum(1 for op, a_, b_, _ in ops if op == 'D' and a_ == ' ')
                P[m][f'word spaces lost ({l["cls"]} lines)'][0] += miss; P[m][f'word spaces lost ({l["cls"]} lines)'][1] += g.count(' ')
            flagged = bool(l.get('flags', {}).get('lowconf') or l.get('flags', {}).get('failed'))
            if l['dist'] / max(1, len(g)) > 0.3: add('bad line (CER > 30 %) flagged «OCR?»/«OCR 실패» for review', flagged)
            if flagged: add('flagged «OCR?» line that was in fact correct', l['dist'] == 0)
    return {m: {k: v for k, v in d.items()} for m, d in P.items()}


def report(work, curl):
    allres = []
    for p in sorted(glob.glob(os.path.join(work, 'runs', '*', '*', 'p*', 'result.json'))):
        try: allres.append(json.load(open(p)))
        except Exception as e: print('bad result', p, e)
    skipped = [r for r in allres if r.get('skipped')]
    res = [r for r in allres if not r.get('skipped')]
    for r in res:
        lim = 2.5 + (0.8 * curl if r['mode'].startswith('photo') else 0)
        r.setdefault('lines', [])
        r['warp_ok'] = bool(r.get('warp_done') and r.get('align_final') and r['align_final'][0] <= lim)
    docs = sorted({r['doc'] for r in res}); modes = sorted({r['mode'] for r in res}, key=mode_rank)
    table = []
    for doc in docs:
        for m in modes:
            rr = [r for r in res if r['doc'] == doc and r['mode'] == m]
            if rr: table.append(dict(doc=doc, mode=m, pages=[r['page'] for r in rr], **agg(rr)))
    per_mode = {m: agg([r for r in res if r['mode'] == m]) for m in modes}
    # error categories (matched lines, body + all zones), confusion pairs, line-level patterns
    cats = defaultdict(lambda: Counter()); conf = defaultdict(Counter); pats = defaultdict(Counter)
    linecats = defaultdict(Counter); examples = defaultdict(list)
    for r in res:
        for l in r.get('lines', []):
            m = r['mode']
            if l['kind'] == 'missed':
                linecats[m][f"GT line missed: {l['why']}"] += 1; cats[m][f"missed line ({l['why']})"] += len(l['gt']); continue
            if l['kind'] == 'extra':
                linecats[m][f"extra OCR line: {l['why']}"] += 1; continue
            if l['dist'] == 0: continue
            ops = align(l['gt'], l['ocr'])
            seen = set()
            for op, g, o, _ in ops:
                if op == 'M': continue
                c = op_category(op, g, o); cats[m][c] += 1
                conf[m][(g or '∅', o or '∅')] += 1
                if c not in seen and len(examples[c]) < 400: examples[c].append((r, l)); seen.add(c)
            for p in line_patterns(ops): pats[m][p] += 1
            if l.get('ocr_covers'): linecats[m]['OCR row spans several GT lines (rows merged)'] += 1
        for bx in r.get('boxes', []):
            linecats[r['mode']]['layout box (rect/bogi) drawn'] += 1
            if bx['printed_sides'] == 0: linecats[r['mode']]['layout box with NO printed vertical side in the scan (false box)'] += 1
            elif bx['printed_sides'] == 1: linecats[r['mode']]['layout box with only ONE printed side (rect() adds a side the original lacks)'] += 1
        if r.get('blank_lines'): linecats[r['mode']]['ek ocr wrote an EMPTY line (build.parse drops it -> later lines shift a row)'] += r['blank_lines']
        fl = Counter(k for l in r.get('lines', []) if l.get('flags') for k in l['flags'])
        for k, txt in (('lowconf', 'OCR line flagged «OCR? ..» (low confidence)'), ('failed', 'OCR line «OCR 실패» (nothing read)')):
            if fl[k]: linecats[r['mode']][txt] += fl[k]
    tot = Counter(); [tot.update(c) for c in cats.values()]
    totconf = Counter(); [totconf.update(c) for c in conf.values()]
    # worst lines (matched, gt >= 6 chars), at most 3 per page
    cand = []
    for r in res:
        for l in r.get('lines', []):
            if l['kind'] == 'match' and len(l['gt']) >= 6 and l['dist'] > 0:
                cand.append((l['dist'] / len(l['gt']), l['dist'], r, l))
    cand.sort(key=lambda q: (-q[0], -q[1]))
    worst, per = [], Counter()
    wd = os.path.join(work, 'worst'); os.makedirs(wd, exist_ok=True)
    for f in glob.glob(os.path.join(wd, '*.png')): os.remove(f)
    seen_gt = set()
    for cer, dist, r, l in cand:
        key = (r['doc'], r['page'])                     # the same line in scan/photo/pencil counts once
        if per[key] >= 3 or (r['doc'], r['page'], l['gt']) in seen_gt: continue
        per[key] += 1; seen_gt.add((r['doc'], r['page'], l['gt']))
        path = os.path.join(wd, f"{len(worst) + 1:02d}_{r['doc']}_{r['mode']}_p{r['page']}.png")
        try: crop_line(l, r, path)
        except Exception as e: path = f'(crop failed: {e})'
        worst.append(dict(doc=r['doc'], mode=r['mode'], page=r['page'], cer=round(cer, 3), gt=l['gt'], ocr=l['ocr'], crop=path))
        if len(worst) >= 20: break
    # one example crop for each frequent category (the shortest line that shows it)
    ed = os.path.join(work, 'examples'); os.makedirs(ed, exist_ok=True)
    for f in glob.glob(os.path.join(ed, '*.png')): os.remove(f)
    ex_out = {}
    for c, _ in tot.most_common(14):
        if c.startswith('missed line'): continue
        ex = sorted(examples.get(c, []), key=lambda q: (q[1]['dist'] > 3, len(q[1]['gt'])))
        ex = [q for q in ex if len(q[1]['gt']) >= 8][:3] or ex[:3]
        out = []
        for k, (r, l) in enumerate(ex):
            path = os.path.join(ed, re.sub(r'[^\w.+-]+', '_', c)[:50] + f'_{k + 1}.png')
            try: crop_line(l, r, path)
            except Exception as e: path = f'(crop failed: {e})'
            out.append(dict(doc=r['doc'], mode=r['mode'], page=r['page'], gt=l['gt'], ocr=l['ocr'], crop=path))
        ex_out[c] = out
    failures = [dict(doc=r['doc'], mode=r['mode'], page=r['page'], dir=r['dir'], errors=r['errors']) for r in res if r.get('errors')]
    pat = patterns(res)
    for k, exs in EXP.items():
        out = []
        for j, (r, l) in enumerate(exs):
            path = os.path.join(ed, 'pattern_' + re.sub(r'[^\w.+-]+', '_', k)[:50] + f'_{j + 1}.png')
            try: crop_line(l, r, path)
            except Exception as e: path = f'(crop failed: {e})'
            out.append(dict(doc=r['doc'], mode=r['mode'], page=r['page'], gt=l['gt'], ocr=l.get('ocr'), crop=path))
        ex_out['pattern: ' + k] = out
    notes = sorted({(r['doc'], n) for r in res for n in r.get('notes', [])})
    rep = dict(generated=time.strftime('%Y-%m-%d %H:%M'), work=work, table=table, per_mode=per_mode,
               categories={m: dict(c.most_common()) for m, c in cats.items()},
               categories_total=dict(tot.most_common()),
               confusions=[dict(gt=g, ocr=o, n=n) for (g, o), n in totconf.most_common(60)],
               line_patterns={m: dict(c) for m, c in pats.items()}, line_categories={m: dict(c) for m, c in linecats.items()},
               attributable=pat,
               worst=worst, examples=ex_out, failures=failures, skipped=[dict(doc=r['doc'], page=r['page'], why=r['skipped']) for r in skipped],
               notes=[dict(doc=d, note=n) for d, n in notes],
               pages=[{k: v for k, v in r.items() if k != 'lines'} for r in res])
    json.dump(rep, open(os.path.join(work, 'report.json'), 'w'), ensure_ascii=False, indent=1)
    # ---- markdown
    M = [f'# examkit real-world benchmark\n', f'{rep["generated"]} · work dir `{work}` · {len(res)} page runs, {len(skipped)} skipped pages\n',
         'Ground truth = the PDF text layer regrouped into visual lines. **CER** = (edits on matched lines + characters of '
         'missed GT lines) / GT characters, *body* zone only (the layout skips page-1 rows above the column divider and '
         'everything outside the profile content area; those GT lines are in the "all zones" numbers). '
         '"matched" = CER over matched lines only. Extra OCR lines are not in the CER. '
         f'Warp ok = pipeline straightened the page and the median residual vs. the original is <= 2.5 px (+0.8 x curl={curl} for photos).\n',
         '## Results per document and mode\n',
         '| document | mode | pages | GT lines | CER body | matched | Hangul | Latin | CER all zones | exact % | missed | extra | warp ok | warp med px | blocks/pg | s/page |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for t in table + [dict(doc='**ALL**', mode=m, pages=[None] * v['n_pages'], **v) for m, v in per_mode.items()]:
        s = t['summary']
        if not s: M.append(f"| {t['doc']} | {t['mode']} | {len(t['pages'])} | – | (no scored lines) | | | | | | | | {t['warp_ok']}/{len(t['pages'])} | | | {t['sec_per_page']} |"); continue
        b, a_ = s['body'], s['all']
        M.append(f"| {t['doc']} | {t['mode']} | {len(t['pages'])} | {b['all']['lines']} | {pct(b['all']['cer'])} | {pct(b['all']['cer_matched'])} | "
                 f"{pct(b['hangul']['cer'])} | {pct(b['latin']['cer'])} | {pct(a_['all']['cer'])} | {pct(b['all']['exact'])} | {b['all']['missed']} | "
                 f"{s['extra_lines']} | {t['warp_ok']}/{len(t['pages'])} | {t['align_median_px']} | {t['blocks_per_page']} | {t['sec_per_page']} |")
    M.append('\n(CER, matched, Hangul, Latin, exact in %; Hangul/Latin = GT lines whose letters are >=30 % Hangul / otherwise Latin.)\n')
    eng = sorted({(r['mode'], r.get('kit') or KIT, r.get('engine', '?')) for r in res})
    M.append('Engine per mode (kit path, fingerprint of engine/*.py|js, profiles, ek): ' +
             '; '.join(f'{m}: `{k}` {e}' for m, k, e in eng) + '. s/page is wall time of `ek auto` on a shared 4-core machine '
             '(load average 13-30 during these runs), so treat it as an upper bound.\n')
    M.append('## Character error categories (matched lines; missed lines in characters)\n')
    M.append('| category | ' + ' | '.join(modes) + ' | total |'); M.append('|---|' + '---|' * (len(modes) + 1))
    for c, n in tot.most_common(30):
        M.append(f'| {c} | ' + ' | '.join(str(cats[m][c]) for m in modes) + f' | {n} |')
    M.append('\n## Line-level findings\n')
    M.append('| finding | ' + ' | '.join(modes) + ' |'); M.append('|---|' + '---|' * len(modes))
    allk = Counter(); [allk.update(linecats[m]) for m in modes]; [allk.update(pats[m]) for m in modes]
    for k, _ in allk.most_common():
        M.append(f'| {k} | ' + ' | '.join(str(linecats[m][k] + pats[m][k]) for m in modes) + ' |')
    M.append('\n## Attributable patterns (hits / opportunities on matched lines)\n')
    keys = sorted({k for m in modes for k in pat.get(m, {})})
    M.append('| pattern | ' + ' | '.join(modes) + ' |'); M.append('|---|' + '---|' * len(modes))
    for k in keys:
        cells = []
        for m in modes:
            h, n = pat.get(m, {}).get(k, [0, 0])
            cells.append(f'{h}/{n} ({100 * h / n:.0f} %)' if n else '–')
        M.append(f'| {k} | ' + ' | '.join(cells) + ' |')
    M.append('\n## Most frequent confusions (GT -> OCR, all modes; ∅ = nothing)\n')
    M.append('| GT | OCR | count |'); M.append('|---|---|---|')
    show = lambda c: '␠' if c == ' ' else c.replace('|', '\\|')
    for (g, o), n in totconf.most_common(40): M.append(f'| {show(g)} | {show(o)} | {n} |')
    M.append('\n## Examples per category\n')
    for c, ex in ex_out.items():
        M.append(f'**{c}**\n')
        for e in ex: M.append(f"- {e['doc']} {e['mode']} p{e['page']}: GT `{e['gt']}`  \n  OCR `{e['ocr']}`  \n  crop: `{e['crop']}`")
        M.append('')
    M.append('## 20 worst lines\n')
    for k, w in enumerate(worst, 1):
        M.append(f"{k}. {w['doc']} {w['mode']} p{w['page']} CER {w['cer']:.2f}  \n   GT `{w['gt']}`  \n   OCR `{w['ocr']}`  \n   `{w['crop']}`")
    M.append('\n## Failures, crashes, warnings\n')
    if not failures: M.append('none')
    for f in failures:
        M.append(f"- {f['doc']} {f['mode']} p{f['page']} (`{f['dir']}`):")
        for e in f['errors']: M.append('  ```\n  ' + e.strip().replace('\n', '\n  ')[-2500:] + '\n  ```')
    M.append('\n## Pages: profile and pipeline\n')
    M.append('| doc | mode | page | profile | override | warp | align warp/final px (med, p95) | layout | blocks | OCR lines | low-conf | s |')
    M.append('|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in sorted(res, key=lambda r: (r['doc'], mode_rank(r['mode']), r['page'])):
        M.append(f"| {r['doc']} | {r['mode']} | {r['page']} | {r.get('profile')} | `{json.dumps(r.get('override', {}), ensure_ascii=False)}` | "
                 f"{'ok' if r.get('warp_ok') else 'FAIL' if not r.get('warp_done') else 'poor'}: {r.get('warp_msg', '')[:70]} | "
                 f"{r.get('align_warp') and r['align_warp'][:2]} / {r.get('align_final') and r['align_final'][:2]} | {r.get('layout_msg', '')[:80]} | "
                 f"{r.get('blocks')} | {r.get('ocr_lines')} | {r.get('lowconf_lines')} | {r.get('seconds')} |")
    M.append('\n## Profile fit notes\n')
    for d, n in notes: M.append(f'- {d}: {n}')
    if skipped:
        M.append('\n## Skipped pages\n')
        for r in skipped: M.append(f"- {r['doc']} p{r['page']} ({r['mode']}): {r['skipped']}")
    open(os.path.join(work, 'report.md'), 'w', encoding='utf-8').write('\n'.join(M) + '\n')
    print('report:', os.path.join(work, 'report.md'))
    return rep


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('pdf_dir'); ap.add_argument('work_dir')
    ap.add_argument('--photo', action='store_true'); ap.add_argument('--pencil', action='store_true')
    ap.add_argument('--pages', type=int, default=3)
    ap.add_argument('--page-map', help='JSON file {"<pdf stem>": [page numbers]} overriding --pages for those PDFs')
    ap.add_argument('--only', nargs='*', help='PDF stems to run')
    ap.add_argument('--jobs', type=int, default=1); ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--curl', type=float, default=8.0)
    ap.add_argument('--force', action='store_true'); ap.add_argument('--report-only', action='store_true')
    ap.add_argument('--rescore', action='store_true', help='score existing runs again (no ek run) and rebuild the report')
    ap.add_argument('--env', nargs='*', default=[], help='KEY=VALUE environment for `ek auto` (e.g. OCR_RESPACE=0: engine switches, for ablations)')
    ap.add_argument('--kit', help='examkit tree to run (default: the one bench.py is in); e.g. a frozen copy while others edit the engine')
    ap.add_argument('--tag', default='', help='suffix for the mode name (results of an --env ablation are kept apart)')
    a = ap.parse_args()
    work = os.path.abspath(a.work_dir); os.makedirs(work, exist_ok=True)
    if os.path.commonpath([work, KIT]) == KIT: raise SystemExit('work_dir must be outside the examkit tree (exam content is never stored in the repo)')
    if not a.report_only:
        imode = ('photo' if a.photo else 'scan') + ('+pencil' if a.pencil else '')
        mode = imode + (f'#{a.tag}' if a.tag else '')
        env = dict(kv.split('=', 1) for kv in a.env)
        pmap = json.load(open(a.page_map)) if a.page_map else {}
        jobs = []
        for pdf in sorted(glob.glob(os.path.join(a.pdf_dir, '*.pdf'))):
            stem = os.path.splitext(os.path.basename(pdf))[0]
            if a.only and stem not in a.only: continue
            try: n = len(fitz.open(pdf))
            except Exception as e: print('cannot open', pdf, e); continue
            pages = [p for p in pmap.get(stem, range(1, a.pages + 1)) if 1 <= p <= n]
            jobs += [dict(doc=stem, pdf=os.path.abspath(pdf), pno=p, mode=mode, input_mode=imode,
                          args=dict(work=work, force=a.force, rescore=a.rescore, seed=a.seed, curl=a.curl, env=env,
                                    kit=os.path.abspath(a.kit) if a.kit else None)) for p in pages]
        print(f'{len(jobs)} page runs ({mode}), jobs={a.jobs}', flush=True)
        t0 = time.time()

        def show(r):
            s = r.get('summary', {}).get('body', {}).get('all', {}) if r.get('summary') else {}
            print(f"  {r['doc']} p{r['page']} {r['mode']}: " + (f"skipped ({r['skipped']})" if r.get('skipped') else
                  f"CER {pct(s.get('cer'))}% exact {pct(s.get('exact'))}% missed {s.get('missed')} "
                  f"extra {r.get('summary', {}).get('extra_lines')} {r.get('seconds')}s" + (' ERRORS' if r.get('errors') else '')), flush=True)
        if a.jobs > 1:
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(a.jobs) as ex:
                for r in ex.map(run_page, jobs): show(r)
        else:
            for j in jobs: show(run_page(j))
        print(f'done in {time.time() - t0:.0f}s', flush=True)
    report(work, a.curl)


if __name__ == '__main__':
    main()
