from language import tr,EN,LANG,adapt_voice
"""VOICEVOX character search and style audition. Images come from the local engine."""
import base64
import json
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QListWidget,QListWidgetItem,QComboBox,QDialogButtonBox,QAbstractItemView)
from voicevox_tts import request


class VoicePicker(QDialog):
    icon_ready=Signal(str,bytes)

    def __init__(self,styles,config,selected,preview,stop,parent=None):
        super().__init__(parent)
        self.setWindowTitle('VOICEVOX · キャラクター検索'); self.resize(740,540)
        self.groups={}; self.icons={}; self.chosen=None; self.preview=preview; self.stop=stop
        self.cancelled=threading.Event()
        try:self.meta=json.loads((Path(__file__).parent/'assets/voice_meta.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):self.meta={}
        for style in styles:
            self.groups.setdefault(style.get('uuid') or style['name'],[]).append(style)
        layout=QVBoxLayout(self); layout.addWidget(QLabel('キャラクターを選択'))
        row=QHBoxLayout(); self.search=QLineEdit(); self.search.setPlaceholderText('名前・スタイルで検索'); row.addWidget(self.search,1)
        reset=QPushButton('クリア'); reset.clicked.connect(self.reset_filters); row.addWidget(reset); layout.addLayout(row)
        filters=QHBoxLayout(); self.gender=QComboBox(); self.gender.addItems(['性別：すべて','女性','男性','中性']); self.genre=QComboBox(); self.genre.addItems(['ジャンル：すべて']+sorted({t for m in self.meta.values() for t in m.get('tags',[])})); filters.addWidget(self.gender); filters.addWidget(self.genre); layout.addLayout(filters)
        self.count=QLabel(); layout.addWidget(self.count)
        self.cards=QListWidget(); self.cards.setViewMode(QListWidget.ViewMode.IconMode); self.cards.setResizeMode(QListWidget.ResizeMode.Adjust); self.cards.setMovement(QListWidget.Movement.Static); self.cards.setIconSize(QSize(62,62)); self.cards.setGridSize(QSize(135,108)); self.cards.setWordWrap(True); self.cards.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection); layout.addWidget(self.cards,1)
        self.style=QComboBox(); row=QHBoxLayout(); row.addWidget(QLabel('スタイル')); row.addWidget(self.style,1)
        self.audition=QPushButton('▶ 試聴'); self.audition.clicked.connect(self.play); row.addWidget(self.audition); halt=QPushButton('停止'); halt.clicked.connect(stop); row.addWidget(halt); layout.addLayout(row)
        self.sample=QLineEdit('こんにちは！ 今日もよろしくね。'); layout.addWidget(self.sample)
        self.status=QLabel(); layout.addWidget(self.status)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel); self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('この音声を選択'); self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('キャンセル'); self.buttons.accepted.connect(self.choose); self.buttons.rejected.connect(self.reject); layout.addWidget(self.buttons)
        self.cards.currentItemChanged.connect(self.select_card); self.search.textChanged.connect(self.refresh); self.gender.currentIndexChanged.connect(self.refresh); self.genre.currentIndexChanged.connect(self.refresh); self.icon_ready.connect(self.add_icon); self.finished.connect(self.cleanup)
        self.refresh()
        for i in range(self.cards.count()):
            item=self.cards.item(i)
            if any(s['id']==selected for s in self.groups[item.data(Qt.ItemDataRole.UserRole)]):
                self.cards.setCurrentItem(item); index=self.style.findData(selected); self.style.setCurrentIndex(index); break
        def worker():
            for key,group in self.groups.items():
                if self.cancelled.is_set():break
                if not group[0].get('uuid'):continue
                try:
                    data=json.loads(request(config,'/speaker_info',{'speaker_uuid':key}))
                    icons=data.get('style_infos',[])
                    raw=next((s.get('icon') for s in icons if s.get('icon')),None) or data.get('portrait')
                    if raw and not self.cancelled.is_set():self.icon_ready.emit(key,base64.b64decode(raw,validate=True))
                except (RuntimeError,ValueError,TypeError):continue
        threading.Thread(target=worker,daemon=True).start()

    def refresh(self,*args):
        old=self.cards.currentItem(); key=old.data(Qt.ItemDataRole.UserRole) if old else None
        needle=self.search.text().strip().casefold(); self.cards.clear(); chosen=None
        for ident,group in self.groups.items():
            if needle and not any(needle in s['label'].casefold() for s in group):continue
            meta=self.meta.get(ident,{})
            if self.gender.currentIndex() and meta.get('gender')!=self.gender.currentText():continue
            if self.genre.currentIndex() and self.genre.currentText() not in meta.get('tags',[]):continue
            item=QListWidgetItem(self.icons.get(ident,QIcon()),group[0]['name']); item.setData(Qt.ItemDataRole.UserRole,ident); self.cards.addItem(item)
            if ident==key:chosen=item
        self.count.setText(f'{self.cards.count()} キャラクター')
        self.cards.setCurrentItem(chosen or self.cards.item(0))
        self.audition.setEnabled(bool(self.cards.count())); self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.cards.count()))

    def reset_filters(self):
        self.search.clear(); self.gender.setCurrentIndex(0); self.genre.setCurrentIndex(0)

    def add_icon(self,key,data):
        pix=QPixmap()
        if not pix.loadFromData(data):return
        icon=QIcon(pix); self.icons[key]=icon
        for i in range(self.cards.count()):
            item=self.cards.item(i)
            if item.data(Qt.ItemDataRole.UserRole)==key:item.setIcon(icon); break

    def select_card(self,item,previous):
        self.style.clear()
        if not item:return
        group=self.groups[item.data(Qt.ItemDataRole.UserRole)]
        for s in group:self.style.addItem(s['style'],s['id'])

    def current_style(self):
        item=self.cards.currentItem()
        if item:return next((s for s in self.groups[item.data(Qt.ItemDataRole.UserRole)] if s['id']==self.style.currentData()),None)

    def play(self):
        style=self.current_style()
        if style and self.sample.text().strip():self.preview(style,self.sample.text(),self.status)

    def choose(self):
        self.chosen=self.current_style()
        if self.chosen:self.accept()

    def cleanup(self,*args):
        self.cancelled.set(); self.stop()
