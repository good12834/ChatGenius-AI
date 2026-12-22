"""Document specialist: files, RAG, comparison, extraction, citations.

Combines the existing document intelligence and retrieval services:

* read uploaded files attached to the conversation,
* search document chunks (RAG),
* compare multiple documents,
* extract entities and relationships,
* generate document-based answers with citations.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.base_agent import BaseAgent

logger = logging.getLogger(__name__)

MAX_CONTEXT_CHARS = 12000
MAX_COMPARE_DOCUMENTS = 5
MAX_DOCUMENT_CHARS = 6000
MAX_CHUNKS_PER_FILE = 20

COMPARE_INTENT = re.compile(
    r"\b(compare|contrast|differences?|versus|vs\.?)\b", re.IGNORECASE
)
ENTITY_INTENT = re.compile(
    r"\b(entit(?:y|ies)|relationships?|knowledge graph|extract)\b",
    re.IGNORECASE,
)


def _format_items(items) -> str:
    lines = []
    for item in items or []:
        if isinstance(item, str):
            lines.append(f"- {item}")
        elif isinstance(item, dict):
            parts = [
                str(value)
                for value in item.values()
                if value not in (None, "", [], {})
            ]
            if parts:
                lines.append("- " + " · ".join(parts))
    return "\n".join(lines)


class DocumentAgent(BaseAgent):
    """Answers from attached documents with citations."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="document",
            role="specialist",
            display_name="Document Agent",
            description=(
                "Reads attached files, searches document chunks, compares "
                "documents, extracts entities and answers with citations."
            ),
            capabilities=[
                "document_extraction",
                "summarization",
                "report_generation",
                "document_comparison",
                "entity_extraction",
                "citation_generation",
            ],
            match_keywords=[
                "pdf",
                "document",
                "attachment",
                "file",
                "summarize",
                "extract",
            ],
            allowed_tools=[
                "document_rag",
                "file_read",
                "document_comparison",
                "entity_extraction",
            ],
            permissions=["documents", "read", "model"],
            priority=6,
        ))

    # ------------------------------------------------------------------
    # Data access (small methods so they can be substituted in tests)
    # ------------------------------------------------------------------
    @staticmethod
    def _attached_files(context: AgentContext) -> List[Any]:
        from app.models import UploadedFile

        if context.conversation_id is None:
            return []

        return (
            UploadedFile.query
            .filter_by(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
            )
            .order_by(UploadedFile.id.asc())
            .all()
        )

    @staticmethod
    def _document_context(context: AgentContext) -> str:
        from app.services.retrieval_service import (
            build_conversation_document_context,
        )

        if context.conversation_id is None:
            return ""

        try:
            return build_conversation_document_context(
                context.conversation_id,
                context.message,
                user_id=context.user_id,
            ) or ""
        except Exception:
            logger.exception("Document retrieval failed")
            return ""

    @staticmethod
    def _file_text(file_id: int, user_id: int) -> str:
        from app.models import DocumentChunk

        chunks = (
            DocumentChunk.query
            .filter_by(uploaded_file_id=file_id, user_id=user_id)
            .order_by(DocumentChunk.chunk_index.asc())
            .limit(MAX_CHUNKS_PER_FILE)
            .all()
        )
        return "\n".join(chunk.content for chunk in chunks)[
            :MAX_DOCUMENT_CHARS
        ]

    @staticmethod
    def _compare_documents(documents):
        from app.services.document_comparison_service import (
            compare_documents,
        )

        return compare_documents(documents)

    # ------------------------------------------------------------------
    # Paths
    # ------------------------------------------------------------------
    @staticmethod
    def _sources(files) -> List[Dict[str, Any]]:
        return [
            {
                "title": item.original_filename,
                "document_id": item.id,
            }
            for item in files[:MAX_COMPARE_DOCUMENTS]
        ]

    def _answer(
        self,
        context: AgentContext,
        document_context: str,
        files,
    ) -> AgentResult:
        from app.agents.ai_router import UnifiedAIRouter

        sources = self._sources(files)
        citation_index = "\n".join(
            f"[{index}] {source['title']}"
            for index, source in enumerate(sources, start=1)
        )

        prompt = (
            "Answer the question using only the document excerpts below. "
            "Cite documents as [n] using the source index. If the excerpts "
            "do not contain the answer, say so.\n\n"
            f"Document excerpts:\n{document_context[:MAX_CONTEXT_CHARS]}\n\n"
            f"Source index:\n{citation_index or '(none)'}\n\n"
            f"Question:\n{context.message}"
        )
        result = UnifiedAIRouter.generate(
            prompt, context.requested_model or "auto"
        )

        return AgentResult(
            agent=self.name,
            success=True,
            answer=result.get("answer", ""),
            data={
                "provider": result.get("provider"),
                "model": result.get("model"),
                "sources": sources,
                "attached_files": len(files),
            },
            tools_used=["document_rag"],
        )

    def _compare(self, context: AgentContext, files) -> AgentResult:
        documents = []
        for item in files[:MAX_COMPARE_DOCUMENTS]:
            content = self._file_text(item.id, context.user_id)
            if content.strip():
                documents.append({
                    "id": item.id,
                    "name": item.original_filename,
                    "content": content,
                })

        if len(documents) < 2:
            return self._answer(
                context,
                self._document_context(context),
                files,
            )

        try:
            comparison = self._compare_documents(documents)
        except Exception as error:
            logger.exception("Document comparison failed")
            return AgentResult.failure(
                self.name,
                f"The documents could not be compared: {type(error).__name__}",
            )

        sections = ["## Document comparison", "", comparison.get("overview", "")]
        for title, key in (
            ("Similarities", "similarities"),
            ("Differences", "differences"),
            ("Conflicts", "conflicts"),
            ("Missing information", "missing_information"),
            ("Recommendations", "recommendations"),
        ):
            formatted = _format_items(comparison.get(key))
            if formatted:
                sections += ["", f"### {title}", formatted]

        return AgentResult(
            agent=self.name,
            success=True,
            answer="\n".join(sections).strip(),
            data={
                **comparison,
                "sources": [
                    {"title": document["name"], "document_id": document["id"]}
                    for document in documents
                ],
            },
            tools_used=["document_comparison"],
        )

    def _extract(self, context: AgentContext, document_context: str, files) -> AgentResult:
        from app.services.knowledge_graph_service import (
            extract_entities_and_relationships,
        )

        extraction = extract_entities_and_relationships(
            document_context[:MAX_CONTEXT_CHARS]
        )
        entities = extraction.get("entities") or []
        relationships = extraction.get("relationships") or []

        lines = [
            f"Extracted {len(entities)} entities and "
            f"{len(relationships)} relationships.",
            "",
        ]
        if entities:
            lines.append("### Entities")
            lines += [
                f"- {item.get('name')} ({item.get('entity_type', 'ENTITY')})"
                for item in entities[:20]
            ]
            lines.append("")
        if relationships:
            lines.append("### Relationships")
            lines += [
                f"- {item.get('source')} → {item.get('target')} "
                f"({item.get('relationship_type', 'RELATED')})"
                for item in relationships[:20]
            ]

        return AgentResult(
            agent=self.name,
            success=True,
            answer="\n".join(lines).strip(),
            data={
                "entities": entities,
                "relationships": relationships,
                "sources": self._sources(files),
            },
            tools_used=["entity_extraction"],
        )

    # ------------------------------------------------------------------
    def handle(self, context: AgentContext) -> AgentResult:
        if context.conversation_id is None:
            return AgentResult.failure(
                self.name,
                "No conversation is available for document retrieval.",
            )

        files = self._attached_files(context)
        document_context = self._document_context(context)

        if not files and not document_context:
            return AgentResult.failure(
                self.name,
                "No relevant documents are attached to this conversation.",
            )

        if COMPARE_INTENT.search(context.message) and len(files) >= 2:
            return self._compare(context, files)

        if ENTITY_INTENT.search(context.message) and document_context:
            return self._extract(context, document_context, files)

        if not document_context:
            return AgentResult.failure(
                self.name,
                "The attached documents contain no searchable text.",
            )

        return self._answer(context, document_context, files)
