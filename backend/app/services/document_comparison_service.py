import json
import re

from flask import current_app
from ollama import Client

MAX_DOCUMENTS = 5
MAX_DOCUMENT_CHARS = 10000
MAX_ITEMS = 15
MAX_VALUES = 5
MAX_RECOMMENDATIONS = 10
COMPARISON_TIMEOUT = 360

ALLOWED_IMPORTANCE = {"low", "medium", "high"}

SYSTEM_PROMPT = (
    "You are a document comparison engine. Compare the supplied documents "
    "and reply with one JSON object only, using exactly these fields:\n"
    '  "overview": a short paragraph describing the comparison\n'
    '  "similarities": array of objects with "topic", "details" and '
    '"document_ids"\n'
    '  "differences": array of objects with "topic", "details", "values" '
    'and "importance"\n'
    '  "conflicts": array of objects with "topic" and "details"\n'
    '  "missing_information": array of objects with "topic" and "details"\n'
    '  "recommendations": array of short recommendation strings\n'
    'Each "values" array must contain objects with "document_id", '
    '"document_name" and "value". Use the document IDs and names exactly '
    "as given. Set importance to low, medium or high. Compare salaries and "
    "amounts, dates and deadlines, durations, working hours, "
    "responsibilities, obligations, leave, termination conditions and other "
    "key terms. Pay special attention to salary, compensation and other "
    "amounts: whenever two documents state different amounts, include them "
    "in differences with the exact values. Never report a salary, amount, "
    "date or duration as missing when every compared document states it; "
    "different values are a difference, not missing information. Only put "
    "information in missing_information when at least one document does not "
    "contain it. Put "
    "information shared by all or several documents in "
    "similarities. Put different clauses and values in differences. Put "
    "direct disagreements in conflicts. Use empty arrays when a category "
    "has no entries. Only use information that is present in the documents, "
    "never invent facts, and do not wrap the JSON in Markdown."
)


def get_ollama_client():
    configured_timeout = current_app.config.get(
        "OLLAMA_TIMEOUT",
        120
    )

    return Client(
        host=current_app.config.get(
            "OLLAMA_HOST",
            "http://localhost:11434"
        ),
        timeout=max(configured_timeout, COMPARISON_TIMEOUT)
    )


def _message_content(response):
    if isinstance(response, dict):
        return (response.get("message") or {}).get("content") or ""
    message = getattr(response, "message", None)
    if isinstance(message, dict):
        return message.get("content") or ""
    return getattr(message, "content", None) or ""


def clean_json_response(content):
    content = (content or "").strip()
    content = re.sub(
        r"^```(?:json)?\s*",
        "",
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(r"\s*```$", "", content)
    return content.strip()


def _clean_string(value, limit):
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _as_document_id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _clean_document_ids(value, allowed_ids):
    """Keep only IDs of compared documents."""
    if not isinstance(value, list):
        return []

    allowed = set(allowed_ids)
    ids = []
    for item in value:
        document_id = _as_document_id(item)
        if document_id in allowed and document_id not in ids:
            ids.append(document_id)

    return ids


def _clean_values(value, document_names):
    if not isinstance(value, list):
        return []

    items = []
    seen = set()

    for entry in value[:MAX_VALUES]:
        if not isinstance(entry, dict):
            continue

        document_id = _as_document_id(entry.get("document_id"))
        if document_id not in document_names:
            continue

        cleaned_value = _clean_string(entry.get("value"), 500)
        if not cleaned_value:
            continue

        identity = (document_id, cleaned_value.lower())
        if identity in seen:
            continue

        seen.add(identity)
        items.append({
            "document_id": document_id,
            "document_name": document_names[document_id],
            "value": cleaned_value,
        })

    return items


def _clean_topic_items(value, allowed_ids=None, document_names=None):
    """Validate similarity, difference, conflict and missing-item lists."""
    if not isinstance(value, list):
        return []

    items = []
    for entry in value[:MAX_ITEMS]:
        if not isinstance(entry, dict):
            continue

        topic = _clean_string(entry.get("topic"), 200)
        details = _clean_string(entry.get("details"), 1000)
        if not topic or not details:
            continue

        item = {
            "topic": topic,
            "details": details,
        }

        if allowed_ids is not None:
            item["document_ids"] = _clean_document_ids(
                entry.get("document_ids"),
                allowed_ids
            ) or list(allowed_ids)

        if document_names is not None:
            importance = entry.get("importance")
            importance = (
                importance.strip().lower()
                if isinstance(importance, str)
                else ""
            )
            item["values"] = _clean_values(
                entry.get("values"),
                document_names
            )
            item["importance"] = (
                importance
                if importance in ALLOWED_IMPORTANCE
                else "medium"
            )

        items.append(item)

    return items


def _clean_recommendations(value):
    if not isinstance(value, list):
        return []

    recommendations = []
    for entry in value[:MAX_RECOMMENDATIONS]:
        if isinstance(entry, str):
            text = _clean_string(entry, 500)
        elif isinstance(entry, dict):
            text = _clean_string(entry.get("details"), 500)
        else:
            continue

        if text and text not in recommendations:
            recommendations.append(text)

    return recommendations


def _validate_comparison(payload, documents):
    """Validate and normalise untrusted AI output."""
    if not isinstance(payload, dict):
        raise ValueError("The AI response was not a JSON object.")

    overview = _clean_string(payload.get("overview"), 2000)
    if not overview:
        raise ValueError("The AI response is missing an overview.")

    allowed_ids = [document["id"] for document in documents]
    document_names = {
        document["id"]: document["name"] for document in documents
    }

    return {
        "overview": overview,
        "similarities": _clean_topic_items(
            payload.get("similarities"),
            allowed_ids=allowed_ids
        ),
        "differences": _clean_topic_items(
            payload.get("differences"),
            document_names=document_names
        ),
        "conflicts": _clean_topic_items(payload.get("conflicts")),
        "missing_information": _clean_topic_items(
            payload.get("missing_information")
        ),
        "recommendations": _clean_recommendations(
            payload.get("recommendations")
        ),
        "compared_documents": [
            {"id": document["id"], "name": document["name"]}
            for document in documents
        ],
    }


def _context_size(document_sections):
    total_chars = sum(
        len(document["content"]) for document in document_sections
    )
    return min(32768, max(4096, total_chars // 3 + 2048))


def compare_documents(documents, model=None):
    """Compare 2-5 documents and return a validated comparison report."""
    if not isinstance(documents, list):
        raise ValueError("Documents must be a list.")

    if len(documents) < 2:
        raise ValueError("At least two documents are required.")

    if len(documents) > MAX_DOCUMENTS:
        raise ValueError("You can compare up to five documents.")

    prepared = []
    for document in documents:
        if not isinstance(document, dict):
            raise ValueError("Documents must be dictionaries.")

        document_id = document.get("id")
        name = document.get("name")
        content = document.get("content")

        if (
            isinstance(document_id, bool)
            or not isinstance(document_id, int)
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(content, str)
            or not content.strip()
        ):
            raise ValueError(
                "All documents must contain readable text."
            )

        prepared.append({
            "id": document_id,
            "name": name.strip()[:255],
            "content": content.strip()[:MAX_DOCUMENT_CHARS],
        })

    model = model or current_app.config.get(
        "OLLAMA_DEFAULT_MODEL",
        "llama3.2"
    )

    document_sections = []
    for index, document in enumerate(prepared, start=1):
        document_sections.append(
            f"=== DOCUMENT {index} ===\n"
            f"ID: {document['id']}\n"
            f"NAME: {document['name']}\n\n"
            f"{document['content']}"
        )

    client = get_ollama_client()
    response = client.chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Compare these documents:\n\n"
                    + "\n\n".join(document_sections)
                ),
            },
        ],
        format="json",
        options={
            "temperature": 0,
            "num_predict": 2048,
            "num_ctx": _context_size(prepared),
        },
        stream=False,
    )

    try:
        payload = json.loads(
            clean_json_response(_message_content(response))
        )
    except json.JSONDecodeError as error:
        raise ValueError(
            "The AI response was not valid JSON."
        ) from error

    return _validate_comparison(payload, prepared)
