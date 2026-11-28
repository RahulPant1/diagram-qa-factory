"""The structured spec Gemma must return, and the judge's verdict."""

from typing import Literal

from pydantic import BaseModel, Field

DiagramType = Literal["flowchart", "sequence", "architecture", "neural_network", "mindmap", "timeline"]
Engine = Literal["mermaid", "graphviz"]

# Which engine each diagram type is drawn with in v1.
ENGINE_FOR: dict[str, str] = {
    "flowchart": "mermaid",
    "sequence": "mermaid",
    "architecture": "mermaid",
    "neural_network": "graphviz",
    "mindmap": "mermaid",
    "timeline": "mermaid",
}


class DiagramQA(BaseModel):
    question: str = Field(description="A question that needs a diagram to answer well")
    answer: str = Field(description="A concise, correct answer to the question")
    explanation: str = Field(description="How the diagram supports the answer, step by step")
    title: str = Field(description="Short title for the diagram")
    code: str = Field(description="Diagram source code only, no markdown fences")


class Verdict(BaseModel):
    """Yes/no checks: small judge models are more reliable on these than on a 1-5 score."""

    reason: str = Field(description="Think first: one or two sentences on the main problem, or 'none'")
    answer_wrong: bool = Field(description="True only if a stated fact or the answer is actually false")
    diagram_contradicts_text: bool = Field(
        description="True if the diagram shows something different from the question/answer/explanation")
    wrong_node_shape: bool = Field(
        description="True if a decision diamond {...} is used for a step that is not a yes/no choice")
    text_contradicts_itself: bool = Field(description="True if the text contradicts itself")

    @property
    def problems(self) -> list[str]:
        return [k for k in ("answer_wrong", "diagram_contradicts_text", "wrong_node_shape",
                            "text_contradicts_itself") if getattr(self, k)]

    @property
    def score(self) -> int:
        return 5 - len(self.problems) if not self.answer_wrong else min(2, 4 - len(self.problems))
