"""SQLite index of samples + review status, exports, and a static review gallery."""

import csv
import os
import html
import json
import sqlite3
from pathlib import Path

COLUMNS = ["audience", "subject", "topic", "diagram_type", "difficulty", "style", "question", "answer", "explanation", "title",
           "engine", "code", "render_ok", "render_path", "render_error", "attempts", "generator", "auto_repaired",
           "judge_ok", "judge_score", "judge_reason", "judge_model", "duplicate_of", "dedup_method"]


def connect(db: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    cols = ", ".join(f"{c}" for c in COLUMNS)
    con.execute(f"""CREATE TABLE IF NOT EXISTS samples (
        id INTEGER PRIMARY KEY, run TEXT, {cols},
        review TEXT DEFAULT 'pending', created TEXT DEFAULT CURRENT_TIMESTAMP)""")
    have = {r[1] for r in con.execute("PRAGMA table_info(samples)")}
    for c in COLUMNS:
        if c not in have:  # older databases: add new columns in place, keep data
            con.execute(f"ALTER TABLE samples ADD COLUMN {c}")
    return con


def used_seeds(con: sqlite3.Connection) -> set:
    from .seeds import seed_key
    return {seed_key(dict(r)) for r in con.execute(
        "SELECT audience, subject, topic, diagram_type, difficulty, style FROM samples")}


def mark_cross_run_duplicates(con: sqlite3.Connection, rows: list[dict]) -> int:
    """Flag new rows whose question or diagram code exactly repeats an existing sample."""
    from .steps import normalize_code
    seen_q, seen_c = {}, {}
    for r in con.execute("SELECT id, question, code FROM samples"):
        seen_q.setdefault(normalize_code(r["question"]), r["id"])
        seen_c.setdefault(normalize_code(r["code"]), r["id"])
    n = 0
    for r in rows:
        if r.get("duplicate_of") is not None:
            continue
        hit = seen_q.get(normalize_code(r.get("question"))) or seen_c.get(normalize_code(r.get("code")))
        if hit and r.get("question"):
            r["duplicate_of"], n = -hit, n + 1  # negative = duplicate of an earlier run's sample id
    return n


def insert(con: sqlite3.Connection, run: str, rows: list[dict]) -> None:
    ph = ", ".join("?" for _ in COLUMNS)
    con.executemany(
        f"INSERT INTO samples (run, {', '.join(COLUMNS)}) VALUES (?, {ph})",
        [[run] + [r.get(c) for c in COLUMNS] for r in rows],
    )
    con.commit()


def accepted(con: sqlite3.Connection, include_pending: bool = True) -> list[dict]:
    # A reviewer's accept overrides the local judge; a reviewer's reject always wins.
    pending = "OR (review='pending' AND judge_ok=1)" if include_pending else ""
    q = f"""SELECT * FROM samples WHERE render_ok=1 AND duplicate_of IS NULL
            AND (review='accepted' {pending}) ORDER BY id"""
    return [dict(r) for r in con.execute(q)]


def export(rows: list[dict], out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / "dataset.jsonl", out / "dataset.csv"]
    with paths[0].open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if rows:
        with paths[1].open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    try:
        import pandas as pd

        pd.DataFrame(rows).to_parquet(out / "dataset.parquet")
        paths.append(out / "dataset.parquet")
    except Exception:
        pass
    return paths


def gallery(rows: list[dict], out: Path) -> Path:
    """Static HTML page to eyeball samples (images are referenced by relative path)."""
    cards = []
    for r in rows:
        status = ("ok" if r["render_ok"] and r["judge_ok"] and r["duplicate_of"] is None
                  else "dup" if r["duplicate_of"] is not None else "fail")
        img = ""
        if r["render_path"]:
            rel = os.path.relpath(r["render_path"], out.parent.resolve())
            img = f'<img src="{html.escape(str(rel))}" loading="lazy">'
        cards.append(f"""<article class="{status}"><header>#{r['id']} · {html.escape(r['audience'] or '')} · {html.escape(r['subject'] or '')} · {html.escape(r['diagram_type'])}
· {html.escape(r['difficulty'])} · judge {r['judge_score'] or '-'} · {status}</header>
<h3>{html.escape(r['question'] or '(no question)')}</h3>{img}
<p><b>Answer:</b> {html.escape(r['answer'] or '')}</p>
<details><summary>code / notes</summary><pre>{html.escape(r['code'] or '')}</pre>
<p>{html.escape(r['render_error'] or '')} {html.escape(r['judge_reason'] or '')}</p></details></article>""")
    out.write_text(f"""<!doctype html><meta charset="utf-8"><title>Diagram QA review</title>
<style>body{{font:14px system-ui;margin:2rem;background:#f6f6f4}}article{{background:#fff;border-left:4px solid #999;
padding:1rem;margin:0 0 1rem;max-width:960px}}.ok{{border-color:#2a7}}.fail{{border-color:#c33}}.dup{{border-color:#c90}}
header{{color:#666;font-size:12px}}img{{max-width:100%;max-height:520px;display:block;margin:.5rem 0}}pre{{white-space:pre-wrap}}</style>
<h1>Diagram QA review ({len(rows)} samples)</h1>{''.join(cards)}""")
    return out
