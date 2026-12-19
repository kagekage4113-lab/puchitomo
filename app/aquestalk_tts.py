"""Offline WAV generation with the private SofTalk installation under TTS/."""
import atexit
import io
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import wave


VOICES = {
    7: ('女性01', '女性02', '男性01', '男性02', 'ロボット', '中性', '機械', '特殊'),
    10: ('defo1', 'f1c', 'f3a', 'f4', 'rm', 'rm3', 'teto1', 'huskey', 'momo1',
         'nonbiri', 'm4b', 'm5', 'mf1', 'mf2', 'robo', 'rb2', 'rb3'),
    11: ('F1E', 'F2E', 'M1E'),
}
LIBRARIES = {7: 'AquesTalk', 10: 'AquesTalk2', 11: 'AquesTalk10'}
_lock = threading.Lock()
_worker = None
_expiry = None


def _stop_owned():
    global _worker, _expiry
    if _expiry:
        _expiry.cancel()
        _expiry = None
    if _worker is not None:
        if _worker.poll() is None:
            _worker.terminate()
        _worker.wait(timeout=3)
        _worker = None


def _expire():
    with _lock:
        if _expiry is threading.current_thread():
            _stop_owned()


def shutdown():
    with _lock:
        _stop_owned()


atexit.register(shutdown)


def _record(args, path):
    global _worker, _expiry
    if _expiry:
        _expiry.cancel()
        _expiry = None
    warm = _worker is not None and _worker.poll() is None
    if not warm:
        # SofTalk forwards commands to the first instance. Don't send chat
        # text to a copy that someone else started.
        tasklist = Path(os.environ['SystemRoot']) / 'System32' / 'tasklist.exe'
        listing = subprocess.check_output([str(tasklist), '/FI', 'IMAGENAME eq SofTalk.exe',
                                           '/FO', 'CSV', '/NH'], timeout=5,
                                          creationflags=subprocess.CREATE_NO_WINDOW)
        if b'"softalk.exe"' in listing.lower():
            raise RuntimeError('別のSofTalkが起動中です。終了してからもう一度お試しください。')
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    process = subprocess.Popen(args, cwd=Path(args[0]).parent, startupinfo=startup,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    if not warm:
        _worker = process
    deadline = time.monotonic() + 15
    try:
        while time.monotonic() < deadline:
            result = _read_complete(path)
            if result:
                if warm:
                    process.wait(timeout=3)
                # Never issue a global /close command. Retire only our own
                # hidden instance after a pause between spoken replies.
                _expiry = threading.Timer(45, _expire)
                _expiry.daemon = True
                _expiry.start()
                return result
            if _worker.poll() is not None:
                raise RuntimeError('SofTalkが録音前に終了しました。TTSの設定を確認してください。')
            time.sleep(.04)
        raise RuntimeError('SofTalkが時間内にWAVを出力できませんでした。')
    except Exception:
        if warm and process.poll() is None:
            process.terminate()
            process.wait(timeout=3)
        _stop_owned()
        raise


def choices():
    for lib, names in VOICES.items():
        for index, name in enumerate(names):
            yield f'{lib}-{index}', f'{LIBRARIES[lib]}　{name}'


def pitch_range(key):
    # SofTalk /O uses a different upper limit for AquesTalk10.
    return (1, 200 if key.startswith('11-') else 300)


def _settings(config):
    key = config.get('aq_voice', '7-0')
    if key not in dict(choices()):
        raise ValueError('AquesTalkの声を選び直してください。')
    library, voice = map(int, key.split('-'))
    speed = max(50, min(300, int(config.get('aq_speed', 100))))
    minimum, maximum = pitch_range(key)
    pitch = max(minimum, min(maximum, int(config.get('aq_pitch', 100))))
    return library, voice, speed, pitch


def _read_complete(path):
    try:
        data = path.read_bytes()
        if len(data) < 45 or int.from_bytes(data[4:8], 'little') + 8 > len(data):
            return None
        with wave.open(io.BytesIO(data), 'rb') as stream:
            count = stream.getnframes()
            rate = stream.getframerate()
            expected = count * stream.getsampwidth() * stream.getnchannels()
            if count and rate and len(stream.readframes(count)) == expected:
                return data, count / rate, rate
    except (OSError, EOFError, wave.Error):
        pass
    return None


def synthesize(config, text, emotion):
    from connections import softalk
    executable=softalk(config.get('aq_voice','7-0'))
    library, voice, speed, pitch = _settings(config)
    # The complete utterance is the final /W argument. No shell or user paths.
    speech = ' '.join(text.replace('\0', '').split()).replace('"', '”').replace('/', '／')
    if not speech:
        raise ValueError('読み上げ文が空です。')
    with _lock, tempfile.TemporaryDirectory(prefix='apets-voice-') as temp:
        path = Path(temp) / 'speech.wav'
        start = time.monotonic()
        args = [str(executable), '/X:1', f'/T:{library}', f'/U:{voice}',
                '/Q:3', f'/S:{speed}', f'/O:{pitch}', '/V:100', f'/R:{path}', '/W:' + speech]
        data, duration, rate = _record(args, path)
    return data, dict(engine='aquestalk', aq_voice=f'{library}-{voice}', aq_pitch=pitch, aq_speed=speed,
                      synthesis_seconds=round(time.monotonic()-start, 3),
                      duration_seconds=round(duration, 3), sample_rate=rate,
                      emotion=emotion, text_chars=len(text))
