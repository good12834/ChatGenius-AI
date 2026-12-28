#!/usr/bin/env python
import os
path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'rb') as f:
    content = f.read()

# Replace the test_foreign_file_rejected_404 test to move _post_workflow inside the context
# Using exact byte pattern with \r\n line endings
old = b'''        # Create user 2 (different user) \xe2\x80\x94 trying to use user1\'s file should be rejected\r\n            user2 = _create_user(app, name="user-two", email=f"user2-{str(uuid.uuid4())[:8]}@example.com")\r\n            conversation2 = _create_conversation(app, user2, title="User Two Chat")\r\n\r\n        # Try to use user1\'s file_id with user2\'s conversation \xe2\x80\x94 should get 404\r\n        status_code, data = _post_workflow(\r\n            app,\r\n            "Analyze this data and research solar energy.",\r\n            user2.id,\r\n            conversation2.id,\r\n            uploaded_file_id_1,  # Foreign file_id!\r\n        )\r\n\r\n        # Foreign file_id should be rejected with 404 pre-planning\r\n        assert status_code == 404, f"Expected 404 for foreign file_id, got {status_code}: {data}"'''

new = b'''            # Create user 2 (different user) \xe2\x80\x94 trying to use user1\'s file should be rejected\r\n            user2 = _create_user(app, name="user-two", email=f"user2-{str(uuid.uuid4())[:8]}@example.com")\r\n            conversation2 = _create_conversation(app, user2, title="User Two Chat")\r\n\r\n            # Use user1's file_id with user2's conversation — should get 404\r\n            status_code, data = _post_workflow(\r\n                app,\r\n                "Analyze this data and research solar energy.",\r\n                user2.id,\r\n                conversation2.id,\r\n                uploaded_file_id_1,  # Foreign file_id!\r\n            )\r\n\r\n            # Foreign file_id should be rejected with 404 pre-planning\r\n            assert status_code == 404, f"Expected 404 for foreign file_id, got {status_code}: {data}"'''

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'wb') as f:
        f.write(new_content)
    # Verify py_compile works
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Fixed test_foreign_file_rejected_404 - _post_workflow now inside _TestContext')
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found')