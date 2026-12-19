"""Natural-based placement, occlusion and comparison for PuchiTomo square cells."""
import cv2 as cv
import numpy as np


def degrid(atlas):
    """Only erase long, unbroken dividers close to nominal tile boundaries."""
    s=atlas.shape[0]//2
    margin=max(3,round(s*.015))
    lines=0
    for plane,n in ((atlas,4),(atlas.transpose(1,0,2),2)):
        for i in range(1,n):
            center=s*i
            band=plane[:,center-margin:center+margin,:]
            coverage=(band[:,:,3]>100).mean(axis=0)
            spans=np.flatnonzero(coverage>.91)
            if not len(spans) or len(spans)>margin: continue
            # Feathering and JPEG color bleed can occupy a further 1-2 pixels.
            lo,hi=spans[0],spans[-1]
            if lo==0 or hi==len(coverage)-1: continue
            while lo and coverage[lo-1]>.52: lo-=1
            while hi+1<len(coverage) and coverage[hi+1]>.52: hi+=1
            band[:,max(0,lo-1):hi+2]=0
            lines+=1
    return lines


def refine(ref,part,seed,native,extra=()):
    """Probe nearby positions/scales and the as-drawn coordinates, using opaque samples.
    Color support on the outer edges also opposes aligning a flat fill by shrinking.
    """
    s=ref.shape[0]
    h,w=part.shape[:2]
    mask=(part[:,:,3]>180).astype(np.uint8)
    edge=mask-cv.erode(mask,np.ones((5,5),np.uint8))
    def points(m,count):
        y,x=np.nonzero(m)
        if len(x)>count:
            k=np.linspace(0,len(x)-1,count).astype(int)
            y,x=y[k],x[k]
        return x,y
    xs,ys=points(mask,1800)
    if len(xs)<25: return native,0.
    xe,ye=points(edge,500)
    x=np.r_[xs,xe]; y=np.r_[ys,ye]
    rgb=part[y,x,:3].astype(np.int16)
    fx=((x+.5)/w).astype(np.float32)
    fy=((y+.5)/h).astype(np.float32)
    image=np.ascontiguousarray(ref)
    cache={}
    def support(rect):
        key=tuple(rect)
        if key in cache: return cache[key]
        l,t,r,b=rect
        if l<0 or t<0 or l+r>s or t+b>s or min(r,b)<1: return -1
        colors=cv.remap(image,l+fx*r-.5,t+fy*b-.5,cv.INTER_LINEAR).reshape(-1,4)
        dist=np.max(np.abs(colors[:,:3].astype(np.int16)-rgb),axis=1)
        score=float(np.mean((colors[:,3]>120)*(.6*(dist<=25)+.4*np.maximum(0,1-dist/96))))
        cache[key]=score
        return score
    best=max([seed,native,*extra],key=support)
    for step in (max(2,round(s/210)),1):
        for _ in range(2):
            bx,by,bw,bh=best
            candidates=[best]
            for delta in (-step*2,0,step*2):
                tw,th=bw+delta,round((bw+delta)*h/w)
                for dx in (-step,0,step):
                    for dy in (-step,0,step):
                        candidates.append([bx+dx-delta//2,by+dy+round((bh-th)/2),tw,th])
            new=max(candidates,key=support)
            if new==best: break
            best=new
    if support(native)>=support(best)-.008: best=native
    return best,support(best)


def fit_eyes(ref,blank,pair,seed):
    """Score the visible improvement relative to blank skin, in the face only.

    Use both RGB agreement and the area covered. This prevents a tiny eye
    matching one pupil from beating a complete pair. A fixed window around the
    detected eyes excludes clothing, hats and similar marks elsewhere.
    """
    s=len(ref)
    x,y,w,h=seed
    cx,cy=x+w/2,y+h/2
    sx,sy=.16*w,.16*w
    # Constrain the displacement of the centre, not the top-left corner.
    left=max(0,int(cx-.85*w))
    right=min(s,int(cx+.85*w+1))
    top=max(0,int(cy-.57*w))
    bottom=min(s,int(cy+.57*w+1))
    roi=np.s_[top:bottom,left:right]
    target=ref[roi].astype(np.int16)
    base=blank[roi].astype(np.int16)
    if min(w,h)<4 or not target.size: return seed

    def error(d):
        # Smooth color distance for coarse search; LD's 25-level threshold
        # discriminates between close candidates near the optimum.
        return np.minimum(1.,d/125.)*.58+np.clip((d-20)/10.,0.,1.)*.42

    before=error(np.abs(target[:,:,:3]-base[:,:,:3]).max(axis=2))
    before[(base[:,:,3]<140)|(target[:,:,3]<140)]=0.
    # Use a deterministic sample of the opaque pixels of both eyes.
    yy,xx=np.nonzero(pair[:,:,3]>145)
    if len(xx)<20: return seed
    if len(xx)>650:
        idx=np.linspace(0,len(xx)-1,650).astype(int)
        yy,xx=yy[idx],xx[idx]
    rgb=pair[yy,xx,:3].astype(np.int16)
    fx=(xx+.5)/pair.shape[1]-.5
    fy=(yy+.5)/pair.shape[0]-.5
    aspect=pair.shape[0]/pair.shape[1]
    best=seed
    best_score=0.
    # Vary width and position together, then tune the height independently.
    for step,radius,scales,heights in ((max(2,round(w*.045)),4,np.arange(.72,1.46,.06),[1.]),
                                       (max(1,round(w*.014)),2,np.arange(.94,1.07,.03),[.88,1.,1.12]),
                                       (1,2,[.98,.99,1.,1.01,1.02],[.96,1.,1.04])):
        l,t,u,v=best
        xc,yc=l+u/2,t+v/2
        for k in scales:
            tw=round(u*k)
            if not .67*w<=tw<=1.50*w: continue
            for factor in heights:
                th=max(1,round(tw*(v/u if step==1 else aspect)*factor))
                if not .72*aspect*tw<=th<=1.27*aspect*tw: continue
                xs=np.arange(-radius,radius+1)*step+round(xc-tw/2)
                ys=np.arange(-radius,radius+1)*step+round(yc-th/2)
                xs=xs[(xs>=left)&(xs+tw<=right)&(np.abs(xs+tw/2-cx)<=sx)]
                ys=ys[(ys>=top)&(ys+th<=bottom)&(np.abs(ys+th/2-cy)<=sy)]
                if not len(xs) or not len(ys): continue
                ix=np.minimum(tw-1,((fx+.5)*tw).astype(int))[None,:]+xs[:,None]-left
                iy=np.minimum(th-1,((fy+.5)*th).astype(int))[None,:]+ys[:,None]-top
                after=error(np.abs(target[iy[:,None],ix[None,:],:3]-rgb).max(axis=3))
                gain=(before[iy[:,None],ix[None,:]]-after).mean(axis=2)
                scores=gain*tw*th/(w*h)
                j,i=np.unravel_index(np.argmax(scores),scores.shape)
                if scores[j,i]>best_score:
                    best_score=scores[j,i]
                    best=[int(xs[i]),int(ys[j]),tw,th]
    if best_score<=.09 or best==seed: return seed
    # Verify both finalists on the same pixels. Count the net change in matched
    # pixels vs the blank face, so that off-target marks have a real cost.
    def verified_gain(rect):
        l,t,u,v=rect
        if min(l,t)<0 or max(l+u,t+v)>s: return -1
        r=np.s_[t:t+v,l:l+u]
        goal=ref[r][:,:,:3].astype(np.int16)
        ground=blank[r][:,:,:3].astype(np.int16)
        sprite=cv.resize(pair,(u,v),interpolation=cv.INTER_LINEAR)
        alpha=sprite[:,:,3:4].astype(np.float32)/255
        painted=ground+(sprite[:,:,:3]-ground)*alpha
        before_ok=np.max(np.abs(ground-goal),axis=2)<=25
        after_ok=np.max(np.abs(painted-goal),axis=2)<=25
        return np.count_nonzero(after_ok)-np.count_nonzero(before_ok)
    return best if verified_gain(best)>verified_gain(seed) else seed


def pair_geometry(sprite):
    """Horizontal separation and midpoint, normalized to the visible pair."""
    h,w=sprite.shape[:2]
    _,_,stats,_=cv.connectedComponentsWithStats((sprite[:,:,3]>105).astype(np.uint8))
    largest=sorted(stats[1:].tolist(),key=lambda p:-p[4])[:2]
    if len(largest)<2: return None
    l,r=sorted(largest)
    distance=(r[0]+r[2]/2-l[0]-l[2]/2)/w
    midpoint=(l[0]+l[2]/2+r[0]+r[2]/2)/(2*w)
    if .39<distance<.86 and .35<midpoint<.65:
        return distance,midpoint


def pair_spacing(sprite):
    pair=pair_geometry(sprite)
    return pair[0] if pair else None


def resolve_overlap(tiles,head_rect,body_rect,allow_front=True):
    """Choose which source pixel to show using Natural as evidence, never as a patch.

    Tile order at runtime is fixed. Where the collar is in front of back hair,
    trim the occluded part of the hair. A wire in front of clothes is fixed to
    that surface so a moving rear accessory will never expose a transparent gap.
    """
    size=tiles.shape[0]//2
    ref,back,head,body=[tiles[:size,j*size:(j+1)*size] for j in range(4)]
    hx,hy,hw,hh=head_rect
    bx,by,bw,bh=body_rect
    top=max(by,hy+round(.56*hh))
    bottom=min(hy+hh,by+round(.40*bh))
    neck_pixels=front_pixels=0
    if bottom>top:
        roi=np.s_[top:bottom,max(bx,round(bx+.17*bw)):min(size,round(bx+.83*bw))]
        h,b,r=head[roi],body[roi],ref[roi]
        overlap=(h[:,:,3]>100)&(b[:,:,3]>220)&(r[:,:,3]>150)
        if overlap.any():
            dh=cv.absdiff(h,r)[:,:,:3].max(axis=2).astype(np.float32)
            db=cv.absdiff(b,r)[:,:,:3].max(axis=2).astype(np.float32)
            win=overlap & (db+10<dh) & (db<66)
            radius=max(1,round(size/390))
            votes=cv.GaussianBlur(((dh-db)*overlap).astype(np.float32),(0,0),radius)
            take=win | (overlap & (votes>12) & (db<dh+4))
            # Only apply sizeable patches with local support at a neck crossing.
            n,ids,stats,_=cv.connectedComponentsWithStats(take.astype(np.uint8))
            keep=(stats[:,4]>=max(8,round(size*size*.0001)))
            keep[0]=False
            selected=keep[ids]
            if selected.sum()>.0015*size*size:
                # A crossing should expose a continuous collar without islands
                # of hair. Keep the chin outline at the upper boundary.
                selected=cv.morphologyEx(selected.astype(np.uint8),cv.MORPH_CLOSE,
                                         np.ones((5,5),np.uint8)).astype(bool)
                # Include the antialiased bottom edge of the hair, otherwise
                # a thin dotted line survives across the shirt.
                selected=np.maximum.accumulate(selected,axis=0)&(h[:,:,3]>0)&(b[:,:,3]>220)
                selected &= ~((dh<20)&(db>55)&(votes<0)&(h[:,:,3]>100))
                h[:,:,3][selected]=0
                neck_pixels=int(selected.sum())
    if allow_front:
        # Only thin ornaments which the generator drew *across* the torso.
        mask=back[:,:,3]>150
        if 0<mask.sum()<size*size*.10:
            y,x=np.nonzero(mask & (body[:,:,3]>240) & (head[:,:,3]<20))
            if len(x)>0:
                dr=ref[y,x,:3].astype(np.int16)
                db=np.abs(dr-body[y,x,:3]).max(axis=1)
                da=np.abs(dr-back[y,x,:3]).max(axis=1)
                vote=(da+12<db)&(da<70)
                if vote.sum()>max(.16*len(x),size*size*.0008):
                    support=np.zeros_like(mask,dtype=np.uint8)
                    support[y[vote],x[vote]]=1
                    area=cv.dilate(cv.morphologyEx(support,cv.MORPH_CLOSE,np.ones((5,5),np.uint8)),
                                   np.ones((5,5),np.uint8))
                    select=(area[y,x]>0)&((da<db+15)|(db>50))
                    body[y[select],x[select],:3]=back[y[select],x[select],:3]
                    front_pixels=int(select.sum())
    return neck_pixels,front_pixels

