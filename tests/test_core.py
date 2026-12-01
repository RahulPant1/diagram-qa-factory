import shutil

import pytest

from dqa.renderers import clean_code, render
from dqa.schemas import DiagramQA
from dqa.seeds import build_seeds
from dqa.steps import structure_problem, mark_duplicates

mmdc = pytest.mark.skipif(not shutil.which("mmdc"), reason="mmdc not installed")
dot = pytest.mark.skipif(not shutil.which("dot"), reason="graphviz not installed")


def test_clean_code_strips_fences():
    assert clean_code("```mermaid\nflowchart TD\nA-->B\n```") == "flowchart TD\nA-->B"
    assert clean_code("  flowchart TD\nA-->B ") == "flowchart TD\nA-->B"


@mmdc
def test_mermaid_good_and_bad(tmp_path):
    assert render("mermaid", 'flowchart TD\nA["Start"] --> B{"Ok?"}', tmp_path).ok
    bad = render("mermaid", "flowchart TD\nA[[[ --> ", tmp_path)
    assert not bad.ok and bad.error


@dot
def test_graphviz_good_and_bad(tmp_path):
    assert render("graphviz", "digraph G { a -> b }", tmp_path).ok
    assert not render("graphviz", "digraph G { a -> ", tmp_path).ok


def test_schema_roundtrip():
    s = DiagramQA(question="q", answer="a", explanation="e", title="t", code="flowchart TD\nA-->B")
    assert DiagramQA.model_validate_json(s.model_dump_json()) == s


def test_seeds_unique_and_limited():
    rows = build_seeds(10, ["flowchart"])
    assert len(rows) == 10 and all(r["diagram_type"] == "flowchart" for r in rows)
    assert len({tuple(r.values()) for r in rows}) == 10


def test_dedup_exact_and_embedding():
    rows = [{"code": "A --> B"}, {"code": "a  -->   b"}, {"code": "X --> Y"}, {"code": "P --> Q"}]
    vecs = [[1, 0], [1, 0], [0, 1], [0.01, 1]]
    mark_duplicates(rows, vecs, 0.95)
    assert [r["duplicate_of"] for r in rows] == [None, 0, None, 2]


def test_repair_mermaid_quotes_special_labels():
    from dqa.renderers import repair_mermaid
    src = 'flowchart TD\nA[Start] --> C[mid = (low + high)/2]\nC --> D{Done?}\nE["ok (x)"]'
    out = repair_mermaid(src)
    assert 'C["mid = (low + high)/2"]' in out and "A[Start]" in out and 'E["ok (x)"]' in out


@mmdc
def test_render_auto_repairs(tmp_path):
    r = render("mermaid", "flowchart TD\nA[f(x) = 2^N] --> B[done]", tmp_path)
    assert r.ok and r.repaired_code


@mmdc
def test_render_repairs_nested_brackets(tmp_path):
    code = "flowchart TD\nB -- Yes --> C[mid = (low + high) / 2];\nC --> D{Array[mid] == target?};"
    r = render("mermaid", code, tmp_path)
    assert r.ok and 'D{"Array[mid] == target?"}' in r.repaired_code


def test_student_seeds_cover_subjects():
    rows = build_seeds(audiences=["student"])
    assert {r["subject"] for r in rows} >= {"science", "mathematics", "history", "geography"}
    assert {"mindmap", "timeline"} <= {r["diagram_type"] for r in rows}


@mmdc
def test_mindmap_and_timeline_render(tmp_path):
    assert render("mermaid", "mindmap\n  root((Matter))\n    Solid\n    Liquid\n    Gas", tmp_path).ok
    assert render("mermaid", "timeline\n    title Space\n    1957 : Sputnik\n    1969 : Moon landing", tmp_path).ok


@mmdc
def test_review_pack_and_apply(tmp_path):
    import json
    from dqa import review, store
    con = store.connect(tmp_path / "s.db")
    base = {"audience": "student", "subject": "science", "topic": "t", "diagram_type": "flowchart",
            "difficulty": "age 12-13", "engine": "mermaid", "render_ok": 1, "judge_ok": 1,
            "question": "q", "answer": "a", "explanation": "e", "code": "flowchart TD\nA-->B"}
    store.insert(con, "r1", [dict(base, question=f"q{i}") for i in range(4)])
    packs = review.pack(con, tmp_path / "rv", chunk=3)
    assert len(packs) == 2 and json.loads(packs[0].read_text().splitlines()[0])["q"] == "q0"
    reply = tmp_path / "reply.jsonl"
    reply.write_text("\n".join(json.dumps(x) for x in [
        {"id": 1, "v": "ok"}, {"id": 2, "v": "bad", "note": "wrong"},
        {"id": 3, "v": "fix", "ans": "better", "code": "flowchart TD\nA-->C"},
        {"id": 4, "v": "fix", "code": "flowchart TD\nA[[[ -->"}]))
    counts = review.apply(con, reply, "claude", tmp_path / "renders")
    assert counts["ok"] == 1 and counts["bad"] == 1 and counts["fix"] == 1 and counts["fix_refused"] == 1
    rows = {r["id"]: dict(r) for r in con.execute("SELECT * FROM samples")}
    assert rows[3]["answer"] == "better" and rows[3]["review"] == "accepted"
    assert rows[2]["review"] == "rejected" and rows[4]["review"] == "pending"
    assert [r["id"] for r in store.accepted(con)] == [1, 3, 4]
    orig = json.loads(con.execute("SELECT original FROM reviews WHERE sample_id=3").fetchone()[0])
    assert orig["answer"] == "a"


def test_styles_multiply_seeds_and_exclude_works():
    from dqa.seeds import seed_key
    rows = build_seeds()
    assert len(rows) > 1000
    used = {seed_key(rows[0])}
    assert seed_key(rows[0]) not in {seed_key(r) for r in build_seeds(exclude=used)}


def test_answer_problem():
    from dqa.steps import answer_problem
    code = "mindmap\n  root((A))\n    B"
    assert "diagram code" in answer_problem(code, code)
    assert "too short" in answer_problem("Solid Liquid Gas", code)
    assert answer_problem("Nouns", code, "exam-style question with a short, exact answer") is None
    assert answer_problem("Solids keep their shape because particles are fixed in place.", code) is None


def test_latex_problem():
    from dqa.schemas import DiagramQA
    from dqa.steps import latex_problem
    ok = DiagramQA(question="What is 6 x 8?", answer="48, costs $5", explanation="A -> B", title="t", code="flowchart TD")
    assert latex_problem(ok) is None
    bad = ok.model_copy(update={"answer": "Divide $\\rightarrow$ Multiply", "code": 'A["3 $\\div$ 4"]'})
    assert "answer, code" in latex_problem(bad)
    assert latex_problem(ok.model_copy(update={"explanation": "6 \times 8"})) is not None


def test_answer_problem_arrow_syntax():
    from dqa.steps import answer_problem
    assert "arrow syntax" in answer_problem("Client ->> LB: GET /resource\nLB ->> A: GET", "x")
    assert answer_problem("Erosion -> transportation -> deposition happens along the whole river.", "x") is None


def test_rejudge_selection_and_agreement(tmp_path, monkeypatch):
    from dqa import rejudge, store

    con = store.connect(tmp_path / "s.db")
    base = dict(subject="technology", topic="t", diagram_type="flowchart", difficulty="beginner",
                question="q", answer="a", explanation="e", engine="mermaid", code="flowchart TD", render_ok=1)
    store.insert(con, "r1", [{**base, "audience": "engineer", "judge_ok": 1},
                             {**base, "audience": "engineer", "judge_ok": 0},
                             {**base, "audience": "student", "judge_ok": 1}])
    monkeypatch.setattr(rejudge, "judge_row", lambda m, r, **k: {"judge_ok": r["id"] == 2, "judge_score": 3,
                                                                 "judge_reason": "x", "judge_model": m})
    counts = rejudge.run(con, "big", ["engineer"], log=lambda *_: None)
    assert counts == {"checked": 1, "newly_failed": 1}  # only first-judge passes are re-checked
    assert [r[0] for r in con.execute("SELECT judge_ok FROM samples ORDER BY id")] == [0, 0, 1]  # never passes
    assert rejudge.run(con, "big", ["engineer"], log=lambda *_: None)["checked"] == 0  # not judged twice


def test_structure_problem():
    ok = "flowchart TD\nA[Start] --> B{Ready?}\nB -->|Yes| C[Go]\nB -- No --> A"
    assert structure_problem("flowchart", ok) is None
    assert structure_problem("flowchart", "flowchart TD;A-->B{X?};B-->|Yes|C;B-->|No|A;") is None
    assert "not connected" in structure_problem("flowchart", "flowchart TD\nA[Start]\nB --> C")
    assert "diamonds" in structure_problem("flowchart", "flowchart TD\nA --> B{Ok?}\nB -- Yes --> C")
    seq = "sequenceDiagram\nparticipant Immune System\nparticipant Germ\nGerm->>Immune System: attacks\n"
    assert structure_problem("sequence", seq) is None
    assert "Patient" in structure_problem("sequence", seq + "Immune System->>Patient: protects\n")
    assert structure_problem("mindmap", "mindmap\n  root") is None


def test_bench_questions_and_grade():
    from dqa import bench
    code = "flowchart TD\nA[Start] --> B{Ready?}\nB -->|Yes| C[Go]\nB -->|No| D[Wait]\nD --> B\nC --> E[End]"
    qs = bench.read_questions("flowchart", code)
    yes = [q for q in qs if '"Yes" path from "Ready?"' in q[0]][0]
    assert yes[1] == "Go" and yes[2][0] == "Wait"  # the other branch is the first wrong option
    seq = "sequenceDiagram\nparticipant A as Alice\nparticipant B as Bob\nparticipant C as Carol\nA->>B: hi\n"
    assert ('In the diagram, who receives the message "hi"?', "Bob") in [(q, r) for q, r, _ in bench.seq_questions(seq)]
    mm = "mindmap\n  root((R))\n    X\n      x1\n    Y\n      y1\n    Z\n      z1\n"
    assert ('In the mind map, which main branch does "y1" belong to?', "Y") in [(q, r) for q, r, _ in bench.mindmap_questions(mm)]
    item = {"task": "read", "answer": "C"}
    assert bench.grade(item, "C") and bench.grade(item, "The answer is C.") and not bench.grade(item, "B")
    spot = {"task": "spot", "answer": "A"}
    assert bench.grade(spot, "Yes.") and bench.grade(spot, "A") and not bench.grade(spot, "No")


def test_bench_run_sends_in_chunks_and_grades(tmp_path, monkeypatch):
    import sqlite3
    from dqa import bench_run

    img = tmp_path / "a.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nx")
    items = [{"id": f"read-{n}-0", "task": "read", "split": "dev", "diagram_type": "flowchart",
              "audience": "student", "image": str(img), "code": "flowchart TD", "prompt": "Q?",
              "options": ["a", "b", "c", "d"], "answer": "B"} for n in range(5)]
    batches = {}

    def fake_http(url, body=None):
        if body is not None:
            bid = f"b{len(batches)}"
            batches[bid] = [{"id": f"{bid}-{i}", "executions": [{"model": body["models"][0], "status": "completed",
                            "response": "B" if i % 2 == 0 else "C", "execution_ms": 1000}]}
                            for i, _ in enumerate(body["prompts"])]
            assert all("images" in p for p in body["prompts"])
            return {"id": bid}
        bid = url.rsplit("/", 1)[1]
        return {"requests": batches[bid]}

    monkeypatch.setattr(bench_run, "_http", fake_http)
    con = sqlite3.connect(":memory:")
    bench_run.ensure_table(con)
    assert bench_run.send(con, items, "gw", "m", size=3, log=lambda *_: None) == "b0"
    assert bench_run.send(con, items, "gw", "m", size=3, log=lambda *_: None) == "b1"  # the next 2, not the same 3
    assert bench_run.send(con, items, "gw", "m", size=3, log=lambda *_: None) is None
    assert bench_run.collect(con, items, "gw", log=lambda *_: None) == {"graded": 5, "failed": 0, "still_running": 0}
    acc = bench_run.report(con, items, log=lambda *_: None)
    assert acc[("m", "image", "all")] == [3, 5]


def test_bench_skips_ambiguous_labels():
    from dqa import bench
    mm = "mindmap\n  root((R))\n    X\n      same\n    Y\n      same\n    Z\n      z1\n"
    assert all('"same"' not in q for q, _, _ in bench.mindmap_questions(mm))


def test_grade_reads_the_final_answer_of_long_replies():
    from dqa.bench import grade
    item = {"task": "spot", "answer": "A"}
    long = "A diamond should have two exits. Box C is not connected, so B is wrong.\n\nAnswer: A"
    assert grade(item, long)
    assert not grade(item, "A diamond should have two exits and it does. Everything is fine here.\n\n**Answer: B**")
    assert not grade(item, "Let's analyze the diagram step by step against the checklist: 1. Is every box")
    assert grade(item, "Long reasoning that goes on for quite a while about each box.\n**A**")
    assert grade(item, "A. Yes, it has a mistake.  The flowchart begins with a box that is not connected.")
    assert not grade({"task": "read", "answer": "C"}, "A diamond is used here, and the answer is plainly the one after it.")


def test_bench_scores_counts_found_and_passed():
    import sqlite3

    from dqa import bench_run

    con = sqlite3.connect(":memory:")
    bench_run.ensure_table(con)
    items = [{"id": "s1", "task": "spot", "split": "dev", "diagram_type": "flowchart", "answer": "A"},
             {"id": "s2", "task": "spot", "split": "test", "diagram_type": "flowchart", "answer": "B"}]
    con.executemany("INSERT INTO bench_answers (item_id, model, mode, status, correct, error) VALUES (?,?,?,?,?,?)",
                    [("s1", "m", "reason", "graded", 1, None), ("s2", "m", "reason", "graded", 0, "thinking_exhausted")])
    top = bench_run.scores(con, items)[0]
    assert (top["split"], top["diagram_type"], top["items"], top["correct"]) == ("all", "all", 2, 1)
    assert (top["found"], top["passed"], top["no_answer"]) == (1, 0, 1)


FLOW = """flowchart TD
    A[Start] --> B[Mix flour]
    B --> C[Bake]
    C --> D{Golden?}
    D -->|Yes| E[Serve]
    D -->|No| C"""


def test_mutations_change_exactly_one_thing():
    import random

    from dqa import mutate
    from dqa.bench import flow_graph

    labels, edges = flow_graph(FLOW)
    found = mutate.mutations("flowchart", FLOW, random.Random(0))
    kinds = {k for k, _, _ in found}
    assert kinds == {"reverse", "shape"}
    for kind, code, _ in found:
        nl, ne = flow_graph(code)
        assert nl == labels and code != FLOW
        if kind == "reverse":
            assert len(set(ne) - set(edges)) == 1
    shaped = [c for k, c, d in found if k == "shape" and "Mix flour" in d][0]
    assert 'B{"Mix flour"}' in shaped


def test_sequence_and_timeline_mutations():
    import random

    from dqa import mutate

    seq = "sequenceDiagram\n    participant C as Client\n    participant S as Server\n    participant D as DB\n" \
          "    C->>S: Login\n    S->>D: Look up user\n    D-->>S: User row\n    S-->>C: Token"
    found = mutate.mutations("sequence", seq, random.Random(0))
    assert any(k == "reverse" and "C->>S: Look up user" not in c and "S->>C: Login" in c for k, c, _ in found)
    tl = "timeline\n    title Wars\n    1939 : War starts\n    1941 : Pearl Harbor\n    1944 : D-Day\n    1945 : War ends"
    swaps = mutate.mutations("timeline", tl, random.Random(0))
    assert swaps and all(k == "swap_event" for k, _, _ in swaps)


def test_mistake_labels_use_known_types():
    from dqa.mistakes import LABELS, TYPES

    assert len(LABELS) == 60
    assert all(t in TYPES for v in LABELS.values() for t in v.split(","))


def test_confidence_checks_and_votes():
    from dqa import confidence as cf

    item = {"task": "synth", "answer": "A", "options": ["Yes", "No"], "prompt": "q",
            "code": 'flowchart TD\nA["Mix flour"] --> B["Bake"]', "mistake": 'arrow reversed: "Bake" -> "Mix flour"'}
    ok = 'Wrong: "Bake" -> "Mix flour"\nAnswer: A'
    vague = "The flow seems off.\nAnswer: A"
    made_up = 'Wrong: "Cool down"\nAnswer: A'
    assert cf.check(item, ok)["valid"] and cf.check(item, ok)["located"]
    assert not cf.check(item, vague)["valid"] and not cf.check(item, made_up)["valid"]
    assert cf.grade(item, ok) and not cf.grade(item, vague)
    fine = item | {"answer": "B", "mistake": None}
    assert cf.grade(fine, vague)  # an unsupported "faulty" is not a false alarm
    assert not cf.grade(fine, "no answer here")
    d = cf.decide(item, [ok, ok, vague])
    assert d["verdict"] == "A" and d["confidence"] == round(2 / 3, 3) and not d["abstain"]
    assert cf.decide(item, [ok, vague, "Answer: B"])["abstain"]
    assert cf.decide(item, [ok, ok, vague], need=3)["abstain"]


def test_confidence_reads_prose_and_skips_placeholders():
    from dqa import confidence as cf

    item = {"task": "synth", "answer": "A", "code": 'flowchart TD\nA["Mix flour"] --> B["Bake"]', "mistake": None}
    assert cf.named_labels('Wrong: "<exact label>" -> "<exact label>"') == []
    assert cf.check(item, 'The arrow into "Mix flour" is reversed.\nAnswer: A')["valid"]
