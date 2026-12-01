"""Send benchmark items to the LLM gateway in small batches, then grade them.

Work is chunked on purpose: one `send` makes one gateway batch for one model
(default 50 items), so the GPU holds one model at a time and a run can be
stopped and picked up later. The `bench_answers` table remembers which items
each model has already been sent, so the next `send` takes the next unsent
ones.

    send     pick the next unsent items for a model, create one gateway batch
    collect  fetch finished batches from the gateway and grade the answers
    status   what has been sent, finished and graded, per model
    report   accuracy per model, by task, diagram type and audience
"""

import base64
import json
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

from . import confidence
from .bench import grade, prompt_text

# PNG; code as text; PNG + checklist; PNG + checklist + room to reason; PNG + must name the mistake (repeated samples)
MODES = ("image", "code", "hint", "reason", *confidence.POINT_MODES)


# Gateway failures that mean "the model never gave an answer"; anything else (memory, timeout) is retried.
NO_ANSWER = {"thinking_exhausted"}


def ensure_table(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS bench_answers (
        item_id TEXT, model TEXT, mode TEXT, batch_id TEXT, request_id TEXT,
        status TEXT DEFAULT 'sent', reply TEXT, correct INTEGER, error TEXT, seconds REAL,
        sent TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (item_id, model, mode))""")


def load_items(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def _http(url: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"gateway said {e.code}: {e.read().decode()[:300]}") from None
    except urllib.error.URLError as e:
        raise SystemExit(f"cannot reach the gateway at {url} ({e.reason}); is it running?") from None


def pick(con, items, model, mode, size, task=None, split=None, types=None) -> list[dict]:
    done = {r[0] for r in con.execute(
        "SELECT item_id FROM bench_answers WHERE model=? AND mode=? AND status != 'failed'", (model, mode))}
    chosen = [i for i in items if i["id"] not in done
              and (task is None or i["task"] == task)
              and (split is None or i["split"] == split)
              and (not types or i["diagram_type"] in types)]
    return chosen[:size]


def send(con, items, gateway, model, mode="image", size=50, task=None, split=None, types=None,
         think=False, max_tokens=20, log=print) -> str | None:
    ensure_table(con)
    chosen = pick(con, items, model, mode, size, task, split, types)
    if not chosen:
        log(f"nothing left to send for {model} ({mode}) with these filters")
        return None
    prompts = []
    for it in chosen:
        if mode in confidence.POINT_MODES:
            p = {"prompt": confidence.prompt_text(it)}
        else:
            p = {"prompt": prompt_text(it, with_code=(mode == "code"), hint=mode in ("hint", "reason"),
                                    reason=(mode == "reason"))}
        if mode != "code":
            p["images"] = [base64.b64encode(Path(it["image"]).read_bytes()).decode()]
        prompts.append(p)
    name = f"dqa-bench {model} {mode} {chosen[0]['id']}..{chosen[-1]['id']} ({len(chosen)})"
    batch = _http(f"{gateway}/api/batches", {"name": name, "prompts": prompts, "models": [model],
                                             "think": think, "max_tokens": max_tokens})
    detail = _http(f"{gateway}/api/batches/{batch['id']}")
    with con:
        # a failed earlier attempt for the same item is replaced
        for it, req in zip(chosen, detail["requests"]):
            con.execute("INSERT OR REPLACE INTO bench_answers (item_id, model, mode, batch_id, request_id)"
                        " VALUES (?,?,?,?,?)", (it["id"], model, mode, batch["id"], req["id"]))
    log(f"sent {len(chosen)} items to {model} ({mode}) as gateway batch {batch['id']}: {name}")
    return batch["id"]


def collect(con, items, gateway, log=print) -> dict:
    ensure_table(con)
    by_id = {i["id"]: i for i in items}
    pending = defaultdict(list)
    for r in con.execute("SELECT item_id, model, mode, batch_id, request_id FROM bench_answers WHERE status='sent'"):
        pending[r[3]].append(r)
    counts = {"graded": 0, "failed": 0, "still_running": 0}
    for batch_id, rows in pending.items():
        detail = _http(f"{gateway}/api/batches/{batch_id}")
        reqs = {r["id"]: r for r in detail["requests"]}
        with con:
            for item_id, model, mode, _, request_id in rows:
                ex = next((e for e in reqs.get(request_id, {}).get("executions", []) if e["model"] == model), None)
                if ex is None or ex["status"] in ("queued", "running"):
                    counts["still_running"] += 1
                    continue
                secs = (ex.get("execution_ms") or 0) / 1000
                key = (item_id, model, mode)
                if ex.get("error_code") in NO_ANSWER:
                    # A real outcome, not a glitch: the model never answered. Counted wrong, not retried.
                    con.execute("UPDATE bench_answers SET status='graded', reply='', correct=0, error=?, seconds=?"
                                " WHERE item_id=? AND model=? AND mode=?", (ex["error_code"], secs, *key))
                    counts["no_answer"] = counts.get("no_answer", 0) + 1
                elif ex["status"] == "completed" and item_id in by_id:
                    grader = confidence.grade if mode in confidence.POINT_MODES else grade
                    ok = grader(by_id[item_id], ex.get("response") or "")
                    con.execute("UPDATE bench_answers SET status='graded', reply=?, correct=?, seconds=?"
                                " WHERE item_id=? AND model=? AND mode=?", (ex["response"], int(ok), secs, *key))
                    counts["graded"] += 1
                else:
                    con.execute("UPDATE bench_answers SET status='failed', error=?, seconds=?"
                                " WHERE item_id=? AND model=? AND mode=?",
                                (f"{ex.get('error_code')}: {ex.get('error_detail') or ''}"[:300], secs, *key))
                    counts["failed"] += 1
    log(counts)
    return counts


def status(con, items, log=print) -> None:
    ensure_table(con)
    total = len(items)
    rows = con.execute("SELECT model, mode, CASE WHEN error IS NOT NULL AND status='graded' THEN 'no_answer'"
                       " ELSE status END, COUNT(*) FROM bench_answers GROUP BY 1,2,3 ORDER BY 1,2").fetchall()
    if not rows:
        log(f"nothing sent yet ({total} items available)")
        return
    table = defaultdict(dict)
    for model, mode, st, n in rows:
        table[(model, mode)][st] = n
    for (model, mode), c in table.items():
        sent = sum(c.values())
        extra = f"  (never answered {c['no_answer']})" if c.get("no_answer") else ""
        log(f"{model:28} {mode:6}  {sent}/{total} sent  graded {c.get('graded', 0) + c.get('no_answer', 0)}{extra}  "
            f"waiting {c.get('sent', 0)}  failed {c.get('failed', 0)}")


def report(con, items, split=None, log=print) -> dict:
    ensure_table(con)
    by_id = {i["id"]: i for i in items}
    acc = defaultdict(lambda: [0, 0])
    for item_id, model, mode, correct in con.execute(
            "SELECT item_id, model, mode, correct FROM bench_answers WHERE status='graded'"):
        it = by_id.get(item_id)
        if it is None or (split and it["split"] != split):
            continue
        for key in [("all",), ("task", it["task"]), ("type", it["diagram_type"]), ("audience", it["audience"])]:
            a = acc[(model, mode, *key)]
            a[0] += correct
            a[1] += 1
    models = sorted({k[:2] for k in acc})
    cols = sorted({k[2:] for k in acc}, key=lambda c: (c != ("all",), c))
    head = "model".ljust(30) + "".join(f"{('/'.join(c[1:]) or 'all')[:12]:>13}" for c in cols)
    log(head)
    for m in models:
        cells = []
        for c in cols:
            right, n = acc.get((*m, *c), (0, 0))
            cells.append(f"{(f'{100 * right / n:.0f}% ({n})' if n else '-'):>13}")
        log(f"{(m[0] + ' ' + m[1])[:29]:30}" + "".join(cells))
    log("chance: read about 25-33%, spot 50%")
    return {k: v for k, v in acc.items()}


SCORE_FIELDS = ["model", "mode", "task", "split", "diagram_type", "mistake_type", "items", "correct", "accuracy",
                "no_answer", "faulty_items", "found", "fixed_items", "passed"]
MISTAKE_TASKS = ("spot", "synth")


def scores(con, items) -> list[dict]:
    """Graded answers summed per model, mode and task: overall, per split, per diagram type and, for the
    mistake tasks, per mistake type ('all' = any).

    For spot and synth, `found` counts faulty diagrams (answer A) called faulty and `passed` counts correct
    ones (answer B) called correct. Rows for one mistake type hold only the faulty diagrams of that type
    (a diagram with two types counts in both). `no_answer` counts replies that never gave an answer."""
    ensure_table(con)
    by_id = {i["id"]: i for i in items}
    acc = defaultdict(lambda: dict.fromkeys(SCORE_FIELDS[6:], 0))
    for item_id, model, mode, correct, error in con.execute(
            "SELECT item_id, model, mode, correct, error FROM bench_answers WHERE status='graded'"):
        it = by_id.get(item_id)
        if it is None:
            continue
        keys = [("all", "all", "all"), (it["split"], "all", "all"), ("all", it["diagram_type"], "all")]
        if it["task"] in MISTAKE_TASKS and it["answer"] == "A":
            keys += [("all", "all", t) for t in (it.get("mistake_types") or "unlabelled").split(",")]
        for key in keys:
            a = acc[(model, mode, it["task"], *key)]
            a["items"] += 1
            a["correct"] += correct
            a["no_answer"] += error is not None
            if it["task"] in MISTAKE_TASKS:
                side = "faulty_items" if it["answer"] == "A" else "fixed_items"
                a[side] += 1
                a["found" if side == "faulty_items" else "passed"] += correct
    rows = []
    order = lambda k: (k[0], k[1], k[2], k[3] != "all", k[3], k[4] != "all", k[4], k[5] != "all", k[5])
    for key in sorted(acc, key=order):
        a = acc[key]
        rows.append(dict(zip(SCORE_FIELDS, key)) | a | {"accuracy": round(a["correct"] / a["items"], 4)})
    return rows


def write_scores(con, items, path: str | Path) -> int:
    import csv

    rows = scores(con, items)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, SCORE_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow(r if r["task"] in MISTAKE_TASKS else
                       r | {k: "" for k in ("faulty_items", "found", "fixed_items", "passed")})
    return len(rows)
