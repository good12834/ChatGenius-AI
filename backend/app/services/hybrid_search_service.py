from app.models import UploadedFile
from app.services.keyword_search_service import keyword_search
from app.services.retrieval_service import search_knowledge_base_advanced

DEFAULT_RRF_K = 60
MAX_SEMANTIC_CHUNKS_PER_FILE = 5


def get_value(item, key, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def result_key(item):
    """Use the chunk ID where available.

    Fall back to document, page and content for older retrieval services.
    """
    chunk_id = item.get("chunk_id")
    if chunk_id is not None:
        return f"chunk:{chunk_id}"

    return (
        "fallback:"
        f"{item.get('document_id')}|"
        f"{item.get('page_number')}|"
        f"{(item.get('content') or '')[:200]}"
    )


def _semantic_results(
    knowledge_base_id,
    user_id,
    question,
    limit,
):
    """Run semantic search and normalise the results."""
    entries = search_knowledge_base_advanced(
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
        question=question,
        top_k=limit,
        min_score=0.0,
        max_chunks_per_file=MAX_SEMANTIC_CHUNKS_PER_FILE,
    )

    if not entries:
        return []

    document_ids = {
        entry["chunk"].uploaded_file_id for entry in entries
    }
    names = {
        document.id: document.original_filename
        for document in UploadedFile.query.filter(
            UploadedFile.id.in_(document_ids),
            UploadedFile.user_id == user_id,
        ).all()
    }

    results = []
    for entry in entries:
        chunk = entry["chunk"]
        results.append({
            "chunk_id": chunk.id,
            "document_id": chunk.uploaded_file_id,
            "document_name": names.get(
                chunk.uploaded_file_id,
                "Uploaded document",
            ),
            "page_number": chunk.page_number,
            "content": chunk.content or "",
            "semantic_score": entry.get("relevance"),
            "search_type": "semantic",
        })

    return results


def reciprocal_rank_fusion(rankings, k=DEFAULT_RRF_K, final_limit=12):
    """Merge ranked result lists with Reciprocal Rank Fusion.

    RRF: score(d) = sum over rankings of 1 / (k + rank(d)).

    It combines rankings without assuming semantic similarity and keyword
    match counts share a scale.
    """
    fused = {}

    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            key = result_key(item)
            entry = fused.get(key)

            if entry is None:
                entry = {
                    **item,
                    "found_by": [],
                    "rrf_score": 0.0,
                }
                fused[key] = entry

            entry["rrf_score"] += 1.0 / (k + rank)

            search_type = item.get("search_type")
            if search_type and search_type not in entry["found_by"]:
                entry["found_by"].append(search_type)

            # Keep metadata contributed by the other ranking.
            for field in ("semantic_score", "matched_terms"):
                if item.get(field) and not entry.get(field):
                    entry[field] = item[field]

            if not entry.get("content") and item.get("content"):
                entry["content"] = item["content"]

    ordered = sorted(
        fused.values(),
        key=lambda item: -item["rrf_score"],
    )

    for rank, item in enumerate(ordered, start=1):
        item["rrf_rank"] = rank
        item["rrf_score"] = round(item["rrf_score"], 6)

    return ordered[:final_limit]


def hybrid_search(
    knowledge_base_id,
    user_id,
    question,
    semantic_limit=20,
    keyword_limit=20,
    final_limit=12,
    rrf_k=DEFAULT_RRF_K,
):
    """Combine semantic and keyword search, then fuse the rankings."""
    semantic = _semantic_results(
        knowledge_base_id,
        user_id,
        question,
        semantic_limit,
    )
    keyword = keyword_search(
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
        query=question,
        limit=keyword_limit,
    )

    if not semantic and not keyword:
        return []

    return reciprocal_rank_fusion(
        [semantic, keyword],
        k=rrf_k,
        final_limit=final_limit,
    )
