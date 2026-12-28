#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# Find the _make_app function and add limiter reset
# The key section is lines 71-85 where limiter defaults are updated

# I'll add the reset right after 'from app.extensions import limiter'

old = '''    # Apply rate limits from config to limiter
    from app.extensions import limiter
    # Update both default methods and the app config-backed limits
    if hasattr(limiter, '_default_limits_per_method'):'''

new = '''    # Apply rate limits from config to limiter
    from app.extensions import limiter
    # Reset limit manager to avoid per-endpoint limit accumulation between tests
    # (e.g., /api/agents/workflow has @limiter.limit("5 per minute"))
    if hasattr(limiter, 'limit_manager'):\\n        limiter.limit_manager._limits = {}\\n    # Update both default methods and the app config-backed limits
    if hasattr(limiter, '_default_limits_per_method'):'''

# Actually, the escaping is tricky. Let me just replace the specific section
# by finding the exact text

# Let me try a simpler approach: just add the reset line after 'from app.extensions import limiter'

old2 = '''    # Apply rate limits from config to limiter\n    from app.extensions import limiter\n    # Update both default methods and the app config-backed limits'''

new2 = '''    # Apply rate limits from config to limiter\n    from app.extensions import limiter\n    # Reset limit manager to avoid per-endpoint limit accumulation between tests\n    if hasattr(limiter, 'limit_manager'):\\n        limiter.limit_manager._limits = {}\\n    # Update both default methods and the app config-backed limits'''

if old2 in content:
    new_content = content.replace(old2, new2)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Updated _make_app function with limiter reset')
    
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found')