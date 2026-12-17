import logging

from app.services.document_processing_service import process_uploaded_document

logger = logging.getLogger(__name__)


class DocumentIndexService:
    """Orchestrate document text extraction, chunking, and vector indexing."""

    @staticmethod
    def index_file(uploaded_file):
        """Index an UploadedFile into DocumentChunk rows with embeddings."""
        return process_uploaded_document(uploaded_file)
