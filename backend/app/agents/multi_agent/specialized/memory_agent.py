"""Memory specialist backed by existing memory services."""

from __future__ import annotations

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.base_agent import BaseAgent


class MemoryAgent(BaseAgent):
    """Recalls saved user memories and earlier conversation turns."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="memory",
            role="specialist",
            display_name="Memory Agent",
            description=(
                "Recalls prior discussion using the existing memory "
                "service and conversation history."
            ),
            capabilities=[
                "memory_recall",
                "context_retrieval",
            ],
            match_keywords=[
                "remember",
                "memory",
                "earlier",
                "previous",
                "recall",
                "last time",
                "discussion",
            ],
            allowed_tools=["memory"],
            permissions=["memory", "model"],
            priority=8,
        ))

    def handle(self, context: AgentContext) -> AgentResult:
        from app.services.memory_service import get_user_memories_prompt

        memories = get_user_memories_prompt(context.user_id) or ""
        history = context.history_text()

        if not memories.strip() and not history.strip():
            return AgentResult.failure(
                self.name,
                "No saved memory or earlier messages are available.",
            )

        from app.agents.ai_router import UnifiedAIRouter

        prompt = (
            "Answer the question using the saved memories and earlier "
            "conversation below. Do not invent details that are not there.\n\n"
            f"Saved memories:\n{memories or '(none)'}\n\n"
            f"Earlier conversation:\n{history or '(none)'}\n\n"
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
                "has_saved_memories": bool(memories.strip()),
                "history_messages": len(history.splitlines()),
            },
            tools_used=["memory"],
        )
