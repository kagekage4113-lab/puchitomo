"""Exercise the real prompt, schema, streamed response and journal with a local transport."""
import json
from pathlib import Path
import queue
import sys
import tempfile

sys.path.insert(0, str(Path('app').resolve()))
from apets_bench.live import Bench
from apets_bench.poses import KEYS, direct_request


class LocalTransport:
    def __init__(self):
        self.q = queue.Queue()

    def trace(self, *args, **kwargs):
        pass

    def call(self, method, params=None, **kwargs):
        if method == 'thread/name/set':
            return {}
        if method == 'account/rateLimits/read':
            return dict(rateLimits={'primary': {'usedPercent': 5}}, ordinaryUsageAllowed=True)
        assert method == 'turn/start'
        self.prompt = params['input'][0]['text']
        self.schema = params['outputSchema']
        self.reply = {key: self.values[key] for key in self.schema['required']}
        assert 'emotion' not in self.reply and 'motion' not in self.reply
        return {'turn': {'id': 'turn'}}

    def receive(self):
        def notify(method, **kw):
            self.handler(dict(method=method, params=dict(threadId='thread', turnId='turn', **kw)))
        raw = json.dumps(self.reply, ensure_ascii=False)
        for chunk in raw:
            notify('item/agentMessage/delta', itemId='msg', delta=chunk)
        if getattr(self, 'compact', False):
            notify('thread/compacted')
            self.compact = False
        notify('item/completed', item={'type': 'agentMessage', 'text': raw})
        notify('turn/completed', turn=dict(id='turn', status='completed'))


profile = json.loads(next(Path('app/characters').glob('*/persona.json')).read_text('utf-8-sig'))
with tempfile.TemporaryDirectory() as directory:
    rpc = LocalTransport()
    bench = Bench(Path(directory), {'fast_chat': True}, rpc)
    bench.s = dict(character=profile, session_id='one', external_session_id='thread',
                   context_mode='first_turn', context='', output_mode='python_save',
                   surface='test', account_plan='test', model='test', effort='low', mock=True)
    answers, chunks = [], []
    bench.answer_callback = answers.append
    bench.stream_callback = lambda key, payload: chunks.append(payload)
    for message, available, mood, pose in [
            ('怒りながら万歳', KEYS, 'angry', 'celebrate'),
            ('指をさして', KEYS, 'natural', 'point'),
            ('怒った顔でバンザイして！', KEYS, 'angry', 'celebrate'),
            ('腕組みして', KEYS, 'natural', 'arms_crossed'),
            ('もう少し考え込んだ感じでお願い', KEYS, 'sad', 'think'),
            ('万歳しないで', KEYS, 'natural', 'idle'),
            ('指をさして', ('natural', 'think'), 'natural', 'idle'),
            ('万歳', ('natural',), 'natural', 'idle'),
            ('angrily raise both hands', KEYS, 'angry', 'celebrate')]:
        chunks.clear()
        bench.cfg['language'] = 'en' if message.isascii() else 'ja'
        prefix = '[ES][MT]' if mood=='sad' else ''
        rpc.values = dict(text=prefix+'OK!')
        assert bench.turn(message, poses=available)
        assert answers[-1] == dict(emotion=mood,motion=pose,text='OK!') and not bench.last_turn['response_issues']
        assert chunks and all(c['motion']==pose and c['emotion']==mood and 'OK!'.startswith(c['text']) for c in chunks)
        assert rpc.schema['required'] == ['text']
        if len(answers)==1:
            assert '[MP]=' in rpc.prompt and '[MB]=' in rpc.prompt
        elif len(answers)<=6:
            assert rpc.prompt==message, rpc.prompt
        if 'point' not in available:
            assert '[MP]=' not in rpc.prompt
        assert 'shrug' not in rpc.prompt
    for prefix, face, gesture in [('', 'natural','idle'),('[E-J]','joy','idle'),
                                  ('[MC]','natural','arms_crossed'),('[EA][MB]','angry','celebrate'),
                                  ('[EZ][MX]','natural','idle')]:
        rpc.values = dict(text=prefix+'Hello!')
        chunks.clear()
        assert bench.turn('hi', poses=KEYS)
        assert rpc.prompt=='hi' and answers[-1]==dict(emotion=face,motion=gesture,text='Hello!')
        assert chunks and all('Hello!'.startswith(c['text']) for c in chunks)
    rpc.values = dict(text='[EJ][MB]Hi')
    levels = dict(emotion='high',motion='low')
    assert bench.turn('hello',poses=('natural',),levels=levels)
    assert 'Faces (often' in rpc.prompt and 'No body gestures' in rpc.prompt
    assert answers[-1]==dict(emotion='joy',motion='idle',text='Hi')
    rpc.compact=True
    assert bench.turn('again',poses=('natural',),levels=levels) and rpc.prompt=='again'
    assert bench.turn('resume',poses=('natural',),levels=levels)
    assert profile['character_name'] in rpc.prompt
    assert bench.turn('change',poses=KEYS,levels=dict(emotion='low',motion='high'))
    assert 'Faces (rarely' in rpc.prompt and 'Poses (often' in rpc.prompt
    assert bench.turn('ok', poses=KEYS, levels=dict(emotion='low',motion='high')) and rpc.prompt=='ok'
    bench.cfg['chat_titles'] = True
    bench.s['sidebar_title'] = ''
    bench.manage_sidebar_title = True
    rpc.values = dict(text='[EJ]Yes!',topic='Planning a picnic')
    assert bench.turn('Picnic?',poses=KEYS,levels=dict(emotion='low',motion='high'))
    assert rpc.prompt=='Picnic?' and bench.last_turn['chat_topic']=='Planning a picnic'
    assert answers[-1]==dict(text='Yes!',emotion='joy',motion='idle')
    assert 'shrug' in profile['motions']
    for message in ('「万歳して」と言われた', '指をさしてはいけない', '腕組みって何？', 'do not point'):
        assert direct_request(message)[0] is None
    print('PASS optional cues, plain chat, independent levels, compaction, disabled motions, negations and streaming')


# Exercise the real conversation queue, replacing only its transport.
import threading
import time
from conversation import Conversation

class SetupTransport(LocalTransport):
    def __init__(self,fail=False):
        super().__init__()
        self.proc=self
        self.calls=[]
        self.values={'text':'[EJ]OK!'}
        self.ready=threading.Event()
        self.resume=threading.Event()
        self.fail=fail
        self.closed=False

    def poll(self):return 0 if self.closed else None
    def close(self):self.closed=True
    def send(self,msg):assert msg['method']=='initialized'

    def call(self,method,params=None,**kwargs):
        self.calls.append(method)
        if method=='initialize':return {}
        if method=='account/read':
            if self.fail:
                self.ready.set()
                assert self.resume.wait(5)
                raise RuntimeError('offline')
            return {'account':{'type':'chatgpt','planType':'test'}}
        if method=='model/list':
            return {'data':[dict(model='test',supportedReasoningEfforts=[{'reasoningEffort':'low'}])]}
        if method=='account/rateLimits/read':
            self.ready.set()
            assert self.resume.wait(5)
        if method=='thread/start':return dict(thread={'id':'thread'})
        if method=='thread/unsubscribe':return {}
        return super().call(method,params,**kwargs)


class TestConversation(Conversation):
    def open_connection(self,directory,cfg):
        self.rpc=transports.pop(0)
        return Bench(directory,cfg,self.rpc)


for scenario in ('cancel','ready','overlap','retry','expired','cold'):
    with tempfile.TemporaryDirectory() as directory:
        base=Path(directory)
        first=SetupTransport(fail=scenario=='retry')
        active=SetupTransport() if first.fail else first
        transports=[first]
        if first.fail:transports.append(active)
        worker=TestConversation(base,dict(mock=False,model='test',effort='low',directory='run',
                                          context_mode='initial_only'))
        try:
            if scenario!='cold':
                worker.preconnect()
                worker.preconnect()
                assert first.ready.wait(5) and not list(base.iterdir())
                assert all(m in ('initialize','account/read','model/list','account/rateLimits/read') for m in first.calls)
                if scenario in ('ready','expired'):
                    first.resume.set()
                    end=time.monotonic()+5
                    while worker.inflight and time.monotonic()<end:time.sleep(.005)
                    assert not worker.inflight and not list(base.iterdir())
                    if scenario=='expired':first.handler({'method':'account/updated'})
            if scenario!='cancel':
                (base/'character.json').write_text(json.dumps(profile),'utf-8')
                (base/'context.txt').write_text('character context','utf-8')
                worker.send('Hello',poses=KEYS)
                first.resume.set()
                active.resume.set()
                end=time.monotonic()+5
                while not worker.closing and not (worker.bench and worker.bench.last_turn) and time.monotonic()<end:
                    time.sleep(.01)
                assert worker.bench and worker.bench.last_turn,active.calls
                assert active.calls.count('turn/start')==active.calls.count('thread/start')==1
                assert active.calls.count('account/read')==(2 if scenario=='expired' else 1)
                assert active.calls.count('account/rateLimits/read')==(3 if scenario=='expired' else 2)
                assert 'character context' in active.prompt and active.prompt.endswith('Hello')
                assert worker.bench.last_turn['submit_to_first_text_seconds']>=0
        finally:
            first.resume.set()
            worker.close()
        assert not worker.thread.is_alive() and first.closed and active.closed
        if scenario=='cancel':assert not list(base.iterdir()) and 'thread/start' not in first.calls
        print('PASS preconnect',scenario)
