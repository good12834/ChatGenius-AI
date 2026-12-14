import logging
import os
from threading import Lock

logger = logging.getLogger(__name__)

MODEL_NAME = os.getenv(
    "RERANKER_MODEL",
    "cross-encoder/ms-marco-MiniLM-L-6-v2"
)
DEVICE = os.getenv("RERANKER_DEVICE", "cpu")
BATCH_SIZE = int(os.getenv("RERANKER_BATCH_SIZE", "16"))

_model = None
_model_lock = Lock()
_model_failed = False


def get_cross_encoder():
    """Load the model only once, when it is first needed."""
    global _model, _model_failed

    if _model is not None:
        return _model

    if _model_failed:
        raise RuntimeError("The Cross-Encoder model could not be loaded.")

    with _model_lock:
        if _model is None:
            if _model_failed:
                raise RuntimeError(
                    "The Cross-Encoder model could not be loaded."
                )

            from sentence_transformers import CrossEncoder

            logger.info("Loading Cross-Encoder model: %s", MODEL_NAME)

            try:
                _model = CrossEncoder(MODEL_NAME, device=DEVICE)
            except Exception:
                _model_failed = True
                logger.exception("Could not load the Cross-Encoder model")
                raise

    return _model


def _to_float(value):
    if hasattr(value, "item"):
        return float(value.item())
    return float(value)


def rerank_with_cross_encoder(query, candidates, top_k=8):
    """Rank candidate passages against the query with a local Cross-Encoder.

    The returned ``rerank_score`` is a raw model ranking score (a logit),
    not a probability or a confidence percentage.
    """
    if not candidates:
        return []

    model = get_cross_encoder()

    pairs = [
        (query, item.get("content") or "")
        for item in candidates
    ]

    scores = model.predict(
        pairs,
        batch_size=BATCH_SIZE,
        show_progress_bar=False,
    )

    ranked = [
        {
            **item,
            "rerank_score": round(_to_float(score), 4),
            "rerank_method": "cross_encoder",
        }
        for item, score in zip(candidates, scores)
    ]

    ranked.sort(key=lambda item: -item["rerank_score"])

    return ranked[:top_k]
