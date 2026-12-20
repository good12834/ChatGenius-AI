import os

from flask import current_app

from app.extensions import db
from app.models.document_chunk import DocumentChunk
from app.services.chunking_service import ChunkingService
from app.services.document_service import extract_document_text
from app.services.embedding_service import create_embeddings

# Embedding calls are batched to keep synchronous processing reasonably fast.
EMBEDDING_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "16"))


def _mark_failed(uploaded_file):
    try:
        uploaded_file.status = "failed"
        db.session.commit()
    except Exception:
        db.session.rollback()


def process_uploaded_document(uploaded_file):
    """Extract, chunk, embed and persist a document for semantic search."""
    uploaded_file.status = "processing"
    db.session.commit()

    try:
        pages = extract_document_text(
            uploaded_file.storage_path,
            uploaded_file.file_extension
        )

        max_chunks = int(current_app.config.get("DOCUMENT_MAX_CHUNKS", 500))
        pending_chunks = []
        for page in pages:
            for item in ChunkingService.split_text(
                page["text"], page_number=page.get("page_number")
            ):
                pending_chunks.append(item)
                if len(pending_chunks) >= max_chunks:
                    break
            if len(pending_chunks) >= max_chunks:
                break

        if not pending_chunks:
            raise ValueError(
                "No extractable text was found in this document."
            )

        # Remove old chunks only after new text has been extracted. A failed
        # embedding call rolls the deletion back.
        DocumentChunk.query.filter_by(
            uploaded_file_id=uploaded_file.id
        ).delete(synchronize_session=False)

        for start in range(0, len(pending_chunks), EMBEDDING_BATCH_SIZE):
            batch = pending_chunks[start:start + EMBEDDING_BATCH_SIZE]
            embeddings = create_embeddings(
                [item["content"] for item in batch]
            )

            if len(embeddings) != len(batch):
                raise RuntimeError(
                    "Ollama returned an unexpected number of embeddings."
                )

            for offset, (item, embedding) in enumerate(zip(batch, embeddings)):
                db.session.add(
                    DocumentChunk(
                        uploaded_file_id=uploaded_file.id,
                        user_id=uploaded_file.user_id,
                        chunk_index=start + offset,
                        content=item["content"],
                        embedding=embedding,
                        page_number=item["page_number"],
                        token_estimate=max(1, len(item["content"]) // 4),
                    )
                )

        uploaded_file.status = "ready"
        db.session.commit()
        return len(pending_chunks)

    except Exception:
        db.session.rollback()
        _mark_failed(uploaded_file)
        raise
