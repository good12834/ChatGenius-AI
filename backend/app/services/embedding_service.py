import os

import ollama

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
EMBEDDING_MODEL = os.getenv(
    "OLLAMA_EMBEDDING_MODEL",
    "nomic-embed-text"
)
EMBEDDING_TIMEOUT = int(os.getenv("OLLAMA_EMBEDDING_TIMEOUT", "120"))

client = ollama.Client(
    host=OLLAMA_HOST,
    timeout=EMBEDDING_TIMEOUT
)


def _response_embeddings(response):
    if isinstance(response, dict):
        return response.get("embeddings")
    return getattr(response, "embeddings", None)


def create_embedding(text):
    """Return the embedding vector for a single piece of text."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Cannot embed empty text.")

    response = client.embed(
        model=EMBEDDING_MODEL,
        input=text
    )
    embeddings = _response_embeddings(response)

    if not embeddings:
        raise RuntimeError("Ollama returned no embedding.")

    vector = embeddings[0]
    if not vector:
        raise RuntimeError("Ollama returned an empty embedding vector.")

    return vector


def create_embeddings(texts):
    """Return embedding vectors for a list of texts in one Ollama call."""
    cleaned = [text for text in texts if isinstance(text, str) and text.strip()]
    if not cleaned:
        return []

    response = client.embed(
        model=EMBEDDING_MODEL,
        input=cleaned
    )
    embeddings = _response_embeddings(response)

    if not embeddings:
        raise RuntimeError("Ollama returned no embeddings.")

    return list(embeddings)
