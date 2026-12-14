import json
import re

from flask import current_app
from ollama import Client

MAX_SECTION_CHARS = 10000
MAX_SECTIONS = 10

SUMMARY_TYPES = {"short", "detailed"}

SYSTEM_PROMPT = (
    "You are a document analysis engine. Read the document text and reply "
    "with one JSON object only, using exactly these fields:\n"
    '  "summary": a clear summary of the document\n'
    '  "key_points": array of the most important points\n'
    '  "important_dates": array of objects with "date" and "description" '
    "for every deadline, start date, meeting, expiry or event\n"
    '  "action_items": array of objects with "task", '
    '"responsible_person" and "deadline" for every task, obligation or '
    "responsibility in the document, such as signing or returning papers, "
    "scheduling meetings, paying invoices or completing onboarding. Use "
    "null for a person or deadline that the document does not mention\n"
    "Use empty arrays only when the document truly has no dates or action "
    "items. Never invent information that is not in the document. "
    "Do not wrap the JSON in Markdown."
)

SECTION_PROMPT = (
    "Summarize this section of a document. Keep names, dates, amounts, "
    "decisions and responsibilities. Reply with plain text only."
)


def get_client():
    return Client(
        host=current_app.config.get(
            "OLLAMA_HOST",
            "http://localhost:11434"
        ),
        timeout=current_app.config.get(
            "OLLAMA_TIMEOUT",
            120
        )
    )


def split_text(text, max_chars=MAX_SECTION_CHARS):
    """Split text into manageable sections at paragraph boundaries."""
    paragraphs = (text or "").splitlines()
    chunks = []
    current_chunk = ""

    for paragraph in paragraphs:
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        if len(paragraph) > max_chars:
            if current_chunk:
                chunks.append(current_chunk)
                current_chunk = ""

            for start in range(0, len(paragraph), max_chars):
                chunks.append(paragraph[start:start + max_chars])
            continue

        candidate = (
            f"{current_chunk}\n{paragraph}" if current_chunk else paragraph
        )

        if len(candidate) > max_chars:
            chunks.append(current_chunk)
            current_chunk = paragraph
        else:
            current_chunk = candidate

    if current_chunk:
        chunks.append(current_chunk)

    return chunks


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


def _clean_string_list(value, limit):
    if not isinstance(value, list):
        return []

    items = []
    for item in value:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        if cleaned and cleaned not in items:
            items.append(cleaned)
        if len(items) >= limit:
            break

    return items


def _clean_dates(value, limit=15):
    if not isinstance(value, list):
        return []

    items = []
    for item in value:
        if not isinstance(item, dict):
            continue

        date = item.get("date")
        description = item.get("description")
        if not isinstance(date, str) or not date.strip():
            continue

        items.append({
            "date": date.strip()[:120],
            "description": (
                description.strip()[:300]
                if isinstance(description, str)
                else ""
            ),
        })

        if len(items) >= limit:
            break

    return items


def _clean_actions(value, limit=15):
    if not isinstance(value, list):
        return []

    items = []
    for item in value:
        if not isinstance(item, dict):
            continue

        task = item.get("task")
        if not isinstance(task, str) or not task.strip():
            continue

        responsible = item.get("responsible_person")
        deadline = item.get("deadline")

        items.append({
            "task": task.strip()[:300],
            "responsible_person": (
                responsible.strip()[:120]
                if isinstance(responsible, str) and responsible.strip()
                else None
            ),
            "deadline": (
                deadline.strip()[:120]
                if isinstance(deadline, str) and deadline.strip()
                else None
            ),
        })

        if len(items) >= limit:
            break

    return items


def _validate_summary(payload, summary_type):
    """Validate and normalise untrusted AI output."""
    if not isinstance(payload, dict):
        raise ValueError("The AI response was not a JSON object.")

    summary = payload.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("The AI response is missing a summary.")

    key_point_limit = 6 if summary_type == "short" else 12

    return {
        "summary_type": summary_type,
        "summary": summary.strip()[:4000],
        "key_points": _clean_string_list(
            payload.get("key_points"),
            key_point_limit
        ),
        "important_dates": _clean_dates(payload.get("important_dates")),
        "action_items": _clean_actions(payload.get("action_items")),
    }


def _summarize_section(client, model, section, index, total):
    response = client.chat(
        model=model,
        messages=[
            {
                "role": "system",
                "content": SECTION_PROMPT,
            },
            {
                "role": "user",
                "content": (
                    f"Section {index} of {total}:\n\n{section}"
                ),
            },
        ],
        options={"temperature": 0.1},
        stream=False,
    )

    return _message_content(response).strip()


def summarize_document(document_text, summary_type="detailed", model=None):
    """Summarize a document, handling long texts in sections."""
    if not document_text or not document_text.strip():
        raise ValueError("Document text is empty.")

    if summary_type not in SUMMARY_TYPES:
        raise ValueError("Summary type must be short or detailed.")

    model = model or current_app.config.get(
        "OLLAMA_DEFAULT_MODEL",
        "llama3.2"
    )

    client = get_client()
    sections = split_text(document_text)

    if not sections:
        raise ValueError("Document text is empty.")

    if len(sections) > MAX_SECTIONS:
        sections = sections[:MAX_SECTIONS]

    if len(sections) == 1:
        prepared_text = sections[0]
    else:
        section_summaries = [
            _summarize_section(client, model, section, index, len(sections))
            for index, section in enumerate(sections, start=1)
        ]
        prepared_text = "\n\n".join(
            f"[Section {index}]\n{summary}"
            for index, summary in enumerate(section_summaries, start=1)
            if summary
        )

        if not prepared_text.strip():
            raise ValueError("The document sections could not be summarized.")

    length_instruction = (
        "Keep the summary to at most three sentences and the key points to "
        "the six most important ones."
        if summary_type == "short"
        else "Write a thorough summary and include every important detail."
    )

    response = client.chat(
        model=model,
        messages=[
            {
                "role": "system",
                "content": SYSTEM_PROMPT,
            },
            {
                "role": "user",
                "content": (
                    f"{length_instruction}\n\n"
                    f"Document content:\n\n{prepared_text}"
                ),
            },
        ],
        format="json",
        options={"temperature": 0.2},
        stream=False,
    )

    try:
        payload = json.loads(clean_json_response(_message_content(response)))
    except json.JSONDecodeError as error:
        raise ValueError("The AI response was not valid JSON.") from error

    return _validate_summary(payload, summary_type)
