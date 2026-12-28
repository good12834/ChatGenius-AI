#!/usr/bin/env python
with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Add import os before the docstring
old = '"""Phase 12.7.5.2'
new = 'import os\n"""Phase 12.7.5.2'

new_content = content.replace(old, new)
with open('tests/test_data_research_document.py', 'w') as f:
    f.write(new_content)
print('Added import os')