#!/usr/bin/env python
with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Remove the env vars from inside the docstring
old = """os.environ["RATE_LIMIT_DAILY"] = "100000 per day"
os.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"
"""

# Add them right after the docstring closes
new = '''\n\n"""\n\nos.environ["RATE_LIMIT_DAILY"] = "100000 per day"\nos.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"\n\n"""'''

new_content = content.replace(old, new)
with open('tests/test_data_research_document.py', 'w') as f:
    f.write(new_content)
print('Done - env vars moved outside docstring')