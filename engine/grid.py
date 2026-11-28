"""Overview of straightened pages with a coordinate grid (for picking box/row coordinates)."""
import cv2, numpy as np, os, glob
E = os.environ['EXAM']
for p in sorted(q for q in glob.glob(E + '/scan/wc*.png') if '_raw' not in q):     # not the pre-dewarp copies
    n = os.path.basename(p)[2:-4]; im = cv2.imread(p)
    for x in range(0, im.shape[1], 50):
        c = (0, 0, 255) if x % 500 == 0 else ((255, 120, 120) if x % 100 == 0 else (255, 220, 220))
        cv2.line(im, (x, 0), (x, im.shape[0]), c, 1)
        if x % 100 == 0: cv2.putText(im, str(x), (x + 2, 22), 0, .7, (0, 0, 255), 2)
    for y in range(0, im.shape[0], 50):
        c = (0, 0, 255) if y % 500 == 0 else ((255, 120, 120) if y % 100 == 0 else (255, 220, 220))
        cv2.line(im, (0, y), (im.shape[1], y), c, 1)
        if y % 100 == 0: cv2.putText(im, str(y), (3, y - 3), 0, .7, (0, 0, 255), 2)
    cv2.imwrite(E + f'/grid{n}_top.jpg', cv2.resize(im[0:1450], None, fx=.75, fy=.75), [cv2.IMWRITE_JPEG_QUALITY, 80])
    cv2.imwrite(E + f'/grid{n}_bot.jpg', cv2.resize(im[1350:2800], None, fx=.75, fy=.75), [cv2.IMWRITE_JPEG_QUALITY, 80])
    print(E + f'/grid{n}_top.jpg', E + f'/grid{n}_bot.jpg')
