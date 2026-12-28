#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_excel_research_pdf.py', 'r') as f:
    content = f.read()

# Count triple-quote patterns
double_count = content.count('"""')
single_count = content.count("'''")
print('Double quotes:', double_count)
print('Single quotes triple:', single_count)

# Find lines with single quotes inside triple double quotes
# Simple heuristic: look for ''' or " " " with a ' in between
lines = content.split('\n')
for i in range(len(lines)):
    line = lines[i]
    if '"""' in line and \"'\" in line:
        # Check if the single quote is inside the triple-quoted string
        print('Line %d: %s' % (i+1, line.rstrip()[:80]))