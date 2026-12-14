import math
import re

from app.models import DocumentChunk, DocumentSession, UploadedFile
from app.services.embedding_service import create_embedding

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "what", "when",
    "where", "which", "who", "how", "why", "are", "was", "were", "have",
    "has", "had", "can", "could", "would", "should", "about", "into",
    "your", "please", "tell", "give", "explain", "summarize",
}


def cosine_similarity(vector_a, vector_b):
    """Return the cosine similarity of two equal-length vectors."""
    if not vector_a or not vector_b or len(vector_a) != len(vector_b):
        return 0.0

    dot_product = sum(a * b for a, b in zip(vector_a, vector_b))
    magnitude_a = math.sqrt(sum(a * a for a in vector_a))
    magnitude_b = math.sqrt(sum(b * b for b in vector_b))

    if magnitude_a == 0 or magnitude_b == 0:
        return 0.0

    return dot_product / (magnitude_a * magnitude_b)


def _rank_chunks(chunks, question, top_k):
    """Rank chunks by embedding similarity. Returns ``(chunk, score)`` pairs."""
    embedded_chunks = [
        chunk for chunk in chunks
        if isinstance(chunk.embedding, list) and chunk.embedding
    ]
    if not embedded_chunks:
        return []

    question_embedding = create_embedding(question)
    scored = [
        (cosine_similarity(question_embedding, chunk.embedding), chunk)
        for chunk in embedded_chunks
    ]
    scored.sort(key=lambda item: (-item[0], item[1].chunk_index))

    return scored[:top_k]


def search_document_chunks(file_id, user_id, question, top_k=5):
    """Return the most relevant embedded chunks for one owned document."""
    chunks = (
        DocumentChunk.query
        .filter_by(uploaded_file_id=file_id, user_id=user_id)
        .order_by(DocumentChunk.chunk_index.asc())
        .all()
    )

    if not chunks:
        return []

    return [
        {"chunk": chunk, "relevance": round(score, 4)}
        for score, chunk in _rank_chunks(chunks, question, top_k)
    ]


def search_knowledge_base_chunks(knowledge_base_id, user_id, question, top_k=8):
    """Return the most relevant chunks across every ready document in a
    knowledge base owned by the given user."""
    chunks = (
        DocumentChunk.query
        .join(
            UploadedFile,
            DocumentChunk.uploaded_file_id == UploadedFile.id
        )
        .filter(
            UploadedFile.knowledge_base_id == knowledge_base_id,
            UploadedFile.user_id == user_id,
            UploadedFile.status == "ready",
            DocumentChunk.user_id == user_id,
            DocumentChunk.embedding.isnot(None),
        )
        .all()
    )

    if not chunks:
        return []

    return [
        {"chunk": chunk, "relevance": round(score, 4)}
        for score, chunk in _rank_chunks(chunks, question, top_k)
    ]


def search_knowledge_base_advanced(
    knowledge_base_id,
    user_id,
    question,
    top_k=8,
    min_score=0.25,
    max_chunks_per_file=3,
):
    """Rank chunks across a knowledge base with relevance filtering.

    Weak matches are dropped, no single document may dominate the context,
    and the strongest sources are returned first.
    """
    chunks = (
        DocumentChunk.query
        .join(
            UploadedFile,
            DocumentChunk.uploaded_file_id == UploadedFile.id
        )
        .filter(
            UploadedFile.knowledge_base_id == knowledge_base_id,
            UploadedFile.user_id == user_id,
            UploadedFile.status == "ready",
            DocumentChunk.user_id == user_id,
            DocumentChunk.embedding.isnot(None),
        )
        .all()
    )

    if not chunks:
        return []

    question_embedding = create_embedding(question)

    ranked = []
    for chunk in chunks:
        if not isinstance(chunk.embedding, list) or not chunk.embedding:
            continue

        score = cosine_similarity(question_embedding, chunk.embedding)
        if score >= min_score:
            ranked.append((score, chunk))

    ranked.sort(
        key=lambda item: (
            -item[0],
            item[1].uploaded_file_id,
            item[1].chunk_index,
        )
    )

    selected = []
    per_file = {}
    for score, chunk in ranked:
        used = per_file.get(chunk.uploaded_file_id, 0)
        if used >= max_chunks_per_file:
            continue

        per_file[chunk.uploaded_file_id] = used + 1
        selected.append({"chunk": chunk, "relevance": round(score, 4)})

        if len(selected) >= top_k:
            break

    return selected


def retrieve_relevant_chunks(file_ids, query, top_k=5):
    """Keyword-based fallback used when embeddings are unavailable."""
    if not file_ids:
        return []

    chunks = (
        DocumentChunk.query
        .filter(DocumentChunk.uploaded_file_id.in_(file_ids))
        .order_by(DocumentChunk.uploaded_file_id.asc(), DocumentChunk.chunk_index.asc())
        .all()
    )

    if not chunks:
        return []

    query_terms = set(_tokenize(query))
    if not query_terms:
        return chunks[:top_k]

    scored = []
    for chunk in chunks:
        chunk_words = _tokenize(chunk.content)
        if not chunk_words:
            continue
        overlap = sum(1 for word in chunk_words if word in query_terms)
        unique_hits = len(set(chunk_words) & query_terms)
        score = unique_hits * 3 + overlap
        scored.append((score, chunk))

    scored.sort(key=lambda item: (-item[0], item[1].chunk_index))
    top = [chunk for score, chunk in scored if score > 0][:top_k]

    # Fall back to leading chunks for broad queries like "summarize this".
    return top if top else chunks[:top_k]


def _tokenize(text):
    words = re.findall(r"[a-zA-Z0-9_]{2,}", (text or "").lower())
    return [word for word in words if word not in _STOPWORDS]


def _owned_files(file_ids, user_id=None):
    if not file_ids:
        return []

    query = UploadedFile.query.filter(UploadedFile.id.in_(file_ids))
    if user_id is not None:
        query = query.filter(UploadedFile.user_id == user_id)

    return query.all()


def _format_context(selected, files_by_id):
    sections = []
    for entry in selected:
        chunk = entry["chunk"] if isinstance(entry, dict) else entry
        filename = files_by_id.get(
            chunk.uploaded_file_id,
            f"File #{chunk.uploaded_file_id}"
        )
        location = f"chunk {chunk.chunk_index + 1}"
        if chunk.page_number:
            location = f"page {chunk.page_number}, {location}"
        sections.append(f"[{filename} - {location}]\n{chunk.content}")

    return (
        "Relevant excerpts from documents attached to this conversation:\n\n"
        + "\n\n".join(sections)
    )


def build_conversation_document_context(
    conversation_id,
    query,
    top_k=5,
    user_id=None,
):
    """Build a prompt context block from documents linked to a conversation.

    Semantic retrieval is preferred. If embeddings are unavailable (for
    example during first-time processing or when Ollama is down), keyword
    matching keeps existing chat behaviour working.
    """
    sessions = DocumentSession.query.filter_by(
        conversation_id=conversation_id
    ).all()
    file_ids = [session.uploaded_file_id for session in sessions]
    if not file_ids:
        return ""

    files = _owned_files(file_ids, user_id)
    if not files:
        return ""

    files_by_id = {file.id: file.original_filename for file in files}
    file_ids = list(files_by_id)

    chunks = (
        DocumentChunk.query
        .filter(DocumentChunk.uploaded_file_id.in_(file_ids))
        .order_by(DocumentChunk.chunk_index.asc())
        .all()
    )
    if not chunks:
        return ""

    selected = []
    try:
        selected = _rank_chunks(chunks, query, top_k)
    except Exception:
        selected = []

    if selected:
        return _format_context(selected, files_by_id)

    fallback = retrieve_relevant_chunks(file_ids, query, top_k=top_k)
    return _format_context(fallback, files_by_id)
