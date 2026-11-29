# diagram-qa-factory

Makes a local synthetic dataset of technical questions answered with a diagram. Gemma (running in Ollama) writes each question, answer and diagram as JSON. The app then draws the diagram, checks it, removes duplicates and exports the dataset.

Built on [distilabel](https://github.com/argilla-io/distilabel) (used as a library, not copied), which runs the steps in order, caches results and saves the dataset.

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

## Review with Claude Code

In a Claude Code session in this folder, type `/review-batch`. Claude packs the pending samples that passed the
local judge, reviews them (`ok` / `fix` / `bad`), applies the verdicts (fixed diagrams are re-rendered) and
re-exports. The steps and checks are in `.claude/skills/review-batch/SKILL.md`.
