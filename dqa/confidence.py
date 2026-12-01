"""Checked answers with a confidence, for the spot and synth tasks.

A plain "Yes, it has a mistake" can't be checked, so in the `point` modes a
model that says "faulty" must also name the wrong part, using labels from the
diagram. Code then checks the answer against the diagram:

    no final answer                          -> invalid
    "faulty" but names nothing               -> invalid
    "faulty" but a named label isn't there   -> invalid

An invalid "faulty" counts as "correct" when one reply is graded alone: a
complaint the model can't point to is treated as a false alarm.

The same item is asked several times (modes point1, point2, ...; Ollama samples
with some randomness, so the replies differ). `decide` turns those replies into
one verdict and a confidence: the share of all replies that are valid and agree
with the majority. With fewer than `need` agreeing replies the harness abstains
instead of answering (need=2 of 3 answers more items; need=3 is more accurate).
"""

import re
from collections import Counter

from .bench import final_letter

POINT_MODES = ("point1", "point2", "point3")

PROMPT_TAIL = """Work through it step by step. Only say the diagram has a mistake if you can point to it.
If it has a mistake, write a line of the form
Wrong: "<exact label>" -> "<exact label>"   (for an arrow or message)
or
Wrong: "<exact label>"   (for one box, shape, event or leaf)
copying the labels exactly as they appear in the diagram.
End with a last line of the form 'Answer: <letter>'."""

WRONG = re.compile(r"^\W*WRONG\s*:(.*)$", re.I | re.M)
QUOTED = re.compile(r'["“”]([^"“”]{1,120})["“”]')


def prompt_text(item: dict) -> str:
    opts = "\n".join(f"{l}. {o}" for l, o in zip("AB", item["options"]))
    return f"{item['prompt']}\n\n{opts}\n\n{PROMPT_TAIL}"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def named_labels(reply: str) -> list[str]:
    """The labels a reply's 'Wrong:' lines quote. Placeholders copied from the prompt are skipped. With no
    'Wrong:' line, labels quoted in the closing part of the reply count (the model said it in prose)."""
    reply = reply or ""
    lines = WRONG.findall(reply) or [reply[-800:]]
    return [q.strip() for line in lines for q in QUOTED.findall(line)
            if q.strip() and "<" not in q and "exact label" not in q.lower()]


def check(item: dict, reply: str) -> dict:
    """One reply: {'verdict': 'A'|'B'|None, 'valid': bool, 'named': [...], 'why': str, 'located': bool|None}."""
    letter = final_letter(reply)
    named = named_labels(reply)
    out = {"verdict": letter, "valid": True, "named": named, "why": "", "located": None}
    if letter not in ("A", "B"):
        return out | {"valid": False, "why": "no final answer"}
    if letter == "B":
        return out
    if not named:
        return out | {"valid": False, "why": "faulty, but names nothing"}
    code = _norm(item["code"])
    missing = [n for n in named if len(_norm(n)) < 2 or _norm(n) not in code]
    if missing:
        return out | {"valid": False, "why": f"names labels not in the diagram: {missing[:3]}"}
    if item.get("mistake"):
        # synthetic items know what was changed: did the model name a part of it?
        where = _norm(item["mistake"])
        out["located"] = any(_norm(n) in where for n in named)
    return out


def grade(item: dict, reply: str) -> bool:
    """One reply alone: an invalid 'faulty' becomes 'correct'; no answer at all is wrong."""
    c = check(item, reply)
    if c["verdict"] is None:
        return False
    verdict = c["verdict"] if c["valid"] else "B"
    return verdict == item["answer"]


def decide(item: dict, replies: list[str], need: int = 2) -> dict:
    """Several replies to one item -> {'verdict', 'confidence', 'abstain', 'valid', 'correct'}.

    Each valid reply is a vote. Confidence = votes for the winner / all replies, so an
    invalid reply lowers it like a disagreeing one. Abstain unless at least `need` votes agree."""
    checks = [check(item, r) for r in replies]
    votes = Counter(c["verdict"] for c in checks if c["valid"])
    if not votes:
        return {"verdict": None, "confidence": 0.0, "abstain": True, "valid": 0, "correct": None}
    verdict, n = votes.most_common(1)[0]
    if len(votes) == 2 and votes["A"] == votes["B"]:
        verdict, n = None, votes["A"]
    conf = n / len(replies)
    abstain = verdict is None or n < need
    return {"verdict": verdict, "confidence": round(conf, 3), "abstain": abstain, "valid": sum(votes.values()),
            "correct": None if abstain else verdict == item["answer"]}


def report(con, items, model: str, need: int = 2, log=print) -> dict:
    """Per task and split: one-reply accuracy before and after the checks, and the voted result with abstaining."""
    by_id = {i["id"]: i for i in items}
    replies = {}
    for item_id, mode, reply in con.execute(
            "SELECT item_id, mode, reply FROM bench_answers WHERE status='graded' AND model=? AND mode LIKE 'point%'",
            (model,)):
        if item_id in by_id:
            replies.setdefault(item_id, {})[mode] = reply or ""
    groups = {}
    for item_id, rs in replies.items():
        it = by_id[item_id]
        for key in [(it["task"], "all"), (it["task"], it["split"])]:
            groups.setdefault(key, []).append((it, [rs[m] for m in sorted(rs)]))
    out = {}
    for key, rows in sorted(groups.items()):
        first = [(it, rs[0]) for it, rs in rows]
        faulty = [(it, r) for it, r in first if it["answer"] == "A"]
        fine = [(it, r) for it, r in first if it["answer"] == "B"]
        raw_alarm = sum(final_letter(r) == "A" for _, r in fine)
        alarm = sum(not grade(it, r) for it, r in fine)
        caught = sum(grade(it, r) for it, r in faulty)
        located = [check(it, r)["located"] for it, r in faulty if grade(it, r)]
        d = [decide(it, rs, need) for it, rs in rows]
        answered = [x for x in d if not x["abstain"]]
        right = sum(x["correct"] for x in answered)
        res = {"items": len(rows), "samples": min(len(rs) for _, rs in rows),
               "caught": f"{caught}/{len(faulty)}", "false_alarms_raw": f"{raw_alarm}/{len(fine)}",
               "false_alarms_checked": f"{alarm}/{len(fine)}",
               "located": f"{sum(bool(x) for x in located)}/{len(located)}" if any(x is not None for x in located) else "-",
               "answered": f"{len(answered)}/{len(rows)}",
               "accuracy_when_answered": round(right / len(answered), 3) if answered else None}
        out[key] = res
        log(f"{key[0]:6} {key[1]:4} " + "  ".join(f"{k}={v}" for k, v in res.items()))
    return out
