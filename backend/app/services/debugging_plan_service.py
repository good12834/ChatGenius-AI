"""Debugging plan generator (11.5.4).

Consumes the parsed error, the ranked root-cause hypotheses and (optionally)
the reproduction evidence, and produces reviewable fix strategies with:
ordered approval-aware steps, evidence mapping, risk assessment, a verification
plan and structured persistence.

It never applies a patch or executes a fix: execution belongs to 11.5.5 through
the existing patch-proposal approval system.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.services.root_cause_service import RootCauseAnalyzer

logger = logging.getLogger(__name__)

READY_FOR_REVIEW = "ready_for_review"
NEEDS_EVIDENCE = "needs_evidence"
BLOCKED = "blocked"

RISK_LOW = "low"
RISK_MEDIUM = "medium"
RISK_HIGH = "high"

REPRODUCTION_FACTORS = {
    "reproduced": 1.0,
    "inconclusive": 0.7,
    "timed_out": 0.6,
    "not_reproduced": 0.45,
    "not_run": 0.85,
}

MAX_STRATEGIES = 4
MAX_EVIDENCE = 6


@dataclass
class DebugStep:
    order: int
    action: str
    kind: str = "inspect"  # inspect | execute | modify
    requires_approval: bool = False
    target: Optional[str] = None
    rationale: str = ""
    depends_on: List[int] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "order": self.order,
            "action": self.action,
            "kind": self.kind,
            "requires_approval": self.requires_approval,
            "target": self.target,
            "rationale": self.rationale,
            "depends_on": list(self.depends_on),
        }


@dataclass
class FixStrategy:
    title: str
    confidence: float = 0.0
    risk: str = RISK_MEDIUM
    affected_files: List[str] = field(default_factory=list)
    evidence: List[str] = field(default_factory=list)
    steps: List[DebugStep] = field(default_factory=list)
    verification: List[str] = field(default_factory=list)
    rationale: str = ""
    destructive_changes: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "confidence": round(self.confidence, 2),
            "risk": self.risk,
            "affected_files": list(self.affected_files),
            "evidence": list(self.evidence[:MAX_EVIDENCE]),
            "steps": [step.to_dict() for step in self.steps],
            "verification": list(self.verification),
            "rationale": self.rationale,
            "destructive_changes": self.destructive_changes,
        }


@dataclass
class DebuggingPlan:
    status: str = NEEDS_EVIDENCE
    error_type: str = ""
    error_message: str = ""
    root_cause_id: Optional[str] = None
    reproduction_status: str = "not_run"
    strategies: List[FixStrategy] = field(default_factory=list)
    recommended_strategy: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    @property
    def top_strategy(self) -> Optional[FixStrategy]:
        return self.strategies[0] if self.strategies else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "root_cause_id": self.root_cause_id,
            "reproduction_status": self.reproduction_status,
            "recommended_strategy": self.recommended_strategy,
            "strategies": [item.to_dict() for item in self.strategies],
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
        }


class DebuggingPlanGenerator:
    def __init__(self, repository_root: Optional[str] = None):
        self.repository_root = repository_root

    # ------------------------------------------------------------------
    @staticmethod
    def _root_cause_id(index: int, hypothesis) -> str:
        digest = hashlib.sha1(
            f"{hypothesis.description}|{hypothesis.file}|{hypothesis.line}"
            .encode("utf-8")
        ).hexdigest()[:8]
        return f"rc_{index + 1}_{digest}"

    @staticmethod
    def _verification(
        analysis, test_files: Optional[List[str]] = None
    ) -> List[str]:
        items = []
        if test_files:
            items.append(
                f"Run the targeted test(s): {', '.join(test_files)}"
            )
        else:
            items.append(
                "Write and run a focused test that reproduces the error"
            )
        items += [
            "Run the related regression tests for the affected files",
            (
                "Confirm the original error "
                f"'{analysis.error_type}' no longer appears in the output"
            ),
            "Confirm the fix is reviewed and approved before it is applied",
        ]
        return items

    @staticmethod
    def _step(
        order: int,
        action: str,
        *,
        kind: str = "inspect",
        target: Optional[str] = None,
        rationale: str = "",
        depends_on: Optional[List[int]] = None,
    ) -> DebugStep:
        return DebugStep(
            order=order,
            action=action,
            kind=kind,
            requires_approval=kind in ("execute", "modify"),
            target=target,
            rationale=rationale,
            depends_on=list(depends_on or []),
        )

    # ------------------------------------------------------------------
    # Strategies
    # ------------------------------------------------------------------
    def _dependency_strategy(
        self,
        analysis,
        hypothesis,
        factor: float,
        test_files: List[str],
    ) -> FixStrategy:
        target = hypothesis.file or "the importing module"
        confidence = min(0.95, hypothesis.confidence * factor)

        steps = [
            self._step(
                1,
                f"Inspect the imports in {target}",
                target=target,
                rationale="Find the exact import that fails.",
            ),
            self._step(
                2,
                "Check the dependency declaration (requirements/pyproject) "
                "for the missing module",
                target=target,
                rationale="The module may be missing from the environment.",
            ),
            self._step(
                3,
                "Prepare a proposed patch (add the dependency or correct the "
                "import path)",
                kind="modify",
                target=target,
                rationale="Changes must be reviewed before they apply.",
                depends_on=[1, 2],
            ),
            self._step(
                4,
                "Run the targeted test after the patch",
                kind="execute",
                target=target,
                rationale="Verify the import resolves.",
                depends_on=[3],
            ),
        ]

        return FixStrategy(
            title="Restore the missing module or correct the import",
            confidence=confidence,
            risk=RISK_LOW,
            affected_files=[target],
            evidence=list(hypothesis.evidence),
            steps=steps,
            verification=self._verification(analysis, test_files),
            rationale=(
                "The error names a module that the repository imports but "
                "that is not available."
            ),
        )

    def _code_fix_strategy(
        self,
        analysis,
        hypothesis,
        factor: float,
        test_files: List[str],
        reproduction_status: str,
    ) -> FixStrategy:
        target = hypothesis.file
        confidence = min(0.95, hypothesis.confidence * factor)
        location = target + (f":{hypothesis.line}" if hypothesis.line else "")

        steps = [
            self._step(
                1,
                f"Inspect {location}"
                + (f" ({hypothesis.symbol})" if hypothesis.symbol else ""),
                target=location,
                rationale="Read the failing code path before changing it.",
            ),
            self._step(
                2,
                (
                    f"Run the reproduction test {test_files[0]}"
                    if test_files
                    else "Write a focused reproduction test"
                ),
                kind="execute",
                target=test_files[0] if test_files else location,
                rationale="Confirm the failure before fixing it.",
            ),
            self._step(
                3,
                "Prepare a proposed patch for the root cause",
                kind="modify",
                target=target,
                rationale="A patch is never applied without approval.",
                depends_on=[1, 2],
            ),
            self._step(
                4,
                "Run the targeted test against the patched workspace",
                kind="execute",
                target=target,
                rationale="The reproduction must pass after the fix.",
                depends_on=[3],
            ),
            self._step(
                5,
                "Run the related regression tests",
                kind="execute",
                target=target,
                rationale="Ensure no other behaviour regressed.",
                depends_on=[4],
            ),
        ]

        affected = [target]
        for item in analysis.related_files or []:
            path = item.get("path")
            if path and path not in affected:
                affected.append(path)

        risk = (
            RISK_HIGH
            if len(affected) >= 3 or analysis.severity == "high"
            else RISK_MEDIUM
        )

        rationale = "The stack frame correlates with a repository file."
        if reproduction_status == "not_reproduced":
            rationale += (
                " The bug was not reproduced, so this is an unconfirmed "
                "hypothesis."
            )
        elif reproduction_status == "reproduced":
            rationale += " The failure was reproduced."

        return FixStrategy(
            title=f"Fix the failing code path in {target}",
            confidence=confidence,
            risk=risk,
            affected_files=affected[:10],
            evidence=list(hypothesis.evidence),
            steps=steps,
            verification=self._verification(analysis, test_files),
            rationale=rationale,
            destructive_changes=True,
        )

    def _evidence_strategy(
        self, analysis, reproduction_status: str
    ) -> FixStrategy:
        steps = [
            self._step(
                1,
                "Collect the complete traceback and the failing request "
                "or input",
                rationale="A speculative diagnosis needs more evidence.",
            ),
            self._step(
                2,
                "Reproduce the error with a minimal focused test",
                kind="execute",
                rationale="A reproduction is required before a repair.",
                depends_on=[1],
            ),
            self._step(
                3,
                "Prepare a proposed patch once the cause is confirmed",
                kind="modify",
                rationale="No patch without a confirmed cause.",
                depends_on=[1, 2],
            ),
        ]
        return FixStrategy(
            title="Gather evidence before attempting a fix",
            confidence=0.3,
            risk=RISK_LOW,
            affected_files=[
                item.get("path")
                for item in analysis.related_files
                if item.get("path")
            ][:5],
            evidence=[
                "No hypothesis reached the likely threshold.",
                f"Reproduction status: {reproduction_status}.",
            ],
            steps=steps,
            verification=self._verification(analysis, None),
            rationale="Acting on speculation risks changing working code.",
        )

    # ------------------------------------------------------------------
    def generate(
        self,
        error_text: str,
        *,
        analysis=None,
        reproduction=None,
        test_files: Optional[List[str]] = None,
    ) -> DebuggingPlan:
        if analysis is None:
            analysis = RootCauseAnalyzer(
                self.repository_root
            ).analyze(error_text)

        reproduction_status = (
            getattr(reproduction, "status", None)
            or (
                reproduction.get("status")
                if isinstance(reproduction, dict)
                else None
            )
            or "not_run"
        )
        factor = REPRODUCTION_FACTORS.get(reproduction_status, 0.85)

        discovered_tests = list(test_files or [])
        if not discovered_tests and isinstance(reproduction, dict):
            execution = reproduction.get("execution") or {}
            discovered_tests = list(execution.get("test_files") or [])

        plan = DebuggingPlan(
            error_type=analysis.error_type,
            error_message=analysis.message,
            reproduction_status=reproduction_status,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

        hypotheses = list(analysis.root_causes or [])
        if hypotheses:
            plan.root_cause_id = self._root_cause_id(0, hypotheses[0])

        strategies: List[FixStrategy] = []

        if hypotheses:
            top = hypotheses[0]
            if analysis.category == "import_error":
                strategies.append(self._dependency_strategy(
                    analysis, top, factor, discovered_tests
                ))
            elif top.file:
                strategies.append(self._code_fix_strategy(
                    analysis,
                    top,
                    factor,
                    discovered_tests,
                    reproduction_status,
                ))

            for index, hypothesis in enumerate(hypotheses[1:3], start=1):
                if hypothesis.file and hypothesis.file not in [
                    item
                    for strategy in strategies
                    for item in strategy.affected_files
                ]:
                    strategies.append(self._code_fix_strategy(
                        analysis,
                        hypothesis,
                        factor * 0.8,
                        discovered_tests,
                        reproduction_status,
                    ))

        if not strategies or (
            strategies
            and max(item.confidence for item in strategies) < 0.5
        ):
            strategies.append(
                self._evidence_strategy(analysis, reproduction_status)
            )

        strategies.sort(key=lambda item: item.confidence, reverse=True)
        plan.strategies = strategies[:MAX_STRATEGIES]

        if (
            plan.strategies
            and plan.strategies[0].confidence >= 0.5
        ):
            plan.status = READY_FOR_REVIEW
            plan.recommended_strategy = plan.strategies[0].title
        else:
            plan.status = NEEDS_EVIDENCE
            plan.recommended_strategy = (
                plan.strategies[0].title if plan.strategies else None
            )

        plan.metadata = {
            "severity": analysis.severity,
            "framework": analysis.framework,
            "category": analysis.category,
            "strategy_count": len(plan.strategies),
            "requires_approval_steps": sum(
                1
                for strategy in plan.strategies
                for step in strategy.steps
                if step.requires_approval
            ),
            "read_only": True,
        }

        return plan

    # ------------------------------------------------------------------
    # Structured persistence
    # ------------------------------------------------------------------
    @classmethod
    def persist(
        cls,
        plan: DebuggingPlan,
        *,
        user_id: int,
        run_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Optional[int]:
        try:
            from app.models import DebuggingPlanRecord
            from extensions import db

            record = DebuggingPlanRecord(
                user_id=user_id,
                run_id=run_id,
                conversation_id=conversation_id,
                error_type=(plan.error_type or "")[:120],
                error_message=(plan.error_message or "")[:2000],
                reproduction_status=plan.reproduction_status,
                status=plan.status,
                plan=plan.to_dict(),
            )
            db.session.add(record)
            db.session.commit()
            return record.id
        except Exception:
            logger.warning("Could not persist the debugging plan", exc_info=True)
            try:
                from extensions import db

                db.session.rollback()
            except Exception:
                pass
            return None

    @staticmethod
    def load(plan_id: int, user_id: int) -> Optional[Dict[str, Any]]:
        try:
            from app.models import DebuggingPlanRecord

            record = DebuggingPlanRecord.query.filter_by(
                id=plan_id, user_id=user_id
            ).first()
            return record.to_dict() if record is not None else None
        except Exception:
            return None
