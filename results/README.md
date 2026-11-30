# Benchmark scores

`bench_scores.csv` is written by `python -m dqa.run bench-scores` from the `bench_answers` table
(which lives in `data/samples.db` and is not committed). One row per model, mode and task, overall
(`split=all, diagram_type=all`), per split, and per diagram type.

- `task`: `read` (multiple choice about the diagram's structure, chance 25-33%) or `spot`
  (is this diagram faulty? chance 50%).
- `mode`: `image` (PNG only), `code` (diagram code as text), `hint` (PNG + 6-point checklist),
  `reason` (PNG + checklist + room to reason, then a final `Answer:` line).
- Spot columns: `found` = faulty diagrams called faulty (of `faulty_items`); `passed` = fixed diagrams
  called correct (of `fixed_items`).
- `no_answer`: replies that never gave an answer, counted as wrong.

Settings (thinking off everywhere): read and other modes used 20 tokens. `reason` used 4,000 tokens for
gemma4:e4b and qwen3.5:4b (qwen3.5:4b: 78 items at 1,500 and the 42 cut off there rerun at 4,000) and
1,500 for qwen2.5vl:3b. gemma4:e4b generated the diagrams, so its scores are not an independent ceiling.
