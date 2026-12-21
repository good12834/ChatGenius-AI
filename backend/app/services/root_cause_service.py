"""Root-cause analysis engine (evidence-based).

Combines the stack-trace parser (:mod:`error_intelligence`) with the repository
index (:mod:`repository_service`) to classify an error and rank root-cause
hypotheses. Confidence comes from concrete repository evidence:

* the frame's file exists and its function/class is defined there,
* the failing line mentions identifiers from the error message,
* a missing module is named by the error and imported by indexed files,
* cross-file dependents are traced through the import graph.

This stage is strictly read-only: it never modifies files or executes fixes.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.services.error_intelligence import ErrorIntelligence, ParsedError
from app.services.repository_service import RepositoryError, RepositoryService

logger = logging.getLogger(__name__)

MAX_HYPOTHESES = 6
MAX_FRAMES_ANALYZED = 5
MAX_EVIDENCE = 8
MAX_RELATED_FILES = 10

CONFIRMED_THRESHOLD = 0.85
LIKELY_THRESHOLD = 0.55

HIGH_SEVERITY_TYPES = {
    "SyntaxError", "ImportError", "ModuleNotFoundError", "NameError",
    "RecursionError", "MemoryError", "SystemExit", "DatabaseError",
    "OperationalError", "ConnectionError",
}
LOW_SEVERITY_TYPES = {"Warning", "DeprecationWarning", "UserWarning"}

_IGNORED_TOKENS = {
    "error", "undefined", "cannot", "object", "none", "null", "false",
    "true", "with", "from", "that", "this", "have", "been", "reading",
    "properties", "invalid", "expected", "unexpected", "during", "above",
}


def _classify_category(error_type: str, message: str) -> str:
    lowered = f"{error_type} {message}".lower()

    if "modulenotfound" in lowered or "importerror" in lowered:
        return "import_error"
    if "syntaxerror" in lowered:
        return "syntax_error"
    if "keyerror" in lowered:
        return "key_error"
    if "attributeerror" in lowered:
        return "attribute_error"
    if "nameerror" in lowered:
        return "name_error"
    if "typeerror" in lowered:
        return "type_error"
    if "timeout" in lowered or "timed out" in lowered:
        return "timeout"
    if "connection" in lowered or "network" in lowered:
        return "network_error"
    if "database" in lowered or "sql" in lowered or "operationalerror" in lowered:
        return "database_error"
    if "404" in lowered or "werkzeug" in lowered or "http" in lowered:
        return "http_error"
    if "assert" in lowered or "failed" in lowered:
        return "test_failure"
    return "unknown"


def _classify_severity(error_type: str, category: str) -> str:
    base = (error_type or "").split(".")[-1]
    if base in HIGH_SEVERITY_TYPES or category in (
        "import_error", "syntax_error", "database_error"
    ):
        return "high"
    if base in LOW_SEVERITY_TYPES:
        return "low"
    if category in ("http_error", "test_failure", "timeout"):
        return "medium"
    return "medium"


_FRAMEWORK_BY_LANGUAGE = {
    "python": "Python",
    "flask": "Flask",
    "javascript": "JavaScript",
    "react": "React",
    "node": "Node.js",
    "unknown": "Unknown",
}


@dataclass
class RootCauseHypothesis:
    description: str
    category: str = "unknown"
    file: Optional[str] = None
    line: Optional[int] = None
    symbol: Optional[str] = None
    confidence: float = 0.0
    status: str = "speculative"
    evidence: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "description": self.description,
            "category": self.category,
            "file": self.file,
            "line": self.line,
            "symbol": self.symbol,
            "confidence": round(self.confidence, 2),
            "status": self.status,
            "evidence": list(self.evidence[:MAX_EVIDENCE]),
        }


@dataclass
class RootCauseAnalysis:
    error_type: str = ""
    message: str = ""
    framework: str = "Unknown"
    language: str = "unknown"
    severity: str = "medium"
    category: str = "unknown"
    root_causes: List[RootCauseHypothesis] = field(default_factory=list)
    related_files: List[Dict[str, Any]] = field(default_factory=list)
    recommended_next_step: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error_type": self.error_type,
            "message": self.message,
            "framework": self.framework,
            "language": self.language,
            "severity": self.severity,
            "category": self.category,
            "root_causes": [item.to_dict() for item in self.root_causes],
            "related_files": list(self.related_files),
            "recommended_next_step": self.recommended_next_step,
            "metadata": dict(self.metadata),
        }


class RootCauseAnalyzer:
    def __init__(self, repository_root: Optional[str] = None):
        self.repository: Optional[RepositoryService] = None
        if repository_root and os.path.isdir(repository_root):
            try:
                self.repository = RepositoryService(repository_root)
            except RepositoryError:
                self.repository = None

    # ------------------------------------------------------------------
    # Repository correlation
    # ------------------------------------------------------------------
    def _ensure_index(self) -> None:
        if self.repository is not None and not self.repository.files:
            try:
                self.repository.index()
            except Exception:
                logger.warning("Repository indexing failed", exc_info=True)

    def _relative(self, file_name: str) -> Optional[str]:
        if not file_name or self.repository is None:
            return None

        normalized = file_name.replace("\\", "/")
        if os.path.isabs(file_name):
            try:
                resolved = os.path.realpath(file_name)
                if os.path.commonpath(
                    [self.repository.root, resolved]
                ) == self.repository.root:
                    return os.path.relpath(
                        resolved, self.repository.root
                    ).replace("\\", "/")
            except (ValueError, OSError):
                pass

        for candidate in self.repository.files:
            if normalized.endswith(candidate):
                return candidate
        return None

    @staticmethod
    def _find_symbol(content: str, function: str) -> Optional[int]:
        name = (function or "").strip()
        if not name:
            return None
        escaped = re.escape(name)
        patterns = (
            rf"^\s*(?:async\s+)?def\s+{escaped}\b",
            rf"^\s*class\s+{escaped}\b",
            rf"^\s*(?:export\s+)?(?:default\s+)?function\s+{escaped}\b",
            rf"^\s*(?:const|let|var)\s+{escaped}\s*=",
        )
        for number, line in enumerate(content.splitlines(), start=1):
            if any(re.search(pattern, line) for pattern in patterns):
                return number
        return None

    @staticmethod
    def _message_tokens(message: str) -> List[str]:
        return [
            token
            for token in re.findall(r"[A-Za-z_]\w{3,}", message or "")
            if token.lower() not in _IGNORED_TOKENS
        ]

    @staticmethod
    def _status(confidence: float) -> str:
        if confidence >= CONFIRMED_THRESHOLD:
            return "confirmed"
        if confidence >= LIKELY_THRESHOLD:
            return "likely"
        return "speculative"

    # ------------------------------------------------------------------
    # Hypotheses
    # ------------------------------------------------------------------
    def _frame_hypotheses(
        self, parsed: ParsedError, category: str
    ) -> List[RootCauseHypothesis]:
        hypotheses: List[RootCauseHypothesis] = []
        tokens = self._message_tokens(parsed.message)

        for index, frame in enumerate(
            parsed.project_frames[:MAX_FRAMES_ANALYZED]
        ):
            relative = self._relative(frame.file)
            if relative is None:
                hypotheses.append(RootCauseHypothesis(
                    description=(
                        f"Frame {index + 1} points outside the indexed "
                        "repository."
                    ),
                    category=category,
                    file=frame.file,
                    line=frame.line,
                    confidence=0.2,
                    status="speculative",
                    evidence=[
                        f"Stack frame: {frame.file}:{frame.line}"
                    ],
                ))
                continue

            evidence = [
                f"Stack frame {index + 1} is in {relative}:{frame.line} "
                f"({frame.function or 'module'})"
            ]
            confidence = 0.55
            symbol_line = None

            try:
                content = self.repository.read_file(relative)
            except RepositoryError:
                content = ""

            if content:
                symbol_line = self._find_symbol(content, frame.function)
                if symbol_line is not None:
                    evidence.append(
                        f"'{frame.function}' is defined at line {symbol_line}"
                    )
                    confidence += 0.1
                    if frame.line and abs(frame.line - symbol_line) <= 40:
                        confidence += 0.05
                        evidence.append(
                            "The failing line is inside that definition"
                        )

                lines = content.splitlines()
                if frame.line and 0 < frame.line <= len(lines):
                    window = "\n".join(
                        lines[max(0, frame.line - 3): frame.line + 2]
                    )
                    mentioned = [
                        token for token in tokens if token in window
                    ]
                    if mentioned:
                        confidence += 0.15
                        evidence.append(
                            "The failing code mentions: "
                            + ", ".join(mentioned[:3])
                        )

                imported_by = self.repository.files[relative].imported_by
                if imported_by:
                    evidence.append(
                        "Imported by: " + ", ".join(imported_by[:3])
                    )
                    confidence += 0.05

            confidence = min(confidence, 0.95)
            hypotheses.append(RootCauseHypothesis(
                description=(
                    f"The failure originates in {relative}"
                    + (f" ({frame.function})" if frame.function else "")
                    + "."
                ),
                category=category,
                file=relative,
                line=frame.line,
                symbol=frame.function or None,
                confidence=confidence,
                status=self._status(confidence),
                evidence=evidence,
            ))

        return hypotheses

    def _import_hypothesis(
        self, parsed: ParsedError
    ) -> Optional[RootCauseHypothesis]:
        if self.repository is None:
            return None

        match = re.search(
            r"No module named ['\"]([^'\"]+)['\"]", parsed.message or ""
        )
        if not match:
            return None

        missing = match.group(1).split(".")[0]
        importers = [
            item
            for item in self.repository.files.values()
            if any(
                imported.split(".")[0] == missing
                for imported in item.imports
            )
        ]
        present = any(
            os.path.splitext(os.path.basename(path))[0] == missing
            for path in self.repository.files
        )

        evidence = [
            f"The error names the missing module '{missing}'",
            f"{len(importers)} indexed file(s) import it",
        ]
        evidence += [
            f"Imported by {item.path}" for item in importers[:3]
        ]

        if present:
            confidence = 0.5
            description = (
                f"'{missing}' exists in the repository but is not "
                "importable from the failing location (path/package issue)."
            )
        else:
            confidence = 0.9 if importers else 0.7
            description = (
                f"The module '{missing}' is imported but not present in "
                "the repository (missing dependency or wrong environment)."
            )

        return RootCauseHypothesis(
            description=description,
            category="import_error",
            file=importers[0].path if importers else None,
            confidence=confidence,
            status=self._status(confidence),
            evidence=evidence,
        )

    def _test_failure_hypothesis(
        self, parsed: ParsedError
    ) -> Optional[RootCauseHypothesis]:
        lowered = (parsed.raw or "").lower()
        if "assert" not in lowered and "failed" not in lowered:
            return None

        return RootCauseHypothesis(
            description=(
                "A test assertion failed: the observed behaviour does not "
                "match the expected behaviour."
            ),
            category="test_failure",
            confidence=0.4,
            status="speculative",
            evidence=[
                "The error text contains an assertion/failure marker",
                "Reproduce the test before changing code",
            ],
        )

    # ------------------------------------------------------------------
    def analyze(self, error_text: str) -> RootCauseAnalysis:
        parsed = ErrorIntelligence.parse(error_text)
        self._ensure_index()

        category = _classify_category(parsed.error_type, parsed.message)
        severity = _classify_severity(parsed.error_type, category)

        analysis = RootCauseAnalysis(
            error_type=parsed.error_type,
            message=parsed.message,
            framework=_FRAMEWORK_BY_LANGUAGE.get(
                parsed.language, "Unknown"
            ),
            language=parsed.language,
            severity=severity,
            category=category,
        )

        hypotheses: List[RootCauseHypothesis] = []

        import_hypothesis = self._import_hypothesis(parsed)
        if import_hypothesis is not None:
            hypotheses.append(import_hypothesis)

        hypotheses.extend(self._frame_hypotheses(parsed, category))

        test_hypothesis = self._test_failure_hypothesis(parsed)
        if test_hypothesis is not None:
            hypotheses.append(test_hypothesis)

        if not hypotheses:
            hypotheses.append(RootCauseHypothesis(
                description=(
                    f"A {parsed.error_type or 'error'} was raised without a "
                    "frame that matches the indexed repository."
                ),
                category=category,
                confidence=0.2,
                status="speculative",
                evidence=["No project frame correlated with an indexed file."],
            ))

        hypotheses.sort(key=lambda item: (-item.confidence, item.description))
        analysis.root_causes = hypotheses[:MAX_HYPOTHESES]

        # Related files: hypothesis files plus their dependents.
        related: Dict[str, Dict[str, Any]] = {}
        if self.repository is not None:
            for hypothesis in analysis.root_causes:
                if not hypothesis.file:
                    continue
                item = self.repository.files.get(hypothesis.file)
                entry = related.setdefault(hypothesis.file, {
                    "path": hypothesis.file,
                    "matched_hypotheses": 0,
                    "imported_by": list(item.imported_by) if item else [],
                })
                entry["matched_hypotheses"] += 1

                for dependent in (item.imported_by if item else [])[:3]:
                    related.setdefault(dependent, {
                        "path": dependent,
                        "matched_hypotheses": 0,
                        "imported_by": [],
                    })
        analysis.related_files = list(related.values())[:MAX_RELATED_FILES]

        top = analysis.root_causes[0] if analysis.root_causes else None
        if top and top.status in ("confirmed", "likely") and top.file:
            analysis.recommended_next_step = (
                f"Inspect {top.file}"
                + (f":{top.line}" if top.line else "")
                + " and reproduce the failure with a focused test before "
                "changing code."
            )
        else:
            analysis.recommended_next_step = (
                "Collect more evidence: reproduce the error with a minimal "
                "test or add the missing module/configuration."
            )

        analysis.metadata = {
            **parsed.metadata,
            "repository_indexed": bool(
                self.repository and self.repository.files
            ),
            "hypothesis_count": len(analysis.root_causes),
            "confirmed": sum(
                1 for item in analysis.root_causes if item.status == "confirmed"
            ),
            "likely": sum(
                1 for item in analysis.root_causes if item.status == "likely"
            ),
            "speculative": sum(
                1
                for item in analysis.root_causes
                if item.status == "speculative"
            ),
        }
        return analysis
