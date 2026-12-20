"""Offline regression tests for the optional Motion editor, portable PNG and frame renderer."""
import json
from pathlib import Path
import sys
import tempfile
import wave

from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel

sys.path.insert(0, str(Path('app').resolve()))
from character_assets import CharacterArt, create_preset
from render_scene import Scene
from SheetLab.assemble import Sheet
from SheetLab.motion import CHUNK, read_motion
from SheetLab.motion_ui import MotionEditor
from SheetLab.sheetlab import Lab

app = QApplication([])
sample = Path('app/assets/motion-example.png')
lab = Lab()
lab.add_sheets([sample])
pack = lab.sheet.motion
assert pack.available() == tuple(range(8))
original = lab.sheet.renderer.render('natural').toImage()


def edit():
    dialog = app.activeModalWidget()
    assert isinstance(dialog, MotionEditor)
    dialog.pose.setCurrentIndex(2)
    dialog.mood.setCurrentIndex(3)
    dialog.fields['angle'][0].setValue(-7)
    dialog.enabled.setChecked(False)
    dialog.accept()


QTimer.singleShot(0, edit)
lab.edit_motion()
assert lab.dirty and 2 not in lab.sheet.motion.available()
lab.step()
assert not lab.dirty and lab.sheet.motion is pack
lab.step(True)
assert lab.sheet.motion.poses[1].angle == -7
with tempfile.TemporaryDirectory(dir=Path('review')) as folder:
    root = Path(folder).resolve()
    new = root/'new.png'
    lab.sheet.save(new)
    reopened = Sheet(new)
    assert reopened.motion.poses == lab.sheet.motion.poses
    assert reopened.renderer.render('natural').toImage() == original
    reopened.motion = None
    plain = root/'plain.png'
    reopened.save(plain)
    assert read_motion(plain) is None
    assert CharacterArt(root, {'sprite': 'plain.png'}).motion is None
    detached = MotionEditor(lab)
    detached.detach()
    detached.load(plain)
    assert detached.draft is None
    assert pack.atlas.save(str(root/'poses.png'))
    detached.load(root/'poses.png')
    assert len(detached.draft.poses) == 7
    detached.reject()
    assert lab.sheet.motion.poses[1].angle == -7
    # A damaged extension must not destroy the base artwork.
    broken = bytearray(new.read_bytes())
    broken[broken.rindex(CHUNK)+10] ^= 1
    (root/'broken.png').write_bytes(broken)
    assert CharacterArt(root, {'sprite': 'broken.png'}).motion is None

    record = create_preset(root, 'Example', str(sample.resolve()), {}, {}, {})
    art = CharacterArt(root, record['config'])
    label = QLabel()
    frames = set()
    for i in art.motion.available():
        art.set_pose(i)
        art.show(label, 'natural', 240)
        frame = label.pixmap().toImage()
        frames.add(bytes(frame.constBits()))
        assert art.parts.render('grabbed').toImage() == art.base_parts.grabbed.toImage()
        for mood in art.parts.emotions:
            states = set()
            for blink in (False, True):
                for talk in (False, True):
                    image = art.parts.render(mood, talk, blink, seconds=.45).toImage()
                    assert image.pixelColor(0, 0).alpha() == 0
                    states.add(bytes(image.constBits()))
            assert len(states) == 4, (mood, i)
    assert len(frames) == 8
    print('PASS editor, registration, fallback and 192 pose/expression/blink/mouth combinations')

    with wave.open(str(root/'talk.wav'), 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', ''))
        wav.writeframes(b'\0\0'*8000 + b'\xff\x30'*8000)
    cue = dict(character='a', motion='point', emotion='angry', start_ms=100, duration_ms=1000,
               size=320, audio='talk.wav', facing='right')
    scene = dict(width=640, height=320,
                 characters={'a':record['config']['sprite'], 'b':'plain.png'},
                 events=[cue, dict(character='b', x=320, size=320, duration_ms=1100)])
    path = root/'scene.json'
    path.write_text(json.dumps(scene))
    renderer = Scene(path)
    silent = renderer.render(250)
    speaking = renderer.render(850)
    assert renderer.render(850) == speaking
    assert renderer.render(1100) != speaking and renderer.render(0) != renderer.render(1100)
    del cue['audio']
    path.write_text(json.dumps(scene))
    muted = Scene(path)
    assert muted.render(250) == silent and muted.render(850) != speaking
    assert muted.render(850).copy(320, 0, 320, 320) == speaking.copy(320, 0, 320, 320)
    print('PASS timed multi-character PCM WAV, transparency, deterministic seeking and end time')
