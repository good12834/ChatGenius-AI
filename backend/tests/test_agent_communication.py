import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.multi_agent.agent_communication import (  # noqa: E402
    AgentCommunicationBus,
    AgentMessageStore,
    AgentScopeError,
)
from app.agents.multi_agent.agent_message import AgentMessage  # noqa: E402
from app import create_app  # noqa: E402
from app.models import User  # noqa: E402
from extensions import db  # noqa: E402


class AgentCommunicationTests(unittest.TestCase):
    def setUp(self):
        self.bus = AgentCommunicationBus(max_history=5)

    def test_send_and_inbox(self):
        message = AgentMessage(
            sender="alpha", recipient="beta", content="hello"
        )
        returned = self.bus.send(message)

        self.assertIs(returned, message)
        self.assertEqual(self.bus.inbox("beta"), [message])
        self.assertEqual(self.bus.inbox("beta", clear=True), [message])
        self.assertEqual(self.bus.inbox("beta"), [])

    def test_requires_agent_message(self):
        with self.assertRaises(TypeError):
            self.bus.send({"sender": "alpha"})

    def test_broadcast(self):
        self.bus.send(AgentMessage(sender="hub", recipient="alpha"))
        self.bus.send(AgentMessage(sender="hub", recipient="beta"))

        messages = self.bus.broadcast(
            "hub", "update", kind="event", payload={"v": 1}
        )
        self.assertEqual(
            [message.recipient for message in messages], ["alpha", "beta"]
        )
        self.assertEqual(len(self.bus.inbox("alpha")), 2)
        self.assertEqual(self.bus.inbox("beta")[1].payload, {"v": 1})

        targeted = self.bus.broadcast(
            "hub", "only", recipients=["beta"]
        )
        self.assertEqual([m.recipient for m in targeted], ["beta"])

    def test_history_is_bounded_filtered_and_limited(self):
        first = AgentMessage(sender="a", recipient="b")
        self.bus.send(first)
        for _ in range(6):
            self.bus.send(AgentMessage(sender="a", recipient="b"))

        self.assertEqual(len(self.bus.history()), 5)
        self.assertEqual(
            self.bus.history(correlation_id=first.correlation_id), []
        )
        self.assertEqual(len(self.bus.history(limit=2)), 2)

    def test_subscribe_and_unsubscribe(self):
        received = []
        unsubscribe = self.bus.subscribe(
            "beta", lambda message: received.append(message.content)
        )

        self.bus.send(AgentMessage(sender="a", recipient="beta", content="one"))
        unsubscribe()
        self.bus.send(AgentMessage(sender="a", recipient="beta", content="two"))

        self.assertEqual(received, ["one"])

    def test_subscriber_error_does_not_break_send(self):
        def broken(message):
            raise RuntimeError("handler failed")

        self.bus.subscribe("beta", broken)
        message = AgentMessage(sender="a", recipient="beta")
        self.assertIs(self.bus.send(message), message)

    def test_clear(self):
        self.bus.send(AgentMessage(sender="a", recipient="b"))
        self.bus.clear()
        self.assertEqual(self.bus.history(), [])
        self.assertEqual(self.bus.inbox("b"), [])

    def test_message_validation(self):
        with self.assertRaises(ValueError):
            AgentMessage(sender="", recipient="b")
        with self.assertRaises(ValueError):
            AgentMessage(sender="a", recipient="b", kind="unknown")

        request = AgentMessage(sender="a", recipient="b")
        response = AgentMessage.response_to(request, sender="b")
        self.assertEqual(response.recipient, "a")
        self.assertEqual(response.correlation_id, request.correlation_id)

    def test_standard_message_types(self):
        message = AgentMessage(
            sender="alpha",
            recipient="beta",
            message_type="approval_required",
            content="May I download?",
        )
        self.assertEqual(message.kind, "event")
        self.assertEqual(message.message_type, "approval_required")

        legacy = AgentMessage(sender="a", recipient="b", kind="error")
        self.assertEqual(legacy.message_type, "task_failed")

        with self.assertRaises(ValueError):
            AgentMessage(sender="a", recipient="b", message_type="bogus")

        created = AgentMessage.create(
            "alpha",
            "beta",
            "task_1",
            "task_assignment",
            "Do the work",
            user_id=7,
        )
        payload = created.to_dict()
        self.assertEqual(payload["sender"], "alpha")
        self.assertEqual(payload["recipient"], "beta")
        self.assertEqual(payload["task_id"], "task_1")
        self.assertEqual(payload["message_type"], "task_assignment")
        self.assertEqual(payload["content"], "Do the work")
        self.assertEqual(payload["user_id"], 7)

        with self.assertRaises(ValueError):
            AgentMessage(sender="a", recipient="b", user_id="not-an-int")

    def test_scope_enforcement(self):
        bus = AgentCommunicationBus(user_id=3, task_id="task_a")

        bus.send(AgentMessage.create(
            "alpha", "beta", "task_a", "task_started", user_id=3
        ))

        with self.assertRaises(AgentScopeError):
            bus.send(AgentMessage.create(
                "alpha", "beta", "task_b", "task_started", user_id=3
            ))

        with self.assertRaises(AgentScopeError):
            bus.send(AgentMessage.create(
                "alpha", "beta", "task_a", "task_started", user_id=4
            ))

        broadcast = bus.broadcast(
            "hub", "update", recipients=["beta"]
        )
        self.assertEqual(broadcast[0].task_id, "task_a")
        self.assertEqual(broadcast[0].user_id, 3)

        bus.bind_scope(user_id=None, task_id=None)
        bus.send(AgentMessage(sender="a", recipient="b"))


class AgentMessagePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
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
        db.session.add(self.user)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_store_round_trip_and_user_isolation(self):
        self.assertTrue(AgentMessageStore.available())

        message = AgentMessage.create(
            "alpha",
            "beta",
            "task_x",
            "task_assignment",
            "hello",
            user_id=self.user.id,
        )
        record_id = AgentMessageStore.save(message)
        self.assertIsNotNone(record_id)

        history = AgentMessageStore.history("task_x", self.user.id)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["message_type"], "task_assignment")
        self.assertEqual(history[0]["sender"], "alpha")
        self.assertEqual(
            AgentMessageStore.history("task_x", 999), []
        )
        self.assertEqual(
            AgentMessageStore.history("other_task", self.user.id), []
        )

        # Unscoped messages are not persisted.
        self.assertIsNone(
            AgentMessageStore.save(AgentMessage(sender="a", recipient="b"))
        )

    def test_bus_persists_with_store(self):
        bus = AgentCommunicationBus(store=AgentMessageStore())
        bus.send(AgentMessage.create(
            "alpha", "beta", "task_y", "task_started", user_id=self.user.id
        ))
        self.assertEqual(
            len(AgentMessageStore.history("task_y", self.user.id)), 1
        )

    def test_failing_store_never_breaks_send(self):
        class FailingStore:
            def save(self, message):
                raise RuntimeError("db down")

        bus = AgentCommunicationBus(store=FailingStore())
        message = bus.send(AgentMessage(sender="a", recipient="b"))
        self.assertEqual(message.sender, "a")
        self.assertEqual(len(bus.history()), 1)


if __name__ == "__main__":
    unittest.main()
