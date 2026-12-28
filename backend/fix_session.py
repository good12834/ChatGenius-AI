#!/usr/bin/env python
import os
path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# Replace _post_workflow to reload user from session
old = '''def _post_workflow(app, message, user_id, conversation_id, file_id, knowledge_base_id=None):
    \"\"\"Post to /api/agents/workflow with JWT auth and return (status_code, response_json).\"\"\"
    # Create JWT token for the user within application context
    from flask_jwt_extended import create_access_token as _create_token

    with app.app_context():
        token = _create_token(identity=str(user_id))
    headers = {\"Authorization\": f\"Bearer {token}\"}'''

new = '''def _post_workflow(app, message, user_id, conversation_id, file_id, knowledge_base_id=None):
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

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Fixed _post_workflow - session-bound user reload')
else:
    print('Pattern not found - checking current state')
    # Check what's there
    idx = content.find('def _post_workflow')
    if idx >= 0:
        print('Found _post_workflow at', idx)
        print(content[idx:idx+500])