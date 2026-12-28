#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Add limiter reset after 'from app.extensions import limiter'
old_text = """    # Apply rate limits from config to limiter\n    from app.extensions import limiter\n    # Update both default methods and the app config-backed limits\n    if hasattr(limiter, '_default_limits_per_method'):"""

new_text = """    # Apply rate limits from config to limiter\n    from app.extensions import limiter\n    # Reset limit manager to avoid per-endpoint limit accumulation between tests\n    # (e.g., /api/agents/workflow has @limiter.limit("5 per minute"))
    if hasattr(limiter, 'limit_manager'):
        limiter.limit_manager._limits = {}\n    # Update both default methods and the app config-backed limits\n    if hasattr(limiter, '_default_limits_per_method'):"""

if old_text in content:
    new_content = content.replace(old_text, new_text)
    with open('tests/test_data_research_document.py', 'w') as f:
        f.write(new_content)
    print('Added limiter reset to test_data_research_document.py')
else:
    print('Pattern not found')
    idx = content.find('# Apply rate limits from config to limiter')
    if idx >= 0:
        print('Found at', idx)
        print(repr(content[idx:idx+300]))