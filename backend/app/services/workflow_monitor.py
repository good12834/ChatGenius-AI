"""Live in-process monitoring for multi-agent workflow runs (Phase 12.6).

Sessions are scoped to a user and task ID, bounded, and hold only safe event
payloads emitted by the supervisor. Persisted run state remains the source
of truth after a run finishes; this registry bridges the gap while the
synchronous ``/api/agents/chat`` request is still executing.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional

MAX_SESSIONS = 200
MAX_EVENTS_PER_SESSION = 200
SESSION_TTL_SECONDS = 3600


class WorkflowLiveMonitor:
    _lock = threading.RLock()
    _sessions: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def _prune_locked(cls, now: float) -> None:
        expired = [
            task_id
            for task_id, session in cls._sessions.items()
            if now - float(session.get("updated_at") or now)
            > SESSION_TTL_SECONDS
        ]
        for task_id in expired:
            cls._sessions.pop(task_id, None)
        while len(cls._sessions) >= MAX_SESSIONS:
            oldest = min(
                cls._sessions,
                key=lambda key: cls._sessions[key].get("updated_at") or 0,
            )
            cls._sessions.pop(oldest, None)

    @classmethod
    def start(
        cls,
        *,
        user_id: int,
        task_id: str,
        run_id: Optional[int] = None,
        message: str = "",
    ) -> Dict[str, Any]:
        now = time.time()
        task_id = str(task_id)
        session = {
            "user_id": int(user_id),
            "task_id": task_id,
            "run_id": run_id,
            "message": (message or "")[:300],
            "status": "running",
            "started_at": now,
            "updated_at": now,
            "events": [],
            "active_agents": {},
            "steps": {},
            "plan": None,
            "verification_requests": [],
            "conflicts": [],
            "artifacts": [],
            "decisions": [],
        }
        with cls._lock:
            cls._prune_locked(now)
            cls._sessions[task_id] = session
        return cls.snapshot(task_id, user_id=user_id) or {}

    @classmethod
    def record(
        cls, task_id: str, event: str, payload: Optional[Dict[str, Any]] = None
    ) -> None:
        task_id = str(task_id)
        payload = payload if isinstance(payload, dict) else {}
        with cls._lock:
            session = cls._sessions.get(task_id)
            if session is None:
                return
            now = time.time()
            session["updated_at"] = now
            entry = {
                **payload,
                "event": str(event),
                "elapsed_ms": max(
                    0,
                    int((now - float(session["started_at"])) * 1000),
                ),
            }
            events = session["events"]
            events.append(entry)
            if len(events) > MAX_EVENTS_PER_SESSION:
                del events[:-MAX_EVENTS_PER_SESSION]

            step_id = payload.get("step_id")
            agent = payload.get("agent") or payload.get("source_agent")

            if event in ("multi_agent_plan", "multi_agent_replan"):
                for step in payload.get("steps") or []:
                    if not isinstance(step, dict):
                        continue
                    key = str(step.get("step_id") or "")
                    if key:
                        session["steps"][key] = {
                            "step_id": key,
                            "agent": step.get("agent"),
                            "task": step.get("task"),
                            "status": step.get("status") or "pending",
                            "depends_on": list(step.get("depends_on") or []),
                            "requires_approval": bool(
                                step.get("requires_approval")
                            ),
                            "attempts": step.get("attempts") or 0,
                        }
                if payload.get("round") == 1 or session.get("plan") is None:
                    session["plan"] = payload.get("steps") or []
            elif event == "agent_started":
                if agent:
                    session["active_agents"][str(agent)] = {
                        "agent": agent,
                        "step_id": step_id,
                        "task": payload.get("task"),
                        "requires_approval": bool(
                            payload.get("requires_approval")
                        ),
                    }
                if step_id in session["steps"]:
                    session["steps"][step_id]["status"] = "running"
            elif event in ("agent_completed", "agent_failed"):
                if agent:
                    active = session["active_agents"].get(str(agent))
                    if (
                        active is None
                        or not step_id
                        or active.get("step_id") == step_id
                    ):
                        session["active_agents"].pop(str(agent), None)
                if step_id in session["steps"]:
                    step = session["steps"][step_id]
                    step["status"] = (
                        "completed" if event == "agent_completed" else "failed"
                    )
                    step["error"] = payload.get("error")
                    step["duration_ms"] = payload.get("duration_ms")
                    step["attempts"] = payload.get("attempts") or step.get(
                        "attempts"
                    )
            elif event == "agent_skipped":
                if agent:
                    active = session["active_agents"].get(str(agent))
                    if (
                        active is None
                        or not step_id
                        or active.get("step_id") == step_id
                    ):
                        session["active_agents"].pop(str(agent), None)
                if step_id in session["steps"]:
                    step = session["steps"][step_id]
                    step["status"] = "skipped"
                    step["error"] = payload.get("reason")
            elif event == "agent_retry":
                session["decisions"].append({
                    "action": "retry",
                    "agent": agent,
                    "step_id": step_id,
                    "attempt": payload.get("attempt"),
                    "error": payload.get("error"),
                    "elapsed_ms": entry["elapsed_ms"],
                })
            elif event in ("agent_delegated", "agent_delegation_rejected"):
                session["decisions"].append({
                    "action": (
                        "delegate"
                        if event == "agent_delegated"
                        else "reject_delegation"
                    ),
                    "source_agent": payload.get("source_agent"),
                    "target_agent": payload.get("target_agent"),
                    "reason": payload.get("reason") or payload.get("task"),
                    "elapsed_ms": entry["elapsed_ms"],
                })
            elif event == "agent_conflict_detected":
                session["conflicts"].append({
                    "agents": list(payload.get("agents") or []),
                    "left": str(payload.get("left") or "")[:300],
                    "right": str(payload.get("right") or "")[:300],
                })
            elif event in (
                "agent_evidence_requested",
                "agent_conflict_flagged",
            ):
                session["verification_requests"].append({
                    "event": event,
                    "agent": payload.get("agent"),
                    "step_id": step_id,
                    "agents": list(payload.get("agents") or []),
                    "reason": payload.get("reason"),
                    "elapsed_ms": entry["elapsed_ms"],
                })
            elif event == "artifact_published":
                session["artifacts"].append({
                    "artifact_id": payload.get("artifact_id"),
                    "kind": payload.get("kind"),
                    "source_agent": payload.get("source_agent"),
                    "source_step_id": step_id,
                    "owner_user_id": payload.get("owner_user_id"),
                    "elapsed_ms": entry["elapsed_ms"],
                })
            elif event == "workflow_approval_required":
                session["decisions"].append({
                    "action": "approval_required",
                    "agent": agent,
                    "step_id": step_id,
                    "task": payload.get("task"),
                    "elapsed_ms": entry["elapsed_ms"],
                })
            elif event == "workflow_progress":
                if "active_agents" in payload:
                    # Keep active_agents authoritative via start/complete
                    # events; progress is informational only.
                    pass
            if event == "supervisor_completed":
                session["conflicts_count"] = payload.get("conflicts")

    @classmethod
    def finish(
        cls,
        task_id: str,
        status: str,
        *,
        result_summary: Optional[Dict[str, Any]] = None,
    ) -> None:
        task_id = str(task_id)
        with cls._lock:
            session = cls._sessions.get(task_id)
            if session is None:
                return
            session["status"] = str(status or "completed")
            session["updated_at"] = time.time()
            session["active_agents"] = {}
            if isinstance(result_summary, dict):
                session["result_summary"] = {
                    key: result_summary.get(key)
                    for key in (
                        "completeness",
                        "agents",
                        "run_id",
                        "conflicts",
                        "answer_preview",
                    )
                    if key in result_summary
                }

    @classmethod
    def snapshot(
        cls, task_id: str, *, user_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        task_id = str(task_id)
        with cls._lock:
            session = cls._sessions.get(task_id)
            if session is None:
                return None
            if user_id is not None and session.get("user_id") != int(user_id):
                return None
            steps = list(session.get("steps", {}).values())
            payload = {
                "task_id": session["task_id"],
                "run_id": session.get("run_id"),
                "status": session.get("status"),
                "message": session.get("message"),
                "started_at": session.get("started_at"),
                "updated_at": session.get("updated_at"),
                "events": [dict(item) for item in session.get("events", [])],
                "active_agents": list(
                    session.get("active_agents", {}).values()
                ),
                "steps": [dict(item) for item in steps],
                "plan": session.get("plan"),
                "verification_requests": [
                    dict(item)
                    for item in session.get("verification_requests", [])
                ],
                "conflicts": [
                    dict(item) for item in session.get("conflicts", [])
                ],
                "artifacts": [
                    dict(item) for item in session.get("artifacts", [])
                ],
                "decisions": [
                    dict(item) for item in session.get("decisions", [])
                ],
            }
            if session.get("conflicts_count") is not None:
                payload["conflicts_count"] = session["conflicts_count"]
            if session.get("result_summary") is not None:
                payload["result_summary"] = dict(session["result_summary"])
            return payload

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._sessions.clear()
