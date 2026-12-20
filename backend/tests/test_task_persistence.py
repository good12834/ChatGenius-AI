"""Tests for Agent Core task persistence and checkpoint recovery."""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from flask_jwt_extended import create_access_token  # noqa: E402

from app import create_app  # noqa: E402
from app.agents.contracts import (  # noqa: E402
    ExecutionPlan,
    PlanStep,
    Reflection,
    StepOutcome,
)
from app.agents.execution_loop import (  # noqa: E402
    AgentExecutionLoop,
    ExecutionLoopConfig,
    LoopIteration,
    LoopStatus,
)
from app.agents.executor import PlanExecutor  # noqa: E402
from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.agents.provider_runtime import RouteDecision  # noqa: E402
from app.agents.task_persistence import (  # noqa: E402
    RECOVERABLE_TASK_STATUSES,
    TASK_AWAITING_ANSWER,
    TASK_CANCELLED,
    TASK_COMPLETED,
    TASK_FAILED,
    TASK_INTERRUPTED,
    TASK_RUNNING,
    TaskPersistence,
    iteration_from_dict,
    json_safe,
    loop_status_to_task_status,
    outcome_from_dict,
    outcome_to_dict,
    plan_from_dict,
    plan_to_dict,
    reflection_from_dict,
)
from app.extensions import db  # noqa: E402
from app.models import (  # noqa: E402
    AgentCheckpoint,
    AgentTask,
    Conversation,
    Message,
    ToolExecution,
    User,
)


class Crash(BaseException):
    """Simulates a hard process interruption (not caught by ``except Exception``)."""


class FakeToolService:
    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [])
        self.calls = []

    def execute(
        self, *, user_id, tool_name, arguments, conversation_id=None
    ):
        self.calls.append(
            {
                "user_id": user_id,
                "tool_name": tool_name,
                "arguments": arguments,
                "conversation_id": conversation_id,
            }
        )
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if callable(outcome):
                outcome = outcome(tool_name, arguments)
        else:
            outcome = {"success": True, "result": {"result": 42}}
        return {"execution_id": len(self.calls), **outcome}


class FakeRuntime:
    def __init__(self, *, answers=None):
        self.answers = list(answers or ["The result is ready."])

    def resolve_route(self, message, requested_model="agent"):
        return RouteDecision(
            mode="local",
            provider="ollama",
            model_name="fake-local-model",
            classification={
                "intent": "local",
                "provider": "ollama",
                "web_search": False,
                "research": False,
                "reason": "Fake runtime.",
            },
            model_override=None,
        )

    def generate_answer(
        self,
        prompt,
        *,
        mode="local",
        context=None,
        model_override=None,
    ):
        answer = self.answers.pop(0) if self.answers else "Final answer."
        return {
            "answer": answer,
            "provider": "ollama",
            "model": "fake-local-model",
            "sources": [],
            "grounded": False,
            "classification": {"intent": "agent", "provider": "ollama"},
        }

    def generate_messages(self, messages, *, provider, model=None):
        return {
            "content": "Direct answer.",
            "provider": provider,
            "model": model or "fake-local-model",
        }

    def stream_messages(self, messages, *, provider, model=None):
        yield "Direct answer."


class CrashingAnswerRuntime(FakeRuntime):
    def generate_answer(self, *args, **kwargs):
        raise Crash("provider interruption")


def _step(step_id, tool, arguments, **kwargs):
    return PlanStep(
        id=step_id,
        tool=tool,
        arguments=arguments,
        description=kwargs.get("description", ""),
        optional=kwargs.get("optional", False),
        depends_on=list(kwargs.get("depends_on") or []),
        max_retries=kwargs.get("max_retries", 0),
    )


def _plan(*steps, plan_id="plan_test", intent="multi_step"):
    return ExecutionPlan(
        plan_id=plan_id,
        intent=intent,
        reasoning="test plan",
        source="rule",
        steps=list(steps),
    )


class SerializationTests(unittest.TestCase):
    def test_plan_outcome_and_reflection_round_trip(self):
        plan = _plan(
            _step(
                "s1",
                "calculator",
                {"expression": "2 + 2"},
                description="calculate",
            ),
            _step(
                "s2",
                "calculator",
                {"expression": "{{step_1.result.result}} * 3"},
                depends_on=["s1"],
                optional=True,
                max_retries=1,
            ),
            plan_id="plan_round",
            intent="math",
        )
        restored_plan = plan_from_dict(plan_to_dict(plan))
        self.assertEqual(restored_plan.plan_id, "plan_round")
        self.assertEqual(restored_plan.intent, "math")
        self.assertEqual(len(restored_plan.steps), 2)
        self.assertEqual(restored_plan.steps[1].depends_on, ["s1"])
        self.assertTrue(restored_plan.steps[1].optional)
        self.assertEqual(restored_plan.steps[1].max_retries, 1)
        self.assertEqual(plan_from_dict(None).steps, [])

        outcome = StepOutcome(
            step=plan.steps[1],
            status="success",
            execution_id=7,
            result={"result": 12},
            duration_ms=15,
            resolved_arguments={"expression": "4 * 3"},
            chain={"reference_count": 1},
        )
        restored_outcome = outcome_from_dict(outcome_to_dict(outcome))
        self.assertEqual(restored_outcome.status, "success")
        self.assertEqual(restored_outcome.execution_id, 7)
        self.assertEqual(restored_outcome.result, {"result": 12})
        self.assertEqual(
            restored_outcome.resolved_arguments, {"expression": "4 * 3"}
        )
        self.assertEqual(restored_outcome.chain, {"reference_count": 1})
        self.assertEqual(
            restored_outcome.step.arguments,
            {"expression": "{{step_1.result.result}} * 3"},
        )

        reflection = Reflection(verdict="complete", reason="all done")
        self.assertEqual(
            reflection_from_dict(reflection.to_dict()).verdict, "complete"
        )
        iteration = LoopIteration(
            iteration_id="it1",
            iteration=1,
            plan_id="plan_round",
            outcomes=[outcome],
            reflection=reflection,
            action="complete",
            status="completed",
        )
        restored_iteration = iteration_from_dict(iteration.to_dict())
        self.assertEqual(restored_iteration.iteration, 1)
        self.assertEqual(len(restored_iteration.outcomes), 1)
        self.assertEqual(restored_iteration.reflection.verdict, "complete")

    def test_json_safe_and_status_mapping(self):
        moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        safe = json_safe(
            {
                "when": moment,
                "raw": b"abc",
                "values": (1, 2),
                "status": LoopStatus.COMPLETED,
            }
        )
        self.assertEqual(safe["when"], moment.isoformat())
        self.assertEqual(safe["raw"], "abc")
        self.assertEqual(safe["values"], [1, 2])
        self.assertEqual(safe["status"], "completed")
        json.dumps(safe)

        self.assertEqual(
            loop_status_to_task_status(LoopStatus.COMPLETED),
            TASK_COMPLETED,
        )
        self.assertEqual(
            loop_status_to_task_status(
                LoopStatus.COMPLETED, managed_by_orchestrator=True
            ),
            TASK_AWAITING_ANSWER,
        )
        self.assertEqual(
            loop_status_to_task_status(LoopStatus.MAX_TOOL_CALLS),
            TASK_INTERRUPTED,
        )
        self.assertEqual(
            loop_status_to_task_status(LoopStatus.ABORTED),
            TASK_FAILED,
        )
        self.assertEqual(
            loop_status_to_task_status(LoopStatus.CANCELLED),
            TASK_CANCELLED,
        )


class PersistenceAppTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            UPLOAD_FOLDER=self.temp_dir.name,
            GEMINI_ENABLED=False,
            OLLAMA_ENABLED=True,
            AGENT_TASK_PERSISTENCE_ENABLED=True,
            AGENT_CHECKPOINT_RECOVERY_ENABLED=True,
            AGENT_TASK_MAX_CHECKPOINTS=100,
            AGENT_TASK_STALE_SECONDS=300,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        self.other_user = User(
            name="bob",
            email="bob@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add_all([self.user, self.other_user])
        db.session.commit()

        self.conversation = Conversation(
            user_id=self.user.id,
            title="Persistence Test",
            memory_enabled=True,
        )
        db.session.add(self.conversation)
        db.session.commit()

        self.token = create_access_token(identity=str(self.user.id))
        self.other_token = create_access_token(
            identity=str(self.other_user.id)
        )
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def _auth_headers(self, token=None):
        return {"Authorization": f"Bearer {token or self.token}"}


class TaskPersistenceUnitTests(PersistenceAppTestCase):
    def test_task_and_checkpoint_crud_with_counters(self):
        plan = _plan(
            _step("s1", "calculator", {"expression": "1 + 1"}),
            _step("s2", "calculator", {"expression": "2 + 2"}),
            plan_id="plan_counter",
        )
        task = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="calculate",
            plan=plan,
            details={"route": {"mode": "local"}},
        )
        self.assertIsNotNone(task)
        self.assertEqual(task.status, TASK_RUNNING)
        self.assertEqual(task.current_plan_id, "plan_counter")
        self.assertEqual(task.step_count, 2)

        updated = TaskPersistence.update_task(
            task,
            details={"intent": "math"},
            error_message="warning",
        )
        self.assertEqual(updated.details["route"], {"mode": "local"})
        self.assertEqual(updated.details["intent"], "math")
        self.assertEqual(updated.error_message, "warning")

        state = {
            "loop_id": "loop_counter",
            "task_id": task.id,
            "current_plan": plan_to_dict(plan),
            "iterations": [{"iteration": 1}, {"iteration": 2}],
            "outcomes": [{"status": "success"}],
            "tool_calls_used": 2,
            "replans": 1,
        }
        checkpoint = TaskPersistence.save_checkpoint(
            task,
            state,
            phase="step_completed",
            status=TASK_RUNNING,
            step_id="s1",
            summary="step s1 done",
        )
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint.sequence, 1)
        self.assertEqual(task.checkpoint_count, 1)
        self.assertEqual(task.loop_id, "loop_counter")
        self.assertEqual(task.iteration_count, 2)
        self.assertEqual(task.tool_call_count, 2)
        self.assertEqual(task.replan_count, 1)
        self.assertEqual(TaskPersistence.latest_checkpoint(task).phase, "step_completed")
        self.assertEqual(TaskPersistence.latest_state(task)["loop_id"], "loop_counter")

        listed = TaskPersistence.list_checkpoints(
            task, ascending=True, include_state=False
        )
        self.assertEqual(len(listed), 1)
        self.assertNotIn("state", listed[0])
        with_state = TaskPersistence.list_checkpoints(
            task, ascending=True, include_state=True
        )
        self.assertIn("current_plan", with_state[0]["state"])

        by_loop = TaskPersistence.get_task_by_loop_id(
            "loop_counter", user_id=self.user.id
        )
        self.assertEqual(by_loop.id, task.id)
        self.assertIsNone(
            TaskPersistence.get_task_by_loop_id(
                "loop_counter", user_id=self.other_user.id
            )
        )
        tasks = TaskPersistence.list_tasks(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            status=TASK_RUNNING,
            limit=10,
        )
        self.assertEqual([item.id for item in tasks], [task.id])
        self.assertEqual(
            TaskPersistence.list_tasks(
                user_id=self.user.id, recoverable_only=True
            ),
            [task],
        )

    def test_checkpoint_history_is_bounded(self):
        self.app.config["AGENT_TASK_MAX_CHECKPOINTS"] = 3
        task = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="bounded",
            status=TASK_RUNNING,
        )
        plan = _plan(_step("s1", "calculator", {"expression": "1 + 1"}))
        for index in range(1, 6):
            TaskPersistence.save_checkpoint(
                task,
                {
                    "loop_id": "loop_bounded",
                    "current_plan": plan_to_dict(plan),
                    "iterations": [],
                    "outcomes": [],
                    "counter": index,
                },
                phase="step_completed",
                status=TASK_RUNNING,
                step_id="s1",
            )
        checkpoints = TaskPersistence.list_checkpoints(task)
        self.assertEqual([item["sequence"] for item in checkpoints], [3, 4, 5])
        self.assertEqual(task.checkpoint_count, 5)
        self.assertEqual(
            TaskPersistence.latest_checkpoint(task).sequence, 5
        )

    def test_ownership_and_cascade_delete(self):
        task = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="mine",
            status=TASK_RUNNING,
        )
        TaskPersistence.save_checkpoint(
            task,
            {"loop_id": "loop_own", "iterations": [], "outcomes": []},
            phase="planned",
            status=TASK_RUNNING,
        )
        self.assertIsNone(
            TaskPersistence.get_task(task.id, user_id=self.other_user.id)
        )
        self.assertIsNone(
            TaskPersistence.create_task(
                user_id=self.other_user.id,
                conversation_id=self.conversation.id,
                task_id=task.id,
                message="collision",
            )
        )
        self.assertEqual(
            TaskPersistence.get_task(task.id).user_id, self.user.id
        )
        self.assertFalse(
            TaskPersistence.delete_task(
                task.id, user_id=self.other_user.id
            )
        )
        self.assertEqual(
            TaskPersistence.list_tasks(user_id=self.other_user.id), []
        )
        self.assertTrue(
            TaskPersistence.delete_task(task.id, user_id=self.user.id)
        )
        self.assertIsNone(TaskPersistence.get_task(task.id))
        self.assertEqual(
            AgentCheckpoint.query.filter_by(task_id=task.id).count(), 0
        )

    def test_stale_task_detection_and_recoverable_filtering(self):
        stale = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="stale",
            status=TASK_RUNNING,
        )
        TaskPersistence.save_checkpoint(
            stale,
            {"loop_id": "loop_stale", "iterations": [], "outcomes": []},
            phase="planned",
            status=TASK_RUNNING,
        )
        fresh = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="fresh",
            status=TASK_RUNNING,
        )
        TaskPersistence.save_checkpoint(
            fresh,
            {"loop_id": "loop_fresh", "iterations": [], "outcomes": []},
            phase="planned",
            status=TASK_RUNNING,
        )
        no_checkpoint = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="no checkpoint",
            status=TASK_RUNNING,
        )
        old_time = datetime.now(timezone.utc) - timedelta(seconds=600)
        stale.updated_at = old_time
        db.session.commit()

        stale_only = TaskPersistence.recoverable_tasks(
            user_id=self.user.id,
            stale_only=True,
            stale_after_seconds=60,
        )
        self.assertEqual([item.id for item in stale_only], [stale.id])

        changed = TaskPersistence.mark_stale_tasks(
            stale_after_seconds=60, user_id=self.user.id
        )
        self.assertEqual([item.id for item in changed], [stale.id])
        db.session.refresh(stale)
        db.session.refresh(fresh)
        self.assertEqual(stale.status, TASK_INTERRUPTED)
        self.assertEqual(fresh.status, TASK_RUNNING)
        self.assertIn("interrupted", stale.error_message.lower())

        recoverable_ids = {
            item.id
            for item in TaskPersistence.recoverable_tasks(
                user_id=self.user.id, stale_after_seconds=300
            )
        }
        self.assertIn(stale.id, recoverable_ids)
        self.assertIn(fresh.id, recoverable_ids)
        self.assertNotIn(no_checkpoint.id, recoverable_ids)

        self.app.config["AGENT_CHECKPOINT_RECOVERY_ENABLED"] = False
        self.assertEqual(
            TaskPersistence.recoverable_tasks(user_id=self.user.id), []
        )

    def test_disabled_persistence_returns_safe_defaults(self):
        self.app.config["AGENT_TASK_PERSISTENCE_ENABLED"] = False
        self.assertFalse(TaskPersistence.available())
        self.assertFalse(TaskPersistence.persistence_enabled())
        self.assertIsNone(
            TaskPersistence.create_task(
                user_id=self.user.id,
                conversation_id=self.conversation.id,
                message="disabled",
            )
        )
        self.assertIsNone(TaskPersistence.get_task("missing"))
        self.assertEqual(
            TaskPersistence.list_tasks(user_id=self.user.id), []
        )
        self.assertFalse(TaskPersistence.delete_task("missing"))
        self.assertIsNone(
            TaskPersistence.save_checkpoint(
                "missing",
                {},
                phase="planned",
            )
        )
        self.assertEqual(AgentTask.query.count(), 0)


class ExecutionLoopPersistenceTests(PersistenceAppTestCase):
    def _loop(self, service, **kwargs):
        return AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            config=ExecutionLoopConfig(**kwargs),
        )

    def test_normal_loop_persists_task_and_checkpoints(self):
        service = FakeToolService(
            [
                {"success": True, "result": {"result": 4}},
                {"success": True, "result": {"result": 9}},
            ]
        )
        events = []
        loop = self._loop(service, max_iterations=3, max_tool_calls=5)
        result = loop.run(
            _plan(
                _step("s1", "calculator", {"expression": "2 + 2"}),
                _step("s2", "calculator", {"expression": "3 * 3"}),
            ),
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="calculate twice",
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertIsNotNone(result.task_id)
        self.assertFalse(result.resumed)
        self.assertEqual(result.checkpoint_count, 5)

        task = TaskPersistence.get_task(
            result.task_id, user_id=self.user.id
        )
        self.assertIsNotNone(task)
        self.assertEqual(task.status, TASK_COMPLETED)
        self.assertIsNotNone(task.completed_at)
        self.assertEqual(task.loop_id, result.loop_id)
        self.assertEqual(task.iteration_count, 1)
        self.assertEqual(task.tool_call_count, 2)
        self.assertEqual(task.current_plan_id, "plan_test")
        self.assertEqual(task.result["status"], "completed")
        phases = [
            item["phase"]
            for item in TaskPersistence.list_checkpoints(task)
        ]
        self.assertEqual(
            phases,
            [
                "planned",
                "step_completed",
                "step_completed",
                "iteration_completed",
                "finalized",
            ],
        )
        loop_start = next(
            payload for name, payload in events if name == "loop_start"
        )
        self.assertEqual(loop_start["task_id"], task.id)
        self.assertFalse(loop_start["resumed"])
        self.assertEqual(events[-1][0], "loop_end")
        self.assertEqual(events[-1][1]["task_id"], task.id)
        self.assertEqual(events[-1][1]["checkpoint_count"], 5)
        latest = TaskPersistence.latest_checkpoint(task)
        self.assertEqual(latest.sequence, task.checkpoint_count)
        self.assertEqual(latest.phase, "finalized")

    def test_resume_after_mid_plan_crash_runs_only_remaining_step(self):
        plan = _plan(
            _step("s1", "calculator", {"expression": "2 + 2"}),
            _step(
                "s2",
                "calculator",
                {"expression": "{{s1.result.result}} * 3"},
                depends_on=["s1"],
            ),
            plan_id="plan_chain_resume",
        )
        first_service = FakeToolService(
            [
                {"success": True, "result": {"result": 4}},
                lambda tool_name, arguments: (_ for _ in ()).throw(Crash()),
            ]
        )
        loop = self._loop(
            first_service, max_iterations=3, max_tool_calls=5
        )
        with self.assertRaises(Crash):
            loop.run(
                plan,
                user_id=self.user.id,
                conversation_id=self.conversation.id,
                message="calculate 2 + 2 then multiply by 3",
            )
        self.assertEqual(len(first_service.calls), 2)

        task = AgentTask.query.order_by(AgentTask.created_at.desc()).first()
        self.assertIsNotNone(task)
        self.assertEqual(task.status, TASK_RUNNING)
        checkpoints = TaskPersistence.list_checkpoints(task)
        self.assertEqual(
            [item["phase"] for item in checkpoints],
            ["planned", "step_completed"],
        )
        prior_sequence = checkpoints[-1]["sequence"]
        stored_state = TaskPersistence.latest_state(task)
        self.assertEqual(len(stored_state["outcomes"]), 1)
        self.assertEqual(
            stored_state["outcomes"][0]["result"], {"result": 4}
        )

        second_service = FakeToolService(
            [{"success": True, "result": {"result": 12}}]
        )
        events = []
        resumed_loop = self._loop(
            second_service, max_iterations=3, max_tool_calls=5
        )
        result = resumed_loop.run(
            ExecutionPlan(),
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="ignored because task state is restored",
            resume_task_id=task.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertTrue(result.resumed)
        self.assertEqual(result.resumed_from_checkpoint, prior_sequence)
        self.assertEqual(result.task_id, task.id)
        self.assertEqual(
            [outcome.status for outcome in result.outcomes],
            ["success", "success"],
        )
        self.assertEqual(
            [outcome.step.id for outcome in result.outcomes], ["s1", "s2"]
        )
        self.assertEqual(len(second_service.calls), 1)
        self.assertEqual(
            second_service.calls[0]["arguments"], {"expression": "4 * 3"}
        )
        self.assertEqual(result.outcomes[1].result, {"result": 12})
        self.assertEqual(result.outcomes[1].resolved_arguments, {"expression": "4 * 3"})

        names = [name for name, _ in events]
        self.assertIn("task_resumed", names)
        resumed_payload = next(
            payload for name, payload in events if name == "task_resumed"
        )
        self.assertEqual(resumed_payload["task_id"], task.id)
        self.assertEqual(
            resumed_payload["resumed_from_checkpoint"], prior_sequence
        )
        loop_start = next(
            payload for name, payload in events if name == "loop_start"
        )
        self.assertTrue(loop_start["resumed"])
        self.assertEqual(
            loop_start["resumed_from_checkpoint"], prior_sequence
        )

        db.session.refresh(task)
        self.assertEqual(task.status, TASK_COMPLETED)
        phases = [
            item["phase"]
            for item in TaskPersistence.list_checkpoints(task)
        ]
        self.assertIn("resumed", phases)
        self.assertEqual(phases[-1], "finalized")

    def test_resume_from_budget_interruption_gets_fresh_run_budget(self):
        plan = _plan(
            _step("s1", "calculator", {"expression": "1 + 1"}),
            _step("s2", "calculator", {"expression": "2 + 2"}),
            plan_id="plan_budget",
        )
        first_service = FakeToolService(
            [{"success": True, "result": {"result": 2}}]
        )
        loop = self._loop(
            first_service, max_iterations=3, max_tool_calls=1
        )
        first = loop.run(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="calculate both",
        )
        self.assertEqual(first.status, LoopStatus.MAX_TOOL_CALLS)
        self.assertEqual(len(first.outcomes), 1)
        self.assertEqual(len(first_service.calls), 1)
        task = TaskPersistence.get_task(
            first.task_id, user_id=self.user.id
        )
        self.assertEqual(task.status, TASK_INTERRUPTED)

        second_service = FakeToolService(
            [{"success": True, "result": {"result": 4}}]
        )
        resumed = self._loop(
            second_service, max_iterations=3, max_tool_calls=1
        ).run(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="calculate both",
            resume_task_id=task.id,
        )
        self.assertEqual(resumed.status, LoopStatus.COMPLETED)
        self.assertEqual(len(second_service.calls), 1)
        self.assertEqual(
            [outcome.step.id for outcome in resumed.outcomes], ["s1", "s2"]
        )
        self.assertEqual(resumed.tool_call_count, 2)
        db.session.refresh(task)
        self.assertEqual(task.status, TASK_COMPLETED)

    def _interrupted_task_with_plan(self, plan, status=TASK_INTERRUPTED):
        task = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="resume me",
            plan=plan,
            status=status,
        )
        TaskPersistence.save_checkpoint(
            task,
            {
                "version": 1,
                "loop_id": f"loop_{task.id}",
                "task_id": task.id,
                "user_id": self.user.id,
                "conversation_id": self.conversation.id,
                "message": "resume me",
                "current_plan": plan_to_dict(plan),
                "iterations": [],
                "outcomes": [],
                "executed_signatures": [],
                "status_by_step": {},
                "last_reflection": None,
                "replans": 0,
                "tool_calls_used": 0,
                "no_progress_iterations": 0,
                "duration_ms": 0,
            },
            phase="planned",
            status=status,
        )
        return task

    def test_resume_revalidates_registry_and_confirmation_gates(self):
        gated_plan = _plan(
            _step("s1", "calculation", {"code": "2 + 2"}),
            plan_id="plan_gated",
        )
        gated_task = self._interrupted_task_with_plan(gated_plan)
        service = FakeToolService()
        result = self._loop(
            service, max_iterations=2, max_tool_calls=3
        ).run(
            gated_plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="resume gated",
            resume_task_id=gated_task.id,
        )
        self.assertEqual(service.calls, [])
        self.assertEqual(result.status, LoopStatus.ABORTED)
        self.assertEqual(len(result.outcomes), 1)
        self.assertEqual(result.outcomes[0].status, "failed")
        self.assertIn(
            "requires confirmation", result.outcomes[0].error.lower()
        )
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="calculation").count(), 0
        )

        unknown_plan = _plan(
            _step("u1", "not_a_registered_tool", {}),
            plan_id="plan_unknown",
        )
        unknown_task = self._interrupted_task_with_plan(unknown_plan)
        unknown_service = FakeToolService()
        unknown_result = self._loop(
            unknown_service, max_iterations=2, max_tool_calls=3
        ).run(
            unknown_plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="resume unknown",
            resume_task_id=unknown_task.id,
        )
        self.assertEqual(unknown_service.calls, [])
        self.assertEqual(unknown_result.outcomes[0].status, "failed")
        self.assertIn(
            "unknown tool", unknown_result.outcomes[0].error.lower()
        )

    def test_resume_guards_terminal_tasks_disabled_recovery_and_persistence(self):
        completed_task = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="done",
            status=TASK_COMPLETED,
        )
        with self.assertRaises(ValueError):
            self._loop(FakeToolService(), max_tool_calls=2).run(
                ExecutionPlan(),
                user_id=self.user.id,
                conversation_id=self.conversation.id,
                message="done",
                resume_task_id=completed_task.id,
            )

        plan = _plan(_step("s1", "calculator", {"expression": "1 + 1"}))
        interrupted = self._interrupted_task_with_plan(plan)
        self.app.config["AGENT_CHECKPOINT_RECOVERY_ENABLED"] = False
        with self.assertRaises(ValueError) as context:
            self._loop(FakeToolService(), max_tool_calls=2).run(
                plan,
                user_id=self.user.id,
                conversation_id=self.conversation.id,
                message="resume with recovery off",
                resume_task_id=interrupted.id,
            )
        self.assertIn("recovery is disabled", str(context.exception).lower())

        self.app.config["AGENT_CHECKPOINT_RECOVERY_ENABLED"] = True
        self.app.config["AGENT_TASK_PERSISTENCE_ENABLED"] = False
        count_before = AgentTask.query.count()
        service = FakeToolService()
        result = self._loop(service, max_tool_calls=2).run(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="persistence off",
        )
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertIsNone(result.task_id)
        self.assertEqual(AgentTask.query.count(), count_before)


class OrchestratorPersistenceTests(PersistenceAppTestCase):
    def test_agent_turn_persists_completed_task_and_done_metadata(self):
        runtime = FakeRuntime(answers=["Persisted answer."])
        orchestrator = AgentOrchestrator(runtime=runtime)
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="calculate 2 + 2",
                requested_model="agent",
            )
        )
        names = [name for name, _ in events]
        self.assertIn("start", names)
        start = next(payload for name, payload in events if name == "start")
        self.assertIsNotNone(start["task_id"])
        done = events[-1][1]
        self.assertEqual(events[-1][0], "done")
        self.assertEqual(done["task_id"], start["task_id"])
        self.assertFalse(done["resumed"])
        self.assertIsNotNone(done["task"])
        self.assertEqual(done["task"]["status"], TASK_COMPLETED)
        self.assertGreater(done["checkpoint_count"], 0)

        task = TaskPersistence.get_task(
            done["task_id"], user_id=self.user.id
        )
        self.assertIsNotNone(task)
        self.assertEqual(task.status, TASK_COMPLETED)
        self.assertEqual(task.result["answer"], "Persisted answer.")
        self.assertEqual(task.result["conversation_id"], self.conversation.id)
        self.assertIsNotNone(task.result["assistant_message_id"])
        self.assertEqual(task.result["execution_loop"]["status"], "completed")
        phases = [
            item["phase"]
            for item in TaskPersistence.list_checkpoints(task)
        ]
        self.assertIn("planned", phases)
        self.assertIn("step_completed", phases)
        self.assertIn("iteration_completed", phases)
        self.assertIn("finalized", phases)
        self.assertEqual(phases[-1], "completed")
        self.assertEqual(
            Message.query.filter_by(
                conversation_id=self.conversation.id, role="user"
            ).count(),
            1,
        )

    def test_resume_awaiting_answer_task_skips_completed_loop(self):
        message = "calculate 2 + 2"
        first_runtime = CrashingAnswerRuntime()
        first_service = FakeToolService(
            [{"success": True, "result": {"result": 4}}]
        )
        orchestrator = AgentOrchestrator(
            runtime=first_runtime,
            executor=PlanExecutor(tool_service=first_service),
        )
        with self.assertRaises(Crash):
            orchestrator.run(
                user=self.user,
                conversation_id=self.conversation.id,
                message=message,
                requested_model="agent",
            )
        task = AgentTask.query.order_by(AgentTask.created_at.desc()).first()
        self.assertIsNotNone(task)
        self.assertEqual(task.status, TASK_AWAITING_ANSWER)
        latest = TaskPersistence.latest_checkpoint(task)
        self.assertEqual(latest.phase, "finalized")
        self.assertEqual(latest.state["loop_status"], "completed")
        self.assertEqual(len(latest.state["outcomes"]), 1)
        self.assertEqual(
            Message.query.filter_by(
                conversation_id=self.conversation.id, role="user"
            ).count(),
            1,
        )

        second_service = FakeToolService()
        second_runtime = FakeRuntime(answers=["Recovered answer."])
        resumed_orchestrator = AgentOrchestrator(
            runtime=second_runtime,
            executor=PlanExecutor(tool_service=second_service),
        )
        events = list(
            resumed_orchestrator.stream_resume(
                user=self.user, task_id=task.id
            )
        )
        names = [name for name, _ in events]
        self.assertIn("start", names)
        self.assertIn("task_resumed", names)
        self.assertIn("done", names)
        self.assertEqual(second_service.calls, [])
        done = events[-1][1]
        self.assertTrue(done["resumed"])
        self.assertEqual(done["task_id"], task.id)
        self.assertEqual(done["execution_loop"]["status"], "completed")
        self.assertEqual(len(done["execution_loop"]["outcomes"]), 1)
        self.assertEqual(
            done["execution_loop"]["resumed_from_checkpoint"],
            latest.sequence,
        )
        self.assertEqual(
            Message.query.filter_by(
                conversation_id=self.conversation.id, role="user"
            ).count(),
            1,
        )
        self.assertEqual(
            Message.query.filter_by(
                conversation_id=self.conversation.id, role="assistant"
            ).count(),
            1,
        )
        db.session.refresh(task)
        self.assertEqual(task.status, TASK_COMPLETED)
        self.assertEqual(task.result["answer"], "Recovered answer.")
        self.assertTrue(task.result["resumed"])

    def test_resume_interrupted_mid_plan_runs_only_remaining_step(self):
        message = "calculate 2 + 2 then multiply the result by 3"
        first_service = FakeToolService(
            [
                {"success": True, "result": {"result": 4}},
                lambda tool_name, arguments: (_ for _ in ()).throw(Crash()),
            ]
        )
        orchestrator = AgentOrchestrator(
            runtime=FakeRuntime(answers=["unused"]),
            executor=PlanExecutor(tool_service=first_service),
        )
        with self.assertRaises(Crash):
            orchestrator.run(
                user=self.user,
                conversation_id=self.conversation.id,
                message=message,
                requested_model="agent",
            )
        task = AgentTask.query.order_by(AgentTask.created_at.desc()).first()
        self.assertIsNotNone(task)
        self.assertEqual(task.status, TASK_RUNNING)
        checkpoints = TaskPersistence.list_checkpoints(task)
        self.assertEqual(
            [item["phase"] for item in checkpoints],
            ["planned", "step_completed"],
        )

        second_service = FakeToolService(
            [{"success": True, "result": {"result": 12}}]
        )
        resumed = AgentOrchestrator(
            runtime=FakeRuntime(answers=["Recovered mid-plan answer."]),
            executor=PlanExecutor(tool_service=second_service),
        )
        events = list(
            resumed.stream_resume(user=self.user, task_id=task.id)
        )
        names = [name for name, _ in events]
        self.assertIn("task_resumed", names)
        self.assertIn("loop_start", names)
        self.assertIn("loop_end", names)
        self.assertEqual(len(second_service.calls), 1)
        self.assertEqual(
            second_service.calls[0]["arguments"], {"expression": "4 * 3"}
        )
        done = events[-1][1]
        self.assertTrue(done["resumed"])
        self.assertEqual(
            [outcome["status"] for outcome in done["execution_loop"]["outcomes"]],
            ["success", "success"],
        )
        self.assertEqual(
            [outcome["step"]["id"] for outcome in done["execution_loop"]["outcomes"]],
            ["step_1", "step_2"],
        )
        self.assertEqual(
            [call["name"] for call in done["tool_calls"]],
            ["calculator", "calculator"],
        )
        self.assertEqual(
            [call["result_summary"] for call in done["tool_calls"]],
            ["4", "12"],
        )
        db.session.refresh(task)
        self.assertEqual(task.status, TASK_COMPLETED)
        self.assertEqual(
            Message.query.filter_by(
                conversation_id=self.conversation.id, role="user"
            ).count(),
            1,
        )
        self.assertEqual(
            Message.query.filter_by(
                conversation_id=self.conversation.id, role="assistant"
            ).count(),
            1,
        )

    def test_disabled_persistence_and_recovery_for_orchestrator(self):
        self.app.config["AGENT_TASK_PERSISTENCE_ENABLED"] = False
        orchestrator = AgentOrchestrator(
            runtime=FakeRuntime(answers=["No persistence."])
        )
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="calculate 2 + 2",
                requested_model="agent",
            )
        )
        done = events[-1][1]
        self.assertIsNone(done["task_id"])
        self.assertEqual(done["checkpoint_count"], 0)
        self.assertEqual(AgentTask.query.count(), 0)

        self.app.config["AGENT_TASK_PERSISTENCE_ENABLED"] = True
        task = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="interrupted",
            status=TASK_INTERRUPTED,
        )
        self.app.config["AGENT_CHECKPOINT_RECOVERY_ENABLED"] = False
        with self.assertRaises(ValueError) as context:
            AgentOrchestrator(runtime=FakeRuntime()).resume_task(
                user=self.user, task_id=task.id
            )
        self.assertIn("recovery is disabled", str(context.exception).lower())


class AgentTaskApiTests(PersistenceAppTestCase):
    def _interrupt_task(self):
        message = "calculate 2 + 2 then multiply the result by 3"
        service = FakeToolService(
            [
                {"success": True, "result": {"result": 4}},
                lambda tool_name, arguments: (_ for _ in ()).throw(Crash()),
            ]
        )
        orchestrator = AgentOrchestrator(
            runtime=FakeRuntime(answers=["unused"]),
            executor=PlanExecutor(tool_service=service),
        )
        with self.assertRaises(Crash):
            orchestrator.run(
                user=self.user,
                conversation_id=self.conversation.id,
                message=message,
                requested_model="agent",
            )
        return AgentTask.query.order_by(AgentTask.created_at.desc()).first()

    def test_list_get_checkpoints_and_owner_isolation(self):
        task = self._interrupt_task()
        response = self.client.get(
            "/api/agent/tasks", headers=self._auth_headers()
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual([item["id"] for item in data["tasks"]], [task.id])

        response = self.client.get(
            f"/api/agent/tasks/{task.id}?include_checkpoints=1",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 200)
        task_data = response.get_json()["task"]
        self.assertEqual(task_data["status"], TASK_RUNNING)
        self.assertEqual(len(task_data["checkpoints"]), 2)
        self.assertIn("state", task_data["checkpoints"][0])

        response = self.client.get(
            f"/api/agent/tasks/{task.id}/checkpoints",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 200)
        checkpoints = response.get_json()["checkpoints"]
        self.assertEqual(
            [item["phase"] for item in checkpoints],
            ["planned", "step_completed"],
        )
        self.assertNotIn("state", checkpoints[-1])

        response = self.client.get(
            f"/api/agent/tasks/{task.id}/checkpoints?include_state=1&descending=1",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 200)
        descending = response.get_json()["checkpoints"]
        self.assertEqual(
            [item["sequence"] for item in descending], [2, 1]
        )
        self.assertIn("state", descending[0])

        # Another authenticated user cannot see or act on this task.
        response = self.client.get(
            "/api/agent/tasks",
            headers=self._auth_headers(self.other_token),
        )
        self.assertEqual(response.get_json()["tasks"], [])
        for url in (
            f"/api/agent/tasks/{task.id}",
            f"/api/agent/tasks/{task.id}/checkpoints",
        ):
            response = self.client.get(
                url, headers=self._auth_headers(self.other_token)
            )
            self.assertEqual(response.status_code, 404)
        for url in (
            f"/api/agent/tasks/{task.id}/resume",
            f"/api/agent/tasks/{task.id}/recover",
            f"/api/agent/tasks/{task.id}/cancel",
        ):
            response = self.client.post(
                url,
                headers=self._auth_headers(self.other_token),
                json={},
            )
            self.assertEqual(response.status_code, 404)
        response = self.client.delete(
            f"/api/agent/tasks/{task.id}",
            headers=self._auth_headers(self.other_token),
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.get("/api/agent/tasks")
        self.assertEqual(response.status_code, 401)

    def test_resume_json_and_sse_stream(self):
        task = self._interrupt_task()
        runtime = FakeRuntime(answers=["Recovered via API."])
        with patch(
            "app.agents.orchestrator.ProviderRuntime", return_value=runtime
        ):
            response = self.client.post(
                f"/api/agent/tasks/{task.id}/resume",
                headers=self._auth_headers(),
                json={},
            )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertTrue(data["resumed"])
        self.assertEqual(data["task_id"], task.id)
        self.assertEqual(data["answer"], "Recovered via API.")
        self.assertEqual(data["execution_loop"]["status"], "completed")
        db.session.refresh(task)
        self.assertEqual(task.status, TASK_COMPLETED)
        executions = ToolExecution.query.order_by(ToolExecution.id).all()
        self.assertEqual(len(executions), 1)
        self.assertEqual(executions[0].arguments, {"expression": "4 * 3"})

        # A terminal task cannot be resumed again.
        response = self.client.post(
            f"/api/agent/tasks/{task.id}/resume",
            headers=self._auth_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 409)

        # SSE resume path.
        second_task = self._interrupt_task()
        stream_runtime = FakeRuntime(answers=["Streamed recovery."])
        with patch(
            "app.agents.orchestrator.ProviderRuntime",
            return_value=stream_runtime,
        ):
            response = self.client.post(
                f"/api/agent/tasks/{second_task.id}/resume",
                headers=self._auth_headers(),
                json={"stream": True},
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.mimetype)
        body = response.get_data(as_text=True)
        self.assertIn("event: start", body)
        self.assertIn("event: task_resumed", body)
        self.assertIn("event: done", body)
        self.assertIn("Streamed recovery.", body)
        db.session.refresh(second_task)
        self.assertEqual(second_task.status, TASK_COMPLETED)

    def test_cancel_delete_and_recoverable_listing(self):
        task = self._interrupt_task()
        response = self.client.get(
            "/api/agent/tasks?recoverable=1",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.get_json()["tasks"]],
            [task.id],
        )

        old_time = datetime.now(timezone.utc) - timedelta(seconds=900)
        task.updated_at = old_time
        db.session.commit()
        response = self.client.get(
            "/api/agent/tasks?recoverable=1&stale=1&stale_after_seconds=0",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 200)
        recovered = response.get_json()["tasks"]
        self.assertEqual(recovered[0]["id"], task.id)
        self.assertEqual(recovered[0]["status"], TASK_INTERRUPTED)

        response = self.client.post(
            f"/api/agent/tasks/{task.id}/cancel",
            headers=self._auth_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["task"]["status"], TASK_CANCELLED)
        latest = TaskPersistence.latest_checkpoint(task)
        self.assertEqual(latest.phase, "cancelled")
        self.assertIn("interrupted", TASK_INTERRUPTED)
        self.assertNotIn(TASK_CANCELLED, RECOVERABLE_TASK_STATUSES)

        response = self.client.post(
            f"/api/agent/tasks/{task.id}/resume",
            headers=self._auth_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 409)
        response = self.client.post(
            f"/api/agent/tasks/{task.id}/cancel",
            headers=self._auth_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 409)

        response = self.client.delete(
            f"/api/agent/tasks/{task.id}",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(db.session.get(AgentTask, task.id))
        self.assertEqual(
            AgentCheckpoint.query.filter_by(task_id=task.id).count(), 0
        )
        response = self.client.delete(
            f"/api/agent/tasks/{task.id}",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 404)

    def test_config_flags_and_validation_errors(self):
        task = self._interrupt_task()
        self.app.config["AGENT_CHECKPOINT_RECOVERY_ENABLED"] = False
        response = self.client.get(
            "/api/agent/tasks", headers=self._auth_headers()
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(
            "/api/agent/tasks?recoverable=1",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            f"/api/agent/tasks/{task.id}/resume",
            headers=self._auth_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 403)

        self.app.config["AGENT_TASK_PERSISTENCE_ENABLED"] = False
        for url in (
            "/api/agent/tasks",
            f"/api/agent/tasks/{task.id}",
            f"/api/agent/tasks/{task.id}/checkpoints",
        ):
            response = self.client.get(
                url, headers=self._auth_headers()
            )
            self.assertEqual(response.status_code, 503)
        response = self.client.post(
            f"/api/agent/tasks/{task.id}/resume",
            headers=self._auth_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 503)
        response = self.client.delete(
            f"/api/agent/tasks/{task.id}",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 503)

        self.app.config["AGENT_TASK_PERSISTENCE_ENABLED"] = True
        self.app.config["AGENT_CHECKPOINT_RECOVERY_ENABLED"] = True
        response = self.client.get(
            "/api/agent/tasks/missing-task",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 404)
        response = self.client.post(
            "/api/agent/tasks/missing-task/resume",
            headers=self._auth_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 404)
        response = self.client.get(
            "/api/agent/tasks?limit=bad",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.get(
            "/api/agent/tasks?recoverable=1&stale=1&stale_after_seconds=bad",
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 400)

    def test_gated_tool_checkpoint_cannot_execute_on_api_resume(self):
        plan = _plan(
            _step("s1", "calculation", {"code": "2 + 2"}),
            plan_id="plan_gated_api",
        )
        task = TaskPersistence.create_task(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="run the calculation tool",
            plan=plan,
            status=TASK_INTERRUPTED,
        )
        TaskPersistence.save_checkpoint(
            task,
            {
                "version": 1,
                "loop_id": f"loop_{task.id}",
                "task_id": task.id,
                "user_id": self.user.id,
                "conversation_id": self.conversation.id,
                "message": "run the calculation tool",
                "current_plan": plan_to_dict(plan),
                "iterations": [],
                "outcomes": [],
                "executed_signatures": [],
                "status_by_step": {},
                "last_reflection": None,
                "replans": 0,
                "tool_calls_used": 0,
                "no_progress_iterations": 0,
                "duration_ms": 0,
            },
            phase="planned",
            status=TASK_INTERRUPTED,
        )
        runtime = FakeRuntime(
            answers=["The calculation tool requires approval."]
        )
        with patch(
            "app.agents.orchestrator.ProviderRuntime", return_value=runtime
        ):
            response = self.client.post(
                f"/api/agent/tasks/{task.id}/resume",
                headers=self._auth_headers(),
                json={},
            )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        outcomes = data["execution_loop"]["outcomes"]
        self.assertEqual(outcomes[0]["status"], "failed")
        self.assertIn(
            "requires confirmation", outcomes[0]["error"].lower()
        )
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="calculation").count(), 0
        )


if __name__ == "__main__":
    unittest.main()
