from app import create_app
from app.extensions import db
from app.models import User, Conversation, UploadedFile, KnowledgeBase, DocumentChunk, KnowledgeEntity, EntityRelationship, DocumentSession
from tests.test_data_research_document import _make_app, _TestContext, _post_workflow, build_data_research_document_fixture
import json

app = _make_app()
with _TestContext(app):
    fixture = build_data_research_document_fixture(app)
    status_code, data = _post_workflow(app, fixture['message'], fixture['user_id'], fixture['conversation_id'], fixture['uploaded_file_id'], fixture['knowledge_base_id'])
    print('Status:', status_code)
    print('report key:', json.dumps(data.get('report', 'MISSING'), indent=2)[:500])
    print('artifacts key:', json.dumps(data.get('artifacts', 'MISSING'), indent=2)[:500])
    print('run_id:', data.get('run_id', 'MISSING'))
