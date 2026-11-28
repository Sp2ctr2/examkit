"""The examkit web app (no server): ek webbuild <out_dir>

Writes a static site that runs the whole engine in the visitor's browser (web/: worker with Python via
Pyodide, painter, service worker; engine.zip: this engine + profiles + template; model/rec.onnx: the OCR
model).  Host it anywhere static (GitHub Pages); every visitor's exams stay in their own browser.
"""
import os, sys, json, shutil, zipfile
ENG = os.path.dirname(os.path.abspath(__file__)); KIT = os.path.dirname(ENG); UI = os.path.join(KIT, 'ui'); WEB = os.path.join(KIT, 'web')
out = os.path.abspath(sys.argv[1])
os.makedirs(out + '/model', exist_ok=True)

# engine bundle for the worker (/kit inside Pyodide)
SKIP = {'bench.py', 'selftest.py', 'usertest.py', 'ui_demo.py', 'webbuild.py', 'synth.py', 'datasync.py'}
with zipfile.ZipFile(out + '/engine.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for f in sorted(os.listdir(ENG)):
        if f.endswith('.py') and f not in SKIP: z.write(os.path.join(ENG, f), 'engine/' + f)
        if f == 'style.css': z.write(os.path.join(ENG, f), 'engine/' + f)
    z.writestr('engine/datasync.py', 'def restore(root): pass\ndef start(root): pass\n')
    for r, ds, fs in os.walk(KIT + '/profiles'):
        for f in fs: z.write(os.path.join(r, f), os.path.relpath(os.path.join(r, f), KIT))
    for r, ds, fs in os.walk(KIT + '/template'):
        for f in fs: z.write(os.path.join(r, f), os.path.relpath(os.path.join(r, f), KIT))
    import yaml
    y = yaml.safe_load(open(KIT + '/vendor/ppocr/inference.yml', encoding='utf-8'))
    z.writestr('vendor/ppocr/chars.json', json.dumps([str(c) for c in y['PostProcess']['character_dict']], ensure_ascii=False))
shutil.copy(KIT + '/vendor/ppocr/inference.onnx', out + '/model/rec.onnx')
for f in ('local.js', 'worker.js', 'ocrworker.js', 'store.js', 'sw.js', 'painter.js', 'favicon.svg', 'sample.jpg', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'icon-maskable-512.png', 'apple-touch-icon.png'): shutil.copy(os.path.join(WEB, f), os.path.join(out, f))
font = KIT + '/vendor/pretendard/PretendardVariable.woff2'
if os.path.exists(font): shutil.copy(font, out + '/pretendard.woff2')

html = open(UI + '/index.html', encoding='utf-8').read()
body = html.split('<!--APP-->')[1].split('<!--/APP-->')[0]
css = open(UI + '/app.css', encoding='utf-8').read()
cmcss = open(KIT + '/vendor/cm/lib/codemirror.css', encoding='utf-8').read()
js = open(UI + '/app.js', encoding='utf-8').read()
page = f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>examkit</title>
<meta name="description" content="시험지 사진·스캔·PDF를 원본 양식 그대로 다시 조판한 깨끗한 PDF로. 모든 처리는 이 기기 안에서.">
<meta name="theme-color" content="#0a0a0a" media="(prefers-color-scheme: dark)"><meta name="theme-color" content="#fafafa">
<link rel="icon" href="favicon.svg"><link rel="manifest" href="manifest.webmanifest"><link rel="apple-touch-icon" href="apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="examkit"><meta name="apple-mobile-web-app-status-bar-style" content="default">
<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
<script>try{{var t=localStorage.getItem('ek.theme');if(t&&t!=='system')document.documentElement.dataset.theme=t}}catch(e){{}}</script>
<style>
@font-face{{font-family:"Pretendard Variable";font-weight:45 920;font-display:swap;src:url(pretendard.woff2) format("woff2-variations")}}
{cmcss}
{css}
:root{{--font:"Pretendard Variable",-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif}}
</style></head><body>
{body}
<script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/python/python.min.js"></script>
<script src="local.js"></script>
<script>
{js}
</script>
</body></html>
'''
open(out + '/index.html', 'w', encoding='utf-8').write(page)
size = sum(os.path.getsize(os.path.join(r, f)) for r, ds, fs in os.walk(out) for f in fs)
print(f'{out}/index.html  (+ engine.zip, model/rec.onnx, web scripts: {size / 1e6:.1f} MB)')
