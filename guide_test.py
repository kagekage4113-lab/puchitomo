from pathlib import Path
import os,sys,json,tempfile,shutil,subprocess
root=Path(__file__).resolve().parent
assert os.getenv('QT_QPA_PLATFORM')=='offscreen'
if len(sys.argv)==1:
 for lang in ['ja','en']:
    with tempfile.TemporaryDirectory(dir=root/'review') as temp:
        home=Path(temp)
        for d in ['assets','characters','SheetLab','apets_bench']:shutil.copytree(root/'app'/d,home/d)
        for f in (root/'app').glob('*.py'):shutil.copyfile(f,home/f.name)
        for f in (root/'app').glob('Guide*.html'):shutil.copyfile(f,home/f.name)
        shutil.copyfile(root/'app/config.json',home/'config.json')
        (home/'install-language.txt').write_text('japanese' if lang=='ja' else 'english')
        subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),lang],cwd=home,check=True,timeout=45)
 sys.exit(0)
home=Path.cwd()
assert home.parent==Path(__file__).resolve().parent/'review'
sys.path.insert(0,str(home))
import connections as con, language, onboarding as o, character_assets as ca
from PySide6.QtWidgets import QApplication,QDialog,QScrollArea,QPushButton
from PySide6.QtTest import QTest
app=QApplication([])
from PySide6.QtGui import QFontDatabase,QFont
if not QFontDatabase.families():
 for font in ['YuGothM.ttc','YuGothB.ttc','meiryo.ttc','segoeui.ttf']:
    QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+font)
 if QFontDatabase.families():app.setFont(QFont('Yu Gothic UI',10))
print('font families:',len(QFontDatabase.families()))
lang=sys.argv[1]
assert language.LANG==lang
def mock_cli():raise con.MissingCLI('not found')
con.check_chat=mock_cli
urls=[]
o.open_url=urls.append
cfg_path=home/'config.json'
cfg=ca.local_character(home,con.read_json(cfg_path),lang)
g=o.Guide(cfg_path,cfg)
g.show();app.processEvents()
assert all(w.isVisible() for w in (g.check_btn,g.account_btn,g.login_btn,g.install_btn))
g.grab().save(str(root/'review'/(lang+'-initial.png')))
from PySide6.QtCore import QSettings,QUrl,QMimeData,QPointF,Qt
from PySide6.QtGui import QDropEvent,QDesktopServices
from SheetLab.sheetlab import Lab,generation_prompt,SAMPLE
from SheetLab import library
opened=[]
real_open=QDesktopServices.openUrl
QDesktopServices.openUrl=lambda url: opened.append(url) or True
g.creator_help.click()
assert Path(opened[-1].toLocalFile()).is_file()
prefs=QSettings(str(home/'tutorial.ini'),QSettings.Format.IniFormat)
lab=Lab(guide_settings=prefs)
lab.resize(1140,740)
lab.show()
walk=lab.guide
def check_step(i):
 app.processEvents()
 assert walk.isVisible() and walk.index==i
 assert lab.rect().contains(walk.card.geometry()),walk.card.geometry()
 assert walk.text.height()>=walk.text.heightForWidth(walk.text.width())
 assert all(b.width()>=b.minimumSizeHint().width() for b in (walk.action,walk.practice,walk.manual,walk.next) if b.isVisible())
 lab.grab().save(str(root/'review'/f'{lang}-creation-{i}.png'))
check_step(0)
assert walk.practice.isVisible()
assert not walk.mask().contains(lab.copy_button.geometry().center())
walk.manual.click()
assert opened[-1]==opened[0]
for front in [False,True]:
 walk.direction.setChecked(front)
 assert lab.front.isChecked()==front and walk.action.text()==lab.copy_button.text()
 (walk.action if front else lab.copy_button).click()
 assert app.clipboard().text()==generation_prompt(front)
 check_step(1)
 if not front:walk.prev.click()
walk.action.click()
assert opened[-1].toString()=='https://gemini.google.com/'
QDesktopServices.openUrl=real_open
walk.next.click()
check_step(2)
mime=QMimeData()
mime.setUrls([QUrl.fromLocalFile(str(SAMPLE))])
drop=QDropEvent(QPointF(90,90),Qt.DropAction.CopyAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
lab.dropEvent(drop)
assert drop.isAccepted() and lab.sheet and lab.sheet.facing=='front',lab.notice.text()
check_step(3)
walk.next.click()
check_step(4)
walk.prev.click()
walk.action.click()
app.processEvents()
assert not walk.isVisible()
lab.name.setText('ぷちねこ' if lang=='ja' else 'Puchineko')
lab.rename_sheet(lab.name.text())
lab.select(1)
app.processEvents()
lab.grab().save(str(root/'review'/f'{lang}-creator.png'))
if lang=='ja':
 assert lab.sheet.render(1).save(str(root/'review'/'creator-joy.png'))
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialogButtonBox
before_ids=set(ca.list_presets(home))
def confirm_sample():
 dialog=app.activeModalWidget()
 assert isinstance(dialog,library.CharacterCreator)
 assert dialog.sheet.is_file() and dialog.sheet!=SAMPLE
 dialog.name.setText('Puchineko test')
 dialog.slot.setCurrentIndex(1)
 dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
QTimer.singleShot(0,confirm_sample)
lab.export.click()
after=ca.list_presets(home)
new_id,=set(after)-before_ids
assert after[new_id]['name']=='Puchineko test'
assert ca.activate(cfg,after[new_id])['active_character']==new_id
lab.help_button.click()
assert walk.index==walk.ADJUST
walk.opt_out.setChecked(True)
walk.finish()
walk.start(automatic=True)
assert not walk.isVisible()
lab.close()
practice=Lab(guide_settings=prefs)
practice.show()
app.processEvents()
assert not practice.guide.isVisible()
practice.help_button.click()
practice.guide.practice.click()
assert practice.sheet and practice.guide.index==walk.ADJUST
practice.close()
g.account_btn.click();assert urls==['https://chatgpt.com/']
g.check_btn.click()
for _ in range(20):
 if not g.pending:break
 QTest.qWait(30)
assert not g.pending and 'CLI' in g.cli.text(),g.cli.text()
for action in ['install','login','']:
 g.result_ready('cli',not action,'OK',action)
 assert g.install_btn.isVisible() and g.login_btn.isVisible()
g.pick.setCurrentIndex(4)
assert g.pick.currentText()==('ぷちねこ' if lang=='ja' else 'Puchineko')
sc=g.findChild(QScrollArea)
print(lang,'scroll x',sc.horizontalScrollBar().maximum(),'buttons',g.install_btn.width(),g.login_btn.sizeHint().width())
g.grab().save(str(root/'review'/(lang+'-guide.png')))
assert sc.horizontalScrollBar().maximum()==0 and g.login_btn.width()>=g.login_btn.sizeHint().width()
if lang=='ja':
 next(x for x in g.findChildren(QPushButton) if 'ダウンロード' in x.text()).click()
 assert urls[-1]=='https://voicevox.hiroshiba.jp/'
g.result_ready('vv',True,'OK')
assert g.speak.isChecked()
g.finish()
new=con.read_json(cfg_path)
assert new['chat_tts'] and new['live_tts'] and con.links()['guided']
assert new['active_character']==g.pick.currentData()
new['chat_tts']=new['live_tts']=False; con.write_json(cfg_path,new)
guide=o.Guide(cfg_path,new,g)
guide.result_ready('vv',True,'OK')
guide.finish()
assert new['live_tts'] and new['chat_tts'] and con.read_json(cfg_path)['live_tts']
for pid,(before,after,oldintro,newintro) in ca.HOST_NAMES.items():
 folder=home/'characters'/pid
 record=con.read_json(folder/'preset.json')
 record['name']=before
 record.pop('host_name_v2',None)
 con.write_json(folder/'preset.json',record)
 profile=con.read_json(folder/'persona.json')
 profile['character_name']=before
 profile['persona']['summary'][0]=oldintro
 con.write_json(folder/'persona.json',profile)
ca.upgrade_host_names(home)
for pid,(before,after,oldintro,newintro) in ca.HOST_NAMES.items():
 folder=home/'characters'/pid
 assert con.read_json(folder/'preset.json')['name']==after
 assert con.read_json(folder/'persona.json')['persona']['summary'][0]==newintro
 rec=con.read_json(folder/'preset.json');rec.pop('host_name_v2');rec['name']='custom';con.write_json(folder/'preset.json',rec)
 ca.upgrade_host_names(home)
 assert con.read_json(folder/'preset.json')['name']=='custom'
print(lang,'PASS Guide, creator, registration, speech options, name migration')
from settings_ui import SettingsDialog
host = next(p for p in ca.list_presets(home).values() if p['id'] in ca.HOST_NAMES)
selected = ca.activate(con.read_json(cfg_path),host)
settings = SettingsDialog(cfg_path,selected)
assert settings.motion_level.isEnabled() and settings.emotion_level.isEnabled()
settings.emotion_level.setCurrentIndex(0)
settings.motion_level.setCurrentIndex(2)
settings.nav_group.button(2).click()
settings.show()
app.processEvents()
assert settings.motion_level.isVisible() and settings.emotion_level.isVisible()
settings.grab().save(str(root/'review'/f'{lang}-personality.png'))
settings.save()
saved=con.read_json(cfg_path)
assert saved['expression_levels']==dict(emotion='low',motion='high')
assert saved['conversation']==selected['conversation']
assert ca.list_presets(home)[host['id']]['config']['expression_levels']==saved['expression_levels']
print(lang,'PASS independent frequency settings, same chat')
