#!/usr/bin/env python
import os
import json
import tempfile
import time

os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

from app import create_app
from app.extensions import db as _db
from app.models import User, UploadedFile, AgentRun, AgentRunTask, AgentResultRecord, GeneratedReport
from flask_jwt_extended import create_access_token
from werkzeug.datastructures import FileStorage
import io

app = create_app()
with app.app_context():
    # Create user (unique email to avoid duplicates)
    email = f'execution-test-{int(time.time())}@example.com'
    user = User(name='execution-test', email=email)
    user.set_password('testpass123')
    _db.session.add(user)
    _db.session.commit()

    token = create_access_token(identity=str(user.id))

    with app.test_client() as client:
        # === STEP 1: Upload CSV via the upload endpoint ===
        print('=== Step 1: Upload CSV via upload endpoint ===')
        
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
            headers={'Authorization': f'Bearer {token}'}
        )
        
        print(f'Upload status: {upload_response.status_code}')
        upload_data = upload_response.get_json()
        print(f'Upload response: {json.dumps(upload_data, indent=2)[:500]}')
        
        if not upload_data.get('success'):
            raise RuntimeError(f'Upload failed: {upload_data}')
        
        uploaded_file_id = upload_data['file']['id']
        print(f'Uploaded file ID: {uploaded_file_id}')

        # === STEP 2: Create conversation ===
        print('\n=== Step 2: Create conversation ===')
        conv_response = client.post('/api/conversations',
            json={'title': 'Research Test', 'is_group': False},
            headers={'Authorization': f'Bearer {token}'}
        )
        conv_data = conv_response.get_json()
        print(f'Conv status: {conv_response.status_code}')
        conversation_id = conv_data['conversation']['id']
        print(f'Created conversation: {conversation_id}')

        # === STEP 3: Call workflow endpoint with research message ===
        print('\n=== Step 3: Call workflow endpoint with research message ===')
        response = client.post(
            '/api/agents/workflow',
            json={
                'conversation_id': conversation_id,
                'message': 'Analyze this CSV data and research solar energy adoption trends',
                'file_id': uploaded_file_id
            },
            headers={'Authorization': f'Bearer {token}'}
        )

        print(f'HTTP status: {response.status_code}')
        data = response.get_json(silent=True) or {}
        print(f'Response: {json.dumps(data, indent=2, default=str)[:1500]}')

        if response.status_code not in (200, 201, 502):
            raise RuntimeError(
                f'Workflow did not succeed: {response.status_code}: {data}'
            )

        run_id = data.get('run_id')
        print(f'run_id from response: {run_id}')

        if run_id is None:
            raise RuntimeError('Response did not contain run_id')

        # === STEP 4: Inspect database records ===
        print('\n=== Step 4: Inspect database records ===')
        run = AgentRun.query.filter_by(
            id=run_id,
            user_id=user.id,
        ).one_or_none()

        print(f'AgentRun record:')
        if run is None:
            print(f'  Run not found')
        else:
            print(f'  id: {run.id}')
            print(f'  user_id: {run.user_id}')
            print(f'  status: {run.status}')
            print(f'  agent_count: {run.agent_count}')
            print(f'  completed_count: {run.completed_count}')
            print(f'  failed_count: {run.failed_count}')
            print(f'  skipped_count: {run.skipped_count}')

        if run is not None:
            # Inspect tasks - both DataAgent and ResearchAgent
            tasks = AgentRunTask.query.filter_by(run_id=run.id, user_id=user.id).all()
            print(f'\nAgentRunTask records ({len(tasks)}):')
            for task in tasks:
                print(f'  task id: {task.id}')
                print(f'  run_id: {task.run_id}')
                print(f'  user_id: {task.user_id}')
                print(f'  agent_name: {task.agent_name}')
                print(f'  step_id: {task.step_id}')
                print(f'  task (description): {task.task[:100] if task.task else None}')
                print(f'  status: {task.status}')
                print(f'  attempts: {task.attempts}')
                print(f'  duration_ms: {task.duration_ms}')
                print(f'  error: {task.error[:50] if task.error else None}')
                print(f'  depends_on: {task.depends_on}')
                if task.agent_name:
                    print(f'  -> Agent: {task.agent_name} status={task.status}')

            # Inspect agent result records
            from app.models import AgentResultRecord
            results = AgentResultRecord.query.filter_by(run_id=run.id).all()
            print(f'\nAgentResultRecord records ({len(results)}):')
            for r in results:
                print(f'  result id: {r.id}')
                print(f'  run_id: {r.run_id}')
                print(f'  task_id: {r.task_id}')
                print(f'  user_id: {r.user_id}')
                print(f'  agent_name: {r.agent_name}')
                print(f'  success: {r.success}')
                print(f'  answer (first 500): {r.answer[:500] if r.answer else None}')
                print(f'  data (first 200): {str(r.data)[:200] if r.data else None}')
                print(f'  error (first 200): {r.error[:200] if r.error else None}')
                print(f'  tools_used: {r.tools_used}')
                print(f'  duration_ms: {r.duration_ms}')
                print(f'  created_at: {r.created_at}')

            # Inspect executions
            from app.models import AgentExecutionRecord
            execs = AgentExecutionRecord.query.filter_by(run_id=run.id).all()
            print(f'\nAgentExecutionRecord records ({len(execs)}):')
            for ex in execs:
                print(f'  execution id: {ex.id}')
                print(f'  run_id: {ex.run_id}')
                print(f'  agent_name: {ex.agent_name}')
                print(f'  step_id: {ex.step_id}')
                print(f'  attempt: {ex.attempt}')
                print(f'  status: {ex.status}')
                print(f'  error (first 200): {ex.error[:200] if ex.error else None}')
                print(f'  duration_ms: {ex.duration_ms}')
                print(f'  started_at: {ex.started_at}')
                print(f'  finished_at: {ex.finished_at}')
                print(f'  created_at: {ex.created_at}')

            # Inspect GeneratedReport
            from app.models import GeneratedReport
            reports = GeneratedReport.query.filter_by(user_id=user.id).all()
            print(f'\nGeneratedReport records for user {user.id}:')
            for r in reports:
                print(f'  report id: {r.id}')
                print(f'  user_id: {r.user_id}')
                print(f'  title: {r.title}')
                print(f'  report_type: {r.report_type}')
                print(f'  file_name: {r.file_name}')
                print(f'  file_path: {r.file_path}')
                print(f'  status: {r.status}')
                print(f'  created_at: {r.created_at}')
                print(f'  document_ids: {r.document_ids}')
                print(f'  analysis_ids: {r.analysis_ids}')

            # Check PDF file existence
            if r.file_path:
                # Handle both relative and absolute paths
                pdf_path = r.file_path
                if not os.path.isabs(pdf_path):
                    pdf_path = os.path.join(basedir, pdf_path.lstrip('/'))
                else:
                    pdf_path = r.file_path
                print(f'\nPDF file path: {pdf_path}')
                print(f'PDF exists: {os.path.exists(pdf_path)}')
                if os.path.exists(full_pdf_path):
                    # Try to read PDF text
                    try:
                        from pypdf import PdfReader
                        pdf_reader = PdfReader(full_pdf_path)
                        pdf_text = '\n'.join(page.extract_text() or '' for page in pdf_reader.pages)
                        print(f'PDF pages: {len(pdf_reader.pages)}')
                        # Print first 1000 chars
                        print(f'PDF text (first 1000): {pdf_text[:1000]}')
                    except Exception as e:
                        print(f'PDF read error: {e}')