import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

TOKEN_KEYS = ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_output_tokens")


def now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def rows(path):
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def append(path, row):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def number(value, name, maximum=None):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name}: 有限の非負数が必要です")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name}: 上限は {maximum} です")
    return value


def tokens(data=None):
    data = data or {}
    result = {}
    for key in TOKEN_KEYS:
        value = number(data.get(key), key)
        if value is not None and int(value) != value:
            raise ValueError(f"{key}: 整数が必要です")
        result[key] = value
    for subset, whole in (("cached_input_tokens", "input_tokens"), ("reasoning_output_tokens", "output_tokens")):
        if result[subset] is not None and result[whole] is not None and result[subset] > result[whole]:
            raise ValueError(f"{subset} は {whole} の内数です")
    i, o = result["input_tokens"], result["output_tokens"]
    result["total_tokens"] = i + o if i is not None and o is not None else None
    return result


def validate_response(raw, character):
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return None, ["invalid_json"]
    issues = []
    if not isinstance(value, dict):
        return None, ["response_not_object"]
    if set(value) != {"emotion", "motion", "text"}:
        issues.append("unexpected_or_missing_keys")
    if value.get("emotion") not in character["emotions"]:
        issues.append("invalid_emotion")
    if value.get("motion") not in character["motions"]:
        issues.append("invalid_motion")
    if not isinstance(value.get("text"), str) or not value.get("text", "").strip():
        issues.append("invalid_text")
    elif len(value["text"]) > character["max_text_chars"]:
        issues.append("text_too_long")
    return value, issues


def make_prompt(session, text, turn_id, extra_keys=(), *, fields=('emotion','text','motion')):
    attach = session["context_mode"] == "every_turn" or (turn_id == 1 and not session.get('context_inherited'))
    prefix = ""
    if attach:
        prefix = "以下の人格・会話規則を維持して会話してください。\n" + json.dumps({k:v for k,v in session["character"].items() if k not in ("json_rules","response_example")}, ensure_ascii=False)
        prefix += "\n固定状況:\n" + session["context"] + "\n"
    keys='/'.join((*fields,*extra_keys))
    instruction = f"返答は {keys} のキーを持つJSONオブジェクト1個だけ。Markdownや説明は付けない。\n"
    if session["output_mode"] == "codex_file":
        instruction = f"返答JSONを作業ディレクトリの apets-response-{turn_id:04d}.json に保存してください。\n"
    return prefix + instruction + "ユーザー発言:\n" + text, attach


def metrics(turns):
    result = {"round_trips": len(turns), "tokens": {}, "observed_token_subtotals": {}, "token_coverage": {}}
    for key in (*TOKEN_KEYS, "total_tokens"):
        known = [t["tokens"][key] for t in turns if t["tokens"][key] is not None]
        result["tokens"][key] = sum(known) if len(known) == len(turns) else None
        result["observed_token_subtotals"][key] = sum(known) if known else None
        result["token_coverage"][key] = {"known_turns": len(known), "all_turns": len(turns)}
    times = [t["response_seconds"] for t in turns if t["response_seconds"] is not None]
    result["average_response_seconds"] = sum(times) / len(times) if times else None
    result["timed_turns"] = len(times)
    result["invalid_response_turns"] = sum(bool(t["response_issues"]) for t in turns)
    estimates = [t["estimates"]["visible_total_tokens"] for t in turns if t.get("estimates", {}).get("visible_total_tokens") is not None]
    result["estimated_visible_tokens"] = sum(estimates) if estimates else None
    result["estimated_turns"] = len(estimates)
    return result


def summarize(session, log):
    """Quota observations create epochs. Recoveries never continue an old 100% run."""
    all_turns, epoch_turns, checkpoints = [], [], []
    epoch, active, previous, seen = 0, False, None, set()
    for row in log:
        if row["event"] == "turn":
            all_turns.append(row)
            epoch_turns.append(row)
        quota = row.get("quota")
        if quota is None or quota.get("remaining_percent") is None:
            continue
        current = quota["remaining_percent"]
        recovered = previous is not None and current > previous
        if row.get("change") in ("recovery", "reset") or recovered:
            epoch += 1
            epoch_turns, seen, active = [], set(), False
        if not active and current == 100:
            active, epoch_turns, seen = True, [], set()
        if active:
            for target in (75, 50, 25, 0):
                if target not in seen and current <= target:
                    checkpoints.append({"epoch": epoch, "threshold_percent": target,
                                        "observed_percent": current, "timestamp": row["timestamp"],
                                        "observation_only_no_interpolation": True, **metrics(epoch_turns)})
                    seen.add(target)
        previous = current
    return {"session_id": session["session_id"], "surface": session["surface"],
            "quota_bucket": session["quota_bucket"], "context_mode": session["context_mode"],
            "output_mode": session["output_mode"], "model": session["model"], "effort": session["effort"],
            "overall": metrics(all_turns), "checkpoints": checkpoints, "quota_epoch": epoch,
            "active_100_percent_epoch": active}
