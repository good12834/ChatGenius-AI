"""Test fixtures and helpers for Phase 12.7.5 multi-agent acceptance testing.

Provides seeded users, conversations, uploaded files (CSV/XLSX under upload root),
knowledge bases with ready embedded chunks/entities/relationships, and document
sessions so multi-agent workflows have real data to work with without network
calls or external dependencies.
"""

import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone

from unittest.mock import patch

import pandas as pd
import numpy as np

# Ensure backend on path
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import (
    User,
    Conversation,
    UploadedFile,
    KnowledgeBase,
    KnowledgeEntity,
    EntityRelationship,
    DocumentChunk,
    DocumentSession,
    AgentRun,
    AgentRunTask,
    Message,
)
from app.services.data_analysis_service import DataAnalysisService
from app.services.file_service import is_path_inside_upload_root


def _make_app(test_overrides=None):
    """Create a Flask app with test configuration."""
    app = create_app()
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
        SECRET_KEY="test-secret-key",
        GEMINI_ENABLED=False,
        OLLAMA_ENABLED=False,
        AGENT_ADAPTIVE_PLANNING=False,
        AGENT_CORRECTION_ROUNDS=0,
        AGENT_EVIDENCE_REQUESTS=0,
        AGENT_MAX_AGENT_RETRIES=0,
        CODING_AGENT_RUN_TESTS=False,
    )
    if test_overrides:
        app.config.update(test_overrides)
    return app


def _create_user(app, name="test-user", email="test@example.com"):
    """Create and return a test user."""
    with app.app_context():
        user = User(
            name=name,
            email=email,
            password_hash="hashed",
            is_active=True,
        )
        db.session.add(user)
        db.session.commit()
        return user


def _create_conversation(app, user, title="New Chat"):
    """Create and return a test conversation."""
    with app.app_context():
        conversation = Conversation(
            title=title,
            user_id=user.id,
        )
        db.session.add(conversation)
        db.session.commit()
        return conversation


def _create_csv_upload(app, user, conversation, filename="sales.csv"):
    """Create a CSV file under the upload root and return an UploadedFile record.

    The file is written to a temp directory that is configured as the
    UPLOAD_FOLDER, ensuring is_path_inside_upload_root passes.
    """
    with app.app_context():
        tmp_dir = tempfile.mkdtemp()
        os.environ["UPLOAD_FOLDER"] = tmp_dir

        # Ensure upload root exists
        os.makedirs(tmp_dir, exist_ok=True)

        csv_path = os.path.join(tmp_dir, filename)
        df = pd.DataFrame(
            {
                "name": ["Alice", "Bob", "Carol", "Dave"],
                "score": [10, 20, 15, 25],
                "city": ["Tel Aviv", "Haifa", "Jerusalem", "Tel Aviv"],
            }
        )
        df.to_csv(csv_path, index=False)

        storage_path = csv_path

        uploaded = UploadedFile(
            user_id=user.id,
            conversation_id=conversation.id,
            original_filename=filename,
            stored_filename="stored_" + filename,
            mime_type="text/csv",
            file_extension=".csv",
            size_bytes=os.path.getsize(csv_path),
            storage_path=storage_path,
            status="ready",
        )
        db.session.add(uploaded)
        db.session.commit()

        # Verify path is inside upload root
        assert is_path_inside_upload_root(storage_path), (
            f"Path {storage_path} not inside upload root {tmp_dir}"
        )

        return uploaded


def _create_xlsx_upload(app, user, conversation, filename="sales.xlsx"):
    """Create an XLSX file under the upload root and return an UploadedFile record."""
    with app.app_context():
        tmp_dir = tempfile.mkdtemp()
        os.environ["UPLOAD_FOLDER"] = tmp_dir

        os.makedirs(tmp_dir, exist_ok=True)

        xlsx_path = os.path.join(tmp_dir, filename)
        df = pd.DataFrame(
            {
                "product": ["Widget A", "Widget B", "Widget C"],
                "quantity": [100, 200, 150],
                "price": [9.99, 19.99, 14.50],
            }
        )
        df.to_excel(xlsx_path, index=False)

        storage_path = xlsx_path

        uploaded = UploadedFile(
            user_id=user.id,
            conversation_id=conversation.id,
            original_filename=filename,
            stored_filename="stored_" + filename,
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            file_extension=".xlsx",
            size_bytes=os.path.getsize(xlsx_path),
            storage_path=storage_path,
            status="ready",
        )
        db.session.add(uploaded)
        db.session.commit()

        assert is_path_inside_upload_root(storage_path), (
            f"Path {storage_path} not inside upload root {tmp_dir}"
        )

        return uploaded


def _setup_knowledge_base_with_content(app, user, conversation):
    """Set up a knowledge base with embedded chunks, entities, and relationships.

    Returns the knowledge_base_id for use in agent contexts.
    """
    with app.app_context():
        # Create knowledge base
        knowledge_base = KnowledgeBase(
            name="Market Research KB",
            description="Contains market research reports and entity data",
            user_id=user.id,
        )
        db.session.add(knowledge_base)
        db.session.commit()

        # Create embedded chunks with content and embeddings
        chunk_contents = [
            "Solaris Energy reported Q3 revenue of $4.2M, up 15% YoY.",
            "Solaris Energy's main competitor is HelioTech, with Q3 revenue of $3.8M.",
            "Solaris Energy filed 3 patents this year related to solar panel efficiency.",
            "The solar industry grew 8% globally in 2024 driven by residential installations.",
            "HelioTech announced a new partnership with GeoPower for hybrid systems.",
        ]

        chunks = []
        for i, content in enumerate(chunk_contents):
            embedding = (
                np.random.rand(768).tolist()
                if hasattr(np, "rand")
                else [float(x) for x in content[:768]]
            )
            chunk = DocumentChunk(
                uploaded_file_id=None,  # KB chunks are not tied to a file
                user_id=user.id,
                chunk_index=i,
                content=content,
                embedding=embedding,
                token_estimate=len(content.split()),
                page_number=i + 1,
            )
            db.session.add(chunk)
            chunks.append(chunk)

        db.session.commit()

        # Create entities
        entities = [
            {"name": "Solaris Energy", "entity_type": "ORGANIZATION"},
            {"name": "HelioTech", "entity_type": "ORGANIZATION"},
            {"name": "solar panel", "entity_type": "PRODUCT"},
            {"name": "residential installation", "entity_type": "EVENT"},
        ]

        for i, ent in enumerate(entities):
            normalized = ent["name"].lower().replace(" ", "_")
            entity = KnowledgeEntity(
                user_id=user.id,
                knowledge_base_id=knowledge_base.id,
                name=ent["name"],
                normalized_name=normalized,
                entity_type=ent["entity_type"],
                description=f"Entity: {ent['name']}",
            )
            db.session.add(entity)

        db.session.commit()

        # Create entity relationships
        relationships = [
            {
                "source_entity_name": "Solaris Energy",
                "target_entity_name": "HelioTech",
                "relationship_type": "COMPETES_WITH",
                "description": "Solaris Energy and HelioTech are rival companies in the solar energy market.",
            },
            {
                "source_entity_name": "Solaris Energy",
                "target_entity_name": "solar panel",
                "relationship_type": "MANUFACTURES",
                "description": "Solaris Energy manufactures solar panels for residential and commercial use.",
            },
        ]

        for rel in relationships:
            source = KnowledgeEntity.query.filter_by(
                user_id=user.id, knowledge_base_id=knowledge_base.id, name=rel["source_entity_name"]
            ).first()
            target = KnowledgeEntity.query.filter_by(
                user_id=user.id, knowledge_base_id=knowledge_base.id, name=rel["target_entity_name"]
            ).first()

            if source and target:
                relationship = EntityRelationship(
                    user_id=user.id,
                    knowledge_base_id=knowledge_base.id,
                    source_entity_id=source.id,
                    target_entity_id=target.id,
                    relationship_type=rel["relationship_type"],
                    description=rel["description"],
                )
                db.session.add(relationship)

        db.session.commit()

        # Create document session linking conversation to knowledge base
        # (KB is not tied to a specific uploaded file, but we create a session record)
        session = DocumentSession(
            conversation_id=conversation.id,
            uploaded_file_id=None,
        )
        db.session.add(session)
        db.session.commit()

        return knowledge_base.id


def _create_agent_context(
    app,
    user,
    conversation,
    message,
    metadata=None,
    requested_model="auto",
):
    """Create a ready-to-use AgentContext for multi-agent testing."""
    from app.agents.multi_agent.agent_context import AgentContext

    if metadata is None:
        metadata = {}

    return AgentContext(
        user_id=user.id,
        conversation_id=conversation.id,
        message=message,
        requested_model=requested_model,
        metadata=metadata,
    )


# ---------------------------------------------------------------------------
# Convenience: seeded data builders for common workflow patterns
# ---------------------------------------------------------------------------

def build_data_research_document_fixture(
    app=None,
    user_name="test-user",
    user_email="test@example.com",
    csv_filename="sales.csv",
    kb_name="Market Research KB",
):
    """Build a full fixture for data → research → document workflow.

    Returns a dict with:
    - app: the Flask app
    - user: the test User
    - conversation: the test Conversation
    - uploaded_file: the CSV UploadedFile (ready status)
    - knowledge_base_id: the KB id, or None if not configured
    - context: AgentContext for the request
    - message: the original request message
    """
    if app is None:
        app = _make_app()

    user = _create_user(app, name=user_name, email=user_email)
    conversation = _create_conversation(app, user)

    uploaded_file = _create_csv_upload(app, user, conversation, filename=csv_filename)

    # Always set up a KB so knowledge-agent tests have entities/chunks
    kb_id = _setup_knowledge_base_with_content(app, user, conversation)

    message = (
        f"Analyze the {csv_filename} data, research the latest market trends, "
        f"and generate a PDF report."
    )

    context = _create_agent_context(
        app,
        user,
        conversation,
        message,
        metadata={
            "knowledge_base_id": kb_id,
            "file_id": uploaded_file.id,
        },
    )

    return {
        "app": app,
        "user": user,
        "conversation": conversation,
        "uploaded_file": uploaded_file,
        "knowledge_base_id": kb_id,
        "context": context,
        "message": message,
    }


def build_excel_research_pdf_fixture(
    app=None,
    user_name="test-user",
    user_email="test@example.com",
    xlsx_filename="sales.xlsx",
    kb_name="Market Research KB",
):
    """Build a full fixture for Excel → research → PDF report workflow.

    Returns a dict mirroring the structure of build_data_research_document_fixture
    but with an XLSX upload instead of CSV.
    """
    if app is None:
        app = _make_app()

    user = _create_user(app, name=user_name, email=user_email)
    conversation = _create_conversation(app, user)

    uploaded_file = _create_xlsx_upload(app, user, conversation, filename=xlsx_filename)

    kb_id = _setup_knowledge_base_with_content(app, user, conversation)

    message = (
        f"Analyze the {xlsx_filename} data, research Solaris Energy "
        f"market trends, and generate a PDF report."
    )

    context = _create_agent_context(
        app,
        user,
        conversation,
        message,
        metadata={
            "knowledge_base_id": kb_id,
            "file_id": uploaded_file.id,
        },
    )

    return {
        "app": app,
        "user": user,
        "conversation": conversation,
        "uploaded_file": uploaded_file,
        "knowledge_base_id": kb_id,
        "context": context,
        "message": message,
    }


def build_coding_debugging_fixture(
    app=None,
    user_name="test-user",
    user_email="test@example.com",
    message="Analyze this Python code and debug the function calculate_total:",
):
    """Build a minimal fixture for coding → debugging → repair workflow."""
    if app is None:
        app = _make_app()

    user = _create_user(app, name=user_name, email=user_email)
    conversation = _create_conversation(app, user)

    message = message.strip()
    if not message.endswith("."):
        message += "."

    context = _create_agent_context(app, user, conversation, message)

    return {
        "app": app,
        "user": user,
        "conversation": conversation,
        "context": context,
        "message": message,
    }


# ---------------------------------------------------------------------------
# Module-level test data builders (called at import time for convenience)
# ---------------------------------------------------------------------------

# These are intentionally not executed at import; they are callables that
# create fresh test data per test function.  Import and call them in test
# functions as needed.

__all__ = [
    "_make_app",
    "_create_user",
    "_create_conversation",
    "_create_csv_upload",
    "_create_xlsx_upload",
    "_setup_knowledge_base_with_content",
    "_create_agent_context",
    "build_data_research_document_fixture",
    "build_excel_research_pdf_fixture",
    "build_coding_debugging_fixture",
]
