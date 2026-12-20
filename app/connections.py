"""Machine-specific links shared by all presets. Credentials stay in Codex."""
from language import tr
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from apets_bench.core import read_json, write_json
from apets_bench.live import RPC, quotas, choose_model

ROOT=Path(__file__).resolve().parent
LINKS=ROOT/'connections.json'
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)
_lock=threading.Lock()

def links():
    try: return read_json(LINKS)
    except (OSError,ValueError): return {}

def remember(**fields):
    with _lock:
        write_json(LINKS,{**links(),**fields})

def available(path):
    try: return path.is_file()
    except OSError: return False

def selected(key,names):
    p=Path(links().get(key,''))
    if p.is_absolute() and p.name.casefold() in names and available(p):
        return p

CLI_NAMES=('codex.exe','codex-x86_64-pc-windows-msvc.exe','codex-aarch64-pc-windows-msvc.exe')
NO_UPDATE=0x8A15002B

def cli_candidates():
    """Search real portable packages even if WinGet made no alias or PATH is stale."""
    manual=selected('cli',CLI_NAMES)
    if manual:yield manual
    local=Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))
    roots=[local/'Microsoft/WinGet']
    for key in ('ProgramW6432','ProgramFiles','ProgramFiles(x86)'):
        if os.environ.get(key):roots.append(Path(os.environ[key])/'WinGet')
    for root in dict.fromkeys(roots):
        yield root/'Links/codex.exe'
        try:packages=sorted((root/'Packages').glob('OpenAI.Codex_*'))
        except OSError:continue
        for folder in packages:
            for name in CLI_NAMES:
                yield folder/name
                yield folder/'bin'/name
    yield Path.home()/'.local/bin/codex.exe'
    npm_dirs=[Path(os.environ.get('APPDATA',Path.home()/'AppData/Roaming'))/'npm']
    for d in os.get_exec_path():
        directory=Path(d.strip('"'))
        if directory.is_absolute() and directory!=ROOT:
            yield directory/'codex.exe'
            if available(directory/'codex.cmd'):npm_dirs.append(directory)
    # The npm wrapper is a batch file. Launch only the packaged native binary.
    for directory in dict.fromkeys(npm_dirs):
        package=directory/'node_modules/@openai/codex'
        for arch,target in [('x64','x86_64'),('arm64','aarch64')]:
            native=package/'node_modules/@openai'/('codex-win32-'+arch)
            for base in (native,package):
                folder=base/'vendor'/(target+'-pc-windows-msvc')
                for sub in ('bin','codex'):
                    yield folder/sub/'codex.exe'

def existing_cli():
    seen=set()
    for p in cli_candidates():
        if p.is_absolute() and p not in seen and available(p):
            seen.add(p)
            yield str(p)

def probe_cli():
    """Run only on a worker thread. Keep explicit choices first and skip broken links."""
    errors=[]
    for path in existing_cli():
        try:
            result=subprocess.run([path,'--version'],stdin=subprocess.DEVNULL,
                   stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=NO_WINDOW,timeout=6)
            if result.returncode==0 and b'codex' in result.stdout.lower():return path,''
            reason=tr(f'終了コード {result.returncode}',f'Exit code {result.returncode}')
        except subprocess.TimeoutExpired:reason=tr('起動がタイムアウトしました','Launch timed out')
        except OSError as exc:reason=str(exc)
        errors.append(Path(path).name+' '+reason)
    return None,' / '.join(errors)[:100]

def codex():
    path=probe_cli()[0]
    if path and path!=links().get('cli'):
        remember(cli=path)
    return path

def install_cli():
    path=codex()
    if path:return tr('インストール済みのCLIの起動を確認しました。「接続確認」へ進んでください。','CLI found. Check connection to continue.')
    winget=shutil.which('winget.exe')
    if not winget: raise RuntimeError(tr('Microsoft Store で「アプリ インストーラー」を更新し、もう一度お試しください。','Update App Installer in Microsoft Store and try again.'))
    result=subprocess.run([winget,'install','--id','OpenAI.Codex','--exact','--source','winget',
                           '--scope','user','--silent','--disable-interactivity'],
                          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          creationflags=NO_WINDOW,timeout=300)
    code=result.returncode & 0xffffffff
    path,issue=probe_cli()
    if path:
        remember(cli=path)
        return tr('CLIを確認しました。','CLI ready.')
    if code==NO_UPDATE:msg=tr('WinGetに適用できる更新はありません。','No updates available.')
    elif not code:msg=tr('WinGetは導入を完了しました。','WinGet finished.')
    else:msg=tr('WinGetが導入を完了できませんでした。','WinGet could not finish.')
    info=(tr('起動失敗 ','Failed to launch ')+issue) if issue else tr('ぷちともからCLIを見つけられません。','PuchiTomo cannot find the CLI.')
    # Only installation output, never login output or account details.
    log=ROOT/'cli-install.log'
    detail=result.stdout.decode('utf-8',errors='replace')[-8000:]
    try:
        log.write_text(f'WinGet 0x{code:08X}\n{info}\n{detail}\n',encoding='utf-8')
        hint=tr(' 詳細は「診断ログ」。',' See Diagnostics.')
    except OSError:hint=''
    raise RuntimeError(tr(f'{msg}（0x{code:08X}）{info} 「接続確認」で再試行できます。{hint}',f'{msg}（0x{code:08X}）{info} Retry with Check connection.{hint}'))

class MissingCLI(RuntimeError):pass
class SignInRequired(RuntimeError):pass

def check_chat(login=False):
    exe=codex()
    if not exe:raise MissingCLI(tr('会話用の Codex CLI が必要です。WinGet で導入できます。','Install Codex CLI with WinGet to chat.'))
    if login:
        status=subprocess.run([exe,'login'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,creationflags=NO_WINDOW,timeout=240)
        if status.returncode:raise RuntimeError(tr('ログインが完了していません。ブラウザを確認して再試行してください。','Sign-in incomplete. Check your browser.'))
    rpc=RPC([exe,'app-server','--listen','stdio://'])
    try:
        rpc.call('initialize',{'clientInfo':{'name':'apets','title':'PuchiTomo','version':'1.1.0'}},timeout=18)
        rpc.send({'method':'initialized','params':{}})
        user=rpc.call('account/read',{'refreshToken':False},timeout=12).get('account') or {}
        if user.get('type')!='chatgpt':raise SignInRequired(tr('「ChatGPTでログイン」を選んでください。','Select Sign in.'))
        models=[]; cursor=None
        while True:
            page=rpc.call('model/list',{'includeHidden':False,**({'cursor':cursor} if cursor else {})},timeout=15)
            models.extend(page.get('data',[])); cursor=page.get('nextCursor')
            if not cursor:break
        model=choose_model(models)
        limits=rpc.call('account/rateLimits/read',timeout=12)
        remaining=quotas(limits)
        if not remaining:raise RuntimeError(tr('ログイン済みですが、利用枠を確認できません。時間をおいて再確認してください。','Signed in. Usage unavailable. Try again later.'))
        if limits.get('ordinaryUsageAllowed') is False or any(q['remaining_percent']==0 for q in remaining.values()):
            raise RuntimeError(tr('ログイン済みです。利用枠が回復してからお試しください。','Wait for your usage limit to reset.'))
        return tr('接続確認済み　','Connected · ')+str(user.get('planType') or 'ChatGPT')+' / '+model['model']
    except queue.Empty:
        raise RuntimeError(tr('接続がタイムアウトしました。ネット接続を確認して再試行してください。','Connection timed out. Check your network.'))
    finally: rpc.close()

def softalk(voice=None):
    p=selected('softalk',('softalk.exe',)) or ROOT/'TTS'/'softalk'/'SofTalk.exe'
    if not available(p):raise RuntimeError(tr('AquesTalk対応の SofTalk.exe を「音声出力」で指定してください。','Select a compatible SofTalk.exe in Voice output.'))
    dll=p.parent/'dll'
    voices=('f1','f2','m1','m2','r1','imd1','dvd','jgr')
    libs={'7':[dll/n/'AquesTalk.dll' for n in voices], '10':[dll/'aqt2'/'AquesTalk2.dll'], '11':[dll/'aqt10'/'AquesTalk.dll']}
    if voice in ('7-0','7-1'):
        libs['7']=[libs['7'][int(voice[-1])]]
    if not any(available(f) for k,v in libs.items() if not voice or k==voice.split('-')[0] for f in v):
        raise RuntimeError(tr('対応する音声ライブラリが見つかりません。SofTalkの版と同じフォルダー内の dll を確認してください。','Check your SofTalk voice libraries.'))
    return p

_vv_lock=threading.Lock()

def available_styles(tts):
    from local_tts import voicevox_config
    from voicevox_tts import probe
    if default_voicevox(tts):wait_voicevox(tts)
    base,styles=probe(dict(voicevox_config(tts),timeout_seconds=5))
    return [dict(style,source_url=base) for style in styles]


def connect_voicevox(tts=None,*,background=False):
    from local_tts import find_voicevox,launch_voicevox,voicevox_config
    from voicevox_tts import probe,VoiceUnavailable
    cfg=dict(voicevox_config(tts or {}),timeout_seconds=4)
    with _vv_lock:
        try:return probe(cfg)
        except VoiceUnavailable as exc:
            if not exc.can_start:raise
            exe,engine=find_voicevox()
            if not exe:
                raise RuntimeError(tr('VOICEVOXを起動するか「VOICEVOXの場所」を指定してください。','Start or locate VOICEVOX. ')+str(exc)) from exc
            if background and not engine:
                raise RuntimeError(tr('エンジンがありません。接続ガイドで vv-engine/run.exe を指定してください。','Locate vv-engine/run.exe in Connection setup.'))
        launch_voicevox(exe,engine)
        deadline=time.monotonic()+40
        while True:
            time.sleep(.8)
            try:return probe(cfg)
            except VoiceUnavailable as exc:
                if time.monotonic()>deadline:
                    raise RuntimeError(tr('起動待ちが時間切れになりました。','Startup timed out. ')+str(exc)) from exc


_vv_done=threading.Event()
_vv_done.set()
_vv_error=''

def default_voicevox(tts):
    from local_tts import DEFAULT_URL,local_address
    return tts.get('engine') in ('voicevox','local') and local_address(tts) in (DEFAULT_URL,'http://localhost:50021')

def autostart(config):
    if not default_voicevox(config.get('tts',{})) or not links().get('autostart') or not _vv_done.is_set():return
    def run():
        global _vv_error
        _vv_error=''
        try:connect_voicevox(background=True)
        except Exception as exc:_vv_error=str(exc)
        finally:_vv_done.set()
    _vv_done.clear()
    worker=threading.Thread(target=run,daemon=True)
    worker.start()
    return worker

def prepare_voicevox(tts):
    """Best effort only. Do not start an engine, send text or delay playback."""
    def run():
        from local_tts import detect_engine,voicevox_config
        from voicevox_tts import probe,resolve_style,request
        try:
            if default_voicevox(tts) and not _vv_done.wait(50):return
            if tts.get('engine')=='local' and detect_engine(tts,probe=True)!='voicevox':return
            cfg=dict(voicevox_config(tts),timeout_seconds=4)
            base,styles=probe(cfg)
            style=resolve_style(cfg,'natural',styles)
            request(dict(cfg,voicevox_url=base),'/initialize_speaker',
                    {'speaker':style,'skip_reinit':'true'},post=True)
        except (OSError,RuntimeError,ValueError,KeyError,TypeError):
            # Some compatible engines only support query/synthesis.
            return
    worker=threading.Thread(target=run,daemon=True)
    worker.start()
    return worker

def wait_voicevox(tts):
    # Called only by the synthesis worker. Chat and the UI stay responsive.
    global _vv_error
    if not default_voicevox(tts):return ''
    if not _vv_done.wait(50):
        raise RuntimeError(tr('VOICEVOXの起動待ちがタイムアウトしました。文字で会話できます。','VOICEVOX timed out. Text chat is available.'))
    error,_vv_error=_vv_error,''
    return error
