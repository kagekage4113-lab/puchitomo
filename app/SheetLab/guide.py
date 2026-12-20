import sys
from pathlib import Path
if not __package__:sys.path.append(str(Path(__file__).resolve().parent.parent))
from language import tr,EN,LANG,adapt_voice
"""First-run walkthrough, shared by the standalone and embedded editors."""
from PySide6.QtCore import Qt, QRectF, QPoint, QUrl, QSettings, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QShortcut, QDesktopServices, QRegion
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)


class Guide(QWidget):
    PROMPT, GENERATE, IMPORT, ADJUST, SAVE = range(5)

    def __init__(self, lab, settings=None):
        super().__init__(lab)
        self.lab=lab
        self.settings=settings if settings is not None else QSettings(
            QSettings.Format.IniFormat,QSettings.Scope.UserScope,'PuchiTomo','SheetLab')
        self.steps=[
            (tr('立ち絵を用意して、指示文をコピー','Choose your artwork and copy the prompt'), lab.front, lab.copy_button,
             tr('全身が写ったイラストを1枚用意します。ぷちねこのように正面を向かせるには、下のチェックを入れて「正面のプロンプトをコピー」を押します。',
                'Choose one full-body illustration. For a front-facing character like Puchineko, check the box below and click “Front · Copy prompt”.')),
            (tr('Geminiでシートを作る','Make a sheet in Gemini'), lab.copy_button, lab.copy_button,
             tr('Geminiの新しいチャットに元の立ち絵を1枚添付し、同じ入力欄に指示文を貼り付けて（Ctrl+V）送信します。Googleに送信してよい絵を使ってください。生成画像にマウスを合わせ「フルサイズでダウンロード」を押してから「次へ」。',
                'In a new Gemini chat, attach just the original illustration. Paste the prompt in the same message (Ctrl+V) and send it. Use artwork you can share with Google. Hover over the result, choose “Download full size”, then select Next.')),
            (tr('フルサイズで保存して、ここにドロップ','Download at full size and drop here'), lab.add_button, lab.add_button,
             tr('生成画像にマウスを合わせ「フルサイズでダウンロード」を押します。ダウンロードフォルダーから横長の画像ファイルをこの画面にドラッグし、ボタンを離します。「＋ 追加」でも開けます。',
                'Hover over the generated image and choose “Download full size”. Drag the entire sheet file from Downloads onto this window. Keep the original file intact.')),
            (tr('表情を確認して位置を合わせる','Check the face and adjust'),lab.adjust_title,lab.up,
             tr('「閉じる」で操作できます。「顔を拡大」かホイールで拡大し、右の絵で目や口をドラッグします。目と眉は「左右の間隔」で調整。右ドラッグで表示を移動、Ctrl+Zで元に戻します。',
                'Close this guide to edit. Zoom to face or use the wheel. Drag parts on the right. Adjust eye or brow spacing. Right-drag to pan. Ctrl+Z undoes edits.')),
            (tr('名前を付けて保存する','Name and save'),lab.name,lab.export,
             tr('「完了」で案内を閉じます。ポーズが必要なら「ポーズを追加」へ。名前を入力して「保存」でPNGを作成します。',
                'Click Done. Use Add poses if desired. Enter a name and click Save to create your PNG.')
             + (tr(' 表情を確認して「登録」し、本体の「設定 → キャラクター」で選んで「切り替え」。PNGだけ残すには「キャンセル」を選びます。',
                   ' Check the preview and click Register. Select your character in Settings → Character and click Switch. Cancel keeps just the PNG.')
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
        self.direction=QCheckBox(lab.front.text())
        self.direction.toggled.connect(lab.front.setChecked)
        lab.front.toggled.connect(self.direction.setChecked)
        self.direction.setChecked(lab.front.isChecked())
        self.direction.toggled.connect(self.update_prompt)
        layout.addWidget(self.direction)
        tools=QHBoxLayout()
        self.action=QPushButton()
        self.action.clicked.connect(self.perform)
        tools.addWidget(self.action)
        self.practice=QPushButton(tr('見本で練習','Try sample'))
        self.practice.clicked.connect(lab.samples)
        tools.addWidget(self.practice)
        self.manual=QPushButton(tr('ぷちねこの作例を見る','Illustrated guide'))
        self.manual.clicked.connect(self.open_manual)
        tools.addWidget(self.manual)
        layout.addLayout(tools)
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

    def open_manual(self):
        page=self.lab.base/tr('Guide-creator.html','Guide-creator-en.html')
        if not page.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(page))):
            self.text.setText(tr('図解を開けませんでした。「次へ」で手順を確認できます。','Could not open the illustrated guide. Select Next to continue.'))
            self.position()

    def update_prompt(self):
        if self.isVisible() and self.index==self.PROMPT:
            self.action.setText(self.lab.copy_button.text())

    def copied(self):
        self.show_step(self.GENERATE)
        self.text.setText(tr('コピーしました。','Prompt copied. ')+self.steps[self.GENERATE][3])
        self.position()

    def perform(self):
        if self.index==self.PROMPT:
            self.lab.copy_prompt()
        elif self.index==self.GENERATE:
            if not QDesktopServices.openUrl(QUrl('https://gemini.google.com/')):
                self.text.setText('https://gemini.google.com/\n'+self.steps[self.index][3])
                self.position()
        elif self.index==self.IMPORT:
            self.lab.browse()
        elif self.index==self.ADJUST:
            self.finish()
            self.lab.focus_face()

    def start(self,automatic=False):
        self.hidden_next_time=self.settings.value('hideGuide',False,type=bool)
        if automatic and self.hidden_next_time: return
        self.opt_out.setChecked(self.hidden_next_time)
        self.shortcuts=[key for key in self.lab.findChildren(QShortcut) if key.isEnabled()]
        for key in self.shortcuts: key.setEnabled(False)
        self.scroll=self.lab.panel.verticalScrollBar().value()
        self.index=self.PROMPT
        self.setGeometry(self.lab.rect())
        self.raise_()
        self.show()
        self.show_step(self.ADJUST if self.lab.sheet else self.PROMPT)

    def show_step(self,index):
        if index>=len(self.steps):
            self.finish()
            return
        self.index=max(0,index)
        title,_,_,body=self.steps[self.index]
        self.title.setText(title)
        self.text.setText(body)
        self.practice.setVisible(self.index in (self.PROMPT,self.IMPORT) and not self.lab.example.isHidden())
        self.direction.setVisible(self.index==self.PROMPT)
        actions={self.PROMPT:self.lab.copy_button.text(),
                 self.GENERATE:tr('Geminiを開く','Open Gemini'),
                 self.IMPORT:self.lab.add_button.text(),
                 self.ADJUST:tr('閉じて顔を拡大','Close and zoom to face')}
        self.action.setVisible(self.index in actions and (self.index!=self.ADJUST or bool(self.lab.sheet)))
        self.action.setText(actions.get(self.index,''))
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
        if self.index==self.ADJUST:
            panel.verticalScrollBar().setValue(first.y()-10)
        else:
            panel.verticalScrollBar().setValue(self.scroll)
        def box(widget):
            return QRectF(widget.mapTo(self.lab,QPoint()),widget.size())
        self.spot=box(first).united(box(last)).adjusted(-6,-5,6,5)
        if self.index==self.ADJUST:
            self.spot=self.spot.intersected(box(panel.viewport()))
        # Japanese wrapping depends on the actual font, DPI and space to
        # the left of the controls. Measure after changing the step and width.
        room=self.width()-20
        if self.index==self.ADJUST:
            room=min(room,int(self.spot.left())-29)
        # Keep highlighted controls clickable through the walkthrough.
        mask=QRegion(self.rect())
        if self.index in (self.PROMPT,self.GENERATE,self.IMPORT):
            for control in (first,last):
                mask=mask.subtracted(QRegion(box(control).toRect()))
        self.setMask(mask)
        layout=self.card.layout()
        self.text.setMinimumHeight(0)
        layout.invalidate()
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
        if self.index==self.ADJUST:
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
