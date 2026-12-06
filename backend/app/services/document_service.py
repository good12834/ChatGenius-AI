import csv
import io
import os
import uuid
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image
from pypdf import PdfReader
from werkzeug.utils import secure_filename

from extensions import db
from app.models import DocumentChunk, UploadedFile

ALLOWED_EXTENSIONS = {
    "pdf",
    "txt",
    "md",
    "csv",
    "docx",
    "png",
    "jpg",
    "jpeg",
    "webp",
}

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB

UPLOAD_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "uploads")
)


def get_extension(filename):
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].lower()


def is_allowed_file(filename):
    return get_extension(filename) in ALLOWED_EXTENSIONS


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


def _extract_docx_text(file_path):
    """Extract paragraph text from a .docx archive without external dependencies."""
    paragraphs = []
    with zipfile.ZipFile(file_path) as archive:
        if "word/document.xml" not in archive.namelist():
            return ""
        xml_bytes = archive.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    for para in root.findall(".//w:p", ns):
        texts = [node.text for node in para.findall(".//w:t", ns) if node.text]
        if texts:
            paragraphs.append("".join(texts))
    return "\n".join(paragraphs)


def extract_text_from_file(file_path, ext):
    """Extract searchable text from supported document and image files."""
    if ext in {"txt", "md"}:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    if ext == "csv":
        rows = []
        with open(file_path, "r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            for row in reader:
                if any(cell.strip() for cell in row):
                    rows.append(" | ".join(cell.strip() for cell in row))
        return "\n".join(rows)

    if ext == "pdf":
        reader = PdfReader(file_path)
        pages = []
        for idx, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(f"[Page {idx}] {page_text}")
        return "\n\n".join(pages)

    if ext == "docx":
        return _extract_docx_text(file_path)

    if ext in IMAGE_EXTENSIONS:
        with Image.open(file_path) as img:
            width, height = img.size
            fmt = img.format or ext.upper()
        return f"Image attachment ({fmt}, {width}x{height} pixels)."

    return ""


def save_uploaded_file(file_storage, user_id, conversation_id=None):
    """Validate, store, extract, and chunk an uploaded file."""
    original_name = secure_filename(file_storage.filename or "")
    if not original_name or not is_allowed_file(original_name):
        raise ValueError(
            "Unsupported file type. Allowed: PDF, TXT, MD, CSV, DOCX, PNG, JPG, JPEG, WEBP."
        )

    raw_bytes = file_storage.read()
    size_bytes = len(raw_bytes)

    if size_bytes == 0:
        raise ValueError("Uploaded file is empty.")

    if size_bytes > MAX_FILE_SIZE_BYTES:
        raise ValueError("File exceeds the 10 MB size limit.")

    ext = get_extension(original_name)
    if ext in IMAGE_EXTENSIONS:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.verify()
        except Exception as exc:
            raise ValueError("Uploaded image file is invalid or corrupted.") from exc

    user_dir = os.path.join(UPLOAD_ROOT, f"user_{user_id}")
    os.makedirs(user_dir, exist_ok=True)

    stored_filename = f"{uuid.uuid4().hex}_{original_name}"
    storage_path = os.path.join(user_dir, stored_filename)

    with open(storage_path, "wb") as out_file:
        out_file.write(raw_bytes)

    uploaded = UploadedFile(
        user_id=user_id,
        conversation_id=conversation_id,
        original_filename=original_name,
        stored_filename=stored_filename,
        mime_type=file_storage.mimetype or "application/octet-stream",
        size_bytes=size_bytes,
        storage_path=storage_path,
        status="processing",
    )
    db.session.add(uploaded)
    db.session.flush()

    try:
        extracted = extract_text_from_file(storage_path, ext)
        pieces = chunk_text(extracted)
        for index, piece in enumerate(pieces):
            db.session.add(
                DocumentChunk(
                    uploaded_file_id=uploaded.id,
                    chunk_index=index,
                    content=piece,
                    token_estimate=max(1, len(piece) // 4),
                )
            )
        uploaded.status = "image" if ext in IMAGE_EXTENSIONS else "processed"
    except Exception:
        uploaded.status = "failed"

    db.session.commit()
    return uploaded


def remove_stored_file(storage_path):
    """Delete an uploaded file from disk if it exists."""
    if storage_path and os.path.isfile(storage_path):
        try:
            os.remove(storage_path)
        except OSError:
            pass
