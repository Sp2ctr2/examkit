import cv2, numpy as np, sys
from geom import K, Y0, PW, PH, SH
import os
R = os.environ['EXAM'] + '/scan/'

def orig(n, col=False):
    o = cv2.imread(R + f"{'wc' if col else 'w'}{n}.png", 1 if col else 0)
    return cv2.warpAffine(o, np.float32([[1, 0, 0], [0, K, Y0 - Y0 * K]]), (PW, PH),
                          borderValue=(255, 255, 255) if col else 255)

def overlay(n, x0=0, y0=0, x1=PW, y1=PH, scale=0.5, out=None):
    o = orig(n); m = cv2.resize(cv2.imread(os.environ["EXAM"] + f"/m{n}.png", 0), (PW, PH))
    od = o < 130; md = m < 140
    img = np.full((PH, PW, 3), 255, np.uint8)
    img[od] = (60, 60, 255); img[md] = (255, 90, 0); img[od & md] = (0, 0, 0)
    cv2.imwrite(out or f"ov{n}.png", cv2.resize(img[y0:y1, x0:x1], None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))

def side(n, x0, y0, x1, y1, scale, out):
    o = orig(n, True)[y0:y1, x0:x1]; m = cv2.resize(cv2.imread(os.environ["EXAM"] + f"/m{n}.png"), (PW, PH))[y0:y1, x0:x1]
    cv2.imwrite(out, cv2.resize(np.vstack([m, np.zeros((6, x1 - x0, 3), np.uint8), o]), None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))

if __name__ == "__main__":
    a = sys.argv; n = int(a[1])
    if a[2] == 'side': side(n, *map(int, a[3:7]), float(a[7]), a[8])
    else: overlay(n, *map(int, a[2:6]), scale=float(a[6]), out=a[7])
