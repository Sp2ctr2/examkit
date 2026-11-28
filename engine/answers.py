"""Answer-key page.  In the exam folder create p<last+1>.py:
    from answers import answer_page
    def page(): return answer_page()
and put "answers": [...], "points": [...], "answer_sub": "..." in config.json."""
from build import *
CIR = "①②③④⑤"
def answer_page():
    import geom as _G
    if _G.PROFILE_NAME != 'cnu-b4': return answer_key()
    ANS = CFG['answers']; PTS = CFG['points']
    assert len(ANS) == len(PTS), 'answers/points length mismatch'
    per = (len(ANS) + 2) // 3
    s = rect(88, 70, 1892, 2362, 4)
    s += f'<div class="ln gb" style="left:0;width:1980px;text-align:center;top:{Y(150):.0f}px;font-size:56px">정기시험 교과목별 정답/배점</div>'
    s += f'<div class="ln g" style="left:0;width:1980px;text-align:center;top:{Y(225):.0f}px;font-size:30px">{CFG.get("answer_sub", "")}</div>'
    rows = ""
    for c in range(3):
        if c * per >= len(ANS): break
        rows += '<table class="ak" style="left:%dpx;top:%.0fpx"><tr><th>문항</th><th>정답</th><th>배점</th></tr>' % (170 + c * 560, Y(330))
        for i in range(c * per, min(len(ANS), c * per + per)):
            rows += f'<tr><td>{i+1}</td><td>{CIR[ANS[i]-1]}</td><td>{PTS[i]}</td></tr>'
        rows += '</table>'
    s += rows
    s += f'<div class="ln g" style="left:170px;top:{Y(1350):.0f}px;font-size:32px">선택형 {len(ANS)}문항 · 총점 {sum(PTS)}점</div>'
    s += f'<div class="ln g" style="left:0;width:1950px;text-align:center;top:{Y(2459)-18:.1f}px;font-size:32px">정답</div>'
    s += textline(1404, 2430, CFG.get('school', ''), 274, size=31, cls="g j", key="ans:school")
    return s


ANS_CSS = """<style>
.akp{position:absolute;left:0;top:0;width:1980px}
.akp .t{position:absolute;left:0;width:1980px;text-align:center;font-family:'Nanum Gothic';font-weight:800;font-size:50px;letter-spacing:1px}
table.ch{position:absolute;border-collapse:collapse;font-family:'HANBatang';font-size:40px}
table.ch td,table.ch th{border:2.5px solid #111;text-align:center;padding:0;-webkit-text-stroke:0.35px #111}
table.ch th{font-family:'Nanum Gothic';font-weight:700;font-size:32px;background:#d6d6d6;letter-spacing:3px;-webkit-text-stroke:0}
table.ch tr.thick td{border-bottom:5px solid #111}
table.ch .mid{border-left:5px solid #111}
table.sv{position:absolute;border-collapse:collapse;font-family:'HANBatang';font-size:34px;-webkit-text-stroke:0.35px #111}
table.sv td{border:2.5px solid #111;vertical-align:middle;padding:10px 22px}
table.sv td.h{font-family:'Nanum Gothic';font-weight:800;font-size:32px;text-align:center;width:150px;padding:0;line-height:1.4;background:#f0f0f0;-webkit-text-stroke:0}
table.sv div{line-height:1.42;white-space:nowrap}
table.sv div.c{padding-left:62px}
</style>"""


def answer_key(title=None, sub=None, style=None, cols=None, row_h=None):
    """Generic answer page for any profile.  config.json:
      answers   [2, 5, "②,④", ...]   ints -> digit/circled (answer_style), strings shown as given
      points    [3, 3, ...]  (optional -> 배점 column)
      essay     [{"title": "서술형 1", "lines": ["(A) ...", "|continuation (indented)"]}, ...]
      answer_title / answer_sub / answer_style ("digit" | "circle")
    """
    import geom as G
    ANS = CFG.get('answers', []); PTS = CFG.get('points') or []
    style = style or CFG.get('answer_style', 'digit')
    fmt = lambda a: (CIR[a - 1] if style == 'circle' else str(a)) if isinstance(a, int) else H.escape(str(a))
    x0, y0, x1, y1 = G.CONTENT
    title = title or CFG.get('answer_title') or (CFG.get('title', '') + ' 정답')
    sub = sub if sub is not None else CFG.get('answer_sub', '')
    nq = len(ANS); cols = cols or (2 if nq <= 30 else 3)
    per = -(-nq // cols)
    ess = CFG.get('essay', [])
    ess_lines = sum(len(e['lines']) for e in ess)
    avail = (y1 - y0) - 260 - (ess_lines * 49 + len(ess) * 24 + 40 if ess else 0)
    row_h = row_h or max(46, min(70, int(avail / (per + 1))))
    head = '<th>문항</th><th>정답</th>' + ('<th>배점</th>' if PTS else '')
    cw = 200 if PTS else 250
    rows = f'<tr style="height:{int(row_h * 0.85)}px">' + ''.join(head.replace('<th>문항', f'<th class="{"mid" if c else ""}" style="width:{cw}px">문항') for c in range(cols)) + '</tr>'
    for i in range(per):
        tds = ''
        for c in range(cols):
            j = c * per + i; mid = ' class="mid"' if c else ''
            if j < nq:
                tds += f'<td{mid}>{j + 1}</td><td>{fmt(ANS[j])}</td>' + (f'<td>{PTS[j] if j < len(PTS) else ""}</td>' if PTS else '')
            else:
                tds += f'<td{mid}></td><td></td>' + ('<td></td>' if PTS else '')
        rows += f'<tr class="{"thick" if i % 5 == 4 and i != per - 1 else ""}" style="height:{row_h}px">{tds}</tr>'
    tw = cols * (cw * (3 if PTS else 2)); tl = (G.PW - tw) / 2
    s = ANS_CSS + '<div class="akp">'
    bd = G.PROFILE.get('border')
    if bd: s += rect(*bd['rect'], bd.get('bw', 4), track=False)
    s += f'<div class="t" style="top:{Y(y0) + 70:.0f}px">{H.escape(title)}</div>'
    if sub: s += f'<div class="ln g" style="left:0;width:{G.PW}px;text-align:center;top:{Y(y0) + 150:.0f}px;font-size:32px">{H.escape(sub)}</div>'
    ty = Y(y0) + (215 if sub else 165)
    s += f'<table class="ch" style="left:{tl:.0f}px;top:{ty:.0f}px;width:{tw}px">{rows}</table>'
    if PTS:
        tot = sum(p for p in PTS if isinstance(p, (int, float)))
        s += f'<div class="ln g" style="left:{tl:.0f}px;top:{ty + (per + 1) * row_h + 18:.0f}px;font-size:30px">선택형 {nq}문항 · {tot:g}점</div>'
    if ess:
        body = ''
        for e in ess:
            inner = ''.join(f'<div class="{"c" if q.startswith("|") else ""}">{inline(q.lstrip("|"))}</div>' for q in e['lines'])
            body += f'<tr><td class="h">{H.escape(e["title"]).replace(" ", "<br>", 1)}</td><td>{inner}</td></tr>'
        s += f'<table class="sv" style="left:{x0 + 50}px;top:{ty + (per + 1) * row_h + (70 if PTS else 45):.0f}px;width:{x1 - x0 - 100}px">{body}</table>'
    return s + '</div>'
