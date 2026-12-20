import sys
from pathlib import Path
if not __package__:sys.path.append(str(Path(__file__).resolve().parent.parent))
from language import tr,EN,LANG,adapt_voice
"""PuchiTomo SheetLab. No mascot, accounts, TTS or network."""
import copy
import numpy as np
import sys
import time
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, QSize, QTimer, Signal, QPointF, QEvent
from PySide6.QtGui import QColor, QPainter, QPen, QIcon, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication,QWidget,QLabel,QPushButton,QComboBox,
    QCheckBox,QHBoxLayout,QVBoxLayout,QGridLayout,QFrame,QFileDialog,QToolButton,
    QScrollArea,QMessageBox,QButtonGroup,QSpinBox,QDoubleSpinBox,QSizePolicy,QLineEdit,QSlider)
if __package__:
    from .guide import Guide
    from .swing import Swing, grab_point
    from .assemble import Sheet, MOODS, LABEL, DETAILS, LAYERS, FACINGS, centered, transform_rect
else:
    from guide import Guide
    from swing import Swing, grab_point
    from assemble import Sheet, MOODS, LABEL, DETAILS, LAYERS, FACINGS, centered, transform_rect

ROOT=Path(__file__).resolve().parent
SAMPLE=ROOT.parent/'assets'/'creator-sheet.png'
FRONT_DIRECTION = (
    '画面の真正面向き。原画の角度にかかわらず、①②⑧の顔と胸はまっすぐこちらに向けます。'
    '両肩は同じ奥行きで、襟と胸元の中心は胴の中央に置きます。'
    '鼻と口を顔の中央に置き、左右の目は同じ高さ、同じ遠近感にそろえます。'
    '①の視線はこちらに向け、⑤⑥⑦も正面から見た配置に合わせます。⑧は正面を保ちつつ少し前に傾きます。'
    '左右で異なる瞳や装飾の特徴は原画どおりです。'
)


def generation_prompt(front):
    if EN:
        direction=('Face straight toward the viewer. Center the nose and mouth and keep shoulders equally visible.' if front else
                   'Turn the face, eyes and chest toward the LEFT EDGE of the image, even if the source faces right. The nose and mouth sit left of the head center. Show both eyes in a three-quarter view.')
        return (ROOT/'Gemini-en.txt').read_text(encoding='utf8').format(direction=direction)
    text = (ROOT / 'Gemini-パーツシート生成.txt').read_text(encoding='utf-8-sig')
    if not front:
        return text
    before, heading, rest = text.partition('【向き】\n')
    _, divider, after = rest.partition('\n\n')
    if not heading or not divider:
        raise ValueError(tr('プロンプトの【向き】欄を確認してください。','Check the direction section.'))
    return before + heading + FRONT_DIRECTION + divider + after

STYLE="""
QWidget {font: 10pt "Yu Gothic UI"; color:#202e43;}
QWidget#app {background:#f1f4f7;}
QFrame#card,QScrollArea#card {background:white; border:1px solid #dbe2eb; border-radius:13px;}
QLabel#logo {font: 700 16pt "Segoe UI";color:#123447;}
QLabel#caption {color:#587184;font-size:9pt;}
QLabel#heading {font-weight:700;font-size:11pt;color:#16374a;}
QLabel#status {color:#12685e;font-weight:600;}
QPushButton,QComboBox,QSpinBox,QDoubleSpinBox,QToolButton,QLineEdit#sheetName {
 background:white; border:1px solid #cdd8e1; border-radius:7px; padding:5px 10px; min-height:21px;
}
QPushButton:hover,QToolButton:hover,QComboBox:hover {border-color:#2f928a;background:#f0fbf8;}
QPushButton:checked,QToolButton:checked {border:2px solid #1d877c; background:#e2f6ef;color:#12685e;}
QPushButton#primary {background:#116c63; color:white; font-weight:700; border:none; padding:7px 16px;}
QPushButton#primary:hover {background:#09544d;}
QPushButton:disabled,QPushButton#primary:disabled,QToolButton:disabled,QCheckBox:disabled {color:#8799a4;background:#e9eef1;}
QCheckBox {spacing:6px;}
QToolButton {padding:4px 0;font-weight:600;}
QToolTip {background:#fff;color:#16374a;padding:4px;}
"""
def label(text,style='caption'):
    widget=QLabel(text)
    widget.setObjectName(style)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget

def button(text,action,check=False):
    b=QPushButton(text)
    b.setCheckable(check)
    b.clicked.connect(action)
    return b

def row(layout,*items):
    line=QHBoxLayout()
    line.setSpacing(7)
    for item in items:
        if item is None: line.addStretch(1)
        else: line.addWidget(item)
    layout.addLayout(line)
    return line

def card(parent):
    w=QFrame()
    w.setObjectName('card')
    layout=QVBoxLayout(w)
    layout.setContentsMargins(14,12,14,12)
    layout.setSpacing(9)
    parent.addWidget(w,1)
    return layout


class Canvas(QWidget):
    def __init__(self,editor,edit):
        super().__init__()
        self.editor=editor
        self.edit=edit
        self.image=self.anchor=None
        self.pan=None
        self.swing=Swing(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setMinimumSize(170,160)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if edit else Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor if edit else Qt.CursorShape.PointingHandCursor)

    def area(self):
        n=min(self.width(),self.height())-12
        if self.edit and self.editor.mood==6:
            # Keep the same scale when picking up the figure, with room for
            # the feet to swing through the sides of its original square.
            n=min(n,(self.width()-12)*.68)
        if self.editor.mood==6:
            return QRectF((self.width()-n)/2,(self.height()-n)/2,n,n)
        n*=self.editor.view_scale
        origin=QPointF(self.width()/2,self.height()/2)-self.editor.view_center*n
        return QRectF(origin.x(),origin.y(),n,n)

    def view_pos(self,pos):
        if self.edit and self.editor.preview_mirror():
            return QPointF(self.width()-pos.x(),pos.y())
        return pos

    def wheelEvent(self,event):
        e=self.editor
        if self.image is None or e.mood==6 or e.output.anchor is not None or self.pan is not None:
            event.ignore()
            return
        steps=event.angleDelta().y()/120 or event.pixelDelta().y()/80
        if not steps:
            event.ignore()
            return
        # Hold the same image point under the pointer as the scale changes.
        pos=self.view_pos(event.position())
        rect=self.area()
        scale=max(1.,min(16.,e.view_scale*2**(max(-16,min(16,steps))/4)))
        point=(pos-rect.topLeft())/rect.width()
        center=point-(point-e.view_center)*(e.view_scale/scale)
        e.set_view(scale,center)
        event.accept()

    def paintEvent(self,event):
        p=QPainter(self)
        e=self.editor
        p.fillRect(self.rect(),QColor('#edf1f5'))
        if self.image is None:
            p.setPen(QColor('#53707b'))
            p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,tr('シートをドロップ\nまたはクリックして開く','Drop a sheet here\nor click to open') if not self.edit else tr('組み立て結果','Assembly'))
            return
        rect=self.area()
        if self.swing.x is not None:
            self.swing.paint(p,self.image,self.pointer,self.pivot,self.drag_size,e.preview_mirror())
            return
        if self.edit and e.preview_mirror():
            p.translate(self.width(),0)
            p.scale(-1,1)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(rect,self.image,QRectF(self.image.rect()))
        if self.edit and e.overlay.isChecked() and e.editable():
            p.setOpacity(e.opacity.value()/100)
            p.drawPixmap(rect,e.sheet.ref,QRectF(e.sheet.ref.rect()))
            p.setOpacity(1)
        if self.edit and e.outline.isChecked() and e.editable():
            key=e.part.currentData()
            if key in DETAILS:
                x,y,w,h=e.sheet.renderer.details[key][e.variant(key)][1].getRect()
            else:
                x,y,w,h=e.active()[1]
            k=rect.width()/e.sheet.side
            p.setPen(QPen(QColor('#008476'),1.6,Qt.PenStyle.DashLine))
            p.drawRect(QRectF(rect.x()+x*k,rect.y()+y*k,w*k,h*k))

    def pick_part(self, pos):
        """Pick visible ink in preview coordinates, allowing a few pixels for thin lines."""
        e=self.editor
        sh=e.sheet
        renderer=sh.renderer
        area=self.area()
        if not area.contains(pos):
            return None
        # Paint only the small neighbourhood under the pointer. Match PartsSheet.render
        # from front to back, including the fixed Base as an occluder.
        radius=4
        size=radius*2+1
        tile=QImage(size,size,QImage.Format.Format_ARGB32_Premultiplied)
        scale=area.width()/sh.side
        local=(pos-area.topLeft())/scale
        yy,xx=np.ogrid[-radius:radius+1,-radius:radius+1]
        distance=xx*xx+yy*yy
        free=distance<=radius*radius
        nearest=radius*radius+1
        result=None
        order=['mouth','brows','eyes','head']
        order.insert(0 if sh.whole else len(order),'body')
        order.append('accessory')
        for key in order:
            if key=='accessory' or (sh.whole and key=='body'):
                if not e.back.isChecked() or e.part.findData(key)<0:
                    continue
            if key in DETAILS:
                pix,target=renderer.details[key][e.variant(key)]
            else:
                pix=getattr(renderer,key)
                target=pix.rect()
            tile.fill(Qt.GlobalColor.transparent)
            painter=QPainter(tile)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.translate(radius+.5,radius+.5)
            painter.scale(scale,scale)
            painter.translate(-local)
            painter.drawPixmap(target,pix)
            painter.end()
            alpha=np.frombuffer(tile.constBits(),np.uint8).reshape(size,size,4)[:,:,3]
            visible=free & (alpha>45)
            if e.part.findData(key)>=0 and visible.any():
                d=distance[visible].min()
                if d==0:
                    return key
                if d<nearest:
                    nearest,result=d,key
            free &= alpha<128
            if not free.any():
                break
        return result

    def mousePressEvent(self,event):
        if self.pan is not None or self.anchor is not None: return
        if (event.button() in (Qt.MouseButton.MiddleButton,Qt.MouseButton.RightButton)
                and self.image is not None and self.editor.mood!=6 and self.editor.view_scale>1):
            self.pan=(event.button(),self.view_pos(event.position()),self.editor.view_center)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if event.button()!=Qt.MouseButton.LeftButton: return
        if self.image is None:
            self.editor.browse()
        elif self.edit and self.editor.mood==6:
            self.pointer=event.position()
            self.drag_size=self.area().width()
            self.pivot=QPointF(*grab_point(self.image))*(self.drag_size/self.image.width())
            self.swing.move(self.pointer.x(),self.drag_size)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
        elif self.edit and self.editor.editable():
            self.setFocus()
            key=self.pick_part(event.position())
            if key is None:
                return
            self.editor.part.setCurrentIndex(self.editor.part.findData(key))
            self.anchor=event.position()
            self.drag_started=False
            self.orig=self.editor.active()[1][:]
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self,event):
        if self.pan is not None:
            _,start,center=self.pan
            delta=(self.view_pos(event.position())-start)/self.area().width()
            self.editor.set_view(self.editor.view_scale,center-delta)
            return
        if self.swing.x is not None:
            self.pointer=event.position()
            self.swing.move(self.pointer.x(),self.drag_size)
            self.update()
            return
        if self.anchor is None: return
        delta=(event.position()-self.anchor)*self.editor.sheet.side/self.area().width()
        x,y,w,h=self.orig
        self.editor.move_part([x+round(delta.x(),1),y+round(delta.y(),1),w,h],quick=True)

    def mouseReleaseEvent(self,event):
        if self.pan is not None:
            if event.button()==self.pan[0]:
                self.mouseMoveEvent(event)
                self.end_drag()
            return
        if event.button()!=Qt.MouseButton.LeftButton: return
        if self.swing.x is not None:
            self.end_drag()
            return
        if self.anchor is not None:
            if event.position()!=self.anchor or self.drag_started:
                self.mouseMoveEvent(event)
            self.end_drag()
            self.editor.refresh()

    def end_drag(self):
        self.pan=None
        self.anchor=None
        self.swing.reset()
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.edit else Qt.CursorShape.PointingHandCursor)
        self.update()


class Direction(QWidget):
    currentIndexChanged=Signal(int)

    def __init__(self):
        super().__init__()
        self.group=QButtonGroup(self)
        layout=QHBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(2)
        for index,title in ((2,tr('← 左','← Left')),(1,tr('右 →','Right →'))):
            choice=QPushButton(title)
            choice.setCheckable(True)
            self.group.addButton(choice,index)
            layout.addWidget(choice)
        self.group.idClicked.connect(self.setCurrentIndex)
        self.index=0

    def currentIndex(self):
        return self.index

    def setCurrentIndex(self,index):
        if self.index==index: return
        self.index=index
        self.group.setExclusive(False)
        for choice in self.group.buttons():
            choice.setChecked(self.group.id(choice)==index)
        self.group.setExclusive(True)
        self.currentIndexChanged.emit(index)


class Lab(QWidget):
    closed = Signal()

    def __init__(self, parent=None, base=None, *, guide_settings=None):
        # Owned windows minimize to a tiny title bar on Windows. Give the creator
        # its own taskbar entry, including when launched from the settings dialog.
        flags = (Qt.WindowType.Window | Qt.WindowType.WindowTitleHint |
                 Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinMaxButtonsHint |
                 Qt.WindowType.WindowCloseButtonHint)
        if parent and parent.windowFlags() & Qt.WindowType.WindowStaysOnTopHint:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.base = Path(base) if base is not None else ROOT.parent
        if parent is not None:
            self.setWindowModality(Qt.WindowModality.ApplicationModal)
            self.setWindowIcon(parent.windowIcon())
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName('app')
        self.setWindowTitle(tr('ぷちとも  |  キャラクター作成','PuchiTomo · Character creator'))
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.sheet=None
        self.paths=[]
        self.cache={}
        self.history={}
        self.saved_states={}
        self.edits={}
        self.names={}
        self.outputs={}
        self.save_dir=self.base/'SheetLab'/'保存'
        self.dirty=set()
        self.index=-1
        self.mood=0
        self.view_scale=1.
        self.view_center=QPointF(.5,.5)
        self.locked=False
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        root=QVBoxLayout(self)
        root.setSpacing(11)
        root.setContentsMargins(18,14,18,11)
        self.export=button(tr('保存','Save'),self.save)
        self.export.setToolTip(tr('Ctrl+S　PNGを保存して登録画面を開きます。元画像は変更しません。','Ctrl+S  Export PNG and open registration. The original is preserved.'))
        self.export.setObjectName('primary')
        self.example=button(tr('サンプル','Sample'),self.samples)
        self.example.setVisible((SAMPLE.is_file() or (ROOT.parent/'sources').exists()))
        self.front = QCheckBox(tr('正面向きのキャラクターを作る','Front-facing character'))
        self.front.setToolTip(tr('次にコピーする指示文と、新しく開く未配置シートの初期設定に反映します。','Changes the copied prompt and new sheet orientation.'))
        self.copy_button = button('', self.copy_prompt)
        self.front.toggled.connect(self.prompt_label)
        self.prompt_label()
        self.manage = button(tr('キャラ一覧・編集・削除','Edit / remove characters'), self.manage_characters)
        self.manage.setToolTip(tr('登録済みキャラと保存したPNGを開く・登録・名前変更・削除・復元','Open, register, rename, remove or restore characters.'))
        self.manage.setVisible((self.base / 'character_assets.py').is_file() and (self.base / 'config.json').is_file())
        self.help_button=button(tr('使い方','Help'),lambda:self.guide.start())
        row(root,label(tr('ぷちとも   /   キャラクター作成','PuchiTomo   /   Character creator'),'logo'),self.help_button,None,self.front,self.copy_button,self.manage)
        self.files=QComboBox()
        self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.files.setMinimumContentsLength(13)
        self.files.currentIndexChanged.connect(self.choose)
        self.prev=button('‹',lambda:self.files.setCurrentIndex(self.index-1))
        self.nxt=button('›',lambda:self.files.setCurrentIndex(self.index+1))
        self.count=label('0 / 0')
        self.remove_button = button(tr('閉じる','Close'), self.remove_sheet)
        self.remove_button.setToolTip(tr('この画面のリストから外します。元の画像やぷちともの登録は残ります。','Close this sheet without deleting artwork or characters.'))
        self.desc=label('')
        self.name=QLineEdit()
        self.name.setObjectName('sheetName')
        self.name.setPlaceholderText(tr('キャラ名','Character name'))
        self.name.setToolTip(tr('シートの保存名・新規登録名。登録済みの表示名は「キャラ一覧」で変更できます。','File and registration name. Rename characters in Library.'))
        self.name.textEdited.connect(self.rename_sheet)
        self.add_button=button(tr('＋ 追加','＋ Add'),self.browse)
        line=row(root,self.prev,self.files,self.nxt,self.count,self.add_button,self.remove_button,
                 self.example,label(tr('名前','Name')),self.name,self.export)
        line.setStretch(1,2)
        line.setStretch(8,1)
        body=QHBoxLayout()
        body.setSpacing(11)
        root.addLayout(body,1)
        left=QVBoxLayout()
        left.setSpacing(10)
        body.addLayout(left,1)
        views=QHBoxLayout()
        views.setSpacing(11)
        left.addLayout(views,1)
        source=card(views)
        row(source,label(tr('① 元絵　Natural','① Original'),'heading'),None)
        self.reference=Canvas(self,False)
        source.addWidget(self.reference,1)
        result=card(views)
        self.title=label(tr('組み立て','Assembly'),'heading')
        self.score=label('')
        self.score.setToolTip(tr('通常・閉じ口と元絵の両方に絵があり、RGBの各差が25以内の割合。両方の透明な余白は除外。','Percentage of visible pixels matching within 25 levels per RGB channel.'))
        row(result,self.title,None,self.score)
        self.output=Canvas(self,True)
        result.addWidget(self.output,1)
        self.overlay=button(tr('① 元絵を右に重ねる','Overlay original'),lambda:self.output.update(),True)
        self.overlay.setToolTip(tr('右の絵に元絵を重ねて位置を比較します。保存するPNGには含まれません。','Overlay the original for alignment. The overlay is not exported.'))
        self.opacity=QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0,100)
        self.opacity.setValue(30)
        self.opacity.setAccessibleName(tr('元絵の濃さ','Original opacity'))
        self.opacity.setMinimumWidth(168)
        self.opacity.setMaximumWidth(240)
        self.opacity_text=label('30 %','status')
        self.opacity_text.setFixedWidth(54)
        self.opacity.valueChanged.connect(self.opacity_changed)
        self.face_view=button(tr('顔を拡大','Zoom to face'),self.focus_face)
        self.full_view=button(tr('全身','Fit'),self.show_full)
        self.view_label=label(tr('表示 100%','Zoom 100%'),'status')
        self.view_label.setMinimumWidth(88)
        self.face_view.setToolTip(tr('目・眉・口を中心に、左右の絵を同時に拡大します。','Zoom both views to the face.'))
        self.full_view.setToolTip(tr('表示を100%に戻します。パーツの位置や大きさは変わりません。','Reset the view without moving any parts.'))
        self.view_label.setToolTip(tr('表示だけの倍率です。マウスホイールで拡大・縮小、右ドラッグで表示位置を移動します。','Scroll to zoom. Right-drag to pan.'))
        row(left,self.face_view,self.full_view,self.view_label,None,
            self.overlay,label(tr('濃さ','Opacity')),self.opacity,self.opacity_text)
        strip=QHBoxLayout()
        strip.setSpacing(6)
        self.tiles=[]
        group=QButtonGroup(self)
        for i,text in enumerate(MOODS):
            b=QToolButton()
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            b.setIconSize(QSize(70,70))
            b.setText(text)
            b.setCheckable(True)
            group.addButton(b,i)
            self.tiles.append(b)
            strip.addWidget(b,1)
        group.idClicked.connect(self.select)
        left.addLayout(strip)
        panel=QScrollArea()
        self.panel=panel
        panel.setObjectName('card')
        panel.setFixedWidth(318)
        panel.setWidgetResizable(True)
        panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pane=QWidget()
        pane.setStyleSheet('QWidget#pane {background:white;}')
        pane.setObjectName('pane')
        panel.setWidget(pane)
        body.addWidget(panel)
        side=QVBoxLayout(pane)
        side.setContentsMargins(14,13,14,14)
        side.setSpacing(10)
        side.addWidget(label(tr('プレビュー','Preview'),'heading'))
        self.play=button(tr('▶  動作テスト','▶ Test motion'),self.animate,True)
        self.blink=QCheckBox(tr('目を閉じる','Close eyes'))
        self.talk=QCheckBox(tr('口を開く','Open mouth'))
        self.back=QCheckBox(tr('装飾を表示','Show accessories'))
        self.back.setChecked(True)
        self.diff=QCheckBox(tr('差分を赤く表示','Highlight differences'))
        self.pose_button = button('', self.edit_motion)
        side.addWidget(self.pose_button)
        side.addWidget(self.play)
        self.breath=QSlider(Qt.Orientation.Horizontal)
        self.breath.setRange(0,5)
        self.breath.setPageStep(1)
        self.breath.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.breath.setTickInterval(1)
        self.breath.setToolTip(tr('0で停止。動作テスト中も調整でき、保存したPNGに反映されます。','Zero stops movement. The level is saved in the PNG.'))
        self.level=label('2 / 5','status')
        row(side,label(tr('呼吸・揺れ','Sway')),self.breath,self.level)
        self.breath.valueChanged.connect(self.change_breath)
        self.breath.sliderPressed.connect(self.begin_breath)
        row(side,self.blink,self.talk)
        row(side,self.back,self.diff)
        self.fixed=QCheckBox(tr('①の髪・衣装・装飾を固定','Keep original hair and outfit'))
        self.fixed.setToolTip(tr('①の全身に全身Baseの無表情の顔を重ね、③④を空にします。目・口・眉は調整できます。','Use the original outfit with the blank face. This disables separate accessories.'))
        self.fixed.clicked.connect(self.change_fixed)
        side.addWidget(self.fixed)
        for ctl in (self.blink,self.talk,self.back,self.diff):
            ctl.clicked.connect(self.test_changed)
        side.addSpacing(4)
        self.adjust_title=label(tr('位置と大きさの調整','Position and size'),'heading')
        side.addWidget(self.adjust_title)
        self.part=QComboBox()
        for key in ('head','body','accessory','eyes','mouth','brows'):
            self.part.addItem(LABEL[key],key)
        self.part.currentIndexChanged.connect(self.part_changed)
        self.part.activated.connect(lambda _: self.output.setFocus())
        side.addWidget(self.part)
        self.outline=QCheckBox(tr('選択枠を表示','Selection box'))
        self.outline.clicked.connect(self.output.update)
        self.all=QCheckBox(tr('全表情に反映','All expressions'))
        self.all.setToolTip(tr('目・口・眉の移動や拡縮を他の表情にも適用します。顔の土台・体・装飾は共通です。','Apply face part edits to all expressions.'))
        self.all.setChecked(True)
        row(side,self.outline,self.all)
        self.link=QCheckBox(tr('頭と目・眉・口を連動（全表情）','Link head and face parts'))
        self.link.setChecked(True)
        self.link.setToolTip(tr('顔の土台を調整・リセットすると、閉じ目や開き口も含めて連動します。','Moving the head also moves the facial features.'))
        side.addWidget(self.link)
        self.overlap=QCheckBox(tr('首元・装飾の重なりを自動補正','Fix overlaps'))
        self.overlap.setToolTip(tr('元シートで切り替えられます。保存したPNGには補正結果が反映されます。','Saved PNGs include corrections.'))
        self.overlap.clicked.connect(self.change_overlap)
        side.addWidget(self.overlap)
        self.local=label('','status')
        self.local.setWordWrap(True)
        self.local.setToolTip(tr('通常・閉じ口の色一致。読み込み時の部品枠と、体の上端25%・中央幅44%の首元を固定して比較します。','Color match in the selected region and neck.'))
        side.addWidget(self.local)
        self.source_rect=label('')
        self.source_rect.setWordWrap(True)
        self.source_rect.setToolTip(tr('素材は元シートから抜き出した範囲の幅と高さ。倍率の100%は読み込み直後の配置です。','Dimensions of the original and placed parts.'))
        side.addWidget(self.source_rect)
        self.inputs=[]
        grid=QGridLayout()
        side.addLayout(grid)
        for i,text in enumerate(('X','Y',tr('幅','Width'),tr('高さ','Height'))):
            inp=QDoubleSpinBox() if i<2 else QSpinBox()
            if i<2:
                inp.setDecimals(1)
                inp.setSingleStep(.5)
            inp.setRange(int(i>=2),4096)
            if i<2: inp.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            else: inp.setToolTip(tr('幅と高さは中心を保ったまま別々に変更できます。','Change width and height independently around the center.'))
            inp.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            inp.setKeyboardTracking(False)
            inp.valueChanged.connect(self.number_changed)
            grid.addWidget(label(text),i//2,2*(i%2))
            grid.addWidget(inp,i//2,2*(i%2)+1)
            self.inputs.append(inp)
        self.zoom=QDoubleSpinBox()
        self.zoom.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.zoom.setDecimals(1)
        self.zoom.setRange(.1,10000)
        self.zoom.setValue(100)
        self.zoom.setSuffix(' %')
        self.zoom.setKeyboardTracking(False)
        self.zoom.setToolTip(tr('読み込み時の幅を100%とし、中心を基準に元の縦横比で拡大縮小します。','Resize about the center, keeping aspect ratio.'))
        self.zoom.valueChanged.connect(self.scale)
        self.down=button('− 5',lambda:self.zoom.setValue(self.zoom.value()-5))
        self.up=button('＋ 5',lambda:self.zoom.setValue(self.zoom.value()+5))
        self.down.setFixedWidth(52)
        self.up.setFixedWidth(52)
        row(side,label(tr('倍率','Scale')),self.zoom,self.down,self.up).setStretch(1, 1)
        self.gap=QSpinBox()
        self.gap.setPrefix(tr('左右の間隔  ','Pair spacing  '))
        self.gap.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.gap.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.gap.setSuffix(' px')
        self.gap.setKeyboardTracking(False)
        self.gap.setToolTip(tr('目や眉の大きさを変えず、マイナスで近づけ、プラスで離します。0で元の間隔です。','Reduce to bring the pair closer, or increase to move apart. Zero restores the original spacing.'))
        self.gap.valueChanged.connect(self.adjust_gap)
        self.closer=button('−',lambda:self.gap.stepDown())
        self.wider=button('＋',lambda:self.gap.stepUp())
        for btn,tip in ((self.closer,tr('左右を近づける','Closer')),(self.wider,tr('左右を離す','Wider'))):
            btn.setFixedWidth(52)
            btn.setToolTip(tip)
            btn.setAutoRepeat(True)
        row(side,self.gap,self.closer,self.wider).setStretch(0,1)
        self.brow_weight=QSpinBox()
        self.brow_weight.setRange(40,100)
        self.brow_weight.setValue(100)
        self.brow_weight.setSingleStep(5)
        self.brow_weight.setKeyboardTracking(False)
        self.brow_weight.setPrefix(tr('眉の線幅（全表情）  ','Brow width (all)  '))
        self.brow_weight.setSuffix(' %')
        self.brow_weight.valueChanged.connect(self.thin_brows)
        side.addWidget(self.brow_weight)
        self.reset=button(tr('戻す','Reset'),self.restore)
        self.reset.setToolTip(tr('選択中の部品を読み込み時の位置に戻します','Restore this part to its starting position.'))
        self.reset.setText(tr('選択部品を元に戻す','Reset selected part'))
        side.addWidget(self.reset)
        self.hint=label(tr('右の絵をドラッグして微調整できます。','Drag the preview to adjust.'))
        self.hint.setWordWrap(True)
        side.addWidget(self.hint)
        side.addSpacing(4)
        self.direction_panel=QWidget()
        directions=QVBoxLayout(self.direction_panel)
        directions.setContentsMargins(0,0,0,0)
        side.addWidget(self.direction_panel)
        self.face=Direction()
        self.face.currentIndexChanged.connect(self.facing_changed)
        self.face.setToolTip(tr('通常とつままれに共通の元絵の向きです。ぷちともが画面中央を向くために使います。','Original direction for normal and grabbed poses.'))
        self.mirror=button(tr('反転確認','Mirror'),self.preview_changed,True)
        self.mirror.setToolTip(tr('プレビューだけを左右反転します。保存する絵や向きは変わりません。','Flip preview only.'))
        row(directions,label(tr('絵の向き','Facing')),self.face,None,self.mirror)
        side.addStretch()
        self.notice=label(tr('準備完了。シートをここにドロップしてください。','Drop a sheet here.'),'status')
        self.notice.setWordWrap(True)
        footer = row(root, self.notice, self.desc)
        footer.setStretch(0,1)
        self.clear()
        room=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1130,room.width()-40),min(745,room.height()-70))
        QShortcut(QKeySequence.StandardKey.Open,self,activated=self.browse)
        QShortcut(QKeySequence.StandardKey.Save,self,activated=self.save)
        for key,redo in [('Ctrl+Z',False),('Ctrl+Y',True)]:
            QShortcut(QKeySequence(key),self,activated=lambda redo=redo:self.step(redo))
        for field in [*self.inputs,self.zoom,self.brow_weight,self.gap]:
            field.installEventFilter(self)
            field.lineEdit().installEventFilter(self)
        self.guide=Guide(self,guide_settings)
        self.first_show=True

    def showEvent(self,event):
        super().showEvent(event)
        if self.first_show:
            self.first_show=False
            self.guide.start(automatic=True)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'guide') and not self.guide.isHidden():
            self.guide.setGeometry(self.rect())
            self.guide.position()

    def focusNextPrevChild(self,forward):
        if hasattr(self,'guide') and self.guide.isVisible():
            g=self.guide
            buttons=[w for w in (g.skip,g.direction,g.action,g.practice,g.manual,g.opt_out,g.prev,g.next) if w.isVisible()]
            current=self.focusWidget()
            i=buttons.index(current) if current in buttons else 0
            buttons[(i+(1 if forward else -1))%len(buttons)].setFocus()
            return True
        return super().focusNextPrevChild(forward)

    def prompt_label(self):
        direction = tr('正面','Front') if self.front.isChecked() else tr('左向き','Left')
        self.copy_button.setText(direction + tr('のプロンプトをコピー',' · Copy prompt'))

    def copy_prompt(self):
        front = self.front.isChecked()
        try:
            text = generation_prompt(front)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr('コピーできません','Copy failed'), str(exc))
            return
        QApplication.clipboard().setText(text)
        direction = tr('正面','Front') if front else tr('左向き','Left')
        self.notice.setText(tr(f'{direction}・約2.5頭身の指示をコピーしました。立ち絵1枚と一緒にGeminiに貼り付けてください。',f'{direction} · Prompt copied. Send it with your reference to Gemini.'))
        if self.guide.isVisible(): self.guide.copied()

    def manage_characters(self):
        if __package__:
            from .library import Library
        else:
            from library import Library
        self.stop(clear=False)
        self.show_image()
        dialog = Library(self)
        dialog.exec()
        dialog.deleteLater()

    def remove_sheet(self):
        i = self.index
        if i < 0:
            return
        if i in self.dirty:
            choice = QMessageBox.question(self, tr('一覧から外す','Close sheet'),
                tr(f'「{self.paths[i].name}」の未保存の調整を破棄して一覧から外しますか？',f'「{self.paths[i].name} — discard unsaved changes and close?'),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if choice != QMessageBox.StandardButton.Yes:
                return
        self.close_sheet_at(i)

    def close_sheet_at(self, i):
        path = self.paths.pop(i)
        for mapping in (self.history,self.names,self.outputs,self.saved_states):
            mapping.pop(path,None)
        self.edits.pop(path, None)
        self.cache = {k if k < i else k-1: v for k,v in self.cache.items() if k != i}
        self.dirty = {k if k < i else k-1 for k in self.dirty if k != i}
        self.directions.pop(i)
        self.index = min(self.index - int(i < self.index), len(self.paths)-1)
        self.files.blockSignals(True)
        self.files.removeItem(i)
        self.files.setCurrentIndex(self.index)
        self.files.blockSignals(False)
        if self.paths:
            self.choose(self.index)
        else:
            self.clear()
            self.count.setText('0 / 0')
            self.desc.clear()
            self.notice.setText(tr('シートをドロップするか、「＋ 追加」で選択してください。','Drop a sheet here or select Add.'))

    def browse(self):
        paths,_=QFileDialog.getOpenFileNames(self,tr('パーツシートを開く','Open sheet'),'',tr('シート (*.jpeg *.jpg *.png *.webp)','Sheets (*.jpeg *.jpg *.png *.webp)'))
        if paths: self.add_sheets(paths)

    def samples(self):
        if SAMPLE.is_file():
            self.add_sheets([SAMPLE],tr('ぷちねこ（練習）','Puchineko (practice)'))
        else:
            self.add_sheets(sorted((ROOT.parent/'sources').glob('*-sheet.*')))

    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self,e):
        paths=[u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.add_sheets(paths)

    def load(self,paths):
        if not paths: return
        if self.dirty and not self.confirm(): return
        self.cache.clear()
        self.dirty.clear()
        self.paths=[]
        self.history.clear()
        self.saved_states.clear()
        self.edits.clear()
        self.names.clear()
        self.outputs.clear()
        self.files.clear()
        self.add_sheets(paths)

    def add_sheets(self,paths,name=None):
        if not paths: return
        if not self.paths: self.directions=[]
        self.files.blockSignals(True)
        for path in map(Path,paths):
            if path in self.paths: continue
            self.paths.append(path)
            self.directions.append('front' if path == SAMPLE or self.front.isChecked() else 'left')
            title=path.stem.removesuffix('-apets')
            self.names[path]=name or title.removeprefix('Gemini_Generated_Image_') or title
            self.files.addItem(self.names[path])
            self.files.setItemData(self.files.count()-1,str(path),Qt.ItemDataRole.ToolTipRole)
        index=self.paths.index(Path(paths[0]))
        self.files.setCurrentIndex(index)
        self.files.blockSignals(False)
        self.choose(index)
        if self.guide.isVisible():
            if self.sheet:
                self.guide.show_step(Guide.ADJUST)
            else:
                self.guide.finish()

    def rename_sheet(self,name):
        if not self.sheet: return
        self.names[self.current_path]=name.strip()
        self.update_dirty()

    def confirm(self):
        msg=tr('未保存の調整が ','There are ')+str(len(self.dirty))+tr(' 件あります。破棄して続けますか？',' unsaved sheets. Discard changes?')
        box=QMessageBox(self)
        box.setWindowTitle(tr('未保存の調整','Unsaved changes'))
        box.setText(msg)
        discard=box.addButton(tr('破棄する','Discard'),QMessageBox.ButtonRole.DestructiveRole)
        back=box.addButton(tr('キャンセル','Cancel'),QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(back)
        box.exec()
        return box.clickedButton()==discard

    def closeEvent(self,e):
        if self.dirty and not self.confirm():
            e.ignore()
            return
        if self.guide.isVisible(): self.guide.finish()
        self.stop()
        self.closed.emit()
        super().closeEvent(e)

    def clear(self):
        self.breath.setEnabled(False)
        self.brow_weight.hide()
        for b in (self.gap,self.closer,self.wider): b.hide()
        self.opacity.setEnabled(False)
        self.direction_panel.hide()
        self.name.clear()
        self.name.setEnabled(False)
        self.output.end_drag()
        self.stop()
        self.remove_button.setEnabled(self.index >= 0)
        self.example.setVisible(not self.paths and (SAMPLE.is_file() or (ROOT.parent/'sources').exists()))
        self.sheet=None
        self.fixed.hide()
        self.mirror.setChecked(False)
        self.reference.image=self.output.image=None
        self.reference.end_drag()
        self.set_view(1.,QPointF(.5,.5))
        self.reference.update()
        self.output.update()
        self.score.clear()
        self.local.clear()
        self.source_rect.clear()
        self.transform_base=None
        self.zoom_center=None
        self.title.setText(tr('組み立て','Assembly'))
        for b in self.tiles:
            b.setIcon(QIcon())
            b.setEnabled(False)
        self.export.setEnabled(False)
        self.export.setText(tr('保存','Save'))
        self.pose_button.setText(tr('Motion サンプルを開く', 'Open Motion example'))
        self.pose_button.setEnabled((ROOT.parent/'assets'/'motion-example.png').is_file())
        self.prev.setEnabled(self.index>0)
        self.nxt.setEnabled(0<=self.index<len(self.paths)-1)
        for b in [self.play,self.part,self.diff,self.face,self.blink,self.talk,self.back,self.outline,self.all,
                  self.down,self.up,self.reset,self.overlay,self.link,self.zoom,self.overlap,*self.inputs]:
            b.setEnabled(False)

    def choose(self,i):
        if i<0: return
        self.index=i
        self.current_path=self.paths[i]
        self.clear()
        self.count.setText(f'{i+1} / {len(self.paths)}')
        self.desc.setText('')
        try:
            sh=Sheet(self.paths[i])
            if sh.raw and sh.whole:
                sh.facing = sh.grab = self.directions[i]
            if i in self.cache:
                sh.pieces,sh.facing,sh.grab,sh.auto_overlap,sh.fixed,sh.brow_weight,sh.breath,sh.gaps,sh.motion=copy.deepcopy(self.cache[i])
                sh.redraw()
            self.sheet=sh
            self.name.setText(self.names[self.current_path])
            self.name.setEnabled(True)
            editing = self.current_path in self.edits
            self.name.setReadOnly(editing)
            self.export.setText(tr('上書き保存','Update') if editing else tr('保存','Save'))
            self.export.setToolTip(tr('Ctrl+S　このキャラの画像とポーズを更新します。','Ctrl+S  Update this character’s artwork and poses.')
                                   if editing else tr('Ctrl+S　PNGを保存して登録画面を開きます。','Ctrl+S  Export PNG and open registration.'))
            if editing:
                self.files.setItemData(i, str(self.edits[self.current_path].target), Qt.ItemDataRole.ToolTipRole)
            self.saved_states.setdefault(self.current_path,(self.snapshot(),self.names[self.current_path]))
            self.locked=True
            self.fixed.setChecked(sh.fixed)
            self.fixed.setVisible(sh.whole and sh.raw)
            self.list_parts()
            self.overlap.setVisible(not sh.whole)
            self.local.setToolTip(tr('通常時の色一致。読み込み時の選択枠と、眉から口までの顔周辺を比較します。','Match for the face and selected area.') if sh.whole
                                  else tr('通常時の色一致。読み込み時の選択枠と、体の上端25%・中央幅44%の首元を比較します。','Match for the neck and selected area.'))
            self.overlap.setChecked(sh.auto_overlap)
            self.face.setCurrentIndex(FACINGS.index(sh.facing))
            self.direction_panel.setVisible(sh.facing!='front' or sh.grab!='front')
            self.part.setCurrentIndex(0)
            self.locked=False
            mode=tr('全身一体','Full body') if sh.whole else tr('頭・体分割','Separate head')
            self.desc.setText(tr(f'{mode}  /  {sh.kind}  /  1マス {sh.side} × {sh.side} px',f'{mode}  /  {sh.kind} / Cell {sh.side} × {sh.side} px')+(tr(f'　区切り線 {sh.separators} 本を除外',f' · Removed {sh.separators} guides') if sh.separators else ''))
            self.reference.image=sh.ref
            self.reference.update()
            for b in [self.export,self.face,*self.tiles]: b.setEnabled(True)
            self.select(0)
            self.refresh()
            if editing and not sh.notes:
                self.notice.setText(tr('登録済みキャラを編集中です。上書き保存しても人格・声・会話履歴は変わりません。',
                                       'Editing a registered character. Updates keep the personality, voice and chat history.'))
                return
            self.notice.setText(tr('要確認　','Check · ')+' ／ '.join(sh.notes) if sh.notes else tr('各表情と装飾の重なりを確認してください。元画像は変更されません。','Check each expression and accessory. The original stays intact.'))
        except Exception as exc:
            self.locked=False
            self.clear()
            self.notice.setText(tr('読み込みエラー　','Cannot open · ')+str(exc)[:140])

    def edit_motion(self):
        if not self.sheet:
            self.add_sheets([ROOT.parent/'assets'/'motion-example.png'],
                            tr('ぷちねこ（ポーズ付き）', 'Puchineko (Motion)'))
            if not self.sheet:
                return
        from SheetLab.motion_ui import MotionEditor
        self.output.end_drag()
        self.stop()
        dialog = MotionEditor(self)
        if dialog.exec() and dialog.draft != self.sheet.motion:
            self.before_edit()
            self.sheet.motion = dialog.draft
            self.record()
            self.refresh()
            self.notice.setText(tr('ポーズの変更を反映しました。保存すると通常シートと一緒に登録できます。',
                                   'Motion updated. Save to register the complete sheet.'))
        dialog.deleteLater()

    def refresh(self):
        if not self.sheet: return
        self.pose_button.setEnabled(True)
        pack = self.sheet.motion
        count = len(pack.available())-1 if pack else 0
        self.pose_button.setText(tr(f'ポーズを調整（{count}）', f'Edit poses ({count})') if pack
                                 else tr('＋ ポーズを追加（任意）', '+ Add poses (optional)'))
        for i,b in enumerate(self.tiles): b.setIcon(QIcon(self.sheet.render(i)))
        score,self.marked=self.sheet.compare()
        self.score.setText(tr(f'通常の色一致  {score:.1f}%',f'Match  {score:.1f}%'))
        self.show_image()

    def update_view_controls(self):
        available=self.sheet is not None and self.mood!=6
        self.face_view.setEnabled(available)
        self.full_view.setEnabled(available and self.view_scale>1.)
        self.view_label.setText(tr(f'表示 {self.view_scale:.0%}',f'Zoom {self.view_scale:.0%}') if available else tr('表示 100%','Zoom 100%'))

    def set_view(self,scale,center):
        # Shared normalized view coordinates never enter PNG metadata or undo.
        self.view_scale=1. if scale<1.000001 else min(16.,scale)
        edge=.5/self.view_scale
        self.view_center=QPointF(max(edge,min(1-edge,center.x())),max(edge,min(1-edge,center.y())))
        self.update_view_controls()
        self.reference.update()
        self.output.update()

    def focus_face(self):
        sh=self.sheet
        if not sh or self.mood==6: return
        face=QRectF()
        for key in DETAILS:
            face=face.united(QRectF(*sh.original[key][0][1]))
        self.set_view(sh.side/max(1,face.width()*1.55,face.height()*1.75),face.center()/sh.side)
        self.output.setFocus()

    def show_full(self):
        self.set_view(1.,QPointF(.5,.5))
        self.output.setFocus()

    def select(self,i):
        self.reference.end_drag()
        self.output.end_drag()
        self.stop()
        self.mood=i
        self.tiles[i].setChecked(True)
        self.diff.setChecked(False)
        self.back.setChecked(True)
        self.show_image()

    def test_changed(self):
        self.stop(clear=False)
        if self.sender()==self.diff and self.diff.isChecked():
            self.mood=0
            self.tiles[0].setChecked(True)
            self.blink.setChecked(False)
            self.talk.setChecked(False)
            self.back.setChecked(True)
        else: self.diff.setChecked(False)
        self.show_image()

    def animate(self,enabled):
        if not enabled:
            self.stop()
            self.show_image()
            return
        self.diff.setChecked(False)
        self.play.setText(tr('■  停止','■ Stop'))
        self.start=time.monotonic()
        self.timer.start(50)
        self.tick()

    def stop(self,clear=True):
        self.timer.stop()
        self.play.setChecked(False)
        self.play.setText(tr('▶  動作テスト','▶ Test motion'))
        if clear:
            self.blink.setChecked(False)
            self.talk.setChecked(False)

    def tick(self):
        t=time.monotonic()-self.start
        self.blink.setChecked(1.05<t%2.5<1.21)
        self.talk.setChecked(t%2.1<1.55 and t%.34<.19)
        self.show_image()

    def begin_breath(self):
        self.breath_edited=False

    def change_breath(self,level):
        if self.locked or not self.sheet or self.sheet.breath==level: return
        if not self.breath.isSliderDown() or not getattr(self,'breath_edited',False):
            self.before_edit()
            self.breath_edited=True
        self.sheet.breath=self.sheet.renderer.breath=level
        self.record()
        self.show_image()

    def list_parts(self):
        sh=self.sheet
        names=LABEL.copy()
        if sh.whole:
            names.update(accessory=tr('背面装飾','Back layer'),body=tr('前面装飾','Front layer'))
        self.part.clear()
        keys=(*DETAILS,'body','accessory') if sh.whole else ('head','body','accessory',*DETAILS)
        for key in keys:
            if sh.fixed and key in LAYERS: continue
            if sh.whole and key=='body' and not sh.has_front: continue
            if sh.whole and key=='accessory' and not sh.renderer.has_back: continue
            self.part.addItem(names[key],key)

    def change_fixed(self,enabled):
        if not self.sheet or not self.sheet.raw or not self.sheet.whole: return
        self.before_edit()
        self.sheet.fixed=enabled
        self.sheet.redraw()
        self.locked=True
        self.list_parts()
        self.locked=False
        self.record()
        self.refresh()
        if enabled:
            self.notice.setText(tr('①の装飾を固定中。③④は空で保存します。瞬きで顔の境目を確認してください。','Using original accessories. Check face edges when blinking.'))

    def preview_mirror(self):
        return self.mirror.isChecked() and not self.diff.isChecked()

    def preview_changed(self):
        if not self.sheet: return
        self.output.end_drag()
        self.diff.setChecked(False)
        self.show_image()

    def editable(self):
        return bool(self.sheet and self.mood<6 and not self.timer.isActive() and not self.diff.isChecked()
                    and not self.preview_mirror())

    def variant(self,key):
        special=(key=='eyes' and self.blink.isChecked()) or (key=='mouth' and self.talk.isChecked())
        return 6 if special else self.mood

    def active(self):
        key=self.part.currentData()
        item=self.sheet.pieces[key]
        if key in LAYERS: return item
        return item[self.variant(key)]

    def part_changed(self):
        if self.locked or not self.sheet: return
        self.output.end_drag()
        if self.part.currentData()=='accessory' or (self.sheet.has_front and self.part.currentData()=='body'):
            self.back.setChecked(True)
        self.show_image()

    def opacity_changed(self,value):
        self.opacity_text.setText(f'{value} %')
        self.overlay.setChecked(True)
        self.output.update()

    def show_image(self):
        if not self.sheet: return
        static=self.mood==6
        self.update_view_controls()
        if not self.timer.isActive() and self.output.anchor is None:
            self.reference.update()
        self.breath.setEnabled(not static)
        self.breath.setValue(self.sheet.breath)
        self.level.setText(f'{self.sheet.breath} / 5')
        diff=self.diff.isChecked()
        self.title.setText(tr('通常の差分','Differences') if diff else tr('組み立て　','Preview · ')+MOODS[self.mood])
        seconds=time.monotonic()-self.start if self.timer.isActive() else None
        self.output.image=self.marked if diff else self.sheet.render(self.mood,self.blink.isChecked(),self.talk.isChecked(),self.back.isChecked(),seconds)
        floating=self.sheet.renderer.float_front
        decorated=self.sheet.renderer.has_back or self.sheet.has_front
        self.back.setVisible(decorated and not self.sheet.fixed)
        self.link.setVisible(self.part.currentData()=='head')
        self.all.setVisible(self.part.currentData() in DETAILS)
        self.back.setText(tr('装飾・浮遊物を表示','Show accessories') if floating else tr('装飾を表示','Show accessories'))
        self.play.setToolTip(tr('プレビューで瞬き・口パク・呼吸・装飾の揺れを確認します。','Test blinks, lip sync, breathing and accessories.'))
        if not self.timer.isActive():
            self.play.setText(tr('▶  動作テスト','▶ Test motion'))
        self.output.update()
        for b in (self.play,self.blink,self.talk,self.back): b.setEnabled(not static)
        self.fixed.setEnabled(not static)
        self.back.setEnabled(not static and not self.sheet.fixed)
        self.diff.setEnabled(not static and not self.preview_mirror())
        for b in [self.part,self.outline,self.down,self.up,self.reset,self.overlay,self.zoom,*self.inputs]: b.setEnabled(self.editable())
        self.link.setEnabled(self.editable() and self.part.currentData()=='head')
        self.overlap.setEnabled(self.editable() and self.sheet.raw and not self.sheet.whole)
        self.all.setEnabled(self.editable() and self.part.currentData() in DETAILS)
        self.brow_weight.setVisible(self.part.currentData()=='brows' and not static)
        self.brow_weight.setEnabled(self.editable())
        self.opacity.setEnabled(self.editable())
        for b in (self.gap,self.closer,self.wider):
            b.setVisible(self.part.currentData() in ('eyes','brows') and not static)
            b.setEnabled(self.editable())
        def percent(key):
            v=self.sheet.scores.get(key)
            return '—' if v is None else f'{v:.1f}%'
        warning=tr('\n要確認　頭と体が離れています','\nCheck the neck alignment.') if self.sheet.detached else ''
        region=tr('顔 ','Face ')+percent('face') if self.sheet.whole else tr('首元 ','Neck ')+percent('neck')
        self.local.setText(tr('通常・選択範囲 ','Selection ')+percent(self.part.currentData())+'　'+region+warning)
        if static:
            self.source_rect.clear()
        else:
            _,_,sw,sh=self.active()[0]
            _,_,tw,th=self.active()[1]
            self.source_rect.setText(tr(f'素材 {sw} × {sh}　→　配置 {tw} × {th} px',f'Source {sw} × {sh} → placed {tw} × {th} px'))
        self.hint.setText(tr('右の枠の上部でつまみ、左右にドラッグして揺れを試せます。','Drag the top of the right preview sideways to test the swing.') if static else
                          tr('反転確認中。もう一度押すと編集に戻ります。','Mirrored preview. Press again to edit.') if self.preview_mirror() else
                          tr('赤は色や輪郭の差です。ポーズや口の違いも含みます。','Red indicates differences in color or outline, including pose and mouth.') if diff else
                          tr('ホイールで拡大・縮小、右ドラッグで表示位置を移動。右の絵でパーツを左ドラッグ。矢印で0.5 px、Shift＋矢印で1 px移動します。','Wheel zooms. Right-drag to pan. Drag parts on the right. Arrows move 0.5 px, Shift+arrows 1 px.'))
        if self.editable():
            self.locked=True
            rect=self.active()[1]
            self.brow_weight.setValue(self.sheet.brow_weight)
            key=self.part.currentData()
            if key in ('eyes','brows'):
                name=f'{key}.{self.variant(key)}'
                self.gap.setRange(*self.sheet.renderer.pair_ranges[name])
                self.gap.setValue(self.sheet.gaps.get(name,0))
                self.closer.setEnabled(self.gap.value()>self.gap.minimum())
                self.wider.setEnabled(self.gap.value()<self.gap.maximum())
            for field,value in zip(self.inputs,rect): field.setValue(value)
            self.zoom.setValue(100*rect[2]/self.initial_rect()[2])
            self.locked=False

    def facing_changed(self):
        if self.locked or not self.sheet: return
        self.before_edit()
        self.sheet.facing=FACINGS[self.face.currentIndex()]
        self.sheet.grab=self.sheet.facing
        self.record()
        self.output.update()

    def change_overlap(self,enabled):
        if self.locked or not self.editable() or not self.sheet.raw: return
        self.before_edit()
        self.sheet.auto_overlap=enabled
        self.record()
        self.sheet.redraw()
        self.refresh()

    def snapshot(self):
        sh=self.sheet
        return copy.deepcopy((sh.pieces,sh.facing,sh.grab,sh.auto_overlap,sh.fixed,sh.brow_weight,sh.breath,sh.gaps,sh.motion))

    def adjust_gap(self,value):
        key=self.part.currentData()
        if self.locked or not self.editable() or key not in ('eyes','brows'): return
        sh=self.sheet
        index=self.variant(key)
        delta=value-sh.gaps.get(f'{key}.{index}',0)
        if not delta: return
        self.before_edit()
        for i in range(len(sh.pieces[key])):
            if not self.all.isChecked() and i!=index: continue
            name=f'{key}.{i}'
            gap=sh.gaps.get(name,0)+delta
            if gap: sh.gaps[name]=gap
            else: sh.gaps.pop(name,None)
        sh.redraw()
        self.record()
        self.refresh()

    def thin_brows(self,value):
        if self.locked or not self.editable(): return
        self.before_edit()
        self.sheet.brow_weight=value
        self.record()
        self.sheet.redraw()
        self.refresh()

    def keyPressEvent(self,event):
        delta={Qt.Key.Key_Left:(-1,0),Qt.Key.Key_Right:(1,0),
               Qt.Key.Key_Up:(0,-1),Qt.Key.Key_Down:(0,1)}.get(event.key())
        mods=event.modifiers()
        if (delta and mods in (Qt.KeyboardModifier.NoModifier,Qt.KeyboardModifier.ShiftModifier)
                and self.editable() and not self.guide.isVisible() and self.output.anchor is None
                and QApplication.focusWidget() in (self.output,self)):
            x,y,w,h=self.active()[1]
            step=1 if mods else .5
            self.move_part([x+step*delta[0],y+step*delta[1],w,h])
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self,obj,event):
        if (event.type() in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress)
                and event.modifiers()==Qt.KeyboardModifier.ControlModifier
                and event.key() in (Qt.Key.Key_Z,Qt.Key.Key_Y)):
            event.accept()
            if event.type()==QEvent.Type.KeyPress:
                self.step(event.key()==Qt.Key.Key_Y)
            return True
        return super().eventFilter(obj,event)

    def before_edit(self):
        past,future=self.history.setdefault(self.current_path,([],[]))
        past.append(self.snapshot())
        del past[:-100]
        future.clear()

    def step(self,redo=False):
        if not self.sheet: return
        past,future=self.history.get(self.current_path,([],[]))
        source,target=(future,past) if redo else (past,future)
        if not source: return
        self.output.end_drag()
        self.transform_base=self.zoom_center=None
        target.append(self.snapshot())
        sh=self.sheet
        part=self.part.currentData()
        sh.pieces,sh.facing,sh.grab,sh.auto_overlap,sh.fixed,sh.brow_weight,sh.breath,sh.gaps,sh.motion=source.pop()
        sh.redraw()
        self.locked=True
        self.list_parts()
        self.part.setCurrentIndex(max(0,self.part.findData(part)))
        self.fixed.setChecked(sh.fixed)
        self.overlap.setChecked(sh.auto_overlap)
        self.face.setCurrentIndex(FACINGS.index(sh.facing))
        self.locked=False
        self.record()
        self.refresh()
        self.notice.setText(tr('やり直しました。','Redone.') if redo else tr('元に戻しました。','Undone.'))

    def update_dirty(self):
        path=self.current_path
        name=self.names[path]
        if self.saved_states[path]==(self.snapshot(),name):
            self.dirty.discard(self.index)
        else:
            self.dirty.add(self.index)
        self.files.setItemText(self.index,('● ' if self.index in self.dirty else '')+(name or path.stem))

    def record(self):
        self.cache[self.index]=self.snapshot()
        self.update_dirty()
        self.notice.setText(tr('調整中　Ctrl+Z で戻す・Ctrl+Y でやり直す','Editing · Ctrl+Z undo / Ctrl+Y redo'))

    def targets(self):
        key=self.part.currentData()
        if key=='head' and self.link.isChecked():
            return [self.active()]+[e for k in DETAILS for e in self.sheet.pieces[k]]
        if key in DETAILS and self.all.isChecked(): return self.sheet.pieces[key]
        return [self.active()]

    def initial_rect(self):
        key=self.part.currentData()
        if key in LAYERS: return self.sheet.original[key][1]
        idx=next(i for i,p in enumerate(self.sheet.pieces[key]) if p is self.active())
        return self.sheet.original[key][idx][1]

    def move_part(self,rect,quick=False,scaling=False):
        if not scaling: self.zoom_center=None
        s=self.sheet.side
        x,y,w,h=rect
        w,h=min(s,max(1,w)),min(s,max(1,h))
        x,y=round(min(s-w,max(0,x)),1),round(min(s-h,max(0,y)),1)
        if [x,y,w,h]==self.active()[1]: return
        if not quick or not getattr(self.output,'drag_started',False):
            self.before_edit()
            self.output.drag_started=quick
        entries=self.targets()
        # Keep a stable parent coordinate system across repeated scale steps.
        key=(id(self.active()),tuple(map(id,entries)))
        if self.transform_base is None or self.transform_base[0]!=key:
            self.transform_base=(key,self.active()[1][:],[e[1][:] for e in entries])
        _,base,original=self.transform_base
        for entry,initial in zip(entries,original):
            entry[1]=transform_rect(initial,base,[x,y,w,h],s)
        self.sheet.redraw()
        self.record()
        if quick:self.show_image()
        else:self.refresh()

    def number_changed(self):
        if self.locked or not self.editable(): return
        x,y,w,h=[i.value() for i in self.inputs]
        _,_,old_w,old_h=self.active()[1]
        self.move_part([x+(old_w-w)/2,y+(old_h-h)/2,w,h])

    def scale(self,percent):
        if self.locked or not self.editable(): return
        x,y,w,h=self.active()[1]
        _,_,u,v=self.initial_rect()
        factor=min(percent/100,self.sheet.side/max(u,v))
        if not getattr(self,'zoom_center',None) or self.zoom_center[0] is not self.active():
            self.zoom_center=(self.active(),x+w/2,y+h/2)
        _,cx,cy=self.zoom_center
        nw,nh=max(1,round(u*factor)),max(1,round(v*factor))
        self.move_part([cx-nw/2,cy-nh/2,nw,nh],scaling=True)

    def restore(self):
        self.before_edit()
        self.transform_base=None
        self.zoom_center=None
        key=self.part.currentData()
        for k in (('eyes','brows') if key=='head' and self.link.isChecked() else (key,)):
            if k not in ('eyes','brows'): continue
            for i in range(len(self.sheet.pieces[k])):
                if k==key and not self.all.isChecked() and i!=self.variant(k): continue
                name=f'{k}.{i}'
                if name in self.sheet.original_gaps:
                    self.sheet.gaps[name]=self.sheet.original_gaps[name]
                else:
                    self.sheet.gaps.pop(name,None)
        if key=='head' and self.link.isChecked():
            for k in DETAILS: self.sheet.pieces[k]=copy.deepcopy(self.sheet.original[k])
        if key=='brows' or (key=='head' and self.link.isChecked()):
            self.sheet.brow_weight=100
        orig=self.sheet.original[key]
        if key in LAYERS or self.all.isChecked(): self.sheet.pieces[key]=copy.deepcopy(orig)
        else:
            index=next(i for i,item in enumerate(self.sheet.pieces[key]) if item is self.active())
            self.sheet.pieces[key][index]=copy.deepcopy(orig[index])
        self.record()
        self.sheet.redraw()
        self.refresh()

    def save(self, *, as_copy=False):
        if not self.sheet: return
        try:
            path=self.current_path
            name=self.names[path]
            if path in self.edits and not as_copy:
                answer = QMessageBox.question(self, tr('キャラクターの更新','Update character'),
                    tr(f'「{name}」の画像とポーズを上書きしますか？\n人格・声・会話履歴はそのままです。',
                       f'Update artwork and poses for {name}? Personality, voice and chat history will be kept.'),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return
                self.edits[path].save(self.sheet)
                self.mark_saved()
                self.notice.setText(tr(f'「{name}」を更新しました。',f'Updated {name}.'))
                return
            if not name or any(c in name for c in '<>:"/\\|?*') or name.endswith(('.',' ')) or Path(name).is_reserved():
                raise ValueError(tr('保存できる名前を入力してください。','Enter a valid name.'))
            self.save_dir.mkdir(parents=True,exist_ok=True)
            out=self.save_dir/(name+'-apets.png')
            previous=self.outputs.get(path)
            sources={p.resolve() for p in self.paths}
            number=1
            while out.resolve() in sources or (out.exists() and previous!=(out,out.stat().st_mtime_ns)):
                number+=1
                out=self.save_dir/f'{name} ({number})-apets.png'
            self.sheet.save(out)
            self.outputs[path]=(out,out.stat().st_mtime_ns)
            if path not in self.edits:
                self.mark_saved()
            self.notice.setText(tr('保存しました　','Saved · ')+str(out))
        except Exception as exc:
            self.notice.setText(tr('保存エラー　','Cannot save · ')+str(exc)[:140])
            return
        if not self.manage.isHidden():
            self.stop(clear=False)
            if __package__:
                from .library import register_sheet
            else:
                from library import register_sheet
            register_sheet(self,out)

    def mark_saved(self):
        self.saved_states[self.current_path]=(self.snapshot(),self.names[self.current_path])
        self.update_dirty()


if __name__=='__main__':
    app=QApplication(sys.argv)
    from character_assets import upgrade_host_art
    upgrade_host_art(ROOT.parent)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1]/'assets'/'PuchiTomo.ico')))
    from PySide6.QtCore import QTranslator,QLibraryInfo
    translator=QTranslator(app)
    if not EN and translator.load('qtbase_ja',QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setStyle("Fusion")
    lab=Lab()
    lab.show()
    if sys.argv[1:]: lab.load(sys.argv[1:])
    sys.exit(app.exec())
