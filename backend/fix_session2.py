#!/usr/bin/env python
import os
path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# Replace _post_workflow to create a new session and reload user
old = '''def _post_workflow(app, message, user_id, conversation_id, file_id, knowledge_base_id=None):
    \"\"\"Post to /api/agents/workflow with JWT auth and return (status_code, response_json).\"\"\"
    # Create JWT token for the user within application context
    # Reload user from session to avoid DetachedInstanceError
    from flask_jwt_extended import create_access_token as _create_token
    from app.models import User as MUser

    with app.app_context():
        # Ensure user is session-bound by reloading from database
        user = db.session.get(MUser, user_id)
        if user is None:
            raise ValueError(f"User {user_id} not found in database")
        token = _create_token(identity=str(user_id))
    headers = {\"Authorization\": f\"Bearer {token}\"}'''

new = '''def _post_workflow(app, message, user_id, conversation_id, file_id, knowledge_base_id=None):
    \"\"\"Post to /api/agents/workflow with JWT auth and return (status_code, response_json).\"\"\"
    # Create JWT token for the user within application context
    # Reload user from database to avoid DetachedInstanceError
    # ( _TestContext.__exit__ calls db.session.remove() which detaches objects )
    from flask_jwt_extended import create_access_token as _create_token
    from app.models import User as MUser
    from app.extensions import db as _db

    with app.app_context():
        # Create a fresh session to avoid DetachedInstanceError
        # from the removed session in _TestContext.__exit__
        session = _db.session()
        user = session.get(MUser, user_id)
        if user is None:
            raise ValueError(f"User {user_id} not found in database")
        token = _create_token(identity=str(user_id))
    headers = {\"Authorization\": f\"Bearer {token}\"}'''

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Fixed _post_workflow - new session reload')
else:
    print('Pattern not found')