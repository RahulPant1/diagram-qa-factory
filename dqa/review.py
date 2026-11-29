"""Bulk review by an outside reviewer (e.g. Claude), kept token-efficient.

pack:  writes compact JSONL chunks with only what a reviewer needs (no renders, no metadata).
apply: reads the reviewer's JSONL replies. Each line is one of
         {"id": 12, "v": "ok"}
         {"id": 13, "v": "bad", "note": "why"}
         {"id": 14, "v": "fix", "note": "what changed", "ans": "...", "code": "..."}
       Only changed fields are sent for a fix (q, ans, exp, code). Fixed code is re-rendered;
       if it no longer renders, the fix is refused and the sample is left as it was.
       The original fields are kept in the reviews table.
"""

import json
from pathlib import Path

from .renderers import render

SHORT = {"q": "question", "ans": "answer", "exp": "explanation", "code": "code"}

INSTRUCTIONS = """Review each sample (question, answer, explanation and diagram code) for correctness.
Reply with one JSON object per line, nothing else:
  {"id": N, "v": "ok"}                                    correct as is
  {"id": N, "v": "fix", "note": "<=12 words", <changed fields only: q, ans, exp, code>}
  {"id": N, "v": "bad", "note": "<=12 words"}             not worth fixing
Fix small factual slips, text/diagram mismatches and misused decision diamonds; keep the
audience level (10-15 year olds for "student"). Return full replacement text for each field you change.
"""


def ensure_table(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY, sample_id INTEGER, reviewer TEXT, verdict TEXT, note TEXT,
        changes TEXT, original TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)""")


def pack(con, out_dir: Path, chunk: int = 25, scope: str = "kept") -> list[Path]:
    where = {"kept": "render_ok=1 AND judge_ok=1 AND duplicate_of IS NULL",
             "rendered": "render_ok=1 AND duplicate_of IS NULL"}[scope]
    rows = [dict(r) for r in con.execute(
        f"SELECT * FROM samples WHERE {where} AND review='pending' ORDER BY id")]
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("pack_*.jsonl"):
        old.unlink()
    paths = []
    for i in range(0, len(rows), chunk):
        p = out_dir / f"pack_{i // chunk + 1:03}.jsonl"
        with p.open("w") as f:
            for r in rows[i:i + chunk]:
                lvl = r["difficulty"] if r["audience"] == "student" else f"engineer/{r['difficulty']}"
                f.write(json.dumps({"id": r["id"], "t": r["diagram_type"], "lvl": lvl,
                                    "q": r["question"], "ans": r["answer"], "exp": r["explanation"],
                                    "code": r["code"]}, ensure_ascii=False) + "\n")
        paths.append(p)
    (out_dir / "INSTRUCTIONS.txt").write_text(INSTRUCTIONS)
    return paths


def apply(con, reply: Path, reviewer: str, render_dir: Path) -> dict:
    ensure_table(con)
    counts = {"ok": 0, "fix": 0, "bad": 0, "fix_refused": 0, "skipped": 0}
    for line in reply.read_text().splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        item = json.loads(line)
        row = con.execute("SELECT * FROM samples WHERE id=?", (item["id"],)).fetchone()
        if row is None or item.get("v") not in ("ok", "fix", "bad"):
            counts["skipped"] += 1
            continue
        v, note = item["v"], item.get("note")
        changes = {SHORT[k]: item[k] for k in SHORT if k in item and item[k] != row[SHORT[k]]}
        original = {k: row[k] for k in changes}
        if v == "fix" and changes:
            updates = dict(changes)
            if "code" in changes:
                res = render(row["engine"], changes["code"], render_dir)
                if not res.ok:
                    counts["fix_refused"] += 1
                    con.execute("INSERT INTO reviews (sample_id, reviewer, verdict, note, changes, original)"
                                " VALUES (?,?,?,?,?,?)", (row["id"], reviewer, "fix_refused",
                                                          res.error, json.dumps(changes), "{}"))
                    continue
                updates["code"] = res.repaired_code or changes["code"]
                updates["render_path"] = res.path
            sets = ", ".join(f"{k}=?" for k in updates)
            con.execute(f"UPDATE samples SET {sets}, review='accepted' WHERE id=?",
                        [*updates.values(), row["id"]])
        else:
            con.execute("UPDATE samples SET review=? WHERE id=?",
                        ("rejected" if v == "bad" else "accepted", row["id"]))
        con.execute("INSERT INTO reviews (sample_id, reviewer, verdict, note, changes, original)"
                    " VALUES (?,?,?,?,?,?)", (row["id"], reviewer, v, note,
                                              json.dumps(changes, ensure_ascii=False),
                                              json.dumps(original, ensure_ascii=False)))
        counts[v] += 1
    con.commit()
    return counts
