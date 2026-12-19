from language import tr,EN,LANG,adapt_voice
"""Loopback-only bridge for Chrome's Web Speech API."""
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

_JP = r'\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff々〆〇、。！？'
_JP_GAP = re.compile(rf'(?<=[{_JP}])[ \t\u3000]+(?=[{_JP}])')

def normalize_transcript(text):
    return _JP_GAP.sub('', text.strip())


class SpeechBridge:
    def __init__(self, callback, port=8767, preview=None):
        self.callback = callback
        self.preview = preview
        self.token = secrets.token_urlsafe(24)
        self.muted = False; self.mute_version = 0; self.active = False; self.accepting = False; self.test_mode = False; self.epoch=0
        self.microphone=''
        self.client = None; self.last_seen = 0.0; self.mic_status = 'waiting'; self.detail = ''
        self.lock = threading.Lock()
        bridge = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def authorized(self):
                return secrets.compare_digest(parse_qs(urlparse(self.path).query).get('key',[''])[0],bridge.token)
            def reply(self, status, data, kind='application/json'):
                self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
            def do_GET(self):
                if not self.authorized(): return self.reply(403,b'{}')
                path = urlparse(self.path).path
                if path == '/':
                    return self.reply(200,(Path(__file__).parent/tr('stt_client.html','stt_client_en.html')).read_bytes(),'text/html; charset=utf-8')
                if path == '/state':
                    with bridge.lock: value={'active':bridge.active,'muted':bridge.muted,'mute_version':bridge.mute_version,'accepting':bridge.accepting,'test_mode':bridge.test_mode,'microphone':bridge.microphone,'epoch':bridge.epoch}
                    return self.reply(200,json.dumps(value).encode())
                self.reply(404,b'{}')
            def do_POST(self):
                path=urlparse(self.path).path
                if not self.authorized() or path not in ('/result','/status','/preview'): return self.reply(403,b'{}')
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0 < size <= 16000: return self.reply(400,b'{}')
                    data=json.loads(self.rfile.read(size)); client=data.get('client','')
                    if not isinstance(client,str) or not 1 <= len(client) <= 100: return self.reply(400,b'{}')
                    if path=='/status':
                        status=data.get('status',''); detail=data.get('detail','')
                        if status not in ('waiting','starting','listening','paused','stopped','error') or not isinstance(detail,str): return self.reply(400,b'{}')
                        with bridge.lock:
                            if bridge.client not in (None,client) and time.monotonic()-bridge.last_seen<10: return self.reply(409,b'{}')
                            bridge.client=client; bridge.last_seen=time.monotonic(); bridge.mic_status=status; bridge.detail=detail[:250]
                        return self.reply(200,b'{}')
                    text=normalize_transcript(data.get('text',''))
                    if not text or len(text)>2000: return self.reply(400,b'{}')
                except (ValueError,TypeError,AttributeError): return self.reply(400,b'{}')
                with bridge.lock:
                    if bridge.client!=client or not bridge.active or not bridge.accepting or data.get('epoch')!=bridge.epoch or data.get('mute_version',0)!=bridge.mute_version: return self.reply(409,b'{}')
                    test_mode=bridge.test_mode
                    if path=='/result' and not test_mode: bridge.accepting=False
                if path=='/preview':
                    if bridge.preview: bridge.preview(text,test_mode)
                else: bridge.callback(text,test_mode)
                self.reply(200,b'{}')
        self.server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
        self.server.daemon_threads=True
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.url=f'http://127.0.0.1:{self.server.server_port}/?key={self.token}'

    def set_microphone(self,label):
        with self.lock:
            if self.microphone!=label:
                self.microphone=label
                self.epoch+=1

    def set_state(self, active, accepting, test_mode=False, *, muted=False):
        with self.lock:
            if (self.active,self.test_mode)!=(active,test_mode): self.epoch+=1
            if self.muted!=muted:self.mute_version+=1
            self.muted=muted
            self.active=active; self.accepting=active and accepting and not muted; self.test_mode=test_mode

    def mic_snapshot(self):
        with self.lock:
            if time.monotonic()-self.last_seen>10:
                return 'disconnected',tr('Chromeのマイク画面を開いてください','Open the Chrome microphone tab.')
            return self.mic_status,self.detail

    def close(self):
        self.set_state(False,False); self.server.shutdown(); self.server.server_close()
