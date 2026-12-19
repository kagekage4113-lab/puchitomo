"""Local greeting for one character and one chat. Never read user messages aloud."""
import re
from datetime import datetime
from chat_history import chat_path, read_json

def time_greeting(hour):
    if 5 <= hour < 11:
        return 'おはよう！'
    if 11 <= hour < 18:
        return 'こんにちは！'
    return 'こんばんは！'

def short_line(value):
    if not isinstance(value,str):return ''
    line=value.strip()
    if not 2<=len(line)<=24 or re.search(r'[\x00-\x1f<>@#:/\\{}\[\]\x60*_]|[0-9０-９]|https?|www\.|パスワード|暗証|秘密|電話番号|住所|口座|認証コード|おはよう|こんにちは|こんばんは',line,re.I):
        return ''
    if re.search(r'[。！？!?].',line) or not re.search('[ぁ-んァ-ン一-龥]',line):return ''
    return line

def use_context(config):
    return bool(config.get('startup_greeting',True) and config.get('greeting_context',True))

def previous_line(base,config):
    try:
        conv=config['conversation']
        folder=chat_path(base,conv['directory'])
        entry=read_json(folder/'chat-entry.json')
        if entry.get('character_id')!=(config.get('active_character') or 'original'):return ''
        old=entry['conversation']
        if old.get('character')!=conv.get('character') or old.get('mock')!=conv.get('mock'):return ''
        for path in sorted((folder/'journal').glob('*.json'),reverse=True):
            row=read_json(path)
            if row.get('event')!='turn' or row.get('warmup'):continue
            if row.get('status')!='completed' or not row.get('json_valid'):return ''
            # An empty line is deliberate. Never fall through to an older topic.
            return short_line(row.get('next_greeting'))
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        pass
    return ''

def greeting(base,config,hour=None):
    if not config.get('startup_greeting',True):return ''
    hello=time_greeting(datetime.now().hour if hour is None else hour)
    return hello+(previous_line(base,config) if use_context(config) else '')
