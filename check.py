import sys,os,json
from pathlib import Path
assert os.environ['QT_QPA_PLATFORM']=='offscreen'
base=Path('app').resolve()
sys.path.insert(0,str(base))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtMultimedia import QMediaPlayer
from character_assets import list_presets,CharacterArt
from SheetLab.assemble import Sheet
from onboarding import QDesktopServices
import settings_ui,mascot
qt=QApplication([])
ic=QIcon(str(base/'assets/PuchiTomo.ico'))
assert not ic.isNull() and len(ic.availableSizes())>=6
print('icons',len(ic.availableSizes()),flush=True)
count=0
for lang in ['ja','en']:
 presets=list_presets(base,language=lang)
 assert len(presets)==5
 for pid,p in presets.items():
    assert not any(s in str(p) for s in ['Private test','個人検証用'])
    for k in ['context','character']:assert (base/p['conversation'][k]).exists()
    art=CharacterArt(base,p['config'])
    if p['name'] in ('ぷちねこ','Puchineko'):
        assert art.motion and art.motion.available() == tuple(range(8))
        assert (base/p['config']['sprite']).read_bytes() == (base/'assets/motion-example.png').read_bytes()
    for mood in [*art.parts.emotions,'grabbed']:
        for blink in [False,True]:
            for talk in [False,True]:
                frame=art.parts.render(mood,talk,blink)
                assert not frame.isNull()
                if p['name']=='ぷちねこ' and not blink and not talk and mood in ['natural','grabbed']:assert frame.save('review/'+mood+'.png')
                count+=1
print('frames',count,flush=True)
print('creator',Sheet(next((base/'characters').glob('*/puchi.png'))).kind,flush=True)

