"""Static, read-only copy of the web UI for sharing:  ek uidemo <work_root> <out_dir> [exam ..]

Starts `ek ui` on <work_root>, reads every API answer and image the UI shows for the chosen exams
(default: all), and writes <out_dir>/index.html (one self-contained page: CSS + JS inline, UI fonts from
Google Fonts) plus <out_dir>/demo/* (JSON + JPEG).  In the copy, browsing, overlays, QA and results work;
text edits stay in the browser; processing steps explain that they run in `ek ui` on your own computer.
"""
import os, re, sys, json, time, socket, subprocess, urllib.request, urllib.parse
ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG); UI = os.path.join(KIT, 'ui')
sys.path.insert(0, ENG)
from geom import ek_cmd

root, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]); want = sys.argv[3:]
os.makedirs(out + '/demo', exist_ok=True)
port = (lambda s: (s.bind(('127.0.0.1', 0)), s.getsockname()[1], s.close())[1])(socket.socket())
srv = subprocess.Popen(ek_cmd('ui', root, '--port', port), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
BASE = f'http://127.0.0.1:{port}/api/'
MAP, n_files = {}, [0]


def get(path, raw=False):
    with urllib.request.urlopen(BASE + path, timeout=120) as r:
        b = r.read(); return b if raw else json.loads(b)


def put(key, data, ext):
    if ext == 'jpg':                                 # smaller, progressive JPEGs: the copy is meant to load fast
        import cv2, numpy as np
        im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        data = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, 72, cv2.IMWRITE_JPEG_PROGRESSIVE, 1])[1].tobytes()
    n_files[0] += 1; fn = f'f{n_files[0]:03d}.{ext}'
    open(f'{out}/demo/{fn}', 'wb').write(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())
    MAP[key] = fn


try:
    for _ in range(120):
        try: get('profiles'); break
        except Exception: time.sleep(0.5)
    put('profiles', get('profiles'), 'json')
    ex = get('exams'); ex['exams'] = [e for e in ex['exams'] if not want or e['name'] in want]
    ex['root'] = '~/examkit-work'; put('exams', ex, 'json')
    for e in ex['exams']:
        name = e['name']; q = urllib.parse.quote(name, safe='')
        A = lambda rest='': f'exams/{q}{rest}'
        K = lambda rest='': f'exams/{name}{rest}'
        for rest in ('', '/geom', '/sources', '/blocks', '/corners', '/config', '/qa', '/outputs'):
            put(K(rest), get(A(rest)), 'json')
        info = get(A())
        for n in sorted(set(info['pages']) | set(info['pyfiles'])):
            for f in ('text', 'page'):
                try: put(K(f'/{f}/{n}'), get(A(f'/{f}/{n}')), 'json')
                except Exception: pass
            try: put(K(f'/guides/{n}'), get(A(f'/guides?n={n}')), 'json')
            except Exception: pass

        def im(kind, n, sizes):
            for tag, w in sizes:
                try:
                    b = get(A(f'/img?kind={urllib.parse.quote(kind)}&n={n}&w={w}'), raw=True)
                    if b[:4] != b'<svg': put(f'img/{name}/{kind}/{n}/{tag}', b, 'jpg')
                except Exception: pass
        for sp in get(A('/sources')):
            if sp.get('w'): im('srcpage', sp['n'], [('l', 1000)])
        for n in info['pages']:
            im('scanc', n, [('s', 360), ('l', 1400)])
            if n in info['rendered']: im('render', n, [('l', 1400)]); im('diff', n, [('l', 1400)])
        o = get(A('/outputs'))
        for f in o['jpg']: im('out:' + f, 1, [('s', 300), ('l', 1500)])
        qa = get(A('/qa'))
        if qa.get('lines'): im('qa_lines', 1, [('l', 1400)])
        for f in qa.get('sheets', []): im('sheet:' + f, 1, [('s', 640)])
finally:
    srv.terminate()

html = open(UI + '/index.html', encoding='utf-8').read()
body = html.split('<!--APP-->')[1].split('<!--/APP-->')[0]
css = open(UI + '/app.css', encoding='utf-8').read()
cmcss = open(KIT + '/vendor/cm/lib/codemirror.css', encoding='utf-8').read()
import shutil
font = KIT + '/vendor/pretendard/PretendardVariable.woff2'
if os.path.exists(font): shutil.copy(font, out + '/demo/pretendard.woff2')
js = open(UI + '/app.js', encoding='utf-8').read()
first = (want or [e['name'] for e in ex['exams']])[0] if ex['exams'] else None
demo = dict(base='demo/', map=MAP, exam=first, tab='edit', view='overlay')
page = f'''<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>examkit</title>
<link rel="artifact-thumbnail" href="thumb.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=Noto+Sans+KR:wght@400;500;600;700&display=swap">
<script>try{{var t=localStorage.getItem('ek.theme');if(t&&t!=='system')document.documentElement.dataset.theme=t}}catch(e){{}}</script>
<style>
@font-face{{font-family:"Pretendard Variable";font-weight:45 920;font-display:swap;src:url(demo/pretendard.woff2) format("woff2-variations")}}
{cmcss}
{css}
:root{{--font:"Pretendard Variable","Noto Sans KR",-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif}}
</style>
{body}
<script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/python/python.min.js"></script>
<script src="config.js"></script>
<script>window.EK_DEMO = {json.dumps(demo, ensure_ascii=False)};</script>
<script>
{js}
</script>
'''
open(out + '/index.html', 'w', encoding='utf-8').write(page)
if not os.path.exists(out + '/config.js'):                 # address of an examkit server; empty = samples only
    open(out + '/config.js', 'w').write("window.EK_API = '';   // 예: 'https://examkit-server.onrender.com'\n")
print(f'{out}/index.html  +  {n_files[0]} files in {out}/demo  ({sum(os.path.getsize(f"{out}/demo/" + f) for f in os.listdir(out + "/demo")) / 1e6:.1f} MB)')
