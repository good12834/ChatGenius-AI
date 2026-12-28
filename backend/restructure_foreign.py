#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'rb') as f:
    content = f.read()

# We need to move lines 1087-1097 (the _post_workflow call and assert)
# from outside the with block (8 spaces) to inside (12 spaces)

# Current structure (bytes):
# Line 1086: 1 leading ws (empty/blank)
# Line 1087: 8 leading ws - comment
# Line 1088: 8 leading ws - _post_workflow(
# ...
# Line 1096: 8 leading ws - assert
# Line 1097: 8 leading ws - assert text

# Target structure: move these inside the with block at 12 spaces indent

# First, let me find the exact bytes to replace
# The section to move is from line 1087 to 1097
# And the blank line at 1086 needs to be kept or removed

# Actually, let me just replace the whole test function section

# The section from line 1057 to 1097 (with block content)
# Need to move lines 1087-1097 from 8-space indent to 12-space indent

# Find the pattern: the _post_workflow call at 8 spaces indent
old_pattern = b'        # Try to use user1\'s file_id with user2\'s conversation \xe2\x80\x94 should get 404\r\n        status_code, data = _post_workflow(\r\n            app,\r\n            \"Analyze this data and research solar energy.\",\r\n            user2.id,\r\n            conversation2.id,\r\n            uploaded_file_id_1,  # Foreign file_id!\r\n        )\r\n\r\n        # Foreign file_id should be rejected with 404 pre-planning\r\n        assert status_code == 404, f\"Expected 404 for foreign file_id, got {status_code}: {data}\"'

# The replacement with 12-space indent
new_pattern = b'            # Try to use user1\'s file_id with user2\'s conversation \xe2\x80\x94 should get 404\r\n            status_code, data = _post_workflow(\r\n                app,\r\n                \"Analyze this data and research solar energy.\",\r\n                user2.id,\r\n                conversation2.id,\r\n                uploaded_file_id_1,  # Foreign file_id!\r\n            )\r\n\r\n            # Foreign file_id should be rejected with 404 pre-planning\r\n            assert status_code == 404, f\"Expected 404 for foreign file_id, got {status_code}: {data}\"'

if old_pattern in content:
    new_content = content.replace(old_pattern, new_pattern)
    with open(path, 'wb') as f:
        f.write(new_content)
    print('Moved _post_workflow and assert inside _TestContext block (12-space indent)')
    
    # Verify py_compile
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found')
    # Show what we have around line 1086
    lines = content.split(b'\n')
    for i in range(1083, 1098):
        line = lines[i]
        leading = len(line) - len(line.lstrip())
        print(f'Line {i+1}: {leading} leading ws: {line[:60]}')