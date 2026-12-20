from language import adapt_voice_for_language
from character_assets import local_character,preset_language
from shortcuts import KeyPage
import kokoro_tts as ko
from language import tr,EN,LANG,adapt_voice
"""PuchiTomo customization: voice, persona and overlay, inspired by Yakuyomi-chan."""
import copy
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import Signal, Qt, QPoint, QRect, QTimer, QEvent
from PySide6.QtGui import QColor,QImage,QPixmap,QIcon
from PySide6.QtWidgets import QButtonGroup,QGridLayout,QListWidgetItem,QSlider
from PySide6.QtWidgets import (QApplication,QDialog,QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QPlainTextEdit,QPushButton,QComboBox,QDoubleSpinBox,QSpinBox,QCheckBox,QColorDialog,QFontComboBox,QDialogButtonBox,QMessageBox,QFileDialog,QListWidget,QStackedWidget,QScrollArea)
from PySide6.QtGui import QFont
from apets_bench.core import read_json,write_json
from apets_bench.poses import DEFAULT_LEVELS
from voicevox_tts import PARAMETERS
from sovits_tts import SoVITSPlayer
from local_tts import local_address,validate_address,detect_engine,voicevox_config
from voice_picker import VoicePicker
from character_assets import CharacterArt,SLOTS,list_presets,snapshot,activate,stop_movie
from character_creator import expression_choices
from character_assets import original_side,screen_mode

DEFAULT_OVERLAY={'font_size':14,'font_family':'','text_color':'#392f3d','bg_color':'#fffafd','bg_opacity':96,'border_color':'#ad7d91','corner_radius':13,'bold':False,'underline':False,'type_interval_ms':25}

def settings_position(area, mascot, size, gap=12):
    """Prefer the left side; choose the least overlap when no side fits."""
    width,height=size.width(),size.height()
    cx=mascot.center().x()-width//2
    cy=mascot.center().y()-height//2
    candidates=[
        QPoint(mascot.left()-gap-width,cy),
        QPoint(mascot.right()+1+gap,cy),
        QPoint(cx,mascot.top()-gap-height),
        QPoint(cx,mascot.bottom()+1+gap),
    ]
    def clamp(point):
        return QPoint(max(area.left(),min(point.x(),area.right()+1-width)),
                      max(area.top(),min(point.y(),area.bottom()+1-height)))
    clamped=[clamp(p) for p in candidates]
    def overlap(point):
        intersection=QRect(point,size).intersected(mascot)
        return max(0,intersection.width())*max(0,intersection.height())
    return min(clamped,key=overlap)

def place_window_beside(window, mascot):
    if mascot is None or not window.isVisible():return
    bounds=mascot.frameGeometry()
    screen=QApplication.screenAt(bounds.center()) or mascot.screen()
    if screen is None:return
    area=screen.availableGeometry()
    frame=window.frameGeometry()
    extra_width=frame.width()-window.width(); extra_height=frame.height()-window.height()
    window.resize(max(window.minimumWidth(),min(window.width(),area.width()-extra_width)),
                  max(window.minimumHeight(),min(window.height(),area.height()-extra_height)))
    window.move(settings_position(area,bounds,window.frameGeometry().size()))
    window.raise_()


def overlay_style(settings):
    d={**DEFAULT_OVERLAY,**settings}; bg=QColor(d['bg_color']); fg=QColor(d['text_color']); border=QColor(d['border_color'])
    family=d.get('font_family','').replace('"','').replace(';','').replace('{','').replace('}','')
    return (f'QLabel {{ color:{fg.name()}; background: rgba({bg.red()},{bg.green()},{bg.blue()},{round(255*int(d["bg_opacity"])/100)}); '
            f'border:2px solid {border.name()}; border-radius:{int(d["corner_radius"])}px; padding:9px; font-size:{int(d["font_size"])}px; '
            f'font-weight:{"bold" if d.get("bold") else "normal"};text-decoration:{"underline" if d.get("underline") else "none"};'+(f'font-family:"{family}";' if family else '')+'}')


class SettingsDialog(QDialog):
    pack_status=Signal(str,bool)
    styles_ready=Signal(object)
    styles_error=Signal(str)
    def __init__(self,config_path,config,parent=None):
        super().__init__(parent); self.setWindowTitle(tr('ぷちとも · 設定','PuchiTomo · Settings')); self.resize(800,610); self.setMinimumSize(650,480)
        self.positioned=False
        if parent and parent.windowFlags() & Qt.WindowType.WindowStaysOnTopHint:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,True)
        self.path=Path(config_path); self.base=self.path.parent; self.original=copy.deepcopy(config); self.result_config=None
        self.tts=copy.deepcopy(config.get('tts',{})); self.overlay={**DEFAULT_OVERLAY,**config.get('overlay',{})}
        character_path=Path(config.get('conversation',{}).get('character','character.json'))
        self.character=read_json(character_path if character_path.is_absolute() else self.base/character_path)
        self.styles=[]; self.preview_player=None; self.loading=False; self.done_loading=False; self.action_requested=None
        layout=QVBoxLayout(self); title=QLabel(tr('設定','Settings')); title.setStyleSheet('font-size:24px;font-weight:bold;color:#392f3d;padding:5px;'); layout.addWidget(title)
        body=QHBoxLayout(); layout.addLayout(body,1); nav=QWidget(); nav.setFixedWidth(150); nav.setObjectName('nav'); nav_layout=QVBoxLayout(nav); nav_layout.setSpacing(4); body.addWidget(nav); stack=QStackedWidget(); body.addWidget(stack,1)
        self.styles_ready.connect(self.on_styles); self.styles_error.connect(self.on_style_error)
        self.keys_page=KeyPage(self.original.get('shortcuts',{}),list_presets(self.base))
        self.nav_group=QButtonGroup(self); self.nav_group.setExclusive(True)
        for i,(label,page) in enumerate([(tr('一般','General'),self.general_tab()),(tr('キャラクター','Character'),self.character_tab()),(tr('人格','Personality'),self.persona_tab()),(tr('音声入力','Voice input'),self.input_tab()),(tr('音声出力','Voice output'),self.voice_tab()),(tr('吹き出し','Speech bubble'),self.overlay_tab()),(tr('システム','System'),self.system_tab()),(tr('ショートカット','Shortcuts'),self.keys_page)]):
            nav_button=QPushButton(label); nav_button.setObjectName('navButton'); nav_button.setCheckable(True); nav_button.setFocusPolicy(Qt.FocusPolicy.TabFocus); self.nav_group.addButton(nav_button,i); nav_layout.addWidget(nav_button)
            scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QScrollArea.Shape.NoFrame); scroll.setWidget(page); stack.addWidget(scroll)
        self.refresh_presets()
        nav_layout.addStretch(); self.nav_group.idClicked.connect(stack.setCurrentIndex); self.nav_group.button(0).setChecked(True)
        assets=(Path(__file__).parent/'assets').as_posix()
        self.setStyleSheet('QDialog{background:#faf7f9;color:#392f3d;} QLineEdit,QPlainTextEdit,QComboBox,QSpinBox,QDoubleSpinBox{background:white;border:1px solid #d7bdc8;border-radius:5px;padding:5px;} QPushButton{background:#f1dfe7;border:1px solid #d6b9c7;border-radius:6px;padding:6px 10px;} QPushButton:hover{background:#e8c9d8;} QPushButton:pressed{background:#caa4b5;padding-top:8px;padding-bottom:4px;} #nav{background:#f4edf1;border-radius:10px;} #navButton{text-align:left;padding:11px;border:0;background:transparent;} #navButton:checked{background:#873c55;color:white;} #navButton:pressed{background:#684254;color:white;padding-top:13px;padding-bottom:9px;}'
            +f'QAbstractSpinBox{{padding-right:24px;}} QAbstractSpinBox::up-button,QAbstractSpinBox::down-button{{width:20px;background:#f1dfe7;border:0;}} QAbstractSpinBox::up-arrow{{image:url("{assets}/up.svg");width:12px;height:10px;}} QAbstractSpinBox::down-arrow{{image:url("{assets}/down.svg");width:12px;height:10px;}}')
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        english=EN
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Save' if english else tr('保存','Save'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Cancel' if english else tr('キャンセル','Cancel'))
        buttons.accepted.connect(self.save); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.finished.connect(self.stop_preview)
        self.finished.connect(lambda:stop_movie(self.character_preview))
        self.finished.connect(self.stop_loading)
        self.initial_values=self.values()

    def showEvent(self,event):
        super().showEvent(event)
        if not self.positioned and self.parentWidget():
            self.positioned=True
            self.place_beside_mascot()
            QTimer.singleShot(0,self.place_beside_mascot)

    def place_beside_mascot(self):
        place_window_beside(self,self.parentWidget())

    def section(self,title,description=''):
        w=QWidget(); layout=QVBoxLayout(w); heading=QLabel(title); heading.setStyleSheet('font-size:19px;font-weight:bold;'); layout.addWidget(heading)
        if description:
            note=QLabel(description); note.setWordWrap(True); note.setStyleSheet('color:#74636d;'); layout.addWidget(note)
        return w,layout

    def general_tab(self):
        w,layout=self.section(tr('一般','General'),tr('普段の表示や起動時の動作。','Startup and display preferences.')); form=QFormLayout(); layout.addLayout(form)
        self.language=QComboBox()
        self.language.addItem('日本語','ja')
        self.language.addItem('English','en')
        self.language.setCurrentIndex(self.language.findData(LANG))
        form.addRow(tr('言語','Language'),self.language)
        hint=QLabel(tr('言語を変更して保存すると、ぷちともが再起動します。','Saving a language change restarts PuchiTomo.'))
        hint.setWordWrap(True)
        form.addRow(hint)
        self.topmost=QCheckBox(tr('常に最前面に表示','Always on top')); self.topmost.setChecked(self.original.get('topmost',True)); form.addRow(self.topmost)
        self.open_chat_start=QCheckBox(tr('起動時にチャット入力欄を表示','Open chat on startup')); self.open_chat_start.setChecked(self.original.get('open_chat_on_start',False)); form.addRow(self.open_chat_start)
        self.reaction_time=QSpinBox(); self.reaction_time.setRange(1,120); self.reaction_time.setValue(int(self.original.get('reaction_seconds',50))); form.addRow(tr('吹き出しを閉じる秒数','Hide bubble after (s)'),self.reaction_time)
        self.reaction_time.setToolTip(tr('吹き出しが消えるまで、返答の表情とポーズを保ちます。','The reply’s expression and pose stay until the bubble closes.'))
        self.idle_minutes=QSpinBox(); self.idle_minutes.setRange(1,120); self.idle_minutes.setValue(max(1,round(int(self.original.get('idle_sleep_seconds',300))/60))); self.idle_minutes.setSuffix(tr(' 分',' min')); form.addRow(tr('眠気表情までの待機時間','Idle time before sleep'),self.idle_minutes); layout.addStretch(); return w

    def character_tab(self):
        w,layout=self.section(tr('キャラクター','Character'),tr('表示画像と大きさを選べます。','Preview your character and change its size.')); form=QFormLayout(); layout.addLayout(form)
        self.character_picker=QComboBox()
        self.character_picker.setMinimumContentsLength(10)
        self.character_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.character_switch=QPushButton(tr('切り替え','Switch'))
        self.character_switch.clicked.connect(lambda:self.switch_character(self.character_picker.currentData()))
        picker_row=QHBoxLayout(); picker_row.addWidget(self.character_picker,1); picker_row.addWidget(self.character_switch)
        create=QPushButton(tr('キャラクター作成','Create character'))
        create.clicked.connect(self.open_sheetlab)
        picker_row.addWidget(create)
        form.addRow(tr('キャラクター選択','Choose character'),picker_row)
        self.character_picker.currentIndexChanged.connect(self.preview_selected_character)
        self.size=QSpinBox(); self.size.setRange(96,640); self.size.setValue(int(self.original.get('size',240))); self.size.setSuffix(' px'); form.addRow(tr('キャラサイズ','Size'),self.size)
        self.expression_grid=QGridLayout()
        self.expression_buttons=QButtonGroup(self)
        self.expression_buttons.setExclusive(True)
        for i,key in enumerate(SLOTS):
            button=QPushButton(w)
            button.setStyleSheet('QPushButton:checked{background:#873c55;color:white;}')
            button.setCheckable(True)
            self.expression_buttons.addButton(button,i)
        self.expression_buttons.button(0).setChecked(True)
        self.expression_buttons.idClicked.connect(self.refresh_character_preview)
        layout.addLayout(self.expression_grid)

        self.screen_modes=dict(self.original.get('screen_modes',{}))
        self.last_sides={}
        self.auto_flip=QCheckBox(tr('画面の左右で反転','Mirror across screen halves'))
        self.auto_flip.setToolTip(tr('オフにすると、どこに置いても元絵の向きで固定します。','Turn off to keep the original orientation.'))
        self.auto_flip.clicked.connect(self.toggle_flip)
        self.swap_sides=QPushButton(tr('左右を入れ替え','Swap sides'))
        self.swap_sides.clicked.connect(self.swap_preview)
        options=QHBoxLayout()
        options.addWidget(self.auto_flip)
        options.addStretch()
        options.addWidget(self.swap_sides)
        layout.addLayout(options)
        grid=QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(2)
        grid.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.character_preview=QLabel()
        self.right_preview=QLabel()
        self.left_label=QLabel()
        self.right_label=QLabel()
        for i,(label,picture) in enumerate(((self.left_label,self.character_preview),(self.right_label,self.right_preview))):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet('color:#74636d;')
            picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(label,0,i)
            grid.addWidget(picture,1,i)
        layout.addLayout(grid)
        layout.addStretch()
        return w

    def configure_expressions(self):
        visible=expression_choices(self.original,self.preview_art)
        for button in self.expression_buttons.buttons():
            self.expression_grid.removeWidget(button)
            button.hide()
        for index,(key,text) in enumerate(visible):
            button=self.expression_buttons.button(SLOTS.index(key))
            button.setText(text)
            width=2 if index==6 and len(visible)==7 else 1
            self.expression_grid.addWidget(button,index//4,index%4,1,width)
            button.show()
        if self.expression_buttons.checkedButton().isHidden():
            self.expression_buttons.button(0).setChecked(True)

    def toggle_flip(self,enabled):
        pid=self.character_picker.currentData()
        side=self.last_sides.get(pid,'right') if enabled else 'fixed'
        self.change_mode(pid,side)

    def swap_preview(self):
        pid=self.character_picker.currentData()
        self.change_mode(pid,'left' if self.last_sides[pid]=='right' else 'right')

    def change_mode(self,pid,side):
        default=original_side(self.preview_art.parts)
        initial=self.original.get('screen_modes',{})
        if side==default and pid not in initial:
            self.screen_modes.pop(pid,None)
        else:
            self.screen_modes[pid]=side
        self.refresh_character_preview()

    def refresh_character_preview(self,*args):
        art=self.preview_art
        pid=self.character_picker.currentData()
        parts=art.parts if art else None
        mode=screen_mode(parts,self.screen_modes,pid) if parts else 'fixed'
        flip=mode!='fixed'
        self.auto_flip.setVisible(bool(parts))
        self.auto_flip.setChecked(flip)
        for w in (self.swap_sides,self.left_label,self.right_label,self.right_preview):w.setVisible(flip)
        stop_movie(self.character_preview)
        self.character_preview.clear()
        self.right_preview.clear()
        if not art:
            self.character_preview.setText(tr('画像を読み込めません','Cannot load image'))
            return
        slot=SLOTS[self.expression_buttons.checkedId()]
        size=198 if flip else 228
        self.character_preview.setFixedSize(size,size)
        art.show(self.character_preview,slot,size)
        if flip:
            self.last_sides[pid]=mode
            mode=screen_mode(parts,self.screen_modes,pid,grabbed=slot=='grabbed')
            self.right_preview.setFixedSize(size,size)
            self.left_label.setText(tr('画面の左半分（','Left half (')+(tr('元絵','original') if mode=='left' else tr('反転','mirrored'))+'）')
            self.right_label.setText(tr('画面の右半分（','Right half (')+(tr('元絵','original') if mode=='right' else tr('反転','mirrored'))+'）')
            if slot in art.movies:
                self.right_preview.setText(tr('個別の動画は固定','Animation stays fixed'))
                return
            source=self.character_preview.pixmap()
            reverse=QPixmap.fromImage(source.toImage().flipped(Qt.Orientation.Horizontal))
            self.character_preview.setPixmap(source if mode=='left' else reverse)
            self.right_preview.setPixmap(source if mode=='right' else reverse)

    def preview_selected_character(self,*args):
        if not hasattr(self,'presets') or not hasattr(self,'character_preview'):return
        pid=self.character_picker.currentData()
        current=self.original.get('active_character') or 'original'
        self.character_switch.setEnabled(bool(pid and pid!=current))
        if not pid:return
        try:
            cfg=self.original if pid==current else activate(self.original,self.presets[pid])
            self.preview_art=CharacterArt(self.base,cfg)
            if pid == current:
                motion = self.preview_art.motion
                self.motion_level.setEnabled(bool(motion and len(motion.available()) > 1))
            self.configure_expressions()
            self.refresh_character_preview()
        except (OSError,ValueError,KeyError):
            self.preview_art=None
            self.refresh_character_preview()

    def open_sheetlab(self):
        from SheetLab.sheetlab import Lab
        self.sheetlab = Lab(self, self.base)
        self.sheetlab.closed.connect(self.sync_presets)
        self.sheetlab.show()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and hasattr(self, 'presets'):
            self.sync_presets()

    def sync_presets(self):
        # A standalone SheetLab can also change the list while settings is open.
        presets=list_presets(self.base)
        if presets != {k:v for k,v in self.presets.items() if 'config' in v}:
            added=presets.keys()-self.presets.keys()
            self.refresh_presets(next(iter(added),self.character_picker.currentData()))
        elif self.preview_art and self.preview_art.artwork_changed():
            self.preview_selected_character()

    def refresh_presets(self,selected=None):
        self.presets=list_presets(self.base); current=self.original.get('active_character') or 'original'
        if current not in self.presets:
            self.presets[current]={'id':current,'name':self.character.get('character_name','PuchiTomo'),'credits':{}}
        self.character_picker.blockSignals(True); self.character_picker.clear()
        for pid,p in self.presets.items():
            label=p['name']+(tr('（使用中）',' (active)') if pid==current else '')
            self.character_picker.addItem(label,pid)
        if selected not in self.presets:
            selected = current
        self.character_picker.setCurrentIndex(max(0,self.character_picker.findData(selected or current)))
        self.character_picker.blockSignals(False); self.preview_selected_character()

    def switch_character(self,pid=None):
        if not isinstance(pid,str):pid=self.character_picker.currentData()
        if not pid or pid==(self.original.get('active_character') or 'original'):return
        if not self.confirm_discard(tr('ほかの変更を破棄して切り替える','Discard other changes and switch'),keep_modes=True):return
        try:
            snapshot(self.base,self.original,self.character)
            cfg=adapt_voice(activate(self.original,self.presets[pid]))
            cfg['screen_modes']=dict(self.screen_modes)
            CharacterArt(self.base,cfg)
            write_json(self.path,cfg)
        except (OSError,ValueError,KeyError) as exc:QMessageBox.warning(self,tr('切替できません','Cannot switch'),str(exc)); return
        self.result_config=cfg; self.accept()

    def input_tab(self):
        w,layout=self.section(tr('音声入力','Voice input'),tr('テストとLiveで同じマイクを使います。初回はChromeでマイクを許可してください。','The test and Live use the same mic. Allow microphone access in Chrome when prompted.')); form=QFormLayout(); layout.addLayout(form)
        from PySide6.QtMultimedia import QMediaDevices
        self.devices=QMediaDevices(self)
        self.microphone=QComboBox()
        self.microphone.setMinimumContentsLength(20)
        self.microphone.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.refresh_mics()
        self.devices.audioInputsChanged.connect(self.refresh_mics)
        form.addRow(tr('マイク','Microphone'),self.microphone)
        self.port=QSpinBox(); self.port.setRange(1024,65535); self.port.setValue(int(self.original.get('stt_port',8767)))
        self.mic_actions=[]
        for label,action in [(tr('マイクテスト（GPT送信なし）','Test mic (no GPT usage)'),'mic_test'),(tr('マイク画面を再接続','Reconnect microphone'),'mic_reconnect')]:
            button=QPushButton(label); self.mic_actions.append((button,label)); button.clicked.connect(lambda _,a=action:self.request_action(a)); layout.addWidget(button)
        self.microphone.currentIndexChanged.connect(self.update_mic_actions)
        self.port.valueChanged.connect(self.update_mic_actions)
        layout.addStretch(); return w

    def refresh_mics(self):
        chosen=self.microphone.currentData()
        if chosen is None:chosen=self.original.get('mic_device','')
        self.microphone.blockSignals(True)
        self.microphone.clear()
        self.microphone.addItem(tr('既定のマイク','Default microphone'),'')
        for device in self.devices.audioInputs():
            label=device.description()
            if label and self.microphone.findData(label)<0:self.microphone.addItem(label,label)
        if chosen and self.microphone.findData(chosen)<0:
            self.microphone.addItem(chosen+tr('（未接続）',' (offline)'),chosen)
        self.microphone.setCurrentIndex(max(0,self.microphone.findData(chosen)))
        self.microphone.blockSignals(False)

    def update_mic_actions(self,*args):
        changed=self.microphone.currentData()!=self.original.get('mic_device','') or self.port.value()!=self.original.get('stt_port',8767)
        for button,label in self.mic_actions:
            button.setText((tr('保存して','Save and ') if changed else '')+label)

    def ai_tab(self):
        w,layout=self.section(tr('AI・会話','AI and chat'),tr('現在はGPT-6 Lunaを自動使用します。','Select a supported model automatically.')); form=QFormLayout(); layout.addLayout(form); conv=self.original.get('conversation',{})
        form.addRow(tr('モデル','Model'),QLabel(conv.get('model') or 'gpt-6-luna')); form.addRow('reasoning effort',QLabel(conv.get('effort') or 'low')); form.addRow(tr('ローカル保存先','Local folder'),QLabel(conv.get('directory','')))
        button=QPushButton(tr('会話を再接続','Reconnect')); button.clicked.connect(lambda:self.request_action('reconnect')); layout.addWidget(button); layout.addStretch(); return w

    def system_tab(self):
        w,layout=self.section(tr('システム','System'),tr('ログ、接続エラー、利用枠を確認します。','Review logs, connection and usage.')); conv=self.original.get('conversation',{}); summary_path=self.base/conv.get('directory','')/'summary.json'
        self.natural_only=QCheckBox(tr('表情を変えない（Natural 固定）','Keep a neutral expression'))
        self.natural_only.setToolTip(tr('会話中と待機中の表情を固定します。瞬き・口パク・つままれ動作と声はそのままです。','Blinking, lip sync, dragging and speech stay on.'))
        self.natural_only.toggled.connect(self.idle_minutes.setDisabled)
        self.natural_only.toggled.connect(self.emotion_level.setDisabled)
        self.natural_only.setChecked(bool(self.original.get('natural_only',False)))
        layout.addWidget(self.natural_only)
        try:
            data=read_json(summary_path); stats=data.get('overall',{}); elapsed=stats.get('average_response_seconds'); message=tr(f"会話 {stats.get('round_trips',0)} 往復\n総トークン {stats.get('tokens',{}).get('total_tokens')}\n平均応答 {round(elapsed,2) if isinstance(elapsed,(int,float)) else '不明'} 秒",f"Chat turns  {stats.get('round_trips', 0)}\nTotal tokens  {stats.get('tokens', {}).get('total_tokens')}\nAverage response  {(round(elapsed, 2) if isinstance(elapsed, (int, float)) else '不明')} s")
            for bucket,window in data.get('windows',{}).items():
                if window.get('previous') is not None:message+=tr(f"\n{bucket} 残量 {window['previous']}%",f"\n{bucket} remaining {window['previous']}%")
        except (OSError,ValueError):message=tr('まだ計測ログがありません。','No usage data yet.')
        label=QLabel(message); label.setWordWrap(True); layout.addWidget(label); button=QPushButton(tr('会話ログを表示','Show chat history')); button.clicked.connect(lambda:self.request_action('log')); layout.addWidget(button)
        try:model=read_json(summary_path.with_name('session.json')).get('model')
        except (OSError,ValueError):model=conv.get('model')
        model=tr('自動（接続時に決定）','Automatic') if model in (None,'auto') else model
        layout.addWidget(QLabel(tr('モデル：','Model · ')+model)); reconnect=QPushButton(tr('会話を再接続（接続エラー時）','Reconnect chat')); reconnect.clicked.connect(lambda:self.request_action('reconnect')); layout.addWidget(reconnect)
        advanced=QPushButton(tr('詳細な接続設定','Advanced connections'))
        advanced.setCheckable(True)
        panel=QWidget()
        form=QFormLayout(panel)
        form.addRow(tr('マイク連携ポート','Microphone port'),self.port)
        form.addRow(tr('ローカルTTSの接続先','Local TTS URL'),self.voice_url)
        self.voice_url.show()
        panel.hide()
        advanced.toggled.connect(panel.setVisible)
        layout.addWidget(advanced)
        layout.addWidget(panel)
        about=QLabel(tr('ぷちとも 1.1.0 · 制作：OmebuAILab<br>ぷちともをアンインストールしても、Codex CLI と VOICEVOX は残ります。<br><a href="https://voicevox.hiroshiba.jp/term/">VOICEVOX 利用規約</a>・各キャラクターの利用規約をご確認ください。','PuchiTomo 1.1.0 · OmebuAILab<br>Uninstalling PuchiTomo leaves Codex CLI and VOICEVOX installed.<br>Check the <a href="https://voicevox.hiroshiba.jp/term/">VOICEVOX terms</a> and each character’s terms.')); about.setOpenExternalLinks(True); about.setWordWrap(True); layout.addWidget(about)
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        legal=QPushButton(tr('利用規約・プライバシー・クレジット','Terms, privacy & credits'))
        legal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(__file__).resolve().parent/'legal'/tr('ja.html','en.html')))))
        layout.addWidget(legal)
        layout.addWidget(QLabel('Qt / PySide6 (LGPLv3) · FFmpeg (LGPL 2.1+)'))
        layout.addStretch(); return w

    def request_action(self,action):
        if action.startswith('mic_') and self.values()!=self.initial_values:
            previous,persona=self.initial_values
            current,edited=self.values()
            if edited!=persona or any(current[k]!=previous.get(k) for k in current if k not in ('mic_device','stt_port')):
                box=QMessageBox(self)
                box.setWindowTitle(tr('設定','Settings'))
                box.setText(tr('ほかの設定にも変更があります。すべて保存してマイクを開きますか？','Save all changes and open the microphone?'))
                proceed=box.addButton(tr('保存して続ける','Save and continue'),QMessageBox.ButtonRole.AcceptRole)
                box.setDefaultButton(box.addButton(tr('キャンセル','Cancel'),QMessageBox.ButtonRole.RejectRole))
                box.exec()
                if box.clickedButton()!=proceed:return
            self.save()
            if not self.result_config:return
        else:
            if not self.confirm_discard():return
            super().reject()
        self.action_requested=action

    def voice_tab(self):
        w,layout=self.section(tr('音声出力','Voice output')); form=QFormLayout(); layout.addLayout(form)
        checks=QHBoxLayout()
        form.addRow(checks)
        self.live_tts=QCheckBox(tr('Liveで音声を読み上げる','Read Live replies aloud')); self.live_tts.setChecked(self.original.get('live_tts',True)); checks.addWidget(self.live_tts)
        self.chat_tts=QCheckBox(tr('文字チャットの返答も読み上げる','Read text chat replies aloud')); self.chat_tts.setChecked(self.original.get('chat_tts',True)); checks.addWidget(self.chat_tts)
        from aquestalk_tts import choices
        self.engine_picker=QComboBox()
        self.engine_picker.addItem(tr('VOICEVOX・ローカルサーバー','VOICEVOX / local server'), 'local')
        self.engine_picker.addItem(tr('ゆっくりボイス（AquesTalk / SofTalk）','AquesTalk / SofTalk'), 'aquestalk')
        self.engine_picker.addItem('Kokoro · English','kokoro')
        self.engine_picker.setCurrentIndex(max(0,self.engine_picker.findData(self.tts.get('engine'))))
        form.addRow(tr('音声エンジン','Speech engine'),self.engine_picker)
        self.aq_panel=QWidget()
        aq=QFormLayout(self.aq_panel)
        aq.setContentsMargins(0,0,0,0)
        locate=QPushButton(tr('AquesTalk対応の SofTalk.exe を指定','Locate SofTalk.exe'))
        locate.clicked.connect(self.pick_softalk); aq.addRow(locate)
        self.aq_path=QLabel();self.aq_path.setWordWrap(True)
        self.aq_path.setTextFormat(Qt.TextFormat.PlainText);aq.addRow(self.aq_path)
        self.show_softalk()
        self.aq_voice=QComboBox()
        for key,label in choices():
            self.aq_voice.addItem(label,key)
        self.aq_voice.setCurrentIndex(max(0,self.aq_voice.findData(self.tts.get('aq_voice','7-0'))))
        aq.addRow(tr('声の種類','Voice'),self.aq_voice)
        self.aq_pitch=QSpinBox()
        self.aq_pitch_slider=QSlider(Qt.Orientation.Horizontal)
        self.aq_pitch_slider.setAccessibleName(tr('音程','Pitch'))
        self.aq_pitch_slider.valueChanged.connect(self.aq_pitch.setValue)
        self.aq_pitch.valueChanged.connect(self.aq_pitch_slider.setValue)
        pitch_row=QHBoxLayout()
        pitch_row.addWidget(self.aq_pitch_slider,1)
        pitch_row.addWidget(self.aq_pitch)
        standard=QPushButton(tr('標準に戻す','Reset'))
        standard.clicked.connect(lambda:self.aq_pitch.setValue(100))
        pitch_row.addWidget(standard)
        aq.addRow(tr('音程','Pitch'),pitch_row)
        self.aq_pitch_hint=QLabel()
        self.aq_pitch_hint.setWordWrap(True)
        aq.addRow(self.aq_pitch_hint)
        self.aq_voice.currentIndexChanged.connect(self.update_pitch_range)
        self.update_pitch_range()
        self.aq_pitch.setValue(int(self.tts.get('aq_pitch',100)))
        self.aq_speed=QSpinBox()
        self.aq_speed.setRange(50,300)
        self.aq_speed.setValue(int(self.tts.get('aq_speed',100)))
        self.aq_speed.setSuffix(' %')
        aq.addRow(tr('話す速さ','Speaking rate'),self.aq_speed)
        self.aq_volume=QSpinBox()
        self.aq_volume.setRange(0,100)
        self.aq_volume.setValue(round(100*self.tts.get('volume',.8)))
        self.aq_volume.setSuffix(' %')
        aq.addRow(tr('再生音量','Volume'),self.aq_volume)
        layout.addWidget(self.aq_panel)
        self.ko_panel=QWidget()
        k=QFormLayout(self.ko_panel)
        k.setContentsMargins(0,0,0,0)
        self.ko_voice=QComboBox()
        for key in ko.VOICES:
            region='US' if key[0]=='a' else 'UK'
            self.ko_voice.addItem(f'{key[3:].title()} · {region} · {key[1].upper()}',key)
        self.ko_voice.setCurrentIndex(max(0,self.ko_voice.findData(self.tts.get('kokoro_voice'))))
        k.addRow(tr('声','Voice'),self.ko_voice)
        self.ko_speed=QDoubleSpinBox()
        self.ko_speed.setRange(.65,1.5)
        self.ko_speed.setSingleStep(.05)
        self.ko_speed.setValue(self.tts.get('kokoro_speed',1.0))
        k.addRow(tr('速さ','Speed'),self.ko_speed)
        self.ko_volume=QSpinBox()
        self.ko_volume.setRange(0,100)
        self.ko_volume.setSuffix(' %')
        self.ko_volume.setValue(round(self.tts.get('volume',.8)*100))
        k.addRow(tr('音量','Volume'),self.ko_volume)
        self.download=QPushButton(tr('英語音声をダウンロード（約148 MB）','Download English voices (148 MB)'))
        self.download.clicked.connect(self.download_pack)
        self.download.setToolTip(tr('ダウンロードが終わるまでこの画面を開いてください。','Keep this window open until the download finishes.'))
        self.pack_status.connect(self.pack_update)
        self.downloading=False
        k.addRow(self.download)
        self.download.setVisible(not ko.installed())
        layout.addWidget(self.ko_panel)
        self.server_panel=QWidget()
        form=QFormLayout(self.server_panel)
        form.setContentsMargins(0,0,0,0)
        layout.addWidget(self.server_panel)
        self.voice_url=QLineEdit(local_address(self.tts),self)
        self.voice_url.hide()
        self.voice_url.setPlaceholderText('http://127.0.0.1:50021')
        self.voice_select=QComboBox(self); self.voice_select.addItem(self.tts.get('style_label','ずんだもん（ノーマル）'),int(self.tts.get('style_id',3))); self.voice_select.hide()
        choose=QPushButton(tr('声を選ぶ','Choose voice')); choose.clicked.connect(self.choose_voice)
        voice_row=QHBoxLayout()
        self.voice_selected=QLabel(self.voice_select.currentText()); voice_row.addWidget(self.voice_selected,1); voice_row.addWidget(choose); form.addRow(tr('選択中の音声','Current voice'),voice_row); self.voice_select.currentTextChanged.connect(self.voice_selected.setText)
        self.voice_status=QLabel(); self.voice_status.setWordWrap(True)
        self.voice_status.setMinimumHeight(16)
        self.credit=QLabel(''); self.credit.setWordWrap(True); self.voice_select.currentIndexChanged.connect(self.update_credit); self.voice_url.textChanged.connect(self.update_credit)
        self.voice_url.textChanged.connect(lambda _:self.styles.clear())
        self.voice_spins={}
        for key,(label,minimum,maximum,default) in PARAMETERS.items():
            spin=QDoubleSpinBox(); spin.setDecimals(2); spin.setRange(minimum,maximum); spin.setSingleStep(.05 if key!='pitchScale' else .01); spin.setValue(float(self.tts.get('voice_params',{}).get(key,default))); slider=QSlider(Qt.Orientation.Horizontal); slider.setRange(round(minimum*100),round(maximum*100)); slider.setValue(round(spin.value()*100)); slider.valueChanged.connect(lambda n,s=spin:s.setValue(n/100)); spin.valueChanged.connect(lambda n,s=slider:s.setValue(round(n*100))); row=QHBoxLayout(); row.addWidget(slider,1); row.addWidget(spin); form.addRow(label,row); self.voice_spins[key]=spin
        reset=QPushButton(tr('音声調整を標準値に戻す','Reset voice settings')); reset.clicked.connect(lambda:[self.voice_spins[k].setValue(v[3]) for k,v in PARAMETERS.items()]); form.addRow(reset)
        self.voice_url.setToolTip(tr('ローカルTTSアドレス','Local TTS URL'))
        layout.addWidget(self.credit)
        layout.addWidget(self.voice_status)
        sample_form=QFormLayout()
        layout.addLayout(sample_form)
        self.test_text=QLineEdit('こんにちは！ 今日もよろしくね。'); sample_form.addRow(tr('試聴する文章','Sample text'),self.test_text)
        self.engine_picker.currentIndexChanged.connect(self.engine_changed)
        self.engine_changed()
        row=QHBoxLayout(); test=QPushButton(tr('試聴（GPT消費なし）','Preview (no GPT usage)')); test.clicked.connect(self.preview_voice); stop=QPushButton(tr('停止','Stop')); stop.clicked.connect(self.stop_preview); row.addWidget(test); row.addWidget(stop); layout.addLayout(row)
        layout.addStretch(); return w

    def show_softalk(self):
        from connections import softalk
        try:self.aq_path.setText(str(softalk()))
        except RuntimeError as exc:self.aq_path.setText(str(exc))

    def pick_softalk(self):
        from onboarding import choose_path
        from aquestalk_tts import shutdown
        self.stop_preview()
        if choose_path(self,'softalk'):
            shutdown()
            self.show_softalk()

    def update_pitch_range(self, *args):
        from aquestalk_tts import pitch_range
        key=self.aq_voice.currentData()
        limits=pitch_range(key)
        self.aq_pitch.setRange(*limits)
        self.aq_pitch_slider.setRange(*limits)
        self.aq_pitch_hint.setText(tr('標準は100です。','Default is 100.') if key.startswith('11-') else
                                   tr('標準は100です。音程を上げると話す速さも上がります。','Default is 100. Higher pitch also increases speed.'))

    def download_pack(self):
        if self.downloading:return
        self.downloading=True
        self.download.setEnabled(False)
        def worker():
            try:
                ko.install(lambda msg:self.pack_status.emit(msg,False))
                message=tr('導入完了。試聴できます。','Ready. Try the preview.')
            except Exception as exc:message=tr('導入失敗。再試行できます。','Download failed. Retry. ')+str(exc)
            try:self.pack_status.emit(message,True)
            except RuntimeError:pass
        threading.Thread(target=worker,daemon=True).start()

    def pack_update(self,message,done):
        if done:
            self.downloading=False
            self.download.setEnabled(True)
            self.download.setVisible(not ko.installed())
        if self.engine_picker.currentData()=='kokoro':self.voice_status.setText(message)

    def engine_changed(self, *args):
        self.stop_preview()
        self.pending_picker=False
        aq=self.engine_picker.currentData()=='aquestalk'
        self.aq_panel.setVisible(aq)
        english=self.engine_picker.currentData()=='kokoro'
        self.server_panel.setVisible(not (aq or english))
        self.ko_panel.setVisible(english)
        ja='こんにちは！ 今日もよろしくね。'
        en='Hello! How is your day going?'
        if self.test_text.text() in (ja,en):self.test_text.setText(en if english else ja)
        if english:
            self.voice_status.setText(tr('このPCで音声を合成します。','Speech runs locally on your PC.') if ko.installed() else tr('初回のみGitHubとPyPIから取得します。','One-time download from GitHub and PyPI.'))
            self.update_credit()
            return
        self.voice_status.clear()
        if not aq and not self.styles:
            try:
                if detect_engine(self.tts,probe=False)=='voicevox':self.load_styles()
            except ValueError as exc:self.on_style_error(str(exc))
        self.update_credit()

    def choose_voice(self):
        if not self.styles:
            self.pending_picker=True; self.load_styles(); return
        cfg=voicevox_config(self.voice_config()); cfg['timeout_seconds']=5
        cfg["voicevox_url"]=self.styles[0].get("source_url",cfg["voicevox_url"])
        picker=VoicePicker(self.styles,cfg,self.voice_select.currentData(),self.preview_style,self.stop_preview,self)
        if picker.exec() and picker.chosen:
            index=self.voice_select.findText(picker.chosen['label'])
            if index>=0:self.voice_select.setCurrentIndex(index)

    def preview_style(self,style,text,status):
        cfg=self.voice_config(); cfg['style_id']=style['id']; cfg['style_label']=style['label']; cfg['emotion_styles']={}
        self.play_preview(cfg,text,status)

    def voice_config(self):
        if self.engine_picker.currentData()=='kokoro':
            return dict(self.tts,engine='kokoro',kokoro_voice=self.ko_voice.currentData(),
                        kokoro_speed=self.ko_speed.value(),volume=self.ko_volume.value()/100)
        if self.engine_picker.currentData()=='aquestalk':
            return dict(self.tts,engine='aquestalk',aq_voice=self.aq_voice.currentData(),
                        aq_speed=self.aq_speed.value(),aq_pitch=self.aq_pitch.value(),
                        volume=self.aq_volume.value()/100)
        cfg=copy.deepcopy(self.tts); cfg.update(engine='local',local_url=self.voice_url.text().strip(),voice_params={k:v.value() for k,v in self.voice_spins.items()})
        if self.voice_select.currentData() is not None:cfg.update(style_id=int(self.voice_select.currentData()),style_label=self.voice_select.currentText())
        return cfg

    def update_credit(self,*args):
        if self.engine_picker.currentData()=='kokoro':
            self.credit.setText('Kokoro-82M · hexgrad · Apache-2.0 / kokoro-onnx · MIT')
            return
        if self.engine_picker.currentData()=='aquestalk':
            self.credit.setText(tr('音声合成　AquesTalk（株式会社アクエスト）／ SofTalk','AquesTalk / SofTalk'))
            return
        try:voicevox=detect_engine({'local_url':self.voice_url.text().strip()},probe=False)=='voicevox'
        except ValueError:voicevox=False
        if voicevox:
            label=self.voice_select.currentText().split('（',1)[0].split('(',1)[0].strip()
            self.credit.setText(tr('音声クレジット：VOICEVOX:','Voice · VOICEVOX:')+label)
        else:self.credit.clear()

    def load_styles(self):
        if self.loading:return
        from connections import available_styles
        self.loading_url=self.voice_url.text()
        self.loading=True
        self.voice_status.setText(tr('声を確認しています…','Loading voices…'))
        cfg=self.voice_config()
        def work():
            try:
                try:styles=available_styles(cfg)
                except Exception as exc:self.styles_error.emit(str(exc))
                else:self.styles_ready.emit(styles)
            except RuntimeError:pass  # dialog already deleted
        threading.Thread(target=work,daemon=True).start()

    def on_styles(self,styles):
        self.loading=False
        if self.done_loading or self.engine_picker.currentData()!='local':return
        if self.loading_url!=self.voice_url.text():
            self.voice_status.clear()
            if self.pending_picker:self.load_styles()
            return
        if not styles:
            self.on_style_error(tr('話者がいません。VOICEVOXを確認してください。','No voices found. Check VOICEVOX.'))
            return
        self.styles=styles
        self.populate_styles()
        if any(s['label']==self.voice_select.currentText() for s in styles):
            self.voice_status.clear()
        else:self.voice_status.setText(tr('現在の声が見つかりません。「声を選ぶ」で変更できます。','Voice unavailable. Choose another voice.'))
        if getattr(self,'pending_picker',False):
            self.pending_picker=False; self.choose_voice()


    def on_style_error(self,error):
        self.loading=False
        self.pending_picker=False
        if not self.done_loading and self.engine_picker.currentData()=='local':
            self.voice_status.setText(tr('声を取得できません。右クリック → 接続ガイドで接続を確認してください。','Could not load voices. Right-click the character and check Connection setup.'))
            self.voice_status.setTextFormat(Qt.TextFormat.PlainText)
            self.voice_status.setText(self.voice_status.text()+' '+error[:200])
            self.voice_status.setToolTip(error)

    def stop_loading(self,*args):
        self.done_loading=True
        self.pending_picker=False

    def populate_styles(self):
        if not self.styles:return
        prev=self.voice_select.currentData(); old_label=self.voice_select.currentText()
        self.voice_select.clear()
        for style in self.styles:
            self.voice_select.addItem(style['label'],style['id'])
        index=self.voice_select.findText(old_label)
        if index<0 and prev is not None:
            self.voice_select.insertItem(0,old_label,prev); index=0
        if index>=0:self.voice_select.setCurrentIndex(index)

    def preview_voice(self):
        self.play_preview(self.voice_config(),self.test_text.text(),self.voice_status)

    def play_preview(self,cfg,text,status):
        self.stop_preview()
        if not text.strip():return
        try:
            self.preview_player=SoVITSPlayer(self.base,cfg,self); self.preview_player.state_changed.connect(lambda s:status.setText({'generating':tr('音声生成中…','Generating…'),'speaking':tr('試聴中…','Playing…'),'ready':tr('試聴終了','Finished')}.get(s,s))); self.preview_player.failed.connect(status.setText); self.preview_player.say(text,'natural')
        except Exception as exc:status.setText(str(exc))

    def stop_preview(self,*args):
        if self.preview_player:
            player=self.preview_player; self.preview_player=None; player.stop(); player.deleteLater()

    def persona_tab(self):
        w=QWidget(); layout=QVBoxLayout(w); form=QFormLayout(); layout.addLayout(form)
        self.personas=QComboBox()
        row=QHBoxLayout()
        row.addWidget(self.personas,1)
        for title,tone,summary in (
            (tr('気さくな友だち','Friendly companion'),tr('親しみのあるくだけた話し言葉。','Warm, casual language.'),tr('対等な友だちとして、気軽に雑談する。相手の好きなものに興味を持つ。','Chat as a friend. Take an interest in what the user enjoys.')),
            (tr('穏やかな聞き役','Gentle listener'),tr('ゆったりとした柔らかい敬語。','Polite, gentle and unhurried.'),tr('相手の話を受け止める。相談されたら、まず気持ちを確かめてから提案する。','Listen first and acknowledge feelings before offering advice.')),
            (tr('元気な応援役','Cheerleader'),tr('明るくテンポのよい短い言葉。','Cheerful, short and lively.'),tr('相手の小さな進歩にも気づき、具体的に褒める。疲れているときは休息を勧める。','Notice small wins. Give specific praise and suggest breaks when needed.')),
            (tr('冷静な相棒','Calm partner'),tr('落ち着いた簡潔な口調。','Calm and concise.'),tr('一緒に考える相棒。要点を整理し、必要なときだけ次の一歩を提案する。','Think things through together. Summarize key points and suggest a next step when useful.'))):
            self.personas.addItem(title,(tone,summary))
        apply=QPushButton(tr('口調と性格に反映','Apply to tone and personality'))
        apply.clicked.connect(self.apply_persona)
        row.addWidget(apply)
        form.addRow(tr('ひな形','Preset'),row)
        levels = self.original.get('expression_levels', {})
        def frequency(key, label):
            box = QComboBox()
            for code, title in [('low',tr('小','Low')), ('medium',tr('中','Medium')), ('high',tr('大','High'))]:
                box.addItem(title, code)
            value = levels.get(key, DEFAULT_LEVELS[key])
            box.setCurrentIndex(box.findData(value if value in ('low','medium','high') else DEFAULT_LEVELS[key]))
            form.addRow(label, box)
            return box
        self.emotion_level = frequency('emotion', tr('表情の頻度','Expression frequency'))
        self.motion_level = frequency('motion', tr('動作の頻度','Gesture frequency'))
        self.motion_level.setEnabled(False)
        hint = QLabel(tr('普段の会話で、表情やポーズを変える頻度です。動作は追加ポーズのあるキャラで使えます。',
                         'How often your companion changes expression or pose in conversation. Gestures require extra poses.'))
        hint.setWordWrap(True)
        form.addRow(hint)
        self.name=QLineEdit(self.character.get('character_name','PuchiTomo')); form.addRow(tr('名前','Name'),self.name)
        self.tone=QPlainTextEdit(self.character.get('tone','')); self.tone.setMaximumHeight(70); form.addRow(tr('口調','Tone'),self.tone)
        self.persona=QPlainTextEdit('\n'.join(self.character.get('persona',{}).get('summary',[]))); form.addRow(tr('性格・関係性','Personality'),self.persona)
        self.rules=QPlainTextEdit('\n'.join(self.character.get('conversation_rules',[]))); form.addRow(tr('会話ルール','Chat rules'),self.rules)
        self.persona.setMaximumHeight(110)
        self.rules.setMaximumHeight(110)
        self.length=QSpinBox(); self.length.setRange(20,500); self.length.setValue(int(self.character.get('max_text_chars',180))); form.addRow(tr('最大文字数','Max length'),self.length)
        note=QLabel(tr('ひな形を反映した後も自由に編集できます。人格を変更すると、次回起動時に新しい会話が始まります。','You can edit a preset after applying it. A personality change starts a new chat on the next launch.')); note.setWordWrap(True); layout.addWidget(note); return w

    def apply_persona(self):
        tone,summary=self.personas.currentData()
        self.tone.setPlainText(tone)
        self.persona.setPlainText(summary)

    def overlay_tab(self):
        w=QWidget(); layout=QVBoxLayout(w); form=QFormLayout(); layout.addLayout(form); self.appearance={}
        self.font=QFontComboBox(); self.font.setCurrentFont(QFont(self.overlay.get('font_family') or 'Yu Gothic UI')); self.font.currentFontChanged.connect(self.update_preview); form.addRow(tr('フォント','Font'),self.font)
        for key,label,lo,hi in [('font_size',tr('文字サイズ','Font size'),10,36),('bg_opacity',tr('背景の不透明度','Opacity'),0,100),('corner_radius',tr('角の丸み','Corner radius'),0,24),('type_interval_ms',tr('1文字の表示間隔 (ms)','Typing delay (ms)'),10,100)]:
            spin=QSpinBox(); spin.setRange(lo,hi); spin.setValue(int(self.overlay[key])); spin.valueChanged.connect(self.update_preview); self.appearance[key]=spin; form.addRow(label,spin)
        self.color_buttons={}
        for key,label in [('text_color',tr('文字色','Text color')),('bg_color',tr('背景色','Background')),('border_color',tr('枠の色','Border'))]:
            button=QPushButton(); self.color_buttons[key]=button; self.paint_color(key,button); button.clicked.connect(lambda _,k=key,b=button:self.choose_color(k,b)); form.addRow(label,button)
        self.bold=QCheckBox(tr('太字','Bold')); self.bold.setChecked(bool(self.overlay['bold'])); self.bold.toggled.connect(self.update_preview)
        self.underline=QCheckBox(tr('下線','Underline')); self.underline.setChecked(bool(self.overlay['underline'])); self.underline.toggled.connect(self.update_preview); row=QHBoxLayout(); row.addWidget(self.bold); row.addWidget(self.underline); form.addRow(row)
        stage=QWidget(); stage.setStyleSheet('QWidget#previewStage{background:#ddd0d8;border-radius:8px;}'); stage.setObjectName('previewStage'); stage_layout=QVBoxLayout(stage); stage_layout.setContentsMargins(30,22,30,22)
        self.overlay_sample=QLabel(tr('こんにちは！\n今日も一緒に話そうよ。','Hello! How is your day going?')); self.overlay_sample.setWordWrap(True); self.overlay_sample.setAlignment(Qt.AlignmentFlag.AlignCenter); stage_layout.addWidget(self.overlay_sample); layout.addWidget(stage)
        reset=QPushButton(tr('吹き出しのデザインを標準に戻す','Reset bubble style')); reset.clicked.connect(self.reset_overlay); layout.addWidget(reset); layout.addStretch(); self.update_preview(); return w

    def paint_color(self,key,button):
        color=QColor(self.overlay[key]); swatch=QPixmap(32,18); swatch.fill(color); button.setIcon(QIcon(swatch)); button.setText(color.name())

    def reset_overlay(self):
        self.overlay.update(DEFAULT_OVERLAY)
        for key,spin in self.appearance.items():spin.setValue(DEFAULT_OVERLAY[key])
        for key,button in self.color_buttons.items():self.paint_color(key,button)
        self.font.setCurrentFont(QFont('Yu Gothic UI')); self.bold.setChecked(False); self.underline.setChecked(False); self.update_preview()

    def choose_color(self,key,button):
        c=QColorDialog.getColor(QColor(self.overlay[key]),self)
        if c.isValid():self.overlay[key]=c.name(); self.paint_color(key,button); self.update_preview()

    def overlay_config(self):
        return {**self.overlay,**{k:v.value() for k,v in self.appearance.items()},'font_family':self.font.currentFont().family(),'bold':self.bold.isChecked(),'underline':self.underline.isChecked()}

    def update_preview(self,*args):
        if hasattr(self,'overlay_sample'):self.overlay_sample.setStyleSheet(overlay_style(self.overlay_config()))

    def values(self):
        name=self.name.text().strip(); tone=self.tone.toPlainText().strip()
        character=copy.deepcopy(self.character); character.update(character_name=name,tone=tone,max_text_chars=self.length.value(),conversation_rules=[line.strip() for line in self.rules.toPlainText().splitlines() if line.strip()]); character.setdefault('persona',{})['summary']=[line.strip() for line in self.persona.toPlainText().splitlines() if line.strip()]
        # The editable persona does not replace the fixed JSON contract.
        if character!=self.character:character.pop('response_example',None)
        cfg=copy.deepcopy(self.original); cfg['tts']=self.voice_config(); cfg['overlay']=self.overlay_config(); cfg.update(topmost=self.topmost.isChecked(),open_chat_on_start=self.open_chat_start.isChecked(),reaction_seconds=self.reaction_time.value(),idle_sleep_seconds=self.idle_minutes.value()*60,mic_device=self.microphone.currentData(),size=self.size.value(),stt_port=self.port.value(),live_tts=self.live_tts.isChecked(),chat_tts=self.chat_tts.isChecked())
        cfg['language']=self.language.currentData()
        cfg['shortcuts']=self.keys_page.values()
        for key,value in self.original.get('shortcuts',{}).items():
            if key.startswith('pet:') and preset_language(self.base,key[4:]) not in (None,LANG):
                cfg['shortcuts'][key]=value
        cfg['natural_only']=self.natural_only.isChecked()
        cfg['expression_levels'] = dict(emotion=self.emotion_level.currentData(), motion=self.motion_level.currentData())
        cfg['screen_modes']=dict(self.screen_modes)
        cfg.update(startup_greeting=False,greeting_context=False)
        return cfg,character

    def confirm_discard(self,action=tr('破棄して閉じる','Discard and close'),*,keep_modes=False):
        if not hasattr(self,'initial_values'):return True
        cfg,character=self.values()
        if keep_modes:cfg['screen_modes']=self.initial_values[0]['screen_modes']
        if (cfg,character)==self.initial_values:return True
        box=QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr('未保存の変更','Unsaved changes'))
        box.setText(tr('向きの設定を保存し、ほかの変更を破棄して切り替えますか？','Save orientation, discard other changes and switch?') if keep_modes else tr('変更を破棄して閉じますか？','Discard changes and close?'))
        discard=box.addButton(action,QMessageBox.ButtonRole.DestructiveRole)
        back=box.addButton(tr('編集に戻る','Keep editing'),QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(back)
        box.setEscapeButton(back)
        box.exec()
        return box.clickedButton()==discard

    def reject(self):
        if self.confirm_discard():super().reject()

    def save(self):
        if self.downloading:
            QMessageBox.information(self,'Kokoro',tr('ダウンロード完了までお待ちください。','Wait for the download to finish.'))
            return
        if not self.keys_page.validate():return
        controller=self.parentWidget() if hasattr(self.parentWidget(),'keys') else None
        cfg,character=self.values()
        voice=cfg['tts']
        switching=cfg['language']!=LANG and preset_language(self.base,cfg.get('active_character'))==LANG
        if not switching and cfg['language']!=LANG and voice['engine']==self.initial_values[0]['tts']['engine']:
            adapt_voice_for_language(cfg,cfg['language'])
        voice['voice_language']=LANG if switching else cfg['language']
        if character==self.initial_values[1]:character=copy.deepcopy(self.character)
        if not character.get('character_name') or not character.get('tone'):
            QMessageBox.warning(self,tr('設定','Settings'),tr('名前と口調を入力してください。','Enter a name and tone.'))
            return
        try:
            if cfg['tts'].get('engine')=='local':
                cfg['tts']['local_url']=validate_address(local_address(cfg['tts']))
            CharacterArt(self.base,cfg)
            if controller:
                errors=controller.keys.set_bindings(controller.live_bindings(cfg))
                if errors:
                    QMessageBox.warning(self,tr('ショートカット','Shortcuts'),tr('他のアプリで使用中、または登録できないキーです。','Already in use or unavailable.')+'\n'+', '.join(errors))
                    return
            if character!=self.character:
                pid=cfg.get('active_character') or 'original'; folder=self.base/'characters'/pid; folder.mkdir(parents=True,exist_ok=True)
                path=folder/('persona-'+uuid.uuid4().hex[:8]+'.json'); write_json(path,character)
                cfg['conversation']['character']=path.relative_to(self.base).as_posix(); cfg['conversation']['directory']='runs/live-custom-'+uuid.uuid4().hex[:8]
            cfg['active_character']=cfg.get('active_character') or 'original'
            snapshot(self.base,cfg,character)
            if switching:cfg=local_character(self.base,cfg,cfg['language'])
            write_json(self.path,cfg)
        except (OSError,ValueError) as exc:
            if controller:controller.keys.set_bindings(controller.live_bindings(self.original),partial=True)
            QMessageBox.warning(self,tr('保存できません','Could not save'),str(exc))
            return
        self.result_config=cfg; self.accept()
