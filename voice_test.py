"""Regression test for VOICEVOX 0.26-style responses. No installed applications are started."""
from pathlib import Path
import sys,os,io,wave,time,threading,tempfile,json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'app'))
assert os.environ['QT_QPA_PLATFORM']=='offscreen'
import voicevox_tts as vv,connections as con,local_tts as local,sovits_tts as speech,onboarding as ui
import language
from PySide6.QtWidgets import QApplication,QPushButton,QWidget
from PySide6.QtTest import QTest
def forbidden(*args,**kwargs):raise AssertionError('must not start another engine')
local.launch_voicevox=forbidden
local.find_voicevox=forbidden
style={'id':3,'name':'ノーマル','type':'streaming_talk'}
speaker={'name':'ずんだもん','speaker_uuid':'test-uuid','styles':[style]}
speakers=[speaker]
requests=[]
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        requests.append(self.path)
        if self.path=='/engine_manifest':data={'uuid':vv.ENGINE_ID}
        elif self.path=='/speakers':data=speakers
        elif self.path=='/openapi.json':data={'paths':{'/audio_query':{},'/synthesis':{}}}
        else:self.send_error(404);return
        self.send_response(200);self.end_headers();self.wfile.write(json.dumps(data).encode())
    def do_POST(self):
        requests.append(self.path)
        self.rfile.read(int(self.headers.get('Content-Length','0')))
        assert 'speaker=3' in self.path
        if self.path=='/initialize_speaker?speaker=3&skip_reinit=true':data=b''
        elif self.path.startswith('/audio_query?'):data=b'{}'
        elif self.path.startswith('/synthesis?'):
            buf=io.BytesIO()
            with wave.open(buf,'wb') as wav:
                wav.setparams((1,2,24000,0,'NONE','NONE'))
                wav.writeframes(b'\xff\x02'*2400)
            data=buf.getvalue()
        else:self.send_error(404);return
        self.send_response(200);self.end_headers();self.wfile.write(data)
with tempfile.TemporaryDirectory(dir=root/'review') as tmp,ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}'
    os.environ['APPDATA']=tmp
    rt=Path(tmp)/'voicevox'/'runtime-info.json'
    rt.parent.mkdir()
    def report(addr):
        rt.write_text(json.dumps({'formatVersion':1,'appVersion':'0.26.3','engineInfos':[{'uuid':vv.ENGINE_ID,'url':addr}]}))
    report('https://example.invalid:9000')
    assert vv.runtime_url() is None
    report(url)
    assert not any(s.get('type','talk')=='talk' for s in speaker['styles'])
    assert len(vv.list_styles({'voicevox_url':url}))==1
    config=con.read_json(root/'app/config.json')
    cfg=config['tts']
    con.LINKS=Path(tmp)/'connections.json'
    app=QApplication([])
    parent=QWidget()
    guide=ui.Guide(root/'app/config.json',config,parent)
    guide.show()
    app.processEvents()
    next(b for b in guide.findChildren(QPushButton) if b.text()=='起動・接続確認').click()
    end=time.monotonic()+8
    while guide.pending and time.monotonic()<end:
        QTest.qWait(10);time.sleep(.01)
    print('Guide',guide.vv.text())
    assert not guide.pending and url in guide.vv.text() and '話者1人' in guide.vv.text() and guide.speak.isChecked()
    guide.reject()
    assert con.available_styles(cfg)[0]['source_url']==url
    con.prepare_voicevox(cfg).join(5)
    assert requests[-1]=='/initialize_speaker?speaker=3&skip_reinit=true'
    assert not any(r.startswith(('/synthesis?', '/audio_query?')) for r in requests)
    print('PASS VOICEVOX speaker preparation without synthesis')
    for variant in (cfg,dict(cfg,local_url=url)):
        wav,meta=speech.synthesize(variant,'こんにちは','natural')
        assert meta['style_id']==3 and wav.startswith(b'RIFF')
    assert sum(r.startswith('/synthesis?') for r in requests)==2
    speaker['styles']=[style,dict(style,type='talk',id=1),dict(style,type='sing',id=2),{'id':4,'name':'old'},dict(style,type='frame_decode',id=5)]
    assert [v['id'] for v in con.available_styles(cfg)]==[3,1,4]
    speakers.clear()
    try:con.connect_voicevox(dict(cfg,local_url=url))
    except vv.VoiceUnavailable as exc:assert '0人' in str(exc)
    else:raise AssertionError('empty response')
    server.shutdown()
print('PASS talk / streaming_talk, original & custom URL, guide, alternate port, query, synthesis, no songs, empty list diagnostic')
