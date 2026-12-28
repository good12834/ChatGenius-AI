#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_data_research_document.py'

with open(path, 'r') as f:
    content = f.read()

# Add limiter reset after the env vars (lines 15-16)
# This ensures tests start with clean rate limit state

# The reset needs to happen after the app is created, so I'll add it as a
# module-level reset that can be called, or I'll modify the approach

# Actually, the best approach is to reset the limiter's per-endpoint limits
# after the app context is pushed. Let me add a teardown or reset call.

# Looking at the test structure, I'll add the reset right after the env vars
# and before the imports, so it runs when the test module is loaded.

# But Flask-Limiter reset needs access to the limiter instance, which is created
# when the app is created. So I need a different approach.

# Let me just add the reset code that will be called in the test setup.

# Actually, looking at this more carefully, the simplest fix is to add
# limiter reset in the _post_workflow function or in each test that uses it.

# But the user wants minimal changes. Let me try a different approach:
# Add the reset code that runs when the test module imports, by patching the
# limiter after it's created.

# Actually, the simplest and most targeted fix: just add a reset call
# in the _post_workflow function, right before making the API call.
# This ensures each workflow call starts with clean rate limit state.

# But that would add overhead to every test. Let me think...

# OK, the best approach: add a pytest hook or test class teardown that
# resets the limiter. But the test file uses functions, not classes.

# Let me just add the env var fix that's already partially there, and
# also add a global limiter reset at module level by accessing the limiter
# after the app is created.

# Actually, I realize the simplest fix: the test file already has code
# (lines 71-85) that updates limiter defaults. I need to also ensure the
# per-endpoint limits are reset. Let me add code to clear the limit manager.

old = '''os.environ["RATE_LIMIT_DAILY"] = "100000 per day"\\nos.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"'''

new = '''os.environ["RATE_LIMIT_DAILY"] = "100000 per day"\\nos.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"\\n\n# Reset rate limiter limits between tests to avoid 429 errors\\n# from per-endpoint limits (e.g., /api/agents/workflow has 5/min)\\nfrom app.extensions import limiter\\nif hasattr(limiter, 'limit_manager'):\\n    limiter.limit_manager._limits = {}'''

if old in content:
    new_content = content.replace(old, new)
    with open(path, 'w') as f:
        f.write(new_content)
    print('Added limiter reset after env vars')
else:
    print('Pattern not found - will try alternative')
    # Show what we have
    idx = content.find('os.environ[\"RATE_LIMIT_DAILY\"]')
    if idx >= 0:
        print('Found env vars at', idx)