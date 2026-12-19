"""Shared drag motion for the desktop mascot and SheetLab's Grabbed preview."""
import math
import time
from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QPainter


def grab_point(pix):
    image=pix.toImage()
    if image.hasAlphaChannel():
        for y in range(image.height()):
            xs=[x for x in range(image.width()) if image.pixelColor(x,y).alpha()>=180]
            if len(xs)>=3:
                return ((xs[0]+xs[-1])/2+.5,y+.5)
    return (image.width()*.5,image.height()*.08)


class Swing:
    def __init__(self,widget):
        self.timer=QTimer(widget)
        self.timer.setInterval(16)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.repaint=widget.update
        self.reset()

    def reset(self):
        self.timer.stop()
        self.x=None
        self.angle=self.velocity=0.

    def move(self,x,size):
        if self.x is not None and x!=self.x:
            # A rightward displacement leaves the feet lagging to the left.
            delta=74*(x-self.x)/max(1,size)
            self.angle=max(-30.,min(30.,self.angle+delta))
            if not self.timer.isActive():
                self.last=time.monotonic()
                self.timer.start()
            self.repaint()
        self.x=x

    def tick(self):
        now=time.monotonic()
        self.advance(now-self.last)
        self.last=now
        self.repaint()

    def advance(self,dt):
        # Substeps keep the damped pendulum stable during irregular frames.
        dt=min(dt,.5)
        while dt>0:
            step=min(dt,1/120)
            self.velocity-=(91*self.angle+4.9*self.velocity)*step
            self.angle+=self.velocity*step
            if abs(self.angle)>30:
                self.angle=math.copysign(30,self.angle)
                self.velocity=0.
            dt-=step
        if abs(self.angle)<.06 and abs(self.velocity)<.5:
            self.angle=self.velocity=0.
            self.timer.stop()

    def paint(self,painter,pix,point,anchor,size,mirrored=False):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(QPointF(point))
        painter.rotate(self.angle)
        if mirrored: painter.scale(-1,1)
        painter.drawPixmap(QRectF(-anchor.x(),-anchor.y(),size,size),pix,QRectF(pix.rect()))
        painter.restore()
