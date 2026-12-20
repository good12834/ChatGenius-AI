import json
import logging
import re

from flask import current_app
from ollama import Client

from app.extensions import db
from app.models import (
    DocumentEntityMention,
    DocumentRelationshipEvidence,
    EntityRelationship,
    KnowledgeEntity,
)

logger = logging.getLogger(__name__)

ALLOWED_ENTITY_TYPES = {
    "PERSON",
    "ORGANIZATION",
    "LOCATION",
    "PRODUCT",
    "TECHNOLOGY",
    "DATE",
    "EVENT",
    "CONCEPT",
    "OTHER",
}

MAX_TEXT_CHARS = 18000
MAX_ENTITIES = 100
MAX_RELATIONSHIPS = 200
MAX_EVIDENCE_CHARS = 400
GRAPH_TIMEOUT = 240

SYSTEM_PROMPT = (
    "You are a knowledge graph extraction engine. Read the document text "
    "and reply with one JSON object only, using exactly these fields:\n"
    '  "entities": array of objects with "name", "entity_type", '
    '"description" and "properties"\n'
    '  "relationships": array of objects with "source", "target", '
    '"relationship_type" and "description"\n'
    "Rules:\n"
    "- entity_type must be one of " +
    json.dumps(sorted(ALLOWED_ENTITY_TYPES)) + "\n"
    "- A named individual is PERSON. A company, department, agency or "
    "institution is ORGANIZATION. A software product is PRODUCT. A "
    "framework, platform or tool is TECHNOLOGY. A city, country or "
    "address is LOCATION.\n"
    "- Use the entity name exactly as written in the document.\n"
    "- properties must be a JSON object of short key/value facts.\n"
    "- relationship source and target must be names from the entities "
    "array.\n"
    "- relationship_type is a short UPPER_SNAKE_CASE label such as "
    "WORKS_FOR, PART_OF, USES, LOCATED_IN or MENTIONS.\n"
    "- Only extract entities and relationships explicitly supported by "
    "the document. Do not invent information.\n"
    "- Use empty arrays when nothing is found and do not wrap the JSON in "
    "Markdown."
)


def _client():
    configured_timeout = current_app.config.get("OLLAMA_TIMEOUT", 120)

    return Client(
        host=current_app.config.get(
            "OLLAMA_HOST",
            "http://localhost:11434"
        ),
        timeout=max(configured_timeout, GRAPH_TIMEOUT)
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


def normalize_entity_name(name):
    """Case- and whitespace-insensitive entity identity."""
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def _clean_string(value, limit):
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _clean_properties(value):
    if not isinstance(value, dict):
        return {}

    cleaned = {}
    for key, item in list(value.items())[:10]:
        if not isinstance(key, str) or not key.strip():
            continue

        if isinstance(item, (str, int, float)) and not isinstance(item, bool):
            cleaned[key.strip()[:50]] = str(item)[:300]

    return cleaned


def _context_size(text):
    return min(32768, max(4096, len(text) // 3 + 2048))


def _validate_extraction(payload):
    """Validate and normalise untrusted AI graph output."""
    if not isinstance(payload, dict):
        raise ValueError("The AI response was not a JSON object.")

    entities = []
    seen_entities = set()

    raw_entities = payload.get("entities")
    if isinstance(raw_entities, list):
        for item in raw_entities[:MAX_ENTITIES]:
            if not isinstance(item, dict):
                continue

            name = _clean_string(item.get("name"), 255)
            name = re.sub(r"\s+", " ", name)
            if not name:
                continue

            entity_type = item.get("entity_type")
            entity_type = (
                entity_type.strip().upper()
                if isinstance(entity_type, str)
                else "OTHER"
            )
            if entity_type not in ALLOWED_ENTITY_TYPES:
                entity_type = "OTHER"

            key = (normalize_entity_name(name), entity_type)
            if key in seen_entities:
                continue
            seen_entities.add(key)

            entities.append({
                "name": name,
                "entity_type": entity_type,
                "description": _clean_string(
                    item.get("description"), 1000
                ),
                "properties": _clean_properties(item.get("properties")),
            })

    known_names = {
        normalize_entity_name(entity["name"]): entity["name"]
        for entity in entities
    }

    relationships = []
    seen_relationships = set()

    raw_relationships = payload.get("relationships")
    if isinstance(raw_relationships, list):
        for item in raw_relationships[:MAX_RELATIONSHIPS]:
            if not isinstance(item, dict):
                continue

            source = normalize_entity_name(
                _clean_string(item.get("source"), 255)
            )
            target = normalize_entity_name(
                _clean_string(item.get("target"), 255)
            )

            if (
                source not in known_names
                or target not in known_names
                or source == target
            ):
                continue

            relationship_type = (
                _clean_string(item.get("relationship_type"), 100)
                .upper()
                .replace(" ", "_")
            )
            if not relationship_type:
                continue

            key = (source, target, relationship_type)
            if key in seen_relationships:
                continue
            seen_relationships.add(key)

            relationships.append({
                "source": known_names[source],
                "target": known_names[target],
                "relationship_type": relationship_type,
                "description": _clean_string(
                    item.get("description"), 1000
                ),
            })

    return {
        "entities": entities,
        "relationships": relationships,
    }


def extract_entities_and_relationships(document_text, model=None):
    """Ask Ollama for entities and relationships, then validate them."""
    if not document_text or not document_text.strip():
        raise ValueError("Document text is empty.")

    text = document_text[:MAX_TEXT_CHARS]

    model = model or current_app.config.get(
        "OLLAMA_DEFAULT_MODEL",
        "llama3.2"
    )

    response = _client().chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        format="json",
        options={
            "temperature": 0,
            "num_predict": 2048,
            "num_ctx": _context_size(text),
        },
        stream=False,
    )

    try:
        payload = json.loads(clean_json_response(_message_content(response)))
    except json.JSONDecodeError as error:
        raise ValueError(
            "The AI response was not valid JSON."
        ) from error

    return _validate_extraction(payload)


def _find_evidence(chunks, name):
    """Return a short supporting snippet and its page for an entity."""
    return _find_evidence_for_names(chunks, [name])


def _find_evidence_for_names(chunks, names):
    """Return a snippet and page supporting any of the given names.

    Longer names are tried first so a relationship prefers a passage that
    contains both endpoints.
    """
    needles = []
    for name in names:
        if not name:
            continue

        needles.append(name.lower())

        parts = [part for part in name.split() if len(part) >= 3]
        if parts and parts[0].lower() != name.lower():
            needles.append(parts[0].lower())

    for needle in dict.fromkeys(needles):
        for chunk in chunks:
            content = chunk.content or ""
            index = content.lower().find(needle)
            if index == -1:
                continue

            start = max(0, index - 150)
            end = min(len(content), index + len(needle) + 150)
            snippet = content[start:end].strip()

            if start > 0:
                snippet = "..." + snippet
            if end < len(content):
                snippet = snippet + "..."

            return snippet[:MAX_EVIDENCE_CHARS], chunk.page_number

    return "", None


def save_document_graph(
    user_id,
    knowledge_base_id,
    document,
    extraction,
    chunks,
):
    """Persist entities, relationships and mentions for one document.

    Re-extracting a document refreshes its mentions instead of creating
    duplicates. Entities are shared across documents by normalized name
    and type within a knowledge base.
    """
    entities_saved = 0
    entities_matched = 0
    relationships_saved = 0
    relationships_skipped = 0
    mentions_saved = 0
    relationship_evidence_saved = 0

    DocumentEntityMention.query.filter_by(
        uploaded_file_id=document.id
    ).delete(synchronize_session=False)
    DocumentRelationshipEvidence.query.filter_by(
        uploaded_file_id=document.id
    ).delete(synchronize_session=False)
    db.session.flush()

    entities_by_key = {}

    for item in extraction.get("entities", []):
        normalized = normalize_entity_name(item["name"])

        entity = KnowledgeEntity.query.filter_by(
            knowledge_base_id=knowledge_base_id,
            normalized_name=normalized,
            entity_type=item["entity_type"],
        ).first()

        if entity:
            entities_matched += 1

            if not entity.description and item["description"]:
                entity.description = item["description"]

            if item["properties"]:
                entity.properties = {
                    **(entity.properties or {}),
                    **item["properties"],
                }
        else:
            entity = KnowledgeEntity(
                user_id=user_id,
                knowledge_base_id=knowledge_base_id,
                name=item["name"],
                normalized_name=normalized,
                entity_type=item["entity_type"],
                description=item["description"] or None,
                properties=item["properties"] or None,
            )
            db.session.add(entity)
            entities_saved += 1

        entities_by_key[(normalized, item["entity_type"])] = entity

    db.session.flush()

    for item in extraction.get("entities", []):
        entity = entities_by_key[
            (normalize_entity_name(item["name"]), item["entity_type"])
        ]
        evidence, page_number = _find_evidence(chunks, item["name"])

        existing = DocumentEntityMention.query.filter_by(
            entity_id=entity.id,
            uploaded_file_id=document.id,
            page_number=page_number,
        ).first()

        if existing:
            if evidence and not existing.evidence:
                existing.evidence = evidence
            continue

        db.session.add(DocumentEntityMention(
            entity_id=entity.id,
            uploaded_file_id=document.id,
            evidence=(
                evidence
                or item["description"]
                or (
                    f"{item['name']} is mentioned in "
                    f"{document.original_filename}."
                )
            ),
            page_number=page_number,
        ))
        mentions_saved += 1

    db.session.flush()

    entities_by_name = {}
    for entity in entities_by_key.values():
        entities_by_name.setdefault(entity.normalized_name, entity)

    for item in extraction.get("relationships", []):
        source = entities_by_name.get(
            normalize_entity_name(item["source"])
        )
        target = entities_by_name.get(
            normalize_entity_name(item["target"])
        )

        if not source or not target or source.id == target.id:
            relationships_skipped += 1
            continue

        relationship = EntityRelationship.query.filter_by(
            knowledge_base_id=knowledge_base_id,
            source_entity_id=source.id,
            target_entity_id=target.id,
            relationship_type=item["relationship_type"],
        ).first()

        if relationship:
            if item["description"] and not relationship.description:
                relationship.description = item["description"]
        else:
            relationship = EntityRelationship(
                user_id=user_id,
                knowledge_base_id=knowledge_base_id,
                source_entity_id=source.id,
                target_entity_id=target.id,
                relationship_type=item["relationship_type"],
                description=item["description"] or None,
            )
            db.session.add(relationship)
            relationships_saved += 1

        db.session.flush()

        evidence_text, page_number = _find_evidence_for_names(
            chunks,
            [source.name, target.name]
        )

        existing_evidence = DocumentRelationshipEvidence.query.filter_by(
            relationship_id=relationship.id,
            uploaded_file_id=document.id,
            page_number=page_number,
        ).first()

        if existing_evidence:
            if evidence_text and not existing_evidence.evidence:
                existing_evidence.evidence = evidence_text
        else:
            db.session.add(DocumentRelationshipEvidence(
                relationship_id=relationship.id,
                uploaded_file_id=document.id,
                evidence=(
                    evidence_text
                    or item["description"]
                    or (
                        f"{source.name} and {target.name} are connected in "
                        f"{document.original_filename}."
                    )
                ),
                page_number=page_number,
            ))
            relationship_evidence_saved += 1

    db.session.flush()

    # Relationships no longer supported by any document are removed.
    unsupported = EntityRelationship.query.filter(
        EntityRelationship.knowledge_base_id == knowledge_base_id,
        ~EntityRelationship.document_evidence.any()
    ).all()
    for relationship in unsupported:
        db.session.delete(relationship)

    # Entities left without any document mention are no longer supported.
    orphans = KnowledgeEntity.query.filter(
        KnowledgeEntity.knowledge_base_id == knowledge_base_id,
        ~KnowledgeEntity.mentions.any()
    ).all()

    orphan_ids = [orphan.id for orphan in orphans]
    if orphan_ids:
        EntityRelationship.query.filter(
            db.or_(
                EntityRelationship.source_entity_id.in_(orphan_ids),
                EntityRelationship.target_entity_id.in_(orphan_ids),
            )
        ).delete(synchronize_session=False)
        KnowledgeEntity.query.filter(
            KnowledgeEntity.id.in_(orphan_ids)
        ).delete(synchronize_session=False)

    db.session.commit()

    return {
        "entities_saved": entities_saved,
        "entities_matched": entities_matched,
        "relationships_saved": relationships_saved,
        "relationships_skipped": relationships_skipped,
        "mentions_saved": mentions_saved,
        "relationship_evidence_saved": relationship_evidence_saved,
    }
