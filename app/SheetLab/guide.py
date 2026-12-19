import sys
from pathlib import Path
if not __package__:sys.path.append(str(Path(__file__).resolve().parent.parent))
from language import tr,EN,LANG,adapt_voice
"""First-run walkthrough, shared by the standalone and embedded editors."""
from PySide6.QtCore import Qt, QRectF, QPoint, QSettings, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)


class Guide(QWidget):
    def __init__(self, lab, settings=None):
        super().__init__(lab)
        self.lab=lab
        self.settings=settings if settings is not None else QSettings(
            QSettings.Format.IniFormat,QSettings.Scope.UserScope,'PuchiTomo','SheetLab')
        self.steps=[
            (tr('シートを追加する','Add a sheet'),lab.add_button,lab.add_button,
             tr('「＋ 追加」で生成したシートを選びます。画像をこの画面にドラッグしても開けます。\n\n'
             '②に口が残ったら、Geminiに「②に口が残っています。②の口だけ消してください」と伝えてください。','Add a generated sheet or drop it here.\n\nIf ② still has a mouth, ask Gemini to remove only the mouth in ②.')),
            (tr('目の位置と大きさを合わせる','Match the eyes'),lab.adjust_title,lab.up,
             tr('「顔を拡大」かホイールで拡大し、右ドラッグで表示位置を動かします。「全身」で元に戻ります。\n\n'
             '右の絵で目や口を左ドラッグします。目と眉は「左右の間隔」も調整できます。Ctrl+Z で元に戻せます。','Zoom to face or use the wheel. Right-drag to pan. Fit resets the view.\n\nDrag parts on the right. Adjust eye or brow spacing. Ctrl+Z undoes edits.')),
            (tr('名前を付けて保存する','Save your character'),lab.name,lab.export,
             tr('「保存」でぷちとも用PNGを作ります。元画像は残ります。','Save exports a PuchiTomo PNG and keeps the original.')
             + (tr('\n\n続いて名前と表情を確認して「登録」。PNGだけ保存する場合は「キャンセル」を選びます。','\n\nCheck the name and expressions, then click Register. Cancel keeps just the PNG.')
                if not lab.manage.isHidden() else ''))]
        self.hide()
        self.spot=QRectF()
        self.card=QFrame(self)
        self.card.setObjectName('guide')
        self.card.setStyleSheet("""
            QFrame#guide {background:white; border:1px solid #d4e1e7; border-radius:14px;}
            QLabel#step {color:#116c63; font-weight:bold;}
            QLabel#title {font-size:13pt; font-weight:bold; color:#123447;}
            QPushButton#skip {border:none; color:#506879; padding:2px 5px;}
            QPushButton#skip:hover {background:#e9f2f4;}
        """)
        layout=QVBoxLayout(self.card)
        layout.setContentsMargins(21,15,21,19)
        layout.setSpacing(12)
        top=QHBoxLayout()
        self.count=QLabel()
        self.count.setObjectName('step')
        top.addWidget(self.count)
        top.addStretch()
        self.skip=QPushButton(tr('閉じる  ×','Close ×'))
        self.skip.setObjectName('skip')
        self.skip.clicked.connect(self.finish)
        top.addWidget(self.skip)
        layout.addLayout(top)
        self.title=QLabel()
        self.title.setObjectName('title')
        layout.addWidget(self.title)
        self.text=QLabel()
        self.text.setWordWrap(True)
        layout.addWidget(self.text)
        actions=QHBoxLayout()
        self.opt_out=QCheckBox(tr('次回から表示しない','Do not show again'))
        actions.addWidget(self.opt_out)
        actions.addStretch()
        self.prev=QPushButton(tr('戻る','Back'))
        self.prev.clicked.connect(lambda:self.show_step(self.index-1))
        self.next=QPushButton()
        self.next.setObjectName('primary')
        self.next.clicked.connect(lambda:self.show_step(self.index+1))
        actions.addWidget(self.prev)
        actions.addWidget(self.next)
        layout.addLayout(actions)

    def start(self,automatic=False):
        self.hidden_next_time=self.settings.value('hideGuide',False,type=bool)
        if automatic and self.hidden_next_time: return
        self.opt_out.setChecked(self.hidden_next_time)
        self.shortcuts=[key for key in self.lab.findChildren(QShortcut) if key.isEnabled()]
        for key in self.shortcuts: key.setEnabled(False)
        self.scroll=self.lab.panel.verticalScrollBar().value()
        self.setGeometry(self.lab.rect())
        self.raise_()
        self.show()
        self.show_step(0)

    def show_step(self,index):
        if index>=len(self.steps):
            self.finish()
            return
        self.index=max(0,index)
        title,_,_,body=self.steps[self.index]
        self.title.setText(title)
        self.text.setText(body)
        self.count.setText(tr('キャラクター作成の使い方','Character creator')+f'    {self.index+1} / {len(self.steps)}')
        self.prev.setVisible(self.index>0)
        self.next.setText(tr('完了','Done') if self.index==len(self.steps)-1 else tr('次へ','Next'))
        self.next.setFocus()
        self.position()
        QTimer.singleShot(0,self.position)

    def position(self):
        if not self.isVisible(): return
        _,first,last,_=self.steps[self.index]
        panel=self.lab.panel
        if self.index==1:
            panel.verticalScrollBar().setValue(first.y()-10)
        else:
            panel.verticalScrollBar().setValue(self.scroll)
        def box(widget):
            return QRectF(widget.mapTo(self.lab,QPoint()),widget.size())
        self.spot=box(first).united(box(last)).adjusted(-6,-5,6,5)
        if self.index==1:
            self.spot=self.spot.intersected(box(panel.viewport()))
        # Japanese wrapping depends on the actual font, DPI and space to
        # the left of the controls. Measure after changing the step and width.
        room=self.width()-20
        if self.index==1:
            room=min(room,int(self.spot.left())-29)
        layout=self.card.layout()
        width=max(layout.minimumSize().width(),min(room,520))
        self.card.setFixedWidth(width)
        margins=layout.contentsMargins()
        available=self.card.contentsRect().width()-margins.left()-margins.right()
        self.text.setMinimumHeight(self.text.heightForWidth(max(1,available))
                                   + self.text.fontMetrics().lineSpacing()//2)
        layout.invalidate()
        self.card.resize(width,max(layout.minimumSize().height(),layout.totalHeightForWidth(width)))
        layout.activate()
        w,h=self.card.width(),self.card.height()
        if self.index==1:
            x,y=self.spot.left()-w-19,self.spot.center().y()-h/2
            if self.lab.sheet:
                # Leave the assembled face visible while explaining adjustments.
                x=min(x,box(self.lab.reference).center().x()-w/2)
        else:
            x,y=self.spot.center().x()-w/2,self.spot.bottom()+17
        self.card.move(round(max(10,min(x,self.width()-w-10))),round(max(8,min(y,self.height()-h-8))))
        self.update()

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade=QPainterPath()
        shade.addRect(QRectF(self.rect()))
        shade.addRoundedRect(self.spot,10,10)
        painter.fillPath(shade,QColor(9,30,45,154))
        painter.setPen(QPen(QColor('#46dfbe'),3))
        painter.drawRoundedRect(self.spot,10,10)
        painter.end()

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:
            self.finish()
        elif event.key()==Qt.Key.Key_Left:
            self.show_step(self.index-1)
        elif event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Right):
            self.show_step(self.index+1)
        else:
            super().keyPressEvent(event)

    def finish(self):
        if self.hidden_next_time!=self.opt_out.isChecked():
            self.settings.setValue('hideGuide',self.opt_out.isChecked())
            self.settings.sync()
        for key in self.shortcuts: key.setEnabled(True)
        self.hide()
        self.lab.panel.verticalScrollBar().setValue(self.scroll)
        self.lab.add_button.setFocus()
        if self.settings.status()!=QSettings.Status.NoError:
            self.lab.notice.setText(tr('使い方ガイドの表示設定を保存できませんでした。','Could not save tutorial settings.'))
