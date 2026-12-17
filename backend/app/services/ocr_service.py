import logging

from flask import current_app
from PIL import Image
from pypdf import PdfReader

try:
    import pytesseract
except ImportError:  # pragma: no cover - optional system dependency
    pytesseract = None

try:
    from pdf2image import convert_from_path
except ImportError:  # pragma: no cover - optional system dependency
    convert_from_path = None

logger = logging.getLogger(__name__)


class OCRService:
    """Extract text from images and scanned PDFs using Tesseract OCR."""

    @staticmethod
    def is_available():
        return (
            current_app.config.get("OCR_ENABLED", True)
            and pytesseract is not None
        )

    @staticmethod
    def configure():
        if pytesseract is None:
            raise RuntimeError(
                "pytesseract is not installed. Run: pip install pytesseract"
            )
        command = current_app.config.get("TESSERACT_CMD")
        if command:
            pytesseract.pytesseract.tesseract_cmd = command

    @classmethod
    def extract_image_text(cls, image_path):
        """Run OCR on a single image file and return extracted text."""
        cls.configure()
        with Image.open(image_path) as image:
            return (pytesseract.image_to_string(image) or "").strip()

    @classmethod
    def extract_pdf_text(cls, pdf_path, batch_size=5, page_numbers=None):
        """Run OCR on a PDF in page batches to limit memory usage.

        Args:
            pdf_path: Path to the PDF file.
            batch_size: Number of pages to rasterize per batch.
            page_numbers: Optional list/set of 1-based page numbers to OCR.
        """
        cls.configure()
        if convert_from_path is None:
            raise RuntimeError(
                "pdf2image is not installed. Run: pip install pdf2image"
            )

        poppler_path = current_app.config.get("POPPLER_PATH") or None
        reader = PdfReader(pdf_path)
        total_pages = len(reader.pages)
        target_pages = (
            sorted(set(page_numbers))
            if page_numbers is not None
            else list(range(1, total_pages + 1))
        )

        pages = []
        for idx in range(0, len(target_pages), batch_size):
            batch = target_pages[idx:idx + batch_size]
            first_page = batch[0]
            last_page = batch[-1]

            kwargs = {
                "first_page": first_page,
                "last_page": last_page,
            }
            if poppler_path:
                kwargs["poppler_path"] = poppler_path

            images = convert_from_path(pdf_path, **kwargs)
            batch_set = set(batch)
            for offset, image in enumerate(images):
                page_num = first_page + offset
                if page_num not in batch_set:
                    continue
                try:
                    text = (pytesseract.image_to_string(image) or "").strip()
                finally:
                    image.close()
                if text:
                    pages.append({
                        "page_number": page_num,
                        "text": text,
                    })

        return pages
