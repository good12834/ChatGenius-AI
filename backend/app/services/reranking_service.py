import re

TOKEN_PATTERN = re.compile(r"[\w.-]+", flags=re.UNICODE)

# Weights sum to 1 so rerank_score stays between 0 and 1.
OVERLAP_WEIGHT = 0.45
PHRASE_WEIGHT = 0.35
RRF_WEIGHT = 0.20


def words(text):
    return set(
        word.lower()
        for word in TOKEN_PATTERN.findall(text or "")
        if len(word) >= 2
    )


def _token_sequence(text):
    return [
        word.lower()
        for word in TOKEN_PATTERN.findall(text or "")
        if len(word) >= 2
    ]


def _longest_phrase_ratio(question_tokens, content_tokens):
    """Fraction of the question covered by its longest matching phrase."""
    if not question_tokens:
        return 0.0

    content = " " + " ".join(content_tokens) + " "

    for size in range(len(question_tokens), 0, -1):
        for start in range(len(question_tokens) - size + 1):
            phrase = " ".join(question_tokens[start:start + size])
            if phrase in content:
                return size / len(question_tokens)

    return 0.0


def rerank_results(question, results, top_k=8):
    """Lightweight local reranker.

    Combines:
    - Query term overlap
    - Exact phrase matching
    - RRF ranking

    This is a practical MVP reranker, not a trained cross-encoder.
    """
    query_terms = words(question)
    query_tokens = _token_sequence(question)

    max_rrf = max(
        (item.get("rrf_score") or 0) for item in results
    ) if results else 0

    ranked = []

    for item in results:
        content = item.get("content", "")
        content_terms = words(content)

        overlap = (
            len(query_terms & content_terms) / len(query_terms)
            if query_terms
            else 0.0
        )
        phrase = _longest_phrase_ratio(
            query_tokens,
            _token_sequence(content),
        )
        rrf = (
            (item.get("rrf_score") or 0) / max_rrf
            if max_rrf
            else 0.0
        )

        score = (
            OVERLAP_WEIGHT * overlap
            + PHRASE_WEIGHT * phrase
            + RRF_WEIGHT * rrf
        )

        ranked.append({
            **item,
            "rerank_score": round(score, 4),
        })

    ranked.sort(
        key=lambda item: (-item["rerank_score"], item.get("rrf_rank", 0))
    )

    return ranked[:top_k]
