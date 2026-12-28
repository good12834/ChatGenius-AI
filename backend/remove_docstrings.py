#!/usr/bin/env python
import os

os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

path = r'tests\test_excel_research_pdf.py'
with open(path, 'r') as f:
    lines = f.readlines()

# Remove lines that are just """...""" (docstrings)
new_lines = []
for line in lines:
    stripped = line.strip()
    # Skip lines that are just triple-quoted strings
    if stripped.startswith('"""') and stripped.endswith('"""'):
        continue
    # Also skip lines that are just '''...'''
    if stripped.startswith("'''") and stripped.endswith("'''"):
        continue
    new_lines.append(line)

with open(path, 'w') as f:
    f.writelines(new_lines)
print('Removed all docstrings')