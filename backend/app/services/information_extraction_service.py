import json
import re

from flask import current_app
from ollama import Client

from app.services.document_summary_service import split_text

MAX_SECTION_CHARS = 12000
MAX_SECTIONS = 6
MAX_ITEMS_PER_FIELD = 40
EXTRACTION_TIMEOUT = 240

# Primary field used to detect duplicates when merging sections.
EXTRACTION_FIELDS = {
    "people": ("name", "role", "evidence"),
    "organizations": ("name", "type", "evidence"),
    "dates": ("date", "description", "type"),
    "amounts": ("value", "currency", "description"),
    "contacts": ("value", "type", "owner"),
    "facts": ("fact", "evidence"),
}

SYSTEM_PROMPT = (
    "You are a document information extraction engine. Read the document "
    "text and reply with one JSON object only, using exactly these arrays:\n"
    '  "people": array of objects with "name", "role" and "evidence"\n'
    '  "organizations": array of objects with "name", "type" and "evidence"\n'
    '  "dates": array of objects with "date", "description" and "type"\n'
    '  "amounts": array of objects with "value", "currency" and "description"\n'
    '  "contacts": array of objects with "type", "value" and "owner"\n'
    '  "facts": array of objects with "fact" and "evidence"\n'
    "Extract only information that is explicitly present in the document. "
    "For people include employees, managers, signatories, clients and other "
    "named individuals. For organizations include companies, departments, "
    "agencies and institutions. For dates include every deadline, start "
    "date, end date, meeting, expiry and event. For amounts include "
    "salaries, fees, prices, totals and payments, and keep the currency. "
    "For contacts include emails, phone numbers and addresses. For facts "
    "include important obligations, terms and conditions. Put a short "
    "quoted or paraphrased excerpt from the document in every evidence "
    "field. Copy names, dates, amounts and contact details exactly as "
    "written; never round, shorten or invent digits. Return at most 20 "
    "items per category and keep each evidence excerpt under 25 words. Use "
    "empty arrays when a category has no entries. Never invent information "
    "and do not wrap the JSON in Markdown."
)

EVIDENCE_FIELDS = {"evidence"}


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
        timeout=max(configured_timeout, EXTRACTION_TIMEOUT)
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


def _clean_item(item, fields):
    """Keep expected string fields from an untrusted item."""
    cleaned = {}
    for field in fields:
        value = item.get(field)
        if not isinstance(value, str):
            value = "" if value is None else str(value)

        value = value.strip()
        limit = 500 if field in EVIDENCE_FIELDS else 300
        cleaned[field] = value[:limit]

    return cleaned


def normalize_list(value, fields):
    """Keep only valid dictionary items and expected fields."""
    if not isinstance(value, list):
        return []

    cleaned = []

    for item in value[:MAX_ITEMS_PER_FIELD]:
        if not isinstance(item, dict):
            continue

        cleaned_item = _clean_item(item, fields)
        if not cleaned_item[fields[0]]:
            continue

        cleaned.append(cleaned_item)

    return cleaned


def _dedupe_key(item, fields):
    # Dates, amounts and contacts may legitimately repeat a value with
    # different descriptions, so include the second field in their identity.
    if len(fields) > 1 and fields[0] in ("date", "value"):
        return (
            item.get(fields[0], "").lower(),
            item.get(fields[1], "").lower(),
        )

    return (item.get(fields[0], "").lower(),)


def merge_results(target, incoming):
    """Merge extraction results, removing duplicates and capping size."""
    for key, fields in EXTRACTION_FIELDS.items():
        seen = {
            _dedupe_key(item, fields)
            for item in target.get(key, [])
        }

        for item in incoming.get(key, []):
            if len(target.setdefault(key, [])) >= MAX_ITEMS_PER_FIELD:
                break

            identity = _dedupe_key(item, fields)
            if identity in seen:
                continue

            seen.add(identity)
            target[key].append(item)


def _validate_extraction(payload):
    """Validate and normalise untrusted AI output."""
    if not isinstance(payload, dict):
        raise ValueError("The AI response was not a JSON object.")

    result = {}
    for key, fields in EXTRACTION_FIELDS.items():
        result[key] = normalize_list(payload.get(key), fields)

    return result


def _extract_section(client, model, section, index, total):
    response = client.chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Section {index} of {total}:\n\n{section}"
                ),
            },
        ],
        format="json",
        options={"temperature": 0, "num_predict": 1536},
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

    return _validate_extraction(payload)


def extract_information(document_text, model=None):
    """Extract structured information, handling long texts in sections."""
    if not document_text or not document_text.strip():
        raise ValueError("Document text is empty.")

    model = model or current_app.config.get(
        "OLLAMA_DEFAULT_MODEL",
        "llama3.2"
    )

    client = get_ollama_client()
    sections = split_text(document_text, MAX_SECTION_CHARS)

    if not sections:
        raise ValueError("Document text is empty.")

    sections = sections[:MAX_SECTIONS]

    result = {key: [] for key in EXTRACTION_FIELDS}

    for index, section in enumerate(sections, start=1):
        extracted = _extract_section(
            client,
            model,
            section,
            index,
            len(sections)
        )
        merge_results(result, extracted)

    return result
