"""Optional, hash-pinned CPU speech pack. No network during synthesis."""
import hashlib
import io
import json
import sys
import subprocess
import base64
import atexit
import tempfile
import threading
import time
import urllib.request
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACK = ROOT/'speech'/'kokoro-v1-int8-r1'
VOICES = ('af_heart af_bella bf_emma am_michael af_nicole af_alloy af_aoede af_jessica '
          'af_kore af_nova af_river af_sarah af_sky am_adam am_echo am_eric am_fenrir '
          'am_liam am_onyx am_puck am_santa bf_alice bf_isabella bf_lily bm_daniel '
          'bm_fable bm_george bm_lewis').split()
_lock = threading.Lock()
_model = None

def installed():
    return all((PACK/name).is_file() for name in ('ready','voices-v1.0.bin','kokoro-v1.0.int8.onnx','lib/kokoro_onnx/__init__.py'))

def install(progress, fetch=urllib.request.urlopen):
    if installed():
        return
    files=json.loads((ROOT/'assets/kokoro.json').read_text('utf8'))
    PACK.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PACK.parent) as folder:
        stage=Path(folder)/'pack'
        stage.mkdir()
        for i,entry in enumerate(files,1):
            url=entry['url']
            name=url.rsplit('/',1)[-1]
            progress(f'Kokoro   {i} / {len(files)}   ·   {name.split("-")[0]}')
            target=stage/name
            digest=hashlib.sha256()
            with fetch(url,timeout=60) as src, target.open('xb') as out:
                while chunk:=src.read(256*1024):
                    if out.tell()+len(chunk)>entry['size']:raise ValueError(name)
                    digest.update(chunk)
                    out.write(chunk)
            if target.stat().st_size!=entry['size'] or digest.hexdigest()!=entry['sha256']:
                raise ValueError('Download verification failed · '+name)
            if name.endswith('.whl'):
                with zipfile.ZipFile(target) as wheel:
                    wheel.extractall(stage/'lib')
                target.unlink()
        (stage/'ready').touch()
        if not installed():
            if PACK.exists():PACK.rename(Path(folder)/'incomplete')
            stage.rename(PACK)

def load_model():
    global _model
    if _model is None:
        if not installed():
            raise RuntimeError('Kokoro · Settings → Voice output → Download / 設定 → 音声出力 → ダウンロード')
        lib=str(PACK/'lib')
        if lib not in sys.path:sys.path.append(lib)
        from kokoro_onnx import Kokoro
        import onnxruntime as rt
        options=rt.SessionOptions()
        options.intra_op_num_threads=3
        options.add_session_config_entry('session.intra_op.allow_spinning','0')
        session=rt.InferenceSession(str(PACK/'kokoro-v1.0.int8.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
        from kokoro_onnx.config import EspeakConfig
        espeak=None
        if __name__=='__main__':
            # phonemizer resolves relative paths before calling the narrow Win32 API.
            # Keep its validation, then pass the validated path relative to this worker.
            from phonemizer.backend.espeak.api import EspeakAPI
            original=EspeakAPI._data_path_argument
            def data_argument(path,version,tempdir=None):
                relative=Path(path).relative_to(PACK)
                return original(relative,version,tempdir)
            EspeakAPI._data_path_argument=staticmethod(data_argument)
            espeak=EspeakConfig(data_path='lib/espeakng_loader/espeak-ng-data')
        _model=Kokoro.from_session(session,str(PACK/'voices-v1.0.bin'),espeak_config=espeak)
    return _model

def render(config,text,emotion):
    voice=config.get('kokoro_voice','af_heart')
    if voice not in VOICES:raise ValueError('Unknown Kokoro voice')
    speed=max(.65,min(1.5,float(config.get('kokoro_speed',1))))
    start=time.perf_counter()
    with _lock:
        model=load_model()
        samples,rate=model.create(text.strip(),voice=voice,lang='en-gb' if voice.startswith('b') else 'en-us',speed=speed)
    if not len(samples):raise ValueError('No English speech to play.')
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as out:
        out.setparams((1,2,rate,0,'NONE','not compressed'))
        out.writeframes((samples.clip(-1,1)*32767).astype('<i2').tobytes())
    return buffer.getvalue(),dict(engine='kokoro',voice=voice,emotion=emotion,
        synthesis_seconds=round(time.perf_counter()-start,3),duration_seconds=round(len(samples)/rate,3))


_worker=None

@atexit.register
def close_worker():
    global _worker
    proc,_worker=_worker,None
    if proc and proc.poll() is None:
        proc.terminate()

def synthesize(config,text,emotion):
    global _worker
    if not installed():
        raise RuntimeError('Kokoro · Settings → Voice output → Download / 設定 → 音声出力 → ダウンロード')
    start=time.perf_counter()
    with _lock:
        if _worker is None or _worker.poll() is not None:
            python=Path(sys.executable).with_name('python.exe')
            _worker=subprocess.Popen([str(python),'-B','-E','-s','-X','utf8',str(Path(__file__).resolve())],
                cwd=PACK,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
        proc=_worker
        args={k:config[k] for k in ('kokoro_voice','kokoro_speed') if k in config}
        timer=threading.Timer(60,proc.kill)
        timer.daemon=True
        timer.start()
        try:
            proc.stdin.write(json.dumps([args,text,emotion]).encode()+b'\n')
            proc.stdin.flush()
            line=proc.stdout.readline()
            if not line:raise RuntimeError('Kokoro stopped. Text chat is available. / 音声が停止しました。文字で会話できます。')
            reply=json.loads(line)
            if 'error' in reply:raise RuntimeError(reply['error'])
            metrics=reply['metrics']
            metrics['synthesis_seconds']=round(time.perf_counter()-start,3)
            return base64.b64decode(reply['wav']),metrics
        finally:timer.cancel()

if __name__=='__main__':
    PACK=Path.cwd()
    for request in sys.stdin.buffer:
        try:
            data,metrics=render(*json.loads(request))
            result=dict(wav=base64.b64encode(data).decode('ascii'),metrics=metrics)
        except Exception as exc:
            result={'error':'Kokoro · '+str(exc)}
        print(json.dumps(result),flush=True)
