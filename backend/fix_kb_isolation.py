#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'rb') as f:
    content = f.read()

# Pattern for test_knowledge_base_owner_isolation _post_workflow call
# Lines 1140-1151 have 8-space indent, need to move to 12-space

old_pattern = b'        # Try to use user1\'s KB_id with user2\'s conversation \xe2\x80\x94 should get 404\r\n        status_code, data = _post_workflow(\r\n            app,\r\n            \"Analyze this and research using the knowledge base.\",\r\n            user2.id,\r\n            conversation2.id,\r\n            None,  # no file_id\r\n            kb1_id,  # Foreign KB_id!\r\n        )\r\n\r\n        # Foreign KB_id should be rejected\r\n        assert status_code == 404, f\"Expected 404 for foreign KB_id, got {status_code}: {data}\"'

new_pattern = b'            # Try to use user1\'s KB_id with user2\'s conversation \xe2\x80\x94 should get 404\r\n            status_code, data = _post_workflow(\r\n                app,\r\n                \"Analyze this and research using the knowledge base.\",\r\n                user2.id,\r\n                conversation2.id,\r\n                None,  # no file_id\r\n                kb1_id,  # Foreign KB_id!\r\n            )\r\n\r\n            # Foreign KB_id should be rejected\r\n            assert status_code == 404, f\"Expected 404 for foreign KB_id, got {status_code}: {data}\"'

if old_pattern in content:
    new_content = content.replace(old_pattern, new_pattern)
    with open(path, 'wb') as f:
        f.write(new_content)
    print('Moved _post_workflow inside _TestContext for test_knowledge_base_owner_isolation')
    
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found')