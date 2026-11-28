"""docstruct: an exam folder (p{n}.py + c/p{n}.txt + config.json) -> doc.json, the exam's content in reading
order, for the re-typeset output styles (engine/reflow.py).  (Not named struct.py: engine/ is first on
sys.path and would shadow Python's own `struct` module.)

    EXAM=<dir> python3 engine/docstruct.py        -> <dir>/doc.json (+ a short summary)

How it reads a page: p{n}.py is run with recording stand-ins for build.py's drawing functions (frame, rect,
bogi, img, blank, label, grid, ...), so its boxes, pictures, blanks and labels are known by position; the
text blocks of c/p{n}.txt are put on the scan rows exactly as build.place() does (rowdet, same masks).
Everything is then sorted into reading order (page, column, y) and read as an exam: instructions, passages
(a box = a boxed passage, boxes cut by a column/page edge are joined), questions (number, stem, [N점],
the 보기/passage/figure/table parts between stem and choices, choices ①-⑤), figures, tables, answer lines.
Lines are joined into paragraphs (a justified line goes on, a {n} line or a new indent ends a paragraph);
at a line join Korean words are rejoined with or without a space from the words seen elsewhere in the exam
and the particles/endings a broken word starts with; English hyphens are resolved the same way.

doc.json (version 1)
  {"version": 1,
   "meta":  {"title", "exam_title", "subject", "school", "date", "grade", "term", "period", "type", ...},
   "lang":  "ko" | "en"                      majority script of the body text
   "paper": [w_mm, h_mm]                     paper of the scanned original (picture sizes are relative to it)
   "items": [Item, ...],                     reading order
   "answers": {"answers": [...], "points": [...], "essay": [...]}   (from config.json, when given)
   "warnings": ["...", ...]}
  Item (and Part) types — text fields use the c/p{n}.txt inline markup (**bold** __underline__ //italic//
  ##box## ~~double~~ ^^Times^^ $math$) plus [[blank:W|label]] (an answer blank W em wide, label e.g. (A)):
    {"type": "instruction", "text"}                                       [1~3] 다음 글을 읽고 물음에 답하시오.
    {"type": "passage", "boxed": bool, "mode", "paras": [Para]}          mode: prose | verse | speaker | fixed
    {"type": "question", "num": "3" | "서술형 1", "stem", "points": 3 | null, "points_text": "[3점]",
     "parts": [Part], "choices": [Choice], "choice_layout": "auto" | "list" | "2col" | "3col" | "inline" | "table",
     "choice_head": [text] (table layout)}
    {"type": "figure", "src": "img/x.png", "w_mm", "h_mm", "align": "center" | "right"}
    {"type": "table", "rows": [[text]], "head": bool, "colw": [fractions]}
    {"type": "text", "paras": [Para]}                                     free notes, sub-questions
    {"type": "answer", "rows": [{"pre", "text", "post", "lines": n}]}     written-answer lines (서술형)
    {"type": "bogi", "title": "보기", "mode", "paras": [Para]}            only as a question part (or alone)
    {"type": "fixed", "w_mm", "h_mm", "els": [{"x", "y", "text", "size", "align"}]}   positioned lines kept as laid
                                                                          out (diagrams); x, y, size in mm
  Para: {"text", "kind": "p" | "line" | "item" | "speaker" | "foot" | "fig" | "tab" | "rule", "indent": bool,
         "align": "left" | "center" | "right", "size": relative size (1 = body), "speaker": text,
         "cells": [text] (kind tab), "src"/"w_mm"/"h_mm"/"float" (kind fig)}
  Choice: {"n": "①", "text"} or {"n": "①", "cells": [text, ...]} (table layout)
  Every item has "at": [page, column, y] (where it starts in the original).
"""
import os, re, sys, json, math, html as H
from collections import Counter

CIRC = '①②③④⑤⑥⑦⑧⑨⑩'
_MK = re.compile(r'^(?:\*\*|__|//|~~|##)+')
_MKE = re.compile(r'(?:\*\*|__|//|~~|##)+$')


def _plain(t):
    """visible text of a markup string (for classification)"""
    t = re.sub(r'\[\[blank:[^\]]*\]\]', '\uff3f', t)
    t = re.sub(r'(\*\*|__|//|~~|##|\^\^)', '', t)
    return t


def _lead(t):
    """markup-free start of a line (for ①, 1., [1~3] tests)"""
    return _MK.sub('', t.lstrip())


# ------------------------------------------------------------------ recording a page module
class _Page:
    def __init__(self, n):
        self.n = n; self.els = []; self.texts = []; self.masks = []; self.divx = None; self.divider_top = None
        self.header = None; self.error = None


def _recorder(pg, G, CFG, W):

    def frame(n=None, total=None, divider_top=None, cont=None, divx=None, cont_y=None, divider=True, footer=True, **k):
        pg.divx = divx; pg.divider_top = divider_top; return ''

    def header(title='', subj='', date='', *a, **k):
        pg.header = (str(title), str(subj), str(date)); return ''

    def rect(x0, y0, x1, y1, bw=2.5, cls='', top=True, track=True, fill=None, bot=True, **k):
        E.append(dict(t='rect', box=(x0, y0, x1, y1), top=top, bot=bot, fill=fill, track=track)); return ''

    def hline(x0, x1, y, bw=2.5, **k):
        E.append(dict(t='hline', box=(x0, y, x1, y))); return ''

    def vline(x, y0, y1, bw=2.5, **k):
        E.append(dict(t='vline', box=(x, y0, x, y1))); return ''

    def mask(n, x0, y0, x1, y1):
        pg.masks.append((x0, y0, x1, y1)); return ''

    def img(n, x0, y0, x1, y1, clean=(), name=None, black=40, white=None, pad=6, dst=None, **k):
        E.append(dict(t='img', box=(x0, y0, x1, y1), n=n, clean=[tuple(c) for c in clean], name=name or f'p{n}_{x0}_{y0}.png',
                      black=black, white=white, dst=dst))
        pg.masks.append((x0 - pad, y0 - pad, x1 + pad, y1 + pad)); return ''

    def blank(x0, x1, y, bw=1.6, **k):
        E.append(dict(t='blank', box=(x0, y, x1, y))); return ''

    def label(x, y, text, size=30, cls='', center=False, **k):
        E.append(dict(t='label', x=x, y=y, text=str(text), size=size, cls=cls, align='center' if center else 'left')); return ''

    def rlabel(xr, y, text, size=30, cls='', **k):
        E.append(dict(t='label', x=xr, y=y, text=str(text), size=size, cls=cls, align='right')); return ''

    def textline(x, yc, html, w=None, size=30, cls='', key='', meta=None, **k):
        E.append(dict(t='label', x=x, y=yc, text=_untag(html), size=size, cls=cls, align='left')); return ''

    def rtext(xr, yc, html, size=30, cls='', key='', meta=None, **k):
        E.append(dict(t='label', x=xr, y=yc, text=_untag(html), size=size, cls=cls, align='right')); return ''

    def grid(x0, x1, ys, cols=(), head=True, fill=None, bw=2.5, **k):
        E.append(dict(t='grid', box=(x0, ys[0], x1, ys[-1]), ys=list(ys), cols=list(cols), head=head)); return ''

    def bogi(x0, y0, x1, y1, title='〈 보 기 〉', tx=None, gap=None, bw=2.5, size=30, **k):
        E.append(dict(t='bogi', box=(x0, y0, x1, y1), title=str(title))); return ''

    def place_all(n, path):
        pg.texts.append(path); return ''

    def stub(*a, **k): return ''

    def _fur(on):
        pg.fur = bool(on); return ''

    class _E(list):                                  # elements recorded while in the furniture go to pg.furn
        def append(self, e):
            if getattr(pg, 'fur', False): pg.furn.append(e)
            else: list.append(self, e)
    pg.els = E = _E(); pg.furn = []
    import geom as _G
    ns = dict(frame=frame, header=header, rect=rect, hline=hline, vline=vline, mask=mask, img=img, blank=blank, label=label,
              rlabel=rlabel, textline=textline, rtext=rtext, grid=grid, bogi=bogi, place_all=place_all, inline=lambda s: s,
              place=stub, page_html=stub, _deco=stub, _fur=_fur, W=W, CFG=CFG, K=G.K, Y=G.Y, PW=G.PW, PROFILE=G.PROFILE, G=_G, H=H, re=re,
              json=json, os=os, CIR='①②③④⑤', FS=32 / 30, BOXPAD=12, RECTS=[], META={}, ROLE={})
    return ns


def _untag(h):
    return H.unescape(re.sub(r'<[^>]+>', '', str(h)))


def _record(n, W, G, CFG, warn):
    """run p{n}.py with the recorders -> _Page (None: not a content page, e.g. the answer page)"""
    path = f'{W}/p{n}.py'
    src = open(path, encoding='utf-8').read()
    if 'place_all' not in src: return None                    # answer key / custom page without exam text
    pg = _Page(n)
    ns = _recorder(pg, G, CFG, W)
    code = re.sub(r'^\s*from\s+build\s+import\s+\*\s*$', '', src, flags=re.M)
    # page furniture (running header, page number, page box, copyright line: engine/pdftext.py writes it under a
    # '# page furniture' comment): recorded as furniture, never content
    out, fur = [], False
    for ln in code.split('\n'):
        st = ln.strip()
        if st.startswith('#') and 'page furniture' in st:
            fur = True; out.append(re.sub(r'#.*', '_fur(1)', ln)); continue
        if fur and st.startswith('#'):
            fur = False; out.append(re.sub(r'#.*', '_fur(0)', ln)); continue
        out.append(ln)
    code = '\n'.join(out)
    ns.update(__name__=f'p{n}', __file__=path)
    try:
        exec(compile(code, path, 'exec'), ns)
        ns['page']()
    except Exception as e:                                    # keep what was recorded, read the text anyway
        pg.error = f'{type(e).__name__}: {e}'
        warn(f'p{n}.py: {pg.error} — 그림·상자 일부를 읽지 못했을 수 있음')
    if not pg.texts and os.path.exists(f'{W}/c/p{n}.txt'): pg.texts.append(f'{W}/c/p{n}.txt')
    return pg


# ------------------------------------------------------------------ text lines on the scan rows
def _lines(pg, path, warn):
    import build, rowdet
    n = pg.n
    rowdet.MASKS[n] = list(pg.masks)
    try: blocks = build.parse(path)
    except Exception as e:
        warn(f'{os.path.basename(path)}: {e}'); return []
    out = []
    for bi, bl in enumerate(blocks):
        o = bl['opts']; x0, x1, y0, y1 = bl['box']
        skip = tuple(int(v) for v in o['skip'].split('/')) if 'skip' in o else ()
        parsed = [build.flags_of(t) for t in bl['lines']]
        need = sum(1 for fl, t in parsed if 'y' not in fl)
        try:
            rs = [r for i, r in enumerate(rowdet.rows(n, x0, x1, y0, y1, float(o.get('thr', 6)), int(o.get('minh', 11)))) if i not in skip]
            for fl, t in parsed:
                if 'y' in fl: rs = [r for r in rs if abs(r['y'] - fl['y']) > 22]
        except Exception:
            rs = []
        if len(rs) < need:                                    # no scan / fewer rows: the rest evenly below
            if rs: pitch = (rs[-1]['y'] - rs[0]['y']) / max(1, len(rs) - 1) if len(rs) > 1 else 45
            else: pitch = (y1 - y0) / max(1, need)
            last = rs[-1]['y'] if rs else y0 - pitch / 2
            rs = rs + [dict(y=last + pitch * (k + 1), l=x0, r=x1) for k in range(need - len(rs))]
        it = iter(rs)
        font = o.get('font')
        for i, (fl, t) in enumerate(parsed):
            if 'y' in fl: r = dict(y=fl['y'], l=fl.get('x', x0), r=fl.get('r', x1))
            else: r = next(it)
            if t.startswith('@') or not t.strip(): continue
            if re.fullmatch(r'\s*«[^»]*»\s*', t) or re.fullmatch(r'\s*«OCR\??\s*«[^»]*»»\s*', t): continue   # OCR left nothing
            t = re.sub(r'«OCR\?\s*(.*?)»', r'\1', t).replace('\ue000', "'")   # unsure OCR reading: the reading itself
            out.append(dict(k='line', n=n, blk=bl['name'], bi=bi, i=i, text=t, fl=fl, y=float(r['y']), l=float(fl.get('x', r['l'])),
                            r=float(fl.get('r', r['r'])), bx=(x0, x1, y0, y1), kind='n' if 'n' in fl else 'j',
                            fx='x' in fl, size=float(fl.get('size', o.get('size', 30))), font=fl.get('font') or font,
                            ocr=o.get('ocr') == '1'))
    return out


# ------------------------------------------------------------------ joining broken lines
_KPART = set('은 는 이 가 을 를 에 의 도 로 와 과 고 며 면 서 지 게 나 야 요 니 데 다 죠 네 군 랑 만 뿐 께 엔 엘 든 던 된 될 할 한 함 해 했 하 히 기 음 임 적 들 등 처럼 까지 부터 에서 에게 으로 이다 였다 이며 하고 하여 해서 했다 한다 된다 있다 없다 니다 습니다 다는 다고 라는 라고 이라 이고 이나 에는 에도 와의 과의 으며 으나 이고 이지'.split())
_KEND = set('은 는 을 를 에 의 도 와 과 고 며 면 서 게 다 요 듯 께 랑 만 뿐 한 된 할 될 던 처럼 까지 부터 에서 에게 으로 로서 로써'.split())


_KSOLO = set('그 이 저 및 등 수 것 때 더 안 못 잘 또 각 한 두 세 네 새 온 옛 첫 큰 내 제 왜 곧 꼭 늘 참 좀 너 나 날 뭐 줄 뿐 데 듯 채 척 번 개 명 년 월 일 시 분 곳 앞 뒤 위 밑 속 안 밖 말 글 길 집 돈 땅 물 불 눈 손 발 몸 맘 꿈 별 달 해 산 강 꽃 풀 책 칸 쪽 장 편 권 판 차 회 점 겸 및'.split())
_GEN = [None]


def _general():
    """general Korean spacing table + model weights (engine/kospace.json, from the Korean Wikipedia, CC BY-SA 4.0)"""
    if _GEN[0] is None:
        try: _GEN[0] = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kospace.json'), encoding='utf-8'))
        except (OSError, ValueError): _GEN[0] = dict(weights=[0.3, 0.6, 0.4, 1.3] + [0] * 12, syl={}, pairs={})
    return _GEN[0]


def _hangul(c): return '가' <= c <= '힣'


class Joiner:
    """rejoin words broken at line ends (Korean exams are set with breaks inside words).  Learned from the
    exam's own text: its words (only those inside a line: the first/last word of a line may be a piece of a
    broken word), how often a syllable ends / starts a word, and how often two syllables meet inside a word
    or across a space.  Plus: the joined word occurs elsewhere -> no space; the next line starts with a bare
    particle/ending (은, 는, 고, 다 ...) -> no space."""
    TOK = re.compile(r'[\w가-힣]+')

    def __init__(self, all_lines):
        self.v, self.st = self.stats(all_lines)

    @classmethod
    def stats(cls, lines):
        v = Counter(); st = Counter()
        for t in lines:
            ws = [w for w in (''.join(cls.TOK.findall(x)) for x in _plain(t).split()) if w]
            for k, w in enumerate(ws):
                if 0 < k < len(ws) - 1: v[w] += 1
                hs = [c for c in w]
                for c1, c2 in zip(hs, hs[1:]): st['w' + c1 + c2] += 1              # inside a word
                for c in hs: st['o' + c] += 1
                if k < len(ws) - 1: st['e' + w[-1]] += 1                           # ends a word (a space follows)
                if k > 0: st['s' + w[0]] += 1                                      # starts a word
                if k < len(ws) - 1: st['x' + w[-1] + ws[k + 1][0]] += 1             # across a space
        return v, st

    def _edge(self, s, last):
        m = list(self.TOK.finditer(_plain(s)))
        return (m[-1].group(0) if last else m[0].group(0)) if m else ''

    def features(self, A, B, pb, gen=None):
        """features of a join between word piece A (end of a line) and B (start of the next).  gen: the general
        table (engine/kospace.json: syllable / syllable-pair counts and the model weights, learned from the Korean
        Wikipedia, CC BY-SA 4.0 — no exam text) or, in training, a stats Counter"""
        st, v = self.st, self.v
        ca, cb = A[-1], B[0]
        lg = lambda p, q: math.log((p + 0.5) / (q + 0.5))
        G = gen if gen is not None else _general()
        if isinstance(G, dict) and 'st' in G:                       # training: raw counts
            gs = G['st']; ge = (gs['e' + ca], gs['o' + ca]); gb = (gs['s' + cb], gs['o' + cb]); gp = (gs['x' + ca + cb], gs['w' + ca + cb])
        else:
            sa = G['syl'].get(ca, [0, 0, 0]); sb = G['syl'].get(cb, [0, 0, 0]); pp = G['pairs'].get(ca + cb, [0, 0])
            ge = (sa[0], sa[2]); gb = (sb[1], sb[2]); gp = (pp[0], pp[1])
        rest = pb.split()[0] if pb.split() else pb
        rest = re.sub(r'[^가-힣]+$', '', rest)
        jong = (ord(ca) - 0xAC00) % 28
        ab = v.get(A + B, 0)
        return [
            lg(st['e' + ca], st['o' + ca] - st['e' + ca]),          # this exam: ca ends a word
            lg(st['s' + cb], st['o' + cb] - st['s' + cb]),          # this exam: cb starts a word
            lg(st['x' + ca + cb], st['w' + ca + cb]),               # this exam: the pair across a space / inside a word
            lg(ge[0], ge[1] - ge[0]), lg(gb[0], gb[1] - gb[0]), lg(gp[0], gp[1]),     # the same, general
            math.log1p(ab),                                         # the joined word occurs elsewhere
            1.0 if rest in _KPART else 0.0,                         # the next line starts with a bare particle / ending
            1.0 if (A.endswith('다') and re.match(r'(면|는|고|가|며|니|지만|던|든지|라|만)', B)) else 0.0,
            math.log1p(v.get(B, 0)) if len(B) >= 2 else 0.0,
            math.log1p(v.get(A, 0)) if len(A) >= 2 else 0.0,
            1.0 if len(A) == 1 else 0.0, 1.0 if len(rest) == 1 else 0.0,
            1.0 if jong in (4, 8) else 0.0,                         # ㄴ / ㄹ final: adnominal endings (한, 된, 할 …)
            1.0 if (len(A) == 1 and A in _KSOLO) else 0.0,          # one-syllable words (그, 이, 및, 등, 몇 …)
        ]

    def score(self, A, B, pb):
        """> 0: a space between word piece A (end of a line) and B (start of the next)"""
        w = _general()['weights']
        return w[0] + sum(a * b for a, b in zip(w[1:], self.features(A, B, pb)))

    def space(self, a, b):
        """True: a space between line a and line b"""
        pa, pb = _plain(a).rstrip(), _plain(b).lstrip()
        if not pa or not pb: return False
        ca, cb = pa[-1], pb[0]
        if ca == '-' and len(pa) > 1 and pa[-2].isalpha() and cb.isalpha():
            return False                                      # hyphen kept or dropped by join()
        if ca in '.,?!:;)]}”’」』〉》>…' or cb in '([{“‘「『〈《<※*①②③④⑤ⓐⓑⓒⓓⓔ㉠㉡㉢㉣㉤': return True
        if not (_hangul(ca) and _hangul(cb)):
            return not (ca in '(“‘[' or cb in ')”’].,?!:;')
        A, B = self._edge(a, True), self._edge(b, False)
        if not A or not B: return True
        return self.score(A, B, pb) > 0

    def join(self, a, b):
        if not a: return b
        if not b: return a
        # markup that closes at the end of a and reopens at the start of b continues across the join
        for mk in ('**', '__', '//', '~~', '##', '^^'):
            if a.endswith(mk) and b.startswith(mk) and a.count(mk) % 2 == 0 and b.count(mk) % 2 == 0:
                inner = self.join(a[:-len(mk)], b[len(mk):])
                return inner
        pa = _plain(a).rstrip()
        if pa.endswith('-') and len(pa) > 1 and pa[-2].isalpha():
            A, B = self._edge(a, True), self._edge(b, False)
            if self.v.get(A + B, 0) and not self.v.get(A + '-' + B, 0):
                return a.rstrip()[:-1] + b.lstrip()
            return a.rstrip() + b.lstrip()
        return a.rstrip() + (' ' if self.space(a, b) else '') + b.lstrip()


# ------------------------------------------------------------------ helpers
def _inside(box, x, y, tol=18):
    x0, y0, x1, y1 = box
    return x0 - tol <= x <= x1 + tol and y0 - 6 <= y <= y1 + 6


def _area(b): return max(1, (b[2] - b[0]) * (b[3] - b[1]))


_STEM = re.compile(r'^(\d{1,2})\s*[.．]\s*(?!\d)')
_STEM2 = re.compile(r'^\[\s*(서술형|논술형|서답형)\s*(\d+)\s*\]\s*|^(서술형|서답형)\s*(\d+)\s*[.)]\s*')
_INSTR = re.compile(r'^\[\s*\d+\s*[-~～∼〜]\s*\d+\s*\]|^\[\s*\d+\s*,|물음에\s*답하시오|^※\s*다음')
_SPK = re.compile(r'^((?:\*\*|//)?[A-Za-z가-힣][A-Za-z가-힣 .\'’()]{0,18}?(?:\*\*|//)?)\s*:\s+(?=\S)')
_ITEM = re.compile(r'^(?:[①-⑩]|[㉠-㉭]|[ⓐ-ⓩ]|[ㄱ-ㅎ]\s*[.)]|\([가-하A-Za-z0-9ㄱ-ㅎ]\)|[가-하]\.|\d+\)|\d+\.|[A-Za-z][.)](?=\s)|[•·▪◦※*\-–])\s*')


def _is_choice(t): return bool(re.match(r'^[①-⑤]', _lead(t)))


def _choice_cells(t):
    """a tab line of choices ('① a ¦ ② b') -> ['① a', '② b'] (None if it is not one)"""
    if ' ¦ ' not in t: return None
    cs = [c.strip() for c in t.split(' ¦ ')]
    if all(re.match(r'^[①-⑤]', _lead(c)) for c in cs if c): return [c for c in cs if c]
    return None


def _orphan(t):
    """drop a markup token left open at the start once '**1.**' / '**①**' lost its number"""
    t = t.lstrip()
    for mk in ('**', '__', '//', '~~', '##'):
        if t.startswith(mk) and t.count(mk) % 2 == 1: return t[len(mk):].lstrip()
    return t


def _points(t):
    """'stem»[3점]' or 'stem [3점]' -> (stem, 3 | None, '[3점]')"""
    if '»' not in t:
        m = re.search(r'\s*(\[\s*(?:총\s*)?\d+(?:\.\d+)?\s*점\s*\])\s*$', t)
        if not m: return t, None, ''
        t = t[:m.start()] + '»' + m.group(1)
    a, b = t.split('»', 1); b = b.strip()
    m = re.search(r'(\d+(?:\.\d+)?)\s*점', b)
    v = float(m.group(1)) if m else None
    if v is not None and v == int(v): v = int(v)
    return a.rstrip(), v, b


def _strip_wrap(t):
    """'**[2-3] 다음 글을 …**' -> '[2-3] 다음 글을 …' (a markup pair around the whole line)"""
    t = t.strip()
    for mk in ('**', '__', '//'):
        if t.startswith(mk) and t.endswith(mk) and t.count(mk) == 2: return t[len(mk):-len(mk)].strip()
    return t


# ------------------------------------------------------------------ the reader
class Reader:
    def __init__(self, E=None):
        self.W = E or os.environ['EXAM']
        import geom as G
        self.G = G; self.CFG = G.CFG
        self.warnings = []
        self.px_mm = G.PAPER_MM[0] / G.PW                   # mm per scan px of the original paper

    def warn(self, s):
        if s not in self.warnings: self.warnings.append(s)

    # ---------------------------------------------------------- pages
    def pages(self):
        W = self.W
        nums = sorted(int(m.group(1)) for f in os.listdir(W) for m in [re.fullmatch(r'p(\d+)\.py', f)] if m)
        out = []
        for n in nums:
            pg = _record(n, W, self.G, self.CFG, self.warn)
            if pg is None: continue
            pg.lines = []
            for p in pg.texts:
                p = p if os.path.isabs(p) else os.path.join(W, p)
                if os.path.exists(p): pg.lines += _lines(pg, p, self.warn)
            out.append(pg)
        return out

    def run(self):
        pages = self.pages()
        self.joiner = Joiner([l['text'] for pg in pages for l in pg.lines])
        sz = sorted(l['size'] for pg in pages for l in pg.lines)
        self.base = sz[len(sz) // 2] if sz else 30.0            # body size: other sizes are relative to it
        stream = []; head_txt = []
        for pg in pages:
            s, h = self.page_stream(pg)
            stream += s; head_txt += h
        self.merge_split_boxes(stream)
        items = self.read(stream)
        meta = self.meta(pages, head_txt)
        body = ' '.join(_plain(l['text']) for pg in pages for l in pg.lines)
        ko = sum(_hangul(c) for c in body); en = sum(c.isascii() and c.isalpha() for c in body)
        doc = dict(version=1, meta=meta, lang='en' if en > 1.4 * ko else 'ko', paper=list(self.G.PAPER_MM), items=items,
                   warnings=self.warnings)
        if self.CFG.get('answers'):
            doc['answers'] = {k: self.CFG.get(k) for k in ('answers', 'points', 'essay', 'answer_style', 'answer_title', 'answer_sub') if self.CFG.get(k)}
        return doc

    # ---------------------------------------------------------- meta
    def meta(self, pages, head_txt):
        C = self.CFG; m = dict(C.get('meta') or {})
        m.setdefault('title', C.get('title', ''))
        if C.get('school'): m.setdefault('school', C['school'])
        if C.get('subject'): m.setdefault('subject', C['subject'])
        hs = [re.sub(r'\s+', ' ', _plain(t)).strip() for t in head_txt if t and t.strip()]
        for t in hs:
            if 'subject' not in m:
                mm = re.search(r'과\s*목\s*[(（]\s*([^)）]+?)\s*[)）]', t)
                if mm: m['subject'] = mm.group(1).strip()
            if 'date' not in m and re.search(r'\d+\s*월.*\d+\s*일', t): m['date'] = re.sub(r'\(\s*(\d+)\s*\)', r'\1', t)
            if 'exam_title' not in m and re.search(r'학년도|고사|시험|평가', t) and '과목' not in t:
                m['exam_title'] = re.sub(r'\(\s*(\d+)\s*\)', r'\1', t)
        if 'subject' not in m:
            mm = re.search(r'(국어|영어|수학|과학|사회|역사|도덕|기술|가정|한문|정보|음악|미술|체육|일본어|중국어|물리|화학|생명과학|지구과학|통합사회|통합과학)\s*$', m.get('title', ''))
            if mm: m['subject'] = mm.group(1)
        if 'exam_title' not in m and m.get('title'):
            t = m['title']
            if m.get('subject') and t.endswith(m['subject']): t = t[:-len(m['subject'])].strip()
            m['exam_title'] = t
        if 'grade' not in m:
            mm = re.search(r'(?<!\d)\(?\s*(\d)\s*\)?\s*학년(?!도)', m.get('exam_title', '') + ' ' + m.get('title', ''))
            if mm: m['grade'] = mm.group(1)
        for k in list(m):                     # the new-exam template's placeholders (OO중학교, 과목) are not printed
            if isinstance(m[k], str) and (re.search(r'O{2}|○{2}', m[k]) or m[k].strip() == '과목'): m[k] = ''
        return m

    # ---------------------------------------------------------- one page -> elements in reading order
    def page_stream(self, pg):
        G = self.G
        dl = G.DIVX_DEFAULT if pg.divx is None else ([pg.divx] if isinstance(pg.divx, (int, float)) else list(pg.divx))
        bounds = G.col_bounds(dl)
        colw = (bounds[-1] - bounds[0]) / max(1, len(bounds) - 1)
        htop = pg.divider_top if pg.divider_top is not None else (400 if pg.header else 0)
        head_txt = list(pg.header or ()) + [e['text'] for e in getattr(pg, 'furn', []) if e.get('t') == 'label']

        def col_of(x0, x1):
            if x1 - x0 > 1.45 * colw and len(bounds) > 2: return 0
            return G.col_of((x0 + x1) / 2, bounds)

        lines = []
        for l in pg.lines:
            if l['y'] < htop: head_txt.append(l['text']); continue
            l['col'] = col_of(l['l'], max(l['l'] + 10, min(l['r'], l['bx'][1])))
            lines.append(l)
        els = []
        for e in pg.els:
            if e['t'] == 'label':
                if e['y'] < htop: head_txt.append(e['text']); continue
                x = e['x']; w = 18 * len(e['text'])
                x0, x1 = (x - w / 2, x + w / 2) if e['align'] == 'center' else ((x - w, x) if e['align'] == 'right' else (x, x + w))
                e = dict(e, box=(x0, e['y'], x1, e['y']))
            b = e['box']
            if b[3] <= htop and e['t'] in ('rect', 'hline', 'vline', 'grid'): continue
            if e['t'] == 'rect' and not e.get('track', True) and e.get('fill'): continue     # shading, not a box
            e = dict(e, col=col_of(b[0], b[2]), n=pg.n)
            els.append(e)
        # tables drawn from a rect + rules (a table built by hand in p{n}.py)
        rules = [e for e in els if e['t'] in ('hline', 'vline')]
        for r in [e for e in els if e['t'] == 'rect']:
            x0, y0, x1, y1 = r['box']
            hs = sorted({e['box'][1] for e in rules if e['t'] == 'hline' and y0 + 8 < e['box'][1] < y1 - 8 and e['box'][0] <= x0 + 15 and e['box'][2] >= x1 - 15})
            vs = sorted({e['box'][0] for e in rules if e['t'] == 'vline' and x0 + 8 < e['box'][0] < x1 - 8 and e['box'][1] <= y0 + 15 and e['box'][3] >= y1 - 15})
            if hs and (len(hs) + 1) * 90 > (y1 - y0) * 0.9:
                r.update(t='grid', ys=[y0] + hs + [y1], cols=vs, head=False)
        # blanks: their labels, the line they belong to, or an answer row of their own
        labels = [e for e in els if e['t'] == 'label']
        blanks = [e for e in els if e['t'] == 'blank']
        used = set()
        for b in blanks:
            bx0, by, bx1, _ = b['box']; b['lab'] = ''; b['after'] = ''
            for la in labels:
                if id(la) in used: continue
                if bx0 - 12 <= la['x'] <= bx1 + 12 and by - 45 <= la['y'] <= by + 4 and la['align'] == 'center' and len(la['text']) <= 6:
                    b['lab'] = la['text']; used.add(id(la))
            for la in labels:
                if id(la) in used: continue
                if abs(la['x'] - bx1) <= 14 and abs(la['y'] - by) <= 22 and len(_plain(la['text']).strip()) <= 2 and la['align'] == 'left':
                    b['after'] = la['text']; used.add(id(la))
        ans_rows = []
        for b in blanks:
            bx0, by, bx1, _ = b['box']
            tok = b['tok'] = f"[[blank:{max(2.0, (bx1 - bx0) / 32):.1f}|{b['lab']}]]{b['after']}"
            best = None
            for l in lines:
                if abs(l['y'] - (by - 14)) <= 24 and l['col'] == b['col']:
                    d = abs(l['y'] - (by - 14))
                    if best is None or d < best[0]: best = (d, l)
            if best:
                l = best[1]
                if bx0 >= l['r'] - 25: l['text'] = l['text'].rstrip() + ' ' + tok
                elif bx1 <= l['l'] + 25: l['text'] = tok + ' ' + l['text'].lstrip()
                elif ' ¦ ' in l['text']:
                    cells = l['text'].split(' ¦ ')
                    k = max(1, min(len(cells) - 1, round((bx0 - l['l']) / max(1, l['r'] - l['l']) * len(cells))))
                    l['text'] = ' ¦ '.join(cells[:k]) + ' ' + tok + ' ' + ' ¦ '.join(cells[k:])
                    l['text'] = l['text'].replace(' ¦ ' + tok, ' ' + tok).replace(tok + ' ¦ ', tok + ' ')
                else:
                    t = l['text']; pos = int(len(t) * (bx0 - l['l']) / max(1, l['r'] - l['l']))
                    sp = [m.start() for m in re.finditer(' ', t)]
                    pos = min(sp, key=lambda s: abs(s - pos)) if sp else len(t)
                    l['text'] = t[:pos] + ' ' + tok + ' ' + t[pos:].lstrip()
                used.add(id(b))
            else:
                ans_rows.append(b)
        # answer rows (서술형): a blank with the labels on its row
        rows = []
        for b in sorted(ans_rows, key=lambda e: e['box'][1]):
            by = b['box'][1]
            rc = [r for r in rows if r['col'] == b['col']]
            if rc and abs(rc[-1]['ys'][-1] - by) < 95 and not any(
                    l['y'] < by - 20 and l['y'] > rc[-1]['ys'][-1] for l in lines if l['col'] == b['col']):
                r = rc[-1]; r['ys'].append(by); r['toks'].append(b['tok']); r['x1'] = max(r['x1'], b['box'][2]); continue
            rows.append(dict(t='answer', col=b['col'], ys=[by], toks=[b['tok']], x0=b['box'][0], x1=b['box'][2], n=pg.n, pre='', text='', post=''))
        for r in rows:
            y0, y1 = r['ys'][0] - 45, r['ys'][-1] + 10
            for la in labels:
                if id(la) in used or la['col'] != r['col'] or not (y0 <= la['y'] <= y1): continue
                t = la['text'].strip()
                if la['align'] == 'right': r['post'] = (r['post'] + ' ' + t).strip()
                elif t in ('☞', '→', '▶', '⇒', '답:', '답 :', '정답:', '정답 :'): r['pre'] = t
                elif la['x'] < r['x0'] - 5 and not r['text']: r['pre'] = (r['pre'] + ' ' + t).strip()
                else: r['text'] = (r['text'] + ' ' + t).strip()
                used.add(id(la))
            r['box'] = (r['x0'] - 70, y0, r['x1'], y1); r['y'] = r['ys'][0] - 15
        # a blank on a row of its own without labels: a text line that is only the blank ('(A)_____')
        for r in [r for r in rows if not (r['pre'] or r['text'] or r['post'])]:
            rows.remove(r)
            for by, tk in zip(r['ys'], r['toks']):
                lines.append(dict(k='line', n=pg.n, blk='blank', bi=-1, i=0, text=tk, fl={}, y=float(by - 14), l=float(r['x0']), r=float(r['x1']),
                                  bx=(r['x0'], r['x1'], by - 30, by), kind='n', fx=False, size=30.0, font=None, ocr=False, col=r['col']))
        # what is left: free labels (text without a scan row: footnotes, signs) become lines
        for la in labels:
            if id(la) in used: continue
            t = la['text'].strip()
            if not t: continue
            if len(t) <= 2 and not re.search(r'[\w가-힣]', t):     # a mark set into a text line ('.', ':')
                on = [l for l in lines if abs(l['y'] - la['y']) < 30 and l['l'] - 10 <= la['x'] <= l['r'] + 40 and l['col'] == la['col']]
                if on:
                    l = on[0]; s_ = l['text']
                    if la['x'] >= l['r'] - 12: l['text'] = s_.rstrip() + t
                    else:
                        pos = int(len(s_) * (la['x'] - l['l']) / max(1, l['r'] - l['l']))
                        sp = [m.end() for m in re.finditer(r'\S(?=\s)', s_)]
                        pos = min(sp, key=lambda s: abs(s - pos)) if sp else len(s_)
                        l['text'] = s_[:pos] + t + s_[pos:]
                    continue
            lines.append(dict(k='line', n=pg.n, blk='label', bi=-1, i=0, text=t, fl={}, y=float(la['y']), l=float(la['box'][0]),
                              r=float(la['box'][2]), bx=la['box'], kind='n', fx=False, size=float(la['size']), font=None, ocr=False,
                              col=la['col'], align=la['align'], label=True))
        # containers: innermost box holding each element
        conts = [e for e in els if e['t'] in ('rect', 'bogi', 'grid') and (e['box'][2] - e['box'][0]) > 120 and (e['box'][3] - e['box'][1]) > 30]
        for c in conts: c['m'] = []
        atoms = lines + [e for e in els if e['t'] == 'img'] + rows
        for a in atoms:
            if a.get('k') == 'line': x, y = a['l'], a['y']
            elif a['t'] == 'img': x, y = (a['box'][0] + a['box'][2]) / 2, (a['box'][1] + a['box'][3]) / 2
            else: x, y = a['x0'], a['y']
            best = None
            for c in conts:
                b = c['box']
                if c['t'] == 'bogi': b = (b[0], b[1] + 6, b[2], b[3])
                if _inside(b, x, y) and (a.get('k') != 'line' or a['r'] <= c['box'][2] + 40):
                    if best is None or _area(c['box']) < _area(best['box']): best = c
            if best is not None and not (a.get('t') == 'img' and _area(a['box']) > 0.8 * _area(best['box'])): best['m'].append(a); a['in'] = best
        conts = [c for c in conts if c['m']]
        # nested boxes: the inner one is part of the outer one
        for c in conts:
            for d in conts:
                if d is not c and _area(d['box']) > _area(c['box']) and _inside(d['box'], c['box'][0], c['box'][1], 6) and _inside(d['box'], c['box'][2], c['box'][3], 6):
                    if 'in' not in c or _area(d['box']) < _area(c['in']['box']): c['in'] = d
        for c in conts:
            if 'in' in c: c['in']['m'].append(c)
        top = [a for a in atoms if 'in' not in a] + [c for c in conts if 'in' not in c]
        key = lambda a: (a.get('col', 0), (a['y'] if 'y' in a and a.get('t') not in ('rect', 'bogi', 'grid', 'img') else a['box'][1]))
        top.sort(key=key)
        return [dict(a, page=pg.n) for a in top], head_txt

    def merge_split_boxes(self, stream):
        """a box cut by a column / page edge (drawn with an open edge: top=False / bot=False) continues in
        the next box"""
        last = None
        for a in stream:
            if a.get('t') == 'rect':
                if last is not None and (not a.get('top', True) or not last.get('bot', True)): a['cont_of'] = last
                last = a

    # ---------------------------------------------------------- paragraphs
    def paras(self, members, box=None, mode=None):
        """lines (+ pictures, tables, inner boxes) of one box or of a free run -> (mode, [Para])"""
        J = self.joiner
        ms = sorted(members, key=lambda a: (a['y'] if a.get('k') == 'line' or a.get('t') == 'answer' else a['box'][1], a.get('l', 0)))
        lines = [m for m in ms if m.get('k') == 'line']
        if mode is None: mode = self.mode_of(lines, box)
        if mode == 'fixed': return mode, self.fixed(ms, box)
        # left edge of the text (most common start) -> first-line indents, hanging indents
        ls = [round(l['l'] / 6) * 6 for l in lines if not l.get('label')]
        cnt = Counter(ls)
        base = min((x for x in cnt if cnt[x] >= max(2, 0.2 * len(ls))), default=min(ls) if ls else 0)
        tl = [l for l in lines if not l.get('label')]
        right = max((l['r'] for l in tl), default=0); width = max(1, right - base)
        # an unjustified line that still fills the width (a tab line, a line with a blank) does not end a paragraph
        figs = [m['box'] for m in ms if m.get('t') == 'img']

        def ek(l):
            if l['kind'] == 'j': return 'j'
            if mode != 'prose' or l.get('label'): return 'n'
            for f in figs:                                  # beside a picture: its edge is the right margin
                if f[1] - 10 <= l['y'] <= f[3] + 10 and l['r'] < f[0] + 5: return 'j' if l['r'] >= f[0] - 0.16 * width else 'n'
            return 'j' if l['r'] >= right - 0.035 * width else 'n'
        out = []; cur = None; prev = None; pind = False
        gaps = sorted(b['y'] - a['y'] for a, b in zip(lines, lines[1:]) if 15 < b['y'] - a['y'] < 120)
        pitch = gaps[len(gaps) // 2] if gaps else 45
        for m in ms:
            if m.get('k') != 'line':
                if m.get('t') == 'img':
                    fig = self.figure(m)
                    beside = [l for l in lines if m['box'][1] - 10 <= l['y'] <= m['box'][3] + 10 and l['r'] < m['box'][0] + 5]
                    bw = (box[2] - box[0]) if box else 900
                    fig.update(kind='fig')
                    if beside and (m['box'][2] - m['box'][0]) < 0.62 * bw: fig['float'] = 'right'
                    out.append(fig)
                elif m.get('t') == 'grid':
                    out.append(dict(self.table(m), kind='table'))
                elif m.get('t') == 'answer':
                    if out and out[-1].get('kind') == 'answer': out[-1]['rows'].append(self.answer_row(m))
                    else: out.append(dict(kind='answer', rows=[self.answer_row(m)]))
                elif m.get('t') in ('rect', 'bogi'):
                    mo, ps = self.paras(m['m'], m['box'])
                    out.append(dict(kind='box', title=self.bogi_title(m) if m['t'] == 'bogi' else None, mode=mo, paras=ps))
                cur = None; prev = None; continue
            t = m['text'].strip(); lead = _lead(t)
            size = round(m['size'] / self.base, 2)
            ind = (m['l'] - base) > 14 and not m.get('label')
            if ' ¦ ' in t and not _choice_cells(t):
                out.append(dict(kind='tab', cells=[c.strip() for c in t.split(' ¦ ')], text='', size=size)); cur = None; prev = m; continue
            spk = _SPK.match(lead) if mode == 'speaker' else None
            item = bool(_ITEM.match(lead))
            if item and mode == 'prose' and not ind and prev is not None and prev['kind'] == 'j' \
                    and not re.match(r'^(?:\d+[.)]|[①-⑩]|[ㄱ-ㅎ]\s*[.)]|[•·▪◦※\-–])', lead):
                item = False                                # '㉢ …', '(A) …' running on inside a paragraph
            if mode == 'speaker':
                new = cur is None or bool(spk) or item or (lead[:1] in '[(' and not ind) or m.get('label') or cur.get('kind') == 'foot'
            else:
                new = (cur is None or prev is None or ek(prev) == 'n' or '»' in prev['text'] or mode == 'verse' or m.get('label')
                       or (ind and not pind and not (cur.get('kind') == 'item' and ek(prev) == 'j')) or item)
            new = new or (prev is not None and m['y'] - prev['y'] > 1.75 * pitch) or (cur is not None and abs(size - cur.get('size', 1)) > 0.08)
            if new:
                p = dict(kind='line' if mode == 'verse' else 'p', text=t, size=size)
                if m.get('align') in ('center', 'right'): p['align'] = m['align']
                if spk:
                    p.update(kind='speaker', speaker=spk.group(1).strip(), text=lead[spk.end():].strip())
                elif lead.startswith('*') and not lead.startswith('**') and (size < 0.97 or m.get('label') or len(_plain(t)) < 70):
                    p['kind'] = 'foot'
                elif item and mode != 'verse':
                    p['kind'] = 'item'
                if ind and p['kind'] == 'p' and mode == 'prose': p['indent'] = True
                if prev is not None and m['y'] - prev['y'] > 1.75 * pitch and out: p['gap'] = True
                out.append(p); cur = p
            else:
                cur['text'] = J.join(cur['text'], t)
            cur['open'] = ek(m) == 'j' and '»' not in t        # a justified last line: goes on in the next box
            prev = m; pind = ind
        # a lone 'item' in running prose ('(B) This is ...', 'ⓒ After ...') is an ordinary paragraph
        for i, p in enumerate(out):
            if p.get('kind') == 'item' and mode == 'prose' and not re.match(r'^(?:\d+[.)]|[①-⑩]|[ㄱ-ㅎ]\s*[.)]|[•·▪◦※\-–])', _lead(p['text'])):
                if not ((i and out[i - 1].get('kind') == 'item') or (i + 1 < len(out) and out[i + 1].get('kind') == 'item')): p['kind'] = 'p'
        for p in out:
            if p.get('size') in (1, 1.0): p.pop('size', None)
        return mode, out

    def mode_of(self, lines, box):
        if not lines: return 'prose'
        tl = [l for l in lines if not l.get('label')]
        same_y = sum(1 for a, b in zip(tl, tl[1:]) if abs(a['y'] - b['y']) < 10 and ' ¦ ' not in a['text'])
        tiny = sum(1 for l in tl if l['fx'] and len(_plain(l['text']).strip()) <= 2)
        if box and len(tl) <= 16 and (same_y >= 1 or tiny >= 1): return 'fixed'     # a small diagram in a box
        spk = sum(1 for l in lines if _SPK.match(_lead(l['text'])))
        if spk >= 2 and spk >= 0.25 * len(lines): return 'speaker'
        nn = sum(1 for l in lines if l['kind'] == 'n')
        if len(lines) >= 3 and nn >= 0.7 * len(lines):
            # many short unjustified lines: verse (poem / lyrics / message) unless they fill the width
            w = (box[2] - box[0]) if box else max(l['r'] for l in lines) - min(l['l'] for l in lines)
            full = sum(1 for l in lines if (l['r'] - l['l']) > 0.9 * w)
            if full < 0.5 * len(lines): return 'verse'
        return 'prose'

    def fixed(self, ms, box):
        x0 = box[0] if box else min(m.get('l', m.get('box', (0,))[0]) for m in ms)
        y0 = box[1] if box else min(m.get('y', 0) for m in ms)
        els = []
        for m in ms:
            if m.get('k') == 'line':
                els.append(dict(x=round((m['l'] - x0) * self.px_mm, 2), y=round((m['y'] - y0) * self.px_mm, 2), text=m['text'].replace(' ¦ ', '   '),
                                size=round(m['size'] * 32 / 30 * self.px_mm, 2), align=m.get('align', 'left')))
        return [dict(kind='fixed', els=els, w_mm=round(((box[2] - box[0]) if box else 800) * self.px_mm, 1),
                     h_mm=round(((box[3] - box[1]) if box else 300) * self.px_mm, 1))]

    def bogi_title(self, c):
        t = re.sub(r'[\s〈〉<>《》()\[\]]', '', c.get('title', '보기'))
        return t or '보기'

    def figure(self, e):
        src = self.crop(e)
        x0, y0, x1, y1 = e.get('dst') or e['box']
        return dict(src=src, w_mm=round((x1 - x0) * self.px_mm, 1), h_mm=round((y1 - y0) * self.px_mm, 1))

    def crop(self, e):
        """the picture file (img/<name>, the same crop as build.img makes; made here when missing)"""
        rel = 'img/' + e['name']; p = os.path.join(self.W, rel); scan = os.path.join(self.W, 'scan', f"w{e['n']}.png")
        if os.path.exists(p) and (not os.path.exists(scan) or os.path.getmtime(p) >= os.path.getmtime(scan)): return rel
        try:
            import cv2, numpy as np, memo
            x0, y0, x1, y1 = e['box']

            def cut():
                g = memo.imread(scan).copy()
                for (a, b_, c, d) in e['clean']:
                    reg = g[b_:d, a:c]; bg = float(np.percentile(reg, 75))
                    m = cv2.dilate((reg < bg - 28).astype(np.uint8), np.ones((5, 5), np.uint8))
                    full = np.zeros_like(g); full[b_:d, a:c] = m * 255
                    g = cv2.inpaint(g, full, 5, cv2.INPAINT_TELEA)
                crop = g[y0:y1, x0:x1].astype(np.float32)
                wp = e['white'] if e['white'] is not None else float(np.percentile(crop, 97))
                return np.clip((crop - e['black']) / max(1, wp - e['black']) * 255, 0, 255).astype(np.uint8)
            crop = memo.cached(f"img{e['n']},{x0},{y0},{x1},{y1},{e['clean']!r},{e['black']},{e['white']}", scan, cut)
            os.makedirs(os.path.dirname(p), exist_ok=True); cv2.imwrite(p, crop)
        except Exception as ex:
            self.warn(f"그림 {rel}: {ex}")
        return rel

    def table(self, g):
        ys = g['ys']; xs = [g['box'][0]] + sorted(g['cols']) + [g['box'][2]]
        cells = [[[] for _ in range(len(xs) - 1)] for _ in range(len(ys) - 1)]
        for m in g['m']:
            if m.get('k') != 'line': continue
            x = m['l'] + 4 if m.get('align') != 'center' else (m['l'] + m['r']) / 2
            if m.get('align') == 'right': x = m['r'] - 4
            i = max(0, min(len(ys) - 2, next((k for k in range(len(ys) - 1) if ys[k] <= m['y'] < ys[k + 1]), len(ys) - 2)))
            j = max(0, min(len(xs) - 2, next((k for k in range(len(xs) - 1) if xs[k] <= x < xs[k + 1]), 0)))
            cells[i][j].append(m)
        rows = []
        for r in cells:
            row = []
            for c in r:
                c.sort(key=lambda m: (m['y'], m['l'])); t = ''
                for m in c: t = self.joiner.join(t, m['text'].replace(' ¦ ', ' ').strip())
                row.append(t)
            rows.append(row)
        W_ = xs[-1] - xs[0]
        return dict(type='table', rows=rows, head=bool(g.get('head')), colw=[round((b - a) / W_, 3) for a, b in zip(xs, xs[1:])])

    def answer_row(self, r):
        return dict(pre=r['pre'], text=r['text'], post=r['post'], lines=len(r['ys']))

    # ---------------------------------------------------------- the exam grammar
    def read(self, stream):
        """the exam grammar over the reading-order stream -> items"""
        items = []; J = self.joiner
        S = dict(q=None, st=None, run=[], chl=0)        # open question, its state (stem | body | choices), free run

        def at(a): return [a.get('page'), a.get('col', 0), round(a['y'] if a.get('k') == 'line' or a.get('t') == 'answer' else a['box'][1])]

        def flush_run():
            if S['run']:
                mode, ps = self.paras(S['run'])
                ps = [p for p in ps if p.get('text') or p.get('kind') not in ('p', 'line', 'item')]
                if ps:
                    q = S['q']
                    tgt = q['parts'] if (q is not None and S['st'] in ('stem', 'body')) else items
                    tgt.append(dict(type='text', mode=mode, paras=ps, at=at(S['run'][0])))
                S['run'] = []

        def close():
            flush_run(); q = S['q']
            if q is not None:
                if not q['choices']: q['choice_layout'] = 'none'
                if q['choice_layout'] == 'table' and 'choice_head' not in q and q['parts'] and q['parts'][-1].get('type') == 'text':
                    ps = q['parts'][-1]['paras']             # the (A) (B) heads of a choice table, read as a tab line
                    if ps and ps[-1].get('kind') == 'tab':
                        q['choice_head'] = ps.pop()['cells']
                        if not ps: q['parts'].pop()
                items.append(q)
            S['q'] = None; S['st'] = None

        def new_q(a, num, stem):
            close()
            stem, pts, ptxt = _points(stem)
            if not _plain(stem).strip(): stem = ''
            S['q'] = dict(type='question', num=num, stem=stem.strip(), points=pts, points_text=ptxt, parts=[], choices=[],
                          choice_layout='auto', at=at(a))
            S['st'] = 'body' if (ptxt or (a['kind'] == 'n' and len(_plain(stem)) >= 8)) else 'stem'

        def box_item(c):
            mo, ps = self.paras(c['m'], c['box'])
            if c['t'] == 'bogi': return dict(type='bogi', title=self.bogi_title(c), mode=mo, paras=ps, at=at(c))
            return dict(type='passage', boxed=True, mode=mo, paras=ps, at=at(c))

        prev = None
        for a in stream:
            q = S['q']; st = S['st']
            if a.get('k') == 'line':
                t = a['text']; tt = _strip_wrap(t); lead = _lead(tt); pl = _plain(lead).strip()
                cells = _choice_cells(t)
                ms, ms2 = _STEM.match(lead), _STEM2.match(lead)
                if _INSTR.search(pl) and not _is_choice(t) and not ms and (_INSTR.match(pl) or len(pl) < 70):
                    close(); items.append(dict(type='instruction', text=tt, at=at(a))); prev = a; continue
                if (ms or ms2) and not a.get('label'):
                    if ms: num, body = ms.group(1), lead[ms.end():]
                    else: num, body = (ms2.group(1) or ms2.group(3)) + ' ' + (ms2.group(2) or ms2.group(4)), lead[ms2.end():]
                    new_q(a, num, _orphan(body)); prev = a; continue
                ctab = self.choice_table_line(t)
                nxt = CIRC[len(q['choices'])] if q is not None and q['choices'] and len(q['choices']) < 10 else '①'
                ok = lambda c: _lead(c)[:1] in (nxt, CIRC[min(9, CIRC.index(nxt) + 1)]) or (q is not None and q['choices'] and _lead(c)[:1] in CIRC[:5])
                if cells and not ok(cells[0]): cells = None
                if cells or (_is_choice(t) and ok(t)) or (q is not None and ctab):
                    flush_run()
                    if q is None:
                        S['q'] = q = dict(type='question', num='', stem='', points=None, points_text='', parts=[], choices=[],
                                          choice_layout='auto', at=at(a))
                    S['st'] = 'choices'; S['chl'] = a['l']
                    if cells:
                        for c in cells: self.add_choice(q, self.choice(c))
                        if q['choice_layout'] == 'auto': q['choice_layout'] = {2: '2col', 3: '3col'}.get(len(cells), 'inline')
                    elif ctab:
                        cs = [c.strip() for c in t.split(' ¦ ')]
                        q['choices'].append(dict(n=_plain(cs[0]).strip(), cells=cs[1:])); q['choice_layout'] = 'table'
                    else:
                        self.add_choice(q, self.choice(t))
                    prev = a; continue
                if q is not None and st == 'stem':
                    stem, pts, ptxt = _points(t)
                    q['stem'] = J.join(q['stem'], stem.strip())
                    if ptxt: q['points'], q['points_text'] = pts, ptxt
                    if ptxt or (a['kind'] == 'n' and len(_plain(q['stem'])) >= 8): S['st'] = 'body'
                    prev = a; continue
                if q is not None and st == 'choices' and q['choices'] and 'cells' not in q['choices'][-1] and not a.get('label') \
                        and not _ITEM.match(lead) and prev is not None and prev.get('k') == 'line' and a['col'] == prev['col'] \
                        and (prev['kind'] == 'j' or a['l'] > S['chl'] + 12) and a['y'] - prev['y'] < 80:
                    q['choices'][-1]['text'] = J.join(q['choices'][-1]['text'], t.strip()); prev = a; continue
                if q is not None and st == 'choices':
                    if a.get('label') or lead.startswith('*'):       # a note under the choices
                        q['parts'].append(dict(type='text', paras=self.paras([a])[1], at=at(a), after=True)); prev = a; continue
                    close()
                S['run'].append(a); prev = a; continue
            # boxes, pictures, tables, answer lines
            flush_run(); t = a.get('t')
            if t in ('rect', 'bogi'):
                it = box_item(a)
                c0 = a.get('cont_of')
                if t == 'rect' and c0 is not None and c0.get('_item') is not None:
                    p0 = c0['_item']['paras']
                    if p0 and it['paras'] and p0[-1].get('open') and p0[-1].get('kind') in ('p', 'speaker', 'item') \
                            and it['paras'][0].get('kind') == 'p' and not it['paras'][0].get('indent'):
                        p0[-1]['text'] = J.join(p0[-1]['text'], it['paras'].pop(0)['text'])
                    p0 += it['paras']; a['_item'] = c0['_item']; prev = a; continue
                a['_item'] = it
                if q is not None and (st in ('stem', 'body') or t == 'bogi'): q['parts'].append(it)
                else: close(); items.append(it)
            elif t == 'img':
                f = dict(type='figure', align='center', **self.figure(a)); f['at'] = at(a)
                if q is not None and st in ('stem', 'body'): q['parts'].append(f)
                else: close(); items.append(f)
            elif t == 'grid':
                tb = self.table(a); tb['at'] = at(a)
                if q is not None: q['parts'].append(dict(tb, after=st == 'choices'))
                else: items.append(tb)
            elif t == 'answer':
                r = self.answer_row(a); tgt = q['parts'] if q is not None else items
                if tgt and tgt[-1].get('type') == 'answer': tgt[-1]['rows'].append(r)
                else: tgt.append(dict(type='answer', rows=[r], at=at(a)))
            prev = a
        close()

        def clean(ps):
            for p in ps:
                p.pop('open', None)
                if p.get('paras'): clean(p['paras'])
        for it in items:
            for x in [it] + it.get('parts', []):
                if x.get('paras'): clean(x['paras'])
        return items

    @staticmethod
    def add_choice(q, c):
        """an empty choice whose number is already there (a stray mark read as ①) is left out"""
        if not _plain(c['text']).strip() and any(x['n'] == c['n'] for x in q['choices']): return
        q['choices'].append(c)

    def choice(self, t):
        t = t.strip(); lead = _lead(t)
        pre = t[:len(t) - len(lead)]
        return dict(n=lead[0], text=_orphan(pre + lead[1:].lstrip()).strip())

    @staticmethod
    def choice_table_line(t):
        if ' ¦ ' not in t: return False
        cs = [c.strip() for c in t.split(' ¦ ')]
        return _is_choice(cs[0]) and len(_plain(cs[0]).strip()) <= 2 and len(cs) >= 2


def build_doc(E=None):
    return Reader(E).run()


def summary(doc):
    from collections import Counter as C
    c = C(i['type'] for i in doc['items'])
    qs = [i for i in doc['items'] if i['type'] == 'question']
    return (f"doc: {len(doc['items'])} items ({', '.join(f'{k} {v}' for k, v in c.items())}); questions "
            f"{', '.join(q['num'] or '?' for q in qs)}" + (f"; {len(doc['warnings'])} warnings" if doc['warnings'] else ''))


if __name__ == '__main__':
    d = build_doc()
    json.dump(d, open(os.environ['EXAM'] + '/doc.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(summary(d))
    for w in d['warnings']: print('WARN', w)
