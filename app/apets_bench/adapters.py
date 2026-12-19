"""Only user-supplied public CLI/app-server event captures; never internal logs."""
from .core import tokens

CAMEL = {"inputTokens": "input_tokens", "outputTokens": "output_tokens",
         "cachedInputTokens": "cached_input_tokens", "reasoningOutputTokens": "reasoning_output_tokens"}


def cli_usage(events, expected_thread):
    started = [e["thread_id"] for e in events if e.get("type") == "thread.started"]
    if not started or set(started) != {expected_thread}:
        raise ValueError("CLIイベントのthread_idがセッションと一致しません")
    completed = [e for e in events if e.get("type") == "turn.completed"]
    if len(completed) != 1 or any(e.get("type") in ("turn.failed", "error") for e in events):
        raise ValueError("成功した1ターン分のCLIイベントだけを指定してください")
    return tokens(completed[0].get("usage")), None, []


def appserver_usage(events, expected_thread, expected_turn, baseline=None):
    updates = []
    completed = False
    for event in events:
        p = event.get("params", {})
        if event.get("method") == "thread/tokenUsage/updated":
            if p.get("threadId") == expected_thread and p.get("turnId") == expected_turn:
                updates.append(p["tokenUsage"]["total"])
        if event.get("method") == "turn/completed" and p.get("threadId") == expected_thread:
            turn = p.get("turn", {})
            if turn.get("id") == expected_turn and turn.get("status") == "completed":
                completed = True
    if not completed or not updates:
        raise ValueError("指定thread/turnの完了通知とusage更新が必要です")
    snapshot = tokens({v: updates[-1].get(k) for k, v in CAMEL.items()})
    if baseline is None:
        return tokens(), snapshot, ["usage_baseline_missing: 累計snapshotのみ保存、ターンusageはnull"]
    delta = {}
    for key in CAMEL.values():
        current, before = snapshot.get(key), baseline.get(key)
        delta[key] = current - before if current is not None and before is not None else None
    # A decrease (e.g. compaction/reset) cannot be treated as negative consumption.
    if any(v is not None and v < 0 for v in delta.values()):
        return tokens(), snapshot, ["usage_counter_decreased: 差分不明"]
    return tokens(delta), snapshot, []


def catalog_options(catalog):
    from .live import minimum_effort
    data = catalog.get("result", catalog)
    return [{"model": m["model"], "display_name": m.get("displayName"),
             "efforts": [e["reasoningEffort"] for e in m.get("supportedReasoningEfforts", [])],
             "lowest_effort": minimum_effort(m) if m.get("supportedReasoningEfforts") and all(e["reasoningEffort"] in ('none','minimal','low','medium','high','xhigh','max','ultra') for e in m['supportedReasoningEfforts']) else None}
            for m in data["data"] if not m.get("hidden", False)]
