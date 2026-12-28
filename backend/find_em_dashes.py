#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_excel_research_pdf.py', 'r') as f:
    lines = f.readlines()

# Find all lines with em dash in docstrings
for i in range(len(lines)):
    line = lines[i]
    # Check for em dash character (U+2014)
    if '\u2014' in line and ('"""' in line or "'''" in line):
        print('Line %d: %s' % (i+1, line.rstrip()[:90]))