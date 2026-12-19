from language import LANG
"""Register an already saved PuchiTomo PNG, preserving the original file."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QLabel,QLineEdit,
    QComboBox,QDialogButtonBox,QMessageBox)
from apets_bench.core import read_json
from character_assets import CharacterArt,SLOTS,create_preset,stop_movie,resolve


def expression_choices(config,art):
    names=(('Natural','Joy','Angry','Sad','Surprise','Confused','Sleepy','Grabbed')
           if config.get('language',LANG)=='en' else ('通常','喜','怒','哀','驚','困惑','眠','つままれ'))
    # The older eight-frame format still has a real confused frame.
    return [(key,name) for key,name in zip(SLOTS,names)
            if key!='confused' or key not in art.parts_keys]


class CharacterCreator(QDialog):
    def __init__(self,base,sheet,name,parent):
        super().__init__(parent)
        self.base=base
        self.sheet=Path(sheet)
        self.created=None
        self.config=read_json(base/'config.json')
        self.art=CharacterArt(base,{'sprite':str(self.sheet)})
        self.en=self.config.get('language',LANG)=='en'
        self.setWindowTitle(self.tr_text('新しいキャラクターを登録','Register a new character'))
        self.resize(440,430)
        layout=QVBoxLayout(self)
        form=QFormLayout()
        layout.addLayout(form)
        self.name=QLineEdit(name)
        self.name.selectAll()
        form.addRow(self.tr_text('キャラクター名','Character name'),self.name)
        file=QLineEdit(self.sheet.name)
        file.setReadOnly(True)
        file.setToolTip(str(self.sheet))
        form.addRow(self.tr_text('ぷちとも用PNG','PuchiTomo PNG'),file)
        self.slot=QComboBox()
        for key,title in expression_choices(self.config,self.art):self.slot.addItem(title,key)
        form.addRow(self.tr_text('個別の表情','Expression'),self.slot)
        self.preview=QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview,1)
        self.slot.currentIndexChanged.connect(self.refresh)
        self.refresh(0)
        self.finished.connect(lambda:stop_movie(self.preview))
        layout.addWidget(QLabel(self.tr_text('キャンセルしても保存したPNGは残ります。','Cancel keeps the saved PNG.')))
        std=QDialogButtonBox.StandardButton
        buttons=QDialogButtonBox(std.Save|std.Cancel)
        buttons.button(std.Save).setText(self.tr_text('登録','Register'))
        buttons.button(std.Cancel).setText(self.tr_text('キャンセル','Cancel'))
        buttons.accepted.connect(self.register)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.initial_name=name
        self.name.setFocus()

    def tr_text(self,ja,en):
        return en if self.en else ja

    def refresh(self,index):
        self.art.show(self.preview,self.slot.itemData(index),232)

    def reject(self):
        if self.name.text()!=self.initial_name:
            box=QMessageBox(self)
            box.setWindowTitle(self.windowTitle())
            box.setText(self.tr_text('名前の変更を破棄して閉じますか？','Discard the name change?'))
            discard=box.addButton(self.tr_text('破棄して閉じる','Discard'),QMessageBox.ButtonRole.DestructiveRole)
            back=box.addButton(self.tr_text('編集に戻る','Keep editing'),QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(back)
            box.exec()
            if box.clickedButton()!=discard:return
        super().reject()

    def register(self):
        name=self.name.text().strip()
        if not name:
            self.name.setFocus()
            QMessageBox.warning(self,self.windowTitle(),self.tr_text('名前を入力してください。','Enter a name.'))
            return
        try:
            cfg=read_json(self.base/'config.json')
            template=read_json(resolve(self.base,cfg['conversation']['character']))
            self.created=create_preset(self.base,name,str(self.sheet),{},template,cfg)
        except (OSError,ValueError,KeyError) as exc:
            QMessageBox.warning(self,self.windowTitle(),str(exc))
            return
        self.accept()
