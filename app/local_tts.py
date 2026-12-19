"""Resolve a local TTS address and launch VOICEVOX without its editor window."""
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL='http://127.0.0.1:50021'


def local_address(config):
    if config.get('local_url'):return config['local_url'].rstrip('/')
    if config.get('engine')=='gpt_sovits':return config.get('url','http://127.0.0.1:9880').rstrip('/')
    return config.get('voicevox_url',DEFAULT_URL).rstrip('/')


def validate_address(url):
    parsed=urllib.parse.urlparse(url)
    if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost','::1') or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/'):
        raise ValueError('接続先は http://127.0.0.1:50021 のようなローカルHTTPアドレスにしてください。')
    try:parsed.port
    except ValueError as exc:raise ValueError('ポート番号が不正です。') from exc
    return url.rstrip('/')


def detect_engine(config,probe=False):
    url=validate_address(local_address(config)); port=urllib.parse.urlparse(url).port
    if url==config.get('url','').rstrip('/') and config.get('reference_dir') and port!=50021:return 'gpt_sovits'
    if port==9880:return 'gpt_sovits'
    if port==50021:return 'voicevox'
    if probe:
        try:
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url+'/openapi.json',timeout=3) as response:spec=json.loads(response.read(4*1024*1024))
            paths=spec.get('paths',{})
            if '/audio_query' in paths and '/synthesis' in paths:return 'voicevox'
            if any(p.get('name')=='refer_wav_path' for p in paths.get('/',{}).get('get',{}).get('parameters',[])):return 'gpt_sovits'
            raise ValueError('対応していないローカルTTS APIです。')
        except (OSError,ValueError) as exc:raise RuntimeError(f'TTSの種類を確認できません: {exc}') from exc
    return 'local'


def voicevox_config(config):return {**config,'voicevox_url':local_address(config)}


def find_voicevox():
    from connections import selected,available
    path=selected('voicevox',('voicevox.exe','run.exe'))
    if path:
        if path.name.casefold()=='run.exe':return path,True
        engine=path.parent/'vv-engine'/'run.exe'
        if available(engine):return engine,True
        return path,False
    roots=[Path(os.environ[key]) for key in ('LOCALAPPDATA','ProgramFiles','ProgramFiles(x86)') if os.environ.get(key)]
    roots.append(Path.home()/'AppData'/'Local')
    folders=[folder for root in roots for folder in (root/'Programs'/'VOICEVOX',root/'VOICEVOX')]
    for folder in folders:
        engine=folder/'vv-engine'/'run.exe'
        if available(engine):return engine,True
    for folder in folders:
        editor=folder/'VOICEVOX.exe'
        if available(editor):return editor,False
    return None,False


def launch_voicevox(executable,engine_only):
    executable=Path(executable)
    if engine_only:
        return subprocess.Popen([str(executable),'--host','127.0.0.1','--port','50021','--disable_mutable_api'],cwd=str(executable.parent),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    options={}
    if os.name=='nt':
        startup=subprocess.STARTUPINFO(); startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW; startup.wShowWindow=7  # SW_SHOWMINNOACTIVE
        options['startupinfo']=startup
    return subprocess.Popen([str(executable)],cwd=str(executable.parent),**options)
