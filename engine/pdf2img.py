"""PDF pages -> images.   usage: python3 pdf2img.py <pdf> <out_prefix> <dpi> [png|jpg]
Writes <out_prefix>-<n>.png|jpg (n from 1).  Uses poppler's pdftoppm when available, otherwise
PyMuPDF (pip install pymupdf) — so Windows / macOS machines without poppler still work."""
import sys, os, re, shutil, subprocess


def _npages(pdf):
    """page count via poppler's pdfinfo (0 = unknown)"""
    if not shutil.which('pdfinfo'): return 0
    try:
        r = subprocess.run(['pdfinfo', pdf], capture_output=True, text=True, errors='replace')
        m = re.search(r'^Pages:\s+(\d+)', r.stdout, re.M)
        return int(m.group(1)) if r.returncode == 0 and m else 0
    except OSError:
        return 0


def convert(pdf, prefix, dpi, fmt='png', quality=75):
    if shutil.which('pdftoppm'):
        args = ['pdftoppm', '-r', str(dpi)] + (['-png'] if fmt == 'png' else ['-jpeg', '-jpegopt', f'quality={quality}'])
        import par
        n = _npages(pdf); nw = min(n, par.workers())
        if nw > 1:
            # one pdftoppm per page, several at a time: the same files as a single call
            # (pdftoppm numbers and zero-pads the pages by the document's page count either way)
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(nw) as ex:
                rcs = list(ex.map(lambda i: subprocess.run(args + ['-f', str(i), '-l', str(i), pdf, prefix]).returncode, range(1, n + 1)))
            bad = [r for r in rcs if r]
            if bad: raise subprocess.CalledProcessError(bad[0], args + [pdf, prefix])
            return
        subprocess.run(args + [pdf, prefix], check=True); return
    try:
        import pymupdf as fitz
    except ImportError:
      try:
        import fitz
      except ImportError:
        raise SystemExit('PDF 변환 도구 없음: poppler(pdftoppm) 설치 또는 `pip install pymupdf`')
    doc = fitz.open(pdf); w = len(str(len(doc)))
    for i, page in enumerate(doc, 1):
        pix = page.get_pixmap(dpi=int(dpi))
        name = f'{prefix}-{str(i).zfill(w)}.{"png" if fmt == "png" else "jpg"}'
        if fmt == 'png': pix.save(name)
        else: pix.save(name, jpg_quality=quality)


if __name__ == '__main__':
    convert(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else 'png')
