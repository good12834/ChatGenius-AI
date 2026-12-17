from flask import current_app


class ChunkingService:
    """Split extracted document text into overlapping chunks."""

    @staticmethod
    def split_text(text, page_number=None):
        chunk_size = int(current_app.config.get("DOCUMENT_CHUNK_SIZE", 1000))
        overlap = int(current_app.config.get("DOCUMENT_CHUNK_OVERLAP", 150))
        max_chunks = int(current_app.config.get("DOCUMENT_MAX_CHUNKS", 500))

        if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
            raise ValueError("Invalid chunking configuration")

        cleaned = (text or "").strip()
        if not cleaned:
            return []

        chunks = []
        start = 0
        length = len(cleaned)

        while start < length and len(chunks) < max_chunks:
            end = min(start + chunk_size, length)
            if end < length:
                last_space = cleaned.rfind(" ", start + chunk_size // 2, end)
                if last_space > start:
                    end = last_space

            content = cleaned[start:end].strip()
            if content:
                chunks.append({
                    "content": content,
                    "page_number": page_number,
                })

            if end >= length:
                break
            start = max(end - overlap, start + 1)

        return chunks
