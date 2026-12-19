"""Read only the top-level JSON text string as it arrives, including partial strings."""
import json


def _string_prefix(raw, start):
    i=start+1; last=i
    while i<len(raw):
        ch=raw[i]
        if ch=='"':
            try:return json.loads(raw[start:i+1]),i+1,True
            except ValueError:return '',i+1,False
        if ch=='\\':
            if i+1>=len(raw):break
            if raw[i+1]=='u':
                if i+6>len(raw):break
                if any(c not in '0123456789abcdefABCDEF' for c in raw[i+2:i+6]):return '',i,False
                i+=6
            elif raw[i+1] in '"\\/bfnrt':i+=2
            else:return '',i,False
        elif ord(ch)<32:return '',i,False
        else:i+=1
        last=i
    try:
        value=json.loads(raw[start:last]+'"')
        # An incomplete Unicode surrogate pair must not be displayed or synthesized.
        if value and 0xD800<=ord(value[-1])<=0xDBFF:value=value[:-1]
        if any(0xD800<=ord(c)<=0xDFFF for c in value):return '',last,False
        return value,last,False
    except ValueError:return '',last,False


def partial_response(raw):
    decoder=json.JSONDecoder(); out={}; i=0
    def ws(pos):
        while pos<len(raw) and raw[pos].isspace():pos+=1
        return pos
    i=ws(i)
    if i>=len(raw) or raw[i]!='{':return out
    i+=1
    while True:
        i=ws(i)
        if i>=len(raw) or raw[i]!='"':return out
        key,i,complete=_string_prefix(raw,i)
        if not complete:return out
        i=ws(i)
        if i>=len(raw) or raw[i]!=':':return out
        i=ws(i+1)
        if i>=len(raw):return out
        if raw[i]=='"':
            value,i,complete=_string_prefix(raw,i)
            if key=='text' or complete:out[key]=value
            if not complete:return out
        else:
            try:_,i=decoder.raw_decode(raw,i)
            except ValueError:return out
        i=ws(i)
        if i>=len(raw) or raw[i]!=',':return out
        i+=1


def split_ready(text,final=False):
    """Return ready natural-language segments and unconsumed tail, keeping source order."""
    out=[]; start=0
    for i,ch in enumerate(text):
        length=i-start+1
        if ch=='.' and length>=10 and text[i+1:i+2].isspace() and (text[start:i].split() or [''])[-1].lower() not in ('mr','dr','ms','mrs','prof','st','e.g','i.e'):
            out.append(text[start:i+1]);start=i+1
        elif (ch in '。！？!?\n' and length>=6) or (ch in '、，,；;…' and length>=18):
            out.append(text[start:i+1]); start=i+1
        elif length>=48 and ch.isspace():
            out.append(text[start:i+1]); start=i+1
    tail=text[start:]
    if final and tail.strip():out.append(tail); tail=''
    return out,tail
