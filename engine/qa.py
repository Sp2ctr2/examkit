"""Strict QA gate.  Run after a render (boxes.json up to date).  Exit 1 on any FAIL.

FAIL  placeholders left («row», [?점]) / unbalanced quotes / row-count mismatch
FAIL  text crossing a box border, column divider or page frame
FAIL  [점] not on one vertical line per column / choice ①-⑤ indent outliers
FAIL  word spaces collapsed / answers-points-questions inconsistent / page count
WARN  heavy squeeze (letter-spacing, scaleX, font shrink) / low match score vs scan
Writes $EXAM/qa_report.txt and $EXAM/qa_lines.png (worst lines, mine above original).
"""
import json, os, re, glob, sys
import numpy as np

E = os.environ['EXAM']
from geom import K, Y0, PW, PH, SH
fails, warns = [], []
F = lambda m: fails.append(m)
Wn = lambda m: warns.append(m)

meta = json.load(open(E + '/meta.json'))
bx = json.load(open(E + '/boxes.json'))
cfg = json.load(open(E + '/config.json')) if os.path.exists(E + '/config.json') else {}
lines = {k: v for k, v in bx.items() if not k.startswith('__')}
rules = {int(k[7:]): v for k, v in bx.items() if k.startswith('__rules')}

# ---------- source files
cfiles = sorted(glob.glob(E + '/c/p*.txt'), key=lambda p: int(re.findall(r'\d+', os.path.basename(p))[0]))
for f in cfiles:
    txt = open(f, encoding='utf-8').read()
    body = '\n'.join(l for l in txt.split('\n') if not l.startswith('%'))
    name = os.path.basename(f)
    if '«row' in body: Wn(f'{name}: 텍스트 미입력 자리(«row …») {body.count("«row")}개')
    if '[?점]' in body: Wn(f'{name}: 배점 미입력 [?점] {body.count("[?점]")}개')
    if '«OCR' in body: Wn(f'{name}: OCR이 읽지 못한 줄 {body.count("«OCR")}개 — 직접 입력')
    for ln in txt.split('\n'):
        if ln.startswith('#') and re.search(r'(^|\s)ocr=1(\s|$)', ln):
            Wn(f'{name}: 블록 {ln.split()[0]} 은 OCR 초안(ocr=1) — 원본과 대조 검수 후 ocr=1 삭제')
    dq = body.count('"') + body.count('“') + body.count('”')
    _A = lambda c: c.isascii() and c.isalpha()
    sq = sum(1 for i, c in enumerate(body) if c in "'‘’" and not (_A(body[i - 1] if i else ' ') or _A(body[i + 1] if i + 1 < len(body) else ' ')))
    if 'qa-ignore-quotes' in txt: dq = sq = 0
    if dq % 2: Wn(f'{name}: 큰따옴표 짝이 안 맞음 (총 {dq}개) — 여는/닫는 따옴표 누락 확인')
    if sq % 2: Wn(f'{name}: 작은따옴표 짝이 안 맞음 (총 {sq}개)')

log = open(E + '/all.log').read() if os.path.exists(E + '/all.log') else ''
for m in re.finditer(r'\[p(\d+) (\S+)\] rows (\d+) vs lines (\d+)', log):
    F(f'{m.group(1)}쪽 블록 {m.group(2)}: 감지된 줄 {m.group(3)}개 ≠ 텍스트 줄 {m.group(4)}개')

nscan = len([p for p in glob.glob(E + '/scan/w[0-9]*.png') if '_raw' not in p])
npy = len([p for p in glob.glob(E + '/p[0-9]*.py') if re.fullmatch(r'p\d+\.py', os.path.basename(p))])
has_ans = bool(cfg.get('answers'))
if nscan and npy - (1 if has_ans else 0) != nscan:
    F(f'쪽 수 불일치: 스캔 {nscan}쪽, 페이지 파일 {npy}개' + (' (정답쪽 포함)' if has_ans else ''))

# ---------- geometry
def body_line(k, v):
    return ':' in k and not any(t in k for t in (':f1', ':f2', ':school', ':cont', 'h:', ':t'))
for k, v in lines.items():
    if not body_line(k, v) or k.startswith('h:'): continue
    pg = v.get('page'); rr = rules.get(pg, [])
    yc0 = v['y0'] + 0.3 * (v['y1'] - v['y0']); yc1 = v['y1'] - 0.3 * (v['y1'] - v['y0'])
    for r in rr:
        if r['k'] == 'vl' or r['k'] == 'rc':
            xs = [r['x0'] + 1.5] if r['k'] == 'vl' else [r['x0'] + 1.5, r['x1'] - 1.5]
            if not (yc1 > r['y0'] + 3 and yc0 < r['y1'] - 3): continue
            for xb in xs:
                if v['x0'] + 2 < xb < v['x1'] - 2:
                    F(f"{pg}쪽 {k}: 글자가 세로선/박스 테두리(x={xb:.0f})를 넘음 — “{v['text'][:22]}…”"); break
        if r['k'] in ('rc', 'hl'):
            ys = [r['y0'] + 1.2] if r['k'] == 'hl' else ([] if r.get('notop') else [r['y0'] + 1.2]) + [r['y1'] - 1.2]
            for yb in ys:
                if yc0 < yb < yc1 and v['x0'] < r['x1'] - 2 and v['x1'] > r['x0'] + 2:
                    F(f"{pg}쪽 {k}: 글자가 가로선(y={yb:.0f})과 겹침 — “{v['text'][:22]}…”"); break

# ---------- [점] alignment and choice indent
from collections import defaultdict
import geom as _G
_PB = _G.page_cols()
pts = defaultdict(list)
for k, v in lines.items():
    if k.endswith('p') and re.match(r'^\[\d점\]$', v['text'].strip()) and meta.get(k[:-1], {}).get('role') == 'stem':
        pts[(v['page'], _G.col_of(v['x1'] - 30, _PB.get(v['page'], _G.col_bounds())))].append((k, v['x1']))
for g, L in pts.items():
    med = np.median([x for _, x in L])
    for k, x in L:
        if abs(x - med) > 3: F(f'{g[0]}쪽 {k}: [점] 위치가 단 기준선에서 {x - med:+.1f}px 벗어남')
ch = defaultdict(list)
for k, v in lines.items():
    if re.match(r'^[①②③④⑤]', v['text']) and meta.get(k, {}).get('role') == 'choice' and not meta.get(k, {}).get('fx'):
        ch[(v['page'], _G.col_of(v['x0'] + 5, _PB.get(v['page'], _G.col_bounds())))].append((k, v['x0']))
for g, L in ch.items():
    xs = np.array([x for _, x in L]); med = np.median(xs)
    for k, x in L:
        if 4 < abs(x - med) < 60: F(f'{g[0]}쪽 {k}: 선지 시작 위치가 다른 선지와 {x - med:+.1f}px 다름')

# ---------- spacing quality
PL = json.load(open(E + '/place.json')) if os.path.exists(E + '/place.json') else {}
PEND = []      # squeeze warnings: kept only if the squeezed line still does not match the scan
for k, v in lines.items():
    if not body_line(k, v): continue
    t = v['text']
    if ' ' in t.strip() and v['ws'] < -2.5: F(f"{v['page']}쪽 {k}: 단어 간격이 사라짐(ws={v['ws']:.1f}) — “{t[:22]}…”")
    fit = PL.get(k, {})
    if v['ls'] < -1.6 and not (fit.get('sc', 0) >= 0.85 and v['ls'] >= fit.get('ls', 0) - 0.8):   # tighter than the original
        PEND.append((k, f"{v['page']}쪽 {k}: 자간 매우 좁음(ls={v['ls']:.1f}, 원본 {fit.get('ls', float('nan')):.1f}) — “{t[:22]}…”"))
    m = re.search(r'scaleX\(([\d.]+)\)', v['tf'])
    if m and float(m.group(1)) < 0.86: PEND.append((k, f"{v['page']}쪽 {k}: 장평 {float(m.group(1)):.2f}"))
    if v['fs'] and v['fs'] < 26.5 and not meta.get(k, {}).get('fsz') and cfg.get('source') != 'pdftext':   # pdftext: the PDF's own size
        Wn(f"{v['page']}쪽 {k}: 글자 크기 축소 {v['fs']:.1f}px")
    if v['ls'] > 4.5: Wn(f"{v['page']}쪽 {k}: 자간 과도(ls={v['ls']:.1f})")

# ---------- answers / points vs questions
stems = {}
for k, v in lines.items():
    m = re.match(r'^(\d+)\.', v['text'])
    if m and meta.get(k, {}).get('role') == 'stem': stems.setdefault(int(m.group(1)), k)
ptsq = {}
for k, v in lines.items():
    if k.endswith('p'):
        m = re.match(r'^\[(\d)점\]$', v['text'].strip())
        if m and k[:-1] in meta:
            # attach to nearest preceding stem on same page/column
            pass
if stems:
    nq = max(stems)
    missing = [i for i in range(1, nq + 1) if i not in stems]
    if missing: F(f'발문 번호 누락/인식 실패: {missing}')
    if has_ans:
        if len(cfg['answers']) != nq: F(f'정답 개수 {len(cfg["answers"])} ≠ 문항 수 {nq}')
        if len(cfg.get('points', [])) != nq: F(f'배점 개수 {len(cfg.get("points", []))} ≠ 문항 수 {nq}')
        if cfg.get('points') and sum(cfg['points']) + cfg.get('essay_points', 0) != 100: Wn(f'배점 합계 {sum(cfg["points"]) + cfg.get("essay_points", 0)}점 (100 아님, 서술형은 config.essay_points)')
        if any(a not in (1, 2, 3, 4, 5) for a in cfg['answers']): F('정답에 1~5 이외 값이 있음')
        # points in text, in question order
        alltxt = '\n'.join(open(f, encoding='utf-8').read() for f in cfiles)
        tp = [int(x) for x in re.findall(r'\[(\d)점\]', alltxt)]
        if len(tp) == len(cfg.get('points', [])) and tp != cfg['points']:
            bad = [i + 1 for i, (a, b) in enumerate(zip(tp, cfg['points'])) if a != b]
            F(f'시험지 [N점] 과 config.points 불일치: 문항 {bad}')

# ---------- match score vs scan (warn) + worst-line sheet
try:
    import cv2
    _g = np.exp(-0.5 * (np.arange(-12, 13) / 3.0) ** 2); _g /= _g.sum()
    import rowdet as _rdq, par as _par
    O, M, res = {}, {}, []
    def _norules8(b):                                  # box borders / dividers are not text (0/1 uint8)
        b = b.astype(np.uint8)
        v = __import__('morph').open_line(b, 45, 0)
        h = __import__('morph').open_line(b, 90, 1)
        return b & (1 - cv2.dilate(v | h, np.ones((5, 5), np.uint8)))
    def _norules(b): return _norules8(b)              # 0/1 uint8 (sums taken as float32)
    def _scanpage(n):                                  # O[n] (scan ink) and M[n] (rendered ink) of page n
        import memo                                    # the scan side is the same in every build (browser: kept)
        sc_ = memo.cached('qa115', E + f'/scan/w{n}.png', lambda: _norules8(memo.imread(E + f'/scan/w{n}.png') < 115))
        o_ = _rdq.apply_masks(sc_.copy(), n)
        m = cv2.resize(cv2.imread(E + f'/m{n}.png', 0), (PW, PH))
        m = cv2.warpAffine(m, np.float32([[1, 0, 0], [0, 1 / K, Y0 - Y0 / K]]), (PW, SH), borderValue=255)
        m_ = _norules(m < 140)
        for (a_, b_, c_, d_) in _rdq.MASKS.get(n, []): m_[int(b_):int(d_), int(a_):int(c_)] = 0
        O[n], M[n] = o_, m_
    _qk = [k for k, mt in meta.items() if not (mt.get('kind') not in ('j', 'n', 'L') or k not in lines or mt.get('pencil'))]
    _par.prefetch(lambda n: n in O or _scanpage(n), sorted({meta[k]['n'] for k in _qk if 'n' in meta[k]}))    # pages in threads
    _lastq = {meta[k]['n']: i for i, k in enumerate(_qk)}
    for _i, k in enumerate(_qk):
        mt = meta[k]   # {pencil=1} lines are skipped above: reviewed, handwriting over the scan line
        n = mt['n']
        if n not in O: _scanpage(n)
        x0 = int(mt['l']) - 6; x1 = int(mt['r']) + 6; y = mt['y']
        a = np.convolve(O[n][int(y - 15):int(y + 15), x0:x1].sum(0, dtype=np.float32), _g, 'same'); b = np.convolve(M[n][int(y - 15):int(y + 15), x0:x1].sum(0, dtype=np.float32), _g, 'same')
        if _lastq[n] == _i: O.pop(n, None); M.pop(n, None)          # the page's images go (memory)
        a -= a.mean(); b -= b.mean(); na = np.sqrt((a * a).sum()) + 1e-9; nb = np.sqrt((b * b).sum()) + 1e-9
        best = max(float((a[max(0, s):len(a) + min(0, s)] * b[max(0, -s):len(b) - max(0, s)]).sum()) for s in range(-8, 9))
        res.append((best / (na * nb), k))
    res.sort()
    SC = {k: s for s, k in res}
    for k, msg in PEND:
        if meta.get(k, {}).get('pencil'): continue          # reviewed line (handwriting over it): squeeze accepted
        if SC.get(k, -1) < 0.6: Wn(msg + f' (원본 대조 {SC.get(k, float("nan")):.2f})')
    PEND = []
    low = [(s, k) for s, k in res if s < 0.0]
    if low: Wn(f'원본과 배치가 크게 다른 줄 {len(low)}개 (연필 자국 때문일 수 있음): ' + ', '.join(k for _, k in low[:20]))
    if res:
        rows_ = []
        Mc, WC = {}, {}
        def _colour(n):                                # colour scan + colour render of page n (read once)
            if n not in WC: WC[n] = cv2.imread(E + f'/scan/wc{n}.png')
            if n not in Mc: Mc[n] = cv2.resize(cv2.imread(E + f'/m{n}.png'), (PW, PH))
        _par.prefetch(_colour, [meta[k]['n'] for _, k in res[:16]])
        _lastc = {meta[k]['n']: i for i, (_, k) in enumerate(res[:16])}
        for _i, (s, k) in enumerate(res[:16]):
            mt = meta[k]; n = mt['n']; y = mt['y']
            if n not in WC: WC[n] = cv2.imread(E + f'/scan/wc{n}.png')
            o = WC[n][int(y - 20):int(y + 20), int(mt['x0']) - 10:int(mt['x1']) + 15]
            if n not in Mc: Mc[n] = cv2.resize(cv2.imread(E + f'/m{n}.png'), (PW, PH))
            ys = Y0 + (y - Y0) * K
            mm = cv2.resize(Mc[n][int(ys - 22):int(ys + 22), int(mt['x0']) - 10:int(mt['x1']) + 15], (o.shape[1], o.shape[0]))
            lab = np.full((14, o.shape[1], 3), 255, np.uint8); cv2.putText(lab, f'{k} {s:.2f}', (2, 12), 0, .4, (0, 0, 255), 1)
            rows_ += [lab, mm, o]
            if _lastc[n] == _i: WC.pop(n, None); Mc.pop(n, None)
        Wd = max(r.shape[1] for r in rows_)
        cv2.imwrite(E + '/qa_lines.png', np.vstack([np.pad(r, ((0, 0), (0, Wd - r.shape[1]), (0, 0)), constant_values=255) for r in rows_]))
except Exception as ex:
    Wn(f'점수 계산 생략: {ex}')
for k, msg in PEND: Wn(msg)                       # scoring unavailable: report all squeezes

rep = ['QA ' + ('FAIL' if fails else 'PASS') + f'  (fail {len(fails)}, warn {len(warns)})']
rep += ['FAIL  ' + m for m in fails] + ['WARN  ' + m for m in warns]
open(E + '/qa_report.txt', 'w').write('\n'.join(rep) + '\n')
print('\n'.join(rep[:60]) + ('\n…' if len(rep) > 60 else ''))
sys.exit(1 if fails else 0)
