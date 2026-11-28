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


KS = 4                                                  # alternatives kept per time step


def reduce(prob, k=6):
    """(T, C) class probabilities -> what recognise() / candidates() use: best class and its probability per
    step, the step most likely to be a character and its k best non-blank classes, and the KS best classes
    of every step with their probabilities (the alternatives a reading is corrected from: ocr.py, lexicon.py)"""
    idx = prob.argmax(1).astype(np.int32); conf = prob.max(1).astype(np.float32)
    t = int((1 - prob[:, 0]).argmax()); p = prob[t].copy(); p[0] = 0
    top = np.argsort(-p)[:k]
    kidx = np.argpartition(-prob, KS, 1)[:, :KS]
    kp = np.take_along_axis(prob, kidx, 1); o = np.argsort(-kp, 1)
    return idx, conf, t, top.astype(np.int32), p[top].astype(np.float32), \
        np.take_along_axis(kidx, o, 1).astype(np.int32), np.take_along_axis(kp, o, 1).astype(np.float32)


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
    return np.zeros(T, np.int32), np.ones(T, np.float32), 0, np.zeros(1, np.int32), np.zeros(1, np.float32), \
        np.zeros((T, KS), np.int32), np.zeros((T, KS), np.float32)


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


def recognise(gray_band, height=48, alts=False):
    """gray line image (white background) -> (text, mean_conf, [(x_center_px_in_band, char, conf)]);
    alts=True: each character also with its alternatives [(char, prob)] best first (the best classes of the
    time steps it was read at, blank and space left out)"""
    chars = _chars()
    h, w = gray_band.shape[:2]
    if h < 4 or w < 4: return '', 0.0, []
    r = _infer_band(gray_band, height); idx, conf = r[0], r[1]; T = len(idx)
    kidx, kp = (r[5], r[6]) if len(r) > 6 else (idx[:, None], conf[:, None])
    out, last = [], 0
    for t, (i, c) in enumerate(zip(idx, conf)):
        if i != 0 and i != last:
            out.append([(t + 0.5) * w / T, chars[i] if i < len(chars) else '', float(c)] + ([{}] if alts else []))
        if alts and i != 0 and out:
            a = out[-1][3]
            for j, q in zip(kidx[t], kp[t]):
                if 0 < j < len(chars) - 1 and q > a.get(chars[j], 0): a[chars[j]] = float(q)
        last = i
    out = [tuple(o[:3]) + ((sorted(o[3].items(), key=lambda q: -q[1]),) if alts else ()) for o in out]
    text = ''.join(o[1] for o in out)
    mc = float(np.mean([o[2] for o in out])) if out else 0.0
    return text, mc, out


def glyphs(gray_band, spans, height=48):
    """a line of separate glyphs -> per x span (band px) of it [(char, prob)] best first: the classes of the
    time step in the span most likely to be a character (blank left out; a lone glyph between white gaps is
    often read as blank by the line decoder, while its class is still the best non-blank one there)"""
    chars = _chars()
    h, w = gray_band.shape[:2]
    if h < 4 or w < 4: return [[] for _ in spans]
    r = _infer_band(gray_band, height); idx = r[0]; T = len(idx)
    if len(r) < 7: return [[] for _ in spans]
    kidx, kp = r[5], r[6]
    nb = 1 - np.where(kidx == 0, kp, 0).sum(1)             # probability of a character at each step
    out = []
    for a, z in spans:
        t0 = max(0, int(a * T / w)); t1 = min(T, max(t0 + 1, int(np.ceil(z * T / w))))
        t = t0 + int(nb[t0:t1].argmax())
        out.append([(chars[j], float(q)) for j, q in zip(kidx[t], kp[t]) if 0 < j < len(chars) - 1])
    return out


def candidates(gray_band, k=6, height=48):
    """single-glyph image -> [(char, prob)] best first, from the most confident CTC step"""
    chars = _chars()
    h, w = gray_band.shape[:2]
    if h < 4 or w < 4: return []
    top, tp = _infer_band(gray_band, height)[3:5]
    return [(chars[i] if i < len(chars) else '', float(p)) for i, p in zip(top[:k], tp[:k])]
