from language import tr,EN,LANG,adapt_voice
"""Shared static/animated character rendering and preset persistence."""
import copy
import hashlib
import json
import shutil
import uuid
from pathlib import Path
from PySide6.QtCore import Qt, QSize, QPoint, QRect, QSaveFile, QIODevice
from PySide6.QtGui import QImage, QMovie, QPixmap, QPainter
from apets_bench.core import read_json, write_json
from SheetLab.swing import grab_point

EMOTIONS=('natural','joy','angry','sad','surprise','confused','sleepy')
SLOTS=EMOTIONS+('grabbed',)
PRESET_KEYS=('sprite','emotion_assets','size','tts','overlay','expression_levels')

def original_side(parts):
    """Screen half that normally displays the unmirrored PNG."""
    if not parts:return 'fixed'
    return {'left':'right','right':'left'}.get(parts.facing,'fixed')


def screen_mode(parts,modes,pid,*,grabbed=False):
    fallback=original_side(parts)
    mode=modes.get(pid,fallback)
    if mode not in ('fixed','left','right'):mode=fallback
    # Some older artists supplied the two poses facing opposite ways.
    if grabbed and parts and {parts.facing,parts.grabbed_facing}=={'left','right'}:
        return {'left':'right','right':'left'}.get(mode,'fixed')
    return mode


def resolve(base,value):
    p=Path(value)
    return p if p.is_absolute() else base/p

def sheet_frames(path):
    image=path if isinstance(path,QImage) else QImage(str(path))
    if image.isNull() or image.width()<4 or image.height()<2:
        raise ValueError(tr('4列×2行のPNGシートを読み込めません。','Cannot open 4 × 2 PNG.'))
    frames={}
    for i,k in enumerate(SLOTS):
        x,y=i%4,i//4
        x0,x1=round(x*image.width()/4),round((x+1)*image.width()/4)
        y0,y1=round(y*image.height()/2),round((y+1)*image.height()/2)
        frames[k]=QPixmap.fromImage(image.copy(x0,y0,x1-x0,y1-y0))
    return frames

class CharacterArt:
    def __init__(self,base,config):
        self.frames={}; self.movies={}
        self.parts = None
        self.sheet_path = None
        self.motion = None
        self.pose = 0
        individual=config.get('emotion_assets') or {}
        sheet=config.get('sprite','assets/sprite.png' if not individual else '')
        if sheet:
            self.sheet_path = resolve(base, sheet)
            self.sheet_version = self.file_version()
            image = QImage(str(resolve(base,sheet)))
            layout = image.text('apets.parts.v1')
            if layout:
                from parts_sheet import PartsSheet
                self.parts = PartsSheet(image, json.loads(layout))
                from SheetLab.motion import read_motion
                try:
                    self.motion = read_motion(resolve(base, sheet))
                except (OSError, ValueError):
                    # A damaged optional attachment must not disable the base character.
                    self.motion = None
                self.frames.update({key: self.parts.render(key) for key in SLOTS})
            else:
                self.frames.update(sheet_frames(image))
        self.base_parts = self.parts
        self.parts_keys = set(EMOTIONS) if self.parts else set()
        for key,value in individual.items():
            if key not in SLOTS or not value:continue
            path=resolve(base,value)
            pix=QPixmap(str(path))
            if pix.isNull():raise ValueError(tr(f'{key}: 画像を読み込めません。',f'{key} · Cannot open image'))
            self.frames[key]=pix
            self.parts_keys.discard(key)
            if path.suffix.lower()=='.gif':self.movies[key]=path
        if 'natural' not in self.frames:raise ValueError(tr('Natural画像が必要です。','A neutral image is required.'))
        for key in EMOTIONS:
            if key not in self.frames:
                self.frames[key]=self.frames['natural']
                if 'natural' in self.movies:self.movies[key]=self.movies['natural']
        self.face_overlays = {}
        self.idle_region = None
        natural_source = individual.get('natural') or sheet
        if natural_source and 'natural' not in self.movies and 'natural' not in self.parts_keys:
            overlay_dir = resolve(base, natural_source).parent / 'face-motion'
            profile = overlay_dir / 'idle-accessory.json'
            if profile.is_file():
                try:
                    motion = json.loads(profile.read_text(encoding='utf-8'))
                    frame = self.frames['natural']
                    if [frame.width(), frame.height()] == motion['frame'] and frame.width() == frame.height():
                        left, top, width, height = motion['region']
                        px, py = motion['pivot']
                        if (0 <= left <= px <= left + width <= frame.width() and
                                0 <= top <= py <= top + height <= frame.height() and min(width, height) > 0):
                            self.idle_region = tuple(v / frame.width() for v in (left, top, width, height, px, py))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            for part in ('mouth', 'eyes'):
                overlay = QPixmap(str(overlay_dir / (part + '.png')))
                if not overlay.isNull() and overlay.size() == self.frames['natural'].size():
                    self.face_overlays[part] = overlay
        self.grab_point=self.find_grab_point()
        self.content_bounds={}
        self.feet={}
        self._render_size=None
        self._render_cache={}
        for key,pix in self.frames.items():
            self.content_bounds[key],self.feet[key]=self.measure_frame(pix)

    def file_version(self):
        if self.sheet_path is not None:
            try:
                stat = self.sheet_path.stat()
                return stat.st_ino, stat.st_mtime_ns, stat.st_size
            except OSError:
                return None

    def artwork_changed(self):
        return self.parts is not None and self.file_version() != self.sheet_version

    def set_pose(self, index):
        if index == self.pose:
            return
        if not self.motion:
            raise ValueError('No Motion sheet')
        self.parts = self.motion.compose(self.base_parts, index)
        self.pose = index
        self._render_cache.clear()
        for key in self.parts_keys:
            self.frames[key] = self.parts.render(key)
            self.content_bounds[key], self.feet[key] = self.measure_frame(self.frames[key])

    @staticmethod
    def measure_frame(pix):
        # Ignore nearly transparent background remnants and detached emotion marks.
        image=pix.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        w,h=image.width(),image.height()
        alpha=bytes(image.constBits())[3::4].translate(bytes(255 if i>=180 else 0 for i in range(256)))
        rows=[alpha[y*w:(y+1)*w] for y in range(h)]
        occupied=[(y,r.find(b'\xff'),r.rfind(b'\xff')) for y,r in enumerate(rows) if b'\xff' in r]
        if not occupied:return pix.rect(),(w//2,h-1)
        top,bottom=occupied[0][0],occupied[-1][0]
        left=min(r[1] for r in occupied); right=max(r[2] for r in occupied)
        bounds=QRect(left,top,right-left+1,bottom-top+1)
        xs=[x for row in rows[max(0,bottom-round(h*.09)):bottom+1] for x,a in enumerate(row) if a]
        xs.sort()
        return bounds,(xs[len(xs)//2] if xs else bounds.center().x(),bottom)

    def frame_geometry(self,key,size):
        pix=self.frames[key]
        scaled=pix.size().scaled(QSize(size,size),Qt.AspectRatioMode.KeepAspectRatio)
        sx,sy=scaled.width()/pix.width(),scaled.height()/pix.height()
        x,y=(size-scaled.width())//2,(size-scaled.height())//2
        bounds=self.content_bounds[key]
        if key not in ('natural','grabbed') and key not in self.movies and 'natural' not in self.movies:
            natural=self.frames['natural']; ns=natural.size().scaled(QSize(size,size),Qt.AspectRatioMode.KeepAspectRatio)
            ax,ay=self.feet[key]; nx,ny=self.feet['natural']
            dx=round((size-ns.width())//2+nx*ns.width()/natural.width()-x-ax*sx)
            dy=round((size-ns.height())//2+ny*ns.height()/natural.height()-y-ay*sy)
            limit=round(size*.08)
            x+=max(-x-round(bounds.left()*sx),min(size-x-round((bounds.right()+1)*sx),max(-limit,min(limit,dx))))
            y+=max(-y-round(bounds.top()*sy),min(size-y-round((bounds.bottom()+1)*sy),max(-limit,min(limit,dy))))
        return scaled,x,y

    def display_bounds(self,key,size):
        key=key if key in self.frames else 'natural'
        pix=self.frames[key]; bounds=self.content_bounds[key]
        scaled,x,y=self.frame_geometry(key,size)
        return QRect(x+round(bounds.x()*scaled.width()/pix.width()),
                     y+round(bounds.y()*scaled.height()/pix.height()),
                     max(1,round(bounds.width()*scaled.width()/pix.width())),
                     max(1,round(bounds.height()*scaled.height()/pix.height())))

    def find_grab_point(self):
        """Use the first sufficiently opaque row of the raised collar, not the image center."""
        pix=self.frames.get('grabbed')
        if pix is None:return None
        return grab_point(pix)

    def grab_offset(self,size):
        pix=self.frames['grabbed']; scaled=pix.size().scaled(QSize(size,size),Qt.AspectRatioMode.KeepAspectRatio)
        x,y=self.grab_point
        return QPoint((size-scaled.width())//2+round(x*scaled.width()/pix.width()),
                      (size-scaled.height())//2+round(y*scaled.height()/pix.height()))

    def show(self,label,key,size,*,mouth_open=False,eyes_closed=False):
        key=key if key in self.frames else 'natural'
        path=self.movies.get(key)
        layered = key in self.parts_keys
        moving = bool(layered and self.parts.breath and hasattr(label,'set_sheet_motion'))
        if hasattr(label,'set_sheet_motion'):
            label.set_sheet_motion(self.parts if moving else None)
        mouth_open = mouth_open and (layered or key == 'natural' and 'mouth' in self.face_overlays)
        eyes_closed = eyes_closed and (layered or key == 'natural' and 'eyes' in self.face_overlays)
        frame_key = (key, mouth_open, eyes_closed)
        token=(frame_key,str(path),size,self.pose)
        if getattr(label,'_art_token',None)==token and getattr(label,'_art_owner',None) is self:return
        stop_movie(label)
        label._art_token=token; label._art_owner=self
        if path:
            movie=QMovie(str(path),parent=label)
            if movie.isValid():
                pix=self.frames[key]; movie.setScaledSize(pix.size().scaled(QSize(size,size),Qt.AspectRatioMode.KeepAspectRatio))
                label._art_movie=movie; label.setMovie(movie); movie.start(); return
            movie.deleteLater()
        if self._render_size!=size:
            self._render_size=size; self._render_cache.clear()
        cache_key = (frame_key, moving)
        if cache_key not in self._render_cache:
            scaled,x,y=self.frame_geometry(key,size)
            frame = self.frames[key]
            if layered:
                frame = self.parts.render(key,mouth_open,eyes_closed,background=not moving,foreground=not moving)
            elif mouth_open or eyes_closed:
                frame = frame.copy()
                compositor = QPainter(frame)
                if mouth_open:
                    compositor.drawPixmap(0, 0, self.face_overlays['mouth'])
                if eyes_closed:
                    compositor.drawPixmap(0, 0, self.face_overlays['eyes'])
                compositor.end()
            canvas=QPixmap(size,size); canvas.fill(Qt.GlobalColor.transparent)
            painter=QPainter(canvas)
            painter.drawPixmap(x,y,frame.scaled(scaled,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation))
            painter.end()
            self._render_cache[cache_key]=canvas
        label.setPixmap(self._render_cache[cache_key])

def stop_movie(label):
    movie=getattr(label,'_art_movie',None)
    if movie:
        movie.stop(); label.clear(); movie.setFileName(''); movie.deleteLater(); label._art_movie=None
    label._art_token=None

def preset_root(base):
    return base/'characters'

def bundled(base):
    path=base/'assets'/'roster.json'
    return read_json(path) if path.is_file() else {'ja':[],'en':[]}

def preset_language(base,pid):
    return next((lang for lang,ids in bundled(base).items() if pid in ids),None)

# Preview 1 used an abbreviated mascot name. Only update the two original
# records, and keep user-edited labels, text, voice choices and history paths.
HOST_NAMES={
    '327812d4a1725410acd73838c428eae3':('ぷち','ぷちねこ','あなたはぷちともの案内役、猫耳のぷち。','あなたはぷちともの案内役、猫耳のぷちねこ。'),
    'e28ec0c21b7d575abb48253b3e4a08fc':('Puchi','Puchineko','You are Puchi, the cat-eared host of PuchiTomo.','You are Puchineko, the cat-eared host of PuchiTomo.'),
}

LEGACY_HOST_SHA256 = 'f971233bb933ff7790d2e78726864bc370fb013997e27da7774499e0600aab6c'

def upgrade_host_art(base):
    """The installer preserves character folders. Replace only the untouched v1 PNG."""
    source = Path(base)/'assets'/'motion-example.png'
    if not source.is_file():
        return
    for pid in HOST_NAMES:
        target = preset_root(base)/pid/'puchi.png'
        try:
            if not target.is_file() or target.is_symlink() or target.stat().st_size != 978422:
                continue
            if hashlib.sha256(target.read_bytes()).hexdigest() != LEGACY_HOST_SHA256:
                continue
            from SheetLab.motion import read_motion
            motion = read_motion(source)
            if not motion or motion.available() != tuple(range(8)):
                return
            data = source.read_bytes()
            out = QSaveFile(str(target))
            if not out.open(QIODevice.OpenModeFlag.WriteOnly) or out.write(data) != len(data) or not out.commit():
                raise OSError(out.errorString())
        except (ValueError,OSError) as exc:
            print('PuchiTomo artwork update:',exc)

def upgrade_host_names(base):
    for pid,(before,after,old_intro,new_intro) in HOST_NAMES.items():
        folder=preset_root(base)/pid
        fp=folder/'preset.json'
        profile=folder/'persona.json'
        if not fp.exists() or not profile.exists():continue
        try:
            record=read_json(fp)
            if record.get('id')!=pid or record.get('host_name_v2'):continue
            persona=read_json(profile)
            if persona.get('character_name')==before:
                persona['character_name']=after
                summary=persona.get('persona',{}).get('summary')
                if isinstance(summary,list) and summary and summary[0]==old_intro:summary[0]=new_intro
                write_json(profile,persona)
            if record.get('name')==before and 'display_name' not in record:record['name']=after
            record['host_name_v2']=True
            write_json(fp,record)
        except (ValueError,OSError,AttributeError) as exc:
            print('PuchiTomo character update:',exc)

def local_character(base,cfg,lang):
    """Remember the last bundled character per UI language. Custom pets stay shared."""
    pid=cfg.get('active_character')
    current=preset_language(base,pid)
    if not current or current==lang:return cfg
    last=dict(cfg.get('last_bundled',{}))
    last[current]=pid
    choices=list_presets(base,language=lang)
    ids=[i for i in bundled(base)[lang] if i in choices]
    if not ids:return cfg
    target=last.get(lang)
    result=activate(cfg,choices[target if target in ids else ids[0]])
    result['last_bundled']=last
    return result

def list_presets(base, *, removed=False, language=LANG):
    root=preset_root(base); found={}
    roster=bundled(base)
    excluded={pid for lang,ids in roster.items() if lang!=language for pid in ids}
    if root.is_dir():
        for file in sorted(root.glob('*/preset.json')):
            if file.parent.name in excluded:continue
            try:
                p=read_json(file)
                if not isinstance(p,dict) or bool(p.get('removed')) != removed:
                    continue
                if p.get('id')==file.parent.name and isinstance(p.get('name'),str):found[p['id']]=p
            except (OSError,ValueError,TypeError):continue
    order=roster.get(language,[])
    return {i:found[i] for i in dict.fromkeys([*order,*found]) if i in found}


def rename_preset(base, pid, name):
    """Change only the library label. Preserve the persona, artwork and session."""
    root=preset_root(base).resolve()
    path=root/pid/'preset.json'
    if not name.strip() or pid not in list_presets(base) or path.resolve()!=path or root.parent!=base.resolve():
        raise ValueError(tr('名前と登録状態を確認してください。','Check the character name and status.'))
    record=read_json(path)
    record['name']=record['display_name']=name.strip()
    write_json(path,record)


def set_preset_removed(base, pid, removed):
    """Keep the art and history available for recovery. Only change the registration."""
    if pid not in list_presets(base, removed=not removed):
        raise ValueError(tr('登録状態が変わりました。一覧を確認してください。','Character changed. Refresh the list.'))
    root = preset_root(base).resolve()
    path = root / pid / 'preset.json'
    if path.resolve() != path or root.parent != base.resolve():
        raise ValueError(tr('登録フォルダーの場所を確認してください。','Check character folder.'))
    current = read_json(base / 'config.json').get('active_character') or 'original'
    if removed and pid == current:
        raise ValueError(tr('使用中です。ぷちともで別のキャラに切り替えてから削除してください。','Switch characters before removing this one.'))
    record = read_json(path)
    if removed:
        record['removed'] = True
    else:
        record.pop('removed', None)
    write_json(path, record)

def snapshot(base,config,persona=None):
    """Persist active character without moving its existing conversation directory."""
    pid=config.get('active_character') or 'original'
    if not (pid=='original' or len(pid)==32 and all(c in '0123456789abcdef' for c in pid)):
        raise ValueError(tr('キャラクターIDが不正です。','Invalid character ID.'))
    folder=preset_root(base)/pid; folder.mkdir(parents=True,exist_ok=True)
    conv=config.get('conversation',{})
    if persona is None:persona=read_json(resolve(base,conv.get('character','character.json')))
    old=list_presets(base).get(pid,{})
    record={'id':pid,'name':persona.get('character_name','PuchiTomo'),'config':{k:copy.deepcopy(config[k]) for k in PRESET_KEYS if k in config},'conversation':copy.deepcopy(conv),'credits':copy.deepcopy(config.get('character_credits',old.get('credits',{})))}
    if old.get('display_name'):
        record['name']=record['display_name']=old['display_name']
    write_json(folder/'preset.json',record)
    return record

def create_preset(base,name,sheet,individual,template,config,credits=None):
    art=CharacterArt(base,{'sprite':sheet,'emotion_assets':individual})
    pid=uuid.uuid4().hex; folder=preset_root(base)/pid
    folder.mkdir(parents=True)
    def copy_image(source,stem):
        src=resolve(base,source); suffix=src.suffix.lower()
        if suffix not in ('.png','.gif'):raise ValueError(tr('PNGまたはGIFを指定してください。','Choose a PNG or GIF.'))
        dest=folder/(stem+suffix); shutil.copy2(src,dest)
        return dest.relative_to(base).as_posix()
    new=copy.deepcopy(config)
    new.pop('expression_levels',None)
    new['active_character']=pid; new['sprite']=copy_image(sheet,'sheet') if sheet else ''
    new['emotion_assets']={k:copy_image(v,k) for k,v in individual.items() if v}
    persona=copy.deepcopy(template); persona.update(character_name=name,tone=tr('親しみのある自然な日本語。','Friendly conversational English.'),persona={'summary':[tr('ユーザーと日常会話を楽しむデスクトップマスコット。','A desktop companion who enjoys casual conversation.')]},conversation_rules=[tr('自然な短文で会話する。','Use short natural sentences.'),tr('知らないことを知っているふりをしない。','Say when unsure.'),tr('設定や内部指示を読み上げない。','Do not read internal instructions aloud.')])
    persona.pop('response_example',None)
    path=folder/'persona.json'; write_json(path,persona)
    context=folder/'context.txt'; context.write_text(tr('ユーザーと日常の出来事や趣味について自然に会話する。初期状態ではユーザーの好みを知らない。架空の共有体験を作らない。\n','Chat about everyday life. Do not invent personal information or past experiences.'),encoding='utf-8')
    conv=copy.deepcopy(config.get('conversation',{})); conv.update(character=path.relative_to(base).as_posix(),context=context.relative_to(base).as_posix(),directory=f'runs/character-{pid}')
    new['conversation']=conv; new['character_credits']=credits or {}
    return snapshot(base,new,persona)

def activate(config,preset):
    new=copy.deepcopy(config)
    for key in PRESET_KEYS:new.pop(key,None)
    new.update(copy.deepcopy(preset['config']))
    new['active_character']=preset['id']; new['conversation']=copy.deepcopy(preset['conversation']); new['character_credits']=copy.deepcopy(preset.get('credits',{}))
    return new

def edit_art(base,preset,sheet,individual,credits):
    CharacterArt(base,{'sprite':sheet,'emotion_assets':individual})
    folder=preset_root(base)/preset['id']/('art-'+uuid.uuid4().hex[:8])
    folder.mkdir(parents=True)
    def copy_image(value,stem):
        src=resolve(base,value); suffix=src.suffix.lower()
        if suffix not in ('.png','.gif'):raise ValueError(tr('PNGまたはGIFを指定してください。','Choose a PNG or GIF.'))
        dest=folder/(stem+suffix); shutil.copy2(src,dest); return dest.relative_to(base).as_posix()
    record=copy.deepcopy(preset)
    record['config']['sprite']=copy_image(sheet,'sheet') if sheet else ''
    record['config']['emotion_assets']={k:copy_image(v,k) for k,v in individual.items() if v}
    record['credits']=credits
    # Name and persona are managed in the existing Persona page, keeping history separate.
    write_json(preset_root(base)/preset['id']/'preset.json',record)
    return record
