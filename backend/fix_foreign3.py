#!/usr/bin/env python
import os
path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r', newline='') as f:
    content = f.read()

# Replace the test_foreign_file_rejected_404 test to move _post_workflow inside the context
old = """            # Create user 2 (different user) — trying to use user1's file should be rejected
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
        assert status_code == 404, f"Expected 404 for foreign file_id, got {status_code}: {data}""""

new = """            # Create user 2 (different user) — trying to use user1's file should be rejected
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
            assert status_code == 404, f"Expected 404 for foreign file_id, got {status_code}: {data}""""

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'w', newline='') as f:
        f.write(new_content)
    print('Fixed test_foreign_file_rejected_404 - _post_workflow now inside _TestContext')
else:
    print('Pattern not found')
    # Try to find what's actually there
    idx = content.find('Create user 2 (different user)')
    if idx >= 0:
        print('Found at', idx)
        print(repr(content[idx:idx+200]))