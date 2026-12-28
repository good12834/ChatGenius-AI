#!/usr/bin/env python
import os

os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

path = r'tests\test_excel_research_pdf.py'
with open(path, 'r') as f:
    content = f.read()

# Find the test function boundaries
old_test_start = content.find('    def test_failed_research_graceful_degradation(self, mock_research):')
old_test_end = content.find('    def test_pdf_generation_real_content(self):', old_test_start)

if old_test_start >= 0 and old_test_end >= 0:
    old_test_body = content[old_test_start:old_test_end]
    
    # New test function body - move _post_workflow inside _TestContext, fix metadata assertion
    new_test_body = '''    @patch("app.services.research_service.ResearchService.research")\n    def test_failed_research_graceful_degradation(self, mock_research):\n        \"\"\"When research fails, workflow degrades gracefully — still produces output.\"\"\"\n        app = _make_app()\n        with _TestContext(app):\n            fixture = build_excel_research_document_fixture(app)\n\n            # Mock research provider — raise an exception to simulate failure\n            mock_research.side_effect = RuntimeError(\"Provider quota exhausted\")\n\n            # Build fixture with knowledge base and uploaded file\n            user_id_int = fixture[\"user_id\"]\n            conversation_id_int = fixture[\"conversation_id\"]\n            uploaded_file_id_int = fixture[\"uploaded_file_id\"]\n            knowledge_base_id = fixture[\"knowledge_base_id\"]\n\n            # Use the Flask test client with auth to exercise the real workflow (no network calls)\n            status_code, data = _post_workflow(app, fixture[\"message\"], user_id_int, conversation_id_int, uploaded_file_id_int, knowledge_base_id)\n\n            # Should still return 201 with partial status and available evidence\n            assert status_code == 201, f\"Expected 201, got {status_code}: {data}\"\n            assert \"answer\" in data, \"Response should contain 'answer' even on failure\"\n            assert \"sources\" in data, \"Response should contain 'sources' even on failure\"\n            assert \"pdf_download_url\" in data, \"PDF should still be generatable even when research fails\"\n\n            # Verify partial completeness flag — completeness is at data level, not metadata\n            assert \"completeness\" in data, \"Data should contain completeness\"\n            # With failed dependencies, completeness should indicate partial status\n            assert data[\"completeness\"] in (\"partial\", \"unknown\", None), (\n                f\"Completeness should be partial/unknown when dependencies fail, got: {data['completeness']}\"\n            )\n\n            # Verify available evidence is preserved\n            assert len(data[\"answer\"]) > 0, \"Answer should preserve available evidence even when research fails\"\n\n    def test_pdf_generation_real_content(self):''')
    
    new_content = content[:old_test_start] + new_test_body + content[old_test_end:]
    
    with open(path, 'w') as f:
        f.write(new_content)
    print('Replaced test_failed_research_graceful_degradation')
    print('Old body length:', len(old_test_body))
    print('New body length:', len(new_test_body))
else:
    print('Could not find boundaries: start=%d, end=%d' % (old_test_start, old_test_end))
    # Debug: show what we found
    if old_test_start < 0:
        print('Could not find start marker')
    if old_test_end < 0:
        print('Could not find end marker (start=%d)' % old_test_start)