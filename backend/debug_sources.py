from app import create_app
from app.extensions import db
from tests.test_data_research_document import _make_app, _TestContext, _post_workflow, build_data_research_document_fixture
import json

app = _make_app()
with _TestContext(app):
    fixture = build_data_research_document_fixture(app)
    status_code, data = _post_workflow(app, fixture['message'], fixture['user_id'], fixture['conversation_id'], fixture['uploaded_file_id'], fixture['knowledge_base_id'])
    print('sources:', data.get('sources', 'MISSING'))
    print('type:', type(data.get('sources', 'MISSING')))
    if isinstance(data.get('sources'), list):
        print('length:', len(data['sources']))
