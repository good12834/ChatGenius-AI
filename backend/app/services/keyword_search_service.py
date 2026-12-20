import re
from functools import reduce
from operator import add

from sqlalchemy import case, or_

from app.extensions import db
from app.models import DocumentChunk, UploadedFile

TOKEN_PATTERN = re.compile(r"[\w.-]+", flags=re.UNICODE)
MAX_TERMS = 12


def tokenize_query(query):
    """Extract useful search terms without creating empty tokens."""
    return list(dict.fromkeys(
        token.lower()
        for token in TOKEN_PATTERN.findall(query or "")
        if len(token) >= 2
    ))


def escape_like_term(term):
    """Escape LIKE wildcards so user input is matched literally."""
    return (
        term.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def keyword_search(
    knowledge_base_id,
    user_id,
    query,
    limit=20,
):
    """Search document text for exact words, names, numbers and phrases.

    Only chunks from ready documents in the given knowledge base, owned by
    the given user, are searched. Results are ordered by how many query
    terms each chunk matches before the limit is applied.
    """
    terms = tokenize_query(query)
    if not terms:
        return []

    conditions = [
        DocumentChunk.content.ilike(
            "%" + escape_like_term(term) + "%",
            escape="\\"
        )
        for term in terms[:MAX_TERMS]
    ]

    match_score = reduce(
        add,
        [case((condition, 1), else_=0) for condition in conditions]
    )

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
            or_(*conditions),
        )
        .order_by(match_score.desc(), DocumentChunk.id.asc())
        .limit(limit)
        .all()
    )

    results = []
    for chunk in chunks:
        content = chunk.content or ""
        content_lower = content.lower()
        document = chunk.uploaded_file

        results.append({
            "chunk_id": chunk.id,
            "document_id": chunk.uploaded_file_id,
            "document_name": (
                document.original_filename
                if document
                else "Uploaded document"
            ),
            "page_number": chunk.page_number,
            "content": content,
            "matched_terms": [
                term for term in terms if term in content_lower
            ],
            "search_type": "keyword",
        })

    return results
