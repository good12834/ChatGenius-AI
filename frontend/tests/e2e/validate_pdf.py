"""Validate a downloaded PDF's text content.

Usage:
    python validate_pdf.py <path> "Section A" "Section B" ...
"""

import sys

from pypdf import PdfReader


def main() -> int:
    if len(sys.argv) < 2:
        print("A PDF path is required.")
        return 2

    path = sys.argv[1]
    required = sys.argv[2:]

    reader = PdfReader(path)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    missing = [item for item in required if item not in text]
    if missing:
        print(f"Missing PDF sections: {missing}")
        return 1

    print(
        f"PDF verified: {len(reader.pages)} page(s), "
        f"{len(text)} chars, sections present: {required}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
