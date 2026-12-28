#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_excel_research_pdf.py'

with open(path, 'r') as f:
    content = f.read()

# The test_failed_research_graceful_degradation test has this structure:
# Line 564: def test_failed_research_graceful_degradation(self, mock_research):
# Line 565-567:     app = _make_app()
# Line 567:     with _TestContext(app):
# Line 568-578: fixture setup
# Line 579:     # Use the Flask test client with auth to exercise the real workflow (no network calls)
# Line 580:     status_code, data = _post_workflow(app, fixture["message"], user_id_int, conversation_id_int, uploaded_file_id_int, knowledge_base_id)
# Line 581: 1 ws (blank)
# Line 582-588: assertions
# Line 589-594: metadata/completeness assertions (BROKEN - metadata not in response)
#
# The _post_workflow at line 580 is at 8 ws, same as the with _TestContext at 567.
# I need to move lines 579-588 inside the with block at 12 ws indentation.

# First, let me find the exact boundaries
# The _post_workflow call is at lines 579-586 (roughly)
# The with _TestContext starts at line 567
# I need to move the _post_workflow and its asserts inside the with block

# Let me look at the exact content around these lines
# I'll replace the section from line 578 (blank line after fixture) to line 588 (last assertion before metadata)

# The section to move:
# Line 579: 8 ws: # Use the Flask test client with auth to exercise the real workflow (no network calls)
# Line 580: 8 ws: status_code, data = _post_workflow(app, fixture["message"], user_id_int, conversation_id_int, uploaded_file_id_int, knowledge_base_id)
# Line 581: 1 ws (blank)
# Line 582: 8 ws: # Should still return 201 with partial status and available evidence
# Line 583: 8 ws: assert status_code == 201, f"Expected 201, got {status_code}: {data}"
# Line 584: 8 ws: assert "answer" in data, "Response should contain 'answer'"
# Line 585: 8 ws: assert "sources" in data, "Response should contain 'sources'"
# Line 586: 8 ws: assert "pdf_download_url" in data, "PDF should still be generatable even when research fails"
# Line 587: 8 ws: assert "metadata" in data, "Response should contain 'metadata'"  ← BROKEN
# Line 588: 8 ws: # With research failed, completeness should be "partial" or "unknown"
# Line 589: 8 ws: metadata = data.get("metadata", {})
# Line 590: 8 ws: assert "completeness" in metadata, "Metadata should contain completeness"
# Line 591: 8 ws: assert metadata["completeness"] in ("partial", "unknown", None), ...
# Line 592-594: more assertions

# I need to move lines 579-588 (the _post_workflow and its immediate assertions)
# inside the with block, changing indentation from 8 ws to 12 ws.
# And I need to fix the "metadata" assertion since the workflow doesn't return "metadata".

# Actually, looking at the data research document test, the approach was:
# - Change "metadata" assertions to check "completeness" at the data level
# - Remove references to non-existent metadata keys

# Let me replace the entire test function section.

# I'll identify the test function by its unique markers
old = '''    @patch("app.services.research_service.ResearchService.research")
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

            # Verify partial completeness flag
            metadata = data.get("metadata", {})
            assert "completeness" in metadata, "Metadata should contain completeness"
            # With failed dependencies, completeness should indicate partial status
            assert metadata["completeness"] in ("partial", "unknown", None), (
                f"Completeness should be partial/unknown when dependencies fail, got: {metadata["completeness"]}"
            )

            # Verify available evidence is preserved
            assert len(data["answer"]) > 0, "Answer should preserve available evidence even when dependencies fail"

    @patch("app.services.research_service.ResearchService.research")'''

# The new version: move _post_workflow inside _TestContext, fix metadata assertion
new = '''    @patch("app.services.research_service.ResearchService.research")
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
            assert len(data["answer"]) > 0, "Answer should preserve available evidence even when dependencies fail"

    @patch("app.services.research_service.ResearchService.research")'''

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Fixed test_failed_research_graceful_degradation')
    
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found')