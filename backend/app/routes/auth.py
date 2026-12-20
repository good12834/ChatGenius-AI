
from flask import Blueprint, request, jsonify
from flask_jwt_extended import (
    create_access_token,
    jwt_required,
    get_jwt,
    get_jwt_identity
)
from email_validator import validate_email, EmailNotValidError
from sqlalchemy import func, select

from app.extensions import db, limiter
from app.models import User, TokenBlocklist

auth_bp = Blueprint("auth", __name__)


def get_current_user():
    user_id = get_jwt_identity()

    try:
        return db.session.get(User, int(user_id))
    except (ValueError, TypeError):
        return None


def create_auth_response(user):
    token = create_access_token(
        identity=str(user.id),
        additional_claims={
            "role": user.role
        }
    )

    return {
        "success": True,
        "message": "Authentication successful",
        "access_token": token,
        "user": user.to_dict()
    }


# ---------------------------------
# REGISTER
# ---------------------------------

@auth_bp.route("/register", methods=["POST"])
@limiter.limit("5 per minute")
def register():

    data = request.get_json(silent=True) or {}

    name = data.get("name", "").strip()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")

    if not all(isinstance(value, str) for value in [
        name, email, password
    ]):
        return jsonify({
            "success": False,
            "message": "Invalid input types"
        }), 400

    if not name or not email or not password:
        return jsonify({
            "success": False,
            "message": "All fields are required"
        }), 400

    if len(name) > 100:
        return jsonify({
            "success": False,
            "message": "Name must not exceed 100 characters"
        }), 400

    if len(password) < 8 or len(password) > 128:
        return jsonify({
            "success": False,
            "message": "Password must be between 8 and 128 characters"
        }), 400

    try:
        validated_email = validate_email(
            email,
            check_deliverability=False
        )
        email = validated_email.normalized.lower()

    except EmailNotValidError:
        return jsonify({
            "success": False,
            "message": "Please provide a valid email address"
        }), 400

    existing_user = db.session.scalar(
        select(User).where(
            func.lower(User.email) == email
        )
    )

    if existing_user:
        return jsonify({
            "success": False,
            "message": "An account with this email already exists"
        }), 409

    user = User(
        name=name,
        email=email,
        role="user"
    )

    user.set_password(password)

    try:
        db.session.add(user)
        db.session.commit()

        return jsonify(
            create_auth_response(user)
        ), 201

    except Exception:
        db.session.rollback()

        return jsonify({
            "success": False,
            "message": "Could not create your account"
        }), 500


# ---------------------------------
# LOGIN
# ---------------------------------

@auth_bp.route("/login", methods=["POST"])
@limiter.limit("5 per minute")
def login():

    data = request.get_json(silent=True) or {}

    email = data.get("email", "")
    password = data.get("password", "")

    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({
            "success": False,
            "message": "Invalid input"
        }), 400

    email = email.strip().lower()

    if not email or not password:
        return jsonify({
            "success": False,
            "message": "Email and password are required"
        }), 400

    user = db.session.scalar(
        select(User).where(
            func.lower(User.email) == email
        )
    )

    if (
        not user
        or not user.is_active
        or not user.check_password(password)
    ):
        return jsonify({
            "success": False,
            "message": "Invalid email or password"
        }), 401

    return jsonify(
        create_auth_response(user)
    ), 200


# ---------------------------------
# CURRENT USER
# ---------------------------------

@auth_bp.route("/me", methods=["GET"])
@jwt_required()
def get_profile():

    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User account not found or inactive"
        }), 404

    return jsonify({
        "success": True,
        "user": user.to_dict()
    }), 200


# ---------------------------------
# LOGOUT
# ---------------------------------

@auth_bp.route("/logout", methods=["POST"])
@jwt_required()
def logout():

    token_data = get_jwt()

    revoked_token = TokenBlocklist(
        jti=token_data["jti"]
    )

    try:
        db.session.add(revoked_token)
        db.session.commit()

        return jsonify({
            "success": True,
            "message": "Successfully logged out"
        }), 200

    except Exception:
        db.session.rollback()

        return jsonify({
            "success": False,
            "message": "Could not complete logout"
        }), 500
