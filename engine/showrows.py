import sys
from rowdet import rows
n=int(sys.argv[1]); x0,x1,y0,y1=map(int,sys.argv[2:6])
rs=rows(n,x0,x1,y0,y1)
print(len(rs)); print(' '.join(f'{i}:{int(r["y"])}:{r["l"]}-{r["r"]}' for i,r in enumerate(rs)))
