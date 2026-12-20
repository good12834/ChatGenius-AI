import os
import sys
import tempfile
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.services.document_generation_service import (  # noqa: E402
    DocumentGenerationService,
)
from app.services.pdf_generation_service import (  # noqa: E402
    PdfGenerationService,
)


def findings():
    return [
        AgentResult(
            agent="data",
            success=True,
            answer="Revenue averages 20 across 3 rows.",
            data={
                "columns": [
                    {
                        "name": "revenue",
                        "type": "numeric",
                        "non_empty": 3,
                        "missing": 0,
                        "unique": 3,
                        "stats": {
                            "mean": 20,
                            "median": 20,
                            "min": 10,
                            "max": 30,
                        },
                    }
                ],
                "charts": [
                    {
                        "title": "revenue",
                        "kind": "histogram",
                        "items": [["10-20", 2], ["20-30", 1]],
                        "text": "10-20 ██ 2",
                    }
                ],
            },
            tools_used=["data_analysis"],
        ),
        AgentResult(
            agent="research",
            success=True,
            answer="The market is growing.",
            data={
                "sources": [
                    {
                        "title": "Market report",
                        "url": "https://example.com/market",
                        "domain": "example.com",
                    }
                ]
            },
            tools_used=["research"],
        ),
    ]


class PdfGenerationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            REPORT_FOLDER=self.temp_dir.name,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()
        self.temp_dir.cleanup()

    def build_document(self, **overrides):
        values = dict(
            title="Sales analysis report",
            request_text="Analyze sales and market trends.",
            agent_results=findings(),
            verification={
                "completeness": "complete",
                "required_steps": 2,
                "completed_required": 2,
                "failed_required": [],
            },
            conflicts=[
                {
                    "agents": ["data", "research"],
                    "left": "Revenue is rising.",
                    "right": "Revenue is not rising.",
                }
            ],
            sources=[
                {"title": "Market report", "url": "https://example.com/market"}
            ],
            knowledge_status="skipped",
            summary="Revenue averages 20 and the market is growing.",
        )
        values.update(overrides)
        return DocumentGenerationService.build(**values)

    def test_document_model_and_markdown(self):
        document = self.build_document()
        payload = document.to_dict()

        headings = [
            section.get("heading") for section in payload["sections"]
        ]
        self.assertIn("Request", headings)
        self.assertIn("Executive Summary", headings)
        self.assertIn("Sales & Data Analysis", headings)
        self.assertIn("Research Findings", headings)
        self.assertIn("Data profile", headings)
        self.assertIn("Chart: revenue", headings)
        self.assertIn("Potential conflicts", headings)
        self.assertIn("Verification & Conflicts", headings)
        self.assertIn("Sources & Citations", headings)
        self.assertIn("Knowledge Base", headings)
        self.assertIn("Conclusion", headings)

        markdown = payload["markdown"]
        self.assertIn("# Sales analysis report", markdown)
        self.assertIn("| Column | Type |", markdown)
        self.assertIn("[1] Market report", markdown)
        self.assertEqual(payload["metadata"]["agent_count"], 2)

    def test_pdf_text_content(self):
        from pypdf import PdfReader

        document = self.build_document()
        pdf = PdfGenerationService.render(document, user_id=7)

        reader = PdfReader(pdf["file_path"])
        self.assertGreaterEqual(len(reader.pages), 1)
        text = "\n".join(
            page.extract_text() or "" for page in reader.pages
        )

        for expected in (
            "Sales analysis report",
            "Executive Summary",
            "Sales & Data Analysis",
            "Research Findings",
            "Knowledge Base",
            "Verification & Conflicts",
            "Sources & Citations",
            "Conclusion",
            "Revenue averages 20 and the market is growing.",
            "Market report",
        ):
            self.assertIn(expected, text)

    def test_render_pdf(self):
        document = self.build_document()
        pdf = PdfGenerationService.render(document, user_id=7)

        self.assertTrue(os.path.isfile(pdf["file_path"]))
        self.assertGreater(pdf["size_bytes"], 500)
        self.assertTrue(pdf["file_name"].endswith(".pdf"))
        self.assertTrue(
            pdf["file_path"].replace("\\", "/").endswith(
                f"/7/{pdf['file_name']}"
            )
        )
        with open(pdf["file_path"], "rb") as handle:
            self.assertEqual(handle.read(4), b"%PDF")

        self.assertTrue(
            PdfGenerationService.is_inside_reports_root(pdf["file_path"])
        )

    def test_reports_root_confinement(self):
        self.assertFalse(
            PdfGenerationService.is_inside_reports_root(
                os.path.join(self.temp_dir.name, "..", "escape.pdf")
            )
        )
        self.assertFalse(
            PdfGenerationService.is_inside_reports_root("")
        )


if __name__ == "__main__":
    unittest.main()
