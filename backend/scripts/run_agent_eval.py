"""Run the autonomous agent evaluation suite from the command line.

Usage (from the backend directory):

    python scripts/run_agent_eval.py
    python scripts/run_agent_eval.py --model gemini --scenario chained_arithmetic
    python scripts/run_agent_eval.py --keep

The script creates a temporary evaluation user and conversation, runs the
scenarios through the real Agent Core, prints a JSON report and exits non-zero
if any scenario failed. Everything is deleted afterwards unless ``--keep`` is
given.
"""

import argparse
import json
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app import create_app  # noqa: E402
from app.agents.evaluation import AgentEvaluationRunner  # noqa: E402
from app.models import Conversation, User  # noqa: E402
from extensions import db  # noqa: E402

EVAL_EMAIL = "agent-eval@chatgenius.local"


def main():
    parser = argparse.ArgumentParser(
        description="Run the autonomous agent evaluation suite."
    )
    parser.add_argument(
        "--model",
        default="agent",
        help=(
            "Model/mode passed to the agent (default: agent). "
            "Use 'gemini' for fast cloud-only runs or 'ollama' for local."
        ),
    )
    parser.add_argument(
        "--scenario",
        action="append",
        dest="scenarios",
        help="Only run this scenario id (repeatable).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of scenarios to run.",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="Keep the evaluation user and conversation afterwards.",
    )
    args = parser.parse_args()

    app = create_app()

    with app.app_context():
        user = db.session.scalar(
            select(User).where(User.email == EVAL_EMAIL)
        )
        if user is None:
            user = User(
                name="Agent Evaluation",
                email=EVAL_EMAIL,
                role="admin",
            )
            user.set_password(secrets.token_urlsafe(32))
            db.session.add(user)
            db.session.commit()

        conversation = Conversation(
            user_id=user.id,
            title=(
                "Agent evaluation "
                + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            ),
        )
        db.session.add(conversation)
        db.session.commit()

        report = AgentEvaluationRunner().run(
            user=user,
            conversation_id=conversation.id,
            scenario_ids=args.scenarios,
            limit=args.limit,
            requested_model=args.model,
        )

        print(json.dumps(report.to_dict(), indent=2))

        if not args.keep:
            db.session.delete(conversation)
            db.session.delete(user)
            db.session.commit()

        return 0 if report.metrics["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
