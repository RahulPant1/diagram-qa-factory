"""Benchmark items for vision models, graded by code (no judge model).

Task A, "read": a question about the diagram's structure, built from its code
(what comes after a step, where a branch leads, who receives a message, which
branch a leaf belongs to, when an event happened). The other options are other
labels from the same diagram, so exactly one is right.

Task B, "spot": the question plus a diagram; does it contain a mistake? Each
reviewer fix gives a pair: Gemma's original (yes) and the fixed one (no). The
reviewer's note is kept as `mistake`, and its hand label (dqa.mistakes) as
`mistake_types`, for breaking results down.

Task C, "synth": like spot, but the faulty diagram is a correct one broken by
code in one known way (dqa.mutate), so the answer is certain without review.
Kept as its own task: these are made-up mistakes, not ones a model made.

Each item carries a PNG path, the diagram code (for the image-versus-code
comparison), options A-D and the answer letter. Split is by topic, so near
duplicates never sit on both sides.
"""

import hashlib
import json
import random
import re
from pathlib import Path

from .rejudge import as_generated
from .renderers import render
from .schemas import ENGINE_FOR

LETTERS = "ABCD"
YES_NO = ["Yes, it has a mistake.", "No, it is correct."]
# Fixes whose change doesn't show in the picture (answer-only, a renamed label, hidden syntax).
NOT_VISIBLE = {10, 26, 203, 215, 249, 427}

ARROW = re.compile(r"\s*(?:--\s([^-|>]+?)\s-->|-\.->|-\.-|==>|-->|---|--[xo])(?:\|([^|]*)\|)?\s*")
NODE = re.compile(r"^([A-Za-z_][\w-]*)\s*(?:(\(\(|\[\[|\[\(|\{\{|\[|\{|\(|>)(.*))?$")
SKIP = ("subgraph", "end", "classDef", "class", "style", "click", "linkStyle", "direction")
SEQ_DECL = re.compile(r"^\s*(?:participant|actor)\s+(.+?)(?:\s+as\s+(.+))?\s*$")
SEQ_MSG = re.compile(r"^\s*([^\s:>-][^:>]*?)\s*(?:-->>|->>|-->|->|--x|-x|--\)|-\))[+-]?\s*([^:]+?)\s*:\s*(.+)$")


def _label(rest: str) -> str:
    rest = re.sub(r":::\w+$", "", rest.strip())
    return rest.rstrip(")]}>/\\ ").lstrip("([{/\\ ").strip('"').strip()


def flow_graph(code: str):
    """(labels, edges) of a Mermaid flowchart; edges are (src, dst, edge_label)."""
    labels, edges = {}, []
    for raw in code.splitlines()[1:]:
        for line in raw.split("%%")[0].split(";"):
            line = line.strip()
            if not line or line.split()[0] in SKIP:
                continue
            bits = ARROW.split(line)
            segs, elabels = bits[0::3], [(a or b or "").strip() for a, b in zip(bits[1::3], bits[2::3])]
            ids = []
            for seg in segs:
                group = []
                for n in seg.split(" & "):
                    m = NODE.match(n.strip())
                    if m:
                        group.append(m.group(1))
                        if m.group(2):
                            labels[m.group(1)] = _label(m.group(3) or "")
                        labels.setdefault(m.group(1), m.group(1))
                ids.append(group)
            for (a, b), el in zip(zip(ids, ids[1:]), elabels):
                edges += [(x, y, el) for x in a for y in b]
    return labels, edges


def dot_graph(code: str):
    labels, edges = {}, []
    for m in re.finditer(r'^\s*"?(\w+)"?\s*\[[^\]]*?label\s*=\s*"((?:[^"\\]|\\.)*)"', code, re.M):
        labels[m.group(1)] = m.group(2).replace("\\n", " ")
    for line in code.splitlines():
        if "->" in line and "label=" not in line.split("->")[0]:
            chain = [re.sub(r"\[.*", "", p).strip(' ";{}') for p in line.split("->")]
            if all(re.fullmatch(r"\w+", c) for c in chain):
                edges += [(a, b, "") for a, b in zip(chain, chain[1:])]
                for c in chain:
                    labels.setdefault(c, c)
    return labels, edges


def graph_questions(labels, edges):
    """'What comes directly after X?' and 'If X is Yes, what happens next?'"""
    out = []
    succ = {}
    for a, b, _ in edges:
        succ.setdefault(a, set()).add(b)
    names = {k: v for k, v in labels.items() if v}
    if len(set(names.values())) < 4:
        return out
    seen = list(names.values())
    for a, b, el in edges:
        if a not in names or b not in names or names[a] == names[b]:
            continue
        if seen.count(names[a]) > 1 or seen.count(names[b]) > 1:  # two boxes with the same text: ambiguous
            continue
        if el:
            q = f'In the diagram, where does the "{el}" path from "{names[a]}" lead?'
        elif len(succ[a]) == 1:
            q = f'In the diagram, what comes directly after "{names[a]}"?'
        else:
            continue
        others = [names[n] for n in names if n not in succ[a] and n != a]
        # siblings (the other branch of a decision) are the hardest wrong options
        sib = [names[n] for n in sorted(succ[a]) if n != b]
        out.append((q, names[b], sib + others))
    return out


def seq_questions(code: str):
    lines = code.splitlines()
    parts = {}
    for l in lines:
        if m := SEQ_DECL.match(l):
            parts[(m.group(1)).strip()] = (m.group(2) or m.group(1)).strip()
    msgs = [m.groups() for l in lines if (m := SEQ_MSG.match(l))]
    for a, b, _ in msgs:
        for p in (a, b):
            parts.setdefault(p, p)
    if len(set(parts.values())) < 3:
        return []
    out = []
    texts = [t for *_, t in msgs]
    for a, b, t in msgs:
        if a == b or texts.count(t) > 1:
            continue
        out.append((f'In the diagram, who receives the message "{t.strip()}"?', parts[b],
                    [v for k, v in parts.items() if k != b]))
        out.append((f'In the diagram, who sends the message "{t.strip()}"?', parts[a],
                    [v for k, v in parts.items() if k != a]))
    return out


def mindmap_questions(code: str):
    rows = []
    for l in code.splitlines()[1:]:
        if not l.strip() or l.strip().startswith("::"):
            continue
        indent = len(l) - len(l.lstrip())
        text = l.strip()
        m = NODE.match(text)
        if m and m.group(2):
            text = _label(m.group(3) or "")
        rows.append((indent, text))
    if len(rows) < 6:
        return []
    root = rows[0][0]
    levels = sorted({i for i, _ in rows if i > root})
    if len(levels) < 2:
        return []
    branches, out, current = [], [], None
    for i, t in rows[1:]:
        if i == levels[0]:
            current = t
            branches.append(t)
        elif current and i > levels[0]:
            out.append((t, current))
    if len(set(branches)) < 3:
        return []
    leaves = [leaf for leaf, _ in out]
    return [(f'In the mind map, which main branch does "{leaf}" belong to?', br,
             [b for b in branches if b != br]) for leaf, br in out if leaves.count(leaf) == 1]


def timeline_questions(code: str):
    events = []
    for l in code.splitlines()[1:]:
        l = l.strip()
        if l.startswith(("title", "section")) or ":" not in l:
            continue
        period, *evs = [p.strip() for p in l.split(" : ")] if " : " in l else [p.strip() for p in l.split(":")]
        events += [(period, e) for e in evs if e]
    periods = list(dict.fromkeys(p for p, _ in events))
    if len(periods) < 4:
        return []
    return [(f'According to the timeline, when did this happen: "{e}"?', p,
             [x for x in periods if x != p]) for p, e in events if [q for _, q in events].count(e) == 1]


def read_questions(diagram_type: str, code: str):
    if diagram_type in ("flowchart", "architecture"):
        return graph_questions(*flow_graph(code))
    if diagram_type == "neural_network":
        return graph_questions(*dot_graph(code))
    if diagram_type == "sequence":
        return seq_questions(code)
    if diagram_type == "mindmap":
        return mindmap_questions(code)
    if diagram_type == "timeline":
        return timeline_questions(code)
    return []


def split_for(topic: str) -> str:
    return "test" if hashlib.sha1((topic or "").lower().encode()).digest()[0] % 5 == 0 else "dev"


def _options(rng, right, wrong, first_wrong=()):
    pool = list(dict.fromkeys(w for w in list(first_wrong) + rng.sample(wrong, len(wrong)) if w and w != right))
    picks = [right] + pool[:3]
    rng.shuffle(picks)
    return picks, LETTERS[picks.index(right)]


def _mistake_types(con, sample_id):
    if "mistake_types" not in {r[1] for r in con.execute("PRAGMA table_info(reviews)")}:
        return None
    row = con.execute("SELECT mistake_types FROM reviews WHERE sample_id=? AND verdict='fix' ORDER BY id LIMIT 1",
                      (sample_id,)).fetchone()
    return row[0] if row else None


def build(con, out_dir: str | Path = "data/bench", per_sample: int = 2, seed: int = 0, log=print) -> dict:
    out_dir = Path(out_dir)
    img_dir = out_dir / "images"
    rng = random.Random(seed)
    con.row_factory = __import__("sqlite3").Row
    rows = [dict(r) for r in con.execute("SELECT * FROM samples WHERE review='accepted' AND render_ok=1 ORDER BY id")]
    items, counts = [], {}

    def png(engine, code):
        res = render(engine, code, img_dir, fmt="png")
        return res.path if res.ok else None

    def add(task, r, prompt, options, answer, image, code, **extra):
        items.append({"id": f"{task}-{r['id']}-{len([i for i in items if i['sample_id'] == r['id'] and i['task'] == task])}",
                      "task": task, "sample_id": r["id"], "diagram_type": r["diagram_type"],
                      "audience": r["audience"], "split": split_for(r["topic"]), "image": image, "code": code,
                      "prompt": prompt, "options": options, "answer": answer, **extra})
        counts[task] = counts.get(task, 0) + 1

    # Task A: structure questions on the accepted (reviewed) diagrams.
    for r in rows:
        qs = [q for q in read_questions(r["diagram_type"], r["code"]) if len(set(q[2]) - {q[1]}) >= 2]
        if not qs:
            continue
        image = png(ENGINE_FOR[r["diagram_type"]], r["code"])
        if not image:
            continue
        for q, right, wrong in rng.sample(qs, min(per_sample, len(qs))):
            opts, ans = _options(rng, right, [w for w in wrong if w != right], first_wrong=wrong[:1])
            add("read", r, q, opts, ans, image, r["code"])

    # Task B: the original diagram (code changed in review) versus the fixed one.
    fixes = []
    for r in rows:
        g = as_generated(con, r)
        note = con.execute("SELECT note FROM reviews WHERE sample_id=? AND verdict='fix' ORDER BY id LIMIT 1",
                           (r["id"],)).fetchone()
        if note and note[0] and g["code"] != r["code"]:
            fixes.append((r, g["code"], note[0]))
    for r, orig_code, note in fixes:
        if r["id"] in NOT_VISIBLE:
            continue
        engine = ENGINE_FOR[r["diagram_type"]]
        head = (f'This diagram was drawn to help answer: "{r["question"]}"\n'
                "Does the diagram contain a mistake (a wrong or missing step or connection, a wrong fact, "
                "or a decision shape used for something that is not a question)?")
        wrong_img, right_img = png(engine, orig_code), png(engine, r["code"])
        if not (wrong_img and right_img):
            continue
        types = _mistake_types(con, r["id"])
        add("spot", r, head, YES_NO, "A", wrong_img, orig_code, variant="original", mistake=note,
            mistake_types=types)
        add("spot", r, head, YES_NO, "B", right_img, r["code"], variant="fixed", mistake=None)

    # Task C: "synth", a correct diagram broken by code in one known way (dqa.mutate), versus itself.
    from .mutate import TYPE_OF, mutations

    srng = random.Random(seed + 1)
    used = {}
    for r in rows:
        options = mutations(r["diagram_type"], r["code"], srng)
        if not options:
            continue
        kinds = sorted({k for k, _, _ in options}, key=lambda k: (used.get((r["diagram_type"], k), 0), k))
        kind, code, desc = srng.choice([o for o in options if o[0] == kinds[0]])
        engine = ENGINE_FOR[r["diagram_type"]]
        wrong_img, right_img = png(engine, code), png(engine, r["code"])
        if not (wrong_img and right_img) or wrong_img == right_img:
            continue
        used[(r["diagram_type"], kind)] = used.get((r["diagram_type"], kind), 0) + 1
        head = (f'This diagram was drawn to help answer: "{r["question"]}"\n'
                "Does the diagram contain a mistake (a wrong or missing step or connection, a wrong fact, "
                "or a decision shape used for something that is not a question)?")
        add("synth", r, head, YES_NO, "A", wrong_img, code, variant="broken", mistake=desc,
            mistake_types=TYPE_OF[kind], mutation=kind)
        add("synth", r, head, YES_NO, "B", right_img, r["code"], variant="correct", mistake=None)

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "items.jsonl"
    # Items already answered must not change under the answers: keep the earlier options and letter
    # for any item whose id, image and question are the same.
    if path.exists():
        before = {i["id"]: i for i in (json.loads(l) for l in path.read_text().splitlines() if l.strip())}
        for it in items:
            old = before.get(it["id"])
            if old and (old["image"], old["prompt"]) == (it["image"], it["prompt"]):
                it["options"], it["answer"] = old["options"], old["answer"]
    with path.open("w") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    by_split = {s: sum(1 for i in items if i["split"] == s) for s in ("dev", "test")}
    log(f"{len(items)} items -> {path}  {counts}  {by_split}")
    return {"items": len(items), **counts, **by_split}


# The same checklist for every diagram, so it says what to look at without giving the answer.
CHECKLIST = """Check these one by one before answering:
1. Is every box connected to the rest of the diagram by an arrow?
2. Is every diamond a real yes/no question, with two labelled exits (for example Yes and No)?
3. Are the steps in the right order, and do loops go back to the right step?
4. Is each arrow or message between the right two things?
5. Are the facts and labels correct for the question?
6. Are there broken symbols such as $\\rightarrow$ or $\\div$?
Any one problem means the diagram has a mistake."""


def prompt_text(item: dict, with_code: bool = False, hint: bool = False, reason: bool = False) -> str:
    """The text sent with the image (or with the code instead of the image)."""
    body = item["prompt"]
    if hint and item["task"] in ("spot", "synth"):
        body = f"{body}\n\n{CHECKLIST}"
    if with_code:
        body = f"Diagram code:\n```\n{item['code']}\n```\n\n{body}"
    opts = "\n".join(f"{l}. {o}" for l, o in zip(LETTERS, item["options"]))
    if reason:
        return f"{body}\n\n{opts}\n\nWork through it, then end with a last line of the form 'Answer: <letter>'."
    return f"{body}\n\n{opts}\n\nAnswer with the letter only."


FINAL = re.compile(r"(?:FINAL\s+)?ANSWER\s*(?:IS)?\s*[:\-]?\s*[*_(\s]*([A-D])\b")


def final_letter(reply: str) -> str | None:
    """The answer a long, reasoned reply ends on: the last 'Answer: X', else a last line that is only a letter."""
    text = (reply or "").upper()
    if found := FINAL.findall(text):
        return found[-1]
    for line in reversed([l.strip(" *_.()") for l in text.splitlines() if l.strip()]):
        if re.fullmatch(r"[A-D]", line):
            return line
        break
    return None


def grade(item: dict, reply: str) -> bool:
    text = (reply or "").strip().upper()
    lead = re.match(r"[*_\s]*([A-D])(?:[.):*]|$|\s+(?:YES|NO)\b)", text)  # "A." / "B)" / "A Yes", not "A diamond"
    if len(text) > 40 and not lead:  # a reasoned reply: only its final answer counts
        return final_letter(text) == item["answer"]
    if lead:
        return lead.group(1) == item["answer"]
    if item["task"] in ("spot", "synth") and (yn := re.match(r"\W*(YES|NO)\b", text)):
        return ("A" if yn.group(1) == "YES" else "B") == item["answer"]
    m = re.search(r"\b([A-D])\b", text)
    return bool(m) and m.group(1) == item["answer"]
