import re

from app.models import DocumentChunk, DocumentSession, UploadedFile

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "what", "when",
    "where", "which", "who", "how", "why", "are", "was", "were", "have",
    "has", "had", "can", "could", "would", "should", "about", "into",
    "your", "please", "tell", "give", "explain", "summarize",
}


def _tokenize(text):
    words = re.findall(r"[a-zA-Z0-9_]{2,}", (text or "").lower())
    return [w for w in words if w not in _STOPWORDS]


def retrieve_relevant_chunks(file_ids, query, top_k=5):
    """Score and return top matching DocumentChunk records for the given file IDs."""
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


def build_conversation_document_context(conversation_id, query, top_k=5):
    """Build a prompt context block from documents linked to a conversation."""
    sessions = DocumentSession.query.filter_by(conversation_id=conversation_id).all()
    file_ids = [s.uploaded_file_id for s in sessions]
    if not file_ids:
        return ""

    chunks = retrieve_relevant_chunks(file_ids, query, top_k=top_k)
    if not chunks:
        return ""

    files_by_id = {
        f.id: f.original_filename
        for f in UploadedFile.query.filter(UploadedFile.id.in_(file_ids)).all()
    }

    sections = []
    for chunk in chunks:
        filename = files_by_id.get(chunk.uploaded_file_id, f"File #{chunk.uploaded_file_id}")
        sections.append(f"[{filename} - chunk {chunk.chunk_index + 1}]\n{chunk.content}")

    return (
        "Relevant excerpts from documents attached to this conversation:\n\n"
        + "\n\n".join(sections)
    )
