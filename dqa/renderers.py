"""Render diagram code to SVG. The renderer is the syntax validator."""

import hashlib
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

TIMEOUT = 60


@dataclass
class RenderResult:
    ok: bool
    path: str | None = None
    error: str | None = None
    repaired_code: str | None = None  # set when an automatic fix made it render


def clean_code(code: str) -> str:
    """Strip markdown fences small models often add despite instructions."""
    code = code.strip()
    m = re.match(r"^```[\w-]*\s*\n(.*?)\n?```$", code, re.S)
    return (m.group(1) if m else code).strip()


def _short(err: str) -> str:
    lines = [ln for ln in err.strip().splitlines() if ln.strip() and not ln.lstrip().startswith("at ")]
    return "\n".join(lines[:8])[:800] or "unknown render error"


def render(engine: str, code: str, out_dir: str | Path, fmt: str = "svg") -> RenderResult:
    """Render to SVG (dataset) or PNG (for vision models, which can't read SVG)."""
    code = clean_code(code)
    if not code:
        return RenderResult(False, error="empty diagram code")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{engine}_{hashlib.sha1(code.encode()).hexdigest()[:12]}.{fmt}"
    if out.exists():
        return RenderResult(True, str(out))
    if engine == "mermaid":
        return _mermaid(code, out)
    if engine == "graphviz":
        return _graphviz(code, out)
    return RenderResult(False, error=f"unknown engine {engine!r}")


_NODE_START = re.compile(r"\b[A-Za-z0-9_]+([\[{])")
_SPECIAL = set("()[]{}/^:;#&<>%=|")
_PAIR = {"[": "]", "{": "}"}


def _repair_line(line: str) -> str:
    out, i = [], 0
    while (m := _NODE_START.search(line, i)) is not None:
        open_at = m.end() - 1
        out.append(line[i:m.end()])
        nxt = line[open_at + 1: open_at + 2]
        if nxt in ('"', "[", "{", "(", "/", "\\"):  # quoted already, or a special node shape
            i = m.end()
            continue
        depth, j = 0, open_at
        while j < len(line):  # find the matching closer, allowing nested brackets
            ch = line[j]
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= len(line) or line[j] != _PAIR[line[open_at]]:
            i = m.end()
            continue
        label = line[open_at + 1: j]
        if _SPECIAL & set(label):
            out.append('"' + label.replace('"', "#quot;") + '"' + line[j])
        else:
            out.append(label + line[j])
        i = j + 1
    out.append(line[i:])
    return "".join(out)


def repair_mermaid(code: str) -> str:
    """Quote node labels holding characters Mermaid treats as syntax: A[f(x)] -> A["f(x)"]."""
    return "\n".join(_repair_line(ln) for ln in code.splitlines())


def _mermaid(code: str, out: Path) -> RenderResult:
    res = _mermaid_once(code, out)
    if not res.ok and (fixed := repair_mermaid(code)) != code:
        res2 = _mermaid_once(fixed, out)
        if res2.ok:
            res2.repaired_code = fixed
            return res2
    return res


def _mermaid_once(code: str, out: Path) -> RenderResult:
    exe = shutil.which("mmdc")
    if not exe:
        return RenderResult(False, error="mermaid-cli (mmdc) is not installed")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.mmd"
        src.write_text(code)
        proc = subprocess.run(
            [exe, "-q", "-i", str(src), "-o", str(out)]
            + (["-s", "2", "-b", "white"] if out.suffix == ".png" else []),
            capture_output=True, text=True, timeout=TIMEOUT,
        )
    if proc.returncode != 0 or not out.exists():
        return RenderResult(False, error=_short(proc.stderr or proc.stdout))
    return RenderResult(True, str(out))


def _graphviz(code: str, out: Path) -> RenderResult:
    exe = shutil.which("dot")
    if not exe:
        return RenderResult(False, error="graphviz (dot) is not installed")
    proc = subprocess.run(
        [exe, f"-T{out.suffix[1:]}", "-Gdpi=150", "-o", str(out)] if out.suffix == ".png"
        else [exe, "-Tsvg", "-o", str(out)], input=code, capture_output=True, text=True, timeout=TIMEOUT
    )
    if proc.returncode != 0 or not out.exists():
        out.unlink(missing_ok=True)
        return RenderResult(False, error=_short(proc.stderr))
    return RenderResult(True, str(out))
