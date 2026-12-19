"""Subtle breathing with one anchored accessory cut from the Natural frame."""
import math
import time

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel


class IdleSprite(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.region = None
        self.sheet_motion = None
        self.mirrored = False
        self.drawn_by_parent = False
        self.layers_key = None
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.update)
        self.started = time.monotonic()

    def set_motion_region(self, region):
        if self.region != region:
            self.region = region
            self.layers_key = None
            self.started = time.monotonic()
            self.update()
        self.sync_timer()

    def sync_timer(self):
        if (self.region or self.sheet_motion is not None) and self.isVisible():
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_timer()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def set_mirrored(self, value):
        if self.mirrored != value:
            self.mirrored = value
            self.update()

    def paintEvent(self, event):
        if self.drawn_by_parent:
            return
        if self.sheet_motion is not None or self.mirrored:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            rect = self.contentsRect()
            if self.mirrored:
                painter.translate(self.width(), 0)
                painter.scale(-1, 1)
            if self.sheet_motion is not None:
                self.sheet_motion.paint_motion(painter,rect,self.pixmap(),time.monotonic()-self.started)
            else:
                painter.drawPixmap(rect,self.pixmap())
            painter.end()
            return
        if not self.region:
            return super().paintEvent(event)
        pix = self.pixmap()
        if pix.isNull():
            return super().paintEvent(event)
        painter = QPainter(self)
        self.draw_idle(painter, pix, time.monotonic() - self.started)
        painter.end()

    def set_sheet_motion(self,parts):
        if self.sheet_motion is not parts:
            self.sheet_motion=parts
            self.sync_timer()
            self.update()

    def draw_idle(self, painter, pix, seconds):
        key = (pix.cacheKey(), self.region)
        if self.layers_key != key:
            left, top, width, height, pivot_x, pivot_y = self.region
            side = pix.width()
            rect = QRect(round(left*side), round(top*side), round(width*side), round(height*side))
            self.tip = pix.copy(rect)
            self.body = pix.copy()
            erase = QPainter(self.body)
            erase.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            erase.fillRect(rect, Qt.GlobalColor.transparent)
            erase.end()
            self.origin = rect.topLeft()
            self.pivot = (pivot_x*side, pivot_y*side)
            self.layers_key = key

        phase = math.tau * seconds / 4.4
        # Scale from the feet. The loose end follows with a small phase lag.
        breath = (1 - math.cos(phase)) / 2
        angle = 4.0 * math.sin(phase - .35) + .55 * math.sin(phase * 2 + .7)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(0, pix.height())
        painter.scale(1, 1 - .006 * breath)
        painter.translate(0, -pix.height())
        painter.drawPixmap(0, 0, self.body)
        painter.translate(*self.pivot)
        painter.rotate(angle)
        painter.translate(-self.pivot[0], -self.pivot[1])
        painter.drawPixmap(self.origin, self.tip)
        painter.restore()
