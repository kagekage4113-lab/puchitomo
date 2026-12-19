import sys,json
from pathlib import Path
from urllib.request import urlopen,Request
from urllib.error import HTTPError
sys.path.insert(0,str(Path('app').resolve()))
from stt_bridge import SpeechBridge
results=[]
b=SpeechBridge(lambda *args:results.append(args),0)
def call(route,**data):
 url=b.url.replace('/?','/'+route+'?')
 body=json.dumps(dict(client='mock',**data)).encode() if data else None
 try:
    with urlopen(Request(url,data=body),timeout=2) as r:return r.status,json.load(r)
 except HTTPError as e:return e.code,{}
try:
 b.set_state(True,True)
 assert call('status',status='listening')[0]==200
 state=call('state')[1]
 d=dict(epoch=state['epoch'],text='hello',mute_version=state['mute_version'])
 b.set_state(True,True,muted=True)
 assert not call('state')[1]['accepting']
 assert call('preview',**d)[0]==409 and call('result',**d)[0]==409 and not results
 b.set_state(True,True,muted=False)
 assert call('result',**d)[0]==409
 d['mute_version']=call('state')[1]['mute_version']
 assert call('result',**d)[0]==200 and results==[('hello',False)]
 print('PASS bridge muted, stale & resumed speech')
finally:b.close()

