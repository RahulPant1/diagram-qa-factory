"""Thin Ollama wrapper: JSON-schema-constrained chat, validated with Pydantic."""

import os

import ollama
from pydantic import BaseModel, ValidationError

HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
_client: ollama.Client | None = None


def client() -> ollama.Client:
    global _client
    if _client is None:
        _client = ollama.Client(host=HOST, timeout=300)
    return _client


def structured(model: str, messages: list[dict], schema: type[BaseModel], temperature: float = 0.7,
               think: bool = False):
    """Return (parsed object or None, raw text, error or None)."""
    resp = client().chat(
        model=model,
        messages=messages,
        format=schema.model_json_schema(),
        options={"temperature": temperature, "num_ctx": 8192},
        think=think,
    )
    raw = resp.message.content or ""
    try:
        return schema.model_validate_json(raw), raw, None
    except ValidationError as exc:
        return None, raw, f"invalid JSON: {exc.errors()[0]['msg']}"


def embed(model: str, texts: list[str]) -> list[list[float]] | None:
    """Embeddings, or None if the embedding model is not pulled."""
    try:
        return client().embed(model=model, input=texts).embeddings
    except ollama.ResponseError:
        return None
