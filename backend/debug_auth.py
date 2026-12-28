#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')
import sys
sys.path.insert(0, '.')

from app import create_app
from flask_jwt_extended import create_access_token, get_jwt_identity
from app.extensions import db
from app.models import User

app = create_app()
with app.app_context():
    # Get a known user
    user = User.query.filter_by(name='test-user').first()
    print(f'User: id={user.id}, name={user.name}, email={user.email}, is_active={user.is_active}')
    
    # Create token
    token = create_access_token(identity=user.id)
    print(f'Token created successfully')
    
    # Get identity from the created token (within app context)
    with app.app_context():
        identity = get_jwt_identity()
        print(f'Identity from token: {identity}')
    
    # Now try the client approach
    with app.test_client() as client:
        # Login-like flow
        response = client.post('/api/auth/login', json={
            'email': user.email,
            'password': 'testpass123'
        })
        print(f'Login response: {response.status_code}')
        if response.status_code == 200:
            data = response.get_json()
            token_from_login = data.get('access_token', '')
            print(f'Token from login: {token_from_login[:50]}...')
            
            # Get identity from the login token
            with app.test_request_context():
                identity_from_login = get_jwt_identity()
                print(f'Identity from login token: {identity_from_login}')
            
            # Now try the workflow
            workflow_response = client.post(
                '/api/agents/workflow',
                json={'conversation_id': 1, 'message': 'test'},
                headers={'Authorization': f'Bearer {token_from_login}'}
            )
            print(f'Workflow response: {workflow_response.status_code}')
            wdata = workflow_response.get_json()
            print(f'Workflow data: {str(wdata)[:200] if wdata else None}')
            
            # Also try with the directly created token
            print()
            print('--- Trying directly created token ---')
            workflow_response2 = client.post(
                '/api/agents/workflow',
                json={'conversation_id': 1, 'message': 'test'},
                headers={'Authorization': f'Bearer {token}'}
            )
            print(f'Workflow response (direct token): {workflow_response2.status_code}')
            wdata2 = workflow_response2.get_json()
            print(f'Workflow data (direct token): {str(wdata2)[:200] if wdata2 else None}')