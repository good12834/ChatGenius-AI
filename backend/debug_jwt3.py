#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

from app import create_app
from app.models import User
from app.extensions import db as _db
from flask_jwt_extended import create_access_token, JWTManager

app = create_app()
# Disable CSRF for testing
app.config['JWT_CSRF_IN_COOKIES'] = False
app.config['JWT_CSRF_CHECK_FORM'] = False

with app.app_context():
    # Create user
    user = User(name='csrf-test2', email='csrf2@example.com')
    user.set_password('testpass123')
    _db.session.add(user)
    _db.session.commit()
    print('Created user:', user.id)
    
    # Initialize JWT
    jwt = JWTManager(app)
    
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
