"""Zoomed views around given scan points (fine 10px grid) to read box corners.
usage: ek pts <dir> n out.png x,y x,y ..."""
import cv2, numpy as np, os, sys
E = os.environ['EXAM']; n = int(sys.argv[1]); out = sys.argv[2]
im = cv2.imread(E + f'/scan/wc{n}.png'); tiles = []
for p in sys.argv[3:]:
    x, y = map(int, p.split(',')); x0, y0 = max(0, x - 60), max(0, y - 60)
    c = im[y0:y0 + 120, x0:x0 + 120].copy(); c = cv2.resize(c, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    for gx in range((x0 // 10 + 1) * 10, x0 + 120, 10):
        cv2.line(c, ((gx - x0) * 2, 0), ((gx - x0) * 2, 240), (0, 0, 255) if gx % 50 == 0 else (255, 200, 200), 1)
    for gy in range((y0 // 10 + 1) * 10, y0 + 120, 10):
        cv2.line(c, (0, (gy - y0) * 2), (240, (gy - y0) * 2), (0, 0, 255) if gy % 50 == 0 else (255, 200, 200), 1)
    cv2.putText(c, f'{x0},{y0}', (2, 12), 0, .4, (0, 140, 0), 1)
    c = np.pad(c, ((0, 240 - c.shape[0]), (0, 240 - c.shape[1]), (0, 0)), constant_values=255); tiles.append(c)
rows = [np.hstack(tiles[i:i + 6] + [np.full((240, 240, 3), 255, np.uint8)] * (6 - len(tiles[i:i + 6]))) for i in range(0, len(tiles), 6)]
cv2.imwrite(out, np.vstack(rows))
