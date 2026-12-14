import json
import re

from flask import current_app
from ollama import Client

ALLOWED_CATEGORIES = {
    "Business",
    "Education",
    "Finance",
    "Healthcare",
    "Human Resources",
    "Legal",
    "Marketing",
    "Personal",
    "Technology",
    "Other",
}

MAX_CLASSIFICATION_CHARS = 12000

SYSTEM_PROMPT = (
    "You are a document classification engine. Read the document text and "
    "reply with one JSON object only. Use exactly these fields:\n"
    '  "document_type": short document type, for example "Employment Contract"\n'
    '  "category": one of ' + json.dumps(sorted(ALLOWED_CATEGORIES)) + "\n"
    '  "description": one sentence describing the document\n'
    '  "tags": array of up to 10 short lowercase tags\n'
    '  "keywords": array of up to 15 important keywords from the document\n'
    '  "language": the document language\n'
    '  "confidence": a number between 0 and 1\n'
    "Do not include any other fields and do not wrap the JSON in Markdown."
)


def get_ollama_client():
    host = current_app.config.get(
        "OLLAMA_HOST",
        "http://localhost:11434"
    )
    timeout = current_app.config.get(
        "OLLAMA_TIMEOUT",
        120
    )
    return Client(host=host, timeout=timeout)


def clean_json_response(content):
    content = (content or "").strip()
    # Remove optional Markdown code fences.
    content = re.sub(
        r"^```(?:json)?\s*",
        "",
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(r"\s*```$", "", content)
    return content.strip()


def _clean_string_list(value, limit):
    if not isinstance(value, list):
        return []

    items = []
    for item in value:
        if not isinstance(item, str):
            continue

        cleaned = item.strip()[:80]
        if cleaned and cleaned not in items:
            items.append(cleaned)

        if len(items) >= limit:
            break

    return items


def _validate_classification(payload):
    """Validate and normalise untrusted AI output."""
    if not isinstance(payload, dict):
        raise ValueError("The AI response was not a JSON object.")

    document_type = payload.get("document_type")
    if not isinstance(document_type, str) or not document_type.strip():
        raise ValueError("The AI response is missing a document type.")

    category = payload.get("category")
    category = category.strip() if isinstance(category, str) else ""
    if category not in ALLOWED_CATEGORIES:
        category = "Other"

    description = payload.get("description")
    description = description.strip() if isinstance(description, str) else ""

    language = payload.get("language")
    language = (
        language.strip()
        if isinstance(language, str) and language.strip()
        else "Unknown"
    )

    try:
        confidence = float(payload.get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    return {
        "document_type": document_type.strip()[:120],
        "category": category,
        "description": description[:500],
        "tags": _clean_string_list(payload.get("tags"), 10),
        "keywords": _clean_string_list(payload.get("keywords"), 15),
        "language": language[:50],
        "confidence": round(confidence, 2),
    }


def classify_document(document_text, model=None):
    """Classify document text with Ollama and return validated JSON data."""
    if not document_text or not document_text.strip():
        raise ValueError("Document text is empty.")

    # Limit the initial classification input.
    document_text = document_text[:MAX_CLASSIFICATION_CHARS]

    model = model or current_app.config.get(
        "OLLAMA_DEFAULT_MODEL",
        "llama3.2"
    )

    client = get_ollama_client()
    response = client.chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": document_text},
        ],
        format="json",
        options={"temperature": 0.1},
        stream=False,
    )

    if isinstance(response, dict):
        content = (response.get("message") or {}).get("content")
    else:
        content = getattr(getattr(response, "message", None), "content", None)

    try:
        payload = json.loads(clean_json_response(content))
    except json.JSONDecodeError as error:
        raise ValueError(
            "The AI response was not valid JSON."
        ) from error

    return _validate_classification(payload)
