# diagram-qa-factory

Makes a local synthetic dataset of technical questions answered with a diagram. Gemma (running in Ollama) writes each question, answer and diagram as JSON. The app then draws the diagram, checks it, removes duplicates and exports the dataset.

Built on [distilabel](https://github.com/argilla-io/distilabel) (used as a library, not copied), which runs the steps in order, caches results and saves the dataset.

## Examples

Every diagram is drawn from code that Gemma wrote, then checked. These come from the benchmark below.

**Read the diagram.** *Who receives the message "Query A record"?* A) AuthoritativeServer B) RootServer C) Client D) RecursiveResolver. Answer: A.

![DNS lookup sequence diagram](docs/examples/read_sequence_dns.png)

**Read the diagram (Graphviz).** *What comes directly after "Key"?* Answer: Attention Weights (Softmax of QK^T).

![Transformer block diagram](docs/examples/read_neural_transformer.png)

**Spot the mistake.** Both diagrams answer *"Describe the path blood takes through the heart and body."* The left one is Gemma's original: it draws the lungs as a decision diamond, though nothing is being decided. Review caught it, and the right one is the fixed version. A model sees one of them and must say whether it has a mistake.

<table><tr>
<td align="center"><img src="docs/examples/spot_heart_original.png" width="240"><br>Original: has a mistake</td>
<td align="center"><img src="docs/examples/spot_heart_fixed.png" width="240"><br>Fixed: correct</td>
</tr></table>

## Pipeline

```
seed grid (audience × subject × topic × type × level): engineering topics,
                        plus school subjects for ages 10-15
  → GenerateAndRender   Gemma writes JSON matching a schema → the app draws it
                        (fixes missing label quotes automatically, then sends the
                        drawing error back to Gemma, up to 2 retries)
  → JudgeConsistency    an LLM answers 4 yes/no checks (wrong fact, diagram vs text,
                        misused decision diamond, self-contradiction); any "yes" fails
  → EmbeddingDedup      near-duplicate questions (nomic-embed-text) + identical diagram code
  → SQLite index + distiset (Hugging Face format) + review page
```

| Type | Engine |
|---|---|
| flowchart, sequence, architecture, mindmap, timeline | Mermaid (`mmdc`) |
| neural_network | Graphviz (`dot`) |

## Setup

```bash
uv sync
npm i -g @mermaid-js/mermaid-cli   # Mermaid
sudo apt install graphviz          # DOT, for neural_network
ollama pull nomic-embed-text       # optional; without it only exact duplicates are caught
```

## Use

```bash
uv run python -m dqa.run generate -n 20                     # all types
uv run python -m dqa.run generate -n 50 --types flowchart --judge-model qwen3.5:4b
uv run python -m dqa.run report                             # pass rates per type + data/review.html
uv run python -m dqa.run export                             # data/export/dataset.{jsonl,csv,parquet}
uv run pytest -q
```

Only rows that rendered, passed the judge and aren't duplicates are exported. Review status is stored in `samples.review` (`pending` / `accepted` / `rejected`). `export --accepted-only` exports only rows you've accepted.

## Benchmark

`bench-export` turns the reviewed samples into two tasks for vision models, graded by code with no judge model:

- **read** (537 items): multiple choice about the diagram's structure; the wrong options are other labels from the same diagram.
- **spot** (120 items): 60 faulty originals and their 60 fixed versions; the model says whether the diagram has a mistake.

Items are split by topic into dev and test. Results on a laptop GPU (RTX 4060, 8 GB), thinking off:

| Model | Read | Spot, image only | Spot, with room to reason |
|---|---|---|---|
| qwen3.5:4b | 96% | 53% | **71%** |
| gemma4:e4b (made the data) | 95% | not run | 69% |
| qwen2.5vl:3b | 93% | 52% | 52% |

Chance is 25-33% on read and 50% on spot. Reading is nearly solved; spotting a mistake only rises above chance when the model works through a checklist before answering. Full numbers are in `results/bench_scores.csv` (columns explained in `results/README.md`).

```bash
uv run python -m dqa.run bench-export                       # data/bench/items.jsonl + PNGs
uv run python -m dqa.run bench-send --model qwen3.5:4b --task spot --mode reason --max-tokens 4000 --size 20 --batches 6
uv run python -m dqa.run bench-report --split test
uv run python -m dqa.run bench-scores                       # results/bench_scores.csv
```

`bench-send` sends one batch at a time to a running [LLM gateway](https://github.com/RahulPant1/localLLM-Gateway-and-Evaluation-Platform) (default `http://localhost:8000`), so only one model is on the GPU at once and a run can stop and resume.

## Review with Claude Code

In a Claude Code session in this folder, type `/review-batch`. Claude packs the pending samples that passed the
local judge, reviews them (`ok` / `fix` / `bad`), applies the verdicts (fixed diagrams are re-rendered) and
re-exports. The steps and checks are in `.claude/skills/review-batch/SKILL.md`.
