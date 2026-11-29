"""Consistency rules: what a printed exam always keeps the same, enforced on the draft.

    ek tidy <exam> [--dry] [--only T05,L03,..] [--list]

A typeset exam is regular: the five choices of a question share one marker style and spacing, every
"[3점]" looks the same, repeated headers/footers are identical on every page, boxes in a column share
their edges, the cells of a header table (학년 · 반 · 번호 · 성명) are equal, references ㉠㉡㉢ run in
order …  OCR and hand-placed coordinates are not.  Each rule below fixes one such irregularity, or reports
it when a fix would be a guess.  Text rules (T..) work on c/p{n}.txt, layout rules (L..) on block headers,
line flags and p{n}.py.  Everything is plain text processing (milliseconds), written back with .bak copies,
and logged to tidy_report.json (shown in the UI).
"""
import os, re, sys, json, glob, shutil
from collections import Counter, defaultdict

CIRC = '①②③④⑤⑥⑦⑧⑨⑩'
REFH = '㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩'
REFL = 'ⓐⓑⓒⓓⓔⓕⓖⓗⓘⓙ'
HANG = r'[가-힣]'
RULES = []


def rule(rid, title):
    def deco(fn):
        RULES.append((rid, title, fn)); return fn
    return deco


# ------------------------------------------------------------------ document model
class Line:
    __slots__ = ('pg', 'blk', 'i', 'flags', 'text', 'kind', 'orig', 'draft', 'pos')

    def __init__(self, pg, blk, i, raw):
        self.pg, self.blk, self.i, self.orig, self.draft, self.pos = pg, blk, i, raw, False, (0, 0)
        if raw.startswith('#'): self.kind, self.flags, self.text = 'hdr', '', raw
        elif raw.startswith('%') or raw.startswith('@') or not raw.strip(): self.kind, self.flags, self.text = 'other', '', raw
        else:
            m = re.match(r'^(\{[^}]*\})?(.*)$', raw, re.S)
            self.kind, self.flags, self.text = 'body', m.group(1) or '', m.group(2)

    @property
    def raw(self): return self.flags + self.text if self.kind == 'body' else self.text


class Doc:
    def __init__(self, exam):
        self.exam = exam; self.pages = {}; self.py = {}
        for p in glob.glob(exam + '/c/p*.txt'):
            m = re.fullmatch(r'p(\d+)\.txt', os.path.basename(p))
            if not m: continue
            n = int(m.group(1)); blk = None; L = []; draft = False; pos = (0, 0)
            for i, raw in enumerate(open(p, encoding='utf-8').read().split('\n')):
                ln = Line(n, blk, i, raw)
                if ln.kind == 'hdr':
                    blk = raw[1:].split()[0] if len(raw) > 1 and raw[1:].split() else None; ln.blk = blk
                    draft = bool(re.search(r'\bocr=1\b', raw))
                    try:
                        v = [float(x) for x in raw[1:].split()[1:5]]; pos = (v[0], v[2])
                    except Exception: pass
                ln.draft = draft; ln.pos = pos
                L.append(ln)
            self.pages[n] = L
        for p in glob.glob(exam + '/p*.py'):
            m = re.fullmatch(r'p(\d+)\.py', os.path.basename(p))
            if m: self.py[int(m.group(1))] = open(p, encoding='utf-8').read()
        self.py0 = dict(self.py)
        try: self.cfg = json.load(open(exam + '/config.json', encoding='utf-8'))
        except Exception: self.cfg = {}
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            os.environ.setdefault('EXAM', exam)
            import geom as G
            self.cols = {n: G.page_cols().get(n, G.col_bounds()) for n in self.pages}
        except Exception: self.cols = {n: [0, 99999] for n in self.pages}

    def body(self, draft=False):
        """body lines in reading order (page, column, block top, line); draft=True: only lines of unreviewed
        OCR blocks (ocr=1) — rules that guess are kept there"""
        for n in sorted(self.pages):
            L = [ln for ln in self.pages[n] if ln.kind == 'body' and (ln.draft or not draft)]
            L.sort(key=lambda ln: (self.col(n, ln.pos[0]), ln.pos[1], ln.i))
            yield from L

    def headers(self):
        for n in sorted(self.pages):
            for ln in self.pages[n]:
                if ln.kind == 'hdr': yield ln

    def col(self, n, x):
        b = self.cols.get(n) or [0, 99999]
        for k in range(len(b) - 1):
            if b[k] - 30 <= x < b[k + 1] - 30: return k
        return len(b) - 2

    def save(self):
        changed = []
        for n, L in self.pages.items():
            p = f'{self.exam}/c/p{n}.txt'
            new = '\n'.join(ln.raw for ln in L)
            old = open(p, encoding='utf-8').read()
            if new != old:
                shutil.copy(p, p + '.bak'); open(p, 'w', encoding='utf-8').write(new); changed.append(os.path.relpath(p, self.exam))
        for n, t in self.py.items():
            if t != self.py0[n]:
                p = f'{self.exam}/p{n}.py'; shutil.copy(p, p + '.bak'); open(p, 'w', encoding='utf-8').write(t)
                changed.append(os.path.relpath(p, self.exam))
        return changed


class Report:
    def __init__(self): self.items = []; self.cur = None

    def fix(self, ln_or_pg, before, after, note=''):
        pg = ln_or_pg.pg if isinstance(ln_or_pg, Line) else ln_or_pg
        line = ln_or_pg.i + 1 if isinstance(ln_or_pg, Line) else None
        self.items.append(dict(rule=self.cur[0], title=self.cur[1], kind='fix', page=pg, line=line, before=before, after=after, note=note))

    def warn(self, pg, msg, line=None):
        self.items.append(dict(rule=self.cur[0], title=self.cur[1], kind='warn', page=pg, line=line, before='', after='', note=msg))


# protected spans inside a text line: $math$, ^^Times^^, «markers», __underline__ markers themselves stay
PROT = re.compile(r'(\$[^$]*\$|\^\^.*?\^\^|«[^»]*»)')


def sub_text(text, fn):
    """apply fn to the unprotected parts of a line"""
    parts = PROT.split(text)
    return ''.join(p if (k % 2) else fn(p) for k, p in enumerate(parts))


def set_text(rep, ln, new, note=''):
    if new != ln.text:
        rep.fix(ln, ln.text, new, note); ln.text = new


def hangul_ratio(t):
    t = re.sub(r'\s', '', t)
    return sum('가' <= c <= '힣' for c in t) / max(1, len(t))


def is_eng(t):
    t = re.sub(r'[^A-Za-z가-힣]', '', t)
    return bool(t) and sum(c.isascii() for c in t) / len(t) > 0.6


STEM = re.compile(r'^(\d{1,2})\.\s*')
POINTS = re.compile(r'(»?)\s*[\[(]\s*(\d{1,2}(?:\.\d)?)\s*점\s*[\])]\s*$')


def items(doc):
    """questions in reading order: [{'stem': Line|None, 'choices': [[Line, ...] per choice], 'cells': [(Line, k)]}]"""
    qs = []; cur = None
    for ln in doc.body():
        t = ln.text.strip()
        if STEM.match(t):
            cur = dict(stem=ln, choices=[], cells=[]); qs.append(cur); continue
        cells = [c.strip() for c in t.split('¦')] if '¦' in t else [t]
        if cells[0][:1] in CIRC:
            if cur is None: cur = dict(stem=None, choices=[], cells=[]); qs.append(cur)
            for k, c in enumerate(cells):
                if c[:1] in CIRC: cur['choices'].append([ln]); cur['cells'].append((ln, k))
        elif cur and cur['choices'] and not t.startswith('#'):
            if len(t) > 0 and cur['choices'][-1][-1].blk == ln.blk and '¦' not in t:
                cur['choices'][-1].append(ln)                       # continuation of the last choice
    return qs


# ================================================================== text rules
@rule('T00', '선지 칸 나누기')
def r_choice_cells(doc, rep):
    """{tab=a/b} line from ek layout (choices side by side) read as one string: ' ¦ ' before the choice
    numbers that start the later cells, so each choice is placed at its own column"""
    for ln in doc.body():
        m = re.search(r'\btab=([\d./]+)', ln.flags)
        if not m or '¦' in ln.text: continue
        k = len(m.group(1).split('/'))
        pos = [i.start() for i in re.finditer(r'[①-⑩]', ln.text) if i.start() > 0]
        if len(pos) < k: continue
        t = ln.text
        for p_ in sorted(pos[:k], reverse=True): t = t[:p_].rstrip() + ' ¦ ' + t[p_:].lstrip()
        set_text(rep, ln, t, '선지 칸')


@rule('T00b', '배점 표기')
def r_points_tail(doc, rep):
    """a question line read with its points inline and the bracket cut ('… 것은? [3점') -> the right-aligned
    points label '…것은?»[3점]' the builder knows"""
    for ln in doc.body():
        if '»' in ln.text: continue
        m = re.search(r'\s*\[\s*(\d+(?:\.\d)?)\s*점\s*\]?\s*$', ln.text)
        if not m or not re.search(r'[?？.)]\s*$', ln.text[:m.start()]): continue
        set_text(rep, ln, ln.text[:m.start()].rstrip() + f'»[{m.group(1)}점]', '배점 표기')


@rule('T01', '공백 정리')
def r_spaces(doc, rep):
    for ln in doc.body(draft=True):
        def f(s):
            s = re.sub(r'(?<=\S)[ \t]{2,}(?=[^\s)])', ' ', s)          # runs of spaces between words (not blanks)
            return s
        new = sub_text(ln.text, f).rstrip()
        if not re.search(r'\(\s{2,}\)', ln.text): set_text(rep, ln, new)
        else: set_text(rep, ln, ln.text.rstrip())


@rule('T02', '문장부호 앞 공백')
def r_punct_space(doc, rep):
    for ln in doc.body(draft=True):
        if is_eng(ln.text) and not hangul_ratio(ln.text): pass
        new = sub_text(ln.text, lambda s: re.sub(r'(?<=[가-힣A-Za-z0-9)\]’”\'"])\s+([.,?!](?=\s|$|[»”’"\'),]))', r'\1', s))
        set_text(rep, ln, new)


@rule('T03', '문장 사이 띄어쓰기')
def r_sentence_space(doc, rep):
    for ln in doc.body(draft=True):
        new = sub_text(ln.text, lambda s: re.sub(r'([가-힣][.?!])(?=[가-힣“‘])', r'\1 ', s))
        set_text(rep, ln, new)


@rule('T04', '쉼표 뒤 띄어쓰기')
def r_comma_space(doc, rep):
    for ln in doc.body(draft=True):
        def f(s):
            out = []; depth = 0
            for i, c in enumerate(s):
                depth += (c in '([') - (c in ')]')
                out.append(c)
                if c == ',' and depth <= 0 and 0 < i < len(s) - 1 and '가' <= s[i - 1] <= '힣' and '가' <= s[i + 1] <= '힣': out.append(' ')
            return ''.join(out)
        new = sub_text(ln.text, f)
        set_text(rep, ln, new)


@rule('T05', '선지 번호 뒤 간격 통일')
def r_choice_gap(doc, rep):
    cnt = Counter()
    for ln in doc.body():
        for c in ln.text.split('¦'):
            m = re.match(r'^\s*([①-⑩])(\s*)\S', c)
            if m: cnt[bool(m.group(2))] += 1
    if sum(cnt.values()) < 4 or cnt[True] == cnt[False]: return
    sp = cnt[True] > cnt[False]
    for ln in doc.body():
        cells = ln.text.split('¦')
        out = [re.sub(r'^(\s*[①-⑩])\s*(?=\S)', (r'\1 ' if sp else r'\1'), c) for c in cells]
        set_text(rep, ln, '¦'.join(out))


@rule('T06', '선지 번호 순서')
def r_choice_seq(doc, rep):
    for q in items(doc):
        cells = q['cells']
        if len(cells) < 3: continue
        marks = []
        for ln, k in cells:
            c = ln.text.split('¦')[k].strip(); marks.append(CIRC.index(c[0]) if c[:1] in CIRC else -1)
        for i in range(len(marks)):                     # a mark between two neighbours that skip exactly one number
            lo = marks[i - 1] if i > 0 else (-1 if marks[1] == 1 else None)
            hi = marks[i + 1] if i + 1 < len(marks) else None
            want = lo + 1 if lo is not None else (hi - 1 if hi is not None else None)
            ok_lo = lo is None or marks[i] == lo + 1; ok_hi = hi is None or hi == marks[i] + 1
            if ok_lo and ok_hi: continue
            if lo is not None and hi is not None and hi == lo + 2 and 0 <= want < 10 and want != marks[i]:
                ln, k = cells[i]; cs = ln.text.split('¦')
                cs[k] = re.sub(r'^(\s*)[①-⑩]', lambda m: m.group(1) + CIRC[want], cs[k], count=1)
                set_text(rep, ln, '¦'.join(cs), f'{CIRC[marks[i]] if marks[i] >= 0 else "?"} → {CIRC[want]}'); marks[i] = want
        bad = [i for i in range(1, len(marks)) if marks[i] != marks[i - 1] + 1]
        if bad and marks[0] == 0:
            rep.warn(cells[0][0].pg, f"선지 번호가 순서대로가 아님: {''.join(CIRC[m] if m >= 0 else '?' for m in marks)}", cells[0][0].i + 1)


@rule('T07', '문항 번호 순서')
def r_question_seq(doc, rep):
    st = [(q['stem'], int(STEM.match(q['stem'].text.strip()).group(1))) for q in items(doc)
          if q['stem'] and (q['cells'] or POINTS.search(q['stem'].text))]      # questions, not numbered notices
    for k in range(1, len(st) - 1):
        (a, pa), (b, pb), (c, pc) = st[k - 1], st[k], st[k + 1]
        if pb != pa + 1 and pc == pa + 2:
            set_text(rep, b, re.sub(r'^(\s*)\d{1,2}(?=\.)', lambda m: m.group(1) + str(pa + 1), b.text, count=1), f'{pb} → {pa + 1}')
    nums = [p for _, p in st]
    for x, c in Counter(nums).items():
        if c > 1: rep.warn(next(ln.pg for ln, p in st if p == x), f'{x}번 문항이 {c}번 나옴')


@rule('T08', '배점 표기 통일')
def r_points(doc, rep):
    arrow = Counter(); br = Counter()
    for ln in doc.body():
        m = POINTS.search(ln.text)
        if m: arrow[bool(m.group(1))] += 1; br['[' if '[' in m.group(0) else '('] += 1
    if not br: return
    use_arrow = arrow[True] >= arrow[False]; o, c = ('[', ']') if br['['] >= br['('] else ('(', ')')
    for ln in doc.body():
        m = POINTS.search(ln.text)
        if not m: continue
        lead = ln.text[:m.start()].rstrip()
        new = lead + ('»' if use_arrow else ' ') + f'{o}{m.group(2)}점{c}'
        set_text(rep, ln, new)


@rule('T09', '배점 범위')
def r_points_range(doc, rep):
    for ln in doc.body():
        m = POINTS.search(ln.text)
        if m and not (0.5 <= float(m.group(2)) <= 15): rep.warn(ln.pg, f'배점이 이상함: {m.group(0).strip()}', ln.i + 1)


def _majority_swap(doc, rep, pairs, pick):
    """pairs: [(variant_regex, canonical_a, canonical_b)], pick: count dict -> which canonical wins"""


@rule('T10', '따옴표 통일')
def r_quotes(doc, rep):
    for lang in ('ko', 'en'):
        L = [ln for ln in doc.body() if (lang == 'en') == is_eng(ln.text)]
        txt = ''.join(ln.text for ln in L)
        curly2 = txt.count('“') + txt.count('”'); straight2 = txt.count('"')
        curly1 = txt.count('‘') + txt.count('’'); straight1 = len(re.findall(r"(?<![A-Za-z])'|'(?![A-Za-z])", txt))
        for ln in L:
            def f(s):
                if curly2 > 2 * straight2 and straight2:
                    k = [0]
                    def q(m):
                        k[0] += 1; return '“' if k[0] % 2 else '”'
                    s = re.sub(r'"', q, s)
                elif straight2 > 2 * curly2 and curly2: s = re.sub(r'[“”]', '"', s)
                if lang == 'ko' and curly1 > 2 * straight1 and straight1 and s.count("'") % 2 == 0:
                    k = [0]
                    def q1(m):
                        k[0] += 1; return '‘' if k[0] % 2 else '’'
                    s = re.sub(r"'", q1, s)
                elif lang == 'ko' and straight1 > 2 * curly1 and curly1: s = re.sub(r'[‘’]', "'", s)
                return s
            set_text(rep, ln, sub_text(ln.text, f))


@rule('T11', '말줄임표 통일')
def r_ellipsis(doc, rep):
    txt = ''.join(ln.text for ln in doc.body())
    a = txt.count('…'); b = len(re.findall(r'\.{3,}', txt))
    if not a or not b: return
    to = '…' if a > b else None
    six = Counter(len(m) for m in re.findall(r'\.{3,}', txt)).most_common(1)[0][0]
    for ln in doc.body(draft=True):
        set_text(rep, ln, sub_text(ln.text, (lambda s: re.sub(r'\.{3,}', '…' * max(1, six // 3), s)) if to else (lambda s: re.sub(r'…+', lambda m: '.' * (six * len(m.group(0)) // max(1, six // 3) if six >= 3 else 3), s))))


@rule('T12', '<보기> 표기 통일')
def r_bogi(doc, rep):
    pat = re.compile(r'[<〈《]\s*보\s*기\s*[>〉》]')
    forms = Counter(m.group(0) for ln in doc.body() for m in pat.finditer(ln.text))
    if len(forms) < 2: return
    best = forms.most_common(1)[0][0]
    for ln in doc.body(): set_text(rep, ln, pat.sub(best, ln.text))


@rule('T13', '빈칸 괄호 폭 통일')
def r_blank_parens(doc, rep):
    pat = re.compile(r'\((\s{3,})\)')
    cnt = Counter(len(m.group(1)) for ln in doc.body() for m in pat.finditer(ln.text))
    if len(cnt) < 2: return
    best = cnt.most_common(1)[0][0]
    for ln in doc.body():
        set_text(rep, ln, pat.sub(lambda m: '(' + ' ' * best + ')' if abs(len(m.group(1)) - best) <= max(2, best // 3) else m.group(0), ln.text))


@rule('T14', '괄호 짝 검사')
def r_brackets(doc, rep):
    """per block (a quote or a bracket may run over several lines)"""
    pairs = ['()', '[]', '「」', '『』', '〈〉', '《》', '“”']
    blocks = defaultdict(list)
    for ln in doc.body(): blocks[(ln.pg, ln.blk)].append(ln)
    for (pg, blk), L in blocks.items():
        t = PROT.sub('', ' '.join(ln.text for ln in L))
        for a, b in pairs:
            if t.count(a) != t.count(b): rep.warn(pg, f'{blk} 블록: {a}{b} 짝이 맞지 않음 ({t.count(a)}:{t.count(b)})', L[0].i + 1)


@rule('T15', '밑줄·굵게 표시 짝')
def r_markers(doc, rep):
    blocks = defaultdict(list)
    for ln in doc.body(): blocks[(ln.pg, ln.blk)].append(ln)
    for (pg, blk), L in blocks.items():
        t = PROT.sub('', ' '.join(ln.text for ln in L))
        if t.count('__') % 2: rep.warn(pg, f'{blk} 블록: 밑줄 표시(__) 짝이 맞지 않음', L[0].i + 1)
        if t.count('**') % 2: rep.warn(pg, f'{blk} 블록: 굵게 표시(**) 짝이 맞지 않음', L[0].i + 1)


def _seq_fix(doc, rep, alphabet, label):
    """reference marks within one page: first occurrences must follow the alphabet; one stray mark between
    two correct ones is the missing letter"""
    for n in sorted(doc.pages):
        firsts = []; seen = set()
        for ln in doc.pages[n]:
            if ln.kind != 'body': continue
            for m in re.finditer('[' + alphabet + ']', ln.text):
                c = m.group(0)
                if c not in seen: seen.add(c); firsts.append((ln, m.start(), alphabet.index(c)))
        idx = [f[2] for f in firsts]
        for k in range(1, len(idx) - 1):
            if idx[k - 1] + 2 == idx[k + 1] and idx[k] != idx[k - 1] + 1 and alphabet[idx[k - 1] + 1] not in ''.join(l.text for l in doc.pages[n] if l.kind == 'body'):
                ln, pos, _ = firsts[k]; want = alphabet[idx[k - 1] + 1]
                set_text(rep, ln, ln.text[:pos] + want + ln.text[pos + 1:], f'{label}: {alphabet[idx[k]]} → {want}')


@rule('T16', '참조 기호 ㉠㉡㉢ 순서')
def r_refs_h(doc, rep): _seq_fix(doc, rep, REFH, '㉠~')


@rule('T17', '참조 기호 ⓐⓑⓒ 순서')
def r_refs_l(doc, rep): _seq_fix(doc, rep, REFL, 'ⓐ~')


@rule('T18', '(A)(B)(C) · (가)(나)(다) 순서 검사')
def r_labels(doc, rep):
    for alpha, pat in (('ABCDEFG', r'\(([A-G])\)'), ('가나다라마바사', r'\(([가나다라마바사])\)')):
        for n in sorted(doc.pages):
            seq = []
            for ln in doc.pages[n]:
                if ln.kind == 'body':
                    for m in re.finditer(pat, ln.text):
                        if m.group(1) not in seq: seq.append(m.group(1))
            idx = [alpha.index(c) for c in seq]
            if len(idx) >= 3 and idx != sorted(idx): rep.warn(n, '표지 순서가 어긋남: ' + ' '.join(f'({c})' for c in seq))


@rule('T19', '반복되는 머리글·바닥글 통일')
def r_repeats(doc, rep):
    import difflib
    lines = [ln for ln in doc.body() if 6 <= len(ln.text.strip()) <= 120]
    groups = []
    for ln in lines:
        t = ln.text.strip()
        for g in groups:
            if abs(len(g[0]) - len(t)) > max(3, len(t) // 8) or g[0][:2] != t[:2] and g[0][-2:] != t[-2:]: continue
            sm = difflib.SequenceMatcher(None, g[0], t, autojunk=False)
            if sm.real_quick_ratio() >= 0.88 and sm.quick_ratio() >= 0.88 and sm.ratio() >= 0.88:
                g[1].append(ln); break
        else: groups.append((t, [ln]))
    for t0, L in groups:
        pages = {ln.pg for ln in L}
        if len(pages) < 3: continue                            # must repeat on several pages
        best = Counter(ln.text.strip() for ln in L).most_common(1)[0]
        if best[1] < 2: continue
        for ln in L:
            if ln.text.strip() != best[0]:
                lead = ln.text[:len(ln.text) - len(ln.text.lstrip())]
                set_text(rep, ln, lead + best[0], f'{len(pages)}쪽에 반복')


# common stems / instructions of Korean school exams (the print is always one of these, so a near miss is OCR)
PHRASES = [
    '다음 글을 읽고 물음에 답하시오.', '다음 물음에 답하시오.', '다음을 읽고 물음에 답하시오.',
    '윗글에 대한 설명으로 가장 적절한 것은?', '윗글에 대한 설명으로 적절하지 않은 것은?',
    '윗글의 내용과 일치하는 것은?', '윗글의 내용과 일치하지 않는 것은?',
    '윗글에 대한 이해로 가장 적절한 것은?', '윗글에 대한 이해로 적절하지 않은 것은?',
    '윗글을 이해한 내용으로 가장 적절한 것은?', '윗글을 이해한 내용으로 적절하지 않은 것은?',
    '윗글의 서술상 특징으로 가장 적절한 것은?', '윗글의 표현상 특징으로 가장 적절한 것은?',
    '<보기>를 참고하여 윗글을 감상한 내용으로 적절하지 않은 것은?', '<보기>를 바탕으로 윗글을 감상한 내용으로 적절하지 않은 것은?',
    '<보기>를 참고하여 윗글을 이해한 내용으로 적절하지 않은 것은?',
    '문맥상 의미가 가장 가까운 것은?', '문맥상 ⓐ~ⓔ와 바꾸어 쓰기에 가장 적절한 것은?',
    '㉠~㉤에 대한 설명으로 적절하지 않은 것은?', '㉠~㉤에 대한 설명으로 가장 적절한 것은?',
    'ⓐ~ⓔ에 대한 설명으로 적절하지 않은 것은?', '다음 중 맞춤법이 바른 것은?',
    '다음 글의 밑줄 친 부분 중, 어법상 틀린 것은?', '다음 글의 밑줄 친 부분 중, 문맥상 낱말의 쓰임이 적절하지 않은 것은?',
    '다음 빈칸에 들어갈 말로 가장 적절한 것은?', '다음 글의 주제로 가장 적절한 것은?', '다음 글의 요지로 가장 적절한 것은?',
    '다음 글의 제목으로 가장 적절한 것은?', '다음 글의 목적으로 가장 적절한 것은?', '다음 글의 내용과 일치하지 않는 것은?',
    '글의 흐름으로 보아, 주어진 문장이 들어가기에 가장 적절한 곳은?', '주어진 글 다음에 이어질 글의 순서로 가장 적절한 것은?',
    '다음 글에서 전체 흐름과 관계 없는 문장은?', '다음 대화를 읽고 물음에 답하시오.', '다음 중 옳은 것은?', '다음 중 옳지 않은 것은?',
    '이에 대한 설명으로 옳은 것만을 <보기>에서 있는 대로 고른 것은?', '옳은 것만을 <보기>에서 있는 대로 고른 것은?',
    '(가), (나)에 대한 설명으로 가장 적절한 것은?', '(가)와 (나)를 비교한 내용으로 가장 적절한 것은?',
    '다음 그림에 대한 설명으로 옳은 것은?', '다음 표에 대한 설명으로 옳은 것은?', '다음 그래프에 대한 설명으로 옳은 것은?',
    '※ 시험시 유의사항 안내 ※', '휴대폰 및 전자기기를 사용하거나 소지하면 부정행위로 간주되어 0점 처리됩니다.',
    '선택형 문항의 정답은 컴퓨터용 사인펜으로 최종 마킹해야 합니다.', '먼저 답안지에 인적사항(학년, 반, 번호, 성명)과 과목',
    '명을 정확히 기록하고 표기한 후 답안을 작성합니다.', '문항별 배점이 다를 수 있으니, 각 문항의 배점을 참고하기 바랍니다.',
    '서술형 문항은 채점기준에 따라 단계별 부분점수를 부여하므로 최선을 다해 작성하기 바랍니다.',
]
GUARD = set('않안못없지틀옳맞아니')


def _approx_find(pat, text, k):
    """best window of text matching pat with <= k edits (Sellers): -> (dist, start, end) or None"""
    m, n = len(pat), len(text)
    if n == 0: return None
    prev = list(range(m + 1)); starts = [[0] * (m + 1) for _ in range(1)]
    # D[j] for columns; track start positions
    D = [[0] * (n + 1) for _ in range(m + 1)]
    S = [[0] * (n + 1) for _ in range(m + 1)]
    for j in range(n + 1): S[0][j] = j
    for i in range(1, m + 1):
        D[i][0] = i; S[i][0] = 0
        pi = pat[i - 1]; Di, Dp, Si, Sp = D[i], D[i - 1], S[i], S[i - 1]
        for j in range(1, n + 1):
            a = Dp[j - 1] + (pi != text[j - 1]); b = Dp[j] + 1; c = Di[j - 1] + 1
            if a <= b and a <= c: Di[j] = a; Si[j] = Sp[j - 1]
            elif b <= c: Di[j] = b; Si[j] = Sp[j]
            else: Di[j] = c; Si[j] = Si[j - 1]
    best = min(range(n + 1), key=lambda j: (D[m][j], -j))
    if D[m][best] > k: return None
    return D[m][best], S[m][best], best


@rule('T20', '시험 상용구 교정')
def r_phrases(doc, rep):
    import difflib
    sets = sorted(((p, set(p.replace(' ', ''))) for p in PHRASES), key=lambda x: -len(x[0]))
    for ln in doc.body(draft=True):
        t = ln.text
        if len(t) < 8 or any(p in t for p, _ in sets): continue          # already exact
        tset = set(t.replace(' ', ''))
        best = None
        for p, ps in sets:
            if len(ps & tset) < 0.85 * len(ps): continue
            k = 1 if len(p) < 16 else 2
            r = _approx_find(p, t, k)
            if not r: continue
            d, a, b = r; win = t[a:b]
            ops = [o for o in difflib.SequenceMatcher(None, win, p, autojunk=False).get_opcodes() if o[0] != 'equal']
            diff = set().union(*[set(win[o[1]:o[2]]) | set(p[o[3]:o[4]]) for o in ops]) if ops else set()
            if diff & GUARD or any(ch.isdigit() for ch in diff) or any(o[3] < 2 for o in ops): continue
            # OCR changes letters, it does not drop or add syllables: only same-length replacements and spaces
            if any((o[0] == 'replace' and (o[2] - o[1]) != (o[4] - o[3])) or
                   (o[0] in ('insert', 'delete') and (win[o[1]:o[2]] + p[o[3]:o[4]]).strip()) for o in ops): continue
            if best is None or d / len(p) < best[0]: best = (d / len(p), a, b, p, win)
        if best:
            _, a, b, p, win = best
            set_text(rep, ln, t[:a] + p + t[b:], f'"{win}" → "{p}"')


@rule('T21', '선지 끝 문장부호 맞춤')
def r_choice_end(doc, rep):
    for q in items(doc):
        ends = [ch[-1] for ch in q['choices'] if ch]
        if len(ends) < 4 or any('¦' in ln.text for ln in ends) or not any(ln.draft for ln in ends): continue
        last = [ln.text.rstrip()[-1:] for ln in ends]
        if Counter(last)['.'] >= len(ends) - 2 and Counter(last)['.'] >= 3:
            for ln in ends:
                t = ln.text.rstrip()
                if ln.draft and re.search(r'[다요군네죠]$', t): set_text(rep, ln, t + '.', '다른 선지처럼 마침표')


@rule('T22', '발문 끝 물음표')
def r_stem_q(doc, rep):
    for q in items(doc):
        ln = q['stem']
        if not ln or not ln.draft: continue
        m = POINTS.search(ln.text)
        body = ln.text[:m.start()] if m else ln.text
        if re.search(r'(것은|곳은|무엇인가|어느 것인가|고른 것은|적절한 것은|않은 것은)\s*$', body):
            set_text(rep, ln, body.rstrip() + '?' + (ln.text[m.start():] if m else ''), '발문은 물음표로 끝남')


@rule('T23', '영어 줄 l/I 혼동')
def r_eng_I(doc, rep):
    for ln in doc.body(draft=True):
        if not is_eng(ln.text): continue
        set_text(rep, ln, sub_text(ln.text, lambda s: re.sub(r'(?<![A-Za-z])l(?=\s|’|\'m|\'ll|\'ve|\'d)(?![A-Za-z])', 'I', s)))


@rule('T24', '숫자 속 O·l 혼동')
def r_digits(doc, rep):
    for ln in doc.body(draft=True):
        set_text(rep, ln, sub_text(ln.text, lambda s: re.sub(r'(?<=\d)[Oo](?=\d)|(?<=\d)[Oo](?=\d)', '0', re.sub(r'(?<=\d)[lI|](?=\d)', '1', s))))


@rule('T25', '선지 개수 검사')
def r_choice_count(doc, rep):
    qs = [q for q in items(doc) if q['cells']]
    if not qs: return
    c45 = Counter(len(q['cells']) for q in qs if len(q['cells']) in (4, 5))
    if not c45: return
    common = c45.most_common(1)[0][0]                       # exams use 5 (or 4) choices
    for q in qs:
        if len(q['cells']) not in (common, 0) and q['stem']:
            rep.warn(q['stem'].pg, f'선지 {len(q["cells"])}개 (보통 {common}개): {q["stem"].text[:30]}', q['stem'].i + 1)


@rule('T26', '정답·배점 개수 검사')
def r_key(doc, rep):
    nq = len([q for q in items(doc) if q['cells'] and q['stem']])
    a = doc.cfg.get('answers') or []; p = doc.cfg.get('points') or []
    if a and nq and len(a) != nq: rep.warn(0, f'선택형 문항 {nq}개, 정답 {len(a)}개')
    if p and a and len(p) != len(a): rep.warn(0, f'정답 {len(a)}개, 배점 {len(p)}개')
    if p:
        tot = sum(p) + (doc.cfg.get('essay_points') or 0)
        if abs(tot - 100) > 0.01: rep.warn(0, f'배점 합계 {tot:g}점')


@rule('T27', '남은 인식 표시')
def r_left(doc, rep):
    for ln in doc.body():
        if '«' in ln.text: rep.warn(ln.pg, f'확인할 줄: {ln.text[:40]}', ln.i + 1)


# ================================================================== layout rules
def _clusters(vals, tol):
    """1-D clusters: sorted values chained while gaps <= tol -> list of lists"""
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol: out[-1].append(v)
        else: out.append([v])
    return out


def _snapmap(vals, tol, minn=2, spread=None):
    """value -> snapped value (cluster median) for clusters with >= minn members and spread <= spread"""
    mp = {}
    for c in _clusters(vals, tol):
        if len(c) >= minn and (spread is None or c[-1] - c[0] <= spread):
            med = sorted(c)[len(c) // 2]
            for v in c: mp[v] = med
    return mp


def _hdr(ln):
    p = ln.text[1:].split()
    try: return p[0], [int(float(v)) for v in p[1:5]], p[5:]
    except Exception: return None


def _set_hdr(rep, ln, name, box, opts, note):
    new = '#' + ' '.join([name] + [str(v) for v in box] + opts)
    if new != ln.text: rep.fix(ln, ln.text, new, note); ln.text = new


def _blk_edge(doc, rep, k, note):
    by = defaultdict(list)
    for ln in doc.headers():
        h = _hdr(ln)
        if h: by[doc.col(ln.pg, h[1][0])].append((ln, h))
    for col, L in by.items():
        mp = _snapmap([h[1][k] for _, h in L], 6, minn=3, spread=10)
        for ln, (name, box, opts) in L:
            v = box[k]
            if v in mp and mp[v] != v:
                box = list(box); box[k] = mp[v]; _set_hdr(rep, ln, name, box, opts, f'{note} {v} → {mp[v]}')


CALL = re.compile(r'\b(rect|bogi|blank|grid|label|rlabel)\(([^()]*(?:\[[^\]]*\][^()]*)?)\)')


def _num_args(args):
    out = []
    for a in args.split(','):
        a = a.strip()
        try: out.append(float(a))
        except ValueError: break
    return out


@rule('L03', '상자 가장자리 맞춤')
def r_boxes(doc, rep):
    """rect / bogi edges in the same column, across all pages, share one x (within 8 px)"""
    xs = defaultdict(list); calls = []
    for n, t in doc.py.items():
        for m in CALL.finditer(t):
            if m.group(1) not in ('rect', 'bogi'): continue
            v = _num_args(m.group(2))
            if len(v) >= 4: calls.append((n, m, v)); xs[doc.col(n, v[0])].extend([v[0], v[2]])
    maps = {c: _snapmap(vs, 8, minn=2, spread=12) for c, vs in xs.items()}
    for n in list(doc.py):
        t = doc.py[n]
        def f(m):
            if m.group(1) not in ('rect', 'bogi'): return m.group(0)
            v = _num_args(m.group(2))
            if len(v) < 4: return m.group(0)
            mp = maps.get(doc.col(n, v[0]), {})
            a = m.group(2).split(',')
            nx0, nx2 = mp.get(v[0], v[0]), mp.get(v[2], v[2])
            if nx0 == v[0] and nx2 == v[2]: return m.group(0)
            a[0] = ' ' * (len(a[0]) - len(a[0].lstrip())) + f'{nx0:g}'; a[2] = ' ' + f'{nx2:g}'
            new = f'{m.group(1)}({",".join(a)})'
            rep.fix(n, m.group(0), new, '같은 단 상자 가장자리'); return new
        doc.py[n] = CALL.sub(f, t)


@rule('L04', '표 칸 균등')
def r_grid(doc, rep):
    """grid(x0, x1, ys, cols=[..]): cells meant to be equal (within 4 %) become exactly equal — e.g. the
    학년 · 반 · 번호 · 성명 header row; equal row heights likewise"""
    pat = re.compile(r'grid\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*\[([^\]]*)\]((?:\s*,\s*cols\s*=\s*\[([^\]]*)\])?)')
    for n in list(doc.py):
        def f(m):
            x0, x1 = float(m.group(1)), float(m.group(2))
            ys = [float(v) for v in m.group(3).split(',') if v.strip()]
            cols = [float(v) for v in (m.group(5) or '').split(',') if v.strip()]
            new_ys = _even(ys); edges = _even([x0] + cols + [x1]); new_cols = edges[1:-1]
            if new_ys == ys and new_cols == cols: return m.group(0)
            out = f"grid({m.group(1)}, {m.group(2)}, [{', '.join(f'{v:g}' for v in new_ys)}]" + (f", cols=[{', '.join(f'{v:g}' for v in new_cols)}]" if m.group(4) else '')
            rep.fix(n, m.group(0), out, '거의 같은 칸을 같게'); return out
        doc.py[n] = pat.sub(f, doc.py[n])


def _even(v):
    """break points whose consecutive gaps are all within 4 % of their mean -> evenly spaced"""
    if len(v) < 3: return v
    g = [b - a for a, b in zip(v, v[1:])]; mg = sum(g) / len(g)
    if mg <= 0 or max(abs(x - mg) for x in g) > 0.04 * mg or max(abs(x - mg) for x in g) < 0.5: return v
    return [round(v[0] + mg * k, 1) for k in range(len(v) - 1)] + [v[-1]]


@rule('L05', '밑줄 빈칸 길이 통일')
def r_blanks(doc, rep):
    """blank(x0, x1, y) in the same exam with lengths within 5 % of each other become one length;
    a centred label on the blank moves with it"""
    lens = []
    for n, t in doc.py.items():
        for m in re.finditer(r'blank\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)', t): lens.append(float(m.group(2)) - float(m.group(1)))
    groups = [c for c in _clusters(lens, 1e9) if c]
    mp = {}
    for c in _clusters(sorted(lens), 0):
        pass
    for c in _cl_rel(lens, 0.015):
        if len(c) >= 2 and c[-1] - c[0] <= 6: med = sorted(c)[len(c) // 2]; mp.update({v: med for v in c})
    for n in list(doc.py):
        t = doc.py[n]
        def f(m):
            x0, x1 = float(m.group(1)), float(m.group(2)); L = x1 - x0
            if L not in mp or abs(mp[L] - L) < 1: return m.group(0)
            nx1 = x0 + mp[L]; new = f'blank({m.group(1)}, {nx1:g}, {m.group(3)}'
            rep.fix(n, m.group(0) + ')', new + ')', f'빈칸 길이 {L:g} → {mp[L]:g}'); return new
        doc.py[n] = re.sub(r'blank\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)', f, t)


def _cl_rel(vals, rel):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][0] <= rel * out[-1][0]: out[-1].append(v)
        else: out.append([v])
    return out


def _flag_snap(doc, rep, key, tol, note):
    vals = defaultdict(list)
    for ln in doc.body():
        m = re.search(r'\b' + key + r'=([\d.]+)', ln.flags)
        if m: vals[doc.col(ln.pg, float(m.group(1)))].append(float(m.group(1)))
    maps = {c: _snapmap(v, tol, minn=2, spread=2 * tol) for c, v in vals.items()}
    for ln in doc.body():
        m = re.search(r'\b' + key + r'=([\d.]+)', ln.flags)
        if not m: continue
        v = float(m.group(1)); nv = maps.get(doc.col(ln.pg, v), {}).get(v, v)
        if nv != v:
            new = ln.flags[:m.start(1)] + f'{nv:g}' + ln.flags[m.end(1):]
            rep.fix(ln, ln.flags + ln.text[:20], new + ln.text[:20], f'{note} {v:g} → {nv:g}'); ln.flags = new


@rule('L06', '탭 위치 통일')
def r_tabs(doc, rep):
    """{tab=a/b/..}: the columns of side-by-side choices line up across questions"""
    vals = defaultdict(list)
    for ln in doc.body():
        m = re.search(r'\btab=([\d./]+)', ln.flags)
        if m:
            for k, v in enumerate(m.group(1).split('/')):
                if v: vals[k].append(float(v))
    maps = {k: _snapmap(v, 5, minn=2, spread=8) for k, v in vals.items()}
    for ln in doc.body():
        m = re.search(r'\btab=([\d./]+)', ln.flags)
        if not m: continue
        parts = m.group(1).split('/')
        new = '/'.join(f'{maps[k].get(float(v), float(v)):g}' if v else v for k, v in enumerate(parts))
        if new != m.group(1):
            nf = ln.flags[:m.start(1)] + new + ln.flags[m.end(1):]
            rep.fix(ln, 'tab=' + m.group(1), 'tab=' + new, '선지 칸 위치'); ln.flags = nf


@rule('L07', '들여쓰기 통일')
def r_indent(doc, rep): _flag_snap(doc, rep, 'x', 5, '들여쓰기')


@rule('L08', '줄 오른쪽 한계 통일')
def r_rlimit(doc, rep): _flag_snap(doc, rep, 'r', 5, '오른쪽 한계')


# ------------------------------------------------------------------ build-time rules (see align.py): listed for the report / UI
@rule('T99', '칸 구분 정리')
def r_cells_tidy(doc, rep):
    """' ¦ ' cell separators kept intact by the other rules: spaced, no empty or mark-only last cell"""
    for ln in doc.body():
        tb = re.search(r'\btab=([\d.]+)', ln.flags)
        if '¦' not in ln.text and not tb: continue
        t = re.sub(r'\s*¦\s*', ' ¦ ', ln.text)
        t = re.sub(r'(?:\s¦\s*[^\w\s«»]{0,2}\s*)+(»?)$', r'\1', t)   # a separator left at the end (stray mark)
        set_text(rep, ln, t)
        if tb and '¦' not in t and ln.draft and 'cell=1' in ln.flags and '/' not in ln.flags:   # one table cell left: to the rule
            keep = [f for f in ln.flags[1:-1].split(',') if f and f != 'n' and not f.startswith('tab=') and f != 'cell=1']
            nf = '{' + ','.join(keep + [f'r={float(tb.group(1)) - 20:g}']) + '}'
            rep.fix(ln, ln.flags, nf, '한 칸만 남은 줄: 칸 끝까지'); ln.flags = nf


BUILD_RULES = [
    ('B01', '같은 단 줄 왼쪽 끝 맞춤'), ('B02', '양쪽 맞춤 줄 오른쪽 끝 맞춤'), ('B03', '한 문항 선지 자간·어간 통일'),
    ('B04', '한 문항 선지 시작 위치 통일'), ('B05', '같은 블록 줄 자간 통일'),
]


def run(exam, dry=False, only=None):
    doc = Doc(exam); rep = Report()
    for rid, title, fn in RULES:
        if only and rid not in only: continue
        rep.cur = (rid, title)
        try: fn(doc, rep)
        except Exception as e: rep.warn(0, f'규칙 실행 오류: {e!r}')
    changed = [] if dry else doc.save()
    res = dict(fixes=[i for i in rep.items if i['kind'] == 'fix'], warnings=[i for i in rep.items if i['kind'] == 'warn'],
               changed=changed, rules=[dict(id=r, title=t) for r, t, _ in RULES] + [dict(id=r, title=t) for r, t in BUILD_RULES])
    if not dry: json.dump(res, open(exam + '/tidy_report.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return res


if __name__ == '__main__':
    a = sys.argv[1:]
    if '--list' in a:
        for r, t, _ in RULES: print(r, t)
        for r, t in BUILD_RULES: print(r, t, '(빌드 때)')
        sys.exit()
    exam = os.environ.get('EXAM') or a[0]
    only = None
    if '--only' in a: only = set(a[a.index('--only') + 1].split(','))
    import time; t0 = time.time()
    res = run(exam, dry='--dry' in a, only=only)
    by = Counter(f"{i['rule']} {i['title']}" for i in res['fixes'])
    for k, v in sorted(by.items()): print(f'  고침 {v:3d}  {k}')
    for w in res['warnings'][:40]: print(f"  확인  {w['rule']} {w['page']}쪽 {w['note']}")
    print(f"정리: 고침 {len(res['fixes'])} · 확인 {len(res['warnings'])} · 파일 {len(res['changed'])}  ({(time.time() - t0) * 1000:.0f} ms)")
