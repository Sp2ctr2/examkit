import cv2,numpy as np,sys
import os
R=os.environ['EXAM']+'/scan/'
def segs(n, minlen=250):
    o=cv2.imread(R+f'w{n}.png',0); b=(o<120).astype(np.uint8)
    h=__import__('morph').open_line(b, minlen, 1)
    v=__import__('morph').open_line(b, minlen, 0)
    out=[]
    for m,kind in ((h,'H'),(v,'V')):
        nc,lab,st,_=cv2.connectedComponentsWithStats(m)
        for i in range(1,nc):
            x,y,w,hh,a=st[i]
            out.append((kind,int(x),int(y),int(x+w),int(y+hh)))
    return sorted(out,key=lambda t:(t[0],t[1] if t[0]=='V' else t[2]))
if __name__=='__main__':
    for s in segs(int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv)>2 else 250): print(s)
