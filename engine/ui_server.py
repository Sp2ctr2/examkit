"""examkit web UI.   usage: ek ui [work_root] [--port 8765] [--host 127.0.0.1] [--users [--no-signup]]

--users: accounts.  Everyone signs in and works in <work_root>/users/<name>/ — exams, images, files and
job logs of other people are not listed and cannot be opened.  --no-signup: only existing accounts
(add one with  ek ui <work_root> --add-user NAME).

Serves examkit/ui/ and a small JSON API over the exam folders inside work_root
(each sub-folder with a config.json is an exam).  Standard library only.
Pipeline steps run as background jobs (the normal `ek` commands) with live logs.
"""
import json, os, re, sys, glob, time, threading, subprocess, mimetypes, shutil, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG)
sys.path.insert(0, ENG)
from geom import ek_cmd
UI = os.path.join(KIT, 'ui')
args = sys.argv[1:]
PORT = int(args[args.index('--port') + 1]) if '--port' in args else int(os.environ.get('PORT', 8765))
HOST = args[args.index('--host') + 1] if '--host' in args else os.environ.get('EK_HOST', '127.0.0.1')
# a web page on another site (e.g. the GitHub Pages front end) may call this server: comma-separated origins
CORS = [o.strip().rstrip('/') for o in os.environ.get('EK_CORS', '').split(',') if o.strip()]
pos = [a for i, a in enumerate(args) if not a.startswith('--') and (i == 0 or args[i - 1] not in ('--port', '--host', '--add-user'))]
ROOT = os.path.abspath(pos[0] if pos else os.environ.get('EXAMKIT_WORK', os.path.join(os.getcwd(), 'WORK')))
os.makedirs(ROOT, exist_ok=True)
import datasync; datasync.restore(ROOT)                  # free hosts with a wiped disk: data kept in a private dataset
USERS = '--users' in args or os.environ.get('EK_USERS') == '1'
SIGNUP = '--no-signup' not in args
CUR = threading.local()                                  # per request: .user, .root
ACC_P, SES_P = os.path.join(ROOT, '.accounts.json'), os.path.join(ROOT, '.sessions.json')
USER_RE = re.compile(r'^[\w가-힣.\-]{2,32}$')
ALOCK = threading.Lock()


def _load(p):
    try: return json.load(open(p, encoding='utf-8'))
    except Exception: return {}


ACC = _load(ACC_P); SESS = _load(SES_P)


def _pw(pw, salt):
    import hashlib
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), bytes.fromhex(salt), 200_000).hex()


def add_user(name, pw):
    import secrets
    if not USER_RE.match(name or ''): raise ValueError('이름은 한글/영문/숫자 2~32자')
    if len(pw or '') < 6: raise ValueError('비밀번호는 6자 이상')
    with ALOCK:
        if name in ACC: raise ValueError('이미 있는 이름입니다')
        salt = secrets.token_hex(16)
        ACC[name] = dict(salt=salt, hash=_pw(pw, salt), created=int(time.time()))
        json.dump(ACC, open(ACC_P, 'w', encoding='utf-8'), ensure_ascii=False)
    os.makedirs(os.path.join(ROOT, 'users', name), exist_ok=True)


def check_user(name, pw):
    import hmac
    a = ACC.get(name or '')
    if not a: _pw(pw or '', '00' * 16); return False         # same cost either way
    return hmac.compare_digest(a['hash'], _pw(pw or '', a['salt']))


def new_session(name):
    import secrets
    tok = secrets.token_urlsafe(32)
    with ALOCK:
        SESS[tok] = dict(user=name, t=int(time.time()))
        json.dump(SESS, open(SES_P, 'w'))
    return tok


def uroot():
    return getattr(CUR, 'root', None) or ROOT


if '--add-user' in args:
    import getpass
    nm = args[args.index('--add-user') + 1]; add_user(nm, getpass.getpass(f'{nm} 비밀번호: ')); print('추가됨:', nm); sys.exit()
PLACEHOLDER = ('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="560" viewBox="0 0 400 560"><rect width="400" height="560" fill="#eef0f4"/>'
               '<text x="200" y="290" font-size="22" text-anchor="middle" fill="#8a93a5" font-family="sans-serif">준비 중…</text></svg>').encode()
STEPS = {'rewarp', 'warp', 'dewarp', 'layout', 'ocr', 'tidy', 'quick', 'build', 'qa', 'auto', 'check', 'fontfit', 'grid', 'detect'}
JOBS = {}; JLOCK = threading.Lock()
NAME_RE = re.compile(r'^[\w가-힣][\w가-힣 .()\-]{0,60}$')


# ------------------------------------------------------------------ helpers
def exam_dir(name):
    if not NAME_RE.match(name or ''): raise ValueError('bad exam name')
    d = os.path.join(uroot(), name)
    if not os.path.isfile(os.path.join(d, 'config.json')): raise FileNotFoundError(name)
    return d


def safe_path(d, rel):
    p = os.path.realpath(os.path.join(d, rel))
    if not p.startswith(os.path.realpath(d) + os.sep): raise PermissionError(rel)
    return p


def pages(d):
    return sorted(int(m.group(1)) for p in glob.glob(d + '/scan/w*.png') for m in [re.fullmatch(r'w(\d+)\.png', os.path.basename(p))] if m)


def src_files(d):
    return sorted(os.path.basename(p) for p in glob.glob(d + '/src/*') if os.path.isfile(p))


def qa_head(d):
    p = d + '/qa_report.txt'
    return open(p, encoding='utf-8').readline().strip() if os.path.exists(p) else ''


def exam_info(name):
    d = exam_dir(name); cfg = json.load(open(d + '/config.json', encoding='utf-8'))
    pdfs = sorted(glob.glob(d + '/out/*.pdf'), key=os.path.getmtime)
    txt = ''.join(open(p, encoding='utf-8').read() for p in glob.glob(d + '/c/p*.txt'))
    running = [j for j in JOBS.values() if j['exam'] == name and j.get('root') == uroot() and j['code'] is None]
    return dict(name=name, title=cfg.get('title', ''), style=cfg.get('style') or 'original', profile=cfg.get('profile', 'cnu-b4'), profile_auto=bool(cfg.get('profile_auto')),
                profile_detected=cfg.get('profile_detected'), src=src_files(d),
                pages=pages(d), pyfiles=sorted(int(m.group(1)) for p in glob.glob(d + '/p[0-9]*.py') for m in [re.fullmatch(r'p(\d+)\.py', os.path.basename(p))] if m),
                pdf=os.path.relpath(pdfs[-1], d) if pdfs else None, qa=qa_head(d),
                todo=dict(ocr=len(re.findall(r'^#.*\bocr=1\b', txt, re.M)), rows=txt.count('«row'), ocrfail=txt.count('«OCR'),
                          pts=txt.count('[?점]')),
                answerpage=any(re.search(r'answer_(key|page)', open(p, encoding='utf-8').read()) for p in glob.glob(d + '/p[0-9]*.py') if re.fullmatch(r'p\d+\.py', os.path.basename(p))),
                rendered=sorted(int(re.findall(r'\d+', os.path.basename(p))[0]) for p in glob.glob(d + '/m[0-9]*.png')),
                dewarped=bool(glob.glob(d + '/scan/w*_raw.png')) or json.load(open(d + '/geom.json')).get('anchor') == 'scan' if os.path.exists(d + '/geom.json') else bool(glob.glob(d + '/scan/w*_raw.png')),
                running=[j['id'] for j in running], mtime=os.path.getmtime(d + '/config.json'))


def profiles():
    out = []
    for f in sorted(glob.glob(KIT + '/profiles/*.json')):
        j = json.load(open(f, encoding='utf-8')); out.append(dict(name=os.path.basename(f)[:-5], desc=j.get('desc', ''), label=j.get('label', '')))
    return out


_GEOM = {}


def geom_of(d):
    """page geometry (runs geom.py once per change of config/geom/layout, not per request)"""
    key = tuple(os.path.getmtime(p) if os.path.exists(p) else 0 for p in (d + '/config.json', d + '/geom.json', d + '/layout.json'))
    hit = _GEOM.get(d)
    if hit and hit[0] == key: return hit[1]
    r = subprocess.run([sys.executable, ENG + '/geom.py'], env=dict(os.environ, EXAM=d), capture_output=True, text=True)
    g = json.loads(r.stdout) if r.returncode == 0 else {}
    _GEOM[d] = (key, g); return g


_IMG = {}; _IMG_BYTES = [0]; _ILOCK = threading.Lock(); _ENH = {}


def parse_blocks(path):
    blocks = []; cur = None
    if not os.path.exists(path): return blocks
    for i, line in enumerate(open(path, encoding='utf-8').read().split('\n')):
        if line.startswith('#'):
            p = line[1:].split()
            try: box = [int(v) for v in p[1:5]]
            except Exception: continue
            opts = dict(q.split('=', 1) for q in p[5:] if '=' in q)
            cur = dict(name=p[0], box=box, opts=opts, line=i, n=0, ocr=opts.get('ocr') == '1', todo=0); blocks.append(cur)
        elif cur is not None and line.strip() and not line.startswith('%'):
            cur['n'] += 1; cur['todo'] += ('«row' in line) + ('«OCR' in line) + ('[?점]' in line)
    return blocks


def image(d, kind, n, w):
    """kinds: scan (grey), scanc (colour), render (rendered page mapped to scan coords), raw (straight
    from disk: m{n}.png), dbg, src:<file>, qa_lines, sheet:<file>, out:<file>"""
    import cv2, numpy as np
    if kind == 'scan': p = f'{d}/scan/w{n}.png'
    elif kind in ('scanc', 'scanraw'): p = f'{d}/scan/wc{n}.png'
    elif kind == 'diff': p = f'{d}/m{n}.png'
    elif kind == 'dbg': p = f'{d}/scan/dbg{n}.jpg'
    elif kind in ('render', 'raw'): p = f'{d}/m{n}.png'
    elif kind == 'qa_lines': p = f'{d}/qa_lines.png'
    elif kind.startswith('src:'): p = safe_path(d, 'src/' + kind[4:])
    elif kind == 'srcpage': p = safe_path(d, next(x['path'] for x in sources(d) if x['n'] == n))
    elif kind.startswith('out:'): p = safe_path(d, 'out/' + kind[4:])
    elif kind.startswith('sheet:'): p = safe_path(d, kind[6:])
    else: raise ValueError(kind)
    if not os.path.exists(p): raise FileNotFoundError(p)
    st = os.stat(p); ck = (p, kind, w, st.st_mtime_ns, st.st_size)
    with _ILOCK:
        if ck in _IMG: return _IMG[ck]
    out = _image(d, kind, n, w, p)
    with _ILOCK:                                   # small LRU (~160 MB): resized JPEGs are reused across requests
        _IMG[ck] = out; _IMG_BYTES[0] += len(out)
        while _IMG_BYTES[0] > 160e6 and _IMG:
            k0 = next(iter(_IMG)); _IMG_BYTES[0] -= len(_IMG.pop(k0))
    return out


def _image(d, kind, n, w, p):
    import cv2, numpy as np
    if kind == 'diff': img = diff_image(d, n)
    else: img = cv2.imread(p, cv2.IMREAD_COLOR)
    if img is None: raise FileNotFoundError(p)
    if kind == 'scanc':                               # scanner-style clean-up (shadows, desk, contrast)
        st = os.stat(p); ck = (p, st.st_mtime_ns)
        if ck not in _ENH:
            import enhance
            if len(_ENH) > 8: _ENH.pop(next(iter(_ENH)))
            _ENH[ck] = enhance.enhance(img)
        img = _ENH[ck]
    if kind == 'render':
        g = geom_of(d); K = g.get('K', 1); Y0 = g.get('SF', [0, 0])[1]; PW = g.get('PW', 1980)
        sc = cv2.imread(f'{d}/scan/w{n}.png', 0); SH = sc.shape[0] if sc is not None else g.get('SH', 2800)
        img = cv2.resize(img, (PW, g.get('PH', img.shape[0])))
        img = cv2.warpAffine(img, np.float32([[1, 0, 0], [0, 1 / K, Y0 - Y0 / K]]), (PW, SH), borderValue=(255, 255, 255))
    if w and img.shape[1] > w:
        img = cv2.resize(img, (w, int(img.shape[0] * w / img.shape[1])), interpolation=cv2.INTER_AREA)
    ok, enc = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 86])
    return enc.tobytes()


def render_on_scan(d, n, shape=None):
    """rendered page m{n}.png mapped into scan coordinates (same transform as the overlay view)"""
    import cv2, numpy as np
    img = cv2.imread(f'{d}/m{n}.png', cv2.IMREAD_GRAYSCALE)
    if img is None: return None
    g = geom_of(d); K = g.get('K', 1); Y0 = g.get('SF', [0, 0])[1]; PW = g.get('PW', 1980)
    SH = shape[0] if shape else g.get('SH', 2800)
    img = cv2.resize(img, (PW, g.get('PH', img.shape[0])))
    return cv2.warpAffine(img, np.float32([[1, 0, 0], [0, 1 / K, Y0 - Y0 / K]]), (PW, SH), borderValue=255)


def diff_image(d, n):
    """proofing view: ink in both = grey, only in the scan = red, only in the result = blue
    (handwriting masks of p{n}.py are left out)"""
    import cv2, numpy as np
    sc = cv2.imread(f'{d}/scan/w{n}.png', cv2.IMREAD_GRAYSCALE)
    if sc is None: return None
    rd = render_on_scan(d, n, sc.shape)
    if rd is None: return None
    a = sc < 150; b = rd < 150
    tol = np.ones((5, 5), np.uint8)                   # 2 px tolerance: small shifts are not differences
    a_n = a & ~cv2.dilate(b.astype(np.uint8), tol).astype(bool)
    b_n = b & ~cv2.dilate(a.astype(np.uint8), tol).astype(bool)
    py = f'{d}/p{n}.py'
    if os.path.exists(py):
        for m in re.finditer(r'mask\(\s*\d+\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)', open(py, encoding='utf-8').read()):
            x0, y0, x1, y1 = (int(float(v)) for v in m.groups()); a_n[y0:y1, x0:x1] = False
    out = np.full(sc.shape + (3,), 255, np.uint8)
    out[a & b] = (190, 190, 190); out[a & ~a_n & ~b] = (190, 190, 190); out[b & ~b_n & ~a] = (190, 190, 190)
    out[a_n] = (74, 74, 176); out[b_n] = (90, 74, 63)
    return out


def guides(d, n):
    """shared edges of page n (alignment guides): left edges used by >= 2 lines, right edges of justified
    lines, tab stops of side-by-side choices"""
    try: TG = json.load(open(d + '/targets.json')); Mt = json.load(open(d + '/meta.json'))
    except Exception: return dict(left=[], right=[], tabs=[])
    def clusters(vals, minn=2):
        out = []; cur = []
        for v in sorted(vals) + [None]:
            if v is not None and cur and v - cur[-1] <= 2.5: cur.append(v); continue
            if len(cur) >= minn: out.append(round(cur[len(cur) // 2], 1))
            cur = [v] if v is not None else []
        return out
    L = [t for k, t in TG.items() if k.split(':')[0] == str(n) and 'tl' in t]
    left = clusters([t['tl'] for t in L]); right = clusters([t['tr'] for t in L if t.get('kind') == 'j'], 3)
    tabs = []
    txt = d + f'/c/p{n}.txt'
    if os.path.exists(txt):
        for m in re.finditer(r'\btab=([\d./]+)', open(txt, encoding='utf-8').read()):
            tabs += [float(v) for v in m.group(1).split('/') if v]
    return dict(left=left, right=right, tabs=clusters(tabs, 1))


# jobs that may run at once (the rest wait their turn): a small server (512 MB) runs one at a time
SLOTS = threading.Semaphore(max(1, int(os.environ.get('EK_RUNNING', '2') or 2)))


def run_job(name, step, extra):
    d = exam_dir(name)
    if step not in STEPS: raise ValueError(step)
    jid = f'{int(time.time() * 1000):x}'
    log = d + f'/.ui_job_{jid}.log'
    cmd = ek_cmd(step, d, *[str(a) for a in extra if re.fullmatch(r'[\w.,\-가-힣]+', str(a))])
    if step == 'rewarp':                                   # one page: straighten again (+ dewarp unless flat scan)
        n = str(int(extra[0])); k_, d_ = ek_cmd()[-1].replace(os.sep, '/'), d.replace(os.sep, '/')
        dw = '' if geom_of(d).get('anchor') == 'scan' else f' && "{k_}" dewarp "{d_}" {n}'
        cmd = [ek_cmd()[0] if os.name == 'nt' else 'bash', '-c', f'"{k_}" warp "{d_}" {n}{dw}']
    f = open(log, 'w')
    kw = dict(creationflags=subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == 'nt' else dict(start_new_session=True)
    job = dict(id=jid, exam=name, step=step, cmd=' '.join(os.path.basename(c) if c.endswith('ek') else c for c in cmd if not c.lower().endswith(('bash', 'bash.exe'))),
               log=log, start=time.time(), end=None, code=None, proc=None, cancel=False, root=uroot())
    with JLOCK: JOBS[jid] = job

    def wait():
        if not SLOTS.acquire(blocking=False):
            f.write('대기 중 — 앞의 작업이 끝나면 시작합니다\n'); f.flush()
            SLOTS.acquire()
        try:
            if job['cancel']: return
            f.seek(0); f.truncate()
            job['start'] = time.time(); job['proc'] = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=d, **kw)
            job['code'] = job['proc'].wait()
        finally:
            SLOTS.release()
            if job['code'] is None: job['code'] = -1
            job['end'] = time.time(); f.close()
    threading.Thread(target=wait, daemon=True).start()
    return job


def stop_job(j):
    p = j['proc']
    if j['code'] is not None: return
    if p is None:                                           # still waiting for a slot: never starts
        j['cancel'] = True
        with open(j['log'], 'a', encoding='utf-8') as f: f.write('\n[중지됨]\n')
        return
    try:
        if os.name == 'nt': subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True)
        else:
            import signal; os.killpg(os.getpgid(p.pid), signal.SIGTERM)
    except Exception: p.terminate()
    with open(j['log'], 'a', encoding='utf-8') as f: f.write('\n[중지됨]\n')


def search(d, q, regex=False):
    rx = re.compile(q if regex else re.escape(q))
    out = []
    for p in sorted(glob.glob(d + '/c/p*.txt'), key=lambda s: int(re.findall(r'\d+', os.path.basename(s))[0])):
        n = int(re.findall(r'\d+', os.path.basename(p))[0])
        for i, l in enumerate(open(p, encoding='utf-8').read().split('\n')):
            if l.startswith('#'): continue
            for m in rx.finditer(l): out.append(dict(n=n, line=i, col=m.start(), text=l[:300]))
            if len(out) >= 500: return out
    return out


def replace_all(d, q, r, regex=False):
    rx = re.compile(q if regex else re.escape(q)); total = 0
    for p in glob.glob(d + '/c/p*.txt'):
        L = open(p, encoding='utf-8').read().split('\n'); hit = 0
        for i, l in enumerate(L):
            if l.startswith('#'): continue
            nl, k = rx.subn(r if regex else r.replace('\\', '\\\\'), l); L[i] = nl; hit += k
        if hit:
            shutil.copy(p, p + '.bak'); open(p, 'w', encoding='utf-8').write('\n'.join(L)); total += hit
    return total


def job_view(j, since=0):
    txt = open(j['log'], encoding='utf-8', errors='replace').read() if os.path.exists(j['log']) else ''
    return dict(id=j['id'], exam=j['exam'], step=j['step'], cmd=j['cmd'], start=j['start'], end=j['end'], code=j['code'],
                running=j['code'] is None, log=txt[since:], size=len(txt))


def sources(d):
    """page order exactly like warp.sources(): images + every page of each PDF (rendered by warp)"""
    out = []
    for p in sorted(glob.glob(d + '/src/*')):
        ext = p.lower().rsplit('.', 1)[-1]
        if ext == 'pdf':
            stem = os.path.basename(p)[:-4]
            pages_ = sorted(glob.glob(f'{d}/src/.pdf/{stem}-*.png'), key=lambda q: int(q.rsplit('-', 1)[1][:-4]))
            out += pages_ or [p]
        elif ext in ('jpg', 'jpeg', 'png', 'webp', 'tif', 'tiff', 'bmp'): out.append(p)
    res = []
    for i, p in enumerate(out, 1):
        w = h = None
        try:
            from PIL import Image
            with Image.open(p) as im:
                w, h = im.size
                if (im.getexif() or {}).get(274) in (5, 6, 7, 8): w, h = h, w      # EXIF rotation (cv2 applies it)
        except Exception: pass
        res.append(dict(n=i, path=os.path.relpath(p, d), w=w, h=h, pdf=p.lower().endswith('.pdf')))
    return res


def insert_code(d, n, kind, box):
    """drawing tools: mask / rect -> p{n}.py (before place_all), block -> c/p{n}.txt with detected rows"""
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    if x1 - x0 < 8 or y1 - y0 < 8: raise ValueError('너무 작은 영역')
    if kind in ('mask', 'rect'):
        p = d + f'/p{n}.py'
        if not os.path.exists(p): raise FileNotFoundError(f'p{n}.py (레이아웃 단계 먼저)')
        L = open(p, encoding='utf-8').read().split('\n')
        line = f'    s += mask({n}, {x0}, {y0}, {x1}, {y1})' if kind == 'mask' else f'    s += rect({x0}, {y0}, {x1}, {y1}, 2.5)'
        k = next((i for i, l in enumerate(L) if 'place_all(' in l), None)
        if k is None: raise ValueError('p.py에 place_all 줄이 없음')
        shutil.copy(p, p + '.bak'); L.insert(k, line); open(p, 'w', encoding='utf-8').write('\n'.join(L))
        return line.strip()
    if kind == 'block':
        code = ('import json,sys;from rowdet import rows;'
                f'print(json.dumps([[int(r["y"]),r["l"],r["r"]] for r in rows({n},{x0},{x1},{y0},{y1})]))')
        r = subprocess.run([sys.executable, '-c', code], env=dict(os.environ, EXAM=d, PYTHONPATH=ENG), capture_output=True, text=True)
        rs = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else []
        p = d + f'/c/p{n}.txt'; os.makedirs(d + '/c', exist_ok=True)
        old = open(p, encoding='utf-8').read() if os.path.exists(p) else ''
        names = set(re.findall(r'^#(\S+)', old, re.M)); k = 1
        while f'B{k}' in names: k += 1
        head = f'#B{k} {x0} {x1} {y0} {y1}'
        body = [f'«row {i} y={y}»' for i, (y, l, r_) in enumerate(rs)] or ['«row 0 y=%d»' % ((y0 + y1) // 2)]
        if os.path.exists(p): shutil.copy(p, p + '.bak')
        open(p, 'w', encoding='utf-8').write(old.rstrip('\n') + ('\n' if old else '') + '\n'.join([head] + body) + '\n')
        return f'{head}  ({len(rs)}줄 감지)'
    raise ValueError(kind)


# ------------------------------------------------------------------ HTTP
class H(BaseHTTPRequestHandler):
    server_version = 'examkit-ui'

    def log_message(self, *a): pass

    def send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str): body = body.encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        extra = dict(extra or {}); extra.setdefault('Cache-Control', 'no-store')
        org = (self.headers.get('Origin') or '').rstrip('/')
        if org and (org in CORS or '*' in CORS):
            extra['Access-Control-Allow-Origin'] = org; extra['Vary'] = 'Origin'
            extra['Access-Control-Expose-Headers'] = 'X-Missing'
        for k, v in extra.items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def body(self):
        n = int(self.headers.get('Content-Length') or 0)
        if n > 150 << 20: raise ValueError('파일이 너무 큽니다 (150 MB까지)')
        return self.rfile.read(n) if n else b''

    def json_body(self):
        b = self.body(); return json.loads(b) if b else {}

    def session(self):
        """cookie (same site), Authorization: Bearer (another site: Safari blocks third-party cookies) or
        ?tok= (images / downloads opened by the browser itself)"""
        c = self.headers.get('Cookie') or ''
        m = re.search(r'(?:^|;\s*)ek_s=([\w\-]+)', c)
        tok = m.group(1) if m else None
        a = self.headers.get('Authorization') or ''
        if a.startswith('Bearer '): tok = a[7:].strip()
        qm = re.search(r'[?&]tok=([\w\-]+)', self.path)
        if qm: tok = qm.group(1)
        se = SESS.get(tok) if tok else None
        return (tok, se['user']) if se and se.get('user') in ACC else (None, None)

    def do_OPTIONS(self):                                   # CORS preflight
        org = (self.headers.get('Origin') or '').rstrip('/')
        self.send_response(204)
        if org and (org in CORS or '*' in CORS):
            self.send_header('Access-Control-Allow-Origin', org); self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization, X-Filename')
            self.send_header('Access-Control-Max-Age', '86400')
        self.send_header('Content-Length', '0'); self.end_headers()

    def route(self, method):
        u = urllib.parse.urlparse(self.path); q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        CUR.user = None; CUR.root = ROOT
        if USERS:
            tok, user = self.session()
            if user: CUR.user = user; CUR.root = os.path.join(ROOT, 'users', user); os.makedirs(CUR.root, exist_ok=True)
        parts = [urllib.parse.unquote(p) for p in u.path.strip('/').split('/') if p]
        try:
            return self.dispatch(method, parts, q)
        except FileNotFoundError as e: self.send(404, dict(error=f'없음: {e}'))
        except (ValueError, PermissionError, KeyError) as e: self.send(400, dict(error=str(e)))
        except Exception as e:  # pragma: no cover
            import traceback; traceback.print_exc(); self.send(500, dict(error=repr(e)))

    def do_GET(self): self.route('GET')
    def do_POST(self): self.route('POST')
    def do_PUT(self): self.route('PUT')
    def do_DELETE(self): self.route('DELETE')

    def static(self, rel):
        p = os.path.realpath(os.path.join(UI, rel or 'index.html'))
        if not p.startswith(os.path.realpath(UI)) or not os.path.isfile(p): raise FileNotFoundError(rel)
        self.send(200, open(p, 'rb').read(), (mimetypes.guess_type(p)[0] or 'application/octet-stream') + ('; charset=utf-8' if p.endswith(('.html', '.js', '.css')) else ''))

    def dispatch(self, m, P, q):
        if not P or P[0] != 'api':
            if P[:1] == ['vendor']:                                   # fonts for the UI
                p = os.path.realpath(os.path.join(KIT, *P))
                if not p.startswith(os.path.realpath(KIT + '/vendor')) or not os.path.isfile(p): raise FileNotFoundError('/'.join(P))
                return self.send(200, open(p, 'rb').read(), mimetypes.guess_type(p)[0] or 'application/octet-stream', {'Cache-Control': 'max-age=86400'})
            return self.static('/'.join(P))
        P = P[1:]
        if P == ['profiles']: return self.send(200, profiles())
        if P == ['me']: return self.send(200, dict(users=USERS, user=CUR.user, signup=SIGNUP))
        if USERS and P in (['login'], ['signup']) and m == 'POST':
            j = self.json_body(); name = (j.get('user') or '').strip(); pw = j.get('password') or ''
            if P == ['signup']:
                if not SIGNUP: raise PermissionError('계정 만들기가 꺼져 있습니다. 관리자에게 요청하세요')
                add_user(name, pw)
            elif not check_user(name, pw):
                time.sleep(0.6); return self.send(401, dict(error='이름 또는 비밀번호가 맞지 않습니다'))
            tok = new_session(name)
            return self.send(200, dict(ok=True, user=name, token=tok), extra={'Set-Cookie': f'ek_s={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000'})
        if USERS and P == ['logout'] and m == 'POST':
            tok, _ = self.session()
            with ALOCK:
                SESS.pop(tok, None); json.dump(SESS, open(SES_P, 'w'))
            return self.send(200, dict(ok=True), extra={'Set-Cookie': 'ek_s=; Path=/; Max-Age=0'})
        if USERS and not CUR.user: return self.send(401, dict(error='로그인이 필요합니다', login=True))
        mine = lambda j: j.get('root') == uroot()
        if len(P) >= 2 and P[0] == 'jobs' and not (P[1] in JOBS and mine(JOBS[P[1]])): raise FileNotFoundError(P[1])
        if len(P) == 3 and P[0] == 'jobs' and P[2] == 'stop' and m == 'POST':
            stop_job(JOBS[P[1]]); return self.send(200, dict(ok=True))
        if P == ['jobs']: return self.send(200, [job_view(j, 10 ** 9) for j in sorted(JOBS.values(), key=lambda j: -j['start'])
                                                 if mine(j) and (not q.get('exam') or j['exam'] == q['exam'])][:30])
        if len(P) == 2 and P[0] == 'jobs': return self.send(200, job_view(JOBS[P[1]], int(q.get('since', 0))))
        if P == ['exams'] and m == 'GET':
            out = []
            for c in sorted(glob.glob(uroot() + '/*/config.json'), key=os.path.getmtime, reverse=True):
                if os.path.basename(os.path.dirname(c)).startswith('.'): continue
                try: out.append(exam_info(os.path.basename(os.path.dirname(c))))
                except Exception: pass
            return self.send(200, dict(root=f'{CUR.user} 작업 폴더' if USERS else (os.environ.get('EK_ROOT_LABEL') or ROOT), exams=out))
        if P == ['exams'] and m == 'POST':
            j = self.json_body(); name = j.get('name', '').strip()
            if not NAME_RE.match(name): raise ValueError('이름은 한글/영문/숫자/-/_/공백, 60자 이내')
            d = os.path.join(uroot(), name)
            if os.path.exists(d + '/config.json'): raise ValueError('이미 있는 이름')
            r = subprocess.run(ek_cmd('new', d, j.get('profile') or 'a4-2col'), capture_output=True, text=True)
            if r.returncode: raise ValueError(r.stdout + r.stderr)
            if j.get('title'):
                c = json.load(open(d + '/config.json', encoding='utf-8')); c['title'] = j['title']
                json.dump(c, open(d + '/config.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            return self.send(200, exam_info(name))
        if P == ['backup'] and m == 'GET':                         # every exam of this person, one ZIP
            import io, zipfile
            buf = io.BytesIO(); root = uroot()
            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
                for c in glob.glob(root + '/*/config.json'):
                    ed = os.path.dirname(c)
                    if os.path.basename(ed).startswith('.'): continue
                    for r_, ds, fs in os.walk(ed):
                        ds[:] = [x for x in ds if x not in ('__pycache__', '.fontfit_bak')]
                        for f_ in fs:
                            if f_.startswith('.ui_job_'): continue
                            z.write(os.path.join(r_, f_), os.path.relpath(os.path.join(r_, f_), root))
            return self.send(200, buf.getvalue(), 'application/zip', {'Content-Disposition': "attachment; filename*=UTF-8''" +
                                                                       urllib.parse.quote(time.strftime('examkit-백업-%Y%m%d.zip'))})
        if P == ['restore'] and m == 'POST':                        # a backup ZIP: its exams are added (never overwritten)
            import io, zipfile
            root = uroot(); added = []
            with zipfile.ZipFile(io.BytesIO(self.body())) as z:
                names = sorted({n.split('/')[0] for n in z.namelist() if n.endswith('/config.json') and n.count('/') == 1})
                for nm in names:
                    if not NAME_RE.match(nm): continue
                    to, k = nm, 2
                    while os.path.exists(os.path.join(root, to)): to = f'{nm}-{k}'; k += 1
                    for n_ in z.namelist():
                        if not n_.startswith(nm + '/') or n_.endswith('/'): continue
                        rel = n_[len(nm) + 1:]
                        if '..' in rel.split('/') or rel.startswith('/'): continue
                        dst = os.path.join(root, to, rel); os.makedirs(os.path.dirname(dst), exist_ok=True)
                        open(dst, 'wb').write(z.read(n_))
                    added.append(to)
            return self.send(200, dict(ok=True, added=added))
        if not P or P[0] != 'exams' or len(P) < 2: raise FileNotFoundError('/'.join(P))
        name = P[1]; d = exam_dir(name); R = P[2:]
        if not R and m == 'DELETE':                     # moved to <root>/.trash, not destroyed
            if any(j['exam'] == name and j['code'] is None for j in JOBS.values()): raise ValueError('작업이 실행 중입니다')
            if os.environ.get('EK_TRASH') == '0':          # in the browser: storage is limited, deleted is deleted
                shutil.rmtree(d); return self.send(200, dict(ok=True))
            os.makedirs(uroot() + '/.trash', exist_ok=True)
            shutil.move(d, uroot() + f'/.trash/{name}-{int(time.time())}'); return self.send(200, dict(ok=True))
        if not R: return self.send(200, exam_info(name))
        if R == ['duplicate'] and m == 'POST':
            new = self.json_body().get('name') or f'{name} 사본'
            k = 2
            while os.path.exists(os.path.join(uroot(), new)): new = f'{name} 사본 {k}'; k += 1
            if not NAME_RE.match(new): raise ValueError('이름은 한글/영문/숫자/-/_/공백, 60자 이내')
            shutil.copytree(d, os.path.join(uroot(), new), ignore=shutil.ignore_patterns('.ui_job_*', '*.bak'))
            return self.send(200, exam_info(new))
        if R == ['search']:
            return self.send(200, search(d, q.get('q', ''), q.get('re') == '1') if q.get('q') else [])
        if R == ['replace'] and m == 'POST':
            j = self.json_body()
            if not j.get('q'): raise ValueError('찾을 내용이 비어 있습니다')
            return self.send(200, dict(count=replace_all(d, j['q'], j.get('r', ''), bool(j.get('re')))))
        if R == ['zip']:                                # result pages as one ZIP
            import io, zipfile
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as z:
                for p in sorted(glob.glob(d + '/out/*')): z.write(p, os.path.basename(p))
            t = json.load(open(d + '/config.json', encoding='utf-8')).get('title') or name
            return self.send(200, buf.getvalue(), 'application/zip',
                             {'Content-Disposition': "attachment; filename*=UTF-8''" + urllib.parse.quote(t + '.zip')})
        k = R[0]
        if k == 'upload' and m == 'POST':
            fn = os.path.basename(urllib.parse.unquote(self.headers.get('X-Filename', '')).replace('\\', '/'))
            stem, ext = os.path.splitext(fn); ext = ext.lower()
            if ext not in ('.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff', '.bmp', '.pdf', '.heic', '.heif'):
                raise ValueError('지원 형식: jpg png heic webp tif bmp pdf')
            stem = re.sub(r'[^\w가-힣 .()\-]+', '_', stem).strip(' .') or 'page'
            os.makedirs(d + '/src', exist_ok=True)
            data = self.body()
            if ext in ('.heic', '.heif'):                    # iPhone photos: kept as JPEG (needs pillow-heif)
                try:
                    import io, pillow_heif; from PIL import Image
                    pillow_heif.register_heif_opener(); im = Image.open(io.BytesIO(data)).convert('RGB')
                    b = io.BytesIO(); im.save(b, 'JPEG', quality=95); data, ext = b.getvalue(), '.jpg'
                except ImportError: raise ValueError('HEIC 사진은 JPG로 바꿔 올려 주세요 (서버에 pillow-heif 없음)')
            # phones name every camera shot "image.jpg": never overwrite, number in upload order (sorts correctly)
            out, k = stem + ext, 1
            while os.path.exists(d + '/src/' + out): k += 1; out = f'{stem}_{k:02d}{ext}'
            open(d + '/src/' + out, 'wb').write(data); return self.send(200, dict(ok=True, src=src_files(d)))
        if k == 'logo' and m in ('POST', 'DELETE'):     # brand image for the re-typeset styles (config brand.logo)
            cp = d + '/config.json'; c = json.load(open(cp, encoding='utf-8')); br = c.setdefault('brand', {})
            if m == 'DELETE':
                if os.path.exists(d + '/brand/logo.png'): os.remove(d + '/brand/logo.png')
                br.pop('logo', None)
            else:
                data = self.body()
                if len(data) > 4 << 20: raise ValueError('로고는 4MB 이하')
                import io; from PIL import Image
                try: im = Image.open(io.BytesIO(data)); im.load()
                except Exception: raise ValueError('로고: png jpg webp 이미지')
                im = im.convert('RGBA'); im.thumbnail((800, 800))
                os.makedirs(d + '/brand', exist_ok=True); im.save(d + '/brand/logo.png', 'PNG', optimize=True)
                br['logo'] = 'brand/logo.png'
            json.dump(c, open(cp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            return self.send(200, dict(ok=True, brand=br))
        if k == 'src' and m == 'DELETE':
            p = safe_path(d, 'src/' + R[1]); os.remove(p); return self.send(200, dict(ok=True, src=src_files(d)))
        if k == 'run' and m == 'POST':
            j = self.json_body(); job = run_job(name, j.get('step'), j.get('args', []))
            return self.send(200, job_view(job))
        if k == 'img':
            try: return self.send(200, image(d, q.get('kind', 'scan'), int(q.get('n', 1)), int(q.get('w', 0) or 0)), 'image/jpeg',
                                  {'Cache-Control': 'private, max-age=600'})
            except FileNotFoundError:          # being rewritten by a running job, or not made yet: placeholder, not an error
                return self.send(200, PLACEHOLDER, 'image/svg+xml', {'X-Missing': '1'})
        if k == 'file':
            p = safe_path(d, q['path'])
            if not re.search(r'\.(pdf|jpe?g|png|txt|json)$', p, re.I): raise PermissionError(q['path'])
            ct = mimetypes.guess_type(p)[0] or 'application/octet-stream'
            dl = {'Content-Disposition': "attachment; filename*=UTF-8''" + urllib.parse.quote(os.path.basename(p))} if q.get('dl') else {}
            return self.send(200, open(p, 'rb').read(), ct, dl)
        if k == 'geom': return self.send(200, geom_of(d))
        if k == 'guides': return self.send(200, guides(d, int(q.get('n', 1))))
        if k == 'blocks':                              # every page's text blocks at once (review flags, QA to-do list)
            return self.send(200, {str(n): parse_blocks(f'{d}/c/p{n}.txt') for n in sorted(set(pages(d)) | set(exam_info(name)['pyfiles']))})
        if k == 'sources': return self.send(200, sources(d))
        if k == 'corners':
            p = d + '/corners.json'
            if m == 'GET': return self.send(200, json.load(open(p)) if os.path.exists(p) else {})
            if m == 'PUT':
                j = self.json_body(); c = json.load(open(p)) if os.path.exists(p) else {}
                pts = j.get('pts')
                if pts is None: c.pop(str(int(j['n'])), None)
                else:
                    if len(pts) != 4 or not all(len(q) == 2 for q in pts): raise ValueError('모서리 4개 필요')
                    c[str(int(j['n']))] = [[round(float(a)), round(float(b))] for a, b in pts]
                json.dump(c, open(p, 'w')); return self.send(200, c)
        if k == 'answerpage' and m == 'POST':                          # add / park the answer-key page
            pys = [int(mm.group(1)) for p in glob.glob(d + '/p[0-9]*.py') for mm in [re.fullmatch(r'p(\d+)\.py', os.path.basename(p))] if mm]
            ans = [n for n in pys if re.search(r'answer_(key|page)', open(f'{d}/p{n}.py', encoding='utf-8').read())]
            if self.json_body().get('on', True):
                if ans: return self.send(200, dict(ok=True, page=ans[0], msg='이미 있음'))
                n = max(pages(d) + pys + [0]) + 1
                open(f'{d}/p{n}.py', 'w', encoding='utf-8').write('from answers import answer_key\ndef page(): return answer_key()\n')
                return self.send(200, dict(ok=True, page=n, msg=f'p{n}.py 정답 쪽 추가'))
            for n in ans: os.replace(f'{d}/p{n}.py', f'{d}/p{n}.py.off')       # parked, not deleted
            return self.send(200, dict(ok=True, page=None, msg='정답 쪽 빼기 (p.py.off 로 보관)'))
        if k == 'insert' and m == 'POST':
            j = self.json_body(); msg = insert_code(d, int(j['n']), j['kind'], j['box'])
            return self.send(200, dict(ok=True, msg=msg))
        if k in ('text', 'page') and len(R) == 2:
            n = int(R[1]); p = d + (f'/c/p{n}.txt' if k == 'text' else f'/p{n}.py')
            if m == 'GET':
                return self.send(200, dict(n=n, text=open(p, encoding='utf-8').read() if os.path.exists(p) else '',
                                           blocks=parse_blocks(d + f'/c/p{n}.txt') if k == 'text' else []))
            if m == 'PUT':
                os.makedirs(os.path.dirname(p), exist_ok=True)
                t = self.json_body()['text']
                if os.path.exists(p): shutil.copy(p, p + '.bak')
                open(p, 'w', encoding='utf-8').write(t)
                return self.send(200, dict(ok=True, blocks=parse_blocks(d + f'/c/p{n}.txt') if k == 'text' else []))
        if k == 'review' and m == 'POST':                              # mark an OCR block as reviewed
            j = self.json_body(); n = int(j['n']); p = d + f'/c/p{n}.txt'
            L = open(p, encoding='utf-8').read().split('\n'); hit = 0
            for i, l in enumerate(L):
                if l.startswith('#') and l[1:].split()[:1] == [j['block']]:
                    L[i] = re.sub(r'\s+ocr=1\b', '', l); hit += 1
            if not hit: raise ValueError('블록 없음')
            open(p, 'w', encoding='utf-8').write('\n'.join(L))
            return self.send(200, dict(ok=True, blocks=parse_blocks(p), text='\n'.join(L)))
        if k == 'config':
            p = d + '/config.json'
            if m == 'GET': return self.send(200, json.load(open(p, encoding='utf-8')))
            if m == 'PUT':
                c = self.json_body()
                if not isinstance(c, dict): raise ValueError('JSON 객체가 아님')
                json.dump(c, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1); return self.send(200, dict(ok=True))
        if k == 'qa':
            p = d + '/qa_report.txt'
            lines = open(p, encoding='utf-8').read().strip().split('\n') if os.path.exists(p) else []
            return self.send(200, dict(head=lines[0] if lines else '', items=[dict(level=l.split()[0], text=l.split(None, 1)[1] if ' ' in l else '')
                                                                               for l in lines[1:] if l.strip()],
                                        lines=os.path.exists(d + '/qa_lines.png'),
                                        sheets=sorted(os.path.basename(p) for p in glob.glob(d + '/sheet*.png')),
                                        fontfit=json.load(open(d + '/fontfit.json', encoding='utf-8')) if os.path.exists(d + '/fontfit.json') else None,
                                        tidy=json.load(open(d + '/tidy_report.json', encoding='utf-8')) if os.path.exists(d + '/tidy_report.json') else None))
        if k == 'outputs':
            return self.send(200, dict(pdf=[os.path.relpath(p, d) for p in sorted(glob.glob(d + '/out/*.pdf'))],
                                        jpg=[os.path.basename(p) for p in sorted(glob.glob(d + '/out/*.jpg'), key=lambda s: [int(x) if x.isdigit() else x for x in re.split(r'(\d+)', s)])]))
        raise FileNotFoundError('/'.join(P))


if __name__ == '__main__':
    srv = ThreadingHTTPServer((HOST, PORT), H)
    datasync.start(ROOT)
    print(f'examkit UI: http://{HOST}:{PORT}/   (work root {ROOT}{", 계정 사용" if USERS else ""})', flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
