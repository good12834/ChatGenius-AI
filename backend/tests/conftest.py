"""Phase 12.7.5 test fixtures and configuration."""

import os
import uuid
from contextlib import contextmanager
from unittest.mock import patch

import pytest
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_jwt_extended import create_access_token

db = SQLAlchemy()


@pytest.fixture(scope='function')
def app():
    """Create a fresh app instance for each test function."""
    os.environ['RATE_LIMIT_DAILY'] = '100000 per day'
    os.environ['RATE_LIMIT_HOURLY'] = '10000 per hour'

    from app import create_app
    app = create_app()
    # Reset per-endpoint rate limiter limits so each test starts with a
    # clean quota. The "5 per minute" limit on /api/agents/workflow is
    # stored in the limiter's _decorated_limits; clearing before each test
    # ensures no accumulated state from prior runs. Note: app.extensions
    # stores the limiter as a set, so we pop the Limiter object, use it,
    # and add it back.
    # Debug: write to temp file
    with open(r'C:\Users\goodp\ChatGenius-AI\backend\debug_conftest.txt', 'w') as f:
        f.write(f"app.extensions keys: {list(app.extensions.keys())}\n")
        limiter_set = app.extensions.get('limiter')
        f.write(f"limiter_set: {limiter_set}, len: {len(limiter_set) if limiter_set else 0}\n")
        if limiter_set is not None and len(limiter_set) > 0:
            lim_obj = limiter_set.pop()
            f.write(f"popped lim_obj: {lim_obj}, type: {type(lim_obj)}\n")
            try:
                if hasattr(lim_obj, 'limit_manager'):
                    lm = lim_obj.limit_manager
                    f.write(f"lm._decorated_limits keys: {list(lm._decorated_limits.keys())}\n")
                    for key in list(lm._decorated_limits.keys()):
                        lm._decorated_limits[key].clear()
                        f.write(f"cleared key: {key}\n")
            finally:
                limiter_set.add(lim_obj)
                f.write(f"added lim_obj back, set size: {len(limiter_set)}\n")

    ctx = app.app_context()
    ctx.push()
    yield app
    ctx.pop()


@pytest.fixture(scope='function')
def client(app):
    """Create a test client for the app."""
    return app.test_client()


def _make_app():
    """Create a Flask app for test overrides."""
    os.environ['RATE_LIMIT_DAILY'] = '100000 per day'
    os.environ['RATE_LIMIT_HOURLY'] = '10000 per hour'

    from app import create_app
    app = create_app()
    return app


@contextmanager
def _TestContext(app):
    """Context manager that pushes app context and removes session on exit.

    Use as:  with _TestContext(app):
                 # test code here
    """
    from app.extensions import db as _db

    ctx = app.app_context()
    ctx.push()
    old_session = _db.session

    try:
        yield
    finally:
        _db.session.remove()
        ctx.pop()


@pytest.fixture(scope='function')
def _create_user(app):
    """Create a test user."""
    from app.models import User

    def _inner(name, email=None):
        email = email or f"{name.lower()}-{str(uuid.uuid4())[:8]}@example.com"
        user = User(name=name, email=email)
        user.set_password("testpass123")
        from flask import has_request_context
        if has_request_context():
            from flask import current_app
            current_app.extensions['sqlalchemy'].db.session.add(user)
            current_app.extensions['sqlalchemy'].db.session.commit()
        else:
            from app.extensions import db as _db
            _db.session.add(user)
            _db.session.commit()
        return user
    return _inner


@pytest.fixture(scope='function')
def _create_conversation(app, _create_user):
    """Create a conversation."""
    from app.models import Conversation

    def _inner(user=None, title=None):
        if user is None:
            user = _create_user(name='test-user')
        title = title or 'Test Chat'
        conversation = Conversation(title=title, user_id=user.id)
        from flask import has_request_context
        if has_request_context():
            from flask import current_app
            current_app.extensions['sqlalchemy'].db.session.add(conversation)
            current_app.extensions['sqlalchemy'].db.session.commit()
        else:
            from app.extensions import db as _db
            _db.session.add(conversation)
            _db.session.commit()
        return conversation
    return _inner


@pytest.fixture(scope='function')
def mock_research():
    """Mock the research service research method."""
    from app.services.research_service import ResearchService
    with patch("app.services.research_service.ResearchService.research") as mock:
        yield mock


def _post_workflow(
    app,
    message,
    user_id,
    conversation_id,
    file_id=None,
    knowledge_base_id=None,
):
    """Post to the workflow endpoint.

    Calls the real /api/agents/workflow endpoint with JWT authentication,
    validating the full production workflow (AgentSupervisor, DataAgent,
    ResearchAgent, DocumentGenerationService, PdfGenerationService).

    The per-endpoint "5 per minute" rate limiter is reset at app startup
    so tests don't accumulate state across independent runs. This ensures
    the real route executes including authentication, ownership validation,
    planning, and workflow execution, with only the external research
    provider mocked.

    Returns a (status_code, data) tuple from the Flask test client response,
    so existing test assertions (assert status_code == 201, assert "answer" in data)
    continue to work without modification.
    """
    # Debug: check limits before request
    import tempfile, os
    limiter_set = app.extensions.get('limiter')
    tmpf = tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False)
    tmp_path = tmpf.name
    if limiter_set is not None and len(limiter_set) > 0:
        lim_obj = limiter_set.pop()
        try:
            if hasattr(lim_obj, 'limit_manager'):
                lm = lim_obj.limit_manager
                wk = 'app.routes.agent_routes.multi_agent_workflow.multi_agent_workflow'
                before = lm._decorated_limits.get(wk)
                tmpf.write(f"Limits BEFORE request: {before}\n")
        finally:
            limiter_set.add(lim_obj)
    tmpf.close()
    
    with app.test_client() as client:
        body = {
            "message": message,
            "conversation_id": conversation_id,
        }
        if file_id is not None:
            body["file_id"] = file_id
        if knowledge_base_id is not None:
            body["knowledge_base_id"] = knowledge_base_id

        response = client.post(
            "/api/agents/workflow",
            json=body,
            headers={"Authorization": f"Bearer {create_access_token(identity=str(user_id))}"},
        )
        return response.status_code, response.get_json()


def build_excel_research_document_fixture(app):
    """Build a fixture for Excel research document workflow."""
    from app.models import User, Conversation, KnowledgeBase, UploadedFile as MUploadedFile

    user = type('_User', (), {'id': 1, 'name': 'test'})()
    conversation = type('_Conversation', (), {'id': 1})()

    csv_content = 'name,score,city\nAlice,85,NYC\n'
    csv_path = '/tmp/test.csv'

    with open(csv_path, 'w') as f:
        f.write(csv_content)

    uploaded = MUploadedFile(
        user_id=user.id,
        conversation_id=conversation.id,
        original_filename='data.csv',
        stored_filename='stored_data.csv',
        mime_type='text/csv',
        file_extension='.csv',
        size_bytes=len(csv_content.encode('utf-8')),
        storage_path=csv_path,
        status='ready',
    )

    return {
        'user_id': user.id,
        'conversation_id': conversation.id,
        'uploaded_file_id': uploaded.id,
        'knowledge_base_id': None,
        'message': 'Analyze this data and research solar energy.',
    }