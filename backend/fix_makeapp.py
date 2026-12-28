#!/usr/bin/env python
import os
import re

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# Find the _make_app function and replace the limiter section
# We need to add limiter reset after 'from app.extensions import limiter'

# Pattern: the exact text from the file
pattern = r'''    # Apply rate limits from config to limiter\n    from app\.extensions import limiter\n    # Update both default methods and the app config-backed limits\n    if hasattr\(limiter, _default_limits_per_method\):\s*'''

# replacement: add reset before the update
replacement = '''    # Apply rate limits from config to limiter
    from app.extensions import limiter
    # Reset limit manager to avoid per-endpoint limit accumulation between tests
    # (e.g., /api/agents/workflow has @limiter.limit("5 per minute"))
    if hasattr(limiter, 'limit_manager'):
        limiter.limit_manager._limits = {}
    # Update both default methods and the app config-backed limits'''

# Try to find and replace
match = re.search(pattern, content, re.DOTALL)
if match:
    start = match.start()
    end = match.end()
    new_content = content[:start] + replacement + content[end:]
    with open(path, 'w') as f:
        f.write(new_content)
    print('Fixed _make_app limiter section')
    
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found')
    # Show what's around line 72
    idx = content.find('# Apply rate limits from config to limiter')
    if idx >= 0:
        print('Found at', idx)
        print(repr(content[idx:idx+300]))
"