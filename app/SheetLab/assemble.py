import sys
from pathlib import Path
if not __package__:sys.path.append(str(Path(__file__).resolve().parent.parent))
from language import tr,EN,LANG,adapt_voice
"""Offline 4 x 2 parts sheet fitting. Coordinates are in one Natural tile."""
import json
from pathlib import Path
import cv2 as cv
import numpy as np
from PIL import Image
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
from parts_sheet import PartsSheet, offset10
from SheetLab.motion import read_motion, write_sheet
if __package__:
    from .alignment import degrid, refine, resolve_overlap, fit_eyes, pair_spacing, pair_geometry
    from . import unified
else:
    from alignment import degrid, refine, resolve_overlap, fit_eyes, pair_spacing, pair_geometry
    import unified

META = 'apets.parts.v1'
LAYERS = ('accessory','head','body')
DETAILS = ('eyes','mouth','brows')
LABEL = dict(accessory=tr('装飾','Accessory'), head=tr('顔の土台','Face base'), body=tr('体','Body'), eyes=tr('目','Eyes'), mouth=tr('口','Mouth'), brows=tr('眉','Brows'))
MOODS = (tr('通常','Neutral'),tr('喜','Joy'),tr('怒','Anger'),tr('哀','Sad'),tr('驚','Surprise'),tr('眠','Sleepy'),tr('つままれ','Grabbed'))
FACINGS = ('front','right','left')
cv.setNumThreads(2)


def as_image(a):
    a = np.ascontiguousarray(a)
    return QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format.Format_RGBA8888).copy()


def array(image):
    q = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(q.constBits(),np.uint8).reshape(q.height(),q.width(),4).copy()


def row_split(a):
    """Some wide exports keep square top cells and compress only the lower row."""
    h,w=a.shape[:2]
    mid=h//2
    side=round(w/4)
    if side<=mid or side>=h:
        return mid
    ink=a[:,:,3]>32
    # Only move the boundary when both standing sprites cross the midpoint,
    # a clear gutter separates them from the bottom row and all cuts are safe.
    if not all(ink[mid,i*side:(i+1)*side].sum()>side*.02 for i in (0,1)):
        return mid
    occupied=ink.any(axis=1)
    start=max(mid+1,round(side*.90))
    gaps=np.flatnonzero(~occupied[start:side+1])+start
    if not len(gaps):
        return mid
    end=int(gaps[-1])
    start=int(np.flatnonzero(occupied[:end])[-1])+1
    if end-start<max(2,side//200):
        return mid
    split=(start+end+1)//2
    face=ink[:,0:round(w*.75)]
    cuts=[round(split+(h-split)*i/3) for i in range(4)]
    if any(face[y-1:y+2].any() for y in cuts[1:-1]):
        return mid
    if all(face[u:v].any() for u,v in zip(cuts,cuts[1:])) and ink[split:,round(w*.75):].any():
        return split
    return mid


def pad_grid(a):
    """Centre each sprite in a square without stretching its painted pixels."""
    h,w=a.shape[:2]
    split=row_split(a)
    # A multiple of three keeps the expression grid exact even for odd inputs.
    s=3*max((w+11)//12,(max(split,h-split)+2)//3)
    out=np.zeros((2*s,4*s,4),np.uint8)
    for row in range(2):
        for col in range(4):
            n=3 if row==1 and col<3 else 1
            step=s//n
            for j in range(n):
                y0,y1=(round(split+(j+i)*(h-split)/n) for i in (0,1)) if row else (0,split)
                for k in range(n):
                    x0,x1=(round((col*n+k+i)*w/(4*n)) for i in (0,1))
                    x=col*s+k*step+(step-(x1-x0))//2
                    y=row*s+j*step+(step-(y1-y0))//2
                    out[y:y+y1-y0,x:x+x1-x0]=a[y0:y1,x0:x1]
    return out


def read(path):
    with Image.open(path) as im:
        w,h = im.size
        if im.format not in ('PNG','JPEG','WEBP') or not 512<=w<=6144 or h>3072 or not 1.6<=w/h<=2.5:
            raise ValueError(tr(f'画像は{w}×{h}pxです。4列×2行のシートを指定してください（推奨2816×1408px、幅512〜6144px、高さ3072px以下）。',f'Image {w}×{h} px. Use 4 columns × 2 rows (2816 × 1408 recommended).'))
        s=round(w/4)
        meta=im.info.get(META)
        if meta is not None and (w!=4*s or h!=2*s):
            raise ValueError(tr('保存済みシートのサイズが変わっています。','Saved sheet dimensions changed.'))
        im=im.convert('RGBA')
        pad=abs(w/h-2)>.04
        if not pad and im.size!=(s*4,s*2):
            im=im.resize((s*4,s*2),Image.Resampling.LANCZOS)
        a=np.array(im)
    if meta is not None:
        return a,json.loads(meta),tr('配置済み','Placed')
    # Transparent input is already keyed. Decide chroma from several blank margins.
    sample=a[::max(1,s//80),::max(1,s//80)].reshape(-1,4).astype(np.int16)
    def raw(kind):
        if pad:
            return pad_grid(a),None,tr(f'{kind}・余白補正 {w}×{h}',f'{kind} · Margins {w}×{h}')
        return a,None,kind
    if np.mean(sample[:,3]<30)>.25:
        return raw(tr('透過','Transparent'))
    keys={tr('緑背景','Green'):(1,), tr('青背景','Blue'):(2,), tr('マゼンタ背景','Magenta'):(0,2)}
    def coverage(channels):
        return np.mean(key_excess(sample,channels)>120)
    kind=max(keys,key=lambda k: coverage(keys[k]))
    channels=keys[kind]
    if coverage(channels)<.35:
        raise ValueError(tr('背景を判別できません。緑・青・マゼンタの単色背景または透過PNGを使ってください。','Use a transparent PNG or solid green, blue or magenta.'))
    remove_background(a,channels)
    return raw(kind)


def key_levels(rgb,channels):
    """Magenta requires BOTH red and blue to dominate green."""
    r,g,b=(rgb[...,i] for i in range(3))
    if channels==(0,2):
        return np.minimum(r,b),g
    c=channels[0]
    return rgb[...,c],np.maximum(r,rgb[...,3-c])


def key_excess(rgb,channels):
    strength,other=key_levels(rgb,channels)
    return strength.astype(np.int16)-other


def remove_background(a,channels):
    """Key in bands to limit peak memory at high resolutions."""
    s=len(a)//2
    radius=3
    kernel=np.ones((2*radius+1,)*2,np.uint8)
    # Sample the border, since the middle of tile 4 can be occupied.
    clean_margin=np.mean(key_excess(a[:s:4,3*s:3*s+max(2,s//40)],channels)>180)>.94
    # Compute the protection mask before despilling RGB in-place. A JPEG can
    # have red > 25 on a blue screen. Never protect such near-key pixels.
    interior=None
    if clean_margin:
        interior=np.empty(a.shape[:2],np.uint8)
        for y in range(0,len(a),128):
            strength,other=key_levels(a[y:y+128],channels)
            interior[y:y+128]=(other>=25)|(strength<140)
        cv.erode(interior,kernel,dst=interior)
    for y in range(0,len(a),128):
        band=a[y:y+128]
        excess=key_excess(band,channels)
        low=np.minimum(np.minimum(band[:,:,0],band[:,:,1]),band[:,:,2])
        solid=(low>=48)&(np.arange(y,y+len(band))[:,None]<s)
        if interior is not None: solid|=interior[y:y+128]>0
        solid&=excess<=180
        alpha=np.where(solid,255,np.clip((200-excess)*1.5,0,255))
        band[:,:,3]=np.minimum(band[:,:,3],alpha)
        # Remove only the shared excess of the two magenta channels. Retain
        # the difference between red and blue along pink and violet edges.
        spill=np.where((excess>30)&~solid,excess-14,0).astype(np.uint8)
        for c in channels:
            band[:,:,c]-=spill
    # Keyed JPEG antialiasing around lashes can retain a visible green rim.
    # Restrict cleanup to the outer two pixels of the eye and mouth drawings.
    if channels==(1,):
        # A narrow gap between curls can pick up enough JPEG colour from the
        # hair to pass the interior test. Only clean near transparent edges.
        upper=a[:s]
        r,g,b,alpha=upper.transpose(2,0,1)
        border=cv.erode(alpha,kernel)<70
        excess=key_excess(upper,channels)
        fringe=border & (excess>55)
        alpha[fringe]=np.minimum(alpha[fringe],np.clip((150-excess[fringe])*2,0,255))
        np.minimum(g,np.maximum(r,b),out=g,where=fringe)
        features=a[s:,:2*s]
        r,g,b,alpha=features.transpose(2,0,1)
        edge=cv.erode(alpha,np.ones((5,5),np.uint8))<90
        np.minimum(g,np.maximum(r,b),out=g,where=edge)


def box(a, rect, label, part=None):
    x,y,w,h=rect
    alpha=a[y:y+h,x:x+w,3]
    m=(alpha>105).astype(np.uint8)
    # Ignore small isolated specks left by JPEG chroma subsampling.
    _,_,stats,_=cv.connectedComponentsWithStats(m)
    keep=[(l,t,r,b,n) for l,t,r,b,n in stats[1:] if n>=max(2,w*h*.000035)]
    if not keep:
        if part=='accessory':
            # An undecorated character keeps the original transparent tile.
            return rect
        raise ValueError(label+tr(' が空です。パーツの並びを確認してください。',' is empty. Check the layout.'))
    if part=='eyes':
        # A detached eyebrow above an eye must not travel with the eyelid.
        main=max(keep,key=lambda b:b[4])
        keep=[b for b in keep if b[1]+b[3]>=main[1]+main[3]*.22]
    if part=='brows':
        top=min(b[1] for b in keep if b[4]>max(b[4] for b in keep)*.1)
        keep=[b for b in keep if b[1]<top+h*.11]
    l=max(0,min(b[0] for b in keep)-1)
    t=max(0,min(b[1] for b in keep)-1)
    r=min(w,max(b[0]+b[2] for b in keep)+1)
    b=min(h,max(b[1]+b[3] for b in keep)+1)
    return list(map(int,(x+l,y+t,r-l,b-t)))


def crop(a,rect):
    x,y,w,h=rect
    return a[y:y+h,x:x+w]


def centered(cx,cy,w,h):
    w,h=max(1,round(w)),max(1,round(h))
    return [round(cx-w/2),round(cy-h/2),w,h]


def features(a):
    gray=cv.cvtColor(a,cv.COLOR_RGBA2GRAY).astype(np.float32)
    gray=(gray-210)*(a[:,:,3].astype(np.float32)/255)+210
    return np.minimum(200,cv.magnitude(cv.Sobel(gray,cv.CV_32F,1,0),cv.Sobel(gray,cv.CV_32F,0,1)))


def match(ref,part,kind,extent):
    """Scale-space edge search, coarse then fine. Constrain by crown or feet."""
    s=ref.shape[0]
    nx,ny,nw,nh=extent
    h,w=part.shape[:2]
    best=guess=None
    # Explicitly include identity, common when all source tiles already share a grid.
    for size in (180,min(420,s)):
        ratio=size/s
        target=features(cv.resize(ref,(size,size),interpolation=cv.INTER_AREA))
        if guess is None:
            maximum=min(nw*1.12/w,nh*(.79 if kind=='head' else .75)/h, s/w,s/h)
            minimum=nh*(.32 if kind=='head' else .24)/h
            scales=list(np.linspace(min(minimum,maximum),maximum,22))+[1.]
        else:
            scales=list(np.linspace(guess*.94,guess*1.06,13))+[guess,1.]
        best=None
        for k in scales:
            tw,th=round(w*k*ratio),round(h*k*ratio)
            if min(tw,th)<6 or max(tw,th)>size: continue
            tpl=features(cv.resize(part,(tw,th),interpolation=cv.INTER_AREA))
            x0=max(0,round((nx+.5*nw-.18*nh)*ratio-tw*.5))
            x1=min(size-tw,round((nx+.5*nw+.18*nh)*ratio-tw*.5))
            y0=ny*ratio if kind=='head' else (ny+nh)*ratio-th
            low=max(0,round(y0-.04*size))
            high=min(size-th,round(y0+.06*size))
            if x0>x1 or low>high: continue
            scores=cv.matchTemplate(target[low:high+th,x0:x1+tw],tpl,cv.TM_CCORR_NORMED)
            _,score,_,(x,y)=cv.minMaxLoc(scores)
            if best is None or score>best[0]:
                best=(score,[round((x+x0)/ratio),round((y+low)/ratio),round(w*k),round(h*k)],k)
        if not best: raise ValueError(LABEL[kind]+tr('を通常絵に合わせられません。',' cannot match the original.'))
        guess=best[2]
    return best[1],best[0]


def facial_landmarks(ref,blank,head):
    """Look for paired dark marks present only on Natural, within the head."""
    x,y,w,h=head
    art=cv.resize(blank,(w,h))
    original=ref[y:y+h,x:x+w]
    if original.shape!=art.shape: raise ValueError(tr('頭の位置が画面からはみ出しています。','Head extends beyond the frame.'))
    base=cv.cvtColor(art,cv.COLOR_RGBA2GRAY).astype(np.int16)
    gray=cv.cvtColor(original,cv.COLOR_RGBA2GRAY)
    region=(art[:,:,3]>190)&(base>155)&(original[:,:,3]>150)
    mask=region&(base-gray>52)&(gray<172)
    mask[:round(h*.36)]=False
    mask[round(h*.91):]=False
    n=max(3,round(h*.006)*2+1)
    thick=cv.morphologyEx(mask.astype(np.uint8),cv.MORPH_OPEN,cv.getStructuringElement(cv.MORPH_ELLIPSE,(n,n)))
    blocks=cv.morphologyEx(thick,cv.MORPH_CLOSE,np.ones((n,n),np.uint8))
    _,_,st,_=cv.connectedComponentsWithStats(blocks)
    candidates=[]
    for l,t,r,b,area in st[1:].tolist():
        if .05*w<r<.31*w and .05*h<b<.31*h and .5*h<t+b/2<.86*h and area>.0015*w*h:
            candidates.append((l+r/2,t+b/2,r,b,area))
    pairs=[]
    for l in candidates:
        for r in candidates:
            d=r[0]-l[0]
            if .13*w<d<.51*w and abs(l[1]-r[1])<h*.10 and abs((r[0]+l[0])*.5-w*.5)<.23*w:
                score=min(l[4],r[4])/(1+abs(r[1]-l[1])*8/h)
                pairs.append((score,l,r))
    if pairs:
        _,l,r=max(pairs)
        cx,cy=(l[0]+r[0])/2,(l[1]+r[1])/2
        ew=r[0]-l[0]+(l[2]+r[2])*.5
        eh=(l[3]+r[3])*.5
    else:
        cx,cy,ew,eh=w*.5,h*.67,w*.46,h*.16
    # Search for mouth marks on the blank cheek area only. Collar/under-hair
    # edges at the chin otherwise win against a fine two-stroke smile.
    choices=[]
    skin=(art[:,:,0].astype(np.int16)+6>=art[:,:,1])&(base>=175)&region
    safe=cv.erode(skin.astype(np.uint8),np.ones((n,n),np.uint8))
    ink=safe & ((base-gray>32)&(gray<186)).astype(np.uint8)
    joined=cv.morphologyEx(ink,cv.MORPH_CLOSE,np.ones((1,max(3,round(.025*w))),np.uint8))
    for l,t,r,b,area in cv.connectedComponentsWithStats(joined)[2][1:].tolist():
        mx,my=l+r/2,t+b/2
        if (.012*w<r<.21*w and b<h*.12 and abs(mx-cx)<.092*w
                and .085*h<my-cy<.25*h and my<h*.94):
            choices.append((area/(1+abs(mx-cx)+abs(my-cy-h*.17)),mx,my))
    _,mx,my=max(choices,default=(0,cx,cy+h*.16))
    return (x+cx,y+cy,ew,eh,x+mx,y+my),bool(pairs)


def fit(a,whole=False,green_key=False):
    s=a.shape[0]//2
    ref=a[:s,:s]
    extent=box(a,[0,0,s,s],tr('通常絵','Original'))
    box(a,[3*s,s,s,s],tr('つままれ','Grabbed'))
    pieces={}
    notes=[]
    for col,name in enumerate(LAYERS,1):
        if whole and name=='body':
            src=box(a,[3*s,0,s,s],tr('前面装飾','Front layer'),'accessory')
            dest=[src[0]-3*s,*src[1:]]
            if np.any(crop(a,src)[:,:,3]>105):
                placement,support=refine(ref,crop(a,src),dest,dest)
                if support>.36: dest=placement
                else: notes.append(tr('前面装飾の位置','Front layer position'))
            pieces[name]=[src,dest]
            continue
        src=box(a,[col*s,0,s,s],LABEL[name],name)
        if src[2]*src[3]<.012*s*s and not (whole and name=='accessory'):
            raise ValueError(LABEL[name]+tr('が小さすぎます。',' is too small.'))
        pieces[name]=[src,[src[0]-col*s,src[1],*src[2:]]]
    if whole:
        dst,quality=unified.place_base(ref,a[:s,2*s:3*s],pieces['head'][1],extent)
        pieces['head'][1]=dst
        if quality<.45: notes.append(tr('全身Baseの位置','Base position'))
    for name in (() if whole else ('body','head')):
        src=pieces[name][0]
        dest,score=match(ref,crop(a,src),name,extent)
        same=pieces[name][1]
        dest,support=refine(ref,crop(a,src),dest,same)
        pieces[name][1]=dest
        if score<.47 or support<.40: notes.append(LABEL[name]+tr('の位置',' position'))
    hx,hy,hw,hh=pieces['head'][1]
    bx,by,bw,bh=pieces['body'][1]
    nx,ny,nw,nh=extent
    # Use the native position for fine wires already aligned to the reference.
    dest=pieces['accessory'][1]
    if dest==[0,0,s,s] and not np.any(a[:s,s:2*s,3]>105):
        notes.append(tr('背面装飾なし（空欄）','No back layer'))
    elif whole:
        part=crop(a,pieces['accessory'][0])
        placement,support=refine(ref,part,dest,dest)
        if support>.36: pieces['accessory'][1]=placement
        else: notes.append(tr('背面装飾の位置','Back layer position'))
    else:
        part=crop(a,pieces['accessory'][0])
        aw=min(nw*.86,bw*1.13)
        ah=min(bh*.59,aw*dest[3]/dest[2])
        pack=centered(bx+bw*.5,by+bh*.30,aw,ah)
        wide=centered(nx+nw/2,ny+nh*.59,nw,min(nh*.65,nw*dest[3]/dest[2]))
        placement,support=refine(ref,part,dest,dest,[pack,wide])
        if support<.22:
            notes.append(tr('装飾の位置','Accessory position'))
            if dest[2]<.87*nw and np.mean(part[:,:,3]>127)>.35: placement=pack
            else: placement=dest
        pieces['accessory'][1]=placement
    base=np.zeros_like(ref)
    crop(base,pieces['head'][1])[:]=cv.resize(crop(a,pieces['head'][0]),(hw,hh))
    framed=False
    residual_mouth=False
    contrast=None
    nose=None
    if whole:
        points,found=unified.landmarks(ref,base,pieces['head'][1])
        if not found or not points[-1]:
            contrast=unified.contrast_face(ref,base,pieces['head'][1])
            if contrast and not found:
                points,found=contrast,True
                notes.append(tr('顔の差分から目と口を推定','Eyes and mouth estimated from the reference'))
                # A central mark missing from Base is safe to transfer only
                # for a pixel-aligned, unscaled copy of the reference.
                src,dst=pieces['head']
                if src[2:]==dst[2:] and unified.restore_center_mark(ref,base,points):
                    crop(a,src)[:]=crop(base,dst)
                    notes.append(tr('鼻まわりを元絵から復元','Nose restored'))
        cx,cy,ew,eh,slope,mx,my,mw=points
        if found:
            residual_mouth=unified.mouth_on_base(ref,base,points)
            if residual_mouth:
                notes.insert(0,tr('口が二重なら、Geminiで全身Baseの口を消して再生成してください','Double mouth? Ask Gemini to remove the mouth from the base.'))
            bridge=base[int(cy):int(cy+.20*ew),max(0,int(cx-.08*ew)):int(cx+.08*ew)]
            framed=bool(bridge.size and np.mean((bridge[:,:,:3].max(axis=2)<120)&(bridge[:,:,3]>150))>.10)
        duplicates=[]
        for col,key,label in ((1,'accessory',tr('背面装飾','Back layer')),(3,'body',tr('前面装飾','Front layer'))):
            src,dst=pieces[key]
            if not unified.repeated_decoration(crop(ref,dst),crop(base,dst),crop(a,src)): continue
            a[:s,col*s:(col+1)*s]=0
            pieces[key]=[[col*s,0,s,s],[0,0,s,s]]
            if label+tr('の位置',' position') in notes: notes.remove(label+tr('の位置',' position'))
            duplicates.append(label)
        if duplicates:
            notes.append(tr('・',' · ').join(duplicates)+tr('は重複のため固定',' fixed to prevent duplicates'))
    else:
        points,found=facial_landmarks(ref,crop(a,pieces['head'][0]),pieces['head'][1])
        cx,cy,ew,eh,mx,my=points
    if not found: notes.append(tr('目・眉・口の位置','Face positions'))
    if abs(cx-(hx+hw/2))>.09*hw: notes.append(tr('元絵の向き','Orientation'))
    # The accessory tile may contain detached props in addition to the back layer.
    stats=cv.connectedComponentsWithStats((crop(a,pieces['accessory'][0])[:,:,3]>127).astype(np.uint8))[2]
    if sum(z[4]>s*s*.002 for z in stats[1:])>=3: notes.append(tr('装飾と体の重なり','Accessory overlap'))
    eye_gap=None
    for col,name in enumerate(DETAILS):
        crops=[]
        substituted=False
        for i in range(6 if name=='brows' else 7):
            row,c=divmod(i,3)
            r=[round(s*v/3) for v in range(4)]
            rect=[s*col+r[c],s+r[row],r[c+1]-r[c],r[row+1]-r[row]]
            desc=LABEL[name]+tr('・',' · ')+(MOODS[i] if i<6 else (tr('閉じ目','Closed eyes') if name=='eyes' else tr('開き口','Open mouth')))
            # Recover a single missing mood from the same character. Do not
            # mask missing Natural, blink, speech or a malformed entire row.
            if whole and 1<=i<=5 and not substituted and not np.any(crop(a,rect)[:,:,3]>75):
                normal=crop(a,crops[0])
                h,w=normal.shape[:2]
                if w<=rect[2] and h<=rect[3]:
                    src=[rect[0]+(rect[2]-w)//2,rect[1]+(rect[3]-h)//2,w,h]
                    crop(a,src)[:]=normal
                    crops.append(src)
                    notes.append(desc+tr('が空のため通常の',' missing. Using neutral ')+LABEL[name]+tr('で代用',' used instead'))
                    substituted=True
                    continue
            if whole and name!='mouth':
                tile=crop(a,rect)
                if name=='eyes' and i in (1,6) and unified.clean_closed_eyes(tile):
                    if green_key:
                        # The former cheek boundary is now an exposed lid edge.
                        red,green,blue,_=tile.transpose(2,0,1)
                        np.minimum(green,cv.addWeighted(red,.5,blue,.5,0),out=green)
                    notes.append(desc+tr('の頬を除去',' blush removed'))
                tilt=unified.tidy_pair(tile,name,notes,desc,framed)
                if tilt is not None and found:
                    unified.orient(tile,np.degrees(np.arctan(tilt)-np.arctan(slope)))
            crops.append(box(a,rect,desc,None if whole else name))
        if name=='mouth' and contrast and not residual_mouth:
            nose=unified.shared_nose(base,contrast,[crop(a,r) for r in crops])
            if nose:
                mx,my,mw=contrast[-3:]
                notes.append(tr('口に重複した鼻を全身Baseに固定','Nose moved to the base'))
        if name=='mouth' and whole and found and not mw and not residual_mouth:
            match_pos=unified.mouth_from_difference(ref,base,crop(a,crops[0]),points)
            if match_pos:
                mx,my,mw=match_pos
            else:
                notes.append(tr('口の位置を確認','Check mouth position'))
        if name=='eyes' and crops[0][2]<s*.09: raise ValueError(tr('左右の目をセットで配置してください。','Place both eyes together.'))
        pieces[name]=[]
        for i,src in enumerate(crops):
            w,h=src[2:]
            if whole and name=='eyes':
                tw=ew*min(1.05,max(.88,w/crops[0][2]))
                th=tw*h/w
                pos=centered(cx,cy+max(0,eh-th)*.32,tw,th)
            elif whole and name=='brows':
                tw=ew*.86
                fraction=pair_spacing(crop(a,src))
                if eye_gap and fraction: tw=max(tw*.9,min(tw*1.12,eye_gap/fraction))
                pos=centered(cx+slope*eh*.91,cy-eh*.91,tw,tw*h/w)
            elif whole and name=='mouth':
                if nose and nose[2][i]:
                    k,top,_=nose
                    pieces[name].append([src,centered(mx,top+h*k/2,w*k,h*k)])
                    continue
                k=ew*.215/max(c[2] for c in crops)
                if points is contrast:
                    k=mw/crops[0][2]
                elif i==0 and mw: k=min(ew*.27,max(ew*.05,mw))/w
                pos=centered(mx,my,w*k,h*k)
            elif name=='eyes':
                tw=ew*min(1.06,max(.88,w/crops[0][2]))
                th=eh*1.1*h/crops[0][3]
                pos=centered(cx,cy+(eh-th)*.28,tw,min(th,eh*1.19))
            elif name=='brows':
                pos=centered(cx,cy-eh*.91,ew*.88,min(eh*.35,h*ew*.88/w))
            else:
                k=ew*.215/max(c[2] for c in crops)
                pos=centered(mx,my,w*k,h*k)
            pieces[name].append([src,pos])
        # Match the actual eye pair against Natural, carrying the same correction
        # to eyelids and expression variants rather than fitting them separately.
        if name=='eyes' and found:
            src,old=pieces[name][0]
            x,y,w,h=old
            ratio=src[3]/src[2]
            pad=round(s*.006)
            dst,support=refine(ref,crop(a,src),[x,y,w,round(w*ratio)],old,
                               [[x-pad,y,w+2*pad,round((w+2*pad)*ratio)]])
            if not (support>.35 and .75*h<=dst[3]<=1.35*h and .85*w<=dst[2]<=1.16*w):
                dst=old
            seed=dst
            dst=fit_eyes(ref,base,crop(a,src),seed)
            natural_pair=pair_geometry(crop(a,src))
            if natural_pair:
                eye_gap=dst[2]*natural_pair[0]
                eye_center=dst[0]+dst[2]*natural_pair[1]
            for index,entry in enumerate(pieces[name]):
                new=transform_rect(entry[1],old,dst,s)
                # A blink should close on the same two pupils, even when the
                # generator used a different zoom for the eyelid drawing.
                if whole and index and eye_gap:
                    pair=pair_geometry(crop(a,entry[0]))
                    if pair:
                        gap,midpoint=pair
                        l,t,u,v=new
                        factor=max(.86,min(1.17,eye_gap/(gap*u)))
                        # Align the eyes themselves, not the edges of asymmetric lashes.
                        shift=eye_center-(l+u/2+(midpoint-.5)*u*factor)
                        shift=max(-u*.06,min(u*.06,shift))
                        new=centered(l+u/2+shift,t+v/2,u*factor,v*factor)
                entry[1]=new
            cx+=dst[0]+dst[2]/2-x-w/2
            cy+=dst[1]-y
            ew=dst[2]
    if whole and found:
        unified.match_brows(ref,base,a,pieces['brows'])
    return pieces,notes


def transform_rect(rect,old,new,side):
    """Transform in the coordinate system of the parent, clamped to the canvas."""
    x,y,w,h=rect
    l,t,u,v=old
    a,b,c,d=new
    w=max(1,min(side,round(w*c/u)))
    h=max(1,min(side,round(h*d/v)))
    def coord(start,offset,scale,limit):
        # Preserve existing integer auto-fit rounding. A linked nudge must
        # also preserve any earlier fractional adjustment to an individual eye.
        digits=1 if offset!=round(offset) else 0
        value=round(start+round(offset*scale,digits),1)
        return max(0,min(limit,round(value) if value==round(value) else value))
    return [coord(a,x-l,c/u,side-w),coord(b,y-t,d/v,side-h),w,h]


def raster(rect):
    return [round(v) for v in rect]


class Sheet:
    """Keep the original atlas immutable while editing target rectangles."""
    def __init__(self,path):
        import copy
        self.path=Path(path)
        a,meta,self.kind=read(path)
        self.side=s=a.shape[0]//2
        self.separators=degrid(a) if meta is None else 0
        self.raw=meta is None
        self.notes=[]
        self.motion = None
        if meta is not None:
            try:
                self.motion = read_motion(self.path)
            except (OSError, ValueError):
                self.notes.append(tr('Motionを読み込めません。通常シートで開きました。', 'Motion unavailable. Opened the regular sheet.'))
        second=unified.base_second(a) if self.raw else isinstance(meta,dict) and meta.get('base_column')==2
        self.whole=(second or unified.unified_layout(a)) if self.raw else isinstance(meta,dict) and meta.get('base_mode')=='whole'
        # Keep the fitter's internal order stable. Normalize overspill before
        # swapping, since the expression cells below never change order.
        if self.whole and second:
            if self.raw: unified.normalize(a,self.notes,base_col=1)
            unified.swap_base(a)
        self.auto_overlap=self.raw and not self.whole
        self.fixed=False
        self.brow_weight=100
        self.fixed_base=None
        self.opts={}
        self.gaps={}
        if meta is not None:
            PartsSheet(as_image(a),dict(meta,base_column=3) if isinstance(meta,dict) else meta)
            self.opts={k:meta[k] for k in ('brows_ink','mouth_ink','eyes_ink') if isinstance(meta.get(k),str)}
            self.pieces={k:[[v[:4],v[4:]] for v in meta[k]] for k in DETAILS}
            gaps=meta.get('pair_gaps')
            if isinstance(gaps,dict):
                for key in ('eyes','brows'):
                    for i in range(len(self.pieces[key])):
                        name=f'{key}.{i}'
                        n=gaps.get(name)
                        if type(n) is int and 0<abs(n)<=s:
                            self.gaps[name]=n
            saved=meta.get('layer_rects')
            for j,k in enumerate(LAYERS,1):
                # Trimming hair under a collar changes the visible bounding box.
                # Keep the full transform frame for a later edit of this PNG.
                r=saved.get(k) if isinstance(saved,dict) else None
                if (isinstance(r,list) and len(r)==4 and all(type(n) is int and n>=0 for n in r)
                        and min(r[2:])>0 and r[0]+r[2]<=s and r[1]+r[3]<=s):
                    self.pieces[k]=[[r[0]+j*s,*r[1:]],r[:]]
                    continue
                src=box(a,[j*s,0,s,s],LABEL[k],'accessory' if self.whole and k=='body' else k)
                self.pieces[k]=[src,[src[0]-j*s,*src[1:]]]
            self.facing=meta.get('facing','front')
            self.grab=meta.get('grabbed_facing',self.facing)
        else:
            if self.whole and not second: unified.normalize(a,self.notes)
            self.pieces,notes=fit(a,self.whole,self.kind.startswith(tr('緑背景','Green')))
            self.notes.extend(notes)
            self.facing='front'
            self.grab='front'
        if meta is not None:
            for key,items in self.pieces.items():
                for i,(_,dst) in enumerate([items] if key in LAYERS else items):
                    dx,dy=offset10(meta,key if key in LAYERS else f'{key}.{i}')
                    if dx: dst[0]=round(dst[0]+dx/10,1)
                    if dy: dst[1]=round(dst[1]+dy/10,1)
        self.atlas=as_image(a)
        self.breath=2 if self.raw else meta.get('breath',2)
        if type(self.breath) is not int or not 0<=self.breath<=5: self.breath=2
        self.ref=QPixmap.fromImage(self.atlas.copy(0,0,s,s))
        if self.whole: self.opts['base_mode']='whole'
        self.has_front=bool(self.whole and np.any(a[:s,3*s:,3]>105))
        # Legacy sheets use the front cell for fixed clothing.
        self.check_float=self.has_front and (self.raw or 'float_front' in meta)
        for key in LABEL:
            group=self.pieces[key] if key in DETAILS else [self.pieces[key]]
            for _,rect in group:
                x,y,w,h=rect
                if w>s or h>s: raise ValueError(LABEL[key]+tr('のサイズを推定できませんでした。',' size unknown.'))
                rect[:2]=[max(0,min(s-w,x)),max(0,min(s-h,y))]
                if rect[:2]!=[x,y]: self.notes.append(LABEL[key]+tr('の位置',' position'))
        self.original=copy.deepcopy(self.pieces)
        self.original_gaps=self.gaps.copy()
        self.scores={}
        self.redraw()

    def info(self):
        offsets={}
        def placement(key,rect):
            target=raster(rect)
            delta=[round((v-r)*10) for v,r in zip(rect[:2],target)]
            if any(delta): offsets[key]=delta
            return target
        rects={key:placement(key,self.pieces[key][1]) for key in LAYERS if not self.fixed}
        if self.fixed:
            rects={key:[0,0,self.side,self.side] for key in LAYERS}
        info=dict(self.opts,facing=self.facing,grabbed_facing=self.grab,breath=self.breath,
                  layer_rects=rects)
        for k in DETAILS:
            info[k]=[src+placement(f'{k}.{i}',dst) for i,(src,dst) in enumerate(self.pieces[k])]
        if offsets: info['offsets_10']=offsets
        if self.gaps: info['pair_gaps']=self.gaps.copy()
        return info

    def natural_base(self):
        """Lock the outfit to Natural, using only the blank face from tile 3.

        Anchor the patch to the initial fit, independent of subsequent edits
        to expressions. Leave the source atlas intact for switching back.
        """
        if self.fixed_base is not None: return self.fixed_base
        s=self.side
        src,dst=self.original['head']
        dst=raster(dst)
        blank=np.zeros((s,s,4),np.uint8)
        crop(blank,dst)[:]=cv.resize(array(self.atlas.copy(*src)),tuple(dst[2:]))
        base=array(self.ref.toImage())
        eyes,brows,mouth=[raster(self.original[k][0][1]) for k in ('eyes','brows','mouth')]
        radius=max(2,round(eyes[2]*.025))
        mask=np.zeros((s,s),np.uint8)
        # Feather the lower edge into Natural's cheeks. Never key out pixels
        # by colour here, since even a pale iris must vanish during blinks.
        x,y,w,h=eyes
        fade=np.linspace(255,0,4*radius,dtype=np.uint8)[:,None]
        rows=mask[y+h+radius:y+h+5*radius,max(0,x-3*radius):x+w+3*radius]
        rows[:]=fade[:len(rows)]
        for (x,y,w,h),dy in ((eyes,2),(brows,5),(mouth,2)):
            cv.rectangle(mask,(x-3*radius,y-dy*radius),
                         (x+w+3*radius,y+h+radius),255,-1)
        mask=cv.GaussianBlur(mask,(2*radius+1,)*2,0)
        # Preserve the silhouette if the two figures differ around the face.
        mask[(blank[:,:,3]<225)|(base[:,:,3]<225)]=0
        yy,xx=np.nonzero(mask)
        weight=mask[yy,xx,None].astype(np.float32)/255
        base[yy,xx]=np.rint(base[yy,xx]*(1-weight)+blank[yy,xx]*weight)
        self.fixed_base=as_image(base)
        return self.fixed_base

    def make_renderer(self,image):
        renderer=PartsSheet(image,self.info())
        # Scaling or moving near a canvas edge can reduce available space.
        for name,(low,high) in renderer.pair_ranges.items():
            if name in self.gaps:
                gap=min(high,max(low,self.gaps[name]))
                if gap:self.gaps[name]=gap
                else:self.gaps.pop(name)
        return renderer

    def redraw(self):
        s=self.side
        image=self.atlas.copy()
        fixed=self.natural_base() if self.fixed else None
        p=QPainter(image)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        if fixed is not None:
            p.fillRect(QRect(s,0,3*s,s),Qt.GlobalColor.transparent)
            p.drawImage(2*s,0,fixed)
        for j,key in enumerate(() if self.fixed else LAYERS,1):
            src,dst=self.pieces[key]
            dst=raster(dst)
            if [src[0]-j*s,*src[1:]]==dst: continue
            tile=QRect(j*s,0,s,s)
            p.setClipRect(tile)
            p.fillRect(tile,Qt.GlobalColor.transparent)
            p.drawImage(QRect(*dst).translated(j*s,0),self.atlas,QRect(*src))
        p.end()
        self.neck_pixels=self.front_pixels=0
        pixels=np.frombuffer(image.bits(),np.uint8).reshape(2*s,4*s,4)
        if self.brow_weight!=100:
            for source,_ in self.pieces['brows']:
                unified.thin_brow(crop(pixels,source),self.brow_weight/100)
        if self.whole:
            if self.check_float and not self.fixed:
                self.opts['float_front']=unified.floating_prop(pixels)
            else:
                self.opts.pop('float_front',None)
            self.detached=False
            self.image=image
            self.renderer=self.make_renderer(image)
            return
        if self.auto_overlap:
            self.neck_pixels,self.front_pixels=resolve_overlap(
                pixels,raster(self.pieces['head'][1]),raster(self.pieces['body'][1]))
        # Overlap or edge contact near the neck. A single point of contact at
        # the ends of long hair is not enough to connect the head to the body.
        bx,by,bw,bh=raster(self.pieces['body'][1])
        roi=np.s_[:min(s,by+round(bh*.25)),bx+round(.29*bw):bx+round(.71*bw)]
        neck=pixels[:s,3*s:,3][roi]
        hair=pixels[:s,2*s:3*s,3][roi]
        touch=(cv.dilate(hair,np.ones((3,3),np.uint8))>127)&(neck>127) if neck.size else np.zeros((1,1),bool)
        self.detached=bool(touch.any(axis=0).sum()<max(1,bw*.02))
        self.image=image
        self.renderer=self.make_renderer(image)

    def render(self,idx=0,blink=False,talk=False,back=True,seconds=None):
        mood=PartsSheet.emotions[idx] if idx<6 else 'grabbed'
        return self.renderer.render(mood,talk,blink,back,foreground=back,seconds=seconds)

    def compare(self):
        # Same color tolerance as LD's part_match. Exclude empty background.
        one=array(self.ref.toImage())
        two=array(self.render().toImage())
        a,b=one[:,:,3]>127,two[:,:,3]>127
        union=a|b
        good=a&b&(np.max(cv.absdiff(one[:,:,:3],two[:,:,:3]),axis=2)<=25)
        # Keep the measurement windows fixed while the user moves the art.
        zones={k:raster((v if k in LAYERS else v[0])[1]) for k,v in self.original.items()}
        x,y,w,h=zones['body']
        if self.whole:
            x,y,w,h=zones['eyes']
            zones['face']=[x,max(0,y-h//2),w,2*h+max(0,zones['mouth'][1]-y-h)]
        else: zones['neck']=[x+round(.28*w),y,round(.44*w),round(.25*h)]
        for key,rect in zones.items():
            count=crop(union,rect).sum()
            self.scores[key]=100*crop(good,rect).sum()/count if count else None
        marked=two.copy()
        marked[union&~good]=[226,66,87,255]
        return 100*good.sum()/max(1,union.sum()),QPixmap.fromImage(as_image(marked))

    def save(self,path):
        from PySide6.QtCore import QSaveFile,QIODevice
        if self.path.resolve()==Path(path).resolve():
            raise ValueError(tr('元のシートを保護するため、別名で保存してください。','Choose another filename to protect the original.'))
        self.redraw()
        info=self.info()
        image=self.image
        if self.whole:
            pixels=array(image)
            unified.swap_base(pixels)
            image=as_image(pixels)
            info['base_column']=2
        image.setText(META,json.dumps(info,separators=(',',':')))
        f=QSaveFile(str(path))
        if not f.open(QIODevice.OpenModeFlag.WriteOnly) or not write_sheet(f,image,self.motion) or not f.commit():
            raise OSError(tr('書き込めません。保存先を確認してください。','Check write permissions.'))

