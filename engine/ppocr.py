"""Korean/English line recogniser: PaddleOCR PP-OCRv5 (korean, mobile) recognition model in ONNX.

The model (Apache-2.0, PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx on Hugging Face) is fetched by
`ek setup` into vendor/ppocr/.  It reads one text line image -> string + per-character confidence
and per-character x positions (from the CTC time steps), which ocr.py uses for word spacing.

In the browser (Pyodide, sys.platform == 'emscripten') the model runs in onnxruntime-web, which only
answers asynchronously: a step asks for every line it needs (unknown inputs get an empty answer and are
queued in _ekweb.PENDING), the page runs the model on the queue, and the step runs again with the answers
in _ekweb.CACHE (engine/webrt.py).  Both paths reduce the model output to the same few numbers (_infer).
"""
import os, re, sys, hashlib, numpy as np, cv2

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.environ.get('PPOCR_DIR') or os.path.join(KIT, 'vendor', 'ppocr')
WEB = sys.platform == 'emscripten'
_S = {}


def available():
    if WEB: return True
    return os.path.exists(os.path.join(D, 'inference.onnx')) and os.path.exists(os.path.join(D, 'inference.yml'))


def _chars():
    if 'chars' not in _S:
        j = os.path.join(D, 'chars.json')
        if os.path.exists(j):
            import json
            chars = json.load(open(j, encoding='utf-8'))
        else:
            import yaml
            chars = yaml.safe_load(open(os.path.join(D, 'inference.yml'), encoding='utf-8'))['PostProcess']['character_dict']
        _S['chars'] = ['<blank>'] + [str(c) for c in chars] + [' ']
    return _S['chars']


def _load():
    if 'sess' in _S: return _S
    _chars()
    if not WEB:
        import onnxruntime as ort
        so = ort.SessionOptions(); so.log_severity_level = 3
        _S['sess'] = ort.InferenceSession(os.path.join(D, 'inference.onnx'), so, providers=['CPUExecutionProvider'])
    return _S


def reduce(prob, k=6):
    """(T, C) class probabilities -> what recognise() / candidates() use: best class and its probability per
    step, the step most likely to be a character and its k best non-blank classes"""
    idx = prob.argmax(1).astype(np.int32); conf = prob.max(1).astype(np.float32)
    t = int((1 - prob[:, 0]).argmax()); p = prob[t].copy(); p[0] = 0
    top = np.argsort(-p)[:k]
    return idx, conf, t, top.astype(np.int32), p[top].astype(np.float32)


def _infer(x):
    s = _load()
    if not WEB:
        return reduce(s['sess'].run(None, {s['sess'].get_inputs()[0].name: x})[0][0])
    import _ekweb                                        # browser: answers come from the page (engine/webrt.py)
    x = np.ascontiguousarray(x, np.float32)
    key = hashlib.sha1(x.tobytes()).hexdigest() + 'x%d' % x.shape[3]
    hit = _ekweb.CACHE.get(key)
    if hit is not None: return hit
    return _pending(key, x)


def _pending(key, x):
    """not known yet: queued for the model, an empty line meanwhile (the step runs again)"""
    import _ekweb
    _ekweb.PENDING[key] = x; _S['miss'] = _S.get('miss', 0) + 1
    T = max(1, x.shape[3] // 8)
    return np.zeros(T, np.int32), np.ones(T, np.float32), 0, np.zeros(1, np.int32), np.zeros(1, np.float32)


def _infer_band(gray_band, height):
    """_infer(_input(gray_band, height)); in the browser the answer is looked up by the line image itself
    (a tenth of the bytes of the model input to hash, and no input to build when it is known)"""
    if not WEB: return _infer(_input(gray_band, height))
    import _ekweb
    _load()
    g = np.ascontiguousarray(gray_band)
    key = 'b' + hashlib.sha1(g.tobytes() + repr((g.shape, g.dtype.str, height)).encode()).hexdigest()
    hit = _ekweb.CACHE.get(key)
    if hit is not None: return hit
    return _pending(key, np.ascontiguousarray(_input(gray_band, height), np.float32))


def misses():
    """how many answers were not known yet in this run (browser)"""
    return _S.get('miss', 0)


def _input(gray_band, height):
    h, w = gray_band.shape[:2]
    nw = max(16, int(round(w * height / h)))
    img = cv2.resize(gray_band, (nw, height), interpolation=cv2.INTER_CUBIC)
    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR).astype(np.float32) / 255.0
    return ((img - 0.5) / 0.5).transpose(2, 0, 1)[None]


def recognise(gray_band, height=48):
    """gray line image (white background) -> (text, mean_conf, [(x_center_px_in_band, char, conf)])"""
    chars = _chars()
    h, w = gray_band.shape[:2]
    if h < 4 or w < 4: return '', 0.0, []
    idx, conf, *_ = _infer_band(gray_band, height); T = len(idx)
    out, last = [], 0
    for t, (i, c) in enumerate(zip(idx, conf)):
        if i != 0 and i != last:
            out.append(((t + 0.5) * w / T, chars[i] if i < len(chars) else '', float(c)))
        last = i
    text = ''.join(ch for _, ch, _ in out)
    mc = float(np.mean([c for *_, c in out])) if out else 0.0
    return text, mc, out


def candidates(gray_band, k=6, height=48):
    """single-glyph image -> [(char, prob)] best first, from the most confident CTC step"""
    chars = _chars()
    h, w = gray_band.shape[:2]
    if h < 4 or w < 4: return []
    *_, top, tp = _infer_band(gray_band, height)
    return [(chars[i] if i < len(chars) else '', float(p)) for i, p in zip(top[:k], tp[:k])]
