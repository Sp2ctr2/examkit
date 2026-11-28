"""reflow: the re-typeset output styles (수능형 · 학원형 · 학교형 · 깔끔형).

Instead of putting every line back where it was on the scan ("original", build.page_html), the exam's
content (engine/docstruct.py -> doc.json) flows into a designed template:

    doc.json + style -> exam.html   (the same page contract as build.page_html: section.page elements of
                                     the paper size, body[data-ready] when laid out; so engine/pages.js
                                     (Chromium) and web/local.js + web/painter.js (any browser) draw it)

The HTML holds the items once, in a hidden measuring column; engine/reflow.js (in the page) measures them,
chooses the choice layouts (one row of five, 3+2, two columns, one per line), and fills the columns and
pages greedily: a question is never split from its choices unless it is taller than a column, passages
and boxes split between lines (the box continues with open edges), a group instruction stays with what
follows, at least two lines on each side of a split.  Header / footer per style, page numbers filled in.

config.json:  "style": "original" (default: unchanged) | "suneung" | "academy" | "school" | "clean"
              "paper": "A4" | "B4" | ... (default: the profile's), "columns": 1 | 2, "font_size": pt,
              "meta": {"exam_title", "subject", "date", "grade", "school", "term", "period", "type"},
              "brand": {"name", "logo": "<file in the exam folder>", "color": "#1f5eff"}   (학원형)
"""
import os, re, json, html as H

ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG); SD = os.path.join(KIT, 'styles')
PX_MM = 96 / 25.4
# style geometry for A4 (mm, pt); other papers scale with the paper width
GEOM = {
    'suneung': dict(fs=9.4, m=(11, 12.5, 13, 12.5), gap=8.5, hgap=4.2, fgap=4, rule=True),
    'academy': dict(fs=9.3, m=(11, 12, 12, 12), gap=8, hgap=4.5, fgap=4, rule=True),
    'school': dict(fs=9.6, m=(11, 12, 12.5, 12), gap=8, hgap=4, fgap=4, rule=True),
    'clean': dict(fs=9.3, m=(14, 15, 14, 15), gap=10, hgap=6, fgap=5, rule=False),
}
FONTCSS = {'fmj': ['fmj/400.css', 'fmj/700.css', 'fmj/800.css'], 'fgt': ['fgt/400.css', 'fgt/700.css', 'fgt/800.css'],
           'ftinos': ['ftinos/400.css', 'ftinos/700.css', 'ftinos/400-italic.css'], 'hanb': ['hanb/index.css'],
           'fnserif': ['fnserif/400.css', 'fnserif/700.css'], 'fnsans': ['fnsans/400.css', 'fnsans/500.css', 'fnsans/700.css']}
PRETENDARD_CDN = 'https://cdn.jsdelivr.net/npm/pretendard@1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.css'


def styles():
    return json.load(open(os.path.join(SD, 'styles.json'), encoding='utf-8'))


def config(E):
    p = os.path.join(E, 'config.json')
    try: return json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError): return {}


def style_of(cfg):
    """the reflow style named in config.json, or None (original layout)"""
    s = (cfg.get('style') or 'original').strip()
    st = styles()
    if s == 'original' or s not in st or not st[s].get('reflow'): return None
    return s


# ------------------------------------------------------------------ text
_ITEMMK = re.compile(r'^(\d+[.)]|[①-⑩]|[㉠-㉭]|[ⓐ-ⓩ]|[ㄱ-ㅎ]\s*[.)]|\([가-하A-Za-z0-9ㄱ-ㅎ]\)|[가-하]\.|[•·▪◦※\-–])\s*')


def _is_en(t):
    t = re.sub(r'\[\[blank:[^\]]*\]\]|\$[^$]*\$|[*_/#~^]', '', t)
    a = sum(c.isascii() and c.isalpha() for c in t); k = sum('가' <= c <= '힣' for c in t)
    return a > 12 and a > 2.2 * k


class Text:
    def __init__(self, inline):
        self.inline = inline

    def __call__(self, s):
        """c/p{n}.txt markup -> HTML (build.inline: **, __, //, ##, ~~, ^^, $math$) + [[blank:W|label]]"""
        if not s: return ''
        blanks = []

        def keep(m):
            blanks.append((float(m.group(1)), m.group(2) or '')); return f'{len(blanks) - 1}'
        s = re.sub(r'\[\[blank:([\d.]+)\|?([^\]]*)\]\]', keep, s)
        s = s.replace(' ¦ ', '   ').replace('»', ' ').replace("'", '')    # straight quotes kept as written
        h = self.inline(s)

        def put(m):
            w, lab = blanks[int(m.group(1))]
            w = max(3.0, min(13.0, w * 0.95))
            return f'<span class="rf-blank" style="width:{w:.1f}em">{H.escape(lab)}</span>'
        return re.sub('(\\d+)', put, h)


# ------------------------------------------------------------------ the document -> HTML
class Render:
    def __init__(self, doc, style, cfg, inline, file_url):
        self.doc, self.style, self.cfg = doc, style, cfg
        self.tx = Text(inline); self.file_url = file_url
        self.meta = m = dict(doc.get('meta', {}))
        for k in ('exam_title', 'title'):                 # '2026학년도 (3)학년' -> '2026학년도 3학년'
            if m.get(k): m[k] = re.sub(r'\(\s*(\d+)\s*\)', r'\1', str(m[k])).strip()
        d = re.fullmatch(r'\s*(\d{4})[-./](\d{1,2})[-./](\d{1,2})\s*', str(m.get('date') or ''))
        if d: m['date'] = f'{d.group(1)}년 {int(d.group(2))}월 {int(d.group(3))}일'

    # paragraphs ------------------------------------------------------
    def paras(self, ps, mode='prose'):
        return ''.join(self.para(p, mode) for p in ps)

    def para(self, p, mode):
        k = p.get('kind', 'p'); tx = self.tx
        st = f' style="font-size:{p["size"]:.2f}em"' if p.get('size') and abs(p['size'] - 1) > 0.05 and k not in ('foot',) else ''
        gap = ' gap' if p.get('gap') else ''
        al = {'center': ' rf-c', 'right': ' rf-r'}.get(p.get('align'), '')
        if k == 'fig': return self.fig(p)
        if k == 'tab':
            cs = [c for c in p.get('cells', [])]
            return f'<div class="rf-tab n{len(cs)}{gap}"{st}>' + ''.join(f'<span>{tx(c)}</span>' for c in cs) + '</div>'
        if k == 'box':
            return self.box(p.get('paras', []), p.get('mode', 'prose'), p.get('title'))
        if k == 'fixed': return self.fixed(p)
        if k == 'answer': return self.answer(p['rows'])
        if k == 'table': return self.table(p)
        if k == 'speaker':
            return f'<p class="rf-sp{gap}"{st}><span class="rf-spk">{tx(p.get("speaker", ""))}:</span> {tx(p["text"])}</p>'
        if k == 'foot': return f'<p class="rf-fn{gap}">{tx(p["text"])}</p>'
        if k == 'item':
            m = _ITEMMK.match(p['text'])
            if m and m.end() < len(p['text']):
                return (f'<div class="rf-item{gap}{al}"{st}><span class="rf-mk">{tx(m.group(1))}</span>'
                        f'<span class="rf-tx">{tx(p["text"][m.end():])}</span></div>')
            return f'<p class="rf-p{gap}{al}"{st}>{tx(p["text"])}</p>'
        if k == 'line' or mode == 'verse': return f'<p class="rf-l{gap}{al}"{st}>{tx(p["text"])}</p>'
        return f'<p class="rf-p{" ind" if p.get("indent") and not al else ""}{gap}{al}"{st}>{tx(p["text"])}</p>'

    def fig(self, f):
        w, h = float(f.get('w_mm', 40)), float(f.get('h_mm', 30))
        k = self.scale_fig
        cls = 'rf-fig rf-atom' + (' fr' if f.get('float') == 'right' else '')
        return (f'<div class="{cls}"><img src="{self.file_url(f["src"])}" width="{w * k * PX_MM:.0f}" height="{h * k * PX_MM:.0f}" '
                f'style="width:{w * k:.1f}mm" alt=""></div>')

    def fixed(self, p):
        k = self.scale_fig
        out = f'<div class="rf-fixed rf-atom" style="width:{p["w_mm"] * k:.1f}mm;height:{p["h_mm"] * k:.1f}mm">'
        for e in p['els']:
            sz = e['size'] * k
            out += (f'<div class="rf-fx" style="left:{e["x"] * k:.1f}mm;top:{e["y"] * k - sz * 0.62:.1f}mm;font-size:{sz:.2f}mm">'
                    f'{self.tx(e["text"])}</div>')
        return out + '</div>'

    def answer(self, rows):
        out = '<div class="rf-ans rf-atom">'
        for r in rows:
            for i in range(max(1, int(r.get('lines', 1)))):
                pre = f'<span class="pre">{self.tx(r.get("pre", ""))}</span>' if r.get('pre') and i == 0 else ('<span class="pre" style="visibility:hidden">☞</span>' if r.get('pre') else '')
                txt = self.tx(r.get('text', '')) if i == 0 else ''
                post = r.get('post', '')
                if post:
                    ps = post.split(); post = ps[i] if len(ps) == r.get('lines', 1) and len(ps) > 1 else (post if i == r.get('lines', 1) - 1 else '')
                out += f'<div class="rf-arow">{pre}<span class="ln">{txt}</span>' + (f'<span class="post">{self.tx(post)}</span>' if post else '') + '</div>'
        return out + '</div>'

    def table(self, t):
        rows = t.get('rows', []); colw = t.get('colw') or []
        out = '<table class="rf-tbl">' + (('<colgroup>' + ''.join(f'<col style="width:{w * 100:.1f}%">' for w in colw) + '</colgroup>') if colw else '')
        for i, r in enumerate(rows):
            tag = 'th' if (i == 0 and t.get('head')) else 'td'
            out += '<tr>' + ''.join(f'<{tag}{" class=c" if (tag == "td" and len(_plain(c)) <= 6) else ""}>{self.tx(c)}</{tag}>' for c in r) + '</tr>'
        return out + '</table>'

    def box(self, ps, mode, title=None, extra=''):
        lang = ' lang-en' if _is_en(' '.join(p.get('text', '') for p in ps)) else ''
        if title:
            t = title if len(title) != 2 else ' '.join(title)
            return (f'<div class="rf-bogi{lang}{extra}"><div class="rf-bogi-t"><i></i><span>&lt;{H.escape(t)}&gt;</span><i></i></div>'
                    f'{self.paras(ps, mode)}</div>')
        return f'<div class="rf-box{lang}{extra}">{self.paras(ps, mode)}</div>'

    # items -----------------------------------------------------------
    def num(self, n):
        n = n or ''
        if not n: return ''
        if self.style == 'academy': return f'<b>{H.escape(n)}</b>'
        if n.isdigit(): return f'{n}.'
        return f'[{H.escape(n)}]'

    def part(self, p):
        t = p.get('type')
        if t == 'passage': return self.box(p['paras'], p.get('mode', 'prose')) if p.get('boxed', True) else self.paras(p['paras'], p.get('mode'))
        if t == 'bogi': return self.box(p['paras'], p.get('mode', 'prose'), p.get('title') or '보기')
        if t == 'figure': return self.fig(p)
        if t == 'table': return self.table(p)
        if t == 'answer': return self.answer(p['rows'])
        if t == 'text':
            mode = p.get('mode', 'prose')
            return f'<div class="rf-qtext">{self.paras(p["paras"], mode)}</div>'
        if t == 'fixed': return self.fixed(p)
        return ''

    def question(self, q):
        tx = self.tx
        pt = f' <span class="rf-pt">{H.escape(q["points_text"])}</span>' if q.get('points_text') else ''
        stem = (f'<div class="rf-stem"><span class="rf-qn">{self.num(q.get("num"))}</span>'
                f'<span class="rf-st">{tx(q.get("stem", ""))}{pt}</span></div>') if (q.get('stem') or q.get('num')) else ''
        parts = [p for p in q.get('parts', []) if not p.get('after')]
        after = [p for p in q.get('parts', []) if p.get('after')]
        out = stem + (f'<div class="rf-parts">{"".join(self.part(p) for p in parts)}</div>' if parts else '')
        chs = q.get('choices', [])
        lay = q.get('choice_layout', 'auto')
        en = ' lang-en' if chs and sum(_is_en(c.get('text', ' '.join(c.get('cells', [])))) for c in chs) * 2 > len(chs) else ''
        if lay == 'table' and chs:
            head = q.get('choice_head') or []
            n = max(len(c.get('cells', [])) for c in chs)
            if head and len(head) < n: head = [''] * (n - len(head)) + head
            out += '<table class="rf-ctbl' + en + '">' + ('<tr><th></th>' + ''.join(f'<th>{tx(h)}</th>' for h in head) + '</tr>' if head else '')
            for c in chs:
                cells = c.get('cells') or [c.get('text', '')]
                out += f'<tr><td class="cn">{H.escape(c["n"])}</td>' + ''.join(f'<td>{tx(x)}</td>' for x in cells) + '</tr>'
            out += '</table>'
        elif chs:
            out += f'<div class="rf-chs{en}" data-hint="{lay}">' + ''.join(
                f'<div class="rf-ch"><span class="rf-cn">{H.escape(c["n"])}</span><span class="rf-ct">{tx(c.get("text", ""))}</span></div>' for c in chs) + '</div>'
        if after: out += f'<div class="rf-after">{"".join(self.part(p) for p in after)}</div>'
        return f'<div class="rf-it rf-q" data-k="q" data-num="{H.escape(q.get("num") or "")}">{out}</div>'

    def item(self, it):
        t = it.get('type')
        if t == 'instruction': return f'<div class="rf-it rf-instr" data-k="instr">{self.tx(it["text"])}</div>'
        if t == 'question': return self.question(it)
        if t in ('passage', 'bogi'):
            inner = self.part(it)
            en = ' lang-en' if _is_en(' '.join(p.get('text', '') for p in it.get('paras', []))) else ''
            return f'<div class="rf-it rf-pass{en}" data-k="pass">{inner}</div>'
        if t == 'text': return f'<div class="rf-it rf-text" data-k="text">{self.paras(it["paras"], it.get("mode", "prose"))}</div>'
        if t == 'figure': return f'<div class="rf-it rf-figit" data-k="fig">{self.fig(it)}</div>'
        if t == 'table': return f'<div class="rf-it rf-tblit" data-k="tbl">{self.table(it)}</div>'
        if t == 'answer': return f'<div class="rf-it rf-ansit" data-k="ans">{self.answer(it["rows"])}</div>'
        if t == 'fixed': return f'<div class="rf-it" data-k="fig">{self.fixed(it)}</div>'
        return ''

    # answer key ------------------------------------------------------
    def answer_key(self):
        A = self.doc.get('answers') or {}
        ans = A.get('answers') or []
        if not ans: return ''
        pts = A.get('points') or []
        circ = '①②③④⑤⑥⑦⑧⑨⑩'
        style = A.get('answer_style', 'circle')
        fmt = lambda a: (circ[a - 1] if style != 'digit' and 1 <= a <= 10 else str(a)) if isinstance(a, int) else H.escape(str(a))
        m = self.meta
        title = A.get('answer_title') or ' '.join(x for x in (m.get('exam_title') or m.get('title', ''), m.get('subject', '')) if x) + ' 정답'
        sub = A.get('answer_sub') or ''
        nq = len(ans); cols = 2 if nq <= 24 else 3
        per = -(-nq // cols)
        head = ''.join(f'<th>번호</th><th>정답</th>' + ('<th>배점</th>' if pts else '') for _ in range(cols))
        rows = ''
        for i in range(per):
            r = ''
            for c in range(cols):
                j = c * per + i
                if j < nq: r += f'<td>{j + 1}</td><td>{fmt(ans[j])}</td>' + (f'<td>{pts[j] if j < len(pts) else ""}</td>' if pts else '')
                else: r += '<td></td><td></td>' + ('<td></td>' if pts else '')
            rows += f'<tr>{r}</tr>'
        out = f'<div class="rf-akey"><div class="t">{H.escape(title)}</div>' + (f'<div class="s">{H.escape(sub)}</div>' if sub else '')
        out += f'<table><tr>{head}</tr>{rows}</table>'
        if pts:
            tot = sum(p for p in pts if isinstance(p, (int, float)))
            out += f'<div class="tot">선택형 {nq}문항 · {tot:g}점</div>'
        ess = A.get('essay') or []
        if ess:
            out += '<table class="ess">' + ''.join(
                f'<tr><td class="h">{H.escape(e.get("title", ""))}</td><td>' + ''.join(f'<div>{self.tx(l.lstrip("|"))}</div>' for l in e.get('lines', [])) + '</td></tr>'
                for e in ess) + '</table>'
        return f'<div class="rf-it rf-akeyit" data-k="akey" data-span="1">{out}</div></div>'

    # header / footer -------------------------------------------------
    def templates(self):
        m = self.meta; E = H.escape; S = self.style
        title = m.get('exam_title') or m.get('title') or ''
        subj = m.get('subject') or ''
        pno = '<span class="rf-pno"></span>'; tot = '<span class="rf-ptot"></span>'
        if S == 'suneung':
            sj, sub = _area(subj, title)
            typ = m.get('type') or m.get('form') or (f'{m["grade"]}학년' if m.get('grade') else '')
            per = m.get('period') or ''.join(re.findall(r'\d+', str(m.get('session') or '')))
            cap = f'<span class="sn-cap">제 {E(str(per))} 교시</span>' if per else ''
            t1 = (f'<div class="sn-h sn-h1"><div class="sn-top"><span class="sn-exam">{E(title)}{" 문제지" if title and "문제" not in title else ""}</span>'
                  f'<span class="sn-pn r">{pno}</span></div><div class="sn-mid">{cap}<span class="sn-subj">{E(sj)}</span>{sub}'
                  + (f'<span class="sn-type">{E(typ)}</span>' if typ else '') + '</div><div class="sn-rule"></div></div>')
            even = (f'<div class="sn-h sn-h2"><div class="sn-mid"><span class="sn-pn l">{pno}</span><span class="sn-subj">{E(sj)}</span>{sub}'
                    + (f'<span class="sn-type">{E(typ)}</span>' if typ else '') + '</div><div class="sn-rule"></div></div>')
            odd = (f'<div class="sn-h sn-h2"><div class="sn-mid">' + (f'<span class="sn-type l">{E(typ)}</span>' if typ else '')
                   + f'<span class="sn-subj">{E(sj)}</span>{sub}<span class="sn-pn r">{pno}</span></div><div class="sn-rule"></div></div>')
            foot = ('<div class="sn-frac"><svg viewBox="0 0 100 100" preserveAspectRatio="none"><line x1="0" y1="100" x2="100" y2="0"/></svg>'
                    f'<span class="a">{pno}</span><span class="b">{tot}</span></div>')
            return t1, even, odd, foot
        if S == 'academy':
            B = self.cfg.get('brand') or {}
            name = B.get('name') or m.get('school') or ''
            logo = ''
            if B.get('logo') and os.path.exists(os.path.join(self.exam, B['logo'])):
                logo = f'<img src="{self.file_url(B["logo"])}" alt="">'
            meta = ' · '.join(x for x in (m.get('date'), (m.get('grade') + '학년') if m.get('grade') and '학년' not in title else '') if x)
            brand = (f'<div class="ac-brand">{logo}<span class="ac-name">{E(name)}</span><span class="ac-meta">{E(meta)}</span></div>'
                     if (logo or name or meta) else '')
            t1 = (f'<div class="ac-h">{brand}'
                  f'<div class="ac-band"><span class="ac-subj">{E(subj or title)}</span>' + (f'<span class="ac-title">{E(title)}</span>' if subj else '')
                  + '</div><div class="ac-id">이름 <span></span> 점수 <span class="sc">/ 100</span></div></div>')
            t2 = (f'<div class="ac-h ac-h2"><span class="ac-name">{E(name)}</span><span class="ac-t2">{E(title)}</span>'
                  f'<span class="ac-subj2">{E(subj)}</span></div>')
            foot = f'<div class="ac-f"><span>{E(name)}</span><span class="pg">{pno} / {tot}</span></div>'
            return t1, t2, t2, foot
        if S == 'school':
            date = m.get('date') or ''
            grade = m.get('grade') or ''
            t1 = (f'<div class="sc-h"><div class="sc-box"><div class="sc-t1">{E(title)}</div>'
                  + (f'<div class="sc-t2">과목 ( {E(subj)} )</div>' if subj else '') + '</div>'
                  f'<div class="sc-row"><div class="sc-date">{E(date)}</div><table class="sc-id"><tr><td>학년</td><td class="v">{E(str(grade))}</td>'
                  '<td>반</td><td class="v"></td><td>번호</td><td class="v"></td><td>성명</td><td class="nm"></td></tr></table>'
                  '<div class="sc-stamp"><div>확인란</div></div></div></div>')
            t2 = f'<div class="sc-h sc-h2"><span>{E(title)}</span><span class="s">{E(subj)}</span></div>'
            foot = f'<div class="sc-f">- {pno} -<span class="sch">{E(m.get("school") or "")}</span></div>'
            return t1, t2, t2, foot
        # clean
        meta = ' · '.join(x for x in (m.get('school'), m.get('date')) if x)
        t1 = (f'<div class="cl-h"><div class="cl-meta">{E(meta)}</div><div class="cl-row"><span class="cl-title">{E(subj or title)}</span>'
              + (f'<span class="cl-sub">{E(title)}</span>' if subj else '') + '<span class="cl-name">이름<span></span></span></div></div>')
        t2 = f'<div class="cl-h cl-h2"><span>{E(title)} {E(subj)}</span><span class="p">{pno}</span></div>'
        foot = f'<div class="cl-f">{pno} / {tot}</div>'
        return t1, t2, t2, foot


# 수능 영역 of a subject: the header prints the area; an elective subject goes beside it, smaller
_AREAS = {'국어': ('화법과 작문', '언어와 매체', '화법과작문', '언어와매체', '독서', '문학'),
          '수학': ('확률과 통계', '미적분', '기하', '수학Ⅰ', '수학Ⅱ', '수학I', '수학II'),
          '영어': (), '한국사': (),
          '사회탐구': ('생활과 윤리', '윤리와 사상', '한국지리', '세계지리', '동아시아사', '세계사', '경제', '정치와 법', '사회·문화', '사회문화'),
          '과학탐구': ('물리학Ⅰ', '물리학Ⅱ', '화학Ⅰ', '화학Ⅱ', '생명과학Ⅰ', '생명과학Ⅱ', '지구과학Ⅰ', '지구과학Ⅱ', '물리학', '화학', '생명과학', '지구과학'),
          '직업탐구': (), '제2외국어/한문': ('독일어Ⅰ', '프랑스어Ⅰ', '스페인어Ⅰ', '중국어Ⅰ', '일본어Ⅰ', '러시아어Ⅰ', '아랍어Ⅰ', '베트남어Ⅰ', '한문Ⅰ')}


def _area(subj, title=''):
    """-> (big header text, small elective HTML)"""
    s = (subj or '').strip()
    if not s: return (title or ''), ''
    if s.endswith('영역'): return s, ''
    for area, el in _AREAS.items():
        if s == area: return area + ' 영역', ''
        if s in el or s.replace(' ', '') in [e.replace(' ', '') for e in el]:
            return area + ' 영역', f'<span class="sn-el">({H.escape(s)})</span>'
    return (s + ' 영역') if len(s) <= 4 else s, ''


def _plain(t):
    return re.sub(r'(\*\*|__|//|~~|##|\^\^)', '', t or '')


def _hex(c, default):
    c = (c or '').strip()
    return c if re.fullmatch(r'#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}', c) else default


def _weak(c):
    c = c.lstrip('#')
    if len(c) == 3: c = ''.join(x * 2 for x in c)
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return '#%02x%02x%02x' % tuple(round(v + (255 - v) * 0.86) for v in (r, g, b))


def page_html(doc, style, cfg, exam, vendor, has, file_url, inline, paper_mm, web=False):
    """doc + style -> (exam.html text, geometry for geom.json)"""
    st = styles()[style]
    g = GEOM[style]
    pw, ph = paper_mm
    k = pw / 210.0                                     # A4 design, scaled to the paper width
    cols = int(cfg.get('columns') or st.get('columns', 2)); cols = 1 if cols < 2 else 2
    fs = float(cfg.get('font_size') or g['fs'] * k * (1.04 if cols == 1 else 1))
    css_w = round(pw * PX_MM, 2); css_h = round(ph * PX_MM, 2)
    R = Render(doc, style, cfg, inline, file_url); R.exam = exam
    R.scale_fig = min(1.0, pw / float((doc.get('paper') or [pw])[0])) if cols == 2 else 1.0
    t1, t2, t3, ft = R.templates()
    accent = _hex((cfg.get('brand') or {}).get('color'), '#1f4fd1')
    links = ''
    for f in st.get('fonts', []):
        if f == 'pretendard':
            if web or not has('pretendard/PretendardVariable.woff2'): links += f'<link rel="stylesheet" href="{PRETENDARD_CDN}">'
            else: links += ('<style>@font-face{font-family:"Pretendard Variable";font-weight:45 920;font-style:normal;font-display:block;'
                            f'src:url("{vendor("pretendard/PretendardVariable.woff2")}") format("woff2-variations")}}</style>')
            continue
        links += ''.join(f'<link rel="stylesheet" href="{vendor(c)}">' for c in FONTCSS[f] if has(c))
    if has('katex'): links += f'<link rel="stylesheet" href="{vendor("katex/dist/katex.min.css")}">'
    css = open(os.path.join(SD, 'base.css'), encoding='utf-8').read() + open(os.path.join(SD, style + '.css'), encoding='utf-8').read()
    css += (f'@page{{size:{pw}mm {ph}mm;margin:0}}.page{{width:{css_w}px;height:{css_h}px}}'
            f'.st-{style}{{--fs:{fs:.2f}pt;--accent:{accent};--accent-weak:{_weak(accent)}}}'
            f'.rf-pg{{font-size:var(--fs)}}')
    js = open(os.path.join(ENG, 'reflow.js'), encoding='utf-8').read()
    m = R.meta
    items = ''.join(R.item(it) for it in doc.get('items', []))
    akey = R.answer_key()
    mm = lambda v: round(v * k * PX_MM, 2)
    G = dict(pageW=css_w, pageH=css_h, cols=cols, gap=mm(g['gap']), mt=mm(g['m'][0]), mr=mm(g['m'][1]), mb=mm(g['m'][2]), ml=mm(g['m'][3]),
             headGap=mm(g['hgap']), footGap=mm(g['fgap']), rule=bool(g['rule']) and cols > 1)
    colw = (css_w - G['ml'] - G['mr'] - (cols - 1) * G['gap']) / cols
    fullw = css_w - G['ml'] - G['mr']
    title = H.escape(cfg.get('title') or m.get('title') or 'exam')
    html = (f'<!doctype html><html lang="{doc.get("lang", "ko")}"><head><meta charset="utf-8"><title>{title}</title>{links}'
            f'<style>{css}</style><script>{js}</script></head><body class="st-{style}">'
            f'<template id="rf-h1">{t1}</template><template id="rf-h2">{t2}</template><template id="rf-h3">{t3}</template>'
            f'<template id="rf-ft">{ft}</template>'
            f'<div id="rf-src" class="st-{style}"><div class="rf-flow rf-ctx" style="width:{colw:.2f}px">{items}</div>'
            f'<div class="rf-full rf-ctx" style="width:{fullw:.2f}px">{akey}</div></div><div id="rf-out"></div>'
            f'<script>EKReflow.run({json.dumps(G)})</script></body></html>')
    return html


def build(E):
    """all.py in a reflow style: doc.json + exam.html + geom.json (the original's other files are kept)"""
    import geom as G, docstruct
    import build as B
    cfg = G.CFG
    style = style_of(cfg)
    doc = docstruct.build_doc(E)
    json.dump(doc, open(E + '/doc.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('[reflow] ' + style + ': ' + docstruct.summary(doc))
    for w in doc.get('warnings', []): print('[reflow] ' + w)
    pp = cfg.get('paper') or G.PROFILE.get('paper', 'A4')
    paper = tuple(G.PAPERS[pp]) if isinstance(pp, str) and pp in G.PAPERS else (tuple(pp) if isinstance(pp, (list, tuple)) else (210, 297))
    html = page_html(doc, style, cfg, E, B._vendor, B._has, B._file, B.inline, paper, web=B.WEB)
    open(E + '/exam.html', 'w', encoding='utf-8').write(html)
    css_w = round(paper[0] * PX_MM, 2); css_h = round(paper[1] * PX_MM, 2)
    info = G.info(); dsf = G.PW / css_w
    info.update(paper=list(paper), css=[css_w, css_h], dsf=dsf, PH=int(css_h * dsf + 0.99), style=style, cols=int(cfg.get('columns') or 2))
    json.dump(info, open(E + '/geom.json', 'w'))
