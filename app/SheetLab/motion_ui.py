"""Attach and tune an optional Motion sheet without changing the regular atlas."""
import time
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QTransform
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from language import tr
from .assemble import MOODS, as_image, read
from .motion import TITLES, UNIT, fit_motion, head_top

PROMPT = tr(
    '添付の通常シートの左上と同じキャラクターで、追加ポーズ用の透過PNGを1枚作成。'
    '横長2816×1408、正方形4列×2行。マスの境界線、文字、背景、床、影、チェック柄は不要。'
    '髪、衣装、体格、色、向き、線の太さを維持。各素材はマスに収め、はみ出さない。'
    '上段左から①頭だけ（顎まで。目・眉・口は描かず、髪・耳・頬・頭の装飾を残す。首と肩なし）、'
    '②説明（両手のひらを上に広げる）、③指差し、④考える（片手を顎の下へ）。'
    '下段左から⑤万歳（両手を広いV字に上げる）、⑥驚き、⑦落胆、⑧腕組み。'
    '②〜⑧は頭なし、首から靴底まで。全て同じ縮尺。首を中央、靴底をマス下端の少し上に揃える。'
    '長髪の場合は後ろ髪を①にまとめ、顎の輪郭をはっきり描く。体には髪を重複させない。'
    '頭は後で重ねるので手が顔に隠れない配置に。通常姿勢の追加は不要。',
    'Create one transparent 2816×1408 PNG of the character in the top-left of the attached regular sheet. '
    'Use four columns and two rows of equal squares. No borders, labels, background, shadows or checkerboard. '
    'Match the hairstyle, clothes, proportions, palette, line weight and direction. Keep each part inside its cell. '
    'Top row from left: head only down to the chin (no eyes, brows, mouth, neck or shoulders, retain hair, ears, cheek tint and accessories), '
    'explain with palms open, point, think with one hand below chin. '
    'Bottom row: celebrate with arms in a wide V, shock, disappointed, arms crossed. '
    'Cells 2–8 are headless bodies from neck to shoes, same scale, neck centered and feet near the bottom. '
    'For long hair keep all hair in cell 1 and draw a distinct chin outline. Do not duplicate hair on bodies. '
    'Keep hands clear of the head area. Omit the neutral pose.')


def button(text, callback):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(callback)
    return b


class MotionEditor(QDialog):
    def __init__(self, lab):
        super().__init__(lab)
        self.setWindowTitle(tr('キャラクター作成  ·  ポーズ', 'Character creator  ·  Motion'))
        self.setAcceptDrops(True)
        self.base = lab.sheet.renderer
        self.original = self.draft = lab.sheet.motion
        room = lab.screen().availableGeometry()
        self.resize(min(930, room.width()-36), min(675, room.height()-70))
        self.setStyleSheet('QDialog { background:#fffaf7 } QScrollArea { border:0 }'
                           'QScrollArea QWidget#controls { background:#f7f0ed; border-radius:10px }'
                           'QPushButton#primary { background:#8b3956; color:white; font-weight:bold }')
        root = QVBoxLayout(self)
        intro = QLabel(tr(
            '追加シートをここにドロップ（4列 × 2行）。通常姿勢と表情は元のシートを使います。',
            'Drop an optional 4 × 2 sheet here. The original supplies the neutral pose and expressions.'))
        intro.setWordWrap(True)
        root.addWidget(intro)
        tools = QHBoxLayout()
        root.addLayout(tools)
        tools.addWidget(button(tr('シートを選ぶ', 'Choose sheet'), self.browse))
        tools.addWidget(button(tr('生成プロンプトをコピー', 'Copy prompt'), self.copy_prompt))
        tools.addStretch()
        self.remove = button(tr('シートを外す', 'Detach sheet'), self.detach)
        tools.addWidget(self.remove)
        main = QHBoxLayout()
        root.addLayout(main, 1)
        left = QVBoxLayout()
        main.addLayout(left, 1)
        bar = QHBoxLayout()
        left.addLayout(bar)
        self.pose, self.mood = QComboBox(), QComboBox()
        self.pose.addItems(TITLES)
        self.mood.addItems(MOODS[:6])
        for text, item in ((tr('ポーズ', 'Pose'), self.pose), (tr('表情', 'Expression'), self.mood)):
            bar.addWidget(QLabel(text))
            bar.addWidget(item, 1)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(270, 245)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.preview.setStyleSheet('background:#fff9f6;border:1px solid #e9d9df;border-radius:12px')
        left.addWidget(self.preview, 1)
        tests = QHBoxLayout()
        left.addLayout(tests)
        self.auto = QCheckBox(tr('動作テスト', 'Animate'))
        self.blink = QCheckBox(tr('閉じ目', 'Blink'))
        self.talk = QCheckBox(tr('開き口', 'Talk'))
        self.flip = QCheckBox(tr('左右反転', 'Mirror'))
        for widget in (self.auto, self.blink, self.talk, self.flip):
            tests.addWidget(widget)
            widget.toggled.connect(self.paint_frame)
        scroll = QScrollArea()
        scroll.setFixedWidth(310)
        scroll.setWidgetResizable(True)
        main.addWidget(scroll)
        pane = QWidget()
        pane.setObjectName('controls')
        scroll.setWidget(pane)
        side = QVBoxLayout(pane)
        legend = QLabel(tr('上段　頭・説明・指差し・考える\n下段　万歳・驚き・落胆・腕組み',
                            'Top   Head / Explain / Point / Think\nBottom   Celebrate / Shock / Disappointed / Arms crossed'))
        legend.setWordWrap(True)
        side.addWidget(legend)
        self.shared = QWidget()
        common = QFormLayout(self.shared)
        common.setContentsMargins(0, 4, 0, 4)
        common.addRow(QLabel(tr('追加ポーズ共通', 'All extra poses')))
        self.hair = QCheckBox(tr('長髪を体の後ろに描く', 'Draw long hair behind body'))
        self.hair.toggled.connect(lambda value: self.set_shared(rear_hair=value))
        common.addRow(self.hair)
        self.chin_y = QDoubleSpinBox()
        self.chin_y.setDecimals(1)
        self.chin_y.setKeyboardTracking(False)
        self.chin_y.setToolTip(tr('髪の先ではなく、頭のマス上端から顎までの位置（704換算）。全ポーズの頭の大きさも連動します。',
                                  'Chin height from the top of the head tile (704 units). Rescales all heads.'))
        self.chin_y.valueChanged.connect(self.move_chin)
        common.addRow(tr('顎の位置 Y', 'Chin Y'), self.chin_y)
        self.hide_rear = QCheckBox(tr('通常の背面装飾を隠す', 'Hide neutral rear layer'))
        self.hide_rear.setToolTip(tr('尻尾などが体にも描かれていて二重になるときに使います。',
                                     'Use for tails or other props already on the bodies.'))
        self.hide_rear.toggled.connect(lambda value: self.set_shared(hide_rear=value))
        common.addRow(self.hide_rear)
        common.addRow(button(tr('共通設定を元に戻す', 'Reset shared settings'), self.reset_shared))
        side.addWidget(self.shared)
        self.panel = QWidget()
        side.addWidget(self.panel)
        form = QFormLayout(self.panel)
        form.setContentsMargins(0, 4, 0, 4)
        self.enabled = QCheckBox(tr('このポーズを使う', 'Enable this pose'))
        form.addRow(self.enabled)
        self.fields = {}
        for key, label, low, high, factor, suffix in [
            ('x', tr('頭の位置 X', 'Head X'), -704, 1408, 1, ''),
            ('y', tr('頭の位置 Y', 'Head Y'), -704, 1408, 1, ''),
            ('angle', tr('首の傾き', 'Tilt'), -60, 60, 1, '°'),
            ('head', tr('頭の大きさ', 'Head size'), 10, 300, 100, ' %'),
            ('body', tr('体の大きさ', 'Body size'), 10, 300, 100, ' %'),
            ('body_x', tr('体の基準 X', 'Body pivot X'), -704, 1408, 1, ''),
            ('face_x', tr('表情の移動 X', 'Features X'), -704, 1408, 1, ''),
            ('face_y', tr('表情の移動 Y', 'Features Y'), -704, 1408, 1, ''),
            ('face_size', tr('表情の大きさ', 'Feature size'), 25, 300, 1, ' %')]:
            spin = QDoubleSpinBox()
            spin.setRange(low, high)
            spin.setDecimals(1)
            spin.setSuffix(suffix)
            spin.setKeyboardTracking(False)
            form.addRow(label, spin)
            self.fields[key] = (spin, factor)
            spin.valueChanged.connect(lambda value, k=key, f=factor: self.change(**{k: value/f}))
        form.addRow(button(tr('このポーズを元に戻す', 'Reset pose'), self.reset_pose))
        side.addStretch()
        self.status = QLabel()
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        footer = QHBoxLayout()
        root.addLayout(footer)
        footer.addStretch()
        apply = button(tr('適用', 'Apply'), self.accept)
        apply.setObjectName('primary')
        footer.addWidget(apply)
        footer.addWidget(button(tr('キャンセル', 'Cancel'), self.reject))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.paint_frame)
        self.auto.toggled.connect(self.animate)
        self.mood.currentIndexChanged.connect(self.paint_frame)
        self.pose.currentIndexChanged.connect(self.select)
        self.enabled.toggled.connect(lambda value: self.change(enabled=value))
        self.sync()

    def sync(self):
        self.pose.setEnabled(bool(self.draft))
        self.remove.setEnabled(bool(self.draft))
        self.pose.blockSignals(True)
        self.pose.setCurrentIndex(1 if self.draft else 0)
        self.pose.blockSignals(False)
        self.sync_shared()
        self.status.setText(tr('適用後、作成画面で保存すると1枚のPNGにまとまります。',
                               'Apply, then save in the creator to keep everything in one PNG.'))
        if self.draft and (self.draft.rear_hair or self.draft.hide_rear):
            self.status.setText(tr('追加ポーズ共通の設定を確認してください。顎の位置と背面装飾は変更できます。',
                                   'Check the shared settings for the chin and rear layer before applying.'))
        self.select()

    def sync_shared(self):
        self.shared.setVisible(bool(self.draft))
        if not self.draft:
            return
        for widget, checked in ((self.hair, self.draft.rear_hair),
                                (self.hide_rear, self.draft.hide_rear)):
            widget.blockSignals(True)
            widget.setChecked(checked)
            widget.blockSignals(False)
        self.hide_rear.setEnabled(self.base.has_back)
        self.chin_y.blockSignals(True)
        self.chin_y.setRange(min(self.draft.chin[1], head_top(self.draft.atlas)+80), UNIT)
        self.chin_y.setValue(self.draft.chin[1])
        self.chin_y.blockSignals(False)

    def set_shared(self, **changes):
        self.draft = replace(self.draft, **changes)
        self.compose()

    def move_chin(self, y):
        self.draft = self.draft.move_chin(y)
        self.select()

    def reset_shared(self):
        self.draft = replace(self.draft.move_chin(self.original.chin[1]),
                             rear_hair=self.original.rear_hair, hide_rear=self.original.hide_rear)
        self.sync_shared()
        self.select()

    def select(self):
        i = self.pose.currentIndex()
        self.panel.setVisible(bool(i))
        if i:
            p = self.draft.poses[i-1]
            self.enabled.blockSignals(True)
            self.enabled.setChecked(p.enabled)
            self.enabled.blockSignals(False)
            for key, (spin, factor) in self.fields.items():
                spin.blockSignals(True)
                spin.setValue(getattr(p, key)*factor)
                spin.blockSignals(False)
        self.compose()

    def change(self, **changes):
        i = self.pose.currentIndex()
        if i:
            self.draft = self.draft.update(i, **changes)
            self.compose()

    def reset_pose(self):
        i = self.pose.currentIndex()
        original = self.original.move_chin(self.draft.chin[1])
        self.draft = self.draft.update(i, **vars(original.poses[i-1]))
        self.select()

    def compose(self):
        i = self.pose.currentIndex()
        self.parts = self.draft.update(i, enabled=True).compose(self.base, i) if i else self.base
        self.paint_frame()

    def paint_frame(self):
        t = time.monotonic() if self.auto.isChecked() else None
        blink = self.blink.isChecked() or (t is not None and t % 2.5 < .14)
        talk = self.talk.isChecked() or (t is not None and t % 2.1 < 1.55 and t % .34 < .19)
        pix = self.parts.render(self.parts.emotions[self.mood.currentIndex()], talk, blink, seconds=t)
        if self.flip.isChecked():
            pix = pix.transformed(QTransform().scale(-1, 1))
        size = max(1, min(self.preview.width(), self.preview.height())-12)
        self.preview.setPixmap(pix.scaledToWidth(size, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'parts'):
            self.paint_frame()

    def animate(self, checked):
        if checked:
            self.timer.start(50)
        else:
            self.timer.stop()

    def copy_prompt(self):
        QApplication.clipboard().setText(PROMPT)
        self.status.setText(tr('コピーしました。Geminiに通常シートを添付して貼り付けてください。',
                               'Copied. Attach your regular sheet in Gemini and paste the prompt.'))

    def detach(self):
        self.original = self.draft = None
        self.sync()

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('追加ポーズ', 'Motion'), '', 'Images (*.png *.jpg *.jpeg *.webp)')
        if path:
            self.load(path)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
            self.load(urls[0].toLocalFile())

    def load(self, path):
        try:
            a, meta, _ = read(path)
            if meta is not None:
                raise ValueError(tr('追加ポーズの元画像を指定してください。', 'Choose the raw Motion sheet.'))
            new = fit_motion(as_image(a), self.base)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc)[:160])
            return
        self.original = self.draft = new
        self.sync()
