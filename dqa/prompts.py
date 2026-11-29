GENERATE = """You create training data: a question answered with a diagram.

Audience: {audience_text}
Subject: {subject}
Topic: {topic}
Diagram type: {diagram_type}
Level: {difficulty}
Question style: {style}
Diagram language: {engine_hint}

Return JSON with: question, answer, explanation, title, code.
{audience_rules}
Rules for "code":
- Only the diagram source. No markdown fences, no comments outside the syntax.
- Keep it to 5-15 nodes or items.
{syntax_rules}
Write all text as plain text: no LaTeX or $...$ math (write 3 x 4, 3 / 4, ->).
The question must be answerable from the diagram; the answer and explanation must match it exactly."""

AUDIENCE = {
    "engineer": ("a software engineer", "- Use precise technical terms."),
    "student": (
        "a school student aged 10-15",
        "- Write the question like a school textbook or exam question for the stated age.\n"
        "- Use simple, friendly words and short sentences; explain any new term.\n"
        "- Facts must be correct and match standard school curricula.",
    ),
}

_FLOW_RULES = ("- Use short alphanumeric node ids; put readable text in labels.\n"
               "- Use a decision diamond B{\"...?\"} ONLY for a real yes/no question, and give it at least two\n"
               "  labelled exits (-- Yes --> and -- No -->). Every ordinary step or stage uses A[\"...\"].\n"
               "- Put labels containing spaces, parentheses or punctuation in double quotes.\n")

SYNTAX = {
    "flowchart": ("Mermaid flowchart",
                  _FLOW_RULES + '- Start with "flowchart TD". Example: A["Start"] --> B{"Ok?"}'),
    "sequence": ("Mermaid sequence diagram",
                 '- Start with "sequenceDiagram". Declare participants. Messages: Alice->>Bob: text\n'
                 "- Do not use semicolons or the word 'end' inside message text."),
    "architecture": ("Mermaid flowchart used as an architecture diagram",
                     _FLOW_RULES + '- Start with "flowchart LR". Group components with subgraph id["Label"] ... end.'),
    "neural_network": ("Graphviz DOT",
                       '- Start with "digraph G {". Use rankdir=LR; and subgraph cluster_x for layers. End with "}".'),
    "mindmap": ("Mermaid mindmap",
                '- Start with "mindmap" then "  root((Main idea))" on the next line.\n'
                "- Each child is on its own line, indented two more spaces than its parent.\n"
                "- Plain words only in items: no brackets, parentheses, colons or quotes."),
    "timeline": ("Mermaid timeline",
                 '- Start with "timeline" then "    title Your title".\n'
                 "- Each line is \"    <year or period> : <event>\"; add more events for the same period with"
                 " another \" : <event>\" on the same line.\n"
                 "- No colons inside event text."),
}

FIX = """The diagram code you wrote failed to render.

Renderer error:
{error}

Your previous code:
{code}

Return the same JSON again with the "code" field fixed. Keep question, answer and explanation consistent with the diagram."""

JUDGE = """You review a synthetic training sample written for {audience_text}.

Question: {question}
Answer: {answer}
Explanation: {explanation}
Diagram ({engine}) source:
{code}

The diagram type ({diagram_type}) was chosen for this sample on purpose; never judge the
choice of diagram type, only whether its content is right.

Answer four yes/no checks. Mark a check true only for a real, specific error you can name.
Simplifications normal for the audience's level, details a textbook at this level would leave out,
and style preferences are NOT errors. A statement that is true is not an error even if it could be
worded differently.

- answer_wrong: a stated fact or the answer is actually false.
- diagram_contradicts_text: the diagram shows something different from the text.
- wrong_node_shape: a decision diamond {{...}} is used for a step that is not a yes/no choice.
- text_contradicts_itself: the text says two incompatible things.

Write "reason" first. Return JSON."""


# Stricter variant for the second, bigger judge on engineer samples. The base prompt's
# "only a real, specific error" rule was written to calm a harsh 4B judge; a bigger model
# reads it as permission to pass everything.
STRICT_JUDGE_EXTRA = """
You are the final technical check before this sample goes into a training set. Be strict:
- Verify each technical claim (what a component does, what grows or shrinks, cause and effect).
  A claim that is wrong in a way an expert would correct IS an error, even if it sounds plausible.
- Check the diagram's structure: every node the text relies on must be connected, edges must go
  the right way, and the order of operations must be correct (for example where an activation,
  addition or softmax sits).
- An answer written as diagram syntax, or that doesn't answer what was asked, counts as
  diagram_contradicts_text.
Most samples in this set have at least one such error, so look carefully before marking all false."""


def generate_prompt(row: dict, engine: str) -> str:
    hint, rules = SYNTAX[row["diagram_type"]]
    who, audience_rules = AUDIENCE[row.get("audience", "engineer")]
    fields = {"subject": "technology", "style": "explain how it works", **row}
    return GENERATE.format(engine_hint=hint, syntax_rules=rules, audience_text=who,
                           audience_rules=audience_rules, **fields) + f"\n(Engine: {engine})"


def judge_prompt(row: dict, strict: bool = False) -> str:
    base = JUDGE.replace('Write "reason" first.', STRICT_JUDGE_EXTRA.strip() + '\n\nWrite "reason" first.') \
        if strict else JUDGE
    return base.format(audience_text=AUDIENCE[row.get("audience", "engineer")][0], **row)
