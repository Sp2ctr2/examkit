"""Page / scan geometry of the current exam, from config.json + its profile.

Coordinates used everywhere in p{n}.py / c/p{n}.txt are *scan* pixels (the straightened
photo, scan/w{n}.png).  The printed page is PW px wide (always 1980) and PH px tall
(paper aspect).  Scan -> page:  x' = x,  y' = Y0 + (y - Y0) * K.
New-style profiles use K = 1 (scan == page).  The legacy CNU profile uses K = 1.115.

profiles/<name>.json keys (all optional, see profiles/README.md):
  paper        "A4" | "B4" | "A3" | "B5" | "Letter" | [w_mm, h_mm]
  anchor       "frame" (printed outer border) | "paper" (sheet edge) | "scan" (already flat)
  scan_frame   [x0,y0,x1,y1]  where warp puts the anchor (scan px); default = whole page
  scan_h       scan canvas height (default PH);  K  vertical scan->page factor (default 1)
  border       {"rect":[...], "bw":4} printed outer border, or null
  columns      1 | 2 | 3 ;  divx  default divider x list (or single number);  divider_bw
  cont         continuation label style {"x","y","size","cls","fmt"}
  footer       list of decoration elements (see build._deco)
  fonts        {"body": css family, ...}
"""
import json, os, math

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
E = os.environ.get('EXAM', '')


def _merge(a, b):
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_profile(name):
    p = os.path.join(KIT, 'profiles', name + '.json')
    if not os.path.exists(p): raise SystemExit(f'unknown profile {name!r} (see examkit/profiles/)')
    d = json.load(open(p, encoding='utf-8'))
    if d.get('extends'): d = _merge(load_profile(d['extends']), {k: v for k, v in d.items() if k != 'extends'})
    return d


CFG = json.load(open(E + '/config.json', encoding='utf-8')) if E and os.path.exists(E + '/config.json') else {}
PROFILE_NAME = CFG.get('profile', 'cnu-b4')          # legacy exams have no 'profile' key
PROFILE = _merge(load_profile(PROFILE_NAME), CFG.get('profile_override', {}))

PAPERS = {'A4': (210, 297), 'B4': (257, 364), 'A3': (297, 420), 'B5': (182, 257), 'A5': (148, 210),
          'Letter': (215.9, 279.4), 'Legal': (215.9, 355.6), '8절': (272, 394), '16절': (197, 272)}
_pp = PROFILE.get('paper', 'B4')
PAPER_MM = tuple(PAPERS[_pp]) if isinstance(_pp, str) else tuple(_pp)
PW = 1980
CSS_W = round(PAPER_MM[0] / 25.4 * 96, 2); CSS_H = round(PAPER_MM[1] / 25.4 * 96, 2)
DSF = PW / CSS_W                       # device px per CSS px
ZOOM = float(PROFILE.get('zoom', CSS_W / PW))   # .pg zoom (page px -> CSS px)
PH = math.ceil(CSS_H * DSF - 0.01)     # rendered page height in px (m{n}.png)
K = float(PROFILE.get('K', 1.0))
SF = tuple(PROFILE.get('scan_frame') or (0, 0, PW, PH))
SH = int(PROFILE.get('scan_h') or (round(SF[1] + (SF[3] - SF[1])) if K != 1 else PH))
Y0 = SF[1]
ANCHOR = PROFILE.get('anchor', 'frame' if PROFILE.get('border') else 'paper')
BORDER = PROFILE.get('border')
COLS = int(PROFILE.get('columns', 2))
_dx = PROFILE.get('divx')
DIVX_DEFAULT = ([_dx] if isinstance(_dx, (int, float)) else list(_dx)) if _dx is not None else \
    [round(SF[0] + (SF[2] - SF[0]) * i / COLS) for i in range(1, COLS)]
CONTENT = tuple(PROFILE.get('content') or ((BORDER or {}).get('rect') or SF))   # text area (scan px)


def ek_cmd(*args):
    """argv that runs the ek bash script (via bash on Windows, where scripts are not executable)"""
    ek = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ek')
    return ([win_bash(), ek.replace(os.sep, '/')] if os.name == 'nt' else [ek]) + [str(a) for a in args]


def win_bash():
    """Git Bash on Windows (System32\\bash.exe is the WSL launcher and cannot run ek)"""
    import shutil
    pf = [os.environ.get(v) for v in ('ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)', 'LOCALAPPDATA')]
    cands = [os.environ.get('EK_BASH')] + [os.path.join(p, *s) for p in pf if p for s in
             (('Git', 'bin', 'bash.exe'), ('Git', 'usr', 'bin', 'bash.exe'), ('Programs', 'Git', 'bin', 'bash.exe'))] + [shutil.which('bash')]
    for c in cands:
        if c and os.path.exists(c) and 'system32' not in c.lower(): return c
    return 'bash'


def Y(y): return Y0 + (y - Y0) * K
def Yinv(y): return Y0 + (y - Y0) / K


def col_bounds(divx=None):
    """x boundaries [left, div1, ..., right] of the text columns (scan px)"""
    d = DIVX_DEFAULT if divx is None else ([divx] if isinstance(divx, (int, float)) else list(divx))
    return [CONTENT[0]] + sorted(d) + [CONTENT[2]]


def page_cols():
    """per-page column boundaries recorded by the last all.py run (layout.json)"""
    p = E + '/layout.json'
    d = json.load(open(p)) if os.path.exists(p) else {}
    return {int(k): v for k, v in d.items()}


def col_of(x, bounds):
    for i in range(len(bounds) - 1):
        if x < bounds[i + 1]: return i
    return len(bounds) - 2


def scan_to_page_affine():
    """2x3 matrix mapping page px -> scan px (for cv2.warpAffine of rendered pages)"""
    return [[1, 0, 0], [0, 1 / K, Y0 - Y0 / K]]


def info():
    return dict(profile=PROFILE_NAME, paper=PAPER_MM, PW=PW, PH=PH, SH=SH, K=K, SF=SF, anchor=ANCHOR,
                cols=COLS, divx=DIVX_DEFAULT, css=(CSS_W, CSS_H), dsf=DSF)


if __name__ == '__main__':
    print(json.dumps(info(), ensure_ascii=False))
