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
            from character_assets import CharacterArt
            assert all(a.text() != 'ポーズ' for a in self.menu().actions())
            host = next(p for p in list_presets(base).values() if p['name']=='ぷちねこ')
            self.art = CharacterArt(base, host['config'])
            self.frames = self.art.frames
            self.refresh_tray_menu()
            poses = next(a.menu() for a in self.menu().actions() if a.text() == 'ポーズ')
            self.current = 'sad'
            poses.actions()[4].trigger()
            assert self.art.pose == 4 and self.current == 'sad'
            self.grabbed = True
            self.refresh_sprite()
            self.grabbed = False
            self.refresh_sprite()
            assert self.art.pose == 4
            tray = next(a.menu() for a in self.tray.contextMenu().actions() if a.text() == 'ポーズ')
            tray.aboutToShow.emit()
            assert tray.actions()[4].isChecked()
            tray.actions()[0].trigger()
            assert self.art.parts is self.art.base_parts
            from PySide6.QtCore import QPoint, Qt
            from SheetLab.sheetlab import Lab
            lab = Lab(self, base)
            lab.first_show = False
            lab.show()
            assert lab.parentWidget() is None and lab.windowHandle().transientParent() is None
            assert lab.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint
            lab.showMinimized()
            assert lab.isMinimized()
            lab.showNormal()
            assert not lab.isMinimized()
            lab.close()
            print('PASS creator minimize / restore')
            self.cfg.update(chat_tts=False, live_tts=False)
            from PySide6.QtGui import QInputMethodEvent
            assert self.conversation.requests.empty()
            self.entry.inputMethodEvent(QInputMethodEvent('お', []))
            self.entry.inputMethodEvent(QInputMethodEvent('おは', []))
            self.entry.inputMethodEvent(QInputMethodEvent('', []))
            assert self.conversation.requests.get_nowait()==('prepare',)
            assert self.conversation.requests.empty()
            print('PASS IME preedit schedules metadata only once')
            for source, message, mood, pose in [('chat','怒りながら万歳','angry','celebrate'),
                                                ('live','指をさして','natural','point')]:
                assert self.submit(message, source)
                kind, text, poses, levels, submitted_at = self.conversation.requests.get_nowait()
                assert submitted_at > 0
                assert levels == self.cfg.get('expression_levels', {})
                assert (kind, text) == ('chat', message) and pose in poses
                reply = dict(emotion=mood, motion=pose, text='わかったよ！')
                self.receive_partial('one', reply)
                assert self.current == mood and self.art.pose == poses.index(pose)
                self.receive_answer(reply)
                self.turn_finished()
                self.cfg['reaction_seconds'] = 12 if source == 'chat' else 2
                self.show_complete_text()
                assert self.bubble_timeout.isActive() and not self.expression_timeout.isActive()
                assert self.bubble_timeout.interval() == self.cfg['reaction_seconds'] * 1000
                self.expression_timeout.timeout.emit()
                assert self.bubble.text() == reply['text'] and self.current == mood
                assert self.art.pose == poses.index(pose)
                self.bubble_timeout.timeout.emit()
                assert not self.bubble.text() and not self.bubble_timeout.isActive()
                assert self.art.pose == 0 and self.current == 'natural'
            self.preview_expression('joy')
            assert self.expression_timeout.isActive() and self.expression_timeout.interval() == 5000
            self.react('angry', 'まだ表示中')
            assert not self.expression_timeout.isActive() and self.bubble_timeout.isActive()
            self.begin_reply()
            assert not self.bubble_timeout.isActive() and not self.bubble.text() and self.current == 'natural'
            self.select_pose(7)
            self.begin_reply()
            self.receive_partial('two', dict(emotion='joy', motion='celebrate', text='はい'))
            self.select_pose(1)
            self.receive_answer(dict(emotion='joy', motion='celebrate', text='はい！'))
            assert self.art.pose == 1
            self.show_complete_text()
            self.bubble_timeout.timeout.emit()
            assert self.art.pose == 1
            self.select_pose(0)
            self.current = 'sad'
            self.refresh_sprite()
            print('PASS chat & Live poses, timed reset and manual override')
            self.cfg['screen_modes'] = {self.cfg['active_character']:'right'}
            self.drag_offset = QPoint()
            initial = self.size()
            from PySide6.QtGui import QImage, QPainter
            import windows_position as native
            assert native.content_rect((-122,-122,368,468),122) == (0,0,246,346)
            # Physical coordinates on a 150% main screen and a 100% right screen.
            main, right = (0,0,2560,1528), (2560,0,4480,1032)
            areas = (main,right)
            assert native.bounded_origin((4233,946,4723,1565),right,122,areas) == (4110,533)
            assert native.bounded_origin((2190,1400,2925,2329),main,183,areas) == (2006,780)
            assert native.bounded_origin((2300,300,2790,919),right,122,areas) == (2300,300)
            assert native.bounded_origin((-2200,-200,-1710,419),(-1920,0,0,1032),122) == (-2040,-120)
            assert native.choose_monitor((4600,1200,4800,1600),dict(main=main,right=right),'main') is None
            widgets = (self.sprite, self.live_btn, self.chat_btn, self.composer)
            geometry = [w.geometry() for w in widgets]
            for x in (100, 680):
                cursor = QPoint(x, 220)
                self.set_grabbed(True, cursor)
                assert self.size() == initial and [w.geometry() for w in widgets] == geometry
                # The first frame must contain only the grabbed artwork, with
                # no standing sprite or opaque backdrop in the transparent gutter.
                frame = self.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                expected = QImage(frame.size(), frame.format())
                expected.setDevicePixelRatio(frame.devicePixelRatio())
                expected.fill(Qt.GlobalColor.transparent)
                with QPainter(expected) as painter:
                    self.swing.paint(painter, self.sprite.pixmap(), self.sprite.pos()+self.collar_offset(),
                                     self.art.grab_offset(self.size_px), self.size_px, self.sprite.mirrored)
                h = round((self.sprite.geometry().bottom()+1)*frame.devicePixelRatio())
                assert frame.copy(0,0,frame.width(),h) == expected.copy(0,0,frame.width(),h)
                actual = self.sprite.mapToGlobal(self.collar_offset())
                assert (actual - cursor).manhattanLength() <= 1, (actual,cursor)
                assert self.sprite.drawn_by_parent and self.updatesEnabled()
                origin = self.sprite.mapToGlobal(QPoint())
                self.set_grabbed(False)
                assert self.sprite.mapToGlobal(QPoint()) == origin
                assert self.size() == initial and not self.sprite.drawn_by_parent
            self.drag_offset = None
            print('PASS grab anchors on both sides')
            self.art = CharacterArt(base, self.cfg)
            self.frames = self.art.frames
            previous = self.art
            self.art.sheet_path.touch()
            self.refresh_edited_character()
            assert self.art is not previous and self.current == 'sad'
            print('PASS desktop poses')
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
        assert dlg.emotion_level.isEnabled() and not dlg.motion_level.isEnabled()
        assert dlg.emotion_level.currentData()=='medium' and dlg.motion_level.currentData()=='low'
        dlg.emotion_level.setCurrentIndex(2)
        cfg, persona = dlg.values()
        assert cfg['expression_levels']=={'emotion':'high','motion':'low'}
        assert cfg['conversation']==dlg.original['conversation'] and persona==dlg.character
        dlg.emotion_level.setCurrentIndex(1)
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
