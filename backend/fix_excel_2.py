#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_excel_research_pdf.py'

with open(path, 'r') as f:
    lines = f.readlines()

# The test function is at lines 564-598 (1-based)
# I need to:
# 1. Move the _post_workflow call and assertions from 8 ws to 12 ws inside the with block
# 2. Fix the "metadata" assertion to check "completeness" at data level

# Let me construct the new version of the test function
# I'll replace lines 564-598 (the test function body)

# The current structure (lines 564-598):
# Line 564:     def test_failed_research_graceful_degradation(self, mock_research):
# Line 565:         """When research fails, workflow degrades gracefully — still produces output."""
# Line 566:         app = _make_app()
# Line 567:         with _TestContext(app):
# Line 568:             fixture = build_excel_research_document_fixture(app)
# Line 569: 
# Line 570:             # Mock research provider — raise an exception to simulate failure
# Line 571:             mock_research.side_effect = RuntimeError("Provider quota exhausted")
# Line 572: 
# Line 573:             # Build fixture with knowledge base and uploaded file
# Line 574:             user_id_int = fixture["user_id"]
# Line 575:             conversation_id_int = fixture["conversation_id"]
# Line 576:             uploaded_file_id_int = fixture["uploaded_file_id"]
# Line 577:             knowledge_base_id = fixture["knowledge_base_id"]
# Line 578: 
#         # Use the Flask test client with auth to exercise the real workflow  ← THIS IS AT 8 WS, OUTSIDE WITH BLOCK
#         status_code, data = _post_workflow(app, fixture["message"], user_id_int, conversation_id_int, uploaded_file_id_int, knowledge_base_id)
# 
#         # Should still return 201 with partial status and available evidence
#         assert status_code == 201, f"Expected 201, got {status_code}: {data}"
#         assert "answer" in data, "Response should contain 'answer' even on research failure"
#         assert "sources" in data, "Response should contain 'sources' even on research failure"
#         assert "pdf_download_url" in data, "PDF should still be generatable even on research failure"
# 
#         # Verify partial completeness flag  ← BROKEN - checks metadata which doesn't exist
#         metadata = data.get("metadata", {})
#         assert "completeness" in metadata, "Metadata should contain 'completeness'"
#         # With research failed, completeness should be "partial" or similar
#         assert metadata["completeness"] in ("partial", "unknown", None), (
#             f"Completeness should be partial/unknown when research fails, got: {metadata["completeness"]}"
#         )
#
#         # Verify available evidence is preserved
#         assert len(data["answer"]) > 0, "Answer should preserve available evidence even when research fails"
#
#     def test_pdf_generation_real_content(self):

# New version: move _post_workflow inside _TestContext, fix metadata assertion
new_lines = lines[:563]  # Keep everything up to line 563 (before def)

# Add the new test function
new_test = '''    @patch("app.services.research_service.ResearchService.research")
    def test_failed_research_graceful_degradation(self, mock_research):
        """When research fails, workflow degrades gracefully — still produces output."""
        app = _make_app()
        with _TestContext(app):
            fixture = build_excel_research_document_fixture(app)

            # Mock research provider — raise an exception to simulate failure
            mock_research.side_effect = RuntimeError("Provider quota exhausted")

            # Build fixture with knowledge base and uploaded file
            user_id_int = fixture["user_id"]
            conversation_id_int = fixture["conversation_id"]
            uploaded_file_id_int = fixture["uploaded_file_id"]
            knowledge_base_id = fixture["knowledge_base_id"]

            # Use the Flask test client with auth to exercise the real workflow (no network calls)
            status_code, data = _post_workflow(app, fixture["message"], user_id_int, conversation_id_int, uploaded_file_id_int, knowledge_base_id)

            # Should still return 201 with partial status and available evidence
            assert status_code == 201, f"Expected 201, got {status_code}: {data}"
            assert "answer" in data, "Response should contain 'answer' even on failure"
            assert "sources" in data, "Response should contain 'sources' even on failure"
            assert "pdf_download_url" in data, "PDF should still be generatable even when research fails"

            # Verify partial completeness flag — completeness is at data level, not metadata
            assert "completeness" in data, "Data should contain completeness"
            # With failed dependencies, completeness should indicate partial status
            assert data["completeness"] in ("partial", "unknown", None), (
                f"Completeness should be partial/unknown when dependencies fail, got: {data["completeness"]}"
            )

            # Verify available evidence is preserved
            assert len(data["answer"]) > 0, "Answer should preserve available evidence even when research fails"

    def test_pdf_generation_real_content(self):'''

# Insert the new test function before test_pdf_generation_real_content
# Find the line index of "def test_pdf_generation_real_content"
for i in range(len(lines)):
    if 'def test_pdf_generation_real_content' in lines[i]:
        # Insert before this line
        new_lines = lines[:i] + [new_test] + lines[i:]
        break

with open(path, 'w') as f:
    f.writelines(new_lines)
print('Fixed test_failed_research_graceful_degradation - moved _post_workflow inside _TestContext')
import py_compile
try:
    py_compile.compile(path, doraise=True)
    print('Python compile: OK')
except py_compile.PyCompileError as e:
    print(f'Python compile error: {e}')
"