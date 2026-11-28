import cv2,numpy as np
import os
R=os.environ['EXAM']+'/scan/'
_c={}
import json as _json
MASKS={}
_mp=os.environ['EXAM']+'/masks.json'
if os.path.exists(_mp):
    MASKS={int(k):v for k,v in _json.load(open(_mp)).items()}
def apply_masks(img,n,val=0):
    for (a,b_,c,d) in MASKS.get(n,[]): img[int(b_):int(d),int(a):int(c)]=val
    return img
_gray={}; _fut={}
def _read(n):
    if n not in _gray: _gray[n]=cv2.imread(R+f'w{n}.png',0)
    return _gray[n]
def gray(n):
    """the straightened scan w{n}.png in grayscale, read once per process (shared: do not modify it in place)"""
    f=_fut.get(n)
    if f is not None:
        try: f.result()
        except Exception: pass
    return _read(n)
def _ink(n):
    import memo
    return memo.cached('ink', R+f'w{n}.png', lambda: _ink0(n))
def _ink0(n):
    o=_read(n); b=(o<110).astype(np.uint8)
    v=__import__('morph').open_line(b, 34, 0)
    h=__import__('morph').open_line(b, 120, 1)
    t=(b&(1-cv2.dilate(h|v,np.ones((9,9),np.uint8)))).astype(np.uint8)
    nc,lab,st,_=cv2.connectedComponentsWithStats(t)
    small=st[:,4]<6; small[0]=False; t[small[lab]]=0
    return t
def ink(n):
    if n not in _c:
        f=_fut.get(n); t=None
        if f is not None:
            try: t=f.result()
            except Exception: t=None          # failed in the background: redo here (raises the real error)
        _c[n]=t if t is not None else _ink(n)
    return _c[n]
def prefetch(ns):
    """start reading + analysing the scans of pages ns in background threads (OpenCV runs outside the GIL)"""
    ns=[n for n in ns if n not in _c and n not in _fut and os.path.exists(R+f'w{n}.png')]
    if not ns: return
    import par
    if par.workers()<2: return                # one at a time (EK_JOBS=1, the browser): read when needed
    from concurrent.futures import ThreadPoolExecutor
    ex=ThreadPoolExecutor(min(len(ns),par.workers()))
    for n in ns: _fut[n]=ex.submit(_ink,n)
    ex.shutdown(wait=False)
def rows(n,x0,x1,y0,y1,thr=6,minh=11,split=False):
    t=apply_masks(ink(n).copy(),n)[:,x0:x1]
    p=np.convolve(t.sum(1).astype(float),np.ones(5)/5,'same')
    out=[];inr=False
    for y in range(y0,y1):
        if p[y]>thr and not inr: inr=True; s=y
        if p[y]<=thr and inr:
            inr=False
            if y-s>=minh: out.append((s,y))
    res=[]
    for a,c in out:
        col=(t[a:c].sum(0)>1).astype(np.int32)
        cs=np.where(col)[0]
        l=cs[0]
        # right: last ink, dropping trailing narrow blobs separated by a gap (pencil marks)
        segs=[];s0=cs[0];pv=cs[0]
        for x in cs[1:]:
            if x-pv>18: segs.append([s0,pv]); s0=x
            pv=x
        segs.append([s0,pv])
        while len(segs)>1 and segs[-1][1]-segs[-1][0]<14 and segs[-1][0]-segs[-2][1]>22: segs.pop()
        rr=segs[-1][1]
        res.append(dict(y=(a+c)/2,top=a,bot=c,l=int(l+x0),r=int(rr+x0)))
    return merge_split(split_tall(res,t,x0,p) if split else res)

def split_tall(res,t,x0,p):
    """a row much taller than the line height holds several lines that touch (text beside a picture, lines
    of two columns read as one): cut it at clear blank minima of the projection"""
    if len(res)<3: return res
    hs=[r['bot']-r['top'] for r in res]; med=float(np.median(hs))
    out=[]
    for r in res:
        a,c=r['top'],r['bot']
        if c-a<1.75*med: out.append(r); continue
        seg=p[a:c]; mx=float(seg.max()) or 1.0; cuts=[]; lo=int(0.55*med)
        y=a+lo
        while y<c-lo:
            w=p[y-3:y+4]
            if p[y]<=0.12*mx and p[y]==w.min() and (not cuts or y-cuts[-1]>=0.7*med): cuts.append(y); y+=int(0.6*med)
            else: y+=1
        if not cuts: out.append(r); continue
        for s_,e_ in zip([a]+cuts,cuts+[c]):
            sub=t[s_:e_]; cs=np.where(sub.sum(0)>1)[0]
            if e_-s_<0.45*med or not len(cs): continue
            out.append(dict(y=(s_+e_)/2,top=s_,bot=e_,l=int(cs[0]+x0),r=int(cs[-1]+x0)))
    return out

def merge_split(res):
    """re-join a line that a tall formula split in two (numerator / denominator halves):
    touching rows (gap <= 2px), both clearly shorter than a text line, merged height still normal"""
    if len(res) < 3: return res
    med = float(np.median([r['bot'] - r['top'] for r in res])); out = [res[0]]
    for r in res[1:]:
        p = out[-1]
        if (r['top'] - p['bot'] <= 2 and p['bot'] - p['top'] < 0.8 * med and r['bot'] - r['top'] < 0.8 * med
                and r['bot'] - p['top'] <= 1.7 * med):
            out[-1] = dict(y=(p['top'] + r['bot']) / 2, top=p['top'], bot=r['bot'], l=min(p['l'], r['l']), r=max(p['r'], r['r']))
            MERGES.append((p['top'], r['bot']))
        else: out.append(r)
    return out
MERGES = []

def segments(n,y,x0,x1,gap=36,half=15):
    """ink segments (x ranges) on the text row centred at y, separated by gaps > gap"""
    t=apply_masks(ink(n).copy(),n)[int(y-half):int(y+half),x0:x1]
    cs=np.where(t.sum(0)>0)[0]
    if not len(cs): return []
    out=[];s=cs[0];p=cs[0]
    for x in cs[1:]:
        if x-p>gap: out.append((s+x0,p+x0)); s=x
        p=x
    out.append((s+x0,p+x0)); return out
