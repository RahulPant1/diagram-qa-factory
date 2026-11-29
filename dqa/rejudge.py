"""Second judging pass with a bigger model, run after generation so the two models never swap on the GPU.

It can only FAIL samples, never pass them: it re-checks rendered, non-duplicate, still-pending
engineer samples that the first judge passed, and a failing verdict replaces the sample's judge_*
columns. (A test showed a lenient bigger judge passing dozens of rightly-failed samples.)
With include_reviewed it also judges already-reviewed samples, but only records the verdicts in
`judgements`, to measure the judge against the reviewer; it never touches those samples.
"""

import json
import time

from .steps import judge_row


def ensure_table(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS judgements (
        id INTEGER PRIMARY KEY, sample_id INTEGER, model TEXT, ok INTEGER, score INTEGER,
        reason TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)""")


def select(con, model: str, audiences: list[str], include_reviewed: bool = False) -> list[dict]:
    marks = ",".join("?" * len(audiences))
    reviewed = "AND (review!='pending' OR judge_ok=1)" if include_reviewed else "AND review='pending' AND judge_ok=1"
    return [dict(r) for r in con.execute(
        f"""SELECT * FROM samples WHERE render_ok=1 AND duplicate_of IS NULL AND audience IN ({marks})
            {reviewed} AND id NOT IN (SELECT sample_id FROM judgements WHERE model=?) ORDER BY id""",
        [*audiences, model])]


def as_generated(con, row: dict) -> dict:
    """A reviewed sample as Gemma wrote it: reviewer fixes are undone using the stored originals."""
    if row["review"] == "pending":
        return row
    orig = con.execute("SELECT original FROM reviews WHERE sample_id=? ORDER BY id LIMIT 1", (row["id"],)).fetchone()
    return {**row, **json.loads(orig[0] or "{}")} if orig else row


def label(model: str, think: bool) -> str:
    return f"{model}+think" if think else model


def run(con, model: str, audiences: list[str], include_reviewed: bool = False, think: bool = False,
        log=print) -> dict:
    ensure_table(con)
    name = label(model, think)
    rows = select(con, name, audiences, include_reviewed)
    counts = {"checked": 0, "newly_failed": 0}
    start = time.time()
    for i, row in enumerate(rows, 1):
        verdict = judge_row(model, as_generated(con, row), strict=True, think=think)
        con.execute("INSERT INTO judgements (sample_id, model, ok, score, reason) VALUES (?,?,?,?,?)",
                    (row["id"], name, int(verdict["judge_ok"]), verdict["judge_score"], verdict["judge_reason"]))
        counts["checked"] += 1
        if row["review"] == "pending" and row["judge_ok"] and not verdict["judge_ok"]:
            con.execute("UPDATE samples SET judge_ok=0, judge_score=?, judge_reason=?, judge_model=? WHERE id=?",
                        (verdict["judge_score"], verdict["judge_reason"], name, row["id"]))
            counts["newly_failed"] += 1
        con.commit()
        if i % 10 == 0 or i == len(rows):
            log(f"  {i}/{len(rows)} judged ({time.time() - start:.0f}s)")
    return counts


def agreement(con, model: str) -> dict | None:
    """How the judge compares with the outside reviewer: 'ok' should pass, 'fix'/'bad' should fail."""
    rows = con.execute("""SELECT j.ok, r.verdict FROM judgements j
        JOIN (SELECT sample_id, verdict FROM reviews WHERE id IN (SELECT MAX(id) FROM reviews GROUP BY sample_id)) r
        ON r.sample_id = j.sample_id WHERE j.model=? AND r.verdict IN ('ok','fix','bad')""", (model,)).fetchall()
    if not rows:
        return None
    c = {"reviewed": len(rows),
         "passed_ok": sum(1 for ok, v in rows if ok and v == "ok"),
         "failed_ok": sum(1 for ok, v in rows if not ok and v == "ok"),
         "caught_problem": sum(1 for ok, v in rows if not ok and v != "ok"),
         "missed_problem": sum(1 for ok, v in rows if ok and v != "ok")}
    return c
