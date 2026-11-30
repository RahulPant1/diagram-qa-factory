"""Break a correct diagram in one known way, for the synthetic spot task.

Each mutation edits the diagram code, then re-reads it with the same parsers
the read task uses and checks that exactly the intended change happened (same
labels, one edge moved). Anything that fails the check is skipped, so a broken
diagram never silently equals the original.

    reverse     one arrow points the other way                     (wiring)
    rewire      a message goes to a different participant          (wiring, sequence only by default)
    shape       a plain step drawn as a decision diamond           (shape, flowcharts only)
    move_leaf   a mind-map leaf put under another branch           (wiring)
    swap_event  two timeline events trade periods                  (wrong_fact)
"""

import random
import re
from collections import Counter

from .bench import ARROW, SEQ_MSG, dot_graph, flow_graph, mindmap_questions, timeline_questions

TYPE_OF = {"reverse": "wiring", "rewire": "wiring", "shape": "shape", "move_leaf": "wiring",
           "swap_event": "wrong_fact"}

SEQ_LINE = re.compile(r"^(\s*)([^\s:>-][^:>]*?)\s*(-->>|->>|-->|->|--x|-x|--\)|-\))\s*([^:+\-][^:]*?)\s*:\s*(.+)$")
DOT_EDGE = re.compile(r'^(\s*)"?(\w+)"?\s*->\s*"?(\w+)"?(\s*\[[^\]]*\])?\s*;?\s*$')
SHAPE_DEF = r"(\(\(.*?\)\)|\[\[.*?\]\]|\[\(.*?\)\]|\{\{.*?\}\}|\{.*?\}|\[.*?\]|\(.*?\)|>.*?\])"


def _edges_changed(before, after, removed, added) -> bool:
    return Counter(after) == Counter(before) - Counter([removed]) + Counter([added])


# --- Mermaid flowcharts (flowchart, architecture) ---

def _flow_edge_lines(code):
    lines = code.splitlines()
    for i, line in enumerate(lines[1:], 1):
        s = line.strip()
        if not s or ";" in s or "&" in s or s.startswith("%%"):
            continue
        if len(ARROW.findall(s)) == 1 and (m := ARROW.search(s)):
            yield i, lines, m


def flow_mutations(code, rng, kinds):
    labels, edges = flow_graph(code)
    out = []
    for i, lines, m in _flow_edge_lines(code):
        line = lines[i]
        indent = line[: len(line) - len(line.lstrip())]
        s = line.strip()
        left, right = s[: m.start()].strip(), s[m.end():].strip()
        mid = m.group(0).strip()
        old = flow_graph("\n".join([lines[0], s]))[1]
        if len(old) != 1:
            continue
        a, b, el = old[0]
        if "reverse" in kinds and (b, a) not in {(x, y) for x, y, _ in edges}:
            new = lines[:i] + [f"{indent}{right} {mid} {left}"] + lines[i + 1:]
            out.append(("reverse", "\n".join(new), (a, b, el), (b, a, el)))
        if "rewire" in kinds:
            succ = {y for x, y, _ in edges if x == a} | {x for x, y, _ in edges if y == a}
            choices = [c for c in labels if c not in succ | {a, b} and labels.get(c)]
            if choices:
                c = rng.choice(choices)
                new = lines[:i] + [f"{indent}{left} {mid} {c}"] + lines[i + 1:]
                out.append(("rewire", "\n".join(new), (a, b, el), (a, c, el)))
    if "shape" in kinds:
        outdeg = Counter(x for x, _, _ in edges)
        for node, label in labels.items():
            if outdeg[node] != 1 or "?" in label or '"' in label or not label:
                continue
            m = re.search(rf"(?<![\w-]){re.escape(node)}{SHAPE_DEF}", code)
            if not m or m.group(1).startswith("{"):
                continue
            new = code[: m.start()] + f'{node}{{"{label}"}}' + code[m.end():]
            out.append(("shape", new, node, None))
    good = []
    for kind, new, removed, added in out:
        nl, ne = flow_graph(new)
        if nl != labels:
            continue
        if kind == "shape":
            if Counter(ne) == Counter(edges) and re.search(rf"(?<![\w-]){re.escape(removed)}\{{", new):
                good.append((kind, new, f'"{labels[removed]}" drawn as a decision'))
        elif _edges_changed(edges, ne, removed, added):
            good.append((kind, new, f'"{labels[removed[0]]}" -> "{labels[added[1]]}" instead of '
                                    f'"{labels[removed[0]]}" -> "{labels[removed[1]]}"' if kind == "rewire"
                         else f'arrow reversed: "{labels[removed[1]]}" -> "{labels[removed[0]]}"'))
    return good


# --- Graphviz (neural_network) ---

def dot_mutations(code, rng, kinds):
    labels, edges = dot_graph(code)
    lines = code.splitlines()
    out = []
    for i, line in enumerate(lines):
        m = DOT_EDGE.match(line)
        if not m:
            continue
        ind, a, b, attrs = m.group(1), m.group(2), m.group(3), m.group(4) or ""
        if "reverse" in kinds and (b, a) not in {(x, y) for x, y, _ in edges}:
            out.append(("reverse", lines[:i] + [f"{ind}{b} -> {a}{attrs};"] + lines[i + 1:], (a, b, ""), (b, a, "")))
        if "rewire" in kinds:
            near = {y for x, y, _ in edges if x == a} | {x for x, y, _ in edges if y == a}
            choices = [c for c in labels if c not in near | {a, b}]
            if choices:
                c = rng.choice(choices)
                out.append(("rewire", lines[:i] + [f"{ind}{a} -> {c}{attrs};"] + lines[i + 1:], (a, b, ""), (a, c, "")))
    good = []
    for kind, new_lines, removed, added in out:
        new = "\n".join(new_lines)
        nl, ne = dot_graph(new)
        if nl == labels and _edges_changed(edges, ne, removed, added):
            x, y, _ = removed
            desc = (f'arrow reversed: "{labels[y]}" -> "{labels[x]}"' if kind == "reverse"
                    else f'"{labels[x]}" -> "{labels[added[1]]}" instead of -> "{labels[y]}"')
            good.append((kind, new, desc))
    return good


# --- Sequence diagrams ---

def seq_mutations(code, rng, kinds):
    lines = code.splitlines()
    msgs = [(i, m) for i, l in enumerate(lines) if (m := SEQ_LINE.match(l))]
    parts = sorted({m.group(2).strip() for _, m in msgs} | {m.group(4).strip() for _, m in msgs})
    out = []
    for i, m in msgs:
        ind, a, arrow, b, text = m.group(1), m.group(2).strip(), m.group(3), m.group(4).strip(), m.group(5)
        if a == b or [mm.group(5) for _, mm in msgs].count(text) > 1:
            continue
        if "reverse" in kinds:
            out.append(("reverse", lines[:i] + [f"{ind}{b}{arrow}{a}: {text}"] + lines[i + 1:],
                        f'"{text}" sent by {b} to {a} instead of {a} to {b}'))
        if "rewire" in kinds:
            others = [p for p in parts if p not in (a, b)]
            if others:
                c = rng.choice(others)
                out.append(("rewire", lines[:i] + [f"{ind}{a}{arrow}{c}: {text}"] + lines[i + 1:],
                            f'"{text}" sent to {c} instead of {b}'))
    good = []
    for kind, new_lines, desc in out:
        new = "\n".join(new_lines)
        before = Counter(m.groups() for l in lines if (m := SEQ_MSG.match(l)))
        after = Counter(m.groups() for l in new_lines if (m := SEQ_MSG.match(l)))
        if sum(before.values()) == sum(after.values()) and sum((before - after).values()) == 1:
            good.append((kind, new, desc))
    return good


# --- Mind maps and timelines ---

def mindmap_mutations(code, rng, kinds):
    if "move_leaf" not in kinds:
        return []
    before = dict((q, right) for q, right, _ in mindmap_questions(code))
    lines = code.splitlines()
    ind = [len(l) - len(l.lstrip()) if l.strip() else None for l in lines]
    body = [i for i in range(1, len(lines)) if ind[i] is not None and not lines[i].strip().startswith("::")]
    if len(body) < 3:
        return []
    root = ind[body[0]]
    levels = sorted({ind[i] for i in body if ind[i] > root})
    if len(levels) < 2:
        return []
    branch_lines = [i for i in body if ind[i] == levels[0]]
    good = []
    for i in body:
        if ind[i] <= levels[0]:
            continue
        nxt = next((j for j in body if j > i), None)
        if nxt is not None and ind[nxt] > ind[i]:
            continue  # has children
        for q in branch_lines:
            own = max(b for b in branch_lines if b < i)
            if q == own:
                continue
            leaf = lines[i]
            rest = lines[:i] + lines[i + 1:]
            at = q + 1 if q < i else q
            new = "\n".join(rest[:at] + [leaf] + rest[at:])
            after = dict((qq, r) for qq, r, _ in mindmap_questions(new))
            changed = [k for k in before if after.get(k) != before[k]]
            if len(changed) == 1 and set(after) == set(before):
                good.append(("move_leaf", new, f'"{leaf.strip()}" moved under "{lines[q].strip()}"'))
    return good


def timeline_mutations(code, rng, kinds):
    if "swap_event" not in kinds:
        return []
    before = {q: r for q, r, _ in timeline_questions(code)}
    lines = code.splitlines()
    rows = []
    for i, l in enumerate(lines[1:], 1):
        s = l.strip()
        if s.startswith(("title", "section")) or " : " not in s:
            continue
        period, *evs = [p.strip() for p in s.split(" : ")]
        rows += [(i, period, e) for e in evs if e]
    good = []
    for x in range(len(rows)):
        for y in range(x + 1, len(rows)):
            (i, p, e), (j, q, f) = rows[x], rows[y]
            if p == q or i == j or lines[i].count(e) != 1 or lines[j].count(f) != 1:
                continue
            new_lines = list(lines)
            new_lines[i] = lines[i].replace(e, f)
            new_lines[j] = lines[j].replace(f, e)
            new = "\n".join(new_lines)
            after = {k: v for k, v in ((qq, r) for qq, r, _ in timeline_questions(new))}
            if set(after) == set(before) and sum(after[k] != before[k] for k in before) == 2:
                good.append(("swap_event", new, f'"{e}" put in {q} and "{f}" in {p}'))
    return good


# "rewire" is off for box-and-arrow diagrams: moving an arrow to another box often makes a sensible
# flow (a retry loop, a skipped step), so the "broken" diagram may not be wrong. A message sent to the
# wrong participant in a sequence diagram almost always is.
KINDS_FOR = {"flowchart": ("reverse", "shape"), "architecture": ("reverse", "shape"),
             "neural_network": ("reverse",), "sequence": ("reverse", "rewire"),
             "mindmap": ("move_leaf",), "timeline": ("swap_event",)}


def mutations(diagram_type, code, rng, kinds=None):
    """Every valid single mutation of this diagram: [(kind, new_code, description)]."""
    kinds = kinds or KINDS_FOR.get(diagram_type, ())
    if diagram_type in ("flowchart", "architecture"):
        return flow_mutations(code, rng, kinds)
    if diagram_type == "neural_network":
        return dot_mutations(code, rng, kinds)
    if diagram_type == "sequence":
        return seq_mutations(code, rng, kinds)
    if diagram_type == "mindmap":
        return mindmap_mutations(code, rng, kinds)
    if diagram_type == "timeline":
        return timeline_mutations(code, rng, kinds)
    return []


def pick(diagram_type, code, rng):
    """One mutation, choosing the kind first so every kind gets used, or None."""
    options = mutations(diagram_type, code, rng)
    if not options:
        return None
    kind = rng.choice(sorted({k for k, _, _ in options}))
    return rng.choice([o for o in options if o[0] == kind])
