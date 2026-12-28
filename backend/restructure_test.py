#!/usr/bin/env python
import os
path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# The test_foreign_file_rejected_404 test has this structure:
# with _TestContext(app):
#     ...setup...
# [EXIT HERE - session removed]
# _post_workflow(...)  # <-- This is the problem: called after context exit
# assert status_code == 404

# I need to move the _post_workflow and assert INSIDE the with block.

# First, let me find the exact structure and replace it

old = '''    @patch("app.services.research_service.ResearchService.research")
    def test_foreign_file_rejected_404(self, mock_research):
        """Foreign (another user's) file_id is rejected with 404 pre-planning."""
        from app.models import UploadedFile as MUploadedFile

        app = _make_app()
        with _TestContext(app):
            # Create user 1 and their file
            user1 = _create_user(app, name="user-one", email=f"user1-{str(uuid.uuid4())[:8]}@example.com")
            conversation1 = _create_conversation(app, user1, title="User One Chat")

            csv_content = "name,score,city\nAlice,85,NYC\nBob,92,LA\n"
            csv_path = os.path.join(tempfile.gettempdir(), f"foreign-{str(uuid.uuid4())[:4]}.csv")

            with open(csv_path, "w", encoding="utf-8") as f:
                f.write(csv_content)

            uploaded1 = MUploadedFile(
                user_id=user1.id,
                conversation_id=conversation1.id,
                original_filename="sales.csv",
                stored_filename=f"stored_sales-{str(uuid.uuid4())[:4]}.csv",
                mime_type="text/csv",
                file_extension=".csv",
                size_bytes=len(csv_content.encode("utf-8")),
                storage_path=csv_path,
                status="ready",
            )
            db.session.add(uploaded1)
            db.session.commit()
            uploaded_file_id_1 = uploaded1.id

            # Create user 2 (different user) — trying to use user1's file should be rejected
            user2 = _create_user(app, name="user-two", email=f"user2-{str(uuid.uuid4())[:8]}@example.com")
            conversation2 = _create_conversation(app, user2, title="User Two Chat")

        # Try to use user1's file_id with user2's conversation — should get 404
        status_code, data = _post_workflow(
            app,
            "Analyze this data and research solar energy.",
            user2.id,
            conversation2.id,
            uploaded_file_id_1,  # Foreign file_id!
        )

        # Foreign file_id should be rejected with 404 pre-planning
        assert status_code == 404, f"Expected 404 for foreign file_id, got {status_code}: {data}"'''

new = '''    @patch("app.services.research_service.ResearchService.research")
    def test_foreign_file_rejected_404(self, mock_research):
        """Foreign (another user's) file_id is rejected with 404 pre-planning."""
        from app.models import UploadedFile as MUploadedFile

        app = _make_app()
        with _TestContext(app):
            # Create user 1 and their file
            user1 = _create_user(app, name="user-one", email=f"user1-{str(uuid.uuid4())[:8]}@example.com")
            conversation1 = _create_conversation(app, user1, title="User One Chat")

            csv_content = "name,score,city\nAlice,85,NYC\nBob,92,LA\n"
            csv_path = os.path.join(tempfile.gettempdir(), f"foreign-{str(uuid.uuid4())[:4]}.csv")

            with open(csv_path, "w", encoding="utf-8") as f:
                f.write(csv_content)

            uploaded1 = MUploadedFile(
                user_id=user1.id,
                conversation_id=conversation1.id,
                original_filename="sales.csv",
                stored_filename=f"stored_sales-{str(uuid.uuid4())[:4]}.csv",
                mime_type="text/csv",
                file_extension=".csv",
                size_bytes=len(csv_content.encode("utf-8")),
                storage_path=csv_path,
                status="ready",
            )
            db.session.add(uploaded1)
            db.session.commit()
            uploaded_file_id_1 = uploaded1.id

            # Create user 2 (different user) — trying to use user1's file should be rejected
            user2 = _create_user(app, name="user-two", email=f"user2-{str(uuid.uuid4())[:8]}@example.com")
            conversation2 = _create_conversation(app, user2, title="User Two Chat")

            # Use user1's file_id with user2's conversation — should get 404
            status_code, data = _post_workflow(
                app,
                "Analyze this data and research solar energy.",
                user2.id,
                conversation2.id,
                uploaded_file_id_1,  # Foreign file_id!
            )

            # Foreign file_id should be rejected with 404 pre-planning
            assert status_code == 404, f"Expected 404 for foreign file_id, got {status_code}: {data}"'''

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Restructured test_foreign_file_rejected_404 - moved _post_workflow inside context')
else:
    print('Pattern not found - checking for alternative structure')
    # Try to find just the test function
    idx = content.find('def test_foreign_file_rejected_404')
    if idx >= 0:
        print('Found test function at', idx)
        # Print surrounding context
        chunk = content[idx:idx+2000]
        print(chunk[:500])