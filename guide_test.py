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
print(lang,'PASS Guide, speech options, name migration')
