from app.models.uploaded_file import UploadedFile

# Alias for Phase 7.10.7 compatibility with existing UploadedFile model.
Attachment = UploadedFile

__all__ = ["Attachment", "UploadedFile"]
