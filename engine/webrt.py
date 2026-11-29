"""examkit in the browser: the engine and the UI's API inside Pyodide (a web worker), no server.

The page (web/local.js) starts a worker (web/worker.js) that loads Python + numpy + OpenCV, unpacks this
engine to /kit and keeps the exams in /work (saved in the browser's IndexedDB).  The UI talks to it with
the same /api/... requests it sends to `ek ui` (a service worker hands them over), answered here by
ui_server's own request handler.  What the server ran as processes runs here in the one interpreter:

  * engine scripts (warp.py, layout.py, ...) run in-process with the arguments and EXAM they get from `ek`
    (inproc); the engine's modules are imported fresh for every run, as in a new process;
  * the steps of the `ek` script (ek_step: warp ... build, auto) and fit.js's build loop (fit) are ported
    below, step for step;
  * a page render is asked of the page (js.ekRender): it lays exam.html out in a hidden frame and draws
    the pages with web/painter.js -> r*.png / m*.png, chars.json / boxes.json, the PDF and the JPGs;
  * the OCR model runs in onnxruntime-web (js.ekInfer), which only answers asynchronously: a step that
    reads text runs, collects the lines it could not read yet (ppocr: _ekweb.PENDING), its files are put
    back, the model reads the lines, and the step runs again until nothing is missing (model_step).
"""
import os, sys, io, re, json, glob, time, types, runpy, shutil, asyncio, traceback

ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG)
WORK = os.environ.get('EK_WORK', '/work')
os.environ.update(EK_JOBS='1', PYTHONUTF8='1', EK_ROOT_LABEL='이 기기의 브라우저에 저장', EK_TRASH='0')
os.makedirs(WORK, exist_ok=True)
if ENG not in sys.path: sys.path.insert(0, ENG)

import js
from pyodide.ffi import to_js

_ekweb = sys.modules.get('_ekweb') or types.ModuleType('_ekweb')
_ekweb.__dict__.setdefault('CACHE', {}); _ekweb.__dict__.setdefault('PENDING', {})
sys.modules['_ekweb'] = _ekweb
KEEP = {'webrt', 'ui_server', 'datasync'}


def _jsobj(d):
    return to_js(d, dict_converter=js.Object.fromEntries)


def persist():
    try: js.ekPersist()
    except Exception: pass


# ------------------------------------------------------------------ engine scripts in this interpreter
def _purge():
    """forget the engine's and the exam's own modules (p1.py ...): the next run imports them afresh"""
    for k, m in list(sys.modules.items()):
        f = getattr(m, '__file__', None) or ''
        if k not in KEEP and (f.startswith(ENG + '/') or f.startswith(WORK + '/')): del sys.modules[k]


def inproc(script, args=(), exam=None, out=None, env=None, code=None):
    """`python3 engine/<script> args` (or `python3 -c code`) with EXAM=exam -> (exit code, output).
    out: a file to write to (else the output is returned)."""
    import atexit
    saved = (sys.argv[:], sys.path[:], dict(os.environ), sys.stdout, sys.stderr, os.getcwd())
    buf = out if out is not None else io.StringIO()
    rc = 0
    _purge()
    try:
        if exam: os.environ['EXAM'] = exam
        if env: os.environ.update({k: str(v) for k, v in env.items()})
        sys.path[:0] = [ENG] + ([exam] if exam else [])
        sys.argv = [os.path.join(ENG, script) if script else '-c'] + [str(a) for a in args]
        sys.stdout = sys.stderr = buf
        if exam and os.path.isdir(exam): os.chdir(exam)
        try:
            if code is not None: exec(compile(code, '<string>', 'exec'), {'__name__': '__main__'})
            else: runpy.run_path(sys.argv[0], run_name='__main__')
        except SystemExit as e:
            if e.code is None or e.code == 0: rc = 0
            elif isinstance(e.code, int): rc = e.code
            else: print(e.code); rc = 1
        except Exception:
            traceback.print_exc(); rc = 1
        try: atexit._run_exitfuncs()                   # build.py saves its math cache at exit
        except Exception: traceback.print_exc()
        atexit._clear()
    finally:
        try: buf.flush()
        except Exception: pass
        sys.argv, sys.stdout, sys.stderr = saved[0], saved[3], saved[4]
        sys.path[:] = saved[1]; os.environ.clear(); os.environ.update(saved[2])
        try: os.chdir(saved[5])
        except OSError: os.chdir('/')
    return rc, (buf.getvalue() if out is None else None)


class _Proc:                                            # what ui_server reads from subprocess.run()
    def __init__(self, rc, out): self.returncode, self.stdout, self.stderr = rc, out, ''


class FakeSubprocess:
    """ui_server calls `python3 geom.py`, `python3 -c ...` and `ek new` with subprocess.run: run them here"""
    PIPE = DEVNULL = STDOUT = -1

    @staticmethod
    def run(cmd, env=None, capture_output=False, text=False, cwd=None, check=False, **kw):
        cmd = [str(c) for c in cmd]; env = env or {}
        exam = env.get('EXAM')
        if len(cmd) >= 3 and cmd[1] == '-c': rc, out = inproc(None, (), exam, code=cmd[2])
        elif len(cmd) >= 2 and cmd[1].endswith('.py'): rc, out = inproc(os.path.basename(cmd[1]), cmd[2:], exam)
        elif any(c.endswith('/ek') or c == 'ek' for c in cmd):
            i = next(i for i, c in enumerate(cmd) if c.endswith('/ek') or c == 'ek')
            step, rest = cmd[i + 1], cmd[i + 2:]
            if step != 'new': raise ValueError('not here: ' + step)
            rc, out = ek_new(rest[0], rest[1] if len(rest) > 1 else 'a4-2col')
        else: raise OSError('no processes in the browser: ' + ' '.join(cmd))
        return _Proc(rc, out if text or capture_output else out)


def ek_new(d, profile='a4-2col'):
    """`ek new d profile`; profile "auto": a4-2col until auto / detect picks one from the photos"""
    auto_ = profile == 'auto'
    if not auto_ and not os.path.exists(f'{KIT}/profiles/{profile}.json'): return 1, f'unknown profile {profile}'
    src = KIT + '/template'
    for r, ds, fs in os.walk(src):
        t = os.path.join(d, os.path.relpath(r, src)); os.makedirs(t, exist_ok=True)
        for f in fs:
            if not os.path.exists(os.path.join(t, f)): shutil.copy(os.path.join(r, f), os.path.join(t, f))
    os.makedirs(d + '/src', exist_ok=True)
    c = json.load(open(d + '/config.json', encoding='utf-8')); c['profile'] = 'a4-2col' if auto_ else profile
    c.pop('profile_auto', None); c.pop('profile_detected', None)
    if auto_: c['profile_auto'] = True
    json.dump(c, open(d + '/config.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 0, f'created {d} (profile {"auto: a4-2col until detected from the photos" if auto_ else profile})'


# ------------------------------------------------------------------ OCR model through the page
def _snapshot(d):
    """the small files a step may rewrite (not src/, scan/, out/)"""
    snap = {}
    for r, ds, fs in os.walk(d):
        rel = os.path.relpath(r, d)
        if rel.split(os.sep)[0] in ('src', 'scan', 'out', 'img'): ds[:] = []; continue
        for f in fs:
            p = os.path.join(r, f)
            try:
                if os.path.getsize(p) <= 4 << 20: snap[p] = open(p, 'rb').read()
            except OSError: pass
    return snap


def _restore(d, snap):
    for r, ds, fs in os.walk(d):
        rel = os.path.relpath(r, d)
        if rel.split(os.sep)[0] in ('src', 'scan', 'out', 'img'): ds[:] = []; continue
        for f in fs:
            p = os.path.join(r, f)
            if p not in snap and os.path.getsize(p) <= 4 << 20: os.remove(p)
    for p, b in snap.items():
        os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b)


def _line_input(x):
    """a line's model input as sent to the page: a grey line (its three channels the same, as ppocr makes
    them) as one channel, which the runner gives the model three times -> (flat float32, channels)"""
    import numpy as np
    x = np.ascontiguousarray(x, np.float32)
    if x.shape[1] == 3 and np.array_equal(x[0, 0], x[0, 1]) and np.array_equal(x[0, 0], x[0, 2]): return x[0, 0].ravel(), 1
    return x.ravel(), int(x.shape[1])


async def _read_pending():
    """the lines a step asked for -> the page's OCR runners (web/local.js), widest first, a few chunks at a
    time so the runners never wait between chunks"""
    import numpy as np
    items = sorted(_ekweb.PENDING.items(), key=lambda kv: -kv[1].shape[3]); _ekweb.PENDING.clear()
    b = lambda v: v.to_bytes()

    async def chunk(part):
        xs = [_line_input(x) for _, x in part]
        res = await js.ekInfer(to_js([memoryview(a.view(np.uint8)) for a, _ in xs]), to_js([int(x.shape[3]) for _, x in part]),
                               to_js([c for _, c in xs]))
        for (k, _), r in zip(part, res):
            v = (np.frombuffer(b(r.idx), np.int32).copy(), np.frombuffer(b(r.conf), np.float32).copy(),
                 int(r.t), np.frombuffer(b(r.top), np.int32).copy(), np.frombuffer(b(r.topp), np.float32).copy())
            if getattr(r, 'kidx', None) is not None:         # the best classes of every step (ppocr.reduce)
                T = len(v[0])
                v += (np.frombuffer(b(r.kidx), np.int32).copy().reshape(T, -1), np.frombuffer(b(r.kp), np.float32).copy().reshape(T, -1))
            _ekweb.CACHE[k] = v

    room = asyncio.Semaphore(3)                            # lines in flight: about 3 x 64 (memory)

    async def held(part):
        async with room: await chunk(part)
    await asyncio.gather(*(held(items[i:i + 64]) for i in range(0, len(items), 64)))
    if len(_ekweb.CACHE) > 6000:                           # keep the cache bounded (an exam reads a few hundred lines)
        for k in list(_ekweb.CACHE)[:3000]: del _ekweb.CACHE[k]


async def model_step(script, args, d, log, env=None, only=None):
    """run a step that may read text with the OCR model until every line it asks for has been read.
    only: the files the step writes (then nothing else is put back between rounds: e.g. pages the teacher
    edits meanwhile)"""
    out = ''; T0 = time.time()
    for rnd in range(6):
        snap = _snapshot(d) if only is None else {p: (open(p, 'rb').read() if os.path.exists(p) else None) for p in only}
        _ekweb.PENDING.clear()
        rc, out = inproc(script, args, d, env=env)
        if not _ekweb.PENDING: break
        if only is None: _restore(d, snap)
        else:
            for p, b in snap.items():
                if b is None:
                    if os.path.exists(p): os.remove(p)
                else: open(p, 'wb').write(b)
        n = len(_ekweb.PENDING); t0 = time.time(); keep = dict(_ekweb.PENDING)
        for k in range(4):                     # a failed model run (a phone out of memory): fresh runners, again
            try: await _read_pending(); break
            except Exception as e:
                if k == 3: raise
                log.write(f'(글자 인식 다시 시도 {k + 1}: {str(e).splitlines()[-1][:80] if str(e) else type(e).__name__})\n'); log.flush()
                _ekweb.PENDING.clear(); _ekweb.PENDING.update({q: v for q, v in keep.items() if q not in _ekweb.CACHE})
                await asyncio.sleep(3 * (k + 1))
        log.write(f'(글자 인식: {n}줄, {time.time() - t0:.1f}s)\n'); log.flush()
    log.write(out); log.write(f'({script} {time.time() - T0:.1f}s)\n'); log.flush()
    return rc


# ------------------------------------------------------------------ renders through the page
def _geom(d):
    return json.load(open(d + '/geom.json'))


async def render(d, mode='render', pdf=None, nums=''):
    """raw: r{i}.png + chars.json;  render: m{n}.png + boxes.json (+ PDF and page JPGs when pdf is given)"""
    html = open(d + '/exam.html', encoding='utf-8').read()
    G = _geom(d); cfg = json.load(open(d + '/config.json', encoding='utf-8'))
    files = {}
    for rel in sorted(set(re.findall(r'ek-file:([^"\'\s)]+)', html))):
        p = os.path.join(d, rel)
        if os.path.exists(p): files[rel] = memoryview(open(p, 'rb').read())
    req = dict(html=html, raw=mode == 'raw', dsf=G['dsf'], css=G['css'], paper=G['paper'], files=files, pdf=bool(pdf),
               title=cfg.get('title') or 'exam')
    res = await js.ekRender(_jsobj(req))
    B = lambda v: v.to_bytes()
    pages = [B(p) for p in res.pages]
    if mode == 'raw':
        for i, b in enumerate(pages): open(d + f'/r{i + 1}.png', 'wb').write(b)
        open(d + '/chars.json', 'w').write(str(res.json))
    else:
        ns = [x for x in (nums or '').split(',') if x]
        for i, b in enumerate(pages): open(d + f'/m{ns[i] if i < len(ns) else i + 1}.png', 'wb').write(b)
        open(d + '/boxes.json', 'w').write(str(res.json))
    if pdf:
        os.makedirs(os.path.dirname(pdf), exist_ok=True)
        open(pdf, 'wb').write(B(res.pdf))
        return [B(j) for j in (res.jpgs or [])]
    return None


def _allpy(d, log, show, env=None):
    rc, out = inproc('all.py', (), d, env=env)
    open(d + '/all.log', 'w', encoding='utf-8').write(out)
    if rc: log.write(out); log.flush(); raise StepFail(1)
    if show:
        for l in out.split('\n'):
            if l.startswith('[p') or l.startswith('[reflow]'): log.write(l + '\n')
        log.flush()


class StepFail(Exception):
    def __init__(self, code): super().__init__(f'exit {code}'); self.code = code


class Cancelled(Exception): pass


class Restart(Exception):
    """the engine's memory is high (phones): the job stops at a page boundary, everything saved, and the page
    continues it in a fresh engine (exit code 75)"""


HEAP_MB = int(os.environ.get('EK_HEAP_MB') or 0)        # phones: a fresh engine past this many MB


def heap_mb():
    try: return int(js.ekMem()) / 1048576
    except Exception: return 0


def roomy(job, limit=None):
    """raise Restart when this engine has done some of the job's work and its memory is past the limit"""
    lim = HEAP_MB if limit is None else limit
    if lim and job is not None and job.get('work') and heap_mb() > lim:
        raise Restart()


def _reflow(d):
    """the re-typeset style of exam d (config "style"), or None (original layout)"""
    rc, out = inproc(None, (), d, code='import reflow;print(reflow.style_of(reflow.config(__import__("os").environ["EXAM"])) or "")')
    return out.strip() or None


async def fit(d, pdf, log, job=None):
    """engine/fit.js: all.py -> raw render -> opt2.py -> render -> 3 x (measure.py, all.py, render)
    -> measure.py -> all.py -> final render + PDF.  A re-typeset style: all.py -> final render + PDF"""
    T = {}
    def t(k, t0): T[k] = T.get(k, 0) + time.time() - t0
    if _reflow(d):
        t0 = time.time(); _allpy(d, log, True); t('html', t0)
        await tick(job); t0 = time.time(); jpgs = await render(d, 'render', pdf=pdf); t('pdf', t0)
        log.write('(시간: ' + ' · '.join(f'{k} {v:.1f}s' for k, v in T.items()) + ')\n')
        return jpgs
    t0 = time.time(); _allpy(d, log, True); t('html', t0)
    await tick(job); t0 = time.time(); await render(d, 'raw'); t('render', t0)
    t0 = time.time(); rc, out = inproc('opt2.py', (), d); t('opt2', t0); log.write(out); log.flush()
    if rc: raise StepFail(rc)
    await tick(job); t0 = time.time(); await render(d, 'render'); t('render', t0)
    jpgs = None
    for i in range(4):
        await tick(job)
        t0 = time.time(); rc, out = inproc('measure.py', (), d); t('measure', t0)
        ls = out.rstrip('\n').split('\n')
        if ls and ls[-1]: log.write(ls[-1] + '\n'); log.flush()
        t0 = time.time(); _allpy(d, log, i == 3); t('html', t0)
        if i == 3: break
        t0 = time.time(); await render(d, 'render'); t('render', t0)
    await tick(job)
    t0 = time.time(); jpgs = await render(d, 'render', pdf=pdf); t('pdf', t0)
    log.write('(시간: ' + ' · '.join(f'{k} {v:.1f}s' for k, v in T.items()) + ')\n')
    return jpgs


async def tick(job):
    try: await js.ekPersistNow()           # saved before the next step: a page closed mid-job resumes from here
    except Exception: persist()
    __import__('gc').collect()                          # phones: memory freed between steps (the heap only grows)
    await asyncio.sleep(0)                              # let the page's requests in between steps
    if job and job.get('cancel'): raise Cancelled()


# ------------------------------------------------------------------ the `ek` commands
def _placeholders(d):
    out = []
    for p in sorted(glob.glob(d + '/c/p*.txt')):
        t = open(p, encoding='utf-8').read()
        if '«row' in t or '«OCR' in t or '[?점]' in t or ' ocr=1' in t: out.append(p)
    return out


def _scan_pages(d):
    return sorted(int(m.group(1)) for p in glob.glob(d + '/scan/w*.png') for m in [re.fullmatch(r'w(\d+)\.png', os.path.basename(p))] if m)


def _anchor(d):
    rc, out = inproc(None, (), d, code='import geom;print(geom.ANCHOR)')
    return out.strip()


async def _need_pdf_tools(d):
    if glob.glob(d + '/src/*.pdf') or glob.glob(d + '/src/*.PDF'):
        await js.ekEnsure('pymupdf')


async def do_build(d, log, args=(), job=None):
    cfg = json.load(open(d + '/config.json', encoding='utf-8'))
    name = args[0] if args else (cfg.get('title') or 'exam')
    pdf = f'{d}/out/{name}.pdf'
    jpgs = await fit(d, pdf, log, job)
    for p in glob.glob(f'{d}/out/{glob.escape(name)}-*.jpg'): os.remove(p)
    w = len(str(len(jpgs or [])))
    for i, b in enumerate(jpgs or [], 1): open(f'{d}/out/{name}-{str(i).zfill(w)}.jpg', 'wb').write(b)
    log.write(f'PDF: {pdf}\n'); log.flush()
    await tick(job)
    st = _reflow(d)
    if st:
        log.write('PDF 완성\n'); return 0
    inproc('qa.py', (), d)                      # its report (qa_report.txt) is for the 검수 tab; the PDF is done
    log.write('PDF 완성\n'); return 0


async def ek_step(step, d, args, log, job=None):
    """one `ek <step> <dir> args` -> exit code (written to log as ek would print it)"""
    args = [str(a) for a in args]
    if step in ('warp', 'rewarp', 'detect'):
        await _need_pdf_tools(d)
    if step == 'detect': return inproc('detect.py', args, d, out=log)[0]
    if step == 'warp': return inproc('warp.py', args, d, out=log)[0]
    if step == 'rewarp':
        n = str(int(args[0]))
        rc = inproc('warp.py', [n], d, out=log)[0]
        if rc or _anchor(d) == 'scan': return rc
        await tick(job); return inproc('dewarp.py', [n], d, out=log)[0]
    if step == 'dewarp':
        await _rewarp_marked(d, [int(a) for a in args] or _scan_pages(d), log, job)
        return inproc('dewarp.py', args, d, out=log)[0]
    if step == 'layout': return await model_step('layout.py', args, d, log)
    if step == 'ocr': return await model_step('ocr.py', args, d, log)
    if step in ('tidy', 'grid', 'qa'): return inproc(step + '.py', args, d, out=log)[0]
    if step == 'quick':
        _allpy(d, log, True); await render(d, 'render'); return 0
    if step == 'build' and _unread(d):          # pages still unread (a stopped 자동 처리): read them first, then build
        log.write(f'읽지 않은 쪽 {", ".join(map(str, _unread(d)))} → 이어서 자동 처리\n'); return await auto(d, log, args, job)
    if step == 'build': return await do_build(d, log, args, job)
    if step == 'check':
        pages = [int(a) for a in args] or _scan_pages(d)
        for n in pages:
            rc, out = inproc(None, (), d, code=f'import geom;print(len(geom.page_cols().get({n},geom.col_bounds()))-1)')
            for c in range(int(out.strip() or 1)):
                inproc('sheet.py', [n, c, f'{d}/sheet{n}_{c}.png'], d); await tick(job)
        log.write('\n'.join(sorted(glob.glob(d + '/sheet*.png'))) + '\n'); return 0
    if step == 'fontfit': return await fontfit(d, args, log, job)
    if step == 'auto': return await auto(d, log, args, job)
    raise ValueError(step)


async def _rewarp_marked(d, pages, log, job):
    """the browser keeps the pre-dewarp scans only as empty markers: straighten those pages again first"""
    redo = [n for n in pages if os.path.exists(d + f'/scan/w{n}_raw.png') and os.path.getsize(d + f'/scan/w{n}_raw.png') == 0]
    if redo:
        await _need_pdf_tools(d)
        inproc('warp.py', redo, d, out=log); await tick(job)


def busy():
    """exams with a job running or waiting (their files must stay loaded)"""
    return to_js(sorted({j['exam'] for j in (U.JOBS.values() if U else []) if j.get('code') is None}))


def _unread(d):
    """pages whose text has not been read yet («row» placeholders left)"""
    return [k for k in _scan_pages(d) if os.path.exists(d + f'/c/p{k}.txt') and '«row' in open(d + f'/c/p{k}.txt', encoding='utf-8').read()]


async def read_page(d, n, log, tries=2):
    """OCR of page n; a failed model run (a phone out of memory: the page starts fresh model runners) is
    tried again; still failing -> logged, the page stays unread (auto reads it again / reports it)"""
    p = d + f'/c/p{n}.txt'
    if not (os.path.exists(p) and '«row' in open(p, encoding='utf-8').read()): return True
    for t in range(tries):
        try:
            await model_step('ocr.py', [n], d, log, only=[p])
            if '«row' not in open(p, encoding='utf-8').read():
                log.write(f'글자 인식 완료: {n}쪽\n'); log.flush(); return True
        except Cancelled: raise
        except Exception as e:
            log.write(f'({n}쪽 글자 인식 오류: {str(e).splitlines()[-1][:120] if str(e) else type(e).__name__} → 다시)\n'); log.flush()
        await asyncio.sleep(1.5)
    return False


async def pipelined(d, log, job):
    """a new exam, page by page and overlapped: page n is straightened, dewarped and laid out, then its
    text is read by the model workers while the next page is straightened here (total ~ the slower of the
    two instead of their sum; the first page can be reviewed after seconds).  Same steps and files as the
    whole-exam order.  -> 0 when done (auto goes on with tidy), an exit code, or None (not possible here:
    the whole-exam order)"""
    total = len(U.sources(d)) if U else 0
    if total < 1: return None
    env = {'EK_TOTAL': str(total)}; scan = _anchor(d) != 'scan'
    # pages read at once: two keep the model runners busy between one page's rounds (one on phones: memory)
    par = max(1, int(os.environ.get('EK_OCR_PAGES') or 2))
    done = asyncio.ensure_future(asyncio.sleep(0)); chains = [done] * par; T = dict(warp=0.0, dewarp=0.0, layout=0.0)
    async def read(n, prev):
        try: await prev
        except Cancelled: raise
        except Exception: pass                                   # an earlier page failed: this one still goes on
        await read_page(d, n, log)
        await tick(job)
    failed = []
    for n in range(1, total + 1):
        if HEAP_MB and job is not None and job.get('work') and heap_mb() > HEAP_MB:
            await asyncio.gather(*chains); raise Restart()                     # a fresh engine goes on from page n
        t0 = time.time()
        if inproc('warp.py', [n], d, out=log)[0]: failed.append(n); continue       # the other pages go on
        if job is not None: job['work'] = True
        T['warp'] += time.time() - t0; await tick(job)
        if scan:
            t0 = time.time(); inproc('dewarp.py', [n], d, out=log); T['dewarp'] += time.time() - t0; await tick(job)
        t0 = time.time()
        if await model_step('layout.py', [n], d, log, env=env, only=[d + f'/p{n}.py', d + f'/c/p{n}.txt']):
            await asyncio.gather(*chains); return 1
        T['layout'] += time.time() - t0; await tick(job)
        chains.append(asyncio.ensure_future(read(n, chains[-par])))   # its text, while the next page is straightened
    await asyncio.gather(*chains)
    log.write('(' + ' · '.join(f'{k}.py {v:.1f}s' for k, v in T.items()) + ')\n')
    if failed:
        log.write(f'펴기 실패: {failed}쪽 → 원본 탭 › 모서리로 4점 지정 후 다시 자동 처리\n'); return 1
    return 0


async def auto(d, log, args, job):
    if not os.path.exists(d + '/config.json'): ek_new(d, 'auto')
    if not [p for p in glob.glob(d + '/src/*') if os.path.isfile(p)]:
        log.write(f'사진/스캔/PDF를 {d}/src/ 에 쪽 순서대로 넣으세요 (01.jpg, 02.jpg … 또는 exam.pdf)\n'); return 1
    if glob.glob(d + '/src/*.pdf') or glob.glob(d + '/src/*.PDF'):
        cfg = json.load(open(d + '/config.json', encoding='utf-8'))
        if not os.path.exists(d + '/scan/w1.png') or cfg.get('source') == 'pdftext':
            # a PDF with a real text layer: text, boxes and pictures straight from the PDF (no straightening, no OCR)
            await _need_pdf_tools(d)
            t0 = time.time(); rc, _ = inproc('pdftext.py', ['--auto'], d, out=log)
            if rc not in (0, 10): return 1
            if rc == 0: log.write(f'(pdftext.py {time.time() - t0:.1f}s)\n'); await tick(job)
    total = len(U.sources(d)) if U else 0
    have = _scan_pages(d)
    missing = [k for k in range(1, total + 1) if k not in have] if have else []
    if have and missing:                     # resumed (a fresh engine, a page closed mid-way): only what is missing
        await _need_pdf_tools(d)
        log.write(f'이어서: {missing}쪽 펴기\n')
        for k in missing:
            roomy(job); inproc('warp.py', [k], d, out=log); job and job.update(work=True); await tick(job)
    if have and _anchor(d) != 'scan':         # dewarp interrupted: the pages without a pre-dewarp copy
        undone = [k for k in _scan_pages(d) if not os.path.exists(d + f'/scan/w{k}_raw.png')]
        if undone:
            log.write(f'이어서: {undone}쪽 물결 보정\n')
            for k in undone:
                roomy(job); inproc('dewarp.py', [k], d, out=log); job and job.update(work=True); await tick(job)
    if not os.path.exists(d + '/scan/w1.png'):
        await _need_pdf_tools(d)
        if json.load(open(d + '/config.json', encoding='utf-8')).get('profile_auto'):      # format from the photos
            t0 = time.time(); inproc('detect.py', ['--auto'], d, out=log)
            log.write(f'(detect.py {time.time() - t0:.1f}s)\n'); await tick(job)
        rc = await pipelined(d, log, job)
        if rc: return rc
    if not os.path.exists(d + '/scan/w1.png'):
        t0 = time.time()
        if inproc('warp.py', (), d, out=log)[0]:
            log.write('펴기 실패 쪽 있음 → 원본 탭 › 모서리로 4점 지정 후 다시 자동 처리\n'); return 1
        log.write(f'(warp.py {time.time() - t0:.1f}s)\n'); await tick(job)
        if _anchor(d) != 'scan':
            t0 = time.time(); inproc('dewarp.py', (), d, out=log); log.write(f'(dewarp.py {time.time() - t0:.1f}s)\n'); await tick(job)
    lay = [n for n in _scan_pages(d) if not os.path.exists(d + f'/c/p{n}.txt')]
    env = {'EK_TOTAL': str(len(_scan_pages(d)))}
    for n in lay:
        roomy(job)
        if await model_step('layout.py', [n], d, log, env=env, only=[d + f'/p{n}.py', d + f'/c/p{n}.txt']): return 1
        job and job.update(work=True); await tick(job)
    # text page by page (pages a failed read left behind are read again here)
    for n in _unread(d):
        roomy(job); await read_page(d, n, log); job and job.update(work=True); await tick(job)
    left = _unread(d)
    if left:
        log.write(f'글자 인식 실패: {", ".join(map(str, left))}쪽 → 자동 처리를 다시 누르면 이어서 읽습니다\n'); return 1
    rc, out = inproc('tidy.py', (), d)
    ls = out.rstrip('\n').split('\n'); log.write((ls[-1] if ls else '') + '\n')
    left = _placeholders(d)
    if left:
        if json.load(open(d + '/config.json', encoding='utf-8')).get('review_first'):    # stop for review before the first build
            log.write('검수/입력 필요 (OCR 초안 ocr=1 · «row» · «OCR» · [?점] 남음):\n' + '\n'.join(left) + '\n')
            inproc('grid.py', (), d); return 2
    await tick(job)
    roomy(job, HEAP_MB and HEAP_MB * 0.55)      # phones: the PDF is made in a fresh engine when this one holds much
    return await do_build(d, log, args, job)


async def fontfit(d, args, log, job):
    """engine/fontfit.py with the raw render through the page"""
    import importlib
    _purge(); old = os.environ.get('EXAM'); os.environ['EXAM'] = d; sys.path[:0] = [d]
    try:
        ff = importlib.import_module('fontfit_lib')
        cands = args or ff.candidates()
    finally:
        sys.path[:] = [p for p in sys.path if p != d]
        if old is None: os.environ.pop('EXAM', None)
        else: os.environ['EXAM'] = old
    state = ff.begin()
    try:
        for f in cands:
            env = dict(FONT_OVERRIDE=f, OPT2_LSMIN='-3')
            _allpy(d, log, False, env=env)
            await render(d, 'raw')
            inproc('opt2.py', (), d, env=env)
            log.write(ff.collect(f, state) + '\n'); log.flush()
            await tick(job)
    finally:
        ff.end(state)
    log.write(ff.report(cands, state)); return 0


# ------------------------------------------------------------------ UI requests (ui_server's handler)
U = None
JOB_LOCK = None


def _job_cmd(step, extra):
    return ' '.join(['ek', step] + [str(a) for a in extra])


def run_job(name, step, extra):
    d = U.exam_dir(name)
    if step not in U.STEPS: raise ValueError(step)
    jid = f'{int(time.time() * 1000):x}'
    log = d + f'/.ui_job_{jid}.log'
    open(log, 'w').close()
    job = dict(id=jid, exam=name, step=step, cmd=_job_cmd(step, extra), log=log, start=time.time(), end=None, code=None,
               proc=None, cancel=False, root=U.uroot())
    with U.JLOCK: U.JOBS[jid] = job
    asyncio.ensure_future(_run(job, d, step, [a for a in extra if re.fullmatch(r'[\w.,\-가-힣]+', str(a))]))
    return job


async def _run(job, d, step, extra):
    global JOB_LOCK
    if JOB_LOCK is None: JOB_LOCK = asyncio.Lock()
    f = open(job['log'], 'a', encoding='utf-8')
    if JOB_LOCK.locked(): f.write('대기 중 — 앞의 작업이 끝나면 시작합니다\n'); f.flush()
    async with JOB_LOCK:
        try:
            if job['cancel']: raise Cancelled()
            job['start'] = time.time()
            job['code'] = await ek_step(step, d, extra, f, job)
        except Cancelled:
            job['code'] = -1; f.write('\n[중지됨]\n')
        except Restart:
            try: await js.ekPersistNow()
            except Exception: persist()
            job['code'] = 75; f.write('(새 엔진에서 계속)\n')
        except StepFail as e:
            job['code'] = e.code
        except Exception:
            traceback.print_exc(file=f); job['code'] = 1
        finally:
            job['end'] = time.time(); f.close(); persist()


def stop_job(j):
    if j['code'] is not None: return
    j['cancel'] = True


class _Headers(dict):
    def get(self, k, default=None): return dict.get(self, k.lower(), default)


def init():
    """import ui_server for this work root and hand its processes and jobs to this runtime"""
    global U
    sys.argv = ['ui_server.py', WORK]
    import ui_server
    U = ui_server
    U.subprocess = FakeSubprocess
    U.run_job = run_job
    U.stop_job = stop_job

    class WebH(U.H):
        def __init__(self, method, path, headers, body):
            self.command, self.path = method, path
            self.headers = _Headers({k.lower(): v for k, v in headers.items()})
            self.headers['content-length'] = str(len(body))
            self.rfile = io.BytesIO(body); self.out = None

        def send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
            if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False).encode()
            elif isinstance(body, str): body = body.encode()
            h = dict(extra or {}); h['Content-Type'] = ctype; h.setdefault('Cache-Control', 'no-store')
            self.out = (code, h, body)
    U.WebH = WebH
    return True


def handle(method, path, headers, body):
    """one /api request -> {status, headers, body}"""
    h = U.WebH(method, path, headers.to_py() if hasattr(headers, 'to_py') else dict(headers or {}),
               bytes(body.to_py()) if hasattr(body, 'to_py') else bytes(body or b''))
    h.route(method)
    code, hd, b = h.out or (500, {'Content-Type': 'application/json'}, b'{"error":"no answer"}')
    if method != 'GET': persist()
    return _jsobj(dict(status=code, headers=hd, body=memoryview(b)))
