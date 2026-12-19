from pathlib import Path
import tempfile,shutil,json,sys,subprocess,os
assert os.environ['QT_QPA_PLATFORM']=='offscreen'
if len(sys.argv)==1:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as d:
        base=Path(d)
        originals=Path('app')
        shutil.copytree(originals/'characters',base/'characters')
        shutil.copyfile(originals/'config.json',base/'config.json')
        for name in ['assets','SheetLab','apets_bench']:
            shutil.copytree(Path('app')/name,base/name)
        for f in Path('app').glob('*.py'):shutil.copyfile(f,base/f.name)
        (base/'install-language.txt').write_text('japanese')
        (base/'connections.json').write_text('{"guided":true,"autostart":false}')
        for phase in ['ja-en','en-ja','ja']:
            subprocess.run([sys.executable,'-B','-E','-s','-X','utf8',str(Path(__file__).resolve()),phase],cwd=base,check=True,timeout=21)
    print('PASS persisted on restart')
    sys.exit()
phase=sys.argv.pop()
base=Path.cwd()
assert base.name.startswith('tmp') and base.parent==Path(__file__).resolve().parent
sys.path.insert(0,str(base))
import mascot,connections,language
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QMessageBox
from settings_ui import SettingsDialog
from character_assets import list_presets
assert language.LANG==phase.split('-')[0]
mascot.Conversation.run=lambda self:None
connections.available_styles=lambda _: []
connections.autostart=lambda _:None
def die(*a):
    print('unexpected dialog or timeout',a,flush=True)
    os._exit(3)
QMessageBox.warning=die
launched=[]
mascot.subprocess.Popen=lambda args,**kw: launched.append(args)
def on_error(ty,value,tb):
    sys.__excepthook__(ty,value,tb)
    os._exit(2)
sys.excepthook=on_error
from PySide6.QtCore import QObject,QEvent
from PySide6.QtWidgets import QWidget
class WatchWindows(QObject):
    def __init__(self):
        super().__init__()
        self.shown=[]
    def eventFilter(self, obj, event):
        if event.type()==QEvent.Type.Show and isinstance(obj,QWidget) and obj.isWindow():
            self.shown.append((type(obj).__name__,obj.windowTitle(),obj.text() if hasattr(obj,'text') else '',obj.width(),obj.height()))
        return False
watch=None
class TestPet(mascot.Mascot):
    def __init__(self,*a):
        global watch
        watch=WatchWindows()
        QApplication.instance().installEventFilter(watch)
        super().__init__(*a)
        QTimer.singleShot(100,self.inspect)
        QTimer.singleShot(10000,die)
    def inspect(self):
        assert [w[0] for w in watch.shown]==['TestPet'],watch.shown
        assert self.character_name==('Maple' if language.EN else 'ずんだもん'),self.character_name
        assert not self.windowIcon().isNull()
        assert list(list_presets(base).values())[-1]['name']==('Puchineko' if language.EN else 'ぷちねこ')
        assert self.isVisible() and not self.keys.active
        assert len(list_presets(base))==5
        print(phase,self.controls_visible,self.cfg['tts']['engine'],self.character_name,flush=True)
        assert self.controls_visible==(phase=='ja-en')
        assert self.cfg['tts']['engine']==('kokoro' if language.EN else 'local')
        if phase=='ja':
            self.controls_action.trigger()
            assert not self.composer.isHidden() and self.chat_btn.text()=='閉じる'
            QApplication.instance().quit()
            return
        if phase=='ja-en':
            def action(title):
                return next(x for x in self.menu().actions() if x.text()==title)
            # Right-click menu, tray and keyboard commands share one state.
            action('Live・チャットバーを隠す').trigger()
            assert self.controls_action.text()=='Live・チャットバーを表示'
            assert not self.live and not self.mute_action.isEnabled()
            self.open_mic_window=lambda:None
            self.cfg['stt_port']=0
            self.tray.showMessage=lambda *args: None
            action('Liveを開始').trigger()
            assert self.live and not self.controls_visible
            action('マイクをミュート').trigger()
            assert self.live and self.mic_muted and not self.bridge.accepting
            self.handle_hotkey('mute')
            assert self.live and not self.mic_muted and self.bridge.accepting
            self.handle_hotkey('controls')
            assert self.live and self.controls_visible and not self.composer.isHidden()
            self.handle_hotkey('controls')
            self.handle_hotkey('live')
            assert not self.live and not self.mic_muted
            print('PASS controls & mic')
        assert self.live_btn.isHidden() and self.composer.isHidden()
        watch.shown.clear()
        QTimer.singleShot(100,self.choose)
        self.open_settings()
        assert self.restart_requested
    def choose(self):
        dlg=QApplication.activeModalWidget()
        assert isinstance(dlg,SettingsDialog)
        from PySide6.QtWidgets import QPushButton
        assert any(b.text()==('Terms, privacy & credits' if language.EN else '利用規約・プライバシー・クレジット') for b in dlg.findChildren(QPushButton))
        for i in range(5):
            dlg.character_picker.setCurrentIndex(i)
            assert dlg.preview_art and not dlg.character_preview.pixmap().isNull()
        assert [w[0] for w in watch.shown]==['SettingsDialog'],watch.shown
        assert not launched,launched
        dlg.nav_group.button(1).click()
        assert dlg.expression_buttons.button(0).isVisibleTo(dlg)
        assert all(b.window() is dlg for b in dlg.expression_buttons.buttons())
        dlg.nav_group.button(4).click()
        assert dlg.download.window() is dlg
        assert dlg.download.isVisibleTo(dlg)==(language.EN and not __import__('kokoro_tts').installed())
        dlg.nav_group.button(0).click()
        print('PASS only mascot on startup and only settings dialog on open',phase,flush=True)
        dlg.language.setCurrentIndex(dlg.language.findData(phase.split('-')[1]))
        dlg.save()
mascot.Mascot=TestPet
assert mascot.main()==0
if '-' in phase:assert len(launched)==1 and str(base/'mascot.py') in launched[0]
else:assert not launched
