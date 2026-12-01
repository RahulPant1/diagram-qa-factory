"""CLI: generate a batch, then report / export / build the review page.

  uv run python -m dqa.run generate -n 20
  uv run python -m dqa.run rejudge          # bigger judge for engineer samples
  uv run python -m dqa.run report
  uv run python -m dqa.run export
"""

import argparse
import collections
import datetime as dt
from pathlib import Path

DATA = Path("data")
DB = DATA / "samples.db"


def generate(args) -> None:
    from distilabel.pipeline import Pipeline
    from distilabel.steps import LoadDataFromDicts

    from . import store
    from .seeds import STYLES, build_seeds
    from .steps import EmbeddingDedup, GenerateAndRender, JudgeConsistency

    con = store.connect(DB)
    if args.retry_missing_engine:
        # Rows that failed only because a renderer wasn't installed: rerun the same seeds.
        cols = "audience, subject, topic, diagram_type, difficulty, style"
        where = "render_error LIKE '%not installed%'"
        seeds = [dict(r) for r in con.execute(f"SELECT {cols} FROM samples WHERE {where}")]
        con.execute(f"DELETE FROM samples WHERE {where}")
        con.commit()
    else:
        seeds = build_seeds(args.n, args.types, args.seed, args.audience, exclude=store.used_seeds(con),
                            subjects=args.subjects,
                            styles=[STYLES[i] for i in args.styles] if args.styles else None)
    print(f"{len(seeds)} new seeds")
    run = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    # Name the pipeline after its seeds and settings: the same batch resumes from cache,
    # a different batch never reuses another batch's cached rows.
    import hashlib, json
    key = hashlib.sha1(json.dumps([seeds, args.model, args.judge_model, args.retries],
                                  sort_keys=True).encode()).hexdigest()[:10]
    with Pipeline(name=f"diagram-qa-{key}", cache_dir=str(DATA / "cache")) as pipe:
        load = LoadDataFromDicts(data=seeds, batch_size=4)
        gen = GenerateAndRender(model=args.model, out_dir=str((DATA / "renders").resolve()),
                                max_retries=args.retries, input_batch_size=4)
        judge = JudgeConsistency(model=args.judge_model or args.model, input_batch_size=4)
        dedup = EmbeddingDedup(embed_model=args.embed_model)
        load >> gen >> judge >> dedup
    distiset = pipe.run(use_cache=not args.no_cache)
    rows = distiset["default"]["train"].to_list()
    dups = store.mark_cross_run_duplicates(con, rows)
    store.insert(con, run, rows)
    print(f"{dups} duplicates of earlier runs")
    distiset.save_to_disk(str(DATA / "distisets" / run))
    print(f"run {run}: stored {len(rows)} rows")
    report(args, run=run)


def report(args, run: str | None = None) -> None:
    from . import store

    con = store.connect(DB)
    run = run or getattr(args, "run", None)
    q = "SELECT * FROM samples" + (" WHERE run=?" if run else "")
    rows = [dict(r) for r in con.execute(q, (run,) if run else ())]
    by = collections.defaultdict(list)
    for r in rows:
        by[r["diagram_type"]].append(r)
    print(f"\n{'type':16}{'n':>4}{'render':>9}{'1st try':>9}{'judge':>8}{'unique':>8}{'final':>7}")
    for t, rs in sorted(by.items()):
        n = len(rs)
        ok = [r for r in rs if r["render_ok"]]
        first = sum(1 for r in ok if r["attempts"] == 1)
        jd = [r for r in ok if r["judge_ok"]]
        final = [r for r in jd if r["duplicate_of"] is None]
        print(f"{t:16}{n:>4}{len(ok)/n:>9.0%}{first/n:>9.0%}{len(jd)/n:>8.0%}"
              f"{(n - sum(r['duplicate_of'] is not None for r in rs))/n:>8.0%}{len(final):>7}")
    errs = collections.Counter((r["render_error"] or "").splitlines()[0][:70]
                               for r in rows if not r["render_ok"])
    if errs:
        print("\ntop render errors:")
        for e, c in errs.most_common(5):
            print(f"  {c:>3}  {e}")
    out = store.gallery(rows, DATA / "review.html")
    print(f"\nreview page: {out.resolve()}")


def export(args) -> None:
    from . import store

    con = store.connect(DB)
    rows = store.accepted(con, include_pending=not args.accepted_only)
    for p in store.export(rows, DATA / "export"):
        print(p.resolve())
    print(f"{len(rows)} samples exported")


def review_pack(args) -> None:
    from . import review, store

    con = store.connect(DB)
    paths = review.pack(con, DATA / "review", args.chunk, args.scope)
    print(f"{len(paths)} chunk(s) in {(DATA / 'review').resolve()} (see INSTRUCTIONS.txt)")


def review_apply(args) -> None:
    from . import review, store

    con = store.connect(DB)
    for f in args.files:
        print(f, review.apply(con, Path(f), args.reviewer, (DATA / "renders").resolve()))


def rejudge(args) -> None:
    from . import rejudge as rj, store

    con = store.connect(DB)
    print(f"rejudging {', '.join(args.audience)} samples with {args.model}")
    print(rj.run(con, args.model, args.audience, args.include_reviewed, args.think))
    if (a := rj.agreement(con, rj.label(args.model, args.think))):
        print("vs. reviewer:", a)


def bench_export(args) -> None:
    from . import bench, store

    bench.build(store.connect(DB), DATA / "bench", args.per_sample, args.seed)


def _bench(args):
    from . import bench_run, store

    con = store.connect(DB)
    bench_run.ensure_table(con)
    return bench_run, con, bench_run.load_items(DATA / "bench" / "items.jsonl")


def bench_send(args) -> None:
    import time

    br, con, items = _bench(args)
    for _ in range(args.batches):
        batch = br.send(con, items, args.gateway, args.model, args.mode, args.size, args.task, args.split,
                        args.types, args.think, args.max_tokens)
        if batch is None:
            break
        if args.wait or args.batches > 1:
            while br.collect(con, items, args.gateway, log=lambda *_: None)["still_running"]:
                time.sleep(10)
            br.status(con, items)
    if args.wait or args.batches > 1:
        br.report(con, items)


def bench_collect(args) -> None:
    br, con, items = _bench(args)
    br.collect(con, items, args.gateway)
    br.status(con, items)


def bench_status(args) -> None:
    br, con, items = _bench(args)
    br.status(con, items)


def bench_report(args) -> None:
    br, con, items = _bench(args)
    br.report(con, items, args.split)


def bench_confidence(args) -> None:
    from . import confidence

    _, con, items = _bench(args)
    confidence.report(con, items, args.model, args.agree)


def bench_scores(args) -> None:
    br, con, items = _bench(args)
    n = br.write_scores(con, items, args.out)
    print(f"wrote {n} rows to {args.out}")


def main() -> None:
    from .bench_run import MODES
    from .seeds import DIAGRAM_TYPES, SCHOOL

    ap = argparse.ArgumentParser(prog="dqa")
    sub = ap.add_subparsers(required=True)
    g = sub.add_parser("generate")
    g.add_argument("-n", type=int, default=20)
    g.add_argument("--types", nargs="*", choices=DIAGRAM_TYPES)
    g.add_argument("--audience", nargs="*", choices=["engineer", "student"])
    g.add_argument("--subjects", nargs="*", choices=["technology", *SCHOOL], help="only these subjects")
    g.add_argument("--styles", nargs="*", type=int, metavar="N",
                   help="only these question styles, by number in seeds.STYLES (0-based)")
    g.add_argument("--model", default="gemma4:e4b-it-q4_K_M")
    g.add_argument("--judge-model", default=None, help="defaults to --model; a stronger model is better")
    g.add_argument("--embed-model", default="nomic-embed-text")
    g.add_argument("--retries", type=int, default=2)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--no-cache", action="store_true")
    g.add_argument("--retry-missing-engine", action="store_true",
                   help="rerun seeds that failed only because a renderer was not installed")
    g.set_defaults(fn=generate)
    r = sub.add_parser("report")
    r.add_argument("--run")
    r.set_defaults(fn=report)
    e = sub.add_parser("export")
    e.add_argument("--accepted-only", action="store_true")
    e.set_defaults(fn=export)
    rj = sub.add_parser("rejudge", help="second judging pass with a bigger model")
    rj.add_argument("--model", default="qwen3:8b")
    rj.add_argument("--audience", nargs="+", choices=["engineer", "student"], default=["engineer"])
    rj.add_argument("--include-reviewed", action="store_true",
                    help="also judge reviewed samples, to measure the judge against the reviewer")
    rj.add_argument("--think", action="store_true", help="let the judge reason first (slower)")
    rj.set_defaults(fn=rejudge)
    rp = sub.add_parser("review-pack", help="compact JSONL chunks for an outside reviewer")
    rp.add_argument("--chunk", type=int, default=25)
    rp.add_argument("--scope", choices=["kept", "rendered"], default="kept")
    rp.set_defaults(fn=review_pack)
    ra = sub.add_parser("review-apply", help="apply reviewer replies (JSONL)")
    ra.add_argument("files", nargs="+")
    ra.add_argument("--reviewer", default="claude")
    ra.set_defaults(fn=review_apply)
    be = sub.add_parser("bench-export", help="multiple-choice items for vision models, graded by code")
    be.add_argument("--per-sample", type=int, default=2)
    be.add_argument("--seed", type=int, default=0)
    be.set_defaults(fn=bench_export)
    gw = "http://localhost:8000"
    bs = sub.add_parser("bench-send", help="send the next unsent items to one model as one gateway batch")
    bs.add_argument("--model", required=True)
    bs.add_argument("--size", type=int, default=50, help="items per gateway batch")
    bs.add_argument("--batches", type=int, default=1, help="send this many batches, one after another")
    bs.add_argument("--mode", choices=list(MODES), default="image",
                    help="show the PNG, the diagram code as text, or the PNG plus a checklist (spot task)")
    bs.add_argument("--task", choices=["read", "spot", "synth"])
    bs.add_argument("--split", choices=["dev", "test"])
    bs.add_argument("--types", nargs="*", choices=DIAGRAM_TYPES)
    bs.add_argument("--think", action="store_true")
    bs.add_argument("--max-tokens", type=int, default=20)
    bs.add_argument("--wait", action="store_true", help="wait for the batch and grade it")
    bs.add_argument("--gateway", default=gw)
    bs.set_defaults(fn=bench_send)
    for name, fn, help_ in [("bench-collect", bench_collect, "grade finished batches"),
                            ("bench-status", bench_status, "what has been sent and graded"),
                            ("bench-report", bench_report, "accuracy per model")]:
        x = sub.add_parser(name, help=help_)
        x.add_argument("--gateway", default=gw)
        x.add_argument("--split", choices=["dev", "test"])
        x.set_defaults(fn=fn)
    cf = sub.add_parser("bench-confidence", help="checked answers, voted confidence and abstaining (point modes)")
    cf.add_argument("--model", required=True)
    cf.add_argument("--agree", type=int, default=2, help="answer only when this many replies agree")
    cf.set_defaults(fn=bench_confidence)
    sc = sub.add_parser("bench-scores", help="write accuracy per model, mode, task, split and type as CSV")
    sc.add_argument("--out", default="results/bench_scores.csv")
    sc.set_defaults(fn=bench_scores)
    args = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    args.fn(args)


if __name__ == "__main__":
    main()
