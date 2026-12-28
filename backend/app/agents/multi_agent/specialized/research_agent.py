"""Research specialist backed by the existing research services.

Responsibilities:

* search multiple sources (Gemini grounding, with the existing intelligence
  router fallback chain),
* gather evidence,
* extract important information (cited claims, key points),
* compare conflicting claims (heuristic conflict signals, clearly labelled),
* verify citations against the returned sources,
* produce a research summary with an evidence level.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.base_agent import BaseAgent

MAX_CLAIMS = 10
MAX_UNCITED = 5
MAX_CONFLICTS = 5
MAX_KEY_POINTS = 5
MAX_SUMMARY_CHARS = 2000
MAX_SENTENCE_CHARS = 500

# Contrastive language that may indicate sources disagree. This is a signal
# for a human to review, not a verified contradiction.
CONFLICT_MARKERS = (
    "however",
    "although",
    "whereas",
    "in contrast",
    "on the other hand",
    "contradict",
    "conflicting",
    "disagree",
    "differs",
    "unlike",
    "but ",
)

_CITATION_MARKER = re.compile(r"\[(\d+)\]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _domain(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _sentences(answer: str) -> List[str]:
    return [
        sentence.strip()
        for sentence in _SENTENCE_SPLIT.split(answer or "")
        if sentence.strip()
    ]


class ResearchAgent(BaseAgent):
    """Multi-source research with citation verification and summaries."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="research",
            role="specialist",
            display_name="Research Agent",
            description=(
                "Researches topics using current web sources, verifies "
                "citations and summarizes evidence."
            ),
            capabilities=[
                "web_search",
                "source_extraction",
                "fact_verification",
                "multi_source_research",
            ],
            match_keywords=[
                "research",
                "compare",
                "latest",
                "news",
                "current",
                "sources",
                "evidence",
                "investigate",
                "market analysis",
            ],
            allowed_tools=["gemini_search", "web_search"],
            permissions=["web", "model"],
            priority=5,
        ))

    # ------------------------------------------------------------------
    # Gathering
    # ------------------------------------------------------------------
    @staticmethod
    def _gather(prompt: str) -> Tuple[Dict[str, Any], str]:
        """Try grounded research first, then the existing router chain."""
        try:
            from app.services.research_service import ResearchService

            return ResearchService.research(prompt), "gemini_research"
        except Exception:
            pass

        from app.agents.intelligence_router import IntelligenceRouter

        return IntelligenceRouter.generate(prompt, "research"), (
            "intelligence_router"
        )

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_sources(sources) -> List[Dict[str, Any]]:
        from app.services.research_service import normalize_url

        normalized: List[Dict[str, Any]] = []
        seen = set()

        for source in sources or []:
            if not isinstance(source, dict):
                continue
            url = normalize_url(source.get("url"))
            if not url or url in seen:
                continue
            seen.add(url)
            normalized.append({
                **source,
                "url": url,
                "domain": source.get("domain") or _domain(url),
                "https": url.startswith("https://"),
                "publication_date": source.get("publication_date"),
            })

        return normalized

    @staticmethod
    def _verify_citations(citations, sources) -> List[Dict[str, Any]]:
        from app.services.research_service import normalize_url

        known_urls = {source["url"] for source in sources}
        verified: List[Dict[str, Any]] = []

        for citation in citations or []:
            if not isinstance(citation, dict):
                continue
            url = normalize_url(citation.get("url"))
            verified.append({
                **citation,
                "url": url,
                "verified": bool(url and url in known_urls),
            })

        return verified

    @staticmethod
    def _extract_claims(
        answer: str,
        sources: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, Any]]]:
        claims: List[Dict[str, Any]] = []
        uncited: List[str] = []
        conflicts: List[Dict[str, Any]] = []

        for sentence in _sentences(answer):
            markers = sorted({
                int(marker)
                for marker in _CITATION_MARKER.findall(sentence)
            })

            if markers:
                referenced = [
                    sources[index - 1]["url"]
                    for index in markers
                    if 1 <= index <= len(sources)
                ]
                claim = {
                    "text": sentence[:MAX_SENTENCE_CHARS],
                    "citation_indices": markers,
                    "sources": referenced,
                }
                if len(claims) < MAX_CLAIMS:
                    claims.append(claim)

                lowered = sentence.lower()
                if (
                    len(referenced) >= 2
                    and any(
                        marker in lowered
                        for marker in CONFLICT_MARKERS
                    )
                ):
                    if len(conflicts) < MAX_CONFLICTS:
                        conflicts.append({
                            "text": sentence[:MAX_SENTENCE_CHARS],
                            "sources": referenced,
                            "signal": "contrastive_language",
                        })
            elif len(sentence) >= 40:
                if len(uncited) < MAX_UNCITED:
                    uncited.append(sentence[:MAX_SENTENCE_CHARS])

        return claims, uncited, conflicts

    @staticmethod
    def _key_points(claims: List[Dict[str, Any]]) -> List[str]:
        points: List[str] = []
        for claim in claims:
            text = claim["text"]
            if text and text not in points:
                points.append(text)
            if len(points) >= MAX_KEY_POINTS:
                break
        return points

    def _build_result(
        self,
        report: Dict[str, Any],
        provider_used: str,
    ) -> AgentResult:
        from app.services.research_service import classify_evidence

        answer = str(report.get("answer") or "").strip()
        sources = self._normalize_sources(report.get("sources"))
        citations = self._verify_citations(report.get("citations"), sources)
        claims, uncited, conflicts = self._extract_claims(answer, sources)

        independent_domain_count, computed_evidence = classify_evidence(
            sources
        )
        evidence_level = report.get("evidence_level") or computed_evidence

        verified_count = sum(
            1 for citation in citations if citation.get("verified")
        )
        unverified_count = len(citations) - verified_count

        if not citations:
            verification_status = "no_citations"
        elif unverified_count == 0:
            verification_status = "citations_verified"
        else:
            verification_status = "partial_citation_verification"

        grounded = bool(report.get("grounded")) or bool(sources)

        return AgentResult(
            agent=self.name,
            success=True,
            answer=answer,
            data={
                "provider": report.get("provider"),
                "model": report.get("model"),
                "search_provider_used": provider_used,
                "grounded": grounded,
                "sources": sources,
                "citations": citations,
                "citation_verification": {
                    "total": len(citations),
                    "verified": verified_count,
                    "unverified": unverified_count,
                },
                "claims": claims,
                "uncited_claims": uncited,
                # Heuristic signals for human review, not proven conflicts.
                "potential_conflicts": conflicts,
                "evidence_level": evidence_level,
                "independent_domain_count": independent_domain_count,
                "key_points": self._key_points(claims),
                "summary": answer[:MAX_SUMMARY_CHARS],
                "search_queries": report.get("search_queries") or [],
                "verification_status": verification_status,
            },
            tools_used=(
                ["research"]
                if provider_used == "gemini_research"
                else ["research", "intelligence_router"]
            ),
        )

    # ------------------------------------------------------------------
    def _extract_user_question(self, context: AgentContext) -> str:
        """Return the original user research question from context metadata.

        The full context.message may contain appended task/brief text from the
        supervisor; pull the earliest meaningful user request from metadata when
        available, otherwise fall back to context.message.
        """
        metadata = getattr(context, "metadata", {}) or {}
        # The conversation's original user request may be stored under a key;
        # if not, use the message's prefix before any appended analysis brief.
        msg = context.message or ""
        # If the message starts with a known app prefix, strip supervisor
        # appendages (e.g. "Task: ...\n\nUser request: ...").
        if msg.startswith("Task:"):
            # Find the "User request:" line that follows the Task: line.
            after_task = msg.split("\n\n", 1)[-1] if "\n\n" in msg else msg
            user_request_part = after_task.split("\n\nUser request:", 1)[-1] if "User request:" in after_task else after_task
            # The user request may itself contain an appended brief; take the
            # part before any "Bounded analysis brief:" marker.
            if "Bounded analysis brief:" in user_request_part:
                user_request_part = user_request_part.split(
                    "Bounded analysis brief:", 1
                )[0]
            return user_request_part.strip()
        return msg.strip()

    def _build_research_prompt(self, context: AgentContext) -> str:
        """Compose the research prompt from distinguishable sections.

        Returns:  Original user research question (first section)
                  Bounded structured analysis brief (second section, if present)
        The two sections are separated so the provider can treat them as
        distinct inputs rather than concatenated free-form text.
        """
        user_question = self._extract_user_question(context)
        metadata = getattr(context, "metadata", {}) or {}
        analysis_brief = metadata.get("analysis_brief") or ""

        parts: List[str] = []
        if user_question:
            parts.append(f"User research question:\n{user_question}")
        if analysis_brief:
            parts.append(f"Structured analysis brief:\n{analysis_brief}")

        return "\n\n".join(parts)

    def handle(self, context: AgentContext) -> AgentResult:
        try:
            prompt = self._build_research_prompt(context)
            report, provider_used = self._gather(prompt)
        except Exception:
            return AgentResult.failure(
                self.name,
                "Research is currently unavailable from every configured "
                "source.",
            )

        return self._build_result(report, provider_used)
