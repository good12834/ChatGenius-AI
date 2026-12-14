from collections import deque

import sqlalchemy as sa

from app.models import (
    EntityRelationship,
    KnowledgeEntity,
)
from app.services.keyword_search_service import escape_like_term

MAX_CONNECTIONS = 50
MAX_PATHS = 10
MAX_HOPS = 5
MAX_PATH_EVIDENCE = 6


def search_entities(
    user_id,
    knowledge_base_id,
    query,
    entity_type=None,
    limit=30,
):
    """Find entities in a knowledge base by (partial) name and type."""
    query = (query or "").strip()
    if not query:
        return []

    search = KnowledgeEntity.query.filter_by(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id
    ).filter(
        KnowledgeEntity.name.ilike(
            "%" + escape_like_term(query) + "%",
            escape="\\"
        )
    )

    if entity_type:
        search = search.filter(
            KnowledgeEntity.entity_type == entity_type.upper()
        )

    return [
        entity.to_dict()
        for entity in (
            search
            .order_by(KnowledgeEntity.name.asc())
            .limit(limit)
            .all()
        )
    ]


def _relationship_evidence(relationship):
    return [
        {
            "evidence": item.evidence,
            "document_id": item.uploaded_file_id,
            "document_name": (
                item.uploaded_file.original_filename
                if item.uploaded_file
                else None
            ),
            "page_number": item.page_number,
        }
        for item in relationship.document_evidence
    ]


def _mention_evidence(entity):
    """Fallback for relationships saved before evidence was recorded."""
    return [
        {
            "evidence": mention.evidence,
            "document_id": mention.uploaded_file_id,
            "document_name": (
                mention.uploaded_file.original_filename
                if mention.uploaded_file
                else None
            ),
            "page_number": mention.page_number,
        }
        for mention in entity.mentions
    ]


def get_entity_connections(user_id, knowledge_base_id, entity_id):
    """Return an entity and its directly connected entities."""
    entity = KnowledgeEntity.query.filter_by(
        id=entity_id,
        user_id=user_id,
        knowledge_base_id=knowledge_base_id
    ).first()

    if not entity:
        return None

    relationships = (
        EntityRelationship.query
        .filter(
            EntityRelationship.user_id == user_id,
            EntityRelationship.knowledge_base_id == knowledge_base_id,
            sa.or_(
                EntityRelationship.source_entity_id == entity.id,
                EntityRelationship.target_entity_id == entity.id
            )
        )
        .order_by(EntityRelationship.id.asc())
        .limit(MAX_CONNECTIONS)
        .all()
    )

    connections = []
    for relationship in relationships:
        outgoing = relationship.source_entity_id == entity.id
        neighbor = (
            relationship.target_entity
            if outgoing
            else relationship.source_entity
        )

        evidence = _relationship_evidence(relationship)
        if not evidence and neighbor is not None:
            evidence = _mention_evidence(neighbor)

        connections.append({
            "relationship_id": relationship.id,
            "relationship_type": relationship.relationship_type,
            "direction": "outgoing" if outgoing else "incoming",
            "description": relationship.description,
            "entity": neighbor.to_dict() if neighbor else None,
            "evidence": evidence,
        })

    return {
        "entity": entity.to_dict(),
        "connections": connections,
    }


def _path_evidence(relationship_entries):
    evidence = []
    seen = set()

    for entry in relationship_entries:
        for item in _relationship_evidence(entry["relationship"]):
            key = (
                item.get("document_id"),
                item.get("page_number"),
                item.get("evidence"),
            )
            if key in seen:
                continue
            seen.add(key)
            evidence.append(item)

            if len(evidence) >= MAX_PATH_EVIDENCE:
                return evidence

    return evidence


def find_entity_paths(
    user_id,
    knowledge_base_id,
    entity_id,
    max_hops=3,
    limit=MAX_PATHS,
):
    """Breadth-first traversal that never revisits an entity in a path."""
    entity = KnowledgeEntity.query.filter_by(
        id=entity_id,
        user_id=user_id,
        knowledge_base_id=knowledge_base_id
    ).first()

    if not entity:
        return None

    max_hops = max(1, min(int(max_hops), MAX_HOPS))
    limit = max(1, min(int(limit), MAX_PATHS))

    entities_by_id = {
        item.id: item
        for item in KnowledgeEntity.query.filter_by(
            user_id=user_id,
            knowledge_base_id=knowledge_base_id
        ).all()
    }

    relationships = (
        EntityRelationship.query
        .filter_by(
            user_id=user_id,
            knowledge_base_id=knowledge_base_id
        )
        .order_by(EntityRelationship.id.asc())
        .all()
    )

    adjacency = {}
    for relationship in relationships:
        adjacency.setdefault(
            relationship.source_entity_id, []
        ).append((
            relationship.target_entity_id,
            relationship,
            "outgoing",
        ))
        adjacency.setdefault(
            relationship.target_entity_id, []
        ).append((
            relationship.source_entity_id,
            relationship,
            "incoming",
        ))

    paths = []
    queue = deque([([entity.id], [])])

    while queue and len(paths) < limit:
        entity_ids, relationship_entries = queue.popleft()

        if len(relationship_entries) >= max_hops:
            continue

        current_id = entity_ids[-1]

        for neighbor_id, relationship, direction in adjacency.get(
            current_id, []
        ):
            if neighbor_id in entity_ids:
                continue

            if neighbor_id not in entities_by_id:
                continue

            new_ids = entity_ids + [neighbor_id]
            new_entries = relationship_entries + [
                {"relationship": relationship, "direction": direction}
            ]

            paths.append({
                "hops": len(new_entries),
                "entities": [
                    entities_by_id[item_id].to_dict()
                    for item_id in new_ids
                ],
                "relationships": [
                    {
                        "relationship_id": entry["relationship"].id,
                        "relationship_type": (
                            entry["relationship"].relationship_type
                        ),
                        "direction": entry["direction"],
                        "source_name": (
                            entry["relationship"].source_entity.name
                            if entry["relationship"].source_entity
                            else None
                        ),
                        "target_name": (
                            entry["relationship"].target_entity.name
                            if entry["relationship"].target_entity
                            else None
                        ),
                    }
                    for entry in new_entries
                ],
                "evidence": _path_evidence(new_entries),
            })

            if len(paths) >= limit:
                break

            queue.append((new_ids, new_entries))

    return {
        "entity": entity.to_dict(),
        "paths": paths,
    }
