"""End-to-end self-test on synthetic exams in formats other than the CNU template.

usage: ek selftest [case ...]        (cases: a4photo, b4frame, pdfscan;  default all)
For each case:
  1. typeset an 'original' page (Korean, English, math, boxes, choices, [N점]) with the
     case's profile, per-line letter-spacing varied like a real HWP document
  2. photograph it (synth.photograph: perspective, curl, lighting, pencil marks) or make
     a skewed PDF scan
  3. run the normal pipeline from that image: warp -> dewarp -> build (fit) -> QA,
     masking the pencil marks as a person would
  4. compare the rebuilt page with the original: local position error and ink overlap
PASS needs QA PASS; straightening median <= 2.5 px + 0.8*curl; typesetting vs scan median <= 3.0 px,
p95 <= 20 px (text only); ink F1 >= 0.75; OCR draft character error rate <= 6 % (math lines excluded).  The accepted real English exam measures 4.7 / 24 px and F1 0.75.
"""
import os, sys, json, shutil, subprocess, tempfile
import numpy as np, cv2

ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG)
sys.path.insert(0, ENG)
from synth import photograph, align_error
from geom import ek_cmd

CASES = {
    'a4photo': dict(profile='a4-2col', mode='photo', seed=11, curl=8),
    'b4frame': dict(profile='b4-2col-frame', mode='photo', seed=23, curl=10),
    'pdfscan': dict(profile='scan-a4', mode='pdf', seed=5),
    'a4onecol': dict(profile='a4-1col', mode='photo', seed=31, curl=6),
    'b4threecol': dict(profile='b4-3col-frame', mode='photo', seed=41, curl=8),
}

# blocks per column: (name, inset, space_before, block_options, lines) — lines: (flags, text)
COLS = {
    'L': [
        ('L1', 0, 0, '', [
            ('', '1. 다음 중 $\\dfrac{1}{\\tan 30^\\circ}$ 의 값과 같은 것은?»[3점]'),
            ('n', '① $\\sqrt{3}$'), ('n', '② $\\dfrac{\\sqrt{3}}{3}$'), ('n', '③ $2\\sqrt{3}$'),
            ('n', '④ $\\dfrac{1}{2}$'), ('n', '⑤ $3$')]),
        ('L2', 0, 40, '', [('', '2. 다음 글의 내용과 일치하지 __않는__ 것은?»[4점]')]),
        ('L3', 22, 30, '', [
            ('', '우리 학교 과학 동아리는 매주 목요일 방과 후에 모여 실험을'),
            ('', '진행한다. 지난주에는 식물의 광합성 속도가 빛의 세기에 따라'),
            ('', '어떻게 달라지는지 확인하였다. 빛이 강해질수록 기포가 더 많이'),
            ('', '발생하였지만, 일정한 세기를 넘어서자 기포의 수는 더 이상'),
            ('n', '늘어나지 않았다.')]),
        ('L4', 0, 40, '', [
            ('n', '① 동아리는 매주 목요일에 모인다.'), ('n', '② 지난주에는 광합성 실험을 하였다.'),
            ('n', '③ 빛의 세기에 따라 기포 수가 달라졌다.'), ('n', '④ 빛이 강할수록 기포는 끝없이 늘어났다.'),
            ('n', '⑤ 실험은 방과 후에 진행되었다.')])],
    'R': [
        ('R1', 0, 0, '', [('', '3. 다음 글의 빈칸에 들어갈 말로 가장 적절한 것은?»[3점]')]),
        ('R2', 22, 30, 'font=times', [
            ('', 'Many students think that learning a language is about'),
            ('', 'memorizing words. However, the best learners spend time'),
            ('', 'listening to real conversations and trying to speak, even'),
            ('', 'when they make mistakes. In other words, language is'),
            ('n', 'learned by ________, not by memorizing.')]),
        ('R3', 0, 40, '', [('n', '① reading'), ('n', '② using'), ('n', '③ writing'), ('n', '④ testing'), ('n', '⑤ waiting')]),
        ('R4', 0, 40, '', [
            ('', '4. 이차방정식 $x^2 - 5x + 6 = 0$ 의 두 근의 합은?»[2점]'),
            ('n', '① $1$'), ('n', '② $3$'), ('n', '③ $5$'), ('n', '④ $6$'), ('n', '⑤ $11$')])],
}
GAP = 52


COLS3 = {
    'A': [
        ('A1', 0, 0, '', [
            ('', '1. $\\dfrac{1}{\\tan 30^\\circ}$ 의 값은?»[3점]'),
            ('n', '① $\\sqrt{3}$'), ('n', '② $\\dfrac{\\sqrt{3}}{3}$'), ('n', '③ $2\\sqrt{3}$'),
            ('n', '④ $\\dfrac{1}{2}$'), ('n', '⑤ $3$')]),
        ('A2', 0, 40, '', [('', '2. 다음 글과 일치하는 것은?»[4점]')]),
        ('A3', 20, 30, '', [
            ('', '과학 동아리는 매주 목요일 방과'),
            ('', '후에 모여 실험을 진행한다. 지난'),
            ('', '주에는 광합성 속도가 빛의 세기'),
            ('n', '에 따라 달라짐을 확인하였다.')])],
    'B': [
        ('B1', 0, 0, '', [
            ('n', '① 동아리는 매주 모인다.'), ('n', '② 실험은 오전에 한다.'),
            ('n', '③ 빛과 기포는 무관하다.'), ('n', '④ 지난주에 쉬었다.'), ('n', '⑤ 실험은 없었다.')]),
        ('B2', 0, 40, '', [('', '3. 빈칸에 알맞은 말은?»[3점]')]),
        ('B3', 20, 30, 'font=times', [
            ('', 'Language is learned by'),
            ('', 'using it every day, not'),
            ('n', 'by memorizing words.')])],
    'C': [
        ('C1', 0, 0, '', [('n', '① reading'), ('n', '② using'), ('n', '③ writing'), ('n', '④ testing'), ('n', '⑤ waiting')]),
        ('C2', 0, 40, '', [
            ('', '4. $x^2 - 5x + 6 = 0$ 의 두 근의 합은?»[2점]'),
            ('n', '① $1$'), ('n', '② $3$'), ('n', '③ $5$'), ('n', '④ $6$'), ('n', '⑤ $11$')])],
}


def content(cols, top):
    """cols: [(x0, x1), ...] -> [(name, x0, x1, [y of each line], options, lines)].
    2 columns use COLS (L/R), 3 columns COLS3, 1 column stacks the 2-column content."""
    if len(cols) == 3: groups = [COLS3['A'], COLS3['B'], COLS3['C']]
    elif len(cols) == 2: groups = [COLS['L'], COLS['R']]
    else:   # 1 column: the 2-column lines are short for the full width -> set them ragged (not justified)
        groups = [[(nm, ins, bef, opt, [('n' if (not fl and '»' not in tx) else fl, tx) for fl, tx in lines])
                   for nm, ins, bef, opt, lines in COLS['L'] + COLS['R']]]
    out = []
    for (x0, x1), blocks in zip(cols, groups):
        y = top
        for name, inset, before, opt, lines in blocks:
            y += before; ys = []
            for i, (fl, t) in enumerate(lines):
                tall = '\\dfrac' in t
                if i and (tall or '\\dfrac' in lines[i - 1][1]): y += 16       # tall formula: HWP grows the line
                ys.append(y); y += GAP + (16 if tall else 0)
            out.append((name, x0 + inset, x1 - inset, ys, opt, lines)); y += 6
    return out


STYLE = {}
def write_exam(d, case, blocks, gen, rng, masks=()):
    os.makedirs(d + '/c', exist_ok=True); os.makedirs(d + '/scan', exist_ok=True)
    json.dump({'profile': case['profile'], 'title': 'selftest', 'school': 'OO중학교'}, open(d + '/config.json', 'w'), ensure_ascii=False)
    boxes = []
    T = []
    for name, x0, x1, ys, opt, lines in blocks:
        # HWP-like styles: one spacing for every choice line in the exam, one per passage paragraph
        bls = STYLE.setdefault('choice', rng.uniform(-0.3, 1.0)) if all(t[:1] in '①②③④⑤' for _, t in lines) else rng.uniform(-0.3, 1.2)
        T.append(f'#{name} {x0} {x1} {ys[0] - 30} {ys[-1] + 30} {opt}'.rstrip())
        for i, (fl, t) in enumerate(lines):
            if gen:
                f = [fl] if fl else []
                f += [f'y={ys[i]}', f'x={x0 + (14 if name in ("L3", "R2", "A3", "B3") and i == 0 else 0) + 6}', f'r={x1 - 6}']
                if fl == 'n' and '$' not in t: f.append(f'ls={bls:.2f}')
                T.append('{' + ','.join(f) + '}' + t)
            else:
                T.append(('{' + fl + '}' if fl else '') + t)
        if name in ('L3', 'R2', 'A3', 'B3'): boxes.append((x0 - 12, ys[0] - 34, x1 + 12, ys[-1] + 34))
    open(d + '/c/p1.txt', 'w', encoding='utf-8').write('\n'.join(T) + '\n')
    P = ['from build import *', 'def page():', f'    s = frame(1, 1, divider_top={blocks[0][3][0] - 45})',
         '    s += label(990, 175, "2026학년도 2학기 기말고사 자체시험", 44, "ttl2", center=True)']
    P += [f'    s += rect({a}, {b}, {c}, {e}, 2.5)' for a, b, c, e in boxes]
    P += [f'    s += mask(1, {a}, {b}, {c}, {e})' for a, b, c, e in masks]
    P += ['    s += place_all(1, W + "/c/p1.txt")', '    return s']
    open(d + '/p1.py', 'w').write('\n'.join(P) + '\n')


def sh(cmd, env, log):
    r = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log.write(f'$ {" ".join(cmd)}\n{r.stdout}\n'); return r


def ink(img):
    return (img < 140).astype(np.uint8)


def run_case(name, case, root, keep):
    d = root + '/' + name; shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    log = open(d + '/log.txt', 'w'); rng = np.random.default_rng(case['seed']); STYLE.clear()
    env = dict(os.environ, PYTHONPATH=ENG, PYTHONUTF8='1')
    sys.path.insert(0, ENG)
    # geometry of the profile
    g = json.loads(subprocess.run([sys.executable, ENG + '/geom.py'], env=dict(env, EXAM=_cfgdir(d, case)), capture_output=True, text=True).stdout)
    PW, PH, divs = g['PW'], g['PH'], g['divx']
    c = json.load(open(KIT + f'/profiles/{case["profile"]}.json'))
    from geom import load_profile
    prof = load_profile(case['profile'])
    X0, Y0, X1, Y1 = prof.get('content') or [0, 0, PW, PH]
    bnd = [X0] + list(divs) + [X1]
    cols = [(bnd[i] + (25 if i == 0 else 22), bnd[i + 1] - (25 if i == len(bnd) - 2 else 22)) for i in range(len(bnd) - 1)]
    blocks = content(cols, Y0 + 150)
    # 1. original
    gen = d + '/gen'; write_exam(gen, case, blocks, True, rng)
    blank = np.full((PH, PW), 255, np.uint8)
    cv2.imwrite(gen + '/scan/w1.png', blank); cv2.imwrite(gen + '/scan/wc1.png', cv2.cvtColor(blank, cv2.COLOR_GRAY2BGR))
    sh(ek_cmd('quick', gen), env, log)
    truth = cv2.imread(gen + '/m1.png')
    if truth is None: return dict(ok=False, why='generator render failed (see log)')
    truth = cv2.resize(truth, (PW, PH))
    # 2. photo / scan
    run = d + '/run'; os.makedirs(run + '/src')
    if case['mode'] == 'photo':
        ph, pencil = photograph(truth, seed=case['seed'], curl=case.get('curl', 8))
        cv2.imwrite(run + '/src/01.jpg', ph)
    else:
        from PIL import Image
        pencil = []
        M = cv2.getRotationMatrix2D((PW / 2, PH / 2), 0.7, 1)
        sk = cv2.warpAffine(truth, M, (PW, PH), borderValue=(255, 255, 255))
        Image.fromarray(cv2.cvtColor(sk, cv2.COLOR_BGR2RGB)).save(run + '/src/01.pdf', resolution=200)
    # 3. pipeline (pencil boxes are masked, as a person would after looking at the page)
    write_exam(run, case, blocks, False, rng, masks=pencil)
    r = sh(ek_cmd('warp', run), env, log)
    if r.returncode: return dict(ok=False, why='warp failed')
    if case['mode'] == 'photo': sh(ek_cmd('dewarp', run), env, log)
    r = sh(ek_cmd('build', run, 'selftest'), env, log)
    qa = open(run + '/qa_report.txt').read().split('\n')[0] if os.path.exists(run + '/qa_report.txt') else 'QA missing'
    mine = cv2.imread(run + '/m1.png', 0)
    if mine is None: return dict(ok=False, why='build failed (see log)', qa=qa)
    mine = cv2.resize(mine, (PW, PH)); tg = cv2.cvtColor(truth, cv2.COLOR_BGR2GRAY)
    # 4. compare (pencil areas excluded).  warp: original vs straightened scan (paper curl inside
    #    the sheet is unobservable from a photo, so it is allowed for);  fit: scan vs rebuilt page
    scan = cv2.imread(run + '/scan/w1.png', 0)
    excl = np.zeros_like(tg)
    for a, b, c2, e in pencil: excl[max(0, b - 10):e + 10, max(0, a - 10):c2 + 10] = 1
    def clean(im): im = im.copy(); im[excl > 0] = 255; return im
    tg2, mi2, sc2 = clean(tg), clean(mine), clean(scan)
    aw = align_error(tg2, sc2, step=160, win=150); af = align_error(sc2, mi2, step=160, win=150, text_only=True)
    A, B = ink(sc2), ink(mi2)
    k = np.ones((5, 5), np.uint8)
    prec = (B & cv2.dilate(A, k)).sum() / max(1, B.sum()); rec = (A & cv2.dilate(B, k)).sum() / max(1, A.sum())
    f1 = 2 * prec * rec / max(1e-9, prec + rec)
    side = np.hstack([cv2.cvtColor(tg, cv2.COLOR_GRAY2BGR), cv2.cvtColor(mine, cv2.COLOR_GRAY2BGR)])
    cv2.imwrite(d + '/compare.jpg', cv2.resize(side, None, fx=0.4, fy=0.4), [cv2.IMWRITE_JPEG_QUALITY, 80])
    # 5. OCR draft accuracy on the same page (ground truth = the typeset text)
    r_ = subprocess.run([sys.executable, ENG + '/ocr_eval.py'], env=dict(env, EXAM=run, SHOW='0'), capture_output=True, text=True)
    try: ocr = json.loads(r_.stdout.strip().split('\n')[0])
    except Exception: ocr = {'all': 9}
    curl = case.get('curl', 0)
    ok = bool(qa.startswith('QA PASS') and aw is not None and af is not None and aw[0] <= 2.5 + 0.8 * curl
          and af[0] <= 3.0 and af[1] <= 20 and f1 >= 0.75 and ocr['all'] <= 0.06)
    rd = lambda v: None if v is None else (round(v[0], 2), round(v[1], 2))
    return dict(ok=ok, qa=qa, warp_med_p95=rd(aw), fit_med_p95=rd(af), ink_f1=round(float(f1), 3),
                ocr_cer=ocr.get('all'), ocr_exact=ocr.get('exact_lines'), dir=d)


def _cfgdir(d, case):
    p = d + '/_cfg'; os.makedirs(p, exist_ok=True)
    json.dump({'profile': case['profile']}, open(p + '/config.json', 'w')); return p


if __name__ == '__main__':
    names = [a for a in sys.argv[1:] if a in CASES] or list(CASES)
    root = os.environ.get('SELFTEST_DIR') or tempfile.mkdtemp(prefix='examkit_selftest_')
    res = {}
    import par                  # cases side by side: each is a whole (multi-process) pipeline, ~2 CPUs per case
    done = par.pmap(run_case, [(n, CASES[n], root, True) for n in names], cap=max(1, (os.cpu_count() or 1) // 2))
    for n in names:
        print(f'[{n}] {CASES[n]["profile"]} ({CASES[n]["mode"]}) …', flush=True)
        res[n] = next(done)
        print('   ', res[n], flush=True)
    allok = all(r['ok'] for r in res.values())
    print('SELFTEST ' + ('PASS' if allok else 'FAIL') + f'  (work dir {root})')
    sys.exit(0 if allok else 1)
