"""Draw a transparent frame of a local, trusted JSON scene. No desktop session required."""
import argparse
from functools import lru_cache
import json
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from character_assets import CharacterArt
from face_motion import mouth_at, mouth_track
from SheetLab.motion import KEYS


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'Invalid {name}: {value}')
    return value


class Scene:
    """One reusable renderer per timeline. Coordinates denote the top-left of a square."""
    def __init__(self, path):
        path = Path(path)
        data = json.loads(path.read_text('utf-8-sig'))
        self.width = integer(data['width'], 1, 8192, 'width')
        self.height = integer(data['height'], 1, 8192, 'height')
        self.actors = {}
        actors = self.actors
        self.events = []
        tracks = {}
        for e in data['events']:
            name = e['character']
            if name not in self.actors:
                art = CharacterArt(path.parent, {'sprite': data['characters'][name]})
                if art.parts is None:
                    raise ValueError(f'{name} needs a saved parts sheet')
                self.actors[name] = art
            art = self.actors[name]
            pose = KEYS.index(e.get('motion', 'natural').replace('-', '_'))
            if pose and (not art.motion or pose not in art.motion.available()):
                raise ValueError(f'Unavailable motion for {name}: {KEYS[pose]}')
            mood = e.get('emotion', 'natural')
            if mood not in art.parts.emotions:
                raise ValueError(f'Invalid emotion: {mood}')
            facing = e.get('facing', 'original')
            if facing not in ('original', 'mirror', 'left', 'right'):
                raise ValueError(f'Invalid facing: {facing}')
            original = art.parts.facing if art.parts.facing != 'front' else 'left'
            flip = facing == 'mirror' or (facing in ('left', 'right') and facing != original)
            blink = e.get('blink', 'auto')
            if blink != 'auto' and type(blink) is not bool:
                raise ValueError('blink must be auto, true or false')
            audio = e.get('audio')
            if audio and audio not in tracks:
                track = mouth_track((path.parent / audio).read_bytes())
                if not track:
                    raise ValueError(f'Expected a nonempty PCM WAV: {audio}')
                tracks[audio] = track
            start = integer(e.get('start_ms', 0), 0, 2**53, 'start_ms')
            end = start + integer(e['duration_ms'], 1, 2**53, 'duration_ms')
            size = integer(e.get('size', art.parts.side), 1, 8192, 'size')
            x, y = (integer(e.get(k, 0), -8192, 8192, k) for k in ('x', 'y'))
            self.events.append((start, end, name, pose, mood, flip, blink, tracks.get(audio, ()), x, y, size))

        @lru_cache(maxsize=16)
        def parts(name, pose):
            art = actors[name]
            return art.motion.compose(art.parts, pose) if pose else art.parts
        self.parts = parts

    def render(self, ms):
        integer(ms, 0, 2**53, 'ms')
        frame = QImage(self.width, self.height, QImage.Format.Format_ARGB32_Premultiplied)
        if frame.isNull():
            raise MemoryError('Frame allocation failed')
        frame.fill(Qt.GlobalColor.transparent)
        painter = QPainter(frame)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            for start, end, name, pose, mood, flip, blink, track, x, y, size in self.events:
                if not start <= ms < end:
                    continue
                closed = (2200 <= ms % 3400 < 2330) if blink == 'auto' else blink
                pix = self.parts(name, pose).render(mood, mouth_at(track, ms-start), closed, seconds=ms/1000)
                painter.save()
                painter.translate(x + (size if flip else 0), y)
                if flip:
                    painter.scale(-1, 1)
                painter.drawPixmap(0, 0, size, size, pix)
                painter.restore()
        finally:
            painter.end()
        return frame


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', type=Path)
    parser.add_argument('ms', type=int)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != '.png':
        parser.error('Output must be a new .png file')
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication([])
    image = Scene(args.scene).render(args.ms)
    with args.output.open('xb') as f:
        from SheetLab.motion import png_bytes
        f.write(png_bytes(image))


if __name__ == '__main__':
    main()
