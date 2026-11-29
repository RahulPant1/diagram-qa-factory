"""Seed grid: audience x subject x topic x diagram type x difficulty, so generations stay varied."""

import itertools
import random

# Technical topics for engineers, by diagram type.
TECH: dict[str, list[str]] = {
    "flowchart": [
        "user login with two-factor authentication",
        "CI/CD pipeline from commit to production",
        "retry with exponential backoff",
        "order checkout and payment",
        "binary search algorithm",
        "handling an HTTP request in a web framework",
        "garbage collection mark-and-sweep",
        "password reset flow",
    ],
    "sequence": [
        "OAuth2 authorization code flow",
        "TCP three-way handshake",
        "client calling a REST API through a load balancer",
        "publish/subscribe message delivery",
        "database transaction with two-phase commit",
        "WebSocket connection and messaging",
        "DNS resolution",
        "LLM tool-calling round trip",
    ],
    "architecture": [
        "microservices e-commerce backend",
        "retrieval-augmented generation system",
        "event-driven data pipeline with Kafka",
        "CDN in front of a web application",
        "mobile app with backend and push notifications",
        "local LLM gateway with model routing",
        "data warehouse with ETL",
        "real-time chat application",
    ],
    "neural_network": [
        "multilayer perceptron for digit classification",
        "convolutional neural network for images",
        "transformer encoder block",
        "LSTM sequence model",
        "autoencoder",
        "residual block",
        "attention head with query, key and value",
        "GAN generator and discriminator",
    ],
}

# School topics for students aged 10-15, by subject then diagram type.
SCHOOL: dict[str, dict[str, list[str]]] = {
    "science": {
        "flowchart": ["the water cycle", "photosynthesis", "how a seed germinates",
                      "the scientific method for a simple experiment", "how rocks form in the rock cycle",
                      "separating a mixture of sand, salt and water"],
        "sequence": ["how a message travels from the eye to the brain", "digestion of a sandwich",
                     "pollination between a bee and a flower", "how a vaccine trains the immune system"],
        "mindmap": ["states of matter", "renewable and non-renewable energy", "parts of a cell",
                    "the solar system", "types of forces"],
    },
    "biology": {
        "flowchart": ["a food chain in a pond", "the life cycle of a butterfly", "how blood circulates",
                      "the life cycle of a frog"],
        "mindmap": ["classification of living things", "human body systems", "ecosystems and habitats"],
    },
    "mathematics": {
        "flowchart": ["deciding if a number is prime", "finding the LCM of two numbers",
                      "solving a linear equation like 2x + 3 = 11", "long division",
                      "classifying a triangle by its sides and angles", "converting a fraction to a percentage"],
        "mindmap": ["types of quadrilaterals", "types of numbers (natural, whole, integers, rational)",
                    "units of measurement"],
    },
    "geography": {
        "flowchart": ["how a volcano erupts", "how rivers shape valleys", "how monsoon rain forms"],
        "mindmap": ["continents and oceans", "layers of the Earth", "types of natural resources",
                    "weather versus climate"],
    },
    "history": {
        "timeline": ["the Indian independence movement", "the Industrial Revolution",
                     "ancient civilisations: Egypt, Indus Valley, Mesopotamia", "the history of space exploration",
                     "World War II key events", "the history of the printing press and books"],
        "mindmap": ["causes of the French Revolution", "life in the Mughal Empire"],
    },
    "civics": {
        "flowchart": ["how a bill becomes a law", "how an election works"],
        "mindmap": ["rights and duties of citizens", "levels of government"],
    },
    "computing": {
        "flowchart": ["an algorithm to make a cup of tea", "a simple number guessing game",
                      "how a computer follows instructions (input, process, output)"],
        "sequence": ["sending an email from one friend to another", "loading a web page"],
        "mindmap": ["parts of a computer", "staying safe online"],
    },
    "language": {
        "mindmap": ["parts of speech", "elements of a story (character, setting, plot)"],
        "flowchart": ["planning and writing a persuasive essay"],
    },
}

DIFFICULTIES = {
    "engineer": ["beginner", "intermediate", "advanced"],
    "student": ["age 10-11", "age 12-13", "age 14-15"],
}

STYLES = [
    "explain how it works",
    "compare two parts or stages and say how they differ",
    "what happens if one step or part is missing or changes",
    "find and correct a common misconception",
    "exam-style question with a short, exact answer",
]

DIAGRAM_TYPES = ["flowchart", "sequence", "architecture", "neural_network", "mindmap", "timeline"]


def all_seeds(audiences: list[str] | None = None) -> list[dict]:
    rows = []
    if not audiences or "engineer" in audiences:
        for dtype, topics in TECH.items():
            for topic, diff in itertools.product(topics, DIFFICULTIES["engineer"]):
                rows.append({"audience": "engineer", "subject": "technology", "topic": topic,
                             "diagram_type": dtype, "difficulty": diff})
    if not audiences or "student" in audiences:
        for subject, by_type in SCHOOL.items():
            for dtype, topics in by_type.items():
                for topic, diff in itertools.product(topics, DIFFICULTIES["student"]):
                    rows.append({"audience": "student", "subject": subject, "topic": topic,
                                 "diagram_type": dtype, "difficulty": diff})
    return rows


def seed_key(r: dict) -> tuple:
    return (r.get("audience"), r.get("subject"), r.get("topic"), r.get("diagram_type"),
            r.get("difficulty"), r.get("style") or STYLES[0])


def build_seeds(n: int | None = None, types: list[str] | None = None, seed: int = 0,
                audiences: list[str] | None = None, exclude: set | None = None) -> list[dict]:
    """Every base seed crossed with every question style, minus already-used combinations."""
    rows = [{**r, "style": st} for r in all_seeds(audiences) for st in STYLES
            if not types or r["diagram_type"] in types]
    if exclude:
        rows = [r for r in rows if seed_key(r) not in exclude]
    random.Random(seed).shuffle(rows)
    return rows[:n] if n else rows
