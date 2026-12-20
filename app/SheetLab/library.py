import sys
from pathlib import Path
if not __package__:sys.path.append(str(Path(__file__).resolve().parent.parent))
from language import tr,EN,LANG,adapt_voice
"""Manage local PuchiTomo registrations from the SheetLab window."""
import shutil
from tempfile import TemporaryDirectory

from PySide6.QtCore import Qt, QTemporaryDir
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QTabBar, QVBoxLayout)

from apets_bench.core import read_json
from character_creator import CharacterCreator
from character_assets import (CharacterArt, list_presets, rename_preset,
                              preset_root, resolve, set_preset_removed)


class RegisteredSheet:
    """Keep the editor's source stable across tab switches, undo and repeated updates."""
    def __init__(self, base, pid):
        self.base = base
        self.pid = pid
        self.target = self.lookup()
        self.temp = QTemporaryDir()
        if not self.temp.isValid():
            raise OSError(self.temp.errorString())
        self.path = Path(self.temp.path()) / self.target.name
        self.version = self.signature()
        shutil.copyfile(self.target, self.path)

    def lookup(self):
        record = list_presets(self.base).get(self.pid)
        if not record:
            raise ValueError(tr('登録が変わりました。キャラ一覧を開き直してください。',
                                'Registration changed. Reopen the library.'))
        path = resolve(self.base, record['config']['sprite']).absolute()
        folder = preset_root(self.base.absolute()) / self.pid
        if (path.resolve() != path or not path.is_relative_to(folder)
                or path.suffix.lower() != '.png' or not path.is_file()):
            raise ValueError(tr('登録フォルダー内のPNGのみ更新できます。','Only PNGs in the character folder can be updated.'))
        return path

    def signature(self):
        stat = self.target.stat()
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def save(self, sheet):
        # Validate a complete replacement before touching the registered image.
        with TemporaryDirectory(dir=self.target.parent) as tmp:
            new = Path(tmp) / 'new.png'
            sheet.save(new)
            art = CharacterArt(self.base, {'sprite': str(new)})
            if not art.parts:
                raise ValueError(tr('シートを確認できません。','Invalid character sheet.'))
            if sheet.motion and not art.motion:
                raise ValueError(tr('ポーズを保存できません。','Failed to save poses.'))
            if self.lookup() != self.target or self.signature() != self.version:
                raise ValueError(tr('別の画面で画像が更新されました。キャラ一覧から開き直してください。',
                                    'Artwork changed elsewhere. Reopen it from the library.'))
            previous = Path(tmp) / 'previous.png'
            shutil.copyfile(self.target, previous)
            previous.replace(self.target.with_suffix('.previous.png'))
            new.replace(self.target)
            self.version = self.signature()


class Library(QDialog):
    def __init__(self, lab):
        super().__init__(lab)
        self.lab = lab
        self.base = lab.base
        self.setWindowTitle(tr('ぷちとも  |  キャラ管理','PuchiTomo · Library'))
        self.setStyleSheet("""
            QDialog {background:#f1f4f7;}
            QListWidget {background:white; border:1px solid #dbe2eb; border-radius:8px; padding:4px;}
            QListWidget::item {padding:5px; border-radius:4px;}
            QListWidget::item:selected {background:#d9f2ea; color:#116c63;}
            QTabBar::tab {padding:6px 12px; color:#587184;}
            QTabBar::tab:selected {color:#116c63; border-bottom:2px solid #116c63;}
        """)
        self.resize(640, 430)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        top = QHBoxLayout()
        self.tabs = QTabBar()
        self.tabs.addTab(tr('登録済み','Characters'))
        self.tabs.addTab(tr('削除済み','Removed'))
        self.tabs.addTab(tr('保存したPNG','Saved PNGs'))
        top.addWidget(self.tabs)
        top.addStretch()
        editing = lab.sheet is not None and lab.current_path in lab.edits
        self.register = QPushButton(tr('別キャラとして登録','Register a copy') if editing else
                                    tr('今のシートを保存して登録','Save and register sheet'))
        self.register.setObjectName('primary')
        self.register.setEnabled(lab.sheet is not None)
        self.register.clicked.connect(self.add_character)
        top.addWidget(self.register)
        layout.addLayout(top)
        body = QHBoxLayout()
        self.items = QListWidget()
        self.items.currentItemChanged.connect(self.preview)
        self.items.itemDoubleClicked.connect(self.edit_sheet)
        body.addWidget(self.items, 1)
        self.picture = QLabel()
        self.picture.setFixedSize(224, 224)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setStyleSheet('background:white; border:1px solid #dbe2eb; border-radius:10px')
        body.addWidget(self.picture)
        layout.addLayout(body, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.edit = QPushButton()
        self.edit.setObjectName('primary')
        self.edit.clicked.connect(self.edit_sheet)
        actions.addWidget(self.edit)
        self.rename = QPushButton(tr('名前変更','Rename'))
        self.rename.clicked.connect(self.rename_character)
        actions.addWidget(self.rename)
        self.action = QPushButton()
        self.action.clicked.connect(self.change_registration)
        actions.addWidget(self.action)
        actions.addStretch()
        close = QPushButton(tr('閉じる','Close'))
        close.clicked.connect(self.accept)
        close.setDefault(True)
        actions.addWidget(close)
        layout.addLayout(actions)
        self.tabs.currentChanged.connect(self.reload)
        self.reload()

    def reload(self):
        self.removed = self.tabs.currentIndex() == 1
        self.saved = self.tabs.currentIndex() == 2
        self.items.clear()
        self.edit.setEnabled(False)
        self.edit.setText(tr('シートを開く','Open sheet') if self.saved else tr('編集する','Edit character'))
        self.edit.setVisible(not self.removed)
        self.rename.setVisible(not self.removed and not self.saved)
        self.rename.setEnabled(False)
        self.action.setVisible(not self.saved)
        self.action.setEnabled(False)
        self.picture.clear()
        if self.saved:
            for path in sorted(self.lab.save_dir.glob('*-apets.png'),key=lambda p:p.stat().st_mtime,reverse=True):
                item=QListWidgetItem(path.stem.removesuffix('-apets'))
                item.setData(Qt.ItemDataRole.UserRole,str(path))
                self.items.addItem(item)
            if self.items.count():
                self.items.setCurrentRow(0)
            else:
                self.status.setText(tr('「保存」で作ったPNGがここに並びます。','Exported PNGs appear here.'))
            return
        self.action.setText(tr('復元する','Restore') if self.removed else tr('削除する…','Remove…'))
        try:
            cfg = read_json(self.base / 'config.json')
            self.current = cfg.get('active_character') or 'original'
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.presets = list_presets(self.base, removed=self.removed)
        self.ids = list(self.presets)
        for pid, record in self.presets.items():
            name = record['name'] + (tr('（使用中）',' (active)') if pid == self.current else '')
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, pid)
            item.setToolTip(record.get('config', {}).get('sprite', ''))
            self.items.addItem(item)
        if self.ids:
            current = self.lab.edits.get(self.lab.current_path) if self.lab.sheet else None
            self.items.setCurrentRow(self.ids.index(current.pid) if current and current.pid in self.ids else 0)
        else:
            self.status.setText(tr('削除済みのキャラはありません。','No removed characters.') if self.removed else tr('登録済みのキャラはありません。','No characters registered.'))

    def preview(self, item):
        self.picture.clear()
        self.action.setEnabled(False)
        if item is None:
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        if self.saved:
            self.show_art({'sprite':pid})
            self.status.setText(pid)
            return
        self.rename.setEnabled(not self.removed)
        locked = pid == self.current and not self.removed
        self.action.setEnabled(not locked)
        if locked:
            self.status.setText(tr('使用中です。削除するには、ぷちともで先に別のキャラに切り替えてください。','Switch to another character before removing this one.'))
        elif self.removed:
            self.status.setText(tr('復元すると、元の設定でぷちともの一覧に戻ります。','Restore this character with previous settings.'))
        else:
            self.status.setText(tr('登録を削除しても画像・設定・会話履歴は残り、「削除済み」から復元できます。','Files and chat history stay on disk. Restore from Removed.'))
        self.show_art(self.presets[pid]['config'])

    def show_art(self,config):
        self.edit.setEnabled(False)
        try:
            art = CharacterArt(self.base,config)
            self.edit.setEnabled(not self.removed and bool(art.parts))
            if not art.parts and not self.removed:
                self.status.setText(tr('このキャラはパーツの配置情報がないため、シート編集はできません。','No part placement data. This character cannot be edited here.'))
            self.picture.setPixmap(art.frames['natural'].scaled(
                210, 210, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        except (OSError, ValueError, KeyError):
            self.picture.setText(tr('画像を読み込めません','Cannot load image'))

    def edit_sheet(self):
        if not self.edit.isEnabled(): return
        key=self.items.currentItem().data(Qt.ItemDataRole.UserRole)
        if self.saved:
            self.lab.add_sheets([Path(key)])
        else:
            preset=self.presets[key]
            edit = self.open_edit(key)
            if edit is None:
                try:
                    edit = RegisteredSheet(self.base, key)
                except (OSError, ValueError, KeyError) as exc:
                    QMessageBox.warning(self, tr('編集できません','Cannot edit'), str(exc))
                    return
                self.lab.edits[edit.path] = edit
            self.lab.add_sheets([edit.path],preset['name'])
        self.accept()

    def open_edit(self, pid):
        return next((e for e in self.lab.edits.values() if e.pid == pid), None)

    def rename_character(self):
        pid=self.items.currentItem().data(Qt.ItemDataRole.UserRole)
        old=self.presets[pid]
        name,ok=QInputDialog.getText(self,tr('名前変更','Rename'),tr('一覧での名前（会話の人格はそのまま）','Display name (keeps personality)'),text=old['name'])
        if not ok or not name.strip(): return
        try:
            rename_preset(self.base,pid,name)
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,tr('名前を変更できません','Cannot rename'),str(exc))
            return
        edit = self.open_edit(pid)
        if edit:
            path = edit.path
            i=self.lab.paths.index(path)
            self.lab.names[path]=name.strip()
            if path in self.lab.saved_states:
                self.lab.saved_states[path]=(self.lab.saved_states[path][0],name.strip())
            self.lab.files.setItemText(i,('● ' if i in self.lab.dirty else '')+name.strip())
            if self.lab.index==i: self.lab.name.setText(name.strip())
        self.reload()
        if pid in self.ids: self.items.setCurrentRow(self.ids.index(pid))

    def change_registration(self):
        item = self.items.currentItem()
        if item is None or self.saved or not self.action.isEnabled():
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        edit = self.open_edit(pid)
        if not self.removed:
            discard = edit and self.lab.paths.index(edit.path) in self.lab.dirty
            warning = tr('\n編集中の変更は破棄されます。','\nUnsaved edits will be discarded.') if discard else ''
            answer = QMessageBox.question(self, tr('キャラの登録を削除','Remove character'),
                tr(f'「{item.text()}」を削除しますか？\n画像・設定・会話履歴は残り、「削除済み」から復元できます。',
                   f'Remove {item.text()}? Restore it with its artwork, settings and history from Removed.') + warning,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            set_preset_removed(self.base, pid, not self.removed)
            if edit and not self.removed:
                self.lab.close_sheet_at(self.lab.paths.index(edit.path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr('登録を変更できません','Cannot update'), str(exc))
        self.reload()

    def add_character(self):
        self.accept()
        self.lab.save(as_copy=True)


def register_sheet(lab,path):
    try:
        dialog=CharacterCreator(lab.base,path,lab.name.text(),lab)
    except (OSError,ValueError,KeyError) as exc:
        QMessageBox.warning(lab,tr('登録できません','Cannot register'),str(exc))
        return
    if dialog.exec() and dialog.created:
        lab.notice.setText(tr('登録しました。設定 → キャラクターで切り替えられます。','Registered. Switch in Settings → Character.'))
        return dialog.created
