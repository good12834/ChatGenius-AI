#!/usr/bin/env python
with open(r'C:\Users\goodp\ChatGenius-AI\backend\tests\conftest.py', 'r') as f:
    content = f.read()

# Replace the _create_user fixture to include password hashing
old_create_user = """@pytest.fixture(scope='function')\ndef _create_user(app):\n    \"\"\"Create a test user.\"\"\"\n    from app.models import User\n\n    def _inner(name, email=None):\n        email = email or f\"{name.lower()}-{str(uuid.uuid4())[:8]}@example.com\"\n        user = User(name=name, email=email)\n        # Use the app context's session\n        from flask import has_request_context\n        if has_request_context():\n            from flask import current_app\n            current_app.extensions['sqlalchemy'].db.session.add(user)\n            current_app.extensions['sqlalchemy'].db.session.commit()\n        else:\n            from app.extensions import db as _db\n            _db.session.add(user)\n            _db.session.commit()\n        return user\n    return _inner"""

new_create_user = """@pytest.fixture(scope='function')\ndef _create_user(app):\n    \"\"\"Create a test user.\"\"\"\n    from app.models import User\n    from werkzeug.security import generate_password_hash\n\n    def _inner(name, email=None):\n        email = email or f\"{name.lower()}-{str(uuid.uuid4())[:8]}@example.com\"\n        user = User(name=name, email=email)\n        user.password_hash = generate_password_hash(\"testpass123\")\n        # Use the app context's session\n        from flask import has_request_context\n        if has_request_context():\n            from flask import current_app\n            current_app.extensions['sqlalchemy'].db.session.add(user)\n            current_app.extensions['sqlalchemy'].db.session.commit()\n        else:\n            from app.extensions import db as _db\n            _db.session.add(user)\n            _db.session.commit()\n        return user\n    return _inner"""

content = content.replace(old_create_user, new_create_user)

with open(r'C:\Users\goodp\ChatGenius-AI\backend\tests\conftest.py', 'w') as f:
    f.write(content)
print('Updated _create_user fixture')