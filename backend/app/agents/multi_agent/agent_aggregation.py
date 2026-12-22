"""Result aggregation and verification for multi-agent runs.

The supervisor must not blindly trust agent output. This module:

1. validates the result schema,
2. checks citation markers against returned sources and source URLs,
3. identifies potentially conflicting findings across agents,
4. removes duplicated information,
5. produces the aggregated answer.

The conflict detector is a clearly-labelled heuristic (near-identical
sentences where exactly one is negated), not a proof of contradiction.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.agent_validator import AgentValidator

MAX_ANSWER_CHARS = 20000
MAX_CONFLICTS = 5
NEAR_DUPLICATE_THRESHOLD = 0.9
CONFLICT_SIMILARITY_THRESHOLD = 0.6

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_CITATION_MARKER = re.compile(r"\[(\d+)\]")
_WORD = re.compile(r"[a-z0-9']+")
_NEGATIONS = {
    "not",
    "no",
    "never",
    "none",
    "cannot",
    "can't",
    "isn't",
    "aren't",
    "doesn't",
    "don't",
    "didn't",
    "won't",
    "without",
    "false",
}


def _sentences(text: str) -> List[str]:
    return [
        sentence.strip()
        for sentence in _SENTENCE_SPLIT.split(text or "")
        if sentence.strip()
    ]


def _words(text: str) -> set:
    return set(_WORD.findall((text or "").lower()))


def _jaccard(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _normalize(text: str) -> str:
    return " ".join(_WORD.findall((text or "").lower()))


def _is_negated(text: str) -> bool:
    return bool(_words(text) & _NEGATIONS)


@dataclass
class AggregationReport:
    answer: str = ""
    sections: List[Dict[str, Any]] = field(default_factory=list)
    schema_issues: List[Dict[str, Any]] = field(default_factory=list)
    citation_issues: List[Dict[str, Any]] = field(default_factory=list)
    conflicts: List[Dict[str, Any]] = field(default_factory=list)
    duplicates_removed: int = 0
    unique_sources: List[Dict[str, Any]] = field(default_factory=list)
    agent_summaries: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self, *, include_answer: bool = True) -> Dict[str, Any]:
        payload = {
            "schema_issues": list(self.schema_issues),
            "citation_issues": list(self.citation_issues),
            "conflicts": list(self.conflicts),
            "duplicates_removed": self.duplicates_removed,
            "unique_sources": list(self.unique_sources),
            "agent_summaries": list(self.agent_summaries),
        }
        if include_answer:
            payload["answer"] = self.answer
        return payload


class ResultAggregator:
    """Validates, de-duplicates and merges agent results."""

    def __init__(self, validator: AgentValidator = None):
        self.validator = validator or AgentValidator()

    # ------------------------------------------------------------------
    # Schema and citations
    # ------------------------------------------------------------------
    def _schema_issues(self, result: AgentResult) -> List[str]:
        issues = list(self.validator.validate_result(result))

        if not isinstance(result.data, dict):
            issues.append("data must be an object.")
        if not isinstance(result.tools_used, list):
            issues.append("tools_used must be a list.")

        sources = result.data.get("sources")
        if sources is not None:
            if not isinstance(sources, list):
                issues.append("sources must be a list.")
            else:
                for source in sources:
                    if not isinstance(source, dict):
                        issues.append("each source must be an object.")

        return issues

    def _citation_issues(self, result: AgentResult) -> List[Dict[str, Any]]:
        issues: List[Dict[str, Any]] = []
        sources = [
            source
            for source in (result.data.get("sources") or [])
            if isinstance(source, dict)
        ]
        source_count = len(sources)

        seen_urls = set()
        for source in sources:
            url = str(source.get("url") or "")
            if url and not url.startswith(("http://", "https://")):
                issues.append({
                    "agent": result.agent,
                    "issue": "invalid_source_url",
                    "detail": url[:120],
                })
            if url:
                if url in seen_urls:
                    issues.append({
                        "agent": result.agent,
                        "issue": "duplicate_source_url",
                        "detail": url[:120],
                    })
                seen_urls.add(url)

        markers = sorted({
            int(marker)
            for marker in _CITATION_MARKER.findall(result.answer or "")
        })
        for marker in markers:
            if marker < 1 or marker > source_count:
                issues.append({
                    "agent": result.agent,
                    "issue": "citation_without_source",
                    "detail": (
                        f"Answer cites [{marker}] but "
                        f"{source_count} source(s) were returned."
                    ),
                })

        return issues

    # ------------------------------------------------------------------
    # Conflicts and duplicates
    # ------------------------------------------------------------------
    @classmethod
    def detect_conflicts(
        cls, results: List[AgentResult]
    ) -> List[Dict[str, Any]]:
        """Public heuristic conflict detector (same rules as aggregation)."""
        return cls._conflicts(results)

    @staticmethod
    def _conflicts(results: List[AgentResult]) -> List[Dict[str, Any]]:
        conflicts: List[Dict[str, Any]] = []

        for left_index, left in enumerate(results):
            left_sentences = _sentences(left.answer)
            for right in results[left_index + 1:]:
                if right.agent == left.agent:
                    continue
                right_sentences = _sentences(right.answer)
                for left_sentence in left_sentences:
                    left_words = _words(left_sentence)
                    if len(left_words) < 4:
                        continue
                    for right_sentence in right_sentences:
                        right_words = _words(right_sentence)
                        if len(right_words) < 4:
                            continue
                        similarity = _jaccard(left_words, right_words)
                        if similarity < CONFLICT_SIMILARITY_THRESHOLD:
                            continue
                        if _is_negated(left_sentence) == _is_negated(
                            right_sentence
                        ):
                            continue
                        conflicts.append({
                            "agents": [left.agent, right.agent],
                            "similarity": round(similarity, 3),
                            "left": left_sentence[:300],
                            "right": right_sentence[:300],
                            "signal": "negation_contrast",
                        })
                        if len(conflicts) >= MAX_CONFLICTS:
                            return conflicts
        return conflicts

    @staticmethod
    def _dedupe(
        results: List[AgentResult],
    ) -> Tuple[List[Dict[str, Any]], int]:
        sections: List[Dict[str, Any]] = []
        seen_exact = set()
        seen_word_sets: List[set] = []
        removed = 0

        for result in results:
            kept: List[str] = []
            for sentence in _sentences(result.answer):
                normalized = _normalize(sentence)
                if not normalized:
                    continue
                words = _words(sentence)

                if normalized in seen_exact:
                    removed += 1
                    continue
                if any(
                    _jaccard(words, previous) >= NEAR_DUPLICATE_THRESHOLD
                    for previous in seen_word_sets
                ):
                    removed += 1
                    continue

                seen_exact.add(normalized)
                seen_word_sets.append(words)
                kept.append(sentence)

            if kept:
                sections.append({
                    "agent": result.agent,
                    "text": " ".join(kept),
                })

        return sections, removed

    # ------------------------------------------------------------------
    def aggregate(self, results: List[AgentResult]) -> AggregationReport:
        valid_results = [
            result
            for result in results
            if isinstance(result, AgentResult)
        ]

        schema_issues: List[Dict[str, Any]] = []
        citation_issues: List[Dict[str, Any]] = []

        for result in valid_results:
            for issue in self._schema_issues(result):
                schema_issues.append({
                    "agent": result.agent,
                    "issue": issue,
                })
            citation_issues.extend(self._citation_issues(result))

        sections, removed = self._dedupe(valid_results)

        if len(sections) == 1:
            answer = sections[0]["text"]
        else:
            answer = "\n\n".join(
                f"**{section['agent']}**: {section['text']}"
                for section in sections
            )
        answer = answer[:MAX_ANSWER_CHARS]

        unique_sources: List[Dict[str, Any]] = []
        seen_urls = set()
        for result in valid_results:
            for source in result.data.get("sources") or []:
                if not isinstance(source, dict):
                    continue
                url = str(source.get("url") or "")
                key = url or f"{source.get('title')}::" \
                    f"{source.get('document_id')}"
                if key in seen_urls:
                    continue
                seen_urls.add(key)
                unique_sources.append(source)

        return AggregationReport(
            answer=answer,
            sections=sections,
            schema_issues=schema_issues,
            citation_issues=citation_issues,
            conflicts=self._conflicts(valid_results),
            duplicates_removed=removed,
            unique_sources=unique_sources,
            agent_summaries=[
                {
                    "agent": result.agent,
                    "success": result.success,
                    "answer_chars": len(result.answer),
                    "tools_used": list(result.tools_used),
                }
                for result in valid_results
            ],
        )
