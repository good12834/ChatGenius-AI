#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_excel_research_pdf.py', 'r') as f:
    content = f.read()

# Replace the docstring pattern - use single-quoted triple strings
# Pattern: the docstring with single quote inside triple double quotes
old_pattern = '        """Generated reports remain owner-scoped - user cannot access another user\'s report."""'
new_pattern = "        '''Generated reports remain owner-scoped - user cannot access another user's report.'''"

if old_pattern in content:
    new_content = content.replace(old_pattern, new_pattern)
    with open('tests/test_excel_research_pdf.py', 'w') as f:
        f.write(new_content)
    print('Replaced docstring pattern')
else:
    print('Pattern not found')
    # Show what's actually there
    idx = content.find('Generated reports remain owner-scoped')
    if idx >= 0:
        print('Found at', idx)
        print('Context:', repr(content[idx:idx+80]))