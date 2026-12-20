import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.ai_router import UnifiedAIRouter  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.specialized.data_agent import (  # noqa: E402
    DataAgent,
)
from app.models import Conversation, UploadedFile, User  # noqa: E402
from app.services.data_analysis_service import (  # noqa: E402
    DataAnalysisError,
    DataAnalysisService,
)
from app.services.file_service import (  # noqa: E402
    _looks_like_json,
    _looks_like_xlsx,
)
from app.services.tool_execution_service import ToolExecutionService  # noqa: E402
from extensions import db  # noqa: E402

CSV_DATA = (
    b"name, score, city\n"
    b" Alice , 10, Tel Aviv\n"
    b"Bob,20,Haifa\n"
    b",, \n"
    b"Bob,20,Haifa\n"
    b"Carol,30,Jerusalem\n"
)


def make_xlsx(rows):
    sheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row):
            reference = f"{chr(65 + column_index)}{row_index}"
            if isinstance(value, (int, float)):
                cells.append(f'<c r="{reference}"><v>{value}</v></c>')
            else:
                cells.append(
                    f'<c r="{reference}" t="inlineStr"><is><t>{value}</t></is></c>'
                )
        sheet_rows.append(
            f'<row r="{row_index}">{"".join(cells)}</row>'
        )

    worksheet = (
        '<?xml version="1.0"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    workbook = (
        '<?xml version="1.0"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main">'
        '<sheets><sheet name="Sheet1" sheetId="1"/></sheets></workbook>'
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/worksheets/sheet1.xml", worksheet)
    return buffer.getvalue()


class DataAnalysisServiceTests(unittest.TestCase):
    def test_csv_parse_clean_profile(self):
        table, file_format = DataAnalysisService.parse(
            CSV_DATA, "people.csv"
        )
        self.assertEqual(file_format, "csv")
        self.assertEqual(table.headers, ["name", "score", "city"])
        # Fully empty rows are already dropped while parsing.
        self.assertEqual(table.row_count, 4)

        cleaned, cleaning = DataAnalysisService.clean(table)
        self.assertEqual(cleaned.row_count, 3)
        self.assertEqual(cleaning["dropped_empty_rows"], 0)
        self.assertEqual(cleaning["dropped_duplicate_rows"], 1)
        self.assertIn("score", cleaning["numeric_columns"])

        columns = DataAnalysisService.profile(cleaned)
        score = next(column for column in columns if column["name"] == "score")
        self.assertEqual(score["type"], "numeric")
        self.assertEqual(score["stats"]["count"], 3)
        self.assertEqual(score["stats"]["mean"], 20.0)
        self.assertEqual(score["stats"]["median"], 20.0)
        self.assertEqual(score["stats"]["min"], 10)
        self.assertEqual(score["stats"]["max"], 30)

    def test_clean_trims_and_renames(self):
        from app.services.data_analysis_service import DataTable

        table = DataTable(
            headers=["name", "name ", ""],
            rows=[
                ["  Alice  ", "1", "x"],
                ["Bob", "2", "y"],
                ["Bob", "2", "y"],
                ["", "", ""],
            ],
        )
        cleaned, cleaning = DataAnalysisService.clean(table)

        self.assertEqual(cleaned.headers, ["name", "name_2", "column_3"])
        self.assertEqual(cleaning["renamed_headers"], 1)
        self.assertEqual(cleaning["trimmed_cells"], 1)
        self.assertEqual(cleaning["dropped_empty_rows"], 1)
        self.assertEqual(cleaning["dropped_duplicate_rows"], 1)
        self.assertEqual(cleaned.row_count, 2)
        self.assertEqual(cleaned.rows[0][0], "Alice")

    def test_json_parse(self):
        table, file_format = DataAnalysisService.parse(
            b'[{"a": 1, "b": "x"}, {"a": 2, "c": "y"}]', "data.json"
        )
        self.assertEqual(file_format, "json")
        self.assertEqual(table.headers, ["a", "b", "c"])
        self.assertEqual(table.rows, [[1, "x", ""], [2, "", "y"]])

    def test_json_object_with_list(self):
        table, _ = DataAnalysisService.parse(
            b'{"items": [{"n": 1}, {"n": 2}]}', "data.json"
        )
        self.assertEqual(table.headers, ["n"])
        self.assertEqual(table.rows, [[1], [2]])

    def test_xlsx_parse(self):
        content = make_xlsx([
            ["name", "age"],
            ["Alice", 30],
            ["Bob", 25],
        ])
        table, file_format = DataAnalysisService.parse(
            content, "people.xlsx"
        )
        self.assertEqual(file_format, "xlsx")
        self.assertEqual(table.headers, ["name", "age"])
        self.assertEqual(table.rows, [["Alice", 30], ["Bob", 25]])

    def test_unsupported_and_legacy_formats(self):
        with self.assertRaises(DataAnalysisError):
            DataAnalysisService.parse(CSV_DATA, "people.xls")
        with self.assertRaises(DataAnalysisError):
            DataAnalysisService.parse(CSV_DATA, "people.txt")
        with self.assertRaises(DataAnalysisError):
            DataAnalysisService.parse(b"", "people.csv")

    def test_charts_and_markdown_report(self):
        analysis = DataAnalysisService.analyze(CSV_DATA, "people.csv")

        self.assertTrue(analysis["charts"])
        for chart in analysis["charts"]:
            self.assertTrue(chart["svg"].startswith("<svg"))
            self.assertIn("█", chart["text"])

        markdown = analysis["markdown"]
        self.assertIn("# Data report: people.csv", markdown)
        self.assertIn("## Columns", markdown)
        self.assertIn("## Cleaning", markdown)
        self.assertIn("## Charts", markdown)

    def test_row_cap(self):
        rows = b"value\n" + b"\n".join(
            str(index).encode() for index in range(6000)
        )
        table, _ = DataAnalysisService.parse(rows, "big.csv")
        self.assertEqual(table.row_count, 5000)

    def test_upload_signature_helpers(self):
        self.assertTrue(_looks_like_xlsx(make_xlsx([["a"], [1]])))
        self.assertFalse(_looks_like_xlsx(b"not a zip"))
        self.assertTrue(_looks_like_json(b'{"a": 1}'))
        self.assertFalse(_looks_like_json(b'{"a": '))


class DataAgentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            UPLOAD_FOLDER=self.temp_dir.name,
            GEMINI_ENABLED=False,
            OLLAMA_ENABLED=True,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add(self.user)
        db.session.commit()

        self.conversation = Conversation(
            user_id=self.user.id, title="Data"
        )
        db.session.add(self.conversation)
        db.session.commit()

        self.csv_path = os.path.join(self.temp_dir.name, "people.csv")
        with open(self.csv_path, "wb") as handle:
            handle.write(CSV_DATA)

        self.uploaded = UploadedFile(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            original_filename="people.csv",
            stored_filename="stored_people.csv",
            mime_type="text/csv",
            file_extension=".csv",
            size_bytes=len(CSV_DATA),
            storage_path=self.csv_path,
            status="uploaded",
        )
        db.session.add(self.uploaded)
        db.session.commit()

        self.agent = DataAgent()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def context(self, message, **metadata):
        return AgentContext(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message=message,
            metadata=metadata,
        )

    def test_registration(self):
        self.assertEqual(self.agent.name, "data")
        self.assertEqual(
            self.agent.config.display_name, "Data Analysis Agent"
        )
        for capability in (
            "csv_analysis",
            "excel_analysis",
            "json_analysis",
            "statistical_analysis",
            "data_cleaning",
            "chart_generation",
            "report_generation",
        ):
            self.assertIn(capability, self.agent.capabilities)

    def test_analyzes_attached_file(self):
        result = self.agent.run(
            self.context(
                "analyze this dataset", file_id=self.uploaded.id
            )
        )

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["data_analysis"])
        self.assertEqual(result.data["file_name"], "people.csv")
        self.assertEqual(result.data["row_count"], 3)
        self.assertIn("# Data report: people.csv", result.answer)
        self.assertTrue(result.data["charts"])

    def test_resolves_latest_tabular_file_in_conversation(self):
        result = self.agent.run(self.context("analyze the data"))
        self.assertTrue(result.success)
        self.assertEqual(result.data["file_name"], "people.csv")

    def test_calculator_path_without_file(self):
        with patch.object(
            ToolExecutionService,
            "execute",
            return_value={
                "success": True,
                "execution_id": 1,
                "result": {"result": 4},
            },
        ):
            result = self.agent.run(
                AgentContext(
                    user_id=self.user.id, message="calculate 2 + 2"
                )
            )

        self.assertEqual(result.answer, "2 + 2 = 4")
        self.assertEqual(result.tools_used, ["calculator"])

    def test_router_fallback_without_file(self):
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "A dataset is a collection of data.",
                "provider": "gemini",
            },
        ):
            result = self.agent.run(
                AgentContext(
                    user_id=self.user.id,
                    message="explain what a dataset is",
                )
            )

        self.assertEqual(result.tools_used, ["model_router"])
        self.assertIn("dataset", result.answer)


if __name__ == "__main__":
    unittest.main()
