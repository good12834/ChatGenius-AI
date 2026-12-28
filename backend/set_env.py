#!/usr/bin/env python
"""Set rate limit env vars before test module imports."""

import sys

# Read the test file
with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Insert the os.environ lines after the docstring (after line 5)
# The docstring ends at the first blank line after line 5
# Find the position after '"""' on line 1
docstring_end = content.find('\n"""', 1)
if docstring_end < 0:
    print("Could not find docstring end")
    sys.exit(1)

# Insert the env vars after the opening triple quote
new_content = content[:docstring_end + 1] + '\n' + \
    'os.environ["RATE_LIMIT_DAILY"] = "100000 per day"\n' + \
    'os.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"\n' + \
    content[docstring_end + 1:]

with open('tests/test_data_research_document.py', 'w') as f:
    f.write(new_content)

print("Done - env vars added to test_data_research_document.py")
