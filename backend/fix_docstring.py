#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_excel_research_pdf.py', 'r') as f:
    content = f.read()

# Replace the docstring at the test_foreign_file_rejected_404 function
# Use single-quoted triple string to avoid issues with internal single quotes
old = '        """Foreign (another user\'s) file_id is rejected with 404 pre-planning."""'
new = "        '''Foreign (another user's) file_id is rejected with 404 pre-planning.'''"

content = content.replace(old, new)

with open('tests/test_excel_research_pdf.py', 'w') as f:
    f.write(content)
print('Replaced docstring with single-quoted triple string')