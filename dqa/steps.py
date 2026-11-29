"""Custom distilabel steps: generate+render with error-feedback retries, judge, dedup."""

import math
import re
from typing import TYPE_CHECKING

from distilabel.steps import GlobalStep, Step, StepInput

from . import llm
from .prompts import FIX, generate_prompt, judge_prompt
from .renderers import clean_code, render
from .schemas import ENGINE_FOR, DiagramQA, Verdict

if TYPE_CHECKING:
    from distilabel.typing import StepOutput


DIAGRAM_STARTS = ("flowchart", "graph ", "sequencediagram", "mindmap", "timeline", "digraph", "```")


def answer_problem(answer: str | None, code: str | None, style: str | None = None) -> str | None:
    """Cheap check for answers that are not real answers (copied code, a bare title, a list of nouns)."""
    a = (answer or "").strip()
    if not a:
        return "the answer is empty"
    if a.lower().startswith(DIAGRAM_STARTS) or (code and a.replace(" ", "") == code.replace(" ", "")):
        return "the answer is diagram code; write the answer in plain sentences"
    if re.search(r"->>|-->>|-->|\w+\s*->>?\s*\w+\s*:", a):
        return "the answer uses diagram arrow syntax; write the answer in plain sentences"
    min_words = 1 if (style or "").startswith("exam-style") else 8
    if len(a.split()) < min_words:
        return f"the answer is too short ({len(a.split())} words); answer the full question in sentences"
    return None


LATEX = re.compile(r"\$[^$\n]*\\[a-zA-Z]+|\\(?:rightarrow|leftarrow|times|div|text|frac|cdot|le|ge)\b|\t(?:ext|imes)\b")


def latex_problem(spec) -> str | None:
    """LaTeX doesn't render in diagrams or plain-text exports; a 4B judge never flags it."""
    bad = [f for f in ("question", "answer", "explanation", "code") if LATEX.search(getattr(spec, f) or "")]
    if bad:
        return (f"LaTeX found in {', '.join(bad)}; write plain text instead "
                "(use 'x' for times, '/' for divide, words or '->' for arrows)")
    return None


ARROW = re.compile(r"\s*(?:--\s[^-|>]+?\s-->|-\.->|-\.-|==>|-->|---|--[xo])(?:\|[^|]*\|)?\s*")
NODE = re.compile(r"^([A-Za-z_][\w-]*)\s*(\{\{|\{|\[|\(|>)?")
SEQ_DECL = re.compile(r"^\s*(?:participant|actor)\s+(.+?)(?:\s+as\s.*)?\s*$")
SEQ_MSG = re.compile(r"^\s*([^\s:>-][^:>]*?)\s*(?:-->>|->>|-->|->|--x|-x|--\)|-\))[+-]?\s*([^:]+?)\s*:")


def structure_problem(diagram_type: str | None, code: str | None) -> str | None:
    """Wiring mistakes the renderer accepts: dead-end decisions, loose nodes, undeclared participants."""
    lines = [p.strip() for l in (code or "").splitlines() for p in l.split("%%")[0].split(";")]
    if diagram_type == "sequence":
        declared = {m.group(1) for l in lines if (m := SEQ_DECL.match(l))}
        if declared:
            used = {n for l in lines if (m := SEQ_MSG.match(l)) for n in (m.group(1), m.group(2))}
            extra = sorted(used - declared)
            if extra:
                return (f"messages use participant names that were never declared ({', '.join(extra)}); "
                        "use exactly the declared participant ids")
        return None
    if diagram_type not in ("flowchart", "architecture"):
        return None
    shapes, linked, out_edges = {}, set(), {}
    for l in lines[1:]:
        if not l or l.split()[0] in ("subgraph", "end", "classDef", "class", "style", "click", "linkStyle", "direction"):
            continue
        parts = ARROW.split(re.sub(r'"[^"]*"', '""', l))
        groups = [[n.strip() for n in p.split(" & ") if n.strip()] for p in parts]
        ids = []
        for g in groups:
            gi = []
            for n in g:
                m = NODE.match(n)
                if m:
                    gi.append(m.group(1))
                    if m.group(2):
                        shapes.setdefault(m.group(1), m.group(2))
                    else:
                        shapes.setdefault(m.group(1), None)
            ids.append(gi)
        if len(ids) > 1:
            for a, b in zip(ids, ids[1:]):
                for x in a:
                    out_edges.setdefault(x, set()).update(b)
                linked.update(a + b)
    if not linked:
        return None
    loose = sorted(n for n in shapes if n not in linked)
    if loose:
        return f"these nodes are not connected to anything: {', '.join(loose)}; connect them or remove them"
    dead = sorted(n for n, sh in shapes.items() if sh == "{" and len(out_edges.get(n, ())) < 2)
    if dead:
        return (f"decision diamonds {{...}} need two labelled exits (e.g. Yes/No) but {', '.join(dead)} has fewer; "
                "add the missing branch or use a [box] for a plain step")
    return None


class GenerateAndRender(Step):
    """Gemma writes the JSON spec; the renderer validates it; errors are fed back."""

    model: str = "gemma4:e4b-it-q4_K_M"
    out_dir: str = "data/renders"
    max_retries: int = 2
    temperature: float = 0.7

    @property
    def inputs(self) -> list[str]:
        return ["topic", "diagram_type", "difficulty"]

    @property
    def outputs(self) -> list[str]:
        return ["question", "answer", "explanation", "title", "engine", "code",
                "render_ok", "render_path", "render_error", "attempts", "generator",
                "auto_repaired"]

    def _one(self, row: dict) -> dict:
        engine = ENGINE_FOR[row["diagram_type"]]
        messages = [{"role": "user", "content": generate_prompt(row, engine)}]
        out = {"engine": engine, "generator": self.model, "question": None, "answer": None,
               "explanation": None, "title": None, "code": None,
               "render_ok": False, "render_path": None, "render_error": None,
               "auto_repaired": False}
        for attempt in range(1, self.max_retries + 2):
            out["attempts"] = attempt
            try:
                spec, raw, err = llm.structured(self.model, messages, DiagramQA, self.temperature)
            except Exception as exc:  # connection errors etc.
                out["render_error"] = f"llm error: {exc}"
                return out
            if spec is None:
                out["render_error"] = err
                messages += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": f"That was not valid: {err}. Return valid JSON."}]
                continue
            spec.code = clean_code(spec.code)
            out.update(spec.model_dump())
            problem = (answer_problem(spec.answer, spec.code, row.get("style")) or latex_problem(spec)
                       or structure_problem(row.get("diagram_type"), spec.code))
            if problem is not None:
                out.update(render_ok=False, render_error=f"bad answer: {problem}")
                messages += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": f"Problem: {problem}. Return the full JSON again."}]
                continue
            res = render(engine, spec.code, self.out_dir)
            if res.repaired_code:
                out["code"] = res.repaired_code
            out.update(render_ok=res.ok, render_path=res.path, render_error=res.error,
                       auto_repaired=bool(res.repaired_code))
            if res.ok or "not installed" in (res.error or ""):
                return out
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": FIX.format(error=res.error, code=spec.code)}]
        return out

    def process(self, inputs: StepInput) -> "StepOutput":
        for row in inputs:
            row.update(self._one(row))
        yield inputs


def judge_row(model: str, row: dict, strict: bool = False, think: bool = False) -> dict:
    """One judge verdict as judge_* columns. Retries once: small judges sometimes ramble past valid JSON."""
    v, err = None, None
    for temp in (0.0, 0.4):
        try:
            v, _, err = llm.structured(model, [{"role": "user", "content": judge_prompt(row, strict)}],
                                       Verdict, temp, think=think)
        except Exception as exc:
            err = f"llm error: {exc}"
        if v is not None:
            break
    if v is None:
        return {"judge_ok": False, "judge_score": None, "judge_reason": err, "judge_model": model}
    return {"judge_ok": not v.problems, "judge_score": v.score, "judge_model": model,
            "judge_reason": ((", ".join(v.problems) + ": " if v.problems else "") + v.reason)[:400]}


class JudgeConsistency(Step):
    """LLM checks that question, answer and diagram agree. Skips unrendered rows."""

    model: str = "gemma4:e4b-it-q4_K_M"
    min_score: int = 4

    @property
    def inputs(self) -> list[str]:
        return ["question", "answer", "explanation", "engine", "code", "render_ok"]

    @property
    def outputs(self) -> list[str]:
        return ["judge_ok", "judge_score", "judge_reason", "judge_model"]

    def process(self, inputs: StepInput) -> "StepOutput":
        for row in inputs:
            row.update(judge_ok=False, judge_score=None, judge_reason=None, judge_model=self.model)
            if not row["render_ok"]:
                continue
            row.update(judge_row(self.model, row))
        yield inputs


def normalize_code(code: str | None) -> str:
    return re.sub(r"\s+", " ", (code or "").lower()).strip()


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def mark_duplicates(rows: list[dict], vectors: list[list[float]] | None, threshold: float) -> None:
    """Sets duplicate_of on each row (index of the earlier row it repeats, or None)."""
    seen_code: dict[str, int] = {}
    kept: list[int] = []
    for i, row in enumerate(rows):
        row["duplicate_of"] = None
        key = normalize_code(row.get("code"))
        if key and key in seen_code:
            row["duplicate_of"] = seen_code[key]
            continue
        if vectors is not None and vectors[i] is not None:
            for j in kept:
                if vectors[j] is not None and _cos(vectors[i], vectors[j]) >= threshold:
                    row["duplicate_of"] = j
                    break
        if row["duplicate_of"] is None:
            kept.append(i)
            if key:
                seen_code[key] = i


class EmbeddingDedup(GlobalStep):
    """Marks near-duplicate questions (cosine on embeddings) and exact duplicate diagrams."""

    embed_model: str = "nomic-embed-text"
    threshold: float = 0.92

    @property
    def inputs(self) -> list[str]:
        return ["question"]

    @property
    def outputs(self) -> list[str]:
        return ["duplicate_of", "dedup_method"]

    def process(self, inputs: StepInput) -> "StepOutput":
        idx = [i for i, r in enumerate(inputs) if r.get("question")]
        vectors: list | None = None
        got = llm.embed(self.embed_model, [inputs[i]["question"] for i in idx]) if idx else []
        if got is not None:
            vectors = [None] * len(inputs)
            for i, v in zip(idx, got):
                vectors[i] = v
        else:
            self._logger.warning(f"{self.embed_model} not available; exact-match dedup only")
        mark_duplicates(inputs, vectors, self.threshold)
        method = "embedding+exact" if vectors is not None else "exact"
        for r in inputs:
            r["dedup_method"] = method
        yield inputs
