"""Which font did the original use?  usage: ek fontfit <dir> [font ...]

For every candidate font the whole exam is rendered with that font forced on all body text,
then opt2 fits letter/word spacing per line against the scan and reports the glyph-profile
correlation (place.json 'sc').  The font whose glyph shapes line up best wins, per block.
Candidates default to all registered aliases (build.FONTS).  Build intermediates are restored.
Writes fontfit.json and prints suggested `font=` options for c/p{n}.txt blocks.
(The non-rendering parts are in fontfit_lib.py, shared with the in-browser runtime.)
"""
import os, sys, subprocess

E = os.environ['EXAM']; ENG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ENG)
import fontfit_lib as L

cands = sys.argv[1:] or L.candidates()
st = L.begin()
try:
    for f in cands:
        env = dict(os.environ, FONT_OVERRIDE=f, OPT2_LSMIN='-3', PYTHONPATH=ENG + os.pathsep + E)
        subprocess.run([sys.executable, ENG + '/all.py'], env=env, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(['node', ENG + '/raw.js'], env=env, check=True)
        subprocess.run([sys.executable, ENG + '/opt2.py'], env=env, check=True, stdout=subprocess.DEVNULL)
        print(L.collect(f, st), flush=True)
finally:
    L.end(st)
print(L.report(cands, st), end='')
