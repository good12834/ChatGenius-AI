from app import create_app
from app.extensions import db
from tests.test_data_research_document import _make_app, _TestContext, _post_workflow, build_data_research_document_fixture
import json

app = _make_app()
with _TestContext(app):
    fixture = build_data_research_document_fixture(app)
    status_code, data = _post_workflow(app, fixture['message'], fixture['user_id'], fixture['conversation_id'], fixture['uploaded_file_id'], fixture['knowledge_base_id'])
    report = data.get('report', {})
    print('report:', json.dumps(report, indent=2, default=str)[:500])
    url = report.get('download_url', 'N/A')
    print('download_url:', url)
    # Check if user_id is in the URL
    uid = str(fixture['user_id'])
    print('user_id in url:', uid in url)
