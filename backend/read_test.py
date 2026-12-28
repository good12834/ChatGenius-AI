#!/usr/bin/env python
with open('tests/test_data_research_document.py', 'r') as f:
    lines = f.readlines()
# Find the foreign_file_rejected_404 test
for i, line in enumerate(lines):
    if 'def test_foreign_file_rejected_404' in line:
        print(f'Found at line {i+1}')
        for j in range(i, min(i+80, len(lines))):
            print(f'{j+1}: {lines[j]}', end='')
        break