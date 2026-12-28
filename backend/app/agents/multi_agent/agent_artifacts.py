"""Cross-domain artifact handoff for multi-agent workflows (Phase 12.6).

Artifacts are bounded, JSON-safe records derived from completed agent
results. They are published to the shared blackboard with stable IDs and the
owning user so dependent steps (and persisted run state) can trace which
output came from which agent/step. Agent output is untrusted: artifacts only
carry bounded previews and metadata, never raw provider payloads.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

MAX_ARTIFACTS = 50
MAX_ARTIFACT_SUMMARY_CHARS = 500
MAX_ARTIFACT_COLUMNS = 30
MAX_ARTIFACT_TOP_VALUES = 5
MAX_ARTIFACT_WARNINGS = 5
MAX_ARTIFACT_CHART_TITLES = 5
MAX_ARTIFACT_ID_CHARS = 120
MAX_ARTIFACTS_FOR_STEP = 5
MAX_ARTIFACT_BRIEF_CHARS = 2500
TABULAR_ANALYSIS_SCHEMA = "tabular_analysis"
TABULAR_ANALYSIS_SCHEMA_VERSION = 1

# Which downstream specialists may consume an artifact kind.
HANDOFF_TARGETS = {
    "tabular_analysis": ("research", "document", "planning", "coding", "browser", "knowledge"),
    "calculation": ("research", "document", "planning", "coding", "browser", "knowledge"),
    "data_result": ("research", "document", "planning", "coding", "browser", "knowledge"),
    "knowledge_findings": ("research", "document", "planning", "coding"),
    "research_findings": ("document", "planning", "coding", "knowledge"),
    "document_analysis": ("research", "planning", "knowledge", "coding"),
    "document_comparison": ("research", "planning", "knowledge", "coding"),
    "entity_extraction": ("research", "planning", "knowledge", "coding"),
    "web_findings": ("research", "document", "planning"),
    "code_result": ("planning", "document", "research"),
    "workflow_plan": ("planning", "document"),
    "memory_context": ("planning", "research", "document"),
    "agent_findings": ("planning", "document", "research"),
}


def artifact_kind_for(agent: str, data: Optional[Dict[str, Any]]) -> str:
    data = data or {}
    agent = str(agent or "").lower()
    if agent == "data":
        if data.get("file_name") or data.get("row_count") is not None:
            return "tabular_analysis"
        if data.get("expression"):
            return "calculation"
        return "data_result"
    if agent == "research":
        return "research_findings"
    if agent == "knowledge":
        return "knowledge_findings"
    if agent == "document":
        if data.get("entities") or data.get("relationships"):
            return "entity_extraction"
        if any(
            key in data
            for key in ("similarities", "differences", "overview")
        ):
            return "document_comparison"
        return "document_analysis"
    if agent == "browser":
        return "web_findings"
    if agent == "coding":
        return "code_result"
    if agent == "planning":
        return "workflow_plan"
    if agent == "memory":
        return "memory_context"
    return "agent_findings"


def handoff_targets_for(kind: str) -> List[str]:
    return list(HANDOFF_TARGETS.get(str(kind), HANDOFF_TARGETS["agent_findings"]))


def artifact_matches_target(artifact: Dict[str, Any], target_agent: str) -> bool:
    target = str(target_agent or "").lower()
    if not target:
        return False
    if target in ("planning", "document"):
        return True
    return target in handoff_targets_for(artifact.get("kind") or "")


def _bounded_text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _bounded_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if abs(value) > 10**12:
        return None
    return value


def _bounded_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if abs(value) > 10**15:
        return None
    if isinstance(value, int):
        return value
    return round(value, 4)


def _bounded_column_profile(column: Any) -> Optional[Dict[str, Any]]:
    """Bounded per-column profile; never includes raw cell rows."""
    if isinstance(column, str):
        name = _bounded_text(column, 80)
        if not name:
            return None
        return {"name": name, "type": "unknown"}
    if not isinstance(column, dict):
        return None

    name = _bounded_text(column.get("name"), 80)
    if not name:
        return None
    profile: Dict[str, Any] = {
        "name": name,
        "type": _bounded_text(column.get("type") or "unknown", 20)
        or "unknown",
    }
    for key in ("non_empty", "missing", "unique"):
        value = _bounded_int(column.get(key))
        if value is not None:
            profile[key] = value

    stats = column.get("stats")
    if isinstance(stats, dict):
        bounded_stats: Dict[str, Any] = {}
        for key in ("count", "min", "max", "mean", "median", "sum", "stdev"):
            if key not in stats:
                continue
            value = (
                _bounded_int(stats[key])
                if key == "count"
                else _bounded_number(stats[key])
            )
            if value is not None:
                bounded_stats[key] = value
        if bounded_stats:
            profile["stats"] = bounded_stats

    top_values = column.get("top_values")
    if isinstance(top_values, (list, tuple)):
        bounded_top = []
        for item in top_values[:MAX_ARTIFACT_TOP_VALUES]:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                label = _bounded_text(item[0], 60)
                count = _bounded_int(item[1])
            elif isinstance(item, dict):
                label = _bounded_text(
                    item.get("value") or item.get("name"), 60
                )
                count = _bounded_int(item.get("count"))
            else:
                continue
            if label and count is not None:
                bounded_top.append([label, count])
        if bounded_top:
            profile["top_values"] = bounded_top

    return profile


def _bounded_cleaning(cleaning: Any) -> Dict[str, Any]:
    if not isinstance(cleaning, dict):
        return {}
    bounded: Dict[str, Any] = {}
    for key in (
        "trimmed_cells",
        "dropped_empty_rows",
        "dropped_duplicate_rows",
        "renamed_headers",
    ):
        value = _bounded_int(cleaning.get(key))
        if value is not None:
            bounded[key] = value
    numeric_columns = cleaning.get("numeric_columns")
    if isinstance(numeric_columns, list):
        bounded["numeric_columns"] = [
            name
            for name in (
                _bounded_text(item, 60)
                for item in numeric_columns[:MAX_ARTIFACT_COLUMNS]
            )
            if name
        ]
    return bounded


def _bounded_chart_metadata(charts: Any) -> List[Dict[str, Any]]:
    if not isinstance(charts, list):
        return []
    metadata = []
    for chart in charts:
        if not isinstance(chart, dict):
            continue
        entry = {
            "title": _bounded_text(
                chart.get("title") or "distribution", 120
            ),
            "kind": _bounded_text(chart.get("kind") or "chart", 30),
            "item_count": (
                len(chart.get("items"))
                if isinstance(chart.get("items"), list)
                else 0
            ),
        }
        metadata.append(entry)
        if len(metadata) >= MAX_ARTIFACT_CHART_TITLES:
            break
    return metadata


def build_tabular_analysis_schema(
    data: Dict[str, Any],
) -> Dict[str, Any]:
    """Versioned structured summary for tabular analysis handoffs."""
    columns = []
    raw_columns = data.get("columns")
    if isinstance(raw_columns, list):
        for column in raw_columns[:MAX_ARTIFACT_COLUMNS]:
            profile = _bounded_column_profile(column)
            if profile is not None:
                columns.append(profile)

    schema: Dict[str, Any] = {
        "schema": TABULAR_ANALYSIS_SCHEMA,
        "schema_version": TABULAR_ANALYSIS_SCHEMA_VERSION,
        "columns": columns,
    }
    cleaning = _bounded_cleaning(data.get("cleaning"))
    if cleaning:
        schema["cleaning"] = cleaning
    warnings = [
        _bounded_text(item, 300)
        for item in (data.get("warnings") or [])[:MAX_ARTIFACT_WARNINGS]
        if isinstance(item, str) and item.strip()
    ] if isinstance(data.get("warnings"), list) else []
    if warnings:
        schema["warnings"] = warnings
    chart_metadata = _bounded_chart_metadata(data.get("charts"))
    if chart_metadata:
        schema["charts"] = chart_metadata
    return schema


def build_artifact(
    *,
    user_id: int,
    task_id: Optional[str],
    step_id: str,
    agent: str,
    result: Any,
) -> Optional[Dict[str, Any]]:
    """Build a bounded artifact record from a successful agent result."""
    if result is None or not getattr(result, "success", False):
        return None
    data = getattr(result, "data", None) or {}
    if not isinstance(data, dict):
        data = {}
    if data.get("validation_issues"):
        return None
    if not (getattr(result, "answer", "") or data):
        return None

    agent = str(agent or getattr(result, "agent", "agent") or "agent")[:60]
    step_id = str(step_id or "")[:40]
    kind = artifact_kind_for(agent, data)
    artifact_id = (
        f"artifact:{str(task_id or 'run')[:40]}:{step_id}:{agent}"
    )[:MAX_ARTIFACT_ID_CHARS]

    summary = str(getattr(result, "answer", "") or "").strip()
    if not summary:
        summary = "; ".join(sorted(str(key) for key in data.keys()))

    artifact: Dict[str, Any] = {
        "artifact_id": artifact_id,
        "kind": kind,
        "source_agent": agent,
        "source_step_id": step_id,
        "owner_user_id": int(user_id) if isinstance(user_id, int) else None,
        "status": "completed",
        "summary": summary[:MAX_ARTIFACT_SUMMARY_CHARS],
        "data_keys": sorted(str(key) for key in data.keys())[:30],
        "handoff_targets": handoff_targets_for(kind),
    }

    # Keep a few structured, non-sensitive metadata fields useful for
    # cross-domain handoff (Excel -> research/document etc.).
    if isinstance(data.get("file_name"), str):
        artifact["file_name"] = data["file_name"][:200]
    if isinstance(data.get("format"), str):
        artifact["format"] = data["format"][:30]
    if isinstance(data.get("row_count"), int):
        artifact["row_count"] = data["row_count"]
    if isinstance(data.get("column_count"), int):
        artifact["column_count"] = data["column_count"]
    if kind == "tabular_analysis":
        artifact.update(build_tabular_analysis_schema(data))
    elif isinstance(data.get("columns"), list):
        artifact["columns"] = [
            str(column)[:80] for column in data["columns"][:MAX_ARTIFACT_COLUMNS]
        ]
    if isinstance(data.get("charts"), list):
        artifact["chart_count"] = len(data["charts"])
    if isinstance(data.get("expression"), str):
        artifact["expression"] = data["expression"][:200]
    if isinstance(data.get("verification_status"), str):
        artifact["verification_status"] = data["verification_status"][:60]
    if isinstance(data.get("grounded"), bool):
        artifact["grounded"] = data["grounded"]
    if isinstance(data.get("sources"), list):
        artifact["source_count"] = len(data["sources"])
    if isinstance(data.get("sources"), list) and data["sources"]:
        artifact["source_titles"] = [
            str(
                source.get("title")
                or source.get("name")
                or source.get("url")
                or "source"
            )[:120]
            for source in data["sources"][:5]
            if isinstance(source, dict)
        ]
    if isinstance(data.get("provider"), str):
        artifact["provider"] = data["provider"][:60]
    if isinstance(data.get("model"), str):
        artifact["model"] = data["model"][:80]
    if isinstance(getattr(result, "tools_used", None), list):
        artifact["tools_used"] = [
            str(tool)[:60] for tool in result.tools_used[:10]
        ]

    return artifact


def tabular_analysis_brief(
    artifact: Dict[str, Any],
    *,
    limit: int = MAX_ARTIFACT_BRIEF_CHARS,
) -> str:
    """Render a bounded structured analysis brief for downstream research."""
    if not isinstance(artifact, dict) or artifact.get("kind") != (
        "tabular_analysis"
    ):
        return ""
    limit = max(200, min(int(limit or MAX_ARTIFACT_BRIEF_CHARS), MAX_ARTIFACT_BRIEF_CHARS))

    lines = [
        "kind=tabular_analysis "
        f"schema_version={artifact.get('schema_version', 1)}"
    ]
    facts = []
    if artifact.get("file_name"):
        facts.append(f"file={_bounded_text(artifact['file_name'], 200)}")
    if artifact.get("format"):
        facts.append(f"format={_bounded_text(artifact['format'], 30)}")
    if artifact.get("row_count") is not None:
        facts.append(f"rows={artifact['row_count']}")
    if artifact.get("column_count") is not None:
        facts.append(f"columns={artifact['column_count']}")
    if facts:
        lines.append("Dataset: " + ", ".join(facts))

    columns = artifact.get("columns")
    if isinstance(columns, list) and columns:
        lines.append("Columns:")
        for column in columns[:MAX_ARTIFACT_COLUMNS]:
            if not isinstance(column, dict):
                continue
            parts = [
                f"{_bounded_text(column.get('name') or '?', 80)} "
                f"({_bounded_text(column.get('type') or 'unknown', 20)})"
            ]
            stats = column.get("stats")
            if isinstance(stats, dict) and stats:
                stat_parts = []
                for key in (
                    "count",
                    "mean",
                    "median",
                    "min",
                    "max",
                    "sum",
                    "stdev",
                ):
                    if key in stats and stats[key] is not None:
                        stat_parts.append(f"{key}={stats[key]}")
                if stat_parts:
                    parts.append(", ".join(stat_parts))
            counts = []
            for key in ("non_empty", "missing", "unique"):
                if column.get(key) is not None:
                    counts.append(f"{key}={column[key]}")
            if counts:
                parts.append(" ".join(counts))
            top_values = column.get("top_values")
            if isinstance(top_values, list) and top_values:
                top_parts = []
                for item in top_values[:MAX_ARTIFACT_TOP_VALUES]:
                    if isinstance(item, (list, tuple)) and len(item) >= 2:
                        top_parts.append(f"{item[0]} ({item[1]})")
                if top_parts:
                    parts.append("top=" + ", ".join(top_parts))
            lines.append("- " + ": ".join(parts))

    cleaning = artifact.get("cleaning")
    if isinstance(cleaning, dict) and cleaning:
        clean_parts = []
        for key in (
            "trimmed_cells",
            "dropped_empty_rows",
            "dropped_duplicate_rows",
            "renamed_headers",
        ):
            if key in cleaning:
                clean_parts.append(f"{key}={cleaning[key]}")
        numeric_columns = cleaning.get("numeric_columns")
        if isinstance(numeric_columns, list) and numeric_columns:
            clean_parts.append(
                "numeric_columns=" + ", ".join(
                    _bounded_text(name, 60) for name in numeric_columns[:10]
                )
            )
        if clean_parts:
            lines.append("Cleaning: " + ", ".join(clean_parts))

    warnings = artifact.get("warnings")
    if isinstance(warnings, list) and warnings:
        lines.append(
            "Warnings: "
            + "; ".join(
                _bounded_text(item, 300)
                for item in warnings[:MAX_ARTIFACT_WARNINGS]
                if isinstance(item, str) and item.strip()
            )
        )

    charts = artifact.get("charts")
    if isinstance(charts, list) and charts:
        chart_parts = []
        for chart in charts[:MAX_ARTIFACT_CHART_TITLES]:
            if not isinstance(chart, dict):
                continue
            title = _bounded_text(
                chart.get("title") or "distribution", 120
            )
            kind = _bounded_text(chart.get("kind") or "chart", 30)
            chart_parts.append(f"{title} [{kind}]")
        if chart_parts:
            lines.append("Charts: " + ", ".join(chart_parts))

    text = "\n".join(lines)
    if len(text) > limit:
        suffix = "\n[brief truncated]"
        text = text[: max(0, limit - len(suffix))].rstrip() + suffix
        text = text[:limit]
    return text


def analysis_brief_for_artifacts(
    artifacts: Optional[List[Dict[str, Any]]],
) -> str:
    """Combine bounded tabular analysis briefs for a downstream step."""
    if not isinstance(artifacts, list) or not artifacts:
        return ""
    tabular = [
        artifact
        for artifact in artifacts
        if isinstance(artifact, dict)
        and artifact.get("kind") == "tabular_analysis"
    ]
    if not tabular:
        return ""
    selected = tabular[:3]
    per_limit = max(300, MAX_ARTIFACT_BRIEF_CHARS // len(selected))
    parts = [
        tabular_analysis_brief(artifact, limit=per_limit)
        for artifact in selected
    ]
    text = "\n\n".join(part for part in parts if part)
    if len(text) > MAX_ARTIFACT_BRIEF_CHARS:
        suffix = "\n[brief truncated]"
        text = (
            text[: max(0, MAX_ARTIFACT_BRIEF_CHARS - len(suffix))].rstrip()
            + suffix
        )
    return text


def tabular_source_agents(artifacts: List[Dict[str, Any]]) -> set:
    """Agents whose prior answer is already represented by a tabular brief."""
    return {
        str(artifact.get("source_agent") or "")
        for artifact in artifacts or []
        if isinstance(artifact, dict)
        and artifact.get("kind") == "tabular_analysis"
        and artifact.get("source_agent")
    }


def publish_artifact(context: Any, artifact: Dict[str, Any]) -> None:
    """Publish an artifact to the shared blackboard (bounded + versioned)."""
    artifact_id = artifact.get("artifact_id") or ""
    context.upsert_shared(
        "artifacts",
        artifact,
        id_field="artifact_id",
        limit=MAX_ARTIFACTS,
    )
    if artifact_id:
        context.publish_versioned(
            f"artifact:{artifact_id}",
            artifact,
            source=str(artifact.get("source_agent") or ""),
        )


def artifacts_for_step(
    artifacts: Any,
    step: Any,
) -> List[Dict[str, Any]]:
    """Select artifacts produced by the step's dependencies."""
    if not isinstance(artifacts, list):
        return []
    depends_on = set(getattr(step, "depends_on", None) or [])
    agent = str(getattr(step, "agent", "") or "")
    allow_all = bool(
        getattr(step, "allow_failed_dependencies", False)
        and agent in ("planning", "document")
    )
    selected: List[Dict[str, Any]] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        source_step = artifact.get("source_step_id")
        if source_step not in depends_on and not allow_all:
            continue
        if source_step == getattr(step, "step_id", None):
            continue
        if not artifact_matches_target(artifact, agent) and not allow_all:
            continue
        selected.append(artifact)
    return selected[-MAX_ARTIFACTS_FOR_STEP:]


def artifact_prompt_text(artifacts: List[Dict[str, Any]]) -> str:
    lines = []
    for artifact in artifacts[:MAX_ARTIFACTS_FOR_STEP]:
        details = []
        if artifact.get("file_name"):
            details.append(f"file={artifact['file_name']}")
        if artifact.get("row_count") is not None:
            details.append(f"rows={artifact['row_count']}")
        if artifact.get("verification_status"):
            details.append(
                f"verification={artifact['verification_status']}"
            )
        detail_text = f" ({', '.join(details)})" if details else ""
        lines.append(
            f"- [{artifact.get('artifact_id')}] "
            f"kind={artifact.get('kind')} "
            f"source={artifact.get('source_agent')} "
            f"step={artifact.get('source_step_id')}{detail_text}: "
            f"{str(artifact.get('summary') or '')[:300]}"
        )
    return "\n".join(lines)


def artifact_metadata(artifacts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    compact = []
    for artifact in artifacts[:MAX_ARTIFACTS_FOR_STEP]:
        compact.append({
            "artifact_id": artifact.get("artifact_id"),
            "kind": artifact.get("kind"),
            "source_agent": artifact.get("source_agent"),
            "source_step_id": artifact.get("source_step_id"),
            "summary": str(artifact.get("summary") or "")[:200],
            "file_name": artifact.get("file_name"),
            "row_count": artifact.get("row_count"),
            "verification_status": artifact.get("verification_status"),
        })
    return compact


def build_handoffs(
    artifacts: List[Dict[str, Any]],
    steps: List[Any],
) -> List[Dict[str, Any]]:
    """Record which dependent steps can consume each artifact."""
    handoffs: List[Dict[str, Any]] = []
    seen = set()
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        source_step = artifact.get("source_step_id")
        for step in steps:
            depends_on = list(getattr(step, "depends_on", None) or [])
            if source_step not in depends_on:
                continue
            target = getattr(step, "agent", "")
            if not artifact_matches_target(artifact, target):
                continue
            key = (
                artifact.get("artifact_id"),
                getattr(step, "step_id", ""),
            )
            if key in seen:
                continue
            seen.add(key)
            handoffs.append({
                "artifact_id": artifact.get("artifact_id"),
                "kind": artifact.get("kind"),
                "source_agent": artifact.get("source_agent"),
                "source_step_id": source_step,
                "target_agent": target,
                "target_step_id": getattr(step, "step_id", ""),
            })
    return handoffs


def build_workflow_state(
    steps: List[Any],
    artifacts: List[Dict[str, Any]],
    handoffs: List[Dict[str, Any]],
    coordination: Optional[Dict[str, Any]] = None,
    *,
    status: str = "running",
    verification: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Bounded end-to-end workflow progress/dependency state."""
    step_entries = []
    counts = {
        "completed": 0,
        "failed": 0,
        "skipped": 0,
        "running": 0,
        "pending": 0,
    }
    for step in steps:
        status_value = str(getattr(step, "status", "pending") or "pending")
        counts[status_value] = counts.get(status_value, 0) + 1
        step_entries.append({
            "step_id": getattr(step, "step_id", ""),
            "agent": getattr(step, "agent", ""),
            "task": str(getattr(step, "task", "") or "")[:300],
            "status": status_value,
            "attempts": int(getattr(step, "attempts", 0) or 0),
            "duration_ms": int(getattr(step, "duration_ms", 0) or 0),
            "error": (
                str(step.error)[:300] if getattr(step, "error", None) else None
            ),
            "depends_on": list(getattr(step, "depends_on", None) or []),
            "requires_approval": bool(
                getattr(step, "requires_approval", False)
            ),
            "delegated_by": getattr(step, "delegated_by", None),
            "artifact_inputs": list(
                getattr(step, "artifact_inputs", None) or []
            ),
            "artifact_outputs": list(
                getattr(step, "artifact_outputs", None) or []
            ),
        })

    total = len(step_entries)
    completed = counts.get("completed", 0)
    progress = int(round((completed / total) * 100)) if total else 0
    coordination = coordination or {}
    conflicts = coordination.get("conflicts") or []
    decisions = coordination.get("decisions") or []

    return {
        "status": status,
        "total_steps": total,
        "completed": completed,
        "failed": counts.get("failed", 0),
        "skipped": counts.get("skipped", 0),
        "running": counts.get("running", 0),
        "pending": counts.get("pending", 0),
        "progress": progress,
        "steps": step_entries,
        "dependencies": {
            entry["step_id"]: entry["depends_on"]
            for entry in step_entries
        },
        "artifacts": [
            {
                "artifact_id": item.get("artifact_id"),
                "kind": item.get("kind"),
                "source_agent": item.get("source_agent"),
                "source_step_id": item.get("source_step_id"),
                "owner_user_id": item.get("owner_user_id"),
            }
            for item in artifacts[:MAX_ARTIFACTS]
            if isinstance(item, dict)
        ],
        "artifact_handoffs": list(handoffs[:100]),
        "conflicts": [
            {
                "agents": item.get("agents"),
                "resolution": item.get("resolution"),
                "evidence_agent": item.get("evidence_agent"),
            }
            for item in conflicts[:10]
            if isinstance(item, dict)
        ],
        "verification_requests": [
            item
            for item in decisions
            if isinstance(item, dict)
            and item.get("action")
            in ("request_evidence", "skip_evidence")
        ][:20],
        "recovery_decisions": [
            item
            for item in decisions
            if isinstance(item, dict)
            and item.get("action")
            in (
                "retry",
                "circuit_break",
                "delegate",
                "reject_delegation",
                "request_evidence",
                "skip_evidence",
                "stop",
            )
        ][:50],
        "verification": dict(verification or {}),
    }


def compact_workflow_state(
    steps: List[Any],
    artifacts: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Small shared-state snapshot (stays below the blackboard value cap)."""
    counts: Dict[str, int] = {}
    step_map: Dict[str, Dict[str, Any]] = {}
    active_agents: List[str] = []
    for step in steps:
        status = str(getattr(step, "status", "pending") or "pending")
        counts[status] = counts.get(status, 0) + 1
        if status == "running":
            active_agents.append(getattr(step, "agent", ""))
        step_map[getattr(step, "step_id", "")] = {
            "agent": getattr(step, "agent", ""),
            "status": status,
            "depends_on": list(getattr(step, "depends_on", None) or []),
        }
    total = len(steps)
    completed = counts.get("completed", 0)
    return {
        "status": (
            "running"
            if counts.get("running") or counts.get("pending")
            else "finished"
        ),
        "total_steps": total,
        "completed": completed,
        "failed": counts.get("failed", 0),
        "skipped": counts.get("skipped", 0),
        "running": counts.get("running", 0),
        "pending": counts.get("pending", 0),
        "progress": int(round((completed / total) * 100)) if total else 0,
        "active_agents": active_agents,
        "steps": step_map,
        "artifact_ids": [
            item.get("artifact_id")
            for item in artifacts[-10:]
            if isinstance(item, dict)
        ],
    }
