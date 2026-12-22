"""Knowledge specialist: RAG, knowledge graph queries and extraction."""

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
MAX_CHUNKS = 8
MAX_ENTITIES = 20
MAX_CONNECTIONS = 10
MAX_CHUNK_CHARS = 800

EXTRACT_INTENT = re.compile(
    r"\b(extract|identify|find)\b.{0,40}\b(entit(?:y|ies)|relationships?)\b"
    r"|\b(entit(?:y|ies)|relationships?)\b.{0,40}\b(extract|identify|find)\b",
    re.IGNORECASE,
)

_NAME_STOPWORDS = {
    "what", "who", "where", "when", "why", "how", "which", "the", "is",
    "are", "tell", "give", "show", "compare", "summarize", "explain",
}


def candidate_entity_names(message: str, limit: int = 5) -> List[str]:
    """Names worth looking up in the graph (quoted or capitalized)."""
    quoted = re.findall(r"[\"']([^\"']{2,60})[\"']", message or "")
    capitalized = re.findall(
        r"\b([A-Z][\w\-]{1,40}(?:\s+[A-Z][\w\-]{1,40})*)\b", message or ""
    )

    names: List[str] = []
    seen = set()
    for name in [*quoted, *capitalized]:
        clean = " ".join(name.split())
        lowered = clean.lower()
        if not clean or lowered in _NAME_STOPWORDS or lowered in seen:
            continue
        seen.add(lowered)
        names.append(clean)

    return names[:limit]


class KnowledgeAgent(BaseAgent):
    """Answers from knowledge bases, document chunks and the entity graph."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="knowledge",
            role="specialist",
            display_name="Knowledge Agent",
            description=(
                "Retrieval-augmented answers from knowledge bases, indexed "
                "documents and the entity relationship graph."
            ),
            capabilities=[
                "knowledge_retrieval",
                "rag",
                "graph_lookup",
                "entity_extraction",
            ],
            match_keywords=[
                "knowledge base",
                "rag",
                "entity",
                "graph",
                "relationship",
                "chunk",
                "embedding",
            ],
            allowed_tools=[
                "knowledge_retrieval",
                "document_rag",
                "graph_search",
                "entity_extraction",
            ],
            permissions=["knowledge", "read", "model"],
            priority=7,
        ))

    # ------------------------------------------------------------------
    # Data access (small methods so they can be substituted in tests)
    # ------------------------------------------------------------------
    @staticmethod
    def _search_entities(
        user_id: int, knowledge_base_id: int, name: str
    ) -> List[Dict[str, Any]]:
        from app.services.graph_search_service import search_entities

        return search_entities(
            user_id, knowledge_base_id, name, limit=10
        )

    @staticmethod
    def _entity_connections(
        user_id: int, knowledge_base_id: int, entity_id: int
    ) -> Dict[str, Any]:
        from app.services.graph_search_service import get_entity_connections

        return get_entity_connections(
            user_id, knowledge_base_id, entity_id
        )

    @staticmethod
    def _search_chunks(knowledge_base_id: int, user_id: int, question: str):
        from app.services.retrieval_service import (
            search_knowledge_base_advanced,
        )

        return search_knowledge_base_advanced(
            knowledge_base_id, user_id, question
        )

    @staticmethod
    def _extract_entities(text: str):
        from app.services.knowledge_graph_service import (
            extract_entities_and_relationships,
        )

        return extract_entities_and_relationships(text)

    @staticmethod
    def _file_names(file_ids: List[int]) -> Dict[int, str]:
        from app.models import UploadedFile

        if not file_ids:
            return {}
        try:
            rows = UploadedFile.query.filter(
                UploadedFile.id.in_(file_ids)
            ).all()
        except Exception:
            return {}
        return {row.id: row.original_filename for row in rows}

    # ------------------------------------------------------------------
    # Graph and chunk gathering
    # ------------------------------------------------------------------
    def _graph(self, context: AgentContext, knowledge_base_id: int):
        names = candidate_entity_names(context.message) or [
            context.message[:60]
        ]

        found: Dict[int, Dict[str, Any]] = {}
        for name in names:
            try:
                entities = self._search_entities(
                    context.user_id, knowledge_base_id, name
                )
            except Exception:
                logger.debug("Entity search failed", exc_info=True)
                continue
            for entity in entities or []:
                entity_id = entity.get("id")
                if entity_id is not None and entity_id not in found:
                    found[entity_id] = entity
            if len(found) >= MAX_ENTITIES:
                break

        entities = list(found.values())[:MAX_ENTITIES]

        connections: List[Dict[str, Any]] = []
        for entity in entities[:3]:
            try:
                payload = self._entity_connections(
                    context.user_id, knowledge_base_id, entity["id"]
                )
            except Exception:
                logger.debug("Entity connections failed", exc_info=True)
                continue
            for connection in (payload.get("connections") or [])[:5]:
                connections.append({
                    **connection,
                    "source_entity": payload.get("entity"),
                })

        return entities, connections[:MAX_CONNECTIONS]

    def _chunks(self, context: AgentContext, knowledge_base_id: int):
        try:
            return self._search_chunks(
                knowledge_base_id, context.user_id, context.message
            ) or []
        except Exception:
            logger.exception("Knowledge base retrieval failed")
            return []

    # ------------------------------------------------------------------
    @staticmethod
    def _knowledge_base_available(user_id: int, knowledge_base_id: int) -> bool:
        """Validate an explicitly attached knowledge base when possible."""
        try:
            from flask import has_app_context

            if not has_app_context():
                return True

            from app.models import KnowledgeBase

            return (
                KnowledgeBase.query.filter_by(
                    id=knowledge_base_id, user_id=user_id
                ).first()
                is not None
            )
        except Exception:  # pragma: no cover - defensive
            return True

    def _answer_from_knowledge_base(
        self, context: AgentContext, knowledge_base_id: int
    ) -> AgentResult:
        if not self._knowledge_base_available(
            context.user_id, knowledge_base_id
        ):
            return AgentResult.failure(
                self.name,
                "The attached knowledge base is not available.",
            )
        entities, connections = self._graph(context, knowledge_base_id)
        retrieved = self._chunks(context, knowledge_base_id)

        if not entities and not retrieved:
            return AgentResult.failure(
                self.name,
                "No knowledge base content matched this question.",
            )

        chunk_lines = []
        source_ids: List[int] = []
        for index, item in enumerate(retrieved[:MAX_CHUNKS], start=1):
            chunk = item.get("chunk")
            if chunk is None:
                continue
            if chunk.uploaded_file_id not in source_ids:
                source_ids.append(chunk.uploaded_file_id)
            chunk_lines.append(
                f"[{index}] (file {chunk.uploaded_file_id}, "
                f"chunk {chunk.chunk_index}) "
                f"{str(chunk.content)[:MAX_CHUNK_CHARS]}"
            )

        names = self._file_names(source_ids)
        sources = [
            {
                "title": names.get(file_id, f"Document {file_id}"),
                "document_id": file_id,
            }
            for file_id in source_ids
        ]

        graph_lines = [
            f"- {entity.get('name')} ({entity.get('entity_type', 'ENTITY')})"
            for entity in entities
        ]
        for connection in connections:
            neighbor = (connection.get("entity") or {}).get("name")
            graph_lines.append(
                f"- {connection.get('source_entity', {}).get('name')} "
                f"--{connection.get('relationship_type')}--> {neighbor}: "
                f"{connection.get('description') or ''}"
            )

        extraction = None
        if EXTRACT_INTENT.search(context.message) and chunk_lines:
            try:
                extraction = self._extract_entities(
                    "\n".join(chunk_lines)[:MAX_CONTEXT_CHARS]
                )
            except Exception:
                logger.exception("Entity extraction failed")

        from app.agents.ai_router import UnifiedAIRouter

        prompt = (
            "Answer the question using the knowledge graph and document "
            "excerpts below. Cite excerpts as [n]. If the evidence is "
            "insufficient, say so instead of guessing.\n\n"
            f"Knowledge graph:\n" + ("\n".join(graph_lines) or "(none)")
            + "\n\nDocument excerpts:\n"
            + ("\n".join(chunk_lines) or "(none)")
            + f"\n\nQuestion:\n{context.message}"
        )
        result = UnifiedAIRouter.generate(
            prompt, context.requested_model or "auto"
        )

        answer = result.get("answer", "")
        if extraction:
            answer += (
                "\n\n**Extracted entities:** "
                f"{len(extraction.get('entities') or [])} · "
                "**relationships:** "
                f"{len(extraction.get('relationships') or [])}"
            )

        return AgentResult(
            agent=self.name,
            success=True,
            answer=answer,
            data={
                "provider": result.get("provider"),
                "model": result.get("model"),
                "entities": entities,
                "connections": connections,
                "sources": sources,
                "chunks_used": len(chunk_lines),
                "extraction": extraction,
            },
            tools_used=["knowledge_retrieval", "graph_search"]
            + (["entity_extraction"] if extraction else []),
        )

    def _answer_from_documents(self, context: AgentContext) -> AgentResult:
        from app.services.retrieval_service import (
            build_conversation_document_context,
        )

        if context.conversation_id is None:
            return AgentResult.failure(
                self.name,
                "No knowledge base or documents are available.",
            )

        document_context = build_conversation_document_context(
            context.conversation_id,
            context.message,
            user_id=context.user_id,
        )
        if not document_context:
            return AgentResult.failure(
                self.name,
                "No knowledge base content was found.",
            )

        from app.agents.ai_router import UnifiedAIRouter

        prompt = (
            "Answer using only this retrieved context. "
            "Say so if it does not contain the answer.\n\n"
            f"Context:\n{document_context[:MAX_CONTEXT_CHARS]}"
            f"\n\nQuestion:\n{context.message}"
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
                "sources": [],
            },
            tools_used=["knowledge_retrieval"],
        )

    def handle(self, context: AgentContext) -> AgentResult:
        knowledge_base_id = context.metadata.get("knowledge_base_id")

        if isinstance(knowledge_base_id, int) and not isinstance(
            knowledge_base_id, bool
        ):
            return self._answer_from_knowledge_base(
                context, knowledge_base_id
            )

        return self._answer_from_documents(context)
