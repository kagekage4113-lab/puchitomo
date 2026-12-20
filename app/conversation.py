"""Single background conversation worker shared by text and speech."""
from language import tr
import json
import queue
import shutil
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from apets_bench.live import Bench, Lock, RPC


class Conversation(QObject):
    answer = Signal(object)
    failed = Signal(str)
    finished = Signal()
    connected = Signal(object)
    partial = Signal(str,object)
    warmed = Signal(object)

    def __init__(self, base, config):
        super().__init__()
        self.base, self.cfg = base, dict(config)
        if not self.cfg.get('model'):
            self.cfg['model']='mock-light' if self.cfg.get('mock',True) else 'gpt-6-luna'
        if not self.cfg.get('effort'):
            self.cfg['effort']='auto-min' if self.cfg.get('mock',True) else 'low'
        self.requests = queue.Queue()
        self.rpc = None
        self.closing = False
        self.archive_on_close=False
        self.inflight = False
        self.bench=None
        self.preconnect_requested=False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def preconnect(self):
        # The UI never puts draft text on this queue.
        if self.closing or self.preconnect_requested or self.cfg.get('mock',True) or self.cfg.get('diagnostics'):
            return
        self.preconnect_requested=True
        self.requests.put(('prepare',))

    def send(self, text, *, poses=None, levels=None):
        if not self.closing:
            self.preconnect_requested=True
            self.requests.put(('chat', text, poses, dict(levels or {}),time.monotonic()))

    def warmup(self, mode):
        if mode not in ('connect','inference'):raise ValueError('Invalid warmup mode')
        if not self.closing:self.requests.put(('warmup',mode))

    def close(self, archive=False):
        self.archive_on_close=self.archive_on_close or archive
        self.closing = True
        self.requests.put(None)
        rpc=self.rpc
        if self.inflight and rpc and rpc.proc.poll() is None:
            active=self.bench.current if self.bench else None
            if active and active.get('external_turn_id'):
                try:rpc.send({'id':999998,'method':'turn/interrupt','params':{'threadId':self.bench.s['external_session_id'],'turnId':active['external_turn_id']}})
                except (OSError,ValueError):pass
            self.thread.join(timeout=3)
            if self.thread.is_alive() and rpc.proc.poll() is None:
                try:rpc.proc.terminate()
                except OSError:pass
        self.thread.join(timeout=10)

    def open_connection(self, directory, cfg):
        if cfg['_mock']:
            command = [sys.executable,'-X','utf8',str(Path(__file__).parent/'apets_bench'/'mock_server.py')]
        else:
            from connections import codex
            executable = codex()
            if not executable: raise RuntimeError(tr('右クリック → 接続ガイド → 接続確認で会話の準備をしてください。','Right-click → Connection setup → Check connection.'))
            command = [executable,'app-server','--listen','stdio://','-c','thread_unload_delay_secs=0']
        self.rpc = RPC(command,trace_path=directory/'rpc-trace.jsonl' if cfg.get('diagnostics') else None)
        return Bench(directory,cfg,self.rpc)

    def run(self):
        bench = None
        candidate = prepared = None
        lock = None
        mock = self.cfg.get('mock', True)
        try:
            while True:
                text = self.requests.get()
                if text is None or self.closing: break
                preparing=text[0]=='prepare'
                warmup=isinstance(text,tuple) and text[0]=='warmup'
                if not warmup and not preparing:
                    _, text, poses, levels, submitted_at = text
                warm_started=time.perf_counter()
                setup_seconds=0
                self.inflight=True
                try:
                    if preparing and bench is not None:continue
                    if bench is None:
                        cfg = dict(self.cfg, _mock=mock, output_mode='python_save', allow_partial_start=True,
                                   allow_unverified_quota=False, fast_chat=True)
                        directory = (self.base / cfg['directory']).resolve()
                        cfg['character'] = str((self.base / cfg.get('character','character.json')).resolve())
                        cfg['context'] = str((self.base / cfg.get('context','context.txt')).resolve())
                        if preparing:
                            candidate=self.open_connection(directory,cfg)
                            prepared=candidate.preconnect()
                            continue
                        if candidate is not None and self.rpc.proc.poll() is not None:
                            self.rpc.close()
                            self.rpc=candidate=prepared=None
                        directory.mkdir(parents=True, exist_ok=True)
                        if not cfg.get('model'): raise ValueError(tr('config.json の conversation.model を設定してください。','Set conversation.model in config.json.'))
                        lock = Lock(directory); lock.__enter__()
                        if candidate is None:candidate=self.open_connection(directory,cfg)
                        candidate.setup(prepared=prepared)
                        bench = candidate; self.bench=bench
                        prepared=None
                        bench.stream_callback=self.partial.emit
                        bench.answer_callback=self.answer.emit
                        self.connected.emit({k:bench.s.get(k) for k in ('account_plan','model','effort','mock')})
                        setup_seconds=time.perf_counter()-warm_started
                    if warmup:
                        mode=text[1]; result={'mode':mode,'setup_seconds':setup_seconds,'setup_phases':bench.setup_phases,'account_plan':bench.s.get('account_plan'),'model':bench.s.get('model'),'effort':bench.s.get('effort'),'ok':True}
                        if mode=='inference':
                            bench.stream_callback=None; bench.answer_callback=None
                            try:
                                keep=bench.turn(tr('初期化確認です。短く「準備完了」とだけ返答してください。','Reply with Ready only.'),warmup=True)
                                turn=bench.last_turn or {}
                                result.update(ok=bool(keep and turn.get('status')=='completed' and not turn.get('response_issues')),turn_id=turn.get('turn_id'),tokens=turn.get('tokens'),first_delta_s=turn.get('first_response_seconds'),response_s=turn.get('response_seconds'),quotas=turn.get('quotas'))
                            finally:
                                bench.stream_callback=self.partial.emit; bench.answer_callback=self.answer.emit
                        result['elapsed_s']=time.perf_counter()-warm_started
                        self.warmed.emit(result)
                        if not result['ok']:
                            self.closing=True
                            break
                        continue
                    before=bench.turn_count
                    keep = bench.turn(text,next_greeting=self.cfg.get('prepare_greeting',False),poses=poses,levels=levels,submitted_at=submitted_at)
                    turn=bench.last_turn if bench.turn_count>before else None
                    if not keep:self.closing=True
                    limits=(turn or {}).get('quotas',{}) or bench.quota_snapshot
                    if not keep and (bench.quota_allowed is False or any(v.get('remaining_percent')==0 for v in limits.values())):
                        self.failed.emit(tr('利用枠に達しました。回復後に再接続してください。','Usage limit reached. Reconnect after your limit resets.'))
                    elif not keep or not turn or turn.get('status')!='completed':
                        self.failed.emit(tr('接続と利用枠を「接続ガイド」で再確認してください。','Check your usage and connection in Connection setup.'))
                    elif turn.get('response_issues'):
                        self.failed.emit(tr('返答を読み取れませんでした。もう一度送信してください。','Could not read the reply. Please send again.'))
                except Exception as exc:
                    if preparing:
                        # A speculative attempt must never discard a queued first message.
                        if self.rpc:
                            try:self.rpc.close()
                            except OSError:pass
                        self.rpc=candidate=prepared=None
                        continue
                    self.closing = True; self.failed.emit(str(exc))
                    if warmup:self.warmed.emit({'mode':text[1],'ok':False,'error':str(exc),'elapsed_s':time.perf_counter()-warm_started})
                finally:
                    self.inflight=False
                    if not warmup and not preparing:self.finished.emit()
                if self.closing: break
        finally:
            if bench:
                try:
                    from apets_bench.live import report
                    report(bench.d,bench.s)
                except Exception as exc:self.failed.emit(tr(f'集計保存エラー: {exc}',f'Could not save statistics · {exc}'))
            if self.rpc:
                if bench and self.rpc.proc.poll() is None:
                    try:self.rpc.call('thread/unsubscribe',{'threadId':bench.s['external_session_id']},timeout=3)
                    except Exception:pass
                    if self.archive_on_close and not mock:
                        try:
                            self.rpc.call('thread/archive',{'threadId':bench.s['external_session_id']},timeout=3)
                            from apets_bench.core import write_json
                            bench.s['apets_archived']=True
                            write_json(bench.d/'session.json',bench.s)
                        except Exception as exc:print(tr(f'Codexのアーカイブ操作に失敗: {exc}',f'Archive failed · {exc}'),flush=True)
                try: self.rpc.close()
                except Exception: pass
            if lock:
                try: lock.__exit__(None,None,None)
                except Exception: pass
