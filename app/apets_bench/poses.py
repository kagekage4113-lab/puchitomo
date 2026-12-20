"""Per-turn pose vocabulary shared by the conversation and the sprite renderer."""
import re
import unicodedata

# Order matches the head and seven bodies of the optional 4 x 2 atlas.
LABELS = {
    'natural': '通常姿勢 / neutral stance',
    'explain': '両手を広げて説明 / present with open hands',
    'point': '指差し / point a finger',
    'think': '顎に手を当てる / thinking pose',
    'celebrate': '万歳・ばんざい / raise both arms',
    'shock': '驚いて手を上げる / recoil in shock',
    'disappointed': '肩を落とす / slouch',
    'arms_crossed': '腕組み / cross arms',
}
KEYS = tuple(LABELS)

# Only unambiguous, whole utterances constrain the model's choice. In particular,
# discussing, quoting or negating a gesture must not trigger a substring match.
_COMMANDS = {
    'celebrate': r'(?:万歳|ばんざい|バンザイ|両手を?上げ|両手を?あげ)|raise (?:both |your )?(?:arms|hands)',
    'point': r'指を?[さ差]し|point(?: your finger)?',
    'think': r'考えるポーズ|(?:顎|あご)に手を?当て|thinking pose',
    'explain': r'説明(?:の)?ポーズ|両手を?広げ|spread your arms',
    'shock': r'驚き(?:の)?ポーズ|驚い|shocked pose',
    'disappointed': r'肩を?落とし|しょんぼり|落胆(?:の)?ポーズ|slouch',
    'arms_crossed': r'腕組み|腕を?(?:組|く)ん|cross your arms',
    'natural': r'通常姿勢|元の姿勢に戻っ|ポーズを?戻し|reset (?:your )?pose',
}
_MOODS = {
    'angry': r'怒りながら|怒った顔で|怒って|怒り顔で|angrily',
    'joy': r'笑いながら|笑顔で|嬉しそうに|うれしそうに|happily',
    'sad': r'悲しそうに|泣きながら|悲しい顔で|sadly',
    'surprise': r'驚きながら|びっくりしながら',
    'sleepy': r'眠そうに',
    'natural': r'真顔で|普通の顔で',
}


def direct_request(text):
    phrase = unicodedata.normalize('NFKC', text).lower().strip(' 。!?、,.　\n')
    phrase = re.sub(r'\s+', ' ', phrase)
    phrase = re.sub(r'^(?:please |お願い[、, ]*)', '', phrase)
    mood = None
    for key, pattern in _MOODS.items():
        prefix = re.match('(?:' + pattern + r')[、, ]*', phrase)
        if prefix:
            mood = key
            phrase = phrase[prefix.end():]
            break
    for key, pattern in _COMMANDS.items():
        if re.fullmatch('(?:' + pattern + r')(?:を)?(?:して|て|で)?(?:みて|ください|下さい|くれる|ほしい|ね|よ| please)?', phrase):
            return key, mood
    return None, None


DEFAULT_LEVELS = {'emotion': 'medium', 'motion': 'low'}
FREQUENCY = {'low': 'rarely, for strong moments', 'medium': 'occasionally, when it adds meaning',
             'high': 'often, including subtle reactions'}
FACES = {'EJ': 'joy', 'EA': 'angry', 'ES': 'sad', 'EU': 'surprise', 'EL': 'sleepy'}
GESTURES = {'ME': 'explain', 'MP': 'point', 'MT': 'think', 'MB': 'celebrate',
            'MS': 'shock', 'MD': 'disappointed', 'MC': 'arms_crossed'}


def body_context(character, available, levels, english):
    """Describe only the visible controls. The current request never changes this profile."""
    def frequency(key):
        return FREQUENCY.get((levels or {}).get(key), FREQUENCY[DEFAULT_LEVELS[key]])

    faces = ', '.join(f'[{code}]={name}' for code, name in FACES.items() if name in character['emotions'])
    poses = ', '.join(f'[{code}]={LABELS[name]}' for code, name in GESTURES.items() if name in available)
    language = 'English' if english else 'Japanese'
    instructions = [
        f'Chat only, no tools. Reply in natural {language}. This replaces older language, pose and reply format rules.',
        'You have a visible desktop avatar. Consider how your expression and gesture together convey your personality, humor and intent.',
        'Return JSON with spoken words in text. Normally use plain speech alone: neutral face, resting pose.',
        'Only when useful, prefix text with one optional face code and/or one optional pose code. No codes elsewhere.',
        f'Faces ({frequency("emotion")}): {faces}.',
        f'Poses ({frequency("motion")}): {poses}.' if poses else 'No body gestures available. Use faces alone.',
        'Honor explicit requests regardless of frequency, even unusual combinations. Never act out negated, quoted or merely discussed gestures, or claim unavailable ones.',
    ]
    if 'celebrate' in available and 'angry' in character['emotions']:
        instructions.append('For example [EA][MB] can convey mock outrage.')
    return '\n'.join(instructions)


_CODE = re.compile(r'^\[([EM])-?([A-Z])\]\s*')
_UNFINISHED = re.compile(r'\[(?:[EM](?:-?[A-Z]?)?)?$')


def read_reaction(part, character, request, *, partial=False):
    """Expand optional leading cues before either the speech or the caption pipeline."""
    text = part.get('text')
    if not isinstance(text, str):
        return part
    text = text.lstrip()
    emotion, motion = 'natural', 'idle'
    while match := _CODE.match(text):
        code = ''.join(match.groups())
        text = text[match.end():]
        if code in FACES and FACES[code] in character['emotions']:
            emotion = FACES[code]
        if code in GESTURES and GESTURES[code] in character['motions']:
            motion = GESTURES[code]
    if partial and _UNFINISHED.fullmatch(text):
        return {}
    # Preserve existing explicit commands even when the model omits both cues.
    pose, mood = request
    if pose:
        motion = pose if pose in character['motions'] else 'idle'
        if mood in character['emotions']:
            emotion = mood
    return dict(part, emotion=emotion, motion=motion, text=text)
