#!/usr/bin/env bash
# One-time setup per machine: python deps, Playwright + a Chromium-family browser, fonts, KaTeX, OCR.
# Works on Linux, macOS and Windows (Git Bash / WSL).  Fonts are fetched from npm (not committed).
set -e
KIT="$(cd "$(dirname "$0")" && { pwd -W 2>/dev/null || pwd; })"     # native path (C:/… on Git Bash)
PY=python3; command -v python3 >/dev/null 2>&1 && python3 -c "" >/dev/null 2>&1 || PY=python
export PYTHONUTF8=1
$PY -c "import cv2" 2>/dev/null || $PY -m pip install -q opencv-python-headless
$PY -c "import PIL" 2>/dev/null || $PY -m pip install -q pillow
command -v pdftoppm >/dev/null || $PY -c "import fitz" 2>/dev/null || $PY -m pip install -q pymupdf || echo "WARN: PDF 변환: poppler 또는 pymupdf 필요"
command -v node >/dev/null || { echo "Node.js 18+ 가 필요합니다 (https://nodejs.org)"; exit 1; }
# Playwright (driver) — kit-local install unless one is already reachable
node -e "require('$KIT/engine/pw.js')" 2>/dev/null || (cd "$KIT" && npm install --no-save --no-audit --no-fund playwright@1 >/dev/null)
# a Chromium-family browser: installed Chrome/Edge is fine, otherwise Playwright's Chromium
node -e "if(!require('$KIT/engine/chrome.js'))process.exit(1)" 2>/dev/null || (cd "$KIT" && npx --yes playwright install chromium)
mkdir -p "$KIT/vendor"; cd "$KIT/vendor"
fetch() { # npm-package dest-dir
  [ -d "$2" ] && return
  local t; t=$(npm pack "$1" 2>/dev/null | tail -1); mkdir -p "$2.tmp"; tar xzf "$t" -C "$2.tmp"
  mv "$2.tmp/package" "$2"; rmdir "$2.tmp"; rm -f "$t"
}
fetch @noonnu/han-batang hanb          # 함초롬바탕 (본문 기본)
fetch @fontsource/nanum-gothic fgt      # 나눔고딕 (머리글/하단)
fetch @noonnu/hcr-dotum hdot            # 함초롬돋움
fetch @fontsource/nanum-myeongjo fmj    # 나눔명조  (≈ 신명조/바탕/휴먼명조)
fetch @fontsource/noto-serif-kr fnserif # Noto Serif KR (≈ 바탕)
fetch @fontsource/noto-sans-kr fnsans   # Noto Sans KR  (≈ 맑은 고딕/윤고딕)
fetch @fontsource/tinos ftinos          # Tinos  (= Times New Roman 메트릭)
fetch @fontsource/arimo farimo          # Arimo  (= Arial 메트릭)
fetch katex katex                       # 수식 ($...$)
fetch @fontsource/ibm-plex-mono uimono      # UI 고정폭 (편집기)
fetch codemirror@5.65.16 cm                 # UI 편집기
[ -f pretendard/PretendardVariable.woff2 ] || { mkdir -p pretendard && curl -fsSL -o pretendard/PretendardVariable.woff2 \
  https://cdn.jsdelivr.net/npm/pretendard@1.3.9/dist/web/variable/woff2/PretendardVariable.woff2 || echo 'WARN: UI 글꼴(Pretendard) 받기 실패 — 시스템 글꼴 사용'; }
# OCR engine: PaddleOCR PP-OCRv5 Korean recognition model (ONNX, Apache-2.0, ~13 MB) + onnxruntime
$PY -c "import onnxruntime, yaml" 2>/dev/null || $PY -m pip install -q onnxruntime pyyaml || echo "WARN: onnxruntime 설치 실패 — OCR은 tesseract로"
if [ ! -f "$KIT/vendor/ppocr/inference.onnx" ]; then
  mkdir -p "$KIT/vendor/ppocr"; HF=https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx/resolve/main
  (curl -fsSL -o "$KIT/vendor/ppocr/inference.onnx" "$HF/inference.onnx" && curl -fsSL -o "$KIT/vendor/ppocr/inference.yml" "$HF/inference.yml") \
    || { rm -f "$KIT/vendor/ppocr/inference.onnx"; echo "WARN: PP-OCR 모델을 받지 못함 — OCR은 tesseract로"; }
fi
if [ -z "$EK_SKIP_TESSERACT" ] && ! command -v tesseract >/dev/null; then
  case "$(uname -s)" in
    Linux)  (apt-get install -y -qq tesseract-ocr tesseract-ocr-kor >/dev/null 2>&1 || sudo apt-get install -y -qq tesseract-ocr tesseract-ocr-kor >/dev/null 2>&1) || true ;;
    Darwin) command -v brew >/dev/null && brew install tesseract tesseract-lang >/dev/null 2>&1 || true ;;
  esac
  command -v tesseract >/dev/null || echo "WARN: tesseract 없음 — OCR 초안(ek ocr)만 못 씀. Windows: https://github.com/UB-Mannheim/tesseract/wiki (Korean 선택)"
fi
command -v tesseract >/dev/null && { tesseract --list-langs 2>/dev/null | grep -q '^kor$' || echo "WARN: tesseract 한국어(kor) 데이터 없음"; }
node -e "console.log('chrome:', require('$KIT/engine/chrome.js'))"
echo "examkit ready"
