---
name: review-batch
description: Review every pending sample that passed the local judge, fix or reject what's wrong, save the verdicts and re-export the dataset. Use when the user says /review-batch, "review the batch", or asks to validate new samples.
---

# Review a batch of generated samples

You are the final correctness check for this dataset. The local judge (qwen3.5:4b) only filters
the worst samples. Most real errors reach you. Work from the repo root
(`diagram-qa-factory/`).

## 1. Pack

```bash
uv run python -m dqa.run review-pack
```

This writes `data/review/pack_NNN.jsonl` with 25 samples per chunk. Each line has the fields
`{id, t (diagram type), lvl, q, ans, exp, code}`. If it reports 0 chunks, tell the user there is
nothing pending and stop.

Pick a prefix for this batch's reply files that won't collide with earlier ones, for example
`r<YYYYMMDD-HHMM>_`. Check with `ls data/review/`.

## 2. Review each chunk

Read the whole chunk, then write `data/review/<prefix>reply_NNN.jsonl` with **exactly one
line per id** and nothing else:

```
{"id": N, "v": "ok"}
{"id": N, "v": "fix", "note": "<=12 words", <only the changed fields: q, ans, exp, code>}
{"id": N, "v": "bad", "note": "<=12 words"}
```

For every field you change, give the full replacement text. Use `bad` only when fixing would mean
rewriting the whole sample.

Check each sample for these problems, which have all appeared in earlier batches:

- **Factual errors.** Check each claim. Examples from earlier batches: claiming that skipping a
  pooling layer adds conv parameters, blaming mode collapse when there's no discriminator, wrong
  wind direction in a monsoon, and "it is not the Earth that circles the Sun".
- **The answer doesn't answer the question.** This includes an answer that is diagram code or
  arrow syntax (`A ->> B: msg`), a bare title, or a list that skips the requested
  examples or descriptions. Exam-style questions may have short answers.
- **A diagram that disagrees with the text, or is wired wrong.** Look for nodes the text relies on that
  have no edges (for example, Value not connected in attention), steps in the wrong order (ReLU after
  the residual addition, not before), loops that skip steps, and branches that lead to wrong
  conclusions (for example, "odd number → Not Prime").
- **Misused decision diamonds.** `{...}` is only for a real yes/no question that has labelled
  exits. Ordinary steps use `["..."]`.
- **LaTeX** (`$\rightarrow$`, `\times`, `\div`, `\text`, or broken versions like a missing backslash) in
  any field. Replace it with plain text: `x`, `/`, `->`, or words.
- **Questions that contradict themselves.** For example, a "misconception" that is actually true, or one
  that the answer goes on to confirm.
- **Audience level.** For `lvl` values like "age 10-11", use simple words and facts that match a school
  curriculum. For `engineer/*`, use precise technical terms.

Rules for fixed `code`. It is re-rendered and the fix is refused if it doesn't draw:
- Mermaid flowchart: quote labels with punctuation (`A["..."]`), use `-- Yes -->` and `-- No -->` exits.
- Mindmap: plain words only, with no brackets, colons or quotes in items.
- Graphviz: clusters need the `subgraph cluster_x { ... }` keyword.

Don't flag style preferences or simplifications that suit the level. Don't judge the choice of
diagram type.

## 3. Apply and export

```bash
uv run python -m dqa.run review-apply data/review/<prefix>reply_*.jsonl --reviewer claude
uv run python -m dqa.run export
```

If any fix is refused (`fix_refused` > 0), find the error in the `reviews` table
(`sqlite3 data/samples.db "select sample_id, note from reviews where verdict='fix_refused' order by id desc limit 5"`),
correct the code, and apply a one-line reply for that id.

## 4. Report to the user

Keep it brief:
- Number of samples reviewed, and how many were ok, fixed and rejected.
- The total accepted count from the export.
- The main kinds of problems found, with counts.
- Any new recurring problem that a cheap automatic check in `dqa/steps.py` could catch. Suggest
  the check; don't add it without asking.
