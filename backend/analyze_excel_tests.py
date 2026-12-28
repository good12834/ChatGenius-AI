#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_excel_research_pdf.py'

with open(path, 'r') as f:
    lines = f.readlines()

# Find all test functions and their _TestContext blocks
tests = []
for i in range(len(lines)):
    stripped = lines[i].strip()
    if stripped.startswith('def test_'):
        # Find the _TestContext block
        ctx_start = None
        for j in range(i, min(i+80, len(lines))):
            if 'with _TestContext(app):' in lines[j]:
                ctx_start = j+1  # 1-based
                break
        if ctx_start:
            tests.append({
                'name': stripped,
                'def_line': i+1,
                'ctx_start': ctx_start,
            })

for t in tests:
    print(f"Test: {t['name']}")
    print(f"  def at line {t['def_line']}, _TestContext at line {t['ctx_start']}")
    # Print lines from def to ctx_start+20
    for k in range(t['def_line']-1, min(t['ctx_start']+20, len(lines))):
        line = lines[k]
        ws = len(line) - len(line.lstrip())
        print(f"  Line {k+1}: {ws} ws: {line.rstrip()[:80]}")
    print()