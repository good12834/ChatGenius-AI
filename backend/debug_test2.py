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
    report = data.get('report', {})
    print('report download_url:', report.get('download_url', 'MISSING'))
    print('report file_name:', report.get('file_name', 'MISSING'))
    # Check if user_id is in the download_url
    uid = str(fixture['user_id'])
    print('user_id in url:', uid in report.get('download_url', ''))
