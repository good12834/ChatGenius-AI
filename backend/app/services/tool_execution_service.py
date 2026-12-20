"""Executes an approved tool and records the outcome in the audit log.

Enforces per-user and per-conversation tool execution limits so a single
conversation or user cannot trigger an unbounded number of tool calls.
"""

import os
from datetime import datetime, timezone

from flask import current_app

from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.tool_execution import ToolExecution
from app.tools.tool_registry import execute_tool

# Maximum number of tool executions a single user may perform in one day.
MAX_USER_TOOL_EXECUTIONS_PER_DAY = int(
    os.getenv("MAX_USER_TOOL_EXECUTIONS_PER_DAY", "100")
)

# Maximum number of tool executions allowed within a single conversation.
MAX_TOOL_EXECUTIONS_PER_CONVERSATION = int(
    os.getenv("MAX_TOOL_EXECUTIONS_PER_CONVERSATION", "20")
)


def _count_user_executions_today(user_id):
    today_start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return (
        db.session.query(ToolExecution)
        .filter_by(user_id=user_id)
        .filter(ToolExecution.created_at >= today_start)
        .count()
    )


def _count_conversation_executions(conversation_id):
    if conversation_id is None:
        return 0
    return (
        db.session.query(ToolExecution)
        .filter_by(conversation_id=conversation_id)
        .count()
    )


class ToolExecutionService:
    @staticmethod
    def execute(user_id, tool_name, arguments, conversation_id=None):
        """Run ``tool_name`` with ``arguments`` and persist an audit record.

        Returns a dict with ``success``, ``execution_id``, ``tool_name`` and
        either ``result`` or ``error``.

        Enforces per-user daily and per-conversation tool execution limits.
        """
        # Enforce per-user daily limit.
        if _count_user_executions_today(user_id) >= MAX_USER_TOOL_EXECUTIONS_PER_DAY:
            current_app.logger.warning(
                "Tool execution limit reached for user %s (daily cap %d)",
                user_id,
                MAX_USER_TOOL_EXECUTIONS_PER_DAY,
            )
            db.session.add(
                AuditLog(
                    user_id=user_id,
                    category="tool",
                    action="tool_execution_limit",
                    status="rate_limited",
                    details={
                        "tool_name": tool_name,
                        "conversation_id": conversation_id,
                        "limit": "user_daily",
                        "max": MAX_USER_TOOL_EXECUTIONS_PER_DAY,
                    },
                )
            )
            db.session.commit()
            return {
                "success": False,
                "execution_id": None,
                "tool_name": tool_name,
                "error": "Daily tool execution limit reached.",
            }

        # Enforce per-conversation limit.
        if (
            conversation_id is not None
            and _count_conversation_executions(conversation_id)
            >= MAX_TOOL_EXECUTIONS_PER_CONVERSATION
        ):
            current_app.logger.warning(
                "Tool execution limit reached for conversation %s (cap %d)",
                conversation_id,
                MAX_TOOL_EXECUTIONS_PER_CONVERSATION,
            )
            db.session.add(
                AuditLog(
                    user_id=user_id,
                    category="tool",
                    action="tool_execution_limit",
                    status="rate_limited",
                    details={
                        "tool_name": tool_name,
                        "conversation_id": conversation_id,
                        "limit": "conversation",
                        "max": MAX_TOOL_EXECUTIONS_PER_CONVERSATION,
                    },
                )
            )
            db.session.commit()
            return {
                "success": False,
                "execution_id": None,
                "tool_name": tool_name,
                "error": "Conversation tool execution limit reached.",
            }

        execution = ToolExecution(
            user_id=user_id,
            conversation_id=conversation_id,
            tool_name=tool_name,
            arguments=arguments,
            status="running",
        )
        db.session.add(execution)
        db.session.commit()

        execution_id = execution.id

        try:
            result = execute_tool(tool_name, arguments)
        except Exception as exc:  # record the failure, never leak internals
            execution = db.session.get(ToolExecution, execution_id)
            execution.status = "failed"
            execution.error_message = str(exc)[:500]
            db.session.commit()

            db.session.add(
                AuditLog(
                    user_id=user_id,
                    category="tool",
                    action="tool_execution",
                    status="failure",
                    details={
                        "tool_name": tool_name,
                        "conversation_id": conversation_id,
                        "execution_id": execution_id,
                        "error": str(exc)[:200],
                    },
                )
            )
            db.session.commit()
            return {
                "success": False,
                "execution_id": execution_id,
                "tool_name": tool_name,
                "error": "Tool execution failed.",
            }

        # Some tools report expected failures by returning
        # {"success": False, "error": ...} instead of raising (e.g. file not
        # found or path outside the uploads directory). Treat those as
        # failures so callers and the audit log agree with the tool.
        if isinstance(result, dict) and result.get("success") is False:
            error_message = str(
                result.get("error") or "Tool execution failed."
            )[:500]
            execution = db.session.get(ToolExecution, execution_id)
            execution.status = "failed"
            execution.error_message = error_message
            execution.result_summary = str(result)[:4000]
            db.session.commit()

            db.session.add(
                AuditLog(
                    user_id=user_id,
                    category="tool",
                    action="tool_execution",
                    status="failure",
                    details={
                        "tool_name": tool_name,
                        "conversation_id": conversation_id,
                        "execution_id": execution_id,
                        "error": error_message[:200],
                    },
                )
            )
            db.session.commit()
            return {
                "success": False,
                "execution_id": execution_id,
                "tool_name": tool_name,
                "error": error_message,
            }

        execution = db.session.get(ToolExecution, execution_id)
        execution.status = "success"
        execution.result_summary = str(result)[:4000]
        db.session.commit()

        db.session.add(
            AuditLog(
                user_id=user_id,
                category="tool",
                action="tool_execution",
                status="success",
                details={
                    "tool_name": tool_name,
                    "conversation_id": conversation_id,
                    "execution_id": execution_id,
                },
            )
        )
        db.session.commit()

        return {
            "success": True,
            "execution_id": execution_id,
            "tool_name": tool_name,
            "result": result,
        }
