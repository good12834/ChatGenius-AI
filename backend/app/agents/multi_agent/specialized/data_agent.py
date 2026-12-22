"""Data Analysis Agent.

Supported workflows: CSV, Excel (XLSX) and JSON analysis, statistical
calculations, data cleaning, chart generation and report creation. Analyzes
files attached to the conversation through :class:`DataAnalysisService`, and
keeps the calculator tool for plain arithmetic.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.base_agent import BaseAgent

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 10 * 1024 * 1024

_ARITHMETIC = re.compile(
    r"-?\d+(?:\.\d+)?(?:\s*[+\-*/%]\s*-?\d+(?:\.\d+)?)+"
)


def extract_expression(message: str) -> Optional[str]:
    match = _ARITHMETIC.search(message or "")
    return match.group(0).strip() if match else None


class DataAgent(BaseAgent):
    """Analyzes attached data files, then falls back to calculation/router."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="data",
            role="specialist",
            display_name="Data Analysis Agent",
            description=(
                "Analyzes CSV, Excel and JSON data: cleaning, statistics, "
                "charts and reports."
            ),
            capabilities=[
                "csv_analysis",
                "excel_analysis",
                "json_analysis",
                "statistical_analysis",
                "data_cleaning",
                "chart_generation",
                "report_generation",
                "arithmetic",
            ],
            match_keywords=[
                "calculate",
                "compute",
                "sum",
                "average",
                "statistics",
                "data",
                "number",
                "count",
                "math",
                "csv",
                "excel",
                "spreadsheet",
                "json",
                "dataset",
                "chart",
                "report",
            ],
            allowed_tools=["calculator", "data_analysis"],
            permissions=["tools", "model", "documents", "read"],
            priority=4,
        ))

    # ------------------------------------------------------------------
    # Attached data files
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_file(context: AgentContext):
        from app.models import UploadedFile
        from app.services.data_analysis_service import TABULAR_EXTENSIONS

        file_id = context.metadata.get("file_id")
        query = UploadedFile.query.filter(
            UploadedFile.user_id == context.user_id
        )

        if isinstance(file_id, int) and not isinstance(file_id, bool):
            return query.filter(UploadedFile.id == file_id).first()

        if context.conversation_id is None:
            return None

        files = (
            query
            .filter(UploadedFile.conversation_id == context.conversation_id)
            .order_by(UploadedFile.id.desc())
            .all()
        )
        tabular = [
            item
            for item in files
            if Path(item.original_filename or "").suffix.lower()
            in TABULAR_EXTENSIONS
        ]
        if not tabular:
            return None

        mentioned = [
            item
            for item in tabular
            if (item.original_filename or "").lower()
            in context.message.lower()
        ]
        return (mentioned or tabular)[0]

    @staticmethod
    def _read_file(uploaded) -> bytes:
        from app.services.file_service import is_path_inside_upload_root

        path = uploaded.storage_path
        if not path or not is_path_inside_upload_root(path):
            raise ValueError("The file is not in the upload directory.")
        if not os.path.isfile(path):
            raise ValueError("The file could not be found.")
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise ValueError("The file is too large to analyze.")

        with open(path, "rb") as handle:
            return handle.read()

    # ------------------------------------------------------------------
    def handle(self, context: AgentContext) -> AgentResult:
        uploaded = self._resolve_file(context)

        if uploaded is not None:
            from app.services.data_analysis_service import (
                DataAnalysisError,
                DataAnalysisService,
            )

            try:
                content = self._read_file(uploaded)
            except ValueError as error:
                return AgentResult.failure(self.name, str(error))

            try:
                analysis = DataAnalysisService.analyze(
                    content, uploaded.original_filename
                )
            except DataAnalysisError as error:
                return AgentResult.failure(self.name, str(error))

            return AgentResult(
                agent=self.name,
                success=True,
                answer=analysis["markdown"],
                data={
                    "file_name": analysis["file_name"],
                    "format": analysis["format"],
                    "row_count": analysis["row_count"],
                    "column_count": analysis["column_count"],
                    "columns": analysis["columns"],
                    "cleaning": analysis["cleaning"],
                    "charts": analysis["charts"],
                    "warnings": analysis["warnings"],
                },
                tools_used=["data_analysis"],
            )

        expression = extract_expression(context.message)

        if expression:
            if self.is_cancelled(context):
                return AgentResult.failure(
                    self.name, "The request was cancelled."
                )

            from app.services.tool_execution_service import (
                ToolExecutionService,
            )

            execution = ToolExecutionService.execute(
                user_id=context.user_id,
                tool_name="calculator",
                arguments={"expression": expression},
                conversation_id=context.conversation_id,
            )

            if execution.get("success"):
                value = (execution.get("result") or {}).get("result")
                return AgentResult(
                    agent=self.name,
                    success=True,
                    answer=f"{expression} = {value}",
                    data={
                        "expression": expression,
                        "result": value,
                        "execution_id": execution.get("execution_id"),
                    },
                    tools_used=["calculator"],
                )

        from app.agents.ai_router import UnifiedAIRouter

        result = UnifiedAIRouter.generate(
            context.message, context.requested_model or "auto"
        )

        return AgentResult(
            agent=self.name,
            success=True,
            answer=result.get("answer", ""),
            data={
                "provider": result.get("provider"),
                "model": result.get("model"),
            },
            tools_used=["model_router"],
        )
