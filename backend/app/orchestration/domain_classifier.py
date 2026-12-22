"""Shared multi-domain intent classification (Phase 12.2).

Reuses the planning agent's domain rules as the single source of truth and
adds task-kind detection and an approval hint.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List

DOMAINS = (
    "data",
    "research",
    "document",
    "knowledge",
    "coding",
    "browser",
    "memory",
    "general",
)

TASK_KINDS = (
    "question",
    "analysis",
    "comparison",
    "report",
    "repair",
    "action",
)

_KIND_PATTERNS = (
    ("repair", r"\b(error|traceback|exception|bug|fix|repair|debug|crash)\b"),
    ("comparison", r"\b(compare|comparison|versus|vs\.?|difference)\b"),
    ("analysis", r"\b(analy[sz]e|analysis|inspect|examine|profile)\b"),
    (
        "report",
        r"\b(report|presentation|summary|summarize|generate|create|write)\b",
    ),
    (
        "action",
        r"\b(delete|send|upload|download|run|execute|apply|cancel|buy"
        r"|pay|submit|click)\b",
    ),
)

_SENSITIVE = re.compile(
    r"\b(delete|send|upload|download|execute|run|apply|buy|pay|submit"
    r"|click|transfer|publish)\b",
    re.IGNORECASE,
)


@dataclass
class DomainClassification:
    domains: List[str] = field(default_factory=list)
    scores: Dict[str, float] = field(default_factory=dict)
    task_kind: str = "question"
    primary_domain: str = "general"
    requires_approval: bool = False
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "domains": list(self.domains),
            "scores": dict(self.scores),
            "task_kind": self.task_kind,
            "primary_domain": self.primary_domain,
            "requires_approval": self.requires_approval,
            "reasons": list(self.reasons),
        }


class DomainClassifier:
    @staticmethod
    def detect_task_kind(message: str) -> str:
        text = message or ""
        for kind, pattern in _KIND_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return kind
        return "question"

    @classmethod
    def classify(cls, message: str) -> DomainClassification:
        from app.agents.multi_agent.specialized.planning_agent import (
            match_domains,
        )

        text = message or ""
        scores: Counter = Counter()
        reasons: List[str] = []

        for agent, reason in match_domains(text):
            scores[agent] += 1.0
            reasons.append(f"{agent}: {reason}")

        task_kind = cls.detect_task_kind(text)

        if task_kind == "repair":
            scores["coding"] += 1.0
            reasons.append("coding: the request is about fixing an error")
        if task_kind == "report":
            scores["document"] += 0.5
        if task_kind == "analysis" and "data" in scores:
            scores["data"] += 0.5

        if not scores:
            scores["general"] = 0.5
            reasons.append("general: no specialized domain matched")

        ordered = sorted(
            scores, key=lambda name: (-scores[name], name)
        )

        return DomainClassification(
            domains=ordered,
            scores={name: round(value, 2) for name, value in scores.items()},
            task_kind=task_kind,
            primary_domain=ordered[0],
            requires_approval=bool(_SENSITIVE.search(text)),
            reasons=reasons,
        )
