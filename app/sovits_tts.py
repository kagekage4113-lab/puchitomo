"""Openeko GPT-SoVITS v2Pro HTTP client and Qt audio playback."""
import io
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import wave
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QObject, Signal, QUrl, QBuffer, QIODevice, QTimer
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from face_motion import mouth_at, mouth_track

REFERENCES={
    'natural':('Natural.wav','星ナゲットは見た目がきれいですけど、保存がききません'),
    'joy':('Joy.wav','脅迫者さん、お誕生日、おめでとうございます！'),
    'angry':('Angry.wav','早めに片付けよう、世界が…'),
    'sorrow':('Sorrow.wav','あなたは、いつもそばにいてくれました'),
}
EMOTIONS={'sad':'sorrow','sleepy':'natural','confused':'natural','surprise':'joy','wink':'joy'}


def synthesize(config,text,emotion):
    if config.get('engine') == 'kokoro':
        from kokoro_tts import synthesize as speak
        return speak(config,text,emotion)
    if config.get('engine') == 'aquestalk':
        from aquestalk_tts import synthesize as aq_synthesize
        return aq_synthesize(config, text, emotion)
    from local_tts import detect_engine,local_address
    engine=detect_engine(config,probe=True) if config.get('engine')=='local' else config.get('engine')
    if config.get('engine')=='local':config={**config,'voicevox_url':local_address(config),'url':local_address(config)}
    if engine=='voicevox':
        from voicevox_tts import synthesize as vv_synthesize
        import connections
        startup_error=connections.wait_voicevox(config)
        try:return vv_synthesize(config,text,emotion)
        except RuntimeError as exc:
            if startup_error:
                raise RuntimeError(startup_error+' 文字で会話できます。') from exc
            raise
    if not config.get('reference_dir'):raise ValueError('GPT-SoVITSの参照音声フォルダーを設定してください')
    base=Path(config['reference_dir'])
    key=EMOTIONS.get(emotion,emotion)
    if key not in REFERENCES:key='natural'
    name,prompt=REFERENCES[key]
    reference=(base/name).resolve()
    if not reference.is_file():raise FileNotFoundError(f'参照音声がありません: {reference}')
    text=re.sub(r'\[[^\]]*\]','',text).strip()
    if not text:raise ValueError('読み上げ文が空です')
    # Keep the same request format as Amadeus/api.py; do not change the loaded model.
    url=config.get('url','http://127.0.0.1:9880')
    parsed=urllib.parse.urlparse(url)
    if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost','::1'):
        raise ValueError('TTSの接続先はローカルHTTPにしてください')
    params={'refer_wav_path':str(reference),'prompt_text':prompt,'prompt_language':'ja','text':text,'text_language':'ja'}
    start=time.perf_counter()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url.rstrip('/')+'/?'+urllib.parse.urlencode(params),timeout=float(config.get('timeout_seconds',60))) as resp:
            data=resp.read(20*1024*1024+1)
    except Exception as exc:
        raise RuntimeError(f'GPT-SoVITSへ接続できません（9880の音声サーバーを確認）: {exc}') from exc
    secs=time.perf_counter()-start
    if len(data)>20*1024*1024:raise ValueError('音声データが大きすぎます')
    if not data.startswith(b'RIFF') or data[8:12]!=b'WAVE':raise ValueError('GPT-SoVITSがWAV音声を返しませんでした')
    with wave.open(io.BytesIO(data),'rb') as wav:
        rate=wav.getframerate(); duration=wav.getnframes()/rate
        if duration<=0:raise ValueError('空の音声を受信しました')
    return data,{'engine':'gpt_sovits','synthesis_seconds':round(secs,3),'duration_seconds':round(duration,3),'sample_rate':rate,'reference_emotion':key,'emotion':emotion,'text_chars':len(text)}


class SoVITSPlayer(QObject):
    state_changed=Signal(str)
    failed=Signal(str)
    completed=Signal(object)
    segment_started=Signal(str,object)
    mouth_changed = Signal(bool)
    ready=Signal(int,object,object,object)
    generation_error=Signal(int,str)

    def __init__(self,base,config,parent=None):
        super().__init__(parent)
        self.cfg=dict(config); self.base=base
        if self.cfg.get('reference_dir'):
            ref=Path(self.cfg['reference_dir'])
            self.cfg['reference_dir']=str(ref if ref.is_absolute() else (base/ref).resolve())
        self.audio=QAudioOutput(self); self.audio.setVolume(float(self.cfg.get('volume',.8)))
        self.player=QMediaPlayer(self); self.player.setAudioOutput(self.audio)
        self.player.mediaStatusChanged.connect(self.on_media_status)
        self.player.errorOccurred.connect(self.on_error)
        self.player.playbackStateChanged.connect(self.on_playback)
        self._mouth_track = ()
        self._mouth_open = False
        self._mouth_timer = QTimer(self)
        self._mouth_timer.setInterval(25)
        self._mouth_timer.timeout.connect(self.update_mouth)
        self.ready.connect(self.on_ready); self.generation_error.connect(self.on_generation_error)
        self.serial=0; self.pending=False; self.metrics=None; self.audio_buffer=None; self.play_started=None; self.clearing=False
        self.started=None; self.serial_lock=threading.Lock()
        self.prepared_voice=None
        self.last_playback_end=None
        self.jobs=deque(); self.audio_queue=deque(); self.generating=False; self.input_done=False; self.current_text=''; self.segment_count=0

    def prepare_voice(self):
        if self.cfg.get('engine') not in ('local','voicevox') or self.prepared_voice==self.cfg:return
        from connections import prepare_voicevox
        self.prepared_voice=dict(self.cfg)
        prepare_voicevox(self.prepared_voice)

    def say(self,text,emotion):
        self.begin_stream(); self.enqueue(text,emotion); self.finish_stream()

    def begin_stream(self,started=None):
        self.stop(); self.pending=True; self.started=started or time.perf_counter(); self.state_changed.emit('generating')

    def enqueue(self,text,emotion):
        if not self.pending or self.input_done or not text.strip():return
        self.segment_count+=1; self.jobs.append((text,emotion,self.segment_count)); self.pump_generation()

    def finish_stream(self):
        if not self.pending:return
        self.input_done=True; self.maybe_done()

    def pump_generation(self):
        if not self.pending or self.generating or not self.jobs:return
        job=self.jobs.popleft(); text,emotion,index=job; serial=self.serial; self.generating=True
        def work():
            try:
                with self.serial_lock:
                    if serial!=self.serial:return
                    data,metrics=synthesize(self.cfg,text,emotion)
                metrics['segment_index']=index; metrics['text']=text
                if serial==self.serial:self.ready.emit(serial,job,data,metrics)
            except Exception as exc:
                if serial==self.serial:
                    try:self.generation_error.emit(serial,str(exc))
                    except RuntimeError:pass  # Preview object may already have been closed.
        threading.Thread(target=work,daemon=True).start()

    def on_ready(self,serial,job,data,metrics):
        if serial!=self.serial or not self.pending:return
        self.generating=False; self.audio_queue.append((job,data,metrics)); self.pump_generation(); self.pump_playback()

    def pump_playback(self):
        if not self.pending or self.metrics is not None or not self.audio_queue:return
        job,data,metrics=self.audio_queue.popleft(); self.current_text=job[0]
        self.metrics=metrics
        try:
            # Like Amadeus' Japanese TTS path, retain the WAV bytes only in memory.
            # The buffer remains open until the media backend releases its source.
            self.set_mouth_open(False)
            self._mouth_track = mouth_track(data)
            self.audio_buffer=QBuffer(self)
            self.audio_buffer.setData(data)
            if not self.audio_buffer.open(QIODevice.OpenModeFlag.ReadOnly):raise RuntimeError('音声バッファを開けません')
            self.player.setSourceDevice(self.audio_buffer,QUrl('memory:/speech.wav'))
            if self.pending and self.metrics is not None:self.player.play()
        except Exception as exc:self.on_generation_error(self.serial,str(exc))

    def set_mouth_open(self, opened):
        if opened != self._mouth_open:
            self._mouth_open = opened
            self.mouth_changed.emit(opened)

    def update_mouth(self):
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.set_mouth_open(playing and mouth_at(self._mouth_track, self.player.position()))

    def on_playback(self,state):
        if state == QMediaPlayer.PlaybackState.PlayingState and self._mouth_track:
            self._mouth_timer.start()
            self.update_mouth()
        else:
            self._mouth_timer.stop()
            self.set_mouth_open(False)
        if self.pending and self.metrics is not None and state==QMediaPlayer.PlaybackState.PlayingState and self.play_started is None:
            self.play_started=time.perf_counter()
            self.metrics['speech_start_seconds']=round(self.play_started-self.started,3)
            self.metrics['segment_gap_seconds']=round(self.play_started-self.last_playback_end,3) if self.last_playback_end is not None else None
            self.state_changed.emit('speaking'); self.segment_started.emit(self.current_text,dict(self.metrics))

    def on_media_status(self, status):
        if not (self.pending and self.metrics is not None and status == QMediaPlayer.MediaStatus.EndOfMedia):
            return
        self._mouth_timer.stop()
        self.set_mouth_open(False)
        metrics = self.metrics
        ended_at = time.perf_counter()
        # The backend can still change state while delivering EndOfMedia.
        # Start the next WAV after the notification has returned.
        QTimer.singleShot(0, lambda: self.finish_playback(metrics, ended_at))

    def finish_playback(self, metrics, ended_at):
        if not self.pending or self.metrics is not metrics:
            return
        self.last_playback_end = ended_at
        result = dict(metrics)
        result['playback_seconds'] = round(ended_at - self.play_started, 3) if self.play_started else None
        result['timestamp'] = datetime.now(timezone.utc).isoformat()
        self.clear_current()
        self.completed.emit(result)
        self.pump_playback()
        try:
            log = self.base / 'runs' / 'tts-events.jsonl'
            log.parent.mkdir(exist_ok=True)
            with log.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(result, ensure_ascii=False) + '\n')
        except OSError:
            self.failed.emit('TTS計測ログを保存できません')
        self.maybe_done()
        if self.pending and self.metrics is None:
            self.state_changed.emit('generating')

    def on_error(self,error,message):
        if self.pending and not self.clearing:self.on_generation_error(self.serial,message or str(error))

    def on_generation_error(self,serial,message):
        if serial!=self.serial or not self.pending:return
        self.stop(); self.failed.emit(message)

    def clear_current(self):
        self._mouth_track = ()
        self._mouth_timer.stop()
        self.set_mouth_open(False)
        self.metrics=None; self.play_started=None; self.current_text=''
        self.clearing=True
        try:
            self.player.stop(); self.player.setSource(QUrl())
            if self.audio_buffer:
                self.audio_buffer.close(); self.audio_buffer.setData(b''); self.audio_buffer.deleteLater(); self.audio_buffer=None
        finally:self.clearing=False

    def maybe_done(self):
        if self.pending and self.input_done and not self.jobs and not self.generating and not self.audio_queue and self.metrics is None:self.stop()

    def stop(self):
        was=self.pending; self.pending=False; self.serial+=1
        self.jobs.clear(); self.audio_queue.clear(); self.generating=False; self.input_done=False; self.segment_count=0
        self.last_playback_end=None
        self.clear_current()
        if was:self.state_changed.emit('ready')
