from app.models import DocumentChunk, UploadedFile
from app.services.embedding_service import create_embedding
from app.services.retrieval_service import cosine_similarity


class DocumentSearchService:
    """Semantic search across one or more owned, indexed attachments."""

    @staticmethod
    def search_attachments(
        attachment_ids,
        user_id,
        question,
        top_k=8,
        max_chunks_per_file=4,
    ):
        """Return the highest-scoring chunks filtered by attachment_ids in SQL."""
        if not attachment_ids:
            return []

        chunks = (
            DocumentChunk.query
            .join(
                UploadedFile,
                DocumentChunk.uploaded_file_id == UploadedFile.id,
            )
            .filter(
                DocumentChunk.uploaded_file_id.in_(attachment_ids),
                DocumentChunk.user_id == user_id,
                UploadedFile.user_id == user_id,
                UploadedFile.status == "ready",
                DocumentChunk.embedding.isnot(None),
            )
            .all()
        )

        embedded_chunks = [
            chunk for chunk in chunks
            if isinstance(chunk.embedding, list) and chunk.embedding
        ]
        if not embedded_chunks:
            return []

        question_embedding = create_embedding(question)

        scored = []
        for chunk in embedded_chunks:
            score = cosine_similarity(question_embedding, chunk.embedding)
            scored.append((score, chunk))

        scored.sort(key=lambda item: (-item[0], item[1].uploaded_file_id, item[1].chunk_index))

        # Balance multi-document results so no single document crowds out others.
        selected = []
        per_file_counts = {}
        overflow = []

        for score, chunk in scored:
            file_id = chunk.uploaded_file_id
            count = per_file_counts.get(file_id, 0)
            if len(attachment_ids) > 1 and count >= max_chunks_per_file:
                overflow.append((score, chunk))
                continue
            selected.append({"chunk": chunk, "relevance": round(score, 4)})
            per_file_counts[file_id] = count + 1
            if len(selected) >= top_k:
                break

        if len(selected) < top_k and overflow:
            for score, chunk in overflow:
                selected.append({"chunk": chunk, "relevance": round(score, 4)})
                if len(selected) >= top_k:
                    break

        return selected
