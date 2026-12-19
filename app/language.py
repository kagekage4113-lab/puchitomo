"""Process language is fixed until the next launch, including background jobs."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def preferred(config):
    if config.get('language') in ('ja','en'):return config['language']
    hint=ROOT/'install-language.txt'
    if hint.is_file():return 'en' if 'english' in hint.read_text('utf-8-sig').lower() else 'ja'
    from PySide6.QtCore import QLocale
    return 'ja' if QLocale.system().name().startswith('ja') else 'en'
try:
    LANG=preferred(json.loads((ROOT/'config.json').read_text('utf-8-sig')))
except (ValueError,OSError):
    LANG='ja'
EN=LANG=='en'
def tr(ja,en):
    return en if EN else ja

def adapt_voice_for_language(config,lang):
    voice=config.get('tts',{})
    if voice.get('voice_language')!=lang and voice.get('engine') in ('local','kokoro'):
        if voice.get('local_url','http://127.0.0.1:50021') in ('http://127.0.0.1:50021','http://localhost:50021'):
            voice['engine']='kokoro' if lang=='en' else 'local'
    return config

def adapt_voice(config):
    return adapt_voice_for_language(config,LANG)
