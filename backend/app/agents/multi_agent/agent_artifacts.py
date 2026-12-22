"""Cross-domain artifact handoff for multi-agent workflows (Phase 12.6).

Artifacts are bounded, JSON-safe records derived from completed agent
results. They are published to the shared blackboard with stable IDs and the
owning user so dependent steps (and persisted run state) can trace which
output came from which agent/step. Agent output is untrusted: artifacts only
carry bounded previews and metadata, never raw provider payloads.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

MAX_ARTIFACTS = 50
MAX_ARTIFACT_SUMMARY_CHARS = 500
MAX_ARTIFACT_COLUMNS = 30
MAX_ARTIFACT_ID_CHARS = 120
MAX_ARTIFACTS_FOR_STEP = 5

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
    if isinstance(data.get("columns"), list):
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
