import logging

from flask import Blueprint, jsonify, request, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import (
    User,
    KnowledgeBase,
    UploadedFile,
    DocumentChunk,
    KnowledgeEntity,
    EntityRelationship,
)
from app.services.knowledge_graph_service import (
    ALLOWED_ENTITY_TYPES,
    extract_entities_and_relationships,
    save_document_graph,
)
from app.services.keyword_search_service import escape_like_term
from app.services.graph_search_service import (
    find_entity_paths,
    get_entity_connections,
    search_entities,
)
from app.services.graph_reasoning_service import answer_graph_question

knowledge_graph_bp = Blueprint(
    "knowledge_graph",
    __name__,
    url_prefix="/api/knowledge-bases"
)

logger = logging.getLogger(__name__)

MAX_GRAPH_NODES = 300
MAX_GRAPH_EDGES = 600


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


def _unauthorized():
    return jsonify({
        "success": False,
        "message": "User not found or inactive"
    }), 401


def _owned_collection(knowledge_base_id, user_id):
    return KnowledgeBase.query.filter_by(
        id=knowledge_base_id,
        user_id=user_id
    ).first()


@knowledge_graph_bp.route(
    "/<int:knowledge_base_id>/documents/<int:file_id>/extract-graph",
    methods=["POST"]
)
@jwt_required()
def extract_document_graph(knowledge_base_id, file_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(knowledge_base_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    document = UploadedFile.query.filter_by(
        id=file_id,
        user_id=user.id,
        knowledge_base_id=collection.id
    ).first()

    if not document:
        return jsonify({
            "success": False,
            "message": "Document not found."
        }), 404

    # "processed" is the legacy status used by older uploads.
    if document.status not in ("ready", "processed"):
        return jsonify({
            "success": False,
            "message": "Process the document before graph extraction."
        }), 400

    chunks = (
        DocumentChunk.query
        .filter_by(uploaded_file_id=document.id)
        .order_by(DocumentChunk.chunk_index.asc())
        .all()
    )

    document_text = "\n\n".join(
        chunk.content for chunk in chunks if chunk.content
    )

    if not document_text.strip():
        return jsonify({
            "success": False,
            "message": "No extracted document text is available."
        }), 400

    data = request.get_json(silent=True) or {}
    requested_model = data.get("model")

    if requested_model is not None and (
        not isinstance(requested_model, str)
        or not requested_model.strip()
    ):
        return jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400

    model_name = (
        requested_model.strip()
        if requested_model
        else current_app.config.get("OLLAMA_DEFAULT_MODEL", "llama3.2")
    )

    try:
        extraction = extract_entities_and_relationships(
            document_text,
            model=model_name
        )
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception:
        logger.exception("Knowledge graph extraction failed")
        return jsonify({
            "success": False,
            "message": (
                "Knowledge graph extraction failed. Check that Ollama is "
                "running and the selected model is installed."
            )
        }), 503

    try:
        stats = save_document_graph(
            user_id=user.id,
            knowledge_base_id=collection.id,
            document=document,
            extraction=extraction,
            chunks=chunks,
        )
    except Exception:
        db.session.rollback()
        logger.exception("Could not save the knowledge graph")
        return jsonify({
            "success": False,
            "message": "Could not save the knowledge graph."
        }), 500

    return jsonify({
        "success": True,
        "message": "Document knowledge graph extracted.",
        "data": stats,
    }), 200


@knowledge_graph_bp.route(
    "/<int:knowledge_base_id>/graph",
    methods=["GET"]
)
@jwt_required()
def get_knowledge_graph(knowledge_base_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(knowledge_base_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    raw_types = request.args.get("entity_type", "")
    entity_types_filter = [
        item.strip().upper()
        for item in raw_types.split(",")
        if item.strip()
    ]
    invalid_types = [
        item for item in entity_types_filter
        if item not in ALLOWED_ENTITY_TYPES
    ]
    if invalid_types:
        return jsonify({
            "success": False,
            "message": (
                "Unknown entity type. Allowed types: "
                + ", ".join(sorted(ALLOWED_ENTITY_TYPES))
            )
        }), 400

    search = (request.args.get("q") or "").strip()[:200]

    base_query = KnowledgeEntity.query.filter_by(
        knowledge_base_id=collection.id,
        user_id=user.id
    )

    total_entities = base_query.count()

    base_relationships = EntityRelationship.query.filter_by(
        knowledge_base_id=collection.id,
        user_id=user.id
    )
    total_relationships = base_relationships.count()

    node_query = base_query
    if entity_types_filter:
        node_query = node_query.filter(
            KnowledgeEntity.entity_type.in_(entity_types_filter)
        )
    if search:
        node_query = node_query.filter(
            KnowledgeEntity.name.ilike(
                "%" + escape_like_term(search) + "%",
                escape="\\"
            )
        )

    nodes = (
        node_query
        .order_by(KnowledgeEntity.name.asc())
        .limit(MAX_GRAPH_NODES)
        .all()
    )
    node_ids = [node.id for node in nodes]

    edge_query = base_relationships
    if entity_types_filter or search:
        edge_query = edge_query.filter(
            EntityRelationship.source_entity_id.in_(node_ids),
            EntityRelationship.target_entity_id.in_(node_ids),
        )

    edges = (
        edge_query
        .order_by(EntityRelationship.id.asc())
        .limit(MAX_GRAPH_EDGES)
        .all()
    )

    available_types = [
        row[0]
        for row in (
            db.session.query(KnowledgeEntity.entity_type)
            .filter_by(
                knowledge_base_id=collection.id,
                user_id=user.id
            )
            .distinct()
            .order_by(KnowledgeEntity.entity_type.asc())
            .all()
        )
    ]

    return jsonify({
        "success": True,
        "data": {
            "nodes": [node.to_dict() for node in nodes],
            "edges": [edge.to_dict() for edge in edges],
            "total_entities": total_entities,
            "total_relationships": total_relationships,
            "filtered_entities": len(nodes),
            "filtered_relationships": len(edges),
            "entity_types": available_types,
            "filters": {
                "entity_type": entity_types_filter or None,
                "q": search or None,
            },
        }
    }), 200


@knowledge_graph_bp.route(
    "/<int:knowledge_base_id>/graph/search",
    methods=["GET"]
)
@jwt_required()
def graph_search(knowledge_base_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(knowledge_base_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    query = (request.args.get("q") or "").strip()
    if not query:
        return jsonify({
            "success": False,
            "message": "Search query is required."
        }), 400

    entity_type = (request.args.get("type") or "").strip().upper()
    if entity_type and entity_type not in ALLOWED_ENTITY_TYPES:
        return jsonify({
            "success": False,
            "message": (
                "Unknown entity type. Allowed types: "
                + ", ".join(sorted(ALLOWED_ENTITY_TYPES))
            )
        }), 400

    entities = search_entities(
        user_id=user.id,
        knowledge_base_id=collection.id,
        query=query,
        entity_type=entity_type or None,
    )

    return jsonify({
        "success": True,
        "data": {
            "entities": entities,
            "total": len(entities),
        }
    }), 200


@knowledge_graph_bp.route(
    "/<int:knowledge_base_id>/graph/entities/<int:entity_id>/connections",
    methods=["GET"]
)
@jwt_required()
def entity_connections(knowledge_base_id, entity_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(knowledge_base_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    details = get_entity_connections(
        user_id=user.id,
        knowledge_base_id=collection.id,
        entity_id=entity_id,
    )

    if not details:
        return jsonify({
            "success": False,
            "message": "Entity not found."
        }), 404

    return jsonify({
        "success": True,
        "data": details,
    }), 200


@knowledge_graph_bp.route(
    "/<int:knowledge_base_id>/graph/entities/<int:entity_id>/paths",
    methods=["GET"]
)
@jwt_required()
def entity_paths(knowledge_base_id, entity_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(knowledge_base_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    raw_hops = request.args.get("max_hops", "3")
    try:
        max_hops = int(raw_hops)
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "max_hops must be an integer between 1 and 5."
        }), 400

    if not 1 <= max_hops <= 5:
        return jsonify({
            "success": False,
            "message": "max_hops must be an integer between 1 and 5."
        }), 400

    result = find_entity_paths(
        user_id=user.id,
        knowledge_base_id=collection.id,
        entity_id=entity_id,
        max_hops=max_hops,
    )

    if not result:
        return jsonify({
            "success": False,
            "message": "Entity not found."
        }), 404

    return jsonify({
        "success": True,
        "data": result,
    }), 200


@knowledge_graph_bp.route(
    "/<int:knowledge_base_id>/graph/ask",
    methods=["POST"]
)
@jwt_required()
def ask_graph_question(knowledge_base_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(knowledge_base_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    body = request.get_json(silent=True) or {}
    question = body.get("question")

    if not isinstance(question, str) or not question.strip():
        return jsonify({
            "success": False,
            "message": "Question is required."
        }), 400

    question = question.strip()
    if len(question) > 5000:
        return jsonify({
            "success": False,
            "message": "Question must be 5000 characters or fewer."
        }), 400

    requested_model = body.get("model")
    if requested_model is not None and (
        not isinstance(requested_model, str)
        or not requested_model.strip()
    ):
        return jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400

    model_name = (
        requested_model.strip()
        if requested_model
        else current_app.config.get("OLLAMA_DEFAULT_MODEL", "llama3.2")
    )

    try:
        result = answer_graph_question(
            knowledge_base_id=collection.id,
            user_id=user.id,
            question=question,
            model=model_name,
        )
    except Exception:
        logger.exception("Graph reasoning failed")
        return jsonify({
            "success": False,
            "message": (
                "Could not answer this question. Check that Ollama is "
                "running and the selected model is installed."
            )
        }), 503

    return jsonify({
        "success": True,
        "data": result,
    }), 200
