"""Opt-in, process-lifetime Windows shortcuts. Never intercept individual key events."""
import ctypes
from ctypes import wintypes
from PySide6.QtCore import Qt,QAbstractNativeEventFilter,QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QApplication,QLabel,QKeySequenceEdit,QPushButton,
    QVBoxLayout,QHBoxLayout,QFormLayout,QWidget,QMessageBox)
from language import tr

def groups(presets):
    return [
        (tr('表示と操作','Display and controls'),[
            ('visible',tr('ぷちともを表示／非表示','Show / hide PuchiTomo')),
            ('controls',tr('Live・チャットバーを表示／非表示','Show / hide Live and chat bar')),
            ('restore',tr('画面右下に戻す','Return to bottom right')),
            ('settings',tr('設定を開く','Open settings')),
            ('creator',tr('キャラクター作成','Character creator'))]),
        (tr('会話','Conversation'),[
            ('chat',tr('チャット入力を開く／閉じる','Toggle chat input')),
            ('live',tr('Liveを開始／停止','Start / stop Live')),
            ('mute',tr('Liveのマイクをミュート／解除','Mute / unmute Live microphone')),
            ('history',tr('チャット履歴','Chat history')),
            ('new',tr('新しいチャット','New chat'))]),
        (tr('キャラクター切り替え','Switch character'),[
            ('next',tr('次のキャラクター','Next character')),
            ('previous',tr('前のキャラクター','Previous character')),
            *(('pet:'+pid,p['name']) for pid,p in presets.items())]),
        (tr('表情','Expressions'),[('face:'+key,tr(ja,en)) for key,ja,en in [
            ('natural','通常','Natural'),('joy','喜','Joy'),('angry','怒','Angry'),
            ('sad','哀','Sad'),('surprise','驚','Surprise'),('sleepy','眠','Sleepy')]])]

def chord(value):
    seq=QKeySequence.fromString(value,QKeySequence.SequenceFormat.PortableText)
    if seq.count()!=1:raise ValueError(value)
    item=seq[0]; m=item.keyboardModifiers(); key=int(item.key())
    flag=Qt.KeyboardModifier
    mods=(1 if m&flag.AltModifier else 0)|(2 if m&flag.ControlModifier else 0)|(4 if m&flag.ShiftModifier else 0)
    if m & ~(flag.AltModifier|flag.ControlModifier|flag.ShiftModifier):raise ValueError(value)
    if Qt.Key.Key_F1<=key<=Qt.Key.Key_F24 and key!=Qt.Key.Key_F12:
        vk=112+key-int(Qt.Key.Key_F1)
    elif mods&3:
        vk=key if 48<=key<=57 or 65<=key<=90 else {
            Qt.Key.Key_Space:32,Qt.Key.Key_Left:37,Qt.Key.Key_Up:38,
            Qt.Key.Key_Right:39,Qt.Key.Key_Down:40,Qt.Key.Key_Home:36,
            Qt.Key.Key_End:35,Qt.Key.Key_PageUp:33,Qt.Key.Key_PageDown:34
        }.get(key)
    else:vk=None
    if not vk:raise ValueError(value)
    return mods,vk

class GlobalKeys(QAbstractNativeEventFilter):
    def __init__(self,dispatch):
        super().__init__()
        self.dispatch=dispatch
        self.active={}
        self.next_id=0x3200
        self.user=ctypes.WinDLL('user32',use_last_error=True)
        self.user.RegisterHotKey.argtypes=[wintypes.HWND,ctypes.c_int,wintypes.UINT,wintypes.UINT]
        self.user.UnregisterHotKey.argtypes=[wintypes.HWND,ctypes.c_int]
        QApplication.instance().installNativeEventFilter(self)

    def set_bindings(self,bindings,*,partial=False):
        # Keep the previous keys reserved until all additions succeed.
        wanted={}
        added={}
        errors=[]
        for action,value in bindings.items():
            try:pair=chord(value)
            except (TypeError,ValueError):
                errors.append(str(value));continue
            if pair in wanted:
                errors.append(value);continue
            if pair in self.active:
                index=self.active[pair][0]
            else:
                index=self.next_id
                self.next_id+=1
                if self.next_id>=0xbfff:self.next_id=0x3200
                if not self.user.RegisterHotKey(None,index,pair[0]|0x4000,pair[1]):
                    errors.append(value);continue
                added[pair]=index
            wanted[pair]=(index,action)
        if errors and not partial:
            for index in added.values():self.user.UnregisterHotKey(None,index)
        else:
            for pair,(index,_) in self.active.items():
                if pair not in wanted:self.user.UnregisterHotKey(None,index)
            self.active=wanted
        return errors

    def nativeEventFilter(self,kind,message):
        if self.active and bytes(kind) in (b'windows_dispatcher_MSG',b'windows_generic_MSG'):
            msg=wintypes.MSG.from_address(int(message))
            if msg.message==0x0312 and not msg.hWnd:
                binding=self.active.get((msg.lParam & 0xF,(msg.lParam>>16)&0xFFFF))
                if binding and binding[0]==msg.wParam:
                    QTimer.singleShot(0,lambda key=binding[1]:self.dispatch(key))
                    return True,0
        return False,0

    def close(self):
        self.set_bindings({})
        QApplication.instance().removeNativeEventFilter(self)

class KeyPage(QWidget):
    def __init__(self,bindings,presets,parent=None):
        super().__init__(parent)
        self.rows={}
        layout=QVBoxLayout(self)
        top=QHBoxLayout()
        title=QLabel(tr('ショートカット','Shortcuts'))
        title.setStyleSheet('font-size:19px;font-weight:bold')
        top.addWidget(title,1)
        clear=QPushButton(tr('すべて解除','Clear all'))
        clear.clicked.connect(self.clear_all)
        top.addWidget(clear)
        layout.addLayout(top)
        note=QLabel(tr('初期設定はすべて未割り当てです。保存後は他のアプリを操作中でも使えます。Ctrl または Alt と英数字・矢印などを組み合わせるか、F12 以外のファンクションキーを押してください。','Unassigned by default. After saving, shortcuts also work outside PuchiTomo. Use Ctrl or Alt with letters, numbers or arrows, or a function key other than F12.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        for group,actions in groups(presets):
            heading=QLabel(group)
            heading.setStyleSheet('color:#873c55;font-weight:bold;padding-top:6px;')
            layout.addWidget(heading)
            form=QFormLayout()
            layout.addLayout(form)
            for key,name in actions:
                edit=QKeySequenceEdit()
                edit.setMaximumSequenceLength(1)
                edit.setClearButtonEnabled(True)
                edit.setKeySequence(QKeySequence.fromString(bindings.get(key,'')))
                from PySide6.QtWidgets import QLineEdit
                edit.findChild(QLineEdit).setPlaceholderText(tr('未割り当て','Unassigned'))
                label=QLabel(name)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                label.setFixedWidth(205)
                form.addRow(label,edit)
                self.rows[key]=(name,edit)
        layout.addStretch()

    def clear_all(self):
        for _,edit in self.rows.values():edit.clear()

    def values(self):
        return {key:e.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                for key,(_,e) in self.rows.items() if not e.keySequence().isEmpty()}

    def validate(self):
        used={}
        for key,value in self.values().items():
            name,edit=self.rows[key]
            try:
                pair=chord(value)
                if pair in used:raise ValueError()
            except ValueError:
                edit.setFocus()
                QMessageBox.warning(self,tr('割り当てできません','Cannot assign shortcut'),
                    f'{name} · {value}\n'+tr('重複または使用できない組み合わせです。別のキーを選んでください。','Duplicate or unsupported combination. Choose another shortcut.'))
                return False
            used[pair]=key
        return True

