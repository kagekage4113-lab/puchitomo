"""VOICEVOX engine adapter; two-request synthesis matching Yakuyomi-chan."""
import http.client
from local_tts import DEFAULT_URL,validate_address
import os
from pathlib import Path

from language import tr
import io
import json
import sys
import time
import urllib.parse
import urllib.request
import wave
from array import array

PARAMETERS={
    'speedScale':(tr('話速','Speed'),.5,2.,1.),
    'pitchScale':(tr('音高','Pitch'),-.15,.15,0.),
    'intonationScale':(tr('抑揚','Intonation'),0.,2.,1.),
    'volumeScale':(tr('音量','Volume'),0.,2.,1.),
}

ENGINE_ID='074fc39e-678b-4c13-8916-ffca8d505d1d'
AUTO_URLS=(DEFAULT_URL,'http://localhost:50021')

class LocalOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

class VoiceUnavailable(RuntimeError):
    def __init__(self,message,can_start=False):
        super().__init__(message)
        self.can_start=can_start

def runtime_url():
    # Only use the official engine's local address. Never execute anything from this file.
    if not os.environ.get('APPDATA'):return None
    try:
        path=Path(os.environ['APPDATA'])/'voicevox'/'runtime-info.json'
        with path.open('rb') as f:info=json.loads(f.read(128*1024))
        if not isinstance(info,dict) or info.get('formatVersion')!=1:return None
        for engine in info.get('engineInfos',[]):
            if not isinstance(engine,dict) or engine.get('uuid')!=ENGINE_ID:continue
            url=engine.get('url')
            if not isinstance(url,str):continue
            parsed=urllib.parse.urlsplit(validate_address(url))
            if parsed.port and parsed.hostname in ('localhost','127.0.0.1','::1'):
                host='[::1]' if parsed.hostname=='::1' else parsed.hostname
                return f'http://{host}:{parsed.port}'
    except (ValueError,OSError,TypeError,RecursionError):
        pass
    return None

def request(config,path,params=None,body=None,post=False,limit=20*1024*1024):
    base=validate_address(config.get('voicevox_url',DEFAULT_URL))
    url=base+path+('?' + urllib.parse.urlencode(params) if params else '')
    req=urllib.request.Request(url,data=json.dumps(body,ensure_ascii=False).encode('utf-8') if body is not None else (b'' if post else None),headers={'Content-Type':'application/json'} if body is not None else {},method='POST' if post else 'GET')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),LocalOnly())
    try:
        with opener.open(req,timeout=float(config.get('timeout_seconds',30))) as response:data=response.read(limit+1)
    except urllib.error.HTTPError as exc:
        raise VoiceUnavailable(f'{base}{path} HTTP {exc.code}') from exc
    except (OSError,http.client.HTTPException) as exc:
        reason=getattr(exc,'reason',exc)
        refused=isinstance(reason,ConnectionRefusedError)
        detail=(tr('接続拒否','connection refused') if refused else
                tr('応答待ち時間超過','timed out') if isinstance(reason,TimeoutError) else
                tr('通信失敗','connection failed')+f' ({getattr(reason,"winerror",type(reason).__name__)})')
        raise VoiceUnavailable(f'{base}{path} {detail}',refused) from exc
    if len(data)>limit:raise VoiceUnavailable(base+tr(' 応答が大きすぎます',' response too large'))
    return data

def list_styles(config):
    base=config.get('voicevox_url',DEFAULT_URL)
    try:
        speakers=json.loads(request(config,'/speakers',limit=3*1024*1024))
        if not isinstance(speakers,list):raise ValueError('expected speaker list')
        # Since 0.26, streaming_talk also supports the standard query and synthesis endpoints.
        styles=[{'id':s['id'],'name':p['name'],'uuid':p.get('speaker_uuid'),'style':s['name'],'label':f"{p['name']}（{s['name']}）"}
                for p in speakers for s in p.get('styles',[])
                if s.get('type','talk') in ('talk','streaming_talk')]
    except (ValueError,TypeError,AttributeError,KeyError) as exc:
        raise VoiceUnavailable(base+tr(' 話者一覧の形式が不正です',' invalid speaker list')) from exc
    if not styles:
        if not speakers:raise VoiceUnavailable(base+tr(' に接続済み。話者が0人です。エンジンの準備後に再確認してください。',' returned an empty speaker list.'))
        raise VoiceUnavailable(base+tr(f' に接続済み。話者{len(speakers)}人に対応する読み上げ音声がありません。',' has no supported talk styles.'))
    return styles

_last_ok=None

def probe(config):
    """Resolve per operation. Pin all requests for one utterance to one verified endpoint."""
    global _last_ok
    url=validate_address(config.get('voicevox_url',DEFAULT_URL))
    auto=url in AUTO_URLS
    urls=[url]
    if auto:
        reported=runtime_url()
        if reported and reported!=url:urls.insert(0,reported)
        last=_last_ok
        if last and last[0]==(url,reported) and last[1] in urls and time.monotonic()-last[2]<60:
            urls.insert(0,last[1])
    failures=[]
    can_start=auto
    for base in dict.fromkeys(urls):
        cfg=dict(config,voicevox_url=base)
        try:
            if auto and base!=url:
                try:manifest=json.loads(request(cfg,'/engine_manifest',limit=4*1024*1024))
                except ValueError:manifest=None
                if not isinstance(manifest,dict) or manifest.get('uuid')!=ENGINE_ID:
                    raise VoiceUnavailable(base+tr(' VOICEVOX以外の応答',' unexpected engine'))
            styles=list_styles(cfg)
            if auto:_last_ok=((url,reported),base,time.monotonic())
            return base,styles
        except VoiceUnavailable as exc:
            if base==url:failures.insert(0,str(exc))
            else:failures.append(str(exc))
            if base==url:
                can_start=can_start and exc.can_start
    raise VoiceUnavailable(' / '.join(failures),can_start)

def smooth_wav_edges(data, fade_in_ms=8, fade_out_ms=35, tail_ms=45):
    """Taper the audible edges of a PCM16 clip and keep a short release gap."""
    with wave.open(io.BytesIO(data),'rb') as source:
        params=source.getparams()
        if params.sampwidth!=2 or params.comptype!='NONE':
            return data
        samples=array('h')
        samples.frombytes(source.readframes(params.nframes))
    if sys.byteorder!='little':samples.byteswap()
    channels=params.nchannels
    frames=len(samples)//channels
    if not frames:return data
    threshold=32
    def audible(frame):
        return any(abs(samples[frame*channels+c])>threshold for c in range(channels))
    first=next((i for i in range(frames) if audible(i)),None)
    if first is None:return data
    last=next(i for i in range(frames-1,first-1,-1) if audible(i))
    start_count=max(1,min(last-first+1,round(params.framerate*fade_in_ms/1000)))
    end_count=max(1,min(last-first+1,round(params.framerate*fade_out_ms/1000)))
    for frame in range(first,first+start_count):
        gain=(frame-first)/max(1,start_count-1)
        for channel in range(channels):
            i=frame*channels+channel
            samples[i]=round(samples[i]*gain)
    for frame in range(last-end_count+1,last+1):
        gain=(last-frame)/max(1,end_count-1)
        for channel in range(channels):
            i=frame*channels+channel
            samples[i]=round(samples[i]*gain)
    # Keep low-level samples outside the audible range from clicking at either boundary.
    for i in range(first*channels):samples[i]=0
    for i in range((last+1)*channels,len(samples)):samples[i]=0
    padding=max(0,round(params.framerate*tail_ms/1000)-(frames-last-1))
    if padding:samples.extend([0]*(padding*channels))
    if sys.byteorder!='little':samples.byteswap()
    out=io.BytesIO()
    with wave.open(out,'wb') as target:
        target.setparams(params)
        target.writeframes(samples.tobytes())
    return out.getvalue()


def resolve_style(config,emotion,styles):
    override=config.get('emotion_styles',{}).get(emotion)
    if override is not None:return int(override)
    label=config.get('style_label')
    if not label:return int(config.get('style_id',3))
    for style in styles:
        if style['label']==label:return int(style['id'])
    raise RuntimeError(label+tr(' が見つかりません。設定 → 音声出力で声を選び直してください。',' is missing. Choose another voice.'))


def synthesize(config,text,emotion):
    text=text.strip()
    if not text:raise ValueError(tr('読み上げ文が空です','No text to read.'))
    base,styles=probe(dict(config,timeout_seconds=4))
    config=dict(config,voicevox_url=base)
    style=resolve_style(config,emotion,styles)
    start=time.perf_counter()
    query=json.loads(request(config,'/audio_query',{'text':text,'speaker':style},post=True))
    query_seconds=time.perf_counter()-start
    for key,(_,minimum,maximum,default) in PARAMETERS.items():
        if key in query and key in config.get('voice_params',{}):
            value=float(config['voice_params'][key]); query[key]=max(minimum,min(maximum,value))
    if config.get('voicevox_boundary_smoothing',True):
        query['prePhonemeLength']=0.035
        query['postPhonemeLength']=0.06
    data=request(config,'/synthesis',{'speaker':style},query,post=True)
    if not data.startswith(b'RIFF') or data[8:12]!=b'WAVE':raise ValueError(tr('VOICEVOXがWAVを返しませんでした','Expected a WAV file.'))
    if config.get('voicevox_boundary_smoothing',True):
        data=smooth_wav_edges(data)
    seconds=time.perf_counter()-start
    with wave.open(io.BytesIO(data),'rb') as wav:
        rate=wav.getframerate(); duration=wav.getnframes()/rate
        if duration<=0:raise ValueError(tr('VOICEVOXの音声が空です','Empty audio.'))
    return data,{'engine':'voicevox','style_id':style,'synthesis_seconds':round(seconds,3),'audio_query_seconds':round(query_seconds,3),'duration_seconds':round(duration,3),'sample_rate':rate,'emotion':emotion,'text_chars':len(text)}
