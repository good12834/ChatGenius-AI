"""Debugging API: diagnosis, reproduction, plans, execution and verification.

Every endpoint is authenticated and owner-scoped. The heavy endpoints are
rate-limited. This blueprint only orchestrates the existing services.
"""

from __future__ import annotations

import logging
from typing import Optional

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.models import User
from extensions import db, limiter

debugging_bp = Blueprint(
    "debugging", __name__, url_prefix="/api/debugging"
)

logger = logging.getLogger(__name__)

MAX_ERROR_CHARS = 20000


def _current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


def _auth_error():
    return jsonify({
        "success": False,
        "message": "User not found or inactive",
    }), 401


def _repository_root() -> str:
    root = str(current_app.config.get("AGENT_REPOSITORY_ROOT") or "")
    return root if root else ""


def _error_text() -> Optional[str]:
    data = request.get_json(silent=True) or {}
    text = data.get("error_text")
    if not isinstance(text, str) or not text.strip():
        return None
    return text.strip()[:MAX_ERROR_CHARS]


# ---------------------------------------------------------------------------
# Diagnosis
# ---------------------------------------------------------------------------
@debugging_bp.route("/analyze", methods=["POST"])
@limiter.limit("30 per minute")
@jwt_required()
def analyze_error():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    error_text = _error_text()
    if error_text is None:
        return jsonify({
            "success": False,
            "message": "error_text is required",
        }), 400

    from app.services.error_intelligence import ErrorIntelligence
    from app.services.root_cause_service import RootCauseAnalyzer

    try:
        parsed = ErrorIntelligence.parse(error_text)
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error),
        }), 400

    analysis = RootCauseAnalyzer(_repository_root() or None).analyze(
        error_text
    )

    return jsonify({
        "success": True,
        "error": parsed.to_dict(),
        "analysis": analysis.to_dict(),
    }), 200


@debugging_bp.route("/reproduce", methods=["POST"])
@limiter.limit("5 per minute")
@jwt_required()
def reproduce_error():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    error_text = _error_text()
    if error_text is None:
        return jsonify({
            "success": False,
            "message": "error_text is required",
        }), 400

    root = _repository_root()
    if not root:
        return jsonify({
            "success": False,
            "message": "No repository is configured.",
        }), 503

    data = request.get_json(silent=True) or {}
    timeout = data.get("timeout", 60)
    if not isinstance(timeout, int) or isinstance(timeout, bool):
        return jsonify({
            "success": False,
            "message": "timeout must be an integer",
        }), 400

    from app.services.bug_reproduction_service import (
        BugReproductionService,
    )

    result = BugReproductionService(
        root, timeout=max(5, min(300, timeout))
    ).reproduce(error_text)

    return jsonify({
        "success": True,
        "reproduction": result.to_dict(),
    }), 200


# ---------------------------------------------------------------------------
# Plans
# ---------------------------------------------------------------------------
@debugging_bp.route("/plans", methods=["POST"])
@limiter.limit("5 per minute")
@jwt_required()
def create_plan():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    error_text = _error_text()
    if error_text is None:
        return jsonify({
            "success": False,
            "message": "error_text is required",
        }), 400

    data = request.get_json(silent=True) or {}
    persist = data.get("persist", True)
    if not isinstance(persist, bool):
        return jsonify({
            "success": False,
            "message": "persist must be a boolean",
        }), 400

    run_id = data.get("run_id")
    if run_id is not None and not isinstance(run_id, int):
        return jsonify({
            "success": False,
            "message": "Invalid run_id",
        }), 400

    from app.services.debugging_plan_service import (
        DebuggingPlanGenerator,
    )

    plan = DebuggingPlanGenerator(
        _repository_root() or None
    ).generate(error_text)

    plan_id = None
    if persist:
        plan_id = DebuggingPlanGenerator.persist(
            plan,
            user_id=user.id,
            run_id=run_id,
            conversation_id=data.get("conversation_id"),
        )

    return jsonify({
        "success": True,
        "plan": plan.to_dict(),
        "plan_id": plan_id,
    }), 201


@debugging_bp.route("/plans/<int:plan_id>", methods=["GET"])
@jwt_required()
def get_plan(plan_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    from app.services.debugging_plan_service import DebuggingPlanGenerator

    record = DebuggingPlanGenerator.load(plan_id, user.id)
    if record is None:
        return jsonify({
            "success": False,
            "message": "Debugging plan not found",
        }), 404

    return jsonify({"success": True, "record": record}), 200


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------
@debugging_bp.route("/plans/<int:plan_id>/prepare", methods=["POST"])
@limiter.limit("10 per minute")
@jwt_required()
def prepare_repair(plan_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    data = request.get_json(silent=True) or {}
    patches = data.get("patches")
    if not isinstance(patches, list) or not patches:
        return jsonify({
            "success": False,
            "message": "patches must be a non-empty list",
        }), 400

    approved_paths = data.get("approved_paths")
    if approved_paths is not None and (
        not isinstance(approved_paths, list)
        or any(not isinstance(item, str) for item in approved_paths)
    ):
        return jsonify({
            "success": False,
            "message": "approved_paths must be a list of strings",
        }), 400

    from app.services.debugging_execution_service import (
        DebuggingExecutionDenied,
        DebuggingExecutionError,
        DebuggingExecutionService,
    )

    try:
        outcome = DebuggingExecutionService.prepare(
            plan_id,
            user.id,
            patches=patches,
            approved_paths=approved_paths,
            conversation_id=data.get("conversation_id"),
            run_checks=bool(data.get("run_checks", False)),
        )
    except LookupError as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except DebuggingExecutionDenied as error:
        return jsonify({"success": False, "message": str(error)}), 403
    except DebuggingExecutionError as error:
        return jsonify({"success": False, "message": str(error)}), 400

    return jsonify({"success": True, **outcome}), 201


@debugging_bp.route("/plans/<int:plan_id>/approve", methods=["POST"])
@jwt_required()
def approve_repair(plan_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    data = request.get_json(silent=True) or {}
    proposal_id = data.get("proposal_id")
    if not isinstance(proposal_id, str) or not proposal_id:
        return jsonify({
            "success": False,
            "message": "proposal_id is required",
        }), 400

    from app.services.debugging_execution_service import (
        DebuggingExecutionDenied,
        DebuggingExecutionError,
        DebuggingExecutionService,
    )

    try:
        state = DebuggingExecutionService.approve(
            plan_id,
            user.id,
            proposal_id=proposal_id,
            confirm=(data.get("confirm") is True),
        )
    except LookupError as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except DebuggingExecutionDenied as error:
        return jsonify({"success": False, "message": str(error)}), 403
    except DebuggingExecutionError as error:
        return jsonify({"success": False, "message": str(error)}), 400

    return jsonify({"success": True, "execution": state}), 200


@debugging_bp.route("/plans/<int:plan_id>/execute", methods=["POST"])
@limiter.limit("10 per minute")
@jwt_required()
def execute_repair(plan_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    from app.services.debugging_execution_service import (
        DebuggingExecutionDenied,
        DebuggingExecutionError,
        DebuggingExecutionService,
    )

    try:
        state = DebuggingExecutionService.execute(plan_id, user.id)
    except LookupError as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except DebuggingExecutionDenied as error:
        return jsonify({"success": False, "message": str(error)}), 403
    except DebuggingExecutionError as error:
        return jsonify({"success": False, "message": str(error)}), 400

    return jsonify({"success": True, "execution": state}), 200


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------
@debugging_bp.route("/plans/<int:plan_id>/verify", methods=["POST"])
@limiter.limit("5 per minute")
@jwt_required()
def verify_repair(plan_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    error_text = _error_text()
    if error_text is None:
        return jsonify({
            "success": False,
            "message": "error_text is required",
        }), 400

    data = request.get_json(silent=True) or {}
    proposal_id = data.get("proposal_id")
    test_files = data.get("test_files")
    if not isinstance(test_files, list) or any(
        not isinstance(item, str) for item in test_files
    ):
        return jsonify({
            "success": False,
            "message": "test_files must be a list of strings",
        }), 400

    from app.services.debugging_plan_service import DebuggingPlanGenerator
    from app.services.patch_proposal_service import PatchProposalService
    from app.services.repair_verification_service import (
        RepairVerificationService,
    )

    record = DebuggingPlanGenerator.load(plan_id, user.id)
    if record is None:
        return jsonify({
            "success": False,
            "message": "Debugging plan not found",
        }), 404

    patched_files = {}
    if isinstance(proposal_id, str) and proposal_id:
        proposal = PatchProposalService.get(proposal_id, user.id)
        if proposal is None:
            return jsonify({
                "success": False,
                "message": "Patch proposal not found",
            }), 404
        patched_files = {
            patch["path"]: patch.get("content") or ""
            for patch in proposal.patches
            if patch.get("operation") in ("create", "update")
        }

    try:
        verification = RepairVerificationService(
            _repository_root() or None,
            timeout=min(300, int(data.get("timeout", 120) or 120)),
        ).verify(
            error_text=error_text,
            test_files=test_files,
            patched_files=patched_files,
            include_full_suite=bool(data.get("include_full_suite", False)),
            expected_fix_markers=(
                data.get("expected_fix_markers")
                if isinstance(data.get("expected_fix_markers"), list)
                else None
            ),
            plan_id=plan_id,
            proposal_id=(
                proposal_id if isinstance(proposal_id, str) else None
            ),
            approval_user_id=user.id,
            execution_status=(
                ((record.get("plan") or {}).get("execution") or {}).get(
                    "status"
                )
            ),
        )
    except Exception as error:
        logger.warning("Verification could not run", exc_info=True)
        return jsonify({
            "success": False,
            "message": f"Verification could not run: {type(error).__name__}",
        }), 503

    RepairVerificationService.persist(
        verification, plan_id=plan_id, user_id=user.id
    )

    return jsonify({
        "success": True,
        "verification": verification.to_dict(),
    }), 200
