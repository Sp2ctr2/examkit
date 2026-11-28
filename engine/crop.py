import cv2,sys
def crop(n,x0,y0,x1,y1,name,s=1.5,src='wc'):
    im=cv2.imread(__import__('os').environ['EXAM']+f'/scan/{src}{n}.png')[y0:y1,x0:x1].copy()
    im=cv2.resize(im,None,fx=s,fy=s)
    for x in range((x0//10+1)*10,x1,10):
        X=int((x-x0)*s)
        if x%50==0: cv2.line(im,(X,0),(X,im.shape[0]),(0,0,255) if x%100==0 else (255,150,150),1)
        if x%100==0: cv2.putText(im,str(x),(X+2,12),0,.4,(0,0,255),1)
    for y in range((y0//10+1)*10,y1,10):
        Y=int((y-y0)*s)
        if y%50==0: cv2.line(im,(0,Y),(im.shape[1],Y),(0,0,255) if y%100==0 else (255,150,150),1)
        if y%100==0: cv2.putText(im,str(y),(2,Y-2),0,.4,(0,0,255),1)
    cv2.imwrite(name,im)
a=sys.argv; crop(int(a[1]),*map(int,a[2:6]),a[6],float(a[7]) if len(a)>7 else 1.5)
