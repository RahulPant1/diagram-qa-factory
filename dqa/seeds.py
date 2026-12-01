"""Seed grid: audience x subject x topic x diagram type x difficulty, so generations stay varied."""

import itertools
import random

# Technical topics for engineers, by diagram type.
TECH: dict[str, list[str]] = {
    "flowchart": [
        "user login with two-factor authentication", "CI/CD pipeline from commit to production",
        "retry with exponential backoff", "order checkout and payment", "binary search algorithm",
        "handling an HTTP request in a web framework", "garbage collection mark-and-sweep",
        "password reset flow", "rate limiting with a token bucket",
        "cache lookup with fallback to the database",
        "feature flag rollout to a percentage of users", "database migration with rollback",
        "circuit breaker states (closed, open, half-open)", "merge sort",
        "Dijkstra's shortest path", "JWT validation on an API request",
        "handling a payment webhook idempotently", "blue-green deployment",
        "incident response on-call escalation", "git merge conflict resolution",
    ],
    "sequence": [
        "OAuth2 authorization code flow", "TCP three-way handshake",
        "client calling a REST API through a load balancer", "publish/subscribe message delivery",
        "database transaction with two-phase commit", "WebSocket connection and messaging",
        "DNS resolution", "LLM tool-calling round trip", "TLS handshake",
        "HTTP request through a reverse proxy and cache", "saga pattern for a distributed order",
        "Kubernetes pod scheduling", "single sign-on with SAML", "gRPC streaming call",
        "email delivery via SMTP", "browser CORS preflight request",
        "RAG query from user to answer", "read-through cache with a database",
        "leader election with a lock service", "mobile app login with refresh tokens",
    ],
    "architecture": [
        "microservices e-commerce backend", "retrieval-augmented generation system",
        "event-driven data pipeline with Kafka", "CDN in front of a web application",
        "mobile app with backend and push notifications", "local LLM gateway with model routing",
        "data warehouse with ETL", "real-time chat application",
        "Kubernetes cluster with ingress and services", "serverless image-processing pipeline",
        "search engine with an inverted index", "video streaming platform",
        "multi-region active-active database", "observability stack (metrics, logs, traces)",
        "ML training and model-serving platform", "payment processing system",
        "IoT sensor data platform", "URL shortener at scale", "feature store for machine learning",
        "CQRS with event sourcing",
    ],
    "neural_network": [
        "multilayer perceptron for digit classification", "convolutional neural network for images",
        "transformer encoder block", "LSTM sequence model", "autoencoder", "residual block",
        "attention head with query, key and value", "GAN generator and discriminator",
        "U-Net for image segmentation", "variational autoencoder",
        "decoder-only transformer (GPT-style)", "BERT pretraining with masked tokens",
        "Vision Transformer patch embedding", "graph neural network message passing",
        "word2vec skip-gram", "mixture-of-experts layer", "diffusion model denoising step",
        "siamese network for similarity",
    ],
}

# School topics for students aged 10-15, by subject then diagram type.
# Includes economics, health, environment and arts as well as core subjects.
SCHOOL: dict[str, dict[str, list[str]]] = {
    "science": {
        "flowchart": [
            "the water cycle", "photosynthesis", "how a seed germinates",
            "the scientific method for a simple experiment", "how rocks form in the rock cycle",
            "separating a mixture of sand, salt and water", "how a simple electric circuit works",
            "how sound travels to the ear", "how a rainbow forms", "the carbon cycle",
            "how a fossil forms", "rusting of iron", "how a magnet is made from a nail",
            "the nitrogen cycle", "testing whether a liquid is an acid or a base",
            "how a thermos flask keeps heat in",
        ],
        "sequence": [
            "how a message travels from the eye to the brain", "digestion of a sandwich",
            "pollination between a bee and a flower", "how a vaccine trains the immune system",
            "how a sound wave is heard", "how light lets us see an object",
            "a chemical reaction between baking soda and vinegar", "how a battery powers a bulb",
            "how heat moves from a hot drink to your hand", "how the Moon causes tides",
        ],
        "mindmap": [
            "states of matter", "renewable and non-renewable energy", "parts of a cell",
            "the solar system", "types of forces", "types of energy", "simple machines",
            "properties of light", "conductors and insulators",
            "acids, bases and neutral substances", "the electromagnetic spectrum",
            "physical and chemical changes", "sources of pollution",
        ],
        "timeline": [
            "discoveries about electricity", "history of the atom model",
            "famous inventions of the 1800s", "history of medicine and vaccines",
        ],
    },
    "biology": {
        "flowchart": [
            "a food chain in a pond", "the life cycle of a butterfly", "how blood circulates",
            "the life cycle of a frog", "how the lungs exchange gases", "how a wound heals",
            "the menstrual cycle at a simple level", "how a plant absorbs water through roots",
            "how the kidneys clean blood", "natural selection in a population",
            "the life cycle of a flowering plant", "how the body keeps a steady temperature",
        ],
        "mindmap": [
            "classification of living things", "human body systems", "ecosystems and habitats",
            "the skeleton and its jobs", "nutrients in a balanced diet",
            "vertebrates and invertebrates", "plant and animal adaptations",
            "microorganisms: helpful and harmful", "parts of a flower",
            "organs of the digestive system",
        ],
        "sequence": [
            "how nerves carry a reflex action", "how white blood cells fight germs",
            "how food energy reaches a muscle", "how insulin controls blood sugar",
            "how DNA is copied before a cell divides",
        ],
    },
    "mathematics": {
        "flowchart": [
            "deciding if a number is prime", "finding the LCM of two numbers",
            "solving a linear equation like 2x + 3 = 11", "long division",
            "classifying a triangle by its sides and angles",
            "converting a fraction to a percentage", "finding the HCF of two numbers",
            "rounding a number to the nearest ten", "adding fractions with different denominators",
            "finding the area of a compound shape", "solving a word problem step by step",
            "finding the mean, median and mode", "checking if a number is divisible by 3",
            "converting between metric units", "solving a simple inequality",
            "finding the perimeter of a rectangle", "calculating simple interest",
            "plotting a point on a coordinate grid",
        ],
        "mindmap": [
            "types of quadrilaterals", "types of numbers (natural, whole, integers, rational)",
            "units of measurement", "types of angles", "properties of 3D shapes",
            "types of graphs and charts", "ways to represent data", "operations and their inverses",
            "types of triangles", "parts of a circle", "ratio, proportion and percentage",
        ],
    },
    "geography": {
        "flowchart": [
            "how a volcano erupts", "how rivers shape valleys", "how monsoon rain forms",
            "how an earthquake happens", "how a tsunami forms", "how soil forms",
            "how a cyclone develops", "how a glacier carves a valley", "how deserts form",
            "how a city gets clean drinking water", "how a delta forms",
        ],
        "mindmap": [
            "continents and oceans", "layers of the Earth", "types of natural resources",
            "weather versus climate", "types of rocks", "types of landforms",
            "climate zones of the world", "major rivers of the world", "types of farming",
            "natural disasters", "renewable energy sources by region",
            "uses of maps and map symbols",
        ],
        "timeline": [
            "the history of map making", "major volcanic eruptions in history",
            "the history of exploring the poles",
        ],
    },
    "history": {
        "timeline": [
            "the Indian independence movement", "the Industrial Revolution",
            "ancient civilisations: Egypt, Indus Valley, Mesopotamia",
            "the history of space exploration", "World War II key events",
            "the history of the printing press and books", "the Roman Empire", "the Mughal Empire",
            "the American Revolution", "the French Revolution", "World War I key events",
            "the Cold War", "the civil rights movement", "the history of flight",
            "the history of the internet", "the Maurya and Gupta empires", "the Renaissance",
            "the age of exploration", "the end of colonial rule in Africa",
            "the history of the Olympic Games",
        ],
        "mindmap": [
            "causes of the French Revolution", "life in the Mughal Empire", "causes of World War I",
            "achievements of ancient Greece", "life in a medieval castle",
            "effects of the Industrial Revolution", "legacy of ancient Egypt",
            "contributions of the Indus Valley civilisation", "causes of the Cold War",
            "effects of colonialism",
        ],
        "flowchart": [
            "how archaeologists date a find", "how a historian checks a source",
            "how the feudal system worked", "how trade moved along the Silk Road",
        ],
    },
    "civics": {
        "flowchart": [
            "how a bill becomes a law", "how an election works", "how a court case works",
            "how a citizen files a complaint", "how taxes pay for public services",
            "how a local council makes a decision", "how a constitution is amended",
            "how a petition leads to change",
        ],
        "mindmap": [
            "rights and duties of citizens", "levels of government",
            "the three branches of government", "fundamental rights", "types of government",
            "the United Nations and its agencies", "public services in a city",
            "responsibilities of a good digital citizen",
        ],
        "sequence": [
            "how a law is passed between two houses of parliament",
            "how a vote is counted and the result announced", "how an emergency call gets help",
        ],
        "timeline": [
            "the history of voting rights", "the making of the Indian Constitution",
            "the history of the United Nations",
        ],
    },
    "computing": {
        "flowchart": [
            "an algorithm to make a cup of tea", "a simple number guessing game",
            "how a computer follows instructions (input, process, output)", "a linear search",
            "a bubble sort", "a password strength checker", "a simple calculator program",
            "a quiz program that keeps score", "a traffic light controller",
            "deciding if a year is a leap year",
            "an algorithm to find the largest number in a list", "a loop that counts to 10",
            "a login with three attempts",
        ],
        "sequence": [
            "sending an email from one friend to another", "loading a web page",
            "how a text message is sent", "how a video call connects",
            "how a search engine answers a query", "how a printer prints a document",
            "how a file is saved to the cloud", "how a smart speaker answers a question",
        ],
        "mindmap": [
            "parts of a computer", "staying safe online", "types of software",
            "input and output devices", "types of networks",
            "programming concepts (sequence, selection, loop)", "data storage units",
            "uses of artificial intelligence",
        ],
        "timeline": [
            "the history of computers", "the history of video games",
            "the history of mobile phones",
        ],
    },
    "language": {
        "mindmap": [
            "parts of speech", "elements of a story (character, setting, plot)",
            "types of sentences", "figures of speech", "punctuation marks and their uses",
            "types of poems", "genres of fiction", "tenses of verbs",
            "features of a newspaper report", "prefixes and suffixes",
        ],
        "flowchart": [
            "planning and writing a persuasive essay", "writing a formal letter",
            "planning a short story", "editing and proofreading a paragraph",
            "writing a book review", "giving a speech", "summarising a passage",
        ],
    },
    "economics": {
        "flowchart": [
            "how a bank loan works", "how supply and demand set a price",
            "how a small business makes a profit", "making a personal budget",
            "how money moves in a simple economy", "how inflation affects prices",
        ],
        "mindmap": [
            "needs and wants", "types of money and payment", "sectors of the economy",
            "ways to save money", "goods and services", "factors of production",
        ],
    },
    "health": {
        "flowchart": [
            "what to do in a fire drill", "basic first aid for a small cut",
            "washing hands properly", "warming up before exercise",
        ],
        "mindmap": [
            "a balanced diet", "benefits of exercise", "good sleep habits", "mental well-being",
            "staying safe on the road", "personal hygiene",
        ],
        "sequence": [
            "how the body responds during exercise", "how a cold spreads between people",
            "how a calm-down breathing exercise helps the body",
        ],
    },
    "environment": {
        "flowchart": [
            "how plastic waste reaches the ocean", "how recycling paper works",
            "how composting works", "how the greenhouse effect warms the Earth",
            "how deforestation affects a habitat", "how wastewater is treated",
        ],
        "mindmap": [
            "ways to save water", "causes and effects of climate change", "endangered animals",
            "the 3 Rs: reduce, reuse, recycle", "types of pollution",
        ],
        "timeline": [
            "major environmental agreements", "the history of renewable energy",
        ],
    },
    "arts": {
        "mindmap": [
            "elements of art", "families of musical instruments", "types of dance",
            "primary and secondary colours", "parts of a theatre production",
        ],
        "timeline": [
            "major art movements", "the history of recorded music", "the history of cinema",
            "famous Indian classical music traditions",
        ],
    },
}

DIFFICULTIES = {
    "engineer": ["beginner", "intermediate", "advanced", "expert"],
    # The fourth student level stays inside the 10-15 audience: harder, exam-revision questions.
    "student": ["age 10-11", "age 12-13", "age 14-15", "age 15 exam revision"],
}

STYLES = [
    "explain how it works",
    "compare two parts or stages and say how they differ",
    "what happens if one step or part is missing or changes",
    "find and correct a common misconception",
    "exam-style question with a short, exact answer",
    "apply it to a real-life example",
    "spot and fix the mistake in a described step or order",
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
                audiences: list[str] | None = None, exclude: set | None = None,
                subjects: list[str] | None = None, styles: list[str] | None = None) -> list[dict]:
    """Every base seed crossed with every question style, minus already-used combinations.
    `subjects` and `styles` narrow the grid, to fill gaps in what has been generated."""
    rows = [{**r, "style": st} for r in all_seeds(audiences) for st in (styles or STYLES)
            if (not types or r["diagram_type"] in types) and (not subjects or r["subject"] in subjects)]
    if exclude:
        rows = [r for r in rows if seed_key(r) not in exclude]
    random.Random(seed).shuffle(rows)
    return rows[:n] if n else rows
