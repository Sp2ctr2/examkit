"""Korean/English line recogniser: PaddleOCR PP-OCRv5 (korean, mobile) recognition model in ONNX.

The model (Apache-2.0, PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx on Hugging Face) is fetched by
`ek setup` into vendor/ppocr/.  It reads one text line image -> string + per-character confidence
and per-character x positions (from the CTC time steps), which ocr.py uses for word spacing.
"""
import os, re, numpy as np, cv2

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.environ.get('PPOCR_DIR') or os.path.join(KIT, 'vendor', 'ppocr')
_S = {}


def available():
    return os.path.exists(os.path.join(D, 'inference.onnx')) and os.path.exists(os.path.join(D, 'inference.yml'))


def _load():
    if 'sess' in _S: return _S
    import onnxruntime as ort, yaml
    so = ort.SessionOptions(); so.log_severity_level = 3
    _S['sess'] = ort.InferenceSession(os.path.join(D, 'inference.onnx'), so, providers=['CPUExecutionProvider'])
    y = yaml.safe_load(open(os.path.join(D, 'inference.yml'), encoding='utf-8'))
    chars = y['PostProcess']['character_dict']
    _S['chars'] = ['<blank>'] + [str(c) for c in chars] + [' ']
    return _S


def recognise(gray_band, height=48):
    """gray line image (white background) -> (text, mean_conf, [(x_center_px_in_band, char, conf)])"""
    s = _load()
    h, w = gray_band.shape[:2]
    if h < 4 or w < 4: return '', 0.0, []
    nw = max(16, int(round(w * height / h)))
    img = cv2.resize(gray_band, (nw, height), interpolation=cv2.INTER_CUBIC)
    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR).astype(np.float32) / 255.0
    x = ((img - 0.5) / 0.5).transpose(2, 0, 1)[None]
    prob = s['sess'].run(None, {s['sess'].get_inputs()[0].name: x})[0][0]      # (T, C)
    idx = prob.argmax(1); conf = prob.max(1); T = len(idx)
    out, last = [], 0
    for t, (i, c) in enumerate(zip(idx, conf)):
        if i != 0 and i != last:
            out.append(((t + 0.5) * w / T, s['chars'][i] if i < len(s['chars']) else '', float(c)))
        last = i
    text = ''.join(ch for _, ch, _ in out)
    mc = float(np.mean([c for *_, c in out])) if out else 0.0
    return text, mc, out


def candidates(gray_band, k=6, height=48):
    """single-glyph image -> [(char, prob)] best first, from the most confident CTC step"""
    s = _load()
    h, w = gray_band.shape[:2]
    if h < 4 or w < 4: return []
    nw = max(16, int(round(w * height / h)))
    img = cv2.resize(gray_band, (nw, height), interpolation=cv2.INTER_CUBIC)
    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR).astype(np.float32) / 255.0
    x = ((img - 0.5) / 0.5).transpose(2, 0, 1)[None]
    prob = s['sess'].run(None, {s['sess'].get_inputs()[0].name: x})[0][0]
    nb = 1 - prob[:, 0]                                  # chance that this step is a character, not blank
    t = int(nb.argmax()); p = prob[t].copy(); p[0] = 0
    idx = np.argsort(-p)[:k]
    return [(s['chars'][i] if i < len(s['chars']) else '', float(p[i])) for i in idx]
