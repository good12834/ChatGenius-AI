#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

# Read the file and check the specific line
with open('tests/test_excel_research_pdf.py', 'r') as f:
    lines = f.readlines()

# Check line 1212 (0-indexed: 1211)
line = lines[1211]
print('Line 1212 content:', repr(line))
print('Line 1212 stripped:', line.strip())

# Check if triple quotes are balanced before this line
before = ''.join(lines[:1211])
after = ''.join(lines[1212:])
open_count = before.count('"') + before.count("'")
close_count = after.count('"') + after.count("'")
print('Open quotes before:', open_count)
print('Close quotes after:', close_count)

# Simple test: can Python parse this single line?
import ast
try:
    ast.parse(line)
    print('Line parses OK')
except SyntaxError as e:
    print('Line parse error:', e)