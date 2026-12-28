#!/usr/bin/env python
import os

os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

path = r'tests\test_excel_research_pdf.py'
with open(path, 'r') as f:
    lines = f.readlines()

# Find the test_failed_research_graceful_degradation test function
start_idx = None
end_idx = None
for i in range(len(lines)):
    if 'def test_failed_research_graceful_degradation' in lines[i]:
        start_idx = i
    if start_idx is not None and 'def test_pdf_generation_real_content' in lines[i] and end_idx is None:
        end_idx = i
        break

if start_idx is None or end_idx is None:
    print('Could not find test boundaries')
else:
    print('Test function: lines %d to %d (0-indexed)' % (start_idx, end_idx-1))
    print('Test function: lines %d to %d (1-based)' % (start_idx+1, end_idx))
    for i in range(start_idx, min(end_idx, start_idx + 45)):
        line = lines[i]
        stripped = line.lstrip()
        leading = len(line) - len(stripped)
        print('  Line %d: %d ws: %s' % (i+1, leading, stripped[:80]))