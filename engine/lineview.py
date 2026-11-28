import cv2,numpy as np,json,sys
import os
from geom import K, Y0, PW, PH, SH
E=os.environ['EXAM']; R=E+'/scan/'
meta=json.load(open(E+'/meta.json'))
rows=[]
for key in sys.argv[2:]:
    mt=meta[key]; n=mt['n']; y=mt['y']
    o=cv2.imread(R+f'wc{n}.png')[int(y-20):int(y+20),int(mt['x0'])-10:int(mt['x1'])+15]
    m=cv2.resize(cv2.imread(E+f'/m{n}.png'),(PW,PH)); ys=Y0+(y-Y0)*K
    mm=m[int(ys-20*K):int(ys+20*K),int(mt['x0'])-10:int(mt['x1'])+15]; mm=cv2.resize(mm,(o.shape[1],o.shape[0]))
    lab=np.full((14,o.shape[1],3),255,np.uint8); cv2.putText(lab,key,(2,12),0,.4,(0,0,255),1)
    rows+= [lab,mm,o]
W=max(r.shape[1] for r in rows)
cv2.imwrite(sys.argv[1],np.vstack([np.pad(r,((0,0),(0,W-r.shape[1]),(0,0)),constant_values=255) for r in rows]))
