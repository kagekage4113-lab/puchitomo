"""Optional 4 x 2 pose atlas. All placement values use a 704-unit square."""
import copy
import json
import struct
import zlib
from dataclasses import asdict, dataclass, replace

import numpy as np
from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPixmap, QTransform

from language import tr

from apets_bench.poses import KEYS
TITLES = (tr('通常', 'Neutral'), tr('説明', 'Explain'), tr('指差し', 'Point'),
          tr('考える', 'Think'), tr('万歳', 'Celebrate'), tr('驚き', 'Shock'),
          tr('落胆', 'Disappointed'), tr('腕組み', 'Arms crossed'))
UNIT = 704
CHUNK = b'pmOT'  # ancillary, private, unsafe to copy after pixel edits
MAX_BYTES = 80 * 1024 * 1024
PNG = b'\x89PNG\r\n\x1a\n'
INVALID = tr('Motionの配置情報または画像が壊れています。', 'Invalid Motion layout or image.')


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    angle: float
    head: float
    body: float
    floor: float
    body_x: float = 365
    face_x: float = 0
    face_y: float = 0
    face_size: float = 100
    enabled: bool = True

    def __post_init__(self):
        for name, value in vars(self).items():
            if name == 'enabled':
                if type(value) is not bool:
                    raise ValueError(INVALID)
                continue
            lo, hi = {'angle': (-60, 60), 'head': (0.1, 3), 'body': (0.1, 3),
                      'face_size': (25, 300), 'floor': (1, UNIT)}.get(name, (-UNIT, UNIT*2))
            if type(value) not in (int, float) or not lo <= value <= hi:
                raise ValueError(INVALID)


@dataclass(frozen=True)
class Motion:
    atlas: QImage
    chin: tuple
    origin: tuple
    poses: tuple
    rear_hair: bool = False
    hide_rear: bool = False

    def __post_init__(self):
        if (type(self.rear_hair) is not bool or type(self.hide_rear) is not bool
                or len(self.poses) != 7 or len(self.chin) != 2 or len(self.origin) != 2
                or any(type(v) not in (float, int) or not 0 <= v <= UNIT
                       for v in self.chin + self.origin)):
            raise ValueError(INVALID)

    def __deepcopy__(self, memo):
        # The editor replaces complete immutable drafts. History shares the pixel data.
        return self

    def update(self, i, **changes):
        if not 1 <= i <= 7:
            raise IndexError(i)
        poses = list(self.poses)
        poses[i-1] = replace(poses[i-1], **changes)
        return replace(self, poses=tuple(poses))

    def available(self):
        return (0,) + tuple(i for i, p in enumerate(self.poses, 1) if p.enabled)

    def move_chin(self, y):
        """Keep the fitted crown height and each pose's custom scale."""
        top = head_top(self.atlas)
        ratio = max(1, self.chin[1]-top) / max(1, y-top)
        poses = tuple(replace(p, head=min(3, max(.1, p.head*ratio))) for p in self.poses)
        return replace(self, chin=(self.chin[0], y), poses=poses)

    def compose(self, base, index):
        """Build one posed PartsSheet on selection. Blink and speech reuse this base."""
        if not index:
            return base
        if index not in self.available():
            raise ValueError('Motion: ' + str(index))
        p = self.poses[index-1]
        side = base.side
        unit = side / UNIT
        tile = self.atlas.width() // 4
        result = copy.copy(base)
        result.head = QPixmap(side, side)
        result.head.fill(Qt.GlobalColor.transparent)
        if base.foreground is None:  # legacy split sheet, suppress original body
            result.body = QPixmap()
        if self.hide_rear:
            result.accessory = QPixmap()
            result.rear_box = None
            result.has_back = False
        anchor = QTransform()
        anchor.translate(p.x*unit, p.y*unit)
        anchor.rotate(p.angle)
        painter = QPainter(result.head)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            body = QRectF((352-p.body_x*p.body)*unit, (694-p.floor*p.body)*unit,
                          side*p.body, side*p.body)
            source = QRectF(index%4*tile, index//4*tile, tile, tile)
            if not self.rear_hair:
                painter.drawImage(body, self.atlas, source)
            painter.setTransform(anchor)
            painter.drawImage(QRectF(-self.chin[0]*p.head*unit, -self.chin[1]*p.head*unit,
                                     side*p.head, side*p.head), self.atlas, QRectF(0, 0, tile, tile))
            if self.rear_hair:
                # Paint the arms and torso over the hair, keeping the face in
                # front. The jaw mask rotates with the head, not the torso.
                r = max(1, (self.origin[1]-18)*.38*unit)
                face = QPainterPath()
                face.moveTo(-r, -2*side)
                face.lineTo(-r, -.55*r)
                face.quadTo(-.85*r, -.14*r, 0, 2*unit)
                face.quadTo(.85*r, -.14*r, r, -.55*r)
                face.lineTo(r, -2*side)
                face.closeSubpath()
                painter.resetTransform()
                outside = QPainterPath()
                outside.addRect(QRectF(result.head.rect()))
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setClipPath(outside.subtracted(anchor.map(face)))
                painter.drawImage(body, self.atlas, source)
        finally:
            painter.end()
        anchor.translate(p.face_x*unit, p.face_y*unit)
        scale = p.face_size/100
        anchor.scale(scale, scale)
        anchor.translate(-self.origin[0]*unit, -self.origin[1]*unit)
        result.face_transform = anchor
        result.ground = round(642*unit)
        result.margin = min(base.margin, max(0, round((352-max(p.body_x, UNIT-p.body_x)*p.body)*unit)))
        return result


def head_tile(atlas):
    tile = atlas.width() // 4
    return atlas.copy(0, 0, tile, tile).scaled(UNIT, UNIT).convertToFormat(QImage.Format.Format_RGBA8888)


def head_top(atlas):
    image = head_tile(atlas)
    alpha = np.frombuffer(image.constBits(), np.uint8).reshape(UNIT, UNIT, 4)[:, :, 3]
    rows = np.flatnonzero((alpha > 120).any(axis=1))
    return int(rows[0]) if rows.size else 0


def find_jaw(atlas, center, top, bottom, width):
    """Look for a light cheek ending in a dark contour with opaque hair below.

    Sample across the middle, away from ears, side locks and headsets.
    Sparse tails, a transparent neck or low contrast keep the legacy fit.
    """
    height = bottom-top
    if height < max(210, width*.98):
        return None
    image = head_tile(atlas)
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(UNIT, UNIT, 4)
    radius = max(4, round(width*.073))
    strip = pixels[:, max(0, center-radius):center+radius]
    light = strip[:, :, :3].mean(axis=2)
    solid = (strip[:, :, 3] > 120).mean(axis=1)
    rows = np.arange(top+round(height*.45), top+round(height*.84))
    above = light[rows-12]
    below = light[rows+18]
    dark = np.minimum.reduce([light[rows-i] for i in range(5)])
    score = np.median(above-dark, axis=1)
    good = ((np.median(above, axis=1)>150) & (np.median(above-below, axis=1)>25)
            & (np.minimum.reduce([solid[rows+i] for i in (-12, 0, 18, 32)])>.85))
    score[~good] = 0
    best = int(np.argmax(score))
    return int(rows[best]) if score[best] > 60 else None


def repeats_accessory(base, masks, poses):
    """Check for an already drawn rear prop (e.g. a tail) in most body tiles."""
    if not base.has_back or base.foreground is None:
        return False

    def silhouette(pix):
        image = pix.toImage().scaled(UNIT, UNIT).convertToFormat(QImage.Format.Format_Alpha8)
        return np.frombuffer(image.constBits(), np.uint8).reshape(UNIT, UNIT) > 120

    y, x = np.where(silhouette(base.accessory) & ~silhouette(base.head))
    if len(x) < 250:
        return False
    matches = 0
    for mask, p in zip(masks, poses):
        u = np.rint((x-352)/p.body + p.body_x).astype(int)
        v = np.rint((y-694)/p.body + p.floor).astype(int)
        valid = (u>=0) & (v>=0) & (u<UNIT) & (v<UNIT)
        if mask[v[valid], u[valid]].sum() > .7*len(x):
            matches += 1
    return matches >= 5


def fit_motion(atlas, base):
    """Estimate neck and foot anchors from the new sheet independently of its resolution."""
    q = atlas.scaled(4*UNIT, 2*UNIT).convertToFormat(QImage.Format.Format_Alpha8)
    a = np.frombuffer(q.constBits(), np.uint8).reshape(2, UNIT, 4, UNIT)
    masks = (a.transpose(0, 2, 1, 3).reshape(8, UNIT, UNIT) > 120)
    geometry = []
    for i, mask in enumerate(masks):
        ys, xs = np.where(mask)
        if not .035 < mask.mean() < .86 or np.ptp(ys) < 210:
            raise ValueError(tr(f'{i+1}マス目を確認してください。頭と体7つのシートが必要です。',
                                f'Check cell {i+1}. Use one head and seven bodies.'))
        geometry.append((int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())))
    left, right, top, bottom = geometry[0]
    middle = (left+right)//2
    center = np.where(masks[0, :, middle-30:middle+10])[0]
    chin = (round(middle-.036*(right-left)), int(center.max()) if center.size else bottom)
    jaw = find_jaw(atlas, chin[0], top, chin[1], right-left)
    if jaw is not None:
        chin = (round(middle-.05*(right-left)), jaw)
    mouth = base.details['mouth'][0][1]
    factor = UNIT/base.side
    origin = (max(0, min(UNIT, round((mouth.x()+mouth.width()/2)*factor))),
              max(1, min(UNIT-12, round((mouth.y()+mouth.height()/2)*factor+29))))
    necks = []
    for i, (_, _, _, foot) in enumerate(geometry[1:], 1):
        y, x = np.where(masks[i, :, 265:439])
        if not x.size or foot-y.min() < 200:
            raise ValueError(tr(f'{i+1}マス目の首と足が見つかりません。', f'Cannot locate neck and feet in cell {i+1}.'))
        neck = float(np.median(x[y < y.min()+18])) + 265
        necks.append((neck, foot, foot-int(y.min())))
    # Fit once across poses so a slouch never stretches the body back to full height.
    baseline = float(np.median([h for _, _, h in necks]))
    body = max(.1, min(1.8, (694-origin[1]+18)/baseline))
    head = max(.1, min(2, (origin[1]-18)/max(1, chin[1]-top)))
    poses = []
    for i, (neck, foot, height) in enumerate(necks, 1):
        cy = 694-height*body+22 + (8 if i == 6 else 0)
        poses.append(Pose(round(344+(neck-365)*body, 1), round(cy, 1),
                          (0, -2, 6, -1, 6, -11, 2)[i-1], round(head, 3),
                          round(body, 3), foot))
    return Motion(atlas, chin, origin, tuple(poses), rear_hair=jaw is not None,
                  hide_rear=repeats_accessory(base, masks[1:], poses))


def png_bytes(image):
    out = QBuffer()
    out.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(out, 'PNG'):
        raise OSError(INVALID)
    return bytes(out.data())


def write_sheet(device, image, motion):
    if motion is None:
        return image.save(device, 'PNG')
    main = png_bytes(image)
    meta = json.dumps(dict(version=1, chin=motion.chin, origin=motion.origin,
                           rear_hair=motion.rear_hair, hide_rear=motion.hide_rear,
                           poses=[asdict(p) for p in motion.poses]), allow_nan=False).encode()
    data = struct.pack('>I', len(meta)) + meta + png_bytes(motion.atlas)
    if len(data) > MAX_BYTES:
        raise ValueError(INVALID)
    crc = zlib.crc32(data, zlib.crc32(CHUNK))
    chunks = (main[:-12], struct.pack('>I4s', len(data), CHUNK), data, struct.pack('>I', crc), main[-12:])
    return all(device.write(b) == len(b) for b in chunks)


def read_motion(path):
    with path.open('rb') as f:
        if f.read(8) != PNG:
            return None
        while True:
            header = f.read(8)
            if len(header) != 8:
                raise ValueError(INVALID)
            n, kind = struct.unpack('>I4s', header)
            if kind == b'IEND':
                return None
            if kind == CHUNK:
                break
            f.seek(n+4, 1)
        if not 32 <= n <= MAX_BYTES:
            raise ValueError(INVALID)
        data = f.read(n)
        if len(data) != n or f.read(4) != struct.pack('>I', zlib.crc32(data, zlib.crc32(CHUNK))):
            raise ValueError(INVALID)
    try:
        size = int.from_bytes(data[:4], 'big')
        if not 1 <= size <= min(n-28, 16384):
            raise ValueError(INVALID)
        info = json.loads(data[4:4+size])
        raw = data[4+size:]
        w, h = struct.unpack('>II', raw[16:24])
        if (info['version'] != 1 or not raw.startswith(PNG+b'\0\0\0\rIHDR')
                or not 512 <= w <= 6144 or w%4 or w != h*2):
            raise ValueError(INVALID)
        image = QImage.fromData(raw, 'PNG')
        if image.isNull() or image.width() != w or image.height() != h:
            raise ValueError(INVALID)
        return Motion(image, tuple(info['chin']), tuple(info['origin']),
                      tuple(Pose(**p) for p in info['poses']),
                      rear_hair=info.get('rear_hair', False), hide_rear=info.get('hide_rear', False))
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise ValueError(INVALID) from exc
