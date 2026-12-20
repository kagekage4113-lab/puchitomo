from shortcuts import GlobalKeys,groups
from language import tr,EN,LANG,adapt_voice
"""PuchiTomo floating desktop mascot. Reads the benchmark's response JSON files."""
import argparse
import random
import copy
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, QUrl, QRect, QPoint, QSize
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QPixmap, QCursor, QPainter
from SheetLab.swing import Swing
from apets_bench.poses import KEYS as POSES
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QSystemTrayIcon, QVBoxLayout, QWidget, QHBoxLayout, QPushButton, QPlainTextEdit, QLineEdit, QSizePolicy, QFrame, QLayout, QListWidget, QListWidgetItem, QStackedWidget, QMessageBox
from conversation import Conversation
from stt_bridge import SpeechBridge
from apets_bench.stream_text import split_ready
from character_assets import screen_mode, CharacterArt, EMOTIONS, stop_movie, list_presets, snapshot
from face_motion import EXPRESSION_HOLD_MS
from idle_motion import IdleSprite
from chat_history import chat_path, list_chats, remember_chat, turn_records
from apets_bench.core import write_json
import windows_position as native_position

ROOT = Path(__file__).resolve().parent
EXAMPLES = (tr('今日は何する？','What shall we do today?'), tr('やった！ いい感じじゃん！','Yes! That looks great!'), tr('うー、ちょっと悔しいな！','Oh, that is frustrating!'), tr('そっか。ちょっと寂しいね。','I see. That feels a little lonely.'), tr('えっ、ほんと！？','Wait, really?!'), tr('ん？ どういうこと？','Hmm, what do you mean?'), tr('ふぁ……ちょっと眠くなってきた。','Yawn… I am getting sleepy.'))


def read_config(path):
    data=json.loads(path.read_text(encoding='utf-8-sig'))
    if isinstance(data,dict) and 'tts' in data and 'conversation' in data:adapt_voice(data)
    return data


def path_from(base, name):
    p = Path(name).expanduser()
    return p if p.is_absolute() else base / p


def visible_on_screen(rect, screens):
    """Use real screen rectangles, not their union (which may contain DPI gaps)."""
    return any((overlap:=rect.intersected(screen.geometry())).width()>=16 and
               overlap.height()>=16 for screen in screens)


def recovery_position(area, width, height):
    return QPoint(max(area.left(),area.right()+1-width-30),
                  max(area.top(),area.bottom()+1-height-35))


def inward_mirror(facing, x, screen, previous=False):
    if facing not in ('left', 'right'):
        return False
    delta = 2 * (x - screen.left()) - screen.width()
    if not delta:
        return previous
    return (delta > 0) == (facing == 'right')


class MicPanel(QWidget):
    closed=Signal()
    def closeEvent(self,event):
        super().closeEvent(event); self.closed.emit()


class ChatEntry(QLineEdit):
    composing = Signal()

    def inputMethodEvent(self,event):
        # Japanese IMEs can keep a whole sentence in preedit until conversion.
        if event.preeditString():self.composing.emit()
        super().inputMethodEvent(event)


class Mascot(QWidget):
    speech_received = Signal(str, bool)
    speech_preview = Signal(str, bool)
    def __init__(self, config, config_path):
        super().__init__()
        self.cfg = config
        self.restart_requested=False
        self.restart_position=None
        self.config_path = config_path
        self.base = config_path.parent
        self.watch_dir = path_from(self.base, config['response_dir']) if config.get('response_dir') else None
        self.last_files = {}
        self.size_px = max(96, min(640, int(config.get('size', 240))))
        self.current = 'natural'
        self.drag_offset = None
        self.grabbed = False
        self.reply_pose_return = None
        self.reply_motion_seen = False
        self.grab_candidate=False
        self.offscreen_since=None
        self.last_visible_screen=None
        self.recovery_generation=0
        self.drag_monitor=None
        self.drag_crossed=False
        self.drag_moved=False
        self.native_drag_offset=None
        self.last_activity=time.monotonic()
        self.idle_sleep=False
        self.live = False
        self.mic_muted = False
        self.mic_test = False
        self.busy = False
        self.speaking = False
        self.bridge = None
        self.mic_window_opened = False
        self.mic_hold_until = 0.0
        self.conversation = self.new_conversation(config.get('conversation',{}))
        self.bind_conversation()
        self.last_input=''
        self.stream_active=False; self.stream_final=False; self.stream_audio=False; self.stream_item=None
        self.reply_tts=False
        self.stream_full=''; self.stream_queued=0; self.stream_started=False; self.stream_emotion='natural'; self.stream_start_time=None
        self.type_target=''; self.type_display=''; self.type_interval=25
        cfg_conversation=self.conversation.cfg
        try: self.character_name=read_config(path_from(self.base,cfg_conversation.get('character','character.json'))).get('character_name','PuchiTomo')
        except (OSError,ValueError):self.character_name='PuchiTomo'
        self.connection_label=tr('模擬モード','Test mode') if cfg_conversation.get('mock',True) else tr(f"{cfg_conversation.get('model','Codex')} / {cfg_conversation.get('effort','low')} · 未接続",f"{cfg_conversation.get('model', 'Codex')} / {cfg_conversation.get('effort', 'low')} · Offline")
        self.connection_error=None
        self.speech_received.connect(self.submit_voice)
        self.speech_preview.connect(self.preview_voice)
        self.tts = None
        self.sovits = None
        self.mouth_open = False
        self.eyes_closed = False
        self.tts_phase = 'ready'
        self.tts_metrics = None
        self.init_tts(config)
        self.chat = QWidget()
        self.chat.setWindowTitle(tr('ぷちとも · チャット履歴','PuchiTomo · Chat history'))
        self.chat.resize(720,560)
        chat_layout = QVBoxLayout(self.chat)
        self.chat_status = QLabel(self.connection_label+tr('（入力またはLive開始で接続準備）',' (prepares when typing or starting Live)'))
        self.chat_status.setWordWrap(True)
        self.history = QPlainTextEdit(); self.history.setReadOnly(True)
        chat_layout.addWidget(self.chat_status)
        history_layout=QHBoxLayout(); chat_layout.addLayout(history_layout,1)
        self.chat_list=QListWidget()
        self.chat_list.setIconSize(QSize(18,18)); self.chat_list.setMaximumWidth(270)
        self.chat_list.currentItemChanged.connect(self.preview_chat_entry)
        history_layout.addWidget(self.chat_list,1)
        self.chat_view=QStackedWidget()
        self.archived_text=QPlainTextEdit(); self.archived_text.setReadOnly(True)
        self.chat_view.addWidget(self.history); self.chat_view.addWidget(self.archived_text)
        history_layout.addWidget(self.chat_view,2)
        actions=QHBoxLayout(); chat_layout.addLayout(actions)
        new_chat=QPushButton(tr('新しいチャット','New chat')); new_chat.clicked.connect(self.start_new_chat); actions.addWidget(new_chat)
        self.resume_chat_button=QPushButton(tr('続きから話す','Resume chat')); self.resume_chat_button.clicked.connect(self.resume_chat_entry)
        self.resume_chat_button.setEnabled(False); actions.addWidget(self.resume_chat_button)
        self.chat.setStyleSheet('QWidget {background:#faf4f7;color:#392f3d;font-size:14px;} QPlainTextEdit,QLineEdit {background:white;border:1px solid #d7bdc8;border-radius:6px;padding:8px;} QPushButton {background:#8b334b;color:white;border:0;border-radius:7px;padding:8px;} QPushButton:disabled {background:#ad9aa1;}')
        self.restore_chat(cfg_conversation)
        self.mic_panel=MicPanel()
        self.mic_panel.closed.connect(self.stop_live)
        self.mic_panel.setWindowTitle(tr('ぷちとも · マイクテスト（GPT送信なし）','PuchiTomo · Microphone test (no GPT usage)'))
        self.mic_panel.resize(430,330)
        panel_layout=QVBoxLayout(self.mic_panel)
        self.test_status=QLabel(tr('マイク開始待ち','Waiting for microphone')); self.test_status.setWordWrap(True)
        self.test_preview=QLabel(tr('話した内容がここに表示されます。','Your transcript will appear here.')); self.test_preview.setWordWrap(True); self.test_preview.setTextFormat(Qt.TextFormat.PlainText)
        self.test_preview.setStyleSheet('background:#faf4f7;border:1px solid #d7bdc8;padding:10px;color:#392f3d;')
        self.test_preview.setMinimumHeight(48)
        self.test_history=QPlainTextEdit(); self.test_history.setReadOnly(True); self.test_history.setPlaceholderText(tr('確定した発言の履歴','Confirmed speech'))
        stop_test=QPushButton(tr('マイクテストを停止','Stop test')); stop_test.clicked.connect(self.stop_live)
        panel_layout.addWidget(self.test_status); panel_layout.addWidget(self.test_preview); panel_layout.addWidget(self.test_history); panel_layout.addWidget(stop_test)
        self.setWindowTitle(tr('ぷちとも','PuchiTomo'))
        flags=Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if config.get('topmost',True):flags|=Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.art=CharacterArt(self.base,config)
        self.frames=self.art.frames

        self.sprite = IdleSprite(self)
        self.swing = Swing(self)
        self.sprite.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sprite.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.blink_timer = QTimer(self)
        self.blink_timer.setSingleShot(True)
        self.blink_timer.timeout.connect(self.advance_blink)
        # The caption has its own surface. Its line count must never resize
        # the layered window that holds the character, even for one frame.
        self.caption = QWidget(self, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                             Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        self.caption.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.caption.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.bubble = QLabel(self.caption)
        self.bubble.setTextFormat(Qt.TextFormat.PlainText)
        self.bubble.setWordWrap(True)
        self.bubble.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bubble.setStyleSheet('QLabel { color: #392f3d; background: rgba(255,250,253,245); border: 2px solid #ad7d91; border-radius: 13px; padding: 9px; font-size: 14px; }')
        self.apply_overlay()
        self.bubble.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.caption.hide()

        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.addWidget(self.sprite)
        shortcuts = QHBoxLayout()
        self.live_btn = QPushButton('● Live',self)
        self.chat_btn = QPushButton(tr('チャット','Chat'),self)
        self.controls_visible=bool(config.get('controls_visible',True))
        self.resume_input=bool(config.get('open_chat_on_start'))
        for button in (self.live_btn,self.chat_btn):
            button.setStyleSheet('QPushButton {background:#663344;color:white;border:1px solid #b47990;border-radius:8px;padding:5px 8px;font-size:12px;} QPushButton:hover {background:#9d526b;}')
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            policy=button.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            button.setSizePolicy(policy)
            button.setVisible(self.controls_visible)
            shortcuts.addWidget(button)
        self.live_btn.clicked.connect(self.toggle_live)
        self.chat_btn.clicked.connect(self.toggle_chat)
        layout.addLayout(shortcuts)
        self.composer=QFrame(self)
        self.composer.setObjectName('composeBar'); self.composer.setFixedHeight(41)
        policy = self.composer.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.composer.setSizePolicy(policy)
        self.composer.setStyleSheet('QFrame#composeBar{background:rgba(255,250,253,248);border:1px solid #d7bdc8;border-radius:20px;} QLineEdit{color:#392f3d;background:transparent;border:0;padding:3px;font-size:12px;} QPushButton{background:#873c55;color:white;border:0;border-radius:14px;font-size:17px;font-weight:bold;} QPushButton:disabled{background:#d9ccd1;color:white;}')
        compose=QHBoxLayout(self.composer); compose.setContentsMargins(10,4,5,4); compose.setSpacing(4)
        self.entry=ChatEntry(self.composer); self.entry.setPlaceholderText(tr(self.character_name+'に話しかける…','Talk to '+self.character_name+'…')); self.entry.setMinimumWidth(0)
        self.entry.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.send_btn=QPushButton('↑',self.composer); self.send_btn.setFixedSize(28,28); self.send_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus); self.send_btn.setToolTip(tr('送信（Enter）','Send (Enter)'))
        self.entry.returnPressed.connect(self.submit_chat); self.entry.textChanged.connect(self.sync_composer); self.send_btn.clicked.connect(self.submit_chat)
        self.entry.textEdited.connect(self.note_activity)
        self.entry.textEdited.connect(lambda text: self.prepare_chat() if text.strip() else None)
        self.entry.composing.connect(self.prepare_chat)
        compose.addWidget(self.entry,1); compose.addWidget(self.send_btn); layout.addWidget(self.composer)
        self.composer.hide(); self.sync_composer()
        self.transcript = QLabel('')
        self.transcript.setTextFormat(Qt.TextFormat.PlainText)
        self.transcript.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.transcript.setWordWrap(True)
        self.transcript.setFixedHeight(42)
        transcript_policy=QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        # Keep the space below the shortcut buttons even while the STT preview is hidden.
        # Otherwise showing it changes the window's bottom-anchored layout and moves the pet.
        transcript_policy.setRetainSizeWhenHidden(True)
        self.transcript.setSizePolicy(transcript_policy)
        self.transcript.setStyleSheet('QLabel {color:#392f3d;background:rgba(255,250,253,230);border:1px solid #d7bdc8;border-radius:7px;padding:3px;font-size:11px;}')
        layout.addWidget(self.transcript)
        self.transcript.hide()
        self.transcript_timeout=QTimer(self)
        self.transcript_timeout.setSingleShot(True)
        self.transcript_timeout.timeout.connect(self.hide_transcript)
        self.bubble_timeout = QTimer(self)
        self.bubble_timeout.setSingleShot(True)
        self.bubble_timeout.timeout.connect(self.reset)
        self.expression_timeout = QTimer(self)
        self.expression_timeout.setSingleShot(True)
        self.expression_timeout.timeout.connect(self.restore_natural_expression)
        self.type_timer=QTimer(self); self.type_timer.setInterval(25); self.type_timer.timeout.connect(self.type_next)
        self.refresh_sprite()
        self.fit_character_window()
        screen = QApplication.primaryScreen()
        self.last_visible_screen=screen.name()
        self.move_to_screen_corner(screen)

        self.setWindowIcon(QApplication.windowIcon())
        self.keys=GlobalKeys(self.handle_hotkey)
        self.key_errors=self.keys.set_bindings(self.live_bindings(self.cfg),partial=True)
        self.tray = QSystemTrayIcon(QApplication.windowIcon(), self)
        self.tray.setToolTip('PuchiTomo Mascot')
        self.refresh_tray_menu()
        self.tray.activated.connect(self.tray_activated)
        self.tray.show()
        if self.key_errors:
            self.tray.showMessage('PuchiTomo',tr('使用できないショートカット','Unavailable shortcuts')+' · '+', '.join(self.key_errors))
        self.watcher = QTimer(self)
        self.watcher.timeout.connect(self.poll)
        self.watcher.start(350)
        self.poll()
        self.mic_timer=QTimer(self)
        self.mic_timer.timeout.connect(self.refresh_live_status)
        self.mic_timer.start(300)
        self.refresh_live_status()
        self.idle_timer=QTimer(self); self.idle_timer.timeout.connect(self.check_idle); self.idle_timer.start(1000)
        self.visibility_timer=QTimer(self); self.visibility_timer.timeout.connect(self.check_screen_visibility); self.visibility_timer.start(300)
        QApplication.instance().aboutToQuit.connect(self.shutdown)

    def live_bindings(self,cfg):
        assigned=cfg.get('shortcuts',{})
        if not assigned:return {}
        return {k:assigned[k] for _,items in groups(list_presets(self.base)) for k,_ in items if k in assigned}

    def handle_hotkey(self,key):
        if (QApplication.activeModalWidget() or QApplication.activePopupWidget()
                or self.grabbed or self.drag_offset is not None):return
        from onboarding import launch_sheetlab
        actions={'visible':self.toggle_visible,'controls':self.toggle_controls,'settings':self.open_settings,
                 'creator':launch_sheetlab,'chat':self.toggle_chat,'live':self.toggle_live,'mute':self.toggle_mute,
                 'history':self.open_log,'restore':self.restore_to_screen,'new':self.start_new_chat}
        if key in actions:
            actions[key]()
        elif key.startswith('face:'):
            if self.art.parts and not self.cfg.get('natural_only'):self.preview_expression(key[5:])
        elif key in ('next','previous') or key.startswith('pet:'):
            self.shortcut_switch(key)

    def shortcut_switch(self,key):
        if self.busy or self.speaking or self.mic_test:
            self.tray.showMessage('PuchiTomo',tr('会話やテストの終了後に切り替えてください。','Finish the conversation or mic test first.'))
            return
        from character_assets import activate
        current=self.cfg.get('active_character') or 'original'
        records=list_presets(self.base)
        if not records:return
        if key.startswith('pet:'):target=key[4:]
        else:
            ids=list(records)
            pos=ids.index(current) if current in ids else (-1 if key=='next' else 0)
            target=ids[(pos+(1 if key=='next' else -1))%len(ids)]
        if target==current or target not in records:return
        try:
            cfg=adapt_voice(activate(self.cfg,records[target]))
            CharacterArt(self.base,cfg)
            read_config(path_from(self.base,cfg['conversation']['character']))
            snapshot(self.base,self.cfg)
            write_json(self.config_path,cfg)
        except (OSError,ValueError,KeyError) as exc:
            self.tray.showMessage('PuchiTomo',str(exc))
            return
        self.switch_active_character(cfg)

    def toggle_visible(self):
        if self.isVisible() and not self.isMinimized():self.hide()
        else:
            self.showNormal()
            self.raise_()

    def toggle_controls(self):
        self.set_controls(not self.controls_visible)

    def set_controls(self,visible):
        if visible==self.controls_visible:return
        if not visible:self.resume_input=not self.composer.isHidden()
        self.controls_visible=visible
        self.live_btn.setVisible(visible)
        self.chat_btn.setVisible(visible)
        self.composer.setVisible(visible and self.resume_input)
        if visible:self.chat_btn.setText(tr('閉じる','Close') if self.resume_input else tr('チャット','Chat'))
        self.position_caption()
        self.cfg['controls_visible']=visible
        try:
            disk=json.loads(self.config_path.read_text('utf-8-sig'))
            disk['controls_visible']=visible
            write_json(self.config_path,disk)
        except (ValueError,OSError) as exc:self.tray.showMessage('PuchiTomo',str(exc))
        if hasattr(self,'controls_action'):self.controls_action.setText(self.controls_label())

    def controls_label(self):
        if self.controls_visible:return tr('Live・チャットバーを隠す','Hide Live and chat bar')
        return tr('Live・チャットバーを表示','Show Live and chat bar')

    def open_chat(self):
        self.set_controls(True)
        self.note_activity()
        if self.composer.isHidden():
            self.composer.show(); self.chat_btn.setText(tr('閉じる','Close')); self.position_caption()
        self.show(); self.raise_(); self.activateWindow(); self.entry.setFocus(Qt.FocusReason.OtherFocusReason)

    def toggle_chat(self):
        if self.composer.isHidden():self.open_chat()
        else:
            self.composer.hide(); self.chat_btn.setText(tr('チャット','Chat')); self.position_caption()

    def open_log(self):
        from settings_ui import place_window_beside
        self.refresh_chat_list()
        topmost=bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        if bool(self.chat.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)!=topmost:
            self.chat.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,topmost)
        self.chat.show()
        place_window_beside(self.chat,self)
        QTimer.singleShot(0,lambda:place_window_beside(self.chat,self))
        self.chat.activateWindow()

    def refresh_chat_list(self):
        directory=self.cfg['conversation'].get('directory','')
        current=path_from(self.base,directory).resolve()
        presets=list_presets(self.base)
        presets.setdefault(self.cfg.get('active_character') or 'original',{'id':self.cfg.get('active_character') or 'original','name':self.character_name,'config':self.cfg,'conversation':self.cfg['conversation']})
        entries=list_chats(self.base,current,presets)
        self.chat_list.blockSignals(True); self.chat_list.clear()
        active_item=None; icons={}
        for entry in entries:
            active=entry['folder'].resolve()==current
            try:date=datetime.fromisoformat(entry['created_at']).astimezone().strftime('%Y/%m/%d %H:%M')
            except (ValueError,TypeError):date=tr('日付不明','Unknown date')
            item=QListWidgetItem(f"{'● ' if active else ''}{entry['title']}\n{date} · {entry['character_name']}")
            appearance=entry.get('appearance') or {}
            key=entry['character_id'],appearance.get('sprite')
            if key not in icons:
                try:icons[key]=QIcon(CharacterArt(self.base,appearance).frames['natural']) if appearance else QIcon()
                except (OSError,ValueError):icons[key]=QIcon()
            item.setIcon(icons[key])
            item.setData(Qt.ItemDataRole.UserRole,entry)
            self.chat_list.addItem(item)
            if active:active_item=item
        if active_item is None:
            active_item=QListWidgetItem(tr(f'● 現在のチャット\n{self.character_name}',f'● Current chat\n{self.character_name}'))
            self.chat_list.insertItem(0,active_item)
        self.chat_list.setCurrentItem(active_item)
        self.chat_list.blockSignals(False); self.preview_chat_entry(active_item)

    def preview_chat_entry(self,item,previous=None):
        entry=item.data(Qt.ItemDataRole.UserRole) if item else None
        current=path_from(self.base,self.cfg['conversation'].get('directory','')).resolve()
        if not entry or entry['folder'].resolve()==current:
            self.chat_view.setCurrentWidget(self.history)
            self.resume_chat_button.setEnabled(False); return
        lines=[]
        for turn in turn_records(entry['folder']):
            if isinstance(turn.get('input'),str):lines.append(tr('あなた: ','You · ')+turn['input'])
            response=turn.get('response')
            if isinstance(response,dict) and isinstance(response.get('text'),str):
                lines.append(entry['character_name']+': '+response['text'])
        self.archived_text.setPlainText('\n\n'.join(lines))
        self.chat_view.setCurrentWidget(self.archived_text)
        self.resume_chat_button.setEnabled(bool(entry.get('character_id')))

    def start_new_chat(self):
        cfg=copy.deepcopy(self.cfg)
        cfg['conversation']['directory']='runs/chat-'+uuid.uuid4().hex
        self.change_chat(cfg)

    def resume_chat_entry(self):
        item=self.chat_list.currentItem()
        entry=item.data(Qt.ItemDataRole.UserRole) if item else None
        if not entry or not entry['character_id']:return
        cfg=copy.deepcopy(self.cfg)
        cfg.update(entry['appearance'])
        # Older histories have no frequency settings. Use the current character
        # preferences even when the selected turn predates a preference change.
        preset = list_presets(self.base).get(entry['character_id'], {})
        cfg['expression_levels'] = preset.get('config', {}).get('expression_levels',
                                               entry['appearance'].get('expression_levels', {}))
        adapt_voice(cfg)
        cfg.update(active_character=entry['character_id'],conversation=entry['conversation'],character_credits=entry.get('credits',{}))
        self.change_chat(cfg)

    def change_chat(self,cfg):
        if self.busy or self.speaking:
            self.chat_status.setText(tr('返答・読み上げが終わってから切り替えてください。','Wait until the reply and audio finish.')); return
        try:
            chat_path(self.base,cfg['conversation']['directory'])
            read_config(path_from(self.base,cfg['conversation'].get('character','character.json')))
            CharacterArt(self.base,cfg)
            if path_from(self.base,self.cfg['conversation']['directory']).is_dir():
                remember_chat(self.base,self.cfg,self.character_name)
            snapshot(self.base,cfg)
            write_json(self.config_path,cfg)
        except (OSError,ValueError,KeyError) as exc:
            QMessageBox.warning(self,tr('チャット切替','Switch chat'),str(exc)); return
        self.switch_active_character(cfg,archive_previous=True)
        if not self.restart_requested:
            self.refresh_chat_list()
            self.open_chat()

    def bind_conversation(self):
        self.conversation.answer.connect(self.receive_answer)
        self.conversation.failed.connect(self.receive_error)
        self.conversation.finished.connect(self.turn_finished)
        self.conversation.connected.connect(self.on_connected)
        self.conversation.partial.connect(self.receive_partial)

    def new_conversation(self,config):
        settings=dict(config,language=LANG)
        settings['prepare_greeting']=False
        settings.setdefault('chat_titles',True)
        return Conversation(self.base,settings)

    def init_tts(self,config):
        try:
            if config.get('tts',{}).get('engine') in ('local','gpt_sovits','voicevox','aquestalk','kokoro'):
                from sovits_tts import SoVITSPlayer
                self.sovits=SoVITSPlayer(self.base,config['tts'],self)
                self.sovits.state_changed.connect(self.sovits_state)
                self.sovits.failed.connect(self.sovits_error)
                self.sovits.completed.connect(self.sovits_completed)
                self.sovits.segment_started.connect(self.audio_segment_started)
                self.sovits.mouth_changed.connect(self.set_mouth_open)
            else:
                from PySide6.QtTextToSpeech import QTextToSpeech
                from PySide6.QtCore import QLocale
                self.tts=QTextToSpeech(self)
                self.tts.setLocale(QLocale(tr('ja_JP','en_US')))
                self.tts.stateChanged.connect(self.tts_changed)
        except (ImportError,RuntimeError,AttributeError):pass

    def unbind_conversation(self,old):
        for signal,slot in ((old.answer,self.receive_answer),(old.failed,self.receive_error),(old.finished,self.turn_finished),(old.connected,self.on_connected),(old.partial,self.receive_partial)):
            try:signal.disconnect(slot)
            except RuntimeError:pass

    def reconnect_conversation(self):
        if self.busy or self.speaking:return
        old=self.conversation
        old.close()
        if old.thread.is_alive():
            self.chat_status.setText(tr('前の接続を終了しています。少し待ってから再試行してください。','Closing the previous connection. Try again shortly.')); return
        self.unbind_conversation(old)
        self.conversation=self.new_conversation(self.cfg['conversation']); self.bind_conversation()
        self.connection_error=None; self.busy=False; self.chat_status.setText(tr('再接続準備完了。もう一度送信してください。','Reconnected. Please send again.')); self.sync_composer(); self.open_chat()

    def apply_overlay(self):
        from settings_ui import overlay_style
        self.bubble.setStyleSheet(overlay_style(self.cfg.get('overlay',{})))

    def text_speed(self):
        return max(10,min(100,int(self.cfg.get('overlay',{}).get('type_interval_ms',25))))

    def voice_engine_label(self):
        if self.cfg.get('tts',{}).get('engine')=='kokoro':return 'Kokoro'
        if self.cfg.get('tts', {}).get('engine') == 'aquestalk':
            return 'AquesTalk'
        from local_tts import detect_engine
        try:return 'VOICEVOX' if detect_engine(self.cfg.get('tts',{}))=='voicevox' else tr('ローカルTTS','Local TTS')
        except ValueError:return tr('ローカルTTS','Local TTS')

    def switch_active_character(self,cfg,archive_previous=False):
        """Switch the idle mascot in place, preserving its on-screen feet anchor."""
        art=CharacterArt(self.base,cfg)
        self.set_grabbed(False)
        anchor=self.sprite.mapToGlobal(QPoint(self.sprite.width()//2,self.sprite.height()))
        original_position=self.pos()
        monitor=native_position.window_monitor(int(self.winId()))
        self.recovery_generation+=1
        self.stop_live()
        old=self.conversation
        self.unbind_conversation(old); old.close(archive=archive_previous)
        if old.thread.is_alive():
            self.restart_requested=True; self.restart_position=original_position
            QApplication.instance().quit(); return
        for player in (self.sovits,self.tts):
            if player:
                player.stop(); player.deleteLater()
        self.sovits=None; self.tts=None; self.tts_phase='ready'; self.tts_metrics=None
        self.type_timer.stop(); self.bubble_timeout.stop(); self.expression_timeout.stop()
        self.stream_active=False; self.stream_final=False; self.stream_audio=False
        self.type_display=''; self.type_target=''; self.bubble.clear(); self.caption.hide()
        self.last_input=''; self.entry.clear()
        self.cfg=cfg; self.art=art; self.frames=art.frames
        self.reply_pose_return = None
        self.reply_motion_seen = False
        self.mouth_open = self.eyes_closed = False
        self.blink_timer.stop()
        self.current='natural'; self.grabbed=False; self.unsetCursor(); self.idle_sleep=False
        self.last_activity=time.monotonic()
        self.conversation=self.new_conversation(cfg['conversation']); self.bind_conversation()
        conv=self.conversation.cfg
        self.character_name=read_config(path_from(self.base,conv.get('character','character.json'))).get('character_name','PuchiTomo')
        self.connection_label=tr('模擬モード','Test mode') if conv.get('mock',True) else tr(f"{conv.get('model','Codex')} / {conv.get('effort','low')} · 未接続",f"{conv.get('model', 'Codex')} / {conv.get('effort', 'low')} · Offline")
        self.connection_error=None; self.busy=False; self.speaking=False
        self.history.clear(); self.restore_chat(conv)
        from connections import autostart
        autostart(cfg)
        self.init_tts(cfg)
        self.apply_overlay(); self.resize_mascot(int(cfg.get('size',240))-self.size_px)
        self.setWindowIcon(QApplication.windowIcon()); self.tray.setIcon(self.windowIcon())
        self.refresh_tray_menu()
        self.layout().invalidate(); self.layout().activate()
        new_anchor=self.sprite.mapToGlobal(QPoint(self.sprite.width()//2,self.sprite.height()))
        self.move(self.pos()+anchor-new_anchor)
        if monitor:native_position.contain_window(int(self.winId()),monitor,self.native_padding())
        self.chat_status.setText(tr(f'{self.character_name}に切り替えました。',f'{self.character_name} is now active.'))
        self.sync_composer()

    def open_settings(self):
        self.note_activity()
        if self.busy or self.speaking:
            self.chat_status.setText(tr('返答・読み上げ終了後に設定を開いてください。','Open settings when the reply and speech finish.')); return
        if self.live:self.stop_live()
        from settings_ui import SettingsDialog
        dialog=SettingsDialog(self.config_path,read_config(self.config_path),self)
        accepted=dialog.exec()
        if dialog.action_requested and not accepted:
            action=dialog.action_requested
            if action.startswith('expression:'):
                emotion=action.split(':',1)[1]; self.react(emotion,EXAMPLES[EMOTIONS.index(emotion)])
            elif action=='mic_test':self.toggle_mic_test()
            elif action=='mic_reconnect':
                self.start_live(False)
            elif action=='reconnect':self.reconnect_conversation()
            elif action=='log':self.open_log()
            return
        if accepted and dialog.result_config:
            cfg=dialog.result_config
            self.cfg['shortcuts']=cfg.get('shortcuts',{})
            self.cfg['expression_levels']=cfg.get('expression_levels',{})
            if cfg.get('language',LANG)!=LANG:
                self.restart_requested=True
                self.restart_position=self.pos()
                QApplication.instance().quit()
                return
            if (cfg.get('active_character') or 'original')!=(self.cfg.get('active_character') or 'original'):
                self.switch_active_character(cfg); return
            self.cfg['overlay']=cfg['overlay']; self.apply_overlay(); self.position_caption()
            if any(cfg.get(k)!=self.cfg.get(k) for k in ('sprite','emotion_assets')):
                self.art=CharacterArt(self.base,cfg); self.frames=self.art.frames
                self.eyes_closed = False
                self.blink_timer.stop()
                self.cfg['sprite']=cfg.get('sprite',''); self.cfg['emotion_assets']=cfg.get('emotion_assets',{})
                self.refresh_sprite(); self.setWindowIcon(QApplication.windowIcon()); self.tray.setIcon(self.windowIcon())
                self.refresh_tray_menu()
            if cfg.get('stt_port')!=self.cfg.get('stt_port') and self.bridge:
                self.bridge.close()
                self.bridge=None
                self.mic_window_opened=False
            self.cfg['stt_port']=cfg['stt_port']
            self.cfg['mic_device']=cfg.get('mic_device','')
            new_tts=cfg['tts']
            if new_tts.get('engine')!=self.cfg.get('tts',{}).get('engine'):
                from connections import autostart
                autostart(cfg)
            if self.sovits and new_tts.get('engine') in ('local','voicevox','gpt_sovits','aquestalk','kokoro'):
                self.sovits.cfg=dict(new_tts)
                if self.sovits.cfg.get('reference_dir'):self.sovits.cfg['reference_dir']=str(path_from(self.base,self.sovits.cfg['reference_dir']).resolve())
                self.sovits.audio.setVolume(float(new_tts.get('volume',.8))); self.cfg['tts']=new_tts
            restart=any(cfg.get(k)!=self.cfg.get(k) for k in ('conversation','tts','sprite','emotion_assets','stt_port','open_chat_on_start'))
            # Keep later character switches and new chats from overwriting saved settings.
            for name in ('language','open_chat_on_start','conversation','tts','active_character'):
                if name in cfg:self.cfg[name]=cfg[name]
            self.cfg['screen_modes']=cfg.get('screen_modes',{})
            self.cfg['natural_only']=cfg.get('natural_only',False)
            if self.cfg['natural_only']:
                self.current='natural'
                self.idle_sleep=False
                self.refresh_sprite()
            self.cfg['reaction_seconds']=cfg['reaction_seconds']; self.cfg['idle_sleep_seconds']=cfg.get('idle_sleep_seconds',300); self.cfg['live_tts']=cfg['live_tts']; self.cfg['chat_tts']=cfg.get('chat_tts',True); self.cfg['size']=cfg['size']; self.resize_mascot(cfg['size']-self.size_px)
            if cfg['topmost']!=self.cfg.get('topmost',True):
                visible=self.isVisible(); self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,cfg['topmost']); self.cfg['topmost']=cfg['topmost']
                if visible:self.show()
            self.chat_status.setText(tr('設定を保存しました。一部の変更は再起動後に反映されます。','Settings saved. Some changes take effect after restarting.') if restart else tr('設定を保存しました。','Settings saved.'))

            if dialog.action_requested=='mic_test':self.toggle_mic_test()
            elif dialog.action_requested=='mic_reconnect':self.start_live(False)

    def sync_composer(self):
        blocked=self.busy or self.speaking or self.mic_test or self.conversation.closing
        self.send_btn.setEnabled(not blocked and bool(self.entry.text().strip()))
        self.entry.setPlaceholderText(tr('返答待ち… 次の文を入力できます','Waiting… Type your next message') if self.busy or self.speaking else tr(self.character_name+'に話しかける…','Talk to '+self.character_name+'…'))
        self.composer.setToolTip(self.connection_error or self.chat_status.text())

    def append_chat(self, who, text):
        self.history.appendPlainText(f'{who}: {text}\n')

    def restore_chat(self,cfg):
        if not cfg.get('directory'):return
        root=path_from(self.base,cfg['directory'])
        try: session=read_config(root/'session.json')
        except (OSError,ValueError):return
        if session.get('mock')!=cfg.get('mock',True) or cfg.get('model') not in ('auto',session.get('model')):return
        roots=[root]; inherited=session.get('history_from')
        while inherited and len(roots)<5:
            parent=path_from(self.base,inherited).resolve()
            if not parent.is_relative_to((self.base/'runs').resolve()) or parent in roots:break
            try:previous=read_config(parent/'session.json')
            except (OSError,ValueError):break
            roots.insert(0,parent); inherited=previous.get('history_from')
        for file in [f for directory in roots for f in sorted((directory/'journal').glob('*.json'))][-400:]:
            try: item=read_config(file)
            except (OSError,ValueError):continue
            if item.get('event')!='turn':continue
            if isinstance(item.get('input'),str):self.append_chat(tr('あなた','You'),item['input'])
            response=item.get('response')
            if isinstance(response,dict) and isinstance(response.get('text'),str):self.append_chat(self.character_name,response['text'])

    def on_connected(self,info):
        self.connection_label=tr('模擬モード','Test mode') if info.get('mock') else f"{info.get('model')} / {info.get('effort')} · {info.get('account_plan') or tr('プラン不明','Unknown plan')}"
        self.chat_status.setText(self.connection_label+tr(' · 返答待ち…',' · Waiting…'))

    def submit_chat(self):
        text=self.entry.text().strip()
        if self.submit(text):
            self.entry.clear()
            self.entry.setFocus(Qt.FocusReason.OtherFocusReason)

    def show_transcript(self,text,prefix):
        sample=' '.join(text.split())
        self.transcript.setText(prefix+sample[:68]+('…' if len(sample)>68 else ''))
        self.transcript.setToolTip(text)
        self.transcript.show()
        self.transcript_timeout.start(12000)

    def preview_voice(self,text,test_mode):
        if not self.live or self.mic_muted or test_mode!=self.mic_test:return
        self.show_transcript(text,tr('認識中：','Listening · '))
        if self.mic_test:self.test_preview.setText(tr('認識中：','Listening · ')+text)

    def submit_voice(self,text,test_mode=False):
        if not self.live or self.mic_muted or test_mode!=self.mic_test:return
        if test_mode:
            self.show_transcript(text,tr('確定：','Final · ')); self.test_preview.setText(tr('確定：','Final · ')+text); self.test_history.appendPlainText(text); return
        if self.submit(text,source='live'): self.show_transcript(text,tr('あなた：','You · '))

    def hide_transcript(self):
        self.transcript.hide()

    def prepare_chat(self,source='chat'):
        if self.mic_test or self.conversation.closing or self.busy or self.speaking:return
        self.conversation.preconnect()
        if self.sovits and self.cfg.get('live_tts' if source=='live' else 'chat_tts',True):
            self.sovits.prepare_voice()

    def submit(self,text,source='chat'):
        if self.mic_test or not text or self.busy or self.speaking or self.conversation.closing:
            return False
        try:
            folder=chat_path(self.base,self.cfg['conversation']['directory'])
            if not (folder/'chat-entry.json').is_file():remember_chat(self.base,self.cfg,self.character_name)
        except (OSError,ValueError,KeyError):pass
        self.note_activity(); self.busy=True; self.begin_reply(source); self.sync_composer()
        self.last_input=text
        self.connection_error=None; self.chat_status.setText(self.connection_label+tr(' · 返答待ち…',' · Waiting…')); self.append_chat(tr('あなた','You'),text)
        available = self.art.motion.available() if self.art.motion else (0,)
        self.update_bridge()
        self.conversation.send(text, poses=tuple(POSES[i] for i in available),
                               levels=self.cfg.get('expression_levels'))
        return True

    def begin_reply(self,source='chat'):
        # A new turn dismisses the old caption and its reaction together.
        self.reset()
        self.reply_motion_seen = False
        self.stream_active=True; self.stream_final=False
        self.stream_item=None; self.stream_full=''; self.stream_queued=0; self.stream_started=False; self.stream_emotion='natural'
        self.reply_tts=bool(not self.mic_test and self.cfg.get('live_tts' if source=='live' else 'chat_tts',True))
        self.stream_start_time=time.perf_counter(); self.stream_audio=bool(self.reply_tts and self.sovits)
        if self.stream_audio:self.sovits.prepare_voice()
        self.type_target=''; self.type_display=''; self.type_interval=self.text_speed()

    def receive_partial(self,item,part):
        if not self.stream_active or self.stream_final:return
        text=part.get('text'); emotion=part.get('emotion')
        if not isinstance(text,str) or not text or emotion not in EMOTIONS:return
        if self.stream_item is None:self.stream_item=item
        if self.stream_item!=item or not text.startswith(self.stream_full):return
        self.apply_reply_pose(part.get('motion'))
        self.stream_full=text; self.stream_emotion=emotion
        self.update_stream(False)

    def update_stream(self,final):
        self.current=self.display_emotion(self.stream_emotion); self.refresh_sprite()
        if self.stream_audio:
            chunks,_=split_ready(self.stream_full[self.stream_queued:],final)
            for chunk in chunks:
                self.stream_queued+=len(chunk)
                if not self.stream_started:
                    self.sovits.begin_stream(self.stream_start_time); self.stream_started=True
                self.sovits.enqueue(chunk,self.stream_emotion if self.stream_emotion in EMOTIONS else 'natural')
            if final and self.stream_started:self.sovits.finish_stream()
        else:self.set_type_target(self.stream_full,self.text_speed())

    def set_type_target(self,text,interval=25):
        self.type_target=text; self.type_interval=interval
        if not text.startswith(self.type_display):self.type_display=''
        if not text:return
        self.position_caption()
        if self.type_timer.interval()!=interval:self.type_timer.setInterval(interval)
        if not self.type_timer.isActive():self.type_timer.start()

    def type_next(self):
        if len(self.type_display)<len(self.type_target):
            self.type_display=self.type_target[:len(self.type_display)+1]; self.bubble.setText(self.type_display); self.position_caption()
            self.bubble.update()
        if len(self.type_display)>=len(self.type_target):
            self.type_timer.stop()
            if self.stream_final and (not self.stream_audio or not self.speaking):
                self.show_complete_text()

    def show_complete_text(self):
        """Once the reply is complete, publish the full text even if an animation stalled."""
        self.type_timer.stop()
        self.type_target=self.stream_full
        self.type_display=self.stream_full
        self.bubble.setText(self.stream_full)
        self.position_caption()
        self.bubble.repaint(); self.repaint()
        self.schedule_reaction_end()

    def audio_segment_started(self,text,metrics):
        if not self.stream_active or not self.stream_audio:return
        # The preceding audio is finished; reveal any characters still pending before the next segment.
        self.type_display=self.type_target; self.bubble.setText(self.type_display)
        duration=metrics.get('duration_seconds',0); interval=max(12,min(120,round(duration*1000/max(1,len(text)))))
        self.set_type_target(self.type_target+text,interval)

    def receive_answer(self, payload):
        self.apply_reply_pose(payload.get('motion'))
        text=payload.get('text',''); self.append_chat(self.character_name,text)
        if self.stream_active:
            if not text.startswith(self.stream_full[:self.stream_queued]):
                if self.stream_audio and self.stream_started:self.sovits.stop()
                self.stream_audio=False
            self.stream_full=text; self.stream_emotion=payload.get('emotion','natural'); self.stream_final=True; self.update_stream(True)
        else:self.react(payload.get('emotion'),text)
        if self.stream_active and self.stream_audio:
            pass
        elif self.reply_tts and self.sovits and text and not self.stream_active:
            self.sovits.say(text,payload.get('emotion','natural'))
        elif self.reply_tts and self.tts:
            from PySide6.QtTextToSpeech import QTextToSpeech
            if self.tts.state() != QTextToSpeech.State.Error and text:
                self.speaking=True; self.update_bridge(); self.tts.say(text)
            else: self.chat_status.setText(tr('読み上げエンジン未使用','Speech off'))
        elif self.reply_tts and not self.sovits and not self.tts:
            self.append_chat(tr('システム','System'),tr('Windowsの読み上げエンジンを利用できません。','Windows speech is unavailable.'))

    def sovits_state(self,phase):
        self.tts_phase=phase; self.speaking=phase!='ready'
        if phase=='ready':
            if self.stream_active and self.stream_audio and self.stream_final:
                self.show_complete_text()
            self.mic_hold_until=time.monotonic()+0.5
            self.chat_status.setText(self.connection_label+tr(' · 準備完了',' · Ready'))
            QTimer.singleShot(550,self.update_bridge)
        else:
            self.chat_status.setText(self.voice_engine_label()+(tr(' 音声生成中…',' · Generating speech…') if phase=='generating' else tr(' 読み上げ中…',' · Speaking…')))
        self.sync_composer()
        self.update_bridge()

    def sovits_error(self,message):
        self.append_chat('TTS',message); self.chat_status.setText(message)
        if self.stream_active and self.stream_audio:
            self.stream_audio=False; self.set_type_target(self.stream_full,self.text_speed())

    def sovits_completed(self,metrics):
        self.tts_metrics=metrics
        self.chat_status.setText(tr(f"音声生成 {metrics['synthesis_seconds']:.2f}秒 · 音声 {metrics['duration_seconds']:.2f}秒",f"Synthesis {metrics['synthesis_seconds']:.2f} s · Audio {metrics['duration_seconds']:.2f} s"))

    def test_voice(self,emotion,text):
        if self.busy or self.speaking or self.mic_test:return
        self.react(emotion,text)
        if self.sovits:self.sovits.say(text,emotion)
        elif self.tts:self.tts.say(text)
        else:self.sovits_error(tr('TTSエンジンを利用できません','Speech engine unavailable'))

    def receive_error(self, message):
        if EN:
            for term,detail in [('利用枠','Check your usage limits and reconnect.'),('新しいチャット','Please start a new chat.'),('ログイン','Sign in through Connection setup.'),('起動中','This chat is already open.')]:
                if term in message:
                    message=detail
                    break
        self.connection_error=message
        self.append_chat(tr('システム','System'),message); self.chat_status.setText(message)
        self.sync_composer()
        if self.stream_active and not self.stream_final:
            self.stream_active=False; self.type_timer.stop()
            if self.stream_audio and self.sovits:self.sovits.stop()
        if '以前の会話を別のCodex接続が使用中' in message:
            if not self.entry.text():self.entry.setText(self.last_input)
            self.react('confused',tr('前の会話接続が使用中です。設定のシステムから再接続してね。','Chat in use. Reconnect from System settings.'))
        else:self.react('confused',tr('会話を開始できません。右クリックの「接続ガイド」で確認してね。','Right-click and open Connection setup to check your account.'))
        if self.conversation.closing: self.stop_live()

    def turn_finished(self):
        self.busy=False
        self.last_activity=time.monotonic()
        if self.conversation.closing:
            self.stop_live(); self.sync_composer()
            return
        self.chat_status.setText(self.connection_error or (self.connection_label+' · '+(tr('音声生成中…','Generating speech…') if self.tts_phase=='generating' else tr('読み上げ中…','Speaking…') if self.speaking else tr('準備完了','Ready'))))
        self.sync_composer()
        self.update_bridge()

    def tts_changed(self,state):
        from PySide6.QtTextToSpeech import QTextToSpeech
        if state in (QTextToSpeech.State.Ready,QTextToSpeech.State.Error):
            self.speaking=False
            self.mic_hold_until=time.monotonic()+0.4
            if not self.busy and not self.conversation.closing:
                self.chat_status.setText(self.connection_error or self.connection_label+tr(' · 準備完了',' · Ready'))
            self.sync_composer()
            QTimer.singleShot(400,self.update_bridge)
        elif state == QTextToSpeech.State.Speaking:
            self.speaking=True; self.sync_composer(); self.update_bridge()

    def update_bridge(self):
        if self.bridge:
            self.bridge.set_state(self.live,not self.busy and not self.speaking and time.monotonic()>=self.mic_hold_until and (self.mic_test or not self.conversation.closing),self.mic_test,muted=self.mic_muted)
        self.refresh_live_status()

    def refresh_live_status(self):
        if not hasattr(self,'live_btn'): return
        if hasattr(self,'live_action'):
            self.live_action.setText(self.live_label())
            self.mute_action.setText(self.mute_label())
            self.mute_action.setEnabled(self.live and not self.mic_test)
        if not self.live: label,color,detail=tr('停止中','Stopped'),'#6d6672',tr('Liveを押すとマイクを有効にします。','Press Live to enable the mic.')
        elif self.mic_muted:label,color,detail=tr('マイクをミュート中','Mic muted'),'#b8782e',tr('右クリックから解除できます。','Right-click to unmute.')
        elif self.busy: label,color,detail=tr('返答待ち','Waiting'),'#b8782e',tr('会話を処理しています。','Processing your message.')
        elif self.speaking or time.monotonic()<self.mic_hold_until: label,color,detail=(tr('音声生成中','Generating speech') if self.tts_phase=='generating' else tr('読み上げ中','Speaking')),'#7d55a5',tr('マイクは一時停止しています。','Microphone paused.')
        else:
            state,detail=self.bridge.mic_snapshot() if self.bridge else ('disconnected','')
            label,color={'listening':(tr('マイク認識中','Listening'),'#168451'),'starting':(tr('マイク起動中','Starting mic'),'#b8782e'),'waiting':(tr('マイク開始待ち','Waiting for microphone'),'#b8782e'),'stopped':(tr('マイク停止中','Stopped'),'#b8782e'),'paused':(tr('マイク待機中','Waiting'),'#b8782e'),'error':(tr('マイクエラー','Mic error'),'#be3e49'),'disconnected':(tr('Chrome接続待ち','Waiting for Chrome'),'#b8782e')}.get(state,(tr('確認中','Checking'),'#b8782e'))
        self.live_btn.setToolTip(label+'：'+detail)
        if self.mic_test:
            self.test_status.setText(label+'：'+detail)
        self.live_btn.setStyleSheet('QPushButton {background:'+('#936322' if self.mic_muted else '#168451' if self.live else '#663344')+';color:white;border:1px solid #b47990;border-radius:8px;padding:5px 8px;font-size:12px;}')
        self.tray.setToolTip('PuchiTomo · '+label) if hasattr(self,'tray') else None

    def live_label(self):
        if self.mic_test:return tr('マイクテストを停止','Stop microphone test')
        return tr('Liveを停止','Stop Live') if self.live else tr('Liveを開始','Start Live')

    def mute_label(self):
        if self.mic_muted:return tr('マイクのミュートを解除','Unmute microphone')
        return tr('マイクをミュート','Mute microphone')

    def toggle_mute(self):
        if not self.live or self.mic_test:return
        self.mic_muted=not self.mic_muted
        if self.mic_muted:
            self.transcript_timeout.stop()
            self.hide_transcript()
        self.update_bridge()
        self.live_btn.setText(tr('■ ミュート中','■ Muted') if self.mic_muted else tr('■ Live停止','■ Stop Live'))
        if not self.controls_visible:
            self.tray.showMessage('PuchiTomo',tr('マイクをミュートしました','Microphone muted') if self.mic_muted else tr('ミュートを解除しました','Microphone unmuted'),QSystemTrayIcon.MessageIcon.Information,1200)

    def toggle_live(self):
        self.note_activity()
        if self.live: self.stop_live(); return
        if self.conversation.closing:
            self.open_log(); return
        self.start_live(False)

    def toggle_mic_test(self):
        if self.mic_test:
            self.mic_panel.show(); self.mic_panel.raise_(); return
        if self.live:self.stop_live()
        self.start_live(True)

    def start_live(self,test_mode):
        if self.bridge is None:
            try: self.bridge=SpeechBridge(self.speech_received.emit,int(self.cfg.get('stt_port',8767)),self.speech_preview.emit)
            except OSError as exc:
                self.chat_status.setText(tr(f'マイク接続を開始できません: {exc}',f'Cannot connect microphone · {exc}')); self.open_log(); return
        self.bridge.set_microphone(self.cfg.get('mic_device',''))
        self.live=True; self.mic_test=test_mode; self.live_btn.setText(tr('■ テスト停止','■ Stop test') if test_mode else tr('■ Live停止','■ Stop Live'))
        if not test_mode:self.prepare_chat('live')
        self.update_bridge()
        if not self.mic_window_opened or self.bridge.mic_snapshot()[0]=='disconnected':self.open_mic_window()
        if test_mode:
            self.sync_composer()
            self.test_history.clear(); self.test_preview.setText(tr('話した内容がここに表示されます。','Your transcript will appear here.')); self.mic_panel.show(); self.mic_panel.raise_()
        self.chat_status.setText(tr('Live：Chromeでマイクを開始してください','Live · Start the mic in Chrome'))

    def open_mic_window(self):
        if not self.bridge: return
        status,_=self.bridge.mic_snapshot()
        if status!='disconnected':
            self.chat_status.setText(tr('マイク画面は接続済みです。既存のChrome画面を使ってください。','Use the existing Chrome microphone tab.')); return
        candidates=[shutil.which('chrome')]
        for key in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
            if os.environ.get(key): candidates.append(str(Path(os.environ[key])/'Google'/'Chrome'/'Application'/'chrome.exe'))
        executable=next((p for p in candidates if p and Path(p).is_file()),None)
        try:
            if executable: subprocess.Popen([executable,'--new-tab',self.bridge.url])
            elif not QDesktopServices.openUrl(QUrl(self.bridge.url)): raise RuntimeError(tr('ブラウザを開けません','Cannot open browser'))
            self.mic_window_opened=True
        except (OSError,RuntimeError) as exc:
            self.chat_status.setText(str(exc)); self.open_log()

    def stop_live(self):
        self.live=False; self.mic_test=False; self.mic_muted=False; self.live_btn.setText('● Live'); self.update_bridge()
        self.mic_panel.hide()
        self.sync_composer()
        self.transcript_timeout.stop(); self.hide_transcript()
        if self.tts: self.tts.stop()
        if self.sovits: self.sovits.stop()
        self.reply_tts=False
        if self.stream_active and self.stream_audio:
            self.stream_audio=False; self.set_type_target(self.stream_full,self.text_speed())

    def closeEvent(self,event):
        # A taskbar close should not leave an invisible second process.
        super().closeEvent(event)
        if event.isAccepted():QApplication.instance().quit()

    def shutdown(self):
        self.keys.close()
        self.caption.hide()
        stop_movie(self.sprite)
        self.stop_live(); self.conversation.close()
        self.chat.hide()
        if self.bridge: self.bridge.close()

    def set_mouth_open(self, opened):
        self.mouth_open = opened
        if self.current in self.art.parts_keys or 'mouth' in self.art.face_overlays:
            self.refresh_sprite()

    def advance_blink(self):
        self.eyes_closed = not self.eyes_closed
        self.refresh_sprite()

    def update_facing(self, cursor=None):
        parts = self.art.parts
        slot='grabbed' if self.grabbed else self.current
        if not parts or slot in self.art.movies:
            self.sprite.set_mirrored(False)
            return
        pid=self.cfg.get('active_character') or 'original'
        modes=self.cfg.get('screen_modes',{})
        side=screen_mode(parts,modes,pid,grabbed=self.grabbed)
        facing={'right':'left','left':'right'}.get(side,'front')
        # A dragged collar may be off centre. Use the pointer before moving
        # the window so a flip cannot keep changing its own reference point.
        if cursor is None:
            if self.grabbed and self.drag_offset is not None:
                return
            cursor = self.sprite.mapToGlobal(QPoint(self.size_px // 2, self.size_px // 2))
        screen = QApplication.screenAt(cursor) or self.screen()
        if screen:
            # At the exact screen centre retain the last viewing direction,
            # even if the two source poses face opposite ways.
            previous=self.sprite.mirrored
            source=getattr(self,'last_facing',None)
            if source in ('left','right') and facing in ('left','right') and source!=facing:
                previous=not previous
            self.last_facing=facing
            self.sprite.set_mirrored(inward_mirror(facing, cursor.x(), screen.geometry(),
                                                   previous))

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, 'sprite'):
            self.update_facing()
            self.position_caption()

    def hideEvent(self, event):
        if self.grabbed:
            self.drag_offset=None
            self.grab_candidate=False
            self.set_grabbed(False)
        self.caption.hide()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.position_caption()

    def refresh_sprite(self):
        if self.sprite.minimumWidth()!=self.size_px or self.sprite.minimumHeight()!=self.size_px:
            self.sprite.setFixedSize(self.size_px, self.size_px)
        expression = 'grabbed' if self.grabbed else self.current
        can_blink = expression in self.art.parts_keys or (expression == 'natural' and 'eyes' in self.art.face_overlays)
        if not can_blink:
            self.blink_timer.stop()
            self.eyes_closed = False
        elif not self.blink_timer.isActive():
            self.blink_timer.start(115 if self.eyes_closed else random.randint(2500, 5700))
        self.art.show(self.sprite, expression, self.size_px,
                      mouth_open=self.mouth_open, eyes_closed=self.eyes_closed)
        self.sprite.set_motion_region(self.art.idle_region if expression == 'natural' else None)
        self.update_facing()

    def note_activity(self,*args):
        self.last_activity=time.monotonic()
        if self.idle_sleep:
            self.idle_sleep=False; self.current='natural'; self.refresh_sprite()

    def refresh_edited_character(self):
        if self.grabbed or not self.art.artwork_changed():
            return
        try:
            art = CharacterArt(self.base, self.cfg)
            if art.motion and self.art.pose in art.motion.available():
                art.set_pose(self.art.pose)
        except (OSError, ValueError, KeyError):
            return
        self.art = art
        self.frames = art.frames
        self.refresh_sprite()
        self.refresh_tray_menu()
        self.position_caption()

    def check_idle(self):
        self.refresh_edited_character()
        if self.cfg.get('natural_only'): return
        if self.busy or self.speaking or self.grabbed or self.bubble.isVisible() or self.mic_test:
            self.last_activity=time.monotonic(); return
        if not self.idle_sleep and time.monotonic()-self.last_activity>=max(10,int(self.cfg.get('idle_sleep_seconds',300))):
            self.idle_sleep=True; self.current='sleepy'; self.refresh_sprite()

    def fit_character_window(self):
        # A 30° swing can move the farthest pixel by half a tile. Keep this
        # transparent gutter for the lifetime of the current size. Resizing
        # a layered HWND during pickup can stretch the previous desktop frame.
        self.swing_padding = (self.size_px+1)//2 + 2
        margin = self.swing_padding + 3
        layout = self.layout()
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.invalidate()
        self.setFixedSize(self.size_px + 2*margin, layout.sizeHint().height())
        layout.activate()

    def native_padding(self):
        return round(self.swing_padding * self.devicePixelRatioF())

    def move_to_screen_corner(self, screen):
        pad = self.swing_padding
        position = recovery_position(screen.availableGeometry(), self.width()-2*pad, self.height()-2*pad)
        self.move(position - QPoint(pad, pad))

    def position_caption(self):
        bubble = self.bubble
        if not self.isVisible() or self.isMinimized() or not bubble.text():
            self.caption.hide()
            return
        avatar = QRect(self.sprite.mapToGlobal(QPoint()), self.sprite.size())
        screen = QApplication.screenAt(avatar.center()) or self.screen()
        if not screen:
            return
        area = screen.availableGeometry().adjusted(4, 4, -4, -4)
        bubble.ensurePolished()
        width = min(area.width(), max(180, avatar.width()))
        height = max(1, bubble.heightForWidth(width))
        above = avatar.top() - area.top() - 6
        # At the top of a monitor the caption can move to the side.
        if height <= above:
            x, y = avatar.center().x() - width // 2, avatar.top() - height - 6
        else:
            left = avatar.left() - area.left() - 6
            right = area.right() - avatar.right() - 6
            space = max(left, right)
            if space >= 160:
                width = min(space, max(width, 300))
                height = min(area.height(), max(1, bubble.heightForWidth(width)))
                x = avatar.left() - width - 6 if left >= right else avatar.right() + 7
                y = avatar.top()
            else:
                width = min(area.width(), max(width, 360))
                height = min(area.height(), max(1, bubble.heightForWidth(width)))
                x = avatar.center().x() - width // 2
                y = self.frameGeometry().bottom() - self.swing_padding + 7 if above < height else avatar.top() - height - 6
        x = max(area.left(), min(x, area.right() + 1 - width))
        y = max(area.top(), min(y, area.bottom() + 1 - height))
        bubble.setGeometry(0, 0, width, height)
        self.caption.setGeometry(x, y, width, height)
        if not self.caption.isVisible():
            self.caption.show()

    def display_emotion(self, emotion):
        # Preserve the conversation JSON and voice style even with expressions disabled.
        if self.cfg.get('natural_only') or not isinstance(emotion,str) or emotion not in EMOTIONS:
            return 'natural'
        return emotion

    def react(self, emotion, text):
        self.note_activity(); self.type_timer.stop(); self.stream_active=False
        self.current = self.display_emotion(emotion)
        self.refresh_sprite()
        self.bubble.setText(text[:300] if isinstance(text, str) else '')
        self.position_caption()
        self.schedule_reaction_end()

    def schedule_reaction_end(self):
        # One timeout clears the caption, emotion and temporary pose together.
        self.expression_timeout.stop()
        self.bubble_timeout.start(max(1000, int(self.cfg.get('reaction_seconds', 50)*1000)))
        if not self.bubble.text():
            self.schedule_expression_reset()

    def reset(self):
        self.restore_reply_pose()
        self.type_timer.stop(); self.stream_active=False
        self.bubble_timeout.stop()
        self.expression_timeout.stop()
        self.last_activity=time.monotonic(); self.idle_sleep=False
        self.current = 'natural'
        self.bubble.clear()
        self.refresh_sprite()
        self.position_caption()

    def poll(self):
        if not self.watch_dir or not self.watch_dir.is_dir():
            return
        try:
            files = [(p.stat().st_mtime_ns, p) for p in self.watch_dir.glob('*.json') if p.is_file()]
        except OSError:
            return
        if not files:
            return
        stamp, newest = max(files, key=lambda item: (item[0], item[1].name))
        if self.last_files.get(newest) == stamp:
            return
        try:
            data = json.loads(newest.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return  # Retry next poll in case a writer has not finished yet.
        self.last_files[newest] = stamp
        if isinstance(data, dict):
            self.restore_reply_pose()
            self.reply_motion_seen = False
            self.apply_reply_pose(data.get('motion'))
            self.react(data.get('emotion'), data.get('text'))
        else:
            self.reset()

    def resize_mascot(self, amount):
        if self.grabbed: return
        old_padding = self.swing_padding
        self.size_px = max(96, min(640, self.size_px+amount))
        self.refresh_sprite()
        self.fit_character_window()
        delta = old_padding - self.swing_padding
        if delta:
            self.move(self.pos()+QPoint(delta, delta))
        self.position_caption()

    def check_screen_visibility(self):
        # An intentional hide/minimize is not an off-screen accident.
        if not self.isVisible() or self.isMinimized():
            self.offscreen_since=None; return
        screens=QApplication.screens()
        # Check the character itself rather than an optionally visible bubble or controls.
        self.update_facing()
        bounds=self.art.display_bounds('grabbed' if self.grabbed else self.current,self.size_px)
        if self.sprite.mirrored:
            bounds.moveLeft(self.size_px - bounds.x() - bounds.width())
        rect=bounds.translated(self.sprite.mapToGlobal(QPoint()))
        native_rect=native_position.window_rect(int(self.winId())) if native_position.AVAILABLE else None
        native_visible=None
        if native_rect and self.width()>0 and self.height()>0:
            x,y,right,bottom=native_rect
            sx=(right-x)/self.width(); sy=(bottom-y)/self.height()
            bounds.translate(self.sprite.pos())
            native_visible=native_position.intersects_monitor((x+round(bounds.left()*sx),y+round(bounds.top()*sy),x+round((bounds.right()+1)*sx),y+round((bounds.bottom()+1)*sy)))
            # A drag stranded on another monitor can still technically be on-screen.
            if self.drag_offset is not None:
                cursor_monitor=native_position.cursor_monitor()
                window_monitor=native_position.window_monitor(int(self.winId()))
                if cursor_monitor and cursor_monitor!=window_monitor:native_visible=False
        if (native_visible if native_visible is not None else visible_on_screen(rect,screens)):
            self.offscreen_since=None
            if visible_on_screen(rect,screens):
                visible=max(screens,key=lambda s:rect.intersected(s.geometry()).width()*rect.intersected(s.geometry()).height())
                self.last_visible_screen=visible.name()
            return
        now=time.monotonic()
        if self.offscreen_since is None:self.offscreen_since=now; return
        # Allow transient monitor/DPI transitions to settle before cancelling a drag.
        if now-self.offscreen_since>=1.0:self.restore_to_screen()

    def restore_to_screen(self,primary=False):
        screens=QApplication.screens()
        target=QApplication.primaryScreen() if primary else QApplication.screenAt(QCursor.pos())
        if target is None:target=next((s for s in screens if s.name()==self.last_visible_screen),None)
        if target is None:target=QApplication.primaryScreen()
        if target is None:return
        self.drag_offset=None; self.grab_candidate=False
        self.native_drag_offset=None; self.drag_monitor=None
        self.drag_moved=False; self.drag_crossed=False
        if QWidget.mouseGrabber() is self:self.releaseMouse()
        self.set_grabbed(False)
        self.offscreen_since=None; self.last_visible_screen=target.name()
        self.recovery_generation+=1; generation=self.recovery_generation
        # Destroy and recreate the native layered HWND; hide/show alone can retain its backing surface.
        self.hide()
        platform=QApplication.platformName().casefold()
        if native_position.AVAILABLE and platform=='windows':
            old_handle=int(self.winId())
            self.destroy(True,True)
            self.create()
            print(f'PuchiTomo 表示再構築: HWND {old_handle} -> {int(self.winId())}',flush=True)
        stop_movie(self.sprite); self.refresh_sprite(); self.showNormal()
        self.layout().invalidate(); self.layout().activate()
        monitor=native_position.cursor_monitor(primary) if native_position.AVAILABLE else None
        hwnd=int(self.winId())
        if monitor and native_position.move_to_corner(hwnd,monitor,self.native_padding()):
            print(f'PuchiTomo 復帰: Windows work area={native_position.work_area(monitor)} window={native_position.window_rect(hwnd)}',flush=True)
            # DPI changes may resize the HWND after its first move.
            def settle():
                if self.isVisible() and generation==self.recovery_generation and self.drag_offset is None:
                    native_position.move_to_corner(int(self.winId()),monitor,self.native_padding()); self.update()
            QTimer.singleShot(200,settle)
        else:
            self.move_to_screen_corner(target)
            print(f'PuchiTomo 復帰: {target.name()} {self.frameGeometry().getRect()}',flush=True)
        self.raise_()
        self.sprite.update(); self.update(); self.repaint()

    def tray_activated(self,reason):
        if reason==QSystemTrayIcon.ActivationReason.DoubleClick:self.restore_to_screen()

    def preview_expression(self, emotion):
        self.note_activity()
        self.current = self.display_emotion(emotion)
        self.refresh_sprite()
        self.schedule_expression_reset()

    def schedule_expression_reset(self):
        if self.bubble.text():
            self.expression_timeout.stop()
        elif self.reply_pose_return is not None or (self.current != 'natural' and self.current in self.art.parts_keys):
            self.expression_timeout.start(EXPRESSION_HOLD_MS)
        else:
            self.expression_timeout.stop()

    def restore_natural_expression(self):
        if self.bubble.text():
            return
        if self.grabbed or self.speaking or self.busy:
            self.schedule_expression_reset()
            return
        changed = self.restore_reply_pose()
        if self.current in self.art.parts_keys and not self.idle_sleep:
            self.current = 'natural'
            self.last_activity = time.monotonic()
            changed = True
        if changed:
            self.refresh_sprite()

    def refresh_tray_menu(self):
        previous = self.tray.contextMenu()
        self.tray.setContextMenu(self.menu(tray=True))
        if previous is not None:
            previous.deleteLater()

    def apply_reply_pose(self, key):
        # The same motion arrives with each streamed text fragment and again at completion.
        if self.reply_motion_seen or not self.art.motion or key not in POSES:
            return
        index = POSES.index(key)
        if index not in self.art.motion.available():
            return
        self.reply_motion_seen = True
        if index and self.art.pose != index:
            self.reply_pose_return = self.art.pose
        self.art.set_pose(index)

    def restore_reply_pose(self):
        index, self.reply_pose_return = self.reply_pose_return, None
        if index is None or not self.art.motion:
            return False
        self.art.set_pose(index if index in self.art.motion.available() else 0)
        return True

    def select_pose(self, index):
        self.reply_motion_seen = True
        self.reply_pose_return = None
        self.art.set_pose(index)
        self.refresh_sprite()
        self.position_caption()

    def menu(self,tray=False):
        menu = QMenu(self)
        if self.art.parts and not self.cfg.get('natural_only'):
            expressions = menu.addMenu(tr('表情','Expressions'))
            for emotion, title in zip(self.art.parts.emotions, (tr('通常','Neutral'),tr('喜','Joy'),tr('怒','Anger'),tr('哀','Sad'),tr('驚','Surprise'),tr('眠','Sleepy'))):
                expressions.addAction(title, lambda checked=False, key=emotion: self.preview_expression(key))
        if self.art.motion and len(self.art.motion.available()) > 1:
            from SheetLab.motion import TITLES
            poses = menu.addMenu(tr('ポーズ', 'Pose'))
            for i in self.art.motion.available():
                action = poses.addAction(TITLES[i])
                action.setCheckable(True)
                action.setChecked(i == self.art.pose)
                action.triggered.connect(lambda checked=False, index=i: self.select_pose(index))
            def sync_poses():
                for index, item in zip(self.art.motion.available(), poses.actions()):
                    item.setChecked(index == self.art.pose)
            poses.aboutToShow.connect(sync_poses)
        bar=menu.addAction(self.controls_label(),self.toggle_controls)
        if tray:self.controls_action=bar
        menu.addAction(tr('チャット','Chat'),self.open_chat)
        live=menu.addAction(self.live_label(),self.toggle_live)
        mute=menu.addAction(self.mute_label(),self.toggle_mute)
        mute.setEnabled(self.live and not self.mic_test)
        if tray:self.live_action,self.mute_action=live,mute
        chats=menu.addMenu(tr('チャット管理','Manage chats'))
        chats.addAction(tr('チャット履歴','Chat history'),self.open_log)
        chats.addAction(tr('新しいチャット','New chat'),self.start_new_chat)
        menu.addSeparator()
        menu.addAction(tr('設定','Settings'),self.open_settings)
        menu.addAction(tr('接続ガイド','Connection setup'),self.connection_guide)
        from onboarding import launch_sheetlab
        menu.addAction(tr('キャラクター作成','Create character'),launch_sheetlab)
        menu.addAction(tr('表示／非表示','Show / hide'),self.toggle_visible)
        if tray:
            menu.addAction(tr('画面右下へ復帰','Return to bottom right'),self.restore_to_screen)
            menu.addAction(tr('メイン画面の右下へ復帰','Return to main display'),lambda:self.restore_to_screen(True))
        menu.addAction(tr('終了','Quit'), QApplication.instance().quit)
        return menu

    def paintEvent(self,event):
        with QPainter(self) as painter:
            # Erase the previous pose, including any part outside the label.
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
            if self.sprite.drawn_by_parent:
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                self.swing.paint(painter, self.sprite.pixmap(), self.sprite.pos()+self.collar_offset(),
                                 self.art.grab_offset(self.size_px), self.size_px, self.sprite.mirrored)

    def collar_offset(self):
        anchor = self.art.grab_offset(self.size_px)
        if self.sprite.mirrored:
            anchor.setX(self.size_px - anchor.x())
        return anchor

    def set_grabbed(self, active, cursor=None):
        if self.grabbed==active: return
        self.grabbed=active
        if active: self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else: self.unsetCursor()
        self.swing.reset()
        self.sprite.drawn_by_parent = active and 'grabbed' in self.frames and 'grabbed' not in self.art.movies
        self.refresh_sprite()
        if active and cursor is not None:
            self.update_facing(cursor)
            self.drag_offset = self.sprite.pos() + self.collar_offset()
            self.move_drag(cursor, replace_frame=True)
        elif self.isVisible():
            self.repaint()

    def move_drag(self, cursor, *, replace_frame=False):
        if QApplication.platformName() == 'windows':
            hwnd = int(self.winId())
            point = native_position.cursor_position()
            rect = native_position.window_rect(hwnd)
            offset = self.native_drag_offset
            if self.grabbed and rect:
                offset = (round(self.drag_offset.x()*(rect[2]-rect[0])/self.width()),
                          round(self.drag_offset.y()*(rect[3]-rect[1])/self.height()))
            if point and offset:
                x, y = point[0]-offset[0], point[1]-offset[1]
                if replace_frame:
                    # Render our widget tree offscreen, including the chat controls.
                    # A plain move followed by a paint can expose the standing frame.
                    image = self.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                    if native_position.present_drag_frame(hwnd, x, y, image):
                        self.update()
                        return
                    self.repaint()
                if native_position.move_window(hwnd, x, y):
                    return
        if replace_frame:
            self.repaint()
        self.move(cursor - self.drag_offset)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.note_activity()
            self.drag_offset = event.globalPosition().toPoint()-self.frameGeometry().topLeft()
            self.recovery_generation+=1
            self.drag_monitor=native_position.window_monitor(int(self.winId())) or native_position.cursor_monitor()
            self.drag_crossed=False; self.drag_moved=False
            point=native_position.cursor_position(); rect=native_position.window_rect(int(self.winId()))
            self.native_drag_offset=(point[0]-rect[0],point[1]-rect[1]) if point and rect else None
            self.grab_candidate=self.sprite.geometry().contains(event.position().toPoint()) and 'grabbed' in self.frames
            self.press_x=event.globalPosition().x()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.drag_moved=True
            monitor=native_position.cursor_monitor()
            if monitor and self.drag_monitor and monitor!=self.drag_monitor:self.drag_crossed=True
            if self.grab_candidate and not self.grabbed:
                self.set_grabbed(True, event.globalPosition().toPoint())
                if self.sprite.drawn_by_parent:
                    self.swing.move(self.press_x,self.size_px)
                    self.swing.move(event.globalPosition().x(),self.size_px)
                event.accept()
                return
            mirrored = self.sprite.mirrored
            if self.grabbed:
                if self.sprite.drawn_by_parent:
                    self.swing.move(event.globalPosition().x(),self.size_px)
                self.update_facing(event.globalPosition().toPoint())
                self.drag_offset = self.sprite.pos() + self.collar_offset()
            self.move_drag(event.globalPosition().toPoint(), replace_frame=mirrored != self.sprite.mirrored)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button()!=Qt.MouseButton.LeftButton:return
        original=self.drag_monitor; crossed=self.drag_crossed; moved=self.drag_moved
        generation=self.recovery_generation
        self.drag_offset = None
        self.native_drag_offset=None
        self.drag_monitor=None; self.drag_crossed=False; self.drag_moved=False
        self.set_grabbed(False)
        rect=native_position.content_rect(native_position.window_rect(int(self.winId())),self.native_padding())
        target=native_position.choose_monitor(rect,native_position.monitor_rects(),original) if rect and moved else None
        self.note_activity()
        if moved and QApplication.platformName().casefold()=='windows':
            if target is None:self.restore_to_screen(); return
            rebuild=crossed or target!=original or native_position.window_monitor(int(self.winId()))!=target
            QTimer.singleShot(150,lambda:self.finish_drop(target,rebuild,generation))

    def finish_drop(self,target,rebuild,generation):
        if generation!=self.recovery_generation or self.drag_offset is not None or not self.isVisible():return
        if not native_position.window_rect(int(self.winId())) or not native_position.work_area(target):
            self.restore_to_screen()
            return
        if rebuild:
            self.hide(); self.destroy(True,True); self.create()
            stop_movie(self.sprite); self.refresh_sprite(); self.showNormal()
        self.layout().invalidate(); self.layout().activate()
        self.fit_character_window()
        native_position.contain_window(int(self.winId()),target,self.native_padding())
        self.sprite.update(); self.update(); self.repaint()
        def settle():
            if generation==self.recovery_generation and self.drag_offset is None and self.isVisible():
                self.fit_character_window()
                native_position.contain_window(int(self.winId()),target,self.native_padding()); self.sprite.update(); self.update()
        QTimer.singleShot(200,settle)

    def contextMenuEvent(self, event):
        self.note_activity()
        self.menu().exec(event.globalPos())


    def connection_guide(self):
        from onboarding import Guide
        if Guide(self.config_path,self.cfg,self).exec() and self.conversation.closing and not self.busy:
            self.reconnect_conversation()


def main():
    parser = argparse.ArgumentParser(description='PuchiTomo desktop mascot')
    parser.add_argument('--config', type=Path, default=ROOT/'config.json')
    parser.add_argument('--position',nargs=2,type=int,help=argparse.SUPPRESS)
    parser.add_argument('--no-greeting',action='store_true',help=argparse.SUPPRESS)
    args = parser.parse_args()
    config = args.config.resolve()
    app = QApplication(sys.argv[:1])
    app.setApplicationName(tr('ぷちとも','PuchiTomo'))
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent/'assets'/'PuchiTomo.ico')))
    from PySide6.QtCore import QTranslator,QLibraryInfo
    translator=QTranslator(app)
    if not EN and translator.load('qtbase_ja',QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setQuitOnLastWindowClosed(False)
    from connections import links, autostart
    from onboarding import Guide
    from character_assets import local_character,upgrade_host_names,upgrade_host_art
    upgrade_host_art(config.parent)
    upgrade_host_names(config.parent)
    initial=read_config(config)
    if not links().get('guided') and not Guide(config,local_character(config.parent,initial,LANG)).exec():
        return 0
    cfg = local_character(config.parent,read_config(config),LANG)
    autostart(cfg)
    pet = Mascot(cfg, config)
    pet.show()
    if args.position:pet.move(*args.position)
    if pet.controls_visible and pet.cfg.get('open_chat_on_start'):pet.open_chat()
    result=app.exec()
    if pet.restart_requested:
        command=[sys.executable] if getattr(sys,'frozen',False) else [sys.executable,'-B','-E','-s','-X','utf8',str(ROOT/'mascot.py')]
        if pet.restart_position is not None:command+=['--position',str(pet.restart_position.x()),str(pet.restart_position.y())]
        subprocess.Popen([*command,'--config',str(config),'--no-greeting'],cwd=str(ROOT))
    return result


if __name__ == '__main__':
    raise SystemExit(main())
