import sys
from pathlib import Path
if not __package__:sys.path.append(str(Path(__file__).resolve().parent.parent))
from language import tr,EN,LANG,adapt_voice
"""Full-body PuchiTomo sheets. Normalize both top-row orders for the fitter."""
import cv2 as cv
import numpy as np
if __package__:
    from .alignment import refine
else:
    from alignment import refine


def floating_prop(atlas):
    """Only move a sizeable front prop with clearance for its entire travel."""
    s=atlas.shape[0]//2
    prop=atlas[:s,3*s:,3]>105
    radius=max(2,round(.012*s))
    if (np.count_nonzero(prop)<max(16,.001*s*s) or prop[:radius].any()
            or prop[-radius:].any()):
        return False
    # Include the rear layer, so a ribbon touching its knot stays anchored.
    occupied=np.maximum(atlas[:s,s:2*s,3],atlas[:s,2*s:3*s,3])
    near=cv.dilate(occupied,np.ones((2*radius+1,2*radius+1),np.uint8))
    return not np.any(near[prop]>105)


def base_second(atlas):
    """Distinguish a whole figure from a tall pair of wings or a legacy head."""
    s=len(atlas)//2
    ref=atlas[:s,:s]
    natural=ref[:,:,3]>105
    rows=np.flatnonzero(natural.sum(axis=1)>.012*s)
    if not rows.size: return False
    def likeness(col):
        tile=atlas[:s,col*s:(col+1)*s]
        mask=tile[:,:,3]>105
        ys=np.flatnonzero(mask.sum(axis=1)>.012*s)
        if not ys.size or ys[-1]-ys[0]<max(.52*s,.73*(rows[-1]-rows[0])): return 0
        # Face details can change, but both the silhouette and outfit remain.
        common=natural & mask
        match=cv.absdiff(tile,ref).max(axis=2)<48
        return (common.sum()+2*(common & match).sum())/max(1,(natural | mask).sum())
    second=likeness(1)
    return second>.55 and second>likeness(2)


def swap_base(atlas):
    s=len(atlas)//2
    atlas[:s,s:2*s],atlas[:s,2*s:3*s]=atlas[:s,2*s:3*s].copy(),atlas[:s,s:2*s].copy()


def unified_layout(atlas):
    s=len(atlas)//2
    mask=atlas[:s,:,3]>105
    def height(col):
        rows=np.flatnonzero(mask[:,col*s:(col+1)*s].sum(axis=1)>.012*s)
        return rows[-1]-rows[0]+1 if len(rows) else 0
    if height(2)<max(.52*s,.73*height(0)) or mask[:,2*s:3*s].sum()<=.04*s*s:
        return False
    # A large isolated head in a legacy sheet can also fill most of tile 3.
    # When tile 4 contains art, check which tile reproduces the lower outfit.
    if mask[:round(.97*s),3*s:].sum()>.002*s*s:
        bottom=slice(round(.65*s),s)
        ref=atlas[bottom,:s]
        def matches(col):
            part=atlas[bottom,col*s:(col+1)*s]
            close=cv.absdiff(part,ref).max(axis=2)<42
            return (close & (ref[:,:,3]>105)).sum()
        if matches(3)>max(.018*s*s,2*matches(2)):
            return False
    return True


def restore_detail_rows(atlas, start):
    """Some generators divide only the space below oversized feet into thirds."""
    s=len(atlas)//2
    details=atlas[s:,:3*s]
    edges=[round(i*s/3) for i in range(4)]
    ink=details[:,:,3]>75
    mouth=ink[:,s:s+edges[1]]
    if mouth[:edges[1]].any(): return False
    # Require a missing first mouth, three distinct bands and clear gutters.
    # Never guess at a missing expression or cut through a neighbouring sprite.
    cuts=[round(start-s+i*(2*s-start)/3) for i in range(4)]
    rows=[]
    pad=max(2,round(.005*s))
    for lo,hi in zip(cuts,cuts[1:]):
        used=np.flatnonzero(ink[lo:hi].any(axis=1))
        if not used.size or used[0]<pad or used[-1]>=hi-lo-pad: return False
        if not mouth[lo:hi].any() or not ink[lo:hi,:edges[1]].any(): return False
        rows.append((lo+used[0]-pad,lo+used[-1]+1+pad))
    if ink[:cuts[0]].any(): return False
    fixed=np.zeros_like(details)
    for i,(lo,hi) in enumerate(rows):
        y=(edges[i]+edges[i+1]-(hi-lo))//2
        fixed[y:y+hi-lo]=details[lo:hi]
    details[:]=fixed
    return True


def normalize(atlas,notes,base_col=2):
    """Rescue attached feet/ribbons that crossed the seam into the sprite row."""
    s=len(atlas)//2
    # Ignore Grabbed touching the seam. Never consume its collar as overflow.
    front=atlas[:s,3*s:]
    if np.count_nonzero(front[:round(.97*s),:,3]>105)<max(3,s*s*.000035):
        front[:]=0
    else:
        _,ids,stats,_=cv.connectedComponentsWithStats((front[:,:,3]>75).astype('uint8'))
        front[(ids!=0)&(stats[ids,1]>=.97*s)]=0
    end=s+round(s*.32)
    top=[]
    last=s
    for j in range(3):
        band=atlas[:end,j*s:(j+1)*s]
        _,ids,stats,_=cv.connectedComponentsWithStats((band[:,:,3]>95).astype('uint8'))
        crossing=(stats[:,1]<.90*s)&(stats[:,1]+stats[:,3]>s)&(stats[:,4]>.002*s*s)
        crossing[0]=False
        spill=crossing[ids[s:]]
        keep=cv.dilate(spill.astype('uint8'),np.ones((3,3),np.uint8))>0
        tile=band.copy()
        tile[s:][~keep]=0
        band[s:][keep]=0
        if j==base_col and spill.any():
            # A brow can be touching a shoe. Keep only the lower-row footprint
            # corroborated by Natural when both silhouettes align closely.
            natural=(top[0][s:,:,3]>95).astype('uint8')
            common=cv.dilate(natural,np.ones((5,5),np.uint8)).astype(bool)
            if (common&spill).sum()>.85*spill.sum():
                tile[s:][~common]=0
                spill&=common
        if spill.any(): last=max(last,s+int(np.nonzero(spill)[0].max())+2)
        top.append(tile)
    if last>s:
        # Front art shares the same transform but never borrows from Grabbed.
        top.append(np.pad(front,((0,end-s),(0,0),(0,0))))
        last=min(last+max(2,round(.008*s)),end)
        w=round(s*s/last)
        for j,tile in enumerate(top):
            x=j*s+(s-w)//2
            atlas[:s,j*s:(j+1)*s]=0
            atlas[:s,x:x+w]=cv.resize(tile[:last],(w,s),interpolation=cv.INTER_AREA)
        notes.append(tr('上段のはみ出しを縮小して収容','Scaled to fit the top row'))
        if last>1.1*s and restore_detail_rows(atlas,last):
            notes.append(tr('下にずれた表情を3段に再配置','Recentered three displaced expression rows'))


def place_base(ref,base,rect,extent):
    x,y,w,h=rect
    part=base[y:y+h,x:x+w]
    native,quality=refine(ref,part,rect,rect)
    if quality>.58: return native,quality
    # The outline can be displaced or scaled independently of its accessories.
    s=len(ref)
    scale=min(1,280/s)
    def edge(image):
        gray=cv.cvtColor(image,cv.COLOR_RGBA2GRAY)
        gray[image[:,:,3]<128]=180
        return cv.Canny(gray,45,130)
    target=edge(cv.resize(ref,None,fx=scale,fy=scale))
    best=(-1,native)
    for k in np.linspace(.7,1.15,24)*extent[3]/h:
        tw,th=round(w*k),round(h*k)
        if min(tw,th)<10 or max(tw,th)>s: continue
        img=edge(cv.resize(part,(round(tw*scale),round(th*scale))))
        _,score,_,(l,t)=cv.minMaxLoc(cv.matchTemplate(target,img,cv.TM_CCORR_NORMED))
        if score>best[0]: best=(score,[round(l/scale),round(t/scale),tw,th])
    return refine(ref,part,best[1],rect)


def repeated_decoration(ref,base,part):
    """Only suppress a copy if the aligned Base already reproduces Natural.

    A correctly separated front tie can overlap the shirt completely, while
    a rear ribbon may be mostly hidden. Alpha overlap alone cannot decide.
    """
    if not ref.size or ref.shape!=base.shape: return False
    obj=cv.resize(part,(ref.shape[1],ref.shape[0]))
    mask=obj[:,:,3]>165
    if np.count_nonzero(mask)<32: return False
    body=base[mask]
    if np.mean(body[:,3]>140)<.96: return False
    def same(p,q):
        return np.max(cv.absdiff(p,q),axis=1)<32
    actual=ref[mask]
    if np.mean(same(actual,body))<.84: return False
    copied=same(obj[mask],body)
    added=same(obj[mask],actual)&~copied
    return np.mean(copied)>.28 and np.mean(added)<.10


def contrast_face(ref,base,rect):
    """Recover a symmetric eye pair and a broad mouth on non-skin backgrounds.
    Do not rely on luminance direction: the eyes may be white on dark fur.
    """
    x,y,w,h=rect
    ink=(cv.absdiff(ref,base)[:,:,:3].max(axis=2)>75)&(ref[:,:,3]>200)&(base[:,:,3]>200)
    stats=cv.connectedComponentsWithStats(ink.astype(np.uint8))[2][1:].tolist()
    marks=[(l+u/2,t+v/2,u,v,n) for l,t,u,v,n in stats
           if y+.07*h<t+v/2<y+.65*h and n>.00032*h*h and .025*h<u<.35*h and .02*h<v<.15*h]
    if len(marks)>40: return
    eyes=[m for m in marks if .65<m[2]/m[3]<3 and m[2]<.16*h]
    candidates=[]
    for left in eyes:
        for right in eyes:
            dx=right[0]-left[0]
            dy=right[1]-left[1]
            if not .10*h<dx<.45*h or abs(dy)>.16*dx: continue
            if any(not .68<a/b<1.48 for a,b in zip(left[2:],right[2:])): continue
            cx=(left[0]+right[0])/2
            cy=(left[1]+right[1])/2
            ew=dx+(left[2]+right[2])/2
            if ew>.79*w or abs(cx-x-w/2)>.18*w: continue
            for mx,my,mw,mh,n in marks:
                if (abs(mx-cx)<.12*ew and .21*ew<my-cy<.85*ew and .30*ew<mw<.76*ew
                        and mw>1.6*mh and n>.22*mw*mh):
                    candidates.append((cx,cy,ew,(left[3]+right[3])/2,dy/dx,mx,my,mw))
    return candidates[0] if len(candidates)==1 else None


def restore_center_mark(ref,base,points):
    """Restore an isolated vertical mark between new eyes and mouth only
    when the surrounding Base and Natural pixels already coincide."""
    cx,cy,ew,eh,_,mx,my,_=points
    x,y=round(cx-.11*ew),round(cy+.58*eh)
    right,bottom=round(cx+.11*ew),round(my-.16*ew)
    if min(x,y)<0 or bottom-y<.23*ew: return False
    area=np.s_[y:bottom,x:right]
    a,b=ref[area],base[area]
    if not a.size or (b[:,:,3]<220).any() or (a[:,:,3]<220).any(): return False
    delta=cv.absdiff(a,b)[:,:,:3].max(axis=2)
    mask=delta>25
    if mask.mean()>.55 or delta[~mask].mean()>10: return False
    rows,cols=np.nonzero(mask)
    if len(rows)<20 or min(rows.min(),cols.min())<1 or rows.max()>=len(a)-1 or cols.max()>=a.shape[1]-1: return False
    if np.ptp(cols)>.16*ew or np.ptp(rows)<2*np.ptp(cols): return False
    b[mask]=a[mask]
    return True


def shared_nose(base,points,sprites):
    """Match an isolated dark nose on Base to the top of multiple mouth tiles.
    Require both the normal and talking sprites to agree before trimming."""
    cx,cy,ew,_,_,mx,my,mw=points
    l,t=round(mx-.23*ew),round(cy+.06*ew)
    if min(l,t)<0: return
    roi=base[t:round(my),l:round(mx+.23*ew)]
    if not roi.size: return
    dark=(roi[:,:,:3].max(axis=2)<110)&(roi[:,:,3]>200)
    blobs=[r for r in cv.connectedComponentsWithStats(dark.astype(np.uint8))[2][1:].tolist()
           if .1*ew<r[2]<.28*ew and .45*r[2]<r[3]<r[2] and r[4]>.60*r[2]*r[3]]
    if len(blobs)!=1: return
    x,y,w,h,_=blobs[0]
    if abs(l+x+w/2-mx)>.04*ew or not 0<my-(t+y+h)<.16*ew: return
    nose=dark[y:y+h,x:x+w]
    scale=mw/sprites[0].shape[1]
    matches=[]
    for sprite in sprites:
        a=sprite[:,:,3]>120
        height=round(h/scale)
        width=round(w/scale)
        left=(a.shape[1]-width)//2
        if left<0 or height>=.73*len(a) or min(width,height)<4:
            matches.append(False)
            continue
        part=cv.resize(a[:height,left:left+width].astype(np.uint8),(w,h))>0
        matches.append(np.mean(part==nose)>.84 and a[:height//2].sum()<.55*width*height)
    if not matches[0] or not matches[-1] or sum(matches)<4: return
    # Do not change the source PNG. Keep the junction with the lower lip.
    for sprite,match in zip(sprites,matches):
        if match:
            mask=cv.resize(nose.astype(np.uint8),(width,height))
            mask=cv.dilate(mask,np.ones((3,5),np.uint8))
            mask[-2:]=0
            left=(sprite.shape[1]-width)//2
            sprite[:height,left:left+width][mask>0]=0
    return scale,t+y,matches


def mouth_from_difference(ref,base,sprite,points):
    """Fallback for dark or coloured muzzles. Require an unambiguous match
    to the closed mouth in the difference image, never the shared nose."""
    _,cy,ew,_,_,mx,my,_=points
    left=max(0,round(mx-.36*ew))
    top=max(0,round(cy+.16*ew))
    roi=np.s_[top:round(cy+.64*ew),left:round(mx+.36*ew)]
    a,b=ref[roi],base[roi]
    if not a.size or ew<40 or sprite.shape[0]>.65*sprite.shape[1]: return
    common=(a[:,:,3]>180)&(b[:,:,3]>180)
    diff=cv.absdiff(a,b)[:,:,:3].max(axis=2)
    changed=((diff>38)&common).astype(np.float32)
    if changed.sum()<8: return
    alpha=sprite[:,:,3].astype(np.float32)/255
    candidates=[]
    for fraction in (.12,.16,.20,.24,.28,.32,.36):
        w=round(ew*fraction)
        h=max(2,round(w*len(sprite)/sprite.shape[1]))
        if h>=len(a) or w>=a.shape[1]: continue
        template=cv.resize(alpha,(w,h),interpolation=cv.INTER_AREA)
        if template.max()<.2: continue
        scores=cv.matchTemplate(changed,template,cv.TM_CCORR_NORMED)
        for y,x in np.argwhere((scores>=.74)&(scores==cv.dilate(scores,np.ones((3,3),np.uint8)))):
            px,py=left+int(x)+w/2,top+int(y)+h/2
            if abs(px-mx)<.18*ew and abs(py-my)<.24*ew:
                candidates.append((float(scores[y,x]),px,py,w))
    if not candidates: return
    best,x,y,width=max(candidates)
    if any(score>best-.06 and abs(x-u)+abs(y-v)>.09*ew for score,u,v,_ in candidates):
        return
    return x,y,width


def mouth_on_base(ref,base,points):
    """A small common ink stroke near the expected mouth, absent from the delta."""
    _,_,w,_,_,mx,my,mw=points
    if mw or w<40: return False
    region=np.s_[max(0,round(my-.09*w)):round(my+.10*w),
                 max(0,round(mx-.17*w)):round(mx+.17*w)]
    patch=base[region]
    if not patch.size: return False
    gray=cv.cvtColor(patch,cv.COLOR_RGBA2GRAY)
    k=max(3,round(.055*w))
    stroke=cv.morphologyEx(gray,cv.MORPH_BLACKHAT,np.ones((k,k),np.uint8))
    similar=cv.absdiff(gray,cv.cvtColor(ref[region],cv.COLOR_RGBA2GRAY))<40
    ink=((stroke>32)&similar&(patch[:,:,3]>180)).astype(np.uint8)
    ink=cv.morphologyEx(ink,cv.MORPH_CLOSE,np.ones((2,k),np.uint8))
    for x,y,u,v,n in cv.connectedComponentsWithStats(ink)[2][1:]:
        if (.07*w<u<.30*w and v<.09*w and u>2*v and n>=.06*w
                and abs(x+u/2-gray.shape[1]/2)<.06*w and y>0 and y+v<len(gray)):
            return True
    return False


def landmarks(ref,base,rect):
    """Find paired eye marks on the blank skin anywhere in the upper figure."""
    s=len(ref)
    x,y,w,h=rect
    gray=cv.cvtColor(ref,cv.COLOR_RGBA2GRAY)
    light=cv.cvtColor(base,cv.COLOR_RGBA2GRAY).astype(np.int16)
    skin=(light>154)&(base[:,:,3]>170)&(ref[:,:,3]>100)
    diff=light-gray
    n=max(1,round(s/350))
    mask=(skin&(diff>47)&(gray<180)).astype('uint8')
    mask=cv.morphologyEx(mask,cv.MORPH_OPEN,np.ones((2*n+1,2*n+1),np.uint8))
    mask=cv.morphologyEx(mask,cv.MORPH_CLOSE,np.ones((3*n+1,3*n+1),np.uint8))
    candidates=[]
    for l,t,u,v,area in cv.connectedComponentsWithStats(mask)[2][1:].tolist():
        if (.026*h<u<.235*h and .022*h<v<.21*h and area>.00055*h*h
                and y+.07*h<t+v/2<y+.67*h):
            candidates.append((l,t,u,v,area))
    pairs=[]
    for a in candidates:
        for b in candidates:
            l,t,u,v,z=a
            r,p,q,g,d=b
            dx=r+q/2-l-u/2
            dy=p+g/2-t-v/2
            if (.078*h<dx<.43*h and abs(dy)<.55*dx and .23<z/d<4.4
                    and dx>.8*max(u,q) and dx<4.8*max(u,q)):
                pairs.append((min(z,d)/(1+abs(dy)/dx),a,b))
    if not pairs:
        return (x+.5*w,y+.35*h,.31*h,.09*h,0,x+.5*w,y+.45*h,0),False
    _,(l,t,u,v,_),(r,p,q,g,_)=max(pairs)
    cx=(l+r+q)/2
    cy=(t+p+(v+g)/2)/2
    ew=r+q-l
    eh=(v+g)/2
    slope=(p+g/2-t-v/2)/(r+q/2-l-u/2)
    # A closed smile can be only one pixel thick or consist of two strokes.
    face=skin&(base[:,:,0].astype('int16')+10>=base[:,:,1])
    inside=cv.erode(face.astype('uint8'),np.ones((3,3),np.uint8))
    ink=inside & (diff>30)&(gray<195)
    ink=cv.morphologyEx(ink.astype('uint8'),cv.MORPH_CLOSE,np.ones((2,max(3,round(.09*ew))),np.uint8))
    mx0,my0=cx-slope*.34*ew,cy+.34*ew
    choices=[]
    for l,t,u,v,area in cv.connectedComponentsWithStats(ink)[2][1:].tolist():
        mx,my=l+u/2,t+v/2
        if (.022*ew<u<.4*ew and v<.17*ew and abs(mx-mx0)<.19*ew and .17*ew<my-cy<.55*ew):
            choices.append((area/(1+abs(mx-mx0)+abs(my-my0)),mx,my,u))
    _,mx,my,mw=max(choices,default=(0,mx0,my0,0))
    # A faint split smile may leave only one short dark stroke. Measure the
    # two strokes before morphological closing, which can shift a 1px line.
    if mw<.12*ew:
        left=max(0,round(mx0-.23*ew))
        top=max(0,round(cy+.18*ew))
        roi=np.s_[top:round(cy+.51*ew),left:round(mx0+.23*ew)]
        faint=(inside[roi] & (diff[roi]>24) & (gray[roi]<232)).astype(np.uint8)
        strokes=[]
        if faint.size:
            for a,b,u,v,n in cv.connectedComponentsWithStats(faint)[2][1:].tolist():
                if n>=max(2,.025*ew) and .025*ew<=u<.19*ew and v<=.09*ew and u>=v:
                    strokes.append((left+a,top+b,u,v,n))
        pairs=[]
        for a,b,u,v,n in strokes:
            for c,d,j,k,m in strokes:
                span=c+j-a
                mid=(a+c+j)/2
                if not (0<c-a-u<=.12*ew and .12*ew<=span<=.31*ew
                        and min(u,j)>=.3*max(u,j) and abs(b+v/2-d-k/2)<=.045*ew
                        and abs(mid-mx0)<.12*ew and a<mx0<c+j):
                    continue
                ymid=(min(b,d)+max(b+v,d+k))/2
                if mw and not (a-2<=mx<=c+j+2 and abs(ymid-my)<.06*ew):
                    continue
                pairs.append(((n+m)/(1+abs(mid-mx0)+abs(ymid-my0)),mid,ymid,span))
        if pairs:
            _,mx,my,mw=max(pairs)
    return (cx,cy,ew,eh,slope,mx,my,mw),True


def clean_closed_eyes(tile):
    """Only trim paired peach discs under thin, connected eyelids.

    Require both sides to agree before changing either. In particular, leave
    warm irises, highlights inside the lashes and open smiles alone.
    """
    h,w=tile.shape[:2]
    r,g,b,a=tile.astype(np.int16).transpose(2,0,1)
    skin=(a>150)&(r>195)&(g>125)&(b>100)&(r>g+9)&(r>b+17)
    ink=(a>75)&(np.maximum(g,b)<143)&(r<178)
    result=np.zeros_like(tile)
    for half in (slice(0,w//2),slice(w//2,w)):
        def largest(mask):
            _,ids,stats,_=cv.connectedComponentsWithStats(mask[:,half].astype('uint8'))
            if len(stats)<2: return None
            idx=1+np.argmax(stats[1:,4])
            return ids==idx,stats[idx]
        cheek,lash=largest(skin),largest(ink)
        if cheek is None or lash is None: return False
        _,(x,y,u,v,area)=cheek
        stroke,(l,t,m,n,count)=lash
        if not (.10*w<u and .46*u<v<1.5*u and area>.46*u*v and
                .65*u<m<1.8*u and n<.48*m and count>.075*m*m and
                abs(x+u/2-l-m/2)<.28*u and t<y<t+n+.22*u and t+n<y+.45*v):
            return False
        # Keep highlights enclosed by the stroke, but no keyed fringe below.
        mask=stroke.astype('uint8')
        contours,_=cv.findContours(mask,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
        cv.drawContours(mask,contours,-1,1,cv.FILLED)
        keep=mask.astype(bool)
        result[:,half][keep]=tile[:,half][keep]
    tile[:]=result
    return True


def joined_eyes(tile,ids,stats,framed):
    """Keep a pair joined across the nose instead of selecting detached brows."""
    h,w=ids.shape
    for i,(x,y,u,v,n) in enumerate(stats.tolist()[1:],1):
        if not (x<.32*w and x+u>.68*w and u>.52*w and .09*u<v<.70*u
                and n>.08*u*v and .1*h<y+v/2<.88*h):
            continue
        cluster=ids==i
        if framed:
            # The fixed frame is already in Base. Recover both lens interiors
            # and the upper lashes, omitting the dark bridge and lower rims.
            gray=cv.cvtColor(tile,cv.COLOR_RGBA2GRAY)
            light=((gray>92)&cluster).astype(np.uint8)
            k=max(3,round(.012*u)*2+1)
            light=cv.morphologyEx(light,cv.MORPH_CLOSE,np.ones((k,k),np.uint8))
            contours=cv.findContours(light,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]
            lenses=sorted(contours,key=cv.contourArea,reverse=True)[:2]
            mask=np.zeros_like(light)
            sides=set()
            for contour in lenses:
                l,t,b,d=cv.boundingRect(contour)
                if not (.16*u<b<.48*u and d>.3*v and cv.contourArea(contour)>.04*u*v):
                    continue
                right=l+b/2>w/2
                sides.add(right)
                # Keep dark pupils even when they touch the upper lash.
                cv.fillConvexPoly(mask,cv.convexHull(contour),1)
                pad=round(.055*u)
                left=l if right else max(x,l-pad)
                end=min(x+u,l+b+pad) if right else l+b
                mask[y:min(t+round(.20*d),y+round(.40*v)),left:end]=1
            if len(sides)==2:
                # Expanding into the lower dark edge would reintroduce a rim.
                tile[(mask==0)|~cluster]=0
                return True
        tile[cv.dilate(cluster.astype(np.uint8),np.ones((3,3),np.uint8))==0]=0
        return True
    return False


def tidy_pair(tile,kind,notes,desc,framed=False):
    """Select the two main eye strokes or upper brow pair; discard stray mouths."""
    h,w=tile.shape[:2]
    _,ids,stats,_=cv.connectedComponentsWithStats((tile[:,:,3]>75).astype('uint8'))
    if kind=='eyes' and joined_eyes(tile,ids,stats,framed):
        note=tr('⑤の左右が連結。眼鏡が重なる場合は⑤を目だけで再生成','Joined eyes in cell 5. If glasses overlap, regenerate cell 5 with eyes only.')
        if note not in notes: notes.append(note)
        return
    parts=[]
    for right in (False,True):
        choices=[]
        for i,(x,y,u,v,area) in enumerate(stats.tolist()[1:],1):
            if ((x+u/2>w/2)!=right or abs(x+u/2-w/2)<.09*w or u<.07*w or y+v/2<.075*h
                    or y+v/2>.88*h or area<.0004*w*h): continue
            choices.append((i,x,y,u,v,area))
        if not choices: continue
        if kind=='brows':
            widest=max(c[3] for c in choices)
            main=min((c for c in choices if c[3]>.53*widest),key=lambda c:c[2]+c[4]/2)
        else:
            main=max(choices,key=lambda c:c[-1])
        parts.append(main)
    keep=np.isin(ids,[c[0] for c in parts])
    if len(parts)<2:
        if kind!='brows' or not parts: return
        # Reconstruct the missing half of a brow pair from the surviving half.
        tile[~keep]=0
        mirror=tile[:,::-1].copy()
        tile[~keep]=mirror[~keep]
        notes.append(desc+tr('の片側を反転補完',' mirrored to fill the missing side'))
        return 0.
    # Keep a short eyelid fold next to an open eye. A distant eyebrow
    # or the separate eyebrow tile must not follow a blink.
    if kind=='eyes' and not desc.endswith((tr('喜','Joy'),tr('閉じ目','Closed eyes'))):
        for _,x,y,u,v,_ in parts:
            if v<.4*u: continue
            for i,(l,t,width,height,area) in enumerate(stats.tolist()[1:],1):
                if (.18*u<=width<=.74*u and x<=l and l+width<=x+u
                        and 0<=y-t-height<=max(2,.08*v)
                        and height<=.16*v and area<=width*max(2,.06*v)):
                    keep[ids==i]=True
    keep=cv.dilate(keep.astype('uint8'),np.ones((3,3),np.uint8))
    tile[keep==0]=0
    _,x,y,u,v,_=parts[0]
    _,l,t,r,b,_=parts[1]
    return (t+b/2-y-v/2)/max(1,l+r/2-x-u/2)


def orient(tile,angle):
    if abs(angle)<2: return
    h,w=tile.shape[:2]
    l,t,u,v=cv.boundingRect((tile[:,:,3]>75).astype('uint8'))
    transform=cv.getRotationMatrix2D((l+u/2,t+v/2),angle,1)
    transform[:,2]+=[(w-u)/2-l,(h-v)/2-t]
    tile[:]=cv.warpAffine(tile,transform,(w,h))


def brow_profile(ref,base,spr,dest):
    """Find two dark strokes present on Natural but absent on the blank face."""
    x,y,w,h=dest
    s=len(ref)
    if w<36 or h<3 or h>w*.42: return
    mx,my=round(.08*w),round(.145*w)
    l,r=max(0,x-mx),min(s,x+w+mx)
    t,b=max(0,y-my),min(s,y+h+round(.045*w))
    if r-l<w or b-t<h: return
    alpha=cv.resize(spr[:,:,3],(w,h)).astype('float32')/255
    center=(np.arange(h)[:,None]*alpha).sum(axis=0)/np.maximum(alpha.sum(axis=0),.01)
    cols=np.flatnonzero(alpha.sum(axis=0)>.65)
    side=cols<w/2
    if min(side.sum(),(~side).sum())<.12*w: return
    src=ref[t:b,l:r]
    blank=base[t:b,l:r]
    gray=cv.cvtColor(src,cv.COLOR_RGBA2GRAY)
    delta=cv.subtract(cv.cvtColor(blank,cv.COLOR_RGBA2GRAY),gray)
    kernel=np.ones((2*round(w*.035)+1,1),np.uint8)
    contrast=cv.morphologyEx(gray,cv.MORPH_BLACKHAT,kernel)
    ink=np.minimum(delta,contrast)
    ink[(src[:,:,3]<155)|(blank[:,:,3]<155)]=0
    # Blur only for locating the pair. Measure individual unblurred profiles.
    width=max(1,round(w*.011))
    peaks=cv.GaussianBlur(np.minimum(ink,80).astype('float32'),(1,0),width)
    template=np.zeros_like(alpha)
    template[np.rint(center[cols]).astype(int),cols]=1
    votes=[]
    for pick in (side,~side):
        part=template.copy()
        part[:,cols[~pick]]=0
        votes.append(cv.matchTemplate(peaks,part,cv.TM_CCORR)/pick.sum())
    score=np.minimum(*votes)+.25*(votes[0]+votes[1])
    by,bx=np.unravel_index(np.argmax(score),score.shape)
    # Width at half the local contrast, ignoring intersections with the hair.
    thick=[]
    coverage=[]
    for pick in (side,~side):
        widths=[]
        for col in cols[pick]:
            colink=ink[:,bx+col]
            cy=by+round(center[col])
            start=max(0,cy-width-1)
            k=start+int(np.argmax(colink[start:cy+width+2]))
            if colink[k]<25: continue
            high=colink>=.5*colink[k]
            up=down=k
            while up and high[up-1]: up-=1
            while down+1<len(high) and high[down+1]: down+=1
            if down-up<.06*w: widths.append(down-up+1)
        coverage.append(len(widths)/pick.sum())
        thick.append(float(np.median(widths)) if widths else 0)
    # Skip unreliable detections, thick originals and already matching artwork.
    if min(coverage)<.42 or min(thick)<1: return
    if min(v[by,bx] for v in votes)<8: return
    # A one-pixel rounding difference doubles the ratio on very fine lines.
    # Require good evidence on both sides, and keep the thicker measurement.
    if max(thick)>1.6*min(thick):
        if min(coverage)<.55 or max(thick)-min(thick)>1: return
        target=max(thick)
    else:
        target=max(1.2,.85*float(np.mean(thick)))
    current=float(np.median(alpha.sum(axis=0)[cols]))
    if target>=current*.74: return
    return int(l+bx-x),int(t+by-y),target


def match_brows(ref,base,atlas,entries):
    """Keep both arches and the expression-specific curves; thin across each stroke."""
    (x,y,w,h),dest=entries[0]
    fit=brow_profile(ref,base,atlas[y:y+h,x:x+w],dest)
    if fit is None: return
    dx,dy,target=fit
    for (x,y,w,h),rect in entries:
        tile=atlas[y:y+h,x:x+w]
        rect[0]+=dx
        rect[1]+=dy
        # A generator may already have drawn a thinner pair in another mood.
        widths=cv.resize(tile[:,:,3],tuple(rect[2:])).sum(axis=0)/255
        widths=widths[widths>.65]
        if not len(widths): continue
        factor=target/float(np.median(widths))
        if factor>=.9: continue
        thin_brow(tile,factor)


def thin_brow(tile,factor):
    # Resample coverage across each local centreline, preserving the arch.
    h=tile.shape[0]
    alpha=tile[:,:,3].astype(np.float32)/255
    mid=(np.arange(h)[:,None]*alpha).sum(axis=0)/np.maximum(alpha.sum(axis=0),.001)
    rows,cols=np.nonzero(alpha)
    yp=mid[cols]+(rows-mid[cols])*factor
    yp=np.clip(yp,0,h-1)
    lo=np.floor(yp).astype(int)
    a=np.zeros_like(alpha)
    weight=alpha[rows,cols]*factor
    np.add.at(a,(lo,cols),weight*(1-(yp-lo)))
    np.add.at(a,(np.minimum(lo+1,h-1),cols),weight*(yp-lo))
    tile[:,:,3]=np.rint(np.clip(a,0,1)*255).astype('uint8')

