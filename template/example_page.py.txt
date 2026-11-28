# Page 1 example.  Coordinates are scan pixels (see `ek grid`): x 0..1980, y 0..page height.
from build import *
def page():
    s = frame(1, 4, cont="뒷면 계속")                       # border/dividers/footer from the profile
    # title block — compose from primitives (every school's header differs)
    s += rect(130, 140, 1850, 330, 3, track=False) + hline(130, 1850, 250, 3)
    s += label(990, 195, "2026학년도 2학기 기말고사", 50, "ttl2", center=True)
    s += label(990, 290, "과목 ( 수학 )", 44, "ttl2", center=True)
    s += rect(128, 360, 975, 900, 2.5)                    # a passage box
    # s += bogi(x0, y_title, x1, y_bottom, gap=170, tx=title_center_x)   # 〈 보 기 〉 box
    # s += img(1, x0, y0, x1, y1, clean=[(..)])            # picture cropped from the scan
    # s += mask(1, x0, y0, x1, y1)                         # handwriting to ignore
    # s += grid(x0, x1, [y_rows..], cols=[x..])            # 채점 기준 표
    s += place_all(1, W + "/c/p1.txt")
    return s
