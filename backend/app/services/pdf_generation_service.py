"""General-purpose PDF generation for multi-agent reports.

Renders a
:class:`~app.services.document_generation_service.ReportDocument` through
:class:`ReportTemplateService` into a PDF stored under
``REPORT_FOLDER/<user_id>/``. The analytics ``pdf_report_service`` is not
modified.
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Dict, Optional

from reportlab.platypus import SimpleDocTemplate

from app.services.report_template_service import ReportTemplateService

logger = logging.getLogger(__name__)


class PdfGenerationError(RuntimeError):
    """The PDF could not be generated or stored safely."""


class PdfGenerationService:
    @staticmethod
    def reports_root() -> str:
        from flask import current_app

        return os.path.realpath(current_app.config["REPORT_FOLDER"])

    @classmethod
    def is_inside_reports_root(cls, path: str) -> bool:
        if not path:
            return False
        root = cls.reports_root()
        resolved = os.path.realpath(os.path.abspath(path))
        try:
            return (
                os.path.commonpath([root, resolved]) == root
            )
        except ValueError:
            return False

    @classmethod
    def render(
        cls,
        document,
        *,
        user_id: int,
        test_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Write the document as a PDF and return its private metadata.

        ``test_mode`` is fault injection for tests only: it is ignored unless
        the app is running with both ``TESTING`` and ``ALLOW_FAULT_INJECTION``
        enabled, so production requests can never trigger it.
        """
        if test_mode == "force_failure":
            from flask import current_app, has_app_context

            if (
                has_app_context()
                and current_app.config.get(
                    "ALLOW_FAULT_INJECTION", False
                )
                and current_app.config.get("TESTING", False)
            ):
                raise PdfGenerationError(
                    "Simulated PDF generation failure."
                )

        root = cls.reports_root()
        user_dir = os.path.join(root, str(int(user_id)))
        os.makedirs(user_dir, exist_ok=True)

        file_name = f"agent-report-{uuid.uuid4().hex}.pdf"
        file_path = os.path.join(user_dir, file_name)

        if not cls.is_inside_reports_root(file_path):
            raise PdfGenerationError("Unsafe report path.")

        try:
            story = ReportTemplateService.build_story(document)
            pdf = SimpleDocTemplate(
                file_path,
                pagesize=ReportTemplateService.PAGE_SIZE,
                leftMargin=ReportTemplateService.MARGIN_LEFT,
                rightMargin=ReportTemplateService.MARGIN_RIGHT,
                topMargin=ReportTemplateService.MARGIN_TOP,
                bottomMargin=ReportTemplateService.MARGIN_BOTTOM,
                title=document.title,
                author="ChatGenius AI",
            )
            on_first, on_later = ReportTemplateService.page_callbacks(
                document.title
            )
            pdf.build(
                story,
                onFirstPage=on_first,
                onLaterPages=on_later,
            )
        except Exception as error:
            if os.path.isfile(file_path):
                try:
                    os.remove(file_path)
                except OSError:  # pragma: no cover - defensive
                    pass
            logger.exception("General-purpose PDF generation failed")
            raise PdfGenerationError(
                "The PDF report could not be generated."
            ) from error

        if not os.path.isfile(file_path):
            raise PdfGenerationError("The PDF report was not written.")

        return {
            "file_name": file_name,
            "file_path": file_path,
            "size_bytes": os.path.getsize(file_path),
            "title": document.title,
            "section_count": len(document.sections),
        }
