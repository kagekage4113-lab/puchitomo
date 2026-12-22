"""Offline regression tests for the optional Motion editor, portable PNG and frame renderer."""
import json
from pathlib import Path
import sys
import tempfile
import wave

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QLabel

sys.path.insert(0, str(Path('app').resolve()))
from character_assets import CharacterArt, create_preset
from render_scene import Scene
from SheetLab.assemble import Sheet
from SheetLab.motion import CHUNK, fit_motion, read_motion
from SheetLab.motion_ui import MotionEditor
from SheetLab.sheetlab import Lab
from SheetLab import unified
import numpy as np


def check_displaced_rows():
    # A generated 2:1 sheet whose standing figures occupy 60% of the height.
    s = 300
    atlas = np.zeros((2*s,4*s,4),np.uint8)
    for col in (0,1):
        atlas[20:360,col*s+100:col*s+180,3] = 255
    atlas[352:596,3*s+55:3*s+155,3] = 255
    for row,y in enumerate((410,485,555)):
        for col in range(2 if row==2 else 3):
            atlas[y:y+9,col*s+20:col*s+60,3] = 255
    original = atlas.copy()
    notes = []
    unified.normalize(atlas,notes,base_col=1)
    assert len(notes)==2
    assert np.array_equal(atlas[s:,3*s:],original[s:,3*s:])
    assert np.count_nonzero(atlas[s:,:3*s,3])==8*40*9
    for y in (350,450,550):
        assert atlas[y,30,3] and atlas[y,s+30,3]
    aligned = atlas.copy()
    unified.normalize(atlas,[],base_col=1)
    assert np.array_equal(atlas,aligned)
    original[410:419,s:2*s] = 0
    assert not unified.restore_detail_rows(original,363)


check_displaced_rows()

app = QApplication([])
sample = Path('app/assets/motion-example.png')
lab = Lab()
lab.add_sheets([sample])
pack = lab.sheet.motion
assert pack.available() == tuple(range(8))
original = lab.sheet.renderer.render('natural').toImage()
assert not pack.rear_hair and not pack.hide_rear
assert not fit_motion(pack.atlas, lab.sheet.renderer).rear_hair


def hair_fixture():
    # A face with a dark jaw outline, long hair and a raised arm beside it.
    atlas = QImage(2816, 1408, QImage.Format.Format_ARGB32_Premultiplied)
    atlas.fill(0)
    painter = QPainter(atlas)
    painter.fillRect(140, 60, 420, 595, QColor('brown'))
    painter.fillRect(200, 180, 300, 260, QColor('ivory'))
    painter.fillRect(280, 440, 140, 3, QColor('black'))
    for i in range(1, 8):
        x, y = i%4*704, i//4*704
        painter.fillRect(x+320, y+205, 70, 476, QColor('blue'))
        painter.fillRect(x+173, y+239, 326, 82, QColor('blue'))
    painter.end()
    return atlas


def check_long_hair(root):
    before = lab.sheet.motion
    hair = root/'hair.png'
    assert hair_fixture().save(str(hair))
    dialog = MotionEditor(lab)
    dialog.load(hair)
    draft = dialog.draft
    assert draft.rear_hair and 439 <= draft.chin[1] <= 445
    assert dialog.hair.isChecked()
    base = lab.sheet.renderer
    assert draft.compose(base, 0) is base
    frame = draft.compose(base, 1).head.toImage()
    assert frame.pixelColor(335, 303).name() == '#fffff0'  # face over neck
    assert frame.pixelColor(275, 351).name() == '#0000ff'  # arm over hair
    dialog.hair.click()
    assert dialog.draft.compose(base, 1).head.toImage().pixelColor(275, 351).name() == '#a52a2a'
    dialog.chin_y.setValue(470)
    assert all(p.head < old.head for p, old in zip(dialog.draft.poses, draft.poses))
    dialog.reset_shared()
    assert dialog.draft.chin == draft.chin and dialog.draft.rear_hair
    dialog.chin_y.setValue(445)
    dialog.reset_pose()
    updated = dialog.draft.update(2, angle=-5)
    dialog.reject()
    assert lab.sheet.motion is before
    sheet = Sheet(sample)
    sheet.motion = updated
    saved = root/'hair-saved.png'
    sheet.save(saved)
    opened = Sheet(saved)
    assert opened.motion.rear_hair and opened.motion.chin[1] == 445
    assert opened.motion.poses == updated.poses
    art = CharacterArt(root, {'sprite':saved.name})
    art.set_pose(2)
    assert art.parts.render('joy').toImage() == updated.compose(base, 2).render('joy').toImage()
    assert opened.render().toImage() == original
    # This optional layer must disappear in the timed renderer too.
    decorated = Sheet(sample).renderer
    decorated.accessory.fill(QColor('green'))
    decorated.has_back = True
    from dataclasses import replace
    hidden = replace(updated, hide_rear=True)
    assert hidden.compose(decorated, 0).has_back
    posed = hidden.compose(decorated, 1)
    assert not posed.has_back and posed.rear_box is None
    for seconds in (None, .42):
        assert posed.render('natural', seconds=seconds).toImage().pixelColor(0, 0).alpha() == 0
    sheet.motion = hidden
    sheet.save(saved)
    assert read_motion(saved).hide_rear
    print('PASS long hair, chin adjustment, occlusion, saved poses and legacy sheet')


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
    check_long_hair(root)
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
