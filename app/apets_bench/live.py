"""Official stdio App Server client; only explicit user input starts a turn."""
import argparse
import json
import math
import os
import queue
import shutil
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from .core import digest, make_prompt, metrics, now, read_json, tokens, validate_response, write_json
from .stream_text import partial_response
from .poses import KEYS, body_context, direct_request, read_reaction
from .adapters import CAMEL

ROOT = Path(__file__).resolve().parent.parent
EFFORTS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')


def choose_model(catalog):
    usable=[item for item in catalog if not item.get('hidden') and item.get('model')
            and any(e.get('reasoningEffort') in EFFORTS for e in item.get('supportedReasoningEfforts',[]))]
    if not usable:raise ValueError('このアカウントで利用可能な会話モデルがありません。')
    return next((m for m in usable if m['model']=='gpt-6-luna'),
                next((m for m in usable if m.get('isDefault')),usable[0]))


def minimum_effort(model):
    values = [x['reasoningEffort'] for x in model.get('supportedReasoningEfforts', [])]
    if not values or any(x not in EFFORTS for x in values):
        raise ValueError(f'最低effortの順序を確認してください: {values}')
    return min(values, key=EFFORTS.index)


class RPCError(RuntimeError):
    def __init__(self,method,error):
        self.method=method; self.error=error
        super().__init__(f'{method}: {error}')


class RPC:
    def __init__(self, command, trace_path=None):
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding='utf-8', bufsize=1,
                                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.q = queue.Queue()
        self.seq = 0
        self.write_lock=threading.Lock()
        self.handler = lambda msg: None
        self.trace_path=trace_path
        self.trace_lock=threading.Lock()
        def reader():
            try:
                for line in self.proc.stdout:
                    arrived=time.perf_counter()
                    msg=json.loads(line)
                    self.trace('received',msg,arrived=arrived,bytes=len(line.encode('utf-8')))
                    self.q.put((msg,arrived))
            finally:
                self.q.put(None)
        threading.Thread(target=reader, daemon=True).start()

    def trace(self, phase, msg=None, **fields):
        if self.trace_path is None:return
        row={'phase':phase,'monotonic_s':time.perf_counter(),'unix_s':time.time(),**fields}
        if msg is not None:
            params=msg.get('params') or {}; result=msg.get('result') or {}
            row.update(method=msg.get('method'),rpc_id=msg.get('id'),thread_id=params.get('threadId'),turn_id=params.get('turnId'))
            item=params.get('item') or {}
            turn=params.get('turn') or (result.get('turn') if isinstance(result,dict) else None) or {}
            if isinstance(turn,dict):
                row['turn_id']=row['turn_id'] or turn.get('id')
                row['status']=turn.get('status')
            if isinstance(item,dict):row['item_type']=item.get('type')
            if 'error' in msg:row['rpc_error']=True
        with self.trace_lock:
            with self.trace_path.open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(row,ensure_ascii=False)+'\n')

    def send(self, msg):
        with self.write_lock:
            self.trace('send',msg)
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + '\n')
            self.proc.stdin.flush()
            self.trace('flushed',msg)

    def receive(self, timeout=180):
        packet = self.q.get(timeout=timeout)
        if packet is None:
            raise RuntimeError('App Server connection closed')
        msg,arrived=packet
        self.trace('dequeued',msg,queue_wait_s=time.perf_counter()-arrived)
        if 'method' in msg and 'id' in msg:
            # No automatic tool approvals, login prompts or external actions.
            self.send({'id': msg['id'], 'error': {'code': -32601, 'message': 'Client does not approve server requests'}})
        elif 'method' in msg:
            self.handler(msg)
        return msg

    def call(self, method, params=None, timeout=180):
        self.seq += 1
        ident = self.seq
        self.send({'id': ident, 'method': method, 'params': params or {}})
        deadline=time.monotonic()+timeout
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0:raise queue.Empty()
            msg = self.receive(timeout=remaining)
            if msg.get('id') == ident and 'method' not in msg:
                if 'error' in msg:
                    raise RPCError(method,msg['error'])
                return msg.get('result', {})

    def close(self):
        if self.proc.poll() is None:
            try:self.proc.stdin.close()
            except OSError:pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:self.proc.kill(); self.proc.wait(timeout=2)


class Lock:
    def __init__(self, directory):
        self.file = (directory / 'live.lock').open('a+b')
    def __enter__(self):
        self.file.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                self.file.close()
                raise RuntimeError('同じ保存先で既に起動中です')
        else:
            import fcntl
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return self
    def __exit__(self, *args):
        self.file.close()


def quotas(result):
    snapshots = result.get('rateLimitsByLimitId') or {}
    if not snapshots and result.get('rateLimits'):
        s = result['rateLimits']; snapshots = {s.get('limitId') or 'default': s}
    out = {}
    for key, s in snapshots.items():
        for name in ('primary', 'secondary'):
            w = s.get(name) or {}
            used = w.get('usedPercent')
            if isinstance(used, (int, float)) and 0 <= used <= 100:
                out[f'{key}:{name}'] = {'remaining_percent': 100-used, 'resets_at': w.get('resetsAt'),
                                         'window_minutes': w.get('windowDurationMins'), 'reached_type': s.get('rateLimitReachedType')}
    return out


def delta(snapshot, baseline):
    if not snapshot or not baseline:
        return tokens()
    try:
        return tokens({k: snapshot[k]-baseline[k] if snapshot.get(k) is not None and baseline.get(k) is not None else None for k in CAMEL.values()})
    except ValueError:
        return tokens()


def stats(turns):
    successful = [t for t in turns if t['status'] == 'completed']
    result = metrics(turns)
    result['attempts'] = len(turns)
    result['round_trips'] = len(successful)
    result['successful_tokens'] = metrics(successful)['tokens']
    total = result['tokens']['total_tokens']; good = result['successful_tokens']['total_tokens']
    result['average_tokens_all'] = total/len(turns) if total is not None and turns else None
    result['average_tokens_success'] = good/len(successful) if good is not None and successful else None
    i = result['tokens']['input_tokens']; c = result['tokens']['cached_input_tokens']
    result['cache_ratio'] = c/i if i and c is not None else None
    times = sorted(t['response_seconds'] for t in successful if t['response_seconds'] is not None)
    result['median_response_seconds'] = statistics.median(times) if times else None
    result['p95_response_seconds'] = times[math.ceil(.95*len(times))-1] if times else None
    result['json_valid_rate'] = sum(not t['response_issues'] for t in successful)/len(successful) if successful else None
    result['error_rate'] = (len(turns)-len(successful))/len(turns) if turns else None
    return result


def report(directory, session):
    records = [read_json(p) for p in sorted((directory/'journal').glob('*.json'))]
    turns = []; windows = {}; checkpoints = []
    for r in records:
        if r['event'] == 'turn':
            turns.append(r)
        for key, q in r.get('quotas', {}).items():
            w = windows.setdefault(key, {'previous': None, 'reset': None, 'start': None, 'epoch': 0, 'seen': []})
            n = q['remaining_percent']; reset = q.get('resets_at')
            if w['previous'] is not None and (n > w['previous'] or (reset is not None and w['reset'] is not None and reset != w['reset'])):
                w.update(start=None, epoch=w['epoch']+1, seen=[])
            if w['start'] is None and n == 100:
                w['start'] = len(turns)
            if w['start'] is not None:
                for target in (100, 75, 50, 25, 0):
                    if n <= target and target not in w['seen']:
                        m = stats(turns[w['start']:]); spent = 100-n
                        checkpoints.append({'bucket': key, 'epoch': w['epoch'], 'threshold_percent': target, 'observed_percent': n,
                                            'timestamp': r['timestamp'], 'quota_consumed_percent': spent,
                                            'observed_round_trips_per_percent': m['round_trips']/spent if spent else None, **m})
                        w['seen'].append(target)
            w.update(previous=n, reset=reset)
    result = {'session_id': session['session_id'], 'mock':session.get('mock'), 'overall': stats(turns), 'checkpoints': checkpoints, 'windows': windows,
              'trend': [{'turn': t['turn_id'], 'tokens': t['tokens'], 'compacted': t['compacted'], 'history_context_window': t.get('model_context_window')} for t in turns]}
    write_json(directory/'summary.json', result)
    # JSONL is an atomic projection of committed per-event files, so no partial append or duplicate on restart.
    tmp = directory/'events.jsonl.tmp'
    with tmp.open('w', encoding='utf-8', newline='\n') as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False)+'\n')
        f.flush(); os.fsync(f.fileno())
    tmp.replace(directory/'events.jsonl')
    return result


class Bench:
    def __init__(self, directory, cfg, rpc):
        self.d, self.cfg, self.rpc = directory, cfg, rpc
        self.j = directory/'journal'
        self.current = None; self.quota_updates = []; self.latest = {}; self.quota_error = None
        self.stream_callback=None; self.stream_items={}
        self.fast=bool(cfg.get('fast_chat',False))
        self.answer_callback=None
        self.last_body_context = None
        self.reaction = None
        self.last_turn=None
        self.journal_count=0
        self.turn_count=0
        self.quota_checked_at=None
        self.quota_allowed=None
        self.quota_snapshot={}
        self.setup_phases={}
        self.manage_sidebar_title=bool(cfg.get('chat_titles'))
        self.rpc.handler = self.event

    def commit(self, row):
        if not self.journal_count:self.j.mkdir(exist_ok=True)
        row.update(timestamp=row.get('timestamp', now()), session_id=self.s['session_id'], mock=self.s.get('mock'), external_session_id=self.s['external_session_id'])
        if self.fast:
            self.journal_count+=1
            write_json(self.j/f'{self.journal_count:08d}.json',row)
            with (self.d/'events.jsonl').open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(row,ensure_ascii=False)+'\n')
            if row['event']=='turn':
                self.last_turn=row
                self.turn_count+=1
            return None
        files = list(self.j.glob('*.json'))
        write_json(self.j/f'{len(files)+1:08d}.json', row)
        return report(self.d, self.s)

    def event(self, msg):
        method = msg['method']; p = msg.get('params', {})
        if method=='account/updated':
            self.quota_checked_at=None
            return
        if method == 'account/rateLimits/updated':
            q = quotas(p); self.latest.update(q); self.quota_updates.append({'timestamp': now(), 'quotas': q})
            if self.fast:self.quota_snapshot.update(q)
            return
        t = self.current
        if not t or p.get('threadId') != self.s['external_session_id']:
            return
        if p.get('turnId') and t.get('external_turn_id') and p['turnId'] != t['external_turn_id']:
            return
        if p.get('turnId') and not t.get('external_turn_id'):
            t['external_turn_id'] = p['turnId']
        if method == 'thread/tokenUsage/updated':
            u = p['tokenUsage']; t['usage_snapshot'] = tokens({v: u['total'].get(k) for k,v in CAMEL.items()}); t['model_context_window'] = u.get('modelContextWindow')
        elif method == 'item/agentMessage/delta' and p.get('delta'):
            if t['first_response_seconds'] is None:t['first_response_seconds'] = time.monotonic()-self.started
            key=p.get('itemId','default'); self.stream_items[key]=self.stream_items.get(key,'')+p['delta']
            part=partial_response(self.stream_items[key])
            if self.reaction:
                part = read_reaction(part, *self.reaction, partial=True)
            if part.get('text'):
                if t.get('first_text_seconds') is None:t['first_text_seconds']=time.monotonic()-self.started
                if self.stream_callback:self.stream_callback(key,part)
        elif method in ('item/started', 'item/completed'):
            item = p.get('item', {}); kind = item.get('type')
            if kind == 'agentMessage' and method == 'item/completed':
                t['messages'].append(item.get('text', ''))
            elif kind == 'contextCompaction':
                t['compacted'] = True
            elif kind not in ('agentMessage', 'userMessage', 'reasoning', 'plan', None):
                if kind not in t['tool_types']: t['tool_types'].append(kind)
        elif method == 'thread/compacted': t['compacted'] = True
        elif method == 'model/rerouted':
            t['reroutes'].append({k:p.get(k) for k in ('fromModel','toModel','reason')}); t['actual_model'] = p.get('toModel')
        elif method == 'error': t['errors'].append(p); t['retry_observed'] = t['retry_observed'] or bool(p.get('willRetry'))
        elif method == 'turn/completed':
            turn = p['turn']; t['external_turn_id'] = turn['id']; t['status'] = turn['status']; t['terminal_error'] = turn.get('error'); t['response_seconds'] = time.monotonic()-self.started
        if method in ('thread/tokenUsage/updated','turn/completed','model/rerouted','error'):
            write_json(self.d/'pending-live.json', t)

    def refresh_quota(self, timeout=180):
        try:
            data = self.rpc.call('account/rateLimits/read',timeout=timeout); q = quotas(data); self.latest.update(q); self.quota_error = None
            if self.fast:
                self.quota_snapshot=q.copy(); self.quota_allowed=data.get('ordinaryUsageAllowed'); self.quota_checked_at=time.monotonic()
            return q, data.get('ordinaryUsageAllowed')
        except (RuntimeError, queue.Empty) as exc:
            self.quota_checked_at=None
            self.quota_error = str(exc); return {}, None

    def connection_info(self, initialized=False, timeout=180):
        """Read connection metadata without opening a thread or reading the character."""
        stage=time.monotonic()
        if not initialized:
            self.rpc.call('initialize', {'clientInfo': {'name':'apets_bench','title':'PuchiTomo','version':'0.2.0'}},timeout=timeout)
            self.rpc.send({'method':'initialized','params':{}})
            self.setup_phases['initialize_s']=time.monotonic()-stage
        stage=time.monotonic()
        account = self.rpc.call('account/read', {'refreshToken':False},timeout=timeout).get('account') or {}
        self.setup_phases['account_read_s']=time.monotonic()-stage; stage=time.monotonic()
        if account.get('type') != 'chatgpt': raise RuntimeError('公式のChatGPTログインが必要です。APIキー利用は拒否します。')
        catalog = []; cursor = None
        while True:
            result = self.rpc.call('model/list', {'includeHidden':False, **({'cursor':cursor} if cursor else {})},timeout=timeout); catalog.extend(result['data']); cursor = result.get('nextCursor')
            if not cursor: break
        self.setup_phases['model_list_s']=time.monotonic()-stage
        available = [m for m in catalog if not m.get('hidden')]
        return account, available

    def preconnect(self):
        info=self.connection_info(timeout=5)
        stage=time.monotonic()
        self.refresh_quota(timeout=5)
        self.setup_phases['quota_read_s']=time.monotonic()-stage
        return info

    def quota_fresh(self):
        return self.fast and self.quota_checked_at is not None and time.monotonic()-self.quota_checked_at<10

    def setup(self, initialized=False, prepared=None):
        if prepared is not None:
            while not self.rpc.q.empty():self.rpc.receive(timeout=0)
        if prepared is not None and self.quota_fresh():
            account,available=prepared
        else:
            account,available=self.connection_info(initialized or prepared is not None)
        for m in available: print(m['model'], [e['reasoningEffort'] for e in m.get('supportedReasoningEfforts',[])])
        path = self.d/'session.json'
        if path.exists():
            self.s = read_json(path)
            if self.s.get('origin') != 'live_v02' or self.s.get('mock') != self.cfg.get('_mock',False): raise RuntimeError('別方式の保存先です')
            if self.s['account_plan'] != account.get('planType'): raise RuntimeError('プラン変更を検出しました。「新しいチャット」を開いてください。')
            for key in ('context_mode','output_mode'):
                if self.s[key] != self.cfg[key]: raise RuntimeError(f'条件変更: {key}')
            model, effort = self.s['model'], self.s['effort']
            if self.cfg.get('model') not in (None,'auto',model): raise RuntimeError('モデル変更時は「新しいチャット」を開いてください。')
            if self.cfg.get('effort') not in (None,'auto-min',effort): raise RuntimeError('effort変更時は別の保存先を使用してください')
        else:
            model = self.cfg.get('model') or 'auto'
            if model=='auto': model=choose_model(available)['model']
            chosen = next((m for m in available if m['model']==model), None)
            if not chosen: raise ValueError('利用可能モデルを選択してください')
            effort = self.cfg.get('effort','auto-min')
            if effort=='auto-min':
                levels=[e['reasoningEffort'] for e in chosen['supportedReasoningEfforts'] if e.get('reasoningEffort') in EFFORTS]
                effort='low' if 'low' in levels else min(levels,key=EFFORTS.index)
        chosen = next((m for m in available if m['model']==model), None)
        if not chosen or effort not in [e['reasoningEffort'] for e in chosen.get('supportedReasoningEfforts',[])]: raise ValueError('前回のモデルを利用できません。「新しいチャット」を開いてください。')
        if prepared is not None and self.quota_fresh() and self.quota_snapshot:
            q,allowed=self.quota_snapshot.copy(),self.quota_allowed
        else:
            stage=time.monotonic(); q, allowed = self.refresh_quota()
            self.setup_phases['quota_read_s']=time.monotonic()-stage
        if allowed is False or any(v['remaining_percent']==0 for v in q.values()): raise RuntimeError('利用枠到達。開始しません')
        if not path.exists() and (not q or (not any(v['remaining_percent']==100 for v in q.values()) and not self.cfg.get('allow_partial_start',False))) and not self.cfg.get('allow_unverified_quota',False): raise RuntimeError('利用枠の開始条件を確認できません')
        workspace = self.d/'model-workspace'; workspace.mkdir(exist_ok=True)
        params = {'model':model,'cwd':str(workspace),'approvalPolicy':'never','sandbox':'workspace-write' if self.cfg['output_mode']=='codex_file' else 'read-only'}
        stage=time.monotonic()
        if path.exists():
            thread_id=self.s['external_session_id']
            unarchive_attempted=False
            writer_retries=0
            while True:
                try:
                    resumed=self.rpc.call('thread/resume', {**params,'threadId':thread_id,'excludeTurns':True})
                    break
                except RPCError as exc:
                    message=str(exc).lower()
                    if 'is archived' in message and not unarchive_attempted:
                        # The user may have archived this chat manually in Codex.
                        unarchive_attempted=True
                        self.rpc.call('thread/unarchive',{'threadId':thread_id},timeout=15)
                        continue
                    if 'already has an active writer' not in message:raise
                    if writer_retries>=2:raise RuntimeError('以前の会話を別のCodex接続が使用中です。旧PuchiTomoや該当チャットを閉じてから、設定のシステムで「会話を再接続」を選んでください。') from exc
                    writer_retries+=1
                    time.sleep(1.5*writer_retries)
            if self.s.pop('apets_archived',None) is not None:
                write_json(path,self.s)
            if self.manage_sidebar_title:
                current_name=(resumed.get('thread') or {}).get('name') or ''
                character_name=self.s['character'].get('character_name','マスコット')
                generated_names=('', self.s.get('sidebar_title'), f'PuchiTomo · {character_name}')
                if current_name not in generated_names and not current_name.startswith('以下の人格・会話規則を維持して会話してください'):
                    self.manage_sidebar_title=False  # Respect a name set in Codex.
        else:
            result = self.rpc.call('thread/start', {**params,'ephemeral':False})
            c = read_json(Path(self.cfg.get('character',ROOT/'character.json'))); context = Path(self.cfg.get('context',ROOT/'context.txt')).read_text(encoding='utf-8-sig')
            fixed = json.dumps(c,ensure_ascii=False,indent=2)+'\n'+context
            self.s = {'origin':'live_v02','mock':self.cfg.get('_mock',False),'session_id':str(uuid.uuid4()),'external_session_id':result['thread']['id'],'account_plan':account.get('planType'),'surface':'codex_appserver','model':model,'effort':effort,'context_mode':self.cfg['context_mode'],'output_mode':self.cfg['output_mode'],'character':c,'context':context,'fixed_context_sha256':digest([c,context]),'fixed_chars':len(fixed),'fixed_estimated_tokens':(len(fixed)+1)//2,'fixed_estimation_method':'chars/2 ceil'}
            write_json(path,self.s)
        self.setup_phases['thread_setup_s']=time.monotonic()-stage
        if self.fast:
            records=[read_json(p) for p in sorted(self.j.glob('*.json'))]
            self.journal_count=len(records)
            turns=[r for r in records if r['event']=='turn']
            self.turn_count=len(turns); self.last_turn=turns[-1] if turns else None
            report(self.d,self.s)
        pending = self.d/'pending-live.json'
        if pending.exists():
            t = read_json(pending)
            if not any(read_json(p).get('attempt_id')==t['attempt_id'] for p in self.j.glob('*.json')):
                t.update(status='interrupted_unknown',tokens=tokens(),response_issues=['interrupted'],response_seconds=None,compacted=t.get('compacted'),quotas={})
                self.commit(t)
            pending.unlink()
        q, allowed = (q,allowed) if self.fast else self.refresh_quota()
        self.commit({'event':'quota','quotas':q,'quota_error':self.quota_error,'external_usage_possible':True})
        self.quota_updates.clear()
        self.workspace=workspace
        if self.fast:write_json(self.d/'setup-timing.json',self.setup_phases)

    def update_sidebar_title(self, topic):
        character=self.s['character'].get('character_name') or 'マスコット'
        character=' '.join(character.split())[:32]
        name=f'{character}：{topic}' if topic else character
        if self.s.get('sidebar_title')==name:
            return
        try:
            self.rpc.call('thread/name/set',{'threadId':self.s['external_session_id'],'name':name},timeout=2)
        except (RuntimeError,queue.Empty,OSError) as exc:
            print(f'チャット名を設定できませんでした: {exc}',flush=True)
            return
        self.s['sidebar_title']=name
        self.s['sidebar_title_has_topic']=bool(topic)
        write_json(self.d/'session.json',self.s)

    def turn(self, text, warmup=False, *, next_greeting=False, poses=None, levels=None, submitted_at=None):
        preparation_started=time.monotonic()
        if self.fast:
            while not self.rpc.q.empty():self.rpc.receive(timeout=0)
        reused_quota=self.quota_fresh()
        if reused_quota:
            pre,allowed=self.quota_snapshot.copy(),self.quota_allowed
        else:
            pre, allowed = self.refresh_quota()
            self.commit({'event':'quota','quotas':pre,'quota_error':self.quota_error,'external_usage_possible':True})
        quota_pre_seconds=time.monotonic()-preparation_started
        if allowed is False or any(v['remaining_percent']==0 for v in pre.values()) or (not pre and not self.cfg.get('allow_unverified_quota',False)):
            print('利用枠到達または確認不能。終了します。'); return False
        if self.fast:prior=[self.last_turn] if self.last_turn else []
        else:
            prior = [read_json(p) for p in sorted(self.j.glob('*.json'))]; prior = [r for r in prior if r['event']=='turn']
        baseline = prior[-1].get('usage_snapshot') if prior and prior[-1]['status'] not in ('interrupted_unknown','transport_error') else (tokens({k:0 for k in CAMEL.values()}) if not prior and not self.s.get('context_inherited') else None)
        n = (self.turn_count if self.fast else len(prior))+1
        needs_title=(self.manage_sidebar_title and not warmup and not self.s.get('sidebar_title_has_topic'))
        title_pending=needs_title and not self.s.get('sidebar_title')
        make_topic=bool(self.cfg.get('chat_titles') and not warmup and (n<=3 or title_pending)
                        and self.s['output_mode']=='python_save' and not self.cfg.get('diagnostic_no_schema'))
        make_line=next_greeting and not warmup and self.s['output_mode']=='python_save' and not self.cfg.get('diagnostic_no_schema')
        extras=(['topic'] if make_topic else [])+(['next_greeting'] if make_line else [])
        character = self.s['character']
        english=self.cfg.get('language')=='en'
        compact = poses is not None and self.fast and self.s['output_mode']=='python_save' and not self.cfg.get('diagnostic_no_schema')
        self.reaction = None
        rules = None
        if compact:
            fields = ['text']
            character = dict(character, motions=['idle', *(key for key in KEYS if key in poses)])
            self.reaction = character, direct_request(text)
            rules = body_context(character, poses, levels, english)
            attached = self.last_body_context is None or self.s['context_mode']=='every_turn'
            prompt = ''
            if attached:
                # First chat, reconnect or compaction. Leave legacy control rules out.
                profile = {k:v for k,v in character.items() if k not in (
                    'json_rules','response_example','emotions','motions','emotion_rules','motion_rules')}
                prompt = json.dumps(profile,ensure_ascii=False) + '\n' + self.s['context'] + '\n'
            if attached or self.last_body_context != rules:
                prompt += rules + '\n'
            prompt += ('User:\n' if prompt else '') + text
        else:
            fields = ['emotion','text','motion']
            prompt,attached=make_prompt(self.s,text,n,extras,fields=fields)
            prompt += '\n雑談だけ行う。検索・コマンド・ファイル読込等は不要。' if self.s['output_mode']=='python_save' else '\n指定の返答JSONファイルの作成以外のツールは不要。'
            if self.fast:prompt+=' JSONの順序は'+'、'.join([*fields,*extras])+'。'
        if english:
            if not compact:prompt+=' Reply in conversational English, including all user-facing fields. This overrides any language or suffix in the character profile. Preserve personality and JSON keys.'
            if make_topic and not compact:prompt+=' topic is an English chat title (up to 48 characters), empty for greetings.'
            if make_line:prompt+=' next_greeting is one short English follow-up for public playback at next launch (max 70 characters). No greetings, names, quotes, commands, numbers, sensitive or personal information. Leave empty for greetings, unsafe or unclear topics. Keep it out of text.'
        if not english and not compact:prompt+=' ユーザー向けの返答は自然な日本語。以前の言語指定よりこの指示を優先。'
        if make_topic and not english and not compact:
            prompt+=' topicは今の会話の具体的な主題を表す15文字程度の日本語タイトル。挨拶しかないときは空文字。'
        if make_line and not english:
            prompt+=(' next_greetingは次回起動時に挨拶の直後に人前で読み上げる一言。今回の話題を一つだけ、'
                     'キャラの口調で自然な日本語の短い一文にする。例「また紅茶の話をしようね。」'
                     '24文字以内。挨拶、日時、個人情報、固有名、秘密、数字、発言の引用、命令は含めない。'
                     '繊細な話、挨拶だけ、話題がないとき、安全に言えないときは空文字。textには混ぜない。')
        t = {'event':'turn','attempt_id':str(uuid.uuid4()),'turn_id':n,'external_turn_id':None,'surface':self.s['surface'],'account_plan':self.s['account_plan'],'model':self.s['model'],'actual_model':None,'effort':self.s['effort'],'context_mode':self.s['context_mode'],'output_mode':self.s['output_mode'],'context_attached':attached,'input':text,'submitted_prompt':prompt,'messages':[],'status':'pending','usage_snapshot':None,'first_response_seconds':None,'response_seconds':None,'json_save_seconds':None,'tool_types':[],'compacted':False,'reroutes':[],'errors':[],'retry_observed':False,'terminal_error':None,'external_usage_possible':True}
        t['first_text_seconds']=None; self.stream_items={}
        if warmup:t['warmup']=True
        t['timestamp']=now(); pending=self.d/'pending-live.json'; write_json(pending,t); self.current=t; self.quota_updates.clear(); self.started=time.monotonic()
        self.rpc.trace('turn_begin',local_turn=n,warmup=warmup)
        params={'threadId':self.s['external_session_id'],'input':[{'type':'text','text':prompt,'text_elements':[]}],'model':self.s['model'],'effort':self.s['effort'],'clientUserMessageId':t['attempt_id']}
        if self.s['output_mode']=='python_save' and not self.cfg.get('diagnostic_no_schema'):
            c=character
            params['outputSchema']={'type':'object','additionalProperties':False,'required':['emotion','motion','text'],'properties':{'emotion':{'type':'string','enum':c['emotions']},'motion':{'type':'string','enum':c['motions']},'text':{'type':'string','minLength':1,'maxLength':c['max_text_chars']}}}
            if self.fast:
                schema=params['outputSchema']
                schema['required']=fields.copy()
                schema['properties']={key:schema['properties'][key] for key in schema['required']}
                if compact:
                    schema['properties']['text']['maxLength'] += 8  # [EA][MB] before spoken text
            if make_topic:
                schema=params['outputSchema']
                schema['required'].append('topic')
                schema['properties']['topic']={'type':'string','maxLength':48}
                if compact:
                    schema['properties']['topic']['description'] = (
                        'Short English chat title. Empty for greetings.' if english else
                        '会話の具体的な主題を表す15文字程度の日本語タイトル。挨拶だけなら空文字。')
            if make_line:
                schema=params['outputSchema']
                schema['required'].append('next_greeting')
                schema['properties']['next_greeting']={'type':'string','maxLength':70 if english else 24}
        t['preparation_seconds']=time.monotonic()-preparation_started
        if submitted_at is not None:
            t['submit_to_turn_seconds']=self.started-submitted_at
        t['pre_quota_seconds']=quota_pre_seconds
        t['pre_quota_reused']=reused_quota
        transport_failed=False
        try:
            result=self.rpc.call('turn/start',params); t['external_turn_id']=result['turn']['id']
            t['turn_start_ack_seconds']=time.monotonic()-self.started
            while t['status']=='pending': self.rpc.receive()
        except (KeyboardInterrupt, RuntimeError, queue.Empty, OSError) as exc:
            t['status']='transport_error'; t['errors'].append(str(exc) or 'interrupted'); transport_failed=True
            if t['external_turn_id']:
                try: self.rpc.send({'id':999999,'method':'turn/interrupt','params':{'threadId':self.s['external_session_id'],'turnId':t['external_turn_id']}})
                except OSError: pass
        if submitted_at is not None and t['first_text_seconds'] is not None:
            t['submit_to_first_text_seconds']=t['submit_to_turn_seconds']+t['first_text_seconds']
        t['tokens']=delta(t['usage_snapshot'],baseline) if not transport_failed else tokens()
        raw=t['messages'][-1] if t['messages'] else ''
        if self.s['output_mode']=='codex_file':
            generated=self.workspace/f'apets-response-{n:04d}.json'
            raw=generated.read_text(encoding='utf-8-sig') if generated.is_file() and not generated.is_symlink() and generated.resolve().parent==self.workspace.resolve() else ''
        t['response_raw']=raw
        if compact or make_topic or make_line:
            try:
                parsed=json.loads(raw)
                if isinstance(parsed,dict):
                    if make_line:
                        from greeting import short_line
                        t['next_greeting']=short_line(parsed.pop('next_greeting',''),english)
                    topic=parsed.pop('topic',None) if make_topic else None
                    if isinstance(topic,str) and topic.strip():t['chat_topic']=' '.join(topic.split())[:48]
                    if compact:
                        parsed = read_reaction(parsed, *self.reaction)
                    raw=json.dumps(parsed,ensure_ascii=False)
            except ValueError:pass
        t['response'],t['response_issues']=validate_response(raw,character); t['json_valid']=not t['response_issues']; t['tool_used']=bool(t['tool_types']); t['emotion']=(t['response'] or {}).get('emotion'); t['motion']=(t['response'] or {}).get('motion')
        write_json(self.d/'responses'/f'{n:04d}.json',t['response'] if t['response'] is not None else {'invalid_response_raw':raw}); t['json_save_seconds']=time.monotonic()-self.started
        self.last_body_context = rules if t['status']=='completed' and t['json_valid'] and not t['compacted'] else None
        self.reaction = None
        if self.fast and self.answer_callback and t['status']=='completed' and not t['response_issues']:
            self.answer_callback(t['response'])
        post_started=time.monotonic()
        post, allowed = ({},None) if transport_failed else self.refresh_quota()
        t['post_quota_seconds']=time.monotonic()-post_started
        t['quota_notifications']=self.quota_updates[:]; t['quotas']=post or (self.quota_updates[-1]['quotas'] if self.quota_updates else {}); t['quota_error']=self.quota_error
        t['started_at']=t['timestamp']; t['timestamp']=now()
        self.current=None; result=self.commit(t); pending.unlink()
        if needs_title and not transport_failed:
            topic=t.get('chat_topic') if t['status']=='completed' and t['json_valid'] else None
            self.update_sidebar_title(topic)
        if self.fast:
            if self.turn_count%25==0:report(self.d,self.s)
            print(f'累計: {self.turn_count} 往復 / 枠: {t["quotas"]}')
        else:print(raw or '(応答なし)'); print('累計:',result['overall']['round_trips'],'往復 /',result['overall']['tokens']['total_tokens'],'tokens / 枠:',t['quotas'])
        reached = any(v['remaining_percent']==0 for v in t['quotas'].values()) or any(v['remaining_percent']==0 for obs in t['quota_notifications'] for v in obs['quotas'].values())
        return not transport_failed and allowed is not False and not reached and (bool(t['quotas']) or self.cfg.get('allow_unverified_quota',False))


def main():
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'): stream.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(); parser.add_argument('--config',default='live-config.json'); parser.add_argument('--mock',action='store_true'); args=parser.parse_args()
    cfg=read_json(args.config); cfg['_mock']=args.mock; d=Path(cfg['directory']).resolve(); d.mkdir(parents=True,exist_ok=True)
    with Lock(d):
        if args.mock:
            command=[sys.executable,'-X','utf8','-m','apets_bench.mock_server']
        else:
            configured=cfg.get('codex_command','codex')
            executable=shutil.which(configured)
            if executable is None:
                raise SystemExit('Codex CLI が見つかりません。VSCodeを開き直して codex --version を確認するか、live-config.json の codex_command に Get-Command codex の Source を指定してください。')
            command=[executable,'app-server','--listen','stdio://']
        try:
            rpc=RPC(command)
        except OSError as exc:
            raise SystemExit(f'Codex CLI の起動に失敗しました: {command[0]} ({exc})') from exc
        try:
            bench=Bench(d,cfg,rpc); bench.setup()
            while True:
                try: text=input('あなた > ').strip()
                except (EOFError,KeyboardInterrupt): break
                if text in ('/quit','/exit'): break
                if text and not bench.turn(text): break
        finally: rpc.close()


if __name__=='__main__':
    main()
