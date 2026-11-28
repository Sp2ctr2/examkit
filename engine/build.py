import re, json, os, sys, html as H
from rowdet import rows, segments, MASKS
import rowdet as _rd
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W = os.environ["EXAM"]
B = KIT + "/vendor"
import geom as G
from geom import K, Y, PW, PROFILE
CFG = G.CFG
from pathlib import Path as _P
def _uri(p): return _P(os.path.abspath(p)).as_uri()      # proper file URL, also for drive-letter paths
# in the browser (Pyodide) the fonts come from the npm packages on jsDelivr (the same packages `ek setup`
# puts in vendor/) and the page's pictures are files the page asks the engine for (ek-file:)
WEB = sys.platform == 'emscripten'
VENDOR_CDN = {'hanb': '@noonnu/han-batang@0.1.0', 'hdot': '@noonnu/hcr-dotum@0.1.0', 'fmj': '@fontsource/nanum-myeongjo@5.3.0',
              'fgt': '@fontsource/nanum-gothic@5.3.0', 'fnserif': '@fontsource/noto-serif-kr@5.3.1', 'fnsans': '@fontsource/noto-sans-kr@5.3.1',
              'ftinos': '@fontsource/tinos@5.3.0', 'farimo': '@fontsource/arimo@5.3.0', 'katex': 'katex@0.19.1'}
def _vendor(rel):
    if WEB: d, rest = rel.split('/', 1); return f'https://cdn.jsdelivr.net/npm/{VENDOR_CDN[d]}/{rest}'
    return _uri(B + '/' + rel)
def _has(rel): return WEB or os.path.exists(f'{B}/{rel}')
def _file(rel): return 'ek-file:' + rel if WEB else _uri(W + '/' + rel)
CIR = "①②③④⑤"
CORR = json.load(open(W + "/corr.json")) if os.path.exists(W + "/corr.json") else {}

_MATH = {'proc': None, 'cache': None}
def _math_html(tex):
    """KaTeX HTML for a TeX snippet (persistent node process + on-disk cache)"""
    if _MATH['cache'] is None:
        p = W + '/.math_cache.json'
        _MATH['cache'] = json.load(open(p)) if os.path.exists(p) else {}
        import atexit
        atexit.register(lambda: json.dump(_MATH['cache'], open(p, 'w')))
    c = _MATH['cache']
    if tex not in c and WEB:                              # browser: KaTeX loaded next to the engine
        import js
        from pyodide.ffi import to_js
        try:
            c[tex] = str(js.katex.renderToString(tex, to_js(dict(output='html', throwOnError=True, displayMode=False, strict='ignore'),
                                                             dict_converter=js.Object.fromEntries)))
        except Exception as e:
            c[tex] = '<span class="matherr" title="' + H.escape(str(e)) + '">' + H.escape(tex) + '</span>'
            print(f'[math] TeX error in ${tex}$', file=sys.stderr)
    if tex not in c:
        import subprocess
        if _MATH['proc'] is None:
            _MATH['proc'] = subprocess.Popen(['node', os.path.join(KIT, 'engine', 'katex_render.js')], stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, text=True, bufsize=1)
        pr = _MATH['proc']; pr.stdin.write(json.dumps({'tex': tex}) + '\n'); pr.stdin.flush()
        c[tex] = json.loads(pr.stdout.readline())
        if 'matherr' in c[tex]: print(f'[math] TeX error in ${tex}$', file=sys.stderr)
    return c[tex]

def inline(s):
    maths = []
    def _keep(m):
        maths.append(m.group(1)); return f'\ue100{len(maths) - 1}\ue101'
    s = re.sub(r'(?<!\\)\$(.+?)(?<!\\)\$', _keep, s)          # $...$ = math (\$ = literal dollar)
    s = s.replace('\\$', '$')
    s = _inline(s)
    return re.sub('\ue100(\\d+)\ue101', lambda m: '<span class="mth">' + _math_html(maths[int(m.group(1))]) + '</span>', s)

def _inline(s):
    s = s.replace('......', '\u2026\u2026')
    s = s.replace("'", '\u2019')
    s = H.escape(s, quote=False)
    s = re.sub(r'^(\[\d+[-~]\d+\]|\d+\.)', r'<span class="qn">\1</span>', s)
    s = re.sub(r'^([①②③④⑤])\s', r'<span class="cno">\1</span>', s)
    s = re.sub(r'__(.+?)__', r'<u>\1</u>', s)
    s = re.sub(r'##(.+?)##', r'<span class="bx">\1</span>', s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
    s = re.sub(r'~~(.+?)~~', r'<span class="ul2">\1</span>', s)
    s = re.sub(r'//(.+?)//', r'<i>\1</i>', s)
    s = re.sub(r'\^\^(.+?)\^\^', r'<span class="ft-times">\1</span>', s)
    s = s.replace('  ', '&nbsp; ').replace('\ue000', "'")
    return s

META = {}
ROLE = {}
GRP = [0]
QLS, QWS = 0.6, 5.0
CHDX = float(PROFILE.get('choice_dx', -4.0 if G.PROFILE_NAME == 'cnu-b4' else 0.0))   # optical nudge of ①..⑤ lines (CNU only)
WSF2, WSF3 = (2.0, 3.0) if G.PROFILE_NAME == 'cnu-b4' else (0.0, 0.0)   # floors for fitted word spacing
WSMIN = float(PROFILE.get('min_word_spacing', 4.0 if G.PROFILE_NAME == 'cnu-b4' else 0.0))   # px added to every space at least
SCOPE = PROFILE.get('spacing', 'column' if G.PROFILE_NAME == 'cnu-b4' else 'block')
def _bkey(k):
    """spacing group of a line key: its column ('1:L') or its block ('1:L3')"""
    pg, rest = k.split(':', 1)
    if SCOPE == 'block': return pg + ':' + (rest.rsplit('.', 1)[0] if '.' in rest else re.sub(r'\d+$', '', rest))
    return pg + ':' + rest[0]
def _blocks():
    import numpy as _np
    from collections import defaultdict as _dd
    try:
        P = json.load(open(W + '/place.json')); Mt = json.load(open(W + '/meta.json'))
    except Exception: return {}, (0.5, 5.0)
    g = _dd(list); gj = _dd(list); allv = []
    for k, v in P.items():
        if v['sc'] >= 0.85 and k in Mt and Mt[k]['kind'] in ('n', 'j'):
            bk = _bkey(k) + ('|' + Mt[k]['font'] if Mt[k].get('font') else '')
            if Mt[k]['kind'] == 'n': g[bk].append((v['ls'], v['ws'])); allv.append((v['ls'], v['ws']))
            gj[bk].append(v['ls'])
    dflt = (float(_np.median([a for a, _ in allv])), float(_np.median([w for _, w in allv])))
    out = {}
    for bk, vs in g.items():
        if len(vs) >= (4 if SCOPE == 'column' else 1): out[bk] = (float(_np.median([a for a, _ in vs])), max(WSF2, float(_np.median([w for _, w in vs]))))
    for bk, vs in gj.items():
        if bk not in out and len(vs) >= (4 if SCOPE == 'column' else 2): out[bk] = (float(_np.median(vs)), dflt[1])
    return out, dflt
BLK, BLKD = _blocks()
def _eng_choice():
    """English-majority choice lines: one spacing per font, fitted to the scan (median over the exam)"""
    import numpy as _np
    from collections import defaultdict as _dd
    try:
        P = json.load(open(W + '/place.json')); Mt = json.load(open(W + '/meta.json')); Bx = json.load(open(W + '/boxes.json'))
    except Exception: return {}
    g = _dd(list)
    for k, v in P.items():
        mt = Mt.get(k, {})
        if mt.get('role') != 'choice' or k not in Bx or v['sc'] < 0.9: continue
        t = Bx[k]['text']
        if sum(c.isascii() and c.isalpha() for c in t) / max(1, len(t)) > 0.5: g[mt.get('font') or ''].append((v['ls'], v['ws']))
    return {f: (float(_np.median([a for a, _ in L])), max(WSF3, float(_np.median([w for _, w in L])))) for f, L in g.items() if len(L) >= 4}
QENG = _eng_choice()
def _role_spacing():
    """generic profiles: one spacing for all stems and one for all choices, measured on the scan"""
    import numpy as _np
    try: P = json.load(open(W + '/place.json')); Mt = json.load(open(W + '/meta.json'))
    except Exception: return {}
    out = {}
    for role in ('stem', 'choice'):
        v = [(p['ls'], p['ws']) for k, p in P.items() if Mt.get(k, {}).get('role') == role and p['sc'] >= 0.85]
        if len(v) >= 3: out[role] = (float(_np.median([a for a, _ in v])), max(WSF2, float(_np.median([w for _, w in v]))))
    return out
QROLE = {} if G.PROFILE_NAME == 'cnu-b4' else _role_spacing()
def _is_eng(html):
    t = re.sub(r'<[^>]+>', '', html)
    return sum(c.isascii() and c.isalpha() for c in t) / max(1, len(t)) > 0.5
def _prcol():
    import numpy as _np
    from collections import defaultdict as _dd
    try: Mt = json.load(open(W + '/meta.json'))
    except Exception: return {}
    g = _dd(list); PB = G.page_cols()
    for k, v in TGT.items():
        if k.endswith('p') and 'pr' in v and Mt.get(k[:-1], {}).get('role') == 'stem':
            g[G.col_of(v['pr'] - 30, PB.get(int(k.split(':')[0]), G.col_bounds()))].append(v['pr'])
    return {c: float(_np.median(v)) for c, v in g.items()}
def _prc(xr):
    return PRCOL.get(G.col_of(xr - 30, PAGEB[0]), xr)
TGT = json.load(open(W + '/targets.json')) if os.path.exists(W + '/targets.json') else {}
PRCOL = _prcol()
FS = float(os.environ.get('FS', 32/30))
PLACE = json.load(open(W + '/place.json')) if os.path.exists(W + '/place.json') else {}
PTHR = 0.72
LSMAP = json.load(open(W + '/lsfinal.json')) if os.path.exists(W + '/lsfinal.json') else {}
def textline(x, yc, html, w=None, size=30, cls="", key="", meta=None):
    if meta: META[key] = meta
    c = CORR.get(key, [0, 0, 0]); x += c[0]; yc += c[1]
    if w:
        w0 = w; w += c[2]
        if w < 0.6 * w0: w = w0
    if 'nopl' in cls: x -= c[0]
    tg = TGT.get(key)
    if tg and 'tl' in tg and 'nopl' not in cls and meta is not None:
        pl = PLACE.get(key) or {}
        kind = 'j' if 'j' in cls.split() else ('s' if 'shr' in cls.split() else 'n')
        bk = _bkey(key)
        _f = CURF[0]
        ls, ws = BLK.get(bk + ('|' + _f if _f else ''), BLK.get(bk, BLKD))
        role = ROLE.get(key, 'text')
        ws = max(ws, WSMIN)
        if role in ('stem', 'choice'): ls, ws = QROLE.get(role, (QLS, QWS))
        if role == 'choice' and _is_eng(html): ls, ws = QENG.get(_f or '', (ls, ws))
        if meta and meta.get('own') and (PLACE.get(key) or {}).get('sc', 0) >= 0.6:      # {own=1}: spacing measured on this line
            ls, ws = PLACE[key]['ls'], max(WSF2, PLACE[key]['ws'])
        if role == 'choice' and tg['tl'] is not None: tg = dict(tg, tl=tg['tl'] + CHDX)
        xl = tg['tl'] if tg['tl'] is not None else x
        _y = meta['y'] if meta else None
        if _y is not None:
            for (rx0, ry0, rx1, ry1) in RECTS:
                if ry0 + 5 < _y < ry1 - 5 and rx0 - 15 <= xl <= rx1:
                    xl = max(xl, rx0 + BOXPAD); tg = dict(tg, tr=min(tg['tr'], rx1 - BOXPAD)); break
            colr = min(bb for bb in PAGEB[0] if bb > xl + 20) - BOXPAD if any(bb > xl + 20 for bb in PAGEB[0]) else G.CONTENT[2] - BOXPAD
            tg = dict(tg, tr=min(tg['tr'], colr))
        _pp = TGT.get(key + 'p', {}).get('pr')
        if _pp: _pp = _prc(_pp)
        tr = tg["tr"] if kind != "s" else ((_pp - 89) if _pp else tg["tr"])
        if kind == 's': kind = 'n'
        if meta and meta.get('own') and kind == 'n' and meta.get('r'):      # {own=1}: same width as the printed line
            kind = 'j'; tr = min(tr if tr else 1e9, float(meta['r']) + 1)
        cls2 = " ".join(c_ for c_ in cls.split() if c_ not in ('j', 'mx', 'shr')) + " fin"
        st = (f"left:{xl:.1f}px;top:{Y(yc) - size * 0.56:.1f}px;font-size:{size}px;letter-spacing:{ls:.2f}px;word-spacing:{ws:.2f}px;"
              f"--tr:{tr:.1f};--tl:{xl:.1f};--k:{kind};")
        gattr = (f' data-g="{meta["g"]}" data-sr="{float(meta["r"]):.1f}" data-sl="{float(meta["l"]):.1f}"'
                 if meta and meta.get('g') and kind == 'n' and not meta.get('own') else '')
        return f'<div class="ln {cls2}" data-k="{kind}" data-r="{role}" data-e="{1 if _is_eng(html) else 0}" data-id="{key}"{gattr} style="{st}">{html}</div>'
    pl = PLACE.get(key)
    if pl and pl['sc'] >= PTHR and 'nopl' not in cls and ('j' in cls.split() or not cls.strip() or 'hb' in cls.split() or 'shr' in cls.split()):
        x = pl['x']; w = None
        cls = " ".join(c_ for c_ in cls.split() if c_ not in ('j', 'mx', 'shr')) + " pl"
        st = f"left:{x:.1f}px;top:{Y(yc) - size * 0.56:.1f}px;font-size:{size}px;letter-spacing:{pl['ls']:.2f}px;word-spacing:{pl['ws']:.2f}px;"
        return f'<div class="ln {cls}" data-id="{key}" style="{st}">{html}</div>'
    top = Y(yc) - size * 0.56
    st = f"left:{x:.1f}px;top:{top:.1f}px;font-size:{size}px;"
    if key in LSMAP:
        v = LSMAP[key]
        if isinstance(v, list):
            ls, ws, sc = v
            if sc < 0.6: ls, ws = 1.0, 2.0
            st += f"letter-spacing:{ls:.2f}px;word-spacing:{ws:.2f}px;"
        else: st += f"letter-spacing:{v:.2f}px;"
    if w: st += f"--w:{w:.1f};"
    return f'<div class="ln {cls}" data-id="{key}" style="{st}">{html}</div>'

def rtext(xr, yc, html, size=30, cls="", key="", meta=None):
    if meta: META[key] = meta
    c = CORR.get(key, [0, 0, 0]); xr += c[0]; yc += c[1]
    if key in TGT and 'pr' in TGT[key]:
        xr = TGT[key]['pr']
        if ROLE.get(key[:-1]) == 'stem': xr = _prc(xr)
    top = Y(yc) - size * 0.56
    return f'<div class="ln ra {cls}" data-id="{key}" style="right:{PW - xr:.1f}px;top:{top:.1f}px;font-size:{size}px">{html}</div>'

RECTS = []
DIVX = [G.DIVX_DEFAULT[0] if G.DIVX_DEFAULT else G.CONTENT[2]]
PAGEB = [G.col_bounds()]          # column boundaries of the page being built
PAGECOLS = {}                     # n -> boundaries (dumped to layout.json by all.py)
BOXPAD = 12
def rect(x0, y0, x1, y1, bw=2.5, cls="", top=True, track=True, fill=None, bot=True):
    if track: RECTS.append((x0, y0, x1, y1))
    if not bot:
        return (f'<div class="rc" style="left:{x0}px;top:{Y(y0):.1f}px;width:{x1-x0}px;height:{(y1-y0)*K:.1f}px;border-width:{bw}px;border-bottom:none{";border-top:none" if not top else ""}"></div>')
    if fill: return (f'<div class="rc {cls}" style="left:{x0}px;top:{Y(y0):.1f}px;width:{x1-x0}px;height:{(y1-y0)*K:.1f}px;border-width:{bw}px;background:{fill}"></div>')
    if not top:
        return (f'<div class="rc" style="left:{x0}px;top:{Y(y0):.1f}px;width:{x1-x0}px;height:{(y1-y0)*K:.1f}px;border-width:{bw}px;border-top:none"></div>')
    return f'<div class="rc {cls}" style="left:{x0}px;top:{Y(y0):.1f}px;width:{x1-x0}px;height:{(y1-y0)*K:.1f}px;border-width:{bw}px"></div>'

def hline(x0, x1, y, bw=2.5):
    return f'<div class="hl" style="left:{x0}px;top:{Y(y):.1f}px;width:{x1-x0}px;border-top-width:{bw}px"></div>'

def mask(n, x0, y0, x1, y1):
    """exclude a scan region (handwriting, pictures) from text-row detection and matching"""
    MASKS.setdefault(n, []).append((x0, y0, x1, y1)); return ""

def img(n, x0, y0, x1, y1, clean=(), name=None, black=40, white=None, pad=6, dst=None):
    """place a picture cropped from the scan region (scan coords).  clean=[(x0,y0,x1,y1),..] whitened first"""
    import cv2, numpy as np, memo

    def cut():
        g = _rd.gray(n)                  # == cv2.imread(scan/w{n}.png, 0), shared with row detection (never modified in place)
        for (a, b_, c, d) in clean:      # remove pencil marks: inpaint strokes darker than the local background
            reg = g[b_:d, a:c]; bg = float(np.percentile(reg, 75))
            m = (reg < bg - 28).astype(np.uint8)
            m = cv2.dilate(m, np.ones((5, 5), np.uint8))
            full = np.zeros_like(g); full[b_:d, a:c] = m * 255
            g = cv2.inpaint(g, full, 5, cv2.INPAINT_TELEA)
        crop = g[y0:y1, x0:x1].astype(np.float32)
        wp = white if white is not None else float(np.percentile(crop, 97))
        return np.clip((crop - black) / max(1, wp - black) * 255, 0, 255).astype(np.uint8)
    # the same picture in every build while the scan is unchanged (browser: kept, the inpainting is slow)
    crop = memo.cached(f'img{n},{x0},{y0},{x1},{y1},{[tuple(q) for q in clean]!r},{black},{white}', _rd.R + f'w{n}.png', cut)
    os.makedirs(W + '/img', exist_ok=True)
    fn = name or f'p{n}_{x0}_{y0}.png'; cv2.imwrite(W + '/img/' + fn, crop)
    mask(n, x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    dx0, dy0, dx1, dy1 = dst or (x0, y0, x1, y1)
    return (f'<img class="pic" src="{_file('img/' + fn)}" style="position:absolute;left:{dx0}px;top:{Y(dy0):.1f}px;'
            f'width:{dx1-dx0}px;height:{(dy1-dy0)*K:.1f}px">')

def blank(x0, x1, y, bw=1.6):
    """answer blank: thin underline at scan y"""
    return f'<div class="hl" style="left:{x0}px;top:{Y(y):.1f}px;width:{x1-x0}px;border-top-width:{bw}px"></div>'

def label(x, y, text, size=30, cls="", center=False):
    """fixed text at scan (x, y-centre); center=True centres on x"""
    if center:
        return f'<div class="ln {cls}" style="left:{x-800}px;width:1600px;text-align:center;top:{Y(y) - size*FS*0.56:.1f}px;font-size:{size*FS:.2f}px">{inline(text)}</div>'
    return f'<div class="ln {cls}" style="left:{x}px;top:{Y(y) - size*FS*0.56:.1f}px;font-size:{size*FS:.2f}px">{inline(text)}</div>'

def rlabel(xr, y, text, size=30, cls=""):
    return f'<div class="ln ra {cls}" style="right:{PW-xr}px;top:{Y(y) - size*FS*0.56:.1f}px;font-size:{size*FS:.2f}px">{inline(text)}</div>'

def vline(x, y0, y1, bw=2.5):
    return f'<div class="vl" style="left:{x}px;top:{Y(y0):.1f}px;height:{(y1-y0)*K:.1f}px;border-left-width:{bw}px"></div>'

def grid(x0, x1, ys, cols=(), head=True, fill="#d6d6d6", bw=2.5):
    """ruled table (e.g. 채점 기준): outer box x0..x1 / ys[0]..ys[-1], row lines at ys[1:-1],
    column lines at cols; head=True shades the first row"""
    s = ""
    if head: s += (f'<div style="position:absolute;left:{x0}px;top:{Y(ys[0]):.1f}px;width:{x1-x0}px;'
                   f'height:{(ys[1]-ys[0])*K:.1f}px;background:{fill}"></div>')
    s += rect(x0, ys[0], x1, ys[-1], bw)
    for y in ys[1:-1]: s += hline(x0, x1, y, bw)
    for x in cols: s += vline(x, ys[0], ys[-1], bw)
    return s

def bogi(x0, y0, x1, y1, title="〈 보 기 〉", tx=None, gap=None, bw=2.5, size=30):
    """box whose top border passes through title row center y0"""
    RECTS.append((x0, y0, x1, y1))
    tx = tx if tx is not None else (x0 + x1) / 2
    gap = gap or 200
    s = f'<div class="rc" style="left:{x0}px;top:{Y(y0):.1f}px;width:{x1-x0}px;height:{(y1-y0)*K:.1f}px;border-width:{bw}px;border-top:none"></div>'
    s += hline(x0, tx - gap / 2, y0, bw) + hline(tx + gap / 2, x1, y0, bw)
    s += f'<div class="ln" style="left:{tx - gap/2}px;width:{gap}px;text-align:center;top:{Y(y0) - size*0.56:.1f}px;font-size:{size}px">{title}</div>'
    return s

def _deco(el, n, total):
    """one profile decoration element (footer text, page number, stamp box, rule, image)"""
    fmt = lambda t: t.format(n=n, total=total, school=CFG.get('school') or PROFILE.get('school', ''), title=CFG.get('title', ''), subject=CFG.get('subject', ''))
    t = el.get('t', 'text'); size = el.get('size', 30)
    if t == 'text':
        return textline(el['x'], el['y'], fmt(el['text']), el.get('w'), size=size, cls=el.get('cls', 'g'), key=f"{n}:{el.get('key', 'd%d' % el['y'])}")
    if t == 'center':
        x0, x1 = el.get('x0', 0), el.get('x1', PW)
        return (f'<div class="ln {el.get("cls", "g")}" style="left:{x0}px;width:{x1 - x0}px;text-align:center;'
                f'top:{Y(el["y"]) - el.get("dy", size * 0.56):.1f}px;font-size:{size}px">{inline(fmt(el["text"]))}</div>')
    if t == 'right':
        return rlabel(el['x'], el['y'], fmt(el['text']), size, el.get('cls', 'g'))
    if t == 'stamp':
        return f'<div class="stamp" style="left:{el["x"]}px;top:{Y(el["y"]):.1f}px;height:{el["h"]*K:.1f}px"><div>{el.get("label", "확인란")}</div></div>'
    if t == 'hline': return hline(el['x0'], el['x1'], el['y'], el.get('bw', 2.5))
    if t == 'rect': return rect(*el['rect'], el.get('bw', 2.5), track=False)
    raise ValueError('unknown decoration ' + t)

def frame(n, total, divider_top=None, cont=None, divx=None, cont_y=None, divider=True, footer=True):
    """page decorations from the profile: outer border, column divider(s), continuation label, footer"""
    P = PROFILE; RECTS.clear()
    bd = P.get('border'); top = (bd['rect'][1] if bd else G.CONTENT[1]); bot = (bd['rect'][3] if bd else G.CONTENT[3])
    dl = G.DIVX_DEFAULT if divx is None else ([divx] if isinstance(divx, (int, float)) else list(divx))
    DIVX[0] = dl[0] if dl else G.CONTENT[2]
    PAGEB[0] = G.col_bounds(dl); PAGECOLS[n] = PAGEB[0]
    s = rect(*bd['rect'], bd.get('bw', 4), track=False) if bd else ''
    if divider and P.get('divider', True):
        for x in dl: s += vline(x, top if divider_top is None else divider_top, bot, P.get('divider_bw', 3))
    if cont:
        c = P.get('cont', {})
        s += rtext(c.get('x', G.CONTENT[2] - 32), cont_y or c.get('y', bot - 72), c.get('fmt', '[{t}]').format(t=cont), c.get('size', 34), c.get('cls', 'gb'), key=f"{n}:cont")
    if footer:
        for el in P.get('footer', []): s += _deco(el, n, total)
    return s

def header(title, subj, date):
    s = rect(123, 102, 1876, 388, 3, track=False) + hline(123, 1876, 302, 3)
    s += textline(445, 176, title, 1085, size=57, cls="ttl2 j", key="h:t")
    s += textline(815, 261, subj, 368, size=57, cls="ttl2 j", key="h:s")
    s += f'<div class="datebox" style="left:150px;width:585px;top:{Y(312):.1f}px;height:{63*K:.1f}px">{date}</div>'
    s += (f'<table class="idt" style="left:790px;width:600px;top:{Y(312):.1f}px;height:{66*K:.1f}px"><tr><td style="width:100px">학년</td><td style="width:95px">3</td>'
          '<td style="width:100px">반</td><td style="width:105px"></td><td style="width:100px">번호</td><td></td></tr></table>')
    s += f'<table class="idt" style="left:1445px;width:405px;top:{Y(312):.1f}px;height:{66*K:.1f}px"><tr><td style="width:100px">성명</td><td></td></tr></table>'
    return s

QS = [False, False]
def _draft(line):
    """a line still carrying OCR draft markers -> what is built from it: «row …» / «OCR 실패 …» (not read)
    keep their row but draw nothing ('@'), «OCR? text» (unsure) is built as text, an unread points mark
    »[?점] is dropped"""
    m = re.match(r'^(\{[^}]*\})?(.*)$', line); pre, t = m.group(1) or '', m.group(2)
    if '«' not in t and '[?점]' not in t: return line
    t = re.sub(r'«row \d+ y=\d+»', '', t)
    t = re.sub(r'«OCR 실패[^«»]*»', '', t)
    for _ in range(3): t = re.sub(r'«OCR\? ?([^«»]*)»', r'\1', t)
    t = re.sub(r'\s*»\s*\[\?점\]\s*$', '', t).replace('[?점]', '')
    t = t.replace('«', '').strip() if '«' in t and '»' not in t.split('«')[-1] else t
    return pre + t if re.search(r'[0-9A-Za-z\u3131-\u318e\uac00-\ud7a3\u2460-\u24ff\u3200-\u32ff]', t) else pre + '@'


def parse(path):
    QS[0] = False; QS[1] = False
    """blocks: '#name x0 x1 y0 y1 [skip=a/b] [size=N]' followed by lines"""
    blocks = []; cur = None
    for raw in open(path, encoding="utf-8"):
        line = raw.rstrip("\n")
        if line.startswith("#"):
            parts = line[1:].split()
            opts = dict(p.split("=") for p in parts[5:])
            cur = dict(name=parts[0], box=tuple(int(v) for v in parts[1:5]), opts=opts, lines=[]); blocks.append(cur); continue
        if not line.strip() or line.startswith("%"): continue
        line = _draft(line)                                  # OCR draft markers: built as the best reading
        if cur["opts"].get("sq"):
            cur["lines"].append(line.replace("'", "\ue000")); continue
        out = []; inmath = False
        _pre = re.match(r'^\{[^}]*\}', line); _pl = _pre.end() if _pre else 0      # flags prefix = line start
        for ch in line:
            if ch == '$' and not (out and out[-1] == '\\'): inmath = not inmath
            if inmath or ch == '$': out.append(ch); continue
            if ch == '"':
                out.append('\u201d' if QS[0] else '\u201c'); QS[0] = not QS[0]
            elif ch == "'":
                prev = out[-1] if len(out) > _pl else ' '
                if (prev in ' \u00a0([{“<' or not out) and not QS[1]:
                    out.append('\u2018'); QS[1] = True          # opening quote
                elif QS[1] and (prev not in ' ') :
                    # closing quote unless it is clearly a word-internal apostrophe in English (I'm)
                    nxt = line[len(out)] if len(out) < len(line) else ' '
                    if prev.isascii() and prev.isalpha() and nxt.isascii() and nxt.isalpha():
                        out.append('\u2019')
                    else:
                        out.append('\u2019'); QS[1] = False
                else:
                    out.append('\u2019')                        # apostrophe (I'm, hurtin')
            else: out.append(ch)
        cur["lines"].append("".join(out))
    return blocks

CR = [None]
CURF = [None]
CL_ = [None]
def _cr(spec, y):
    if not spec: return None
    best = None
    for part in str(spec).split('|'):
        if '@' in part:
            v, rg = part.split('@'); a, c = rg.split('-')
            if float(a) <= y <= float(c): return float(v)
        else: best = float(part)
    return best
def place_all(n, path):
    out = ""
    for bl in parse(path):
        o = bl["opts"]
        skip = tuple(int(v) for v in o["skip"].split("/")) if "skip" in o else ()
        CR[0] = o.get("cr"); CL_[0] = o.get("cl"); CURF[0] = o.get("font")
        blk = place(n, bl["name"], bl["lines"], *bl["box"], skip=skip, size=float(o.get("size", 30)),
                     thr=float(o.get("thr", 6)), minh=int(o.get("minh", 11)), verbose="v" in o, split=o.get("split") == "1")
        if "font" in o:
            blk = blk.replace('class="ln ', f'class="ln ft-{o["font"]} ')
            pre = f"{n}:{bl['name']}"
            for k_, m_ in META.items():
                if k_.startswith(pre) and k_[len(pre):len(pre) + 1] in '.0123456789': m_['font'] = o['font']
        out += blk
    CURF[0] = None
    return out

def flags_of(t):
    m = re.match(r'^\{([^}]*)\}(.*)$', t)
    fl = {}
    if m:
        for p in m.group(1).split(','):
            p = p.strip()
            if not p: continue
            if '=' in p:
                k, v = p.split('=', 1)
                try: fl[k] = float(v)
                except ValueError: fl[k] = v
            else:
                for ch in p: fl[ch] = True
        t = m.group(2)
    return fl, t

def place(n, colname, lines, x0, x1, y0, y1, skip=(), size=30, thr=6, minh=11, verbose=False, split=False):
    rs = [r for i, r in enumerate(rows(n, x0, x1, y0, y1, thr, minh, split=split)) if i not in skip]   # split=1: touching lines cut (as ek layout drafted them)
    parsed = [flags_of(t) for t in lines]
    for fl, t in parsed:
        if 'y' in fl:
            rs = [r for r in rs if abs(r['y'] - fl['y']) > 22]
    need = [i for i, (fl, t) in enumerate(parsed) if 'y' not in fl]
    if len(rs) != len(need) or verbose:
        print(f"[p{n} {colname}] rows {len(rs)} vs lines {len(need)}")
        for i in range(max(len(rs), len(need))):
            a = rs[i] if i < len(rs) else None; b = parsed[need[i]][1] if i < len(need) else ''
            print(f"  {i:2d} {('%4d %4d-%4d' % (a['y'], a['l'], a['r'])) if a else '              '} | {b[:40]}")
    out = ""; it = iter(rs); prev_choice = None; prev_role = None
    segs = []                                    # (start offset in out, line font) for {font=..} lines
    for i, (fl, t) in enumerate(parsed):
        segs.append((len(out), fl.get('font')))
        key = f"{n}:{colname}.{i}" if colname[-1].isdigit() else f"{n}:{colname}{i}"
        if 'y' in fl: r = dict(y=fl['y'], l=fl.get('x', x0), r=fl.get('r', x1))
        else:
            r = next(it, None)
            if r is None: break
            r = dict(r)
        if t.startswith('@'): continue
        xl = fl.get('x', r['l']); xr = fl.get('r', r['r'])
        size_ = size; size = round(fl.get('size', size_) * FS, 2)
        tt = re.sub(r'^[_#*~]+', '', t)
        isch = bool(re.match(r'^[①②③④⑤]', tt))
        cont = (not isch) and prev_choice is not None and not re.match(r'^(\d+\.|\[|@|㉠|㉡|ㄱ\.|ㄴ\.|ㄷ\.|ㄹ\.)', tt)
        if isch and prev_choice is None: GRP[0] += 1                      # B03: a new run of choices = a new group
        enum = re.match(r'^(ㄱ|ㄴ|ㄷ|ㄹ|ㅁ|[가-하]|[A-E]|[a-e])[.)]\s|^\((ㄱ|ㄴ|ㄷ|ㄹ|[가-마]|[A-E])\)\s|^[•·\-–]\s|^[㉠-㉤]\s', tt)
        if re.match(r'^\d+\.', tt) and colname != 'N' and '귀택지도' not in tt: role = 'stem'
        elif isch or cont: role = 'choice'
        elif prev_role == 'stem' and not t.startswith('@') and not re.match(r'^[㉠㉡ㄱ-ㅎ(\[]', tt) and '»' in t: role = 'stem'
        else: role = 'text'
        prev_role = role
        ROLE[f"{n}:{colname}.{i}" if colname[-1].isdigit() else f"{n}:{colname}{i}"] = role
        meta = dict(n=n, y=r['y'], l=xl, r=xr, x0=x0, x1=x1, fx='x' in fl, fr='r' in fl, kind='n' if 'n' in fl else 'j',
                    choice=isch, parent=prev_choice if cont else None, cr=_cr(CR[0], r['y']), cl=_cr(CL_[0], r['y']), role=role,
                    own=bool(fl.get('own')), fsz=fl.get('size'), pencil=bool(fl.get('pencil')),
                    g=(f"c{GRP[0]}" if (isch or cont) else (f"e:{n}:{colname}" if enum else None)))
        if isch: prev_choice = key
        elif not cont: prev_choice = None
        if ' ¦ ' in t:
            parts = t.split(' ¦ ')
            if 'tab' in fl: starts = [xl] + [float(v) for v in str(fl['tab']).split('/')]
            else:
                sg = segments(n, r['y'], x0, x1)
                if len(sg) >= len(parts):
                    gaps = sorted(range(1, len(sg)), key=lambda j: -(sg[j][0] - sg[j - 1][1]))[:len(parts) - 1]
                    starts = [sg[0][0]] + [sg[j][0] for j in sorted(gaps)]
                else:
                    starts = [xl + (x1 - xl) * j / len(parts) for j in range(len(parts))]
                    print(f"[p{n} {colname}] tab line {i}: {len(sg)} segments < {len(parts)} parts; spread evenly")
            for j, (pt, sx_) in enumerate(zip(parts, starts)):
                mxw = (starts[j + 1] - 16 - sx_) if j + 1 < len(starts) else (x1 - sx_)
                if 'tw' in fl:
                    tws = str(fl['tw']).split('/')
                    if j < len(tws) and tws[j]: mxw = float(tws[j])
                sp_ = (f"letter-spacing:{fl['ls']}px;" if 'ls' in fl else "") + (f"word-spacing:{fl['ws']}px;" if 'ws' in fl else "")
                out += textline(sx_, r['y'], inline(pt.strip()), None, size, "tb mx", key + f"t{j}").replace('style="', f'style="--mx:{mxw:.1f};{sp_}', 1)
            size = size_; continue
        if 'sx' in fl and '»' not in t:
            trg = xr + 2
            h = f'<span class="sxf" data-tr="{trg:.1f}" style="display:inline-block;transform-origin:0 50%;letter-spacing:{fl.get("ls",1.5)}px;word-spacing:{fl.get("ws",2)}px">{inline(t)}</span>'
            out += textline(xl, r['y'], h, None, size, "nopl", key, dict(meta, kind='n'))
            size = size_; continue
        if '»' in t and 'sx' in fl:
            a, b_ = t.rsplit('»', 1)
            trg = TGT.get(key + 'p', {}).get('pr', xr) - 90
            h = f'<span class="sxf" data-tr="{trg:.1f}" style="display:inline-block;transform-origin:0 50%;letter-spacing:1.5px;word-spacing:3px">{inline(a)}</span>'
            out += textline(xl, r['y'], h, None, size, "nopl", key, dict(meta, kind='L'))
            out += rtext(fl.get('p', xr + 2), r['y'], inline(b_), size, "", key + "p", dict(meta, kind='P'))
            size = size_; continue
        if '»' in t:
            a, b = t.rsplit('»', 1); pxx = fl.get('p', xr + 2)
            out += textline(xl, r['y'], inline(a), (pxx - 75 - xl), size, "shr", key, dict(meta, kind='L'))
            out += rtext(fl.get('p', xr + 2), r['y'], inline(b), size, "", key + "p", dict(meta, kind='P'))
        else:
            if 'c' in fl:
                cx = fl.get('cx', (x0 + x1) / 2)
                out += textline(cx - 600, r['y'], inline(t), None, size, "ctr", key)
                continue
            cls = "" if 'n' in fl else "j"
            if re.match(r'^\[\d+~\d+\]', t): cls += " hb"
            h = inline(t)
            if 'ls' in fl: h = f'<span style="letter-spacing:{fl["ls"]}px">{h}</span>'
            if 'n' in fl and key in CORR and len(CORR[key]) > 3 and CORR[key][3]:
                cls = "j"; wn = CORR[key][3]
            else: wn = None if 'n' in fl else (xr - xl + 2)
            if wn is None: h = h; cls += " mx"; out += textline(xl, r['y'], h, None, size, cls, key, meta).replace('style="', f'style="--mx:{x1 + 4 - xl - CORR.get(key,[0])[0]:.1f};', 1)
            else: out += textline(xl, r['y'], h, wn, size, cls, key, meta)
        size = size_
    if any(f for _, f in segs):                  # per-line font: wrap the classes of that line's elements
        res, ends = '', [s for s, _ in segs[1:]] + [len(out)]
        for (s, f), e in zip(segs, ends):
            seg = out[s:e]
            res += seg.replace('class="ln ', f'class="ln ft-{f} ') if f else seg
        out = res
    return out

CSS = open(KIT + "/engine/style.css").read() + (open(W + "/style.css").read() if os.path.exists(W + "/style.css") else "")
FIT = """<script>document.fonts.ready.then(function(){var Z=%f;
/* tall inline math enlarges the line box and pushes the text baseline down: measure each math
   line's baseline against a plain-text probe of the same font/size and move the line back up */
document.querySelectorAll('.ln').forEach(function(el){if(!el.querySelector('.mth'))return;
 function bl(node){var p=document.createElement('span');p.style.cssText='display:inline-block;width:0;height:0;vertical-align:baseline';node.insertBefore(p,node.firstChild);var y=p.getBoundingClientRect().top-node.getBoundingClientRect().top;p.remove();return y;}
 var ref=el.cloneNode(false);ref.textContent='가';ref.style.visibility='hidden';el.parentNode.appendChild(ref);
 var d=(bl(el)-bl(ref))/Z;ref.remove();if(Math.abs(d)>0.5){el.style.top=(parseFloat(el.style.top)-d)+'px';}});
if(location.hash=='#raw'||window.EK_RAW){document.querySelectorAll('.ln').forEach(function(el){el.style.letterSpacing='0px';el.style.wordSpacing='0px';el.querySelectorAll('span').forEach(function(s){s.style.letterSpacing='0px';});});document.body.dataset.ready=1;return;}
function fitw(el,w){var ls0=parseFloat(getComputedStyle(el).letterSpacing)||0;var ws0=parseFloat(el.style.wordSpacing)||0;el.style.wordSpacing='0px';var nat=el.getBoundingClientRect().width;
var t=el.textContent;var s=(t.match(/[ \u00a0]/g)||[]).length;var n=t.length;var fs=parseFloat(el.style.fontSize);
if(s>0){var ws=(w-nat)/s/Z;if(ws>-0.2*fs&&ws<1.3*fs){el.style.wordSpacing=ws+'px';for(var k=0;k<4;k++){var cur=el.getBoundingClientRect().width;if(Math.abs(cur-w)<0.3)break;ws+=(w-cur)/s/Z;el.style.wordSpacing=ws+'px';}return;}}
var ls=ls0+(w-nat)/Math.max(1,n-1)/Z;for(var k=0;k<6;k++){el.style.letterSpacing=ls+'px';var cur=el.getBoundingClientRect().width;if(Math.abs(cur-w)<0.3)break;ls+=(w-cur)/Math.max(1,n-1)/Z;}}
document.querySelectorAll('.ln.j').forEach(function(el){fitw(el,parseFloat(el.style.getPropertyValue('--w'))*Z);});
document.querySelectorAll('.ln.shr,.ln.mx').forEach(function(el){var w=parseFloat(el.style.getPropertyValue(el.classList.contains('mx')?'--mx':'--w'))*Z;var nat=el.getBoundingClientRect().width;if(nat<=w)return;fitw(el,w);});
document.querySelectorAll('.sxf').forEach(function(sp){var pg=sp.closest('.pg').getBoundingClientRect();var r0=sp.getBoundingClientRect();var tr=parseFloat(sp.dataset.tr);var avail=tr-(r0.left-pg.left)/Z;var nat=r0.width/Z;var sc=Math.min(1,avail/nat);sp.style.transform='scaleX('+sc+')';});
document.querySelectorAll('.ln.fin').forEach(function(el){var pg=el.closest('.pg').getBoundingClientRect();
var tr=parseFloat(el.style.getPropertyValue('--tr'));var k=el.dataset.k;var fs=parseFloat(el.style.fontSize);
var t=el.textContent;var s=(t.match(/[ \u00a0]/g)||[]).length;var n=t.length;
function right(){return (el.getBoundingClientRect().right-pg.left)/Z;}
var ws=parseFloat(el.style.wordSpacing)||0, ls=parseFloat(el.style.letterSpacing)||0; var cap=el.dataset.e=='1'?Math.max(ls+0.8,1.0):3.2;
(function(){var lft=(el.getBoundingClientRect().left-pg.left)/Z;var need=(tr-right())/(n-1)+ls;if(need<-1.8){ls=Math.min(ls,-1.0);el.style.letterSpacing=ls+'px';if(s>0){ws=Math.min(ws,4);el.style.wordSpacing=ws+'px';}var w=right()-lft;var sc=(tr-lft)/w;el.style.transformOrigin='0 50%%';el.style.transform='scaleX('+sc+')';el.dataset.sx=sc;}})();
if(el.dataset.sx){return;}
if(el.dataset.r=='stem'&&k=='n'&&right()>tr+0.5){ls=Math.min(ls,0.3);ws=Math.min(ws,3);el.style.letterSpacing=ls+'px';el.style.wordSpacing=ws+'px';var lft=(el.getBoundingClientRect().left-pg.left)/Z;if(right()>tr+0.5){var sc=(tr-lft)/(right()-lft);el.style.transformOrigin='0 50%%';el.style.transform='scaleX('+sc+')';el.dataset.sx=sc;return;}}
for(var it=0;it<6;it++){var d=tr-right();
 if(k=='j'){ if(Math.abs(d)<0.4)break; var nl=ls+d/(n-1); if(nl<-1.3&&!el._ext){el._ext=1;tr+=Math.min(5,(-1.3-nl)*(n-1));continue;} if(nl<-2.2){var rem=(nl+2.2)*(n-1); nl=-2.2; if(s>0){ws=Math.max(1.0,ws+rem/s);el.style.wordSpacing=ws+'px';}} else if(nl>cap){var rem=(nl-cap)*(n-1); nl=cap; if(s>0){ws=ws+rem/s;el.style.wordSpacing=ws+'px';}} ls=nl; el.style.letterSpacing=ls+'px';}
 else { if(d>=-0.4)break; ls+=d/(n-1); if(ls<-2.2){ls=-2.2;} el.style.letterSpacing=ls+'px';}}
var ov=right()-tr; if(ov>1){var w0=el.getBoundingClientRect().width/Z; el.style.transformOrigin='0 50%%'; el.style.transform='scaleX('+((w0-ov)/w0)+')';}
});
/* B03/B05: the lines of one choice group (or one enumerated list) share one letter-spacing, as typeset.
   A line our wider font makes overflow keeps the group's spacing and is narrowed a little (>= 93 %%) instead;
   only a line that needs more than that (set apart in the print) keeps its own tighter spacing */
(function(){var G={};document.querySelectorAll('.ln.fin[data-g]').forEach(function(el){if(el.dataset.sx)return;(G[el.dataset.g]=G[el.dataset.g]||[]).push(el);});
Object.keys(G).forEach(function(g){var L=G[g];if(L.length<2)return;
 var v=L.map(function(el){return parseFloat(el.style.letterSpacing)||0});var hi=Math.max.apply(null,v);
 L.forEach(function(el,i){if(v[i]>=hi-0.01)return;var pg=el.closest('.pg').getBoundingClientRect();var t0=el.style.transform,o0=el.style.transformOrigin;
  el.style.transform='';el.style.letterSpacing=hi+'px';var tr=parseFloat(el.style.getPropertyValue('--tr'));var r=el.getBoundingClientRect();var ov=(r.right-pg.left)/Z-tr;
  if(ov<=1)return;var w=r.width/Z;var sc=(w-ov)/w;
  if(sc>=0.93){el.style.transformOrigin='0 50%%';el.style.transform='scaleX('+sc+')';}
  else{el.style.letterSpacing=v[i]+'px';el.style.transform=t0;el.style.transformOrigin=o0;}});});})();
document.body.dataset.ready=1;});</script>"""

# font aliases usable as block option font=<alias>, profile fonts.body, ek fontfit candidates
FONTS = {
    'batang':     ('"HANBatang"', ['hanb/index.css']),                                   # 함초롬바탕
    'dotum':      ('"HCRDotum"', ['hdot/index.css']),                                     # 함초롬돋움
    'myeongjo':   ('"Nanum Myeongjo"', ['fmj/400.css', 'fmj/700.css']),                   # ≈ 신명조/휴먼명조
    'gothic':     ('"Nanum Gothic"', ['fgt/400.css', 'fgt/700.css', 'fgt/800.css']),      # 나눔고딕
    'noto-serif': ('"Noto Serif KR"', ['fnserif/400.css', 'fnserif/700.css']),            # ≈ 바탕
    'noto-sans':  ('"Noto Sans KR"', ['fnsans/400.css', 'fnsans/700.css']),               # ≈ 맑은 고딕
    'times':      ('"Liberation Serif","Tinos","HANBatang"', ['ftinos/400.css', 'ftinos/700.css', 'ftinos/400-italic.css']),
    'arial':      ('"Arimo","Liberation Sans","HCRDotum"', ['farimo/400.css', 'farimo/700.css']),
}
def font_family(name):
    return FONTS[name][0] if name in FONTS else ('"%s"' % name if name and '"' not in name else name)

def page_html(pages):
    pcss = (f'@page{{size:{G.PAPER_MM[0]}mm {G.PAPER_MM[1]}mm;margin:0}}.page{{width:{G.CSS_W}px;height:{G.CSS_H}px}}'
            f'.pg{{width:{PW}px;height:{G.PH if G.K == 1 else 2800}px;zoom:{G.ZOOM}}}'
            + ''.join(f'.ft-{a}{{font-family:{f},serif}}' for a, (f, _) in FONTS.items() if a not in ('times', 'gothic'))
            + (f'.pg{{font-family:{font_family(PROFILE["fonts"]["body"])},serif}}' if PROFILE.get('fonts', {}).get('body') else '')
            + (f'.pg .ln:not(.g):not(.gb):not(.ttl2),.pg .ln:not(.g):not(.gb):not(.ttl2) :not(.katex):not(.katex *){{font-family:{font_family(os.environ["FONT_OVERRIDE"])},serif!important}}' if os.environ.get('FONT_OVERRIDE') else ''))
    head = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{CFG.get("title", "exam")}</title>'
            + ''.join(f'<link rel="stylesheet" href="{_vendor(c)}">' for _, cs in FONTS.values() for c in cs if _has(c))
            + (f'<link rel="stylesheet" href="{_vendor("katex/dist/katex.min.css")}">' if _has('katex') else '') +
            f'<style>{CSS}{pcss}</style></head><body>')
    return head + "".join(f'<section class="page"><div class="pg">{p}</div></section>' for p in pages) + (FIT % G.ZOOM) + '</body></html>'
