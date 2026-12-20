"""Validation helpers for secure user file uploads.

The checks here are a first line of defence: extension allow-listing,
size limits, and file-signature inspection. They do not replace malware
scanning (for example ClamAV) in a production deployment.
"""

import csv
import io
import os
import zipfile

from flask import current_app
from PIL import Image, UnidentifiedImageError
from werkzeug.utils import secure_filename

MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": (
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document"
    ),
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".json": "application/json",
    ".xlsx": (
        "application/vnd.openxmlformats-officedocument."
        "spreadsheetml.sheet"
    ),
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

_DOCX_REQUIRED_ENTRIES = {"[Content_Types].xml", "word/document.xml"}

_UTF8_BOMS = (
    b"\xef\xbb\xbf",
)


def get_extension(filename):
    """Return a lower-case extension including the leading dot."""
    if not filename or "." not in filename:
        return ""
    return os.path.splitext(filename)[1].lower()


def _looks_like_pdf(content):
    return content.startswith(b"%PDF-") and b"%%EOF" in content


def _looks_like_docx(content):
    if not zipfile.is_zipfile(io.BytesIO(content)):
        return False

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
            if not _DOCX_REQUIRED_ENTRIES.issubset(names):
                return False
            # Guard against zip bombs before extraction happens downstream.
            total_size = sum(info.file_size for info in archive.infolist())
            if total_size > 80 * 1024 * 1024:
                return False
    except (zipfile.BadZipFile, OSError):
        return False

    return True


def _decode_text(content):
    """Decode UTF-8 (with or without BOM), falling back to Windows-1252."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _looks_like_text(content):
    if not content or b"\x00" in content:
        return False

    decoded = _decode_text(content)
    if decoded is None:
        return False

    sample = decoded[:8192]
    if not sample.strip():
        return False

    control_chars = sum(
        1
        for character in sample
        if ord(character) < 32 and character not in "\r\n\t"
    )
    return control_chars <= max(1, len(sample) // 100)


def _looks_like_csv(content):
    if not _looks_like_text(content):
        return False

    decoded = _decode_text(content)
    try:
        rows = list(csv.reader(io.StringIO(decoded)))
    except csv.Error:
        return False

    return any(any(cell.strip() for cell in row) for row in rows)


def _looks_like_xlsx(content):
    """An XLSX file is a zip archive containing the workbook part."""
    if not content.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
            if "xl/workbook.xml" not in names:
                return False
            total_size = sum(info.file_size for info in archive.infolist())
            if total_size > 80 * 1024 * 1024:
                return False
    except (zipfile.BadZipFile, OSError):
        return False
    return True


def _looks_like_json(content):
    if not _looks_like_text(content):
        return False
    import json

    try:
        json.loads(_decode_text(content))
    except (TypeError, ValueError):
        return False
    return True


def _looks_like_image(content, extension):
    """Verify image magic bytes and structure with Pillow."""
    expected_formats = {
        ".png": {"PNG"},
        ".jpg": {"JPEG"},
        ".jpeg": {"JPEG"},
        ".webp": {"WEBP"},
    }
    allowed_formats = expected_formats.get(extension)
    if not allowed_formats:
        return False

    try:
        with Image.open(io.BytesIO(content)) as img:
            img_format = (img.format or "").upper()
            img.verify()
        return img_format in allowed_formats
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        return False


def validate_uploaded_file(file_storage):
    """Validate an uploaded ``FileStorage`` and return its safe metadata.

    Raises:
        ValueError: when the filename, extension, size or signature is invalid.
    """
    if not file_storage or not file_storage.filename:
        raise ValueError("No file was selected")

    safe_name = secure_filename(file_storage.filename.strip())
    if not safe_name:
        raise ValueError("Invalid filename")

    extension = get_extension(safe_name)
    allowed = current_app.config["ALLOWED_UPLOAD_EXTENSIONS"]
    if extension not in allowed:
        raise ValueError(
            "Only PDF, DOCX, TXT, CSV, JSON, XLSX, PNG, JPG, JPEG and WEBP "
            "files are allowed"
        )

    max_size = current_app.config["MAX_CONTENT_LENGTH"]

    # Read at most one byte beyond the limit so oversized uploads cannot
    # exhaust memory.
    stream = file_storage.stream
    try:
        stream.seek(0)
        content = stream.read(max_size + 1)
        stream.seek(0)
    except (OSError, AttributeError) as exc:
        raise ValueError("The uploaded file could not be read") from exc

    if not content:
        raise ValueError("The uploaded file is empty")

    if len(content) > max_size:
        raise ValueError("File is too large. Maximum upload size is 10 MB.")

    if content.startswith(_UTF8_BOMS) and extension not in {
        ".txt",
        ".csv",
        ".json",
    }:
        raise ValueError("The uploaded file does not match its extension")

    if extension == ".pdf" and not _looks_like_pdf(content):
        raise ValueError("The uploaded file is not a valid PDF")

    if extension == ".docx" and not _looks_like_docx(content):
        raise ValueError("The uploaded file is not a valid DOCX document")

    if extension == ".txt" and not _looks_like_text(content):
        raise ValueError("The uploaded file is not valid UTF-8 or plain text")

    if extension == ".csv" and not _looks_like_csv(content):
        raise ValueError("The uploaded file is not a valid CSV file")

    if extension == ".json" and not _looks_like_json(content):
        raise ValueError("The uploaded file is not a valid JSON file")

    if extension == ".xlsx" and not _looks_like_xlsx(content):
        raise ValueError("The uploaded file is not a valid XLSX spreadsheet")

    if extension in IMAGE_EXTENSIONS and not _looks_like_image(content, extension):
        raise ValueError("The uploaded file is not a valid image")

    return {
        "original_name": file_storage.filename.strip(),
        "safe_name": safe_name,
        "extension": extension,
        "size": len(content),
        "content": content,
        "mime_type": MIME_TYPES[extension],
    }


def is_path_inside_upload_root(path):
    """Return True when ``path`` resolves inside the configured upload root."""
    if not path:
        return False

    upload_root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
    resolved = os.path.realpath(os.path.abspath(path))
    try:
        return os.path.commonpath([upload_root, resolved]) == upload_root
    except ValueError:
        return False
