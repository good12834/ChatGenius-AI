#!/usr/bin/env python
import os
import re

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# Add limiter reset after 'from app.extensions import limiter' in _make_app
# The exact text to find
old_text = """    # Apply rate limits from config to limiter
    from app.extensions import limiter
    # Update both default methods and the app config-backed limits
    if hasattr(limiter, '_default_limits_per_method'):"""

new_text = """    # Apply rate limits from config to limiter
    from app.extensions import limiter
    # Reset limit manager to avoid per-endpoint limit accumulation between tests
    # (e.g., /api/agents/workflow has @limiter.limit("5 per minute"))
    if hasattr(limiter, 'limit_manager'):
        limiter.limit_manager._limits = {}
    # Update both default methods and the app config-backed limits
    if hasattr(limiter, '_default_limits_per_method'):"""

if old_text in content:
    new_content = content.replace(old_text, new_text)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Added limiter reset to _make_app function')
    
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found - showing context')
    idx = content.find('# Apply rate limits from config to limiter')
    if idx >= 0:
        print('Found at', idx)
        print(repr(content[idx:idx+300]))