import sys
from pathlib import Path
if not __package__:sys.path.append(str(Path(__file__).resolve().parent.parent))
from language import tr,EN,LANG,adapt_voice
"""Render the PuchiTomo eight-cell parts layout using placements embedded in the PNG."""
import math
import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap


def bounds(image,x,side):
    tile=image.copy(x,0,side,side).convertToFormat(QImage.Format.Format_Alpha8)
    alpha=np.frombuffer(tile.constBits(),np.uint8).reshape(side,tile.bytesPerLine())[:,:side]
    mask=alpha>105
    rows=np.flatnonzero(mask.any(axis=1))
    cols=np.flatnonzero(mask.any(axis=0))
    if not len(rows): return None
    return QRect(int(cols[0]),int(rows[0]),int(cols[-1]-cols[0]+1),int(rows[-1]-rows[0]+1))


def offset10(layout,key):
    """Optional residuals keep v1 rectangle coordinates readable by older clients."""
    offsets=layout.get('offsets_10',{})
    pair=offsets.get(key) if isinstance(offsets,dict) else None
    if isinstance(pair,list) and len(pair)==2 and all(type(n) is int and -5<=n<=5 for n in pair):
        return tuple(pair)
    return (0,0)


def shifted(pixmap,delta):
    # Qt rounds a pure translation to whole pixels even with SmoothPixmapTransform.
    # Blend premultiplied channels once on load, never resample a previous edit.
    if delta==(0,0): return pixmap
    image=pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    pixels=np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.width(),4)
    for axis,amount in enumerate(delta):
        if not amount: continue
        a=pixels.swapaxes(0,1) if axis==0 else pixels
        if amount<0: a=a[::-1]
        weight=abs(amount)
        values=a.astype(np.uint16)
        result=values*(10-weight)
        result[1:]+=values[:-1]*weight
        a[:]=(result+5)//10
    return QPixmap.fromImage(image)


def spaced_pair(piece,target,side,requested):
    """Move the two rendered halves by whole pixels. Never stretch either side."""
    w,h=target.width(),target.height()
    if w<2:
        return piece,target,(0,0)
    # Use the same rasterization as a normal draw before moving any pixels.
    raster=QPixmap(w,h)
    raster.fill(Qt.GlobalColor.transparent)
    p=QPainter(raster)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(raster.rect(),piece)
    p.end()
    im=raster.toImage().convertToFormat(QImage.Format.Format_Alpha8)
    alpha=np.frombuffer(im.constBits(),np.uint8).reshape(h,im.bytesPerLine())[:,:w]
    ink=alpha.max(axis=0)>20
    mid=w//2
    left=np.flatnonzero(ink[:mid])
    right=np.flatnonzero(ink[mid:])
    if not len(left) or not len(right):
        return piece,target,(0,0)
    # Avoid cutting a long eye in asymmetric pairs. Find a nearby clear seam.
    if ink[mid-1] and ink[mid]:
        clear=np.flatnonzero(~ink)
        if not len(clear):
            return piece,target,(0,0)
        mid=int(clear[np.argmin(abs(clear-mid))])
        if abs(mid-w//2)>w*.18 or not ink[:mid].any() or not ink[mid:].any():
            return piece,target,(0,0)
        left=np.flatnonzero(ink[:mid])
        right=np.flatnonzero(ink[mid:])
    blank=mid+int(right[0])-int(left[-1])-1
    limits=(-min(blank,w//2),2*min(target.left(),side-1-target.right()))
    gap=max(limits[0],min(requested,limits[1]))
    if not gap:
        return piece,target,limits
    dx1,dx2=-(gap//2),(gap+1)//2
    pad1,pad2=max(0,-dx1),max(0,dx2)
    pair=QPixmap(w+pad1+pad2,h)
    pair.fill(Qt.GlobalColor.transparent)
    p=QPainter(pair)
    p.drawPixmap(pad1+dx1,0,raster,0,0,mid,h)
    p.drawPixmap(pad1+mid+dx2,0,raster,mid,0,w-mid,h)
    p.end()
    return pair,target.adjusted(-pad1,0,pad2,0),limits


class PartsSheet:
    emotions = ('natural', 'joy', 'angry', 'sad', 'surprise', 'sleepy')

    def __init__(self, image, layout):
        side = image.width() // 4
        if not side or image.width() != side * 4 or image.height() != side * 2:
            raise ValueError(tr('パーツシートは4列×2行の正方形マスで作成してください。','Use a sheet with four columns and two rows of square cells.'))
        if not isinstance(layout, dict):
            raise ValueError(tr('パーツシートの配置情報を読み込めません。','Cannot read part positions.'))
        self.side = side
        self.facing = layout.get('facing', 'front')
        self.grabbed_facing = layout.get('grabbed_facing', self.facing)
        atlas = QPixmap.fromImage(image)
        whole=layout.get('base_mode')=='whole'
        base=side if whole and layout.get('base_column')==2 else 2*side
        rear=3*side-base
        self.accessory = shifted(atlas.copy(rear, 0, side, side),offset10(layout,'accessory'))
        self.rear_box=bounds(image,rear,side)
        self.has_back=self.rear_box is not None
        self.head = shifted(atlas.copy(base, 0, side, side),offset10(layout,'head'))
        self.body = shifted(atlas.copy(side * 3, 0, side, side),offset10(layout,'body'))
        self.foreground = self.body if layout.get('base_mode') == 'whole' else None
        self.float_front = self.foreground is not None and layout.get('float_front') is True
        self.front_box=bounds(image,3*side,side) if whole else None
        self.breath=layout.get('breath',2)
        if type(self.breath) is not int or not 0<=self.breath<=5: self.breath=2
        # Keep the feet below the ankle still even when the shoes differ in height.
        figure=bounds(image,base if whole else 3*side,side) or QRect(0,0,side,side)
        self.ground=max(1,figure.bottom()-round(.075*figure.height()))
        self.margin=max(0,min(figure.left(),side-figure.right()-1)-1)
        self.grabbed = atlas.copy(side * 3, side, side, side)
        self.details = {}
        self.pair_ranges={}
        gaps=layout.get('pair_gaps',{})
        for name, count in (('eyes', 7), ('mouth', 7), ('brows', 6)):
            entries = layout.get(name)
            if not isinstance(entries, list) or len(entries) != count:
                raise ValueError(f'{name} の配置は{count}種類必要です。')
            self.details[name] = []
            for index, entry in enumerate(entries):
                if (not isinstance(entry, list) or len(entry) != 8
                        or any(type(n) is not int or not 0 <= n <= image.width() for n in entry)):
                    raise ValueError(f'{name} の配置情報を確認してください。')
                source = QRect(*entry[:4])
                target = QRect(*entry[4:])
                if (not source.isValid() or not image.rect().contains(source)
                        or not target.isValid() or not self.head.rect().contains(target)):
                    raise ValueError(f'{name} の配置が画像の範囲を超えています。')
                piece = atlas.copy(source)
                # Thin line art may have a light matte from a keyed background.
                ink = layout.get(name + '_ink')
                if isinstance(ink, str) and index < 6 and QColor(ink).isValid():
                    painter = QPainter(piece)
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                    painter.fillRect(piece.rect(), QColor(ink))
                    painter.end()
                delta=offset10(layout,f'{name}.{index}')
                if name in ('eyes','brows'):
                    key=f'{name}.{index}'
                    gap=gaps.get(key) if isinstance(gaps,dict) else None
                    piece,target,limits=spaced_pair(piece,target,side,gap if type(gap) is int else 0)
                    self.pair_ranges[key]=limits
                if delta!=(0,0):
                    # One transparent pixel on every edge for the filtered outline.
                    padded=QPixmap(target.width()+2,target.height()+2)
                    padded.fill(Qt.GlobalColor.transparent)
                    painter=QPainter(padded)
                    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    painter.drawPixmap(QRect(1,1,target.width(),target.height()),piece)
                    painter.end()
                    piece=shifted(padded,delta)
                    target=target.adjusted(-1,-1,1,1)
                self.details[name].append((piece, target))

    def render(self, emotion, mouth_open=False, eyes_closed=False, background=True, *, foreground=True, seconds=None):
        if emotion == 'grabbed':
            return self.grabbed
        if seconds is not None and self.breath:
            core=self.render(emotion,mouth_open,eyes_closed,False,foreground=False)
            frame=QPixmap(self.side,self.side)
            frame.fill(Qt.GlobalColor.transparent)
            painter=QPainter(frame)
            self.paint_motion(painter,frame.rect(),core,seconds,background,foreground)
            painter.end()
            return frame
        index = self.emotions.index(emotion) if emotion in self.emotions else 0
        result = QPixmap(self.side, self.side)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if background:
            painter.drawPixmap(0, 0, self.accessory)
        if self.foreground is None:
            painter.drawPixmap(0, 0, self.body)
        painter.drawPixmap(0, 0, self.head)
        transform = getattr(self, 'face_transform', None)
        if transform is not None:
            painter.setTransform(transform)
        for name, selection in [('eyes', 6 if eyes_closed else index),
                                ('brows', index), ('mouth', 6 if mouth_open else index)]:
            piece, target = self.details[name][selection]
            painter.drawPixmap(target, piece)
        if transform is not None:
            painter.resetTransform()
        if foreground and self.foreground is not None:
            painter.drawPixmap(0, 0, self.foreground)
        painter.end()
        return result

    def paint_motion(self,painter,rect,core,seconds,back=True,front=True):
        """Same timed pose for SheetLab and the desktop, independent of FPS."""
        phase=seconds*math.tau/4.4
        level=self.breath
        sway=min(.0055*level,self.margin/self.side)*(.85*math.sin(phase)+.15*math.sin(phase*2))
        dy=.0013*level*(1-math.cos(phase))/2
        bottom=round(rect.height()*self.ground/self.side)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(rect.topLeft())
        canvas=QRect(0,0,rect.width(),rect.height())
        painter.setClipRect(canvas,Qt.ClipOperation.IntersectClip)
        # Apply the same torso transform to the attachment points. Only the
        # loose ends rotate independently, with a slight phase lag.
        def torso():
            painter.translate(0,bottom)
            painter.shear(sway,0)
            painter.scale(1,1-dy)
            painter.translate(0,-bottom)

        def ornament(pix,box,behind):
            painter.save()
            torso()
            if not behind and self.float_front:
                painter.translate(0,.002*level*rect.height()*math.sin(phase-.55))
            else:
                x=box.center().x()*rect.width()/self.side
                y=(box.top()+box.height()*(.32 if behind else .08))*rect.height()/self.side
                painter.translate(x,y)
                painter.rotate(level*(.85 if behind else 1.1)*math.sin(phase-(.45 if behind else .7)))
                painter.translate(-x,-y)
            painter.drawPixmap(canvas,pix)
            painter.restore()

        if back and self.rear_box is not None:
            ornament(self.accessory,self.rear_box,True)
        painter.save()
        painter.setClipRect(QRect(0,0,canvas.width(),bottom),Qt.ClipOperation.IntersectClip)
        torso()
        painter.drawPixmap(canvas,core)
        painter.restore()
        painter.save()
        painter.setClipRect(QRect(0,bottom,canvas.width(),canvas.height()-bottom),Qt.ClipOperation.IntersectClip)
        painter.drawPixmap(canvas,core)
        painter.restore()
        if front and self.front_box is not None:
            ornament(self.foreground,self.front_box,False)
        painter.restore()
