#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

from app import create_app
from app.models import User
from flask_jwt_extended import create_access_token

app = create_app()
with app.app_context():
    # Create user
    user = User(name='test3', email='test3@example.com')
    user.set_password('testpass123')
    from app.extensions import db as _db
    _db.session.add(user)
    _db.session.commit()
    print('Created user:', user.id, user.name)
    
    # Create token
    token = create_access_token(identity=user.id)
    print('Token:', token[:60] + '...')
    
    # Make request with JWT
    with app.test_client() as client:
        response = client.post(
            '/api/agents/workflow',
            json={'conversation_id': 1, 'message': 'test'},
            headers={'Authorization': f'Bearer {token}'}
        )
        print('Response status:', response.status_code)
        print('Response data:', response.get_json())
