"""PuchiTomo chat catalog backed by the existing local turn journals."""
from language import tr
from datetime import datetime, timezone
from itertools import islice

from apets_bench.core import read_json, write_json
from character_assets import PRESET_KEYS


def chat_path(base, directory):
    root=(base/'runs').resolve()
    path=(base/directory).resolve()
    if path.parent!=root:
        raise ValueError(tr('会話履歴はぷちともの runs フォルダー内に保存します。','Chat history belongs in the PuchiTomo runs folder.'))
    return path


def remember_chat(base, cfg, name):
    conv=cfg['conversation']
    folder=chat_path(base,conv['directory'])
    path=folder/'chat-entry.json'
    if path.is_file():
        entry=read_json(path)
    else:
        first=next(turn_records(folder),{})
        entry={'created_at':first.get('started_at') or first.get('timestamp') or datetime.now(timezone.utc).isoformat()}
    entry.update(conversation=conv,character_id=cfg.get('active_character') or 'original',
                 character_name=name,appearance={k:cfg[k] for k in PRESET_KEYS if k in cfg},
                 credits=cfg.get('character_credits',{}))
    write_json(path,entry)


def turn_records(folder):
    for file in sorted((folder/'journal').glob('*.json')):
        try:
            row=read_json(file)
            if row.get('event')=='turn' and not row.get('warmup'):yield row
        except (OSError,ValueError,AttributeError):
            continue


def list_chats(base, current, presets):
    entries=[]
    root=base/'runs'
    if not root.is_dir():return entries
    choices={p['name']:p for p in presets.values()}
    for folder in root.iterdir():
        if not folder.is_dir():continue
        try:
            entry_file=folder/'chat-entry.json'
            session_file=folder/'session.json'
            if entry_file.is_file():entry=read_json(entry_file)
            elif session_file.is_file() and folder.name.startswith(('live-','character-')):
                session=read_json(session_file)
                if session.get('mock'):continue
                name=session.get('character',{}).get('character_name','PuchiTomo')
                preset=choices.get(name,{})
                conv=dict(preset.get('conversation',{}))
                conv.update(directory=f'runs/{folder.name}',model=session['model'],effort=session['effort'],
                            context_mode=session['context_mode'],mock=False)
                entry=dict(conversation=conv,character_id=preset.get('id'),character_name=name,
                           appearance=preset.get('config',{}))
            else:continue
            if chat_path(base,entry['conversation']['directory'])!=folder.resolve():continue
            turns=list(islice(turn_records(folder),12))
            if not turns and folder.resolve()!=current:continue
            entry['created_at']=entry.get('created_at') or (turns[0].get('started_at') if turns else None) or datetime.fromtimestamp(folder.stat().st_mtime,timezone.utc).isoformat()
            titles=[t['chat_topic'] for t in turns if isinstance(t.get('chat_topic'),str) and t['chat_topic'].strip()]
            inputs=[' '.join(t['input'].split()) for t in turns if isinstance(t.get('input'),str) and t['input'].strip()]
            fallback=next((line for line in inputs if len(line)>=8),inputs[0] if inputs else tr('新しいチャット','New chat'))
            entry['title']=(titles[-1] if titles else fallback)[:48]
            entry['folder']=folder
            entries.append(entry)
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            continue
    return sorted(entries,key=lambda e:e['created_at'],reverse=True)
