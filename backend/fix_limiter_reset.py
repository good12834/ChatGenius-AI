#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# Replace the env vars section with env vars + limiter reset
# The exact content at lines 15-16
old = '''os.environ["RATE_LIMIT_DAILY"] = "100000 per day"\nos.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"\n'''

new = '''os.environ["RATE_LIMIT_DAILY"] = "100000 per day"\nos.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"\n\n# Reset rate limiter limits between tests to avoid 429 errors\\n# from per-endpoint limits (e.g., /api/agents/workflow has 5/min)\\nfrom app.extensions import limiter\\nif hasattr(limiter, 'limit_manager'):\\n    limiter.limit_manager._limits = {}'''

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Added limiter reset after env vars')
    
    # Verify py_compile
    import py_compile
    try:
        py_compile.compile(path, doraise=True)
        print('Python compile: OK')
    except py_compile.PyCompileError as e:
        print(f'Python compile error: {e}')
else:
    print('Pattern not found')
    # Show surrounding context
    idx = content.find('os.environ[\"RATE_LIMIT_DAILY\"]')
    if idx >= 0:
        print('Found at', idx)
        print(repr(content[idx:idx+100]))