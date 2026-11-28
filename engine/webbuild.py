"""The examkit web app (no server): ek webbuild <out_dir>

Writes a static site that runs the whole engine in the visitor's browser (web/: worker with Python via
Pyodide, painter, encoders, OCR runners, service worker; engine.zip: this engine + profiles + template;
model/rec.onnx: the OCR model).  Host it anywhere static (GitHub Pages); every visitor's exams stay in
their own browser.

Every file the app loads by itself carries its content hash in the URL (?v=...), and the service worker
keeps those, and the CDN files with exact versions, in the browser's cache: a repeat visit downloads
nothing, a new deploy only what changed (the service worker's lists change with it, so it is reinstalled
and drops what the new site no longer uses).
"""
import os, re, sys, json, shutil, zipfile, hashlib, urllib.request
ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG); UI = os.path.join(KIT, 'ui'); WEB = os.path.join(KIT, 'web')
out = os.path.abspath(sys.argv[1])
os.makedirs(out + '/model', exist_ok=True)

# engine bundle for the worker (/kit inside Pyodide)
SKIP = {'kolm_build.py', 'bold_build.py', 'bench.py', 'selftest.py', 'usertest.py', 'ui_demo.py', 'webbuild.py', 'synth.py', 'datasync.py'}


def zipped(path, files):                                # fixed dates: the same files make the same zip (hash)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            zi = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)); zi.compress_type = zipfile.ZIP_DEFLATED; zi.external_attr = 0o644 << 16
            z.writestr(zi, data)


files = [('engine/' + f, open(os.path.join(ENG, f), 'rb').read()) for f in sorted(os.listdir(ENG))
         if (f.endswith('.py') and f not in SKIP) or f in ('style.css', 'reflow.js', 'kospace.json', 'kolm.npz')]
files.append(('engine/datasync.py', b'def restore(root): pass\ndef start(root): pass\n'))
for d in ('profiles', 'template', 'styles'):
    for r, ds, fs in sorted(os.walk(os.path.join(KIT, d))):
        ds.sort()
        files += [(os.path.relpath(os.path.join(r, f), KIT), open(os.path.join(r, f), 'rb').read()) for f in sorted(fs)]
import yaml
y = yaml.safe_load(open(KIT + '/vendor/ppocr/inference.yml', encoding='utf-8'))
files.append(('vendor/ppocr/chars.json', json.dumps([str(c) for c in y['PostProcess']['character_dict']], ensure_ascii=False).encode()))
zipped(out + '/engine.zip', files)

# Python in the browser never writes bytecode, and the engine's modules are imported afresh for every step:
# their bytecode, in a second archive the worker adds with numpy & co. (the jobs wait for those anyway),
# checked against the source's hash (file dates do not matter); made here when this Python is the
# browser's version (Pyodide 0.29: 3.13), else none (then the browser compiles the sources, as before)
PYC = sys.version_info[:2] == (3, 13)
if PYC:
    import importlib.util, marshal
    def pyc(name, data):
        code = compile(data, '/kit/' + name, 'exec', dont_inherit=True)
        return (os.path.dirname(name) + '/__pycache__/' + os.path.basename(name)[:-3] + '.' + sys.implementation.cache_tag + '.pyc',
                importlib.util.MAGIC_NUMBER + (0b11).to_bytes(4, 'little') + importlib.util.source_hash(data) + marshal.dumps(code))
    zipped(out + '/engine-pyc.zip', [pyc(n, d) for n, d in files if n.endswith('.py')])
shutil.copy(KIT + '/vendor/ppocr/inference.onnx', out + '/model/rec.onnx')
# the model compressed too (8 of 13 MB; static hosts do not compress it): browsers with DecompressionStream
# load this one (web/ocrworker.js)
import gzip
open(out + '/model/rec.onnx.gz', 'wb').write(gzip.compress(open(out + '/model/rec.onnx', 'rb').read(), compresslevel=9, mtime=0))
# reference line for the graphics-chip (WebGPU) OCR runner: a text line from the sample photo and its reading
# by the CPU model here; a runner whose reading differs is not used (web/ocrworker.js selfTest)
def gputest():
    import base64, cv2, numpy as np
    sys.path.insert(0, ENG); os.environ.setdefault('PPOCR_DIR', KIT + '/vendor/ppocr')
    import ppocr
    g = cv2.imread(os.path.join(WEB, 'sample.jpg'), 0)
    band = g[912:964, 440:1060]                          # '2. 다음 글의 내용과 일치하지 않는 것은?' in the sample photo
    x = ppocr._input(band, 48)                           # (1,3,48,w) float32, channel 0 = the grey line
    gray = np.round((x[0, 0] * 0.5 + 0.5) * 255).astype(np.uint8)
    xx = ((gray.astype(np.float32) / 255.0 - 0.5) / 0.5)[None, None].repeat(3, 1).astype(np.float32)
    idx = ppocr.reduce(ppocr._load()['sess'].run(None, {'x': xx})[0][0])[0]
    json.dump(dict(w=int(xx.shape[3]), gray=base64.b64encode(gray.tobytes()).decode(), idx=[int(i) for i in idx]),
              open(out + '/model/gputest.json', 'w'))
try: gputest()
except Exception as e: print('gputest skipped:', e)
for f in ('favicon.svg', 'sample.jpg', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'icon-maskable-512.png', 'apple-touch-icon.png'):
    shutil.copy(os.path.join(WEB, f), os.path.join(out, f))
font = KIT + '/vendor/pretendard/PretendardVariable.woff2'
if os.path.exists(font): shutil.copy(font, out + '/pretendard.woff2')


# ------------------------------------------------------------------ content hashes in the URLs
V = {}                                                  # file -> 'file?v=<hash>'


def ver(rel, data=None):
    if data is None: data = open(os.path.join(out, rel), 'rb').read()
    V[rel] = f'{rel}?v={hashlib.sha256(data).hexdigest()[:10]}'
    return V[rel]


def put(rel, text):                                     # a web file, its imports versioned, then its own hash
    for dep in re.findall(r"""from\s+'\./([\w.]+)'""", text):
        text = text.replace(f"'./{dep}'", f"'./{V[dep]}'")
    open(os.path.join(out, rel), 'w', encoding='utf-8').write(text)
    return ver(rel, text.encode())


src = lambda f: open(os.path.join(WEB, f), encoding='utf-8').read()
for f in ('engine.zip', 'model/rec.onnx', 'model/rec.onnx.gz') + (('model/gputest.json',) if os.path.exists(out + '/model/gputest.json') else ()) + (('engine-pyc.zip',) if PYC else ()) + (('pretendard.woff2',) if os.path.exists(font) else ()): ver(f)
for f in ('cache.js', 'store.js', 'painter.js', 'imgworker.js', 'ocrworker.js', 'worker.js'): put(f, src(f))
LOADS = ('worker.js', 'ocrworker.js', 'imgworker.js', 'painter.js', 'cache.js', 'engine.zip', 'model/rec.onnx', 'model/rec.onnx.gz') + (('model/gputest.json',) if os.path.exists(out + '/model/gputest.json') else ()) + (('engine-pyc.zip',) if PYC else ())
put('local.js', src('local.js').replace('/*EK_ASSETS*/{}', json.dumps({f: V[f] for f in LOADS})))

# the UI font: the same Pretendard 1.3.9 in unicode-range pieces from the CDN (a page loads only the pieces
# for the characters it shows, a few hundred KB instead of 2 MB), else the whole file from this site
PRETENDARD = 'https://cdn.jsdelivr.net/npm/pretendard@1.3.9/dist/web/variable/'
try:
    css = urllib.request.urlopen(PRETENDARD + 'pretendardvariable-dynamic-subset.css', timeout=20).read().decode('utf-8')
    faces = re.findall(r'@font-face\s*{[^}]*}', css)
    assert len(faces) > 50 and all('unicode-range' in f for f in faces)
    fontcss = ''.join(re.sub(r'\s+', ' ', f).replace('url(./', 'url(' + PRETENDARD) for f in faces)
except Exception as e:
    print(f'(UI font: the whole file, the CDN pieces are not available: {e})')
    fontcss = ('@font-face{font-family:"Pretendard Variable";font-weight:45 920;font-display:swap;src:url(%s) format("woff2-variations")}'
               % V['pretendard.woff2']) if 'pretendard.woff2' in V else ''

html = open(UI + '/index.html', encoding='utf-8').read()
body = html.split('<!--APP-->')[1].split('<!--/APP-->')[0]
css = open(UI + '/app.css', encoding='utf-8').read()
cmcss = open(KIT + '/vendor/cm/lib/codemirror.css', encoding='utf-8').read()
js = open(UI + '/app.js', encoding='utf-8').read()
CM = 'https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/'
page = f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>examkit</title>
<meta name="description" content="시험지 사진·스캔·PDF를 원본 양식 그대로 다시 조판한 깨끗한 PDF로. 모든 처리는 이 기기 안에서.">
<meta name="theme-color" content="#0a0a0a" media="(prefers-color-scheme: dark)"><meta name="theme-color" content="#fafafa">
<link rel="icon" href="favicon.svg"><link rel="manifest" href="manifest.webmanifest"><link rel="apple-touch-icon" href="apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="examkit"><meta name="apple-mobile-web-app-status-bar-style" content="default">
<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin><link rel="preconnect" href="https://cdnjs.cloudflare.com" crossorigin>
<script>try{{var t=localStorage.getItem('ek.theme');if(t&&t!=='system')document.documentElement.dataset.theme=t}}catch(e){{}}</script>
<style>
{fontcss}
{cmcss}
{css}
:root{{--font:"Pretendard Variable",-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif}}
</style></head><body>
{body}
<script src="{V['local.js']}"></script>
<script src="{CM}codemirror.min.js" crossorigin="anonymous"></script>
<script src="{CM}mode/python/python.min.js" crossorigin="anonymous"></script>
<script>
{js}
</script>
</body></html>
'''
open(out + '/index.html', 'w', encoding='utf-8').write(page)

# service worker: the current versioned files (others are dropped from the cache) and the CDN packages in
# use (other versions of them are dropped); a change in either reinstalls it
BUILD = open(ENG + '/build.py', encoding='utf-8').read()
texts = page + ''.join(open(os.path.join(out, f), encoding='utf-8').read() for f in ('local.js', 'worker.js', 'ocrworker.js')) + BUILD
cdn = set()
for m in re.finditer(r'https://cdn\.jsdelivr\.net/pyodide/v([\d.]+)/', texts): cdn.add('pyodide ' + m.group(1))
for m in re.finditer(r"""(?:https://cdn\.jsdelivr\.net/npm/|['"])((?:@[\w.-]+/)?[\w.-]+)@(\d+\.\d+\.\d+)[/'"]""", texts):
    if '/' not in m.group(1) or m.group(1).startswith('@'): cdn.add(f'npm/{m.group(1)} {m.group(2)}')
for m in re.finditer(r'https://cdnjs\.cloudflare\.com/ajax/libs/([\w.-]+)/([\d.]+)/', texts): cdn.add(f'ajax/libs/{m.group(1)} {m.group(2)}')
sw = src('sw.js').replace('/*EK_ASSETS*/[]', json.dumps(sorted(V.values()))).replace('/*EK_CDN*/[]', json.dumps(sorted(cdn)))
open(out + '/sw.js', 'w', encoding='utf-8').write(sw)
size = sum(os.path.getsize(os.path.join(r, f)) for r, ds, fs in os.walk(out) for f in fs)
print(f'{out}/index.html  (+ engine.zip, model/rec.onnx, web scripts: {size / 1e6:.1f} MB)')
