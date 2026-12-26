"""Strict wire grammar. Never format user-supplied keys or values in errors."""

import re
import unicodedata

from app.domain.decision_memory import require
from app.review_mcp import _safe_text


def check(ok):
    require(ok, status=422)


def fields(obj, required, optional=""):
    check(
        type(obj) is dict and set(required.split()) <= obj.keys() <= set((required + " " + optional).split())
    )


def number(n, lo, hi):
    check(type(n) is int and lo <= n <= hi)


def pattern(value, regex=r"[0-9a-f]{32}"):
    check(type(value) is str and re.fullmatch(regex, value, re.ASCII))


def epoch(value):
    pattern(value, r"0|[1-9][0-9]{0,18}")
    check(int(value) < 2**63)


def label(value, low, high):
    check(
        type(value) is str
        and all(unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value)
    )
    value = value.strip()
    check(low <= len(value) <= high and _safe_text(value))
    return value


def selection(s):
    if type(s) is dict and s.get("mode") == "cleanup":
        fields(s, "mode cleanup_id")
        pattern(s["cleanup_id"])
        return True
    fields(s, "meeting_ids topic")
    ids = s["meeting_ids"]
    check(type(ids) is list and 1 <= len(ids) <= 8)
    for mid in ids:
        pattern(mid, r"mtg_[A-Za-z0-9_-]{1,124}")
    check(len(set(ids)) == len(ids) and ids[1:] == sorted(ids[1:]))
    s["topic"] = label(s["topic"], int(len(ids) > 1), 60)
    return False


def validate(op, data):
    check(type(data) is dict)
    if op == "cancel" and "selection" in data:
        fields(data, "selection")
        check(selection(data["selection"]))
        return
    if op in ("cancel", "commit"):
        fields(data, "operation_id preview_id")
        pattern(data["operation_id"])
        pattern(data["preview_id"])
        return
    cleanup = selection(data.get("selection"))
    if op == "list":
        fields(data, "selection view", "limit cursor")
        check(data["view"] in (("cleanup",) if cleanup else ("current", "history")))
        number(data.setdefault("limit", 20), 1, 50)
        if "cursor" in data:
            pattern(data["cursor"])
        return
    if cleanup:
        fields(data, "selection action item_ref epoch")
        check(op == "prepare" and data["action"] == "forget")
        pattern(data["item_ref"])
        epoch(data["epoch"])
        return
    if op == "detail":
        fields(data, "selection decision_id epoch")
        pattern(data["decision_id"])
        epoch(data["epoch"])
        return
    if op == "result":
        fields(data, "selection operation_id")
        pattern(data["operation_id"])
        return
    action = data.get("action")
    check(action in ("confirm", "revise", "withdraw", "reconfirm", "revoke", "forget"))
    keys = "selection action " + ("labels" if action == "confirm" else "target")
    if action not in ("forget", "revoke"):
        keys += " input_digest source"
    fields(data, keys)
    if "labels" in data:
        labels = data["labels"]
        fields(labels, "object_label metric scope")
        for k, v in labels.items():
            labels[k] = label(v, 1, 120 if k == "scope" else 60)
    if "target" in data:
        t = data["target"]
        fields(t, "decision_id revision state epoch")
        pattern(t["decision_id"])
        number(t["revision"], 1, 32)
        epoch(t["epoch"])
        check(t["state"] in ("current", "stale", "superseded", "revoked", "withdrawn"))
    if "source" in data:
        pattern(data["input_digest"], r"[a-f0-9]{64}")
        s = data["source"]
        fields(s, "meeting_id utterance_id start_cp end_cp")
        check(s["meeting_id"] == data["selection"]["meeting_ids"][0])
        pattern(s["utterance_id"], r"utt_[A-Za-z0-9_-]{1,124}")
        number(s["start_cp"], 0, 599)
        number(s["end_cp"], s["start_cp"] + 1, min(600, s["start_cp"] + 240))
