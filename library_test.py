"""Exercise registration editing against disposable copies of the bundled characters."""
from pathlib import Path
import json
import shutil
import sys
import tempfile

from PySide6.QtWidgets import QApplication, QMessageBox

sys.path.insert(0, str(Path('app').resolve()))
import language
language.LANG = 'ja'  # app/config.json ships with the Japanese roster selected
from character_assets import CharacterArt, list_presets
from SheetLab.sheetlab import Lab
from SheetLab.library import Library
from SheetLab.motion import read_motion

app = QApplication([])
with tempfile.TemporaryDirectory(dir=Path('review')) as folder:
    base = Path(folder).resolve()
    shutil.copytree('app/characters', base/'characters')
    for file in ['config.json', 'character_assets.py', 'assets/roster.json']:
        (base/file).parent.mkdir(exist_ok=True)
        shutil.copyfile(Path('app')/file, base/file)
    cfg = json.loads((base/'config.json').read_text('utf-8-sig'))
    original = list_presets(base)
    active = cfg['active_character']
    pid = next(k for k in original if k != active)
    lab = Lab(base=base)
    def library_for(key):
        dialog = Library(lab)
        dialog.items.setCurrentRow(dialog.ids.index(key))
        return dialog
    editor = library_for(active)
    assert not editor.action.isEnabled() and editor.edit.isEnabled()
    editor.edit.click()
    assert lab.sheet and lab.name.isReadOnly()
    before = CharacterArt(base, cfg)
    source = base/cfg['sprite']
    old_bytes = source.read_bytes()
    level = (lab.sheet.breath + 1) % 6
    lab.change_breath(level)
    QMessageBox.question = lambda *args: QMessageBox.StandardButton.No
    lab.export.click()
    assert lab.dirty and source.read_bytes() == old_bytes
    QMessageBox.question = lambda *args: QMessageBox.StandardButton.Yes
    lab.export.click()
    assert not lab.dirty, lab.notice.text()
    assert before.artwork_changed() and CharacterArt(base, cfg).parts.breath == level
    assert source.with_suffix('.previous.png').read_bytes() == old_bytes
    editor = library_for(pid)
    editor.edit.click()
    assert len(lab.edits) == 2 and lab.sheet
    lab.before_edit()
    lab.sheet.motion = read_motion(Path('app/assets/motion-example.png'))
    lab.record()
    lab.export.click()
    assert not lab.dirty, lab.notice.text()
    edited = base/original[pid]['config']['sprite']
    assert read_motion(edited) and list_presets(base) == original
    lab.files.setCurrentIndex(0)
    assert lab.sheet.breath == level
    editor = library_for(pid)
    QMessageBox.question = lambda *args: QMessageBox.StandardButton.No
    editor.action.click()
    assert pid in list_presets(base) and len(lab.edits) == 2
    QMessageBox.question = lambda *args: QMessageBox.StandardButton.Yes
    editor.action.click()
    assert pid not in list_presets(base) and pid in list_presets(base, removed=True)
    assert len(lab.edits) == 1 and lab.sheet.breath == level
    editor.tabs.setCurrentIndex(1)
    assert editor.ids == [pid]
    editor.action.click()
    assert list_presets(base) == original and read_motion(edited)
    editor = library_for(pid)
    editor.edit.click()
    assert lab.sheet.motion
    lab.change_breath((lab.sheet.breath + 1) % 6)
    edited.touch()
    lab.export.click()
    assert lab.dirty and read_motion(edited)
    lab.remove_sheet()
    assert lab.index == 0 and lab.sheet.breath == level
    lab.remove_sheet()
    assert not lab.edits and not lab.paths
    print('PASS edit, active character, cancel, PNG backup, Motion, remove, restore and stale edit')
