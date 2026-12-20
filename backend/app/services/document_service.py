import csv
import logging
import os
import uuid

from docx import Document
from PIL import Image
from pypdf import PdfReader
from flask import current_app

from app.extensions import db
from app.models import UploadedFile
from app.services.file_service import (
    is_path_inside_upload_root,
    validate_uploaded_file,
)

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

logger = logging.getLogger(__name__)


def chunk_text(text, chunk_size=800, overlap=150):
    """Split extracted document text into overlapping chunks."""
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return []

    chunks = []
    start = 0
    length = len(cleaned)

    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            last_space = cleaned.rfind(" ", start + chunk_size // 2, end)
            if last_space > start:
                end = last_space

        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= length:
            break
        start = max(end - overlap, start + 1)

    return chunks


# The Phase 7.5 service name.
split_text = chunk_text


def _extract_docx_text(file_path):
    """Extract paragraphs and table rows from a DOCX document."""
    document = Document(file_path)
    parts = [
        paragraph.text.strip()
        for paragraph in document.paragraphs
        if paragraph.text.strip()
    ]

    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    return "\n".join(parts)


def extract_document_text(file_path, extension):
    """Extract text from a document, preserving page numbers when available.

    Returns a list of ``{"page_number": int | None, "text": str}`` entries.
    """
    extension = (extension or "").lower()
    if extension and not extension.startswith("."):
        extension = f".{extension}"

    pages = []

    if extension == ".pdf":
        reader = PdfReader(file_path)
        if reader.is_encrypted:
            raise ValueError("Encrypted PDFs are not supported.")

        empty_pages = []
        page_map = {}
        for page_number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                page_map[page_number] = text
            else:
                empty_pages.append(page_number)

        if empty_pages:
            try:
                from app.services.ocr_service import OCRService

                if OCRService.is_available():
                    ocr_pages = OCRService.extract_pdf_text(
                        file_path, page_numbers=empty_pages
                    )
                    for item in ocr_pages:
                        if item.get("text"):
                            page_map[item["page_number"]] = item["text"]
            except Exception as exc:
                logger.warning("PDF OCR fallback skipped: %s", exc)

        for page_number in sorted(page_map):
            pages.append({
                "page_number": page_number,
                "text": page_map[page_number],
            })

    elif extension == ".docx":
        text = _extract_docx_text(file_path).strip()
        if text:
            pages.append({"page_number": None, "text": text})

    elif extension in {".txt", ".md"}:
        with open(file_path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read().strip()
        if text:
            pages.append({"page_number": None, "text": text})

    elif extension == ".csv":
        rows = []
        with open(
            file_path, "r", encoding="utf-8", errors="replace", newline=""
        ) as handle:
            reader = csv.reader(handle)
            for row in reader:
                cells = [cell.strip() for cell in row if cell.strip()]
                if cells:
                    rows.append(" | ".join(cells))
        if rows:
            pages.append({"page_number": None, "text": "\n".join(rows)})

    elif extension.lstrip(".") in IMAGE_EXTENSIONS:
        with Image.open(file_path) as image:
            width, height = image.size
            image_format = image.format or extension.lstrip(".").upper()

        ocr_text = ""
        try:
            from app.services.ocr_service import OCRService

            if OCRService.is_available():
                ocr_text = OCRService.extract_image_text(file_path)
        except Exception as exc:
            logger.warning("Image OCR skipped: %s", exc)

        summary = (
            f"Image attachment ({image_format}, {width}x{height} pixels)."
        )
        if ocr_text:
            summary = f"{summary}\n\nExtracted text (OCR):\n{ocr_text}"

        pages.append({
            "page_number": None,
            "text": summary,
        })

    return pages


class DocumentService:
    """Class-based facade for document page extraction."""

    @staticmethod
    def extract_pages(file_path, extension):
        return extract_document_text(file_path, extension)


def extract_text_from_file(file_path, ext):
    """Backward-compatible helper returning all extracted text as one string."""
    pages = extract_document_text(file_path, ext)
    return "\n\n".join(page["text"] for page in pages)


def save_uploaded_file(file_storage, user_id, conversation_id=None):
    """Validate and store an uploaded file.

    Text extraction, chunking and embedding happen in the processing step so
    that an upload stays fast and can be retried safely.
    """
    validated = validate_uploaded_file(file_storage)

    extension = validated["extension"]
    upload_root = current_app.config["UPLOAD_FOLDER"]

    # Store files under a per-user private directory outside the web root.
    user_dir = os.path.join(upload_root, str(user_id))
    os.makedirs(user_dir, exist_ok=True)

    stored_filename = f"{uuid.uuid4().hex}{extension}"
    storage_path = os.path.join(user_dir, stored_filename)

    if not is_path_inside_upload_root(storage_path):
        raise ValueError("Invalid upload destination")

    try:
        with open(storage_path, "xb") as out_file:
            out_file.write(validated["content"])
    except OSError as exc:
        raise ValueError("The uploaded file could not be saved") from exc

    uploaded = UploadedFile(
        user_id=user_id,
        conversation_id=conversation_id,
        original_filename=validated["safe_name"],
        stored_filename=stored_filename,
        mime_type=validated["mime_type"],
        file_extension=extension,
        size_bytes=validated["size"],
        storage_path=storage_path,
        status="uploaded",
    )

    try:
        db.session.add(uploaded)
        db.session.commit()
    except Exception:
        db.session.rollback()
        remove_stored_file(storage_path)
        raise

    return uploaded


def remove_stored_file(storage_path):
    """Delete an uploaded file from disk if it exists."""
    if storage_path and os.path.isfile(storage_path):
        try:
            os.remove(storage_path)
        except OSError:
            pass
