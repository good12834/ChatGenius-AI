#!/usr/bin/env python
"""Ownership and access security test for GeneratedReport and PDF reports."""

import os
import json
import time

os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

from app import create_app
from app.extensions import db as _db
from app.models import User, GeneratedReport
from flask_jwt_extended import create_access_token
from werkzeug.datastructures import FileStorage
import io


def setup_users_and_report(app):
    """Create two users, upload a CSV, generate a report, return both users and report."""
    with app.app_context():
        # Create owner user
        owner_email = f'owner-{int(time.time())}@example.com'
        owner = User(name='Owner', email=owner_email)
        owner.set_password('testpass123')
        _db.session.add(owner)
        _db.session.commit()

        # Create non-owner user
        non_owner_email = f'nonowner-{int(time.time())}@example.com'
        non_owner = User(name='Non-Owner', email=non_owner_email)
        non_owner.set_password('testpass123')
        _db.session.add(non_owner)
        _db.session.commit()

        token_owner = create_access_token(identity=str(owner.id))
        token_non_owner = create_access_token(identity=str(non_owner.id))

        with app.test_client() as client:
            # Upload CSV
            csv_content = "name,score,city\nAlice,85,NYC\n"
            csv_bin = csv_content.encode('utf-8')
            file_storage = FileStorage(
                stream=io.BytesIO(csv_bin),
                filename='data.csv',
                content_type='text/csv'
            )
            upload_response = client.post(
                '/api/uploads',
                data={'file': (file_storage, 'data.csv'), 'conversation_id': ''},
                content_type='multipart/form-data',
                headers={'Authorization': f'Bearer {token_owner}'}
            )
            assert upload_response.status_code == 201, f'Upload failed: {upload_response.get_json()}'
            uploaded_file_id = upload_response.get_json()['file']['id']

            # Create conversation
            conv_response = client.post('/api/conversations',
                json={'title': 'Ownership Test', 'is_group': False},
                headers={'Authorization': f'Bearer {token_owner}'}
            )
            conversation_id = conv_response.get_json()['conversation']['id']

            # Call workflow to generate report
            response = client.post(
                '/api/agents/workflow',
                json={
                    'conversation_id': conversation_id,
                    'message': 'Analyze this CSV data and research solar energy adoption trends',
                    'file_id': uploaded_file_id
                },
                headers={'Authorization': f'Bearer {token_owner}'}
            )
            assert response.status_code in (200, 201), f'Workflow failed: {response.status_code}: {response.get_json()}'
            data = response.get_json()
            # Try to find report ID from response
            report_id = None
            if 'report' in data:
                report_id = data['report'].get('id')
            if not report_id:
                # Check GeneratedReport in DB
                report = GeneratedReport.query.filter_by(user_id=owner.id).first()
                if report:
                    report_id = report.id

            # Also check GeneratedReport in DB
            report = GeneratedReport.query.filter_by(user_id=owner.id).first()
            assert report is not None, 'GeneratedReport not found for owner'

            return owner, non_owner, token_owner, token_non_owner, report_id, report


def test_ownership_basic(app):
    """Test basic ownership: owner can, non-owner cannot."""
    print('=== Test: Basic Ownership ===')
    owner, non_owner, token_owner, token_non_owner, report_id, report = setup_users_and_report(app)

    with app.test_client() as client:
        # Owner retrieves specific report download endpoint
        print(f'Owner retrieves report {report_id} via download endpoint:')
        resp = client.get(f'/api/agents/reports/{report_id}', headers={'Authorization': f'Bearer {token_owner}'})
        print(f'  Status: {resp.status_code}')
        if resp.status_code == 200:
            print(f'  Content type: {resp.content_type}')
            print(f'  PDF bytes: {len(resp.data)}')
            print(f'  PDF filename from headers: {resp.headers.get("Content-Disposition", "N/A")}')

        # Non-owner retrieves report (should fail - 404 or 403)
        print(f'\nNon-owner retrieves report {report_id}:')
        resp = client.get(f'/api/agents/reports/{report_id}', headers={'Authorization': f'Bearer {token_non_owner}'})
        print(f'  Status: {resp.status_code}')
        if resp.status_code in (403, 404):
            print(f'  Non-owner correctly denied access')

        # Non-owner downloads PDF (should fail)
        print(f'\nNon-owner downloads PDF {report_id}:')
        pdf_resp = client.get(f'/api/agents/reports/{report_id}', headers={'Authorization': f'Bearer {token_non_owner}'}, follow_redirects=False)
        print(f'  Status: {pdf_resp.status_code}')
        if pdf_resp.status_code in (403, 404):
            print(f'  Non-owner correctly denied PDF download')

        # Unauthenticated access
        print(f'\nUnauthenticated access to report {report_id}:')
        resp = client.get(f'/api/agents/reports/{report_id}')
        print(f'  Status: {resp.status_code}')
        if resp.status_code == 401:
            print(f'  Unauthenticated correctly denied')

        # Invalid report ID
        print(f'\nInvalid report ID:')
        resp = client.get('/api/agents/reports/999999', headers={'Authorization': f'Bearer {token_owner}'})
        print(f'  Status: {resp.status_code}')
        if resp.status_code == 404:
            print(f'  Invalid report ID returns 404')

    print('\n=== Ownership test complete ===')


if __name__ == '__main__':
    app = create_app()
    test_ownership_basic(app)
