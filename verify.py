from pathlib import Path
import zipfile,shutil,os,hashlib,json,re,sys,subprocess,html.parser,fnmatch
from urllib.parse import unquote
root=Path.cwd()
app=root/'app'
dist=root/'dist'
runtime=Path(os.environ.get('PUCHITOMO_RUNTIME',root/'runtime')).resolve()
assert (runtime/'python.exe').is_file(),runtime
dist.mkdir(exist_ok=True)
(root/'review').mkdir(exist_ok=True)
spec=Path('PuchiTomo.iss').read_text('utf-8-sig')
assert "AppId=OmebuAILab.PuchiTomo.Preview" in spec and '[UninstallRun]' not in spec
for f in app.rglob('*.py'):compile(f.read_bytes(),str(f),'exec')
def files(key,folder):
 line=next(l for l in spec.splitlines() if l.startswith('Source:') and key in l)
 pats=re.search('Excludes: "([^"]+)"',line)[1].split(',')
 for f in folder.rglob('*'):
    if f.is_file() and not any(fnmatch.fnmatch(f.name,p) for p in pats):yield f
legal=set(files('app\\legal\\*',app/'legal'))
assert all(x.stat().st_size>0 for x in legal)
class Links(html.parser.HTMLParser):
 def handle_starttag(self,tag,attrs):
    for key,v in attrs:
        if key not in ('href','src') or v.startswith(('http://','https://','mailto:','#','data:')):continue
        a=(self.file.parent/unquote(v.split('#')[0])).resolve()
        assert a.is_relative_to(app) and a.is_file(),(a,self.file)
        if 'legal' in a.parts:assert a in legal,a
        self.n+=1
parser=Links();parser.n=0
for f in [*app.glob('Guide*.html'),*app.glob('legal/*.html')]:
 parser.file=f;src=f.read_text('utf8');parser.feed(src)
 if 'legal' in f.parts:
    for name in ('ずんだもん','四国めたん','雨晴はう','春日部つむぎ'):assert 'VOICEVOX:'+name in src
    assert 'PuchiTomo-Library-Sources.zip' in src
print('local links',parser.n,'legal files',len(legal),flush=True)
with zipfile.ZipFile(dist/'PuchiTomo-Notices.zip','w',zipfile.ZIP_DEFLATED) as z:
 for f in [*sorted(legal),*app.glob('Guide*.html'),*sorted((app/'assets').glob('creator-*')),app/'assets/banner.jpeg',app/'assets/kokoro.json',app/'LICENSE',app/'ASSETS.md']:z.write(f,f.relative_to(app))
with zipfile.ZipFile(dist/'PuchiTomo-Notices.zip') as z:assert z.testzip() is None
stage=root/'review'/'test-runtime'
stage.mkdir(exist_ok=True)
inventory=[]
for f in files('{#RuntimeDir}\\*',runtime):
 dst=stage/f.relative_to(runtime)
 dst.parent.mkdir(parents=True,exist_ok=True)
 if not dst.exists():shutil.copyfile(f,dst)
 with f.open('rb') as fp:h=hashlib.file_digest(fp,'sha256').hexdigest()
 inventory.append(h+'  '+f.relative_to(runtime).as_posix())
Path('review/runtime-sha256.txt').write_text('\n'.join(sorted(inventory)),encoding='utf8')
assert not list(stage.rglob('opencv_videoio_ffmpeg*.dll'))
print('runtime',len(inventory),flush=True)
for script in ('check.py','boot.py','guide_test.py','motion_test.py','dialogue_test.py','library_test.py','voice_test.py'):
 subprocess.run([str(stage/'python.exe'),'-B','-E','-s','-X','utf8',script],check=True,timeout=95)
with (dist/'SHA256SUMS.txt').open('w',encoding='ascii') as fp:
 for f in sorted(dist.glob('*')):
    if f.suffix not in ('.zip','.exe'):continue
    with f.open('rb') as b:print(hashlib.file_digest(b,'sha256').hexdigest()+'  '+f.name,file=fp)
print('OK')

