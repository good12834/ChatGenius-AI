import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from flask_jwt_extended import create_access_token
from werkzeug.datastructures import FileStorage

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from extensions import db  # noqa: E402
from app.models import Conversation, DocumentChunk, UploadedFile, User  # noqa: E402
from app.services.chunking_service import ChunkingService  # noqa: E402
from app.services.document_service import DocumentService  # noqa: E402
from app.services.file_service import validate_uploaded_file  # noqa: E402


class FileIntelligenceTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            UPLOAD_FOLDER=self.temp_dir.name,
            FILE_INTELLIGENCE_ENABLED=True,
            OCR_ENABLED=True,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.user1 = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        self.user2 = User(
            name="bob",
            email="bob@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add_all([self.user1, self.user2])
        db.session.commit()

        self.token1 = create_access_token(identity=str(self.user1.id))
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def _auth_headers(self, token=None):
        return {"Authorization": f"Bearer {token or self.token1}"}

    def _create_image_bytes(self, fmt="PNG"):
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), color=(10, 120, 200)).save(buf, format=fmt)
        return buf.getvalue()

    def test_validate_uploaded_file_accepts_image_and_rejects_bad_types(self):
        png_bytes = self._create_image_bytes("PNG")
        storage = FileStorage(
            stream=io.BytesIO(png_bytes),
            filename="photo.png",
        )
        meta = validate_uploaded_file(storage)
        self.assertEqual(meta["extension"], ".png")
        self.assertEqual(meta["mime_type"], "image/png")

        bad_ext = FileStorage(
            stream=io.BytesIO(b"echo hello"),
            filename="script.exe",
        )
        with self.assertRaises(ValueError):
            validate_uploaded_file(bad_ext)

        fake_png = FileStorage(
            stream=io.BytesIO(b"not-a-real-png"),
            filename="fake.png",
        )
        with self.assertRaises(ValueError):
            validate_uploaded_file(fake_png)

    def test_chunking_service_respects_size_and_overlap(self):
        self.app.config["DOCUMENT_CHUNK_SIZE"] = 50
        self.app.config["DOCUMENT_CHUNK_OVERLAP"] = 10
        self.app.config["DOCUMENT_MAX_CHUNKS"] = 20

        text = "word " * 40
        chunks = ChunkingService.split_text(text, page_number=3)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(c["page_number"] == 3 for c in chunks))
        self.assertTrue(all(len(c["content"]) <= 50 for c in chunks))

    def test_document_service_extracts_txt_and_ocr_fallback_for_image(self):
        txt_path = os.path.join(self.temp_dir.name, "notes.txt")
        with open(txt_path, "w", encoding="utf-8") as handle:
            handle.write("Hello ChatGenius AI")

        pages = DocumentService.extract_pages(txt_path, "txt")
        self.assertEqual(len(pages), 1)
        self.assertIsNone(pages[0]["page_number"])
        self.assertIn("Hello ChatGenius AI", pages[0]["text"])

        img_path = os.path.join(self.temp_dir.name, "scan.png")
        with open(img_path, "wb") as handle:
            handle.write(self._create_image_bytes("PNG"))

        with patch(
            "app.services.ocr_service.OCRService.is_available",
            return_value=True,
        ), patch(
            "app.services.ocr_service.OCRService.extract_image_text",
            return_value="Invoice #42",
        ):
            img_pages = DocumentService.extract_pages(img_path, "png")
            self.assertIn("Invoice #42", img_pages[0]["text"])

    def test_ask_files_requires_auth_and_valid_payload(self):
        resp = self.client.post("/api/files/ask", json={})
        self.assertEqual(resp.status_code, 401)

        resp = self.client.post(
            "/api/files/ask",
            headers=self._auth_headers(),
            json={"attachment_ids": [], "question": "Hi"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_ask_files_blocks_other_users_and_unprocessed_documents(self):
        other_file = UploadedFile(
            user_id=self.user2.id,
            original_filename="secret.pdf",
            stored_filename="secret.pdf",
            mime_type="application/pdf",
            file_extension=".pdf",
            size_bytes=123,
            storage_path=os.path.join(self.temp_dir.name, "secret.pdf"),
            status="ready",
        )
        pending_file = UploadedFile(
            user_id=self.user1.id,
            original_filename="pending.pdf",
            stored_filename="pending.pdf",
            mime_type="application/pdf",
            file_extension=".pdf",
            size_bytes=123,
            storage_path=os.path.join(self.temp_dir.name, "pending.pdf"),
            status="uploaded",
        )
        db.session.add_all([other_file, pending_file])
        db.session.commit()

        resp_other = self.client.post(
            "/api/files/ask",
            headers=self._auth_headers(),
            json={
                "attachment_ids": [other_file.id],
                "question": "What is in this file?",
            },
        )
        self.assertEqual(resp_other.status_code, 404)

        resp_pending = self.client.post(
            "/api/files/ask",
            headers=self._auth_headers(),
            json={
                "attachment_ids": [pending_file.id],
                "question": "What is in this file?",
            },
        )
        self.assertEqual(resp_pending.status_code, 409)

    def test_ask_files_multi_document_rag_with_page_sources(self):
        conv = Conversation(user_id=self.user1.id, title="Doc Compare")
        db.session.add(conv)
        db.session.commit()

        doc1 = UploadedFile(
            user_id=self.user1.id,
            conversation_id=conv.id,
            original_filename="plan_a.pdf",
            stored_filename="plan_a.pdf",
            mime_type="application/pdf",
            file_extension=".pdf",
            size_bytes=500,
            storage_path=os.path.join(self.temp_dir.name, "plan_a.pdf"),
            status="ready",
        )
        doc2 = UploadedFile(
            user_id=self.user1.id,
            conversation_id=conv.id,
            original_filename="plan_b.pdf",
            stored_filename="plan_b.pdf",
            mime_type="application/pdf",
            file_extension=".pdf",
            size_bytes=500,
            storage_path=os.path.join(self.temp_dir.name, "plan_b.pdf"),
            status="ready",
        )
        db.session.add_all([doc1, doc2])
        db.session.commit()

        chunk1 = DocumentChunk(
            uploaded_file_id=doc1.id,
            user_id=self.user1.id,
            chunk_index=0,
            content="Plan A costs $10 per month.",
            page_number=2,
            embedding=[1.0, 0.0, 0.0],
        )
        chunk2 = DocumentChunk(
            uploaded_file_id=doc2.id,
            user_id=self.user1.id,
            chunk_index=0,
            content="Plan B costs $20 per month.",
            page_number=4,
            embedding=[0.9, 0.1, 0.0],
        )
        db.session.add_all([chunk1, chunk2])
        db.session.commit()

        with patch(
            "app.services.document_search_service.create_embedding",
            return_value=[1.0, 0.0, 0.0],
        ), patch(
            "app.services.file_intelligence_service.ChatResponseService.generate",
            return_value=("Plan A is $10/mo and Plan B is $20/mo.", "ollama"),
        ):
            resp = self.client.post(
                "/api/files/ask",
                headers=self._auth_headers(),
                json={
                    "conversation_id": conv.id,
                    "attachment_ids": [doc1.id, doc2.id],
                    "question": "Compare the two plans.",
                    "provider": "local",
                },
            )

        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["provider"], "ollama")
        self.assertIn("Plan A", data["answer"])
        self.assertEqual(len(data["sources"]), 2)
        self.assertEqual(data["sources"][0]["filename"], "plan_a.pdf")
        self.assertEqual(data["sources"][0]["page_number"], 2)
        self.assertEqual(data["sources"][1]["filename"], "plan_b.pdf")
        self.assertEqual(data["sources"][1]["page_number"], 4)

    def test_ask_files_image_understanding(self):
        img_path = os.path.join(self.temp_dir.name, "chart.png")
        with open(img_path, "wb") as handle:
            handle.write(self._create_image_bytes("PNG"))

        img_file = UploadedFile(
            user_id=self.user1.id,
            original_filename="chart.png",
            stored_filename="chart.png",
            mime_type="image/png",
            file_extension=".png",
            size_bytes=os.path.getsize(img_path),
            storage_path=img_path,
            status="uploaded",
        )
        db.session.add(img_file)
        db.session.commit()

        with patch(
            "app.services.file_intelligence_service.VisionService.analyze_image",
            return_value={
                "answer": "The image shows a blue square.",
                "provider": "ollama",
            },
        ):
            resp = self.client.post(
                "/api/files/ask",
                headers=self._auth_headers(),
                json={
                    "attachment_ids": [img_file.id],
                    "question": "What does this image contain?",
                    "provider": "local",
                },
            )

        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["answer"], "The image shows a blue square.")
        self.assertEqual(data["sources"][0]["filename"], "chart.png")

    def test_attachment_alias_extensions_and_routes(self):
        from app.extensions import db as app_db
        from app.models.attachment import Attachment

        self.assertIs(app_db, db)
        self.assertIs(Attachment, UploadedFile)

        resp = self.client.get(
            "/api/attachments",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["attachments"], [])


if __name__ == "__main__":
    unittest.main()
